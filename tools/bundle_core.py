"""Put a portable Python, the packages and ANVAYA's own files into desktop/src-tauri/core, for the installer.

    python tools/bundle_core.py            (needs uv; build desktop/dist first)
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "desktop" / "src-tauri" / "core"
PYTHON = "3.13"
OURS = ["app.py", "VERSION", "LICENSE", ".streamlit", "database", "locales", "methods", "modules", "samples", "service", "static", "ui", "utils", "desktop/dist"]
# Parts of Python and its packages that a program does not use while it runs
UNUSED = ["lib/python*/test", "lib/python*/idlelib", "lib/python*/tkinter", "lib/python*/turtledemo", "lib/python*/ensurepip", "lib/tcl*", "lib/tk*", "lib/itcl*",
          "Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/ensurepip", "tcl", "DLLs/tcl*", "DLLs/tk*", "DLLs/_tkinter*", "include", "libs", "share"]
UNUSED_PACKAGES = ["pip", "pip-*", "pyarrow/include", "pyarrow/tests", "pyarrow/*.lib", "pandas/tests", "numpy/**/tests", "matplotlib/tests", "matplotlib/mpl-data/sample_data", "networkx/**/tests"]


def run(*cmd, **kw):
    print("+", *cmd, flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def drop(base: Path, patterns: list[str]) -> None:
    for pattern in patterns:
        for p in list(base.glob(pattern)):
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink(missing_ok=True)


def main() -> int:
    if not (ROOT / "desktop" / "dist" / "index.html").exists():
        sys.exit("Build the interface first: npm --prefix desktop run build")
    shutil.rmtree(CORE, ignore_errors=True)
    app, home = CORE / "app", CORE / "python"
    with tempfile.TemporaryDirectory() as tmp:
        run("uv", "python", "install", PYTHON, "--install-dir", tmp, "--no-bin")
        shutil.copytree(max(p for p in Path(tmp).glob("cpython-*") if p.is_dir() and not p.is_symlink()), home, symlinks=True)
    python = home / ("python.exe" if os.name == "nt" else "bin/python3")
    for marker in home.rglob("EXTERNALLY-MANAGED"):
        marker.unlink()
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")} | {"PYTHONNOUSERSITE": "1", "PYTHONUTF8": "1"}
    run(python, "-m", "pip", "install", "--no-compile", "--disable-pip-version-check", "--only-binary", ":all:", "-r", ROOT / "requirements.txt", env=env)
    (CORE / "packages.txt").write_text(subprocess.run([str(python), "-m", "pip", "freeze"], env=env, check=True, capture_output=True, text=True).stdout, encoding="utf-8")
    packages = Path(subprocess.run([str(python), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"], env=env, check=True, capture_output=True, text=True).stdout.strip())
    drop(packages, UNUSED_PACKAGES)
    drop(home, UNUSED)
    for name in OURS:
        src, dst = ROOT / name, app / name
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.db", "*.db-*", "anvaya_rasters", "secrets.toml"))
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    # Compiled now and trusted afterwards, so the installed program never writes beside itself
    subprocess.run([str(python), "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash", str(CORE)], env=env, check=False)
    files = [p for p in CORE.rglob("*") if p.is_file()]
    print(f"{len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.0f} MB; longest path {max(len(str(p.relative_to(CORE))) for p in files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
