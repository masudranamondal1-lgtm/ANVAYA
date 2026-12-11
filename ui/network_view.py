"""Network Analysis: entities mentioned together, or the relationships the researcher recorded."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from database import db
from modules import figures, network
from ui import charts, components, tokens
from utils import i18n


def _legend(categories, theme_name) -> str:
    return "".join(f"<span class='anv-chip'><span class='anv-dot' style='background:{tokens.category_colour(c, theme_name)}'></span>"
                   f"{html.escape(i18n.category(c))}</span> " for c in categories)


def _graph(nodes, edges, mode, theme_name, selected):
    from streamlit_agraph import agraph, Node, Edge, Config
    colours = tokens.tokens(theme_name)
    font = {"color": colours["text"], "strokeWidth": 0, "face": "Noto Serif Bengali, Inter, sans-serif", "size": 20,
            "background": colours["bg"]}
    top = max([v.get("mentions") or 0 for v in nodes.values()] + [1])
    top_w = max([e.get("weight", 1) for e in edges] + [1])
    graph_nodes = []
    for k, v in nodes.items():
        colour = tokens.category_colour(v.get("category_name"), theme_name)
        graph_nodes.append(Node(id=k, label=v["canonical_name"], size=network.node_size(v.get("mentions") or 0, smallest=8, largest=26, top=top),
                                color={"background": colour, "border": colours["text"] if k == selected else colour,
                                       "highlight": {"background": colour, "border": colours["text"]}},
                                borderWidth=3 if k == selected else 1, font=font,
                                title=f"{v['canonical_name']} · {i18n.category(v.get('category_name'))} · "
                                      f"{i18n.t('network.mentions', count=i18n.num(v.get('mentions') or 0))}"))
    graph_edges = []
    for e in edges:
        if mode == "together":
            w = e["weight"]
            graph_edges.append(Edge(source=e["source"], target=e["target"], color=colours["rule_strong"],
                                    width=1 + 5 * (w - 1) / max(top_w - 1, 1), title=i18n.t("network.together", count=i18n.num(w))))
        else:
            graph_edges.append(Edge(source=e["source"], target=e["target"], label=e.get("type") or "", color=colours["muted"],
                                    font={"color": colours["muted"], "strokeWidth": 0, "size": 12, "face": "Inter, Noto Serif Bengali"},
                                    arrows="to" if e.get("directed") else ""))
    config = Config(width="100%", height=620, directed=(mode == "relationships"), physics=True, hierarchical=False,
                    nodeHighlightBehavior=True, highlightColor=colours["ochre"], collapsible=False)
    # Spread dense networks out so names stay readable (vis-network forceAtlas2 with overlap avoidance).
    config.physics = {"enabled": True, "solver": "forceAtlas2Based", "minVelocity": 1, "maxVelocity": 60, "timestep": 0.4,
                      "forceAtlas2Based": {"gravitationalConstant": -60, "centralGravity": 0.012, "springLength": 95,
                                           "springConstant": 0.05, "damping": 0.5, "avoidOverlap": 0.6},
                      "stabilization": {"enabled": True, "iterations": 400, "fit": True}}
    return agraph(nodes=graph_nodes, edges=graph_edges, config=config)


def _details(entity_id, nodes_all, edges_all, mode):
    t = i18n.t
    node = nodes_all[entity_id]
    links = network.neighbours(entity_id, nodes_all, edges_all)
    with st.container(border=True):
        head, act = st.columns([4, 1.4], vertical_alignment="center")
        head.markdown(f"<div class='anv-word' lang='bn' style='font-size:1.5rem'>{html.escape(node['canonical_name'])}</div>"
                      f"<div class='anv-meta'>{html.escape(i18n.category(node.get('category_name')))} · "
                      f"{html.escape(t('network.mentions', count=i18n.num(node.get('mentions') or 0)))} · "
                      f"{html.escape(t('network.links', count=i18n.num(len(links))))}</div>", unsafe_allow_html=True)
        if st.session_state.get("net_focus") != entity_id:
            if act.button(t("network.focus_this"), key="net_focus_btn", width="stretch"):
                st.session_state["net_focus_pick"] = entity_id
                st.rerun()
        if not links:
            st.caption(t("network.no_links"))
            return
        frame = pd.DataFrame([{"name": f"{l['direction']} {l['name']}".strip(), "category": i18n.category(l["category_name"]),
                               "weight": l["weight"], "type": l["type"] or ""} for l in links])
        cols = {"name": st.column_config.TextColumn(t("ent.col.name")),
                "category": st.column_config.TextColumn(t("review.category")),
                "weight": st.column_config.NumberColumn(t("network.col.together"), format="%d", width="small"),
                "type": st.column_config.TextColumn(t("network.col.type"))}
        order = ["name", "category", "weight"] if mode == "together" else ["name", "category", "type"]
        st.dataframe(frame, hide_index=True, width="stretch", column_config=cols, column_order=order,
                     height=min(38 + 35 * len(frame), 360))


def _focus_changed() -> None:
    if st.session_state.get("net_focus"):
        st.session_state["net_min_w"] = 1
        st.session_state["net_selected"] = st.session_state["net_focus"]


def render(scoped_docs: list) -> None:
    t = i18n.t
    theme_name = st.session_state.get("theme_mode")
    doc_ids = [d["doc_id"] for d in scoped_docs]
    with db.get_connection() as conn:
        rel_count = len(network.relationship_edges(conn, doc_ids))
    # A pending focus request (from the details panel) must be applied before the focus widget is drawn.
    if "net_focus_pick" in st.session_state:
        st.session_state["net_focus"] = st.session_state.pop("net_focus_pick")
        st.session_state["net_min_w"] = 1          # focusing shows all of the entity's links
    if "net_mode" not in st.session_state:
        st.session_state["net_mode"] = "relationships" if rel_count >= 5 else "together"
    mode = st.segmented_control(t("network.mode"), list(network.MODES), key="net_mode", format_func=lambda m: t(f"network.mode.{m}"),
                                required=True) if hasattr(st, "segmented_control") else st.session_state["net_mode"]
    mode = mode or "together"
    st.caption(t(f"network.mode.{mode}.help"))
    with db.get_connection() as conn:
        nodes_all, edges_all = network.build(conn, doc_ids, mode)
    if mode == "relationships" and not edges_all:
        st.info(t("network.no_relationships"))
        return
    if not edges_all:
        st.info(t("network.no_together"))
        return

    cats = sorted({v.get("category_name") or "" for v in nodes_all.values()} - {""})
    c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
    chosen = c1.multiselect(t("reader.categories"), cats, default=[], key="net_cats", format_func=i18n.category,
                            placeholder=t("reader.categories.all"))
    linked = {e[k] for e in edges_all for k in ("source", "target")}
    focus_opts = [None] + sorted((k for k in nodes_all if k in linked), key=lambda k: nodes_all[k]["canonical_name"])
    if st.session_state.get("net_focus") not in focus_opts:
        st.session_state["net_focus"] = None
    focus = c2.selectbox(t("network.focus"), focus_opts, key="net_focus", on_change=_focus_changed,
                         format_func=lambda k: t("network.focus.none") if k is None else nodes_all[k]["canonical_name"])
    c3, c4 = st.columns(2)
    max_w = max(e.get("weight", 1) for e in edges_all)
    min_w = 1
    if mode == "together" and max_w > 1:
        min_w = c3.slider(t("network.min_together"), 1, min(max_w, 20), value=1 if focus else min(2, max_w), key="net_min_w",
                          help=t("network.min_together.help"))
    limit = c4.slider(t("network.limit"), 10, 300, 80, step=10, key="net_limit", help=t("network.limit.help"))

    nodes, edges = network.filter_graph(nodes_all, edges_all, categories=set(chosen) or None, min_weight=min_w,
                                        limit=limit, focus=focus)
    linked_total = len(linked)
    components.metric_row([{"label": t("network.m.entities"), "value": len(nodes)},
                           {"label": t("network.m.links"), "value": len(edges)},
                           {"label": t("network.m.hidden"), "value": max(linked_total - len(nodes), 0)}], per_row=3)
    if not edges:
        st.info(t("network.nothing_left"))
        return
    clicked = _graph(nodes, edges, mode, theme_name, st.session_state.get("net_selected"))
    if clicked and clicked in nodes_all and clicked != st.session_state.get("net_selected"):
        st.session_state["net_selected"] = clicked
        st.rerun()
    shown_cats = sorted({v.get("category_name") or "" for v in nodes.values()} - {""})
    st.markdown(f"<div class='anv-chips' style='margin:.4rem 0 .2rem'>{_legend(shown_cats, theme_name)}</div>", unsafe_allow_html=True)
    st.caption(t("network.how"))
    image_colours = {k: tokens.category_colour(v.get("category_name"), "Warm Ivory") for k, v in nodes.items()}
    legend = {i18n.category(c): tokens.category_colour(c, "Warm Ivory") for c in shown_cats}
    focus_name = nodes_all[focus]["canonical_name"] if focus in nodes_all else None
    charts.downloads(lambda fmt: figures.network_image(
        nodes, edges, colours=image_colours, mode=mode, legend_labels=legend,
        title=t("network.image.title." + mode) + (f" — {focus_name}" if focus_name else ""),
        subtitle=t("network.image.sub", nodes=i18n.num(len(nodes)), edges=i18n.num(len(edges))),
        note=t("chart.note", scope=t("page.network.title")), hidden_note=t("network.image.hidden"), fmt=fmt), f"anvaya_network_{mode}", "net_img")
    selected = st.session_state.get("net_selected") or focus
    if selected in nodes_all:
        _details(selected, nodes_all, edges_all if not chosen else edges, mode)
    else:
        st.markdown(f"<div class='anv-muted' style='padding:.6rem 0'>{html.escape(t('network.pick'))}</div>", unsafe_allow_html=True)

    strength = network.degree(nodes, edges, weighted=(mode == "together"))
    ranked = sorted(nodes, key=lambda k: (-strength[k], nodes[k]["canonical_name"]))[:20]
    keys = list(dict.fromkeys(nodes[k].get("category_name") or "Other" for k in ranked))
    measure = t("network.col.together") if mode == "together" else t("network.links_count")
    charts.show(figures.Chart("barh", [{"entity": nodes[k]["canonical_name"], "key": nodes[k].get("category_name") or "Other",
                                         "category": i18n.category(nodes[k].get("category_name")), "links": strength[k]} for k in ranked],
                              x="links", y="entity", colour_field="key", by_category=True,
                              colours=charts.category_colours(keys), labels=charts.category_labels(keys),
                              title=t("network.chart.top", count=i18n.num(len(ranked))), subtitle=t("network.chart.top.sub." + mode),
                              x_title=measure, y_title="", note=t("chart.note", scope=t("page.network.title"))),
                "net_top", file_name=f"anvaya_most_connected_{mode}", heading=t("network.chart.top", count=i18n.num(len(ranked))))

    with st.expander(t("network.table")):
        names = {k: v["canonical_name"] for k, v in nodes.items()}
        frame = pd.DataFrame([{"source": names[e["source"]], "target": names[e["target"]],
                               "weight": e.get("weight", 1), "type": e.get("type") or ""} for e in edges])
        frame = frame.sort_values(["weight", "source"], ascending=[False, True])
        st.dataframe(frame, hide_index=True, width="stretch",
                     column_config={"source": st.column_config.TextColumn(t("network.col.source")),
                                    "target": st.column_config.TextColumn(t("network.col.target")),
                                    "weight": st.column_config.NumberColumn(t("network.col.together"), format="%d"),
                                    "type": st.column_config.TextColumn(t("network.col.type"))})
        nodes_csv, edges_csv = network.to_csv(nodes, edges)
        d1, d2, d3 = st.columns(3)
        d1.download_button(t("network.dl.gexf"), network.to_gexf(nodes, edges, mode), file_name=f"anvaya_network_{mode}.gexf",
                           mime="application/gexf+xml", width="stretch", key="net_dl_gexf")
        d2.download_button(t("network.dl.nodes"), nodes_csv, file_name=f"anvaya_nodes_{mode}.csv", mime="text/csv", width="stretch", key="net_dl_n")
        d3.download_button(t("network.dl.edges"), edges_csv, file_name=f"anvaya_edges_{mode}.csv", mime="text/csv", width="stretch", key="net_dl_e")
        st.caption(t("network.dl.note"))
