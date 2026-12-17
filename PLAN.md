# comethoufont: plan and status

## Status (2026-12-17): Phases 0–5 built, v0.5.0

| Phase | What exists | Tag |
|---|---|---|
| 0 | Environment probe (`scripts/doctor.py`, run in a claude.ai sandbox), this plan | – |
| 1 | Fetch on demand (raw.githubusercontent.com, sha256-pinned), licence gate, Tier 0 ops, recipe v1, grid + single specimens, skill | v0.1.0 |
| 2 | Invariant checks with a damage test each, proofs (HarfBuzz + Skia), fontbakery (only checks worse than the base), diffenator2 (vs the base configured identically) | v0.2.0 |
| 5a | Tier 1 outline edits on upstream sources, every master (weight/contrast, width, x-height, spacing scale, corner rounding), fontmake in-session | v0.3.0 |
| 3 | Corpus: 1,837 Google Fonts families measured (9 features), robust z-scores, distance from a 40-family pool, brief → directions ranker | v0.4.0 |
| 4 | `rebuild` (byte-identical for the same tool version), `package` (woff2 by unicode-range, metric-matched fallback, DTCG tokens), `browser-proof` | v0.4.0 |
| 5b | Tier 2 signature letters: `glyph.swap` (the designer's own alternates), `glyph.transplant` (donor font, matched per master, licence-checked, credited), approval-gated | v0.5.0 |

| 6 | Weight families by default (drawn axis, drawn statics, or a weight axis synthesized from one weight by measured stem, capped before counters close); italic companions (drawn italic or synthetic oblique); outline edits for ~730 corpus families via resolved upstream sources; pairing | v0.6.0 |

Worked example (`examples/warm70s`): brief "warm, a bit 70s, confident" → five directions across every
tier (grid artifact) → pasted pick → final specimen (artifact, downloads capability) → verified rebuild →
design-system package with both licences. 48 tests, 3 of them full fontmake builds.

### Where the build departed from this plan, and why

- **Order**: Tier 1 moved ahead of the corpus (after Phase 2). Tier 0 alone is "the base, configured";
  outline edits are what make a face its own, so they got the time first. The user agreed.
- **Downloads in artifacts**: the claude.ai frame blocks page-initiated downloads. The specimen uses the
  `downloads` capability when the page has it (declared on the published final specimen) and otherwise
  falls back to Copy buttons; the skill has the agent hand over files in chat.
- **Publishing specimens**: they are about 1 MB of embedded fonts, so they must be published from a file, never
  retyped. Whether a claude.ai chat can publish a file as an artifact is unverified; the fallback is the
  HTML file itself.
- **Install**: `pip install git+https://…@tag` (codeload, used by archive URLs, is blocked in the sandbox).
- **Terminal style** (cut-list item 2) was replaced by a measurable proxy, **sharp corners per letter**.
  Without it the ranker put an angular techno face first for "warm".
- **Size budget** is enforced with an actionable error; the automatic degradation ladder was not built.
- **diffenator2** runs on the default instance only (all instances take ~2 min).
- **Source repairs** were needed before outline edits: glyphsLib's eraseOpenCorners pre-filter is run on
  the designer's geometry, and component names that differ between masters are unified the way the
  variable-font build already treats them (Fraunces sources ship such a mismatch).
- **Contour checks** pair contours by position and size (not index), after real cases where index and
  size pairing both gave false alarms (accent vs counter, concentric rings).

### Known limits

- Outline edits need upstream sources: ~730 corpus families (sample-verified 22/24 build unmodified).
  Families shipping only drawn statics take settings recipes per weight, or synthesis from sources.
- No per-weight source set in the corpus turned out to be interpolation-compatible (0/55), so the
  "combine drawn per-weight sources" path exists but currently never applies.
- The corpus is Google Fonts only. Upstream licences are confirmed at build time, by fetching.
- The full chat flow has not yet been run in a real claude.ai conversation; each step has been run here.

---

# Original Phase 0 plan

Vibe brief in, distinctive custom typeface out, made by modifying open-licensed fonts.
This document covers environment checks, architecture, recipe schema, specimen design,
measurement methods, licensing, risks, and what gets cut first. **Stop point: review
before Phase 1.**

Working names: repo `comethoufont`, Python package `comethoufont`, CLI `comethoufont`.

---

## 1. Environment check results

Run locally on 2026-12-17 (macOS arm64, Python 3.12 venv via uv), then **in a claude.ai
sandbox the same day** with `scripts/doctor.py` (stdlib only).

**claude.ai sandbox results:** Linux x86_64, glibc 2.39, **Python 3.13**, **2 CPUs**, 64 GB free in tmp.

| Host or tool | Sandbox result | Consequence |
|---|---|---|
| pypi.org, files.pythonhosted.org | ✅ | Wheels for every native dep exist for cp313 manylinux: fontTools, uharfbuzz, skia-python, skia-pathops, freetype-py, fontmake. |
| raw.githubusercontent.com | ✅ | Main font fetch path, as planned. |
| release-assets.githubusercontent.com | ✅ (unexpected) | Usable, but not relied on. |
| **codeload.github.com** | ❌ **403** | **`pip install …/archive/….zip` will fail.** Install through git instead. |
| github.com over plain HTTPS | 403 for a page GET | But **`git clone` over HTTPS works** (partial clone, 1.1 s). The proxy seems to allow git traffic and block web pages. |
| api.github.com | ❌ 403 | Confirms: never use the API at session time. |
| Headless browser | ✅ **google-chrome + Playwright importable** | Browser proofs are **available** in the sandbox. Still optional (other users' sandboxes may differ), but the specimen can be screenshot-tested in-session. |

Allowlists may differ per user or organization, so `comethoufont doctor` stays the first
skill step, and every fetch path has a fallback.

| Assumption | Result | Consequence |
|---|---|---|
| Whole stack installs from PyPI wheels | ✅ fontTools 4.69.1, fontmake 3.12.2, ufoLib2, uharfbuzz 0.57, skia-python 144.1, skia-pathops, freetype-py, fontbakery 1.1, diffenator2 0.5.1: **14 s**, no compiler | Sandbox installs are cheap. Pin versions in `pyproject` and in every recipe. |
| Local Python 3.15 | Not tested; I used 3.12 deliberately | `requires-python = ">=3.10"`. CI on 3.11 and 3.12 (the likely sandbox versions). |
| google/fonts files at a pinned commit through `raw.githubusercontent.com` | ✅ 200, fast | Main fetch path for Tier 0. No API calls needed at session time. |
| `api.github.com` | ✅ reachable, but **unauthenticated limit is 60 requests/hour** | The session never depends on the API. The committed index stores exact file paths. |
| Release assets | ⚠️ `github.com/.../releases/download` **redirects to `release-assets.githubusercontent.com`**, a separate host | May be blocked in the sandbox. Avoid release assets. |
| Source tarballs (`codeload.github.com`) | ⚠️ works, but the Fraunces tarball was **over 200 MB** and still downloading when killed | Never fetch whole repos. |
| Partial clone: `git clone --depth 1 --filter=blob:none --sparse` plus sparse-checkout of just the sources | ✅ Bricolage: 2 s, 3.3 MB (one `.glyphs`). Fraunces Roman UFOs: 6 s, 51 MB | Fetch path for upstream sources (Tier 1/2). Needs `git` in the sandbox (doctor checks). The fallback is per-file raw fetches using a file list from the index. |
| fontmake build from upstream source | ✅ Bricolage `.glyphs` to variable TTF in **7 s** | Tier 1 is practical in a session. |
| Non-browser renderer | ✅ **uharfbuzz (shaping) + skia-python (anti-aliased raster)**: 2 proof sheets in 0.26 s, variations and hidden axes render correctly (`spikes/robotoflex_hidden_axes.png`) | Renderer choice, §6. |
| Pillow as renderer | ❌ Pillow wheels have **no libraqm**, so no HarfBuzz shaping (no kerning or ligatures) | Not used for text. Pillow is only for image composition and blur. |
| Hidden parametric axes | ✅ Google Fonts' Roboto Flex is named `[GRAD,opsz,slnt,wdth,wght]` but **still contains XOPQ, YOPQ, XTRA, YTUC, YTLC, YTAS, YTDE, YTFI**, flagged hidden | Tier 0 can unhide or pin parametric axes without going upstream. |
| fontTools subset of variable fonts | 🐞 Hit a reproducible `KeyError` in gvar subsetting (Commissioner, Recursive, Roboto Flex): the lazily loaded gvar is keyed by a glyph order that has already been pruned. Two workarounds verified on all 5 bases: **`font.ensureDecompiled()` before subsetting**, and **save and reload after `varLib.instancer`** | Built into `build.py`, with a regression test. Report upstream to fontTools. |
| Licence and RFN in Google Fonts' copies | ⚠️ **GF's `OFL.txt` can differ from upstream.** Source Serif 4: GF copy has no RFN; upstream `LICENSE.md` at the pinned commit has *"with Reserved Font Name 'Source'"* | Licence check reads **both** and takes the union of RFNs. §8. |
| Headless browser | Not present locally (Playwright CLI only, no module or browser) | Browser proofs stay an optional extra. |
| Python CA store | uv's Python had no CA bundle (certifi worked) | Fetch layer uses `certifi` explicitly. Doctor reports this case separately from "host blocked". |

Specimen-subset woff2 sizes (Latin core, about 230 code points), measured with `spikes/woff2_sizes.py`:

| Base (GF binary) | Axes | Full VF | Only `wght` free (300–800), others pinned | Static |
|---|---|---|---|---|
| Fraunces | 4 | 117 KB | 33 KB | 17 KB |
| Recursive | 5 | **398 KB** | 60 KB | 33 KB |
| Roboto Flex | 13 | 307 KB | 29 KB | 12 KB |
| Bricolage Grotesque | 3 | 146 KB | 43 KB | 23 KB |
| Commissioner | 4 | 92 KB | 36 KB | 17 KB |

---

## 2. Architecture in one paragraph

All logic lives in a pip-installable Python package. The agent drives it through a CLI
whose commands print JSON (for the agent) and write files (fonts, PNGs, specimen
HTML). The skill is procedure only. A **recipe** is the unit of truth: upstream
reference, pinned commit, sha256, ordered ops with parameters, and tool versions.
Every build is `recipe → bytes`, run in a fresh subprocess (this isolates fontTools
state and makes determinism testable). The specimen is a render of (recipe, built
fonts) and carries the recipe inside it, so a pasted specimen or recipe fully restores
a session.

Brief translation is split on purpose. **The LLM interprets the vibe** into target
parameter ranges, with reasoning a human can correct. **Scripts do the numbers**:
ranking the corpus against those ranges, distance from the common pool, and all checks.

---

## 3. Repo layout

```
comethoufont/
  pyproject.toml              # deps pinned with ~=; extras: [browser] (playwright), [qa] (fontbakery, diffenator2)
  README.md  LICENSE          # code under Apache-2.0; fonts keep their own licences
  PLAN.md
  scripts/doctor.py           # stdlib-only environment probe (also `comethoufont doctor`)
  spikes/                     # Phase 0 prototypes, removed once replaced
  src/comethoufont/
    cli.py                    # entry point; every command has --json
    doctor.py
    fetch/                    # gf.py (raw at commit), upstream.py (partial clone), cache.py (content-addressed, sha256)
    license/                  # policy.py (allowlist), rfn.py (GF + upstream + name table, union)
    recipe/                   # schema.json, model.py (dataclasses), io.py (embed/extract from HTML)
    ops/
      tier0/                  # axes.py, features.py, spacing.py, vmetrics.py, names.py, subset.py
      tier1/                  # (Phase 5) proportions.py, terminals.py, corners.py, contrast.py
      tier2/                  # (Phase 5) glyph swap/redraw, behind a human checkpoint
      registry.py             # op name -> pure function(font, **params) -> font, plus param schema
    build.py                  # apply recipe -> TTFont(s); subprocess isolation; SOURCE_DATE_EPOCH
    proof/                    # render.py (hb + skia), sheets.py (spacing, paragraphs, blur, waterfall)
    measure/                  # geometry.py (outline ray casts), metrics.py (feature vector per instance)
    checks/                   # invariants.py, fontbakery.py, diff.py (diffenator2), gates.py
    specimen/                 # build.py, template.html, specimen.js, specimen.css (inlined at build time)
    corpus/                   # index.py (load), pool.py, distance.py, rank.py
    brief/                    # vocabulary.yaml (descriptor -> parameter tendencies), directions.py
    ds/                       # (Phase 4) css.py (@font-face + fallback overrides), tokens.py, vmetrics_ui.py
    data/
      corpus.jsonl            # one row per family (committed; built by factory/)
      pool.txt                # common-pool family list
      bases_phase1.json       # the 5 hand-picked Phase 1 bases with exact paths and commits
  factory/                    # offline corpus builder (not shipped in the wheel)
  skill/comethoufont/
    SKILL.md                  # procedure, checkpoints, resume
    glossary.md
    gates.md                  # which checks gate which steps
  tests/
    goldens/                  # measured values for known fonts
    test_ops_tier0.py  test_build_determinism.py  test_subset_gvar_regression.py  ...
```

Install in the sandbox, as the skill's first step (codeload is blocked there; git works):
`pip install "comethoufont @ git+https://github.com/cam5/comethoufont@v0.1.0"`.
The repo is public (done 2026-12-17). Fallback if git is blocked somewhere: publish to PyPI.

---

## 4. Recipe schema (v1)

JSON. It is embedded in the specimen as `<script type="application/json" id="cmtf-recipe">`
and can be written as `*.recipe.json`.

```json
{
  "schema": "comethoufont.recipe/1",
  "id": "marigold-2026-12-17-a3f9",
  "name": { "family": "Marigold", "style_map": "auto" },
  "base": {
    "family": "Fraunces",
    "license": { "id": "OFL-1.1", "rfn": [], "copyright": "Copyright 2018 The Fraunces Project Authors (https://github.com/undercasetype/Fraunces)" },
    "source": {
      "kind": "gf-binary",
      "repo": "google/fonts",
      "commit": "214da10a99e5a6d390cb7465c4bd217f4d3f41ce",
      "path": "ofl/fraunces/Fraunces[SOFT,WONK,opsz,wght].ttf",
      "sha256": "…"
    },
    "upstream": { "repo": "undercasetype/Fraunces", "commit": "d6d385783609ceb11ac0f220f3abd9f1631c8a36" }
  },
  "ops": [
    { "op": "axes.limit",       "v": 1, "args": { "opsz": 36, "SOFT": [50, 100, 100], "WONK": 1, "wght": [300, 400, 800] } },
    { "op": "features.default", "v": 1, "args": { "features": ["ss01"] } },
    { "op": "spacing.track",    "v": 1, "args": { "units_per_1000": 12 } },
    { "op": "vmetrics.set",     "v": 1, "args": { "preset": "ui-centered", "line_gap": 0 } },
    { "op": "names.rename",     "v": 1, "args": { "family": "Marigold" } }
  ],
  "outputs": { "subset": "latin-core", "formats": ["woff2", "ttf"], "variable": true },
  "tool": { "comethoufont": "0.1.0", "fonttools": "4.69.1", "fontmake": null, "git": "…" },
  "result": { "outline_hash": "…", "built_at_epoch": 0 },
  "history": [ { "step": "grid", "picked": "B", "settings": "wght=520 opsz=36 SOFT=80 track=+8" } ]
}
```

Rules:
- Ops are pure, versioned (`v`), and validated against a per-op JSON schema. Unknown op or version means a hard error, never a guess.
- `source.kind` is `gf-binary` (Tier 0 only) or `upstream-source` (`.glyphs`, `.designspace` or UFO built with fontmake; needed for Tier 1/2). Tier 1 ops are rejected on a `gf-binary` base.
- `names.rename` is mandatory and always last. The build fails if any name-table string contains the base family name or an RFN (§8).
- Determinism: fixed `SOURCE_DATE_EPOCH`, fixed `head.created`/`modified`, pinned tool versions. The test is the **outline + tables hash**, not file bytes, because woff2 encoders can differ; the file hash is also recorded.
- `history` is informational and never used by the build.

---

## 5. Specimen design and size budget

One self-contained HTML file: vanilla JS, inline CSS, fonts as base64 woff2 `@font-face`
data URIs, no network requests, no browser storage (all state in memory).

**Grid mode** (3–5 candidates, plus the upstream base, plus one common-pool reference,
default Inter):
- Columns or rows of the same text in each font. Shared controls: text, size,
  line-height, and a toggle between "same text everywhere" and "per-font".
- Per candidate: sliders only for axes the candidate still exposes (ranges from its
  recipe), a features toggle, tracking. A "why" caption gives the direction's reasoning
  in one line.
- **Copy settings**: produces a short block:
  ```
  cmtf/1 pick=B
  B wght=520 opsz=36 SOFT=80 track=+8 size=18
  C wght=610
  note: B but warmer
  ```
  The block also shows in a selectable `<textarea>`, because `navigator.clipboard` may be
  blocked in the artifact iframe (risk §10.2).

**Single mode** (refined or final): type tester (editable), size ladder 10–96, spacing
strings (`nnonn oonoo HHOHH nnInn OOIOO`, plus `0123456789` as tabular and
proportional), paragraph at 3 sizes, numerals, **in-context panel** (heading, button,
input, card, dense table, small label; replaced by the person's tokens or CSS when
given), attribution and licence, recipe viewer, downloads.

**Downloads**: `Blob` plus `<a download>`, with a fallback of base64 in a textarea plus a
CLI one-liner, because sandboxed iframes may block downloads (risk §10.2). The grid
offers only recipe downloads. The final specimen offers font files.

**Size budget (enforced: `specimen build` fails over budget)**
| | Fonts (raw woff2) | HTML total (base64 ×1.34 + about 60 KB page) |
|---|---|---|
| Grid, 5 candidates + base + ref | ≤ 1.0 MB | **≤ 1.5 MB** |
| Single/final | ≤ 1.4 MB (full-coverage font, embedded once, used for display **and** download) | **≤ 2.0 MB** |

When over budget, degrade in this order: reference font to static → base to a 2-axis
instance → candidate's specimen copy limited to axes with sliders → subset to ASCII plus
punctuation. The **recipe is never changed** to fit the page. The specimen header states
what was degraded.

---

## 6. Agent-side proofs: renderer choice

**uharfbuzz + skia-python**. HarfBuzz gives real shaping (kerning, GSUB features,
variations including hidden axes). Skia gives anti-aliased raster and blur from one
library. Both are wheels that skia-python already pulls in through diffenator2, so this
adds no new dependency. diffenator2's `blackrenderer` uses the same pair, which keeps
our proofs consistent with diff renders. **Fallback** behind the same interface:
uharfbuzz positions + freetype-py rasterization + Pillow, if skia-python's 36 MB wheel is
ever unavailable.

Proof sheets (always real text): spacing strings; paragraph at 12, 16 and 24 px
equivalents; **blurred paragraph** (Gaussian, σ about 0.35 × stem) for texture and
colour; waterfall; candidate-vs-base strip. Images go to the agent for **texture, rhythm
and character only**. Every fine-detail claim comes from §7.

---

## 7. Measurement method per metric

All values come from the default instance plus each recipe-pinned instance, normalized
by cap height (or UPM where noted). Geometry is exact outline math: fontTools pens plus
`bezierTools` line/curve intersections ("ray casts"). Only aperture uses a
high-resolution raster (2048 px/em), as a field computation, not vision.

| Metric | Method | Validation |
|---|---|---|
| x-height / cap height | bbox yMax of `x` / of `H` (ignores OS/2 values, which are often wrong) | Compare with `OS/2.sxHeight`/`sCapHeight` where set; expect within 1%. Goldens: Fraunces, Roboto Flex, Inter |
| Stem weight | Horizontal ray at y = xh/2 through `n` gives the left stem width; cross-check with `l` at cap/2 | Increases monotonically along `wght` for all 5 bases. Matches Roboto Flex `XOPQ` axis values (it *is* the stem parameter) within 2 units |
| Contrast | `o`: thick = horizontal ray at the bowl's mid-height; thin = vertical ray at bowl centre; ratio thin/thick | Ordering test: Inter > Fraunces 9pt > Playfair > Bodoni Moda; Roboto Flex `YOPQ`/`XOPQ` agree |
| Width | Mean lowercase advance, English letter-frequency weighted, divided by cap height; also `o` and `H` advance | Monotonic along `wdth`; Roboto Flex `XTRA` correlates |
| Aperture (c, e, a, s) | Raster the glyph; flood from the counter seed; share of rays from the counter centroid that escape to the bbox edge without hitting ink, averaged over the four letters | Ordering on labelled extremes: Arimo (closed) < Inter < Source Sans 3 < Fira Sans (open). Spearman ≥ 0.8 on a 20-font labelled set |
| Ascender / descender | bbox yMax of `d`, `h`, `l` (median); yMin of `p`, `q`, `g`; over cap height | Goldens |
| Spacing tightness | (LSB + RSB of `n`) ÷ inner counter width of `n` (ray at xh/2); same for `o` | Monotonic with `spacing.track`; known tight vs loose pairs |
| Terminal style | Classify end segments of `c`, `a`, `r`, `f`, `y` by cut angle and curvature into flat-h, flat-v, angled, rounded, ball | Hand-labelled 40 families. **Ship only if ≥ 80% accurate; otherwise report "unknown"** (cut candidate, §12) |
| Axes, features, ss | `fvar` (including hidden flag), `STAT`, `GSUB` feature tags, `ss`/`cv` UI names from `name` | Exact |
| Distance from pool | z-scored feature vector (weights in `pool.py`), min Euclidean distance to any pool family's named instances | Pool fonts score 0. Sanity check: Inter-like grotesques score low, Fraunces/Recursive high |

---

## 8. Licensing policy (hard gate)

- **Allowlist**: OFL-1.1, Apache-2.0, UFL-1.0 (attribution kept). Anything else, missing or ambiguous means **refuse**, and say why.
- **Licence is the stricter of**: GF `METADATA.pb` license + GF `OFL.txt`, **and** the upstream repo's licence file at the pinned commit, **and** name ID 13/14 plus copyright (ID 0) in the binary. If they disagree on licence type, refuse.
- **RFN** = union of every `Reserved Font Name` phrase found in all three. The new family name is then checked case-insensitively against all RFNs **and** the base family name. Stricter than OFL requires, simpler to enforce: no output name contains any of them.
- **names.rename** rewrites IDs 1, 2, 3, 4, 6, 16, 17, 21, 22, 25 and STAT/fvar instance names; it keeps ID 0 (copyright, with a line added for the modifier) and IDs 13/14 (licence) unchanged. No relicensing.
- Every output carries `OFL.txt` (or the licence text): downloads zip, design-system package, and the specimen page (rendered and in the recipe).
- This is enforced in `build.py`, not only the skill. A recipe that fails the licence check cannot produce bytes.

---

## 9. Skill outline (SKILL.md)

1. **Setup**: `pip install …`; `comethoufont doctor --json`. Stop and report if hosts or wheels fail.
2. **Brief**: restate the vibe in typographic terms (glossary words), with an editable target table. *Checkpoint: the person corrects or OKs.*
3. **Directions**: `comethoufont directions targets.json` gives 3–5 bases + intended Tier 0 changes + why + distance from pool.
4. **Grid**: build candidates → proofs (agent looks at texture) → `invariants` gate → grid specimen → publish artifact. *Checkpoint: person pastes settings.*
5. **Refine**: parse the pasted block → update the recipe → single-mode specimen. Repeat.
6. **Optional Tier 1**, then **optional Tier 2**, each behind an explicit "want to go further?" checkpoint. Tier 2 always shows a before/after proof and waits.
7. **Final checks**: fontbakery (curated profile) + diffenator2 vs base + licence gate → final specimen with downloads.
8. **Resume**: if the person pastes a recipe or specimen, run `comethoufont recipe extract` → rebuild → continue from the recorded step.
- **Stop and ask when**: the licence is unclear; a check fails twice; the brief maps to fewer than 3 viable bases; the size budget can't be met without changing the recipe; before any Tier 2 change.

---

## 10. Risks

1. **Sandbox network allowlist**: verified for one account (§1). It may differ for other users or orgs, and may change. If raw is blocked, the fallback is shipping the 5 Phase 1 bases as a separate PyPI data package (fonts are OFL, so redistribution is allowed with the licence). If git is blocked, install from PyPI.
11. **2 CPUs in the sandbox**: fontmake and fontbakery runs are slower than locally. Time-box them and run Tier 1 builds one master set at a time.
2. **Artifact iframe restrictions**: clipboard write and `download` may be blocked. Fallbacks are designed in (textarea, base64, CLI line). **First Phase 1 task: publish a 1 KB test artifact** and check both.
3. **fontTools gvar subset bug** (above): worked around, regression-tested, report upstream.
4. **Upstream sources differ from GF binaries**: gftools post-processing changes hidden axes, STAT and names. A Tier 1 build from source is not byte-comparable to the GF binary. The diffenator2 baseline is **our own build of the unmodified source**, not the GF file.
5. **Messy upstream repos**: multiple or legacy sources (Commissioner has 5 `.glyphs` files, 9–11 MB each), truncated tree listings (Recursive, Roboto Flex). The factory records the exact source path used by GF's `config.yaml` per family. No guessing at session time.
6. **Rebuild determinism** across tool versions: pin versions in the recipe; `rebuild` warns on mismatch and compares outline hashes.
7. **Size budget** with heavy VFs (Recursive at 398 KB): handled by the degradation ladder, but grids of 5 heavy VFs will show reduced axes.
8. **Measurement robustness**: terminals and aperture are the soft spots. Gated by accuracy thresholds.
9. **fontbakery runtime and noise**: run a curated check list (outlines, names, metrics, licence, interpolation), not the full GF profile, in-session; the full profile in CI.
10. **Python version drift**: the sandbox may move to 3.13 or newer. Native deps are abi3 or have wide wheel coverage today; CI matrix catches breakage.

---

## 11. Open questions for you

1. ~~Run the probe in claude.ai~~: done, results in §1.
2. ~~Repo visibility~~: made public.
3. ~~Phase 1 bases~~: approved as proposed: Fraunces, Recursive, Roboto Flex, Bricolage Grotesque, Commissioner (no serif swap).
4. ~~Common-pool reference font~~: Inter, approved.

---

## 12. What I'd cut first (in order)

1. Tier 2 (signature glyphs): keep the op interface, ship no ops.
2. Terminal-style classification: report "unknown", lean on proofs.
3. In-session diffenator2: keep in CI and Claude Code only.
4. Browser (Playwright) proofs (Chrome is available in the sandbox, so this is cheaper to keep than expected).
5. Real-token in-context panel in the claude.ai half (generic components only); keep it for the Claude Code half.
6. Tuned pool-distance weights (equal weights).
7. Static-font fallback in the design-system package (variable only).

---

## Phase plan (unchanged from brief; each ends with a short report + specimen)

- **Phase 1**: artifact iframe test → fetch (GF raw) + licence read → Tier 0 ops (axes.limit/unhide, features.default, spacing.track, vmetrics.set, names.rename, subset) → recipe → grid + single specimen, on the 5 bases.
- **Phase 2**: invariants, proofs, fontbakery/diffenator2, licence enforcement as a build gate.
- **Phase 3**: factory → `corpus.jsonl` (GF repo offline), measurements + goldens, pool distance, `directions`.
- **Phase 4**: `rebuild` from recipe or specimen, woff2/VF output, `@font-face` + fallback overrides, UI vertical metrics, tokens.
- **Phase 5**: upstream-source path (partial clone + fontmake) → Tier 1 → Tier 2.
