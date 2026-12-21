"""Validate a pinned accepted receipt and carry its evidence obligations forward."""
import re
import sys
from urllib.parse import urlsplit

from measure import exact, nonblank, number, same_state, wilson
from .observations import TIMING, TRIALS
from .scopecheck import day, digest, identity, record, require, utc_time, valid_sha256
from .trial import assignment_groups


_STUDY = {"context": "context_sha256", "schedule": "schedule_sha256"}
_PRIOR_STUDY = ("samples", "participants", *_STUDY.values())
_SIGNATURE = {"case": "case_sha256", "method": "method", "basis": "basis", "protocol": "protocol_sha256", **_STUDY}
_ACCEPTED = ("PASS", "EXCEPTION")
_ENVIRONMENT = {"device": "device_sha256", "browser": "browser_version",
                "playwright": "playwright_version", "resources": "resources_sha256"}


def environments(inventory):
    """Keep measurement settings separate from the product delivered for each case."""
    result = {}
    for scope, case in inventory["cases"].items():
        entry = inventory["delivery"].get(scope)
        env = dict(device_sha256=digest(case["device"]), browser_version=None, playwright_version=None,
                   resources_sha256=None)
        if entry is not None:
            # Bind each body to its resource and the entry document, not the temporary serving port.
            resources = []
            for url, pin in entry["resources"].items():
                parts = urlsplit(url)
                resources.append((parts.scheme, parts.hostname or "", parts.path, url == entry["url"], pin))
            resources.sort()
            env.update(browser_version=entry["browser_version"], playwright_version=entry["playwright_version"],
                       resources_sha256=digest(resources))
        result[scope] = env
    return result


def environment_changes(old, environments):
    changes = {}
    if old is not None:
        for scope, before in old["environments"].items():
            after = environments.get(scope)
            if after is not None:
                names = [name for name, field in _ENVIRONMENT.items() if before[field] != after[field]]
                if names:
                    changes[scope] = names
    return changes


def _changed_environments(changes):
    # A new product asset is not a new measurement environment.
    return {scope for scope, names in changes.items() if any(name != "resources" for name in names)}


def _check_environments(old, scopes):
    entries, changes = old["environments"], old["environment_changes"]
    require(isinstance(entries, dict) and entries.keys() == scopes and isinstance(changes, dict)
            and changes.keys() <= scopes, "invalid baseline environment scopes")
    for scope, entry in entries.items():
        record(entry, "baseline environment", "device_sha256", "browser_version playwright_version resources_sha256")
        browser, playwright, resources = entry["browser_version"], entry["playwright_version"], entry["resources_sha256"]
        native = browser is playwright is resources is None
        require(valid_sha256(entry["device_sha256"]) and
                (native or nonblank(browser) and re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", browser)
                 and nonblank(playwright) and re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}", playwright)
                 and valid_sha256(resources)), f"{scope}: invalid baseline environment")
        if scope in changes:
            names = changes[scope]
            require(isinstance(names, list) and names and names == [name for name in _ENVIRONMENT if name in names]
                    and (not native or names == ["device"] or names[-3:] == ["browser", "playwright", "resources"]),
                    f"{scope}: invalid baseline environment changes")


def scenario_history(plan):
    return {sid: approval.get("scope") for sid, approval in plan["scenarios"].items()}


def study_history(spec, rid):
    """Separate the primary comparison conditions from targets and recruitment codes."""
    protocol = spec["studies"][TRIALS[rid]] if rid in TRIALS else spec["outcomes"][rid]
    context = {k: protocol[k] for k in ("cohort", "task", "data")}
    groups = assignment_groups(protocol["assignments"], "primary")
    schedule = {"groups": list(groups.values())}
    if rid in TRIALS:
        context["study"] = protocol["study"]
        schedule["truth"] = protocol["truth"]
    return {"context_sha256": digest(context), "schedule_sha256": digest(schedule), "margin": protocol["margin"]}


def exceeds_margin(higher, lower, margin, total):
    # Comparable studies have a common denominator. Compare counts, not the
    # difference of rounded rates (4/5 - 3/5 is exactly the inclusive 0.2).
    if not margin:
        return higher > lower
    return round(higher * total) - round(lower * total) > exact(margin) * total


def coverage(findings):
    counts = {"measured": 0, "attested": 0}
    for finding in findings:
        if finding["status"] in ("PASS", "EXCEPTION", "FAIL"):
            counts[finding["basis"]] += 1
    return counts


def _signals(findings, feedback):
    totals = {}

    def per_rule(rule):
        if rule not in totals:
            totals[rule] = dict(observations=0, effort_minutes=0, failed_checks=0, exceptions=0, feedback={}, fixes=0)
        return totals[rule]

    # One build-wide check can fail once but require a waiver for each affected scope.
    observed, failed = set(), set()
    for row in findings:
        stats = per_rule(row["rule"])
        key = row["rule"], row["artifact_sha256"]
        if row["artifact_sha256"] is not None and key not in observed:
            observed.add(key)
            stats["observations"] += 1
        if row["status"] in ("FAIL", "EXCEPTION"):
            failed.add(key)
        if row["status"] == "EXCEPTION":
            stats["exceptions"] += 1
    for rule, _ in failed:
        totals[rule]["failed_checks"] += 1
    if feedback is not None:
        for item in feedback["items"]:
            stats = per_rule(item["rule"])
            counts, kind = stats["feedback"], item["kind"]
            counts[kind] = counts.get(kind, 0) + 1
            if item["action"] == "fix":
                stats["fixes"] += 1
    return totals


def effectiveness(findings, feedback, observations):
    """Count primary collection effort and reported outcomes, not inferred savings."""
    totals = _signals(findings, feedback)
    for row in observations:
        stats = totals[row["rule"]]
        stats["effort_minutes"] = number(stats["effort_minutes"] + row["effort_minutes"], "total effort_minutes")
    return totals


def _check_effectiveness(old):
    expected = _signals(old["findings"], old["feedback"])
    actual = old["effectiveness"]
    require(isinstance(actual, dict) and actual.keys() == expected.keys(), "invalid effectiveness rules")
    for rule, stats in expected.items():
        require(isinstance(actual[rule], dict), f"{rule}: invalid effectiveness summary")
        # The pinned prior run, not its findings, is the source of reported minutes.
        effort = number(actual[rule].get("effort_minutes"), f"{rule} effort_minutes")
        require(effort >= 0 and (not effort or stats["observations"]), f"{rule}: invalid effort_minutes")
        stats["effort_minutes"] = effort
    require(same_state(actual, expected), "effectiveness counts disagree with findings or feedback")


def _captures(receipt):
    captures = {identity(receipt["capture_id"], "capture_id"): utc_time(receipt["captured_at"])}
    repeat = receipt["repeat"]
    if repeat is not None:
        key = identity(repeat["capture_id"], "repeat capture_id")
        require(key not in captures, "repeat must have a distinct capture_id")
        captures[key] = utc_time(repeat["captured_at"])
    return captures


def check_freshness(old, report):
    current = _captures(report)
    if old is not None:
        prior = _captures(old)
        require(current.keys().isdisjoint(prior), "capture_id reused from baseline")
        require(min(current.values()) >= max(prior.values()), "captured_at predates latest baseline capture")


def _share(value):
    return type(value) in (int, float) and 0 <= value <= 1


def _count(row, field, total):
    score = row[field]
    require(_share(score) and (row["status"] != "PASS" or score > 0), f"invalid {field}")
    count = round(score * total)
    require(count / total == score, f"{field} inconsistent with sample count")
    return count


def _study_interval(row, key):
    samples, people = row["samples"], row["participants"]
    require(type(samples) is int and 0 < samples <= sys.maxsize, f"{key}: invalid samples")
    require(type(people) is int and 0 < people <= samples, f"{key}: invalid participants")
    require(all(valid_sha256(row[field]) for field in _STUDY.values()), f"{key}: invalid study context or schedule")
    hits = _count(row, "score", samples)
    successes = _count(row, "participant_score", people)
    # Each failed person owns at least one miss, and any miss has a failed owner.
    require(people - (samples - hits) <= successes <= min(hits, people - (hits < samples)),
            f"{key}: participant_score inconsistent with attempts")
    return wilson(successes, people)


def _finding(row):
    fields = "protocol_sha256 artifact_sha256 proof_sha256 score samples participants interval"
    if isinstance(row, dict) and row.get("status") != "EXCLUDED":
        if row.get("method") == "user-test":
            fields += " context_sha256 schedule_sha256 margin participant_score"
        if row.get("basis") == "measured" and row.get("rule") == "time-command-speed":
            fields += " command_misses"
    record(row, "baseline finding", "scope rule level status basis method case_sha256", fields)
    key = row["scope"], row["rule"]
    status, method = row["status"], row["method"]
    require(row["level"] in ("must", "should") and (status != "EXCEPTION" or row["level"] == "should")
            and status in ("PASS", "EXCEPTION", "EXCLUDED") and row["basis"] in ("measured", "attested")
            and method in ("auto", "review", "visual", "user-test") and valid_sha256(row["case_sha256"]),
            f"{key}: invalid baseline finding")
    if status == "EXCLUDED":
        require(all(row[k] is None for k in ("score", "samples", "participants", "interval",
                                             "protocol_sha256", "artifact_sha256", "proof_sha256")),
                f"{key}: evidence on exclusion")
        return key

    measured = row["basis"] == "measured"
    study = method == "user-test"
    require(not measured or study == (row["rule"] in TRIALS), f"{key}: invalid measured method")
    # A visual/review projection can pin a protocol without adding a score or sample count.
    required = study or (not measured and method == "auto")
    protocol = row["protocol_sha256"]
    require(valid_sha256(row["artifact_sha256"]) and valid_sha256(row["proof_sha256"])
            and (not required if protocol is None else (not measured or study) and valid_sha256(protocol)),
            f"{key}: invalid artifact, proof or protocol digest")
    interval = row["interval"]
    if study:
        require(same_state(interval, list(_study_interval(row, key))), f"{key}: invalid Wilson interval")
        margin = row["margin"]
        require(_share(margin) and margin < 1 and (status != "PASS" or margin < row["score"]),
                f"{key}: invalid study margin")
        return key

    samples = row["samples"]
    counted = measured or required
    require((type(samples) is int and 0 < samples <= sys.maxsize) if counted else samples is None, f"{key}: invalid samples")
    require(row["participants"] is None, f"{key}: invalid participants")
    if measured:
        hits = _count(row, "score", samples)
        if row["rule"] in TIMING:
            require(samples >= len(TIMING[row["rule"]]) and (status != "PASS" or hits == samples),
                    f"{key}: incomplete or missed timing samples")
            if row["rule"] == "time-command-speed":
                misses = row["command_misses"]
                record(misses, "command_misses", "", "late failed unfinished")
                require(all(type(n) is int and n >= 0 for n in misses.values()) and sum(misses.values()) == samples - hits,
                        f"{key}: command_misses inconsistent with score")
            require(same_state(interval, list(wilson(hits, samples))), f"{key}: invalid Wilson interval")
        else:
            require(interval is None, f"{key}: unexpected interval")
    else:
        require(row["score"] is None and interval is None, f"{key}: score or interval on attestation")
    return key


def _feedback(review, current, rules, errors, prior, *, history=False):
    record(review, "feedback", "build reviewer", "items")
    require(isinstance(review["items"], list), "feedback items must be a list")
    seen, retired = set(), set()
    for item in review["items"]:
        record(item, "feedback item", "scope rule kind action reason owner",
               "retest" if isinstance(item, dict) and item.get("action") == "fix" else "")
        key = item["scope"], item["rule"]
        kind, action = item["kind"], item["action"]
        # Historical comparisons omit exclusions, which cannot support a fix.
        require(key in prior or history and action != "fix", f"{key}: unknown prior finding in feedback")
        require(kind in ("error", "abandonment", "accessibility", "recovery", "false-pass", "cost")
                and action in ("fix", "reassess", "retain", "retire"), f"{key}: invalid feedback kind or action")
        require((key, kind) not in seen, f"{key}: duplicate {kind} feedback")
        seen.add((key, kind))
        if action == "retire":
            require(item["rule"] not in rules, f"{key}: can retire only a removed rule")
            retired.add(item["rule"])
        elif action == "reassess":
            errors.append(f"{key}: unresolved feedback reassessment")
        elif action == "fix":
            retest = item["retest"]
            record(retest, f"{key} retest", "prior_artifact_sha256 proof_sha256 procedure observed")
            before, finding = prior[key], current.get(key, {})
            proof = finding.get("proof_sha256")
            if (finding.get("status") != "PASS" or not valid_sha256(proof) or proof == before["proof_sha256"]
                    or finding.get("artifact_sha256") == before["artifact_sha256"]):
                errors.append(f"{key}: feedback fix requires PASS with fresh evidence")
            if retest["prior_artifact_sha256"] != before["artifact_sha256"] or retest["proof_sha256"] != proof:
                errors.append(f"{key}: retest must pin the prior artifact_sha256 and current proof_sha256")
        else:
            require(key in current, f"{key}: cannot retain a removed finding")
    return retired


def _comparable(changes, study):
    # Policy and target changes do not reset regression guards. A different
    # task, answer key or grouping changes the experiment, not just its targets.
    return all(c == "policy" or study and c == "protocol" for c in changes)


def _check_schedule(key, before, after, changes):
    if "schedule_sha256" in before and "schedule" not in changes:
        require(before["samples"] == after["samples"] and before["participants"] == after["participants"],
                f"{key}: inconsistent baseline counts for identical schedule")


def _score_loss(before, after, margin, total):
    if before is None or after is None:
        return before is not after
    return exceeds_margin(before, after, margin, total)


def _history(old, findings, rules):
    rows = old["comparisons"]
    require(isinstance(rows, list) and bool(rows) == (old["feedback"] is not None),
            "baseline comparisons and feedback must both be present after the first release")
    if not rows:
        require(not old["environment_changes"], "first release cannot have environment changes")
        return
    changed = _changed_environments(old["environment_changes"])
    prior, retired = {}, set()
    for row in rows:
        fields = ("after before_score after_score before_participant_score after_participant_score "
                  "changes comparable regression environment_changed")
        if isinstance(row, dict) and "margin" in row:
            fields += " margin"
        if isinstance(row, dict) and row.get("before_participant_score") is not None:
            fields += "".join(f" before_{field}" for field in _PRIOR_STUDY)
        record(row, "baseline comparison", "scope rule before before_artifact_sha256 before_proof_sha256", fields)
        key = row["scope"], row["rule"]
        now = findings.get(key, {})
        study = "context_sha256" in now
        changes = row["changes"]
        require(isinstance(changes, list) and all(c in (*_SIGNATURE, "policy", "retired") for c in changes)
                and len(changes) == len(set(changes)) and row["comparable"] is _comparable(changes, study)
                and ("protocol" in changes or _STUDY.keys().isdisjoint(changes))
                and row["environment_changed"] is (key[0] in changed),
                f"{key}: invalid baseline comparison changes")
        if row["comparable"] and study:
            margin = row.get("margin")
            require(_share(margin) and margin <= now["margin"]
                    and ("protocol" in changes or margin == now["margin"]), f"{key}: invalid comparison margin")
        else:
            require("margin" not in row, f"{key}: unexpected comparison margin")
        participant = row["before_participant_score"]
        require(key not in prior and row["regression"] is False and row["before"] in _ACCEPTED
                and valid_sha256(row["before_artifact_sha256"]) and valid_sha256(row["before_proof_sha256"])
                and row["after"] == now.get("status") and same_state(row["after_score"], now.get("score"))
                and same_state(row["after_participant_score"], now.get("participant_score"))
                and (row["before_score"] is None or _share(row["before_score"]))
                and (participant is None or _share(participant) and row["before_score"] is not None
                     and (row["before"] != "PASS" or participant > 0))
                and ("method" in changes or "retired" in changes or (participant is not None) == study),
                f"{key}: invalid baseline comparison")
        prior[key] = {"artifact_sha256": row["before_artifact_sha256"], "proof_sha256": row["before_proof_sha256"]}
        before = dict(status=row["before"], score=row["before_score"], participant_score=participant,
                      participants=None, interval=None)
        if participant is not None:
            before.update({field: row[f"before_{field}"] for field in _PRIOR_STUDY})
            before["interval"] = _study_interval(before, key)
        if "retired" in changes:
            require("policy" in changes and not now, f"{key}: invalid baseline retirement")
            retired.add(key[1])
        else:
            require(row["after"] in _ACCEPTED and all(
                (name in changes) == (before.get(field) != now.get(field)) for name, field in _STUDY.items()),
                f"{key}: invalid baseline comparison conditions")
            _check_schedule(key, before, now, changes)
            reduction = _reduction(before, now) if participant is not None else None
            allowance = row.get("margin", 0) if row["comparable"] else None
            require(_loss(before, now, allowance, reduction, "protocol" in changes) is None,
                    f"{key}: baseline contains a regression")
    require(old["environment_changes"].keys() <= {scope for scope, _ in prior},
            "baseline environment changes without a prior comparison")
    errors = []
    approved = _feedback(old["feedback"], findings, rules, errors, prior, history=True)
    require(retired <= approved, "unapproved baseline retirement")
    require(not errors, f"unresolved baseline feedback: {errors}")


def _baseline(old, plan, today):
    record(old, "baseline",
           "decision product profile build date policy_sha256 plan_sha256 approval_sha256 run_sha256 capture_id captured_at",
           "findings comparisons errors coverage feedback repeat effectiveness scenarios retain_until "
           "pending_disposals environments environment_changes")
    released = day(old["date"])
    # The minimized receipt survives deletion of its source evidence.
    require(day(old["retain_until"]) >= released, "retention ended before the receipt date")
    require(old["decision"] == "ACCEPTED" and old["errors"] == [] and released <= today
            and old["product"] == plan["product"] and old["profile"] == plan["profile"]
            and all(valid_sha256(old[k]) for k in ("policy_sha256", "plan_sha256", "approval_sha256", "run_sha256"))
            and isinstance(old["findings"], list) and old["findings"], "expected prior accepted receipt for product/profile")
    findings, cases, rules, covered = {}, {}, {}, set()
    for row in old["findings"]:
        key = scope, rule = _finding(row)
        require(key not in findings, f"{key}: duplicate baseline finding")
        findings[key] = row
        definition = row["level"], row["method"], row["basis"]
        require(cases.setdefault(scope, row["case_sha256"]) == row["case_sha256"]
                and rules.setdefault(rule, definition) == definition, f"{key}: inconsistent baseline case or rule")
        if row["status"] != "EXCLUDED":
            covered.add(scope)
    require(len(findings) == len(cases) * len(rules) and covered == cases.keys(), "incomplete baseline coverage")
    require(same_state(old["coverage"], coverage(findings.values())), "invalid baseline coverage counts")
    _check_environments(old, cases.keys())
    pins = {old["run_sha256"]}
    repeat = old["repeat"]
    repeated = set()
    if repeat is not None:
        record(repeat, "baseline repeat", "capture_id captured_at run_sha256", "scopes")
        scopes = repeat["scopes"]
        require(valid_sha256(repeat["run_sha256"]) and repeat["run_sha256"] != old["run_sha256"]
                and isinstance(scopes, list) and scopes and all(map(nonblank, scopes)), "invalid baseline repeat")
        repeated = set(scopes)
        require(len(repeated) == len(scopes) and repeated <= cases.keys(), "invalid baseline repeat")
        pins.add(repeat["run_sha256"])
    pending = old["pending_disposals"]
    require(isinstance(pending, dict) and all(pending.get(pin) == old["retain_until"] for pin in pins)
            and (old["feedback"] is not None or pending.keys() == pins)
            and all(valid_sha256(pin) and day(deadline) >= released for pin, deadline in pending.items()),
            "invalid pending_disposals: expected each run and unexpired carried obligations")
    scenarios = old["scenarios"]
    require(isinstance(scenarios, dict) and scenarios and all(map(nonblank, scenarios))
            and all(s is None or nonblank(s) and s in repeated for s in scenarios.values()),
            "invalid baseline scenarios: applicable scopes must be covered and repeated")
    require(max(_captures(old).values()).date() <= released, "baseline capture after receipt date")
    _history(old, findings, rules)
    _check_effectiveness(old)
    return findings, cases.keys(), rules.keys()


def _reduction(before, after):
    for field in ("samples", "participants"):
        if before[field] is not None and (after[field] is None or after[field] < before[field]):
            return field
    return None


def _loss(before, after, allowance, reduction, migrated):
    if after.get("status") not in _ACCEPTED or before["status"] == "PASS" and after["status"] != "PASS":
        return "status"
    if reduction:
        if before["participants"] is None or after["participants"] is None or after["status"] != "PASS":
            return reduction
        if not migrated:
            return f"{reduction}: smaller study requires approved migration"
        old_low, old_high = before["interval"]
        low, high = after["interval"]
        if high - low > old_high - old_low:
            return f"{reduction}: wider participant interval"
    if allowance is not None:
        for field, total in (("score", "samples"), ("participant_score", "participants")):
            if _score_loss(before.get(field), after.get(field), allowance, after[total]):
                return field
        if before["participants"] is None and before["interval"] and (
                not after["interval"] or after["interval"][0] < before["interval"][0]):
            return "Wilson lower bound"
    return None


def compare(old, plan, current, policy_sha256, today, errors, *, environments):
    migration, review = plan["migration"], plan["feedback"]
    if old is None:
        require(plan["baseline"] is None and migration is None and review is None,
                "first release requires null baseline, migration and feedback")
        return []
    require(valid_sha256(plan["baseline"]), "expected pinned baseline")
    try:
        prior, prior_scopes, prior_rules = _baseline(old, plan, today)
    except ValueError as exc:
        raise ValueError(f"invalid baseline: {exc}; supply a complete receipt or requalify the previous build") from exc

    scopes = {scope for scope, _ in current}
    rules = {rule for _, rule in current}
    changed_policy = old["policy_sha256"] != policy_sha256
    require(changed_policy or rules <= prior_rules, "baseline missing rules from this policy; requalify the previous build")
    scenarios = scenario_history(plan)
    require(changed_policy or scenarios.keys() == old["scenarios"].keys(),
            "baseline scenarios do not match this policy; requalify the previous build")
    require(isinstance(review, dict) and review.get("build") == old["build"], "feedback must review the baseline build")
    retired = _feedback(review, current, rules, errors, prior)
    if migration is not None:
        record(migration, "migration", "from_policy to_policy reason reviewer expires", "retired")
        require(migration["from_policy"] == old["policy_sha256"] and migration["to_policy"] == policy_sha256
                and day(migration["expires"]) >= today, "migration policy mismatch or approval expired")
        ids = migration["retired"]
        require(isinstance(ids, list) and all(map(nonblank, ids)) and len(ids) == len(retired) and set(ids) == retired
                and (not ids or changed_policy), "migration retirements must match removed rules and retire feedback")
    else:
        require(not retired, "retirement requires an approved migration")
    for scope in sorted(prior_scopes - scopes):
        errors.append(f"{scope}: lost scope coverage")
    for rule in sorted(prior_rules - rules - retired):
        errors.append(f"{rule}: removed without approved retirement")

    changed_scopes = _changed_environments(environment_changes(old, environments))
    changed = changed_policy or bool(changed_scopes)
    for sid, scope in old["scenarios"].items():
        if scope is not None and scenarios.get(sid) != scope:
            changed = True
            if scenarios.get(sid) is None:
                errors.append(f"{sid}: lost scenario coverage")
            elif migration is None:
                errors.append(f"{sid}: scenario scope change requires approved migration")

    comparisons = []
    for key, before in prior.items():
        if before["status"] == "EXCLUDED":
            continue
        after = current.get(key, {})
        changes = []
        reduction = allowance = None
        if key[1] in retired:
            changes.append("retired")
        elif after.get("status") in _ACCEPTED:
            changes.extend(name for name, field in _SIGNATURE.items() if before.get(field) != after.get(field))
            study = "context_sha256" in after
            if "protocol" not in changes:
                require(_STUDY.keys().isdisjoint(changes) and before.get("margin") == after.get("margin"),
                        f"{key}: inconsistent baseline study metadata for identical protocol")
            _check_schedule(key, before, after, changes)
            reduction = _reduction(before, after)
            if changes or reduction and study:
                changed = True
            if _comparable(changes, study):
                allowance = min(before["margin"], after["margin"]) if study else 0
        loss = None if "retired" in changes else _loss(before, after, allowance, reduction, migration is not None)
        if loss:
            errors.append(f"{key}: regression or lost coverage ({loss})")
        if changed_policy:
            changes.append("policy")
        row = {"scope": key[0], "rule": key[1], "before": before["status"], "after": after.get("status"),
               "before_artifact_sha256": before["artifact_sha256"], "before_proof_sha256": before["proof_sha256"],
               "before_score": before["score"], "after_score": after.get("score"), "changes": changes,
               "before_participant_score": before.get("participant_score"),
               "after_participant_score": after.get("participant_score"),
               "environment_changed": key[0] in changed_scopes,
               "comparable": allowance is not None, "regression": loss is not None}
        if "context_sha256" in before:
            row.update({f"before_{field}": before[field] for field in _PRIOR_STUDY})
        if allowance is not None and "context_sha256" in after:
            row["margin"] = allowance
        comparisons.append(row)
    if changed and migration is None:
        errors.append("policy, scenario scope, case, method, basis, protocol, study size or measurement environment "
                      "changed: approved migration required")
    require(changed or migration is None, "migration without a policy or evidence change")
    return comparisons
