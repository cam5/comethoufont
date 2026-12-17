"""Offline factory step: resolve hand-picked bases into src/comethoufont/data/bases.json.

Run where the GitHub API is available (not in the claude.ai sandbox):
    python factory/resolve_bases.py

For each family it pins the google/fonts commit, the exact font file paths with sha256, the
GF licence file, and the upstream repo/commit/licence file named in METADATA.pb, so that a
session needs only raw.githubusercontent.com.
"""
import hashlib, json, re, subprocess, sys, urllib.parse, urllib.request
from pathlib import Path

import certifi, ssl

CTX = ssl.create_default_context(cafile=certifi.where())
OUT = Path(__file__).resolve().parents[1] / "src/comethoufont/data/bases.json"

# key -> (gf dir, role, notes for the agent)
BASES = {
    "fraunces": ("ofl/fraunces", "candidate", "Soft 'Old Style' display serif. Levers: SOFT (0-100) rounds terminals, WONK swaps in leaning n/m/h, opsz 9-144 shifts contrast and spacing."),
    "recursive": ("ofl/recursive", "candidate", "Linear-to-casual sans/mono. Levers: CASL (casual brush), MONO (monospace), CRSV (cursive forms), slnt."),
    "robotoflex": ("ofl/robotoflex", "candidate", "Parametric grotesque. Hidden axes XOPQ/YOPQ (stem thickness), XTRA (counter width), YTLC (x-height), YTUC/YTAS/YTDE/YTFI. Default is near the common pool; moves far when parametric axes are pushed."),
    "bricolagegrotesque": ("ofl/bricolagegrotesque", "candidate", "Quirky grotesque with ink-trap-ish details at small opsz. Levers: opsz 12-96, wdth 75-100."),
    "commissioner": ("ofl/commissioner", "candidate", "Sans with flared terminals. Levers: FLAR (flare, 0-100), VOLM (volume, adds serif-like swelling), slnt."),
    "inter": ("ofl/inter", "reference", "Common-pool reference shown unmodified in grids."),
}


# Upstream sources for Tier 1 (checked by hand: the file GF's config builds from, at the pinned commit).
SOURCES = {"fraunces": {"format": "designspace", "path": "sources/Roman/Fraunces.designspace"},
           "bricolagegrotesque": {"format": "glyphs", "path": "sources/BricolageGrotesque.glyphs"},
           "commissioner": {"format": "glyphs", "path": "sources/Commissioner.glyphs"}}


def gh(*args):
    return subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout


def raw(repo, commit, path):
    url = f"https://raw.githubusercontent.com/{repo}/{commit}/{urllib.parse.quote(path)}"
    with urllib.request.urlopen(url, context=CTX, timeout=60) as r:
        return r.read()


def try_raw(repo, commit, path):
    try:
        return raw(repo, commit, path)
    except Exception:
        return None


def pb_field(text, name):
    m = re.search(rf'^\s*{name}:\s*"([^"]*)"', text, re.M)
    return m.group(1) if m else None


def main():
    gf_commit = gh("repos/google/fonts/commits/main", "--jq", ".sha").strip()
    out = {"gf_repo": "google/fonts", "gf_commit": gf_commit, "bases": {}}
    for key, (d, role, notes) in BASES.items():
        listing = json.loads(gh(f"repos/google/fonts/contents/{d}?ref={gf_commit}"))
        names = [e["name"] for e in listing]
        meta = raw("google/fonts", gf_commit, f"{d}/METADATA.pb").decode()
        lic_name = next(n for n in ("OFL.txt", "LICENSE.txt", "UFL.txt") if n in names)
        fonts = []
        for n in sorted(names):
            if n.endswith(".ttf"):
                b = raw("google/fonts", gf_commit, f"{d}/{n}")
                fonts.append({"path": f"{d}/{n}", "sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b),
                              "italic": "Italic" in n})
        repo_url = pb_field(meta, "repository_url") or ""
        up_repo = re.sub(r"^https://github.com/|\.git$|/$", "", repo_url) or None
        up_commit = pb_field(meta, "commit")
        up_lic = None
        if up_repo and up_commit:
            for cand in ("OFL.txt", "LICENSE.txt", "LICENSE.md", "LICENSE", "OFL.md", "LICENSE.OFL"):
                if try_raw(up_repo, up_commit, cand):
                    up_lic = cand
                    break
        out["bases"][key] = {
            "family": pb_field(meta, "name"), "role": role, "notes": notes,
            "license_id": {"OFL": "OFL-1.1", "APACHE2": "Apache-2.0", "UFL": "UFL-1.0"}.get(pb_field(meta, "license"), pb_field(meta, "license")),
            "gf_license_path": f"{d}/{lic_name}",
            "fonts": fonts,
            "upstream": {"repo": up_repo, "commit": up_commit, "license_path": up_lic,
                         **({"source": SOURCES[key]} if key in SOURCES else {})},
            "tier1": key in SOURCES,
        }
        print(key, out["bases"][key]["family"], len(fonts), "fonts; upstream licence:", up_lic, file=sys.stderr)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=2) + "\n")
    print("wrote", OUT, file=sys.stderr)


if __name__ == "__main__":
    main()
