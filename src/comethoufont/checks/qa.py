"""External QA: fontbakery and diffenator2 ([qa] extra). Both are optional at session time; the
skill runs fontbakery on every build it shows and diffenator2 before delivering.

fontbakery reports only checks that got WORSE than the base font (upstream issues are inherited,
not ours to fix in Tier 0). diffenator2 compares the candidate with the reference build (same axis
configuration, no other ops) at the default instance, so it shows exactly what the recipe changed.
"""
from __future__ import annotations

import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

RANK = {"PASS": 0, "SKIP": 0, "INFO": 0, "DEBUG": 0, "WARN": 1, "FAIL": 2, "ERROR": 2, "FATAL": 3}


def _bin(name: str) -> str | None:
    here = Path(sys.executable).parent / name
    return str(here) if here.exists() else shutil.which(name)


def _env():
    env = dict(os.environ)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")  # diffenator2 helpers live here
    return env


def fontbakery_results(font: Path, timeout=300) -> dict:
    fb = _bin("fontbakery")
    if not fb:
        raise RuntimeError("fontbakery not installed (pip install 'comethoufont[qa]')")
    out = Path(tempfile.mkdtemp(prefix="cmtf-fb-")) / "fb.json"
    subprocess.run([fb, "check-universal", str(font), "--json", str(out), "-q"], capture_output=True, text=True,
                   timeout=timeout, env=_env())
    d = json.loads(out.read_text())
    res = {}
    for s in d.get("sections", []):
        for ch in s["checks"]:
            key = ch["key"][1] if isinstance(ch.get("key"), list) else str(ch.get("key"))
            key = key.replace("<FontBakeryCheck:", "").rstrip(">")
            msgs = []
            for lg in ch.get("logs", []):
                if lg["status"] in ("WARN", "FAIL", "ERROR", "FATAL"):
                    m = lg["message"]
                    msgs.append((m.get("message") if isinstance(m, dict) else str(m))[:300])
            res[key] = {"status": ch["result"], "messages": msgs}
    return res


def fontbakery_vs_base(font: Path, base: Path) -> dict:
    """Checks that are worse on the candidate than on the base."""
    c, b = fontbakery_results(font), fontbakery_results(base)
    worse = []
    for k, v in c.items():
        bs = b.get(k, {"status": "PASS"})["status"]
        if RANK.get(v["status"], 0) > RANK.get(bs, 0):
            worse.append({"check": k, "status": v["status"], "base_status": bs, "messages": v["messages"][:2]})
    inherited = sorted(k for k, v in c.items() if RANK.get(v["status"], 0) >= 2 and not any(w["check"] == k for w in worse))
    status = "fail" if any(w["status"] in ("FAIL", "ERROR", "FATAL") for w in worse) else ("warn" if worse else "pass")
    return {"check": "fontbakery", "status": status,
            "detail": f"{len(worse)} checks worse than the base; {len(inherited)} failures inherited from upstream",
            "data": {"worse": worse, "inherited": inherited}}


def diffenator(font: Path, ref: Path, outdir: Path, styles: str = ".*", timeout=600) -> dict:
    """styles: regex over instance style names (pass the default style to keep it fast; all instances ~2 min)."""
    d2 = _bin("diffenator2")
    if not d2:
        raise RuntimeError("diffenator2 not installed (pip install 'comethoufont[qa]')")
    outdir = Path(outdir)
    if outdir.exists():
        shutil.rmtree(outdir)
    p = subprocess.run([d2, "diff", "-fb", str(ref), "-fa", str(font), "-o", str(outdir), "--no-diffbrowsers",
                        "--filter-styles", styles, "--styles", "instances", "--no-words"],
                       capture_output=True, text=True, timeout=timeout, env=_env())
    pages = sorted(outdir.glob("*-diffenator.html"))
    report = outdir / "diffenator2-report.html"
    return {"check": "diffenator2", "status": "pass" if p.returncode == 0 and pages else "warn",
            "detail": f"{len(pages)} instance diff pages" if pages else f"diffenator2 produced no pages: {(p.stderr or p.stdout)[-300:]}",
            "data": {"report": str(report) if report.exists() else None, "pages": [str(x) for x in pages]}}
