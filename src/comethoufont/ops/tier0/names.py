from __future__ import annotations

import re

from fontTools.ttLib import TTFont

from .. import OpError, register
from ...license import LicenseError, check_new_name, forbidden_tokens

# IDs kept verbatim: copyright, manufacturer, designer, URLs, licence. They credit the
# original authors, which the OFL requires us to keep.
KEEP = {0, 8, 9, 11, 12, 13, 14}
DROP = {7, 21, 22}  # trademark of the original name; WWS names are rebuilt from 1/2 when needed
TOOL = "comethoufont"


def ps_safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", s)[:40]


WEIGHTS = {100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular", 500: "Medium",
           600: "SemiBold", 700: "Bold", 800: "ExtraBold", 900: "Black"}


WIDTHS = {50: "UltraCondensed", 62.5: "ExtraCondensed", 75: "Condensed", 87.5: "SemiCondensed", 100: "",
          112.5: "SemiExpanded", 125: "Expanded", 150: "ExtraExpanded", 200: "UltraExpanded"}


def _width_name(font) -> str:
    """Name of the default width when it isn't Normal (so 'Regular' never sits off wdth=100)."""
    w = None
    if "fvar" in font:
        w = next((a.defaultValue for a in font["fvar"].axes if a.axisTag == "wdth"), None)
    if w is None:
        w = {1: 50, 2: 62.5, 3: 75, 4: 87.5, 5: 100, 6: 112.5, 7: 125, 8: 150, 9: 200}.get(font["OS/2"].usWidthClass, 100)
    return WIDTHS[min(WIDTHS, key=lambda k: abs(k - w))]


def _compose(width: str, weight: str, italic: bool) -> str:
    parts = [p for p in (width, "" if weight == "Regular" and width else weight) if p]
    s = " ".join(parts) or "Regular"
    if italic:
        s = "Italic" if s == "Regular" else f"{s} Italic"
    return s


def _italic(font) -> bool:
    """Italic by flag, or by a slanted post table (some italic sources don't set the style-map flags).
    When detected, make the flags agree so apps group the italic correctly."""
    it = bool(font["head"].macStyle & 2) or bool(font["OS/2"].fsSelection & 1) or ("post" in font and font["post"].italicAngle != 0)
    if it:
        font["head"].macStyle |= 2
        font["OS/2"].fsSelection = (font["OS/2"].fsSelection | 1) & ~(1 << 6)  # ITALIC on, REGULAR off
    return it


def _weight_of(font) -> int:
    if "fvar" in font:
        for a in font["fvar"].axes:
            if a.axisTag == "wght":
                return int(round(a.defaultValue))
    return font["OS/2"].usWeightClass


def _style_after_ops(font, explicit_weight: int | None = None) -> str:
    """Variable fonts are named 'Regular'/'Italic' (styles come from axes and named instances).
    Static fonts get a weight name from their weight class, plus 'Italic'."""
    if explicit_weight:  # a drawn static: name it by its catalogue weight, keep its weight class
        w = explicit_weight  # (Thin is often 250 and ExtraLight 275, to stop Windows faux-bolding them)
    else:
        w = _weight_of(font)
        font["OS/2"].usWeightClass = max(1, min(1000, w))
    return _compose(_width_name(font), WEIGHTS[min(WEIGHTS, key=lambda k: abs(k - w))], _italic(font))


def _rebuild_instances(font, new_ps: str) -> None:
    """Named instances at standard weights inside the wght range, for the default width and (when in
    range) normal width 100, other axes at default. The instancer drops the base's instances when
    ranges change; apps need them for style menus."""
    from fontTools.ttLib.tables._f_v_a_r import NamedInstance
    fvar, name = font["fvar"], font["name"]
    axes = {a.axisTag: a for a in fvar.axes}
    it = _italic(font)
    weights = [(None, "Regular")]
    if "wght" in axes:
        a = axes["wght"]
        weights = [(w, lab) for w, lab in WEIGHTS.items() if a.minValue <= w <= a.maxValue] or weights
    widths = [None]
    if "wdth" in axes:
        wa = axes["wdth"]
        widths = sorted({wa.defaultValue} | ({100.0} if wa.minValue <= 100 <= wa.maxValue else set()))
    fvar.instances = []
    for wd in widths:
        wname = "" if wd is None else WIDTHS[min(WIDTHS, key=lambda k: abs(k - wd))]
        for w, label in weights:
            sub = _compose(wname, label, it)
            ni = NamedInstance()
            ni.coordinates = {t: (w if t == "wght" and w is not None else wd if t == "wdth" and wd is not None else a.defaultValue)
                              for t, a in axes.items()}
            ni.subfamilyNameID = name.addMultilingualName({"en": sub}, ttFont=font, minNameID=256)
            ni.postscriptNameID = name.addMultilingualName({"en": f"{new_ps}-{ps_safe(sub)}"}, ttFont=font, minNameID=256)
            fvar.instances.append(ni)


def _rebuild_stat(font) -> None:
    """STAT matching the current fvar: weight values for each named weight (Regular elidable), one
    elidable default value for every other remaining axis. Pinned axes disappear from STAT."""
    from fontTools.otlLib.builder import buildStatTable
    axes = []
    for i, a in enumerate(font["fvar"].axes):
        name = font["name"].getDebugName(a.axisNameID) or a.axisTag
        if a.axisTag == "wght":
            vals = [{"value": w, "name": lab, **({"flags": 0x2} if w == 400 else {}), **({"linkedValue": 700} if w == 400 else {})}
                    for w, lab in WEIGHTS.items() if a.minValue <= w <= a.maxValue]
            if not vals:
                vals = [{"value": a.defaultValue, "name": "Regular", "flags": 0x2}]
        elif a.axisTag == "wdth" and _width_name(font):
            vals = [{"value": a.defaultValue, "name": _width_name(font)}]  # not elidable: it is part of every style name
            if a.minValue <= 100 <= a.maxValue:
                vals.append({"value": 100.0, "name": "Normal", "flags": 0x2})
        else:
            vals = [{"value": a.defaultValue, "name": "Normal" if a.axisTag != "ital" else "Roman", "flags": 0x2}]
        axes.append({"tag": a.axisTag, "name": name, "ordering": i, "values": vals})
    if "STAT" in font:
        del font["STAT"]
    buildStatTable(font, axes, elidedFallbackName="Regular")


def _check(font, args):
    fam = args.get("family")
    if not isinstance(fam, str) or not fam.strip():
        raise OpError("names.rename: family is required")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 ]{1,30}", fam.strip()):
        raise OpError("names.rename: family must be 2-31 ASCII letters, digits or spaces, starting with a letter")


@register("names.rename", check=_check)
def rename(font: TTFont, ctx, family: str) -> TTFont:
    """Rename every name-table entry (family, full, PostScript, unique ID, typographic, variations
    prefix, named-instance names) to the new family, keep copyright and licence entries, drop the
    original trademark line, and note the modification in the description. Fails if any renamed entry
    still contains the base family name or a Reserved Font Name."""
    family = family.strip()
    try:
        check_new_name(family, ctx.base_family, ctx.rfn)
    except LicenseError as e:
        raise OpError(str(e)) from e
    name = font["name"]
    old_fam = name.getDebugName(16) or name.getDebugName(1)
    old_ps_prefix = (name.getDebugName(25) or (name.getDebugName(6) or "").split("-")[0]) or ps_safe(old_fam)
    new_ps = ps_safe(family)
    style = _style_after_ops(font, getattr(ctx, "static_weight", None))

    for rec in list(name.names):
        if rec.nameID in KEEP:
            continue
        if rec.nameID in DROP:
            name.names.remove(rec)
            continue
        s = rec.toUnicode()
        s2 = s.replace(old_ps_prefix, new_ps)
        for cand in {old_fam, ctx.base_family}:
            if cand:
                s2 = s2.replace(cand, family)
        if s2 != s:
            rec.string = s2

    if "fvar" in font:
        _rebuild_instances(font, new_ps)
        _rebuild_stat(font)
    full = family if style == "Regular" else f"{family} {style}"
    version = (name.getDebugName(5) or "Version 1.000").replace("Version ", "").split(";")[0].strip()
    rbiz = style in ("Regular", "Italic", "Bold", "Bold Italic")
    fixed = {
        1: family if rbiz else f"{family} {style.replace(' Italic', '').replace('Italic', '').strip()}".strip(),
        2: style if rbiz else ("Italic" if "Italic" in style else "Regular"),
        3: f"{version};{TOOL};{new_ps}-{ps_safe(style)}",
        5: f"Version {version}",  # the original's version text may carry its name or URLs
        4: full,
        6: f"{new_ps}-{ps_safe(style)}",
        10: (f"Modified Version of {ctx.base_family}, made with {TOOL} (recipe {ctx.recipe_id}). "
             f"Original credits and licence retained."),
    }
    if name.getName(16, 3, 1, 0x409) is not None or not rbiz:
        fixed[16] = family
        fixed[17] = style
    if "fvar" in font:
        fixed[25] = new_ps
    for nid, s in fixed.items():
        name.setName(s, nid, 3, 1, 0x409)
        if name.getName(nid, 1, 0, 0) is not None:
            name.setName(s, nid, 1, 0, 0)
    if "OS/2" in font:
        font["OS/2"].achVendID = "NONE"

    # verify: nothing outside KEEP may still carry a forbidden token. ID 10 is our own attribution
    # line (it names the original on purpose); it is not a font name.
    toks = forbidden_tokens(ctx.base_family, ctx.rfn)
    for rec in name.names:
        if rec.nameID in KEEP or rec.nameID == 10:
            continue
        flat = re.sub(r"[^a-z0-9]", "", rec.toUnicode().lower())
        hit = [t for t in toks if t in flat]
        if hit:
            raise OpError(f"names.rename: name ID {rec.nameID} still contains {hit}: {rec.toUnicode()!r}")
    ctx.log.append(f"names.rename {old_fam!r} -> {family!r}")
    return font
