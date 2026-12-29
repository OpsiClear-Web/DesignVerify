"""Preapproved interactions whose outcomes need a separate, reviewed capture."""
from primitives import parse_json
from .observations import artifact
from .scopecheck import day, record, require


# A condition is an explicit token in an approved inventory label, not an
# inference from free text. Device flags instead come from the verified setup.
_INTERACTIONS = {
    "text-scaling-fixed-cards": (
        ["type-user-scaling", "space-card-height"], {"accessibility": "text-200%"},
        "Double text size in a default-height card. Rows expand; no text clips or covers controls, "
        "and every action remains reachable."),
    "focus-virtualized-list": (
        ["state-focus-recovery", "state-focus-visible"], {"input": "keyboard", "data": "virtualized"},
        "Scroll a keyboard-focused row out of the rendered window and back. Focus remains visible on "
        "the same logical item or its documented fallback, never a recycled row; navigation continues there."),
    "reduced-motion-progress": (
        ["time-motion", "time-response-tiers"], {"device": "reduced_motion"},
        "Run a task lasting over a second with reduced motion. Labelled progress remains perceptible "
        "without animation and changes to the actual completion or failure state."),
    "restored-selection-revoked-permissions": (
        ["state-persistence", "state-permissions"], {"lifecycle": "revoked-restore"},
        "Select an object, revoke access while away and return. Restoration drops the forbidden selection "
        "without revealing the object or enabling actions on it; permitted selections survive."),
    "undo-concurrent-edit": (
        ["state-undo-over-confirm", "state-edit-conflict"], {"environment": "concurrent"},
        "Undo after a second editor saves. Check both write histories: reverse only independent local edits. "
        "For a shared conflict unit, show both versions without overwriting and activate the approved resolution. "
        "Reload and verify the committed state, including all independent remote edits."),
    "aggregation-search": (
        ["shape-aggregation", "state-search-semantics"], {"data": "aggregated"},
        "Search a filtered graph with a matching member in a collapsed group. In-scope matches are "
        "discoverable, and their IDs and counts agree with source data before and after expansion."),
    "semantic-forced-colors": (
        ["color-not-alone", "color-forced-colors"], {"device": "forced_colors"},
        "Force system colours on distinct colour-coded statuses. Labels or symbols still distinguish "
        "every status when their colours coincide."),
    "offline-retry-duplicate": (
        ["state-offline", "state-duplicate-submission"], {"environment": "offline"},
        "Queue an edit offline, reconnect, lose its acknowledgement and retry. The UI stays pending "
        "until confirmation and the authoritative record shows exactly one committed effect."),
}
SCENARIOS = {sid: dict(rules=rules, outcome=outcome) for sid, (rules, _, outcome) in _INTERACTIONS.items()}


def _scope(sid, approval, scopes, cases, today):
    if not isinstance(approval, dict) or "scope" not in approval:
        record(approval, sid, "reason reviewer expires")
        require(today <= day(approval["expires"]), f"{sid}: scenario exclusion expired")
        return None
    record(approval, sid, "scope")
    scope = approval["scope"]
    require(scope in cases and scope in scopes, f"{sid}: unknown scope {scope}")
    case = cases[scope]
    require("high-risk" in case["tags"], f"{sid}: {scope} must be high-risk")
    rules, conditions, _ = _INTERACTIONS[sid]
    for rid in rules:
        require(rid not in scopes[scope]["exclude"], f"{sid}: {scope} excludes {rid}")
    for axis, token in conditions.items():
        if axis == "device":
            require(case["device"][token] is True, f"{sid}: requires device.{token}=true")
        else:
            require(token in case["conditions"][axis].split(), f"{sid}: requires {axis} token {token}")
    if sid == "undo-concurrent-edit":
        require(any(isinstance(mode, dict) and mode["mode"] in ("concurrent", "resolve")
                    for mode in case["expected"]["actions"].values()),
                f"{sid}: {scope} needs an approved concurrent action")
    return scope


def scenario_scopes(plan, cases, today):
    """Bind every policy scenario to a qualifying case or a current exclusion."""
    approvals = plan.get("scenarios")
    require(isinstance(approvals, dict) and approvals.keys() == SCENARIOS.keys(),
            "plan.scenarios must cover exactly the policy scenarios")
    return {sid: _scope(sid, approval, plan["scopes"], cases, today) for sid, approval in approvals.items()}


def _proof(root, row, binding):
    record(row, "review", "artifact sha256 reviewer")
    proof = parse_json(artifact(root, row))
    record(proof, "proof", "build capture_id scope case_sha256 scenario procedure observed attachment sha256 result")
    for key, value in binding.items():
        require(proof[key] == value, f"proof {key} mismatch")
    require(proof["result"] == "PASS", "scenario did not PASS")
    artifact(root, {"artifact": proof["attachment"], "sha256": proof["sha256"]})


def verify_scenarios(scenarios, run, hashes, root):
    """Check this capture against the approved scenario scopes and inventory hashes."""
    reviews = run.get("scenarios")
    require(isinstance(reviews, dict), "run.scenarios must be an object")
    for sid, scope in scenarios.items():
        if scope is None:
            require(sid not in reviews, f"{sid}: unexpected review for excluded scenario")
            continue
        require(sid in reviews, f"{sid}: missing scenario review")
        try:
            _proof(root, reviews[sid], dict(build=run["build"], capture_id=run["capture_id"],
                                           scope=scope, case_sha256=hashes[scope], scenario=sid))
        except (ValueError, OSError, RuntimeError) as exc:
            raise ValueError(f"{sid}: {exc}") from exc
    require(reviews.keys() <= scenarios.keys(), "run.scenarios includes an unknown scenario")
