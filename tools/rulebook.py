"""Explain a validated rule without treating its check or model as evidence."""
from decisions import scope_label
from model_checks import computation
from tbox import (
    AXIOMS, EVIDENCE_KINDS, GENERIC_TRACE_VIAS, H_OVERRIDES, INFERENCE_CALCULI,
    PROOF_CEILINGS, TIERS, TIER_ORDER, VERIFICATION_CALCULI,
    proof_ceiling, support, verification_calculus,
)

__all__ = [
    "AXIOMS", "EVIDENCE_KINDS", "GENERIC_TRACE_VIAS", "H_OVERRIDES", "INFERENCE_CALCULI",
    "PROOF_CEILINGS", "TIERS", "TIER_ORDER", "VERIFICATION_CALCULI",
    "automated_by", "basis", "describe", "intent_guidance", "local_note", "model_lines", "model_record",
    "proof_ceiling", "support", "verification_calculus",
]


def automated_by(rid, sets, *, style="engine"):
    """List automated checkers covering `rid`. style='engine' or style='cli'."""
    page_rules, look_rules, live_rules = sets
    if style == "cli":
        out = []
        if rid in page_rules and rid != "state-focus-visible":
            out.append("static")
        if rid in live_rules:
            out.append("live")
        if rid in look_rules:
            out.append("look")
        return out
    out = []
    if rid in page_rules:
        out.append("pagecheck")
    if rid in look_rules:
        out.append("lookcheck")
    if rid in live_rules:
        out.append("livecheck")
    return out


def basis(rule, evidence):
    """Only the rule's own sources and reasoning, never its check or principles."""
    refs = rule.get("evidence", ())
    if not refs and not rule.get("tag"):
        return "House rule"
    kinds = support(refs, evidence)
    if rule.get("tag") == "principle":
        kinds.add("principle")
    labels = [label for kind, label in EVIDENCE_KINDS.items() if kind in kinds]
    if rule.get("chosen"):
        labels.append("Local choice")
    if any("verify" in evidence[ref] for ref in refs):
        labels.append("Unverified")
    return " + ".join(labels)


def local_note(rule):
    if not rule.get("evidence") and not rule.get("tag"):
        return "House rule: local policy without a cited source or derivation."
    if rule.get("chosen"):
        return "Local choice: a value or extension goes beyond what the sources or reasoning establish."
    return ""


def model_record(rule):
    """Include the route's calculation in JSON without changing the catalogue."""
    model = rule["model"]
    if "computed" not in model and (text := computation(rule)):
        return model | {"computed": text}
    return model


def model_lines(rule, dependencies=None):
    if "model" not in rule:
        return
    model = rule["model"]
    yield f"Model conclusion: {model['claim']}"
    if dependencies is None:
        yield f"  Principal Lean theorems (not checked here): {', '.join(rule['proofs'])}"
    else:
        for name in rule["proofs"]:
            yield f"  Principal Lean theorem: {name}"
            yield f"    Supporting lemmas: {', '.join(dependencies[name]) or 'no other public theorems'}"
    yield f"  Assumptions: {model['assumes']}"
    if via := model.get("via"):
        yield f"  Check route: {via}"
    if text := computation(rule):
        yield f"  Computed by Python: {text}"
    else:
        yield "  This model checks no product input."
    yield f"  Still to observe: {model['open']}"


# Where the same appearance can mean two different things, name the observation
# that distinguishes them. These prompts neither change scope nor issue verdicts.
_INTENT_CHECKS = {
    "color-contrast": (
        "Text on a genuinely inactive control is exempt. Grey is not evidence; aria-disabled alone leaves activation "
        "unresolved. Check native disabled state or test pointer and keyboard activation. Enabled labels, instructions, "
        "placeholders and secondary text still need contrast. For a decorative watermark, verify that removing it loses "
        "no information or function."
    ),
    "state-quiet-disabled": (
        "Compare a working secondary action with a disabled one. Keep the quieter emphasis if people can still identify "
        "the working action and its text meets contrast."
    ),
    "state-disabled-reason": (
        "Check the actual precondition. Empty history can explain unavailable Undo; for a blocked task, try to find "
        "what to change without hovering."
    ),
    "state-component-states": (
        "Exercise each supported transition. Muting can signal inactivity, but a working control mistaken for disabled "
        "or a selection mistaken for focus needs a distinct cue."
    ),
    "state-dead-controls": (
        "Verify inactivity before excluding a control. For an enabled action, trace the result through navigation or "
        "state change; a missing inline handler alone settles nothing."
    ),
    "shape-text-alternatives": (
        "Remove the image and compare the task and accessible output. Only pure decoration can disappear without losing "
        "a fact, relationship or action. An empty text alternative alone proves nothing."
    ),
    "shape-false-affordance": (
        "Compare the badge with real controls and live indicators. Even genuine decoration can mislead: check where "
        "people try to click and what they think is updating."
    ),
    "depth-effects": (
        "Switch effects off and compare the same task. Keep decoration only if cues survive both versions and it never "
        "intercepts input, hides focus or breaks a safety limit."
    ),
    "color-value-hierarchy": (
        "Confirm task priority before comparing fills. Equal choices need no ranking. A quieter secondary action can "
        "use a different outline or position, but its text must still meet contrast."
    ),
    "state-primary-actions": (
        "Compare wrong choices and recovery with and without the repeat. A second route can serve a different item or "
        "save a long return trip; a count alone cannot show competition."
    ),
    "state-target-size": (
        "Read the surrounding sentence and probe the hit area. A link within prose can qualify for the inline exception; "
        "an isolated action styled inline cannot claim it. Check other exceptions and stricter input or profile limits separately."
    ),
    "space-hit-box-congruence": (
        "Try the label, padding and corners. Artwork may extend beyond a control, but a visible part of its frame "
        "that activates a neighbour is not a decorative exception."
    ),
    "space-no-overlap": (
        "Trace which control owns a badge, then reflow and test reading, focus and hit areas. Keep a deliberate overlay "
        "that leaves them intact. Covering a needed label or blocking an active control is not excused."
    ),
    "space-balance": (
        "Keep whitespace that separates groups. Move it experimentally and compare clipping and grouping errors; "
        "an empty region alone is not a defect."
    ),
    "space-proximity-ratio": (
        "Ask which label belongs to which control before and after changing the gap. Enclosure can preserve grouping "
        "even where the spacing ratio calls for review."
    ),
    "space-silent-truncation": (
        "Try to recover the full value with the keyboard. A working reveal can justify shortening; an ellipsis or "
        "hover hint alone cannot."
    ),
    "type-user-scaling": (
        "Try reading the data one column at a time. A map or comparison needing both axes can justify scrolling "
        "in two directions; surrounding prose and controls still need to reflow."
    ),
    "type-language": (
        "Listen to the passage with assistive technology. A proper name can keep the surrounding language; a passage "
        "in another language cannot use that exception."
    ),
    "color-not-alone": (
        "Remove hue and ask which items changed state. A visible mark or label carrying the same meaning can support "
        "the colour choice; familiarity with the palette cannot."
    ),
    "state-keyboard": (
        "Try reaching the same result by different paths. Drawing a freehand stroke may need a path; choosing an "
        "endpoint does not. Test the latter without a pointer."
    ),
    "state-drag-alternative": (
        "Check whether dragging is itself essential or supplied unchanged by the browser. Otherwise complete the "
        "same task by single taps or clicks; keyboard access alone is not enough."
    ),
    "state-click-not-hover": (
        "Inspect selected items, location and saved state before and after hover. A reversible preview is different "
        "from navigation or consent."
    ),
    "state-feedback-proximity": (
        "Cover the corner notification and repeat the task under magnification. A redundant copy can be distant; "
        "the only error message or Undo cannot."
    ),
    "state-link-purpose": (
        "Read a repeated link with its programmatically associated context. A row header can identify the destination; "
        "a visually nearby name alone cannot."
    ),
    "state-redundant-entry": (
        "Trace the earlier value through the same process. Show why it expired or must be re-entered for security; "
        "going offline alone does not justify asking again."
    ),
    "state-accessible-authentication": (
        "Try each factor with paste and a password manager. A security rationale does not demonstrate an effective "
        "aid, an alternative or an allowed exception."
    ),
    "state-error-message": (
        "Test recovery without coaching. Withhold a correction only for a concrete risk such as disclosing an account; "
        "still identify the failure and a safe next step."
    ),
    "time-motion": (
        "Replay with reduced motion and an instant update. If the task still works, the animation is not essential. "
        "Compare focus, available actions and state, not just the final frame."
    ),
    "time-pause": (
        "Pause the movement or updates. Show what part of the activity would become impossible before calling them "
        "essential; drawing attention is not enough."
    ),
    "time-limits": (
        "Try extending the actual deadline. An auction tied to a real closing time differs from a convenient timeout; "
        "document why no alternative would work."
    ),
    "shape-media-proportion": (
        "Check what readers must recognise or measure. Independent chart axes need not scale together; stretching "
        "a scan or code can change the information it carries."
    ),
    "shape-map-projection": (
        "Identify the task. Local street navigation can justify a conformal projection; comparing regional areas "
        "or densities calls for checking area distortion."
    ),
    "shape-choropleth-normalization": (
        "Compare region areas and populations before interpreting totals. Counts in equal-area grid cells are not "
        "equivalent to counts painted across unequal administrative regions."
    ),
    "shape-interpolation-bounds": (
        "Compare the curve with the underlying samples. An explicitly labelled model fit can depart from the readings; "
        "an unlabelled smoothing artefact can invent a peak."
    ),
    "state-placeholder-content": (
        "Check the data source and how the screen identifies a demonstration. Sample figures marked as such differ "
        "from fabricated figures presented as live."
    ),
    "state-focus-visible": (
        "Tab through the actual states and inspect the whole indicator. A custom cue can replace the default outline; "
        "a screenshot with no keyboard focus cannot establish that it does."
    ),
    "state-modal-focus": (
        "Verify the layer is modal. A focus loop there protects the task only if the background is inert, dismissal "
        "works and focus returns to a usable target."
    ),
    "state-duplicate-submission": (
        "Match requests to approvals and committed effects. Two distinct approvals can justify two commits; a retry "
        "of one approval cannot."
    ),
    "state-agent-action-gate": (
        "Compare the approved target and arguments with the executed ones. A broad instruction cannot stand in for "
        "approval of a changed action."
    ),
}


def intent_guidance(rule, decision):
    """Interpret the rule's own test against the user's task, not a preferred treatment."""
    if prompt := _INTENT_CHECKS.get(rule["id"]):
        return prompt
    tier = rule.get("tier")
    must = rule["level"] == "must"
    risk = decision.get("symptom", decision["intent"])
    if tier == "H5":
        scope = scope_label(decision.get("when"))
        if must or decision.get("set_by"):
            return f"Check the actual rendering ({scope}), not just its name. Renaming it cannot resolve this risk: “{risk}”"
        return (f"Check the brief ({scope}) and any stated exclusions. Dropping a claim changes only its scope. "
                f"While claimed, test for this mismatch: “{risk}”")
    if not must and tier in H_OVERRIDES:
        return f"Test the alternative against this risk: “{risk}” Look for evidence, not a waiver: {H_OVERRIDES[tier]}"
    if rule.get("check") == "user-test":
        return f"Missing trials leave the question unresolved. Use unaided attempts to test for this risk: “{risk}”"
    if not must:
        return (f"Compare both choices on the same task. Keep a trade-off only if the observations show it protects "
                f"against this risk without breaking a requirement: “{risk}”")
    if tier == "tier0-normative":
        return f"Check actual choices, disclosures and outcomes. Stated intent cannot excuse this harm: “{risk}”"
    if tier == "tier1":
        return f"Verify the operating conditions before excluding a measurement. Test the applicable limits for this risk: “{risk}”"
    if rule.get("check") == "visual":
        return f"Compare rendered states. A change in appearance alone does not prove or excuse this failure: “{risk}”"
    if rule.get("check") == "auto":
        return f"Check the test covers the affected inputs. A missing case is unresolved, not evidence against this risk: “{risk}”"
    return f"Trace the task through failure and recovery. Require evidence for any claimed exception to the rule behind “{risk}”"


def describe(rule, decision, evidence, checks):
    """Join a rule to its authored or context-selected goal. Proposals have no owner."""
    rationale = rule.get("why", "")
    applicability = remedy = ""
    if decision is not None:
        rationale = decision["intent"] + (f" — {rationale}" if rationale else "")
        applicability = scope_label(decision.get("when"))
        if "status" in decision:
            applicability += f" · {decision['status']}: {decision['reason']}"
        remedy = decision["remedy"]

    verification = rule.get("metric", "")
    if "check" in rule:
        method = checks[rule["check"]]["name"]
        verification = f"{method}: {verification}" if verification else method

    entry = {
        "id": rule["id"], "level": rule.get("level", ""), "requirement": rule["rule"],
        "rationale": rationale, "applicability": applicability, "verification": verification,
        "basis": basis(rule, evidence), "evidence": [evidence[ref] for ref in rule.get("evidence", ())],
        "remedy": remedy,
    }
    if decision is not None:
        entry["intent_guidance"] = intent_guidance(rule, decision)
    if tier := rule.get("tier"):
        entry["tier"] = tier
        entry["tier_label"] = TIERS[tier]
        if entry["level"] == "should" and tier in H_OVERRIDES:
            entry["override_when"] = H_OVERRIDES[tier]
    if axiom := rule.get("axiom"):
        entry["axiom"] = axiom
        entry["axiom_label"] = AXIOMS[axiom]
    ceiling = proof_ceiling(rule)
    entry["proof_ceiling"] = ceiling
    entry["proof_ceiling_label"] = PROOF_CEILINGS[ceiling]
    calc = verification_calculus(rule)
    entry["verification_calculus"] = calc
    entry["verification_calculus_label"] = VERIFICATION_CALCULI[calc]
    if "model" in rule:
        entry["model"] = model_record(rule)
        entry["proofs"] = rule["proofs"]
    return entry
