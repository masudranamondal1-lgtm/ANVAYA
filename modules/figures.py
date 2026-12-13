"""Chart, map and network images (PNG, JPEG) for download and publication.

One Chart description is drawn twice: interactively on screen (Altair, in ui/charts.py) and as an image here
(matplotlib). Images use the "ANVAYA Chart" font (Inter + Noto Serif Bengali merged), so Bengali conjuncts,
vowel signs and spaces come out as on screen; matplotlib 3.11 or later shapes complex scripts (libraqm).
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent.parent / "static" / "fonts"
FONT = "ANVAYA Chart"
INK, MUTED, RULE, ACCENT = "#24211C", "#6B6559", "#DDD6C8", "#2F6B55"
FORMATS = {"png": "image/png", "jpeg": "image/jpeg", "svg": "image/svg+xml", "pdf": "application/pdf"}
KINDS = ("barh", "bar", "stacked_barh", "stacked_bar", "strip", "line", "heat", "scatter")
_ready = False


@dataclass
class Chart:
    """What to draw. rows: list of dicts; x/y: field names; colour_field: series or category field."""
    kind: str
    rows: list
    x: str
    y: str
    colour_field: str | None = None
    colours: dict = field(default_factory=dict)      # value of colour_field -> hex
    labels: dict = field(default_factory=dict)       # value of colour_field -> display label
    title: str = ""
    subtitle: str = ""
    x_title: str | None = None
    y_title: str | None = None
    note: str = ""                                   # source line under the image
    order: list | None = None                        # category order on the label axis
    colour: str = ACCENT                             # single-series colour
    x_max: float | None = None                       # fixed scale end (strip charts: text length)
    value: str | None = None                         # heat maps: the field holding the cell value
    by_category: bool = False                        # colour_field holds entity categories (screen colours follow the theme)

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(self.kind)


def available() -> bool:
    """matplotlib is installed (it draws the images; the app works without it, minus image downloads)."""
    import importlib.util
    return importlib.util.find_spec("matplotlib") is not None


def shaping_ok() -> bool:
    """True when matplotlib shapes complex scripts (3.11+); older versions break Bengali conjuncts."""
    if not available():
        return False
    import matplotlib
    try:
        major, minor = (int(p) for p in matplotlib.__version__.split(".")[:2])
    except ValueError:
        return False
    return (major, minor) >= (3, 11)


def _setup():
    global _ready
    import logging
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    import matplotlib
    matplotlib.use("Agg", force=False)
    from matplotlib import font_manager, rcParams
    if not _ready:
        for name in ("anvaya-chart-400.ttf", "anvaya-chart-600.ttf"):
            path = FONT_DIR / name
            if path.exists():
                font_manager.fontManager.addfont(str(path))
        _ready = True
    rcParams.update({"font.family": [FONT, "DejaVu Sans"], "font.size": 10, "axes.edgecolor": RULE, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": INK, "axes.titlesize": 13, "axes.titleweight": "semibold",
                     "axes.spines.top": False, "axes.spines.right": False, "svg.fonttype": "path"})
    from matplotlib import pyplot as plt
    return plt


def _finish(fig, ax, chart_title, subtitle, note, fmt: str, dpi: int) -> bytes:
    """Title block and footer at fixed sizes (in inches), so they never overlap whatever the figure height."""
    w, h = fig.get_size_inches()
    head = (0.55 if chart_title else 0.15) + (0.3 if subtitle else 0)
    if chart_title:
        fig.text(0.12 / w, 1 - 0.18 / h, chart_title, ha="left", va="top", fontsize=14, fontweight="semibold", color=INK)
    if subtitle:
        fig.text(0.12 / w, 1 - 0.55 / h, subtitle, ha="left", va="top", fontsize=9.5, color=MUTED)
    footer = note or f"ANVAYA · {date.today().isoformat()}"
    fig.text(0.12 / w, 0.08 / h, footer, ha="left", va="bottom", fontsize=8, color=MUTED)
    fig.tight_layout(rect=(0, 0.35 / h, 1, 1 - head / h))
    return save(fig, fmt, dpi)


def save(fig, fmt: str = "png", dpi: int = 200) -> bytes:
    from matplotlib import pyplot as plt
    if fmt not in FORMATS:
        raise ValueError(fmt)
    buf = io.BytesIO()
    if fmt in ("svg", "pdf"):                     # vector: text as shapes, so Bengali shaping survives in any viewer
        with plt.rc_context({"svg.fonttype": "path", "pdf.fonttype": 42}):
            fig.savefig(buf, format=fmt, dpi=dpi, facecolor="white")
        plt.close(fig)
        return buf.getvalue()
    fig.savefig(buf, format="png", dpi=dpi, facecolor="white")
    plt.close(fig)
    data = buf.getvalue()
    if fmt == "jpeg":
        from PIL import Image
        out = io.BytesIO()
        Image.open(io.BytesIO(data)).convert("RGB").save(out, format="JPEG", quality=92, optimize=True, dpi=(dpi, dpi))
        data = out.getvalue()
    return data


def _label(chart: Chart, value):
    return chart.labels.get(value, value)


PALETTE = ["#2F6B55", "#B5532D", "#3E5C9A", "#8A5A9E", "#B08A1E", "#2A7F8E", "#9C3B52", "#6B6559"]


def _render_extra(chart: Chart, fmt: str, dpi: int) -> bytes:
    """Line charts (trends), heat maps (matrices) and scatter plots (maps of similarity)."""
    plt = _setup()
    rows = chart.rows
    series = list(dict.fromkeys(r[chart.colour_field] for r in rows)) if chart.colour_field else []
    colour = lambda s: chart.colours.get(s) or PALETTE[series.index(s) % len(PALETTE)]
    if chart.kind == "heat":
        xs = chart.order or list(dict.fromkeys(r[chart.x] for r in rows))
        ys = list(dict.fromkeys(r[chart.y] for r in rows))
        grid = [[0.0] * len(xs) for _ in ys]
        for r in rows:
            grid[ys.index(r[chart.y])][xs.index(r[chart.x])] = r[chart.value]
        side = max(len(xs), len(ys))
        fig, ax = plt.subplots(figsize=(9, min(11, max(5.0, 0.38 * len(ys) + 2.6))))
        im = ax.imshow(grid, cmap="YlGn", aspect="auto")
        ax.set_xticks(range(len(xs)), [str(x) for x in xs], rotation=60, ha="right", fontsize=8.5)
        ax.set_yticks(range(len(ys)), [str(y) for y in ys], fontsize=8.5)
        if side <= 16:
            top = max(max(r) for r in grid) or 1
            for i, row in enumerate(grid):
                for j, v in enumerate(row):
                    if v:
                        ax.text(j, i, _num(v), ha="center", va="center", fontsize=8, color="white" if v > top * 0.6 else INK)
        fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
        for s in ax.spines.values():
            s.set_visible(False)
    else:
        fig, ax = plt.subplots(figsize=(9, 5.2))
        ax.grid(color=RULE, linewidth=0.6)
        ax.set_axisbelow(True)
        cats = chart.order or list(dict.fromkeys(r[chart.x] for r in rows)) if chart.kind == "line" else None
        for s in (series or [None]):
            pts = [r for r in rows if s is None or r[chart.colour_field] == s]
            kw = dict(color=colour(s) if s is not None else chart.colour, label=_label(chart, s) if s is not None else None)
            if chart.kind == "line":
                by = {r[chart.x]: r[chart.y] for r in pts}
                ax.plot(range(len(cats)), [by.get(c, 0) for c in cats], marker="o", markersize=4, linewidth=1.8, **kw)
            else:
                ax.scatter([r[chart.x] for r in pts], [r[chart.y] for r in pts], s=34, alpha=0.85, **kw)
        if chart.kind == "line":
            _x_categories(ax, cats)
        if series:
            _legend(ax, len(series))
    if chart.x_title is not None:
        ax.set_xlabel(chart.x_title)
    if chart.y_title is not None:
        ax.set_ylabel(chart.y_title)
    ax.tick_params(length=0)
    return _finish(fig, ax, chart.title, chart.subtitle, chart.note, fmt, dpi)


def word_cloud(pairs, *, title: str = "", subtitle: str = "", note: str = "", fmt: str = "png", dpi: int = 200, limit: int = 70) -> bytes:
    """Words sized by frequency, placed on a spiral so none overlap. pairs: (word, count), most frequent first."""
    import math
    plt = _setup()
    pairs = [(w, n) for w, n in pairs if n > 0][:limit]
    fig, ax = plt.subplots(figsize=(9, 6))
    W, H = 900, 600
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    top = pairs[0][1] if pairs else 1
    placed: list[tuple[float, float, float, float]] = []
    for i, (word, n) in enumerate(pairs):
        size = 11 + 40 * math.sqrt(n / top)
        text = ax.text(W / 2, H / 2, word, fontsize=size, ha="center", va="center", color=PALETTE[i % len(PALETTE)],
                       fontweight="semibold" if i < 8 else "normal")
        for step in range(900):
            r = 3.2 * math.sqrt(step) * 3.0
            ang = step * 0.55
            x, y = W / 2 + r * 1.35 * math.cos(ang), H / 2 + r * math.sin(ang)
            text.set_position((x, y))
            b = text.get_window_extent(renderer).transformed(ax.transData.inverted())
            box = (min(b.x0, b.x1) - 3, min(b.y0, b.y1) - 3, max(b.x0, b.x1) + 3, max(b.y0, b.y1) + 3)
            if box[0] < 0 or box[2] > W or box[1] < 0 or box[3] > H:
                continue
            if all(box[2] < p[0] or box[0] > p[2] or box[3] < p[1] or box[1] > p[3] for p in placed):
                placed.append(box)
                break
        else:
            text.remove()
    return _finish(fig, ax, title, subtitle, note, fmt, dpi)


def render(chart: Chart, fmt: str = "png", dpi: int = 200) -> bytes:
    if chart.kind in ("line", "heat", "scatter"):
        return _render_extra(chart, fmt, dpi)
    plt = _setup()
    rows = chart.rows
    if chart.kind in ("barh", "stacked_barh", "strip"):
        cats = chart.order or list(dict.fromkeys(r[chart.y] for r in rows))
        per_row = 0.42 if chart.kind == "strip" else 0.36
        height = max(3.4, per_row * len(cats) + 2.4)            # rows + title block, axis and footer
    else:
        cats = chart.order or list(dict.fromkeys(r[chart.x] for r in rows))
        height = 5.0
    fig, ax = plt.subplots(figsize=(9, height))
    ax.grid(axis="x" if chart.kind in ("barh", "stacked_barh", "strip") else "y", color=RULE, linewidth=0.6)
    ax.set_axisbelow(True)
    series = list(dict.fromkeys(r[chart.colour_field] for r in rows)) if chart.colour_field else []

    if chart.kind == "barh":
        values = {r[chart.y]: r[chart.x] for r in rows}
        colours = [chart.colours.get(rows_by(rows, chart.y, c).get(chart.colour_field), chart.colour) if chart.colour_field else chart.colour
                   for c in cats]
        y = range(len(cats))
        ax.barh(list(y), [values.get(c, 0) for c in cats], color=colours, height=0.66)
        ax.set_yticks(list(y), [str(c) for c in cats])
        ax.invert_yaxis()
        top = max([values.get(c, 0) for c in cats] + [0])
        for i, c in enumerate(cats):
            ax.text(values.get(c, 0) + top * 0.01, i, _num(values.get(c, 0)), va="center", fontsize=8.5, color=MUTED)
    elif chart.kind == "bar":
        values = {r[chart.x]: r[chart.y] for r in rows}
        ax.bar(range(len(cats)), [values.get(c, 0) for c in cats], color=chart.colour, width=0.8)
        _x_categories(ax, cats)
    elif chart.kind in ("stacked_barh", "stacked_bar"):
        horizontal = chart.kind == "stacked_barh"
        axis_field, value_field = (chart.y, chart.x) if horizontal else (chart.x, chart.y)
        base = [0.0] * len(cats)
        for s in series:
            vals = [sum(r[value_field] for r in rows if r[axis_field] == c and r[chart.colour_field] == s) for c in cats]
            kw = {"color": chart.colours.get(s, chart.colour), "label": _label(chart, s)}
            if horizontal:
                ax.barh(range(len(cats)), vals, left=base, height=0.66, **kw)
            else:
                ax.bar(range(len(cats)), vals, bottom=base, width=0.8, **kw)
            base = [a + b for a, b in zip(base, vals)]
        if horizontal:
            ax.set_yticks(range(len(cats)), [str(c) for c in cats])
            ax.invert_yaxis()
        else:
            _x_categories(ax, cats)
        _legend(ax, len(series))
    elif chart.kind == "strip":
        index = {c: i for i, c in enumerate(cats)}
        for s in (series or [None]):
            pts = [r for r in rows if (s is None or r[chart.colour_field] == s) and r[chart.y] in index]
            ax.scatter([r[chart.x] for r in pts], [index[r[chart.y]] for r in pts], marker="|", s=160, linewidths=1.4,
                       color=chart.colours.get(s, chart.colour) if s is not None else chart.colour,
                       label=_label(chart, s) if s is not None else None)
        ax.set_yticks(range(len(cats)), [str(c) for c in cats])
        ax.set_ylim(len(cats) - 0.5, -0.5)
        if chart.x_max:
            ax.set_xlim(0, chart.x_max)
        if series:
            _legend(ax, len(series))
    from matplotlib.ticker import MaxNLocator
    value_axis = ax.xaxis if chart.kind in ("barh", "stacked_barh", "strip") else ax.yaxis
    if all(float(r.get(chart.x if chart.kind in ("barh", "stacked_barh", "strip") else chart.y, 0)).is_integer() for r in rows):
        value_axis.set_major_locator(MaxNLocator(integer=True))
    if chart.x_title is not None:
        ax.set_xlabel(chart.x_title)
    if chart.y_title is not None:
        ax.set_ylabel(chart.y_title)
    ax.tick_params(length=0)
    return _finish(fig, ax, chart.title, chart.subtitle, chart.note, fmt, dpi)


def rows_by(rows, key, value) -> dict:
    return next((r for r in rows if r[key] == value), {})


def _num(v) -> str:
    return f"{v:,.0f}" if isinstance(v, (int, float)) and float(v).is_integer() else f"{v:,.2f}"


def _x_categories(ax, cats):
    ax.set_xticks(range(len(cats)), [str(c) for c in cats])
    if len(cats) > 8 or max((len(str(c)) for c in cats), default=0) > 8:
        for label in ax.get_xticklabels():
            label.set_rotation(40)
            label.set_ha("right")


def _legend(ax, n):
    """Above the plot, at the right, so it never meets the axis title."""
    ax.legend(frameon=False, fontsize=9, loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=min(n, 6),
              handlelength=1.2, columnspacing=1.4, borderaxespad=0.2)


# ------------------------------------------------------------------ maps

def _flatten(coords):
    if coords and isinstance(coords[0], (int, float)):
        yield coords
    else:
        for c in coords or []:
            yield from _flatten(c)


def map_image(features: list[dict], *, title: str = "", subtitle: str = "", note: str = "", legend_labels: dict | None = None,
              label_limit: int = 40, context: list[dict] | None = None, path: list | None = None, path_label: str = "",
              uncertain_label: str = "Location not certain", fmt: str = "png", dpi: int = 200, rasters: list[dict] | None = None,
              page: tuple[float, float] | None = None, inset: list[dict] | None = None, graticule: bool = True,
              legend: bool = True, scale_bar: bool = True, north_arrow: bool = True) -> bytes:
    """features: {name, category, colour, geometry (GeoJSON), mentions}. Lines and areas as drawn shapes, points sized by
    mentions; names for the most mentioned places; degree ticks, a scale bar and a north arrow. No base map tiles."""
    plt = _setup()
    from matplotlib.patches import Polygon as MplPolygon, FancyArrow
    xs, ys = [], []
    for f in features or context or []:          # the view fits the places; context layers are clipped to it
        for lon, lat, *_ in _flatten((f.get("geometry") or {}).get("coordinates")):
            xs.append(lon)
            ys.append(lat)
    if not xs:
        for r in rasters or []:                  # only rasters: fit them
            w_, s_, e_, n_ = r["bounds"]
            xs += [w_, e_]
            ys += [s_, n_]
    if not xs:
        raise ValueError("no located features")
    pad_x = max((max(xs) - min(xs)) * 0.08, 0.03)
    pad_y = max((max(ys) - min(ys)) * 0.08, 0.03)
    x0, x1, y0, y1 = min(xs) - pad_x, max(xs) + pad_x, min(ys) - pad_y, max(ys) + pad_y
    aspect = 1 / max(math.cos(math.radians((y0 + y1) / 2)), 0.2)
    span_ratio = (y1 - y0) * aspect / max(x1 - x0, 1e-6)
    if page:                     # a fixed paper size: widen the view to fill the frame
        width, height = page
        frame = (height - 1.6) / max(width - 0.6, 1)
        if span_ratio < frame:
            extra = ((x1 - x0) * frame / aspect - (y1 - y0)) / 2
            y0, y1 = y0 - extra, y1 + extra
        else:
            extra = ((y1 - y0) * aspect / frame - (x1 - x0)) / 2
            x0, x1 = x0 - extra, x1 + extra
    elif span_ratio > 1:          # taller than wide: fix the height, size the width to the places
        height = 10.0
        width = min(max(height / span_ratio + 1.6, 6.0), 12.0)
    else:
        width = 10.0
        height = min(max(width * span_ratio + 1.6, 5.0), 12.0)
    fig, ax = plt.subplots(figsize=(width, height))
    for r in rasters or []:                      # rasters at the bottom, in longitude/latitude
        try:
            from PIL import Image
            img = Image.open(r["png"]).convert("RGBA")
            w_, s_, e_, n_ = r["bounds"]
            ax.imshow(img, extent=(w_, e_, s_, n_), alpha=float(r.get("alpha", 0.8)), zorder=0.1, interpolation="nearest", aspect="auto")
        except (OSError, KeyError, ValueError):
            continue
    ax.set_facecolor("#FBF9F4")
    top_mentions = max([f.get("mentions") or 0 for f in features] + [1])
    for c in context or []:                      # researcher's layers, beneath the places, unlabelled
        g, colour, alpha = c.get("geometry") or {}, c.get("colour") or "#5B5F8C", float(c.get("alpha", 0.55))
        kind = g.get("type")
        if kind in ("Polygon", "MultiPolygon"):
            for poly in ([g["coordinates"]] if kind == "Polygon" else g["coordinates"]):
                if poly and len(poly[0]) >= 3:
                    ax.add_patch(MplPolygon([(p[0], p[1]) for p in poly[0]], closed=True, facecolor=colour, alpha=alpha * 0.35,
                                            edgecolor=colour, linewidth=0.8, zorder=0.5))
        elif kind in ("LineString", "MultiLineString"):
            for part in ([g["coordinates"]] if kind == "LineString" else g["coordinates"]):
                ax.plot([p[0] for p in part], [p[1] for p in part], color=colour, alpha=min(1, alpha + 0.2), linewidth=1.2, zorder=0.6)
        elif kind in ("Point", "MultiPoint"):
            pts = [g["coordinates"]] if kind == "Point" else g["coordinates"]
            ax.scatter([p[0] for p in pts], [p[1] for p in pts], s=10, color=colour, alpha=min(1, alpha + 0.2), zorder=0.7, linewidths=0)
    if path and len(path) >= 2:                  # narrative path: pale at the start, dark at the end, with arrows
        from matplotlib.colors import to_rgb
        a, b = to_rgb("#E0B66C"), to_rgb("#7A2E2E")
        n = len(path) - 1
        for i, (p, q) in enumerate(zip(path, path[1:])):
            t_ = i / max(n - 1, 1)
            col = tuple(a[k] + (b[k] - a[k]) * t_ for k in range(3))
            ax.annotate("", xy=(q[0], q[1]), xytext=(p[0], p[1]), zorder=2.5,
                        arrowprops={"arrowstyle": "-|>", "color": col, "lw": 1.6, "shrinkA": 4, "shrinkB": 4, "mutation_scale": 9,
                                    "alpha": 0.9})
    order = {"Polygon": 0, "MultiPolygon": 0, "LineString": 1, "MultiLineString": 1, "Point": 2}
    labelled = sorted(features, key=lambda f: -(f.get("mentions") or 0))[:label_limit]
    labelled_ids = {id(f) for f in labelled}
    for f in sorted(features, key=lambda f: order.get((f.get("geometry") or {}).get("type"), 3)):
        g = f.get("geometry") or {}
        colour = f.get("colour") or ACCENT
        kind = g.get("type")
        if kind in ("Polygon", "MultiPolygon"):
            polys = [g["coordinates"]] if kind == "Polygon" else g["coordinates"]
            for poly in polys:
                ring = poly[0] if poly else []
                if len(ring) >= 3:
                    ax.add_patch(MplPolygon([(p[0], p[1]) for p in ring], closed=True, facecolor=colour + "40", edgecolor=colour,
                                            linewidth=1.0, linestyle=(0, (4, 2)) if f.get("uncertain") else "solid"))
        elif kind in ("LineString", "MultiLineString"):
            parts = [g["coordinates"]] if kind == "LineString" else g["coordinates"]
            for part in parts:
                ax.plot([p[0] for p in part], [p[1] for p in part], color=colour, linewidth=2.0, solid_capstyle="round",
                        linestyle=(0, (5, 2.5)) if f.get("uncertain") else "solid")
        elif kind == "Point":
            lon, lat = g["coordinates"][:2]
            size = 18 + 140 * math.sqrt((f.get("mentions") or 0) / top_mentions)
            ax.scatter([lon], [lat], s=size, color=colour, edgecolor="white", linewidth=0.8, zorder=3)
            if f.get("uncertain"):                 # a ring around places whose location is not certain
                ax.scatter([lon], [lat], s=size * 3.2, facecolors="none", edgecolors=MUTED, linewidths=0.8, zorder=2.9)
        if id(f) in labelled_ids:
            pts = list(_flatten(g.get("coordinates")))
            if kind == "Point":
                lx, ly = pts[0][0], pts[0][1]
            elif kind in ("LineString", "MultiLineString"):
                lx, ly = pts[len(pts) // 2][0], pts[len(pts) // 2][1]
            else:
                lx, ly = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
            ax.annotate(f.get("name", ""), (lx, ly), xytext=(5, 4), textcoords="offset points", fontsize=8.5, color=INK, zorder=4,
                        bbox={"boxstyle": "round,pad=0.15", "facecolor": "white", "edgecolor": "none", "alpha": 0.7})
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect(aspect)
    from matplotlib.ticker import MaxNLocator
    ax.xaxis.set_major_locator(MaxNLocator(nbins=max(3, int(width / 2)), steps=[1, 2, 2.5, 5, 10]))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=max(3, int(height / 1.6)), steps=[1, 2, 2.5, 5, 10]))
    ax.xaxis.set_major_formatter(lambda v, _: f"{abs(v):.2f}°{'E' if v >= 0 else 'W'}")
    ax.yaxis.set_major_formatter(lambda v, _: f"{abs(v):.2f}°{'N' if v >= 0 else 'S'}")
    ax.tick_params(labelsize=7.5, colors=MUTED, length=2)
    for side in ("top", "right"):
        ax.spines[side].set_visible(True)
    for spine in ax.spines.values():
        spine.set_color(RULE)
    # scale bar: a round number of km near a fifth of the width
    km_per_deg = 111.32 * math.cos(math.radians((y0 + y1) / 2))
    target = (x1 - x0) * km_per_deg / 5
    nice = min((1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000), key=lambda n: abs(n - target))
    bx, by = x0 + (x1 - x0) * 0.04, y0 + (y1 - y0) * 0.05
    if scale_bar:
        ax.plot([bx, bx + nice / km_per_deg], [by, by], color=INK, linewidth=2.5, solid_capstyle="butt", zorder=5)
        ax.text(bx + nice / (2 * km_per_deg), by + (y1 - y0) * 0.015, f"{nice} km", ha="center", va="bottom", fontsize=8, color=INK, zorder=5)
    nx_, ny_ = x1 - (x1 - x0) * 0.05, y1 - (y1 - y0) * 0.14
    if north_arrow:
        ax.add_patch(FancyArrow(nx_, ny_, 0, (y1 - y0) * 0.07, width=(x1 - x0) * 0.004, head_width=(x1 - x0) * 0.018,
                                head_length=(y1 - y0) * 0.025, color=INK, length_includes_head=True, zorder=5))
        ax.text(nx_, ny_ + (y1 - y0) * 0.075, "N", ha="center", va="bottom", fontsize=9, fontweight="semibold", color=INK, zorder=5)
    if not graticule:
        ax.set_xticks([])
        ax.set_yticks([])
    if inset:
        _inset(fig, ax, inset, (x0, x1, y0, y1))
    if legend_labels and legend:
        from matplotlib.lines import Line2D
        handles = [Line2D([0], [0], marker="o", linestyle="", markersize=7, color=c, label=l) for l, c in legend_labels.items()]
        if path and len(path) >= 2 and path_label:
            handles.append(Line2D([0], [0], color="#9A4A3A", lw=1.6, label=path_label))
        if any(f.get("uncertain") for f in features):
            handles.append(Line2D([0], [0], marker="o", markersize=10, markerfacecolor="none", markeredgecolor=MUTED, color=MUTED,
                                  linestyle=(0, (3, 2)), lw=1, label=uncertain_label))
        ax.legend(handles=handles, frameon=True, framealpha=0.85, edgecolor=RULE, fontsize=8.5, loc="lower right")
    return _finish(fig, ax, title, subtitle, note or f"ANVAYA · WGS 84 · {date.today().isoformat()}", fmt, dpi)


def _inset(fig, ax, context: list[dict], box) -> None:
    """A small locator map: the context shapes around a wider area, with the main map's extent as a box."""
    from matplotlib.patches import Polygon as MplPolygon, Rectangle
    x0, x1, y0, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    span = max(x1 - x0, y1 - y0) * 6
    ins = ax.inset_axes([0.015, 0.66, 0.3, 0.32])
    ins.set_facecolor("#FFFFFF")
    for c in context:
        g = c.get("geometry") or {}
        k = g.get("type")
        if k in ("Polygon", "MultiPolygon"):
            for poly in ([g["coordinates"]] if k == "Polygon" else g["coordinates"]):
                if poly and len(poly[0]) >= 3:
                    ins.add_patch(MplPolygon([(p[0], p[1]) for p in poly[0]], closed=True, facecolor="#E9E3D6", edgecolor="#9C9282", linewidth=0.4))
        elif k in ("LineString", "MultiLineString"):
            for part in ([g["coordinates"]] if k == "LineString" else g["coordinates"]):
                ins.plot([p[0] for p in part], [p[1] for p in part], color="#7E9CB5", linewidth=0.5)
    ins.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, edgecolor="#B4462E", linewidth=1.2, zorder=5))
    ins.set_xlim(cx - span / 2, cx + span / 2)
    ins.set_ylim(cy - span / 2 / max(math.cos(math.radians(cy)), 0.2), cy + span / 2 / max(math.cos(math.radians(cy)), 0.2))
    ins.set_aspect(1 / max(math.cos(math.radians(cy)), 0.2))
    ins.set_xticks([])
    ins.set_yticks([])
    for sp in ins.spines.values():
        sp.set_color(RULE)


# ------------------------------------------------------------------ networks

def network_image(nodes: dict, edges: list, *, colours: dict, mode: str = "together", title: str = "", subtitle: str = "",
                  note: str = "", legend_labels: dict | None = None, label_limit: int = 60, seed: int = 7,
                  hidden_note: str = "{count} names left out where they would overlap",
                  fmt: str = "png", dpi: int = 200) -> bytes:
    """nodes: id -> {canonical_name, category_name, mentions}; edges: {source, target, weight}; colours: id -> hex.
    Layout is a seeded force layout, so the same network gives the same picture."""
    import networkx as nx
    plt = _setup()
    G = nx.Graph()
    G.add_nodes_from(nodes)
    for e in edges:
        if e["source"] in nodes and e["target"] in nodes:
            w = e.get("weight", 1)
            if G.has_edge(e["source"], e["target"]):
                G[e["source"]][e["target"]]["weight"] += w
            else:
                G.add_edge(e["source"], e["target"], weight=w)
    if not G.number_of_nodes():
        raise ValueError("empty network")
    k = 2.6 / math.sqrt(max(G.number_of_nodes(), 1))
    pos = nx.spring_layout(G, k=k, iterations=200, seed=seed, weight="weight")
    size = max(6.5, min(12, 4 + G.number_of_nodes() / 10))
    fig, ax = plt.subplots(figsize=(size + 1.5, size))
    xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
    mx, my = (max(xs) - min(xs)) * 0.08 or 0.1, (max(ys) - min(ys)) * 0.1 or 0.1
    ax.set_xlim(min(xs) - mx, max(xs) + mx)
    ax.set_ylim(min(ys) - my, max(ys) + my)
    top_w = max([d["weight"] for *_, d in G.edges(data=True)] + [1])
    for a, b, d in G.edges(data=True):
        w = d["weight"]
        ax.plot([pos[a][0], pos[b][0]], [pos[a][1], pos[b][1]], color="#9C9483", alpha=0.25 + 0.55 * (w / top_w),
                linewidth=0.5 + 3.5 * (w - 1) / max(top_w - 1, 1), zorder=1)
    top_m = max([nodes[n].get("mentions") or 0 for n in G] + [1])
    for n in G:
        m = nodes[n].get("mentions") or 0
        ax.scatter([pos[n][0]], [pos[n][1]], s=40 + 520 * math.sqrt(m / top_m), color=colours.get(n, ACCENT), edgecolor="white",
                   linewidth=1.0, zorder=2)
    strength = dict(G.degree(weight="weight"))
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    placed, skipped = [], 0
    for n in sorted(G, key=lambda n: -(strength.get(n, 0) + (nodes[n].get("mentions") or 0)))[:label_limit]:
        text = ax.annotate(nodes[n]["canonical_name"], pos[n], xytext=(0, -11), textcoords="offset points", ha="center", va="top",
                           fontsize=8.5, color=INK, zorder=3,
                           bbox={"boxstyle": "round,pad=0.1", "facecolor": "white", "edgecolor": "none", "alpha": 0.6})
        box = text.get_window_extent(renderer).expanded(1.02, 1.05)
        if any(box.overlaps(other) for other in placed):
            text.remove()               # the more connected entity keeps its name; hover in the app shows the rest
            skipped += 1
        else:
            placed.append(box)
    hidden = skipped + max(G.number_of_nodes() - label_limit, 0)
    if hidden:
        note = f"{note} · {hidden_note.format(count=hidden)}" if note else hidden_note.format(count=hidden)
    ax.set_axis_off()
    if legend_labels:
        from matplotlib.lines import Line2D
        handles = [Line2D([0], [0], marker="o", linestyle="", markersize=8, color=c, label=l) for l, c in legend_labels.items()]
        ax.legend(handles=handles, frameon=False, fontsize=9, loc="lower center", bbox_to_anchor=(0.5, -0.06), ncol=min(len(handles), 5))
    return _finish(fig, ax, title, subtitle, note, fmt, dpi)


def page_image(passages: list[dict], spans: dict, numbers: dict, *, title: str = "", subtitle: str = "", fmt: str = "png",
               dpi: int = 160, size: float = 11.5) -> bytes:
    """The Reader page as an image: headings, paragraphs and the marked names highlighted in their category colours.
    passages: dicts with passage_id, passage_type, plain_text; spans: passage_id -> [{start, end, colour}]."""
    from matplotlib.patches import Rectangle
    plt = _setup()
    W, M, base = 820, 56, 100                                     # width, margin, figure dpi while laying out
    probe = plt.figure(figsize=(1, 1), dpi=base)
    renderer = probe.canvas.get_renderer()
    cache: dict = {}

    def width(text, pt, weight):
        key = (text, pt, weight)
        if key not in cache:
            t = probe.text(0, 0, text, fontsize=pt, fontweight=weight)
            cache[key] = t.get_window_extent(renderer).width
            t.remove()
        return cache[key]

    lines: list[tuple] = []                                      # (x, y, text, colour|None, pt, weight)
    y = 150.0
    for p in passages:
        text = p.get("plain_text") or ""
        heading = p.get("passage_type") == "heading"
        pt, weight = (size + 4, "semibold") if heading else (size, "normal")
        lh = pt * base / 72 * 1.75
        colour_at = [None] * len(text)
        for s in sorted(spans.get(p["passage_id"], []), key=lambda s: s["start"]):
            for i in range(max(0, s["start"]), min(len(text), s["end"])):
                colour_at[i] = colour_at[i] or s["colour"]
        label = numbers.get(p["passage_id"])
        if label and not heading:
            lines.append((8, y, str(label), None, 8, "normal"))
        x, first = float(M), True
        i = 0
        gap = pt * base / 72 * 0.3
        while i < len(text):
            if text[i].isspace():
                if text[i] == "\n":
                    x, y = float(M), y + lh
                else:
                    x += gap
                i += 1
                continue
            j = i
            while j < len(text) and not text[j].isspace() and colour_at[j] == colour_at[i]:
                j += 1
            chunk = text[i:j]
            w = width(chunk, pt, weight)
            if x + w > W - M and x > M:
                x, y = float(M), y + lh
            lines.append((x, y, chunk, colour_at[i], pt, weight))
            x += w
            i = j
        y += lh * (1.15 if heading else 1.0) + (pt * base / 72 * 0.55)
    plt.close(probe)
    H = int(y + 70)
    fig = plt.figure(figsize=(W / base, H / base), dpi=base)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    ax.text(M, 40, title, fontsize=15, fontweight="semibold", color=INK, va="top")
    ax.text(M, 82, subtitle, fontsize=9.5, color=MUTED, va="top")
    ax.plot([M, W - M], [118, 118], color=RULE, linewidth=0.8)
    for x, yy, txt, col, pt, weight in lines:
        if col:
            ax.add_patch(Rectangle((x - 1, yy - 1), width(txt, pt, weight) + 2, pt * base / 72 * 1.5, facecolor=col, alpha=0.28, linewidth=0))
        ax.text(x, yy, txt, fontsize=pt, fontweight=weight, color=MUTED if pt == 8 else INK, va="top")
    ax.text(M, H - 30, f"ANVAYA · {date.today().isoformat()}", fontsize=8, color=MUTED, va="bottom")
    return save(fig, fmt, dpi)
