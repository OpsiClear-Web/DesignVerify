"""Turn selected rules and a checked CSS reference profile into a design brief."""
from decisions import POINTERS
from policy import LIMITS, target_minimum
import profile_checks


# Pair each proposed interaction with a task on which it could fail.
_TASKS = {
    "connect": (
        "On canvas and in text, choose “Connect from” on a labelled output, then an available, compatible input. "
        "Explain visible mismatches, preview direction and offer Cancel and Undo. "
        "Bind links to stable port IDs, not labels or positions.",
        "Connect two ports, then reorder one among namesakes. Do the intended endpoints and direction survive? "
        "Undo the connection. Did the other links survive?"),
    "trace": (
        "Mark the chosen route with a stroke and arrowheads. List its incoming and outgoing steps in text; "
        "let people locate an authorised offscreen endpoint and return.",
        "Follow a route through a crossing and a reciprocal pair. Which endpoints receive the output? "
        "Check against the actual links; record reversed links and missed endpoints."),
    "submit": (
        "Name the submit button for the outcome. Announce pending and confirmed states separately; "
        "reuse the same request ID on retry, not for a new submission.",
        "Correct an invalid field without retyping safe values. Drop the reply and retry. Verify one effect "
        "with the intended values in the saved record. Can users tell pending from confirmed?"),
    "read": (
        "Align prose to the reading direction. Use navigable headings and native links. "
        "Return from references to the same passage if still accessible.",
        "Enlarge the text, follow a reference, then resume. Can readers find the next paragraph and explain "
        "how it answers their question in their own words?"),
    "compare": (
        "Align tabular digits by place value. Give peer series equal emphasis and use common units "
        "and scales for direct comparisons.",
        "Compare two series over two periods with zero, missing and estimated values. Which changed more, "
        "or is the evidence insufficient? Check against the source; record wrong units and false rankings."),
}
_FIND = {
    "node-editor": (
        "Show each matching node's path. Locate it by ID on canvas and in text; Back restores the viewport.",
        "Distinguish nodes by safe aliases and redacted paths. Use internal IDs to locate them on canvas and in text; "
        "Back restores the viewport for still-authorised results.",
        "Find a node among namesakes offscreen. Did the intended ID open? Did selection and position survive the return?"),
    "reader": (
        "Show the heading and matching sentence. Jump to the passage; Back restores the non-sensitive query and position.",
        "Use a safe section label and masked snippet. Jump to the authorised passage; Back restores only a safe position.",
        "Find a phrase repeated in different sections. Can readers answer from the intended passage "
        "and return to the correct occurrence?"),
    "dashboard": (
        "Identify authorised records by key and period. Open the source row and restore the result order on return.",
        "Distinguish records by a safe alias and permitted period. Open the redacted row and return to the same "
        "result only while authorised.",
        "Find a record repeated across periods. Can users report a permitted value and unit from the right row, "
        "then resume at the same hit?"),
}
_AUDIENCE = {
    "professional": "Offer shortcuts beside visible controls. Limit character-only shortcuts to the focused component "
                    "or let users turn them off or remap them with a non-printable modifier. "
                    "Preserve host keys and zoom; pause app shortcuts during text entry and IME composition.",
    "beginner": "Define new terms at first use. Demonstrate the next action with a worked example, not a hidden shortcut.",
    "general": "Use familiar verb–object labels, links for destinations and buttons for actions.",
}

_RESEARCH_PROTOCOL = (
    "Before showing the design, watch representative users tackle a real case. What triggered the need? "
    "Distinguish the result they want from their current workaround. Define success for both routes.",
    "Start on the whole default page. Observe without hints. Record the first item identified and competing "
    "cues by role, even repeats of the same colour.",
    "In a separate untimed trial, ask what will happen to which item before activation. Record the action "
    "taken. Compare both the prediction and the user’s reading of the feedback with the actual result. "
    "Count missing predictions as misses.",
    "Compare matched cases. Account for every assignment: unaided, assisted or delegated success, "
    "failure, abandonment or no observation. Ask about effort and satisfaction separately, even after a stop. "
    "Mark missing answers.",
    "Only if the need recurs, see whether people who return voluntarily can handle a new case unaided. "
    "A retry is not a new need.",
    "Try quieter navigation, labelled access to secondary controls, help or source notes on request, "
    "or remove unrelated artwork, commands and duplicate headings. Repeat with fresh users on the same task, "
    "facts, state and viewport. Compare errors and time to the first correct action. If the task improves "
    "without loss, justify any competing emphasis you keep.",
    "Compare whole screens side by side with the same data and state. Do recurring roles keep their terms "
    "and visual cues? Does each cue keep its meaning? Allow layout and emphasis to vary by task or state.",
    "Follow one item from list to detail and back. Does repeated navigation keep its relative order unless "
    "the user initiates a change? For the same state and inputs, do actions and results agree across views? "
    "Are changes visible on return?",
    "Use keyboard and screen reader at wide and narrow widths in both versions. Can people tell where they "
    "are, recognise critical state, find supporting details and deferred actions unaided, and recover from "
    "errors? Can focus leave each control and return visibly?",
    "Try long translations, enlarged text, spacing overrides and narrow reflow. Check cues in forced colours without shadows.",
)


def _tokens(context, profile, active):
    roles = {}
    for name, role in profile_checks.type_roles(profile):
        roles[name] = {"size": role["size"], "weight": profile_checks.need(role, "weight")}
        if "case" in role:
            roles[name]["case"] = role["case"]
    if "body" not in roles:
        raise profile_checks.UnknownInput("missing type_roles.body")
    end = 0 if context["density"] == "high" else 1
    palette = profile_checks.palette(profile, context["theme"])
    target = None
    if any(mode in context["input"] for mode in POINTERS):
        # A brief still requires the profile settings, even where policy is stricter.
        touch = "touch" in context["input"]
        profile_checks.need(profile, "targets.pointer_min")
        if touch:
            profile_checks.need(profile, "targets.touch_min")
        target = target_minimum(profile["targets"], touch=touch)
    tokens = {
        "type": roles,
        "pad_px": profile_checks.need(profile, "spacing.inner_pad", profile_checks.interval)[end],
        "gap_px": profile_checks.need(profile, "spacing.outer_gap", profile_checks.interval)[end],
        "grid_px": profile_checks.need(profile, "grid.unit"),
        "target_px": target,
        "color": {key: palette[key] for key in (*profile_checks.CUE_LIMITS, "surfaces")},
    }
    if "shape-radius-stroke" in active:
        try:
            tokens["shape"] = profile_checks.shape_tokens(profile)
        except profile_checks.UnknownInput:
            # The profile report carries the warning. Never publish a partial scale.
            if active["shape-radius-stroke"]["level"] != "should":
                raise
    if "time-motion" in active:
        tokens["motion"] = profile_checks.motion_tokens(profile)
    if "type-zoom-floor" in active:
        floors = profile_checks.zoom_floors(profile)
        for name, floor in floors.items():
            if floor is None:
                raise profile_checks.UnknownInput(f"zoom.slots: no slot reaches type_roles.{name}.size")
        tokens["zoom_min_px"] = floors
    return tokens


# Both sources support the choice. The mistake is not a competing rule.
_COUNTEREXAMPLES = {
    "connect": (
        ("shape-label-association", "type-path-truncation"),
        "Keep the root and leaf beside each port. If paths collide, show the distinguishing middle segment "
        "and make the full path available even when shortened.",
        "Show only the root and leaf for ports with identical path endings.",
        "A shared prefix and suffix can make two different ports look identical."),
    "trace": (
        ("shape-edge-direction", "shape-edge-crossings"),
        "Keep endpoints and direction clear. Reduce crossings on the active path before reducing total crossings.",
        "Choose fewer total crossings at the cost of more crossings on the active path.",
        "Each extra crossing on the route gives readers another chance to follow the wrong link."),
    "submit": (
        ("state-forms", "space-responsive-priority"),
        "Collapse secondary detail first. Show format requirements before entry and link corrections "
        "to the fields they sit beside.",
        "Hide entry guidance in a collapsed panel on narrow screens.",
        "A hidden requirement may only surface after a failed submission."),
    "read": (
        ("type-user-scaling", "type-measure"),
        "In narrow panes or at high magnification, let shorter lines reflow without shrinking text.",
        "Force a minimum column width to reach the preferred line length.",
        "A fixed width can force sideways scrolling on every line."),
    "compare": (
        ("state-data-quality", "space-balance"),
        "Use spare space to show uncertainty beside estimates, distinguish missing values from zero "
        "and flag partial coverage on affected values and totals.",
        "Put all caveats in a drill-down to fit more columns.",
        "An incomplete total can look like a real difference."),
    "find": (
        ("state-search-semantics", "space-responsive-priority"),
        "Collapse secondary settings first. Keep search scope visible and flag partial counts alongside results.",
        "Hide search scope and count qualifications to show more hits.",
        "An incomplete list may look exhaustive."),
}


def _require_active(task, ids, active):
    for rid in ids:
        if rid not in active:
            raise ValueError(f"{task} guidance needs active rule {rid}; check its ID and scope in graph/decisions.yaml")


def _row_choices(context, tokens, active):
    target = tokens["target_px"]
    limit = context.get("row_limit_px")
    if target is not None and limit is not None and limit < target:
        _require_active(context["task"], ("state-target-size",), active)
        return [{
            "status": "blocked", "rules": ["state-target-size"],
            "choice": "Move controls outside the constrained row.",
            "instead_of": "Shrinking, clipping or overlapping activation regions.",
            "why": f"A {limit} CSS px row cannot contain the required {target} CSS px hit height. "
                   "Density cannot waive it.",
        }], []
    if context["density"] != "high":
        return [], []

    ids = ["state-primary-actions", "type-body-size"]
    sizes = f"{tokens['type']['body']['size']} CSS px body text"
    if target is not None:
        ids.append("state-target-size")
        sizes += f" and {target} × {target} CSS px hit areas"
    _require_active(context["task"], ids, active)
    bar = "a toolbar outside the capped row" if limit is not None else "the toolbar"
    return [], [{
        "rules": ids,
        "options": [
            f"Keep {sizes}; show a secondary command inline on {bar}.",
            f"Keep {sizes}; put the same command in a labelled menu on {bar}.",
        ],
        "compare": "Keep recovery visible in both. Observe task frequency and the cost of mistakes; "
                   "compare choice time and errors.",
    }]


def _scoped_patterns(context, selected, active):
    # Selection orders platform, style and feature tactics together. Editor tasks include their own graph tactics.
    for decision in selected:
        scope = decision.get("when")
        if decision["status"] != "active" or scope in (None, "professional", "pointer"):
            continue
        if scope == "graph" and context["product"] == "node-editor":
            continue
        yield decision["remedy"]
        if scope == "sensitive":
            if "state-offline" in active:
                yield "Keep private values out of offline caches and persistent queues."
            if "state-unsaved-work" in active or "state-forms" in active:
                yield ("Leave private values out of saved drafts. For safe reuse in the same process, offer a "
                       "masked in-session choice to the authorised user. If necessary, defer collection until "
                       "the value can be used rather than collecting it twice.")
            if "state-search-semantics" in active or "state-active-filters" in active:
                yield ("Mask private query and filter terms; keep them out of history and restore only safe state. "
                       "Locating a hidden result must not unmask it.")
        elif scope == "permissions" and "state-offline" in active:
            yield "Recheck access before reopening cached records or sending queued changes."


def recommend(context, profile, selected, active, *, expanded=False):
    """Use the same active rules as the profile checks."""
    tokens = _tokens(context, profile, active)
    task = context["task"]
    sensitive = "state-sensitive-data" in active
    if task == "find":
        ordinary, private, trial = _FIND[context["product"]]
        pattern = private if sensitive else ordinary
    else:
        pattern, trial = _TASKS[task]
    sources, choice, avoid, why = _COUNTEREXAMPLES[task]
    if task == "connect":
        _require_active(task, ("shape-identity-stability", "shape-edge-direction", "state-undo-over-confirm"), active)
        if sensitive:
            sources = (*sources, "state-sensitive-data")
            choice = ("Use distinct non-sensitive aliases beside the ports in both views. If aliases collide, "
                      "add a distinguishing segment of the redacted path.")
    _require_active(task, sources, active)
    if context["audience"] == "professional":
        _require_active(task, ("state-character-shortcuts", "state-platform-conventions",
                               "state-accelerators", "state-ime-composition"), active)
    conflicts, undetermined = _row_choices(context, tokens, active)
    _require_active(task, ("state-stable-nouns", "state-consistency", "state-orientation"), active)
    mobile = context["platform"] == "mobile"
    spacing = "lower" if context["density"] == "high" else "upper"
    preferences = [
        f"Try the {spacing} profile bounds for group padding and gaps between groups.",
        ("Stack content in task order." if mobile else
         "Keep detail beside the task; fold secondary panes when space runs short."),
    ]
    patterns = [
        pattern,
        *_scoped_patterns(context, selected, active),
        "Use body for essential text. " + ("Move overflow outside the capped row." if "row_limit_px" in context
                                         else "Let labels wrap."),
        _AUDIENCE[context["audience"]],
        f"WCAG AA [color-contrast]: after compositing, at least {LIMITS['text_ratio']:g}:1 for ordinary text "
        f"and {LIMITS['ui_ratio']:g}:1 for large text and essential UI/state cues, subject to applicable exceptions.",
        f"Support every action by keyboard. Outline focus with {context['theme']}.focus, distinct from selection. "
        "Restore focus on return if the item remains accessible.",
    ]
    checks = [trial]
    if "state-forms" in active:
        checks.append("If a submission starts a handoff, lose the reply after acceptance. Can users find who owns "
                      "the next step and verify the eventual outcome without opening a second case?")
        checks.append("For subscriptions, cancel after signing up. Match the receipt’s effective date to actual "
                      "access and verify no charge at the next renewal.")
    if sensitive:
        checks.append("Can users decline optional disclosure as easily as they accept it and still finish the task? "
                      "After an authorised reveal, hide the value or leave. Check visual and assistive output for leaks.")
    if "state-permissions" in active:
        checks.append("Try a denied link. Separately, revoke access mid-task and reopen the link. Can users "
                      "return safely in both cases without exposing protected details or hidden targets?")
        checks.append("While still signed in, is withdrawing consent as easy as granting it? Does that use stop, "
                      "even on return? Under EU GDPR, verify another lawful basis or exception for any data kept.")
    if "state-export-fidelity" in active:
        checks.append("Cancel an export before committing. Verify nothing was shared. If sharing grants ongoing "
                      "access, withdraw it and try again as the recipient.")
    if "state-bulk-actions" in active:
        checks.append("Cancel a bulk action at preview. Verify nothing changed, even offscreen. Then commit "
                      "a fresh preview and compare affected IDs with those approved.")
    if "space-soft-keyboard" in active:
        checks.append("Where text entry supports a soft keyboard, open the real keyboard. Can users see the caret, "
                      "read any error and use the correction action, scrolling as needed without dismissing it? "
                      "Does the edit survive opening, supported rotation and closing?")
    if "state-redundant-entry" in active:
        retry = "Reconnect and resume" if "state-offline" in active else "Retry"
        checks.append(f"{retry} in the same process, with browser autofill off if available. Can users select or "
                      "reuse earlier answers without typing them again? Record each forced repeat and justify any exception.")
    if "shape-aggregation" in active:
        checks.append("Compare a real path through a collapsed group with links entering and leaving disconnected "
                      "members. Do the graph and its text equivalent preserve the real path without a false shortcut?")
    if "zoom_min_px" in tokens:
        checks.append("At each role’s first detail slot, check that the rendered label is readable. Below it, "
                      "show a summary with full detail available on selection or zoom.")
        if "type-mono-scale" in active:
            slots = sorted(set(tokens["zoom_min_px"].values()))
            try:
                _, comparison = profile_checks.mono_scale(profile, shared_slots=slots)
            except profile_checks.UnknownInput:
                comparison = "Supply both x-height fractions before comparing inline identifiers at detail slots."
            checks.append(comparison)
    if "time-interruption" in active:
        checks.append("Repeat or cancel before feedback finishes. Deliver old replies last. Can stale feedback "
                      "overwrite the current result, error, progress or controls? Check for blocked input. "
                      "Do visible and accessible updates reflect the current state immediately?")
    if "depth-effects" in active:
        patterns.append("When using effects, keep a label, solid outline or opaque backing that works without them. "
                        "Keep decorative layers out of the input path.")
        checks.append("When using effects, test the full stack and then turn it off. At the worst frame, recheck "
                      "contrast, visible focus and input. For changing effects, check the combined sequence for "
                      "flashes and measure dropped frames on target devices.")
    if "motion" in tokens:
        checks.append("Check uninterrupted duration (ms) and easing against the profile. Enable reduced motion "
                      "before playback and mid-transition. Try a rapid reversal. Does non-essential movement stop? "
                      "Do state, focus and available actions match the no-motion run at each step?")
    limits = ["CSS px assume profile viewing geometry. Check real fonts and scale. Local choices are not WCAG requirements."]
    if mobile:
        limits.append("Check viewing distance, fonts and reach on real devices. Desktop CSS px are not native pt or dp.")
    if tokens["target_px"] is not None:
        modes = ", ".join(mode for mode in POINTERS if mode in context["input"])
        hit = "Size the hit box, not the glyph, to both minima. Avoid overlap and hover-only actions."
        if "touch" in context["input"]:
            hit += " Keep feedback clear of the finger."
        if "pen" in context["input"]:
            hit += " Offer pen taps without pressure or a barrel button."
        patterns.append(hit)
        checks.append(f"Try {modes} on adjacent controls. Check edge hits, wrong activations and moving off before release.")
        limits.append("The stricter profile or policy target minimum applies. No spacing or other exception assumed.")
    else:
        limits.append("Keyboard only: no pointer size inferred. Recheck hit regions if adding pointers.")
    if "row_limit_px" in context:
        limits.append("Row height alone cannot guarantee room for text, focus, padding or adjacent controls.")
    if expanded:
        checks.extend(_RESEARCH_PROTOCOL)
    else:
        checks.append("Repeat by keyboard and screen reader. Check visible focus, critical state and recovery "
                      "with narrow reflow, long translations, enlarged text, spacing overrides and forced colours.")
    return {"tokens": tokens, "patterns": patterns, "preferences": preferences,
            "conflicts": conflicts, "undetermined": undetermined,
            "counterexample": {"rules": list(sources), "choice": choice, "avoid": avoid, "why": why},
            "checks": checks, "limits": limits}
