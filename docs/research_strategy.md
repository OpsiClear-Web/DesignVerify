# Research Strategy and Completeness Proof Methodology

[Home](../README.md) · [Constitution](constitution.md) · [Design guide](guide.md) · [Authoring](authoring.md) · [Live summary](../views/constitution.md)

DesignVerify cannot prove completeness by adding ad-hoc checklists. It builds and audits its rule inventory using a **four-stage, primitive-first methodology** verified by Lean 4 and pure-Python completeness checks, with open interchange IR exports consumable by separately installed external engines.

## Stage 1 — Bottom-Up Primitive Decomposition

Every visual, auditory, temporal, typographic, or interactive interface is composed from **13 irreducible material primitives** defined in [graph/art_reference.yaml](../graph/art_reference.yaml):

| Primitive | Physical / Perceptual Domain | Canonical Reference Lineage |
| --- | --- | --- |
| `point` | 0D dot, mark, vertex, anchor, cursor, caret | Euclid *Elements*, Kandinsky *Point and Line to Plane*, Bertin |
| `line` | 1D stroke, hairline, edge, axis, spline, divider | Euclid, Trajan epigraphy, Kandinsky, Bertin, Tufte |
| `plane` | 2D surface, canvas, panel, page, inset, safe-area | Renaissance picture plane, Mondrian/De Stijl, CSS Box/Paged Media |
| `shape` | 2D contour, glyph outline, icon, chart mark, polygon | Gestalt, Biederman geons, Gibson invariants, Wilkinson grammar |
| `value` | Luminance, chiaroscuro, polarity, halation, HDR | Leonardo *Trattato*, Notan, WCAG relative luminance, ITU-R BT.2408 |
| `color` | Hue, chroma, gamut, CVD projection, surround shift | Chevreul, Goethe, Munsell, Albers, Smith & Pokorny, Szafir |
| `texture` | Spatial frequency, hatching, masking, pattern glare | Campbell & Robson, Wilkins (1984/1995), ITU-R BT.1702-3 |
| `space` | Interval, *Ma* (間), proximity, crowding, alignment, reflow | Vitruvius, Palladio, Japanese *Ma*, Swiss grid, Bouma (1970) |
| `depth` | Z-order, translucency, bevel shading, perspective, stereopsis | Alberti/Brunelleschi, Ramachandran (1988), Shibata et al. (2011) |
| `time` | Duration, latency, flashing, motion, rhythm, A/V sync | Doherty (1982), Disney functional timing, ITU-R BT.1359-1 |
| `sound` | Acoustic SNR, stream segregation, earcons, captions, haptics | Bregman (1990), Plomp (1978), WCAG 1.4.7, W3C MAUR |
| `typography` | Scripts, shaping, line-breaking, font loading, math notation | Carolingian hierarchy, Bringhurst, UAX #14, ISO 80000, CSS Fonts 4 |
| `state` | Signifiers, focus, observability, reversibility, consent, AI agency | Norman, Reason, Rasmussen, Endsley, Byrne & Bovair, Mathur |

## Stage 2 — Eight Orthogonal Failure Operators (`O1`–`O8`)

Crossing the 13 primitives with **8 exhaustive constitutional failure operators** yields a **13 × 8 = 104 cell matrix** where every realizable failure mode has an explicit address:

| Operator | Constitutional Link | What Breaks |
| --- | --- | --- |
| `O1-threshold-floor` | A3.1, A3.2, A5.1 | Signal, stroke, contrast, size, or spacing falls below a physical/biological floor. |
| `O2-projection-collapse` | A2.1, A2.2, A2.3 | Distinct states/values collide under CVD, forced colours, AX, print, fallback, muted, or copy projections. |
| `O3-collision-occlusion` | A4.1, A4.2 | Peers overlap, graze, clip, or sit occluded under fixed chrome, cutouts, folds, or captions. |
| `O4-scale-distortion` | A2.4, A4.4 | Spatial, angular, area, density, axis, or interpolation geometry misrepresents underlying quantity. |
| `O5-grouping-hierarchy-inversion` | A4.3, A4.5 | Spacing, alignment, enclosure, shading polarity, or value tiers invert intended membership or priority. |
| `O6-perturbation-instability` | A4.6, A6.4 | Layout, text, focus, anchors, or scroll break under zoom, narrow width, rotation, reflow, print, or long input. |
| `O7-biological-temporal-hazard` | A3.3, A3.4 | Flashing, pattern glare, vestibular motion, acoustic masking, A/V desync, or latency harms perception or safety. |
| `O8-control-loop-agency` | A5, A6, A7 | Signifiers, focus graph, reversibility, disclosure, privacy, streaming, or agent autonomy break human control. |

Every cell in `graph/art_reference.yaml` is explicitly classified as one of:

- **`covered`** — backed by at least one adopted rule ID in `graph/rules.yaml`.
- **`vacuous`** — physically inapplicable (e.g., `sound` × `O3-collision-occlusion` is spatial, whereas temporal/acoustic collision is tracked under `O7`).
- **`tier3_excluded`** — aesthetic preference or refuted dogma outside DesignVerify's fault-finding mandate.

Zero cells may be omitted or left blank.

## Stage 3 — Historical Lineage Crosswalk & Seven Admission Gates

Twenty-five historical art, design, perception, cartography, acoustics, human-factors, formal-aesthetics, and frontier-UI lineages are recorded in `graph/art_reference.yaml`. Every canonical concept maps cleanly into **one** of five honest dispositions:

1. **`adopted_rule`** — passes all 7 Admission Gates in [constitution.md](constitution.md#rule-admission-gates) and lives in [graph/rules.yaml](../graph/rules.yaml).
2. **`auditor_defense`** — protects human/LLM reviewers from bias (aesthetic-usability effect, processing fluency).
3. **`narrow_review`** — narrowly scoped optical review notice (e.g., `< 18 px` saturated red/blue chromostereopsis) without a global ban.
4. **`generator_preset`** — opt-in composition/scale/harmony target used only by `compose --preset` in [tools/presets.py](../tools/presets.py).
5. **`tier3_excluded_or_diagnostic`** — documented myth, style dogma, or ungraded descriptive telemetry (`threshold: null`).

This guarantees nothing from art history is silently dropped, and no style myth is smuggled in as a universal pass/fail rule.

## Stage 4 — Machine-Checked Verification & Open IR Exports

Completeness and consistency are checked standalone on every build, with zero external runtime dependencies:

1. **Lean 4 kernel (`DesignVerify.lean` + `EpistemicKernel.lean`):** parameter-free structural invariants checked with only `propext`, `Classical.choice`, and `Quot.sound`.
2. **Pure-Python completeness atlas (`tools/ontology_ir.py`):** `designverify ontology --completeness` audits the 13 × 8 primitive × failure-operator matrix, the 25 historical lineages, rule-to-primitive/operator/mechanism mappings, principle coverage, and prerequisite acyclicity without requiring any external engine.
3. **Open interchange IR exports:** [tools/ontology_ir.py](../tools/ontology_ir.py) and `tools/build.py --strict` emit portable representations into `views/`:
   - `views/ontology.json` (rulebook ontology graph),
   - `views/ontology-ir.json` (unified overlay IR, e.g. for separately installed `umlxx`),
   - `views/ontology.ontopsy.json` (Ontopsy IR JSON),
   - `views/ontology.ontopsy` (Ontopsy DSL),
   - [views/ontology.on2](../views/ontology.on2) (native ON2 v1: the exact Ontopsy IR JSON and a dependent `designverify.rulebook` graph of asserted relationships and citation records, not product observations).

   For ON2, [check the trusted root and extract both entries](guide.md#use-an-on2-snapshot). `designverify ontology --diff OLD_FILE.json` compares the ontology IR, not graph assertions. Use `--format dot|mermaid` for graph diagrams.

## Known Open Boundaries

This strategy proves **structural completeness relative to the 13 primitives × 8 operators × 25 lineages**. It does *not* certify empirical human comprehension, discover unmodeled future hardware modalities until added to `primitives`, or replace independent user testing (Proof Ceiling D).
