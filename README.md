# comethoufont

Vibe brief in, distinctive custom typeface out: built by **modifying open-licensed fonts**
(OFL / Apache), tuned to one design system, delivered as an interactive HTML specimen
that carries its own rebuild recipe.

Status: corpus of 1,837 measured Google Fonts families with brief-to-direction ranking and
distance from the common pool; Tier 0 (settings) and Tier 1 (outline edits on upstream sources);
Tier 2 signature letters (swap, transplant; approval-gated); recipes, specimens, invariant checks,
proofs, fontbakery/diffenator2; rebuild and design-system packaging (woff2 by unicode-range,
metric-matched fallback, DTCG tokens). See the status table in [PLAN.md](PLAN.md). See [PLAN.md](PLAN.md).

```bash
pip install "comethoufont @ git+https://github.com/cam5/comethoufont@v0.5.0"
comethoufont doctor
comethoufont directions --words warm,70s,confident
comethoufont new fraunces "Amberlow" -o A.recipe.json --op '{"op":"axes.limit","args":{"limits":{"SOFT":100,"wght":[300,600,900]}}}'
comethoufont grid A.recipe.json B.recipe.json C.recipe.json --brief "warm, a bit 70s" -o grid.html
```

The agent skill is in [skill/comethoufont/SKILL.md](skill/comethoufont/SKILL.md). A worked example
(brief "warm, a bit 70s, confident": four recipes, a pasted settings block, the refined recipe) is in
[examples/warm70s](examples/warm70s).

- `scripts/doctor.py`: stdlib-only environment probe (run it in a claude.ai sandbox and paste the output back)
- `spikes/`: Phase 0 prototypes (HarfBuzz + Skia text renderer, woff2 size measurement)

Code is Apache-2.0. Fonts produced by this tool keep their upstream licence (for example SIL OFL 1.1),
are renamed, and ship with that licence.
