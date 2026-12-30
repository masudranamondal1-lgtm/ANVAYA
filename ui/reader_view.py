"""The Reader's text view: a book page you can select words in.

Passages are drawn inside a small Streamlit component (st.components.v2), so a
selection can be sent back to Python. Selecting a word or phrase shows an
"Annotate" button next to it; copying still works as usual. Offsets sent back
count Unicode code points, the same way Python indexes strings, and are
checked again in Python before anything is saved.
"""
from __future__ import annotations

import html
from typing import Any

import streamlit as st

from ui import bengali_text, tokens

_CSS = """
:host { display: block; }
.anv-book { max-width: var(--anv-width, 760px); margin: 0 auto; padding: 8px 0 24px; }
.anv-row { display: grid; grid-template-columns: 3.2rem minmax(0, 1fr); column-gap: 1.1rem; margin: 0 0 1.05em; }
.anv-num { text-align: right; font-family: 'Source Serif 4', serif; font-size: 0.78rem; color: var(--anv-muted); padding-top: 0.45em; user-select: none; -webkit-user-select: none; }
.anv-p { font-family: 'Noto Serif Bengali', 'Source Serif 4', serif; font-size: var(--anv-size, 1.15rem); line-height: var(--anv-lh, 1.8); color: var(--anv-text); text-align: justify; hyphens: auto; margin: 0; white-space: pre-line; }
.anv-h { font-family: 'Tiro Bangla', 'Source Serif 4', serif; font-weight: 400; font-size: calc(var(--anv-size, 1.15rem) * 1.35); color: var(--anv-text); margin: 1.4em 0 0.7em; }
mark { background: var(--anv-hl); color: var(--anv-text); box-shadow: inset 0 -2px 0 var(--anv-ochre); padding: 0; border-radius: 2px; position: relative; cursor: help; }
mark::before { content: ""; display: inline-block; width: 5px; height: 5px; border-radius: 50%; background: var(--cat, var(--anv-ochre)); vertical-align: super; margin-right: 1px; }
mark:hover::after { content: attr(data-card); white-space: pre; position: absolute; left: 0; top: calc(100% + 6px); z-index: 5;
  background: var(--anv-card); color: var(--anv-text); border: 1px solid var(--anv-rule); border-radius: 6px; padding: 8px 10px;
  font-family: Inter, 'Noto Serif Bengali', sans-serif; font-size: 0.78rem; line-height: 1.5; box-shadow: 0 6px 18px rgba(0,0,0,.14); pointer-events: none; }
.anv-annotate { position: absolute; z-index: 10; display: none; border: 0; border-radius: 4px; padding: 6px 12px; font: 600 0.82rem Inter, sans-serif;
  background: var(--anv-accent); color: var(--anv-on-accent); box-shadow: 0 4px 14px rgba(0,0,0,.18); cursor: pointer; }
.anv-wrap { position: relative; }
mark.anv-place, mark[data-mid] { cursor: pointer; }
.anv-focus { background: color-mix(in srgb, var(--anv-hl) 70%, transparent); outline: 2px solid var(--anv-ochre); outline-offset: 6px; border-radius: 3px;
  transition: outline-color 2s ease; }
"""

_JS = r"""
export default function(component) {
  const { data, parentElement, setTriggerValue } = component;
  let wrap = parentElement.querySelector('.anv-wrap');
  if (!wrap) { wrap = document.createElement('div'); wrap.className = 'anv-wrap'; parentElement.appendChild(wrap); }
  wrap.innerHTML = data.html;
  for (const [k, v] of Object.entries(data.vars || {})) wrap.style.setProperty(k, v);
  const btn = document.createElement('button');
  btn.className = 'anv-annotate'; btn.type = 'button'; btn.textContent = data.label || 'Annotate';
  wrap.appendChild(btn);
  const cp = (s) => Array.from(s).length;           // count code points, like Python
  let current = null;
  const root = parentElement.getRootNode ? parentElement.getRootNode() : document;
  const getSel = () => (root.getSelection ? root.getSelection() : null) || document.getSelection();

  function passageOf(node) {
    while (node && node !== wrap) { if (node.nodeType === 1 && node.dataset && node.dataset.pid) return node; node = node.parentNode; }
    return null;
  }
  function update() {
    const sel = getSel();
    current = null; btn.style.display = 'none';
    if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return;
    const range = sel.getRangeAt(0);
    const p1 = passageOf(range.startContainer), p2 = passageOf(range.endContainer);
    if (!p1 || p1 !== p2) return;                   // one passage at a time
    const before = document.createRange();
    before.setStart(p1, 0); before.setEnd(range.startContainer, range.startOffset);
    let text = range.toString();
    let start = cp(before.toString());
    const lead = text.length - text.trimStart().length;
    start += cp(text.slice(0, lead));
    text = text.trim();
    if (!text || cp(text) > 200) return;
    current = { pid: p1.dataset.pid, start: start, end: start + cp(text), text: text };
    const rect = range.getBoundingClientRect(), box = wrap.getBoundingClientRect();
    btn.style.left = Math.max(0, rect.left - box.left) + 'px';
    btn.style.top = (rect.bottom - box.top + 6) + 'px';
    btn.style.display = 'block';
  }
  if (data.top && !data.focus) setTimeout(() => wrap.scrollIntoView({ block: 'start', behavior: 'smooth' }), 100);
  if (data.focus) {
    const el = wrap.querySelector(`[data-pid="${CSS.escape(data.focus)}"]`);
    if (el) { el.classList.add('anv-focus'); setTimeout(() => el.scrollIntoView({ block: 'center', behavior: 'smooth' }), 150); }
  }
  wrap.addEventListener('click', (e) => {
    const m = e.target.closest ? e.target.closest('mark') : null;
    const sel = getSel();
    if (!m || (sel && !sel.isCollapsed)) return;
    if (m.dataset.mid) setTriggerValue('mention', m.dataset.mid);
    else if (m.dataset.eid) setTriggerValue('place', m.dataset.eid);
  });
  wrap.addEventListener('mouseup', () => setTimeout(update, 0));
  wrap.addEventListener('keyup', () => setTimeout(update, 0));
  btn.addEventListener('mousedown', (e) => e.preventDefault());   // keep the selection
  btn.addEventListener('click', () => { if (current) { setTriggerValue('selected', current); btn.style.display = 'none'; } });
}
"""

_COMPONENT = None


def _component():
    global _COMPONENT
    if _COMPONENT is None:
        _COMPONENT = st.components.v2.component("anvaya.reader_text", css=_CSS, js=_JS)
    return _COMPONENT


def _mark_html(text: str, spans: list[dict]) -> str:
    """Escape text and wrap mentions; spans carry start, end, card text and colour."""
    valid = []
    for sp in spans:
        if 0 <= sp["start"] < sp["end"] <= len(text):
            s, e = bengali_text.display_span(text, sp["start"], sp["end"])
            valid.append((s, e, sp))
    valid.sort(key=lambda v: (v[0], v[1]))
    out, cursor = [], 0
    for s, e, sp in valid:
        if s < cursor:
            continue
        out.append(html.escape(text[cursor:s]))
        place = f" class='anv-place' data-eid='{html.escape(sp['eid'], quote=True)}'" if sp.get("place") and sp.get("eid") else ""
        if sp.get("mid"):
            place += f" data-mid='{html.escape(sp['mid'], quote=True)}'"
        out.append(f"<mark{place} data-card='{html.escape(sp['card'], quote=True)}' style='--cat:{sp['colour']}'>"
                   f"{html.escape(text[s:e])}</mark>")
        cursor = e
    out.append(html.escape(text[cursor:]))
    return "".join(out)


def page_html(passages: list[dict], spans_by_pid: dict[str, list[dict]], numbers: dict[str, str]) -> str:
    rows = []
    for p in passages:
        text = p.get("plain_text") or ""
        body = _mark_html(text, spans_by_pid.get(p["passage_id"], []))
        pid = html.escape(p["passage_id"], quote=True)
        if p.get("passage_type") == "heading":
            rows.append(f"<h2 class='anv-h' data-pid='{pid}' title='{pid}'>{body}</h2>")
        else:
            rows.append(f"<div class='anv-row'><div class='anv-num' title='{pid}'>{html.escape(numbers.get(p['passage_id'], ''))}</div>"
                        f"<p class='anv-p' data-pid='{pid}'>{body}</p></div>")
    return "<div class='anv-book'>" + "".join(rows) + "</div>"


def render(passages, spans_by_pid, numbers, *, theme_name, font_size, line_height, width, label, key, focus=None, events=None, scroll_top=False) -> Any:
    """Draw the page; returns the selection {pid, start, end, text} when Annotate is pressed, else None.
    focus: a passage id to scroll to and mark. events: a dict that receives {'place': entity_id} when a place is clicked."""
    c = tokens.tokens(theme_name)
    vars_ = {"--anv-text": c["text"], "--anv-muted": c["muted"], "--anv-hl": c["highlight"], "--anv-ochre": c["ochre"],
             "--anv-card": c["card"], "--anv-rule": c["rule_strong"], "--anv-accent": c["accent"], "--anv-on-accent": c["on_accent"],
             "--anv-size": f"{font_size}rem", "--anv-lh": str(line_height), "--anv-width": f"{int(width)}px"}
    result = _component()(data={"html": page_html(passages, spans_by_pid, numbers), "vars": vars_, "label": label, "focus": focus or "",
                                "top": bool(scroll_top)},
                          key=key, on_selected_change=lambda: None, on_place_change=lambda: None, on_mention_change=lambda: None)
    if events is not None and getattr(result, "place", None):
        events["place"] = result.place
    if events is not None and getattr(result, "mention", None):
        events["mention"] = result.mention
    return getattr(result, "selected", None)


def validate_selection(passage_text: str, sel: dict) -> tuple[int, int, str]:
    """Check a selection against the stored passage; returns (start, end, surface) or raises ValueError."""
    try:
        start, end = int(sel["start"]), int(sel["end"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("selection is incomplete")
    surface = str(sel.get("text", ""))
    if not (0 <= start < end <= len(passage_text)) or passage_text[start:end] != surface:
        found = passage_text.find(surface) if surface else -1
        if found < 0 or passage_text.find(surface, found + 1) >= 0:
            raise ValueError("selection does not match the passage")
        start, end = found, found + len(surface)        # unique occurrence: safe to correct
    return start, end, surface
