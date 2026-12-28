"""Bind each approved workflow to one ordered trace of actual transitions."""
from primitives import array, milliseconds, nonblank, parse_json, records, same_state
from . import graphcheck
from .observations import artifact
from .scopecheck import digest, names, record, require


_RULES = {
    "collapse": "shape-aggregation",
    "copy": "shape-identity-stability",
    "port-reorder": "shape-identity-stability",
    "port-delete": "shape-identity-stability",
    "port-incompatible": "shape-identity-stability",
    "move": "shape-groups",
    "route": "space-no-overlap",
}


def _operations(case):
    """Capabilities come from the approved build, not the observed commands."""
    raw = case.get("graph_operations", [])
    approved = set() if raw == [] else names(raw, "graph_operations")
    require(approved <= _RULES.keys(), "graph_operations: unknown operation")
    planned = {f"port-{step['edit']}" if step["kind"] == "ports" else step["kind"]
               for step in case["flow"] if step["kind"] != "state"}
    if approved != planned:
        raise ValueError(f"graph_operations: missing steps {sorted(approved - planned)}, "
                         f"unapproved steps {sorted(planned - approved)}")
    return approved


def validate_flow(case):
    """Check the inventory independently of the trace, including all known state boundaries."""
    flow = records(case, "flow")
    require(flow, "flow must contain at least one step")
    previous, changed = None, False
    for i, step in enumerate(flow):
        label = f"flow[{i}]"
        kind = step.get("kind")
        if kind == "state":
            invariant = "invariant" in step
            record(step, label, "id kind", "before after invariant" if invariant else "before after")
            before, after = step["before"], step["after"]
            require(isinstance(before, dict) and before and isinstance(after, dict) and after,
                    f"{label}: before and after must be nonempty state objects")
            if invariant:
                require(step["invariant"] in ("ignored-callback", "duplicate-submission") and same_state(before, after),
                        f"{label}: approved invariant must preserve state")
            else:
                require(not same_state(before, after), f"{label}: state must change")
                changed = True
        else:
            require(nonblank(kind) and kind in graphcheck.KINDS, f"{label}: unknown operation")
            require(i or "before" in step, f"{label}: approve the initial graph in before")
            graphcheck.validate(step)
            changed = True
        if previous is not None and "before" in step:
            require(same_state(previous, step["before"]), f"{label}: broken state continuity")
        previous = step.get("after")
    require(changed, "flow must exercise a state change, not just invariants")
    _operations(case)
    graphcheck.validate_sequence(flow)


def validate_coverage(cases, scopes, rules):
    """Capabilities constrain the workflow, never the separate per-rule evidence."""
    aggregation = collapse = False
    for scope, spec in scopes.items():
        applicable = rules.keys() - spec["exclude"].keys()
        case = cases[scope]
        if applicable & {"shape-aggregation", "shape-identity-stability", "shape-groups"}:
            require("graph_operations" in case, f"{scope}: approve graph_operations, even for read-only views")
        operations = _operations(case)
        for operation in operations:
            rule = _RULES[operation]
            require(rule in applicable, f"{scope}: flow {operation} requires applicable {rule}")
        aggregation |= "shape-aggregation" in applicable
        collapse |= "collapse" in operations
    require(not aggregation or collapse, "shape-aggregation: missing collapse in an applicable flow")


def _verify_flow(case, scope, run, root, certificates):
    """Replay one active scope against its already validated inventory flow."""
    label = f"{scope} flow"
    ref = run["flows"][scope]
    record(ref, label, "artifact sha256")
    proof = parse_json(artifact(root, ref))
    record(proof, label, "scope case_sha256 build capture_id", "steps")
    for key, value in (("scope", scope), ("case_sha256", digest(case)),
                       ("build", run["build"]), ("capture_id", run["capture_id"])):
        require(proof[key] == value, f"{label}: {key} mismatch")

    flow, rows = case["flow"], array(proof, "steps")
    require(len(rows) == len(flow), f"{label}: trace must cover exactly the approved steps")
    previous, last_ms = None, -1
    issued = set() if "copy" in case.get("graph_operations", ()) else None
    queries = []
    for step, row in zip(flow, rows):
        where = f"{label}/{step['id']}"
        require(isinstance(row, dict) and row.get("id") == step["id"], f"{where}: unexpected step or order")
        ms = milliseconds(row, "ms", where)
        require(ms > last_ms, f"{where}: ms must strictly increase")
        if previous is not None:
            require(same_state(row.get("before"), previous), f"{where}: broken state continuity")
        if "before" in step:
            require(same_state(row.get("before"), step["before"]), f"{where}: before differs from approval")
        if step["kind"] == "state":
            record(row, where, "id", "ms before after")
            require(same_state(row["after"], step["after"]), f"{where}: after differs from approval")
            if issued is not None:
                graphcheck.remember_ids(row["before"], issued)
        else:
            results = graphcheck.verify(step, row, issued=issued, certificates=certificates)
            if step["kind"] == "collapse":
                queries.extend(results)
        previous, last_ms = row["after"], ms
    return queries


def verify_flows(cases, active, run, root, *, certificates=None, primary_queries=None):
    """Check every query locally; pool scenario coverage only within this capture."""
    queries = {}
    for scope in active:
        results = _verify_flow(cases[scope], scope, run, root, certificates)
        if primary_queries is not None:
            require(results == primary_queries.get(scope, []),
                    f"{scope}: repeat changed the approved collapse query witnesses")
        if results:
            queries[scope] = results
    # A partial repeat reproduces exactly its own queries, not the missing scopes' witnesses.
    if queries and (primary_queries is None or queries.keys() == primary_queries.keys()):
        kinds = {kind for results in queries.values() for kind in results}
        require({"through", "disconnected"} <= kinds,
                "exercise both a real path and disconnected group members in the same run")
    return queries
