"""Turn a design context into a CSS reference brief, not a compliance verdict."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from itertools import chain
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
import catalog
import canvas_metrics
import measure
import primitives
from decisions import PRIORITIES, context_from, load_brief, load_decisions, scope_label, select
from guidance import recommend
from layout_metrics import ablation, summarize
from policy import PROFILE_ISSUES, blocks_brief
from profile_checks import UnknownInput, check_profile
from rulebook import AXIOMS, EVIDENCE_KINDS, PROOF_CEILINGS, TIERS, basis, local_note, model_lines, model_record, proof_ceiling


POLICY = ("Settings and recommendations are local policy, not perceptual findings. "
          "Basis explains why a rule exists, not its priority. "
          "Remedies and options are optional tactics.")
NOTICE = ("CSS px reference. Profile checks cover active settings, not rendered UI. "
          "FAIL or UNKNOWN blocks the brief for a must and warns for a should. REVIEW is open work. "
          "Rule measures are local protocols, not results.")
SCOPE = "Apply each rule's own conditions. Conditional means unconfirmed; outside means the context does not match."
SOURCES = ("Only direct rule sources and reasoning count toward its basis, not check or diagnostic sources. "
           "Flagged citations need verification; no flag does not mean independently verified.")


def inspect_layout(path, target, owners, *, floors=None, certificates=None):
    layout = primitives.parse_json(path.read_bytes())
    warnings = []
    ignored = [key for key in ("events", "trials") if key in layout]
    if ignored:
        joined = " and ".join(repr(key) for key in ignored)
        warnings.append(
            f"Layout contains {joined}, which design.py --layout does not evaluate; "
            "run timing/trial checks directly if you need those records assessed."
        )
    metrics = []
    findings = measure.inspect_items(layout, target, label_metrics=metrics)
    measured_labels = len(metrics)
    metrics.extend(summarize(layout, target, findings))
    canvas_rows, canvas_findings = canvas_metrics.inspect(layout, floors)
    metrics.extend(canvas_rows)
    observations = [] if certificates is not None else None
    if "composition" in layout:
        import composition

        metrics.extend(composition.inspect(layout, observations))
    if "ablation" in layout:
        metrics.append(ablation(layout["ablation"], observations))
    items = layout.get("items", [])
    interactive = sum(item.get("interactive", False) for item in items)
    action_findings = measure.inspect_actions(layout)
    action_count = len(layout.get("actions", []))
    limits = []
    if not items:
        limits.append("No items supplied; contrast and target sizes are unknown.")
    elif not findings and not action_findings:
        limits.append("No findings for contrast, target size or actions on supplied samples; this is not a pass.")
    if target is None:
        limits.append("Keyboard-only context: pointer targets not assessed.")
    elif items and not interactive:
        limits.append("No interactive rectangles declared; target sizes are unknown.")
    limits.append("Items: supplied cues and boxes only; not hit shapes, spacing exceptions or missing states.")
    if measured_labels:
        limits.append(f"Labels: {measured_labels} supplied boxes only; line bounds are not ink. "
                      "Geometric tolerance does not establish optical centring or rule compliance.")
    elif items:
        limits.append("No label bounds supplied; label centring not assessed.")
    findings.extend(canvas_findings)
    for finding in findings:
        finding.setdefault("remedy", owners[finding["rule"]]["remedy"])
    if "canvas" in layout:
        limits.append("Canvas: supplied visible text and boxes only; unmeasured entries are not passes.")
    limits.append("Actions: supplied undo or confirmation records only." if action_count else
                  "No actions supplied; undo and confirmation not assessed.")
    if "composition" in layout or "ablation" in layout:
        limits.append("Heuristics compare supplied samples only. This is not a perception or compliance test. "
                      "No result grants a pass.")
    result = {"item_count": len(items), "interactive_count": interactive, "findings": findings, "metrics": metrics,
              "action_count": action_count, "action_findings": action_findings, "limits": limits}
    if warnings:
        result["warnings"] = warnings
    if experience := measure.experience_summary(layout):
        result["experience"] = experience
    if certificates is not None:
        from formal_cases import _examples, layout_observations

        certificates.extend(_examples(chain(layout_observations(layout), observations)))
    return result


def report(args):
    profile, elements, principles, evidence, checks, rules = catalog.catalog(args.profile)
    decisions = load_decisions(catalog.GRAPH / "decisions.yaml", rules)
    document = load_brief(args.context)
    context = context_from(document, decisions)
    selected = select(context, decisions)
    owners = {rid: d for d in selected for rid in d["rules"]}
    if args.explain is not None and args.explain not in owners:
        raise ValueError(f"unknown adopted rule {args.explain!r}; use --all to list rule IDs")

    active = {rid: rules[rid] for rid, d in owners.items() if d["status"] == "active"}
    results = {}
    for status, rid, detail in check_profile(profile, active):
        level = active[rid]["level"]
        results[rid] = {"status": status, "detail": detail, "level": level,
                        "blocking": blocks_brief(level, status)}
        if status != "PASS":
            results[rid]["remedy"] = owners[rid]["remedy"]

    settings = {"name": args.profile, "label": profile["name"], "checks": results}
    advice = layout = None
    if not any(row["blocking"] for row in results.values()):
        try:
            advice = recommend(context, profile, selected, active, expanded=args.all or args.json)
        except UnknownInput as exc:
            # A preferred size can be optional while the token itself is required.
            settings["input_error"] = str(exc)
    verify = advice is not None and getattr(args, "verify", False)
    layout_checks = [] if verify and args.layout else None
    if advice is None:
        status = "unusable"
    else:
        status = "blocked" if advice["conflicts"] else "guidance"
        if args.layout:
            layout = inspect_layout(args.layout, advice["tokens"]["target_px"], owners,
                                    floors=advice["tokens"].get("zoom_min_px"), certificates=layout_checks)

    data = {
        "status": status, "notice": f"{POLICY} {NOTICE}", "scope": SCOPE, "source_limits": SOURCES,
        "context": context, "task_defaulted": "task" not in document["context"],
        "profile": settings,
        "guidance": advice, "layout": layout, "warnings": list(layout.get("warnings", ())) if layout else [],
        "priorities": PRIORITIES, "decisions": selected,
        "rules": rules, "elements": elements, "principles": principles, "checks": checks, "evidence": evidence,
    }
    if verify:
        import formal
        import formal_target
        from formal_cases import _examples

        row = formal_target.row(context, advice)
        case = formal_target.brief_case(context, active, profile, row)
        certificates = chain(_examples((case,)), layout_checks or ())
        dependencies = {} if args.explain and "model" in rules[args.explain] else None
        audit = formal.verify(rules, decisions, profile, certificates=certificates, dependencies=dependencies)
        data["verification"] = {"audit": audit, "row": row}
        if dependencies is not None:
            data["verification"]["dependencies"] = dependencies
        if layout_checks is not None:
            data["verification"]["layout"] = {
                "certificates": len(layout_checks),
                "scope": ("Checks are limited to viewport containment, label containment and vertical offset arithmetic, "
                          "eligible peer overlap, centroid offsets, signalled vs offered actions and ablation requirements, "
                          "errors and times where supplied. They do not certify tolerance choices, the full report, "
                          "evidence quality, perception or compliance."),
            }
    if args.json:
        data["rules"] = {}
        for rid, d in owners.items():
            rule = rules[rid]
            entry = rule | {"decision": d["id"], "design_scope": d.get("when", "universal"),
                            "applicability": d["status"], "basis": basis(rule, evidence)}
            if "model" in rule:
                entry["model"] = model_record(rule)
            data["rules"][rid] = entry
        data["evidence"] = {eid: source | {"needs_verification": "verify" in source} for eid, source in evidence.items()}
    return data


def tokens(values):
    def pairs(scale):
        return ", ".join(f"{name} {value}" for name, value in scale.items())

    roles = (f"{name} {role['size']}/{role['weight']}" + (" caps" if role.get("case") == "upper" else "")
             for name, role in values["type"].items())
    yield "Type (px/weight): " + ", ".join(roles)
    if floors := values.get("zoom_min_px"):
        yield f"Canvas zoom (first detail slot, CSS px): {pairs(floors)}."
    target = values["target_px"]
    hit = "no pointer specified" if target is None else f"targets at least {target} x {target}"
    yield f"Space (px): grid {values['grid_px']}, inner padding {values['pad_px']}, outer gap {values['gap_px']}; {hit}."
    if shape := values.get("shape"):
        yield f"Shape (CSS px): radius {pairs(shape['radius'])}; stroke {pairs(shape['stroke'])}."
    if motion := values.get("motion"):
        yield f"Motion: duration (ms) {pairs(motion['duration_ms'])}; easing {pairs(motion['easing'])}."
    color = values["color"]
    yield f"Ink {color['ink']}, border {color['border']}, focus {color['focus']}. Surfaces: {pairs(color['surfaces'])}"


def decision_lines(d):
    priority = d["priority"]
    rank = list(PRIORITIES).index(priority) + 1
    yield f"{d['id']} | {d['status']} ({scope_label(d.get('when'))}): {d['reason']}"
    yield f"Why: {d['intent']} | Local priority {rank}: {PRIORITIES[priority]}"
    yield f"Optional tactic: {d['remedy']}"


def _rule_basis(data, rid):
    rule, evidence = data["rules"][rid], data["evidence"]
    label = basis(rule, evidence)
    pending = [ref for ref in rule.get("evidence", ()) if "verify" in evidence[ref]]
    return f"{label} (verify: {', '.join(pending)})" if pending else label


def _choice_rules(data, choice):
    return "; ".join(f"{rid}: {_rule_basis(data, rid)}" for rid in choice["rules"])


def compact_report(brief_path, *, layout_path=None, profile_name="default"):
    """Return a compact JSON-ready design brief without the full graph (~11-15 KB vs ~580 KB)."""
    args = argparse.Namespace(
        context=Path(brief_path),
        profile=profile_name,
        layout=Path(layout_path) if layout_path is not None else None,
        verify=False,
        all=False,
        json=False,
        explain=None,
    )
    data = report(args)
    profile = {"name": data["profile"]["name"], "checks": data["profile"]["checks"]}
    if "input_error" in data["profile"]:
        profile["input_error"] = data["profile"]["input_error"]
    result = {
        "status": data["status"],
        "context": data["context"],
        "profile": profile,
        "guidance": data["guidance"],
        "warnings": list(data.get("warnings", ())),
    }
    if data["layout"] is not None:
        result["layout"] = data["layout"]
    return result


def all_rules(data):
    for status in ("active", "conditional", "outside"):
        for d in data["decisions"]:
            if d["status"] != status:
                continue
            yield ""
            yield from decision_lines(d)
            for rid in d["rules"]:
                r = data["rules"][rid]
                meta = " / ".join(
                    part for part in (
                        r["level"], r.get("tier"), r.get("axiom"), f"ceiling {proof_ceiling(r)}",
                        r["check"], _rule_basis(data, rid),
                    ) if part
                )
                yield f"  {rid} [{meta}]: {r['rule']}"
                yield f"    Measure: {r['metric']}"
                if result := data["profile"]["checks"].get(rid):
                    yield f"    Profile {result['status']}: {result['detail']}"


def explain(data, rid):
    rule = data["rules"][rid]
    decision = next(d for d in data["decisions"] if rid in d["rules"])
    check = data["checks"][rule["check"]]
    evidence = data["evidence"]
    yield f"{rid} [{rule['level'].upper()}] {', '.join(data['elements'][i]['name'] for i in rule['elements'])}: {rule['rule']}"
    yield from decision_lines(decision)
    yield f"Rule basis: {basis(rule, evidence)}"
    if tier := rule.get("tier"):
        yield f"Tier: {TIERS.get(tier, tier)}"
    if axiom := rule.get("axiom"):
        yield f"Axiom: {AXIOMS.get(axiom, axiom)}"
    yield f"Proof ceiling: {PROOF_CEILINGS[proof_ceiling(rule)]}"
    if note := local_note(rule):
        yield note
    if "why" in rule:
        yield f"Reasoning: {rule['why']}"
    yield f"Measure: {rule['metric']}"
    yield f"Check ({check['name']}): {check['definition']}"
    if result := data["profile"]["checks"].get(rid):
        yield f"Profile {result['status']}: {result['detail']}"
    yield from model_lines(rule, data.get("verification", {}).get("dependencies"))

    # Keep evidence for a diagnostic or check distinct from direct support for the rule.
    paths = {}

    def link(node, via):
        for ref in node.get("evidence", ()):
            paths.setdefault(ref, []).append(via)

    link(rule, "rule")
    link(check, "check")
    yield "Principles:"
    for pid in rule["principles"]:
        p = data["principles"][pid]
        yield f"  {p['name']}: {p['definition']}"
        if "review" in p:
            yield f"    Review: {p['review']}"
        else:
            m = p["measure"]
            yield f"    Diagnostic ({m['grade']}): {m['name']}"
            yield f"    Formula [0,1]: {m['formula']}"
            yield f"    Assumes: {m['assumes']}"
            yield f"    Limits: {m['limits']}"
            target = "none for this diagnostic" if m["threshold"] is None else str(m["threshold"])
            yield f"    Target: {target}. {m.get('threshold_basis', '')}".rstrip()
            link(m, p["name"] + " diagnostic")
    if paths:
        yield f"Sources (by path). {SOURCES}"
    for eid, via in paths.items():
        source = evidence[eid]
        yield f"  {eid} [{EVIDENCE_KINDS[source['kind']]} via {', '.join(via)}]: {source['claim']}"
        yield f"    {source['cite']}"
        if "scope" in source:
            yield f"    Limits: {source['scope']}"
        if "verify" in source:
            yield f"    Needs verification: {source['verify']}"


def _row_line(row):
    if row["status"] == "no-pointer":
        return "Target height only: no pointer input; no target or row witness."
    modes = "pointer and touch" if row["touch"] else "pointer"
    detail = f"Target height only ({modes}): minimum {row['minimum_px']} CSS px; "
    if row["status"] == "no-cap":
        return detail + "no row cap supplied; no row witness."
    detail += f"row cap {row['cap_px']} CSS px; "
    if row["status"] == "blocked":
        return detail + "blocked (no witness)."
    return detail + f"minimum witness {row['witness_px']} CSS px. This does not establish layout fit."


def render(data, args):
    ctx, profile, advice = data["context"], data["profile"], data["guidance"]
    task = ctx["task"] + (" (default)" if data["task_defaulted"] else "")
    yield (f"{ctx['product']} / {task} | {ctx['platform']}, {ctx['density']} density, {ctx['audience']}, "
           f"{'+'.join(ctx['input'])}, {ctx['theme']} | style: {ctx.get('style', 'unconfirmed')} | "
           f"look: {', '.join(ctx['look']) or 'none claimed'} | profile: {profile['name']}")
    if "goal" in ctx:
        yield f"Goal (supplied): {ctx['goal']}"
    explained = args.explain
    if verified := data.get("verification"):
        yield verified["audit"]
        yield _row_line(verified["row"])
        if projection := verified.get("layout"):
            yield f"Layout: {projection['certificates']} distinct Lean checks. {projection['scope']}"
    if explained or args.all or advice is None:
        yield NOTICE
    if advice is None:
        yield "UNUSABLE profile: correct these settings before recommendations or layout checks."
        if error := profile.get("input_error"):
            yield f"  Required token input: {error}."
    else:
        for c in advice["conflicts"]:
            yield f"BLOCKED [{_choice_rules(data, c)}]: {c['choice']}"
            yield f"  Instead of: {c['instead_of']} Why: {c['why']}"
    listed_tactics = set()
    for rid, row in profile["checks"].items():
        if row["status"] in PROFILE_ISSUES and (not explained or advice is None or rid == explained):
            label = "Blocking" if row["blocking"] else "Warning"
            r = data["rules"][rid]
            meta = " / ".join(
                part for part in (
                    row["level"], r.get("tier"), r.get("axiom"), f"ceiling {proof_ceiling(r)}",
                    _rule_basis(data, rid),
                ) if part
            )
            yield (f"{label}: {row['status']} {rid} [{meta}]: "
                   f"{row['detail']} Remedy: {row['remedy']}")
            listed_tactics.add(row["remedy"])

    if explained:
        yield from explain(data, explained)
    else:
        if advice:
            # Each task starts the two lists with a proposal and its failure trial.
            patterns, checks = iter(advice["patterns"]), iter(advice["checks"])
            yield f"Try: {next(patterns)}"
            yield f"Check: {next(checks)}"
            if args.all:
                listed_tactics.update(d["remedy"] for d in data["decisions"])
            for pattern in patterns:
                if pattern not in listed_tactics:
                    yield f"- {pattern}"
            yield from tokens(advice["tokens"])
            for label, lines in (("Preference", advice["preferences"]), ("Check", checks), ("Limit", advice["limits"])):
                for line in lines:
                    yield f"{label}: {line}"
        reviews = [rid for rid, row in profile["checks"].items() if row["status"] == "REVIEW"]
        if reviews:
            yield "Profile REVIEW (open, not passes): " + ", ".join(reviews)
        pending = [eid for eid, source in data["evidence"].items() if "verify" in source]
        if pending:
            yield "Open citation questions in catalog: " + ", ".join(pending)

    if advice:
        for choice in advice["undetermined"]:
            if not explained or explained in choice["rules"]:
                yield f"Undetermined [{_choice_rules(data, choice)}]:"
                for option in choice["options"]:
                    yield f"  - {option}"
                yield f"  Compare: {choice['compare']}"
        example = advice["counterexample"]
        if not explained or explained in example["rules"]:
            yield f"Recommended [{_choice_rules(data, example)}]: {example['choice']}"
            yield f"  Counterexample (avoid): {example['avoid']} Why: {example['why']}"
    if layout := data["layout"]:
        yield f"Layout: {layout['item_count']} items, {layout['interactive_count']} interactive; {layout['action_count']} actions."
        for warning in layout.get("warnings", ()):
            yield f"Warning: {warning}"
        for metric in layout["metrics"]:
            label = "Heuristic" if metric.get("grade") == "heuristic" else "Measure"
            yield f"  {label} [{metric['rule']}]: {metric['detail']}"
        repairs = {}
        for row in layout["findings"]:
            yield f"  {row['item']} [{row['status']} {row['rule']}]: {row['actual']}; expected {row['expected']}."
            repairs[row["rule"]] = row["remedy"]
        for rid, remedy in repairs.items():
            yield f"  Remedy ({rid}): {remedy}"
        for finding in layout["action_findings"]:
            yield from measure.action_lines(finding)
        if "experience" in layout:
            yield from measure.experience_lines(layout["experience"])
        yield " ".join(layout["limits"])
    counts = Counter(d["status"] for d in data["decisions"])
    levels = Counter(data["rules"][rid]["level"] for d in data["decisions"] if d["status"] == "active"
                     for rid in d["rules"])
    yield POLICY
    yield f"Active rules: {levels['must']} must (required), {levels['should']} should (recommended)."
    yield (f"Decisions: {counts['active']} active, {counts['conditional']} conditional, "
           f"{counts['outside']} outside. {data['scope']}")
    if args.all:
        yield from all_rules(data)
    elif not explained:
        yield ("More: --all (research protocol and rules) | --explain color-contrast | --json | "
               "--layout FILE.json (layout, actions and task outcomes).")


def printable(line):
    """Do not let supplied goals, IDs or parser errors inject terminal controls or status lines."""
    return line if line.isprintable() else "".join(c if c.isprintable() else ascii(c)[1:-1] for c in line)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("context", type=Path, help="YAML file with a context mapping")
    parser.add_argument("--profile", default="default", help="name in profiles/ without .yaml (default: default)")
    parser.add_argument("--verify", action="store_true",
                        help="check target minimum, capped row height and selected --layout calculations in Lean; "
                             "not evidence quality, perception or compliance")
    parser.add_argument("--layout", type=Path,
                        help="inspect JSON colours, hit boxes, single-line label bounds, peers and actions; "
                             "optional composition, ablation and experience diagnostics are not pass/fail tests")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true", help="full indexed report for machines")
    mode.add_argument("--all", action="store_true",
                      help="include the research protocol and group all adopted constraints by scope and decision")
    mode.add_argument("--explain", metavar="RULE", help="trace one rule to checks, remedies, principles and sources")
    args = parser.parse_args(argv)
    try:
        data = report(args)
        output = json.dumps(data, allow_nan=False) if args.json else "\n".join(map(printable, render(data, args)))
    except (OSError, ValueError, ArithmeticError, RecursionError, yaml.YAMLError) as exc:
        print(f"Input error: {printable(str(exc))}", file=sys.stderr)
        return 2
    print(output)
    return {"guidance": 0, "blocked": 1, "unusable": 2}[data["status"]]


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
