"""Weight families by default: calibration, policy, planning, synthesis."""
import pytest

from comethoufont import build as B, checks, corpus, recipe as rcp
from comethoufont.measure.metrics import measure, stem_for_weight, weight_for_stem


def test_stem_calibration_roundtrip():
    for w in (100, 250, 400, 650, 900):
        assert weight_for_stem(stem_for_weight(w)) == pytest.approx(w, abs=2)
    assert stem_for_weight(300) < stem_for_weight(400) < stem_for_weight(700)


def test_policy_refuses_a_pinned_weight():
    r = rcp.new("fraunces", "Amberlow", [{"op": "axes.limit", "args": {"limits": {"opsz": 72, "wght": 500}}}])
    assert r["outputs"]["weights"] == "family"
    with pytest.raises(B.BuildError, match="weights"):
        B.build(r)
    B.build(rcp.new("fraunces", "Amberlow", [{"op": "axes.limit", "args": {"limits": {"opsz": 72, "wght": 500}}}], single_weight=True))
    with pytest.raises(B.BuildError, match="spanning at least 300"):  # a range too narrow is not a family either
        B.build(rcp.new("fraunces", "Amberlow", [{"op": "axes.limit", "args": {"limits": {"opsz": 72, "wght": [400, 600]}}}]))


def test_new_plans_weights():
    assert not any(o["op"] == "axes.synthesize_weight" for o in rcp.new("fraunces", "Amberlow")["ops"])
    r = rcp.new("homenaje", "Homeward")
    assert r["ops"][0]["op"] == "axes.synthesize_weight" and "synthesized" in r["weights"]
    rcp.validate(r)
    r1 = rcp.new("homenaje", "Homeward", single_weight=True)
    assert r1["outputs"]["weights"] == "single" and r1["ops"][0]["op"] == "names.rename"


def test_ranker_only_offers_families():
    t, _ = corpus.targets_from_words(["warm", "70s"])
    res = corpus.rank(t, n=8)
    assert all(r["weights"]["plan"] != "none" for r in res)
    loose = corpus.rank(t, n=40, allow_single=True)
    assert {r["weights"]["plan"] for r in loose} >= {"synthesize"}


@pytest.mark.slow
def test_synthesized_family_from_one_weight():
    r = rcp.new("homenaje", "Homeward")
    b = B.build(r)
    w = next(a for a in b.font["fvar"].axes if a.axisTag == "wght")
    assert w.maxValue - w.minValue >= 300 and b.recipe["result"]["synthetic_weight"]
    stems = [measure(b.font, {"wght": v})["stem"] for v in (w.minValue, w.defaultValue, w.maxValue)]
    assert stems == sorted(stems) and stems[-1] > 1.4 * stems[0]
    ref = B.build(checks.ref_recipe(r))
    rep = checks.run_invariants(b.font, ref.font, "Homenaje", [], outline=True)
    assert rep["status"] == "pass", [x for x in rep["checks"] if x["status"] != "pass"]
    assert len(b.font["fvar"].instances) >= 4  # Light .. Bold named instances
