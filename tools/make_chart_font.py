"""Build the font used for chart images (PNG/JPEG): "ANVAYA Chart".

Chart images are drawn by matplotlib, which uses one font file per text run. The interface
fonts are split by script (Inter for Latin, Noto Serif Bengali for Bengali), so they are merged
here into one file per weight: Inter's Latin glyphs (scaled to 1000 units per em) plus Noto Serif
Bengali's Bengali glyphs and shaping tables. Both are under the SIL Open Font License 1.1; the
merged font is renamed as the licence requires and is distributed under the same licence.

Run from the repository root:  python tools/make_chart_font.py
Needs: fonttools, brotli (only to build; the app needs neither).
"""
from pathlib import Path

from fontTools.merge import Merger
from fontTools.ttLib import TTFont
from fontTools.ttLib.scaleUpem import scale_upem

FONTS = Path(__file__).resolve().parent.parent / "static" / "fonts"
DROP = ("vhea", "vmtx", "VORG", "STAT", "fvar", "gvar", "avar", "HVAR", "MVAR", "DSIG", "meta", "FFTM")


def build(weight: str, tmp: Path) -> Path:
    latin = TTFont(FONTS / f"inter-latin-{weight}-normal.woff2")
    bengali = TTFont(FONTS / f"noto-serif-bengali-bengali-{weight}-normal.woff2")
    for font in (latin, bengali):
        font.flavor = None
        for tag in DROP:
            if tag in font:
                del font[tag]
    scale_upem(latin, bengali["head"].unitsPerEm)
    a, b = tmp / "latin.ttf", tmp / "bengali.ttf"
    latin.save(a)
    bengali.save(b)
    merged = Merger().merge([str(a), str(b)])
    style = "Regular" if weight == "400" else "SemiBold"
    for rec in merged["name"].names:
        if rec.nameID in (1, 16):
            rec.string = "ANVAYA Chart"
        elif rec.nameID in (2, 17):
            rec.string = style
        elif rec.nameID == 4:
            rec.string = f"ANVAYA Chart {style}"
        elif rec.nameID == 6:
            rec.string = f"ANVAYAChart-{style}"
    merged["OS/2"].usWeightClass = int(weight)
    out = FONTS / f"anvaya-chart-{weight}.ttf"
    merged.save(out)
    return out


if __name__ == "__main__":
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        for w in ("400", "600"):
            print(build(w, Path(tmp)))
