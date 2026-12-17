"""Parse the 'Copy settings' block a person pastes back from a specimen, and fold it into a recipe.

Block format (written by specimen/template.html):
    cmtf/1 grid pick=B page=1a2b3c4d
    A Marigold: wght=520 SOFT=80 track=+8 ss01=1
    B Loosewire: (defaults)
    note: B but warmer
"""
from __future__ import annotations

import copy, re

from fontTools.ttLib import TTFont

from . import fetch, recipe as rcp

HEAD = re.compile(r"^cmtf/1\s+(?P<mode>grid|single)(?:\s+pick=(?P<pick>[A-Z]))?(?:\s+page=(?P<page>\w+))?", re.M)
LINE = re.compile(r"^(?P<id>[A-Z])\s+(?P<label>[^:]+):\s*(?P<rest>.*)$")


class SettingsError(ValueError):
    pass


def parse(text: str) -> dict:
    m = HEAD.search(text)
    if not m:
        raise SettingsError("no 'cmtf/1' settings block found; copy it with the specimen's Copy settings button")
    out = {"mode": m["mode"], "pick": m["pick"], "page": m["page"], "fonts": {}, "note": ""}
    for ln in text[m.end():].splitlines():
        ln = ln.strip()
        if not ln:
            continue
        if ln.lower().startswith("note:"):
            out["note"] = ln[5:].strip()
            continue
        lm = LINE.match(ln)
        if not lm:
            continue
        f = {"label": lm["label"].strip(), "axes": {}, "track": 0, "features": []}
        for tok in lm["rest"].split():
            if "=" not in tok:
                continue
            k, v = tok.split("=", 1)
            if k == "track":
                f["track"] = int(v)
            elif re.fullmatch(r"(ss\d\d|cv\d\d|salt|onum|lnum|tnum|pnum|zero|case|smcp|c2sc|dlig|frac)", k):
                if v == "1":
                    f["features"].append(k)
            elif re.fullmatch(r"[A-Za-z]{4}", k):
                f["axes"][k] = float(v)
        out["fonts"][lm["id"]] = f
    return out


def _base_axes(r: dict) -> dict:
    src = r["base"]["source"]
    tt = TTFont(fetch.get_file(src["repo"], src["commit"], src["path"], src.get("sha256"), git_blob=src.get("git_blob")), lazy=True)
    return {a.axisTag: a for a in tt["fvar"].axes} if "fvar" in tt else {}


def apply(r: dict, fs: dict, pin: list[str] | bool = False, note: str = "") -> dict:
    """Fold one font's settings into its recipe. Axis values become the new defaults (ranges kept),
    or pinned values for axes in `pin` (True pins every axis except wght)."""
    r = copy.deepcopy(r)
    if fs["axes"]:
        base = _base_axes(r)
        limits = next((o["args"]["limits"] for o in r["ops"] if o["op"] == "axes.limit"), {})
        new = {}
        for tag, v in fs["axes"].items():
            pin_it = (pin is True and tag != "wght") or (isinstance(pin, list) and tag in pin)
            cur = limits.get(tag)
            if pin_it:
                new[tag] = v
            elif isinstance(cur, list) and len(cur) in (2, 3):
                lo, hi = cur[0], cur[-1]
                new[tag] = [lo, min(max(v, lo), hi), hi]
            elif tag in base:
                a = base[tag]
                new[tag] = [a.minValue, v, a.maxValue]
            else:
                raise rcp.RecipeError(f"axis {tag} is not in {r['base']['family']}")
        r = rcp.with_op(r, "axes.limit", {"limits": new})
    if pin is True:
        limits = next((o["args"]["limits"] for o in r["ops"] if o["op"] == "axes.limit"), {})
        for tag, v in list(limits.items()):
            if tag != "wght" and isinstance(v, list):
                limits[tag] = v[1] if len(v) == 3 else v[0]
    if fs["track"]:
        cur = next((o["args"]["units_per_1000"] for o in r["ops"] if o["op"] == "spacing.track"), 0)
        r = rcp.with_op(r, "spacing.track", {"units_per_1000": cur + fs["track"]})
    if fs["features"]:
        cur = next((o["args"]["features"] for o in r["ops"] if o["op"] == "features.default"), [])
        r = rcp.with_op(r, "features.default", {"features": sorted(set(cur) | set(fs["features"]))})
    r.setdefault("history", []).append({"applied": {k: v for k, v in fs.items() if k != "label"}, "note": note})
    r["result"] = None
    return r
