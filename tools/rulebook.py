"""Explain a validated rule without treating its check or model as evidence."""
from decisions import scope_label
from measure import nonblank
from model_checks import computation


EVIDENCE_KINDS = {"empirical": "Study", "principle": "Derivation", "standard": "Standard", "heuristic": "Heuristic"}
TIERS = {
    "tier0": "Tier 0 · Formal constitution (parameter-free invariant)",
    "tier0-normative": "Tier 0-N · Normative agency and disclosure",
    "tier1": "Tier 1 · Bounded physical and biological parameters",
    "H1": "Tier 2 (H1) · Cultural and locale convention",
    "H2": "Tier 2 (H2) · Script-family typography default",
    "H3": "Tier 2 (H3) · Architecture and design-system hygiene",
    "H4": "Tier 2 (H4) · Local review trigger",
    "H5": "Tier 2 (H5) · Self-declared look contract",
    "H6": "Tier 2 (H6) · Task, attention and mental-model heuristic",
}
AXIOMS = {
    "A1": "A1 · Epistemic and verification logic",
    "A2": "A2 · Multi-channel information theory",
    "A3": "A3 · Optics, acoustics and temporal psychophysics",
    "A4": "A4 · Geometry, topology and structural art foundations",
    "A5": "A5 · Motor physics and input-channel topology",
    "A6": "A6 · Control theory, state integrity and error tolerance",
    "A7": "A7 · Human agency, disclosure and empirical comprehension",
    "REVIEW": "REVIEW · Flagged style, token hygiene or uncalibrated trigger",
}
TIER_ORDER = {key: index for index, key in enumerate(TIERS)}
PROOF_CEILINGS = {
    "A": "Ceiling A · Direct mathematical, geometric, or mechanical",
    "B": "Ceiling B · State-trace, profile, or protocol invariant",
    "C": "Ceiling C · Accounting or checklist wrapper",
    "D": "Ceiling D · Empirical human task or normative judgment",
}
GENERIC_TRACE_VIAS = frozenset({"projection", "range", "transition", "preserve", "order", "partition", "edit", "scale"})
H_OVERRIDES = {
    "H1": "Active locale or domain standard uses another mapping and signs/labels state it clearly.",
    "H2": "Rendering non-Latin scripts, technical tables, or tested display typography.",
    "H3": "A raw value or off-grid step causes no visual, reflow, or consistency defect.",
    "H4": "Human inspection shows clear hierarchy, fast target location, and no confusion.",
    "H5": "The brief drops the claim and picks a different style.",
    "H6": "Task-matched user trials show no miss-rate or error increase.",
}


def proof_ceiling(rule):
    """Map an adopted rule deterministically to its honest proof ceiling (A, B, C or D)."""
    model = rule.get("model")
    via = model.get("via") if isinstance(model, dict) else None
    if rule.get("check") == "user-test" or via == "release" or (
        rule.get("tier") == "tier0-normative" and (model is None or via in GENERIC_TRACE_VIAS)
    ):
        return "D"
    if model is not None and via in GENERIC_TRACE_VIAS:
        return "C"
    if model is not None and rule.get("tier") in ("tier0", "tier1") and via not in GENERIC_TRACE_VIAS and via != "release":
        return "A"
    return "B"


def support(refs, evidence):
    return {ev["kind"] for ref in refs if (ev := evidence.get(ref))
            and "verify" not in ev and nonblank(ev.get("kind")) and ev["kind"] in EVIDENCE_KINDS}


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
    if tier := rule.get("tier"):
        entry["tier"] = tier
        entry["tier_label"] = TIERS[tier]
        if tier in H_OVERRIDES:
            entry["override_when"] = H_OVERRIDES[tier]
    if axiom := rule.get("axiom"):
        entry["axiom"] = axiom
        entry["axiom_label"] = AXIOMS[axiom]
    ceiling = proof_ceiling(rule)
    entry["proof_ceiling"] = ceiling
    entry["proof_ceiling_label"] = PROOF_CEILINGS[ceiling]
    if "model" in rule:
        entry["model"] = model_record(rule)
        entry["proofs"] = rule["proofs"]
    return entry
