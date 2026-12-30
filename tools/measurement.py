"""Capture conditions and automated findings, independent of the evidence ledger."""
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import chain
import json

import intent


_COVERAGE = ("text_runs", "text_unmeasured", "text_skipped", "targets", "targets_unmeasured")


def _asset_hash(value):
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("Invalid --asset identity; expected a SHA-256 digest.")
    return value


def settings(*, live=False, touch=False, pixels=False, ax=False, steps=(), asset_digest=None):
    """Record effective checks, never selectors, typed values, filenames or asset URLs."""
    mode = dict(live=bool(live), touch=bool(touch), pixels=bool(live or pixels), ax=bool(live or ax))
    if steps:
        encoded = json.dumps(steps, sort_keys=True, separators=(",", ":"), allow_nan=False)
        mode["steps"] = sha256(encoded.encode("utf-8")).hexdigest()
    if asset_digest is not None:
        mode["assets"] = _asset_hash(asset_digest)
    return mode


def asset_digest(report):
    """Read comparable input identity from a full, compact or diagnosed report, never permission to fetch."""
    digest = _asset_hash(report["asset_digest"]) if "asset_digest" in report else None
    for source in (report, report.get("diagnosis")):
        if not isinstance(source, dict):
            continue
        for row in (source, source.get("measurement")):
            settings = row.get("settings") if isinstance(row, dict) else None
            if isinstance(settings, dict) and "assets" in settings:
                value = _asset_hash(settings["assets"])
                if digest is not None and value != digest:
                    raise ValueError("Inconsistent --asset identity in saved report.")
                digest = value
    if "asset_counts" in report and digest is None:
        raise ValueError("Missing --asset identity in saved report.")
    return digest


def ui_settings(*, live=False, touch=False, steps=()):
    """UI extraction reads the accessibility tree but does not sample pixel contrast."""
    mode = settings(live=live, touch=touch, ax=True, steps=steps)
    mode["pixels"] = False
    return mode


def summarize(page, ui=None, *, findings=None):
    """Count finding rows, not affected locations. UI nodes aren't page paint or hit samples.

    Callers that merge duplicate rows can supply that same iterable. The detectors'
    own coverage flags still apply, even if there is no corresponding UNKNOWN row.
    """
    sources = tuple(report for report in (page, ui) if report is not None)
    detectors = [source.get("counts") or {} for source in sources]
    page_counts = detectors[0] if page is not None else {}
    coverage = {key: page_counts.get(key) for key in _COVERAGE}
    counts = dict(FAIL=0, REVIEW=0, UNKNOWN=0)
    reviews = dict(unresolved=0, exempt=0, intentional=0)
    gaps, states = Counter(), defaultdict(set)
    rows = findings if findings is not None else chain.from_iterable(source.get("findings") or () for source in sources)
    initial = page["states"][0] if page and page.get("states") else None
    for row in rows:
        status = row["status"]
        counts[status] += 1
        if status == "REVIEW":
            reviews[intent.disposition(row)] += 1
        elif status == "UNKNOWN":
            reason = row.get("reason") or row.get("audit") or row["rule"]
            gaps[reason] += 1
            if state := row.get("state") or initial:
                states[reason].add(state)

    complete = bool(detectors) and not counts["UNKNOWN"] and all(
        c.get("complete") is True and not (c.get("UNKNOWN") or c.get("text_unmeasured") or c.get("targets_unmeasured"))
        for c in detectors
    )
    if findings is None:
        # Archives can retain totals without the rows. Invalid UI models also
        # count an UNKNOWN without emitting a finding against a particular rule.
        for status in counts:
            counts[status] = max(counts[status], sum(c.get(status) or 0 for c in detectors))
        if any(s.get("findings") is None and not counts.keys() <= c.keys() for s, c in zip(sources, detectors)):
            complete = False
    if page is not None:
        complete = (complete and coverage["text_runs"] is not None and coverage["targets"] is not None
                    and coverage["text_unmeasured"] == 0 and coverage["targets_unmeasured"] == 0)
    status = ("failed" if counts["FAIL"] else "incomplete" if not complete
              else "review" if counts["REVIEW"] else "no_fault_observed")
    result = dict(
        status=status, complete=complete, counts=counts, **coverage,
        page=page is not None, ui=ui is not None,
        settings=(sources[0].get("settings") or {}) if sources else {},
        gaps=[dict(reason=reason, count=count, states=sorted(states.get(reason, ()))) for reason, count in gaps.items()],
        reviews=reviews,
    )
    if page is not None:
        for key in ("states", "live_rules", "samples"):
            if key in page:
                result[key] = page[key]
    if ui is not None and "states" in ui:
        result["ui_states"] = ui["states"]
    return result
