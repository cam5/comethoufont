"""Tier 2: signature glyphs. Always behind a human checkpoint: every op needs "approved": true in its
args, which the agent sets only after the person has seen a before/after proof and said yes.

- glyph.swap: give a letter the outlines of another glyph the same designer drew (g.alt, a.simple,
  ascript...) in every master. Composites (accented forms) follow automatically.
- glyph.transplant: bring letters in from a donor font (licence-checked like a base), matched per
  master to the target's zones (x-height / cap height), stem and horizontal stroke, and spaced with
  the target letter's own sidebearings. The donor's copyright is added to the output.
Both keep the glyph's name, so kerning groups and features keep working.
"""
from __future__ import annotations

import copy, unicodedata

from fontTools.pens.recordingPen import DecomposingRecordingPointPen
from fontTools.pens.pointPen import ReverseContourPointPen
from fontTools.pens.transformPen import TransformPointPen
from fontTools.ttLib import TTFont
from ufoLib2.objects import Contour, Point

from .. import OpError, register
from ..tier1.geom import embolden_contour, outer_sign, stem_x, stroke_y, zones
from ...measure.geometry import bounds, spans, ufo_polygons


def _approved(args):
    if args.get("approved") is not True:
        raise OpError("Tier 2 changes signature letters: show the person a before/after proof "
                      "(comethoufont compare base.recipe.json this.recipe.json) and set \"approved\": true only after they agree")


def _resolve(m, name_or_char: str) -> str | None:
    """A glyph name in this master, from a name or a single character."""
    if name_or_char in m:
        return name_or_char
    if len(name_or_char) == 1:
        cp = ord(name_or_char)
        for g in m.font.layers.defaultLayer:
            if cp in g.unicodes:
                return g.name
    return None


def _shift_accents(masters, target: str, old_cx: dict, new_cx: dict):
    """Composites built on the target (á = a + acutecomb): keep accents centred on the new shape."""
    for m in masters:
        dx = new_cx[id(m)] - old_cx[id(m)]
        if abs(dx) < 0.5:
            continue
        for g in m:
            if g.components and g.components[0].baseGlyph == target:
                for c in g.components[1:]:
                    t = c.transformation
                    c.transformation = type(t)(t[0], t[1], t[2], t[3], t[4] + dx, t[5])


def _ink_cx(m, name):
    b = bounds(ufo_polygons(m.glyphset, name))
    return (b[0] + b[2]) / 2 if b else 0.0


# ------------------------------------------------------------------ glyph.swap
def _check_swap(masters, args):
    _approved(args)
    mp = args.get("map")
    if not isinstance(mp, dict) or not mp:
        raise OpError('glyph.swap: give "map": {"a": "a.simple"} (letter or glyph name -> glyph name)')
    d = masters[0]
    for t, s in mp.items():
        if not _resolve(d, t):
            raise OpError(f"glyph.swap: no glyph for {t!r}")
        if not _resolve(d, s):
            raise OpError(f"glyph.swap: no glyph {s!r} in this font (see its alternates)")


@register("glyph.swap", tier=2, check=_check_swap)
def swap(masters, ctx, map: dict, approved: bool = False) -> None:
    """Replace a letter's drawing with another glyph from the same font (every master): e.g. make the
    single-storey g.alt the default g. Composites and kerning follow. Needs "approved": true."""
    for tkey, skey in map.items():
        old_cx, new_cx = {}, {}
        for m in masters:
            t, s = _resolve(m, tkey), _resolve(m, skey)
            if t is None:
                continue
            if s is None:
                raise OpError(f"glyph.swap: {skey!r} missing in master {m.name} while {tkey!r} exists there")
            old_cx[id(m)] = _ink_cx(m, t)
            src, dst = m[s], m[t]
            dst.clearContours()
            dst.clearComponents()
            src.drawPoints(dst.getPointPen())
            ratio = src.width / dst.width if dst.width else 1.0
            for a in dst.anchors:
                a.x *= ratio
            dst.width = src.width
            new_cx[id(m)] = _ink_cx(m, t)
        _shift_accents([m for m in masters if id(m) in old_cx], _resolve(masters[0], tkey), old_cx, new_cx)
        ctx.log.append(f"glyph.swap {tkey} <- {skey} in {len(old_cx)} masters")


# ------------------------------------------------------------------ glyph.transplant
def _check_transplant(masters, args):
    _approved(args)
    if not isinstance(args.get("donor"), str):
        raise OpError("glyph.transplant: donor must be a base key (any corpus family)")
    g = args.get("glyphs")
    if not isinstance(g, dict) or not g:
        raise OpError('glyph.transplant: give "glyphs": {"a": "a", "g": "g"} (target letter -> donor glyph name or letter)')


def _zone_for(ch: str) -> str:
    cat = unicodedata.category(ch) if len(ch) == 1 else "Ll"
    return "cap" if cat == "Lu" else "fig" if cat == "Nd" else "xh"


def _donor_metrics(tt: TTFont, loc):
    from ...measure.geometry import polygons
    cm = tt.getBestCmap()
    def top(ch):
        b = bounds(polygons(tt, cm[ord(ch)], loc))
        return b[3]
    xh, cap = top("x"), top("H")
    n = spans(polygons(tt, cm[ord("n")], loc), y=xh / 2)
    po = polygons(tt, cm[ord("o")], loc)
    b = bounds(po)
    ov = spans(po, x=(b[0] + b[2]) / 2)
    return {"xh": xh, "cap": cap, "fig": top("0") if ord("0") in cm else cap,
            "stem": n[0][1] - n[0][0], "hstroke": ov[-1][1] - ov[-1][0]}


@register("glyph.transplant", tier=2, check=_check_transplant)
def transplant(masters, ctx, donor: str, glyphs: dict, approved: bool = False) -> None:
    """Bring letters in from a donor font: per master, scale to the target's x-height/cap/figure
    height, match stem and horizontal stroke by emboldening, and keep the target letter's own
    sidebearings. The donor passes the same licence gate as a base; its copyright is credited and its
    Reserved Font Names are avoided. Needs "approved": true."""
    from ... import fetch, license as lic
    from ...measure.metrics import regular_location
    try:
        rep = lic.check_base(donor, fetch.base_font(donor)[1])
    except lic.LicenseError as e:
        raise OpError(f"glyph.transplant: donor licence: {e}") from e
    base_lic = getattr(ctx, "license_id", None)
    if base_lic and rep.license_id != base_lic:
        raise OpError(f"glyph.transplant: donor is {rep.license_id} but the base is {base_lic}; licences must match")
    ctx.rfn = sorted(set(ctx.rfn) | set(rep.rfn))
    ctx.donors.append({"key": donor, "family": fetch.base_info(donor)["family"], "copyright": rep.copyright,
                       "license": rep.license_id, "glyphs": sorted(glyphs)})
    _, dpath = fetch.base_font(donor)
    dtt = TTFont(dpath)
    dcm = dtt.getBestCmap()
    has_wght = "fvar" in dtt and any(a.axisTag == "wght" for a in dtt["fvar"].axes)
    base_loc = regular_location(dtt) or {}

    def donor_name(spec):
        if spec in dtt.getGlyphOrder():
            return spec
        if len(spec) == 1 and ord(spec) in dcm:
            return dcm[ord(spec)]
        raise OpError(f"glyph.transplant: donor {donor} has no glyph {spec!r}")

    for tkey, dspec in glyphs.items():
        dname = donor_name(dspec)
        zone_key = _zone_for(tkey if len(tkey) == 1 else "a")
        old_cx, new_cx, done = {}, {}, 0
        for m in masters:
            t = _resolve(m, tkey)
            if t is None:
                continue
            z = zones(m)
            tz = {"xh": z["xh"], "cap": z["cap"], "fig": z["cap"]}[zone_key]
            t_stem, t_h = stem_x(m), stroke_y(m)
            # choose the donor weight whose stem/zone ratio matches this master (variable donors)
            loc = dict(base_loc)
            if has_wght:
                a = next(a for a in dtt["fvar"].axes if a.axisTag == "wght")
                want = t_stem / tz
                lo, hi = a.minValue, a.maxValue
                for _ in range(18):
                    mid = (lo + hi) / 2
                    dm = _donor_metrics(dtt, {**loc, "wght": mid})
                    (lo, hi) = (mid, hi) if dm["stem"] / dm[zone_key] < want else (lo, mid)
                loc["wght"] = (lo + hi) / 2
            dm = _donor_metrics(dtt, loc or None)
            s = tz / dm[zone_key]
            dst = m[t]
            # contour direction convention of this font (UFO/PostScript: outer counter-clockwise)
            ref = dst if dst.contours else m[_resolve(m, "o") or t]
            want_sign = outer_sign(ref) if ref.contours else 1
            old_b = bounds(ufo_polygons(m.glyphset, t))
            old_lsb, old_rsb = (old_b[0], dst.width - old_b[2]) if old_b else (0, 0)
            old_cx[id(m)] = (old_b[0] + old_b[2]) / 2 if old_b else 0
            dst.clearContours()
            dst.clearComponents()
            rec = DecomposingRecordingPointPen(dtt.getGlyphSet(location=loc or None))
            dtt.getGlyphSet(location=loc or None)[dname].drawPoints(rec)
            rec.replay(TransformPointPen(dst.getPointPen(), (s, 0, 0, s, 0, 0)))
            if dst.contours and outer_sign(dst) != want_sign:  # TrueType donor into a PostScript-convention UFO
                dst.clearContours()
                rec.replay(TransformPointPen(ReverseContourPointPen(dst.getPointPen()), (s, 0, 0, s, 0, 0)))
            # match stems and horizontals (after scaling, the donor's are dm*s)
            sx, sy = t_stem - dm["stem"] * s, t_h - dm["hstroke"] * s
            sign = outer_sign(dst)
            for c in dst.contours:
                embolden_contour(c.points, sx, sy, sign)
            nb = bounds(ufo_polygons(m.glyphset, t))
            dx = old_lsb - nb[0]
            for c in dst.contours:
                for p in c.points:
                    p.x += dx
            old_w = dst.width
            dst.width = old_lsb + (nb[2] - nb[0]) + old_rsb
            for a in dst.anchors:
                a.x *= dst.width / old_w if old_w else 1
            new_cx[id(m)] = old_lsb + (nb[2] - nb[0]) / 2
            done += 1
        _shift_accents([m for m in masters if id(m) in old_cx], _resolve(masters[0], tkey), old_cx, new_cx)
        ctx.log.append(f"glyph.transplant {tkey} <- {donor}:{dname} in {done} masters")
