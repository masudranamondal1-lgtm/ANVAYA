"""Every interface phrase wrapped in i18n.tr() has a Bengali translation with the same placeholders."""
import ast
import glob
import json
import re
import string
from pathlib import Path

from utils import i18n

ROOT = Path(__file__).resolve().parent.parent


def _phrases():
    out = []
    for f in [ROOT / "app.py"] + [Path(p) for p in glob.glob(str(ROOT / "ui" / "*.py")) + glob.glob(str(ROOT / "modules" / "*.py"))]:
        tree = ast.parse(f.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and ((isinstance(node.func, ast.Attribute) and node.func.attr == "tr")
                                               or (isinstance(node.func, ast.Name) and node.func.id == "tr")) \
                    and node.args and isinstance(node.args[0], ast.Constant):
                out.append(node.args[0].value)
            # label tables translated through i18n.tr(TABLE[key]): module-level dicts named *_LABELS
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict) and any(
                    isinstance(t, ast.Name) and t.id.endswith("_LABELS") for t in node.targets):
                out += [v.value for v in node.value.values if isinstance(v, ast.Constant) and isinstance(v.value, str)]
            if isinstance(node, ast.Call) and any(k.arg == "format_func" and ast.unparse(k.value) == "i18n.tr" for k in node.keywords):
                opts = node.args[1] if len(node.args) > 1 else None
                if isinstance(opts, (ast.List, ast.Tuple)):
                    out += [e.value for e in opts.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    return set(out) | _desktop_phrases() | _service_errors()


def _desktop_phrases():
    """tr('…') in the desktop interface, and every label in its labels.ts."""
    src = ROOT / "desktop" / "src"
    quoted = r"""'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)\""""
    out = []
    for f in [*src.rglob("*.svelte"), *src.rglob("*.ts")]:
        text = f.read_text(encoding="utf-8")
        for call in re.finditer(r"\btr\(", text):                 # also tr(yes ? 'a' : 'b')
            depth, i = 1, call.end()
            while depth and i < len(text) and text[i] != "{" and text[i] != ",":
                q = re.compile(quoted).match(text, i)
                if q:
                    out.append(q[1] if q[1] is not None else q[2])
                    i = q.end()
                    continue
                i = text.index("]", i) if text[i] == "[" else i       # LABELS[key]: the key is not a phrase
                depth += {"(": 1, ")": -1}.get(text[i], 0)
                i += 1
    labels = (src / "lib" / "labels.ts").read_text(encoding="utf-8")
    out += [a or b for a, b in re.findall(r":\s*(?:" + quoted + ")", labels)]
    return set(out) - {""}            # tr(x ?? '')


def _service_errors():
    """What the desktop service says when it refuses something."""
    tree = ast.parse((ROOT / "service" / "calls.py").read_text(encoding="utf-8"))
    return {n.args[0].value for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "ValueError"
            and n.args and isinstance(n.args[0], ast.Constant)}


def _fields(s):
    return {f[1] for f in string.Formatter().parse(s) if f[1]}


def test_every_phrase_has_a_bengali_translation_with_the_same_placeholders():
    book = json.loads((ROOT / "locales" / "phrases.bn.json").read_text(encoding="utf-8"))
    phrases = _phrases()
    assert len(phrases) > 300
    missing = sorted(p for p in phrases if p not in book)
    assert not missing, missing[:10]
    wrong = [p for p in phrases if _fields(p) - {"v3"} != _fields(book[p]) - {"v3"}]
    assert not wrong, wrong[:5]
    unused = sorted(set(book) - phrases)
    assert not unused, unused[:10]


def test_tr_translates_fills_and_falls_back():
    assert i18n.tr("Save", lang="en") == "Save"
    assert i18n.tr("Save", lang="bn") == "সংরক্ষণ করুন"
    assert i18n.tr("Added {total} word(s).", lang="bn", total=1234) == "১২৩৪টি শব্দ যোগ হয়েছে।"
    assert i18n.tr("Added {total} word(s).", lang="en", total=1234) == "Added 1234 word(s)."
    assert i18n.tr("A phrase nobody translated", lang="bn") == "A phrase nobody translated"


def test_glossary_terms_are_used():
    bn = json.loads((ROOT / "locales" / "bn.json").read_text(encoding="utf-8"))
    book = json.loads((ROOT / "locales" / "phrases.bn.json").read_text(encoding="utf-8"))
    text = " ".join(list(bn.values()) + list(book.values()))
    for wrong in ("পদার্থ", "সত্তা", "প্রেরণ"):          # forbidden for Entity / Export
        assert wrong not in text, wrong
    assert bn["scope.corpus"] == "একটি কর্পাস"
