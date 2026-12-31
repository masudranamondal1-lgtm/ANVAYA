"""The app's pages, so one page can link to another (st.page_link / st.switch_page)."""
from __future__ import annotations

import os

_PAGES: dict = {}
# In the desktop app these pages have been rebuilt; the pages here run inside it and hand over to them.
DESKTOP = os.environ.get("ANVAYA_DESKTOP") == "1"
_REBUILT = {"projects": "library", "documents": "library", "reader": "reader", "search": "search", "workbench": "workbench",
            "arguments": "claims", "manual_annotation": "reader", "review": "review", "relationships": "relations", "settings": "settings"}


def _hand_over(key: str) -> None:
    import streamlit as st
    goto = st.session_state.pop("reader_goto", None) if key == "reader" else None
    data = {"anvaya": "open", "page": _REBUILT[key], "doc": (goto or {}).get("doc") or st.session_state.get("selected_doc"), "pid": (goto or {}).get("pid")}
    st.components.v2.component("anvaya.hand_over", js="export default function({data}) { window.parent.postMessage(data, '*') }")(data=data, key="anvaya_hand_over")


def register(key: str, page) -> object:
    _PAGES[key] = page
    return page


def page(key: str):
    return _PAGES[key]


def link(key: str, label: str, icon: str | None = None) -> None:
    """A link to another page (skipped when pages are not registered, e.g. in tests)."""
    import streamlit as st
    if DESKTOP and key in _REBUILT:
        if st.button(label, icon=icon, key=f"nav_{key}"):
            _hand_over(key)
        return
    target = _PAGES.get(key)
    if target is not None:
        st.page_link(target, label=label, icon=icon)


def switch(key: str) -> None:
    import streamlit as st
    if DESKTOP and key in _REBUILT:
        _hand_over(key)
        return
    target = _PAGES.get(key)
    if target is not None:
        st.switch_page(target)
