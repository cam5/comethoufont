"""The corpus at runtime: rows from data/corpus.jsonl, z-scores, distance from the common pool, and the
direction ranker that turns brief targets into bases.

Targets are z-scores per feature (see measure/metrics.py): +1 means "one standard deviation above the
corpus", so {"xh_cap": 1.5, "contrast": 0.5} asks for a clearly tall x-height and slightly lower
contrast than typical. The vocabulary (data/vocabulary.json) gives starting targets for common words;
the agent adjusts them and explains its choices in typographic terms.
"""
from __future__ import annotations

import json, math
from functools import lru_cache
from importlib import resources

from .measure.metrics import FEATURES

LABELS = {"xh_cap": "x-height", "stem": "weight", "contrast": "monoline-ness (inverse of contrast)", "width": "width",
          "aperture": "aperture", "asc": "ascenders", "desc": "descenders", "spacing": "spacing", "corners": "sharp corners per letter"}


def _data(name):
    return resources.files("comethoufont.data").joinpath(name)


@lru_cache(maxsize=1)
def rows() -> list[dict]:
    p = _data("corpus.jsonl")
    if not p.is_file():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


@lru_cache(maxsize=1)
def meta() -> dict:
    p = _data("corpus_meta.json")
    return json.loads(p.read_text()) if p.is_file() else {}


@lru_cache(maxsize=1)
def vocabulary() -> dict:
    return json.loads(_data("vocabulary.json").read_text())


def by_key() -> dict:
    return {r["key"]: r for r in rows()}


def z(measure: dict) -> list[float]:
    """Robust z-scores (median/MAD), with values clipped to the corpus' 1st..99th percentile first."""
    m = meta()
    lo, hi = m.get("clip_lo", [-1e9] * len(FEATURES)), m.get("clip_hi", [1e9] * len(FEATURES))
    return [(min(max(measure[k], a), b) - mu) / sd for k, mu, sd, a, b in zip(FEATURES, m["mean"], m["std"], lo, hi)]


@lru_cache(maxsize=1)
def _pool_z():
    return [(r["family"], z(r["measure"])) for r in rows() if r.get("in_pool")]


def pool_distance(measure: dict) -> tuple[float, str]:
    """Distance (z-space) from the nearest common-pool family, and which one."""
    zz = z(measure)
    best = min(((math.dist(zz, pz), fam) for fam, pz in _pool_z()), default=(float("nan"), None))
    return round(best[0], 3), best[1]


def percentile(feature: str, value: float) -> int:
    vals = sorted(r["measure"][feature] for r in rows())
    lo = sum(v < value for v in vals)
    return round(100 * lo / max(len(vals), 1))


def describe(measure: dict) -> str:
    """'x-height 0.76 (taller than 88%)'-style summary of what is unusual about a font."""
    zz = z(measure)
    parts = []
    for k, v in sorted(zip(FEATURES, zz), key=lambda kv: -abs(kv[1]))[:4]:
        if abs(v) < 0.6:
            continue
        p = percentile(k, measure[k])
        word = {"xh_cap": ("taller", "shorter"), "stem": ("heavier", "lighter"), "contrast": ("more monoline", "higher-contrast"),
                "width": ("wider", "narrower"), "aperture": ("more open", "more closed"), "asc": ("taller", "shorter"),
                "desc": ("deeper", "shallower"), "spacing": ("looser", "tighter"),
                "corners": ("more angular", "softer")}[k]
        parts.append(f"{LABELS[k]} {measure[k]:.2f} ({word[0]} than {p}%)" if v > 0 else f"{LABELS[k]} {measure[k]:.2f} ({word[1]} than {100 - p}%)")
    return "; ".join(parts) or "close to the corpus average on every measure"


def targets_from_words(words: list[str]) -> tuple[dict, dict]:
    """Sum vocabulary entries. Returns (targets, provenance) with targets clipped to +-2."""
    v = vocabulary()["words"]
    tot, prov = {}, {}
    for w in words:
        e = v.get(w.lower().strip())
        if e and "same_as" in e:
            e = v.get(e["same_as"])
        if not e:
            continue
        for k, val in e.get("targets", {}).items():
            tot[k] = tot.get(k, 0) + val
            prov.setdefault(k, []).append(f"{w}:{val:+g}")
    return {k: max(-2, min(2, val)) for k, val in tot.items()}, prov


def rank(targets: dict, categories: list[str] | None = None, n: int = 5, exclude: list[str] | None = None,
         pool_weight: float = 0.6, diversity: float = 0.5, need_axes: bool = False) -> list[dict]:
    """Bases that fit the targets, far from the pool, and different from each other (greedy MMR)."""
    unknown = [k for k in targets if k not in FEATURES]
    if unknown:
        raise ValueError(f"unknown target features {unknown}; use {FEATURES}")
    cats = {c.upper() for c in categories or []}
    ex = {e.lower() for e in exclude or []}
    scored = []
    for r in rows():
        if r.get("in_pool") or r["key"] in ex:
            continue
        if not (r.get("upstream") or {}).get("repo"):
            continue  # licence must be confirmable upstream
        if r.get("primary_script", "Latn") != "Latn":
            continue  # designed first for another script; its Latin is usually secondary
        if cats and not cats & set(r.get("category") or []):
            continue
        if need_axes and not r.get("axes"):
            continue
        zz = dict(zip(FEATURES, z(r["measure"])))
        fit = -sum((zz[k] - t) ** 2 for k, t in targets.items()) / max(len(targets), 1)
        levers = min(len([a for a in r.get("axes", []) if a["tag"] != "ital"]), 4) * 0.06 + (0.15 if r.get("tier1") else 0)
        score = fit + pool_weight * min(r.get("pool_distance") or 0, 4) / 4 + levers
        scored.append((score, r, zz))
    scored.sort(key=lambda x: -x[0])
    pool = [(score, r, [zz[k] for k in FEATURES]) for score, r, zz in scored[: max(200, n * 20)]]
    chosen = []
    while pool and len(chosen) < n:  # greedy max-marginal-relevance: good fit, unlike what's chosen
        def adjusted(item):
            score, r, vec = item
            sim = max((math.exp(-math.dist(vec, c[2])) for c in chosen), default=0.0)
            same_designer = any(r.get("designer") and r.get("designer") == c[1].get("designer") for c in chosen)
            return score - diversity * sim - (0.5 if same_designer else 0.0)
        best = max(pool, key=adjusted)
        chosen.append((adjusted(best), best[1], best[2]))
        pool.remove(best)
    out = []
    for adj, r, vec in chosen:
        zz = dict(zip(FEATURES, vec))
        out.append({
            "key": r["key"], "family": r["family"], "category": r.get("category"), "designer": r.get("designer"),
            "score": round(adj, 3), "pool_distance": r.get("pool_distance"), "nearest_pool": r.get("nearest_pool"),
            "fit": {k: {"value": r["measure"][k], "z": round(zz[k], 2), "target": t} for k, t in targets.items()},
            "about": describe(r["measure"]),
            "axes": [a["tag"] for a in r.get("axes", [])], "stylistic": r.get("stylistic", []), "tier1": r.get("tier1", False),
            "license": r["license_id"], "rfn": r.get("rfn", []),
        })
    return out
