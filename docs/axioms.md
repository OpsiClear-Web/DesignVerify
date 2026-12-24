# First principles and rule audit

[Home](../README.md) · [Design guide](guide.md) · [Measurements](measurements.md) · [Advanced release verification](release.md#verify-a-release) · [Constitution](constitution.md) · [Authoring](authoring.md)

[Architecture](#three-layer-architecture) · [Self-critique](#self-critique-biases-and-violations-rejected) · [Axiom families](#the-seven-axiom-families) · [Admission gates](#rule-admission-gates) · [Catalogue audit](#audit-of-the-196-rules) · [Next steps](#next-steps)

An interface is a closed control loop between a bounded human and a stateful machine. A design flaw exists when the interface breaks a link in that loop: the person misses a signal, misreads meaning, triggers the wrong action, misunderstands system state, or suffers avoidable harm. Everything outside those breaks is style, brand, or taste.

This document defines the first-principles foundation for DesignVerify across logic, information theory, optics and psychophysics, geometry and topology, structural art foundations, motor physics, control theory, and human agency. It records the biases rejected during design, sets pass/fail admission gates, and tracks the cleanup and audit of all 196 rules in [rules.yaml](../graph/rules.yaml). See [constitution.md](constitution.md) for the four-tier separation between parameter-free laws, empirical parameters, classified heuristics, and excluded myths.

## Three-layer architecture

Keep universal math separate from human biology and concrete product checks.

1. **Layer 0 — Structural invariants (parameter-free).** Pure logical, mathematical, geometric, information-theoretic, state-machine, and normative predicates. In [DesignVerify.lean](../DesignVerify.lean), these are formal specifications and proved theorems, *not* unproved Lean `axiom` declarations. Lean's axiom audit permits only `propext`, `Classical.choice`, and `Quot.sound`. Universal design scope is never an axiom.
2. **Layer 1 — Human, physical, and local profiles (parameterized constants).** Empirical constants and local policy values live in [policy.py](../tools/policy.py) and [profiles](../profiles/): viewing distance, angular acuity, contrast ratios, colour-vision projections, motor floors, and timing budgets. Every constant states its source, scope, and physical limits.
3. **Layer 2 — Derived catalogue entries and proof ceilings.** Each adopted entry instantiates Layer 0, Layer 1 (when numeric), and a narrow `when:` scope. It declares its honest proof ceiling across four tiers:

| Tier | Name | Ground truth | What formal math can establish |
| --- | --- | --- | --- |
| A | Direct mathematical, geometric, or mechanical | Pixels, CSS boxes, coordinates, DOM/accessibility trees | Exact thresholds, bounds, non-overlap, scaling feasibility, coverage |
| B | State-trace or protocol invariant | Logged interaction histories over time | Safety invariants (undo restores state, commit happens once, confirm precedes loss) |
| C | Accounting or checklist wrapper | Supplied records compared to an agreed plan | That `projection`, `range`, `order`, `preserve`, or `transition` records match — not the design law itself |
| D | Empirical human task | Perception or comprehension inside a human mind | Arithmetic on recorded trials only — never whether a person understood |

Never substitute a higher-tier measurement for a lower-tier claim. A pixel count cannot prove comprehension or simplicity.

## Self-critique: biases and violations rejected

Before locking the axiom families, seven common biases and math-washing traps were examined and rejected:

- **Visual-mass centroid math-washing.** Reject claiming that weighted centroid $\bar{x} = \sum m_i x_i / \sum m_i$ defines perceived balance (consistent with [What Lean proves](guide.md#what-lean-proves)). Asymmetric layouts work well. Retain only area conservation (unused space relieves crowding) and geometric invariance under scaling and translation.
- **Hick–Hyman and salience-SNR math-washing.** Reject treating choice entropy $H = \log_2 n$ or an undefined visual salience weight $W$ as mathematical axioms. Both fail held-out discrimination on real interfaces. Keep them only as empirical task-review prompts.
- **Swiss-grid and token-hygiene dogma.** Reject claiming every interface must sit on a 4 px periodic lattice, a shared radius or spacing scale, or a fixed role count. Scan-axis alignment for compared data is geometric; fixed pixel grids and token names are local system conventions, not universal user-harm laws.
- **Western and Latin-script typography bias.** State typography acuity and ink containment in script-neutral terms first: angular size, stroke visibility, and unclipped ink boxes. Scope `x-height`, `cap-height`, `all-caps`, and Latin tracking bounds to bicameral Latin-family scripts. Arabic, Devanagari, Hebrew, and CJK follow different height and ligature physics.
- **Vision-first and desktop-mouse bias.** Treat non-visual semantic projection ($\pi_{\text{AX}}$) and keyboard/touch equivalence as co-equal with visual optics and pointer geometry, never as afterthoughts.
- **sRGB contrast-model limits.** WCAG 2.2 sRGB relative luminance ratio gives exact rational algebra and wide adoption, but it diverges from human perception on some dark-mode and chromatic pairs compared with perceptual models (such as OKLCH or APCA). Record that limit explicitly in Layer 1.
- **Scientism and aesthetic taste smuggling.** Separate consent, privacy, seller accountability, and human comprehension cleanly into **A7** instead of presenting legal disclosure or plain language as geometry. Exclude golden ratio, rule of thirds, colour-harmony wheels, and style advice from structural art foundations.

## The seven axiom families

Each family states falsifiable invariants and its boundary.

### A1 — Epistemic and verification logic (Zero Trust)

What counts as truth in verification.

- **A1.1 Non-passing ignorance.** `missing`, `invalid`, and `unknown` never pass. Unmeasured is not zero.
- **A1.2 Scope monotonicity.** Adding a capability or feature only adds required checks; it never removes one.
- **A1.3 Evidence invalidation.** Any change to the page, brief, profile, or rule expires prior evidence.
- **A1.4 Role independence.** Whoever made or fixed a design does not verify or sign it off.
- **A1.5 Claim consistency.** Test a design's own declared look (such as flat, monochrome, or minimal) without prescribing that look.

### A2 — Multi-channel information theory

The interface as a noisy channel from system state to human perception and assistive technology.

- **A2.1 Multi-channel injectivity.** Distinct states or roles $s_1 \neq s_2$ map to distinct observables under every supported projection $\pi_k$ (full sight, colour-vision deficiency $\pi_{\text{CVD}}$, forced colours $\pi_{\text{FC}}$, light/dark themes, accessibility tree $\pi_{\text{AX}}$, and truncated summaries $\pi_{\text{trunc}}$):
  $$\forall k,\quad s_1 \neq s_2 \implies \pi_k(f(s_1)) \neq \pi_k(f(s_2))$$
- **A2.2 Code stability (role injectivity).** Do not map two conflicting meanings or actions onto one visual signifier.
- **A2.3 Lossless identity and round-trip.** Preserve exact identity and order across IDs, clipboard copies, exports, grapheme clusters, decimals, bidirectional paths, searches, and filters.
- **A2.4 Quantitative faithfulness.** Keep chart marks proportional to values, first prices inclusive of mandatory fees, paid placement distinct from organic order, and zero distinct from missing or estimated values.

### A3 — Optics, acoustics, and temporal psychophysics

Signal transmission through light, display geometry, and biological time.

- **A3.1 Luminance and value separation.** Foreground stays separable from worst-case composited backgrounds across opaque fills, alpha layers, gradients, glass backdrops, and dark themes.
- **A3.2 Script-neutral angular acuity and ink fit.** Physical size at viewing distance (visual degrees, not raw pixels), stroke thickness, line spacing, and ink bounds keep glyphs legible and unclipped.
- **A3.3 Biological temporal safety.** Flashing, motion triggers, and auto-updating media stay within safe bounds and yield to reduced-motion and pause controls.
- **A3.4 Causal feedback timing.** Feedback arrives within perceptual windows so people connect each action to its effect without unintended retries.

### A4 — Geometry, topology, and structural art foundations

Objective spatial and structural legibility of form — never beauty, originality, or taste.

- **A4.1 Interior disjointness.** Readable or interactive elements on the same plane have empty interior intersection: $\operatorname{int}(A) \cap \operatorname{int}(B) = \emptyset$.
- **A4.2 Figure–ground and depth order.** Adjacent surfaces stay separable, overlays stack above what opened them, and graph layers follow a strict total order.
- **A4.3 Metric grouping and topological containment.** Spacing and enclosure bind each label and control closer to its true target than to any unrelated group.
- **A4.4 Scan-axis alignment and graph readability.** Peers align on shared logical edges or numeric place values; graph links avoid ambiguous shallow crossings ($\sin^2\theta \ge \sin^2\theta_{\min}$).
- **A4.5 Hierarchy order and crowding conservation.** Distinct priority levels keep monotonic order with a perceivable step; unused area relieves crowding before content clips. Golden ratio, rule of thirds, and mandatory symmetry are excluded.
- **A4.6 Perturbation invariance.** Disjointness, containment, and reachability survive narrow viewports, orientation change, 200% zoom or text scaling, text-spacing override, on-screen keyboards, and extreme or localized strings.

### A5 — Motor physics and input-channel topology

Accurate execution of human intent across input modalities.

- **A5.1 Physical target size and separation.** Hit boxes meet modality-specific Fitts's-law floors and separate destructive controls from frequent targets.
- **A5.2 Input-channel equivalence.** No function depends solely on hover, dragging, complex gestures, or conflicting single-character shortcuts.
- **A5.3 Focus graph integrity.** Keyboard focus reaches every operable control in logical order, stays visible, traps cleanly inside open modals, recovers when its target vanishes, and is never stolen by background updates.
- **A5.4 Press cancellation and scroll containment.** Users can slide off a pointer target to cancel activation, and scroll or zoom affects only the intended region.

### A6 — Control theory, state integrity, and error tolerance

The interface as a truthful, survivable closed-loop controller.

- **A6.1 State–view homomorphism (observability).** Rendered output accurately distinguishes draft, pending, committed, failed, empty, offline, stale, and partial-failure states.
- **A6.2 Idempotent intent execution.** Retrying one intent produces at most one committed effect ($\text{effects}(k) \le 1$).
- **A6.3 Reversibility and guarded irreversibility.** Preserve unsaved work, surface concurrent edit conflicts, prefer exact undo for reversible changes, and require explicit confirmation naming target and loss strictly before irreversible or bulk commits.
- **A6.4 Context preservation.** Keep work, orientation, active filters, and safe inputs intact across steps, reloads, interruptions, errors, and time-limit extensions.

### A7 — Human agency, disclosure, and empirical comprehension

Normative accountability and meaning verified with people.

- **A7.1 Informed consent and non-deception.** Disclose mandatory prices, paid placement, automated/AI agents, and seller identity; make refusal and withdrawal as easy as granting; never preselect paid extras or new sharing.
- **A7.2 Data minimization and privacy by default.** Collect only needed data and mask sensitive values across visual, assistive, clipboard, preview, and export channels.
- **A7.3 Empirical task comprehension.** Test naming, jargon, icons, navigation labels, error remedies, first-glance purpose, and human detection of wrong machine advice with actual users.

## Rule admission gates

Every candidate entry — and every existing entry under review — must pass these seven gates:

1. **Invariant and failure.** Trace to at least one invariant in A1–A7 and name a concrete user failure and symptom.
2. **Hidden-flaw priority.** Prefer faults that survive casual visual inspection in human-made or AI-made sites over obvious or stylistic quirks.
3. **Observable and falsifiable.** State an observable condition, repeatable check, and real denominator (never a taste score or convention-match score).
4. **Held-out discrimination for numbers.** Test any numeric threshold on pages *not* used to choose it. If it fails to separate working pages from failing ones, drop the number and check the task or capability instead (as done for `minimal` in [Add a look](authoring.md#add-a-look)).
5. **Orthogonal and scoped.** Keep two entries separate only if one can pass while the other fails. Attach the narrowest honest `when:` selector instead of inflating `universal`.
6. **Honest epistemology.** Record citations with `scope` and `limits` in [evidence.yaml](../graph/evidence.yaml). Mark local extensions `chosen: true`. Bind Lean only where math settles a real invariant, and state what remains open to observe.
7. **Counterexample and severity.** Supply a realistic Do/Avoid pair (same content, no noun swaps) where a clean-looking Avoid still fails. Use `must` only when failing harms people regardless of style or claim; use `should` when failing breaks a stated claim or can yield for a documented trade-off.

**Explicitly excluded:**

- Aesthetic taste, visual trends, and brand voice.
- Composite design scores that average unrelated failures together.
- Unfalsifiable claims without a repeatable observation.
- Framework or platform conventions that cause no measurable user failure when broken.
- Domain noun-swap duplicates of an existing failure.

## Audit of the 196 rules

This tracks [rules.yaml](../graph/rules.yaml) and [decisions.yaml](../graph/decisions.yaml) after applying the first-principles cleanup and the 15-agent art-history and vision-science expansion (adding 9 new entries, promoting `color-polarity` into A3, retiring `type-glyph-conventions` and `type-weight-before-size`, demoting four over-strict `must` entries to `should`, de-biasing five mixed entries, and clarifying three numeric review triggers).

### Primary family distribution

Every adopted entry is assigned to one primary family (or `REVIEW` if flagged for style, token hygiene, or uncalibrated review triggers).

| Family | Focus | Count |
| --- | --- | ---: |
| A1 | Epistemic and claim consistency | 5 |
| A2 | Multi-channel information theory | 47 |
| A3 | Optics, acoustics, and temporal psychophysics | 25 |
| A4 | Geometry, topology, and structural art foundations | 33 |
| A5 | Motor physics and input-channel topology | 20 |
| A6 | Control theory, state integrity, and error tolerance | 32 |
| A7 | Human agency, disclosure, and empirical comprehension | 20 |
| `REVIEW` | Flagged (style, token hygiene, or uncalibrated triggers) | 14 |
| **Total** | | **196** |

### Finding 1 — Over-strict `must` severity (resolved)

All four previously flagged `must` entries are now `should`:

- `space-grid` (`universal`, `consistency`): demoted to `should`; applies when a design declares a grid unit (4 CSS px as a local profile check reference).
- `color-tokens` (`universal`, `consistency`, house entry): demoted to `should`; notes a raw colour value alone is not a user-facing fault.
- `type-families` (`style:utility`, `clarity`, house entry): demoted to `should`; broadened from mandating sans to choosing a primary UI typeface with fallbacks.
- `type-tabular-numerals` (`universal`, `consistency`, house entry): demoted to `should`; scoped in prose to live-changing or columnar numbers.

### Finding 2 — Flagged `REVIEW` entries (updated)

Two pure style/tactic entries (`type-glyph-conventions`, `type-weight-before-size`, along with unused evidence `bernard-2013`) were retired, and `color-polarity` moved into A3 with empirical limits and dark-end asymmetry proofs. Fourteen entries remain in `REVIEW`:

| Group | Count | IDs | Status |
| --- | ---: | --- | --- |
| Style or code hygiene | 7 | `type-families`, `color-tokens`, `space-grid`, `space-scale`, `space-card-height`, `shape-radius-stroke`, `shape-identity-cue` | `type-families`, `color-tokens`, and `space-grid` demoted to `should`; remaining four are `should` |
| Mixed kernel and biased prescription | 4 | `type-optical-centre`, `type-tracking`, `shape-single-divider`, `type-qualified-names` | Prose de-biased to isolate the testable kernel from style or Latin-specific defaults |
| Uncalibrated numeric triggers | 3 | `type-role-count`, `type-card-tiers`, `color-accent-budget` | Reframed explicitly as local review triggers rather than hard validity caps |

Four other numeric bounds still merit held-out testing: `space-proximity-ratio`, `space-dense-claim`, `space-column-claim`, and `type-measure`.

### Finding 3 — Scope and domain skew

- `universal` holds **106** entries, including Latin-script typography assumptions (`type-body-size`, `type-caps-size`, `type-case`, `type-tracking`) and desktop or utility conventions (`type-qualified-names`, `space-grid`, `space-card-height`, `color-tokens`, `color-polarity`).
- Domain distribution reflects the repo's node-editor origins: `graph` has **18** entries, while `forms`, `editing`, `overlay`, `pointer`, and `selling` have **3** each, and `reading`, `search`, `offline`, `bulk`, `sharing`, `gestures`, `drag`, `authentication`, and `languages` have **1** each.

### Finding 4 — Proof-depth and automation honesty

| Measure | Count | Notes |
| --- | ---: | --- |
| Domain-specific Lean models | 101 | Routes: `model`, `profile`, `graph`, `browser`, `brief`, `scale`, `edit`, `partition`, `release` |
| Generic accounting wrappers | 78 | Routes: `projection` (37), `range` (14), `transition` (14), `preserve` (7), `order` (6) |
| No Lean model | 17 | Empirical, visual, or review only |
| External citations in [evidence.yaml](../graph/evidence.yaml) | 164 | Entries citing at least one external source |
| House entries (no external source) | 32 | 24 marked `chosen: true`; 8 qualitative without `chosen: true` |
| Carry `chosen: true` | 169 | Local numbers or extensions go beyond cited sources |
| Automated by `pagecheck` | 20 | Static Chrome checks (including `type-spacing-override`, `shape-signifiers`, and `focus-obscured` under `state-focus-order`) |
| Automated by `lookcheck` | 11 | Claimed-look measurements in Chrome (31 unique entries combined with `pagecheck`) |

Note on `check: auto`: **58** entries carry `check: auto`, which per [checks.yaml](../graph/checks.yaml) means testable by a product's own build or test suite — not that `pagecheck` already measures them in Chrome.

### Finding 5 — Overlap clusters to inspect

Before adding new entries, test whether each pair can pass one while failing the other:

- **Spacing and grids:** `space-grid` / `space-scale` / `space-card-height` / `space-column-claim` / `space-alignment-axes`
- **Line and glyph vertical fit:** `type-box-height` / `type-line-height` / `type-scripts`
- **Naming and truncation:** `type-qualified-names` / `type-title-priority` / `type-path-truncation`
- **Control signifiers and states:** `shape-signifiers` / `state-component-states` / `state-quiet-disabled`
- **Empty, failure, and boundary states:** `state-empty` / `state-operational-states` / `state-boundary-data`
- **Contrast and edges across looks:** `color-contrast` / `depth-figure-ground` / `depth-effects` / `color-glass-backdrops` / `depth-dark-edges` / `shape-soft-edges` (keep separate only where a backdrop or surface condition makes one fail while the other passes)

### Finding 6 — High-value hidden-flaw gaps

Derived directly from the axiom families, especially for AI-generated and modern web pages:

- **Automated perturbation checks (A4.6, A2.1):** Extend [pagecheck.js](../tools/pagecheck.js) beyond 320 px narrow-width checks to test 200% zoom, text-spacing override (`type-spacing-override`), forced-colours simulation, reduced motion, and colour-vision-deficiency channel collapse.
- **Focus obscured by sticky headers, footers, or overlays (A4.2, A5.3):** Separate from `space-soft-keyboard` (maps to WCAG 2.2 SC 2.4.11).
- **Hollow or facade UI common in generated code (A2.2, A4.6, A5.2):** Interactive styling (`cursor: pointer`, button chrome) on inert elements; clickable `div`/`span` handlers without semantic role or keyboard activation; late layout shift during font or asset load.
- **Cancellation and opt-out symmetry (A7.1):** Extend "withdrawal as easy as granting" beyond GDPR consent (`state-permissions`) to subscriptions, recurring plans, and account closure.
- **Perceptual contrast calibration (A3.1):** Document and optionally flag dark-mode and chromatic pairs where WCAG sRGB luminance diverges from perceptual legibility.

<details>
<summary>Complete mapping of all 196 rules</summary>

Every ID in [rules.yaml](../graph/rules.yaml) appears exactly once below.

- **A1** (5 entries): `color-one-hue`, `depth-flat-claim`, `space-minimal-account`, `space-column-claim`, `space-dense-claim`
- **A2** (47 entries): `type-glyph-distinct`, `type-case`, `type-title-priority`, `type-path-truncation`, `type-grapheme-integrity`, `type-language`, `type-local-formats`, `type-bidirectional`, `type-critical-amounts`, `color-not-alone`, `color-forced-colors`, `color-palette`, `color-light-theme`, `color-data-encoding`, `color-ordered-scale`, `color-unique-target-cue`, `color-semantic-polarity`, `color-barcode-polarity`, `color-tone-series`, `shape-signifiers`, `shape-identity-stability`, `shape-edge-direction`, `shape-hidden-continuation`, `shape-groups`, `shape-aggregation`, `shape-text-alternatives`, `shape-data-integrity`, `shape-line-meaning`, `state-component-states`, `state-quiet-disabled`, `state-nonvisual-graph`, `state-accessible-names`, `state-label-in-name`, `state-semantic-structure`, `state-stable-nouns`, `state-record-identity`, `state-clipboard`, `state-export-fidelity`, `state-data-quality`, `state-sort-stability`, `state-input-normalization`, `state-search-semantics`, `state-link-purpose`, `state-language-switch`, `state-total-price`, `state-paid-placement`, `state-more-content`
- **A3** (25 entries): `type-body-size`, `type-caps-size`, `type-stem-floor`, `type-line-height`, `type-box-height`, `type-measure`, `type-scripts`, `type-script-scale`, `type-zoom-floor`, `type-zoom-slots`, `color-contrast`, `color-polarity`, `color-value-hierarchy`, `color-glass-backdrops`, `depth-glass-solid`, `color-dark-paint`, `depth-effects`, `time-direct-manipulation`, `time-response-tiers`, `time-command-speed`, `time-motion`, `time-choreography`, `time-flashing`, `time-pause`, `time-indicator-delay`
- **A4** (33 entries): `type-scale-step`, `type-spacing-override`, `type-flush-left`, `type-tabular-numerals`, `type-mono-scale`, `type-pill-labels`, `type-error-wrap`, `type-user-scaling`, `space-proximity-ratio`, `space-common-region`, `space-cue-isolation`, `space-alignment-axes`, `space-no-overlap`, `space-aspect-ratio`, `space-zones`, `space-balance`, `space-responsive-priority`, `space-device-orientation`, `space-mental-map`, `space-soft-keyboard`, `space-control-order`, `space-compare-in-view`, `shape-label-association`, `shape-media-proportion`, `shape-edge-crossings`, `shape-edge-continuity`, `shape-dense-graph`, `shape-anchor-inset`, `shape-soft-edges`, `depth-z-order`, `depth-figure-ground`, `depth-elevation`, `depth-dark-edges`
- **A5** (20 entries): `state-target-size`, `state-pointer-cancellation`, `state-target-placement`, `state-platform-conventions`, `state-scroll-containment`, `state-click-not-hover`, `state-bypass-blocks`, `state-keyboard`, `state-character-shortcuts`, `state-focus-order`, `state-focus-recovery`, `state-modal-focus`, `state-focus-visible`, `state-no-focus-stealing`, `state-accelerators`, `state-gesture-alternative`, `state-drag-alternative`, `state-hover-content`, `state-ime-composition`, `state-reversible-canvas`
- **A6** (32 entries): `time-limits`, `time-session-expiry`, `time-interruption`, `state-consistency`, `state-single-selection`, `state-empty`, `state-staged-disclosure`, `state-active-filters`, `state-announcements`, `state-orientation`, `state-mode-awareness`, `state-direct-links`, `state-persistence`, `state-operational-states`, `state-change-visibility`, `state-feedback-proximity`, `state-offline`, `state-progressive-failure`, `state-consequences`, `state-bulk-actions`, `state-unsaved-work`, `state-undo-over-confirm`, `state-editing-history`, `state-edit-conflict`, `state-duplicate-submission`, `state-boundary-data`, `state-forms`, `state-redundant-entry`, `state-input-preservation`, `state-critical-limits`, `state-alert-priority`, `state-alarm-persistence`
- **A7** (20 entries): `type-face`, `type-abbreviations`, `shape-icons`, `time-first-glance`, `state-primary-actions`, `state-navigation-shape`, `state-task-model`, `state-absorb-complexity`, `state-recognition`, `state-permissions`, `state-sensitive-data`, `state-error-message`, `state-action-labels`, `state-provenance`, `state-contextual-help`, `state-consistent-help`, `state-accessible-authentication`, `state-seller-identity`, `state-agent-disclosure`, `state-wrong-advice`
- **REVIEW** (14 entries): `type-role-count`, `type-card-tiers`, `type-families`, `type-tracking`, `type-qualified-names`, `type-optical-centre`, `color-tokens`, `color-accent-budget`, `space-grid`, `space-card-height`, `space-scale`, `shape-single-divider`, `shape-identity-cue`, `shape-radius-stroke`

</details>

## Next steps

Implemented in this pass:
- **Catalogue cleanup.** Retired `type-glyph-conventions` and `type-weight-before-size`, demoted `space-grid`, `color-tokens`, `type-families`, and `type-tabular-numerals` to `should`, de-biased five mixed entries, and reframed three numeric caps as local review triggers.
- **Layer 0 Lean kernel.** Added parameter-free core invariants in [DesignVerify.lean](../DesignVerify.lean) for pessimistic coverage (`coverage_incomplete_blocks`, `coverage_share_strictly_below_one`), lexicographic safety dominance (`lex_safety_dominates`), multi-channel injectivity and lossless round-trips (`projection_collapse_breaks_distinction`, `lossless_roundtrip_injective`), contrast threshold monotonicity (`contrast_threshold_monotone`, `contrast_aa_instance`), perturbation falsification (`perturbation_witness_falsifies`), and right-inverse reversibility (`reversible_action_injective`).
- **JS perturbation and coverage checks.** Extended [pagecheck.js](../tools/pagecheck.js), [findings.js](../tools/findings.js), [audit-frame.js](../examples/audit-frame.js), and [audit-findings.js](../examples/audit-findings.js) with text-spacing clipping (`type-spacing-override`), hollow/facade clickable non-controls (`shape-signifiers`), fixed/sticky focus occlusion (`focus-obscured` under `state-focus-order`), and pessimistic coverage counts (`text_coverage`, `target_coverage`, `complete`).

Remaining opportunities:
1. **More perturbation automation.** Add 200% zoom, forced-colours simulation, reduced motion, and colour-vision-deficiency channel-collapse checks in Chrome.
2. **Held-out calibration.** Test `space-proximity-ratio`, `space-dense-claim`, `space-column-claim`, and `type-measure` on unseen pages.
3. **Cancellation symmetry and perceptual contrast.** Extend opt-out symmetry beyond GDPR consent (`state-permissions`) and document dark-mode/chromatic cases where sRGB contrast diverges from perceptual models.
