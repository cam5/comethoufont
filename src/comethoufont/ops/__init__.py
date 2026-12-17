"""Operation registry. An op is a pure function (font, ctx, **args) -> font, versioned, with an
argument check that runs before any work. Recipes name ops as "<name>" plus "v"."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from fontTools.ttLib import TTFont


class OpError(ValueError):
    pass


@dataclass
class Ctx:
    """What an op may know besides the font: the base, licence facts, the recipe id, and a log."""
    base_family: str
    rfn: list[str]
    recipe_id: str
    log: list[str] = field(default_factory=list)
    default_master: int = 0
    license_id: str | None = None
    donors: list = field(default_factory=list)  # Tier 2 transplants: credited in the copyright entry
    lenient: bool = False  # italic companions: drop axis limits / features the italic doesn't have (logged)
    synthetic_weight: bool = False  # set when axes.synthesize_weight made the weight axis
    static_weight: int | None = None  # drawn static weight from METADATA (names by it; class kept)


@dataclass
class Op:
    name: str
    version: int
    tier: int
    fn: Callable[..., TTFont]
    check: Callable[[TTFont, dict], None]
    doc: str


REGISTRY: dict[str, Op] = {}


def register(name: str, version: int = 1, tier: int = 0, check: Callable | None = None):
    def deco(fn):
        REGISTRY[name] = Op(name, version, tier, fn, check or (lambda font, args: None), (fn.__doc__ or "").strip())
        return fn
    return deco


def get(name: str, version: int) -> Op:
    op = REGISTRY.get(name)
    if op is None:
        raise OpError(f"unknown op {name!r}; known: {', '.join(sorted(REGISTRY))}")
    if op.version != version:
        raise OpError(f"op {name} v{version} not supported (this tool has v{op.version})")
    return op


def describe() -> list[dict]:
    return [{"op": o.name, "v": o.version, "tier": o.tier, "doc": o.doc} for o in REGISTRY.values()]


# populate the registry
from .tier0 import axes, features, spacing, vmetrics, names  # noqa: E402,F401
from . import tier1, tier2  # noqa: E402,F401
