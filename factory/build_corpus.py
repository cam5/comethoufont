"""Offline factory: build src/comethoufont/data/corpus.jsonl from a sparse checkout of google/fonts.

    git clone (sparse: */METADATA.pb, licence files, upright *.ttf) at a pinned commit, then
    python factory/build_corpus.py /path/to/google-fonts-checkout <commit>

One row per Latin family: metadata, licence and RFN (from the GF copy; the upstream licence is
confirmed again at build time), the upright font file pinned by sha256, axes, stylistic sets,
measurements (measure/metrics.py) and distance from the common pool (data/pool.txt).
"""
from __future__ import annotations

import hashlib, json, re, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from comethoufont.license import detect_id, find_rfns  # noqa: E402
from comethoufont.measure.metrics import FEATURES, measure  # noqa: E402

LIC = {"OFL": "OFL-1.1", "APACHE2": "Apache-2.0", "UFL": "UFL-1.0"}
SKIP_CATEGORIES = set()  # keep all; the ranker filters


def pb(text, field):
    return re.findall(rf'^\s*{field}:\s*"([^"]*)"', text, re.M)


def pb1(text, field):
    v = pb(text, field)
    return v[0] if v else None


def font_entries(text):
    out = []
    for m in re.finditer(r"fonts \{(.*?)\n\}", text, re.S):
        blk = m.group(1)
        out.append({"filename": pb1(blk, "filename"), "style": pb1(blk, "style"),
                    "weight": int((re.search(r"weight:\s*(\d+)", blk) or [0, 0])[1])})
    return out


def choose_upright(d: Path, entries):
    files = [e for e in entries if e["filename"] and (d / e["filename"]).exists() and e["style"] == "normal"]
    var = [e for e in files if "[" in e["filename"]]
    if var:
        return var[0]["filename"]
    reg = sorted(files, key=lambda e: abs(e["weight"] - 400))
    return reg[0]["filename"] if reg else None


def _weight_range(tt, entries):
    """[min, max] weight the family ships: the wght axis for variable fonts, else the static uprights."""
    if "fvar" in tt:
        w = next((a for a in tt["fvar"].axes if a.axisTag == "wght"), None)
        if w:
            return [w.minValue, w.maxValue]
    ws = sorted({e["weight"] for e in entries if e["style"] == "normal" and e["weight"]})
    return [ws[0], ws[-1]] if ws else [tt["OS/2"].usWeightClass] * 2


def work(args):
    d, rel, commit = args
    d = Path(d)
    try:
        meta = (d / "METADATA.pb").read_text()
        subsets = pb(meta, "subsets")
        primary = pb1(meta, "primary_script")
        if "latin" not in subsets:
            return None
        entries = font_entries(meta)
        fname = choose_upright(d, entries)
        if not fname:
            return None
        lic_file = next((d / n for n in ("OFL.txt", "LICENSE.txt", "UFL.txt") if (d / n).exists()), None)
        lic_text = lic_file.read_text(errors="replace") if lic_file else ""
        lid = LIC.get(pb1(meta, "license") or "", None)
        if not lid or detect_id(lic_text) not in (lid, None):
            return None
        from fontTools.ttLib import TTFont
        data = (d / fname).read_bytes()
        tt = TTFont(d / fname, lazy=True)
        cmap = tt.getBestCmap()
        if not all(ord(c) in cmap for c in "aenoxHdp"):
            return None
        m = measure(tt)
        axes = [{"tag": a.axisTag, "min": a.minValue, "default": a.defaultValue, "max": a.maxValue,
                 "hidden": bool(a.flags & 1)} for a in tt["fvar"].axes] if "fvar" in tt else []
        feats = sorted({fr.FeatureTag for fr in tt["GSUB"].table.FeatureList.FeatureRecord}) if "GSUB" in tt and tt["GSUB"].table.FeatureList else []
        repo = (pb1(meta, "repository_url") or "")
        repo = re.sub(r"^https?://github\.com/|\.git$|/$", "", repo) if "github.com" in repo else None
        key = d.name
        return {
            "key": key, "family": pb1(meta, "name"), "role": "corpus", "category": pb(meta, "category"),
            "primary_script": primary or "Latn",
            "designer": pb1(meta, "designer"), "license_id": lid, "rfn": find_rfns(lic_text),
            "gf_license_path": f"{rel}/{lic_file.name}" if lic_file else None,
            "fonts": [{"path": f"{rel}/{fname}", "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "italic": False}],
            "upstream": {"repo": repo, "commit": pb1(meta, "commit"), "license_path": None},
            "tier1": False, "axes": axes, "stylistic": [f for f in feats if re.match(r"ss\d\d|cv\d\d|salt", f)],
            "glyphs": len(tt.getGlyphOrder()), "measure": {k: m.get(k) for k in FEATURES + ["slant"]},
            "weight_range": _weight_range(tt, entries),
        }
    except Exception as e:  # one broken family must not stop the factory
        return {"key": Path(d).name, "error": f"{type(e).__name__}: {e}"}


def main(checkout: str, commit: str):
    co = Path(checkout)
    jobs = [(str(p.parent), str(p.parent.relative_to(co)), commit) for p in sorted(co.glob("*/*/METADATA.pb"))
            if p.parent.parent.name in ("ofl", "apache", "ufl")]
    print(f"{len(jobs)} families", file=sys.stderr)
    rows, errors = [], []
    with ProcessPoolExecutor() as ex:
        for i, r in enumerate(ex.map(work, jobs, chunksize=8)):
            if r is None:
                continue
            (errors if "error" in r else rows).append(r)
            if i % 200 == 0:
                print(f"  {i}/{len(jobs)}", file=sys.stderr)
    rows = [r for r in rows if all(r["measure"].get(k) is not None for k in FEATURES)]
    # z-scores and distance from the pool
    X = np.array([[r["measure"][k] for k in FEATURES] for r in rows], dtype=float)
    # robust scaling: a few stencil/reverse-contrast/display faces have huge ratios; clip to the
    # 1st..99th percentile, then centre on the median and scale by MAD (x1.4826 ~ one std for normal data)
    lo, hi = np.percentile(X, 1, axis=0), np.percentile(X, 99, axis=0)
    Xc = np.clip(X, lo, hi)
    mu = np.median(Xc, axis=0)
    sd = 1.4826 * np.median(np.abs(Xc - mu), axis=0) + 1e-9
    Z = (Xc - mu) / sd
    pool = [l.strip().lower().replace(" ", "") for l in (ROOT / "src/comethoufont/data/pool.txt").read_text().splitlines()
            if l.strip() and not l.startswith("#")]
    keys = [r["key"] for r in rows]
    pidx = [keys.index(p) for p in pool if p in keys]
    missing = [p for p in pool if p not in keys]
    for i, r in enumerate(rows):
        d = np.sqrt(((Z[pidx] - Z[i]) ** 2).sum(1))
        r["in_pool"] = i in pidx
        r["pool_distance"] = round(float(d.min()), 4) if pidx else None
        r["nearest_pool"] = rows[pidx[int(d.argmin())]]["family"] if pidx else None
    out = ROOT / "src/comethoufont/data/corpus.jsonl"
    with out.open("w") as f:
        for r in sorted(rows, key=lambda r: r["key"]):
            f.write(json.dumps(r, separators=(",", ":")) + "\n")
    (ROOT / "src/comethoufont/data/corpus_meta.json").write_text(json.dumps(
        {"gf_repo": "google/fonts", "gf_commit": commit, "features": FEATURES, "mean": mu.round(5).tolist(),
         "std": sd.round(5).tolist(), "clip_lo": lo.round(5).tolist(), "clip_hi": hi.round(5).tolist(),
         "scaling": "median/MAD after clipping to the 1st..99th percentile", "families": len(rows), "pool_missing": missing,
         "errors": errors[:50], "error_count": len(errors)}, indent=1) + "\n")
    print(f"wrote {len(rows)} rows; {len(errors)} errors; pool missing: {missing}", file=sys.stderr)


if __name__ == "__main__":
    main(*sys.argv[1:3])
