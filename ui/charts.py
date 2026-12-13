"""Show a chart on screen (Altair, interactive) with PNG and JPEG downloads drawn from the same description."""
from __future__ import annotations

import re

import altair as alt
import pandas as pd
import streamlit as st

from modules import figures
from ui import tokens
from utils import i18n

FONT = "Inter, 'Noto Serif Bengali', sans-serif"


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "chart"


def downloads(make, name: str, key: str, *, note: bool = True) -> None:
    """Two buttons; the image is drawn only when one is clicked. make(fmt) -> bytes."""
    t = i18n.t
    if not figures.available():
        st.caption(t("chart.no_matplotlib"))
        return
    c1, c2, c3 = st.columns([1, 1, 4], vertical_alignment="center")
    c1.download_button(t("chart.png"), data=lambda: make("png"), file_name=f"{_safe(name)}.png", mime="image/png",
                       key=f"{key}_png", icon=":material/image:", on_click="ignore", width="stretch")
    c2.download_button(t("chart.jpeg"), data=lambda: make("jpeg"), file_name=f"{_safe(name)}.jpg", mime="image/jpeg",
                       key=f"{key}_jpg", icon=":material/photo:", on_click="ignore", width="stretch")
    if note and not figures.shaping_ok():
        c3.caption(t("chart.old_matplotlib"))


def _altair_extra(chart: figures.Chart, theme_name) -> alt.Chart:
    c = tokens.tokens(theme_name)
    frame = pd.DataFrame(chart.rows)
    ax = lambda: alt.Axis(labelColor=c["muted"], labelFont=FONT, titleColor=c["muted"], titleFont=FONT, domainColor=c["rule"],
                          tickColor=c["rule"], gridColor=c["rule"], gridOpacity=0.5)
    tip = [alt.Tooltip(f"{f}:{'Q' if pd.api.types.is_numeric_dtype(frame[f]) else 'N'}") for f in frame.columns]
    colour = alt.value(c["accent"])
    if chart.colour_field:
        colour = alt.Color(f"{chart.colour_field}:N", scale=alt.Scale(range=figures.PALETTE), legend=alt.Legend(orient="top", title=None, labelFont=FONT, labelColor=c["text"]))
    if chart.kind == "heat":
        enc = alt.Chart(frame).mark_rect().encode(
            x=alt.X(f"{chart.x}:N", sort=chart.order, title=chart.x_title, axis=alt.Axis(labelAngle=-50, labelColor=c["text"], labelFont=FONT, titleColor=c["muted"])),
            y=alt.Y(f"{chart.y}:N", title=chart.y_title, axis=alt.Axis(labelColor=c["text"], labelFont=FONT, titleColor=c["muted"])),
            color=alt.Color(f"{chart.value}:Q", scale=alt.Scale(scheme="yellowgreen"), legend=None), tooltip=tip)
        height = max(260, 24 * frame[chart.y].nunique() + 60)
    elif chart.kind == "line":
        enc = alt.Chart(frame).mark_line(point=True, strokeWidth=2).encode(
            x=alt.X(f"{chart.x}:N", sort=chart.order, title=chart.x_title, axis=alt.Axis(labelAngle=0, labelColor=c["muted"], labelFont=FONT, titleColor=c["muted"])),
            y=alt.Y(f"{chart.y}:Q", title=chart.y_title, axis=ax()), color=colour, tooltip=tip)
        height = 300
    else:
        enc = alt.Chart(frame).mark_circle(size=60, opacity=0.85).encode(
            x=alt.X(f"{chart.x}:Q", title=chart.x_title, axis=ax()), y=alt.Y(f"{chart.y}:Q", title=chart.y_title, axis=ax()), color=colour, tooltip=tip)
        height = 360
    return enc.properties(height=height).configure_view(strokeWidth=0).configure(background="transparent", font=FONT)


def _altair(chart: figures.Chart, theme_name) -> alt.Chart:
    if chart.kind in ("line", "heat", "scatter"):
        return _altair_extra(chart, theme_name)
    c = tokens.tokens(theme_name)
    frame = pd.DataFrame(chart.rows)
    axis_label = alt.Axis(labelColor=c["text"], labelFont=FONT, labelFontSize=12, labelLimit=240, labelPadding=6,
                          titleColor=c["muted"], titleFont=FONT, domainColor=c["rule"], tickColor=c["rule"], gridColor=c["rule"])
    value_field = chart.x if chart.kind in ("barh", "stacked_barh", "strip") else chart.y
    whole = all(float(r.get(value_field, 0)).is_integer() for r in chart.rows if isinstance(r.get(value_field), (int, float)))
    axis_value = alt.Axis(labelColor=c["muted"], labelFont=FONT, titleColor=c["muted"], titleFont=FONT, domainColor=c["rule"],
                          tickColor=c["rule"], gridColor=c["rule"], gridOpacity=0.6, tickMinStep=1 if whole else alt.Undefined,
                          format="d" if whole and chart.kind != "strip" else alt.Undefined)
    colour = alt.value(chart.colour if (tokens.tokens(theme_name)["base"] != "dark") else c["accent"])
    legend = None
    if chart.colour_field:
        values = list(dict.fromkeys(frame[chart.colour_field]))
        frame["_series"] = [chart.labels.get(v, v) for v in frame[chart.colour_field]]
        domain = [chart.labels.get(v, v) for v in values]
        rng = [tokens.category_colour(v, theme_name) if chart.by_category else chart.colours.get(v, chart.colour) for v in values]
        legend = alt.Legend(orient="top", title=None, labelColor=c["text"], labelFont=FONT, labelFontSize=12, symbolType="circle")
        colour = alt.Color("_series:N", scale=alt.Scale(domain=domain, range=rng), legend=legend if chart.kind != "barh" else None,
                           sort=domain)
    cats = chart.order or list(dict.fromkeys(frame[chart.y if chart.kind in ("barh", "stacked_barh", "strip") else chart.x]))
    tooltip = [alt.Tooltip(f"{f}:{'Q' if pd.api.types.is_numeric_dtype(frame[f]) else 'N'}")
               for f in frame.columns if not f.startswith("_") and f not in ("colour",)]
    x_title = chart.x_title if chart.x_title is not None else None
    y_title = chart.y_title if chart.y_title is not None else None
    if chart.kind == "barh":
        mark = alt.Chart(frame).mark_bar(cornerRadiusEnd=2, size=16)
        enc = mark.encode(y=alt.Y(f"{chart.y}:N", sort=cats, title=y_title, axis=axis_label),
                          x=alt.X(f"{chart.x}:Q", title=x_title, axis=axis_value), color=colour, tooltip=tooltip)
        height = 28 * len(cats) + 30
    elif chart.kind == "bar":
        enc = alt.Chart(frame).mark_bar(cornerRadiusEnd=2).encode(
            x=alt.X(f"{chart.x}:N", sort=cats, title=x_title, axis=alt.Axis(labelAngle=-40 if len(cats) > 8 else 0, labelColor=c["text"],
                                                                             labelFont=FONT, titleColor=c["muted"], domainColor=c["rule"])),
            y=alt.Y(f"{chart.y}:Q", title=y_title, axis=axis_value), color=colour, tooltip=tooltip)
        height = 300
    elif chart.kind == "stacked_barh":
        enc = alt.Chart(frame).mark_bar(size=16).encode(
            y=alt.Y(f"{chart.y}:N", sort=cats, title=y_title, axis=axis_label),
            x=alt.X(f"sum({chart.x}):Q", title=x_title, axis=axis_value), color=colour, order=alt.Order("_series:N"), tooltip=tooltip)
        height = 28 * len(cats) + 60
    elif chart.kind == "stacked_bar":
        enc = alt.Chart(frame).mark_bar().encode(
            x=alt.X(f"{chart.x}:O", sort=cats, title=x_title, axis=alt.Axis(labelColor=c["muted"], labelFont=FONT, titleColor=c["muted"],
                                                                            domainColor=c["rule"], labelAngle=0)),
            y=alt.Y(f"sum({chart.y}):Q", title=y_title, axis=axis_value), color=colour, order=alt.Order("_series:N"), tooltip=tooltip)
        height = 300
    else:  # strip
        scale = alt.Scale(domain=[0, chart.x_max]) if chart.x_max else alt.Undefined
        enc = alt.Chart(frame).mark_tick(thickness=2, size=18).encode(
            x=alt.X(f"{chart.x}:Q", title=x_title, axis=axis_value, scale=scale),
            y=alt.Y(f"{chart.y}:N", sort=cats, title=y_title, axis=axis_label), color=colour, tooltip=tooltip)
        height = 30 * len(cats) + 60
    return (enc.properties(height=height)
            .configure_view(strokeWidth=0).configure(background="transparent", font=FONT)
            .configure_axis(labelFontSize=11, titleFontSize=12))


def show(chart: figures.Chart, key: str, *, file_name: str | None = None, heading: str | None = None) -> None:
    """Chart on screen, then its PNG/JPEG downloads. The on-screen chart has no title (the page heading names it);
    the image carries the title, subtitle and source line so it stands on its own."""
    theme_name = st.session_state.get("theme_mode")
    if heading:
        st.markdown(f"**{heading}**")
    if not chart.rows:
        st.caption(i18n.t("chart.empty"))
        return
    st.altair_chart(_altair(chart, theme_name), width="stretch", key=f"{key}_chart")
    downloads(lambda fmt: figures.render(chart, fmt), file_name or f"anvaya_{key}", key)


def category_colours(categories, theme_name=None) -> dict:
    """Colours for images use the light-theme palette (images are printed on white)."""
    return {c: tokens.category_colour(c, "Warm Ivory") for c in categories}


def category_labels(categories) -> dict:
    return {c: i18n.category(c) for c in categories}
