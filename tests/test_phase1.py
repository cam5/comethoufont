"""Phase 1 tests. Network: fetches pinned files from raw.githubusercontent.com once, then uses the cache."""
import json

import pytest
from fontTools.ttLib import TTFont

from comethoufont import build as B, fontio, license as lic, recipe as rcp, settings, specimen
from comethoufont.ops.tier0.vmetrics import measured

SOURCE_SERIF_HEADER = ("Copyright 2014 - 2023 Adobe (http://www.adobe.com/), with Reserved Font Name ‘Source’. "
                       "All Rights Reserved.\n\nThis Font Software is licensed under the SIL Open Font License, Version 1.1.\n"
                       "\"Reserved Font Name\" refers to any names specified as such after the copyright statement(s).")


def test_rfn_parsing():
    assert lic.find_rfns(SOURCE_SERIF_HEADER) == ["Source"]
    body_only = "This Font Software is licensed under the SIL Open Font License, Version 1.1.\n\"Reserved Font Name\" refers to..."
    assert lic.find_rfns(body_only) == []
    assert lic.find_rfns('Copyright 2011 Foo, with Reserved Font Names "Alpha" and "Beta Sans".\nThis Font Software is licensed under') == ["Alpha", "Beta Sans"]
    assert lic.detect_id(SOURCE_SERIF_HEADER) == "OFL-1.1"


def test_name_gate():
    lic.check_new_name("Amberlow", "Fraunces", [])
    for bad in ("Fraunces Soft", "My Roboto", "Sourceful"):
        with pytest.raises(lic.LicenseError):
            lic.check_new_name(bad, "Roboto Flex" if "Roboto" in bad else "Fraunces", ["Source"])


def test_recipe_validation():
    r = rcp.new("fraunces", "Amberlow")
    rcp.validate(r)
    bad = json.loads(json.dumps(r)); bad["ops"].append({"op": "spacing.track", "v": 1, "args": {"units_per_1000": 5}})
    with pytest.raises(rcp.RecipeError):  # rename must be last
        rcp.validate(bad)
    bad = json.loads(json.dumps(r)); bad["ops"].insert(0, {"op": "nope", "v": 1, "args": {}})
    with pytest.raises(Exception):
        rcp.validate(bad)
    bad = json.loads(json.dumps(r)); bad["base"]["source"]["commit"] = "main"
    with pytest.raises(rcp.RecipeError):
        rcp.validate(bad)


def test_settings_parse():
    s = settings.parse("hello\ncmtf/1 grid pick=B page=abc\nA Amberlow: wght=800\nB Loosewire: wght=620 track=+10 ss01=1\nnote: calmer")
    assert s["pick"] == "B" and s["note"] == "calmer"
    assert s["fonts"]["B"] == {"label": "Loosewire", "axes": {"wght": 620.0}, "track": 10, "features": ["ss01"]}
    with pytest.raises(settings.SettingsError):
        settings.parse("no block here")


@pytest.fixture(scope="module")
def amberlow():
    r = rcp.new("fraunces", "Amberlow", [
        {"op": "axes.limit", "args": {"limits": {"opsz": 72, "SOFT": [60, 100, 100], "WONK": 1, "wght": [300, 600, 900]}}},
        {"op": "features.default", "args": {"features": ["ss01"]}},
        {"op": "spacing.track", "args": {"units_per_1000": -8}},
        {"op": "vmetrics.set", "args": {"preset": "ui-centered", "center": "cap"}},
    ])
    return r, B.build(r)


def test_ops_effects(amberlow):
    r, b = amberlow
    tt = b.font
    assert [a.axisTag for a in tt["fvar"].axes] == ["wght", "SOFT"]
    assert {a.axisTag: a.defaultValue for a in tt["fvar"].axes} == {"wght": 600, "SOFT": 100}
    # names: no base name outside kept/attribution IDs; weight instances exist
    for rec in tt["name"].names:
        if rec.nameID not in (0, 8, 9, 10, 11, 12, 13, 14):
            assert "fraunces" not in rec.toUnicode().lower(), rec.nameID
    assert len(tt["fvar"].instances) == 7  # 300..900
    assert tt["OS/2"].usWeightClass == 600
    # vmetrics: cap height centred in the line box
    m = measured(tt)
    hh = tt["hhea"]
    assert abs((hh.ascent + hh.descent) - m["cap"]) <= 1
    assert tt["OS/2"].fsSelection & 128
    # ss01 frozen into cmap
    base = fontio.load(B.fetch.get_file(**{k: r["base"]["source"][k] for k in ("repo", "commit", "path", "sha256")}))
    changed = [cp for cp, g in tt.getBestCmap().items() if base.getBestCmap().get(cp) != g]
    assert changed
    # tracking: -8/1000 em on spacing glyphs, against the same recipe without tracking
    untracked = rcp.new("fraunces", "Amberlow", [o for o in r["ops"] if o["op"] not in ("spacing.track", "names.rename")])
    u = B.build(untracked).font
    for ch in "nHo":
        assert tt["hmtx"][tt.getBestCmap()[ord(ch)]][0] == u["hmtx"][u.getBestCmap()[ord(ch)]][0] - 16  # upem 2000


def test_deterministic(amberlow):
    r, b = amberlow
    again = B.build(r)
    assert again.recipe["result"]["content_hash"] == b.recipe["result"]["content_hash"]
    assert fontio.to_bytes(again.font) == fontio.to_bytes(b.font)


def test_gvar_subset_regression():
    """fontTools gvar KeyError on subsetting instancer output (PLAN.md §1); must not come back."""
    r = rcp.new("commissioner", "Flarewell", [{"op": "axes.limit", "args": {"limits": {"FLAR": 100, "VOLM": [0, 60, 100], "slnt": 0}}}])
    b = B.build(r)
    for which in ("latin", "latin-core", "ascii"):
        assert len(fontio.woff2(b.output(which))) > 1000


def test_bad_ops_fail_cleanly():
    for ops, msg in [
        ([{"op": "axes.limit", "args": {"limits": {"wght": 2000}}}], "outside"),
        ([{"op": "axes.limit", "args": {"limits": {"ZZZZ": 1}}}], "no axis"),
        ([{"op": "features.default", "args": {"features": ["ss19"]}}], "no GSUB feature"),
        ([{"op": "spacing.track", "args": {"units_per_1000": 900}}], "units_per_1000"),
        ([{"op": "spacing.track", "args": {"unit": 9}}], "bad arguments"),
    ]:
        with pytest.raises(B.BuildError, match=msg):
            B.build(rcp.new("fraunces", "Amberlow", ops))
    with pytest.raises(lic.LicenseError):
        B.build(rcp.new("fraunces", "Fraunces Remix"))


def test_specimen_roundtrip(tmp_path, amberlow):
    r, b = amberlow
    B.write_outputs(b, tmp_path / "a")
    res = specimen.single(specimen.Candidate(tmp_path / "a"), tmp_path / "s.html")
    assert res["bytes"] < specimen.BUDGET["single"]
    html = (tmp_path / "s.html").read_text()
    got = rcp.extract_all(html)
    assert got[0]["ops"] == b.recipe["ops"] and got[0]["base"]["source"] == r["base"]["source"]
    assert "SIL Open Font License" in html and "Modified Version of Fraunces" in html
    assert "http://" not in html.split("<script type=\"application/json\" id=\"cmtf-data\">")[0].replace("http://www.w3.org", "")
