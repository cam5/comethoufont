"""Invariant checks: candidate vs reference, numbers not pictures.

The reference is the same recipe with only the axis ops (axes.limit / axes.unhide), i.e. the base
configured identically. Anything the remaining ops changed shows up as a difference; checks decide
which differences are intended (tracking moves sidebearings uniformly) and which are damage.

Each check returns {"check", "status": pass|warn|fail, "detail", "data"}.
"""
from __future__ import annotations

import copy, itertools, math

from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

from ..measure.geometry import bounds, polygons, signed_area, spans

LC_STEMS = "nhmu"
STEM_TOL = 0.04          # relative spread allowed within n/h/m/u left stems
SB_PAIRS = [("n", "h"), ("n", "m"), ("o", "c"), ("H", "I"), ("O", "C")]
KERN_PAIRS = ["AV", "VA", "To", "Ty", "LT", "Yo", "P.", "F,", "Te", "AT", "r.", "y,"]


def _g(tt, ch):
    return tt.getBestCmap().get(ord(ch))


def _res(check, status, detail, **data):
    return {"check": check, "status": status, "detail": detail, "data": data}


def intended_letters(r: dict) -> set[str]:
    """Letters a recipe changes on purpose (Tier 2 targets): shape checks report them, not flag them."""
    out = set()
    for o in r["ops"]:
        a = o.get("args", {})
        if o["op"] == "glyph.swap":
            out |= {k for k in a.get("map", {}) if len(k) == 1}
        elif o["op"] == "glyph.transplant":
            out |= {k for k in a.get("glyphs", {}) if len(k) == 1}
    return out


def ref_recipe(r: dict) -> dict:
    """The comparison recipe: axis ops only, renamed to a neutral name."""
    from ..ops import get
    rr = copy.deepcopy(r)
    if any(get(o["op"], o.get("v", 1)).tier >= 1 for o in r["ops"]):
        rr["base"]["build_from"] = "upstream"  # compare against the unmodified sources, built the same way
    rr["ops"] = [o for o in rr["ops"] if o["op"] in ("axes.synthesize_weight", "axes.limit", "axes.unhide")]
    rr["ops"].append({"op": "names.rename", "v": 1, "args": {"family": "Reference Build"}})
    rr["outputs"] = {**rr["outputs"], "italic": "none", "weights": "single"}  # a comparison, not a deliverable
    rr["name"] = {"family": "Reference Build"}
    return rr


# ---------------------------------------------------------------- geometry helpers
def x_height(tt):
    g = _g(tt, "x")
    b = bounds(polygons(tt, g)) if g else None
    return b[3] if b else tt["OS/2"].sxHeight


def cap_height(tt):
    g = _g(tt, "H")
    b = bounds(polygons(tt, g)) if g else None
    return b[3] if b else tt["OS/2"].sCapHeight


def left_stem(tt, ch, y):
    g = _g(tt, ch)
    if not g:
        return None
    sp = spans(polygons(tt, g), y=y)
    return (sp[0][1] - sp[0][0]) if sp else None


def sidebearings(tt, ch):
    g = _g(tt, ch)
    if not g:
        return None
    b = bounds(polygons(tt, g))
    adv = tt["hmtx"][g][0]
    if not b:
        return None
    return b[0], adv - b[2]


# ---------------------------------------------------------------- checks
def check_stems(c: TTFont, r: TTFont, **opts):
    out = {}
    for name, tt in (("candidate", c), ("reference", r)):
        y = x_height(tt) / 2
        st = {ch: left_stem(tt, ch, y) for ch in LC_STEMS}
        st = {k: v for k, v in st.items() if v}
        spread = (max(st.values()) - min(st.values())) / max(st.values()) if len(st) > 1 else 0
        out[name] = {"stems": {k: round(v, 1) for k, v in st.items()}, "spread": round(spread, 4)}
    worse = out["candidate"]["spread"] - out["reference"]["spread"]
    status = "pass" if worse <= 0.01 or out["candidate"]["spread"] <= STEM_TOL else ("warn" if worse <= 0.03 else "fail")
    return _res("stem_consistency", status,
                f"n/h/m/u left-stem spread {out['candidate']['spread']:.1%} (reference {out['reference']['spread']:.1%})", **out)


def check_overshoot(c: TTFont, r: TTFont, **opts):
    def ov(tt):
        xh, ch = x_height(tt), cap_height(tt)
        bo = bounds(polygons(tt, _g(tt, "o")))
        bO = bounds(polygons(tt, _g(tt, "O")))
        return {"o_below": -bo[1], "o_above": bo[3] - xh, "O_below": -bO[1], "O_above": bO[3] - ch}
    oc, orf = ov(c), ov(r)
    bad = [k for k in oc if oc[k] <= 0 < orf[k] or (orf[k] > 0 and not 0.5 <= oc[k] / orf[k] <= 1.5)]
    return _res("overshoot", "fail" if bad else "pass",
                "overshoots preserved" if not bad else f"overshoot lost or distorted: {', '.join(bad)}",
                candidate={k: round(v, 1) for k, v in oc.items()}, reference={k: round(v, 1) for k, v in orf.items()})


def check_sidebearings(c: TTFont, r: TTFont, **opts):
    """Matching shapes keep matching sidebearings, and every glyph's change is the same (uniform tracking)."""
    issues, data = [], {}
    for a, b in SB_PAIRS:
        sa, sb = sidebearings(c, a), sidebearings(c, b)
        ra, rb = sidebearings(r, a), sidebearings(r, b)
        if None in (sa, sb, ra, rb):
            continue
        dc, dr = sa[0] - sb[0], ra[0] - rb[0]
        data[f"{a}-{b} lsb diff"] = (round(dc, 1), round(dr, 1))
        if abs(dc - dr) > max(4, 0.004 * c["head"].unitsPerEm):
            issues.append(f"{a}/{b} left sidebearings diverged ({dc:+.0f} vs {dr:+.0f} in reference)")
    # uniformity of the change: advance deltas across a sample of letters
    deltas = []
    for ch in "anoHOdpe0":
        gc, gr = _g(c, ch), _g(r, ch)
        if gc and gr:
            deltas.append(c["hmtx"][gc][0] - r["hmtx"][gr][0])
    if deltas and max(deltas) - min(deltas) > 2 and not opts.get("outline"):
        issues.append(f"advance changes are not uniform across letters: {sorted(set(deltas))}")
    data["advance_deltas"] = sorted(set(deltas))
    return _res("sidebearings", "fail" if issues else "pass", "; ".join(issues) or "matching shapes keep matching sidebearings", **data)


def _pair_by_position(pc, pr):
    """Greedy pairing of two equally long contour lists by position AND size -> [(area_c, area_r)].
    Centroid distance (relative to contour size) separates a counter from an accent; the area ratio
    separates concentric contours (o, 0, ring, @) that share a centroid."""
    def cen(p):
        return (sum(x for x, _ in p) / len(p), sum(y for _, y in p) / len(p))
    cc, cr = [cen(p) for p in pc], [cen(p) for p in pr]
    ac, ar = [abs(signed_area(p)) + 1 for p in pc], [abs(signed_area(p)) + 1 for p in pr]
    def cost(i, j):
        return math.dist(cc[i], cr[j]) / math.sqrt(ar[j]) + abs(math.log(ac[i] / ar[j]))
    pairs = sorted((cost(i, j), i, j) for i in range(len(pc)) for j in range(len(pr)))
    used_i, used_j, out = set(), set(), []
    for _, i, j in pairs:
        if i in used_i or j in used_j:
            continue
        used_i.add(i)
        used_j.add(j)
        out.append((signed_area(pc[i]), signed_area(pr[j])))
    return out


def _using(tt: TTFont, names: set[str]) -> set[str]:
    """Glyphs that are, or are built from (via components, recursively), any of names."""
    if not names or "glyf" not in tt:
        return set(names)
    glyf = tt["glyf"]
    memo = {}
    def uses(g):
        if g in memo:
            return memo[g]
        memo[g] = False
        gl = glyf[g]
        memo[g] = g in names or (gl.isComposite() and any(uses(x.glyphName) for x in gl.components))
        return memo[g]
    return {g for g in tt.getGlyphOrder() if uses(g)}


def check_contours(c: TTFont, r: TTFont, **opts):
    """Contour direction and count per glyph, across all glyphs both fonts share."""
    shared = sorted(set(c.getGlyphOrder()) & set(r.getGlyphOrder()))
    intended = set(opts.get("intended") or ())
    skip = _using(c, {_g(c, ch) for ch in intended if _g(c, ch)})  # redrawn on purpose
    if intended:  # accented forms the build decomposed (à = a + grave) are redrawn too
        import unicodedata
        for cp, name in c.getBestCmap().items():
            d = unicodedata.normalize("NFD", chr(cp))
            if len(d) > 1 and d[0] in intended:
                skip.add(name)
    flipped, recounted = [], []
    for g in shared:
        if g in skip:
            continue
        try:
            pc, pr = polygons(c, g), polygons(r, g)
        except Exception:
            continue
        if len(pc) != len(pr):
            recounted.append(g)
            continue
        # pair contours by position (nearest centroids), not index or size: reordering contours, or a
        # counter and an accent swapping size order, is not damage; reversing a contour is
        if any((a > 0) != (b > 0) for a, b in _pair_by_position(pc, pr) if abs(b) > 1):
            flipped.append(g)
    status = "fail" if flipped or recounted else "pass"
    return _res("contours", status,
                f"{len(flipped)} glyphs with reversed contours, {len(recounted)} with changed contour count (of {len(shared)})",
                flipped=flipped[:20], recounted=recounted[:20])


def _missing_extrema(tt) -> set[str]:
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    gs = tt.getGlyphSet()
    bad = set()
    for g in tt.getGlyphOrder():
        pen = DecomposingRecordingPen(gs)
        gs[g].draw(pen)
        ons = [a[-1] for op, a in pen.value if a and a[-1] is not None]
        if not ons:
            continue
        b = bounds(polygons(tt, g))
        ob = (min(p[0] for p in ons), min(p[1] for p in ons), max(p[0] for p in ons), max(p[1] for p in ons))
        if b and any(abs(x - y) > 1.5 for x, y in zip(b, ob)):
            bad.add(g)
    return bad


def check_extrema(c: TTFont, r: TTFont, **opts):
    """Points at extrema: glyphs whose curves bulge past their on-curve points. Compared with the
    reference: a few new ones warn (named), widespread new ones (>5 and >2% of glyphs) fail."""
    mc, mr = _missing_extrema(c), _missing_extrema(r)
    new = sorted(mc - mr)
    limit = max(5, 0.02 * len(c.getGlyphOrder()))
    status = "fail" if len(new) > limit else ("warn" if new else "pass")
    return _res("extrema", status, f"glyphs missing extreme points: {len(mc)} (reference {len(mr)})"
                + (f"; new: {', '.join(new[:8])}" if new else ""), candidate=len(mc), reference=len(mr), new=new[:30])


def check_composites(c: TTFont, r: TTFont, **opts):
    if "glyf" not in c or "glyf" not in r:
        return _res("composites", "pass", "no glyf table", )
    gc, gr = c["glyf"], r["glyf"]
    broken, moved = [], []
    for g in set(c.getGlyphOrder()) & set(r.getGlyphOrder()):
        a, b = gc[g], gr[g]
        if b.isComposite():
            if not a.isComposite():
                broken.append(g)
                continue
            ca = [(x.glyphName, x.x, x.y) for x in a.components]
            cb = [(x.glyphName, x.x, x.y) for x in b.components]
            if [x[0] for x in ca] != [x[0] for x in cb]:
                broken.append(g)
            elif ca != cb:
                moved.append(g)
    anchors_ok = True
    if "GPOS" in r and "GPOS" not in c:
        anchors_ok = False
    status = "fail" if broken or not anchors_ok else ("warn" if moved and not opts.get("outline") else "pass")
    return _res("composites_anchors", status,
                f"{len(broken)} composites broken, {len(moved)} with moved components; GPOS {'kept' if anchors_ok else 'LOST'}",
                broken=sorted(broken)[:20], moved=sorted(moved)[:20])


def _pair_gap(tt, a, b):
    """Horizontal gap (font units) between the ink of a and b set next to each other, with kerning."""
    import uharfbuzz as hb
    from ..fontio import to_bytes
    data = getattr(tt, "_cmtf_bytes", None)
    if data is None:
        data = to_bytes(tt)
        tt._cmtf_bytes = data
    face = hb.Face(data)
    font = hb.Font(face)
    buf = hb.Buffer()
    buf.add_str(a + b)
    buf.guess_segment_properties()
    hb.shape(font, buf, {"kern": True})
    pos = buf.glyph_positions
    ga, gb = tt.getGlyphOrder()[buf.glyph_infos[0].codepoint], tt.getGlyphOrder()[buf.glyph_infos[1].codepoint]
    pa, pb = polygons(tt, ga), polygons(tt, gb)
    if not pa or not pb:
        return None
    xa = pos[0].x_advance
    # closest horizontal approach over shared heights
    ba, bb = bounds(pa), bounds(pb)
    lo, hi = max(ba[1], bb[1]), min(ba[3], bb[3])
    if hi <= lo:
        return None
    best = math.inf
    for i in range(1, 40):
        y = lo + (hi - lo) * i / 40
        sa, sb = spans(pa, y=y), spans(pb, y=y)
        if sa and sb:
            best = min(best, (xa + sb[0][0]) - sa[-1][1])
    return None if best == math.inf else best


def check_kerning(c: TTFont, r: TTFont, **opts):
    """Critical pairs must not collide after re-spacing (gap below -3% em) unless they already did."""
    upem = c["head"].unitsPerEm
    bad, data = [], {}
    for p in KERN_PAIRS:
        if not all(_g(c, ch) for ch in p):
            continue
        gc, gr = _pair_gap(c, *p), _pair_gap(r, *p)
        if gc is None or gr is None:
            continue
        data[p] = (round(gc), round(gr))
        if gc < -0.03 * upem and gc < gr - 2:
            bad.append(p)
    return _res("kerning", "fail" if bad else "pass", f"colliding pairs: {', '.join(bad)}" if bad else "no new collisions in critical pairs", gaps=data)


def check_vmetrics(c: TTFont, r: TTFont, **opts):
    os2, hh, head = c["OS/2"], c["hhea"], c["head"]
    issues = []
    if os2.usWinAscent < head.yMax or os2.usWinDescent < -head.yMin:
        issues.append("win metrics clip the font's bounding box")
    if os2.fsSelection & 128 and (hh.ascent, hh.descent, hh.lineGap) != (os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap):
        issues.append("hhea and typo metrics differ while USE_TYPO_METRICS is on")
    return _res("vertical_metrics", "fail" if issues else "pass", "; ".join(issues) or "consistent, no clipping",
                hhea=(hh.ascent, hh.descent, hh.lineGap), typo=(os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap),
                win=(os2.usWinAscent, os2.usWinDescent))


def check_variations(c: TTFont, r: TTFont, **opts):
    """Masters stay compatible: instancing at every corner of the remaining design space works and keeps contour counts."""
    if "fvar" not in c:
        return _res("variations", "pass", "static font")
    axes = c["fvar"].axes
    corners = list(itertools.product(*[(a.minValue, a.maxValue) for a in axes]))[:32]
    probe = [_g(c, ch) for ch in "aegnoHRS&"]
    probe = [g for g in probe if g]
    base_counts = {g: len(polygons(c, g)) for g in probe}
    bad = []
    for corner in corners:
        loc = {a.axisTag: v for a, v in zip(axes, corner)}
        try:
            counts = {g: len(polygons(c, g, location=loc)) for g in probe}
        except Exception as e:  # noqa: BLE001
            bad.append(f"{loc}: {e}")
            continue
        if counts != base_counts:
            bad.append(f"{loc}: contour counts changed")
    return _res("variations", "fail" if bad else "pass", f"{len(corners)} corners instanced" + (f"; {len(bad)} problems" if bad else ""), problems=bad[:5])


def check_names(c: TTFont, base_family: str, rfn: list[str]):
    from ..license import forbidden_tokens
    import re
    toks = forbidden_tokens(base_family, rfn)
    hits = []
    for rec in c["name"].names:
        if rec.nameID in (0, 8, 9, 10, 11, 12, 13, 14):
            continue
        flat = re.sub(r"[^a-z0-9]", "", rec.toUnicode().lower())
        if any(t in flat for t in toks):
            hits.append(rec.nameID)
    has_lic = bool(c["name"].getDebugName(13)) and bool(c["name"].getDebugName(0))
    issues = ([f"name IDs {sorted(set(hits))} contain the base name or an RFN"] if hits else []) + ([] if has_lic else ["copyright or licence name entry missing"])
    return _res("names_licence", "fail" if issues else "pass", "; ".join(issues) or "renamed; copyright and licence kept")


DRIFT_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def _mask(tt, glyph, size=64):
    """Glyph rasterised into a size x size grid, centred on its bounding box, at the font's em scale."""
    import numpy as np
    import skia
    polys = polygons(tt, glyph)
    b = bounds(polys)
    if not b:
        return None
    s = size / tt["head"].unitsPerEm
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    path = skia.Path()
    for poly in polys:
        path.moveTo((poly[0][0] - cx) * s + size / 2, size / 2 - (poly[0][1] - cy) * s)
        for x, y in poly[1:]:
            path.lineTo((x - cx) * s + size / 2, size / 2 - (y - cy) * s)
        path.close()
    surf = skia.Surface(size, size)
    cv = surf.getCanvas()
    cv.clear(skia.ColorBLACK)
    cv.drawPath(path, skia.Paint(AntiAlias=True, Color=skia.ColorWHITE))
    return np.asarray(surf.makeImageSnapshot().toarray()[:, :, 0], dtype=float) / 255


def check_shape_drift(c: TTFont, r: TTFont, **opts):
    """Per-glyph shape change vs the reference (overlap of centred rasters). Intended edits move every
    glyph by a similar amount; a bug that hits only some glyphs shows up as an outlier."""
    import numpy as np
    scores = {}
    for ch in DRIFT_CHARS:
        gc, gr = _g(c, ch), _g(r, ch)
        if not gc or not gr:
            continue
        a, b = _mask(c, gc), _mask(r, gr)
        if a is None or b is None:
            continue
        inter, union = np.minimum(a, b).sum(), np.maximum(a, b).sum()
        scores[ch] = inter / union if union else 1.0
    if not scores:
        return _res("shape_drift", "pass", "no glyphs to compare")
    vals = np.array(list(scores.values()))
    med = float(np.median(vals))
    mad = float(np.median(np.abs(vals - med)))
    cut = med - max(0.06, 5 * mad)
    intended = set(opts.get("intended") or ())
    flagged = sorted((ch for ch, v in scores.items() if v < cut), key=lambda ch: scores[ch])
    out = [ch for ch in flagged if ch not in intended]
    meant = [ch for ch in flagged if ch in intended]
    status = "fail" if len(out) > 6 else ("warn" if out else "pass")
    return _res("shape_drift", status,
                f"median overlap with reference {med:.3f}" + (f"; outliers: {' '.join(out[:12])}" if out else "; no outliers")
                + (f"; changed on purpose (Tier 2): {' '.join(meant)}" if meant else ""),
                median=round(med, 4), outliers={ch: round(scores[ch], 3) for ch in out[:20]},
                intended={ch: round(scores[ch], 3) for ch in meant})


ALL = [check_stems, check_overshoot, check_sidebearings, check_contours, check_extrema, check_composites,
       check_kerning, check_vmetrics, check_variations, check_shape_drift]


def run_invariants(cand: TTFont, ref: TTFont, base_family: str, rfn: list[str], only: list[str] | None = None,
                   outline: bool = False, intended: set[str] | None = None) -> dict:
    """outline=True when the recipe has outline (Tier 1+) ops: advances may change non-uniformly by design."""
    results = []
    for fn in ALL:
        if only and fn.__name__.replace("check_", "") not in only:
            continue
        try:
            results.append(fn(cand, ref, outline=outline, intended=intended))
        except Exception as e:  # a check that crashes is a warning, never a silent pass
            results.append(_res(fn.__name__.replace("check_", ""), "warn", f"check could not run: {type(e).__name__}: {e}"))
    results.append(check_names(cand, base_family, rfn))
    worst = "fail" if any(x["status"] == "fail" for x in results) else "warn" if any(x["status"] == "warn" for x in results) else "pass"
    return {"status": worst, "checks": results}
