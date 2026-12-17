"""Point-structure-preserving outline geometry for UFO masters (ufoLib2).

Every function here moves points but never adds or removes them (except round_corners, which adds
the same points at the same indices in every master). Masters therefore stay interpolation-compatible.
"""
from __future__ import annotations

import math, unicodedata

from ...measure.geometry import signed_area, spans, ufo_polygons, bounds


# ------------------------------------------------------------------ masters
class _Fallback:
    """Glyph set for one master layer that falls back to the font's default layer (sparse layers
    hold only some glyphs; their components may point at default-layer glyphs)."""

    def __init__(self, layer, default):
        self.layer, self.default = layer, default

    def __getitem__(self, name):
        return self.layer[name] if name in self.layer else self.default[name]

    def __contains__(self, name):
        return name in self.layer or name in self.default

    def keys(self):
        return set(self.layer.keys()) | set(self.default.keys())

    def get(self, name, default=None):
        return self[name] if name in self else default


class Master:
    """One designspace source: a UFO and a layer (None = default layer; sparse 'brace' layers otherwise)."""

    def __init__(self, font, layer_name: str | None = None):
        self.font = font
        self.layer_name = layer_name
        self.is_default_layer = layer_name is None
        self.layer = font.layers[layer_name] if layer_name else font.layers.defaultLayer
        self.glyphset = _Fallback(self.layer, font.layers.defaultLayer)
        self.info = font.info
        self.kerning = font.kerning if self.is_default_layer else {}  # kerning belongs to the font, scale once
        self.name = (font.info.styleName or "master") + (f" [{layer_name}]" if layer_name else "")

    def __iter__(self):
        return iter(self.layer)

    def __getitem__(self, name):
        return self.layer[name]

    def __contains__(self, name):
        return name in self.layer


# ------------------------------------------------------------------ glyph classes
def lowercase_glyphs(m) -> set[str]:
    """Lowercase letters in this master: encoded Ll glyphs, their unencoded variants (a.ss01) and
    lowercase ligatures (f_i). Unicodes come from the default layer (sparse layers may lack them)."""
    enc = {}
    for g in m.font.layers.defaultLayer:
        for u in g.unicodes:
            enc[g.name] = unicodedata.category(chr(u))
    lc = {n for n, cat in enc.items() if cat == "Ll"}
    for g in m.font.layers.defaultLayer:
        if g.name in enc:
            continue
        base = g.name.split(".")[0]
        parts = base.split("_")
        if parts and all(p in lc for p in parts):
            lc.add(g.name)
    return {n for n in lc if n in m}


def outer_sign(glyph) -> int:
    """+1 if the glyph's outer contours run counter-clockwise (PostScript), -1 if clockwise (TrueType)."""
    best, sign = 0.0, 1
    for c in glyph.contours:
        pts = [(p.x, p.y) for p in c.points]
        if len(pts) < 3:
            continue
        a = signed_area(pts)
        if abs(a) > best:
            best, sign = abs(a), (1 if a > 0 else -1)
    return sign


# ------------------------------------------------------------------ zones and measurement
def _glyph_for(m, ch):
    for g in m.font.layers.defaultLayer:
        if ord(ch) in g.unicodes:
            return g.name
    return None


def _measure(m, ch, top=True):
    name = _glyph_for(m, ch)
    if not name:
        return None
    b = bounds(ufo_polygons(m.glyphset, name))
    return (b[3] if top else b[1]) if b else None


def zones(m) -> dict:
    """Vertical zones measured from flat-topped letters in this master (x, H, d, p); font info as fallback."""
    info = m.info
    return {
        "desc": _measure(m, "p", False) if _measure(m, "p", False) is not None else info.descender,
        "base": 0.0,
        "xh": _measure(m, "x") or info.xHeight,
        "cap": _measure(m, "H") or info.capHeight,
        "asc": _measure(m, "d") or info.ascender,
    }


def stem_x(m) -> float:
    """Left stem of n at half x-height (XOPQ-like), font units."""
    n = _glyph_for(m, "n")
    z = zones(m)
    sp = spans(ufo_polygons(m.glyphset, n), y=z["xh"] / 2) if n else []
    return (sp[0][1] - sp[0][0]) if sp else 0.1 * m.info.unitsPerEm


def stroke_y(m) -> float:
    """Top stroke of o at its centre (YOPQ-like), font units."""
    o = _glyph_for(m, "o")
    if not o:
        return 0.06 * m.info.unitsPerEm
    polys = ufo_polygons(m.glyphset, o)
    b = bounds(polys)
    sp = spans(polys, x=(b[0] + b[2]) / 2)
    return (sp[-1][1] - sp[-1][0]) if sp else 0.06 * m.info.unitsPerEm


def erase_open_corners(m) -> int:
    """Run glyphsLib's eraseOpenCorners pre-filter on this master now, before outline ops, so the
    filter sees the designer's geometry (after emboldening, an open corner may stop crossing in some
    masters and not others, breaking compatibility). Returns the number of glyphs changed."""
    from glyphsLib.filters.eraseOpenCorners import EraseOpenCornersFilter
    glyphs = {name: m.layer[name] for name in m.layer.keys()}
    return len(EraseOpenCornersFilter()(m.font, glyphSet=glyphs) or [])


# ------------------------------------------------------------------ point moves
def _norm(x, y):
    d = math.hypot(x, y)
    return (x / d, y / d, d) if d > 1e-9 else (0.0, 0.0, 0.0)


def embolden_contour(points, sx: float, sy: float, sign: int) -> None:
    """FreeType-style emboldening (FT_Outline_EmboldenXY): move every point along the bisector of its
    neighbours' normals. sx/sy are the total growth in x/y (half on each side); negative lightens.
    The shift is limited by the shorter adjacent segment so short segments don't fold over."""
    n = len(points)
    if n < 3:
        return
    xy = [(p.x, p.y) for p in points]
    new = []
    for i in range(n):
        px, py = xy[i]
        j = (i - 1) % n
        while j != i and math.hypot(xy[j][0] - px, xy[j][1] - py) < 1e-6:
            j = (j - 1) % n
        k = (i + 1) % n
        while k != i and math.hypot(xy[k][0] - px, xy[k][1] - py) < 1e-6:
            k = (k + 1) % n
        ix, iy, li = _norm(px - xy[j][0], py - xy[j][1])
        ox, oy, lo = _norm(xy[k][0] - px, xy[k][1] - py)
        if li == 0 or lo == 0:
            new.append((px, py))
            continue
        d = ix * ox + iy * oy
        if d <= -0.9375:  # near-reversal: leave the point alone (as FreeType does)
            new.append((px, py))
            continue
        # outward normals of incoming and outgoing tangents
        nx = sign * (iy + oy)
        ny = sign * (-(ix + ox))
        scale = 1.0 / (1.0 + d)
        dx, dy = nx * scale * sx / 2, ny * scale * sy / 2
        lim = min(li, lo)
        m = math.hypot(dx, dy)
        if m > lim and m > 0:
            dx, dy = dx * lim / m, dy * lim / m
        new.append((px + dx, py + dy))
    for p, (x, y) in zip(points, new):
        p.x, p.y = x, y


def remap_y(y: float, knots: list[tuple[float, float]]) -> float:
    """Piecewise-linear map through (from, to) knots; outside the range, shift by the end knot's delta."""
    if y <= knots[0][0]:
        return y + (knots[0][1] - knots[0][0])
    if y >= knots[-1][0]:
        return y + (knots[-1][1] - knots[-1][0])
    for (a0, b0), (a1, b1) in zip(knots, knots[1:]):
        if a0 <= y <= a1:
            t = (y - a0) / (a1 - a0) if a1 != a0 else 0
            return b0 + t * (b1 - b0)
    return y


def knots_from(pairs: list[tuple[float, float]]) -> list[tuple[float, float]]:
    ks = sorted({(round(a, 3), round(b, 3)) for a, b in pairs if a is not None and b is not None})
    # drop knots that would make the map non-monotonic
    out = []
    for a, b in ks:
        if out and (a <= out[-1][0] or b <= out[-1][1]):
            continue
        out.append((a, b))
    return out


def move_glyph(glyph, dx=0.0, fy=None):
    """Shift contours and anchors by dx; optionally remap y of contour points and anchors through fy(y)."""
    for c in glyph.contours:
        for p in c.points:
            p.x += dx
            if fy:
                p.y = fy(p.y)
    for a in glyph.anchors:
        a.x += dx
        if fy:
            a.y = fy(a.y)


def repair_component_mismatches(masters, default_index: int) -> list[str]:
    """Make composite structure identical across masters, the way the variable font would see it.
    A variable font stores a composite as its default master's components plus per-master offsets,
    so when one master names a different base glyph (gmacron = g.alt + macron instead of + macroncmb)
    the pristine build silently uses the default's names. We do the same explicitly: same component
    count -> take the default master's base names; different count -> decompose in every master."""
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.misc.transform import Transform
    default = masters[default_index]
    names = set()
    for m in masters:
        names |= {g.name for g in m if g.components}
    fixed = []
    for name in sorted(names):
        sigs = {tuple(c.baseGlyph for c in m[name].components) for m in masters if name in m}
        if len(sigs) <= 1:
            continue
        want = [c.baseGlyph for c in default[name].components] if name in default else None
        counts = {len(m[name].components) for m in masters if name in m}
        if want is not None and counts == {len(want)}:
            for m in masters:
                if name in m:
                    for comp, base in zip(m[name].components, want):
                        comp.baseGlyph = base
            fixed.append(name)
            continue
        for m in masters:
            if name not in m:
                continue
            g = m[name]
            pen = DecomposingRecordingPen(m.glyphset)
            g.draw(pen)
            g.clearContours()
            g.clearComponents()
            pen.replay(g.getPen())
        fixed.append(name + " (decomposed)")
    return fixed


def repair_anchor_mismatches(masters) -> list[str]:
    """Keep, per glyph, only the anchors every master has. A variable font can only interpolate
    anchors present in all masters; sources sometimes carry extra ones in a few (Fraunces Italic's
    tildecmb 'center'). Returns the glyphs changed."""
    names = set()
    for m in masters:
        names |= {g.name for g in m if g.anchors}
    fixed = []
    for name in sorted(names):
        present = [m[name] for m in masters if name in m]
        common = set.intersection(*({a.name for a in g.anchors} for g in present)) if present else set()
        if any({a.name for a in g.anchors} != common for g in present):
            for g in present:
                g.anchors = [a for a in g.anchors if a.name in common]
            fixed.append(name)
    return fixed
