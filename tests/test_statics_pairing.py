"""Drawn static weight families, and pairing."""
import pytest

from comethoufont import build as B, corpus, ds, recipe as rcp


def test_static_plan_in_recipe():
    r = rcp.new("lato", "Ribbonwell")
    assert "drawn static weights" in r["weights"]
    ws = sorted(s["weight"] for s in r["base"]["statics"])
    assert ws == [100, 200, 300, 500, 600, 700, 800, 900] and all(s["git_blob"] for s in r["base"]["statics"])
    # outline edits can't apply to drawn statics: the plan switches to synthesis from sources
    r2 = rcp.new("lato", "Ribbonwell", [{"op": "outline.weight", "args": {"y": 0.2}}])
    assert "statics" not in r2["base"] and r2["ops"][0]["op"] == "axes.synthesize_weight"


@pytest.mark.slow
def test_static_family_build_and_package(tmp_path):
    r = rcp.new("lato", "Ribbonwell", [{"op": "spacing.track", "args": {"units_per_1000": -6}}])
    b = B.build(r)
    assert [w for w, _ in b.statics] == [100, 200, 300, 500, 600, 700, 800, 900]
    names = {sb.font["name"].getDebugName(17) or sb.font["name"].getDebugName(2) for _, sb in b.statics}
    assert {"Thin", "Bold", "Black"} <= names
    assert all(sb.font["name"].getDebugName(16) in (None, "Ribbonwell") for _, sb in b.statics)
    out = tmp_path / "build"
    B.write_outputs(b, out)
    res = ds.package(out, tmp_path / "pkg", weights={"regular": 400, "heavy": 850})
    assert res["weights"] == {"regular": 400, "heavy": 800}  # nearest drawn weight
    css = (tmp_path / "pkg" / "font.css").read_text()
    assert "font-weight: 100;" in css and "font-weight: 900;" in css


def test_single_weight_without_sources_is_not_offered():
    res = corpus.rank({"xh_cap": 1.0}, n=30)
    assert all(r["weights"]["plan"] in ("axis", "statics", "sources", "synthesize") for r in res)
    assert not any(corpus.small_caps_only(corpus.by_key()[r["key"]]) for r in res)


def test_pairing():
    f = corpus.by_key()["fraunces"]
    res = corpus.pair(f["measure"], f["category"], role="text", n=5, exclude=["fraunces"])
    assert len(res) == 5 and all(r["genre"] not in ("display", "script") for r in res)
    assert sum(r["genre"] == "sans" for r in res) >= 3                    # a serif heading pairs with sans text
    assert all(abs(corpus.by_key()[r["key"]]["measure"]["xh_cap"] - f["measure"]["xh_cap"]) < 0.08 for r in res)
    assert not any(corpus.small_caps_only(corpus.by_key()[r["key"]]) for r in res)
    i = corpus.by_key()["inter"]
    heads = corpus.pair(i["measure"], i["category"], role="display", n=4, exclude=["inter"])
    assert any(r["genre"] != "sans" for r in heads)
