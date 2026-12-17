"""Fetch font sources on demand. Only raw.githubusercontent.com is used at session time
(the claude.ai sandbox blocks the GitHub API and codeload). Files are cached by sha256."""
from __future__ import annotations

import hashlib, json, os, ssl, time, urllib.parse, urllib.request
from functools import lru_cache
from importlib import resources
from pathlib import Path

import certifi

RAW = "https://raw.githubusercontent.com"
UA = {"User-Agent": "comethoufont"}


class FetchError(RuntimeError):
    pass


def cache_dir() -> Path:
    d = Path(os.environ.get("COMETHOUFONT_CACHE") or Path.home() / ".cache" / "comethoufont")
    d.mkdir(parents=True, exist_ok=True)
    return d


@lru_cache(maxsize=1)
def _ctx():
    return ssl.create_default_context(cafile=certifi.where())


def raw_url(repo: str, commit: str, path: str) -> str:
    return f"{RAW}/{repo}/{commit}/{urllib.parse.quote(path)}"


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def get_bytes(repo: str, commit: str, path: str, sha256: str | None = None, retries: int = 3,
              git_blob: str | None = None) -> bytes:
    """Return file bytes at a pinned commit, from cache when possible. Verifies sha256 (or the git blob
    id, for files pinned from a git tree) when given."""
    if sha256:
        hit = cache_dir() / "blobs" / sha256
        if hit.exists():
            return hit.read_bytes()
    key = hashlib.sha256(f"{repo}@{commit}:{path}".encode()).hexdigest()
    by_path = cache_dir() / "paths" / key
    if by_path.exists() and not sha256:
        data = by_path.read_bytes()
        if git_blob and git_blob_id(data) != git_blob:  # a cache hit is verified like a download
            raise FetchError(f"git blob mismatch for {path}: expected {git_blob[:12]} (cached copy)")
        return data
    url = raw_url(repo, commit, path)
    err = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), context=_ctx(), timeout=90) as r:
                data = r.read()
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise FetchError(f"not found: {repo}@{commit[:10]}:{path}") from e
            err = e
        except Exception as e:  # network blips
            err = e
        time.sleep(1.5 * (attempt + 1))
    else:
        raise FetchError(f"could not fetch {url}: {err}")
    digest = hashlib.sha256(data).hexdigest()
    if git_blob and git_blob_id(data) != git_blob:
        raise FetchError(f"git blob mismatch for {path}: expected {git_blob[:12]}")
    if sha256 and digest != sha256:
        raise FetchError(f"sha256 mismatch for {path}: expected {sha256[:12]}, got {digest[:12]}")
    for p in (cache_dir() / "blobs" / digest, by_path):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return data


def get_file(repo: str, commit: str, path: str, sha256: str | None = None, git_blob: str | None = None) -> Path:
    """Like get_bytes, but returns a path in the cache (named for humans, content-addressed underneath)."""
    data = get_bytes(repo, commit, path, sha256, git_blob=git_blob)
    digest = sha256 or hashlib.sha256(data).hexdigest()
    p = cache_dir() / "files" / digest[:16] / Path(path).name
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return p


@lru_cache(maxsize=1)
def bases() -> dict:
    return json.loads(resources.files("comethoufont.data").joinpath("bases.json").read_text())


def base_info(key: str) -> dict:
    """A base: hand-resolved (data/bases.json) first, then any family in the corpus."""
    b = bases()
    k = key.lower().replace(" ", "").replace("-", "").replace("_", "")
    if k in b["bases"]:
        return b["bases"][k] | {"key": k, "gf_repo": b["gf_repo"], "gf_commit": b["gf_commit"]}
    from .. import corpus
    r = corpus.by_key().get(k)
    if r:
        m = corpus.meta()
        return r | {"key": k, "notes": corpus.describe(r["measure"]), "gf_repo": m["gf_repo"], "gf_commit": m["gf_commit"]}
    raise KeyError(f"unknown base {key!r}: not a hand-picked base and not in the corpus")


def base_font(key: str, italic: bool = False) -> tuple[dict, Path]:
    """Fetch the GF binary for a base. Returns (font entry, local path)."""
    info = base_info(key)
    f = next((f for f in info["fonts"] if f["italic"] == italic), None)
    if f is None:
        raise KeyError(f"{key} has no {'italic' if italic else 'upright'} font")
    return f, get_file(info["gf_repo"], info["gf_commit"], f["path"], f.get("sha256"), git_blob=f.get("git_blob"))
