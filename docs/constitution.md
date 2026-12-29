# Constitution and first principles

[Home](../README.md) · [Design guide](guide.md) · [Research strategy](research_strategy.md) · [Measurements](measurements.md) · [Advanced release verification](release.md#verify-a-release) · [Live summary](../views/constitution.md) · [Authoring](authoring.md)

[Architecture](#three-layer-architecture) · [Epistemic tiers](#epistemic-tiers) · [Tier 0 constitution](#tier-0--formal-constitution) · [Axiom families](#the-seven-axiom-families) · [Admission gates](#rule-admission-gates) · [Self-critique](#self-critique-biases-and-violations-rejected) · [Excluded myths](#tier-3--excluded-biases-myths-and-hazards)

An interface is a closed control loop between a bounded human and a stateful machine. A design flaw exists when the interface breaks a link in that loop: the person misses a signal, misreads meaning, triggers the wrong action, misunderstands system state, or suffers avoidable harm. Everything outside those breaks is style, brand, or taste.

This document is the single normative source for DesignVerify's principles, proof ceilings, epistemic tiers, axiom families, admission gates, and excluded myths. It contains no hand-typed rule lists or counts. See the generated [Constitution summary](../views/constitution.md) for the live catalogue partition, proof depth, and automation coverage.

## Three-layer architecture

Keep universal math separate from human biology and concrete product checks.

1. **Layer 0 — Structural invariants (parameter-free).** Pure logical, mathematical, geometric, information-theoretic, state-machine, and normative predicates. In [DesignVerify.lean](../DesignVerify.lean), these are formal specifications and proved theorems, *not* unproved Lean `axiom` declarations. Lean's axiom audit permits only `propext`, `Classical.choice`, and `Quot.sound`. Universal design scope is never an axiom.
2. **Layer 1 — Human, physical, and local profiles (parameterized constants).** Empirical constants and local policy values live in [policy.py](../tools/policy.py) and [profiles](../profiles/): viewing distance, angular acuity, contrast ratios, colour-vision projections, motor floors, and timing budgets. Every constant states its source, scope, and physical limits.
3. **Layer 2 — Derived catalogue entries and proof ceilings.** Each adopted entry instantiates Layer 0, Layer 1 (when numeric), and a narrow `when:` scope. It declares its honest proof ceiling across four tiers:

| Proof ceiling | Name | Ground truth | What formal math can establish |
| --- | --- | --- | --- |
| A | Direct mathematical, geometric, or mechanical | Pixels, CSS boxes, coordinates, DOM/accessibility trees | Exact thresholds, bounds, non-overlap, scaling feasibility, coverage |
| B | State-trace or protocol invariant | Logged interaction histories over time | Safety invariants (undo restores state, commit happens once, confirm precedes loss) |
| C | Accounting or checklist wrapper | Supplied records compared to an agreed plan | That `projection`, `range`, `order`, `preserve`, or `transition` records match — not the design law itself |
| D | Empirical human task | Perception or comprehension inside a human mind | Arithmetic on recorded trials only — never whether a person understood |

Note that `grade: formal` on principle diagnostics such as `legibility` and `predictability` means **Proof Ceiling D exact trial accounting** (exact arithmetic over recorded planned trials and null misses), not a mathematical proof of human comprehension.

Never substitute a higher-tier measurement for a lower-tier claim. A pixel count cannot prove comprehension or simplicity.

## Epistemic tiers

Every adopted entry in [rules.yaml](../graph/rules.yaml) carries one `tier` field:

1. **Tier 0 (`tier0`) — Formal constitution.** Parameter-free invariants in logic, geometry, information theory, topology, and state machines. Checked in [DesignVerify.lean](../DesignVerify.lean) with only `propext`, `Classical.choice`, and `Quot.sound`. Zero cultural bias. Zero heuristic thresholds.
2. **Tier 0-N (`tier0-normative`) — Normative agency boundary.** Ethical, legal, privacy, disclosure, and empirical human comprehension requirements. Not theorems of geometry.
3. **Tier 1 (`tier1`) — Bounded physical and biological parameters.** Empirical measurements of optics, vision, motor physics, and timing. Every number names its source, population, viewing conditions, and failure boundary.
4. **Tier 2 (`H1`–`H6`) — Classified practical heuristics and cultural conventions.** Items that stay useful in real product work even though they carry a local, cultural, script-specific, or architectural assumption. Every item names its bias class and when overriding it is justified.
5. **Tier 3 — Excluded biases, myths, and verification hazards.** Claims that fail empirical testing, invent fake formulas, smuggle aesthetic taste, or mislead reviewers. These never enter the adopted catalogue.

### Tier 1 parameter families

| Parameter family | Empirical basis | Known breakdown boundary |
| --- | --- | --- |
| Viewing angle and glyph floors | ISO 9241-306, Legge & Bigelow (2011) | Seated desktop distance differs from phones, wall displays, and low vision. |
| sRGB relative luminance ratios (4.5:1, 3:1) | WCAG 2.2 SC 1.4.3 / 1.4.11 | Diverges from perceived contrast on some dark-mode and chromatic pairs compared with perceptual models (OKLab, CAM16); misses protanopic M-cone luminance loss on red-dominant pairs. |
| Protanopic M-cone luminance contrast | Smith & Pokorny (1975), Stockman & Sharpe (2000) | Applies to dichromatic protanopia; anomalous protanomaly varies by severity. |
| Pattern-glare spatial band (1–8 cpd, peak 2–4 cpd) | Wilkins et al. (1984/1995), ITU-R BT.1702-3 | Spatial frequency depends on viewing distance and individual susceptibility varies widely. |
| Wide-gamut sRGB projection & HDR headroom | W3C CSS Color 4, CSS Color HDR, ITU-R BT.2408 | Browser gamut-mapping algorithms vary; HDR glare requires an HDR display to inspect visually. |
| Acoustic SNR (20 dB) & asymmetric A/V sync | WCAG 2.2 SC 1.4.7, Bregman (1990), ITU-R BT.1359-1 | Applies to steady-state speech media; brief sound effects and pure music are exempt. |
| Stereoscopic VAC comfort depth | Hoffman et al. (2008), Shibata et al. (2011), ISO 9241-392 | Depends on headset focal plane and viewing duration; 2D flat displays are unaffected. |
| Stroke-scale masking band (~1–4 cycles/char) | Campbell & Robson (1968), Solomon & Pelli (1994) | Describes letter masking thresholds, not a global page clutter limit. |
| Eccentricity-dependent crowding | Bouma (1970), Whitney & Levi (2011), Herzog et al. (2015) | Feature segregation ("uncrowding") relieves crowding without adding empty width. |
| Script stroke and diacritic complexity | Zhang et al. (2007), Pelli et al. (2006), Alabdulkader & Leat (2017) | No single universal CJK/Arabic multiplier works across all font designs. |
| Perceptual colour difference by mark size | Szafir (2018), Hunt (1952), Fairchild (2013) | Small marks lose perceived chroma and hue separation faster than large patches. |
| Motor target floors & timing tiers | Fitts's law, WCAG 2.5.8, Doherty (1982), flash-safety limits | Modality- and hardware-specific; refresh rate and input lag vary by device. |
| Geometric aspect distortion | ISO/IEC 15415, AAPM TG18 | Strict for 2D codes and diagnostic imaging; looser tolerances fit casual photos. |

### Tier 2 practical heuristic classes

| Class | Name | Why it is useful | Bias or assumption carried | Override when |
| --- | --- | --- | --- | --- |
| `H1` | Cultural and locale conventions | Matches learned meaning (`red`/`green` gain/loss, warning congruence, platform shortcuts) and avoids surprising local users. | Varies by market, language, and domain (for example East Asian stock markets or audio Record buttons). | Active locale or domain standard uses another mapping and signs/labels state it clearly. |
| `H2` | Script-family typography defaults | Prevents clipped ascenders, unreadable caps, cramped tracking, and awkward line measure in common Latin prose. | Assumes bicameral Latin text, LTR flow, or specific typeface proportions. | Rendering non-Latin scripts, technical tables, or tested display typography. |
| `H3` | Architecture and system hygiene | Shared tokens, spacing grids, card heights, and corner scales reduce drift across themes and teams. | Reflects Swiss-grid and design-system engineering habits rather than direct user harm. | A raw value or off-grid step causes no visual, reflow, or consistency defect. |
| `H4` | Local review triggers | Uncalibrated caps (role count, card tiers, accent budget, spacing ratio) flag noisy screens early for human review. | Cutoff numbers are local starting points, not scientifically proven validity cliffs. | Human inspection shows clear hierarchy, fast target location, and no confusion. |
| `H5` | Self-declared look contracts | Tests honesty when a design claims to be glass, dark, monochrome, soft, minimal, flat, grid, or dense. | Applies only when the brief declares (or theme/density sets) that look. | The brief drops the claim and picks a different style. |
| `H6` | Task, attention, and mental-model heuristics | Catches banner blindness, silent reorders, buried status cues, conjunction targets, and confusing flows. | Grounded in task psychology, but real effect sizes depend on user expertise and workload. | Task-matched user trials show no miss-rate or error increase. |

## Tier 0 — Formal constitution

These seven articles contain zero arbitrary numbers and zero cultural preferences. Each formal statement points to proved theorems in [DesignVerify.lean](../DesignVerify.lean) and the reusable domain-agnostic D–R–I kernel in [EpistemicKernel.lean](../EpistemicKernel.lean) (imported by `DesignVerify.lean`).

### C1 — Epistemic soundness and lexicographic safety

- Unobserved, missing, invalid, or incomplete evidence never passes.
- No count of passing `should` checks can override a failed `must` check.
- Changing scope, style, or claimed look affects only entries bound to that selector.
- Lean theorems: `missing_blocks`, `must_pass`, `mandatory_pass`, `coverage_incomplete_blocks`, `coverage_share_strictly_below_one`, `lex_safety_dominates`, `style_change_only`, `look_change_only`, `epistemic_and_comm`, `epistemic_and_assoc`, `epistemic_and_fail_absorbs`, `epistemic_and_unknown_never_passes`, `epistemic_combine_comm`, `epistemic_combine_conflict`, `epistemic_mask_never_passes`, `epistemic_empty_never_passes`, `pessimistic_bound_strictly_below_one`, `pessimistic_bound_monotone`, `beta_update_additive`, `zero_defect_tail_pos`, `zero_defect_more_samples_tighter`, `hitting_set_covers_all`, `minimal_hitting_set_irredundant`, `single_cause_beats_split`, `unmasked_clean_refutes_necessary`, `prerequisite_fail_propagates`, `epistemic_review_never_passes`, `auto_clean_never_verifies`, `all_primary_clean_refutes`, `maker_checker_disjoint`, `specific_mechanism_beats_broad`, `analogy_preserves_counterexample`, `analogy_alone_never_verifies`, `silent_clip_hides_content`, `dead_control_no_effect`, `layout_shift_displaces_target`, `scroll_region_unreachable_without_focus`, `reading_order_inversion_witness`.

### C2 — Channel injectivity, separation, and quantitative fidelity

- Distinct states must remain distinct under every supported projection (full sight, colour-vision deficiency, forced colours, theme switch, accessibility tree).
- A 2×2 conjunction can pass joint distinctness while failing single-feature pop-out; a bracketed value on one ordered channel is not linearly separable.
- Reversing binary polarity preserves contrast and multi-channel injectivity yet inverts every fixed decoder.
- Linearly scaling radius squares area ratios; extruding a front slice beyond a value gap reverses order; anisotropic scaling breaks natural aspect ratios.
- Lean theorems: `projection_collapse_breaks_distinction`, `lossless_roundtrip_injective`, `looks_tell_role_exact`, `shared_look_cost`, `single_feature_implies_joint`, `conjunction_quantifier_gap`, `ordered_channel_bracket_unseparable`, `scale_exact`, `area_scale_exact`, `linear_radius_squares_area`, `extruded_pie_distorts_order`, `aspect_uniform_scale_invariant`, `aspect_axis_stretch_falsifies`, `contrast_ignores_order`, `polarity_flip_keeps_multi_channel`, `polarity_flip_misleads_decoder`, `overplotting_hides_multiplicity`, `mismatched_panel_scale_reverses_order`, `sine_illusion_orthogonal_shrink`, `choropleth_count_inverts_rate`, `mercator_scale_reverses_area_and_density`, `omitted_remainder_inflates_share`, `stacked_rates_exceed_unit`, `ratio_scale_invariant`, `relative_change_scale_invariant`, `uniform_density_unequal_bin_fabricates_peak`, `bezier_midpoint_overshoots_zero`, `bezier_convex_hull_bound`, `uniform_decimation_drops_spike`, `minmax_envelope_preserves_extrema`, `exponent_flattening_collides`, `nested_solidus_ambiguous`, `gamut_clamp_collapses_distinct`, `foit_blocks_before_arrival`, `variation_override_collapses_emphasis`, `muted_projection_collapses_audio_only`, `atomic_append_quadratic_speech`, `idref_resolution_exact`, `dangling_idref_drops_target`, `duplicate_idref_drops_target`, `placeholder_channel_collides_with_live`, `false_affordance_misleads_decoder`.

### C3 — Scale-invariant and worst-case signal bounds

- Passing mean luminance does not guarantee worst-case local contrast over patterned backgrounds.
- Peaks or troughs break monotonic ordered scales. Linear sRGB complementary midpoints collapse to neutral grey `(1/2, 1/2, 1/2)`. At equal HSL lightness `50%`, yellow exceeds blue in relative luminance by more than 12×.
- Under WCAG rational contrast, at most two white-text AA fills differ by 3:1; darker secondary fills invert priority in greyscale; dark-end luminance span compresses by factor `r` relative to white grounds.
- Lean theorems: `contrast_threshold_monotone`, `aa_white_text_ceiling`, `aa_white_text_fills_cap`, `fill_polarity_escape`, `luminance_hierarchy_inversion`, `wcag_dark_gap_asymmetry`, `pattern_mean_insufficient`, `pattern_amplitude_monotone`, `peak_luminance_collision`, `trough_luminance_collision`, `srgb_complementary_midpoint_grey`, `hsl_equal_lightness_luminance_gap`, `protan_red_contrast_collapses`, `difference_blend_midpoint_collapses`, `hairline_area_contrast_bound`, `hdr_headroom_inverts_contrast`, `static_grating_escapes_flash_check`, `michelson_monotone_amplitude`, `small_mark_threshold_rises`, `uniform_gain_preserves_snr`, `asymmetric_av_window_witness`.

### C4 — Geometric disjointness, crowding, and perturbation invariance

- Peer clearance separates positive-area overlap, zero-gap grazing tangents, and positive gaps surviving bounded jitter.
- Eccentricity-proportional crowding distance is invariant under uniform zoom or scaling.
- When trigger and feedback sit farther apart than a magnified viewport width, no pan position shows both together.
- Wider perpendicular gutters resist bounded drift, while wide cards can still reverse edge-gap versus centre-distance order.
- One failing perturbation transform falsifies perturbation invariance.
- Lean theorems: `peer_overlap_iff`, `peer_clearance_trichotomy`, `peer_separated_perturbation`, `perturbation_witness_falsifies`, `bouma_scale_invariant`, `bouma_eccentricity_monotone`, `magnified_disjoint_if_far`, `magnified_miss_monotone`, `proper_crossing_exact`, `zero_turns_exact`, `gutter_anisotropy_robust`, `edge_center_conflict`, `sticky_scrollport_reachable_iff`, `safe_area_rotation_breaks_vertical_only`, `hit_box_congruence_iff`, `anchored_overlay_clamps_in_viewport`, `mandatory_snap_hides_interior`, `reflow_raw_scroll_ejects_anchor`, `print_fixed_clip_drops_tail`, `print_fixed_bar_overlaps_page`, `stereo_occlusion_disparity_order`, `head_pose_ownership_exact`, `steering_corridor_narrow_raises_id`.

### C5 — Focus and input topology

- Every operable control is reachable in keyboard order; open modals isolate focus and restore it on close; vanished targets hand focus to a valid neighbour.
- Lean theorems: `keyboard_paths`, `modal_isolation`, `modal_escape`, `focus_recovery`.

### C6 — State-machine observability, idempotence, and reversibility

- Right-inverse undo preserves state identity; concurrent writes on coupled fields block automatic undo; retries commit at most once; empty views appear only after acknowledged success with zero rows.
- Change accounting passes only when every changed ID carries a visible marker; silent reordering swaps which item occupies index slot `0`.
- Lean theorems: `reversible_action_injective`, `undo_exact`, `undo_independent`, `undo_conflict`, `submission_at_most_once`, `committed_result_stable`, `cancel_before_commit`, `successful_empty_only`, `changes_accounted_exact`, `slot_reuse_misaddresses_after_reorder`, `post_completion_loss_unreachable`, `disabled_native_tooltip_unreachable`, `stream_detached_preserves_scroll`, `stream_stop_preserves_prefix`, `agent_approval_binds_commit`, `agent_halt_blocks_subsequent`, `friction_asymmetry_blocks_parity`.

### C7 — Normative agency boundary (non-mathematical)

Consent, honest pricing, privacy minimization, automated-agent disclosure, and human comprehension are **not** theorems of geometry. They rest on explicit ethical, legal, and empirical user-trial obligations. Formal proofs cover only the arithmetic on approved trial counts (`share_bounds`, `trial_accounting_exact`), never whether a person understood or consented freely.

## The seven axiom families

Every adopted entry in [rules.yaml](../graph/rules.yaml) carries one `axiom` field (`A1`–`A7`, or explicit `null` for ungrounded `H3` system-hygiene conventions and `H4` uncalibrated local review triggers).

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

## Self-critique: biases and violations rejected

Before locking the axiom families, seven common biases and math-washing traps were examined and rejected:

- **Visual-mass centroid math-washing.** Reject claiming that weighted centroid $\bar{x} = \sum m_i x_i / \sum m_i$ defines perceived balance (consistent with [What Lean proves](guide.md#what-lean-proves)). Asymmetric layouts work well. Retain only area conservation (unused space relieves crowding) and geometric invariance under scaling and translation.
- **Hick–Hyman and salience-SNR math-washing.** Reject treating choice entropy $H = \log_2 n$ or an undefined visual salience weight $W$ as mathematical axioms. Both fail held-out discrimination on real interfaces. Keep them only as empirical task-review prompts.
- **Swiss-grid and token-hygiene dogma.** Reject claiming every interface must sit on a 4 px periodic lattice, a shared radius or spacing scale, or a fixed role count. Scan-axis alignment for compared data is geometric; fixed pixel grids and token names are local system conventions, not universal user-harm laws.
- **Western and Latin-script typography bias.** State typography acuity and ink containment in script-neutral terms first: angular size, stroke visibility, and unclipped ink boxes. Scope `x-height`, `cap-height`, `all-caps`, and Latin tracking bounds to bicameral Latin-family scripts. Arabic, Devanagari, Hebrew, and CJK follow different height and ligature physics.
- **Vision-first and desktop-mouse bias.** Treat non-visual semantic projection ($\pi_{\text{AX}}$) and keyboard/touch equivalence as co-equal with visual optics and pointer geometry, never as afterthoughts.
- **sRGB contrast-model limits.** WCAG 2.2 sRGB relative luminance ratio gives exact rational algebra and wide adoption, but it diverges from human perception on some dark-mode and chromatic pairs compared with perceptual models (such as OKLCH or APCA). Record that limit explicitly in Layer 1.
- **Scientism and aesthetic taste smuggling.** Separate consent, privacy, seller accountability, and human comprehension cleanly into **A7** instead of presenting legal disclosure or plain language as geometry. Exclude golden ratio, rule of thirds, colour-harmony wheels, and style advice from structural art foundations.

## Tier 3 — Excluded biases, myths, and hazards

These ideas appear often in art and design commentary, yet fail admission gates and **must never** become adopted universal fault rules. When a related concept appears elsewhere in DesignVerify, it lives strictly in one of four non-rule architectural slots so it never contradicts this ban:

| Architectural slot | Purpose | Why it does not violate Tier 3 |
| --- | --- | --- |
| **Auditor bias defense** | Rejecting polish-only evidence (`_polish_only`), aesthetic-usability masking, and processing-fluency shortcuts in [ledger.py](../tools/ledger.py) and [the skill](../skills/designverify/SKILL.md) | Protects verification integrity against visual polish bias; never grades beauty or style. |
| **Narrow optical REVIEW** | Flagging `< 18 px` saturated red/blue text pairs (`chromostereopsis-pair`) for human visual inspection only | Never a `FAIL`, never a general chroma or `Δu'v'` ban, and spares AAA yellow/blue and large text. |
| **Opt-in generator targets** | Optional `compose --preset` / `--scale` / `--composition` / `--harmony` choices in [presets.py](../tools/presets.py) | Applied only when a caller explicitly asks `compose` to generate a page; never audited or required on existing pages. |
| **Ungraded diagnostics** | Descriptive layout telemetry (e.g., `horizontal_centroid_offset`, `scale_ratio_achieved`, `min_contrast_ratio`) | Reported without pass/fail thresholds or composite scores; never converts taste into a verdict. |

The following claims are excluded as adopted universal rules:

- **Golden ratio, rule of thirds, mandatory symmetry, and Arnheim's cortical forces.** No empirical task advantage over content-fitted asymmetric layouts.
- **Universal beauty formulas from formal/empirical aesthetics (Birkhoff $M = O/C$, Eysenck $O \times C$, Berlyne arousal optimum, Schmidhuber compression-progress scores, Van de Cruys–Wagemans prediction-error beauty ratings, and universal $1/f^\alpha$ beauty scoring).** Per the Aesthetic Triad (Leder 2004; Chatterjee & Vartanian 2014), aesthetic preference couples sensory-motor processing with culture/expertise and emotion/valuation. Only the sensory-discomfort floor (`color-pattern-glare`, `time-flashing`, `space-cue-isolation`) and auditor bias defenses (`_polish_only`, greyscale view) convert to universal verification mechanisms.
- **Weighted visual-mass centroid formulas.** Center-of-mass arithmetic does not measure perceived balance or usability.
- **Colour-harmony wheels and universal colour–emotion stereotypes.** Refuted across 30 nations by Jonauskaite et al. (2020) and explained by learned ecological valence (Palmer & Schloss, 2010).
- **Chromostereopsis chroma or `Δu'v'` bans.** False-positive on AAA low-vision pairs (`#FFFF00` / `#0000FF`) and mainstream dark themes; real equiluminance and dark-end red luminance loss are handled by contrast, polarity and protanopic M-cone (`color-protan-contrast`) checks.
- **Renaissance book canons (Van de Graaf, Villard, Rosarivo), Trajan 1:10 ratios, mandatory ink traps, and Alexander's 15 Properties of Wholeness.** Style and historical craft conventions without empirical task advantage.
- **Itten's 7 contrasts, Munsell's area×value×chroma Law of Balance, and *sfumato*/aerial perspective as UI rules.** Composition recipes that fail held-out discrimination or break text contrast.
- **Tufte zero-chartjunk/data-ink maximization, blanket pie/donut bans, line-chart zero-baseline dogma, Cleveland 45° banking, blanket Mercator bans on navigation maps, fixed bin-count/break formulas, and causal-DAG-blind Simpson disaggregation.** Refuted or over-generalized visual-design dogmas.
- **Disney decorative animation principles, Eisenstein montage/30° rules, mandatory springs/motion/sounds/haptics/typewriter effects, and universal parallax speed multipliers.** Craft preferences and uncalibrated cutoffs.
- **Dieter Rams aesthetic slogans, Miller's 7±2, Cowan's 4±1, Sweller redundancy bans, Wickens MRT conflict-matrix arithmetic, and AI slogans ("zero hallucinations", "always show chain-of-thought").** Unfalsifiable ideology, empirically invalid memory limits, or accessibility-harming bans.
- **Global Feature Congestion clutter scores and fixed Bouma pixel cutoffs.** Fail held-out discrimination on dense professional tools and contradict uncrowding (Herzog et al., 2015).
- **Strict categorical isoluminance mandates.** Break validated CVD-safe palettes (Okabe-Ito, ColorBrewer Dark2).
- **Premature APCA `Lc` cutoffs and dark-mode font-weight multipliers.** Unstandardized cutoffs and mixed empirical findings (Palmén et al., 2023) do not support hard mandates.
- **Uniform icon stroke weight across states.** Breaks legitimate outline-versus-filled state distinctions.
- **`oklch()` syntax mandates.** Implementation hygiene; rendered monotonic lightness matters, not one CSS syntax.
- **Mandatory animation or motion cues.** Excludes reduced-motion users; steady non-animated markers work universally.
- **Processing fluency as beauty or usability proxy.** Reber, Schwarz & Winkielman (2004), *PSPR*, `10.1207/s15327957pspr0804_3` — fluent perception does not prove truth, safety, or task success.
- **Aesthetic-usability effect as a verification hazard.** Kurosu & Kashimura (1995), `10.1145/223355.223468`; Tractinsky, Katz & Ikar (2000), `10.1016/S0953-5438(00)00031-X`; Tuch et al. (2012), `10.1016/j.chb.2012.03.024`. Attractive interfaces mask small parasitic flaws during casual visual inspection; visual polish is never evidence of correctness.
- **AI distributional convergence clichés as universal bans.** Purple-to-indigo gradients, *Inter*/*Geist* default fonts, three-column bento grids, large rounded corners, and sparkle icons reflect statistical convergence in training corpora ([Anthropic, 2025](https://claude.com/blog/improving-frontend-design-through-skills)), not universal user harm. Only measurable failures—broken ARIA references, placeholder stubs, false affordances, dead controls, semantic gaps, contrast failures, and cross-view inconsistency—enter the adopted catalogue. See [AI-generated UI and anti-slop rules](ai-slop.md).

## Five-pillar reasoning framework

DesignVerify separates knowledge representation from inference across one lean formal ontology and four distinct reasoning calculi:

1. **Ontology** ([graph/ontology.yaml](../graph/ontology.yaml), [tools/ontology.py](../tools/ontology.py), merged into `views/constitution.html` and exported as relational edges in `views/ontology.json`). Concrete TBox classes and typed relations over the validated rule graph, plus observation caveats, prerequisite DAG edges, context tensions, and engineering failure mechanisms covering every adopted rule.
2. **Deductive calculus** ([tools/calculus.py](../tools/calculus.py)). Four-valued epistemic conjunction (`CONFLICT > FAIL > UNKNOWN > PASS`), `REVIEW` mapped strictly to `UNKNOWN` (Axiom A1.1), static `NO_FAULT_OBSERVED` never certifying whole-rule `PASS`, symmetric evidence revision (`FAIL ⊕ PASS = CONFLICT`), caveat masking, scope derivation chains, look-claim contradiction checks, and transitive prerequisite failure propagation.
3. **Inductive calculus** ([tools/calculus.py](../tools/calculus.py)). Finite-sample Wilson and exact Clopper–Pearson binomial intervals, conjugate Beta–Binomial posteriors, one-sided zero-defect upper bounds, pessimistic semimeasure coverage closure, distinct style-cluster effective counts, Šidák/Bonferroni family-wise error, minimum sample-size feasibility (`--sample-size`), and executable Gate 4 held-out discrimination.
4. **Abductive calculus** ([tools/calculus.py](../tools/calculus.py)). Subset-minimal hitting-set (branch-and-bound) search over engineering mechanisms with lexicographic consistency filtering (conjunctive `necessary` and disjunctive `all-primary-clean` refutation), zero-magic-constant Kraft-valid two-part MDL bits, shared-element compression savings, unexplained residuals, and VoI-ranked discriminating tests.
5. **Analogical calculus** ([tools/calculus.py](../tools/calculus.py)). Gentner structure-mapping over typed ontology relations (Lean theorem ancestors, failure mechanisms, diagnostic principles, and axiom family) with zero magic weights and zero surface-text matching. Every mapping lists explicit `breaks_where` boundaries, and analogical transfer emits advisory `UNKNOWN` blindspot probes that never establish `PASS` or `FAIL`.

Each adopted rule also declares its orthogonal **Popperian verification calculus** (`verification_calculus`): `deductive_exhaustive`, `deductive_falsifiable`, or `inductive_empirical` — never conflating manual review with abduction.

Run the unified engine with `designverify diagnose PAGE.html` (or `--diagnose` on `check` / `audit`), inspect the schema and analogies with `designverify ontology` (`--check`, `--rule`, `--analogies`, `--overlap-audit`, `--mechanism`, `--for`, `--sample-size`), or call `diagnose_page` and `query_ontology` over MCP.

## Live classification and audit

The single source of truth for every rule's classification is `tier`, `axiom`, and `status` in [rules.yaml](../graph/rules.yaml). The build generates [views/constitution.md](../views/constitution.md) with:

- Tier and axiom distributions and clickable rule links
- Proof depth, scope, citation, and automation counts
