"""Bind release scopes and reviewers to an independent build inventory."""
import json
import re
from datetime import date, datetime, timezone
from hashlib import sha256
from unicodedata import normalize

from primitives import nonblank, number, valid_action_mode


_SURFACES = ("screen", "component", "workflow")
_DIMENSIONS = "display input accessibility language data environment lifecycle"
_TAGS = {"representative", "boundary", "high-risk"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def record(obj, label, text, other=""):
    fields = text.split()
    require(isinstance(obj, dict) and obj.keys() == {*fields, *other.split()}
            and all(nonblank(obj[k]) for k in fields),
            f"{label}: expected nonblank {text}" + (f" and fields {other}" if other else "")
            if text else f"{label}: expected fields {other}")


def day(value):
    require(nonblank(value), "expected YYYY-MM-DD")
    parsed = date.fromisoformat(value)
    require(parsed.isoformat() == value, f"expected YYYY-MM-DD, got {value}")
    return parsed


def utc_time(value) -> datetime:
    require(nonblank(value) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value, re.ASCII),
            "expected a UTC timestamp YYYY-MM-DDTHH:MM:SS[.ffffff]Z")
    pattern = "%Y-%m-%dT%H:%M:%S.%fZ" if "." in value else "%Y-%m-%dT%H:%M:%SZ"
    return datetime.strptime(value, pattern).replace(tzinfo=timezone.utc)


def digest(obj):
    try:
        canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, RecursionError) as exc:
        raise ValueError(f"cannot represent as canonical JSON: {exc}") from exc
    return sha256(canonical.encode()).hexdigest()


def valid_sha256(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def names(values, label):
    require(isinstance(values, list) and values and all(map(nonblank, values)),
            f"{label}: expected a nonempty list of nonblank strings")
    unique = set(values)
    require(len(unique) == len(values), f"{label}: duplicate entry")
    return unique


def validate_device(device):
    record(device, "device", "", "refresh_hz dpr scale viewport forced_colors reduced_motion")
    for key in ("refresh_hz", "dpr"):
        number(device[key], f"device.{key}", positive=True)
    require(number(device["scale"], "device.scale") >= 1, "device.scale must be at least 1")
    viewport = device["viewport"]
    record(viewport, "device.viewport", "", "w h")
    require(all(type(size) is int and size > 0 for size in viewport.values()),
            "device.viewport needs positive integer CSS dimensions")
    for key in ("forced_colors", "reduced_motion"):
        require(isinstance(device[key], bool), f"device.{key} must be a boolean")


def validate_expected(expected):
    record(expected, "expected", "", "items actions events")
    items, actions, events = expected["items"], expected["actions"], expected["events"]
    require(isinstance(items, dict) and all(nonblank(key) and kind in ("text", "ui") for key, kind in items.items()),
            "expected.items must map nonblank IDs to text or ui")
    require(isinstance(actions, dict) and all(nonblank(key) and valid_action_mode(mode)
                                              for key, mode in actions.items()),
            "expected.actions needs nonblank IDs mapped to undo, confirm with target/loss/control, or an ordered "
            "concurrent/resolve write plan with conflict units; only shared units require an approved resolution")
    require(isinstance(events, dict) and events.keys() <= {"command", "frame", "input"},
            "expected.events must map command, frame or input to event IDs")
    for kind, ids in events.items():
        names(ids, f"expected.events.{kind}")


def expand_exclusions(plan, rules, today):
    """Apply each shared approval only to its named scopes, leaving the pinned plan intact."""
    shared, scopes = plan.get("shared_exclusions"), plan.get("scopes")
    require(isinstance(shared, dict), "plan.shared_exclusions must be an object")
    require(isinstance(scopes, dict), "plan.scopes must be an object")
    if not shared:
        return plan
    expanded = scopes.copy()
    for rid, entry in shared.items():
        label = f"shared_exclusions/{rid}"
        require(rid in rules, f"{label}: not an adopted rule")
        record(entry, label, "reason reviewer expires", "scopes")
        require(today <= day(entry["expires"]), f"{label}: expired")
        targets = names(entry["scopes"], f"{label} scopes")
        require(len(targets) >= 2 and targets <= scopes.keys() and targets.isdisjoint(("all", "*")),
                f"{label}: name at least two distinct known scopes without wildcards")
        approval = {k: entry[k] for k in ("reason", "reviewer", "expires")}
        for scope in entry["scopes"]:
            spec = expanded[scope]
            if spec is scopes[scope]:
                require(isinstance(spec, dict) and isinstance(spec.get("exclude"), dict)
                        and isinstance(spec.get("exceptions"), dict), f"{scope}: expected exclude and exceptions objects")
                spec = expanded[scope] = spec | {"exclude": spec["exclude"].copy()}
            require(rid not in spec["exclude"] and rid not in spec["exceptions"],
                    f"{label}: overlaps a local exclusion or exception in {scope}")
            spec["exclude"][rid] = approval
    return plan | {"scopes": expanded}


def validate_privacy(plan, run, today):
    policy, review = plan.get("privacy"), run.get("privacy")
    record(policy, "plan privacy", "reviewer purpose retain_until")
    record(review, "run privacy", "reviewer", "synthetic_or_redacted")
    require(review["synthetic_or_redacted"] is True, "run privacy: evidence must be synthetic or redacted")
    deadline = day(policy["retain_until"])
    require(today <= deadline, "plan privacy: retention expired")
    require(utc_time(run.get("captured_at")).date() <= deadline, "plan privacy: retain_until predates capture")


def identity(value, role):
    require(nonblank(value), f"expected a nonblank {role} identity")
    return "".join(normalize("NFKC", value).split()).casefold()


def _review(obj, label, operators):
    require(isinstance(obj, dict), f"{label}: expected an object")
    reviewer = identity(obj.get("reviewer"), f"{label} reviewer")
    require(reviewer not in operators, f"{label}: reviewer must differ from implementer and collectors")


def governance(approval, plan_sha256, inventory, plan, primary, repeat, old, now, *, run_sha256, repeat_sha256):
    """Bind both captures to prior approval and advance the validated receipt's disposal ledger."""
    record(approval, "approval", "plan_sha256 approved_at reviewer", "disposals")
    require(approval["plan_sha256"] == plan_sha256, "approval: plan_sha256 mismatch")
    approved = utc_time(approval["approved_at"])
    require(utc_time(inventory["built_at"]) <= approved <= now,
            "approval: approved_at predates built_at or is in the future")

    prior = old["pending_disposals"] if old is not None else {}
    pending = {}
    operators = {identity(inventory["implementer"], "implementer")}
    for label, run, pin in (("primary", primary, run_sha256), ("repeat", repeat, repeat_sha256)):
        if run is None:
            continue
        require(run.get("plan_sha256") == plan_sha256, f"{label}: plan_sha256 mismatch")
        captured = utc_time(run["captured_at"])
        require(approved < captured, f"{label}: approved_at must precede captured_at")
        require(captured <= now, f"{label}: capture is in the future")
        operators.add(identity(run["collector"], "collector"))
        require(pin not in prior and pin not in pending, f"{label}: reused run_sha256")
        pending[pin] = plan["privacy"]["retain_until"]
    _review(approval, "approval", operators)

    disposals = approval["disposals"]
    require(isinstance(disposals, dict) and disposals.keys() <= prior.keys(),
            "approval: disposals may name only outstanding prior runs")
    if disposals:
        issued = day(old["date"])
        latest = utc_time(old["captured_at"])
        if old["repeat"] is not None:
            latest = max(latest, utc_time(old["repeat"]["captured_at"]))
        records = set()
        for pin, entry in disposals.items():
            label = f"disposal/{pin}"
            record(entry, label, "disposed_at reviewer record_sha256")
            _review(entry, label, operators)
            disposed = utc_time(entry["disposed_at"])
            require(issued <= disposed.date() and latest <= disposed <= now,
                    f"{label}: disposed_at predates baseline or is in the future")
            audit = entry["record_sha256"]
            require(valid_sha256(audit) and audit not in records and audit not in prior and audit not in pending,
                    f"{label}: expected a distinct deletion record_sha256")
            records.add(audit)

    today = now.date()
    for pin, deadline in prior.items():
        if pin not in disposals:
            require(today <= day(deadline), f"{pin}: retention expired, missing disposal record")
            pending[pin] = deadline
    return pending
