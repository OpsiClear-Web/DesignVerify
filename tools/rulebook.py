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
    "automated_by", "basis", "describe", "local_note", "model_lines", "model_record",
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
    calc = verification_calculus(rule)
    entry["verification_calculus"] = calc
    entry["verification_calculus_label"] = VERIFICATION_CALCULI[calc]
    if "model" in rule:
        entry["model"] = model_record(rule)
        entry["proofs"] = rule["proofs"]
    return entry
