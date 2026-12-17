"""`comethoufont doctor`: the probe from scripts/doctor.py, plus checks that the installed stack works."""
from __future__ import annotations

import importlib.util, sys


def run() -> dict:
    out = {"python": sys.version.split()[0]}
    for mod in ("fontTools", "uharfbuzz", "skia", "certifi"):
        out[mod] = "ok" if importlib.util.find_spec(mod) else "MISSING"
    from . import fetch
    try:
        meta = fetch.bases()
        fetch.get_bytes(meta["gf_repo"], meta["gf_commit"], "ofl/fraunces/METADATA.pb")
        out["fetch_raw_github"] = "ok"
    except Exception as e:
        out["fetch_raw_github"] = f"FAIL {e}"
    try:
        import skia, uharfbuzz  # noqa: F401
        out["renderer"] = "ok"
    except Exception as e:
        out["renderer"] = f"FAIL {e}"
    try:
        import playwright  # noqa: F401
        out["browser_proofs"] = "available"
    except Exception:
        out["browser_proofs"] = "unavailable (optional)"
    out["cache"] = str(fetch.cache_dir())
    out["ok"] = all(v == "ok" for k, v in out.items() if k in ("fontTools", "uharfbuzz", "skia", "certifi", "fetch_raw_github", "renderer"))
    return out
