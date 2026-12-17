"""Exact-enough outline geometry: flatten glyph contours to polygons, cast horizontal/vertical rays,
and get ink spans. Numbers, not pictures. Units are font units at the font's default location
(or at `location` for variable fonts)."""
from __future__ import annotations

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.ttLib import TTFont

STEPS = 24  # samples per curve segment; error well under 1 unit at text sizes


def _quad(p0, p1, p2, n=STEPS):
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in (i / n for i in range(1, n + 1))]


def _cubic(p0, p1, p2, p3, n=STEPS):
    out = []
    for i in range(1, n + 1):
        t = i / n
        mt = 1 - t
        out.append((mt ** 3 * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t ** 3 * p3[0],
                    mt ** 3 * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def polygons(font: TTFont, glyph: str, location: dict | None = None) -> list[list[tuple[float, float]]]:
    gs = font.getGlyphSet(location=location) if location else font.getGlyphSet()
    pen = DecomposingRecordingPen(gs)
    gs[glyph].draw(pen)
    return polygons_from_pen(pen.value)


def ufo_polygons(layer, name: str) -> list[list[tuple[float, float]]]:
    """Polygons of a UFO glyph (ufoLib2 layer), components decomposed."""
    pen = DecomposingRecordingPen(layer)
    layer[name].draw(pen)
    return polygons_from_pen(pen.value)


def polygons_from_pen(value) -> list[list[tuple[float, float]]]:
    polys, cur, start = [], [], None
    for op, args in value:
        if op == "moveTo":
            cur, start = [args[0]], args[0]
        elif op == "lineTo":
            cur.append(args[0])
        elif op == "qCurveTo":
            pts = list(args)
            if pts[-1] is None:  # all-off-curve contour
                pts = pts[:-1]
                implied = ((pts[-1][0] + pts[0][0]) / 2, (pts[-1][1] + pts[0][1]) / 2)
                cur = [implied]
                pts = pts + [implied]
            p0 = cur[-1]
            offs, end = pts[:-1], pts[-1]
            for i, c in enumerate(offs):
                nxt = end if i == len(offs) - 1 else ((c[0] + offs[i + 1][0]) / 2, (c[1] + offs[i + 1][1]) / 2)
                cur += _quad(p0, c, nxt)
                p0 = nxt
        elif op == "curveTo":
            cur += _cubic(cur[-1], *args)
        elif op in ("closePath", "endPath"):
            if len(cur) > 2:
                polys.append(cur)
            cur = []
    return polys


def signed_area(poly) -> float:
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]))


def _crossings(polys, y=None, x=None):
    """Positions where a horizontal (y=...) or vertical (x=...) line crosses contours, with winding sign."""
    out = []
    for poly in polys:
        for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
            if y is not None:
                if (y0 <= y < y1) or (y1 <= y < y0):
                    out.append((x0 + (y - y0) * (x1 - x0) / (y1 - y0), 1 if y1 > y0 else -1))
            else:
                if (x0 <= x < x1) or (x1 <= x < x0):
                    out.append((y0 + (x - x0) * (y1 - y0) / (x1 - x0), 1 if x1 > x0 else -1))
    return sorted(out)


def spans(polys, y=None, x=None) -> list[tuple[float, float]]:
    """Ink spans along a line, nonzero winding. Horizontal line at y gives x-spans; vertical at x gives y-spans."""
    res, wind, start = [], 0, None
    for pos, d in _crossings(polys, y=y, x=x):
        was = wind != 0
        wind += d
        if not was and wind != 0:
            start = pos
        elif was and wind == 0:
            res.append((start, pos))
    return res


def bounds(polys):
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None
