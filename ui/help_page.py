"""Help and About: what ANVAYA is, where data lives, what goes online, key terms."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from ui import components
from utils import i18n, version


def render_help():
    t = i18n.t
    components.page_header("help")
    st.markdown(f"<p class='anv-editorial' lang='bn'>{html.escape(t('brand.editorial'))}</p>", unsafe_allow_html=True)

    st.subheader(t("help.about"))
    st.write(t("brand.summary"))
    st.write(t("help.about.body"))
    st.caption(f"{t('brand.name')} · {t('brand.description')} · {t('help.version')} {version.app_version()}")

    st.subheader(t("help.online"))
    st.markdown("\n".join(f"- {t(k)}" for k in ("help.online.never", "help.online.wikidata", "help.online.whg", "help.online.layers",
                                                  "help.online.map", "help.online.fonts", "help.online.local")))

    st.subheader(t("help.workflow"))
    st.markdown("\n".join(f"{i}. {t(f'help.workflow.{i}')}" for i in range(1, 8)))

    st.subheader(t("help.terms"))
    rows = [{"English": v["en"], "বাংলা": v["bn"]} for v in i18n.terminology().values()]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=320)

    st.subheader(t("help.credits"))
    st.write(t("help.credits.body"))
