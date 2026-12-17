"""Optional browser proofs (Playwright + Chromium): the packaged font inside real CSS and components.

Uses the package's font.css and tokens.css, any CSS files from the design system, and either the
person's own HTML snippet or a default set of components. Screenshots one PNG per theme.
Set COMETHOUFONT_CHROMIUM to a Chromium/Chrome executable if Playwright's own browser isn't installed.
"""
from __future__ import annotations

import os, shutil
from pathlib import Path

DEFAULT_HTML = """
<main class="cmtf-demo">
  <p class="eyebrow">Account settings</p>
  <h1>Plan your next season</h1>
  <p>Tiles, trams and the long evening light. A short guide to eating well and walking further than you planned.</p>
  <div class="row"><button>Continue</button><button class="secondary">Cancel</button><input placeholder="Search projects…"></div>
  <table><thead><tr><th>Item</th><th>Qty</th><th>Total</th></tr></thead>
  <tbody><tr><td>Walnut desk</td><td>2</td><td>$1,480.00</td></tr><tr><td>Wool rug, rust</td><td>1</td><td>$612.50</td></tr>
  <tr><td>Brass lamp</td><td>11</td><td>$97.25</td></tr></tbody></table>
  <p class="small">Prices include tax. Last updated 11:47.</p>
</main>"""

BASE_CSS = """
body{margin:0;padding:40px;background:#fff;color:#151311;font-family:var(--cmtf-family);font-optical-sizing:auto}
.cmtf-demo{max-width:720px;display:grid;gap:14px}
h1{font-size:40px;line-height:1.1;margin:0}.eyebrow,.small{font-size:13px;color:#6b655e;margin:0}
.row{display:flex;gap:10px;align-items:center}
button{font:inherit;font-weight:600;height:40px;padding:0 16px;border-radius:8px;border:0;background:#151311;color:#fff}
button.secondary{background:#eee;color:#151311}
input{font:inherit;height:40px;padding:0 12px;border:1px solid #ddd;border-radius:8px;flex:1}
table{border-collapse:collapse;font-size:14px}td,th{border-bottom:1px solid #eee;padding:6px 10px;text-align:left}
td:nth-child(n+2){text-align:right;font-variant-numeric:tabular-nums}
"""


def available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


def render(pkg: Path, out: Path, css_files: list[Path] = (), html: str | None = None, width=900) -> Path:
    from playwright.sync_api import sync_playwright
    import json
    pkg, out = Path(pkg), Path(out)
    tokens = json.loads((pkg / "tokens.json").read_text())["font"]
    fam_key = next(iter(tokens))
    stack = ", ".join(f'"{x}"' if " " in x or x[0].isupper() else x for x in tokens[fam_key]["family"]["$value"])
    page_dir = pkg / "_proof"
    page_dir.mkdir(exist_ok=True)
    for f in css_files:
        shutil.copy(f, page_dir / Path(f).name)
    links = "".join(f'<link rel="stylesheet" href="../{n}">' for n in ("font.css", "tokens.css"))
    links += "".join(f'<link rel="stylesheet" href="{Path(f).name}">' for f in css_files)
    doc = (f"<!DOCTYPE html><html><head><meta charset=utf-8>{links}<style>:root{{--cmtf-family:{stack}}}{BASE_CSS}</style>"
           f"</head><body>{html or DEFAULT_HTML}</body></html>")
    (page_dir / "index.html").write_text(doc)
    exe = os.environ.get("COMETHOUFONT_CHROMIUM")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        pg = b.new_page(viewport={"width": width, "height": 600}, device_scale_factor=2)
        pg.goto((page_dir / "index.html").resolve().as_uri())
        pg.evaluate("document.fonts.ready")
        loaded = pg.evaluate("[...document.fonts].filter(f => f.status === 'loaded').map(f => f.family)")
        pg.screenshot(path=str(out), full_page=True)
        b.close()
    if not any(fam_key.replace("-", " ") in x.lower() or x.lower().replace(" ", "-") == fam_key for x in loaded):
        raise RuntimeError(f"the font did not load in the browser (loaded: {loaded})")
    return out
