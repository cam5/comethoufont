"""Offline factory: italic font files for corpus families, pinned by git blob id (from the tree of a
partial clone of google/fonts at the corpus commit), written to src/comethoufont/data/italics.json.

    git ls-tree -r <commit> | grep -i italic  ->  blob<TAB>path lines
    python factory/resolve_italics.py italics.tsv
"""
import collections, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(tsv):
    fam = collections.defaultdict(list)
    for line in Path(tsv).read_text().splitlines():
        blob, path = line.split("\t")
        fam[path.split("/")[1]].append((path, blob))
    out = {}
    for key, files in fam.items():
        var = [f for f in files if "[" in f[0]]
        reg = [f for f in files if f[0].endswith("-Italic.ttf")]
        pick = (var or reg or [])[:1]
        if pick:
            out[key] = {"path": pick[0][0], "git_blob": pick[0][1]}
    (ROOT / "src/comethoufont/data/italics.json").write_text(json.dumps(dict(sorted(out.items())), indent=1) + "\n")
    print(f"{len(out)} families with an italic", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1])
