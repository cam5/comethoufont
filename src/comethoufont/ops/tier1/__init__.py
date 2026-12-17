"""Tier 1: systematic outline edits on upstream sources, applied to every master.

Signature: fn(masters: list[ufoLib2.Font], ctx, **args) -> None (in place). ctx.default_master is the
index of the default master. Every op keeps the point structure identical across masters, so the
variable font still builds; fontmake refuses if that is ever broken.
"""
from __future__ import annotations

import math

from fontTools.misc.transform import Transform

from .. import OpError, register
from .geom import (embolden_contour, knots_from, lowercase_glyphs, move_glyph, outer_sign, remap_y,
                   stem_x, stroke_y, zones)


def _num(args, key, lo, hi, default=None):
    v = args.get(key, default)
    if not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise OpError(f"{key} must be a number in {lo}..{hi}, got {v!r}")
    return v


def _layer(m):
    return m.glyphset


def _shift_components(g, dx=0.0, dy=0.0, sx=1.0):
    for c in g.components:
        t = c.transformation
        c.transformation = Transform(t[0], t[1], t[2], t[3], t[4] * sx + dx, t[5] + dy)


def _zone_restore_knots(z, sy, top_keys=("xh", "cap", "asc"), xh=None):
    pairs = [(z["desc"] - sy / 2, z["desc"]), (-sy / 2, 0.0)]
    for k in top_keys:
        v = xh if (k == "xh" and xh is not None) else z[k]
        if v is not None:
            pairs.append((v + sy / 2, v))
    return knots_from(pairs)


# ------------------------------------------------------------------ outline.weight
def _check_weight(masters, args):
    _num(args, "x", -0.5, 0.8, 0)
    _num(args, "y", -0.5, 0.8, 0)
    if not args.get("x") and not args.get("y"):
        raise OpError("outline.weight: give x and/or y")


@register("outline.weight", tier=1, check=_check_weight)
def weight(masters, ctx, x: float = 0.0, y: float = 0.0) -> None:
    """Change stroke weight without changing point structure (FreeType-style emboldening), separately
    for vertical stems (x, as a fraction of each master's n-stem) and horizontal strokes (y, as a
    fraction of each master's o-top stroke). x>0 heavier stems; y>0 thicker horizontals = lower
    contrast; y<0 = higher contrast. Baseline, x-height, cap height and sidebearings are kept."""
    for f in masters:
        sx, sy = x * stem_x(f), y * stroke_y(f)
        z = zones(f)
        knots = _zone_restore_knots(z, sy) if sy else None
        fy = (lambda v, k=knots: remap_y(v, k)) if knots else None
        for g in f:
            if g.contours:
                s = outer_sign(g)
                for c in g.contours:
                    embolden_contour(c.points, sx, sy, s)
            spacing = g.width > 0
            move_glyph(g, dx=sx / 2 if spacing and g.contours else 0.0, fy=fy)
            if spacing:
                g.width += sx
        ctx.log.append(f"outline.weight master {f.name}: stems {sx:+.1f}, horizontals {sy:+.1f} units")


# ------------------------------------------------------------------ outline.width
def _check_width(masters, args):
    _num(args, "factor", 0.7, 1.35)


@register("outline.width", tier=1, check=_check_width)
def width(masters, ctx, factor: float) -> None:
    """Condense (<1) or extend (>1) every glyph horizontally while keeping vertical stem weight:
    scale x, then re-embolden stems by stem*(1-factor). Sidebearings and kerning scale with it."""
    for f in masters:
        stem = stem_x(f)
        s = stem * (1 - factor)
        for g in f:
            for c in g.contours:
                for p in c.points:
                    p.x *= factor
            for a in g.anchors:
                a.x *= factor
            _shift_components(g, sx=factor)
            g.width *= factor
            if g.contours:
                sign = outer_sign(g)
                for c in g.contours:
                    embolden_contour(c.points, s, 0.0, sign)
            if g.width > 0:
                move_glyph(g, dx=s / 2 if g.contours else 0.0)
                g.width += s
        for pair in list(f.kerning.keys()):
            f.kerning[pair] = round(f.kerning[pair] * factor)
        ctx.log.append(f"outline.width master {f.name}: x*{factor}, stems restored by {s:+.1f}")


# ------------------------------------------------------------------ outline.xheight
def _check_xh(masters, args):
    _num(args, "factor", 0.85, 1.25)


@register("outline.xheight", tier=1, check=_check_xh)
def xheight(masters, ctx, factor: float) -> None:
    """Raise (>1) or lower (<1) the x-height of lowercase letters. Points between baseline and
    x-height scale; ascenders keep their tops; descenders are untouched. Horizontal strokes are
    thinned/thickened back so weight doesn't change; accents on lowercase move with the x-height."""
    for f in masters:
        z = zones(f)
        xh, nxh = z["xh"], z["xh"] * factor
        if nxh >= z["asc"] - 0.05 * f.info.unitsPerEm:
            raise OpError("outline.xheight: new x-height would reach the ascenders")
        lc = lowercase_glyphs(f)
        hy = stroke_y(f)
        k1 = knots_from([(z["desc"], z["desc"]), (0, 0), (xh, nxh), (z["asc"], z["asc"])])
        sy = -(factor - 1) * hy
        k2 = _zone_restore_knots({**z, "xh": nxh}, sy, top_keys=("xh", "asc"))
        layer = _layer(f)
        for name in lc:
            g = f[name]
            move_glyph(g, fy=lambda v: remap_y(v, k1))
            if g.contours and abs(sy) > 0.01:
                sign = outer_sign(g)
                for c in g.contours:
                    embolden_contour(c.points, 0.0, sy, sign)
                move_glyph(g, fy=lambda v: remap_y(v, k2))
            for comp in g.components:
                if comp.baseGlyph in lc:
                    continue
                b = layer[comp.baseGlyph].getBounds(layer) if comp.baseGlyph in layer else None
                if b and b.yMin + comp.transformation[5] > xh * 0.5:
                    _shift_components_one(comp, dy=nxh - xh)
        if f.is_default_layer:
            f.info.xHeight = round(nxh)
        ctx.log.append(f"outline.xheight master {f.name}: {xh:.0f} -> {nxh:.0f} on {len(lc)} glyphs")


def _shift_components_one(comp, dy):
    t = comp.transformation
    comp.transformation = Transform(t[0], t[1], t[2], t[3], t[4], t[5] + dy)


# ------------------------------------------------------------------ outline.round_corners
def _check_round(masters, args):
    _num(args, "radius", 2, 120)
    if args.get("which", "all") not in ("all", "convex", "concave"):
        raise OpError("outline.round_corners: which must be all, convex or concave")


def _corners(g, which: str, min_angle=25.0):
    """{contour index: [point indices]} of sharp on-curve line-to-line corners."""
    sign = outer_sign(g)
    out = {}
    for ci, c in enumerate(g.contours):
        pts = c.points
        if len(pts) < 3 or any(p.type == "move" for p in pts):
            continue
        idx = []
        n = len(pts)
        for i, p in enumerate(pts):
            prev, nxt = pts[(i - 1) % n], pts[(i + 1) % n]
            if p.type != "line" or prev.type is None or nxt.type != "line":
                continue
            ax, ay = p.x - prev.x, p.y - prev.y
            bx, by = nxt.x - p.x, nxt.y - p.y
            la, lb = math.hypot(ax, ay), math.hypot(bx, by)
            if la < 1 or lb < 1:
                continue
            cosang = (ax * bx + ay * by) / (la * lb)
            turn = math.degrees(math.acos(max(-1, min(1, cosang))))
            if turn < min_angle:
                continue
            convex = (ax * by - ay * bx) * sign > 0
            if which == "convex" and not convex or which == "concave" and convex:
                continue
            idx.append(i)
        if idx:
            out[ci] = idx
    return out


def _bulge(pts, axis: int) -> float:
    """How far a curve goes past its end points along an axis (0 if it doesn't)."""
    t = _extremum_t(pts, axis)
    if t is None:
        return 0.0
    from fontTools.misc.bezierTools import splitCubicAtT, splitQuadraticAtT
    v = (splitQuadraticAtT(*pts, t) if len(pts) == 3 else splitCubicAtT(*pts, t))[0][-1][axis]
    return max(min(pts[0][axis], pts[-1][axis]) - v, v - max(pts[0][axis], pts[-1][axis]))


def _extremum_t(pts, axis: int) -> float | None:
    """Parameter of an interior extremum along axis (0=x, 1=y) of a cubic (4 pts) or quadratic (3 pts)."""
    def at(t):
        if len(pts) == 4:
            mt = 1 - t
            return mt ** 3 * pts[0][axis] + 3 * mt * mt * t * pts[1][axis] + 3 * mt * t * t * pts[2][axis] + t ** 3 * pts[3][axis]
        mt = 1 - t
        return mt * mt * pts[0][axis] + 2 * mt * t * pts[1][axis] + t * t * pts[2][axis]
    lo, hi = min(pts[0][axis], pts[-1][axis]), max(pts[0][axis], pts[-1][axis])
    best, bt = 0.5, None
    for i in range(1, 200):
        t = i / 200
        v = at(t)
        d = max(lo - v, v - hi)
        if d > best:
            best, bt = d, t
    return bt


def _corner_curve(p, prev, nxt, r_units, quad):
    la, lb = math.hypot(p.x - prev.x, p.y - prev.y), math.hypot(nxt.x - p.x, nxt.y - p.y)
    r = min(r_units, 0.45 * la, 0.45 * lb)
    ua = ((prev.x - p.x) / la, (prev.y - p.y) / la) if la else (0, 0)
    ub = ((nxt.x - p.x) / lb, (nxt.y - p.y) / lb) if lb else (0, 0)
    p1 = (p.x + ua[0] * r, p.y + ua[1] * r)
    p2 = (p.x + ub[0] * r, p.y + ub[1] * r)
    if quad:
        return [p1, (p.x, p.y), p2]
    k = 0.5523
    return [p1, (p1[0] + (p.x - p1[0]) * k, p1[1] + (p.y - p1[1]) * k),
            (p2[0] + (p.x - p2[0]) * k, p2[1] + (p.y - p2[1]) * k), p2]


@register("outline.round_corners", tier=1, check=_check_round)
def round_corners(masters, ctx, radius: float, which: str = "all") -> None:
    """Round sharp line-to-line corners (radius in 1/1000 em, capped at 45% of each adjacent segment).
    Corners are chosen on the default master and the same points are added in every master, so the
    masters stay compatible. Where a rounded corner bulges past its end points (apexes of A, V, W),
    the curve is split at its extreme point in every master, so extremes keep a point.
    Gives soft terminals and corners to any face."""
    from fontTools.misc.bezierTools import splitCubicAtT, splitQuadraticAtT
    from ufoLib2.objects import Point
    default = masters[ctx.default_master]
    r_units = radius * default.info.unitsPerEm / 1000
    quad = any(p.type == "qcurve" for g in default for c in g.contours for p in c.points)
    # plan on the default master: (point index, split axis or None) per contour
    # corners are chosen on the default master; whether to split a rounded corner at its extreme is
    # decided over ALL masters (a tip that barely bulges in one master can bulge a lot in another)
    plan, shape = {}, {}
    for g in default:
        if not g.contours:
            continue
        corners = _corners(g, which)
        if not corners:
            continue
        shape[g.name] = [len(c.points) for c in g.contours]
        same = [f[g.name] for f in masters if g.name in f and [len(c.points) for c in f[g.name].contours] == shape[g.name]]
        cm = {}
        for ci, idxs in corners.items():
            entries = []
            for i in idxs:
                bx = by = 0.0
                for mg in same:
                    pts = mg.contours[ci].points
                    n = len(pts)
                    curve = _corner_curve(pts[i], pts[(i - 1) % n], pts[(i + 1) % n], r_units, quad)
                    bx, by = max(bx, _bulge(curve, 0)), max(by, _bulge(curve, 1))
                axis = None if max(bx, by) <= 0.5 else (1 if by >= bx else 0)
                entries.append((i, axis))
            cm[ci] = entries
        plan[g.name] = cm
    total = splits = 0
    for f in masters:
        for name, cmap in plan.items():
            if name not in f:
                continue
            g = f[name]
            if [len(c.points) for c in g.contours] != shape[name]:
                continue  # empty or different in this master: it doesn't take part in this glyph's interpolation
            for ci, entries in cmap.items():
                pts = g.contours[ci].points
                n = len(pts)
                orig = [Point(p.x, p.y, type=p.type) for p in pts]  # neighbours come from the untouched contour
                for i, axis in sorted(entries, reverse=True):
                    p, prev, nxt = orig[i], orig[(i - 1) % n], orig[(i + 1) % n]
                    curve = _corner_curve(p, prev, nxt, r_units, quad)
                    if axis is None:
                        segs = [curve]
                    else:
                        t = _extremum_t(curve, axis) or 0.5
                        segs = list(splitQuadraticAtT(*curve, t) if quad else splitCubicAtT(*curve, t))
                    new = [Point(*segs[0][0], type="line")]
                    for seg in segs:
                        new += [Point(*c, type=None) for c in seg[1:-1]]
                        new.append(Point(*seg[-1], type="qcurve" if quad else "curve"))
                    pts[i:i + 1] = new
                    if f is default:
                        total += 1
                        splits += axis is not None
    ctx.log.append(f"outline.round_corners r={radius}/1000 em ({which}): {total} corners ({splits} split at extremes) "
                   f"in {len(plan)} glyphs per master")


# ------------------------------------------------------------------ spacing.scale
def _check_spacing(masters, args):
    _num(args, "factor", 0.5, 1.6)


@register("spacing.scale", tier=1, check=_check_spacing)
def spacing_scale(masters, ctx, factor: float) -> None:
    """Scale every glyph's sidebearings (and kerning) by a factor: proportional tightening (<1) or
    loosening (>1), the way a designer re-spaces, rather than uniform tracking."""
    for f in masters:
        layer = _layer(f)
        orig = {}
        for g in f:
            if g.width > 0:
                b = g.getBounds(layer)
                if b:
                    orig[g.name] = (b.xMin, g.width - b.xMax, b.xMax - b.xMin)
        simple = [n for n in orig if f[n].contours and not f[n].components]
        for n in simple:
            lsb, rsb, ink = orig[n]
            g = f[n]
            move_glyph(g, dx=lsb * factor - lsb)
            g.width = lsb * factor + ink + rsb * factor
        for n in orig:
            if n in simple:
                continue
            g = f[n]
            lsb, rsb, ink = orig[n]
            b = g.getBounds(layer)
            if not b:
                continue
            dx = lsb * factor - b.xMin
            for c in g.contours:
                for p in c.points:
                    p.x += dx
            _shift_components(g, dx=dx)
            for a in g.anchors:
                a.x += dx
            g.width = lsb * factor + ink + rsb * factor
        for pair in list(f.kerning.keys()):
            f.kerning[pair] = round(f.kerning[pair] * factor)
        ctx.log.append(f"spacing.scale master {f.name}: sidebearings and kerning x{factor}")


# ------------------------------------------------------------------ outline.slant
def _check_slant(masters, args):
    _num(args, "angle", 3, 20)


@register("outline.slant", tier=1, check=_check_slant)
def slant(masters, ctx, angle: float) -> None:
    """Synthetic oblique for fonts without a drawn italic: shear every outline, anchor and component
    by angle degrees about half the x-height (keeps sidebearings balanced), and mark the font italic.
    Used for italic companions when the base has no italic; a drawn italic is always preferred."""
    t = math.tan(math.radians(angle))
    for f in masters:
        y0 = zones(f)["xh"] / 2
        for g in f:
            for c in g.contours:
                for p in c.points:
                    p.x += t * (p.y - y0)
            for a in g.anchors:
                a.x += t * (a.y - y0)
            for comp in g.components:
                tr = comp.transformation
                comp.transformation = Transform(tr[0], tr[1], tr[2], tr[3], tr[4] + t * tr[5], tr[5])
        if f.is_default_layer:
            f.info.italicAngle = -angle
            f.info.postscriptSlantAngle = -angle
            sm = (f.info.styleMapStyleName or "regular").lower()
            f.info.styleMapStyleName = "bold italic" if "bold" in sm else "italic"
        ctx.log.append(f"outline.slant master {f.name}: {angle} degrees")


# ------------------------------------------------------------------ axes.synthesize_weight
def _check_synth(masters, args):
    lo, hi = _num(args, "min", 100, 500, 300), _num(args, "max", 500, 1000, 800)
    if lo >= hi:
        raise OpError("axes.synthesize_weight: min must be below max")
    _num(args, "lighter", 0.1, 0.55, 0.45)  # thinning further folds outlines at joins
    _num(args, "heavier", 0.2, 1.5, 1.2)


@register("axes.synthesize_weight", tier=1, check=_check_synth)
def synthesize_weight(masters, ctx, min: float = 300, max: float = 800, lighter: float = 0.45, heavier: float = 1.2) -> None:
    """Make a single-weight face a weight family: every master keeps its own weight on a new wght
    axis, and gets a light copy at `min` (stems thinned by `lighter`) and a heavy copy at `max` (stems
    thickened by `heavier`), made with point-preserving emboldening so all masters interpolate.
    Structural: the build adds the masters to the designspace (it must be the first outline op).
    Drawn weights are always better; use this when the base ships one weight."""
    raise OpError("axes.synthesize_weight is applied by the build, not as a plain op")  # see build._synthesize_weight
