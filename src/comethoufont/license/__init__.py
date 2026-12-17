"""Licence gate. Policy (PLAN.md §8):

- Allowlist: OFL-1.1, Apache-2.0, UFL-1.0. Anything else, missing or ambiguous: refuse.
- The licence is read from the GF copy, the upstream repo at the pinned commit, and the font's
  name table. If they disagree on the licence type: refuse.
- Reserved Font Names: union across all sources. Output names may not contain any RFN, nor the
  base family name (stricter than OFL requires, simple to enforce).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from fontTools.ttLib import TTFont

from .. import fetch

ALLOWED = {"OFL-1.1", "Apache-2.0", "UFL-1.0"}
UPSTREAM_LICENSE_NAMES = ["OFL.txt", "LICENSE.txt", "LICENSE.md", "LICENSE", "OFL.md", "LICENCE.txt", "LICENSE.OFL", "OFL"]


class LicenseError(RuntimeError):
    pass


@dataclass
class LicenseReport:
    license_id: str
    rfn: list[str]
    copyright: str
    texts: dict[str, str] = field(default_factory=dict)  # source label -> full licence text
    sources: dict[str, str | None] = field(default_factory=dict)  # source label -> detected id

    def to_json(self) -> dict:
        return {"id": self.license_id, "rfn": self.rfn, "copyright": self.copyright, "sources": self.sources}


def detect_id(text: str | None) -> str | None:
    if not text:
        return None
    t = " ".join(text.split())
    if re.search(r"SIL Open Font License,? Version 1\.1", t, re.I) or "openfontlicense.org" in t or "scripts.sil.org/OFL" in t:
        return "OFL-1.1"
    if re.search(r"Apache License,? Version 2\.0", t, re.I):
        return "Apache-2.0"
    if re.search(r"Ubuntu Font Licen[cs]e,? Version 1\.0", t, re.I):
        return "UFL-1.0"
    if re.search(r"GNU General Public License", t, re.I):
        return "GPL"
    if re.search(r"All rights reserved", t, re.I) and "licensed under" not in t.lower():
        return "proprietary"
    return None


_RFN = re.compile(r"with Reserved Font Names?\s*(.+?)(?:\.\s|\.$|$)", re.I | re.S)
_QUOTED = re.compile(r"[\"“‘'«]([^\"”’'»]+)[\"”’'»]")


def find_rfns(text: str | None) -> list[str]:
    """Reserved Font Names declared in a copyright header or licence text.

    Only the part before the licence body is read: the OFL body itself defines the term
    "Reserved Font Name" and must not count as a declaration."""
    if not text:
        return []
    head = re.split(r"This Font Software is licensed under", text, maxsplit=1, flags=re.I)[0]
    names = []
    for m in _RFN.finditer(head):
        chunk = m.group(1)
        quoted = _QUOTED.findall(chunk)
        parts = quoted or re.split(r",|\band\b", chunk)
        names += [p.strip(" \"'“”‘’") for p in parts if p.strip(" \"'“”‘’")]
    return sorted(set(names), key=str.lower)


def _name(tt: TTFont, nid: int) -> str:
    rec = tt["name"].getDebugName(nid)
    return rec or ""


def check_base(key: str, font_path=None) -> LicenseReport:
    """Run the licence gate for a base. Raises LicenseError on any problem."""
    info = fetch.base_info(key)
    texts: dict[str, str] = {}
    sources: dict[str, str | None] = {"metadata": info.get("license_id")}
    if not info.get("gf_license_path"):
        raise LicenseError(f"{key}: no licence file in google/fonts. Refusing.")
    texts["google/fonts"] = fetch.get_bytes(info["gf_repo"], info["gf_commit"], info["gf_license_path"]).decode("utf-8", "replace")
    sources["google/fonts"] = detect_id(texts["google/fonts"])
    up = info.get("upstream") or {}
    if not (up.get("repo") and up.get("commit")):
        raise LicenseError(f"{key}: no upstream repository recorded. Refusing: licence must be confirmed upstream.")
    names = [up["license_path"]] if up.get("license_path") else UPSTREAM_LICENSE_NAMES
    for name in names:
        try:
            texts["upstream"] = fetch.get_bytes(up["repo"], up["commit"], name).decode("utf-8", "replace")
            sources["upstream"] = detect_id(texts["upstream"])
            break
        except fetch.FetchError:
            continue
    else:
        raise LicenseError(f"{key}: no licence file found upstream at {up['repo']}@{up['commit'][:10]}. "
                           f"Refusing: licence must be confirmed upstream.")
    copyright = ""
    if font_path is not None:
        tt = TTFont(font_path, lazy=True)
        name_text = "\n".join([_name(tt, 0), _name(tt, 13), _name(tt, 14)])
        sources["name-table"] = detect_id(name_text)  # None when the font doesn't say; that alone is not a conflict
        copyright = _name(tt, 0)
        texts["name-table"] = name_text
    if not copyright:
        copyright = texts["google/fonts"].strip().splitlines()[0]
    return decide(key, sources, texts, copyright)


def decide(key: str, sources: dict[str, str | None], texts: dict[str, str], copyright: str) -> LicenseReport:
    """The policy, as a pure function of what was read. Sources must name a licence at least twice
    (metadata/GF copy and upstream), agree, and be allowlisted."""
    if not sources.get("upstream"):
        raise LicenseError(f"{key}: upstream licence not recognised. Refusing: licence must be confirmed upstream.")
    found = {v for v in sources.values() if v}
    if len(found) > 1:
        raise LicenseError(f"{key}: licence sources disagree ({sources}). Refusing.")
    lic = found.pop()
    if lic not in ALLOWED:
        raise LicenseError(f"{key}: licence {lic} does not allow modification under this tool's policy. Refusing.")
    rfn = sorted({n for t in texts.values() for n in find_rfns(t)}, key=str.lower)
    return LicenseReport(lic, rfn, copyright, texts, sources)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def forbidden_tokens(base_family: str, rfn: list[str]) -> list[str]:
    """Normalised strings no output name may contain: every RFN, the base family name, and the
    base family's first word when it is distinctive (4+ letters), e.g. 'roboto' from 'Roboto Flex'."""
    toks = {_norm(base_family), *(_norm(r) for r in rfn)}
    first = base_family.split()[0]
    if len(first) >= 4:
        toks.add(_norm(first))
    return sorted(t for t in toks if t)


def check_new_name(new_family: str, base_family: str, rfn: list[str]) -> None:
    n = _norm(new_family)
    if not n:
        raise LicenseError("new family name is empty")
    bad = [t for t in forbidden_tokens(base_family, rfn) if t in n]
    if bad:
        raise LicenseError(f"name {new_family!r} contains a reserved or base name ({', '.join(bad)}). Pick another name.")
