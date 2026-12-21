"""Explain a validated rule without treating its check or model as evidence."""
from decisions import scope_label
from measure import nonblank


EVIDENCE_KINDS = {"empirical": "Study", "principle": "Derivation", "standard": "Standard", "heuristic": "Heuristic"}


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
    if "model" in rule:
        entry["model"] = rule["model"]
        entry["proofs"] = rule["proofs"]
    return entry
