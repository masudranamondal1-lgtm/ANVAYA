"""Start the bundled program as the window does and use it: python tools/check_bundle.py [core folder]"""
import http.cookiejar
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

core = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "desktop" / "src-tauri" / "core").resolve()
python = core / ("python/python.exe" if os.name == "nt" else "python/bin/python3")
env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")} | {"PYTHONNOUSERSITE": "1", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
before = {p for p in core.rglob("*")}

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data:
    p = subprocess.Popen([str(python), "-m", "service", "--with-parent", "--data", data], cwd=core / "app", env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    began = time.time()
    said = p.stdout.readline().strip()
    assert said.startswith("ANVAYA_READY "), said or "it said nothing"
    print(f"ready after {time.time() - began:.1f} s")
    url = said.split()[1]
    base = url.split("/?")[0]
    web = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def post(path, body=b""):
        with web.open(urllib.request.Request(base + path, data=body, headers={"X-Anvaya": "1"}, method="POST"), timeout=120) as r:
            return json.loads(r.read())["data"]

    assert b"<div id=\"app\">" in web.open(url, timeout=30).read()
    print("version", post("/api/boot", b"{}")["version"])
    text = "# পরীক্ষা\n\nসুনীল বাবু বারাসাত গ্রামে থাকেন। ইছামতী বয়ে যায়।\n".encode()
    item = post("/upload?name=a.md&pages=0", text)
    corpus = post("/api/library", b"{}")["corpora"][0]["corpus_id"]
    post("/api/save_import", json.dumps({"key": item["key"], "title": "পরীক্ষা", "corpus_id": corpus, "author": "", "language": "Bengali"}).encode())
    assert post("/api/search", json.dumps({"query": "ইছামতী"}).encode()), "the search found nothing"
    began = time.time()
    old = post("/pages")
    with web.open(base.rsplit(":", 1)[0] + old if old.startswith(":") else old, timeout=120) as r:
        assert r.status == 200
    print(f"earlier pages ready after {time.time() - began:.1f} s")
    p.stdin.close()
    assert p.wait(30) == 0
print("stopped with its parent")
new = {q for q in core.rglob("*")} - before
assert not new, f"written beside the program: {sorted(new)[:5]}"
print("nothing was written beside the program")
