from __future__ import annotations

from fontTools.ttLib import TTFont

from .. import OpError, register


def _check(font, args):
    u = args.get("units_per_1000")
    if not isinstance(u, (int, float)) or not -80 <= u <= 200:
        raise OpError(f"spacing.track: units_per_1000 must be a number in -80..200, got {u!r}")


@register("spacing.track", check=_check)
def track(font: TTFont, ctx, units_per_1000: float) -> TTFont:
    """Add (or remove) space after every spacing glyph, in thousandths of the em, like CSS
    letter-spacing baked into the font. Marks (zero advance) are untouched; kerning is kept.
    Outlines don't move, so mark anchors stay valid."""
    upem = font["head"].unitsPerEm
    d = round(units_per_1000 * upem / 1000)
    hmtx = font["hmtx"].metrics
    changed = 0
    for g, (adv, lsb) in hmtx.items():
        if adv > 0:
            hmtx[g] = (max(adv + d, 1), lsb)
            changed += 1
    if "OS/2" in font:
        font["OS/2"].recalcAvgCharWidth(font)
    ctx.log.append(f"spacing.track {units_per_1000}/1000 em = {d} units on {changed} glyphs")
    return font
