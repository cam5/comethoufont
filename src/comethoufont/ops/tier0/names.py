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


def _italic(font) -> bool:
    return bool(font["head"].macStyle & 2) or bool(font["OS/2"].fsSelection & 1)


def _weight_of(font) -> int:
    if "fvar" in font:
        for a in font["fvar"].axes:
            if a.axisTag == "wght":
                return int(round(a.defaultValue))
    return font["OS/2"].usWeightClass


def _style_after_ops(font) -> str:
    """Variable fonts are named 'Regular'/'Italic' (styles come from axes and named instances).
    Static fonts get a weight name from their weight class, plus 'Italic'."""
    w = _weight_of(font)
    font["OS/2"].usWeightClass = max(1, min(1000, w))
    it = _italic(font)
    if "fvar" in font:
        return "Italic" if it else "Regular"
    base = WEIGHTS[min(WEIGHTS, key=lambda k: abs(k - w))]
    if it:
        return "Italic" if base == "Regular" else f"{base} Italic"
    return base


def _rebuild_instances(font, new_ps: str) -> None:
    """Named instances at standard weights inside the wght range, other axes at default.
    The instancer drops the base's instances when ranges change; apps need them for weight menus."""
    from fontTools.ttLib.tables._f_v_a_r import NamedInstance
    fvar, name = font["fvar"], font["name"]
    axes = {a.axisTag: a for a in fvar.axes}
    it = _italic(font)
    insts = []
    if "wght" in axes:
        a = axes["wght"]
        for w, label in WEIGHTS.items():
            if a.minValue <= w <= a.maxValue:
                insts.append((w, label))
    if not insts:
        insts = [(None, "Regular")]
    fvar.instances = []
    for w, label in insts:
        sub = label if not it else ("Italic" if label == "Regular" else f"{label} Italic")
        ni = NamedInstance()
        ni.coordinates = {t: (w if t == "wght" and w is not None else a.defaultValue) for t, a in axes.items()}
        ni.subfamilyNameID = name.addMultilingualName({"en": sub}, ttFont=font, minNameID=256)
        ni.postscriptNameID = name.addMultilingualName({"en": f"{new_ps}-{ps_safe(sub)}"}, ttFont=font, minNameID=256)
        fvar.instances.append(ni)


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
    style = _style_after_ops(font)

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
    full = family if style == "Regular" else f"{family} {style}"
    version = (name.getDebugName(5) or "Version 1.000").replace("Version ", "").split(";")[0].strip()
    rbiz = style in ("Regular", "Italic", "Bold", "Bold Italic")
    fixed = {
        1: family if rbiz else full,
        2: style if rbiz else ("Italic" if "Italic" in style else "Regular"),
        3: f"{version};{TOOL};{new_ps}-{ps_safe(style)}",
        4: full,
        6: f"{new_ps}-{ps_safe(style)}",
        10: (f"Modified Version of {ctx.base_family}, made with {TOOL} (recipe {ctx.recipe_id}). "
             f"Original copyright and licence retained."),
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
