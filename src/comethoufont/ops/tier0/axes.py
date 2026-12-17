from __future__ import annotations

from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

from .. import OpError, register
from ...fontio import roundtrip


def axes_of(font: TTFont) -> dict:
    if "fvar" not in font:
        return {}
    return {a.axisTag: a for a in font["fvar"].axes}


def _norm_limit(tag, v, a):
    """number -> pin; [min, max] -> range keeping default (clamped); [min, default, max] -> range + new default."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        vals = [v]
    elif isinstance(v, (list, tuple)) and len(v) in (2, 3) and all(isinstance(x, (int, float)) for x in v):
        vals = list(v)
    else:
        raise OpError(f"axes.limit: {tag}: expected a number, [min, max] or [min, default, max], got {v!r}")
    for x in vals:
        if not a.minValue <= x <= a.maxValue:
            raise OpError(f"axes.limit: {tag}={x} outside the font's range {a.minValue}..{a.maxValue}")
    if len(vals) == 3 and not vals[0] <= vals[1] <= vals[2]:
        raise OpError(f"axes.limit: {tag}: need min <= default <= max, got {vals}")
    if len(vals) == 2 and vals[0] > vals[1]:
        raise OpError(f"axes.limit: {tag}: need min <= max, got {vals}")
    if len(vals) == 1:
        return vals[0]
    if len(vals) == 2:
        return (vals[0], min(max(a.defaultValue, vals[0]), vals[1]), vals[1])
    return tuple(vals)


def _check_limit(font, args):
    lenient = args.get("__lenient", False)  # set by the build for italic companions
    axes = axes_of(font)
    if not axes:
        raise OpError("axes.limit: font is not variable")
    for tag, v in args.get("limits", {}).items():
        if tag not in axes and lenient:
            continue
        if tag not in axes:
            raise OpError(f"axes.limit: no axis {tag!r}; font has {', '.join(axes)}")
        _norm_limit(tag, v, axes[tag])


@register("axes.limit", check=_check_limit)
def limit(font: TTFont, ctx, limits: dict) -> TTFont:
    """Pin axes (number) or narrow them ([min, max] or [min, default, max]; the middle value becomes
    the new default instance). Works on hidden parametric axes too. Pinning every axis gives a static font."""
    axes = axes_of(font)
    dropped = [t for t in limits if t not in axes]
    if dropped and ctx.lenient:
        ctx.log.append(f"axes.limit: this font has no {dropped}; skipped")
    norm = {t: _norm_limit(t, v, axes[t]) for t, v in limits.items() if t in axes}
    norm = {t: v for t, v in norm.items() if v is not None}
    out = instancer.instantiateVariableFont(font, norm, inplace=False, updateFontNames=False)
    ctx.log.append(f"axes.limit {norm}")
    return roundtrip(out)


def _check_unhide(font, args):
    axes = axes_of(font)
    for t in args.get("tags", []):
        if t not in axes:
            raise OpError(f"axes.unhide: no axis {t!r}")


@register("axes.unhide", check=_check_unhide)
def unhide(font: TTFont, ctx, tags: list[str]) -> TTFont:
    """Clear the hidden flag on axes, so apps and the specimen expose them (e.g. Roboto Flex XTRA)."""
    for a in font["fvar"].axes:
        if a.axisTag in tags:
            a.flags &= ~0x1
    ctx.log.append(f"axes.unhide {tags}")
    return font
