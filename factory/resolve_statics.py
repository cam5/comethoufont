"""Offline factory: the drawn static weights of every static family, pinned by git blob id, with the
weight and style from METADATA.pb. Written to src/comethoufont/data/statics.json:

    {key: [{"path": ..., "git_blob": ..., "weight": 300, "italic": false}, ...]}

Only families without a wght axis that ship two or more upright weights are listed.
    python factory/resolve_statics.py all_ttf.tsv /path/to/gf-downloads
"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(tsv, gfdl):
    blobs = {}
    for line in Path(tsv).read_text().splitlines():
        b, p = line.split("\t")
        blobs[p] = b
    out = {}
    for meta in sorted(Path(gfdl).glob("*/*/METADATA.pb")):
        text = meta.read_text()
        rel = str(meta.parent.relative_to(gfdl))
        fonts = []
        for m in re.finditer(r"fonts \{(.*?)\n\}", text, re.S):
            blk = m.group(1)
            fn = re.search(r'filename:\s*"([^"]+)"', blk)
            st = re.search(r'style:\s*"([^"]+)"', blk)
            wt = re.search(r"weight:\s*(\d+)", blk)
            if not (fn and st and wt) or "[" in fn.group(1):
                continue
            path = f"{rel}/{fn.group(1)}"
            if path in blobs:
                fonts.append({"path": path, "git_blob": blobs[path], "weight": int(wt.group(1)), "italic": st.group(1) == "italic"})
        uprights = {f["weight"] for f in fonts if not f["italic"]}
        if len(uprights) >= 2:
            out[meta.parent.name] = sorted(fonts, key=lambda f: (f["italic"], f["weight"]))
    (ROOT / "src/comethoufont/data/statics.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"{len(out)} static families with 2+ drawn weights", file=sys.stderr)


if __name__ == "__main__":
    main(*sys.argv[1:3])
