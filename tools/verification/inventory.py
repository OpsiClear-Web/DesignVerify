"""Independent build inventory validation (separated from leaf scopecheck.py to prevent cycles)."""
from collections import defaultdict
from datetime import datetime
import re
from unicodedata import normalize

from primitives import nonblank
from .runtime import validate_delivery, validate_recipe
from .scopecheck import (
    _DIMENSIONS, _SURFACES, _TAGS, _review, digest, identity, names, record,
    require, utc_time, validate_device, validate_expected,
)
from .workflow import validate_flow


def inventory_cases(inventory, *, captured_at: datetime | None = None) -> dict[str, str]:
    """Check the inventory independently, including when authoring the plan."""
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
        require(any(conditions.items() <= sample.items() for sample in high_risk[workflow]),
                f"risk {i}: no high-risk case for {workflow} covers {conditions}")
    return hashes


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
