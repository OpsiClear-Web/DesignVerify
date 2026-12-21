"""Bind release scopes and reviewers to an independent build inventory."""
import json
import re
from collections import defaultdict
from datetime import date, datetime, timezone
from hashlib import sha256
from unicodedata import normalize

from measure import nonblank, number, valid_action_mode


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


def inventory_cases(inventory, *, captured_at: datetime | None = None) -> dict[str, str]:
    """Check the inventory independently, including when authoring the plan."""
    from .workflow import validate_flow

    record(inventory, "inventory", "product build implementer built_at",
           "screens components workflows support cases risks delivery")
    built_at = utc_time(inventory["built_at"])
    if captured_at is not None:
        require(captured_at >= built_at, "run captured_at predates inventory built_at")
    support, cases, delivery = inventory["support"], inventory["cases"], inventory["delivery"]
    require(isinstance(support, dict) and support.keys() == set(_DIMENSIONS.split()),
            f"inventory support: expected {_DIMENSIONS}")
    require(isinstance(cases, dict) and cases, "inventory needs at least one case")
    require(isinstance(delivery, dict) and delivery.keys() <= cases.keys(),
            "inventory delivery must map browser scopes to manifests")
    expected = {key: names(inventory[key + "s"], key + "s") for key in _SURFACES}
    expected.update((key, names(values, key)) for key, values in support.items())
    expected["tags"] = _TAGS

    # Require complete coverage along each axis, not the Cartesian product.
    covered = {key: set() for key in expected}
    displays, accessibility = {}, {}
    high_risk = defaultdict(list)
    hashes = {}
    for scope, case in cases.items():
        require(nonblank(scope) and scope != "@build", "inventory needs a nonblank scope other than @build")
        graph = " graph_operations" if isinstance(case, dict) and "graph_operations" in case else ""
        record(case, scope, "screen component workflow", "conditions tags device expected browser flow" + graph)
        conditions, device = case["conditions"], case["device"]
        record(conditions, f"{scope} conditions", _DIMENSIONS)
        validate_device(device)
        display = conditions["display"]
        for hz in re.findall(r"(?<!\d)(\d+(?:\.\d+)?)\s*hz", normalize("NFKC", display), re.IGNORECASE):
            require(float(hz) == device["refresh_hz"], f"{scope}: display {display} contradicts device.refresh_hz")
        params = (device["refresh_hz"], device["dpr"], device["scale"], device["viewport"])
        require(displays.setdefault(display, params) == params, f"{scope}: inconsistent display {display}")
        label = conditions["accessibility"]
        flags = (device["forced_colors"], device["reduced_motion"])
        require(accessibility.setdefault(label, flags) == flags, f"{scope}: inconsistent accessibility {label}")
        validate_expected(case["expected"])
        validate_flow(case)
        browser = case["browser"] is not None
        require(browser == (scope in delivery), f"{scope}: inventory delivery must cover exactly the browser scopes")
        if browser:
            from .runtime import validate_delivery, validate_recipe

            validate_recipe(case)
            validate_delivery(delivery[scope])
        for key in _SURFACES:
            covered[key].add(case[key])
        for key, value in conditions.items():
            covered[key].add(value)
        tags = names(case["tags"], f"{scope} tags")
        covered["tags"].update(tags)
        if "high-risk" in tags:
            high_risk[case["workflow"]].append(conditions)
        hashes[scope] = digest(case)
    for key, declared in expected.items():
        seen = covered[key]
        if seen != declared:
            raise ValueError(f"inventory {key}: uncovered {sorted(declared - seen)}, unknown {sorted(seen - declared)}")

    risks = inventory["risks"]
    require(isinstance(risks, list) and risks, "inventory risks must be a nonempty list")
    for i, risk in enumerate(risks):
        record(risk, f"risk {i}", "workflow", "conditions")
        workflow, conditions = risk["workflow"], risk["conditions"]
        require(isinstance(conditions, dict) and len(conditions) >= 2 and all(map(nonblank, conditions.values())),
                f"risk {i}: expected at least two conditions")
        # Matching a single validated case also guarantees every axis/value is supported.
        require(any(conditions.items() <= sample.items() for sample in high_risk[workflow]),
                f"risk {i}: no high-risk case for {workflow} covers {conditions}")
    return hashes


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


def validate_inventory(inventory, plan, run) -> dict[str, str]:
    require(isinstance(plan, dict) and isinstance(run, dict), "expected plan and run objects")
    require(nonblank(run.get("capture_id")), "run needs a nonblank capture_id")
    hashes = inventory_cases(inventory, captured_at=utc_time(run.get("captured_at")))
    require(inventory["product"] == plan.get("product") == run.get("product") and inventory["build"] == run.get("build"),
            "inventory product or build mismatch")
    scopes = plan.get("scopes")
    require(isinstance(scopes, dict) and scopes.keys() == hashes.keys(), "plan scopes must exactly match inventory cases")
    implementer = identity(inventory["implementer"], "implementer")
    collector = identity(run.get("collector"), "collector")
    require(implementer != collector, "implementer and collector must be distinct")

    operators = (implementer, collector)

    def approvals(group, label, *, allow_scope=False):
        require(isinstance(group, dict), f"{label}: expected an object")
        for key, approval in group.items():
            if allow_scope and isinstance(approval, dict) and approval.keys() == {"scope"}:
                continue
            _review(approval, f"{label}/{key}", operators)

    rows = run.get("observations")
    require(isinstance(rows, list), "observations must be a list")
    for i, row in enumerate(rows):
        _review(row, f"observation {i}", operators)
    _review(plan.get("privacy"), "plan privacy", operators)
    _review(run.get("privacy"), "run privacy", operators)
    approvals(plan.get("sources"), "sources")
    approvals(plan.get("scenarios"), "plan scenarios", allow_scope=True)
    approvals(run.get("scenarios"), "run scenarios")
    for scope, spec in scopes.items():
        require(isinstance(spec, dict), f"{scope}: expected a scope object")
        for kind in ("exclude", "exceptions"):
            approvals(spec.get(kind), f"{scope} {kind}")
    for kind in ("feedback", "migration"):
        require(kind in plan, f"plan needs {kind}")
        if plan[kind] is not None:
            _review(plan[kind], kind, operators)
    return hashes
