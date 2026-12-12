"""Layers tab: import vector data, describe its source and licence, style it, order it, link its features to places."""
from __future__ import annotations

import html
import json
import re
import unicodedata

import pandas as pd
import streamlit as st

from database import db
from modules import geo_export, geo_import, layers as layer_store
from ui import raster_view
from utils import i18n

PALETTE = ["#5B5F8C", "#3F6C86", "#8C4A6B", "#5E7F3A", "#8A6B12", "#A0522D", "#3E7A72", "#6E6A5E"]


# precomposed nukta letters (U+09DC, U+09DD, U+09DF) and their decomposed forms, which ANVAYA uses everywhere
_NUKTA = ((chr(0x09DF), chr(0x09AF) + chr(0x09BC)), (chr(0x09DC), chr(0x09A1) + chr(0x09BC)), (chr(0x09DD), chr(0x09A2) + chr(0x09BC)))


def _norm(name: str) -> str:
    """For suggesting links: case, spaces, nukta forms and punctuation ignored."""
    s = unicodedata.normalize("NFC", name or "").casefold()
    for single, pair in _NUKTA:
        s = s.replace(single, pair)
    return re.sub(r"[\s\-_.,'’()]+", "", s)


def suggest_links(feats: list[dict], places: dict[str, dict]) -> dict[int, str]:
    """feature_id -> entity_id where a feature's name (or a name-like property) equals a place's name or alias.
    Only unlinked features; a name matching several places is left alone."""
    index: dict[str, set] = {}
    for eid, p in places.items():
        for n in [p["canonical_name"]] + re.split(r"[;,|\n]+", p.get("alt_names") or "") + [p.get("transliteration") or ""]:
            if n and n.strip():
                index.setdefault(_norm(n), set()).add(eid)
    out = {}
    for f in feats:
        if f.get("entity_id"):
            continue
        names = [f.get("name") or ""] + [str(v) for k, v in (f.get("properties") or {}).items()
                                          if isinstance(v, str) and re.search(r"name|label|title|toponym", str(k), re.I)]
        hits = set()
        for n in names:
            hits |= index.get(_norm(n), set()) if n else set()
        if len(hits) == 1:
            out[f["feature_id"]] = next(iter(hits))
    return out


def _import_form():
    t = i18n.t
    st.markdown(f"**{t('ly.import')}**")
    st.caption(t("ly.import.help"))
    up = st.file_uploader(t("ly.file"), type=list(geo_import.EXTENSIONS), key="ly_upload")
    if not up:
        return
    cache_key = f"ly_parsed_{up.name}_{up.size}"
    if cache_key not in st.session_state:
        try:
            st.session_state[cache_key] = geo_import.read(up.getvalue(), up.name)
        except geo_import.ImportProblem as exc:
            st.error(str(exc))
            return
    feats = st.session_state[cache_key]
    kinds: dict[str, int] = {}
    for f in feats:
        kinds[f["geometry"]["type"]] = kinds.get(f["geometry"]["type"], 0) + 1
    st.success(t("ly.parsed", count=i18n.num(len(feats)), kinds=", ".join(f"{k} {i18n.num(v)}" for k, v in sorted(kinds.items()))))
    if len(feats) > layer_store.MAX_FEATURES:
        st.error(t("ly.too_many", limit=i18n.num(layer_store.MAX_FEATURES)))
        return
    with st.form("ly_import_form"):
        c1, c2 = st.columns(2)
        name = c1.text_input(t("ly.name"), value=up.name.rsplit(".", 1)[0])
        time = c2.radio(t("ly.time"), ["present", "historical"], horizontal=True, format_func=lambda k: t("ly.time." + k))
        p1, p2 = st.columns(2)
        start = p1.text_input(t("ly.period_start"), placeholder="1850")
        end = p2.text_input(t("ly.period_end"), placeholder="1900")
        source = st.text_input(t("ly.source"), placeholder=t("ly.source.placeholder"))
        l1, l2 = st.columns(2)
        licence = l1.text_input(t("ly.licence"), placeholder="CC BY 4.0, ODbL 1.0, public domain …")
        attribution = l2.text_input(t("ly.attribution"), placeholder="© OpenStreetMap contributors")
        description = st.text_area(t("ly.description"), height=80)
        colour = st.color_picker(t("ly.colour"), PALETTE[st.session_state.get("ly_n_layers", 0) % len(PALETTE)])
        if st.form_submit_button(t("ly.add"), type="primary"):
            if time == "historical" and not (start or end):
                st.error(t("ly.period_needed"))
                return
            try:
                with db.get_connection() as conn:
                    lid = layer_store.create_layer(conn, name, source="file", source_detail=f"{up.name}" + (f" · {source}" if source else ""),
                                                   licence=licence, attribution=attribution, description=description,
                                                   period_start=start if time == "historical" else "",
                                                   period_end=end if time == "historical" else "", style={"colour": colour})
                    n = layer_store.add_features(conn, lid, feats)
                st.session_state.pop(cache_key, None)
                st.session_state["spatial_flash"] = t("ly.added", name=name, count=i18n.num(n))
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))


def _layer_card(l, places):
    t = i18n.t
    lid = l["layer_id"]
    period = " – ".join(x for x in (l.get("period_start"), l.get("period_end")) if x)
    badge = t("ly.time.historical") + f" ({period})" if period else (t("dm.note.tip") if l["kind"] == "notes" else t("ly.time.present"))
    count = i18n.tr("raster") if l["kind"] == "image" else t('ly.count', count=i18n.num(l['features']), linked=i18n.num(l['linked']))
    with st.expander(f"{l['name']} · {badge} · {count}"):
        if not l.get("licence") and l["kind"] != "notes":
            st.warning(t("ly.no_licence"))
        st.caption(" · ".join(x for x in (l.get("source_detail"), l.get("licence"), l.get("attribution")) if x) or "—")
        s1, s2, s3, s4, s5 = st.columns([1, 1, 2, 1, 1], vertical_alignment="bottom")
        visible = s1.toggle(t("ly.visible"), value=bool(l["style"].get("visible", True)), key=f"ly_vis_{lid}")
        if l["kind"] == "image":                 # colour and opacity of a raster are set in its own panel below
            colour, opacity = l["style"].get("colour"), float(l["style"].get("opacity", 0.55))
        else:
            colour = s2.color_picker(t("ly.colour"), l["style"].get("colour", PALETTE[0]), key=f"ly_col_{lid}")
            opacity = s3.slider(t("ly.opacity"), 0.1, 1.0, float(l["style"].get("opacity", 0.55)), 0.05, key=f"ly_op_{lid}")
        if (visible, colour, round(opacity, 2)) != (l["style"].get("visible", True), l["style"].get("colour"),
                                                    round(float(l["style"].get("opacity", 0.55)), 2)):
            with db.get_connection() as conn:
                layer_store.update_layer(conn, lid, style={"visible": visible, "colour": colour, "opacity": opacity})
            st.rerun()
        if s4.button("↑", key=f"ly_up_{lid}", help=t("ly.up")):
            with db.get_connection() as conn:
                layer_store.move_layer(conn, lid, -1)
            st.rerun()
        if s5.button("↓", key=f"ly_down_{lid}", help=t("ly.down")):
            with db.get_connection() as conn:
                layer_store.move_layer(conn, lid, 1)
            st.rerun()

        if l["kind"] == "image":
            raster_view.style_panel(l)
            feats = []
        else:
            with db.get_connection() as conn:
                feats = layer_store.features(conn, lid)
        fields = layer_store.numeric_fields(feats)
        if fields:
            v1, v2 = st.columns([2, 3], vertical_alignment="bottom")
            current = l["style"].get("colour_by") or ""
            pick = v1.selectbox(i18n.tr("Colour by value"), [""] + fields, index=([""] + fields).index(current) if current in fields else 0,
                                key=f"ly_by_{lid}", format_func=lambda k: i18n.tr("One colour") if not k else (i18n.tr("Height (Z)") if k == "z" else k),
                                help=i18n.tr("Light for low values, dark for high ones."))
            if pick != current:
                with db.get_connection() as conn:
                    layer_store.update_layer(conn, lid, style={"colour_by": pick or None})
                st.rerun()
            if any(f["geometry"]["type"] in ("Point", "MultiPoint") for f in feats):
                if v2.button(i18n.tr("Make a surface (TIN) from these points"), key=f"ly_tin_{lid}", disabled=not pick,
                             help=i18n.tr("Triangulates the points (Delaunay) into a new layer, using the value chosen on the left as height.")):
                    try:
                        with db.get_connection() as conn:
                            new = layer_store.tin_from_points(conn, lid, pick)
                            n = conn.execute("SELECT COUNT(*) FROM layer_features WHERE layer_id = ?", (new,)).fetchone()[0]
                        st.session_state["spatial_flash"] = i18n.tr("Added a surface of {count} triangles as a new layer.", count=n)
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        if l["kind"] == "vector":
            _link_table(lid, feats, places)
            linked = sum(1 for f in feats if f["entity_id"])
            if linked and st.button(i18n.tr("Offer linked features as locations ({count})", count=linked), key=f"ly_offer_{lid}",
                                    help=i18n.tr("Each linked feature becomes a candidate location of its place, to approve in Review locations.")):
                with db.get_connection() as conn:
                    n = layer_store.offer_as_locations(conn, lid)
                st.session_state["spatial_flash"] = i18n.tr("{count} new candidate locations are waiting in Review locations.", count=n)
                st.rerun()
        with st.popover(t("ly.edit"), icon=":material/edit:"):
            with st.form(f"ly_edit_{lid}"):
                name = st.text_input(t("ly.name"), value=l["name"])
                p1, p2 = st.columns(2)
                start = p1.text_input(t("ly.period_start"), value=l.get("period_start") or "")
                end = p2.text_input(t("ly.period_end"), value=l.get("period_end") or "")
                licence = st.text_input(t("ly.licence"), value=l.get("licence") or "")
                attribution = st.text_input(t("ly.attribution"), value=l.get("attribution") or "")
                description = st.text_area(t("ly.description"), value=l.get("description") or "")
                if st.form_submit_button(t("common.save"), type="primary"):
                    with db.get_connection() as conn:
                        layer_store.update_layer(conn, lid, name=name, period_start=start, period_end=end, licence=licence,
                                                 attribution=attribution, description=description)
                    st.rerun()
        d0, d1, d2 = st.columns([2, 1, 1], vertical_alignment="bottom")
        if l["kind"] == "image":
            from modules import rasters
            meta = l["style"].get("raster") or {}
            with db.get_connection() as conn:
                original = rasters.media_dir(conn) / meta.get("file", "")
            if meta.get("file") and original.exists():
                d1.download_button(t("ly.download"), data=original.read_bytes, file_name=original.name.split("_", 1)[-1],
                                   key=f"ly_dl_{lid}", width="stretch", on_click="ignore")
            if d2.button(t("ly.trash"), key=f"ly_trash_{lid}", width="stretch", icon=":material/delete:"):
                with db.get_connection() as conn:
                    layer_store.trash_layer(conn, lid)
                st.session_state["spatial_flash"] = t("ly.trashed", name=l["name"])
                st.rerun()
            return
        fmt = d0.selectbox(i18n.tr("Format"), list(geo_export.FORMATS), key=f"ly_fmt_{lid}", format_func=lambda k: geo_export.FORMATS[k][0])

        def _make(lid=lid, fmt=fmt, name=l["name"]):
            with db.get_connection() as conn:
                fc = layer_store.feature_collection(conn, lid)
            feats = [{"type": "Feature", "geometry": f["geometry"],
                      "properties": {k: v for k, v in f["properties"].items() if not k.startswith("_") and k != "layer_id"}} for f in fc["features"]]
            return geo_export.write(fmt, feats, f"anvaya_layer_{lid}")[0]
        d1.download_button(t("ly.download"), data=_make, file_name=f"anvaya_layer_{lid}.{geo_export.FORMATS[fmt][1]}",
                           mime=geo_export.FORMATS[fmt][2], key=f"ly_dl_{lid}", width="stretch", on_click="ignore", disabled=not l["features"])
        if d2.button(t("ly.trash"), key=f"ly_trash_{lid}", width="stretch", icon=":material/delete:"):
            with db.get_connection() as conn:
                layer_store.trash_layer(conn, lid)
            st.session_state["spatial_flash"] = t("ly.trashed", name=l["name"])
            st.rerun()


def _link_table(lid, feats, places):
    t = i18n.t
    names = {eid: p["canonical_name"] for eid, p in places.items()}
    label_of = {eid: f"{n} [{eid}]" for eid, n in names.items()}
    back = {v: k for k, v in label_of.items()}
    sug_key = f"ly_sug_{lid}"
    suggested = st.session_state.get(sug_key, {})
    show = feats[:500]
    frame = pd.DataFrame([{"feature_id": f["feature_id"], "name": f["name"] or "", "type": f["geometry"]["type"],
                           "period": " – ".join(x for x in (f["valid_from"], f["valid_to"]) if x),
                           "place": label_of.get(f["entity_id"] or suggested.get(f["feature_id"]), ""),
                           "suggested": f["feature_id"] in suggested} for f in show])
    st.markdown(f"**{t('ly.links')}**")
    st.caption(t("ly.links.help"))
    if st.button(t("ly.suggest"), key=f"ly_suggest_{lid}", icon=":material/auto_fix_high:"):
        st.session_state[sug_key] = suggest_links(feats, places)
        st.session_state[f"ly_sug_n_{lid}"] = len(st.session_state[sug_key])
        st.rerun()
    if f"ly_sug_n_{lid}" in st.session_state:
        st.caption(t("ly.suggested", count=i18n.num(st.session_state[f"ly_sug_n_{lid}"])))
    edited = st.data_editor(frame, hide_index=True, width="stretch", key=f"ly_table_{lid}", height=min(40 + 35 * len(frame), 380),
                            disabled=["feature_id", "name", "type", "period", "suggested"],
                            column_order=["name", "type", "period", "place", "suggested"],
                            column_config={"name": st.column_config.TextColumn(t("ent.col.name")),
                                           "type": st.column_config.TextColumn(t("ly.col.type"), width="small"),
                                           "period": st.column_config.TextColumn(t("ly.col.period"), width="small"),
                                           "place": st.column_config.SelectboxColumn(t("ly.col.place"), options=[""] + sorted(label_of.values())),
                                           "suggested": st.column_config.CheckboxColumn(t("ly.col.suggested"), width="small")})
    if len(feats) > len(show):
        st.caption(t("ly.first_only", shown=i18n.num(len(show)), total=i18n.num(len(feats))))
    current = {f["feature_id"]: f["entity_id"] for f in show}
    changes = [(fid, back.get(p) if p else None) for fid, p in zip(edited["feature_id"], edited["place"])
               if (back.get(p) if p else None) != current.get(fid)]
    if st.button(t("ly.apply_links", count=i18n.num(len(changes))), key=f"ly_apply_{lid}", type="primary", disabled=not changes):
        with db.get_connection() as conn:
            for fid, eid in changes:
                layer_store.link_feature(conn, int(fid), eid)
        st.session_state.pop(sug_key, None)
        st.session_state.pop(f"ly_sug_n_{lid}", None)
        st.session_state["spatial_flash"] = t("ly.linked", count=i18n.num(len(changes)))
        st.rerun()


def render(place_rows: list[dict]) -> None:
    t = i18n.t
    st.caption(t("ly.about"))
    with db.get_connection() as conn:
        all_layers = layer_store.list_layers(conn)
        ids = [r["entity_id"] for r in place_rows]
        extra = {r["entity_id"]: dict(r) for r in conn.execute(
            f"SELECT entity_id, alt_names, transliteration FROM entities WHERE entity_id IN ({', '.join('?' for _ in ids) or 'NULL'})", ids)}
    places = {r["entity_id"]: {**r, **extra.get(r["entity_id"], {})} for r in place_rows}
    st.session_state["ly_n_layers"] = len(all_layers)
    if not all_layers:
        st.info(t("ly.none"))
    for l in all_layers:
        _layer_card(l, places)
    st.divider()
    from ui import gazetteer_view
    gazetteer_view.online_sources(place_rows)
    _import_form()
    st.divider()
    raster_view.import_form()
    st.caption(t("dm.boundary.caution"))


def trash_section() -> bool:
    """Deleted layers in Trash and Recovery. Returns True if anything was shown."""
    t = i18n.t
    with db.get_connection() as conn:
        gone = layer_store.list_layers(conn, only_deleted=True)
    if not gone:
        return False
    st.subheader(t("ly.trash.title"))
    for l in gone:
        with st.container(border=True):
            st.markdown(f"**{html.escape(l['name'])}** · {t('ly.count', count=i18n.num(l['features']), linked=i18n.num(l['linked']))}")
            st.caption(t("ly.deleted_at", when=l["deleted_at"]))
            a, b = st.columns(2)
            if a.button(t("ly.restore"), key=f"restore_layer_{l['layer_id']}", type="primary"):
                with db.get_connection() as conn:
                    layer_store.restore_layer(conn, l["layer_id"])
                st.rerun()
            ok = b.checkbox(t("ly.purge.confirm"), key=f"confirm_purge_layer_{l['layer_id']}")
            if b.button(t("ly.purge"), key=f"purge_layer_{l['layer_id']}", disabled=not ok):
                backup = db.create_safe_backup()
                with db.get_connection() as conn:
                    layer_store.delete_layer_permanently(conn, l["layer_id"])
                st.session_state["textencode_latest_backup"] = backup
                st.rerun()
    return True
