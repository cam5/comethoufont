from __future__ import annotations

from fontTools.ttLib import TTFont

from .. import OpError, register


def feature_tags(font: TTFont) -> list[str]:
    if "GSUB" not in font or not font["GSUB"].table.FeatureList:
        return []
    return sorted({fr.FeatureTag for fr in font["GSUB"].table.FeatureList.FeatureRecord})


def feature_ui_names(font: TTFont) -> dict[str, str]:
    """ssXX/cvXX UI names from featureParams, when the font provides them."""
    out = {}
    if "GSUB" not in font or not font["GSUB"].table.FeatureList:
        return out
    for fr in font["GSUB"].table.FeatureList.FeatureRecord:
        p = getattr(fr.Feature, "FeatureParams", None)
        nid = getattr(p, "UINameID", None) or getattr(p, "FeatUILabelNameID", None)
        if nid:
            n = font["name"].getDebugName(nid)
            if n:
                out[fr.FeatureTag] = n
    return out


def _single_subs(font: TTFont, tag: str, alternate: int) -> dict[str, str]:
    gsub = font["GSUB"].table
    idx = set()
    for fr in gsub.FeatureList.FeatureRecord:
        if fr.FeatureTag == tag:
            idx.update(fr.Feature.LookupListIndex)
    mapping: dict[str, str] = {}
    for i in sorted(idx):
        lk = gsub.LookupList.Lookup[i]
        for st in lk.SubTable:
            t = lk.LookupType
            if t == 7:
                t, st = st.ExtensionLookupType, st.ExtSubTable
            if t == 1:
                for a, b in st.mapping.items():
                    mapping.setdefault(a, b)
            elif t == 3:
                for a, alts in st.alternates.items():
                    if alts:
                        mapping.setdefault(a, alts[min(alternate, len(alts) - 1)])
    return mapping


def _check(font, args):
    tags = args.get("features", [])
    if not tags:
        raise OpError("features.default: give at least one feature tag")
    have = feature_tags(font)
    for t in tags:
        if t not in have and not args.get("__lenient"):
            raise OpError(f"features.default: font has no GSUB feature {t!r}; has {', '.join(have)}")


@register("features.default", check=_check)
def make_default(font: TTFont, ctx, features: list[str], alternate: int = 0) -> TTFont:
    """Make stylistic sets / character variants / figure styles the default by remapping the
    character map to their substitute glyphs (single and alternate substitutions). Contextual
    and ligature substitutions stay optional. Fails if the feature changes no encoded character."""
    total = 0
    have = set(feature_tags(font))
    for tag in features:
        if tag not in have and ctx.lenient:
            ctx.log.append(f"features.default {tag}: not in this font; skipped")
            continue
        m = _single_subs(font, tag, alternate)
        n = 0
        for table in font["cmap"].tables:
            if not table.isUnicode():
                continue
            for cp, g in list(table.cmap.items()):
                if g in m:
                    table.cmap[cp] = m[g]
                    n += 1
        if n == 0 and ctx.lenient:
            ctx.log.append(f"features.default {tag}: changes no encoded character here; skipped")
            continue
        if n == 0:
            raise OpError(f"features.default: {tag} has no single/alternate substitutions on encoded characters")
        total += n
        ctx.log.append(f"features.default {tag}: {n} cmap entries remapped")
    return font
