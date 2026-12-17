"""TTFont helpers, including the workarounds found in Phase 0 (PLAN.md §1):
fontTools can key the lazily loaded gvar by an already-pruned glyph order during subsetting,
and in-memory instancer output can trip the same path. Always decompile fully before subsetting,
and save+reload after the instancer."""
from __future__ import annotations

import hashlib, io

from fontTools import subset as ftsubset
from fontTools.ttLib import TTFont

# Basic Latin, Latin-1, common punctuation and symbols: the specimen subset.
LATIN_CORE = ("U+0020-007E,U+00A0-00FF,U+0131,U+0152-0153,U+02C6,U+02DA,U+02DC,U+2013-2014,"
              "U+2018-201E,U+2020-2022,U+2026,U+2030,U+2039-203A,U+2044,U+20AC,U+2122,U+2190-2193,"
              "U+2212,U+2215,U+2248,U+2260,U+2264-2265")
# Western and Central European Latin: the default for downloadable fonts.
LATIN = LATIN_CORE + ",U+0100-017F,U+0192,U+0218-021B,U+0237,U+02BB-02BC,U+02C7,U+02C9,U+02D8-02DD,U+1E9E,U+2000-206F,U+20A0-20C0,U+2113,U+2116,U+2126,U+212E,U+2202,U+2206,U+220F,U+2211,U+221A,U+221E,U+222B,U+25CA,U+FB01-FB02"
ASCII = "U+0020-007E"
SUBSETS = {"latin-core": LATIN_CORE, "latin": LATIN, "ascii": ASCII}


def load(path_or_bytes) -> TTFont:
    if isinstance(path_or_bytes, (bytes, bytearray)):
        path_or_bytes = io.BytesIO(path_or_bytes)
    tt = TTFont(path_or_bytes, lazy=False, recalcTimestamp=False)
    tt.ensureDecompiled()
    return tt


def to_bytes(tt: TTFont, flavor: str | None = None) -> bytes:
    b = io.BytesIO()
    old = tt.flavor
    tt.flavor = flavor
    tt.recalcTimestamp = False  # head.modified comes from the base, never the clock: rebuilds are byte-identical
    try:
        tt.save(b)
    finally:
        tt.flavor = old
    return b.getvalue()


def roundtrip(tt: TTFont) -> TTFont:
    return load(to_bytes(tt))


def subset(tt: TTFont, which: str = "latin") -> TTFont:
    """Return a subset copy. 'none' keeps everything."""
    out = roundtrip(tt)
    if which == "none":
        return out
    if which not in SUBSETS:
        raise ValueError(f"unknown subset {which!r}; known: none, {', '.join(SUBSETS)}")
    o = ftsubset.Options()
    o.layout_features = ["*"]
    o.name_IDs = ["*"]
    o.name_languages = ["*"]
    o.notdef_outline = True
    o.glyph_names = True
    o.legacy_kern = True
    s = ftsubset.Subsetter(o)
    s.populate(unicodes=ftsubset.parse_unicodes(SUBSETS[which]))
    s.subset(out)
    if "OS/2" in out:
        out["OS/2"].recalcAvgCharWidth(out)
    return roundtrip(out)


def woff2(tt: TTFont) -> bytes:
    return to_bytes(tt, "woff2")


def content_hash(tt: TTFont) -> str:
    """Hash of the tables that define what the font draws and how it spaces and names itself,
    independent of container (ttf/woff2) and timestamps."""
    h = hashlib.sha256()
    for tag in sorted(tt.keys()):
        if tag in ("head", "GlyphOrder", "DSIG"):
            continue
        h.update(tag.encode())
        h.update(tt.getTableData(tag) if tag not in tt.tables else tt[tag].compile(tt))
    head = tt["head"]
    h.update(f"{head.unitsPerEm}{head.xMin}{head.yMin}{head.xMax}{head.yMax}{head.macStyle}".encode())
    return h.hexdigest()


def cmap_glyph(tt: TTFont, ch: str) -> str | None:
    return tt.getBestCmap().get(ord(ch))


def glyph_bounds(tt: TTFont, name: str):
    """(xMin, yMin, xMax, yMax) of a glyph at the default location."""
    gs = tt.getGlyphSet()
    from fontTools.pens.boundsPen import BoundsPen
    pen = BoundsPen(gs)
    gs[name].draw(pen)
    return pen.bounds
