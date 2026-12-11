"""The app's pages, so one page can link to another (st.page_link / st.switch_page)."""
from __future__ import annotations

_PAGES: dict = {}


def register(key: str, page) -> object:
    _PAGES[key] = page
    return page


def page(key: str):
    return _PAGES[key]


def link(key: str, label: str, icon: str | None = None) -> None:
    """A link to another page (skipped when pages are not registered, e.g. in tests)."""
    import streamlit as st
    target = _PAGES.get(key)
    if target is not None:
        st.page_link(target, label=label, icon=icon)


def switch(key: str) -> None:
    import streamlit as st
    target = _PAGES.get(key)
    if target is not None:
        st.switch_page(target)
