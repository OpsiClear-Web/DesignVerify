"""Bind rule IDs to the principal conclusions of their models, not to supporting lemmas."""
from primitives import nonblank
from policy import render
from verification import timing
from verification.traces import THEOREMS


# (input route, additional conclusions...). Typed observations already name
# their predicate theorem in THEOREMS. Lean supplies theorem dependencies.
_BINDINGS = {
    "type-body-size": ("profile", "angular_floor_exact"),
    "type-caps-size": ("profile", "angular_floor_exact"),
    "type-scale-step": ("model", "type_scale_order", "type_step_grows"),
    "type-role-count": ("profile", "role_count_exact"),
    "type-card-tiers": ("range",),
    "type-glyph-distinct": (
        "release", "share_bounds", "share_empty", "share_excess", "trial_accounting_exact", "trial_null_misses",
    ),
    "type-families": ("profile", "weight_domain_coverage"),
    "type-stem-floor": ("profile", "stem_floor_monotone", "hairline_area_contrast_bound"),
    "type-line-height": ("model", "line_ink_nonoverlap"),
    "type-box-height": ("profile", "line_fit_baseline"),
    "type-spacing-override": ("projection",),
    "type-measure": ("range",),
    "type-flush-left": ("range",),
    "type-case": ("projection",),
    "type-tracking": ("range",),
    "type-tabular-numerals": ("range",),
    "type-mono-scale": ("profile", "inline_mono_match"),
    "type-qualified-names": ("projection",),
    "type-title-priority": ("transition",),
    "type-path-truncation": ("model", "overview_detail_exact", "clipboard_full_source"),
    "type-grapheme-integrity": ("edit",),
    "type-pill-labels": ("range",),
    "type-error-wrap": ("projection",),
    "type-zoom-slots": ("model", "type_step_grows"),
    "type-optical-centre": ("profile", "cap_midpoint_offset"),
    "type-scripts": ("projection",),
    "type-language": ("projection",),
    "type-local-formats": ("projection",),
    "type-bidirectional": ("order",),
    "type-user-scaling": ("model", "resize_capacity"),
    "type-zoom-floor": ("profile", "zoom_floor_exists", "zoom_floor_minimal"),
    "color-contrast": ("profile", "contrast_band_exact", "contrast_quantifier_gap", "gradient_light_text",
                       "gradient_dark_dip", "gradient_sample_floor", "difference_blend_midpoint_collapses"),
    "color-polarity": ("profile", "polarity_margin", "wcag_dark_gap_asymmetry", "polarity_floor_separates_swap", "contrast_ignores_order"),
    "color-tokens": ("model", "theme_role_stable"),
    "color-not-alone": ("projection",),
    "color-forced-colors": ("projection",),
    "color-accent-budget": ("range",),
    "color-palette": ("projection",),
    "color-light-theme": ("model", "theme_role_stable"),
    "color-data-encoding": ("model", "filtered_ids_stable", "theme_role_stable"),
    "color-value-hierarchy": ("model", "aa_white_text_ceiling", "aa_white_text_fills_cap", "fill_polarity_escape", "luminance_hierarchy_inversion"),
    "type-script-scale": ("model", "single_script_floor_fails", "floor_safe_script_scaling", "line_channel_compression"),
    "color-ordered-scale": ("model", "peak_luminance_collision", "trough_luminance_collision", "srgb_complementary_midpoint_grey", "hsl_equal_lightness_luminance_gap"),
    "shape-media-proportion": ("model", "aspect_within_symmetric", "aspect_uniform_scale_invariant", "aspect_axis_stretch_falsifies"),
    "state-change-visibility": ("model", "changes_accounted_exact", "slot_reuse_misaddresses_after_reorder"),
    "space-cue-isolation": ("model", "bouma_scale_invariant", "bouma_eccentricity_monotone"),
    "color-unique-target-cue": ("model", "single_feature_implies_joint", "conjunction_quantifier_gap", "ordered_channel_bracket_unseparable"),
    "color-semantic-polarity": ("model", "polarity_flip_keeps_multi_channel", "polarity_flip_misleads_decoder"),
    "state-feedback-proximity": ("model", "magnified_disjoint_if_far", "magnified_miss_monotone"),
    "space-silent-truncation": ("model", "silent_clip_hides_content"),
    "state-dead-controls": ("model", "dead_control_no_effect"),
    "time-layout-shift": ("model", "layout_shift_displaces_target"),
    "state-scrollable-region-keyboard": ("model", "scroll_region_unreachable_without_focus"),
    "space-reading-order": ("model", "reading_order_inversion_witness"),
    "space-grid": ("profile", "grid_integral", "grid_subdivision_integral"),
    "space-proximity-ratio": ("model", "proximity_robust", "gutter_anisotropy_robust", "edge_center_conflict"),
    "space-alignment-axes": ("model", "alignment_invariant"),
    "space-no-overlap": ("model", "peer_overlap_iff", "peer_clearance_trichotomy", "peer_separated_perturbation"),
    "space-card-height": ("profile", "card_prefix_grid"),
    "space-aspect-ratio": ("model", "proportion_invariant"),
    "space-zones": ("order",),
    "space-scale": ("model", "rhythm_invariant"),
    "space-balance": ("model", "unused_area_conserved", "centroid_displacement_invariant"),
    "space-responsive-priority": ("model", "responsive_priority", "hides_only_overflow_exact"),
    "space-device-orientation": ("projection",),
    "space-mental-map": ("graph", "group_nonmembers_fixed", "group_move_coverage"),
    "space-soft-keyboard": ("preserve",),
    "shape-single-divider": ("range",),
    "shape-identity-cue": ("projection",),
    "shape-identity-stability": ("model", "filtered_ids_stable"),
    "shape-edge-crossings": ("graph", "proper_crossing_exact", "crossing_count_exact"),
    "shape-edge-continuity": ("graph", "zero_turns_exact", "crossing_angle_normalized"),
    "shape-edge-direction": ("graph", "directed_route_sound", "directed_route_reversal"),
    "shape-hidden-continuation": ("transition",),
    "shape-dense-graph": ("projection",),
    "shape-anchor-inset": ("model", "equal_spacing_optimal"),
    "shape-groups": ("graph", "group_moves_once", "group_move_coverage"),
    "shape-aggregation": ("graph", "collapse_paths_exact"),
    "shape-icons": ("projection",),
    "shape-radius-stroke": ("range",),
    "shape-data-integrity": ("scale", "zero_axes_meet_anywhere", "linear_radius_squares_area", "area_scale_exact", "extruded_pie_distorts_order", "mismatched_panel_scale_reverses_order", "sine_illusion_orthogonal_shrink", "overplotting_hides_multiplicity"),
    "depth-z-order": ("profile", "layer_order_unique"),
    "depth-figure-ground": ("profile", "surface_step_positive", "pattern_mean_insufficient", "pattern_amplitude_monotone"),
    "depth-effects": ("projection",),
    "depth-elevation": ("order",),
    "time-response-tiers": ("projection",),
    "time-motion": ("preserve", "reduced_motion_equivalent"),
    "time-choreography": ("transition",),
    "time-flashing": ("range",),
    "time-pause": ("projection",),
    "time-limits": ("range",),
    "time-session-expiry": ("preserve",),
    "time-indicator-delay": ("range",),
    "time-interruption": ("transition",),
    "state-component-states": ("browser", "focus_edges_invariant"),
    "state-target-size": ("brief", "target_minimum_exact", "target_row_witness", "target_row_conflict"),
    "state-target-placement": ("browser", "peer_enlargement_exact", "steering_corridor_narrow_raises_id"),
    "state-platform-conventions": ("profile", "distinct_keys_exact"),
    "state-scroll-containment": ("transition",),
    "state-click-not-hover": ("transition",),
    "state-consistency": ("projection",),
    "state-single-selection": ("projection",),
    "state-staged-disclosure": ("model", "overview_detail_exact"),
    "state-search-semantics": ("model", "search_exact", "filtered_ids_stable"),
    "state-active-filters": ("model", "filtered_ids_stable"),
    "state-sort-stability": ("order",),
    "state-reversible-canvas": ("projection",),
    "state-semantic-structure": ("model", "dependency_precedes", "hierarchy_acyclic", "split_word_exact"),
    "state-bypass-blocks": ("transition",),
    "state-nonvisual-graph": ("projection",),
    "state-keyboard": ("model", "keyboard_paths"),
    "state-character-shortcuts": ("transition",),
    "state-focus-order": ("model", "keyboard_paths"),
    "state-focus-recovery": ("model", "focus_recovery"),
    "state-modal-focus": ("model", "modal_isolation", "modal_escape"),
    "state-accessible-names": ("browser", "browser_name_coverage", "browser_relations_exact"),
    "state-label-in-name": ("projection",),
    "state-announcements": ("transition",),
    "state-focus-visible": ("browser", "focus_outline_inside", "two_colour_outline_exact"),
    "state-task-model": ("projection",),
    "state-absorb-complexity": ("projection",),
    "state-stable-nouns": ("projection",),
    "state-orientation": ("order",),
    "state-mode-awareness": ("transition",),
    "state-direct-links": ("projection",),
    "state-accelerators": ("projection",),
    "state-persistence": ("preserve",),
    "state-no-focus-stealing": ("preserve",),
    "state-operational-states": ("model", "successful_empty_only"),
    "state-offline": ("model", "committed_result_stable", "submission_recovery"),
    "state-progressive-failure": ("transition",),
    "state-permissions": ("projection",),
    "state-data-quality": ("projection",),
    "state-consequences": ("model", "cancel_before_commit", "friction_asymmetry_blocks_parity"),
    "state-bulk-actions": ("partition",),
    "state-unsaved-work": ("preserve",),
    "state-undo-over-confirm": ("model", "undo_exact", "undo_independent", "undo_conflict"),
    "state-editing-history": ("transition",),
    "state-edit-conflict": ("model", "undo_conflict"),
    "state-duplicate-submission": (
        "model", "submission_at_most_once", "committed_result_stable", "deliberate_submission", "submission_recovery",
    ),
    "state-clipboard": ("model", "clipboard_selection", "clipboard_full_source"),
    "state-export-fidelity": ("model", "export_roundtrip"),
    "state-sensitive-data": ("projection",),
    "state-action-labels": ("release", "share_bounds", "share_empty", "trial_accounting_exact", "trial_null_misses"),
    "state-provenance": ("projection",),
    "state-contextual-help": ("projection",),
    "state-consistent-help": ("order",),
    "state-boundary-data": ("browser", "browser_tab_coverage", "visible_rows_cannot_show_more"),
    "state-gesture-alternative": ("projection",),
    "state-drag-alternative": ("projection",),
    "state-hover-content": ("transition",),
    "state-forms": ("browser", "browser_relations_exact"),
    "state-ime-composition": ("transition",),
    "state-input-normalization": ("projection",),
    "state-accessible-authentication": ("projection",),
    "state-redundant-entry": ("projection",),
    "state-input-preservation": ("preserve",),
    "type-critical-amounts": (
        "model", "lost_point_multiplies", "lost_point_visible_below_one", "clipped_number_looks_normal",
    ),
    "space-compare-in-view": ("model", "seen_together_exact", "full_height_sections_apart"),
    "space-control-order": ("model", "matching_order_unique", "level_targets_ambiguous"),
    "shape-signifiers": ("model", "looks_tell_role_exact", "shared_look_cost"),
    "shape-line-meaning": ("model", "time_scaled_slopes", "category_trend_from_order"),
    "state-critical-limits": ("model", "tenfold_slips_blocked_iff", "shared_status_needs_same_limits"),
    "state-record-identity": (
        "model", "form_save_stays_with_subject", "shared_save_goes_to_wrong_subject", "mod11_catches_wrong_digit", "mod11_catches_swap",
    ),
    "state-alert-priority": ("model", "warning_share_condition", "shared_look_cost"),
    "state-alarm-persistence": (
        "model", "alarm_leaves_only_when_handled", "hidden_mute_looks_safe", "reversed_change_needs_record",
    ),
    "state-total-price": ("model", "hidden_fee_flips_order", "same_fee_keeps_order"),
    "state-paid-placement": ("model", "looks_tell_role_exact"),
    "state-wrong-advice": ("model", "pass_mark_shows_oversight"),
    "state-language-switch": ("model", "one_language_menu"),
    "state-link-purpose": ("model", "looks_tell_role_exact"),
    "state-more-content": ("model", "strip_shows_more_exact", "uncut_widths_exact"),
    "color-glass-backdrops": ("model", "glass_backdrops_exact", "glass_opacity_floor"),
    "depth-glass-solid": ("model", "glass_opacity_safe"),
    "color-one-hue": ("model", "hue_range_start"),
    "color-tone-series": ("model", "tone_ladder_exact", "series_limit"),
    "depth-dark-edges": ("model", "shadow_edge_exact"),
    "color-barcode-polarity": ("model", "contrast_ignores_order"),
    "color-dark-paint": ("model", "white_patch_share"),
    "shape-soft-edges": ("model", "soft_edges_exact"),
    "space-minimal-account": ("model", "minimal_page_exact", "minimal_page_no_group", "one_pass_minimal"),
    "depth-flat-claim": ("range",),
    "space-column-claim": ("model", "column_gap_exact", "column_gap_step", "equal_blocks_exact"),
    "space-dense-claim": ("range",),
    # Complete art-history, optics, typography, spatial, dataviz, acoustic, AI & XR rules
    "color-pattern-glare": ("model", "static_grating_escapes_flash_check", "michelson_monotone_amplitude"),
    "color-protan-contrast": ("model", "protan_red_contrast_collapses"),
    "color-gamut-fallback": ("model", "gamut_clamp_collapses_distinct", "negative_channel_clamp_raises_lum"),
    "color-small-mark-separation": ("model", "small_mark_threshold_rises"),
    "color-hdr-compositing": ("model", "hdr_headroom_inverts_contrast"),
    "depth-shading-polarity": ("model", "shading_polarity_flip_inverts"),
    "type-line-breaks": ("model", "break_all_splits_atomic_token"),
    "type-math-notation": ("model", "exponent_flattening_collides", "nested_solidus_ambiguous"),
    "type-font-synthesis": ("model", "variation_override_collapses_emphasis"),
    "type-font-loading": ("model", "foit_blocks_before_arrival"),
    "space-print-pagination": ("model", "print_fixed_clip_drops_tail", "print_fixed_bar_overlaps_page"),
    "space-sticky-occlusion": ("model", "sticky_scrollport_reachable_iff"),
    "space-safe-area": ("model", "safe_area_rotation_breaks_vertical_only"),
    "space-hit-box-congruence": ("model", "hit_box_congruence_iff"),
    "space-anchored-overlay": ("model", "anchored_overlay_clamps_in_viewport"),
    "state-scroll-fidelity": ("model", "mandatory_snap_hides_interior"),
    "space-reflow-anchor": ("model", "reflow_raw_scroll_ejects_anchor"),
    "shape-choropleth-normalization": ("model", "choropleth_count_inverts_rate"),
    "shape-map-projection": ("model", "mercator_scale_reverses_area_and_density"),
    "shape-part-to-whole": ("model", "omitted_remainder_inflates_share", "stacked_rates_exceed_unit"),
    "state-denominator-disclosure": ("model", "ratio_scale_invariant", "relative_change_scale_invariant"),
    "shape-bin-density": ("model", "uniform_density_unequal_bin_fabricates_peak"),
    "shape-interpolation-bounds": ("model", "bezier_midpoint_overshoots_zero", "bezier_convex_hull_bound"),
    "time-audio-separation": ("model", "uniform_gain_preserves_snr"),
    "state-sensory-redundancy": ("model", "muted_projection_collapses_audio_only"),
    "time-caption-fidelity": ("model", "caption_cue_rate_exact"),
    "time-av-sync": ("model", "asymmetric_av_window_witness"),
    "state-live-region-pacing": ("model", "atomic_append_quadratic_speech"),
    "state-post-completion-guard": ("model", "post_completion_loss_unreachable"),
    "state-disabled-reason": ("model", "disabled_native_tooltip_unreachable"),
    "state-confirm-order-consistency": ("order",),
    "state-streaming-control": ("model", "stream_detached_preserves_scroll", "stream_stop_preserves_prefix"),
    "state-source-grounding": ("model", "citation_quote_substring_injective", "synthesis_channel_distinct"),
    "state-agent-action-gate": ("model", "agent_approval_binds_commit", "agent_halt_blocks_subsequent"),
    "depth-stereoscopic-comfort": ("model", "stereo_occlusion_disparity_order"),
    "time-spatial-locomotion": ("model", "head_pose_ownership_exact"),
    # Remaining scientific theories & 100% Tier 1 Lean proof coverage
    "shape-peak-preserving-downsampling": ("model", "uniform_decimation_drops_spike", "minmax_envelope_preserves_extrema"),
    "time-ephemeral-dwell": ("model", "toast_dwell_below_reading_time_truncates"),
    "color-simultaneous-contrast": ("model", "simultaneous_contrast_inverts_apparent_order"),
    "state-uncertainty-calibration": ("model", "bar_asymmetry_biases_interior_vs_exterior", "uncalibrated_precision_misleads"),
    "time-staged-transitions": ("model", "simultaneous_transforms_exceed_tracking_limit"),
    "space-biomechanical-comfort": ("model", "consumed_endurance_monotone_in_elevation"),
    "state-voice-grounding": ("model", "voice_menu_exceeds_auditory_span", "barge_in_reduces_latency"),
    "state-aria-reference-integrity": ("model", "idref_resolution_exact", "dangling_idref_drops_target", "duplicate_idref_drops_target"),
    "state-placeholder-content": ("model", "placeholder_channel_collides_with_live"),
    "shape-false-affordance": ("model", "false_affordance_misleads_decoder", "looks_tell_role_exact"),
    "time-direct-manipulation": ("model", "frame_budget_exact"),
    "time-command-speed": ("model", "command_ack_not_completion"),
    "state-pointer-cancellation": ("model", "up_event_abort_preserves_state"),
}

_FIELDS = {"via", "claim", "assumes", "open"}
_WITH_COMPUTED = _FIELDS | {"computed"}

# Share a description only where the route performs the same comparison.
_COMPUTATIONS = {
    "projection": "Compares the reported IDs with the source set minus any permitted exclusions.",
    "order": "Compares both sequences in order after dropping unshared IDs. At least two IDs must be shared.",
    "preserve": "Compares the reported map with exactly the retained keys and their original values.",
    "partition": "Checks for missing, repeated or extra outcomes by affected ID and for retries outside the failures.",
    "transition": "Checks the event sequence, allowed transitions and continuity from the planned start to the end.",
    "edit": "Checks that the offsets are consecutive supplied boundaries and compares the result with that slice removed.",
    "range": "Compares every value in each nonempty sample with its approved inclusive bounds.",
    "scale": "Multiplies each source value by the approved factor and compares the full sequence of marks.",
    "release": ("Matches trials, participants and reference answers to the plan. Checks the trial and all-correct "
                "participant scores and the width of the participant Wilson interval."),
}


def computation(rule):
    """Describe the Python comparison, not its result or the Lean conclusion."""
    model = rule.get("model")
    if not model or model["via"] == "model":
        return ""
    return model.get("computed") or _COMPUTATIONS[model["via"]]


def _conclusions(rid, rule, *, raw=False):
    if not isinstance(rule, dict) or rule.get("id", rid) != rid:
        raise ValueError(f"{rid}: expected a matching rule record")
    if raw and "proofs" in rule:
        raise ValueError(f"{rid}: proofs are derived from the model binding, not supplied by the rule")
    binding = _BINDINGS.get(rid)
    if "model" not in rule:
        if binding or "proofs" in rule:
            raise ValueError(f"{rid}: missing model for proofs")
        return None
    if not binding:
        raise ValueError(f"{rid}: no registered model binding for proofs")

    model = rule["model"]
    if (not isinstance(model, dict) or model.keys() not in (_FIELDS, _WITH_COMPUTED)
            or not all(map(nonblank, model.values()))):
        raise ValueError(f"{rid}: model needs via, claim, assumes, open and optional computed as nonempty text")
    via, *roots = binding
    if model["via"] != via:
        raise ValueError(f"{rid}: expected model via {via}, not {model['via']!r}")
    if via == "model":
        if "computed" in model:
            raise ValueError(f"{rid}: an abstract model cannot have a computed check")
    elif "computed" not in model and (via not in _COMPUTATIONS or rid in timing.CHECKS or rid == "state-consistent-help"):
        raise ValueError(f"{rid}: model needs its own computed comparison")
    for field, text in model.items():
        if "{" in text or "}" in text:
            try:
                model[field] = render(text)
            except ValueError as exc:
                raise ValueError(f"{rid} model.{field}: {exc}") from exc

    if via in THEOREMS:
        roots.insert(0, THEOREMS[via])
    if not roots:
        raise ValueError(f"{rid}: model via {via} has no registered theorem")
    return roots


def bind_models(rules):
    """Resolve raw catalogue records in place, before indexing any proof links."""
    for rid, rule in rules.items():
        roots = _conclusions(rid, rule, raw=True)
        if roots:
            rule["proofs"] = roots


def validate_models(rules, proof_lines):
    """Recheck resolved records, including inputs supplied directly to the verifier."""
    errors = []
    for rid, rule in rules.items():
        try:
            roots = _conclusions(rid, rule)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if not roots:
            continue
        proofs = rule.get("proofs")
        if not isinstance(proofs, list) or not proofs or not all(map(nonblank, proofs)):
            errors.append(f"{rid}: proofs must be a nonempty list of references")
            continue
        names = set(proofs)
        if len(names) != len(proofs):
            errors.append(f"{rid}: duplicate reference in proofs")
        if names != set(roots):
            errors.append(f"{rid}: model via {rule['model']['via']} requires exactly these proofs: {', '.join(roots)}")
        for name in proofs:
            if name not in proof_lines:
                errors.append(f"{rid}: unknown reference {name} in proofs")
    return errors
