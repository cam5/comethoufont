"""Phase 3: measurements validated against well-known fonts (orderings any type designer would agree
with), corpus consistency, distance from the pool, and the direction ranker."""
import pytest
from fontTools.ttLib import TTFont

from comethoufont import corpus, fetch
from comethoufont.measure.metrics import FEATURES, measure

R = corpus.by_key()


def m(key, feat):
    return R[key]["measure"][feat]


def ordered(feat, keys):
    vals = [m(k, feat) for k in keys]
    return vals == sorted(vals), dict(zip(keys, vals))


@pytest.mark.parametrize("feat,keys", [
    ("contrast", ["bodonimoda", "playfairdisplay", "ebgaramond", "inter"]),          # Didone < transitional display < Garalde < sans
    ("width", ["oswald", "inter", "poppins"]),                                        # condensed < neutral < geometric wide
    ("xh_cap", ["ebgaramond", "inter", "poppins"]),                                   # old-style small x < UI sans < geometric
    ("aperture", ["arimo", "sourcesans3"]),                                           # grotesque closed < humanist open
    ("aperture", ["arimo", "firasans"]),
    ("corners", ["mplusrounded1c", "nunito", "inter", "tektur"]),                     # rounded < soft < neutral < angular
    ("desc", ["tektur", "inter", "ebgaramond"]),                                      # short < normal < long old-style descenders
])
def test_known_orderings(feat, keys):
    ok, vals = ordered(feat, keys)
    assert ok, vals


def test_stem_follows_weight_axis():
    _, p = fetch.base_font("inter")
    tt = TTFont(p)
    stems = [measure(tt, {"opsz": 14, "wght": w})["stem"] for w in (200, 400, 700, 900)]
    assert stems == sorted(stems) and stems[-1] > 2 * stems[0]


def test_corpus_matches_live_measurement():
    _, p = fetch.base_font("fraunces")
    live = measure(TTFont(p))
    for k in FEATURES:
        assert live[k] == pytest.approx(R["fraunces"]["measure"][k], abs=1e-3), k


def test_pool_distance():
    assert all(r["pool_distance"] == 0 for r in R.values() if r["in_pool"])
    d_inter, near = corpus.pool_distance(R["inter"]["measure"])
    assert d_inter == 0 and near == "Inter"
    assert corpus.pool_distance(R["dynapuff"]["measure"])[0] > corpus.pool_distance(R["arimo"]["measure"])[0]


def test_vocabulary_and_rank():
    t, prov = corpus.targets_from_words(["warm", "seventies", "confident", "notaword"])
    assert t["xh_cap"] > 1 and t["corners"] < 0
    assert "seventies:" in str(prov["xh_cap"])  # alias resolved to the 70s entry; unknown words ignored
    res = corpus.rank(t, n=5)
    keys = [r["key"] for r in res]
    assert len(keys) == len(set(keys)) == 5
    assert not any(R[k]["in_pool"] for k in keys)
    assert all(R[k]["upstream"]["repo"] for k in keys)
    # the ranker really follows the targets: soft and tall-x on average
    assert sum(m(k, "corners") for k in keys) / 5 < R["inter"]["measure"]["corners"]
    assert sum(m(k, "xh_cap") for k in keys) / 5 > R["inter"]["measure"]["xh_cap"]
    with pytest.raises(ValueError):
        corpus.rank({"nonsense": 1})


def test_any_corpus_family_is_a_base():
    info = fetch.base_info("dynapuff")
    assert info["fonts"][0]["path"].startswith("ofl/dynapuff/") and info["gf_commit"]
