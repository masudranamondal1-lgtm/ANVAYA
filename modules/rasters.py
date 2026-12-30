"""Raster layers: GeoTIFFs (single-band, multi-band, multispectral, hyperspectral; continuous or thematic) and
scanned maps placed by their corners or a world file.

Everything is read locally. A raster is resampled once, on import, onto two small grids — Web Mercator for the
interactive map and longitude/latitude for printed map images — so it can be drawn and restyled quickly without
GDAL. The original file is kept beside the database (anvaya_media/rasters). Needs tifffile, imagecodecs (for
compressed GeoTIFFs) and pyproj (for coordinate systems); without them only scanned maps placed by corners work.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
import zipfile
from pathlib import Path

import numpy as np
from utils import safe_zip

MAX_SOURCE_BYTES = 600 * 1024 * 1024        # the decoded raster, all bands
MAX_DISPLAY = 1600                          # longest side of the display grids
MAX_CACHE_VALUES = 64_000_000               # bands × pixels kept for restyling
STATIC_DIR = Path(__file__).resolve().parent.parent / "static" / "anvaya_rasters"
STATIC_URL = "/app/static/anvaya_rasters"
MODES = ("continuous", "thematic", "rgb", "index")
COLORMAPS = ("terrain", "viridis", "gray", "Blues", "YlGn", "magma", "RdYlGn", "BrBG")
IMAGE_EXT = ("tif", "tiff", "png", "jpg", "jpeg")
WORLD_EXT = {"tfw": "tif", "tifw": "tif", "pgw": "png", "pngw": "png", "jgw": "jpg", "jpgw": "jpg", "wld": "*"}


class RasterProblem(ValueError):
    pass


def available() -> list[str]:
    """Packages missing for GeoTIFFs and coordinate systems (empty when everything is there)."""
    missing = []
    for mod in ("tifffile", "pyproj"):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    return missing


def media_dir(conn) -> Path:
    row = conn.execute("PRAGMA database_list").fetchone()
    base = Path(row[2]).resolve().parent if row and row[2] else Path.cwd()
    d = base / "anvaya_media" / "rasters"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ------------------------------------------------------------------ reading

def _epsg(meta: dict) -> int | None:
    for key in ("ProjectedCSTypeGeoKey", "GeographicTypeGeoKey"):
        v = meta.get(key)
        if v is not None:
            code = int(getattr(v, "value", v))
            if code == 32767:
                raise RasterProblem("The GeoTIFF uses a user-defined coordinate system. Save it with an EPSG code "
                                    "(for example EPSG:4326 or a UTM zone) in QGIS first.")
            return code
    if int(getattr(meta.get("GTModelTypeGeoKey"), "value", meta.get("GTModelTypeGeoKey") or 0)) == 2:
        return 4326
    return None


def read_geotiff(data: bytes) -> dict:
    """{array (H, W, B), transform (x0, dx, rx, y0, ry, dy) as in a world file/GDAL, crs 'EPSG:n', nodata, names}."""
    try:
        import tifffile
    except ImportError as exc:
        raise RasterProblem("Reading GeoTIFFs needs tifffile:  python -m pip install tifffile imagecodecs pyproj") from exc
    try:
        tif = tifffile.TiffFile(io.BytesIO(data))
    except Exception as exc:
        raise RasterProblem(f"Not a readable TIFF: {exc}") from exc
    with tif:
        page = tif.pages[0]
        n_bytes = int(np.prod(page.shape)) * page.dtype.itemsize
        if n_bytes > MAX_SOURCE_BYTES:
            raise RasterProblem(f"This raster is {n_bytes / 1e6:.0f} MB decoded; the limit here is {MAX_SOURCE_BYTES / 1e6:.0f} MB. "
                                "Clip it to your area or reduce its resolution in QGIS first.")
        meta = tif.geotiff_metadata or {}
        try:
            arr = page.asarray()
        except Exception as exc:
            raise RasterProblem(f"This TIFF's compression cannot be read ({exc}). Install imagecodecs:  python -m pip install imagecodecs") from exc
        nodata = page.tags.get("GDAL_NODATA")
        nodata = float(str(nodata.value).strip().strip("\x00")) if nodata is not None and str(nodata.value).strip().strip("\x00") else None
        desc = page.tags.get("ImageDescription")
    arr = _bands_last(arr, page)
    if not meta:
        raise RasterProblem("This TIFF has no georeference (GeoTIFF tags). Add a world file (.tfw) in a zip, or place it by its corners.")
    if "ModelTransformation" in meta:
        m = meta["ModelTransformation"]
        transform = (m[3], m[0], m[1], m[7], m[4], m[5])
    elif "ModelPixelScale" in meta and "ModelTiepoint" in meta:
        sx, sy = meta["ModelPixelScale"][:2]
        i, j, _, x, y, _ = meta["ModelTiepoint"][:6]
        transform = (x - i * sx, sx, 0.0, y + j * sy, 0.0, -sy)
    else:
        raise RasterProblem("The GeoTIFF has no pixel scale or transformation.")
    if int(getattr(meta.get("GTRasterTypeGeoKey"), "value", meta.get("GTRasterTypeGeoKey") or 1)) == 2:      # PixelIsPoint
        x0, dx, rx, y0, ry, dy = transform
        transform = (x0 - dx / 2, dx, rx, y0 - dy / 2, ry, dy)
    epsg = _epsg(meta)
    if epsg is None:
        raise RasterProblem("The GeoTIFF does not say its coordinate system (EPSG code).")
    return {"array": arr, "transform": transform, "crs": f"EPSG:{epsg}", "nodata": nodata,
            "names": [f"Band {i + 1}" for i in range(arr.shape[2])], "description": str(desc.value)[:200] if desc else ""}


def _bands_last(arr, page=None) -> np.ndarray:
    arr = np.asarray(arr)
    if arr.ndim == 2:
        return arr[:, :, None]
    if arr.ndim == 3:
        planar = getattr(page, "planarconfig", None)
        if planar is not None:                                  # the file says how its bands are stored
            first = int(planar) == 2
        else:                                                   # otherwise bands are the clearly smallest dimension
            first = arr.shape[0] < min(arr.shape[1], arr.shape[2])
        return np.moveaxis(arr, 0, -1) if first else arr
    raise RasterProblem(f"Unsupported raster shape {arr.shape}.")


def read_image(data: bytes) -> np.ndarray:
    """A plain image (PNG, JPEG, TIFF without georeference) as (H, W, B) uint8."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 150_000_000
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as exc:
        raise RasterProblem(f"Not a readable image: {exc}") from exc
    im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
    return np.asarray(im)


def read_world_file(text: str) -> tuple:
    """A world file's six lines -> (x0, dx, rx, y0, ry, dy), the top-left corner of the top-left pixel."""
    vals = [float(v) for v in text.split()[:6]]
    if len(vals) != 6:
        raise RasterProblem("A world file has six numbers.")
    dx, ry, rx, dy, cx, cy = vals
    return (cx - dx / 2 - rx / 2, dx, rx, cy - ry / 2 - dy / 2, ry, dy)


def read_zip(data: bytes) -> dict:
    """An image with its world file (and .prj) in a zip, as QGIS's georeferencer or other tools write them."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise RasterProblem("Not a valid zip file.") from exc
    try:
        safe_zip.check(z)
    except ValueError as exc:
        raise RasterProblem(str(exc)) from exc
    names = {Path(n).name.lower(): n for n in z.namelist() if not n.endswith("/")}
    img = next((names[n] for n in names if n.rsplit(".", 1)[-1] in IMAGE_EXT), None)
    if not img:
        raise RasterProblem("The zip holds no image (.tif, .png or .jpg).")
    raw = z.read(img)
    if img.lower().endswith((".tif", ".tiff")):
        try:
            return read_geotiff(raw)
        except RasterProblem:
            pass
    stem = Path(img).stem.lower()
    world = next((names[n] for n in names if Path(n).stem == stem and n.rsplit(".", 1)[-1] in WORLD_EXT), None)
    if not world:
        raise RasterProblem("The zip has no world file (.pgw, .jgw, .tfw or .wld) for the image.")
    transform = read_world_file(z.read(world).decode("ascii", "replace"))
    prj = next((names[n] for n in names if n.endswith(".prj")), None)
    crs = "EPSG:4326"
    if prj:
        try:
            from pyproj import CRS
            c = CRS.from_wkt(z.read(prj).decode("utf-8", "replace"))
            crs = f"EPSG:{c.to_epsg()}" if c.to_epsg() else c.to_wkt()
        except Exception as exc:
            raise RasterProblem(f"The .prj could not be read: {exc}") from exc
    arr = read_geotiff_or_image(raw)
    return {"array": arr, "transform": transform, "crs": crs, "nodata": None, "names": _rgb_names(arr), "description": ""}


def read_geotiff_or_image(raw: bytes) -> np.ndarray:
    try:
        import tifffile
        return _bands_last(tifffile.imread(io.BytesIO(raw)))
    except Exception:
        return read_image(raw)


def _rgb_names(arr) -> list[str]:
    n = arr.shape[2]
    return ["Red", "Green", "Blue", "Alpha"][:n] if n in (3, 4) else [f"Band {i + 1}" for i in range(n)]


def from_corners(arr: np.ndarray, west: float, south: float, east: float, north: float) -> dict:
    """A scanned map placed by the longitude/latitude of its edges (north up)."""
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise RasterProblem("West must be less than east and south less than north, in degrees.")
    h, w = arr.shape[:2]
    return {"array": arr, "transform": (west, (east - west) / w, 0.0, north, 0.0, -(north - south) / h), "crs": "EPSG:4326",
            "nodata": None, "names": _rgb_names(arr), "description": ""}


# ------------------------------------------------------------------ resampling

class _Mercator:
    """EPSG:4326 <-> EPSG:3857 without pyproj (spherical Web Mercator formulas)."""
    R = 6378137.0

    def __init__(self, forward: bool):
        self.forward = forward

    def transform(self, xs, ys):
        xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
        if self.forward:
            lat = np.clip(ys, -85.05112878, 85.05112878)
            return np.radians(xs) * self.R, np.log(np.tan(np.pi / 4 + np.radians(lat) / 2)) * self.R
        return np.degrees(xs / self.R), np.degrees(2 * np.arctan(np.exp(ys / self.R)) - np.pi / 2)


def _transformer(src: str, dst: str):
    try:
        from pyproj import Transformer
        return Transformer.from_crs(src, dst, always_xy=True)
    except ImportError:
        pair = (src.upper(), dst.upper())
        if pair == ("EPSG:4326", "EPSG:3857"):
            return _Mercator(True)
        if pair == ("EPSG:3857", "EPSG:4326"):
            return _Mercator(False)
        raise RasterProblem("Placing a raster in this coordinate system needs pyproj:  python -m pip install pyproj")


def _same(a: str, b: str) -> bool:
    return a.replace(" ", "").upper() == b.replace(" ", "").upper()


def _source_bbox(shape, transform, crs, target):
    """The raster's extent in the target CRS (edges sampled, not only corners)."""
    h, w = shape[:2]
    x0, dx, rx, y0, ry, dy = transform
    t = np.linspace(0, 1, 41)
    cols = np.concatenate([t * w, np.full_like(t, w), t * w, np.zeros_like(t)])
    rows = np.concatenate([np.zeros_like(t), t * h, np.full_like(t, h), t * h])
    xs = x0 + cols * dx + rows * rx
    ys = y0 + cols * ry + rows * dy
    if not _same(crs, target):
        xs, ys = _transformer(crs, target).transform(xs, ys)
    xs, ys = np.asarray(xs), np.asarray(ys)
    ok = np.isfinite(xs) & np.isfinite(ys)
    if not ok.any():
        raise RasterProblem("The raster could not be placed: its coordinates do not convert.")
    return float(xs[ok].min()), float(ys[ok].min()), float(xs[ok].max()), float(ys[ok].max())


def warp(src: dict, target: str, max_side: int = MAX_DISPLAY) -> dict:
    """Nearest-neighbour resampling onto a north-up grid in `target` ('EPSG:3857' or 'EPSG:4326').
    Returns {values (h, w, B) float32 with NaN outside, bounds_lonlat (w, s, e, n), bbox (target units)}."""
    arr = src["array"]
    h, w, b = arr.shape
    minx, miny, maxx, maxy = _source_bbox(arr.shape, src["transform"], src["crs"], target)
    if target == "EPSG:3857":
        lim = 20037508.34
        miny, maxy = max(miny, -lim), min(maxy, lim)
    max_side = min(max_side, int(math.sqrt(MAX_CACHE_VALUES / max(b, 1))) or 64)
    ratio = (maxx - minx) / max(maxy - miny, 1e-12)
    ow, oh = (max_side, max(1, round(max_side / ratio))) if ratio >= 1 else (max(1, round(max_side * ratio)), max_side)
    ow, oh = max(ow, 2), max(oh, 2)
    gx = minx + (np.arange(ow) + 0.5) * (maxx - minx) / ow
    gy = maxy - (np.arange(oh) + 0.5) * (maxy - miny) / oh
    X, Y = np.meshgrid(gx, gy)
    if not _same(src["crs"], target):
        sx, sy = _transformer(target, src["crs"]).transform(X.ravel(), Y.ravel())
        sx, sy = np.asarray(sx).reshape(X.shape), np.asarray(sy).reshape(Y.shape)
    else:
        sx, sy = X, Y
    x0, dx, rx, y0, ry, dy = src["transform"]
    det = dx * dy - rx * ry
    if det == 0:
        raise RasterProblem("The raster's pixel size is zero.")
    col = ((sx - x0) * dy - (sy - y0) * rx) / det
    row = ((sy - y0) * dx - (sx - x0) * ry) / det
    ci, ri = np.floor(col).astype(np.int64), np.floor(row).astype(np.int64)
    inside = (ci >= 0) & (ci < w) & (ri >= 0) & (ri < h) & np.isfinite(col) & np.isfinite(row)
    out = np.full((oh, ow, b), np.nan, dtype=np.float32)
    out[inside] = arr[ri[inside], ci[inside]].astype(np.float32)
    if src.get("nodata") is not None:
        out[np.all(out == np.float32(src["nodata"]), axis=2)] = np.nan
    if target == "EPSG:3857":
        lon, lat = _transformer("EPSG:3857", "EPSG:4326").transform([minx, maxx], [miny, maxy])
        bounds = (float(lon[0]), float(lat[0]), float(lon[1]), float(lat[1]))
    else:
        bounds = (minx, miny, maxx, maxy)
    return {"values": out, "bounds_lonlat": bounds}


# ------------------------------------------------------------------ styling

def default_style(values: np.ndarray, dtype_kind: str) -> dict:
    b = values.shape[2]
    if b in (3, 4) and dtype_kind in ("u", "i") and np.nanmax(values) <= 255:
        return {"mode": "rgb", "bands": [1, 2, 3], "stretch": False, "opacity": 0.85}
    if b >= 3:
        return {"mode": "rgb", "bands": [3, 2, 1], "stretch": True, "opacity": 0.85}
    v = values[..., 0]
    finite = v[np.isfinite(v)]
    uniq = np.unique(finite[: 2_000_000]) if finite.size else np.array([])
    if dtype_kind in ("u", "i") and 0 < len(uniq) <= 32:
        return {"mode": "thematic", "bands": [1], "opacity": 0.75, "classes": {}}
    return {"mode": "continuous", "bands": [1], "colormap": "terrain", "opacity": 0.75, "hillshade": False}


def _stretch(v: np.ndarray, lo=None, hi=None) -> tuple[np.ndarray, float, float]:
    finite = v[np.isfinite(v)]
    if lo is None or hi is None:
        if finite.size == 0:
            return np.zeros_like(v), 0.0, 1.0
        lo, hi = (float(x) for x in np.percentile(finite, [2, 98]))
    if hi <= lo:
        hi = lo + 1.0
    return np.clip((v - lo) / (hi - lo), 0, 1), lo, hi


PALETTE = ["#4E79A7", "#F28E2B", "#E15759", "#76B7B2", "#59A14F", "#EDC948", "#B07AA1", "#FF9DA7", "#9C755F", "#BAB0AC",
           "#2F6F9F", "#8C4A6B", "#5E7F3A", "#A06B12", "#3E7A72", "#6B4FA0"]


def render(values: np.ndarray, style: dict) -> tuple[np.ndarray, dict]:
    """RGBA uint8 image and a legend {kind, ...} for a style."""
    from matplotlib import colormaps
    mode = style.get("mode", "continuous")
    nb = values.shape[2]
    pick = lambda i: values[..., min(max(int(i), 1), nb) - 1]
    valid = np.isfinite(values).all(axis=2) if mode == "rgb" else None
    legend: dict = {"mode": mode}
    if mode == "rgb":
        chans = []
        for i in style.get("bands", [1, 2, 3])[:3]:
            v = pick(i)
            if style.get("stretch", True):
                v, _, _ = _stretch(v)
            else:
                v = np.clip(v / 255.0, 0, 1)
            chans.append(v)
        rgb = np.stack(chans, axis=2)
        alpha = valid.astype(np.float32)
        if nb == 4 and list(style.get("bands", [1, 2, 3])[:3]) == [1, 2, 3]:
            alpha = alpha * np.nan_to_num(values[..., 3] / 255.0, nan=0)
        out = np.dstack([np.nan_to_num(rgb), alpha])
        legend["bands"] = style.get("bands", [1, 2, 3])[:3]
    elif mode == "thematic":
        v = pick(style.get("bands", [1])[0])
        finite = v[np.isfinite(v)]
        classes = np.unique(finite) if finite.size else np.array([])
        if len(classes) > 64:
            raise RasterProblem("More than 64 distinct values: show this raster as continuous instead.")
        out = np.zeros(v.shape + (4,), dtype=np.float32)
        names = style.get("classes") or {}
        legend["classes"] = []
        for k, c in enumerate(classes):
            colour = names.get(_key(c), {}).get("colour") if isinstance(names.get(_key(c)), dict) else None
            colour = colour or PALETTE[k % len(PALETTE)]
            rgb = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            out[v == c] = rgb + [1.0]
            label = names.get(_key(c), {}).get("label") if isinstance(names.get(_key(c)), dict) else None
            legend["classes"].append({"value": _key(c), "colour": colour, "label": label or _key(c)})
    else:
        if mode == "index":
            a, b = (pick(i) for i in style.get("bands", [4, 3])[:2])
            with np.errstate(divide="ignore", invalid="ignore"):
                v = (a - b) / (a + b)
            lo, hi = style.get("range") or (-1.0, 1.0)
            n, lo, hi = _stretch(v, lo, hi)
            cmap = colormaps[style.get("colormap") or "RdYlGn"]
        else:
            v = pick(style.get("bands", [1])[0])
            rng = style.get("range")
            n, lo, hi = _stretch(v, *(rng if rng else (None, None)))
            cmap = colormaps[style.get("colormap") or "terrain"]
        out = cmap(np.nan_to_num(n)).astype(np.float32)
        out[..., 3] = np.isfinite(v).astype(np.float32)
        if style.get("hillshade") and mode == "continuous":
            out[..., :3] *= hillshade(v)[..., None]
        legend.update({"colormap": cmap.name, "min": lo, "max": hi})
    return (np.clip(out, 0, 1) * 255).astype(np.uint8), legend


def _key(v) -> str:
    f = float(v)
    return str(int(f)) if f.is_integer() else f"{f:g}"


def hillshade(z: np.ndarray, azimuth: float = 315.0, altitude: float = 45.0) -> np.ndarray:
    """0.35–1 shading from a grid of heights (relative relief; units need not be metres)."""
    zz = np.nan_to_num(z, nan=float(np.nanmean(z)) if np.isfinite(z).any() else 0.0)
    gy, gx = np.gradient(zz)
    scale = (np.nanpercentile(np.abs(np.concatenate([gx.ravel(), gy.ravel()])), 95) or 1.0)
    gx, gy = gx / scale, gy / scale
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)
    az, alt = math.radians(azimuth), math.radians(altitude)
    shade = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    return 0.35 + 0.65 * np.clip(shade, 0, 1)


# ------------------------------------------------------------------ storing as a layer

def _png(rgba: np.ndarray) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return buf.getvalue()


def import_raster(conn, src: dict, *, name: str, file_name: str, original: bytes, licence: str = "", attribution: str = "",
                  period_start: str = "", period_end: str = "", source_detail: str = "", kind: str = "geotiff") -> int:
    from modules import layers
    arr = src["array"]
    web = warp(src, "EPSG:3857")
    geo = warp(src, "EPSG:4326")
    style = default_style(web["values"], arr.dtype.kind)
    raster = {"file": "", "kind": kind, "crs": src["crs"] if len(src["crs"]) < 40 else "custom (from .prj)", "width": int(arr.shape[1]),
              "height": int(arr.shape[0]), "bands": int(arr.shape[2]), "dtype": str(arr.dtype), "names": src["names"],
              "nodata": src.get("nodata"), "bounds_web": web["bounds_lonlat"], "bounds_geo": geo["bounds_lonlat"]}
    lid = layers.create_layer(conn, name, kind="image", source="file", source_detail=source_detail or file_name, licence=licence,
                              attribution=attribution, period_start=period_start, period_end=period_end,
                              style={**style, "raster": raster})
    folder = media_dir(conn)
    stem = f"{lid}_{re.sub(r'[^A-Za-z0-9._-]+', '_', Path(file_name).stem)[:40]}"
    (folder / f"{stem}{Path(file_name).suffix.lower() or '.bin'}").write_bytes(original)
    np.savez_compressed(folder / f"{lid}_grids.npz", web=web["values"].astype(np.float32), geo=geo["values"].astype(np.float32))
    raster["file"] = f"{stem}{Path(file_name).suffix.lower() or '.bin'}"
    layers.update_layer(conn, lid, style={"raster": raster})
    restyle(conn, lid)
    return lid


def grids(conn, layer_id: int) -> dict[str, np.ndarray]:
    with np.load(media_dir(conn) / f"{layer_id}_grids.npz") as z:
        return {"web": z["web"], "geo": z["geo"]}


def restyle(conn, layer_id: int, **changes) -> dict:
    """Apply style changes, redraw the display images, and return the layer's style (with its legend)."""
    from modules import layers
    if changes:
        layers.update_layer(conn, layer_id, style=changes)
    style = layers.get_layer(conn, layer_id)["style"]
    g = grids(conn, layer_id)
    web, legend = render(g["web"], style)
    geo, _ = render(g["geo"], style)
    data = _png(web)
    digest = hashlib.sha1(data).hexdigest()[:10]
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    for old in STATIC_DIR.glob(f"{layer_id}_*.png"):
        old.unlink(missing_ok=True)
    (STATIC_DIR / f"{layer_id}_{digest}.png").write_bytes(data)
    (media_dir(conn) / f"{layer_id}_geo.png").write_bytes(_png(geo))
    layers.update_layer(conn, layer_id, style={"display": f"{layer_id}_{digest}.png", "legend": legend})
    return layers.get_layer(conn, layer_id)["style"]


def display_url(conn, layer: dict) -> str | None:
    """The URL the interactive map loads the image from (written again if the static file is missing)."""
    name = layer["style"].get("display")
    if not name:
        return None
    if not (STATIC_DIR / name).exists():
        try:
            name = restyle(conn, layer["layer_id"]).get("display")
        except Exception:
            return None
    return f"{STATIC_URL}/{name}"


def print_image(conn, layer_id: int) -> Path | None:
    p = media_dir(conn) / f"{layer_id}_geo.png"
    return p if p.exists() else None


def band_values(conn, layer_id: int, band: int = 1) -> np.ndarray:
    v = grids(conn, layer_id)["geo"][..., band - 1]
    return v[np.isfinite(v)]


def delete_files(conn, layer_id: int) -> None:
    folder = media_dir(conn)
    for p in list(folder.glob(f"{layer_id}_*")):
        p.unlink(missing_ok=True)
    for p in STATIC_DIR.glob(f"{layer_id}_*.png"):
        p.unlink(missing_ok=True)


def read_any(data: bytes, filename: str, corners: tuple | None = None) -> tuple[dict, str]:
    """(source raster, kind) from an upload: a GeoTIFF; a zip with an image and its world file; or a plain image with corners."""
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext == "zip":
        return read_zip(data), "worldfile"
    if ext in ("tif", "tiff"):
        try:
            return read_geotiff(data), "geotiff"
        except RasterProblem:
            if not corners:
                raise
    if ext not in IMAGE_EXT:
        raise RasterProblem("Use a GeoTIFF (.tif), a zip with an image and its world file, or a PNG/JPEG/TIFF placed by its corners.")
    if not corners:
        raise RasterProblem("This image has no georeference: enter the longitude and latitude of its edges.")
    return from_corners(read_geotiff_or_image(data), *corners), "scanned"
