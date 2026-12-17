"""Phase 2: every invariant must catch the damage it exists for, and stay quiet on clean builds.
Damage is applied to a static instance (so no gvar bookkeeping is needed)."""
import copy

import pytest

from comethoufont import build as B, checks, fontio, license as lic, recipe as rcp

STATIC = [{"op": "axes.limit", "args": {"limits": {"opsz": 72, "SOFT": 100, "WONK": 1, "wght": 500}}}]


@pytest.fixture(scope="module")
def pair():
    r = rcp.new("fraunces", "Amberlow", STATIC, single_weight=True)
    c = B.build(r)
    ref = B.build(checks.ref_recipe(r))
    return r, c, ref


def run(c_font, ref_font, only):
    rep = checks.run_invariants(c_font, ref_font, "Fraunces", [], only=[only])
    return rep["checks"][0]  # the selected check; names_licence always comes last


def damaged(font, fn):
    tt = fontio.roundtrip(font)
    fn(tt)
    return fontio.roundtrip(tt)


def glyph(tt, ch):
    return tt["glyf"][tt.getBestCmap()[ord(ch)]]


def test_clean_build_passes(pair):
    r, c, ref = pair
    rep = checks.run_invariants(c.font, ref.font, "Fraunces", [])
    assert rep["status"] == "pass", [x for x in rep["checks"] if x["status"] != "pass"]


def test_reversed_contour_caught(pair):
    _, c, ref = pair
    def rev(tt):
        g = glyph(tt, "o")
        coords, ends, flags = list(g.coordinates), list(g.endPtsOfContours), list(g.flags)
        s = 0
        e = ends[0]
        g.coordinates[s:e + 1] = list(reversed(coords[s:e + 1]))
        g.flags[s:e + 1] = list(reversed(flags[s:e + 1]))
    rep = run(damaged(c.font, rev), ref.font, "contours")
    assert rep["status"] == "fail" and rep["data"]["flipped"]


def test_shifted_outline_caught(pair):
    _, c, ref = pair
    def shift(tt):
        name = tt.getBestCmap()[ord("h")]
        g = tt["glyf"][name]
        g.coordinates.translate((40, 0))
        g.recalcBounds(tt["glyf"])
        adv, lsb = tt["hmtx"][name]
        tt["hmtx"][name] = (adv, lsb + 40)  # a real shift moves the outline and its left sidebearing
    assert run(damaged(c.font, shift), ref.font, "sidebearings")["status"] == "fail"


def test_lost_overshoot_caught(pair):
    _, c, ref = pair
    def flatten(tt):
        g = glyph(tt, "o")
        xh = checks.x_height(tt)
        g.coordinates = type(g.coordinates)([(x, min(max(y, 0), xh)) for x, y in g.coordinates])
        g.recalcBounds(tt["glyf"])
    assert run(damaged(c.font, flatten), ref.font, "overshoot")["status"] == "fail"


def test_uneven_stems_caught(pair):
    _, c, ref = pair
    def fatten(tt):
        g = glyph(tt, "m")
        g.coordinates.scale((1.35, 1))
        g.recalcBounds(tt["glyf"])
    assert run(damaged(c.font, fatten), ref.font, "stems")["status"] == "fail"


def test_broken_composite_caught(pair):
    _, c, ref = pair
    def breakit(tt):
        name = tt.getBestCmap()[ord("é")]
        g = tt["glyf"][name]
        assert g.isComposite()
        g.components = g.components[:1]
    assert run(damaged(c.font, breakit), ref.font, "composites")["status"] == "fail"


def test_vmetrics_clipping_caught(pair):
    _, c, ref = pair
    def clip(tt):
        tt["OS/2"].usWinAscent = 100
    assert run(damaged(c.font, clip), ref.font, "vmetrics")["status"] == "fail"


def test_collision_caught(pair):
    """A glyph pushed into its neighbour's space (outline and sidebearing moved left)."""
    _, c, ref = pair
    def intrude(tt):
        name = tt.getBestCmap()[ord("V")]
        g = tt["glyf"][name]
        g.coordinates.translate((-450, 0))
        g.recalcBounds(tt["glyf"])
        adv, lsb = tt["hmtx"][name]
        tt["hmtx"][name] = (adv, lsb - 450)
    rep = run(damaged(c.font, intrude), ref.font, "kerning")
    assert rep["status"] == "fail" and "AV" in rep["detail"]


def test_max_tracking_is_uniform():
    """Tracking at the limit changes every advance by the same amount: sidebearings stay matched."""
    r = rcp.new("fraunces", "Amberlow", STATIC + [{"op": "spacing.track", "args": {"units_per_1000": -80}}], single_weight=True)
    c, ref = B.build(r), B.build(checks.ref_recipe(r))
    s = checks.run_invariants(c.font, ref.font, "Fraunces", [], only=["sidebearings"])["checks"][0]
    assert s["status"] == "pass" and s["data"]["advance_deltas"] == [-160]


def test_name_leak_caught(pair):
    _, c, _ = pair
    tt = fontio.roundtrip(c.font)
    tt["name"].setName("Fraunces Remix", 1, 3, 1, 0x409)
    assert checks.check_names(tt, "Fraunces", [])["status"] == "fail"


# ------------------------------------------------------------------ licence enforcement
OFL = "Copyright 2020 X\n\nThis Font Software is licensed under the SIL Open Font License, Version 1.1."


def test_licence_policy():
    ok = lic.decide("x", {"metadata": "OFL-1.1", "google/fonts": "OFL-1.1", "upstream": "OFL-1.1"}, {"u": OFL}, "c")
    assert ok.license_id == "OFL-1.1"
    with pytest.raises(lic.LicenseError, match="disagree"):
        lic.decide("x", {"metadata": "OFL-1.1", "google/fonts": "OFL-1.1", "upstream": "Apache-2.0"}, {}, "c")
    with pytest.raises(lic.LicenseError, match="upstream"):
        lic.decide("x", {"metadata": "OFL-1.1", "google/fonts": "OFL-1.1", "upstream": None}, {}, "c")
    with pytest.raises(lic.LicenseError, match="does not allow"):
        lic.decide("x", {"metadata": "GPL", "upstream": "GPL"}, {}, "c")
    assert lic.detect_id("Copyright Foo. All rights reserved.") == "proprietary"
    rfn = lic.decide("x", {"upstream": "OFL-1.1"}, {"u": "Copyright 2014 Adobe, with Reserved Font Name 'Source'.\nThis Font Software is licensed under the SIL Open Font License, Version 1.1."}, "c").rfn
    assert rfn == ["Source"]
