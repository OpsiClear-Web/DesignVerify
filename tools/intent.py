"""Describe a finding's implications for repair without changing its verification status."""


def _reason(row: dict) -> str:
    reason = row.get("disposition_reason")
    return reason if isinstance(reason, str) and reason.strip() else ""


def disposition(row: dict) -> str:
    """Only the measuring probe can supply positive evidence for preserving a design."""
    status = row.get("status")
    if status == "FAIL":
        return "violation"
    decision = row.get("disposition")
    if status == "REVIEW" and decision in ("exempt", "intentional") and _reason(row):
        return decision
    return "unresolved"


def finding_key(row: dict, *, where: str | None = None) -> tuple[str, ...]:
    """Match one occurrence in the same state. Reports can normalize text-node selectors."""
    return (
        str(row.get("rule") or ""),
        str(row.get("audit") or row.get("reason") or ""),
        str(row.get("where") or "") if where is None else where,
        str(row.get("scheme") or ""),
        str(row.get("state") or ""),
        str(row.get("entity_id") or ""),
        str(row.get("status") or ""),
        disposition(row),
    )


def _explain(row: dict, decision: str) -> str:
    if row.get("disposition") == decision and (reason := _reason(row)):
        return reason
    observed = row.get("observed")
    if decision == "violation":
        if not observed:
            return "The reported failure has no recorded observation."
        expected = row.get("expected")
        text = f"Observed {observed}; required: {expected}" if expected else f"Observed {observed}"
    else:
        text = "Needs verification" if row.get("status") == "REVIEW" else "Insufficient evidence"
        if observed:
            text += f": {observed}"
    return text if text.endswith(".") else text + "."


def explain(row: dict) -> str:
    """Keep the probe's evidence only when it supports the effective disposition."""
    return _explain(row, disposition(row))


def annotate(findings: list[dict]) -> None:
    """Normalize browser results and fill in findings produced by Python probes in place."""
    for row in findings:
        decision = disposition(row)
        row["disposition_reason"] = _explain(row, decision)
        row["disposition"] = decision
