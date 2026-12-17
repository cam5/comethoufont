"""Specimen builder: one self-contained HTML file (fonts as base64 woff2, recipes embedded as JSON).
Modes: grid (candidates + per-card original + a common-pool reference) and single (refined/final, with downloads).
Size budget (PLAN.md §5): grid <= 1.5 MB, single <= 2.0 MB, enforced."""
from __future__ import annotations

import base64, gzip, hashlib, html, json, re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from fontTools.varLib import instancer

from .. import fetch, fontio, recipe as rcp, license as lic

BUDGET = {"grid": 1_500_000, "single": 2_000_000}
SAMPLE = "Sphinx of black quartz, judge my vow"
PARAGRAPH = ("Good type makes a page feel inevitable. Every letter carries the same weight of attention; the "
             "rhythm of stems and counters sets a pace the reader never has to think about. When it works, the "
             "words seem to arrive by themselves, warm and sure, and the reader stays.")
SPACING = ["nnonn oonoo HHOHH", "nnInn OOIOO 0101", "hamburgefonstiv", "HAMBURGEFONSTIV"]
TOGGLE_OK = re.compile(r"^(ss\d\d|cv\d\d|salt|onum|tnum|zero|smcp)$")
# Short names for axes whose fvar names are long or opaque (registered + Roboto-Flex-style parametric axes).
AXIS_NAMES = {"wght": "Weight", "wdth": "Width", "opsz": "Optical size", "slnt": "Slant", "ital": "Italic",
              "GRAD": "Grade", "XOPQ": "Stem", "YOPQ": "Hairline", "XTRA": "Counter width", "YTLC": "x-height",
              "YTUC": "Cap height", "YTAS": "Ascender", "YTDE": "Descender", "YTFI": "Figure height",
              "SOFT": "Softness", "WONK": "Wonky", "CASL": "Casual", "MONO": "Monospace", "CRSV": "Cursive",
              "FLAR": "Flare", "VOLM": "Volume"}


def _axes(axes: list[dict]) -> list[dict]:
    return [{**a, "name": AXIS_NAMES.get(a["tag"], a["name"])} for a in axes]


class BudgetError(RuntimeError):
    pass


@dataclass
class Candidate:
    """A built candidate: an output dir written by build.write_outputs."""
    dir: Path
    why: str = ""

    @property
    def report(self) -> dict:
        return json.loads((self.dir / "report.json").read_text())

    @property
    def recipe(self) -> dict:
        return json.loads(Path(self.report["files"]["recipe"]).read_text())


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _face(css_name: str, woff2: bytes, style: str = "normal", weight: str = "1 1000") -> str:
    return (f"@font-face{{font-family:'{css_name}';src:url(data:font/woff2;base64,{_b64(woff2)}) format('woff2');"
            f"font-display:block;font-weight:{weight};font-style:{style}}}")


def _plain_names(tt, label: str):
    """Comparison fonts are embedded only for viewing in this page; give them a neutral internal name."""
    n = tt["name"]
    ps = re.sub(r"[^A-Za-z0-9]", "", label)
    for nid, s in {1: label, 2: "Regular", 4: label, 6: ps, 16: label, 17: "Regular"}.items():
        n.setName(s, nid, 3, 1, 0x409)
    n.names = [r for r in n.names if r.nameID in (0, 1, 2, 4, 6, 13, 14, 16, 17) or r.nameID >= 256]
    return tt


def original_instance(r: dict) -> bytes:
    """Unmodified base, pinned where the candidate sits by default: an honest 'before' for 'Compare original'."""
    src = r["base"]["source"]
    tt = fontio.load(fetch.get_file(src["repo"], src["commit"], src["path"], src.get("sha256"), git_blob=src.get("git_blob")))
    if "fvar" in tt:
        limits = next((o["args"]["limits"] for o in r["ops"] if o["op"] == "axes.limit"), {})
        loc = {}
        for a in tt["fvar"].axes:
            v = limits.get(a.axisTag)
            if isinstance(v, (int, float)):
                loc[a.axisTag] = v
            elif isinstance(v, (list, tuple)) and len(v) == 3:
                loc[a.axisTag] = v[1]
            elif isinstance(v, (list, tuple)) and len(v) == 2:
                loc[a.axisTag] = min(max(a.defaultValue, v[0]), v[1])
            else:
                loc[a.axisTag] = a.defaultValue
        tt = fontio.roundtrip(instancer.instantiateVariableFont(tt, loc, inplace=False))
    return fontio.woff2(_plain_names(fontio.subset(tt, "latin-core"), f"Original {r['name']['family']}"))


def reference_font(key: str = "inter") -> tuple[bytes, dict, lic.LicenseReport]:
    """An unmodified font shown for comparison (the common-pool reference, or a pairing companion):
    other axes pinned at default, wght kept, Latin core, neutral internal name."""
    info = fetch.base_info(key)
    f, path = fetch.base_font(key)
    tt = fontio.load(path)
    axes = []
    if "fvar" in tt:
        pins = {a.axisTag: a.defaultValue for a in tt["fvar"].axes if a.axisTag != "wght"}
        wght = next((a for a in tt["fvar"].axes if a.axisTag == "wght"), None)
        tt = fontio.roundtrip(instancer.instantiateVariableFont(tt, pins, inplace=False))
        if wght:
            axes = [{"tag": "wght", "name": "Weight", "min": wght.minValue, "default": 400.0 if wght.minValue <= 400 <= wght.maxValue else wght.defaultValue, "max": wght.maxValue, "hidden": False}]
    report = lic.check_base(key, path)
    return fontio.woff2(_plain_names(fontio.subset(tt, "latin-core"), "Pool reference")), \
        {"family": info["family"], "axes": axes}, report


def _licence_blocks(items: list[tuple[str, str, str]]) -> list[dict]:
    """[(font label, base family, licence text)] -> deduped by text."""
    out: dict[str, dict] = {}
    for label, base, text in items:
        k = hashlib.sha1(text.encode()).hexdigest()
        out.setdefault(k, {"bases": [], "text": text})
        if base not in out[k]["bases"]:
            out[k]["bases"].append(base)
    return list(out.values())


WEIGHT_NAMES = {100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular", 500: "Medium", 600: "SemiBold",
                700: "Bold", 800: "ExtraBold", 900: "Black", 1000: "ExtraBlack"}


def _weights(rep: dict, r: dict) -> dict | None:
    """Weight range of a built candidate, and whether it was synthesized or is a set of drawn statics."""
    if rep.get("statics"):
        ws = sorted({rep.get("weight_class", 400)} | {e["weight"] for e in rep["statics"]})
        return {"min": ws[0], "max": ws[-1], "steps": [(v, WEIGHT_NAMES.get(v, str(v))) for v in ws],
                "synthetic": False, "statics": True}
    w = next((a for a in rep["font"]["axes"] if a["tag"] == "wght"), None)
    if not w:
        return None
    steps = [(v, n) for v, n in WEIGHT_NAMES.items() if w["min"] <= v <= w["max"]]
    for edge in (w["min"], w["max"]):  # show the real ends too (synthesized axes end where the design allowed)
        if all(abs(edge - v) > 30 for v, _ in steps):
            steps.append((edge, f"{edge:g}"))
    return {"min": w["min"], "max": w["max"], "steps": sorted(steps),
            "synthetic": bool((r.get("result") or {}).get("synthetic_weight"))}


def _weight_note(wt: dict | None) -> str:
    if not wt:
        return " · one weight"
    return f" · weights {wt['min']:g}–{wt['max']:g}" + (" (synthesized)" if wt["synthetic"] else " (drawn statics)" if wt.get("statics") else "")


def _distance_note(rep: dict) -> str:
    """' · 2.4 from the pool (nearest: Lora)' when a corpus is installed."""
    try:
        from .. import corpus
        from ..measure.metrics import measure
        from fontTools.ttLib import TTFont
        if not corpus.rows():
            return ""
        d, near = corpus.pool_distance(measure(TTFont(rep["files"]["ttf"])))
        return f" · {d:.1f} from the common pool (nearest: {near})"
    except Exception:
        return ""


def _toggles(report: dict, r: dict) -> list[str]:
    """Optional features worth a toggle; features already made default by the recipe are left out."""
    frozen = {t for o in r["ops"] if o["op"] == "features.default" for t in o["args"]["features"]}
    return [t for t in report["font"]["features"] if TOGGLE_OK.match(t) and t not in frozen]


def _render(mode, title, heading, subhead, search, faces, data, recipes, files, tokens_css="") -> str:
    tpl = resources.files("comethoufont.specimen").joinpath("template.html").read_text()
    rec_html = "\n".join(
        f'<script type="application/json" data-cmtf="recipe" data-id="{html.escape(i)}" data-name="{html.escape(n)}">{rcp.embed_json(r)}</script>'
        for i, n, r in recipes)
    file_html = "\n".join(
        f'<script type="application/octet-stream" data-cmtf="file" data-name="{html.escape(n)}" data-gz="{1 if gz else 0}">{_b64(b)}</script>'
        for n, b, gz in files)
    rep = {"{{TITLE}}": html.escape(title), "{{SEARCH}}": html.escape(search), "{{HEADING}}": html.escape(heading),
           "{{SUBHEAD}}": html.escape(subhead), "{{FONTFACES}}": "\n".join(faces), "{{DATA}}": rcp.embed_json(data),
           "{{RECIPES}}": rec_html, "{{FILES}}": file_html, "{{TOKENS_CSS}}": tokens_css}
    for k, v in rep.items():
        tpl = tpl.replace(k, v)
    return tpl


def _attribution(entries: list[tuple[str, str, str, str]], donors: dict | None = None) -> str:
    """[(new family, base family, copyright, licence id)]; donors: {family: [donor dicts]}"""
    out = []
    for fam, base, cr, lid in entries:
        s = f"{fam} is a Modified Version of {base} ({cr}; {lid})"
        for d in (donors or {}).get(fam, []):
            s += f", with {', '.join(d['glyphs'])} from {d['family']} ({d['copyright']}; {d['license']})"
        out.append(s + ".")
    return " ".join(out)


def _donor_licences(rep: dict) -> list[tuple[str, str, str]]:
    return [(rep["family"], d["family"], Path(v).read_text()) for k, v in rep["files"].items() if k.startswith("license_")
            for d in rep.get("donors", []) if k == f"license_{d['key']}"]


def grid(cands: list[Candidate], out: Path, brief: str, sample: str | None = None, reference: str = "inter") -> dict:
    letters = "ABCDEFGH"
    faces, fonts, recipes, lic_items, attrib, donors = [], [], [], [], [], {}
    degraded = []
    for i, c in enumerate(cands):
        rep, r = c.report, c.recipe
        fid = letters[i]
        woff = Path(rep["files"]["specimen_woff2"]).read_bytes()
        faces.append(_face(f"cmtf-{fid}", woff))
        orig = original_instance(r)
        faces.append(_face(f"cmtf-{fid}-orig", orig))
        wt = _weights(rep, r)
        fonts.append({"id": fid, "role": "candidate", "label": rep["family"], "weights": wt,
                      "from": f"from {rep['base']}" + _weight_note(wt) + _distance_note(rep),
                      "why": c.why or r.get("why", ""), "css": f"cmtf-{fid}", "axes": _axes(rep["font"]["axes"]),
                      "toggles": _toggles(rep, r), "feature_names": rep["font"]["feature_names"],
                      "orig": {"css": f"cmtf-{fid}-orig", "axes": []}, "recipe": True})
        recipes.append((fid, rep["family"], r))
        ltext = Path(rep["files"]["license"]).read_text()
        lic_items.append((rep["family"], rep["base"], ltext))
        lic_items += _donor_licences(rep)
        attrib.append((rep["family"], rep["base"], rep["license"]["copyright"], rep["license"]["id"]))
        donors[rep["family"]] = rep.get("donors", [])
    if reference:
        rw, rinfo, rlic = reference_font(reference)
        faces.append(_face("cmtf-ref", rw))
        fonts.append({"id": "R", "role": "reference", "label": rinfo["family"], "from": "common-pool reference, unmodified",
                      "why": "", "css": "cmtf-ref", "axes": rinfo["axes"], "toggles": [], "orig": None, "recipe": False})
        lic_items.append((rinfo["family"], rinfo["family"], rlic.texts.get("upstream") or rlic.texts["google/fonts"]))
    page_id = hashlib.sha1("".join(rcp.fingerprint(r) for _, _, r in recipes).encode()).hexdigest()[:8]
    data = {"mode": "grid", "sample": sample or SAMPLE, "paragraph": PARAGRAPH, "spacing": SPACING, "fonts": fonts,
            "page_id": page_id, "attribution": _attribution(attrib, donors), "licenses": _licence_blocks(lic_items),
            "download_name": "candidates"}
    names = ", ".join(f["label"] for f in fonts if f["role"] == "candidate")
    page = _render("grid", "Typeface candidates", "Typeface candidates",
                   f"Brief: “{brief}”. {len(cands)} directions, each a modified open-licensed font. React by picking, sliding and noting; then copy your settings back to the chat.",
                   f"An interactive type specimen comparing {len(cands)} candidate typefaces ({names}) side by side, with sliders for each font's variable axes, a compare-with-original toggle, and a button that copies the chosen settings. Looks like a foundry specimen sheet.",
                   faces, data, recipes, [])
    return _finish(page, out, "grid", degraded)


def single(cand: Candidate, out: Path, sample: str | None = None, tokens_css: str = "", note: str = "",
           pair: str | None = None) -> dict:
    rep, r = cand.report, cand.recipe
    files = rep["files"]
    woff = Path(files["woff2"]).read_bytes() if "woff2" in files else Path(files["specimen_woff2"]).read_bytes()
    statics = rep.get("statics") or []
    faces = [_face("cmtf-A", woff, weight=str(rep.get("weight_class", 400)) if statics else "1 1000"),
             _face("cmtf-A-orig", original_instance(r))]
    for e in statics:  # each drawn weight is its own face; the weight ladder picks them by font-weight
        faces.append(_face("cmtf-A", Path(e["specimen_woff2"]).read_bytes(), weight=str(e["weight"])))
    has_italic = "italic_woff2" in files
    if has_italic:
        faces.append(_face("cmtf-A", Path(files["italic_woff2"]).read_bytes(), "italic"))
    fonts = [{"id": "A", "role": "candidate", "label": rep["family"], "from": f"from {rep['base']}", "why": r.get("why", ""),
              "weights": _weights(rep, r),
              "css": "cmtf-A", "axes": _axes(rep["font"]["axes"]), "toggles": _toggles(rep, r), "feature_names": rep["font"]["feature_names"],
              "orig": {"css": "cmtf-A-orig", "axes": []}, "recipe": True,
              "italic": ({"mode": (rep.get("italic") or {}).get("mode")} if has_italic else None)}]
    ltext = Path(files["license"]).read_text()
    pair_data, pair_lic = None, []
    if pair:
        pw, pinfo, plic = reference_font(pair)
        faces.append(_face("cmtf-pair", pw))
        pair_data = {"label": pinfo["family"], "css": "cmtf-pair", "axes": pinfo["axes"]}
        pair_lic = [(pinfo["family"], pinfo["family"], plic.texts.get("upstream") or plic.texts["google/fonts"])]
    dl = []
    for k in ["ttf", "woff2", "italic_ttf", "italic_woff2"] + [f"w{e['weight']}_woff2" for e in statics]:
        if k in files:
            b = Path(files[k]).read_bytes()
            gz = k.endswith("ttf")
            dl.append((Path(files[k]).name, gzip.compress(b, 9, mtime=0) if gz else b, gz))
    dl.append((Path(files["license"]).name, gzip.compress(ltext.encode(), 9, mtime=0), True))
    for k, v in files.items():
        if k.startswith("license_"):
            dl.append((Path(v).name, gzip.compress(Path(v).read_text().encode(), 9, mtime=0), True))
    data = {"mode": "single", "sample": sample or SAMPLE, "paragraph": PARAGRAPH, "spacing": SPACING, "fonts": fonts,
            "page_id": rcp.fingerprint(r)[:8],
            "attribution": _attribution([(rep["family"], rep["base"], rep["license"]["copyright"], rep["license"]["id"])],
                                        {rep["family"]: rep.get("donors", [])}),
            "licenses": _licence_blocks([(rep["family"], rep["base"], ltext)] + _donor_licences(rep) + pair_lic),
            "pair": pair_data,
            "download_name": rep["family"].replace(" ", "")}
    page = _render("single", f"{rep['family']} specimen", rep["family"],
                   note or f"A Modified Version of {rep['base']}, built from the recipe embedded below. Type in the big line, move the sliders, compare with the original.",
                   f"An interactive type specimen for the {rep['family']} typeface: a type tester, axis sliders, size ladder, spacing strings, paragraphs, numerals and interface components set in the font, plus its rebuild recipe and font downloads.",
                   faces, data, [("A", rep["family"], r)], dl, tokens_css)
    return _finish(page, out, "single", [])


def _finish(page: str, out: Path, mode: str, degraded: list[str]) -> dict:
    size = len(page.encode())
    if size > BUDGET[mode]:
        raise BudgetError(f"{mode} specimen is {size/1e6:.2f} MB, over the {BUDGET[mode]/1e6:.1f} MB budget. "
                          f"Narrow axis ranges or pin axes in the candidates' recipes, or use fewer candidates.")
    out = Path(out)
    out.write_text(page)
    return {"path": str(out), "bytes": size, "budget": BUDGET[mode], "degraded": degraded}
