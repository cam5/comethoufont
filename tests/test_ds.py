"""Phase 4: rebuild from a recipe and the design-system package."""
import json

import pytest
from fontTools.ttLib import TTFont

from comethoufont import build as B, ds, fetch, recipe as rcp

C = "214da10a99e5a6d390cb7465c4bd217f4d3f41ce"


def test_fallback_math_on_a_metric_clone():
    """Arimo is metric-compatible with Arial: its fallback face must be (almost) the identity."""
    tt = TTFont(fetch.get_file("google/fonts", C, "ofl/arimo/Arimo[wght].ttf"))
    css, v = ds.fallback_face(tt, "Arimo", "Arial")
    assert v["size_adjust"] == pytest.approx(1.0, abs=0.01)
    assert v["ascent"] == pytest.approx(1854 / 2048, abs=0.01)
    assert v["descent"] == pytest.approx(434 / 2048, abs=0.01)
    assert 'src: local("Arial")' in css


def test_read_scales_from_tokens():
    tokens = {"typography": {"weight": {"regular": {"$type": "fontWeight", "$value": 400},
                                        "bold": {"$type": "fontWeight", "$value": "bold"}},
                             "size": {"body": {"$type": "dimension", "$value": "16px"},
                                      "small": {"$type": "dimension", "$value": "0.75rem"}}},
              "color": {"ink": {"$type": "color", "$value": "#111"}}}
    w, s = ds.read_scales(tokens)
    assert w == {"regular": 400, "bold": 700} and s == {"body": 16, "small": 12}


def test_ranges_compact():
    assert ds._ranges({0x41, 0x42, 0x43, 0x50}) == "U+0041-0043, U+0050"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    r = rcp.new("fraunces", "Amberlow", [
        {"op": "axes.limit", "args": {"limits": {"opsz": 72, "SOFT": [60, 100, 100], "WONK": 1, "wght": [300, 600, 900]}}},
        {"op": "vmetrics.set", "args": {"preset": "ui-centered", "center": "cap"}}])
    d = tmp_path_factory.mktemp("b")
    rep = B.build_isolated(r, d / "build")
    return r, rep, d


def test_rebuild_is_identical_for_same_version(built):
    r, rep, d = built
    recorded = json.loads((d / "build" / "Amberlow-VF.recipe.json").read_text())
    again = B.build_isolated(recorded, d / "again")
    assert again["content_hash"] == recorded["result"]["content_hash"] == rep["content_hash"]
    assert (d / "again" / "Amberlow-VF.ttf").read_bytes() == (d / "build" / "Amberlow-VF.ttf").read_bytes()


def test_package(built):
    r, rep, d = built
    res = ds.package(d / "build", d / "pkg", weights={"regular": 400, "heavy": 1000}, sizes={"body": 16, "display": 96},
                     category=["SERIF"])
    pkg = d / "pkg"
    css = (pkg / "font.css").read_text()
    assert css.count("@font-face") == 3 and "unicode-range" in css and "font-weight: 300 900" in css
    assert res["fallback"] == "Times New Roman" and 0.8 < res["fallback_overrides"]["size_adjust"] < 1.3
    assert res["clamped_weights"] == {"heavy": (1000, 900)}
    assert abs(res["metrics"]["capCenterOffsetEm"]) < 0.01  # ui-centered on caps
    tok = json.loads((pkg / "tokens.json").read_text())["font"]["amberlow"]
    assert tok["family"]["$value"] == ["Amberlow", "Amberlow Fallback", "serif"]
    assert "$extensions" not in tok["size"]["display"]  # opsz is pinned in this recipe: nothing to map
    for f in res["files"].values():
        TTFont(pkg / f["path"])  # valid woff2
    assert "SIL Open Font License" in (pkg / "OFL.txt").read_text()
    assert (pkg / "Amberlow.recipe.json").exists() and "Modified Version of **Fraunces**" in (pkg / "README.md").read_text()
