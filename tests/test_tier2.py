"""Tier 2: signature glyphs, behind an approval flag. Builds from upstream sources (slow)."""
import json

import pytest

from comethoufont import build as B, checks, recipe as rcp

LIM = {"op": "axes.limit", "args": {"limits": {"opsz": [12, 36, 96], "wdth": 100, "wght": [300, 600, 800]}}}


def test_needs_approval():
    r = rcp.new("fraunces", "Amberlow", [{"op": "glyph.swap", "args": {"map": {"g": "g.alt"}}}])
    with pytest.raises(B.BuildError, match="approved"):
        B.build(r)


@pytest.mark.slow
def test_swap_uses_the_alternate_everywhere():
    r = rcp.new("fraunces", "Amberlow", [{"op": "glyph.swap", "args": {"map": {"g": "g.alt"}, "approved": True}},
                                         {"op": "axes.limit", "args": {"limits": {"opsz": 72, "SOFT": 100, "WONK": 1, "wght": [300, 500, 900]}}}])
    c, ref = B.build(r), B.build(checks.ref_recipe(r))
    g = c.font.getBestCmap()[ord("g")]
    galt = "g.alt" if "g.alt" in c.font.getGlyphOrder() else None
    assert galt and len(c.font["glyf"][g].coordinates) == len(c.font["glyf"][galt].coordinates)
    rep = checks.run_invariants(c.font, ref.font, "Fraunces", [], outline=True, intended=checks.intended_letters(r))
    drift = next(x for x in rep["checks"] if x["check"] == "shape_drift")
    assert "g" in drift["data"]["intended"] and not drift["data"]["outliers"]
    assert rep["status"] in ("pass", "warn"), [x for x in rep["checks"] if x["status"] == "fail"]


@pytest.mark.slow
def test_transplant_credits_donor_and_passes(tmp_path):
    r = rcp.new("bricolagegrotesque", "Chirpwell Geo", [
        {"op": "glyph.transplant", "args": {"donor": "jost", "glyphs": {"a": "a.alt"}, "approved": True}}, LIM])
    c, ref = B.build(r), B.build(checks.ref_recipe(r))
    rep = checks.run_invariants(c.font, ref.font, "Bricolage Grotesque", [], outline=True, intended=checks.intended_letters(r))
    assert rep["status"] == "pass", [x for x in rep["checks"] if x["status"] != "pass"]
    assert "Jost" in c.font["name"].getDebugName(0)          # donor copyright credited
    assert c.recipe["donors"][0]["key"] == "jost"
    out = B.write_outputs(c, tmp_path)
    assert any(k.startswith("license_jost") for k in out["files"])
    # single-storey a has one contour, Bricolage's a has two
    a = c.font.getBestCmap()[ord("a")]
    assert c.font["glyf"][a].numberOfContours != ref.font["glyf"][ref.font.getBestCmap()[ord("a")]].numberOfContours
