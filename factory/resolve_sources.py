"""Offline factory: find upstream sources for corpus families so they can take outline edits (Tier 1/2).

For each family with an upstream repo + commit, read its gftools build config at that commit
(sources/config.yaml and friends), take the upright and italic sources it builds from, check they
exist, and write src/comethoufont/data/sources.json:

    {key: {"format": "glyphs"|"glyphspackage"|"designspace", "path": ..., "italic": {...} | null,
           "config": "sources/config.yaml", "verified": null}}

Then optionally test-build a random sample unmodified (python factory/resolve_sources.py --verify 20)
and record "verified": true/false for those.
Only raw.githubusercontent.com is used, as at session time.
"""
from __future__ import annotations

import json, random, ssl, sys, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

import certifi, yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src/comethoufont/data/sources.json"
CTX = ssl.create_default_context(cafile=certifi.where())
CONFIGS = ["sources/config.yaml", "sources/config.yml", "sources/builder.yaml", "config.yaml", "config.yml",
           "sources/config-roman.yaml", "source/config.yaml"]
FORMATS = {".glyphs": "glyphs", ".glyphspackage": "glyphspackage", ".designspace": "designspace"}


def raw(repo, commit, path):
    url = f"https://raw.githubusercontent.com/{repo}/{commit}/{urllib.parse.quote(path)}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "comethoufont-factory"}),
                                    context=CTX, timeout=60) as r:
            return r.read()
    except Exception:
        return None


def exists(repo, commit, path, fmt):
    probe = path + "/fontinfo.plist" if fmt == "glyphspackage" else path
    return raw(repo, commit, probe) is not None


WEIGHT_WORDS = ("thin", "hairline", "extralight", "ultralight", "light", "medium", "semibold", "demibold",
                "bold", "extrabold", "ultrabold", "black", "heavy")


def _primary(cands):
    """The Regular-ish source among several (per-weight files), else the first."""
    if not cands:
        return None
    def is_regular(f):
        stem = PurePosixPath(f["path"]).stem.lower()
        return "regular" in stem or not any(w in stem for w in WEIGHT_WORDS)
    return next((f for f in cands if is_regular(f)), cands[0])


def resolve(row):
    up = row.get("upstream") or {}
    repo, commit = up.get("repo"), up.get("commit")
    if not repo or not commit:
        return row["key"], None
    for cfg in CONFIGS:
        data = raw(repo, commit, cfg)
        if not data:
            continue
        try:
            conf = yaml.safe_load(data)
        except Exception:
            continue
        srcs = (conf or {}).get("sources") if isinstance(conf, dict) else None
        if not srcs:
            continue
        base = PurePosixPath(cfg).parent
        found = []
        for s in srcs:
            p = str(base / s)
            fmt = FORMATS.get(PurePosixPath(p).suffix.lower())
            if fmt:
                found.append({"format": fmt, "path": p.replace("\\", "/")})
        if not found:
            return row["key"], {"unsupported": [str(s) for s in srcs][:4], "config": cfg}
        uprights = [f for f in found if "italic" not in f["path"].lower()]
        italics = [f for f in found if "italic" in f["path"].lower()]
        up_src = _primary(uprights)
        it_src = _primary(italics)
        if not up_src or not exists(repo, commit, up_src["path"], up_src["format"]):
            return row["key"], {"missing": up_src and up_src["path"], "config": cfg}
        if it_src and not exists(repo, commit, it_src["path"], it_src["format"]):
            it_src = None
        out = {**up_src, "italic": it_src, "config": cfg, "verified": None}
        if len(uprights) > 1 and len({f["format"] for f in uprights}) == 1:
            out["weights"] = [f["path"] for f in uprights]  # one file per weight; combined if compatible
        return row["key"], out
    return row["key"], None


def check_weights():
    """For families shipping one source file per weight: combine and test interpolation compatibility.
    Compatible -> keep "weights" (drawn weights become a wght axis); otherwise drop it (synthesis later)."""
    sys.path.insert(0, str(ROOT / "src"))
    from comethoufont import corpus, sources
    data = json.loads(OUT.read_text())
    rows = corpus.by_key()
    for key, v in sorted(data.items()):
        if not v.get("weights") or "weights_compatible" in v:
            continue
        up = rows[key]["upstream"]
        src = {"repo": up["repo"], "commit": up["commit"], "format": v["format"], "path": v["path"], "weights": v["weights"]}
        try:
            sources.prepare(src)
            v["weights_compatible"] = True
            print(f"  ok    {key} ({len(v['weights'])} weights)", file=sys.stderr)
        except Exception as e:
            v["weights_compatible"] = False
            v["weights_error"] = str(e)[-200:]
            print(f"  no    {key}: {str(e).splitlines()[-1][:120] if str(e) else type(e).__name__}", file=sys.stderr)
        OUT.write_text(json.dumps(data, indent=1) + "\n")


def main(argv):
    if "--check-weights" in argv:
        return check_weights()
    rows = [json.loads(l) for l in (ROOT / "src/comethoufont/data/corpus.jsonl").read_text().splitlines()]
    rows = [r for r in rows if r.get("primary_script", "Latn") == "Latn"]
    if "--verify" not in argv:
        with ThreadPoolExecutor(24) as ex:
            res = dict(ex.map(resolve, rows))
        ok = {k: v for k, v in res.items() if v and "format" in v}
        if OUT.exists():  # keep earlier verification results for unchanged sources
            prev = json.loads(OUT.read_text())
            for k, v in ok.items():
                p = prev.get(k)
                if p and p.get("path") == v["path"] and p.get("weights") == v.get("weights"):
                    for f in ("verified", "error", "weights_compatible", "weights_error"):
                        if f in p:
                            v[f] = p[f]
        other = {k: v for k, v in res.items() if v and "format" not in v}
        OUT.write_text(json.dumps(dict(sorted(ok.items())), indent=1) + "\n")
        print(f"{len(rows)} families: {len(ok)} with usable sources "
              f"({sum(1 for v in ok.values() if v['italic'])} with italic sources); "
              f"{len(other)} with unsupported or missing sources; {len(rows) - len(ok) - len(other)} without a config",
              file=sys.stderr)
        return
    n = int(argv[argv.index("--verify") + 1])
    sys.path.insert(0, str(ROOT / "src"))
    from comethoufont import build, checks, recipe as rcp
    data = json.loads(OUT.read_text())
    random.seed(7)
    sample = random.sample(sorted(k for k, v in data.items() if v.get("verified") is None), min(n, len(data)))
    for key in sample:
        try:
            r = rcp.new(key, "Probe Build")
            r["base"]["build_from"] = "upstream"
            build.build(checks.ref_recipe(r))
            data[key]["verified"] = True
            print(f"  ok    {key}", file=sys.stderr)
        except Exception as e:
            data[key]["verified"] = False
            data[key]["error"] = f"{type(e).__name__}: {str(e)[-300:]}"
            print(f"  FAIL  {key}: {str(e).splitlines()[-1][:150] if str(e) else type(e).__name__}", file=sys.stderr)
        OUT.write_text(json.dumps(data, indent=1) + "\n")
    v = [d["verified"] for d in data.values() if d.get("verified") is not None]
    print(f"verified {sum(v)}/{len(v)}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1:])
