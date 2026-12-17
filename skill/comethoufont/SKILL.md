---
name: comethoufont
description: Design a distinctive custom typeface from a vibe brief ("warm, a bit 70s, confident") by modifying open-licensed fonts (OFL/Apache), in a chat. Shows candidates in an interactive HTML specimen, iterates from the person's picks, and ends with a final specimen, font files and a rebuild recipe. Use when someone wants a custom or "less generic" font for a brand, product or design system, wants to tune a typeface's character, or pastes a comethoufont recipe, specimen or "cmtf/1" settings block.
---

# comethoufont: vibe brief to custom typeface

The person chooses by reacting, not by specifying. You translate their words into typographic
terms, propose directions, build candidates, and show them in a specimen. They pick, slide and
note, then paste a settings block back. All real work happens in the `comethoufont` CLI. Every
command prints JSON.

Principles:
- **A font is a recipe**: upstream font at a pinned commit plus ordered, parameterised ops. Files are build output.
- **Numbers over eyes**: anything measurable (widths, metrics, names, licences) comes from the CLI. Look at proof images only for texture, rhythm and character, and only with real text.
- **Licences are a hard gate**: the build refuses anything unclear. Never work around it.

## 0. Setup (every session)

```bash
pip install -q "comethoufont @ git+https://github.com/cam5/comethoufont@v0.6.0"
comethoufont doctor
```
If `ok` is false, report which check failed and stop. Fonts download on demand from
raw.githubusercontent.com; nothing is bundled.

## 1. Brief → typographic terms  (checkpoint)

Restate the brief as 4–6 targets in glossary words (see `glossary.md`). For example, "warm, 70s,
confident" becomes:

| Quality | Target | Why |
|---|---|---|
| Terminals | soft, rounded, maybe ball | warmth; 70s display type |
| x-height | tall | 70s grotesques and soft serifs |
| Spacing | tight at display sizes | confident, punchy |
| Weight | medium to heavy default | confidence |
| Contrast | low to medium | friendly, not formal |

Ask: "Does this match what you mean? Change anything." Don't build before they answer, unless
they said "just go".

## 2. Directions

Turn the agreed targets into a search of the whole corpus (every Latin family in Google Fonts,
measured: x-height, weight, contrast, width, aperture, ascenders, descenders, spacing):

```bash
comethoufont directions --words warm,70s,confident --n 6
comethoufont directions --targets '{"xh_cap":1.4,"spacing":-1,"contrast":0.4,"stem":0.8}' --category SERIF,DISPLAY
```
Targets are z-scores (+1 = one standard deviation above the corpus; `contrast` + = more monoline).
`--words` sums starting targets from the vocabulary; adjust them with `--targets` to match what
the person agreed in step 1, and say what you changed. Each result has a fit per feature, a
plain-language `about`, its distance from the common pool, available axes, stylistic sets, and
whether it supports outline edits (`tier1`). `levers` suggests which ops push each word further.

Pick **3–5 directions on different bases**: usually the best fits, plus one wildcard that is far
from the pool. Explain each in one line of typographic terms. Any corpus family works as a base
(`comethoufont new <key> …`); the build confirms its licence upstream and refuses if it can't.
`comethoufont measure <font or recipe>` gives the same numbers for anything you build, including
how far a candidate ends up from the pool after its recipe.

**Every direction is a weight family** (Regular to Bold at least; the build refuses less). Each
result says how it gets its weights (`weights.plan`):
- `axis`: the base has a weight axis. Keep `wght` as a **range** in `axes.limit`, never a single value.
- `statics`: the family ships drawn static weights (Lato: Thin to Black). `new` pins them all and the build applies the same recipe to each, delivering a family of static fonts. Settings ops only; asking for outline edits switches the plan to `synthesize`.
- `sources`: the family's separately drawn weights are interpolation-compatible; `new` builds them from sources into one variable font.
- `synthesize`: the base ships one weight. `new` adds `axes.synthesize_weight`, which places the face on the weight axis by its measured stem and makes lighter and heavier masters by point-preserving emboldening, stopping before counters close. The axis ends say what was actually reached (for example 300–740). Tell the person plainly: "weights made from its one drawn weight". Look at the light and heavy ends in a proof (`comethoufont proof … --var wght=<min>` and `<max>`) before showing it.

Only if the person asks for a single weight: `comethoufont new … --single-weight`.

For each direction, write a recipe:

```bash
comethoufont new fraunces "Amberlow" -o A.recipe.json --why "One line in typographic terms" \
  --op '{"op":"axes.limit","args":{"limits":{"opsz":72,"SOFT":[60,100,100],"WONK":1,"wght":[300,600,900]}}}' \
  --op '{"op":"spacing.track","args":{"units_per_1000":-8}}' \
  --op '{"op":"vmetrics.set","args":{"preset":"ui-centered","center":"mid"}}'
```
`comethoufont ops` documents every op. Tier 0 ops (no outline edits):
- `axes.limit`: per axis, a number pins it, `[min,max]` narrows it, `[min,default,max]` narrows it and sets the default. Works on hidden parametric axes (Roboto Flex XTRA, YTLC…). Keep at most 2–3 axes free per candidate; the rest give character when pinned. Set `wght` defaults explicitly, because some bases default to 800–900.
- `axes.unhide`: expose hidden axes to apps.
- `features.default`: bake stylistic sets or alternates (`ss01`, `cv05`, `onum`…) in as the default.
- `spacing.track`: tracking in 1/1000 em, baked in.
- `vmetrics.set`: `ui-centered` puts cap height, x-height or their mean in the middle of the line box, so text centres in buttons.
- `names.rename`: added automatically. **Name rules**: a new coined word, never the base's name or any part of it, never a Reserved Font Name, and not the name of an existing typeface you know of.

## 3. Candidate grid  (checkpoint)

```bash
comethoufont grid A.recipe.json B.recipe.json C.recipe.json --brief "<their words>" \
  --sample "<a line in their voice>" --build-dir build -o grid.html
```
`grid` runs the invariant checks on every candidate and refuses to build the page if one fails
(fix the recipe; `--force` only if you can say why the failure is acceptable). It also writes
proofs: `build/compare.png` (all candidates, same text) and `build/<Family>/proof.png` (spacing
strings, three paragraph sizes, blurred paragraph). **Look at them before showing anything**: for
texture, rhythm, character, and whether two candidates are too alike. If one is, change its
recipe and rebuild. Never judge widths, weights or spacing by eye; `comethoufont check` gives
the numbers.

**Publish `grid.html` as an artifact from the file.** Never retype its contents: it is about 1 MB
of embedded fonts. Use a publish-from-file tool if you have one. Otherwise give the person the
HTML file to open in a browser. Then tell them: pick one, move sliders, add a note, press
**Copy settings**, and paste the block here.

## 4. Refine  (loop)

When they paste a block starting `cmtf/1`:
```bash
cat > pasted.txt   # their block, verbatim
comethoufont settings grid.html pasted.txt -o refined.recipe.json   # add --pick X if no pick
comethoufont specimen refined.recipe.json --sample "<their line>" --build-dir build -o specimen.html
```
Their axis values become the new defaults (ranges kept); tracking and features are baked in. Read
their note and make the change it asks for in the recipe yourself (for example "less wobbly" →
lower `SOFT`/`WONK`), then rebuild. Publish the single specimen the same way. Repeat until they're
happy. Add `--pin` when they want axes other than weight fixed.

### Pairing

Once a direction is picked, offer a companion: a text face for a display pick, or a heading face for a text pick.
```bash
comethoufont pair <key | recipe | font> --role text      # or --role display
comethoufont specimen final.recipe.json --pair <key> -o final.html   # adds a pairing section
```
Companions are ranked by matching x-height and width (so they sit together), contrasting genre, role
fit (open aperture and real weights for text), and distance from the pool. Say why in one line
("matches its x-height; a humanist sans under a soft serif"). The companion is shown unmodified; if
the person keeps it, give it a recipe too (rename, metrics) so it isn't a pool font with a new name tag.

### Italics

Add a companion italic to refined and final recipes (`comethoufont new … --italic-companion auto`,
or set `"outputs": {"italic": "auto"}`). It's built with the same recipe:
- the base's drawn italic when it has one (from its italic sources if the recipe edits outlines);
- otherwise a **synthetic oblique** (10°) from the upright sources. Say so; a drawn italic is always better.
Signature-letter (Tier 2) changes aren't applied to the italic. The specimen gets an Italic toggle and
section; downloads and `package` include it. Skip italics in the first grid to keep it fast.

## 4b. Outline edits (Tier 1)  (checkpoint: ask "want to go further than settings?")

Tier 0 picks settings inside a font's design space; a type person would still recognise the base.
Tier 1 changes the **outlines** in the upstream sources (every master), then compiles them with
fontmake. That's what makes the result its own face. Bases with `"tier1": true` in
`comethoufont directions` results support it: about 730 corpus families whose upstream sources were
found (plus Fraunces, Bricolage Grotesque, Commissioner).

```bash
pip install -q "comethoufont[sources] @ git+https://github.com/cam5/comethoufont@v0.6.0"   # adds fontmake
```
Outline ops go **before** Tier 0 ops, and `outline.round_corners` goes **last** among them:
- `outline.weight {x, y}`: stems (x) and horizontals (y), as fractions of the master's own stroke. `y>0` lowers contrast (friendlier, sturdier); `y<0` raises it. Range −0.5..0.8.
- `outline.width {factor}`: condense or extend while keeping stem weight. 0.7..1.35.
- `outline.xheight {factor}`: taller or shorter lowercase; ascenders keep their tops, accents follow. 0.85..1.25.
- `spacing.scale {factor}`: proportional re-spacing (sidebearings and kerning). 0.5..1.6.
- `outline.round_corners {radius, which}`: soft corners and terminals; radius in 1/1000 em (2..120); `which` all, convex or concave.

A build takes 15–60 s (fontmake, every master). `check` compares the font with the **unmodified
sources built the same way**. Look closely at `shape_drift`: a letter that changed much more than
the others is usually a bug, not a style. Always look at a proof at display size
(`comethoufont proof … --var wght=700`) before showing a Tier 1 candidate.

## 4c. Signature letters (Tier 2)  (always a checkpoint)

A few letters carry a face's personality: a, g, R, Q, t, y, the figures. Tier 2 changes those:
- `glyph.swap {"map": {"g": "g.alt"}}`: make an alternate the designer already drew the default, as outlines in every master (accented forms follow). Find alternates with `comethoufont bases --axes` (features) or by asking the build log for glyph names.
- `glyph.transplant {"donor": "jost", "glyphs": {"a": "a.alt"}}`: bring letters from another open font. Per master they're scaled to the x-height, cap or figure height, matched to stem and stroke, and spaced with the target's own sidebearings. The donor passes the licence gate, must have the same licence as the base, and its copyright and licence travel with the font. Pick donors whose letter is the shape you want (`comethoufont directions --targets ...` to search; look at the proof).

Both refuse to build without `"approved": true`. The protocol:
1. Write the recipe **without** the flag and a copy **with** it, then show `comethoufont compare base.recipe.json tier2.recipe.json` at display size with words full of the letter ("garage agate àáâ").
2. Describe the change in one line ("single-storey a, from Jost, matched to your weight").
3. Only after the person says yes, keep the flagged recipe. Never set the flag yourself without that yes, and never for letters they didn't approve.

Tier 2 ops go before Tier 1 ops, so later outline ops (and corner rounding last) treat the new letters
like the rest. `check` reports intended letters separately; anything else that drifts is a bug.

## 5. Final checks, then deliver

```bash
pip install -q "comethoufont[qa] @ git+https://github.com/cam5/comethoufont@v0.6.0"   # once
comethoufont check final.recipe.json --fontbakery --diff -o build/checks
```
- `fail` blocks delivery. `fontbakery` reports only checks that are **worse than the base**; upstream issues are listed as inherited and don't block.
- `warn`: tell the person in one line what it means (for example "math signs have uneven widths at this width setting").
- `--diff` writes a diffenator2 report comparing the font with the base configured the same way. It shows exactly what the recipe changed.


- Final specimen (from the file): type tester, ladder, spacing, paragraphs, numerals, UI in context, recipe, licence. Its download button only works where the page's `downloads` capability is available.
- Also hand over the files from `build/<Family>/`: `.ttf`, `.woff2`, `OFL.txt`, `.recipe.json`. In claude.ai, copy them to the outputs folder.
- Say what they can do: use the fonts; the OFL licence and copyright must travel with them; the name is theirs; the recipe rebuilds the font anywhere (`comethoufont build`).

## 6. Into a design system (Claude Code, in the person's repo)

Starting point: the final specimen HTML or its recipe, pasted or saved in the repo.

```bash
pip install "comethoufont @ git+https://github.com/cam5/comethoufont@v0.6.0"
comethoufont rebuild specimen.html --pick A -o build/font        # verified against the recorded hash
comethoufont package specimen.html --pick A -o src/fonts/<family> \
  --tokens path/to/design-tokens.json                             # reads its weight and size scales
comethoufont browser-proof src/fonts/<family> --css src/styles/global.css --html snippet.html -o proof.png
```
- **rebuild** says `identical` when the tool version matches the recording. If not, it says which versions differ. Install the recorded version for byte-identical files, or accept the new build after `check`.
- **package** writes woff2 split by `unicode-range` (Latin core, Latin extended), `font.css` with a metric-matched fallback face (size-adjust plus ascent, descent and line-gap overrides, to minimise layout shift), DTCG `tokens.json` and `tokens.css` (weights clamped to the font's range and reported; sizes with optical size when the font has opsz), `OFL.txt`, the recipe and a README. Read `capCenterOffsetEm`: 0 means capitals centre in controls of any height. If it isn't near 0 and the system centres text in buttons, add `vmetrics.set ui-centered` to the recipe and rebuild.
- Wire it in the way the repo already loads fonts (CSS import, framework font loader, token pipeline). Never hand-edit the generated files; change the recipe and repackage.
- **browser-proof** (needs Playwright) shows the font inside the repo's real CSS. Use the repo's own components as `--html` when you can.
- Commit the recipe next to the fonts. It's the source of truth.

## Resume

- Pasted **recipe JSON**: save it, then `comethoufont specimen it.recipe.json -o specimen.html`.
- **Specimen HTML** file: `comethoufont extract specimen.html -o recipes/`, then continue.
- Pasted **settings block** with no specimen in this session: ask for the specimen or recipes. The block alone is not enough.

## Stop and ask when

- The build reports a licence problem. Never retry with a workaround; offer other bases.
- A build fails twice on the same op.
- Fewer than 3 bases fit the brief. Say which constraint is too tight.
- A specimen is over budget. Narrow axes or use fewer candidates; never drop licence text.
- Before any Tier 2 change: show the proof and get a yes (see 4c).

## Gates (what must pass before each step)

| Before | Gate |
|---|---|
| Building anything | `doctor.ok` |
| Every build | licence check (GF copy + upstream + name table agree; allowlisted; RFN-free name) runs inside the build |
| Showing a grid | each candidate builds and passes invariants (stems, overshoot, sidebearings, contours, extrema, composites, kerning collisions, vertical metrics, variation corners, shape drift, names); you looked at the proofs |
| Delivering | `check --fontbakery` has no `fail`; specimen within budget; licence and attribution present (the builder enforces this) |
