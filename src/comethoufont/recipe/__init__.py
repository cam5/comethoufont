"""Recipes: the unit of truth. upstream reference + pinned commit + ordered, versioned ops.
Schema documented in PLAN.md §4 and recipe/schema.json."""
from __future__ import annotations

import copy, hashlib, json, re, secrets, time
from pathlib import Path

from .. import __version__
from .. import fetch

SCHEMA = "comethoufont.recipe/1"


class RecipeError(ValueError):
    pass


def weight_plan(info: dict) -> str:
    """How a base becomes a weight family: "axis" (it has a wght axis), "sources" (static weights,
    built from sources), "synthesize" (one weight, sources available), or "none"."""
    from ..corpus import by_key
    row = by_key().get(info["key"]) or {}
    axes = row.get("axes") or info.get("axes") or []
    w = next((a for a in axes if a["tag"] == "wght"), None)
    if w and w["max"] - w["min"] >= 300:
        return "axis"
    from ..corpus import _weight_plan_row
    if row:
        return _weight_plan_row({**row, "upstream": info.get("upstream") or row.get("upstream")})
    has_src = bool((info.get("upstream") or {}).get("source"))
    if w and not has_src:
        return "none"
    return "synthesize" if has_src else "none"


def new(base: str, family: str, ops: list[dict] | None = None, italic: bool = False, why: str = "",
        single_weight: bool = False) -> dict:
    """Scaffold a recipe for a base. names.rename is appended automatically if missing.
    Fonts are weight families by default: a static multi-weight base is built from its sources, and a
    single-weight base with sources gets axes.synthesize_weight. single_weight=True opts out."""
    info = fetch.base_info(base)
    f = next(x for x in info["fonts"] if x["italic"] == italic)
    f_path = f["path"]
    ops = list(ops or [])
    plan = "single" if single_weight else weight_plan(info)
    from ..ops import get as _get
    outline = any(_get(o["op"], o.get("v", 1)).tier >= 1 for o in ops)
    if plan == "statics" and outline:  # outline edits need sources; drawn statics can't take them
        plan = "synthesize" if (info.get("upstream") or {}).get("source") else "none"
    if plan == "synthesize" and not any(o["op"] == "axes.synthesize_weight" for o in ops):
        ops.insert(0, {"op": "axes.synthesize_weight", "v": 1, "args": {"min": 300, "max": 800}})
    if not any(o["op"] == "names.rename" for o in ops):
        ops.append({"op": "names.rename", "v": 1, "args": {"family": family}})
    rid = f"{re.sub(r'[^a-z0-9]+', '-', family.lower()).strip('-')}-{time.strftime('%Y%m%d')}-{secrets.token_hex(2)}"
    weights_note = {"axis": "the base's weight axis", "statics": "the base's drawn static weights, each with this recipe",
                    "sources": "the base's drawn weights, built from sources",
                    "synthesize": "a weight axis synthesized from the base's one weight", "single": "one weight (opted out)",
                    "none": "NONE: this base ships one weight and has no sources; the build will refuse unless single_weight"}[plan]
    return {
        "schema": SCHEMA,
        "id": rid,
        "name": {"family": family},
        "why": why,
        "weights": weights_note,
        "base": {
            "key": info["key"],
            "family": info["family"],
            "license": {"id": info["license_id"], "rfn": None, "copyright": None},
            "source": {"kind": "gf-binary", "repo": info["gf_repo"], "commit": info["gf_commit"],
                       "path": f["path"],
                       **({"sha256": f["sha256"]} if f.get("sha256") else {"git_blob": f["git_blob"]})},
            "upstream": {k: v for k, v in (info.get("upstream") or {}).items() if k != "source"},
            **({"upstream_source": {"repo": info["upstream"]["repo"], "commit": info["upstream"]["commit"],
                                    **info["upstream"]["source"]}} if (info.get("upstream") or {}).get("source") else {}),
            **({"build_from": "upstream"} if plan == "sources" else {}),
            **({"statics": [{k: f[k] for k in ("path", "git_blob", "weight")} for f in info.get("statics", [])
                            if not f["italic"] and f["path"] != f_path]} if plan == "statics" else {}),
        },
        "ops": [{"v": 1, **o} if "v" not in o else o for o in ops],
        "outputs": {"subset": "latin", "formats": ["ttf", "woff2"], "weights": "single" if single_weight else "family"},
        "tool": {"comethoufont": __version__},
        "result": None,
        "history": [],
    }


def validate(r: dict) -> None:
    """Structural checks. Op arguments are checked against the font at build time."""
    from ..ops import get
    if r.get("schema") != SCHEMA:
        raise RecipeError(f"not a {SCHEMA} recipe (schema={r.get('schema')!r})")
    for k in ("id", "name", "base", "ops", "outputs"):
        if k not in r:
            raise RecipeError(f"recipe missing {k!r}")
    src = r["base"].get("source", {})
    if src.get("kind") != "gf-binary":
        raise RecipeError(f"source kind {src.get('kind')!r} is not supported yet")
    for k in ("repo", "commit", "path"):
        if not src.get(k):
            raise RecipeError(f"base.source.{k} is required")
    if r["base"].get("statics"):
        from ..ops import get as _g
        if any(_g(o["op"], o.get("v", 1)).tier >= 1 for o in r["ops"]):
            raise RecipeError("a recipe over drawn static weights can't edit outlines; use axes.synthesize_weight on the sources instead")
    if not (src.get("sha256") or src.get("git_blob")):
        raise RecipeError("base.source needs sha256 (or git_blob) to pin the exact file")
    if r["outputs"].get("weights", "family") not in ("family", "single"):
        raise RecipeError("outputs.weights must be family or single")
    if r["outputs"].get("italic", "none") not in ("none", "auto", "oblique"):
        raise RecipeError("outputs.italic must be none, auto or oblique")
    if not re.fullmatch(r"[0-9a-f]{40}", src["commit"]):
        raise RecipeError("base.source.commit must be a full 40-char commit sha")
    ops = r["ops"]
    if not ops or ops[-1]["op"] != "names.rename":
        raise RecipeError("the last op must be names.rename (every output is renamed)")
    if sum(o["op"] == "names.rename" for o in ops) != 1:
        raise RecipeError("names.rename must appear exactly once")
    if ops[-1]["args"].get("family") != r["name"]["family"]:
        raise RecipeError("names.rename family must equal name.family")
    seen_tier0 = False
    for i, o in enumerate(ops):
        if not isinstance(o.get("args", {}), dict):
            raise RecipeError(f"op {i} args must be an object")
        op = get(o["op"], o.get("v", 1))
        if op.tier >= 1:
            if seen_tier0:
                raise RecipeError(f"op {i} ({o['op']}) is an outline op; outline ops must come before Tier 0 ops")
            us = r["base"].get("upstream_source") or {}
            if not all(us.get(k) for k in ("repo", "commit", "path", "format")):
                raise RecipeError(f"op {o['op']} edits outlines and needs base.upstream_source; "
                                  f"{r['base']['family']} has no supported upstream sources yet")
        else:
            seen_tier0 = True
    tiers = [get(o["op"], o.get("v", 1)).tier for o in ops
             if get(o["op"], o.get("v", 1)).tier >= 1 and o["op"] != "axes.synthesize_weight"]
    if tiers != sorted(tiers, reverse=True):
        raise RecipeError("Tier 2 ops (glyph.swap, glyph.transplant) must come before Tier 1 outline ops, so later "
                          "outline edits treat the new letters like the rest")
    outline = [o["op"] for o in ops if get(o["op"], o.get("v", 1)).tier >= 1]
    if "axes.synthesize_weight" in outline and outline[0] != "axes.synthesize_weight":
        raise RecipeError("axes.synthesize_weight must be the first outline op: it creates the masters the others edit")
    if "outline.round_corners" in outline and outline[-1] != "outline.round_corners":
        raise RecipeError("outline.round_corners must be the last outline op: it splits curves at their "
                          "extremes, and later ops would move those points off the extremes")
    if r["outputs"].get("subset", "latin") not in ("none", "latin", "latin-core", "ascii"):
        raise RecipeError("outputs.subset must be none, latin, latin-core or ascii")


def load(path_or_text) -> dict:
    """Load a recipe from a .json file, an HTML specimen (first embedded recipe), or text of either."""
    text = path_or_text
    if isinstance(path_or_text, Path) or (isinstance(path_or_text, str) and len(path_or_text) < 4096 and Path(path_or_text).exists()):
        text = Path(path_or_text).read_text()
    text = text.strip()
    if text.startswith("{"):
        r = json.loads(text)
    else:
        rs = extract_all(text)
        if not rs:
            raise RecipeError("no embedded recipe found")
        r = rs[0]
    validate(r)
    return r


def dumps(r: dict) -> str:
    return json.dumps(r, indent=2, ensure_ascii=False) + "\n"


def embed_json(obj) -> str:
    """JSON safe to place inside <script type=application/json>."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


_SCRIPT = re.compile(r'<script type="application/json" data-cmtf="recipe"[^>]*>(.*?)</script>', re.S)


def extract_all(html_text: str) -> list[dict]:
    """All recipes embedded in a specimen, in page order."""
    out = []
    for m in _SCRIPT.finditer(html_text):
        out.append(json.loads(m.group(1)))
    return out


def fingerprint(r: dict) -> str:
    """Hash of the parts that determine the output (base + ops + outputs)."""
    core = {"base": r["base"]["source"], "ops": r["ops"], "outputs": r["outputs"]}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()[:16]


def with_op(r: dict, op: str, args: dict, v: int = 1, merge: bool = True) -> dict:
    """Return a copy with an op set: merged into an existing op of the same name (dict args update),
    or inserted before names.rename."""
    r = copy.deepcopy(r)
    for o in r["ops"]:
        if o["op"] == op:
            if merge and isinstance(o.get("args"), dict):
                for k, val in args.items():
                    if isinstance(val, dict) and isinstance(o["args"].get(k), dict):
                        o["args"][k].update(val)
                    else:
                        o["args"][k] = val
            else:
                o["args"] = args
            return r
    r["ops"].insert(len(r["ops"]) - 1, {"op": op, "v": v, "args": args})
    return r
