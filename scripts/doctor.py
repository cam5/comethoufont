#!/usr/bin/env python3
"""Environment probe for comethoufont. Stdlib only, so it runs before anything is installed.

Paste into a claude.ai sandbox (or run in Claude Code) and paste the output back:
    python3 doctor.py
It checks: Python version, network reachability of the hosts the tool depends on,
git, pip wheel availability for the native deps, and whether a headless browser exists.
"""
import json, os, platform, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request

GF_COMMIT = "214da10a99e5a6d390cb7465c4bd217f4d3f41ce"
HOSTS = {
    "pypi": "https://pypi.org/simple/uharfbuzz/",
    "pythonhosted": "https://files.pythonhosted.org/",
    "github": "https://github.com/google/fonts",
    "raw": f"https://raw.githubusercontent.com/google/fonts/{GF_COMMIT}/ofl/fraunces/METADATA.pb",
    "codeload": "https://codeload.github.com/googlefonts/bricolage/zip/84745e5b96261ae5f8c6c856e262fe78d1d6efdd",
    "api": "https://api.github.com/rate_limit",
    "release-assets": "https://github.com/googlefonts/roboto-flex/releases/download/3.200/roboto-flex-fonts.zip",
}
NATIVE = ["uharfbuzz", "skia-python", "skia-pathops", "freetype-py", "fonttools[woff,ufo,unicode]", "fontmake"]


def probe(url):
    """Fetch the first KB of url. On a certificate error, retry with certifi, then curl, and say which worked:
    a Python without a CA bundle and a network that blocks the host need different fixes."""
    res = _probe(url, None)
    if "CERTIFICATE_VERIFY_FAILED" not in res:
        return res
    try:
        import ssl, certifi
        return _probe(url, ssl.create_default_context(cafile=certifi.where())) + " (python CA store missing; certifi works)"
    except ImportError:
        pass
    if shutil.which("curl"):
        rc, tail = run(["curl", "-sS", "-o", os.devnull, "-r", "0-1023", "-L", "-w", "%{http_code} %{url_effective}", url], 30)
        return f"{'OK' if rc == 0 else 'FAIL'} via curl: {tail} (python CA store missing)"
    return res


def _probe(url, ctx):
    t = time.time()
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "comethoufont-doctor", "Range": "bytes=0-1023"})
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
            body = r.read(2048)
            extra = ""
            if "rate_limit" in url:
                extra = " core_remaining=%s" % json.loads(body or b"{}").get("resources", {}).get("core", {}).get("remaining")
            return f"OK {r.status} {time.time()-t:.1f}s final_host={urllib.parse.urlparse(r.geturl()).netloc}{extra}"
    except urllib.error.HTTPError as e:
        return f"REACHABLE HTTP {e.code}"
    except Exception as e:
        return f"FAIL {type(e).__name__}: {str(e)[:120]}"


def run(cmd, timeout=240):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip().splitlines()[-3:]
    except Exception as e:
        return -1, [f"{type(e).__name__}: {e}"]


def main():
    out = {"python": sys.version.split()[0], "platform": platform.platform(), "machine": platform.machine(),
           "cpus": os.cpu_count(), "tmp_free_gb": round(shutil.disk_usage(tempfile.gettempdir()).free / 1e9, 1)}
    out["hosts"] = {k: probe(u) for k, u in HOSTS.items()}
    out["git"] = shutil.which("git") or "missing"
    if out["git"] != "missing":
        d = tempfile.mkdtemp()
        t = time.time()
        rc, tail = run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse",
                        "https://github.com/googlefonts/bricolage.git", os.path.join(d, "b")], 120)
        out["git_partial_clone"] = f"rc={rc} {time.time()-t:.1f}s {tail}"
    d = tempfile.mkdtemp()
    rc, tail = run([sys.executable, "-m", "pip", "download", "--only-binary=:all:", "--no-deps", "-q", "-d", d, *NATIVE])
    out["pip_wheels"] = f"rc={rc} files={sorted(os.listdir(d))} {tail if rc else ''}"
    out["browsers"] = {b: shutil.which(b) or "missing" for b in ["chromium", "chromium-browser", "google-chrome", "playwright"]}
    try:
        import playwright  # noqa: F401
        out["playwright_module"] = "importable"
    except Exception:
        out["playwright_module"] = "missing"
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
