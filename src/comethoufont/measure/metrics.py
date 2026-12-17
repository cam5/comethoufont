"""Per-font measurements: a small, explainable feature vector. All values are ratios (scale-free),
taken at the font's regular location (wght 400 when the font varies in weight, other axes default).

    xh_cap    x-height / cap height                      (tall x-height -> bigger, friendlier, 70s)
    stem      n left stem / cap height                   (weight)
    contrast  o: thinnest (top) / thickest (side) stroke  (1 = monoline, 0.2 = Didone)
    width     letter-frequency-weighted lowercase advance / cap height
    aperture  share of rays from inside c and e that escape without hitting ink (open vs closed)
    asc       ascender (d top) / cap height
    desc      descender depth (p bottom) / cap height
    spacing   (n sidebearings) / (n inner counter width)  (tight < 1 < loose)
    corners   sharp corners (turn > 35 deg) per letter in "aehnorstEHR"  (soft/rounded low, angular high)
    slant     italic angle (degrees)

Validated by ordering tests against well-known fonts (tests/test_measure.py)."""
from __future__ import annotations

import math

from fontTools.ttLib import TTFont

from .geometry import bounds, polygons, spans

FEATURES = ["xh_cap", "stem", "contrast", "width", "aperture", "asc", "desc", "spacing", "corners"]
CORNER_CHARS = "aehnorstEHR"
# English letter frequencies (%), for a width that reflects running text
FREQ = dict(zip("etaoinshrdlcumwfgypbvkjxqz",
                [12.7, 9.1, 8.2, 7.5, 7.0, 6.7, 6.3, 6.1, 6.0, 4.3, 4.0, 2.8, 2.8, 2.4, 2.4, 2.2, 2.0, 2.0, 1.9, 1.5,
                 1.0, 0.8, 0.15, 0.15, 0.10, 0.07]))


def regular_location(tt: TTFont) -> dict | None:
    if "fvar" not in tt:
        return None
    loc = {a.axisTag: a.defaultValue for a in tt["fvar"].axes}
    w = next((a for a in tt["fvar"].axes if a.axisTag == "wght"), None)
    if w and w.minValue <= 400 <= w.maxValue:
        loc["wght"] = 400.0
    return loc


class _Ctx:
    def __init__(self, tt, loc):
        self.tt, self.loc = tt, loc
        self.cmap = tt.getBestCmap()
        self.gs = tt.getGlyphSet(location=loc) if loc else tt.getGlyphSet()
        self._p = {}

    def g(self, ch):
        return self.cmap.get(ord(ch))

    def polys(self, ch):
        if ch not in self._p:
            name = self.g(ch)
            self._p[ch] = polygons(self.tt, name, self.loc) if name else None
        return self._p[ch]

    def adv(self, ch):
        name = self.g(ch)
        return self.gs[name].width if name else None


def _raster(polys, size=160):
    """Glyph ink as a boolean array (rows top->bottom) fitted to its bbox, plus the mapping."""
    import numpy as np
    import skia
    x0, y0, x1, y1 = bounds(polys)
    sc = (size - 4) / max(x1 - x0, y1 - y0, 1)
    path = skia.Path()
    for poly in polys:
        path.moveTo((poly[0][0] - x0) * sc + 2, size - 2 - (poly[0][1] - y0) * sc)
        for x, y in poly[1:]:
            path.lineTo((x - x0) * sc + 2, size - 2 - (y - y0) * sc)
        path.close()
    surf = skia.Surface(size, size)
    cv = surf.getCanvas()
    cv.clear(skia.ColorBLACK)
    cv.drawPath(path, skia.Paint(AntiAlias=False, Color=skia.ColorWHITE))
    ink = np.asarray(surf.makeImageSnapshot().toarray()[:, :, 0]) > 127
    w, h = int((x1 - x0) * sc) + 4, int((y1 - y0) * sc) + 4
    return ink, (x0, y0, sc, size, w, h)


def _aperture(polys, start_frac=0.5, n=180) -> float | None:
    """Fraction of rays from a point inside the counter that reach the glyph's bbox edge without ink."""
    import numpy as np
    if not polys or not bounds(polys):
        return None
    ink, (x0, y0, sc, size, w, h) = _raster(polys)
    cx = w // 2
    start = None
    for f in (start_frac, 0.4, 0.6, 0.3, 0.7, 0.35, 0.65):
        cy = size - 2 - int(h * f)
        if 0 <= cy < size and not ink[cy, cx]:
            start = (cx, cy)
            break
    if start is None:
        return None
    sx, sy = start
    top = size - h
    escaped = 0
    for k in range(n):
        dx, dy = math.cos(2 * math.pi * k / n), math.sin(2 * math.pi * k / n)
        x, y = float(sx), float(sy)
        while True:
            x += dx
            y += dy
            ix, iy = int(round(x)), int(round(y))
            if ix < 2 or ix >= w - 2 or iy < top + 2 or iy >= size - 2:
                escaped += 1
                break
            if ink[iy, ix]:
                break
    return escaped / n


def _sharp_corners(polys, min_turn=35.0, min_len_frac=0.01) -> int:
    """Vertices of the flattened outline where direction turns by more than min_turn degrees.
    Curves are sampled finely, so smooth curves never trigger; tiny segments are skipped."""
    b = bounds(polys)
    if not b:
        return 0
    min_len = max(b[2] - b[0], b[3] - b[1]) * min_len_frac
    n = 0
    for poly in polys:
        pts = [p for i, p in enumerate(poly) if i == 0 or math.dist(p, poly[i - 1]) > 1e-6]
        m = len(pts)
        for i in range(m):
            a, p, c = pts[i - 1], pts[i], pts[(i + 1) % m]
            v1, v2 = (p[0] - a[0], p[1] - a[1]), (c[0] - p[0], c[1] - p[1])
            l1, l2 = math.hypot(*v1), math.hypot(*v2)
            if l1 < min_len or l2 < min_len:
                continue
            cos = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
            if math.degrees(math.acos(cos)) > min_turn:
                n += 1
    return n


def measure(tt: TTFont, location: dict | None = "regular") -> dict:
    loc = regular_location(tt) if location == "regular" else location
    c = _Ctx(tt, loc)
    out: dict = {"location": loc}
    def top(ch):
        p = c.polys(ch)
        b = bounds(p) if p else None
        return b[3] if b else None
    def bottom(ch):
        p = c.polys(ch)
        b = bounds(p) if p else None
        return b[1] if b else None
    cap, xh = top("H"), top("x")
    if not cap or not xh:
        return out | {k: None for k in FEATURES}
    out["xh_cap"] = xh / cap
    # stem
    sp = spans(c.polys("n"), y=xh / 2) if c.polys("n") else []
    out["stem"] = (sp[0][1] - sp[0][0]) / cap if sp else None
    # contrast on o
    po = c.polys("o")
    if po:
        b = bounds(po)
        side = spans(po, y=(b[1] + b[3]) / 2)
        topv = spans(po, x=(b[0] + b[2]) / 2)
        thick = (side[0][1] - side[0][0]) if side else None
        thin = (topv[-1][1] - topv[-1][0]) if topv else None
        out["contrast"] = (thin / thick) if thick and thin else None
    else:
        out["contrast"] = None
    # width
    tot = wsum = 0.0
    for ch, f in FREQ.items():
        a = c.adv(ch)
        if a:
            tot += a * f
            wsum += f
    out["width"] = (tot / wsum) / cap if wsum else None
    # aperture
    aps = [x for x in (_aperture(c.polys("c"), 0.5) if c.polys("c") else None,
                       _aperture(c.polys("e"), 0.3) if c.polys("e") else None) if x is not None]
    out["aperture"] = sum(aps) / len(aps) if aps else None
    out["asc"] = (top("d") / cap) if top("d") else None
    out["desc"] = (-bottom("p") / cap) if bottom("p") is not None else None
    # spacing
    if sp and len(sp) >= 2:
        adv = c.adv("n")
        gap = sp[1][0] - sp[0][1]
        out["spacing"] = (sp[0][0] + (adv - sp[-1][1])) / gap if gap > 0 else None
    else:
        out["spacing"] = None
    cn = [_sharp_corners(c.polys(ch)) for ch in CORNER_CHARS if c.polys(ch)]
    out["corners"] = sum(cn) / len(cn) if cn else None
    out["slant"] = float(tt["post"].italicAngle) if "post" in tt else 0.0
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in out.items()}


# Median n-stem / cap-height at each weight, measured across 30 variable sans and serif families from the
# corpus (factory calibration, 2026-12-17). Used to place a single-weight face on a synthesized wght
# axis and to aim its light/heavy masters at typical stems for their weights.
STEM_BY_WEIGHT = {100: 0.0378, 200: 0.0645, 300: 0.0907, 400: 0.1204, 500: 0.1439, 600: 0.1716,
                  700: 0.1975, 800: 0.2308, 900: 0.2694}


def stem_for_weight(w: float) -> float:
    ks = sorted(STEM_BY_WEIGHT)
    w = min(max(w, ks[0]), 1000)
    if w >= 900:
        return STEM_BY_WEIGHT[900] + (w - 900) * (STEM_BY_WEIGHT[900] - STEM_BY_WEIGHT[800]) / 100
    lo = max(k for k in ks if k <= w)
    hi = min(k for k in ks if k >= w)
    return STEM_BY_WEIGHT[lo] if lo == hi else STEM_BY_WEIGHT[lo] + (w - lo) * (STEM_BY_WEIGHT[hi] - STEM_BY_WEIGHT[lo]) / (hi - lo)


def weight_for_stem(stem_ratio: float) -> float:
    """Inverse of stem_for_weight, clamped to 100..1000."""
    lo, hi = 100.0, 1000.0
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if stem_for_weight(mid) < stem_ratio else (lo, mid)
    return round((lo + hi) / 2)
