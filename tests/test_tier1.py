"""Tier 1: outline ops on upstream sources. Geometry unit tests are fast; one end-to-end build on
Bricolage (fontmake, ~30 s first run, cached sources afterwards) must pass every invariant."""
import pytest
import ufoLib2
from ufoLib2.objects import Glyph, Point, Contour, Component

from comethoufont import build as B, checks, fontio, recipe as rcp
from comethoufont.ops.tier1.geom import Master, embolden_contour, outer_sign, remap_y, knots_from, repair_component_mismatches
from comethoufont.measure.geometry import bounds, polygons_from_pen
from fontTools.pens.recordingPen import RecordingPen


def rect(x0, y0, x1, y1, ccw=True):
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if not ccw:
        pts.reverse()
    return Contour(points=[Point(x, y, type="line") for x, y in pts])


def test_embolden_rectangle_both_orientations():
    for ccw in (True, False):
        g = Glyph("r", contours=[rect(100, 0, 200, 500, ccw)])
        s = outer_sign(g)
        embolden_contour(g.contours[0].points, 20, 10, s)
        xs = [p.x for p in g.contours[0].points]; ys = [p.y for p in g.contours[0].points]
        assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((90, 210, -5, 505)), ccw
        assert len(g.contours[0].points) == 4  # structure kept


def test_embolden_counter_shrinks():
    """A counter (inner contour, opposite direction) must get smaller when the glyph gets bolder."""
    g = Glyph("o", contours=[rect(0, 0, 400, 400, True), rect(100, 100, 300, 300, False)])
    s = outer_sign(g)
    for c in g.contours:
        embolden_contour(c.points, 20, 20, s)
    inner = g.contours[1].points
    assert min(p.x for p in inner) == pytest.approx(110) and max(p.x for p in inner) == pytest.approx(290)


def test_zone_remap_monotonic():
    k = knots_from([(-210, -210), (0, 0), (500, 540), (750, 750)])
    assert remap_y(0, k) == 0 and remap_y(500, k) == pytest.approx(540) and remap_y(750, k) == 750
    assert remap_y(250, k) == pytest.approx(270)
    assert remap_y(800, k) == 800 and remap_y(-300, k) == -300


def _font_with(components, extra=()):
    f = ufoLib2.Font()
    f.info.unitsPerEm = 1000
    for n in ("g.alt", "macron", "macroncmb", *extra):
        f.newGlyph(n).contours.append(rect(0, 0, 100, 100))
    gm = f.newGlyph("gmacron")
    gm.components = [Component(b, transformation=(1, 0, 0, 1, 0, 0)) for b in components]
    return f


def test_component_repair_takes_default_names():
    ms = [Master(_font_with(["g.alt", "macroncmb"])), Master(_font_with(["g.alt", "macron"])), Master(_font_with(["g.alt", "macroncmb"]))]
    fixed = repair_component_mismatches(ms, 0)
    assert fixed == ["gmacron"]
    assert all([c.baseGlyph for c in m["gmacron"].components] == ["g.alt", "macroncmb"] for m in ms)


def test_component_repair_decomposes_when_counts_differ():
    ms = [Master(_font_with(["g.alt", "macroncmb"])), Master(_font_with(["g.alt"]))]
    fixed = repair_component_mismatches(ms, 0)
    assert fixed == ["gmacron (decomposed)"]
    assert all(not m["gmacron"].components and m["gmacron"].contours for m in ms)


def test_recipe_rules_for_outline_ops():
    with pytest.raises(rcp.RecipeError, match="upstream_source"):
        rcp.validate(rcp.new("robotoflex", "Stretchline", [{"op": "outline.weight", "args": {"y": 0.2}}]))
    with pytest.raises(rcp.RecipeError, match="before Tier 0"):
        rcp.validate(rcp.new("bricolagegrotesque", "Chirpwell", [{"op": "spacing.track", "args": {"units_per_1000": 5}},
                                                                  {"op": "outline.weight", "args": {"y": 0.2}}]))
    with pytest.raises(rcp.RecipeError, match="last outline op"):
        rcp.validate(rcp.new("bricolagegrotesque", "Chirpwell", [{"op": "outline.round_corners", "args": {"radius": 30}},
                                                                  {"op": "outline.weight", "args": {"y": 0.2}}]))


def test_shape_drift_catches_one_distorted_glyph():
    r = rcp.new("fraunces", "Amberlow", [{"op": "axes.limit", "args": {"limits": {"opsz": 72, "SOFT": 100, "WONK": 1, "wght": 500}}}], single_weight=True)
    c, ref = B.build(r), B.build(checks.ref_recipe(r))
    tt = fontio.roundtrip(c.font)
    name = tt.getBestCmap()[ord("E")]
    g = tt["glyf"][name]
    g.coordinates = type(g.coordinates)([(x + 0.35 * y, y) for x, y in g.coordinates])  # shear one letter
    g.recalcBounds(tt["glyf"])
    tt = fontio.roundtrip(tt)
    rep = checks.run_invariants(tt, ref.font, "Fraunces", [], only=["shape_drift"])["checks"][0]
    assert rep["status"] in ("warn", "fail") and "E" in rep["data"]["outliers"]
    clean = checks.run_invariants(c.font, ref.font, "Fraunces", [], only=["shape_drift"])["checks"][0]
    assert clean["status"] == "pass"


@pytest.mark.slow
def test_bricolage_outline_recipe_end_to_end():
    r = rcp.new("bricolagegrotesque", "Chirpwell", [
        {"op": "outline.xheight", "args": {"factor": 1.07}},
        {"op": "outline.weight", "args": {"y": 0.3}},
        {"op": "spacing.scale", "args": {"factor": 0.88}},
        {"op": "outline.round_corners", "args": {"radius": 45}},
        {"op": "axes.limit", "args": {"limits": {"opsz": [12, 36, 96], "wdth": 100, "wght": [300, 600, 800]}}},
    ])
    c, ref = B.build(r), B.build(checks.ref_recipe(r))
    rep = checks.run_invariants(c.font, ref.font, "Bricolage Grotesque", [], outline=True)
    assert rep["status"] == "pass", [x for x in rep["checks"] if x["status"] != "pass"]
    # it really changed: x-height up ~7%, corners rounded (more points), tighter
    assert checks.x_height(c.font) == pytest.approx(checks.x_height(ref.font) * 1.07, rel=0.02)
    n = c.font.getBestCmap()[ord("n")]
    assert c.font["hmtx"][n][0] < ref.font["hmtx"][ref.font.getBestCmap()[ord("n")]][0]
    E = c.font.getBestCmap()[ord("E")]
    assert len(c.font["glyf"][E].coordinates) > len(ref.font["glyf"][ref.font.getBestCmap()[ord("E")]].coordinates)
    # deterministic
    assert B.build(r).recipe["result"]["content_hash"] == c.recipe["result"]["content_hash"]
