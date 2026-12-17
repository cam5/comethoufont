"""comethoufont CLI. Every command prints JSON on stdout (for the agent) and writes files.

  comethoufont doctor                      environment probe
  comethoufont bases [--axes]              hand-picked bases (Phase 1) with notes and axes
  comethoufont ops                         operations and what they do
  comethoufont new BASE FAMILY [--op JSON]... [--why TEXT] [-o recipe.json]
  comethoufont build RECIPE [-o DIR]       recipe/specimen -> fonts + licence + recipe (fresh process)
  comethoufont proof RECIPE|FONT [-o PNG] [--var wght=500 ...]
  comethoufont compare FONT_OR_RECIPE... [-o PNG]   same paragraph in several fonts
  comethoufont grid RECIPE... --brief TEXT [--why TEXT]... [-o specimen.html] [--sample TEXT]
  comethoufont specimen RECIPE [-o specimen.html]
  comethoufont check RECIPE [--fontbakery] [--diff] [-o DIR]   invariants vs the reference build (+ QA)
  comethoufont settings SPECIMEN_OR_RECIPES SETTINGS_FILE [--pick X] [--pin] [-o recipe.json]
  comethoufont extract SPECIMEN [-o DIR]   recipes embedded in a specimen
"""
from __future__ import annotations

import argparse, json, sys, tempfile
from pathlib import Path

from . import __version__


def _out(obj):
    print(json.dumps(obj, indent=2, default=str))


def _recipe_from(arg: str) -> dict:
    from . import recipe as rcp
    return rcp.load(Path(arg))


def cmd_doctor(a):
    from .doctor import run
    _out(run())


def cmd_bases(a):
    from . import fetch
    out = []
    for k, b in fetch.bases()["bases"].items():
        e = {"key": k, "family": b["family"], "role": b["role"], "license": b["license_id"], "notes": b["notes"]}
        if a.axes:
            from fontTools.ttLib import TTFont
            from .ops.tier0.features import feature_tags
            _, p = fetch.base_font(k)
            tt = TTFont(p, lazy=True)
            e["axes"] = [{"tag": x.axisTag, "min": x.minValue, "default": x.defaultValue, "max": x.maxValue,
                          "hidden": bool(x.flags & 1)} for x in tt["fvar"].axes] if "fvar" in tt else []
            e["features"] = feature_tags(tt)
        out.append(e)
    _out(out)


def cmd_ops(a):
    from . import ops
    _out(ops.describe())


def cmd_new(a):
    from . import recipe as rcp
    ops = [json.loads(o) for o in a.op or []]
    r = rcp.new(a.base, a.family, ops, italic=a.italic, why=a.why or "")
    rcp.validate(r)
    text = rcp.dumps(r)
    if a.o:
        Path(a.o).write_text(text)
        _out({"ok": True, "recipe": a.o, "id": r["id"]})
    else:
        print(text, end="")


def cmd_build(a):
    from . import build
    r = _recipe_from(a.recipe)
    outdir = Path(a.o or f"build/{r['name']['family'].replace(' ', '')}")
    rep = build.build_isolated(r, outdir)
    _out({"ok": True, **{k: rep[k] for k in ("family", "base", "content_hash", "files", "sizes", "log")},
          "axes": rep["font"]["axes"], "license": rep["license"]})


def cmd_proof(a):
    from . import proof
    var = dict(kv.split("=") for kv in a.var or [])
    src = Path(a.source)
    if src.suffix in (".ttf", ".otf"):
        font = src
    else:
        from . import build
        r = _recipe_from(a.source)
        d = Path(tempfile.mkdtemp(prefix="cmtf-proof-"))
        rep = build.build_isolated(r, d)
        font = Path(rep["files"]["ttf"])
    out = Path(a.o or src.with_suffix(".proof.png").name)
    proof.proof_sheet(font, out, var or None, label=a.label or font.stem)
    _out({"ok": True, "png": str(out)})


def cmd_compare(a):
    from . import proof, build
    ents = []
    for src in a.sources:
        p = Path(src)
        if p.suffix not in (".ttf", ".otf"):
            r = _recipe_from(src)
            rep = build.build_isolated(r, Path(tempfile.mkdtemp(prefix="cmtf-cmp-")))
            p = Path(rep["files"]["ttf"])
        ents.append((p.stem, str(p), None))
    out = proof.compare_sheet(ents, Path(a.o))
    _out({"ok": True, "png": str(out)})


def _built(recipe_arg: str, root: Path):
    from . import build, specimen
    r = _recipe_from(recipe_arg)
    d = root / r["name"]["family"].replace(" ", "")
    build.build_isolated(r, d)
    return specimen.Candidate(d)


def cmd_grid(a):
    from . import specimen
    root = Path(a.build_dir or tempfile.mkdtemp(prefix="cmtf-grid-"))
    cands = [_built(r, root) for r in a.recipes]
    gate = {}
    if not a.no_check:
        for r_arg, c in zip(a.recipes, cands):
            rep = run_checks(_recipe_from(r_arg), c.dir / "checks", built_ttf=c.report["files"]["ttf"])
            gate[c.report["family"]] = {"status": rep["status"], "failed": [x["check"] + ": " + x["detail"] for x in rep["checks"] if x["status"] == "fail"]}
        bad = {k: v for k, v in gate.items() if v["status"] == "fail"}
        if bad and not a.force:
            _out({"ok": False, "error": "invariant checks failed; fix the recipes or pass --force", "checks": gate})
            return
    for c, w in zip(cands, a.why or []):
        c.why = w
    from . import proof
    proofs = []
    for c in cands:
        ttf = c.report["files"]["ttf"]
        proofs.append(str(proof.proof_sheet(ttf, c.dir / "proof.png", label=f"{c.report['family']} (from {c.report['base']})")))
    compare_png = proof.compare_sheet([(f"{c.report['family']} (from {c.report['base']})", c.report["files"]["ttf"], None) for c in cands],
                                      root / "compare.png", text=proof.PARAGRAPH)
    res = specimen.grid(cands, Path(a.o), a.brief, sample=a.sample, reference=None if a.no_reference else "inter")
    _out({"ok": True, **res, "checks": gate, "proofs": {"compare": str(compare_png), "each": proofs}, "candidates": [{"family": c.report["family"], "base": c.report["base"], "dir": str(c.dir)} for c in cands]})


def cmd_specimen(a):
    from . import specimen
    root = Path(a.build_dir or tempfile.mkdtemp(prefix="cmtf-single-"))
    c = _built(a.recipe, root)
    res = specimen.single(c, Path(a.o), sample=a.sample, tokens_css=Path(a.tokens_css).read_text() if a.tokens_css else "")
    _out({"ok": True, **res, "files": c.report["files"]})


def run_checks(r: dict, outdir: Path, fontbakery=False, diff=False, built_ttf: str | None = None) -> dict:
    """Invariants vs the reference build. built_ttf: reuse an already-built candidate (same recipe)."""
    from . import build, checks, fetch, fontio
    outdir.mkdir(parents=True, exist_ok=True)
    ref = build.build(checks.ref_recipe(r))
    if built_ttf and not (fontbakery or diff):
        cand_font = fontio.load(Path(built_ttf).read_bytes())
        ref_font = ref.output()  # same subset as the built candidate
    else:
        c = build.build(r)
        cand_font, ref_font = c.font, ref.font
    from .ops import get as get_op
    outline = any(get_op(o["op"], o.get("v", 1)).tier >= 1 for o in r["ops"])
    rep = checks.run_invariants(cand_font, ref_font, r["base"]["family"], ref.license.rfn, outline=outline)
    if fontbakery or diff:
        from .checks import qa
        cand_p, ref_p = outdir / "candidate.ttf", outdir / "reference.ttf"
        cand_p.write_bytes(fontio.to_bytes(c.output()))
        ref_p.write_bytes(fontio.to_bytes(ref.output()))
        if fontbakery:
            src = r["base"]["source"]
            base_p = fetch.get_file(src["repo"], src["commit"], src["path"], src["sha256"])
            rep["checks"].append(qa.fontbakery_vs_base(cand_p, base_p))
        if diff:
            style = c.font["name"].getDebugName(17) or c.font["name"].getDebugName(2) or "Regular"
            rep["checks"].append(qa.diffenator(cand_p, ref_p, outdir / "diff", styles=f"^{style}$"))
        order = {"pass": 0, "warn": 1, "fail": 2}
        rep["status"] = max((x["status"] for x in rep["checks"]), key=order.get)
    rep["family"] = r["name"]["family"]
    (outdir / "checks.json").write_text(json.dumps(rep, indent=2, default=str))
    return rep


def cmd_check(a):
    r = _recipe_from(a.recipe)
    rep = run_checks(r, Path(a.o or f"build/{r['name']['family'].replace(' ', '')}-checks"), a.fontbakery, a.diff)
    _out({"ok": rep["status"] != "fail", **rep})


def cmd_settings(a):
    from . import recipe as rcp, settings
    text = Path(a.settings).read_text() if Path(a.settings).exists() else a.settings
    s = settings.parse(text)
    src = Path(a.source).read_text()
    recipes = rcp.extract_all(src) if "<html" in src[:500].lower() or "<!doctype" in src[:100].lower() else [json.loads(src)]
    ids = "ABCDEFGH"
    pick = a.pick or s["pick"] or (next(iter(s["fonts"])) if len(s["fonts"]) == 1 else None)
    if not pick:
        raise SystemExit("no pick in the settings block; pass --pick X")
    idx = ids.index(pick) if len(recipes) > 1 else 0
    fs = s["fonts"].get(pick, {"axes": {}, "track": 0, "features": [], "label": ""})
    r = settings.apply(recipes[idx], fs, pin=a.pin, note=s["note"])
    rcp.validate(r)
    Path(a.o).write_text(rcp.dumps(r))
    _out({"ok": True, "recipe": a.o, "pick": pick, "family": r["name"]["family"], "applied": fs, "note": s["note"]})


def cmd_extract(a):
    from . import recipe as rcp
    rs = rcp.extract_all(Path(a.specimen).read_text())
    d = Path(a.o or ".")
    d.mkdir(parents=True, exist_ok=True)
    paths = []
    for r in rs:
        p = d / f"{r['name']['family'].replace(' ', '')}.recipe.json"
        p.write_text(rcp.dumps(r))
        paths.append(str(p))
    _out({"ok": True, "recipes": paths})


def main(argv=None):
    p = argparse.ArgumentParser(prog="comethoufont", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=__version__)
    sp = p.add_subparsers(dest="cmd", required=True)
    sp.add_parser("doctor").set_defaults(fn=cmd_doctor)
    q = sp.add_parser("bases"); q.add_argument("--axes", action="store_true"); q.set_defaults(fn=cmd_bases)
    sp.add_parser("ops").set_defaults(fn=cmd_ops)
    q = sp.add_parser("new"); q.add_argument("base"); q.add_argument("family"); q.add_argument("--op", action="append")
    q.add_argument("--why"); q.add_argument("--italic", action="store_true"); q.add_argument("-o"); q.set_defaults(fn=cmd_new)
    q = sp.add_parser("build"); q.add_argument("recipe"); q.add_argument("-o"); q.set_defaults(fn=cmd_build)
    q = sp.add_parser("proof"); q.add_argument("source"); q.add_argument("-o"); q.add_argument("--var", action="append")
    q.add_argument("--label"); q.set_defaults(fn=cmd_proof)
    q = sp.add_parser("compare"); q.add_argument("sources", nargs="+"); q.add_argument("-o", default="compare.png")
    q.set_defaults(fn=cmd_compare)
    q = sp.add_parser("grid"); q.add_argument("recipes", nargs="+"); q.add_argument("--brief", required=True)
    q.add_argument("--why", action="append"); q.add_argument("--sample"); q.add_argument("--no-reference", action="store_true")
    q.add_argument("--no-check", action="store_true"); q.add_argument("--force", action="store_true")
    q.add_argument("--build-dir"); q.add_argument("-o", default="specimen.html"); q.set_defaults(fn=cmd_grid)
    q = sp.add_parser("specimen"); q.add_argument("recipe"); q.add_argument("--sample"); q.add_argument("--tokens-css")
    q.add_argument("--build-dir"); q.add_argument("-o", default="specimen.html"); q.set_defaults(fn=cmd_specimen)
    q = sp.add_parser("check"); q.add_argument("recipe"); q.add_argument("--fontbakery", action="store_true")
    q.add_argument("--diff", action="store_true"); q.add_argument("-o"); q.set_defaults(fn=cmd_check)
    q = sp.add_parser("settings"); q.add_argument("source"); q.add_argument("settings"); q.add_argument("--pick")
    q.add_argument("--pin", action="store_true"); q.add_argument("-o", default="refined.recipe.json"); q.set_defaults(fn=cmd_settings)
    q = sp.add_parser("extract"); q.add_argument("specimen"); q.add_argument("-o"); q.set_defaults(fn=cmd_extract)
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except SystemExit:
        raise
    except Exception as e:  # report cleanly for the agent
        _out({"ok": False, "error": f"{type(e).__name__}: {e}"})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
