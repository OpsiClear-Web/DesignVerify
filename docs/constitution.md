# Bias-free constitution and heuristic classification

[Home](../README.md) · [Design guide](guide.md) · [Measurements](measurements.md) · [Advanced release verification](release.md#verify-a-release) · [First principles](axioms.md) · [Authoring](authoring.md)

[Separation principle](#separation-principle) · [Tier 0 constitution](#tier-0-formal-constitution) · [Tier 1 empirical parameters](#tier-1-bounded-physical-and-biological-parameters) · [Tier 2 classified heuristics](#tier-2-classified-practical-heuristics-and-conventions) · [Tier 3 excluded biases](#tier-3-excluded-biases-myths-and-hazards) · [Full catalogue classification](#classification-of-all-196-rules)

## Separation principle

DesignVerify separates what is mathematically forced from what depends on human biology, culture, local convention, or taste. Mixing those layers turns local habits into fake axioms.

Every item in this repository sits in exactly one of four tiers:

1. **Tier 0 — Formal constitution.** Parameter-free invariants in logic, geometry, information theory, topology, and state machines. Checked in [DesignVerify.lean](../DesignVerify.lean) with only Lean's three standard axioms (`propext`, `Classical.choice`, `Quot.sound`). Zero cultural bias. Zero heuristic thresholds.
2. **Tier 1 — Bounded physical and biological parameters.** Empirical measurements of optics, vision, motor physics, and timing. Every number names its source, population, viewing conditions, and failure boundary.
3. **Tier 2 — Classified practical heuristics and cultural conventions.** Items that stay useful in real product work even though they carry a local, cultural, script-specific, or architectural assumption. Every item names its bias class and when overriding it is justified.
4. **Tier 3 — Excluded biases, myths, and verification hazards.** Claims that fail empirical testing, invent fake formulas, smuggle aesthetic taste, or mislead reviewers. These never enter the adopted catalogue.

## Tier 0 — Formal constitution

These seven articles contain zero arbitrary numbers and zero cultural preferences. Each formal statement points to proved theorems in [DesignVerify.lean](../DesignVerify.lean).

### C1 — Epistemic soundness and lexicographic safety

- Unobserved, missing, invalid, or incomplete evidence never passes.
- No count of passing `should` checks can override a failed `must` check.
- Changing scope, style, or claimed look affects only entries bound to that selector.
- Lean theorems: `missing_blocks`, `must_pass`, `mandatory_pass`, `coverage_incomplete_blocks`, `coverage_share_strictly_below_one`, `lex_safety_dominates`, `style_change_only`, `look_change_only`.

### C2 — Channel injectivity, separation, and quantitative fidelity

- Distinct states must remain distinct under every supported projection (full sight, colour-vision deficiency, forced colours, theme switch, accessibility tree).
- A 2×2 conjunction can pass joint distinctness while failing single-feature pop-out; a bracketed value on one ordered channel is not linearly separable.
- Reversing binary polarity preserves contrast and multi-channel injectivity yet inverts every fixed decoder.
- Linearly scaling radius squares area ratios; extruding a front slice beyond a value gap reverses order; anisotropic scaling breaks natural aspect ratios.
- Lean theorems: `projection_collapse_breaks_distinction`, `lossless_roundtrip_injective`, `looks_tell_role_exact`, `shared_look_cost`, `single_feature_implies_joint`, `conjunction_quantifier_gap`, `ordered_channel_bracket_unseparable`, `scale_exact`, `area_scale_exact`, `linear_radius_squares_area`, `extruded_pie_distorts_order`, `aspect_uniform_scale_invariant`, `aspect_axis_stretch_falsifies`, `contrast_ignores_order`, `polarity_flip_keeps_multi_channel`, `polarity_flip_misleads_decoder`.

### C3 — Scale-invariant and worst-case signal bounds

- Passing mean luminance does not guarantee worst-case local contrast over patterned backgrounds.
- Peaks or troughs break monotonic ordered scales. Linear sRGB complementary midpoints collapse to neutral grey `(1/2, 1/2, 1/2)`. At equal HSL lightness `50%`, yellow exceeds blue in relative luminance by more than 12×.
- Under WCAG rational contrast, at most two white-text AA fills differ by 3:1; darker secondary fills invert priority in greyscale; dark-end luminance span compresses by factor `r` relative to white grounds.
- Lean theorems: `contrast_threshold_monotone`, `aa_white_text_ceiling`, `aa_white_text_fills_cap`, `fill_polarity_escape`, `luminance_hierarchy_inversion`, `wcag_dark_gap_asymmetry`, `pattern_mean_insufficient`, `pattern_amplitude_monotone`, `peak_luminance_collision`, `trough_luminance_collision`, `srgb_complementary_midpoint_grey`, `hsl_equal_lightness_luminance_gap`.

### C4 — Geometric disjointness, crowding, and perturbation invariance

- Peer clearance separates positive-area overlap, zero-gap grazing tangents, and positive gaps surviving bounded jitter.
- Eccentricity-proportional crowding distance is invariant under uniform zoom or scaling.
- When trigger and feedback sit farther apart than a magnified viewport width, no pan position shows both together.
- Wider perpendicular gutters resist bounded drift, while wide cards can still reverse edge-gap versus centre-distance order.
- One failing perturbation transform falsifies perturbation invariance.
- Lean theorems: `peer_overlap_iff`, `peer_clearance_trichotomy`, `peer_separated_perturbation`, `perturbation_witness_falsifies`, `bouma_scale_invariant`, `bouma_eccentricity_monotone`, `magnified_disjoint_if_far`, `magnified_miss_monotone`, `proper_crossing_exact`, `zero_turns_exact`, `gutter_anisotropy_robust`, `edge_center_conflict`.

### C5 — Focus and input topology

- Every operable control is reachable in keyboard order; open modals isolate focus and restore it on close; vanished targets hand focus to a valid neighbour.
- Lean theorems: `keyboard_paths`, `modal_isolation`, `modal_escape`, `focus_recovery`.

### C6 — State-machine observability, idempotence, and reversibility

- Right-inverse undo preserves state identity; concurrent writes on coupled fields block automatic undo; retries commit at most once; empty views appear only after acknowledged success with zero rows.
- Change accounting passes only when every changed ID carries a visible marker; silent reordering swaps which item occupies index slot `0`.
- Lean theorems: `reversible_action_injective`, `undo_exact`, `undo_independent`, `undo_conflict`, `submission_at_most_once`, `committed_result_stable`, `cancel_before_commit`, `successful_empty_only`, `changes_accounted_exact`, `slot_reuse_misaddresses_after_reorder`.

### C7 — Normative agency boundary (non-mathematical)

Consent, honest pricing, privacy minimization, automated-agent disclosure, and human comprehension are **not** theorems of geometry. They rest on explicit ethical, legal, and empirical user-trial obligations. Formal proofs cover only the arithmetic on approved trial counts (`share_bounds`, `trial_accounting_exact`), never whether a person understood or consented freely.

## Tier 1 — Bounded physical and biological parameters

These parameters model optics, human biology, and motor physics. They are useful precisely because their limits are written down.

| Parameter family | Empirical basis | Known breakdown boundary |
| --- | --- | --- |
| Viewing angle and glyph floors | ISO 9241-306, Legge & Bigelow (2011) | Seated desktop distance differs from phones, wall displays, and low vision. |
| sRGB relative luminance ratios (4.5:1, 3:1) | WCAG 2.2 SC 1.4.3 / 1.4.11 | Diverges from perceived contrast on some dark-mode and chromatic pairs compared with perceptual models (OKLab, CAM16). |
| Stroke-scale masking band (~1–4 cycles/char) | Campbell & Robson (1968), Solomon & Pelli (1994) | Describes letter masking thresholds, not a global page clutter limit. |
| Eccentricity-dependent crowding | Bouma (1970), Whitney & Levi (2011), Herzog et al. (2015) | Feature segregation ("uncrowding") relieves crowding without adding empty width. |
| Script stroke and diacritic complexity | Zhang et al. (2007), Pelli et al. (2006), Alabdulkader & Leat (2017) | No single universal CJK/Arabic multiplier works across all font designs. |
| Perceptual colour difference by mark size | Szafir (2018), Hunt (1952), Fairchild (2013) | Small marks lose perceived chroma and hue separation faster than large patches. |
| Motor target floors & timing tiers | Fitts's law, WCAG 2.5.8, Doherty (1982), flash-safety limits | Modality- and hardware-specific; refresh rate and input lag vary by device. |
| Geometric aspect distortion | ISO/IEC 15415, AAPM TG18 | Strict for 2D codes and diagnostic imaging; looser tolerances fit casual photos. |

## Tier 2 — Classified practical heuristics and conventions

Every heuristic entry below stays in the catalogue because it prevents real mistakes in practice. None pretends to be a universal law of nature.

| Class | Name | Why it is useful | Bias or assumption carried | Override when |
| --- | --- | --- | --- | --- |
| `H1` | Cultural and locale conventions | Matches learned meaning (`red`/`green` gain/loss, warning congruence, platform shortcuts) and avoids surprising local users. | Varies by market, language, and domain (for example East Asian stock markets or audio Record buttons). | Active locale or domain standard uses another mapping and signs/labels state it clearly. |
| `H2` | Script-family typography defaults | Prevents clipped ascenders, unreadable caps, cramped tracking, and awkward line measure in common Latin prose. | Assumes bicameral Latin text, LTR flow, or specific typeface proportions. | Rendering non-Latin scripts, technical tables, or tested display typography. |
| `H3` | Architecture and system hygiene | Shared tokens, spacing grids, card heights, and corner scales reduce drift across themes and teams. | Reflects Swiss-grid and design-system engineering habits rather than direct user harm. | A raw value or off-grid step causes no visual, reflow, or consistency defect. |
| `H4` | Local review triggers | Uncalibrated caps (role count, card tiers, accent budget, spacing ratio) flag noisy screens early for human review. | Cutoff numbers are local starting points, not scientifically proven validity cliffs. | Human inspection shows clear hierarchy, fast target location, and no confusion. |
| `H5` | Self-declared look contracts | Tests honesty when a design claims to be glass, dark, monochrome, soft, minimal, flat, grid, or dense. | Applies only when the brief declares (or theme/density sets) that look. | The brief drops the claim and picks a different style. |
| `H6` | Task, attention, and mental-model heuristics | Catches banner blindness, silent reorders, buried status cues, conjunction targets, and confusing flows. | Grounded in task psychology, but real effect sizes depend on user expertise and workload. | Task-matched user trials show no miss-rate or error increase. |

## Tier 3 — Excluded biases, myths, and hazards

These ideas appear often in art and design commentary, yet fail admission gates and **must never** become adopted rules:

- **Golden ratio, rule of thirds, mandatory symmetry, and Arnheim's cortical forces.** No empirical task advantage over content-fitted asymmetric layouts.
- **Weighted visual-mass centroid formulas.** Center-of-mass arithmetic does not measure perceived balance or usability.
- **Colour-harmony wheels and universal colour–emotion stereotypes.** Refuted across 30 nations by Jonauskaite et al. (2020) and explained by learned ecological valence (Palmer & Schloss, 2010).
- **Chromostereopsis chroma or `Δu'v'` bans.** False-positive on AAA low-vision pairs (`#FFFF00` / `#0000FF`) and mainstream dark themes; real equiluminance and dark-end red issues are already handled by contrast and polarity checks.
- **Global Feature Congestion clutter scores and fixed Bouma pixel cutoffs.** Fail held-out discrimination on dense professional tools and contradict uncrowding (Herzog et al., 2015).
- **Strict categorical isoluminance mandates.** Break validated CVD-safe palettes (Okabe-Ito, ColorBrewer Dark2).
- **Premature APCA `Lc` cutoffs and dark-mode font-weight multipliers.** Unstandardized cutoffs and mixed empirical findings (Palmén et al., 2023) do not support hard mandates.
- **Uniform icon stroke weight across states.** Breaks legitimate outline-versus-filled state distinctions.
- **`oklch()` syntax mandates.** Implementation hygiene; rendered monotonic lightness matters, not one CSS syntax.
- **Mandatory animation or motion cues.** Excludes reduced-motion users; steady non-animated markers work universally.
- **Processing fluency as beauty or usability proxy.** Reber, Schwarz & Winkielman (2004), *PSPR*, `10.1207/s15327957pspr0804_3` — fluent perception does not prove truth, safety, or task success.
- **Aesthetic-usability effect as a verification hazard.** Kurosu & Kashimura (1995), `10.1145/223355.223468`; Tractinsky, Katz & Ikar (2000), `10.1016/S0953-5438(00)00031-X`; Tuch et al. (2012), `10.1016/j.chb.2012.03.024`. Attractive interfaces mask small parasitic flaws during casual visual inspection; visual polish is never evidence of correctness.

## Classification of all 196 rules

<details>
<summary>Complete partition of all 196 rules across Tiers 0, 0-N, 1, and H1–H6</summary>

The single source of truth for each rule’s tier is the `tier` field in [rules.yaml](../graph/rules.yaml). `tools/test_constitution.py` verifies exact parity with this list.

- **Tier 0** (`tier0`, parameter-free structural, geometric, state-machine, and channel invariants): `color-not-alone`, `depth-z-order`, `shape-aggregation`, `shape-anchor-inset`, `shape-edge-continuity`, `shape-edge-crossings`, `shape-edge-direction`, `shape-groups`, `shape-hidden-continuation`, `shape-identity-stability`, `shape-media-proportion`, `space-alignment-axes`, `space-compare-in-view`, `space-device-orientation`, `space-mental-map`, `space-no-overlap`, `space-soft-keyboard`, `state-accessible-names`, `state-active-filters`, `state-alarm-persistence`, `state-announcements`, `state-boundary-data`, `state-bulk-actions`, `state-bypass-blocks`, `state-character-shortcuts`, `state-clipboard`, `state-component-states`, `state-data-quality`, `state-direct-links`, `state-drag-alternative`, `state-duplicate-submission`, `state-edit-conflict`, `state-editing-history`, `state-export-fidelity`, `state-feedback-proximity`, `state-focus-order`, `state-focus-recovery`, `state-focus-visible`, `state-forms`, `state-gesture-alternative`, `state-hover-content`, `state-ime-composition`, `state-input-normalization`, `state-input-preservation`, `state-keyboard`, `state-label-in-name`, `state-modal-focus`, `state-mode-awareness`, `state-no-focus-stealing`, `state-nonvisual-graph`, `state-offline`, `state-operational-states`, `state-persistence`, `state-progressive-failure`, `state-record-identity`, `state-redundant-entry`, `state-scroll-containment`, `state-search-semantics`, `state-semantic-structure`, `state-single-selection`, `state-sort-stability`, `state-undo-over-confirm`, `state-unsaved-work`, `type-bidirectional`, `type-grapheme-integrity`, `type-language`, `type-path-truncation`, `type-spacing-override`, `type-user-scaling`
- **Tier 0-N** (`tier0-normative`, normative agency, disclosure, privacy, and empirical human comprehension): `shape-text-alternatives`, `state-accessible-authentication`, `state-agent-disclosure`, `state-consequences`, `state-error-message`, `state-paid-placement`, `state-permissions`, `state-seller-identity`, `state-sensitive-data`, `state-total-price`, `state-wrong-advice`, `type-abbreviations`, `type-glyph-distinct`
- **Tier 1** (`tier1`, bounded physical, optical, biological, and motor parameters): `color-contrast`, `color-forced-colors`, `color-ordered-scale`, `color-polarity`, `color-unique-target-cue`, `color-value-hierarchy`, `depth-effects`, `depth-figure-ground`, `shape-data-integrity`, `space-cue-isolation`, `state-critical-limits`, `state-pointer-cancellation`, `state-target-placement`, `state-target-size`, `time-choreography`, `time-command-speed`, `time-direct-manipulation`, `time-flashing`, `time-indicator-delay`, `time-limits`, `time-motion`, `time-pause`, `time-response-tiers`, `time-session-expiry`, `type-body-size`, `type-box-height`, `type-caps-size`, `type-critical-amounts`, `type-line-height`, `type-script-scale`, `type-scripts`, `type-stem-floor`, `type-zoom-floor`, `type-zoom-slots`
- **H1** (`H1`, cultural, domain, and locale conventions): `color-semantic-polarity`, `state-language-switch`, `state-platform-conventions`, `type-local-formats`
- **H2** (`H2`, script-family and utility typography defaults): `type-case`, `type-error-wrap`, `type-face`, `type-families`, `type-flush-left`, `type-measure`, `type-mono-scale`, `type-optical-centre`, `type-pill-labels`, `type-qualified-names`, `type-scale-step`, `type-tabular-numerals`, `type-title-priority`, `type-tracking`
- **H3** (`H3`, architecture and design-system hygiene): `color-light-theme`, `color-palette`, `color-tokens`, `shape-identity-cue`, `shape-radius-stroke`, `shape-single-divider`, `space-card-height`, `space-grid`, `space-scale`
- **H4** (`H4`, local review triggers and uncalibrated caps): `color-accent-budget`, `space-proximity-ratio`, `type-card-tiers`, `type-role-count`
- **H5** (`H5`, self-declared look contracts): `color-barcode-polarity`, `color-dark-paint`, `color-glass-backdrops`, `color-one-hue`, `color-tone-series`, `depth-dark-edges`, `depth-flat-claim`, `depth-glass-solid`, `shape-soft-edges`, `space-column-claim`, `space-dense-claim`, `space-minimal-account`, `state-quiet-disabled`
- **H6** (`H6`, task, attention, and mental-model heuristics): `color-data-encoding`, `depth-elevation`, `shape-dense-graph`, `shape-icons`, `shape-label-association`, `shape-line-meaning`, `shape-signifiers`, `space-aspect-ratio`, `space-balance`, `space-common-region`, `space-control-order`, `space-responsive-priority`, `space-zones`, `state-absorb-complexity`, `state-accelerators`, `state-action-labels`, `state-alert-priority`, `state-change-visibility`, `state-click-not-hover`, `state-consistency`, `state-consistent-help`, `state-contextual-help`, `state-empty`, `state-link-purpose`, `state-more-content`, `state-navigation-shape`, `state-orientation`, `state-primary-actions`, `state-provenance`, `state-recognition`, `state-reversible-canvas`, `state-stable-nouns`, `state-staged-disclosure`, `state-task-model`, `time-first-glance`, `time-interruption`

</details>
