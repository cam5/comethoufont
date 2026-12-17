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
    italic: "Built | None" = None    # companion italic (outputs.italic), built with the same recipe
    statics: list = field(default_factory=list)  # [(weight, Built)]: the other drawn static weights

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
    _win_metrics_cover_all(tt, ctx)


def _win_metrics_cover_all(tt: TTFont, ctx) -> None:
    """Windows clips glyphs outside usWinAscent/usWinDescent. Make them cover the outlines at every
    corner of the design space (heavier or wider masters reach further than the default)."""
    import itertools
    from fontTools.pens.boundsPen import ControlBoundsPen
    locs = [None]
    if "fvar" in tt:
        axes = tt["fvar"].axes
        locs += [dict(zip([a.axisTag for a in axes], c)) for c in
                 itertools.islice(itertools.product(*[(a.minValue, a.maxValue) for a in axes]), 16)]
    lo, hi = 0.0, 0.0
    for loc in locs:
        gs = tt.getGlyphSet(location=loc) if loc else tt.getGlyphSet()
        for g in tt.getBestCmap().values():
            pen = ControlBoundsPen(gs)
            gs[g].draw(pen)
            if pen.bounds:
                lo, hi = min(lo, pen.bounds[1]), max(hi, pen.bounds[3])
    os2 = tt["OS/2"]
    asc, desc = max(os2.usWinAscent, int(round(hi))), max(os2.usWinDescent, int(round(-lo)))
    if (asc, desc) != (os2.usWinAscent, os2.usWinDescent):
        ctx.log.append(f"finalize: win metrics {os2.usWinAscent}/{os2.usWinDescent} -> {asc}/{desc} to cover every axis extreme")
        os2.usWinAscent, os2.usWinDescent = asc, desc


def _synthesize_weight(ds, work, fonts, masters, ctx, **args):
    """Add a wght axis to single-weight sources.

    The face is placed on the axis by its measured stem (n stem / cap height, against stems calibrated
    from real variable families), not by its declared weight class. Light and heavy copies of every
    source aim at the calibrated stems for `min` and `max`; thinning is capped at `lighter`, thickening
    at `heavier` and, harder, at half the narrowest counter (n's inner gap horizontally, e's eye
    vertically) so counters never close. Axis values are the weights actually reached."""
    wmin, wmax = float(args.get("min", 300)), float(args.get("max", 800))
    lighter, heavier = float(args.get("lighter", 0.45)), float(args.get("heavier", 1.2))
    import shutil
    from fontTools.designspaceLib import AxisDescriptor, SourceDescriptor
    import ufoLib2
    from .measure.geometry import bounds, spans, ufo_polygons
    from .measure.metrics import stem_for_weight, weight_for_stem
    from .ops.tier1 import weight as embolden_op
    from .ops.tier1.geom import Master, _glyph_for, stem_x, stroke_y, zones
    wax = next((a for a in ds.axes if a.tag == "wght"), None)
    if wax is not None and wax.minimum < wax.maximum:
        raise BuildError("axes.synthesize_weight: the sources already have a weight axis; keep a wght range in axes.limit instead")
    if wax is not None:  # a degenerate (single-location) weight axis, as glyphsLib writes for one master
        ds.axes.remove(wax)
        for s_ in ds.sources:
            s_.location.pop(wax.name, None)
    d = masters[ctx.default_master]
    z = zones(d)
    stem, hstroke = stem_x(d), stroke_y(d)
    own = weight_for_stem(stem / z["cap"])
    # how far we can thicken before counters close
    n = _glyph_for(d, "n")
    sp = spans(ufo_polygons(d.glyphset, n), y=z["xh"] / 2) if n else []
    gap_x = (sp[1][0] - sp[0][1]) if len(sp) >= 2 else stem
    e = _glyph_for(d, "e")
    gap_y = hstroke * 2
    if e:
        pe = ufo_polygons(d.glyphset, e)
        be = bounds(pe)
        v = spans(pe, x=(be[0] + be[2]) / 2)
        gaps = [b[0] - a[1] for a, b in zip(v, v[1:])]
        gap_y = min(gaps) if gaps else gap_y
    plan = []
    if wmin < own - 50:
        frac = min(lighter, 1 - stem_for_weight(wmin) / (stem / z["cap"]))
        plan.append(("light", -frac))
    if wmax > own + 50:
        frac = min(heavier, stem_for_weight(wmax) / (stem / z["cap"]) - 1, 0.5 * gap_x / stem)
        plan.append(("heavy", frac))
    plan = [(k, f) for k, f in plan if abs(f) >= 0.08]
    if not plan:
        raise BuildError(f"axes.synthesize_weight: this face (about weight {own:.0f}) can't be pushed lighter or heavier "
                         f"far enough to make a family without closing its counters")
    points = {k: float(weight_for_stem(stem * (1 + f) / z["cap"])) for k, f in plan}
    lo, hi = points.get("light", float(own)), points.get("heavy", float(own))
    ax = AxisDescriptor()
    ax.tag, ax.name, ax.minimum, ax.default, ax.maximum = "wght", "Weight", lo, float(own), hi
    ds.axes.append(ax)
    originals = list(ds.sources)
    for s_ in originals:
        s_.location = {**s_.location, "Weight": float(own)}
    for pth, f in fonts.items():
        f.info.openTypeOS2WeightClass = int(min(max(own, 1), 1000))
    new_masters, new_fonts = list(masters), dict(fonts)
    for kind, frac in plan:
        target = points[kind]
        copies = {}
        for s_ in originals:
            if s_.path not in copies:
                dst = str(Path(s_.path).with_name(f"{Path(s_.path).stem}-{kind}.ufo"))
                if s_.path in fonts:
                    fonts[s_.path].save(s_.path, overwrite=True)  # persist repairs before copying
                if Path(dst).exists():
                    shutil.rmtree(dst)
                shutil.copytree(s_.path, dst)
                f = ufoLib2.Font.open(dst)
                f.info.openTypeOS2WeightClass = int(target)
                new_fonts[dst] = f
                copies[s_.path] = dst
            nd = SourceDescriptor()
            nd.path, nd.filename, nd.layerName = copies[s_.path], Path(copies[s_.path]).name, s_.layerName
            nd.location = {**s_.location, "Weight": target}
            nd.familyName, nd.styleName = s_.familyName, f"{s_.styleName or ''} {kind}".strip()
            ds.sources.append(nd)
            m = Master(new_fonts[copies[s_.path]], s_.layerName)
            yfrac = frac * 0.6
            if frac > 0:
                yfrac = min(yfrac, 0.5 * gap_y / hstroke)
            embolden_op([m], ctx, x=frac, y=yfrac)
            new_masters.append(m)
    ds.instances = []
    ctx.log.append(f"axes.synthesize_weight: face measures as weight {own:.0f}; wght axis {lo:g}-{hi:g} "
                   f"({', '.join(f'{k} stems x{1 + f:.2f}' for k, f in plan)})")
    ctx.synthetic_weight = True
    return new_masters, new_fonts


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
    from .ops.tier1.geom import Master, erase_open_corners, repair_anchor_mismatches, repair_component_mismatches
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
    anchors_fixed = repair_anchor_mismatches(masters)
    if anchors_fixed:
        ctx.log.append(f"sources: kept only shared anchors in {len(anchors_fixed)} glyphs ({', '.join(anchors_fixed[:5])})")
    fixed = repair_component_mismatches(masters, ctx.default_master)
    if fixed:
        ctx.log.append(f"sources: unified components of {len(fixed)} glyphs that differed across masters ({', '.join(fixed[:5])})")
    if outline_ops and outline_ops[0][1]["op"] == "axes.synthesize_weight":
        i, o, op = outline_ops[0]
        try:
            op.check(masters, o.get("args", {}))
        except opsmod.OpError as e:
            raise BuildError(f"op {i} ({o['op']}): {e}") from e
        masters, fonts = _synthesize_weight(ds, work, fonts, masters, ctx, **o.get("args", {}))
        outline_ops = outline_ops[1:]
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
    ds.write(str(work))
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


FAMILY_SPAN = 300  # a family covers at least Regular -> Bold


def weight_span(tt: TTFont) -> tuple[float, float] | None:
    w = next((a for a in tt["fvar"].axes if a.axisTag == "wght"), None) if "fvar" in tt else None
    return (w.minValue, w.maxValue) if w else None


def _weight_policy(tt: TTFont, r: dict, static_weights: list | None = None) -> None:
    """Fonts are weight families by default (outputs.weights = "family")."""
    if r["outputs"].get("weights", "family") != "family":
        return
    if static_weights:
        ws = sorted(set(static_weights) | {tt["OS/2"].usWeightClass})
        if ws[-1] - ws[0] >= FAMILY_SPAN:
            return
    span = weight_span(tt)
    if span and span[1] - span[0] >= FAMILY_SPAN:
        return
    have = f"weights {span[0]:g}-{span[1]:g}" if span else f"a single weight ({tt['OS/2'].usWeightClass})"
    raise BuildError(f"weights: this font has {have}; a family needs a weight axis spanning at least {FAMILY_SPAN} "
                     f"(Regular to Bold). Keep a wght range in axes.limit, start the recipe with axes.synthesize_weight "
                     f"(bases with sources), choose a base with weights, or set outputs.weights to \"single\".")


def italic_variant(r: dict) -> tuple[dict | None, str]:
    """The recipe for the companion italic, and how it's made:
    italic-binary (the base's drawn italic, settings-only recipes), italic-source (drawn italic sources,
    for outline recipes), oblique (synthetic slant of the upright sources), or None with a reason.
    Tier 2 ops are left out: an upright signature letter doesn't belong in an italic."""
    mode = r["outputs"].get("italic", "none")
    if mode == "none":
        return None, "not requested"
    info = fetch.base_info(r["base"]["key"])
    outline = any(opsmod.get(o["op"], o.get("v", 1)).tier >= 1 for o in r["ops"])
    it_bin = next((f for f in info["fonts"] if f["italic"]), None)
    up = info.get("upstream") or {}
    it_src, has_src = up.get("italic_source"), bool(up.get("source"))
    if mode == "auto" and outline and it_src:
        kind = "italic-source"
    elif mode == "auto" and not outline and it_bin:
        kind = "italic-binary"
    elif has_src:
        kind = "oblique"
    else:
        return None, (f"{info['family']} has no italic and no upstream sources to slant" if mode == "auto"
                      else f"{info['family']} has no upstream sources to slant")
    rr = copy.deepcopy(r)
    rr["id"] = r["id"] + "-italic"
    rr["outputs"] = {**rr["outputs"], "italic": "none"}
    rr["ops"] = [o for o in rr["ops"] if opsmod.get(o["op"], o.get("v", 1)).tier != 2]
    if it_bin and kind != "oblique":
        rr["base"]["source"] = {"kind": "gf-binary", "repo": info["gf_repo"], "commit": info["gf_commit"], "path": it_bin["path"],
                                **({"sha256": it_bin["sha256"]} if it_bin.get("sha256") else {"git_blob": it_bin["git_blob"]})}
    if kind == "italic-source":
        rr["base"]["upstream_source"] = {"repo": up["repo"], "commit": up["commit"], **it_src}
    if kind == "oblique":
        rr["base"]["build_from"] = "upstream"
        rr["ops"].insert(0, {"op": "outline.slant", "v": 1, "args": {"angle": r["outputs"].get("oblique_angle", 10)}})
    return rr, kind


def build(r: dict, _companion: bool = False) -> Built:
    rcp.validate(r)
    r = copy.deepcopy(r)
    src = r["base"]["source"]
    key = r["base"]["key"]
    path = fetch.get_file(src["repo"], src["commit"], src["path"], src.get("sha256"), git_blob=src.get("git_blob"))
    try:
        report = lic.check_base(key, path)
    except lic.LicenseError as e:
        raise BuildError(f"licence gate: {e}") from e
    r["base"]["license"] = {"id": report.license_id, "rfn": report.rfn, "copyright": report.copyright}
    ctx = opsmod.Ctx(base_family=r["base"]["family"], rfn=report.rfn, recipe_id=r["id"], license_id=report.license_id,
                     lenient=_companion, static_weight=r["outputs"].get("static_weight"))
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
            op.check(tt, {**args, "__lenient": True} if ctx.lenient else args)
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
    if ctx.synthetic_weight:
        r["result"]["synthetic_weight"] = True
    statics = []
    if not _companion and r["base"].get("statics"):
        for st in r["base"]["statics"]:
            rr = copy.deepcopy(r)
            rr["id"] = f"{r['id']}-w{st['weight']}"
            rr["base"]["statics"] = []
            rr["base"]["source"] = {k: v for k, v in r["base"]["source"].items() if k != "sha256"} | {"path": st["path"], "git_blob": st["git_blob"]}
            rr["outputs"] = {**rr["outputs"], "italic": "none", "weights": "single", "static_weight": st["weight"]}
            statics.append((st["weight"], build(rr, _companion=True)))
        r["result"]["statics"] = [{"weight": w, "content_hash": b.recipe["result"]["content_hash"]} for w, b in statics]
        ctx.log.append(f"statics: built {len(statics)} more drawn weights ({', '.join(str(w) for w, _ in statics)})")
    if not _companion:
        _weight_policy(tt, r, [w for w, _ in statics])
    italic = None
    if not _companion and r["outputs"].get("italic", "none") != "none":
        rr, kind = italic_variant(r)
        if rr is None:
            r["result"]["italic"] = {"mode": None, "reason": kind}
            ctx.log.append(f"italic companion: none ({kind})")
        else:
            italic = build(rr, _companion=True)
            r["result"]["italic"] = {"mode": kind, "content_hash": italic.recipe["result"]["content_hash"]}
            ctx.log.append(f"italic companion: {kind}")
    return Built(r, tt, report, ctx.log, italic, statics)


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
    if b.italic is not None:
        it = b.italic
        istem = fam.replace(" ", "") + "-Italic" + ("-VF" if "fvar" in it.font else "")
        iout = it.output(b.recipe["outputs"].get("subset", "latin"))
        files["italic_ttf"] = outdir / f"{istem}.ttf"
        files["italic_ttf"].write_bytes(fontio.to_bytes(iout))
        files["italic_woff2"] = outdir / f"{istem}.woff2"
        files["italic_woff2"].write_bytes(fontio.woff2(iout))
        if specimen:
            files["italic_specimen_woff2"] = outdir / f"{istem}.specimen.woff2"
            files["italic_specimen_woff2"].write_bytes(fontio.woff2(it.output("latin-core")))
    static_rep = []
    for w, sb in b.statics:
        style = (sb.font["name"].getDebugName(17) or sb.font["name"].getDebugName(2) or str(w)).replace(" ", "")
        sstem = f"{fam.replace(' ', '')}-{style}"
        sout = sb.output(b.recipe["outputs"].get("subset", "latin"))
        e = {"weight": w, "style": style}
        for kind, data in (("ttf", fontio.to_bytes(sout)), ("woff2", fontio.woff2(sout))):
            fp = outdir / f"{sstem}.{kind}"
            fp.write_bytes(data)
            files[f"w{w}_{kind}"] = fp
            e[kind] = str(fp)
        if specimen:
            fp = outdir / f"{sstem}.specimen.woff2"
            fp.write_bytes(fontio.woff2(sb.output("latin-core")))
            files[f"w{w}_specimen_woff2"] = fp
            e["specimen_woff2"] = str(fp)
        static_rep.append(e)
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
           "statics": static_rep, "weight_class": out["OS/2"].usWeightClass,
           "italic": ({"mode": b.recipe["result"]["italic"]["mode"], "log": b.italic.log, "font": describe_font(b.italic.font)}
                      if b.italic is not None else (b.recipe["result"].get("italic") or None)),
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
