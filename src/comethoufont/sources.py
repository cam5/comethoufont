"""Upstream sources for Tier 1/2: fetch at a pinned commit, convert to UFO masters + designspace, cache.

- format "glyphs": one .glyphs file via raw.githubusercontent.com, converted with glyphsLib.
- format "designspace": a designspace + UFO masters via a sparse, blob-filtered git clone of one
  directory (the claude.ai sandbox allows git to github.com but blocks codeload tarballs).

The cache holds the unmodified conversion; each build edits a fresh copy.
"""
from __future__ import annotations

import hashlib, json, os, shutil, subprocess, tempfile
from pathlib import Path

from . import fetch


class SourceError(RuntimeError):
    pass


def _key(src: dict) -> str:
    return hashlib.sha256(json.dumps({k: src[k] for k in ("repo", "commit", "path", "format")}, sort_keys=True).encode()).hexdigest()[:20]


def source_info(base_key: str) -> dict | None:
    info = fetch.base_info(base_key)
    up = info.get("upstream") or {}
    s = up.get("source")
    if not s:
        return None
    return {"repo": up["repo"], "commit": up["commit"], **s}


def _git(*args, cwd=None, timeout=600):
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise SourceError(f"git {' '.join(args[:3])}… failed: {p.stderr.strip()[-300:]}")
    return p.stdout


def _sparse_clone(repo: str, commit: str, subdir: str, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    _git("init", "-q", cwd=dest)
    _git("remote", "add", "origin", f"https://github.com/{repo}.git", cwd=dest)
    _git("config", "core.sparseCheckout", "true", cwd=dest)
    _git("sparse-checkout", "set", "--no-cone", f"/{subdir}/", cwd=dest)
    _git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", commit, cwd=dest)
    _git("checkout", "-q", "FETCH_HEAD", cwd=dest)
    return dest


def prepare(src: dict) -> Path:
    """Return the path of an unmodified designspace for this source (cached)."""
    root = fetch.cache_dir() / "sources" / _key(src)
    done = root / "DONE"
    if done.exists():
        return Path(done.read_text().strip())
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    if src["format"] == "glyphs":
        data = fetch.get_bytes(src["repo"], src["commit"], src["path"])
        gpath = root / Path(src["path"]).name
        gpath.write_bytes(data)
        import glyphsLib
        ds_path = root / "ufo" / (gpath.stem + ".designspace")
        glyphsLib.build_masters(str(gpath), str(root / "ufo"), designspace_path=str(ds_path), minimal=True, generate_GDEF=True)
    elif src["format"] == "designspace":
        sub = str(Path(src["path"]).parent)
        _sparse_clone(src["repo"], src["commit"], sub, root / "git")
        ds_path = root / "git" / src["path"]
        if not ds_path.exists():
            raise SourceError(f"{src['path']} not found after sparse clone")
    else:
        raise SourceError(f"unknown source format {src['format']!r}")
    done.write_text(str(ds_path))
    return ds_path


def working_copy(ds_path: Path) -> Path:
    """Copy a designspace and the UFOs it references into a fresh temp dir; return the new designspace path."""
    from fontTools.designspaceLib import DesignSpaceDocument
    ds = DesignSpaceDocument.fromfile(str(ds_path))
    work = Path(tempfile.mkdtemp(prefix="cmtf-src-"))
    seen = {}
    for s in ds.sources:
        src_ufo = Path(s.path)
        if src_ufo not in seen:
            dst = work / src_ufo.name
            shutil.copytree(src_ufo, dst)
            seen[src_ufo] = dst
        s.path = str(seen[src_ufo])
        s.filename = seen[src_ufo].name
    for inst in ds.instances:
        inst.path = None
        inst.filename = None
    out = work / ds_path.name
    ds.write(str(out))
    return out


def compile_variable(ds_path: Path, out_ttf: Path, timeout=1200) -> Path:
    """fontmake in a separate process (isolates its state, bounded time)."""
    import sys
    env = dict(os.environ, SOURCE_DATE_EPOCH="0")
    p = subprocess.run([sys.executable, "-m", "fontmake", "-m", str(ds_path), "-o", "variable",
                        "--output-path", str(out_ttf), "--verbose", "WARNING"],
                       capture_output=True, text=True, timeout=timeout, env=env)
    if p.returncode != 0 or not out_ttf.exists():
        tail = "\n".join((p.stderr or p.stdout).strip().splitlines()[-8:])
        raise SourceError(f"fontmake failed (often: masters made incompatible by an outline op):\n{tail}")
    return out_ttf
