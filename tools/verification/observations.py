"""Bind release evidence to a case; separate recomputed measures from attestations."""
import re
import sys
from hashlib import sha256
from operator import itemgetter
from pathlib import Path

import measure
from measure import INVENTORIES, MEASURED, TIMING, TRIALS
import primitives
from . import trial
from .scopecheck import digest, record, validate_expected


_CONTEXT = ("cohort", "task", "data")
_CODE = re.compile(r"p-[0-9a-f]{16}")
_ARMS = ({"primary"}, {"primary", "repeat"})


def pinned(path, expected, label):
    data = path.read_bytes()
    if not data or sha256(data).hexdigest() != expected:
        raise ValueError(f"{label}: empty or SHA-256 mismatch")
    return data


def artifact(root, row):
    name = row["artifact"]
    if (not primitives.nonblank(name) or ":" in name or "\\" in name
            or {"", ".", ".."}.intersection(name.split("/"))):
        raise ValueError(f"unsafe artifact path: {name}")
    path = (root / name).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"artifact must be a file inside run directory: {name}")
    return pinned(path, row["sha256"], name)


def _positive_count(value, field):
    if type(value) is not int or not 0 < value <= sys.maxsize:
        raise ValueError(f"{field} must be a positive integer no larger than {sys.maxsize}")
    return value


def _protocol(key, plans, *extra):
    plan = plans.get(key) if isinstance(plans, dict) else None
    fields = {"minimum", "min_participant_success", "min_participants", "margin", "max_interval_width",
              "assignments", *_CONTEXT, *extra}
    if not (isinstance(plan, dict) and plan.keys() == fields and all(primitives.nonblank(plan[k]) for k in _CONTEXT)):
        raise ValueError(f"{key} requires an approved protocol with {sorted(fields)} and nonblank context")
    _positive_count(plan["min_participants"], f"{key}.min_participants")
    for field in ("minimum", "min_participant_success", "max_interval_width"):
        if primitives.number(plan[field], f"{key}.{field}", positive=True) > 1:
            raise ValueError(f"{key}.{field} must not exceed 1")
    if not 0 <= primitives.number(plan["margin"], f"{key}.margin") < plan["minimum"]:
        raise ValueError(f"{key}.margin must be nonnegative and below minimum")
    min_n = plan["min_participants"]
    best_lo, best_hi = measure.wilson(min_n, min_n)
    best_width = best_hi - best_lo
    if best_width > plan["max_interval_width"] or best_hi < plan["minimum"]:
        import calculus

        req = calculus.min_sample_size(
            plan["minimum"], margin=plan["margin"], max_interval_width=plan["max_interval_width"],
        )["wilson_n"]
        hint = f" (requires at least min_participants={req})" if req is not None else ""
        if best_width > plan["max_interval_width"]:
            raise ValueError(
                f"{key}: min_participants ({min_n}) cannot satisfy max_interval_width "
                f"({plan['max_interval_width']}) even at 100% pass rate (minimum Wilson width {best_width:.4f}){hint}"
            )
        raise ValueError(
            f"{key}: minimum ({plan['minimum']}) exceeds best achievable Wilson upper bound ({best_hi:.4f}){hint}"
        )
    assignments = plan["assignments"]
    if not isinstance(assignments, dict) or not assignments:
        raise ValueError(f"{key} needs assignments by ID")
    for trial_id, owners in assignments.items():
        if not (primitives.nonblank(trial_id) and isinstance(owners, dict) and owners.keys() in _ARMS
                and all(isinstance(code, str) and _CODE.fullmatch(code) for code in owners.values())):
            raise ValueError(f"{key}: assignments need nonblank IDs and participant codes p- plus 16 lowercase hex digits")
    return plan


def _study(series, studies):
    plan = _protocol(series, studies, "study", "truth")
    if not primitives.nonblank(plan["study"]):
        raise ValueError(f"{series} requires a nonblank study")
    truth = plan["truth"]
    if not (isinstance(truth, dict) and truth.keys() == plan["assignments"].keys()
            and all(map(primitives.nonblank, truth.values()))):
        raise ValueError(f"{series}.truth must supply a nonblank literal for every assigned ID")
    if plan["min_participants"] > len(truth):
        raise ValueError(f"{series}.min_participants exceeds the number of trials")
    return plan


def _outcome(rule, outcomes):
    plan = _protocol(rule, outcomes, "min_attempts")
    if _positive_count(plan["min_attempts"], f"{rule}.min_attempts") < plan["min_participants"]:
        raise ValueError(f"{rule}.min_attempts must cover min_participants")
    if len(plan["assignments"]) < plan["min_attempts"]:
        raise ValueError(f"{rule}: fewer assigned attempts than min_attempts")
    return plan


def _groups(protocol):
    assignments = protocol["assignments"]
    arms = next(iter(assignments.values())).keys()
    if any(owners.keys() != arms for owners in assignments.values()):
        raise ValueError("assignments must cover the same arms for every ID")
    return {arm: trial.assignment_groups(assignments, arm) for arm in arms}


def validate_assignments(scopes, repeated_scopes):
    """Require matching task groups per study and disjoint participants across runs."""
    runs = {"primary": set(), "repeat": set()}
    for scope, spec in scopes.items():
        arms = runs.keys() if scope in repeated_scopes else {"primary"}
        for field, validate in (("studies", _study), ("outcomes", _outcome)):
            for key in spec[field]:
                plan = validate(key, spec[field])
                groups = _groups(plan)
                if groups.keys() != arms:
                    raise ValueError(f"{scope}/{key}: assignments must cover exactly {sorted(arms)}")
                for arm, people in groups.items():
                    if len(people) < plan["min_participants"]:
                        raise ValueError(f"{scope}/{key}: too few distinct {arm} participants")
                    runs[arm].update(people)
                if "repeat" in groups:
                    first, second = groups["primary"], groups["repeat"]
                    if len(first) != len(second) or any(a != b for a, b in zip(first.values(), second.values())):
                        raise ValueError(f"{scope}/{key}: repeat must preserve the primary participant grouping of IDs")
    if not runs["primary"].isdisjoint(runs["repeat"]):
        raise ValueError("primary and repeat participants must be disjoint across all scopes")


def protocol_digest(protocol):
    """Keep the grouping by arm and stable IDs, not the recruitment codes."""
    groups = {arm: list(people.values()) for arm, people in _groups(protocol).items()}
    return digest(dict(protocol, assignments=groups))


def _participant(row, plan, arm):
    if not isinstance(row, dict) or not primitives.nonblank(row.get("id")):
        raise ValueError("expected a row with a nonblank ID")
    owners = plan["assignments"].get(row["id"])
    if not owners or arm not in owners or row.get("participant") != owners[arm]:
        raise ValueError(f"{arm} participant does not match the approved assignment")
    return owners[arm]


def _user_test(plan, counts, basis, evidence):
    hits, samples, successes, participants = counts
    interval, passed = trial.score(plan, counts)
    return dict(basis=basis, score=hits / samples, samples=samples, participants=participants,
                participant_score=successes / participants, interval=interval, passed=passed, proof_sha256=digest(evidence))


def _context(proof, plan):
    if proof.get("context") != {k: plan[k] for k in _CONTEXT}:
        raise ValueError("proof context must match the approved cohort, task and data")


def required_score(rule_id, studies):
    """Return the approved target for a measured rule."""
    if rule_id not in TRIALS:
        return 1
    return _study(TRIALS[rule_id], studies)["minimum"]


def _assertions(values, label):
    if not isinstance(values, dict) or not values or not all(map(primitives.nonblank, values)):
        raise ValueError(f"{label} requires nonempty named assertions")
    for name, value in values.items():
        if not isinstance(value, bool) and not primitives.nonblank(value):
            primitives.number(value, f"{label}.{name}")


def validate_assertions(spec, rules, applicable):
    needed = {rid for rid in applicable if rid not in MEASURED and rules[rid]["method"] == "auto"}
    assertions = spec.get("assertions")
    if not isinstance(assertions, dict) or assertions.keys() != needed:
        raise ValueError("assertions must cover exactly the applicable attested auto rules")
    for rid, values in assertions.items():
        _assertions(values, rid)


def _trace_type(rule, method, model):
    from .traces import THEOREMS

    via = model.get("via") if isinstance(model, dict) else None
    # Studies and outcomes already have mandatory, arm-specific assignments.
    if (rule in MEASURED or method not in ("auto", "visual", "review")
            or not isinstance(via, str) or via not in THEOREMS):
        raise ValueError(f"{rule}: optional traces require an attested rule with a registered trace model")
    return via


def validate_expectations(case, spec, rules, applicable):
    """Match the validated inventory and user-test targets to the applicable rules."""
    expected = case["expected"]
    validate_expected(expected)
    for rid, key in INVENTORIES.items():
        if bool(expected[key]) != (rid in applicable):
            raise ValueError(f"expected.{key} must be nonempty exactly when {rid} applies")
    kinds = {kind for rid in applicable for kind in TIMING.get(rid, ())}
    if expected["events"].keys() != kinds or not all(expected["events"].values()):
        raise ValueError(f"expected.events needs IDs for exactly these event kinds: {sorted(kinds)}")
    needed = {rid for rid in applicable if rid not in MEASURED and rules[rid]["method"] == "user-test"}
    outcomes = spec.get("outcomes")
    if not isinstance(outcomes, dict) or outcomes.keys() != needed:
        raise ValueError("outcomes must cover exactly the applicable attested user-test rules")
    for rid in outcomes:
        _outcome(rid, outcomes)
    for rid, rows in spec.get("traces", {}).items():
        if rid not in applicable:
            raise ValueError(f"{rid}: trace needs an applicable rule")
        _trace_type(rid, rules[rid]["method"], rules[rid].get("model"))
        if not isinstance(rows, dict) or not rows:
            raise ValueError(f"{rid}: trace needs a nonempty map of approved samples")


def _contrast_items(items, expected, viewport):
    # Layout validation has already rejected duplicate IDs and nonpositive sizes.
    if len(items) != len(expected):
        raise ValueError("contrast items must cover the approved IDs")
    for item in items:
        kind = "text" if "text_px" in item else "ui"
        if expected.get(item.get("id")) != kind:
            raise ValueError("contrast item ID and text/ui kind must match the inventory")
        if (item["x"] < 0 or item["y"] < 0 or primitives.exact(item["x"]) + primitives.exact(item["w"]) > viewport["w"]
                or primitives.exact(item["y"]) + primitives.exact(item["h"]) > viewport["h"]):
            raise ValueError(f"contrast item {item['id']} outside approved viewport")


def browser_contrast(proof, case, profile):
    """Score the verified capture directly, without a second observation or artifact."""
    return _measured("color-contrast", proof, case, profile)


def _measured(rule, layout, case, profile, studies=None, arm=None, certificates=None):
    fields = {"items", "viewport", "direction", "edges", "events", "actions"}
    if rule in TRIALS:
        fields.update(("context", "study", "trial_plan", "trials"))
    if not layout.keys() <= fields:
        raise ValueError("unexpected fields in measurement layout")
    measure.validate_layout(layout)
    device, expected = case["device"], case["expected"]
    if "viewport" in layout and not measure.same_state(layout["viewport"], device["viewport"]):
        raise ValueError("measurement viewport does not match the approved device")
    if rule in TRIALS:
        series = TRIALS[rule]
        plan = _study(series, studies)
        _context(layout, plan)
        if layout.get("study") != plan["study"] or any(
                not isinstance(layout.get(k), dict) or layout[k].keys() != {series} for k in ("trial_plan", "trials")):
            raise ValueError(f"{series} needs only trials matching the approved study")
        rows = primitives.array(layout["trials"], series)
        truth = "expected" if series == "legibility" else "observed"
        for row in rows:
            _participant(row, plan, arm)
            if row.get(truth) != plan["truth"][row["id"]]:
                raise ValueError(f"{series}.{truth} does not match the approved truth")
        counts = measure.trial_counts(layout, series, expected_ids=plan["truth"].keys())
        trial.certify(plan, rows, arm, counts, certificates, series=series)
        # Changing row order or pseudonyms alone is not corrective evidence.
        evidence = {row["id"]: {k: v for k, v in row.items() if k not in ("id", "participant")} for row in rows}
        return _user_test(plan, counts, "measured", evidence)

    command_misses = {} if rule == "time-command-speed" else None
    if rule in TIMING:
        counts, _, _ = measure.event_series(layout, {"display": device}, command_misses, kinds=TIMING[rule],
                                            expected_ids=expected["events"])
        if counts is None:
            raise ValueError(f"{rule} needs all required event kinds and a refresh rate for frames")
        hits, samples = counts
        score = hits / samples
        interval = list(measure.wilson(hits, samples))
        evidence = sorted((event for event in layout["events"] if event["kind"] in TIMING[rule]),
                          key=itemgetter("kind", "id"))
    else:
        key = INVENTORIES[rule]
        if key == "actions":
            score, note = measure.forgiveness(layout, profile, modes=expected[key])
        else:
            score, note = measure.contrast(layout, profile)
        if score is None:
            raise ValueError(f"{rule}: {note}")
        interval = None
        rows = layout[key]
        samples = len(rows)
        if key == "items":
            _contrast_items(rows, expected[key], device["viewport"])
            fields = ("id", "foreground", "background", "text_px", "weight")
            rows = ({k: item[k] for k in fields if k in item} for item in rows)
        # Only the top-level records are unordered, not paint layers or state arrays.
        evidence = sorted(rows, key=itemgetter("id"))
    verdict = dict(basis="measured", score=score, samples=samples, participants=None,
                   interval=interval, passed=score == 1, proof_sha256=digest(evidence))
    if command_misses is not None:
        verdict["command_misses"] = command_misses
    return verdict


def _attempts(proof, outcome, arm):
    _context(proof, outcome)
    attempts = primitives.array(proof, "attempts")
    samples = len(attempts)
    if samples != len(outcome["assignments"]):
        raise ValueError("user-test needs every assigned attempt")
    results, all_correct = {}, {}
    for row in attempts:
        record(row, "attempt", "id participant", "completed")
        participant = _participant(row, outcome, arm)
        completed = row["completed"]
        if row["id"] in results or type(completed) is not bool:
            raise ValueError("attempts need unique IDs and boolean completed")
        results[row["id"]] = completed
        all_correct[participant] = completed and all_correct.get(participant, True)
    return results, (sum(results.values()), samples, sum(all_correct.values()), len(all_correct))


def _capture(root, proof, method, outcome, arm, certificates):
    record(proof, f"{method} proof", "procedure observed attachment sha256",
           "attempts context" if outcome is not None else "")
    if outcome is not None:
        results, counts = _attempts(proof, outcome, arm)
        trial.certify(outcome, proof["attempts"], arm, counts, certificates, series=None)
        verdict = _user_test(outcome, counts, "attested", {"sha256": proof["sha256"], "attempts": results})
    else:
        # The reviewer must still pass the observation separately.
        verdict = dict(basis="attested", score=None, samples=None, participants=None, interval=None,
                       passed=True, proof_sha256=proof["sha256"])
    artifact(root, {"artifact": proof["attachment"], "sha256": proof["sha256"]})
    return verdict


def evaluate(data: bytes, row, case_sha256, profile, spec, root: Path, case, *,
             arm="primary", certificates=None, model=None) -> dict:
    """Reject invalid evidence; return passed=False for a valid, observed shortfall."""
    envelope = primitives.parse_json(data)
    rule, method = row["rule"], row["method"]
    plans = spec.get("traces", {})
    via = _trace_type(rule, method, model) if rule in plans else None
    binding = ("build", "scope", "rule", "method", "capture_id")
    record(envelope, "artifact", " ".join(binding), "case_sha256 proof" + (" trace" if via else ""))
    for key in binding:
        if envelope[key] != row.get(key):
            raise ValueError(f"artifact {key} does not match observation")
    if envelope["case_sha256"] != case_sha256:
        raise ValueError("artifact case_sha256 does not match inventory")
    proof = envelope["proof"]
    if not isinstance(proof, dict) or method not in ("auto", "visual", "review", "user-test"):
        raise ValueError("expected a proof object for a known method")
    if rule in MEASURED:
        return _measured(rule, proof, case, profile, spec["studies"], arm, certificates)
    if method != "auto":
        outcome = _outcome(rule, spec.get("outcomes")) if method == "user-test" else None
        verdict = _capture(root, proof, method, outcome, arm, certificates)
    else:
        if proof.keys() != {"actual"}:
            raise ValueError("auto proof requires actual assertions only")
        actual = proof["actual"]
        expected = spec["assertions"][rule]
        _assertions(actual, "actual")
        if actual.keys() != expected.keys():
            raise ValueError("actual assertions do not match approved names")
        verdict = dict(basis="attested", score=None, samples=len(actual), participants=None, interval=None,
                       passed=measure.same_state(actual, expected), proof_sha256=digest(actual))
    if via:
        from .traces import check

        # The envelope pin binds the trace. Changing it alone cannot make the raw proof fresh.
        verdict["trace_passed"] = check(rule, via, plans[rule], envelope["trace"], certificates)
        verdict["passed"] &= verdict["trace_passed"]
    return verdict
