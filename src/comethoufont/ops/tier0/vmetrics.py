from __future__ import annotations

from fontTools.ttLib import TTFont

from .. import OpError, register
from ...fontio import cmap_glyph, glyph_bounds

MVAR_VERTICAL = {"hasc", "hdsc", "hlgp", "hcla", "hcld"}
PRESETS = ("keep", "ui-centered", "explicit")


def measured(font: TTFont) -> dict:
    """Cap height, x-height and font-wide extremes from outlines at the default location."""
    out = {}
    for key, ch in (("cap", "H"), ("x", "x")):
        g = cmap_glyph(font, ch)
        b = glyph_bounds(font, g) if g else None
        out[key] = round(b[3]) if b else None
    head = font["head"]
    out["yMax"], out["yMin"] = head.yMax, head.yMin
    os2 = font["OS/2"]
    out["typo_total"] = os2.sTypoAscender - os2.sTypoDescender
    return out


def _check(font, args):
    p = args.get("preset", "ui-centered")
    if p not in PRESETS:
        raise OpError(f"vmetrics.set: preset must be one of {PRESETS}")
    if p == "explicit" and not all(isinstance(args.get(k), (int, float)) for k in ("ascender", "descender")):
        raise OpError("vmetrics.set: explicit needs ascender and descender (font units, descender negative)")
    if args.get("center", "cap") not in ("cap", "x", "mid"):
        raise OpError("vmetrics.set: center must be cap, x or mid")


@register("vmetrics.set", check=_check)
def set_vmetrics(font: TTFont, ctx, preset: str = "ui-centered", center: str = "cap", line_gap: int = 0,
                 ascender: int | None = None, descender: int | None = None, total: int | None = None) -> TTFont:
    """Set vertical metrics consistently in hhea and OS/2 typo, with USE_TYPO_METRICS on and
    clipping-safe win metrics. 'ui-centered' keeps the line's total height but moves the baseline so
    the chosen reference (cap height, x-height, or their mean) sits in the vertical middle of the line
    box: text then centres in buttons and inputs without per-font nudges."""
    m = measured(font)
    if preset == "keep":
        os2 = font["OS/2"]
        asc, desc = os2.sTypoAscender, os2.sTypoDescender
    elif preset == "explicit":
        asc, desc = round(ascender), round(descender)
    else:
        ref = {"cap": m["cap"], "x": m["x"], "mid": (m["cap"] + m["x"]) / 2 if m["cap"] and m["x"] else None}[center]
        if not ref:
            raise OpError("vmetrics.set: cannot measure the reference height (no H or x)")
        T = total or m["typo_total"]
        asc = round((T + ref) / 2)
        desc = asc - T
    if desc > 0:
        raise OpError("vmetrics.set: descender must be zero or negative")
    hhea, os2 = font["hhea"], font["OS/2"]
    hhea.ascent, hhea.descent, hhea.lineGap = asc, desc, line_gap
    os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap = asc, desc, line_gap
    os2.usWinAscent = max(asc, m["yMax"], 0)
    os2.usWinDescent = max(-desc, -m["yMin"], 0)
    if os2.version < 4:
        os2.version = 4
    os2.fsSelection |= 1 << 7  # USE_TYPO_METRICS
    if m["cap"] and os2.version >= 2:
        os2.sCapHeight = m["cap"]
    if m["x"] and os2.version >= 2:
        os2.sxHeight = m["x"]
    if "MVAR" in font:  # per-instance vertical deltas would undo the centring
        mv = font["MVAR"].table
        mv.ValueRecord = [r for r in mv.ValueRecord if r.ValueTag not in MVAR_VERTICAL]
        mv.ValueRecordCount = len(mv.ValueRecord)
        if not mv.ValueRecord:
            del font["MVAR"]
    ctx.log.append(f"vmetrics.set {preset}/{center}: asc {asc} desc {desc} gap {line_gap} (cap {m['cap']}, x {m['x']})")
    return font
