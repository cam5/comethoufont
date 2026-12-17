"""Design-system output: rebuild from a recipe and package the font for a codebase.

Package layout:
    fonts/<Family>-latin.woff2        Latin core (variable when the font is)
    fonts/<Family>-latin-ext.woff2    the rest of Western/Central European Latin, loaded only when used
    font.css                          @font-face (unicode-range split) + metric-matched fallback face
    tokens.json                       DTCG tokens: family stack, weights, sizes (+ optical size), metrics
    tokens.css                        the same as CSS custom properties
    OFL.txt, <family>.recipe.json, README.md

Fallback overrides follow the approach used by Next.js/fontaine: size-adjust from the ratio of
letter-frequency-weighted average widths, then ascent/descent/line-gap overrides divided by it, so the
fallback occupies the same box and line as the web font and swapping causes minimal layout shift.
Fallback metrics come from the open metric-compatible clones (Arimo=Arial, Tinos=Times New Roman,
Cousine=Courier New), measured once.
"""
from __future__ import annotations

import json, re
from pathlib import Path

from fontTools import subset as ftsubset
from fontTools.ttLib import TTFont

from . import fontio
from .measure.metrics import FREQ, regular_location

FALLBACKS = {
    "Arial": {"upem": 2048, "ascent": 1854, "descent": -434, "lineGap": 67, "avg_width": 0.47747, "generic": "sans-serif"},
    "Times New Roman": {"upem": 2048, "ascent": 1825, "descent": -443, "lineGap": 87, "avg_width": 0.4331, "generic": "serif"},
    "Courier New": {"upem": 2048, "ascent": 1705, "descent": -615, "lineGap": 0, "avg_width": 0.6001, "generic": "monospace"},
}
WEIGHT_NAMES = {"thin": 100, "extralight": 200, "light": 300, "regular": 400, "medium": 500, "semibold": 600,
                "bold": 700, "extrabold": 800, "black": 900}


def _cps(spec: str) -> set[int]:
    return set(ftsubset.parse_unicodes(spec))


def _ranges(cps: set[int]) -> str:
    out, s = [], sorted(cps)
    i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1] == s[j] + 1:
            j += 1
        out.append(f"U+{s[i]:04X}" if i == j else f"U+{s[i]:04X}-{s[j]:04X}")
        i = j + 1
    return ", ".join(out)


def subset_cps(tt: TTFont, cps: set[int]) -> TTFont:
    out = fontio.roundtrip(tt)
    o = ftsubset.Options()
    o.layout_features = ["*"]
    o.name_IDs = ["*"]
    o.name_languages = ["*"]
    o.notdef_outline = True
    s = ftsubset.Subsetter(o)
    s.populate(unicodes=cps)
    s.subset(out)
    if "OS/2" in out:
        out["OS/2"].recalcAvgCharWidth(out)
    return fontio.roundtrip(out)


def avg_width(tt: TTFont) -> float:
    loc = regular_location(tt)
    gs = tt.getGlyphSet(location=loc) if loc else tt.getGlyphSet()
    cm = tt.getBestCmap()
    tot = sum(gs[cm[ord(c)]].width * f for c, f in FREQ.items() if ord(c) in cm)
    return tot / sum(f for c, f in FREQ.items() if ord(c) in cm) / tt["head"].unitsPerEm


def pick_fallback(tt: TTFont, category: list[str] | None = None) -> str:
    cats = {c.upper() for c in category or []}
    loc = regular_location(tt)
    gs = tt.getGlyphSet(location=loc) if loc else tt.getGlyphSet()
    cm = tt.getBestCmap()
    advances = {gs[cm[ord(c)]].width for c in "ilmwMW0" if ord(c) in cm}
    if len(advances) == 1:  # the built font is actually monospaced (a family's category may say both)
        return "Courier New"
    if "SERIF" in cats:
        return "Times New Roman"
    from .measure.metrics import measure
    c = measure(tt).get("contrast")
    return "Times New Roman" if (c is not None and c < 0.5 and "SANS_SERIF" not in cats) else "Arial"


def fallback_face(tt: TTFont, family: str, fallback: str) -> tuple[str, dict]:
    fb = FALLBACKS[fallback]
    upem = tt["head"].unitsPerEm
    hh = tt["hhea"]
    size_adjust = avg_width(tt) / fb["avg_width"]
    vals = {"size_adjust": size_adjust, "ascent": hh.ascent / upem / size_adjust,
            "descent": abs(hh.descent) / upem / size_adjust, "line_gap": hh.lineGap / upem / size_adjust}
    css = (f'@font-face {{\n  font-family: "{family} Fallback";\n  src: local("{fallback}");\n'
           f'  size-adjust: {vals["size_adjust"] * 100:.2f}%;\n  ascent-override: {vals["ascent"] * 100:.2f}%;\n'
           f'  descent-override: {vals["descent"] * 100:.2f}%;\n  line-gap-override: {vals["line_gap"] * 100:.2f}%;\n}}\n')
    return css, vals


def _axis(tt, tag):
    if "fvar" not in tt:
        return None
    return next((a for a in tt["fvar"].axes if a.axisTag == tag), None)


def face_css(tt: TTFont, family: str, url: str, unicode_range: str, italic: bool = False,
             weight_value: int | None = None) -> str:
    """weight_value: a drawn static's catalogue weight (its OS/2 class may be 250 for Thin, a Windows workaround)."""
    w, wd, sl = _axis(tt, "wght"), _axis(tt, "wdth"), _axis(tt, "slnt")
    weight = f"{w.minValue:g} {w.maxValue:g}" if w else str(weight_value or tt["OS/2"].usWeightClass)
    lines = [f'  font-family: "{family}";',
             f'  src: url("{url}") format("woff2-variations"), url("{url}") format("woff2");' if "fvar" in tt
             else f'  src: url("{url}") format("woff2");',
             f"  font-weight: {weight};"]
    if wd:
        lines.append(f"  font-stretch: {wd.minValue:g}% {wd.maxValue:g}%;")
    if italic:
        lines.append("  font-style: italic;")
    elif sl and sl.minValue < sl.maxValue:
        lines.append(f"  font-style: oblique {-sl.maxValue:g}deg {-sl.minValue:g}deg;")
    else:
        lines.append(f"  font-style: {'italic' if tt['post'].italicAngle else 'normal'};")
    lines += ["  font-display: swap;", f"  unicode-range: {unicode_range};"]
    return "@font-face {\n" + "\n".join(lines) + "\n}\n"


def read_scales(tokens: dict) -> tuple[dict, dict]:
    """Pull weight and font-size scales out of a DTCG-ish tokens file (any nesting)."""
    weights, sizes = {}, {}
    def walk(node, path):
        if isinstance(node, dict):
            if "$value" in node or "value" in node:
                v = node.get("$value", node.get("value"))
                t = (node.get("$type") or node.get("type") or "").lower()
                p = ".".join(path).lower()
                name = path[-1]
                if t == "fontweight" or ("weight" in p and isinstance(v, (int, float, str))):
                    try:
                        weights[name] = float(WEIGHT_NAMES.get(str(v).lower().replace("-", ""), v))
                    except (TypeError, ValueError):
                        pass
                elif ("size" in p or t in ("dimension", "fontsize")) and isinstance(v, (int, float, str)):
                    m = re.match(r"^\s*([\d.]+)\s*(px|rem)?\s*$", str(v))
                    if m and ("size" in p or t == "fontsize"):
                        sizes[name] = float(m.group(1)) * (16 if m.group(2) == "rem" else 1)
                return
            for k, x in node.items():
                if not k.startswith("$"):
                    walk(x, path + [k])
    walk(tokens, [])
    return weights, sizes


def package(built_dir: Path, outdir: Path, weights: dict | None = None, sizes: dict | None = None,
            category: list[str] | None = None, fallback: str | None = None) -> dict:
    """Package a built font (an output dir from build.write_outputs) for a design system."""
    built_dir, outdir = Path(built_dir), Path(outdir)
    rep = json.loads((built_dir / "report.json").read_text())
    recipe = json.loads(Path(rep["files"]["recipe"]).read_text())
    family = rep["family"]
    stem = family.replace(" ", "")
    tt = fontio.load(Path(rep["files"]["ttf"]).read_bytes())
    (outdir / "fonts").mkdir(parents=True, exist_ok=True)
    core = _cps(fontio.LATIN_CORE) & set(tt.getBestCmap())
    ext = (_cps(fontio.LATIN) & set(tt.getBestCmap())) - core
    css = [f"/* {family}: a Modified Version of {rep['base']}, SIL Open Font License 1.1 (see OFL.txt). "
           f"Built by comethoufont from recipe {recipe['id']}. */\n"]
    files = {}
    for name, cps in (("latin", core), ("latin-ext", ext)):
        if not cps:
            continue
        f = outdir / "fonts" / f"{stem}-{name}.woff2"
        f.write_bytes(fontio.woff2(subset_cps(tt, cps)))
        files[name] = {"path": f"fonts/{f.name}", "bytes": f.stat().st_size}
        css.append(face_css(tt, family, f"fonts/{f.name}", _ranges(cps)))
    for e in rep.get("statics") or []:  # drawn static weights: one face per weight
        stt = fontio.load(Path(e["ttf"]).read_bytes())
        scmap = set(stt.getBestCmap())
        for name, cps in (("latin", _cps(fontio.LATIN_CORE) & scmap), ("latin-ext", (_cps(fontio.LATIN) & scmap) - _cps(fontio.LATIN_CORE))):
            if not cps:
                continue
            f = outdir / "fonts" / f"{stem}-{e['style']}-{name}.woff2"
            f.write_bytes(fontio.woff2(subset_cps(stt, cps)))
            files[f"{e['style']}-{name}"] = {"path": f"fonts/{f.name}", "bytes": f.stat().st_size}
            css.append(face_css(stt, family, f"fonts/{f.name}", _ranges(cps), weight_value=e["weight"]))
    if "italic_ttf" in rep["files"]:
        itt = fontio.load(Path(rep["files"]["italic_ttf"]).read_bytes())
        icore = _cps(fontio.LATIN_CORE) & set(itt.getBestCmap())
        iext = (_cps(fontio.LATIN) & set(itt.getBestCmap())) - icore
        for name, cps in (("latin", icore), ("latin-ext", iext)):
            if not cps:
                continue
            f = outdir / "fonts" / f"{stem}-Italic-{name}.woff2"
            f.write_bytes(fontio.woff2(subset_cps(itt, cps)))
            files[f"italic-{name}"] = {"path": f"fonts/{f.name}", "bytes": f.stat().st_size}
            css.append(face_css(itt, family, f"fonts/{f.name}", _ranges(cps), italic=True))
    fallback = fallback or pick_fallback(tt, category)
    fb_css, fb = fallback_face(tt, family, fallback)
    css.append(fb_css)
    generic = FALLBACKS[fallback]["generic"]
    stack = [family, f"{family} Fallback", generic]
    # weights: system scale clamped into the font's range
    w = _axis(tt, "wght")
    available = sorted({tt["OS/2"].usWeightClass} | {e["weight"] for e in rep.get("statics") or []})
    lo, hi = (w.minValue, w.maxValue) if w else (available[0], available[-1])
    wscale = weights or {k: v for k, v in WEIGHT_NAMES.items() if (lo <= v <= hi if w else v in available)}
    wt, clamped = {}, {}
    for k, v in wscale.items():
        cv = min(max(v, lo), hi) if w else min(available, key=lambda a: abs(a - v))  # statics: nearest drawn weight
        wt[k] = {"$type": "fontWeight", "$value": cv}
        if cv != v:
            clamped[k] = (v, cv)
    # sizes: optical size follows px when the font has opsz (browsers do this with font-optical-sizing: auto)
    o = _axis(tt, "opsz")
    st = {}
    for k, px in (sizes or {}).items():
        e = {"$type": "dimension", "$value": f"{px:g}px"}
        if o:
            e["$extensions"] = {"comethoufont": {"opsz": min(max(px, o.minValue), o.maxValue)}}
        st[k] = e
    upem = tt["head"].unitsPerEm
    hh, os2 = tt["hhea"], tt["OS/2"]
    cap = os2.sCapHeight or 0
    xh = os2.sxHeight or 0
    center_off = ((hh.ascent - abs(hh.descent)) / 2 - cap / 2) / upem  # em; 0 = caps centred in any line box
    metrics = {"unitsPerEm": upem, "ascent": round(hh.ascent / upem, 4), "descent": round(abs(hh.descent) / upem, 4),
               "lineGap": round(hh.lineGap / upem, 4), "capHeight": round(cap / upem, 4), "xHeight": round(xh / upem, 4),
               "capCenterOffsetEm": round(center_off, 4)}
    tokens = {"font": {slug(family): {
        "family": {"$type": "fontFamily", "$value": stack},
        "weight": wt, **({"size": st} if st else {}),
        "$extensions": {"comethoufont": {"metrics": metrics, "recipe": recipe["id"], "base": rep["base"],
                                          "license": "OFL-1.1", "fallback": {"font": fallback, **{k: round(v, 4) for k, v in fb.items()}}}}}}}
    (outdir / "tokens.json").write_text(json.dumps(tokens, indent=2) + "\n")
    css_vars = [f'  --font-{slug(family)}: {", ".join(json.dumps(x) if " " in x or x == family else x for x in stack)};']
    css_vars += [f"  --font-{slug(family)}-weight-{k}: {v['$value']:g};" for k, v in wt.items()]
    css_vars += [f"  --font-{slug(family)}-size-{k}: {v['$value']};" for k, v in st.items()]
    (outdir / "tokens.css").write_text(":root {\n" + "\n".join(css_vars) + "\n}\n")
    (outdir / "font.css").write_text("\n".join(css))
    (outdir / "OFL.txt").write_text(Path(rep["files"]["license"]).read_text())
    for k, v in rep["files"].items():
        if k.startswith("license_"):  # Tier 2 donors' licences travel too
            (outdir / Path(v).name).write_text(Path(v).read_text())
    (outdir / f"{stem}.recipe.json").write_text(json.dumps(recipe, indent=2, ensure_ascii=False) + "\n")
    (outdir / "README.md").write_text(_readme(family, rep, recipe, fallback, metrics, clamped))
    return {"family": family, "files": files, "fallback": fallback, "fallback_overrides": {k: round(v, 4) for k, v in fb.items()},
            "metrics": metrics, "weights": {k: v["$value"] for k, v in wt.items()}, "clamped_weights": clamped,
            "sizes": {k: v["$value"] for k, v in st.items()}, "out": str(outdir)}


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _readme(family, rep, recipe, fallback, metrics, clamped) -> str:
    cl = "".join(f"\n- `{k}` asked for {a:g}, clamped to {b:g} (the font's range)" for k, (a, b) in clamped.items())
    return f"""# {family}

A Modified Version of **{rep['base']}** ({rep['license']['copyright']}), released under the
SIL Open Font License 1.1 (`OFL.txt`). Built by comethoufont from `{Path(rep['files']['recipe']).name}`;
rebuild it anywhere with `comethoufont rebuild {family.replace(' ', '')}.recipe.json`.

## Use

```css
@import "./font.css";
@import "./tokens.css";
body {{ font-family: var(--font-{slug(family)}); font-optical-sizing: auto; }}
```

`font.css` loads Latin core first and Latin Extended only when a page uses those characters.
While the font loads, text is set in **{fallback}** adjusted to the same width and line box
(`{family} Fallback`), so the swap barely moves the layout.

## Metrics

Ascent {metrics['ascent']} em, descent {metrics['descent']} em, line gap {metrics['lineGap']} em,
cap height {metrics['capHeight']} em, x-height {metrics['xHeight']} em.
Cap-height centring offset in any line box: {metrics['capCenterOffsetEm']} em
(0 means capitals sit exactly in the middle of buttons and inputs).{cl}

## Licence

The OFL travels with these files. Don't sell the fonts on their own; don't use the original
family's name ({rep['base']}) for this version.
"""
