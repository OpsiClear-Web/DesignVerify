# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6", "fonttools==4.61.1"]
# ///
"""Decide a release from an independently approved plan, inventory and pinned captures."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time, timezone
from hashlib import sha256
from itertools import chain
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
import catalog as catalog_mod
import formal_release
from decisions import load_decisions
from measure import INVENTORIES, MEASURED, TIMING, TRIALS
from primitives import exact, nonblank as text, number, parse_json
from policy import LIMITS
import profile_checks
from rulebook import basis
from verification import continuity, workflow
from verification.observations import (
    artifact, browser_contrast, evaluate, pinned, protocol_digest,
    required_score, validate_assertions, validate_assignments, validate_expectations,
)
from verification.runtime import verify_runtime
from verification.scenarios import SCENARIOS, verify_scenarios
from verification.inventory import inventory_cases, validate_inventory
from verification.scopecheck import (
    day, digest, expand_exclusions, governance, identity, record, require,
    utc_time, validate_privacy,
)


VERIFIER = (
    "tools/catalog.py", "tools/primitives.py", "tools/tbox.py",
    "tools/profile_checks.py", "tools/capture.py", "tools/decisions.py", "tools/rulebook.py",
    "tools/ontology.py", "tools/calculus.py",
    "tools/formal_release.py", "tools/measure.py", "tools/policy.py", "tools/release.py",
    "tools/verification/__init__.py", "tools/verification/continuity.py", "tools/verification/fontcheck.py",
    "tools/verification/graphcheck.py", "tools/verification/inventory.py", "tools/verification/observations.py",
    "tools/verification/runtime.py", "tools/verification/scenarios.py", "tools/verification/scopecheck.py",
    "tools/verification/surface.js", "tools/verification/timing.py", "tools/verification/workflow.py",
)


def build_case(build_id):
    return digest({"build": build_id, "rule": "color-tokens"})


def _required_evidence(rid, method):
    """The raw measurement or attestation required regardless of any optional model."""
    if series := TRIALS.get(rid):
        return f"Raw {series} trials (literal answers or null)"
    if kinds := TIMING.get(rid):
        outcomes = " with outcomes" if "command" in kinds else ""
        return f"Raw {' and '.join(sorted(kinds))} events{outcomes}"
    inventory = INVENTORIES.get(rid)
    if inventory == "actions":
        return "Raw before/after states and safeguard records"
    if inventory == "items":
        return "Raw contrast items for native cases, browser capture only for web"
    if method == "auto":
        return "External assertions against approved values"
    if method == "user-test":
        return "Completion per assigned attempt and a reviewed attachment"
    return "Procedure, observations and a reviewed attachment"


def digests(catalog, decisions=(), *, details=False):
    from formal import SOURCES
    from rulebook import proof_ceiling, verification_calculus

    _, _, principles, evidence, checks, rules = catalog
    live = {}
    for rid, rule in rules.items():
        if not profile_checks.adopted(rule):
            continue
        method = rule["check"]
        sources = set(rule.get("evidence", ()))
        sources.update(checks[method].get("evidence", ()))
        for pid in rule["principles"]:
            sources.update(principles[pid].get("measure", {}).get("evidence", ()))
        entry = live[rid] = {"level": rule["level"], "method": method, "sources": sorted(sources),
                             "basis": "measured" if rid in MEASURED else "attested",
                             "tier": rule.get("tier"), "axiom": rule.get("axiom"),
                             "proof_ceiling": proof_ceiling(rule),
                             "verification_calculus": verification_calculus(rule)}
        if "model" in rule:
            entry["model"] = rule["model"]
        if details:
            entry.update(metric=rule["metric"], rule_basis=basis(rule, evidence),
                         direct_sources=rule.get("evidence", []), model_theorems=rule.get("proofs", []),
                         required_evidence=_required_evidence(rid, method))
    for decision in decisions:
        for rid in decision["rules"]:
            live[rid]["design_scope"] = decision.get("when", "universal")
    verifier = {name: sha256((catalog_mod.ROOT / name).read_bytes()).hexdigest() for name in chain(VERIFIER, SOURCES)}
    return {"policy_sha256": digest((*catalog, decisions, LIMITS, verifier)), "rules": live, "scenarios": SCENARIOS,
            "sources": {eid: digest(source) for eid, source in evidence.items()}}


def applicability(scopes, cases, rules, today):
    """Index applicable checks and bind each to its approved protocol, if any."""
    expected = {}
    for scope, spec in scopes.items():
        keys = {"exclude", "exceptions", "studies", "assertions", "outcomes"}
        require(keys <= spec.keys() <= keys | {"traces"} and all(isinstance(v, dict) for v in spec.values()),
                f"{scope}: expected exclude, exceptions, studies, assertions, outcomes and optional traces objects")
        require(not spec["exclude"].keys() & spec["exceptions"].keys(),
                f"{scope}: cannot exclude and except the same rule")
        for kind in ("exclude", "exceptions"):
            for rid, approval in spec[kind].items():
                label = f"{scope}/{rid} {kind}"
                require(rid in rules, f"{label}: not an adopted rule")
                require(kind == "exclude" or rules[rid]["level"] == "should", f"{label}: cannot waive a must")
                record(approval, label, "reason reviewer expires")
                require(today <= day(approval["expires"]), f"{label}: expired")
        applicable = rules.keys() - spec["exclude"].keys()
        require(applicable, f"{scope}: no applicable rules")
        validate_assertions(spec, rules, applicable)
        validate_expectations(cases[scope], spec, rules, applicable)
        traces = spec.get("traces", {})
        trials = applicable & TRIALS.keys()
        require(spec["studies"].keys() == {TRIALS[rid] for rid in trials},
                f"{scope}: studies must cover exactly the applicable trial series")
        for rid in applicable:
            if rid in trials:
                required_score(rid, spec["studies"])
                signature = protocol_digest(spec["studies"][TRIALS[rid]])
            elif rid in spec["outcomes"]:
                signature = protocol_digest(spec["outcomes"][rid])
            elif rid in spec["assertions"]:
                signature = digest(spec["assertions"][rid])
            else:
                signature = None
            if rid in traces:
                signature = digest({"protocol_sha256": signature, "via": rules[rid]["model"]["via"],
                                    "trace": traces[rid]})
            expected[scope, rid] = signature
    return expected


def case_profiles(profile, graph, cases, errors):
    """Retain the whole-profile gate and recheck display-dependent limits per approved display."""
    def check(p, rules, prefix):
        errors.extend(f"{prefix}{rid}: profile {status}: {detail}" for status, rid, detail in profile_checks.check_profile(p, rules)
                      if status not in ("PASS", "REVIEW"))

    check(profile, graph, "")
    dependent = {rid: rule for rid, rule in graph.items()
                 if any(path.startswith("display.") for path in rule.get("params", ()))}
    profiles = {}
    for case in cases.values():
        display = case["conditions"]["display"]
        if display not in profiles:
            device = case["device"]
            factor = exact(device["dpr"]) * exact(device["scale"])
            settings = dict(refresh_hz=device["refresh_hz"], dpr_min=device["dpr"], scale_factors=[factor])
            profiles[display] = profile | {"display": settings}
            check(profiles[display], dependent, f"{display}/")
    return profiles


def source_errors(reviews, hashes, required, today):
    require(isinstance(reviews, dict) and reviews.keys() <= hashes.keys(), "expected reviews keyed by source ID")
    for eid in sorted(required | reviews.keys()):
        if eid not in reviews:
            yield f"{eid}: missing source review"
            continue
        review = reviews[eid]
        record(review, eid, "sha256 reviewer reviewed expires")
        if review["sha256"] != hashes[eid]:
            yield f"{eid}: source changed since review"
        if not day(review["reviewed"]) <= today <= day(review["expires"]):
            yield f"{eid}: source review not current"


def observations(run, rules, expected, hashes, active):
    for row in run["observations"]:
        record(row, "observation", "scope rule build method reviewer artifact sha256 result", "effort_minutes")
        scope, rid = key = row["scope"], row["rule"]
        if key == ("@build", "color-tokens") and row["method"] == "auto":
            # Even a partial repeat may only reuse a genuinely build-wide assertion.
            require(len({signature for (_, r), signature in expected.items() if r == rid}) == 1,
                    "@build/color-tokens needs identical approved assertions and traces across applicable cases")
            scopes = [s for s in active if (s, rid) in expected]
            require(scopes, f"{key}: unexpected observation")
            binding = build_case(run["build"])
        else:
            require(scope in active and key in expected, f"{key}: unexpected observation")
            scopes, binding = (scope,), hashes[scope]
        require(row["build"] == run["build"] and row["method"] == rules[rid]["method"],
                f"{key}: wrong build or method")
        require(row["result"] in ("PASS", "FAIL"), f"{key}: expected PASS or FAIL")
        require(number(row["effort_minutes"], "effort_minutes") >= 0, "effort_minutes must be nonnegative")
        row["capture_id"] = run["capture_id"]
        yield row, scopes, binding


def assess(key, spec, row, passed, verdict, errors):
    scope, rid = key
    label = f"{scope}/{rid}"
    if rid in spec["exclude"]:
        return "EXCLUDED"
    if row is None:
        errors.append(f"{label}: missing observation")
        return "MISSING"
    if verdict is None:
        return "INVALID"
    # A verified browser runtime supplies contrast directly, without a reviewer vote.
    rejected = row.get("result") == "FAIL"
    if passed and not rejected:
        return "PASS"
    if rid in spec["exceptions"]:
        return "EXCEPTION"
    if rejected:
        reason = "reviewer reported FAIL"
    elif verdict.get("trace_passed") is False:
        reason = "observations do not satisfy the approved trace"
    elif verdict["score"] is not None:
        protocol = spec["studies"][TRIALS[rid]] if rid in TRIALS else spec["outcomes"].get(rid)
        if protocol and verdict["participant_score"] < protocol["min_participant_success"]:
            reason = (f"participant_score {verdict['participant_score']} below "
                      f"min_participant_success {protocol['min_participant_success']}")
        elif protocol and verdict["score"] >= protocol["minimum"]:
            reason = "unrounded success fraction below minimum or min_participant_success"
        else:
            minimum = protocol["minimum"] if protocol else 1
            reason = f"score {verdict['score']} below {minimum}"
    else:
        reason = "observations do not match approved assertions"
    if not passed and "command_misses" in verdict:
        from measure import command_summary

        reason += f"; {command_summary(verdict['command_misses'])}"
    errors.append(f"{label}: {reason}")
    return "FAIL"


def findings(scopes, rules, hashes, expected, checked, errors):
    current = {}
    ordered = sorted(scopes.items())
    # Musts first; every applicable rule stands independently, including profile passes.
    for rid in sorted(rules, key=lambda r: (rules[r]["level"], r)):
        rule = rules[rid]
        for scope, spec in ordered:
            key = scope, rid
            row, passed, verdict = checked.get(key, (None, None, None))
            current[key] = {
                "scope": scope, "rule": rid, "level": rule["level"], "method": rule["method"],
                "status": assess(key, spec, row, passed, verdict, errors),
                "case_sha256": hashes[scope], "protocol_sha256": expected.get(key),
                "artifact_sha256": row["sha256"] if row else None,
                **(verdict or {"basis": rule["basis"], "score": None, "samples": None,
                               "participants": None, "interval": None, "proof_sha256": None}),
            }
            if key in expected and rule["method"] == "user-test":
                current[key].update(continuity.study_history(spec, rid))
                if verdict is None:
                    current[key]["participant_score"] = None
    return current


def independent(primary, repeat):
    first, second = (identity(run["collector"], "collector") for run in (primary, repeat))
    require(first != second, "repeat needs an independent collector")
    for run, other in ((primary, second), (repeat, first)):
        for row in chain(run["observations"], run["scenarios"].values(), (run["privacy"],)):
            require(identity(row["reviewer"], "reviewer") != other, "neither collector may review either run")


def repeat_problem(primary, repeat):
    if primary["status"] != repeat["status"]:
        return "repeat status differs"
    if primary.get("trace_passed") != repeat.get("trace_passed"):
        return "repeat trace result differs"
    if "margin" in primary:
        if primary["status"] != "PASS":
            return "repeated user tests must both PASS independently"
        for field, total in (("score", "samples"), ("participant_score", "participants")):
            first, second = primary[field], repeat[field]
            if continuity.exceeds_margin(max(first, second), min(first, second), primary["margin"], primary[total]):
                return f"repeat {field} differs by more than the approved margin {primary['margin']}"
    elif primary["score"] != repeat["score"]:
        return "repeat score differs"
    elif primary.get("command_misses") != repeat.get("command_misses"):
        return "repeat command outcomes differ"
    return None


def planned_retests(feedback):
    """Only the procedure and prior finding can be approved before the new capture."""
    fixes = {}
    if feedback is not None:
        record(feedback, "feedback", "build reviewer", "items")
        require(isinstance(feedback["items"], list), "feedback items must be a list")
        for item in feedback["items"]:
            if isinstance(item, dict) and item.get("action") == "fix":
                record(item, "feedback item", "scope rule kind action reason owner", "retest")
                record(item["retest"], "planned retest", "prior_artifact_sha256 procedure")
                key = item["scope"], item["rule"], item["kind"]
                require(key not in fixes, f"{key}: duplicate planned retest")
                fixes[key] = item["retest"]
    return fixes


def decide(args, catalog, today, *, decisions=(), certificates=None):
    now = today if isinstance(today, datetime) else datetime.combine(today, time.max, timezone.utc)
    today = now.date()
    profile, _, _, evidence, _, graph = catalog
    policy = digests(catalog, decisions)
    rules = policy["rules"]
    approval = parse_json(pinned(args.approval, args.approval_sha256, "approval"))
    require(isinstance(approval, dict), "approval: expected an object")
    plan_sha256 = approval.get("plan_sha256")
    plan = parse_json(pinned(args.plan, plan_sha256, "plan"))
    record(plan, "plan", "product profile inventory_sha256",
           "scopes shared_exclusions sources scenarios repeat privacy baseline migration feedback")
    plan = expand_exclusions(plan, rules, today)
    inventory = parse_json(pinned(args.inventory, plan["inventory_sha256"], "inventory"))
    fixes = planned_retests(plan["feedback"])

    def load_run(path, pin, label):
        run = parse_json(pinned(path, pin, label))
        record(run, label, "product profile build policy_sha256 plan_sha256 collector capture_id captured_at",
               "observations runtime scenarios privacy flows" + (" retests" if fixes and label == "run" else ""))
        require(plan["profile"] == run["profile"] == args.profile and plan["product"] == run["product"]
                and run["build"] == args.build, f"{label}: product, profile or build mismatch")
        require(run["policy_sha256"] == policy["policy_sha256"], f"{label} does not match current policy/profile")
        hashes = validate_inventory(inventory, plan, run)
        validate_privacy(plan, run, today)
        return run, hashes

    primary, hashes = load_run(args.run, args.run_sha256, "run")
    if fixes:
        require(isinstance(primary["retests"], list), "primary retests must be a list")
        captured = utc_time(primary["captured_at"])
        for row in primary["retests"]:
            record(row, "retest", "scope rule kind proof_sha256 observed reviewer reviewed_at")
            key = row["scope"], row["rule"], row["kind"]
            require(key in fixes, f"{key}: unexpected or duplicate retest")
            require(row["reviewer"] == plan["feedback"]["reviewer"] and captured <= utc_time(row["reviewed_at"]) <= now,
                    f"{key}: retest needs the approved independent reviewer after capture")
            fixes.pop(key).update(proof_sha256=row["proof_sha256"], observed=row["observed"])
        require(not fixes, "missing retest for an approved fix")
    cases = inventory["cases"]
    scopes = plan["scopes"]
    expected = applicability(scopes, cases, rules, today)
    workflow.validate_coverage(cases, scopes, rules)
    repeat = plan["repeat"]
    require(isinstance(repeat, list) and all(map(text, repeat)), "repeat must be a list of scope IDs")
    repeated_scopes = set(repeat)
    high_risk = {scope for scope, case in cases.items() if "high-risk" in case["tags"]}
    require(len(repeated_scopes) == len(repeat) and high_risk <= repeated_scopes <= cases.keys(),
            "repeat must list distinct known scopes including all high-risk cases")
    require((args.repeat is not None) == (args.repeat_sha256 is not None) == bool(repeat),
            "--repeat and --repeat-sha256 must match the approved plan")
    validate_assignments(scopes, repeated_scopes)
    pin = plan["baseline"]
    require((args.baseline is None) == (pin is None), "--baseline must match the approved plan")
    old = None
    if pin is not None:
        old = parse_json(pinned(args.baseline, pin, "baseline"))
        require(isinstance(old, dict), "baseline: expected a prior receipt")

    errors = []
    profiles = case_profiles(profile, graph, cases, errors)
    if certificates is not None and "space-grid" in rules:
        from formal_cases import case_grids
        certificates.extend(case_grids(profiles))
    errors.extend(f"{eid}: unresolved source verification" for eid in sorted(evidence) if "verify" in evidence[eid])
    required = {eid for _, rid in expected for eid in rules[rid]["sources"]}
    errors.extend(source_errors(plan["sources"], policy["sources"], required, today))

    def evaluate_run(run, path, problems, active, arm, primary_queries=None):
        for field in ("runtime", "flows"):
            require(isinstance(run[field], dict) and run[field].keys() == active.keys(),
                    f"{arm}: {field} must cover exactly the approved cases")
        root = path.parent.resolve(strict=True)
        verify_scenarios(plan, run, cases, root, today)
        queries = workflow.verify_flows(cases, active, run, root, certificates=certificates,
                                        primary_queries=primary_queries)
        checked = {}
        for scope in active:
            case = cases[scope]
            proof = verify_runtime(case, scope, run, root, targets=profile.get("targets"),
                                   delivery=inventory["delivery"].get(scope), certificates=certificates)
            if proof is not None:
                verdict = browser_contrast(proof, case, profiles[case["conditions"]["display"]])
                checked[scope, "color-contrast"] = run["runtime"][scope], verdict.pop("passed"), verdict
        for row, targets, binding in observations(run, rules, expected, hashes, active):
            scope, rid = targets[0], row["rule"]
            case = cases[scope]
            try:
                verdict = evaluate(artifact(root, row), row, binding, profiles[case["conditions"]["display"]],
                                   active[scope], root, case, arm=arm, certificates=certificates,
                                   model=graph[rid].get("model"))
                passed = verdict.pop("passed")
            except (OSError, ValueError, RuntimeError, OverflowError) as exc:
                problems.append(f"{row['scope']}/{rid}: {exc}")
                passed = verdict = None
            for target in targets:
                require((target, rid) not in checked, f"{target}/{rid}: duplicate observation")
                checked[target, rid] = row, passed, verdict
        results = findings(active, rules, hashes, expected, checked, problems)
        if certificates is not None:
            certificates.extend(formal_release.coverage(active, rules, checked, results, blocked=bool(problems)))
        return results, queries

    current, primary_queries = evaluate_run(primary, args.run, errors, scopes, "primary")
    scenarios = continuity.scenario_history(plan)
    concurrent = scenarios["undo-concurrent-edit"]
    if concurrent is not None:
        require(any(isinstance(mode, dict) and mode["mode"] in ("concurrent", "resolve")
                    for mode in cases[concurrent]["expected"]["actions"].values()),
                f"undo-concurrent-edit: {concurrent} needs an approved concurrent action")
    other = reproduction = None
    if repeat:
        other, _ = load_run(args.repeat, args.repeat_sha256, "repeat")
        independent(primary, other)
        problems = []
        active = scopes if repeated_scopes == scopes.keys() else {s: scopes[s] for s in repeat}
        repeated, _ = evaluate_run(other, args.repeat, problems, active, "repeat", primary_queries)
        errors.extend(f"repeat: {problem}" for problem in problems)
        for key, finding in repeated.items():
            if problem := repeat_problem(current[key], finding):
                errors.append(f"{key}: {problem}")
        reproduction = dict(capture_id=other["capture_id"], captured_at=other["captured_at"],
                            run_sha256=args.repeat_sha256, scopes=repeat)

    # Compare projection results across arms, but retain only the pinned artifact and protocol in history.
    for scope, spec in scopes.items():
        for rid in spec.get("traces", ()):
            current[scope, rid].pop("trace_passed", None)
    environments = continuity.environments(inventory)
    comparisons = continuity.compare(old, plan, current, policy["policy_sha256"], today, errors, environments=environments)
    pending = governance(approval, plan_sha256, inventory, plan, primary, other, old, now,
                         run_sha256=args.run_sha256, repeat_sha256=args.repeat_sha256)
    results = list(current.values())
    report = {"decision": "BLOCKED" if errors else "ACCEPTED", "date": today.isoformat(),
              "product": plan["product"], "profile": args.profile, "build": args.build,
              "policy_sha256": policy["policy_sha256"], "plan_sha256": plan_sha256,
              "approval_sha256": args.approval_sha256, "pending_disposals": pending,
              "environments": environments, "environment_changes": continuity.environment_changes(old, environments),
              "run_sha256": args.run_sha256, "capture_id": primary["capture_id"], "captured_at": primary["captured_at"],
              "repeat": reproduction, "scenarios": scenarios, "retain_until": plan["privacy"]["retain_until"],
              "coverage": continuity.coverage(results), "findings": results,
              "effectiveness": continuity.effectiveness(results, plan["feedback"], primary["observations"]),
              "comparisons": comparisons, "feedback": plan["feedback"], "errors": errors}
    continuity.check_freshness(old, report)
    return report


def _evidence_cases(rules):
    """Compare the actual exception guard and evidence decisions with Lean in both release modes."""
    from formal_cases import _bool

    today = date(2026, 1, 1)
    approval = dict(reason="documented deviation", reviewer="reviewer", expires=today.isoformat())
    inventory = {"case": {"expected": dict(items={}, actions={}, events={})}}
    for rid in ("space-grid", "shape-anchor-inset"):
        level = rules[rid]["level"]
        key = "case", rid
        catalog = {rid: dict(level=level, method=rules[rid]["check"])}
        base = dict(exclude={}, exceptions={}, studies={}, outcomes={}, assertions={rid: {"met": True}})
        for requested in (False, True):
            spec = dict(base, exceptions={rid: approval}) if requested else base
            try:
                applicable = applicability({"case": spec}, inventory, catalog, today)
            except ValueError as exc:
                if not (requested and level == "must" and "cannot waive a must" in str(exc)):
                    raise
                # Compare both Lean flags to the validated unwaived must. Never assess a forged approval.
                spec = base
            else:
                if key not in applicable or (requested and level == "must"):
                    raise ValueError(f"{rid}: obligation dropped or must exception accepted")
            for evidence, reviewer, passed in (
                ("missing", None, None), ("invalid", "PASS", None), ("invalid", "FAIL", None),
                ("passed", "PASS", True), ("failed", "PASS", False),
                ("failed", "FAIL", True), ("failed", "FAIL", False),
            ):
                row = None if reviewer is None else {"result": reviewer}
                verdict = None if passed is None else {"score": None}
                errors = []
                status = assess(key, spec, row, passed, verdict, errors)
                ok = status in ("PASS", "EXCEPTION") and not errors
                yield f"sufficient .{level} .{evidence} {_bool(requested)}", _bool(ok)


def scaffold_plan(profile="default"):
    """Return a minimal starter plan template for pre-collection editing."""
    return {
        "product": "PRODUCT_NAME",
        "profile": profile,
        "inventory_sha256": "0" * 64,
        "scopes": {
            "SCOPE_ID": {
                "exclude": {},
                "exceptions": {},
                "studies": {},
                "assertions": {},
                "outcomes": {},
            }
        },
        "shared_exclusions": {},
        "sources": {},
        "scenarios": {sid: {"reason": "REASON", "reviewer": "REVIEWER", "expires": "YYYY-MM-DD"} for sid in SCENARIOS},
        "repeat": [],
        "privacy": {
            "reviewer": "REVIEWER",
            "purpose": "Pre-release verification",
            "retain_until": "YYYY-MM-DD",
        },
        "baseline": None,
        "migration": None,
        "feedback": None,
    }


def validate_plan(plan_path, inventory_path, profile_name, catalog, today, *, decisions=()):
    """Pre-collection check of applicability, assignments, Wilson feasibility and expectations."""
    profile, _, _, _, _, graph = catalog
    policy = digests(catalog, decisions)
    rules = policy["rules"]
    inv_bytes = inventory_path.read_bytes()
    require(bool(inv_bytes), "inventory: empty file")
    inventory_sha256 = sha256(inv_bytes).hexdigest()
    inventory = parse_json(inv_bytes)
    hashes = inventory_cases(inventory)
    plan_bytes = pinned(plan_path, sha256(plan_path.read_bytes()).hexdigest(), "plan")
    plan_sha256 = sha256(plan_bytes).hexdigest()
    plan = parse_json(plan_bytes)
    record(plan, "plan", "product profile inventory_sha256",
           "scopes shared_exclusions sources scenarios repeat privacy baseline migration feedback")
    require(plan["inventory_sha256"] == inventory_sha256, "plan inventory_sha256 does not match inventory")
    require(plan["product"] == inventory["product"] and plan["profile"] == profile_name,
            "plan product or profile mismatch")
    plan = expand_exclusions(plan, rules, today)
    cases = inventory["cases"]
    scopes = plan["scopes"]
    require(isinstance(scopes, dict) and scopes.keys() == hashes.keys(),
            "plan scopes must exactly match inventory cases")
    expected = applicability(scopes, cases, rules, today)
    workflow.validate_coverage(cases, scopes, rules)
    repeat = plan["repeat"]
    require(isinstance(repeat, list) and all(map(text, repeat)), "repeat must be a list of scope IDs")
    repeated_scopes = set(repeat)
    high_risk = {scope for scope, case in cases.items() if "high-risk" in case["tags"]}
    require(len(repeated_scopes) == len(repeat) and high_risk <= repeated_scopes <= cases.keys(),
            "repeat must list distinct known scopes including all high-risk cases")
    validate_assignments(scopes, repeated_scopes)
    privacy = plan["privacy"]
    record(privacy, "plan privacy", "reviewer purpose retain_until")
    require(today <= day(privacy["retain_until"]), "plan privacy: retention expired")
    require(identity(privacy["reviewer"], "plan privacy reviewer") != identity(inventory["implementer"], "implementer"),
            "plan privacy: reviewer must differ from implementer")
    errors = []
    case_profiles(profile, graph, cases, errors)
    applicable_rules = {scope: sum(1 for s, _ in expected if s == scope) for scope in sorted(scopes)}
    return {
        "decision": "BLOCKED" if errors else "VALID",
        "date": today.isoformat(),
        "product": plan["product"],
        "profile": profile_name,
        "policy_sha256": policy["policy_sha256"],
        "inventory_sha256": inventory_sha256,
        "plan_sha256": plan_sha256,
        "scopes": sorted(scopes),
        "applicable_rules": applicable_rules,
        "repeat": repeat,
        "errors": errors,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("plan", nargs="?", type=Path)
    parser.add_argument("run", nargs="?", type=Path)
    parser.add_argument("--profile", default="default")
    parser.add_argument("--digests", action="store_true", help="list policy and source digests, rules and required evidence")
    parser.add_argument("--validate-plan", type=Path, metavar="PLAN.json",
                        help="validate a plan against an inventory before collecting evidence")
    parser.add_argument("--scaffold-plan", action="store_true", help="print a minimal starter plan JSON template")
    parser.add_argument("--today", help="override today's date (YYYY-MM-DD) for --validate-plan")
    parser.add_argument("--inventory", type=Path, help="independently approved build manifest")
    parser.add_argument("--approval", type=Path, help="trusted dated plan approval and disposal records")
    parser.add_argument("--approval-sha256", help="approval pin provided independently by trusted CI/reviewer")
    parser.add_argument("--build")
    parser.add_argument("--run-sha256", help="pin provided independently by trusted CI/reviewer")
    parser.add_argument("--repeat", type=Path, help="independently collected second run")
    parser.add_argument("--repeat-sha256", help="independently reviewed second run pin")
    parser.add_argument("--fonts", type=Path)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args(argv)
    report = None
    try:
        inputs = (args.plan, args.run, args.build, args.run_sha256, args.approval, args.approval_sha256, args.fonts)
        if args.scaffold_plan:
            require(not args.digests and args.validate_plan is None and args.today is None
                    and args.inventory is None and all(value is None for value in inputs)
                    and args.baseline is args.repeat is args.repeat_sha256 is None,
                    "--scaffold-plan accepts only --profile")
            print(json.dumps(scaffold_plan(args.profile), indent=2, sort_keys=True))
            return 0
        if args.validate_plan is not None:
            require(not args.digests and args.inventory is not None
                    and all(value is None for value in inputs)
                    and args.baseline is args.repeat is args.repeat_sha256 is None,
                    "--validate-plan requires --inventory and accepts only --profile and --today")
            today = day(args.today) if args.today is not None else datetime.now(timezone.utc).date()
            catalog = catalog_mod.catalog(args.profile)
            _, _, _, _, _, rules = catalog
            decisions = load_decisions(catalog_mod.GRAPH / "decisions.yaml", rules)
            report = validate_plan(args.validate_plan, args.inventory, args.profile, catalog, today, decisions=decisions)
            print(json.dumps(report, sort_keys=True))
            return int(report.get("decision") == "BLOCKED")
        if args.digests:
            require(args.today is None and all(value is None for value in inputs)
                    and args.baseline is args.repeat is args.repeat_sha256 is None,
                    "--digests accepts only --profile and --inventory")
        else:
            require(args.today is None and all(inputs) and args.inventory is not None,
                    "expected PLAN RUN --inventory PATH --approval PATH --approval-sha256 HEX "
                    "--build ID --run-sha256 HEX --fonts DIR")

        import formal
        from formal_cases import _examples

        catalog = catalog_mod.catalog(args.profile)
        profile, _, _, _, _, rules = catalog
        decisions = load_decisions(catalog_mod.GRAPH / "decisions.yaml", rules)
        certificates = []
        if not args.digests:
            from verification.fontcheck import verify_fonts
            verify_fonts(profile, args.fonts)
            report = decide(args, catalog, datetime.now(timezone.utc), decisions=decisions, certificates=certificates)

        formal.verify(rules, decisions, profile, certificates=chain(_examples(_evidence_cases(rules)), certificates))
        if args.digests:
            report = digests(catalog, decisions, details=True)
            if args.inventory is not None:
                data = args.inventory.read_bytes()
                inventory = parse_json(data)
                report.update(inventory_sha256=sha256(data).hexdigest(), cases=inventory_cases(inventory),
                              build_rules={"color-tokens": build_case(inventory["build"])})
    except (ImportError, OSError, ValueError, OverflowError, RuntimeError, yaml.YAMLError) as exc:
        if report is None or args.digests:
            report = {"coverage": continuity.coverage(()), "findings": [], "comparisons": [], "errors": []}
        report["decision"] = "BLOCKED"
        report["errors"].append(str(exc))
    print(json.dumps(report, sort_keys=True))
    return int(report.get("decision") == "BLOCKED")


if __name__ == "__main__":
    sys.exit(main())
