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


def _finalize(tt: TTFont, ctx) -> None:
    """Hygiene applied to every build (part of the tool version, so rebuilds stay deterministic):
    no-break space uses the space glyph, so their widths match at every axis location."""
    for table in tt["cmap"].tables:
        if table.isUnicode() and 0x20 in table.cmap and 0xA0 in table.cmap and table.cmap[0xA0] != table.cmap[0x20]:
            table.cmap[0xA0] = table.cmap[0x20]
            ctx.log.append("finalize: U+00A0 mapped to the space glyph")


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
    ctx = opsmod.Ctx(base_family=r["base"]["family"], rfn=report.rfn, recipe_id=r["id"])
    lic.check_new_name(r["name"]["family"], ctx.base_family, ctx.rfn)

    tt = fontio.load(path)
    created = tt["head"].created
    for i, o in enumerate(r["ops"]):
        op = opsmod.get(o["op"], o.get("v", 1))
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
    files["recipe"] = outdir / f"{stem}.recipe.json"
    files["recipe"].write_text(rcp.dumps(b.recipe))
    rep = {"recipe_id": b.recipe["id"], "family": fam, "base": b.recipe["base"]["family"],
           "license": b.license.to_json(), "log": b.log, "font": describe_font(out),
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
