"""Resolved upstream sources for corpus families, and italic companions."""
import pytest

from comethoufont import build as B, corpus, fetch, recipe as rcp

GF = "214da10a99e5a6d390cb7465c4bd217f4d3f41ce"


def test_corpus_sources_resolved():
    rows = corpus.rows()
    t1 = [r for r in rows if r.get("tier1")]
    assert len(t1) > 500
    bad = [k for k, v in corpus.sources_index().items() if v.get("verified") is False]
    assert not any(r["key"] in bad and r.get("tier1") for r in rows)  # failed builds are excluded


def test_git_blob_pinning():
    path = "ofl/fraunces/METADATA.pb"
    data = fetch.get_bytes("google/fonts", GF, path)
    assert fetch.get_bytes("google/fonts", GF, path, git_blob=fetch.git_blob_id(data)) == data
    with pytest.raises(fetch.FetchError, match="git blob"):
        fetch.get_bytes("google/fonts", GF, path, git_blob="0" * 40)


@pytest.mark.parametrize("base,ops,mode,expect", [
    ("sourgummy", [], "auto", "italic-binary"),
    ("bricolagegrotesque", [], "auto", "oblique"),
    ("fraunces", [{"op": "outline.weight", "args": {"y": 0.2}}], "auto", "italic-source"),
    ("fraunces", [], "auto", "italic-binary"),
    ("bricolagegrotesque", [], "oblique", "oblique"),
    ("robotoflex", [], "auto", None),
    ("sourgummy", [], "none", None),
])
def test_italic_variant_choice(base, ops, mode, expect):
    r = rcp.new(base, "Testface", ops)
    r["outputs"]["italic"] = mode
    rr, kind = B.italic_variant(r)
    assert (kind if rr else None) == expect, kind
    if rr:
        assert rr["outputs"]["italic"] == "none" and rr["id"].endswith("-italic")
        rcp.validate(rr)


def test_italic_binary_companion_names_and_flags(tmp_path):
    r = rcp.new("sourgummy", "Marmalune", [{"op": "axes.limit", "args": {"limits": {"wdth": 100, "wght": [300, 400, 900]}}}])
    r["outputs"]["italic"] = "auto"
    b = B.build(r)
    it = b.italic.font
    n = it["name"]
    assert n.getDebugName(16) == "Marmalune" and n.getDebugName(2) == "Italic"
    assert it["OS/2"].fsSelection & 1 and it["head"].macStyle & 2 and it["post"].italicAngle < 0
    assert all("Italic" in n.getDebugName(i.subfamilyNameID) for i in it["fvar"].instances)
    rep = B.write_outputs(b, tmp_path)
    assert {"italic_ttf", "italic_woff2"} <= set(rep["files"]) and rep["italic"]["mode"] == "italic-binary"
    assert b.recipe["result"]["italic"]["content_hash"]


@pytest.mark.slow
def test_oblique_companion():
    r = rcp.new("bricolagegrotesque", "Chirpwell", [{"op": "axes.limit", "args": {"limits": {"opsz": 24, "wdth": 100, "wght": [300, 400, 800]}}}])
    r["outputs"]["italic"] = "oblique"
    b = B.build(r)
    up, it = b.font, b.italic.font
    assert it["post"].italicAngle == -10 and it["OS/2"].fsSelection & 1
    H = up.getBestCmap()[ord("H")]
    assert up["glyf"][H].numberOfContours == it["glyf"][H].numberOfContours
    # top of H is sheared right relative to its bottom
    from comethoufont.measure.geometry import polygons, spans
    ph = polygons(it, H)
    assert spans(ph, y=650)[0][0] > spans(ph, y=50)[0][0] + 50
