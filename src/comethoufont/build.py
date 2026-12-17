"""recipe -> font bytes. Deterministic for a given tool version: timestamps are taken from the base.

Run isolated (recommended; one fresh process per build):
    python -m comethoufont.build RECIPE.json OUTDIR
"""
from __future__ import annotations

import copy, inspect, json, subprocess, sys
from dataclasses import dataclass, field
from pathlib import Path

from fontTools.ttLib import TTFont

from . import __version__, fetch, fontio, license as lic, ops as opsmod, recipe as rcp
from .ops.tier0.axes import axes_of
from .ops.tier0.features import feature_tags, feature_ui_names


class BuildError(RuntimeError):
    pass


@dataclass
class Built:
    recipe: dict
    font: TTFont                     # full glyph set, after ops
    license: lic.LicenseReport
    log: list[str] = field(default_factory=list)

    def output(self, subset: str | None = None) -> TTFont:
        return fontio.subset(self.font, subset or self.recipe["outputs"].get("subset", "latin"))


def describe_font(tt: TTFont) -> dict:
    axes = [{"tag": a.axisTag, "name": tt["name"].getDebugName(a.axisNameID) or a.axisTag,
             "min": a.minValue, "default": a.defaultValue, "max": a.maxValue, "hidden": bool(a.flags & 1)}
            for a in axes_of(tt).values()]
    return {"axes": axes, "features": feature_tags(tt), "feature_names": feature_ui_names(tt),
            "glyphs": len(tt.getGlyphOrder()), "upem": tt["head"].unitsPerEm,
            "family": tt["name"].getDebugName(16) or tt["name"].getDebugName(1)}


def _credit_donors(tt: TTFont, donors: list) -> None:
    """OFL: keep every copyright. Transplanted glyphs bring their donor's notice into name ID 0."""
    name = tt["name"]
    base = name.getDebugName(0) or ""
    extra = " ".join(f"Portions {d['copyright']}" if not d["copyright"].lower().startswith("copyright") else d["copyright"]
                     for d in donors if d["copyright"] and d["copyright"] not in base)
    if extra:
        name.setName(f"{base} {extra}".strip(), 0, 3, 1, 0x409)


def _finalize(tt: TTFont, ctx) -> None:
    """Hygiene applied to every build (part of the tool version, so rebuilds stay deterministic):
    no-break space uses the space glyph, so their widths match at every axis location."""
    for table in tt["cmap"].tables:
        if table.isUnicode() and 0x20 in table.cmap and 0xA0 in table.cmap and table.cmap[0xA0] != table.cmap[0x20]:
            table.cmap[0xA0] = table.cmap[0x20]
            ctx.log.append("finalize: U+00A0 mapped to the space glyph")


def _build_from_sources(r: dict, outline_ops: list, ctx) -> TTFont:
    """Upstream sources -> outline ops on every master -> fontmake variable font (Tier 1 path).
    With no outline ops (a reference build) the compiled result is cached."""
    import hashlib, tempfile
    from fontTools.designspaceLib import DesignSpaceDocument
    import ufoLib2
    from . import sources
    us = r["base"].get("upstream_source")
    if not us:
        raise BuildError(f"{r['base']['family']} has no supported upstream sources")
    try:
        ds_path = sources.prepare(us)
    except Exception as e:
        raise BuildError(f"fetching sources: {e}") from e
    # Unmodified (reference) builds go through the same repairs as edited ones, then are cached.
    cached = ds_path.parent / f"_unmodified-{__version__}-VF.ttf"
    if not outline_ops and cached.exists():
        ctx.log.append("built from upstream sources (unmodified, cached)")
        return fontio.load(cached.read_bytes())
    from .ops.tier1.geom import Master, erase_open_corners, repair_component_mismatches
    work = sources.working_copy(ds_path)
    ds = DesignSpaceDocument.fromfile(str(work))
    default = ds.findDefault()
    fonts, masters, keys = {}, [], []
    for s in ds.sources:
        k = (s.path, s.layerName)
        if k in keys:
            continue
        if s.path not in fonts:
            fonts[s.path] = ufoLib2.Font.open(s.path)
        keys.append(k)
        masters.append(Master(fonts[s.path], s.layerName))
    ctx.default_master = keys.index((default.path, default.layerName)) if default else 0
    # pre-filters that depend on geometry must see the designer's outlines, not ours
    for f in fonts.values():
        flt = f.lib.get("com.github.googlei18n.ufo2ft.filters", [])
        if any(x.get("name") == "eraseOpenCorners" for x in flt):
            for m in masters:
                if m.font is f:
                    erase_open_corners(m)
            f.lib["com.github.googlei18n.ufo2ft.filters"] = [x for x in flt if x.get("name") != "eraseOpenCorners"]
    fixed = repair_component_mismatches(masters, ctx.default_master)
    if fixed:
        ctx.log.append(f"sources: unified components of {len(fixed)} glyphs that differed across masters ({', '.join(fixed[:5])})")
    for i, o, op in outline_ops:
        args = o.get("args", {})
        try:
            inspect.signature(op.fn).bind(masters, ctx, **args)
        except TypeError as e:
            raise BuildError(f"op {i} ({o['op']}): bad arguments: {e}") from e
        try:
            op.check(masters, args)
            op.fn(masters, ctx, **args)
        except opsmod.OpError as e:
            raise BuildError(f"op {i} ({o['op']}): {e}") from e
    for pth, f in fonts.items():
        f.save(pth, overwrite=True)
    out = Path(tempfile.mkdtemp(prefix="cmtf-vf-")) / "out-VF.ttf"
    try:
        sources.compile_variable(work, out)
    except sources.SourceError as e:
        raise BuildError(str(e)) from e
    if not outline_ops:
        import shutil
        shutil.copyfile(out, cached)
        ctx.log.append("built from upstream sources (unmodified)")
    return fontio.load(out.read_bytes())


def build(r: dict) -> Built:
    rcp.validate(r)
    r = copy.deepcopy(r)
    src = r["base"]["source"]
    key = r["base"]["key"]
    path = fetch.get_file(src["repo"], src["commit"], src["path"], src["sha256"])
    try:
        report = lic.check_base(key, path)
    except lic.LicenseError as e:
        raise BuildError(f"licence gate: {e}") from e
    r["base"]["license"] = {"id": report.license_id, "rfn": report.rfn, "copyright": report.copyright}
    ctx = opsmod.Ctx(base_family=r["base"]["family"], rfn=report.rfn, recipe_id=r["id"], license_id=report.license_id)
    lic.check_new_name(r["name"]["family"], ctx.base_family, ctx.rfn)

    created = TTFont(path, lazy=True)["head"].created
    ops = [(i, o, opsmod.get(o["op"], o.get("v", 1))) for i, o in enumerate(r["ops"])]
    outline_ops = [x for x in ops if x[2].tier >= 1]
    if outline_ops or r["base"].get("build_from") == "upstream":
        tt = _build_from_sources(r, outline_ops, ctx)
    else:
        tt = fontio.load(path)
    for i, o, op in ops:
        if op.tier >= 1:
            continue
        args = o.get("args", {})
        try:
            inspect.signature(op.fn).bind(tt, ctx, **args)
        except TypeError as e:
            raise BuildError(f"op {i} ({o['op']}): bad arguments: {e}") from e
        try:
            op.check(tt, args)
            tt = op.fn(tt, ctx, **args)
        except opsmod.OpError as e:
            raise BuildError(f"op {i} ({o['op']}): {e}") from e
    if ctx.donors:
        _credit_donors(tt, ctx.donors)
        r["donors"] = ctx.donors
    _finalize(tt, ctx)
    tt["head"].created = created
    tt["head"].modified = created
    tt = fontio.roundtrip(tt)
    r["tool"] = {"comethoufont": __version__, "fonttools": __import__("fontTools").version}
    r["result"] = {"content_hash": fontio.content_hash(tt), "fingerprint": rcp.fingerprint(r)}
    return Built(r, tt, report, ctx.log)


def write_outputs(b: Built, outdir: Path, specimen: bool = True) -> dict:
    """Write font files + licence + recipe; returns a report dict (also written as report.json)."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    fam = b.recipe["name"]["family"]
    stem = fam.replace(" ", "") + ("-VF" if "fvar" in b.font else "")
    out = b.output()
    files = {}
    if "ttf" in b.recipe["outputs"].get("formats", ["ttf", "woff2"]):
        files["ttf"] = outdir / f"{stem}.ttf"
        files["ttf"].write_bytes(fontio.to_bytes(out))
    if "woff2" in b.recipe["outputs"].get("formats", ["ttf", "woff2"]):
        files["woff2"] = outdir / f"{stem}.woff2"
        files["woff2"].write_bytes(fontio.woff2(out))
    if specimen:
        files["specimen_woff2"] = outdir / f"{stem}.specimen.woff2"
        files["specimen_woff2"].write_bytes(fontio.woff2(b.output("latin-core")))
    lic_name = "OFL.txt" if b.license.license_id == "OFL-1.1" else "LICENSE.txt"
    files["license"] = outdir / lic_name
    files["license"].write_text(b.license.texts.get("upstream") or b.license.texts["google/fonts"])
    for d in b.recipe.get("donors", []):
        dl = lic.check_base(d["key"])
        f = outdir / f"{lic_name[:-4]}-{d['family'].replace(' ', '')}.txt"
        f.write_text(dl.texts.get("upstream") or dl.texts["google/fonts"])
        files[f"license_{d['key']}"] = f
    files["recipe"] = outdir / f"{stem}.recipe.json"
    files["recipe"].write_text(rcp.dumps(b.recipe))
    rep = {"recipe_id": b.recipe["id"], "family": fam, "base": b.recipe["base"]["family"],
           "license": b.license.to_json(), "donors": b.recipe.get("donors", []), "log": b.log, "font": describe_font(out),
           "content_hash": b.recipe["result"]["content_hash"],
           "files": {k: str(v) for k, v in files.items()},
           "sizes": {k: v.stat().st_size for k, v in files.items()}}
    (outdir / "report.json").write_text(json.dumps(rep, indent=2))
    return rep


def build_isolated(r: dict | Path, outdir: Path, timeout: int = 600) -> dict:
    """Build in a fresh Python process (isolates fontTools state; mirrors how a rebuild runs)."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    rp = outdir / "_in.recipe.json"
    if isinstance(r, dict):
        rp.write_text(rcp.dumps(r))
    else:
        rp.write_text(Path(r).read_text())
    p = subprocess.run([sys.executable, "-m", "comethoufont.build", str(rp), str(outdir)],
                       capture_output=True, text=True, timeout=timeout)
    rp.unlink(missing_ok=True)
    if p.returncode != 0:
        msg = (p.stderr.strip().splitlines() or ["(no output)"])[-1]
        raise BuildError(msg)
    return json.loads((outdir / "report.json").read_text())


def main(argv=None):
    argv = argv or sys.argv[1:]
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        b = build(rcp.load(Path(argv[0])))
        rep = write_outputs(b, Path(argv[1]))
    except (BuildError, rcp.RecipeError, lic.LicenseError, fetch.FetchError, opsmod.OpError) as e:
        print(f"BuildError: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "content_hash": rep["content_hash"], "files": rep["files"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
