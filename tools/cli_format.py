"""Human-readable stdout formatters for DesignVerify CLI commands."""
from collections import Counter, defaultdict

from decisions import look_groups, look_switch
import ledger
from rulebook import model_lines
from tbox import TIER_ORDER

_LISTED, _FEW = 20, 3
_STATUS_RANK = {"FAIL": 0, "UNKNOWN": 1, "REVIEW": 2}
_LEVEL_RANK = {"must": 0, "should": 1}


def _finding_sort_key(row, rules_map):
    rule = rules_map.get(row["rule"], {})
    return (
        _STATUS_RANK.get(row.get("status"), 99),
        _LEVEL_RANK.get(rule.get("level"), 99),
        TIER_ORDER.get(rule.get("tier"), 99),
        row["rule"],
    )



def _sources(rows):
    for source in rows:
        yield f"  {source['id']}: {source['claim']}"
        yield f"    Source: {source['cite']}"
        if "scope" in source:
            yield f"    Limits: {source['scope']}"
        if "verify" in source:
            yield f"    Needs verification: {source['verify']}"


def _explanation(rule):
    if "rules" in rule and "id" not in rule:
        for index, item in enumerate(rule["rules"]):
            if index:
                yield ""
            yield from _explanation(item)
        return
    yield f"{rule['id']} [{rule['level'].upper()}]"
    yield f"Requirement: {rule['requirement']}"
    yield f"Rationale: {rule['rationale']}"
    yield f"Applicability: {rule['applicability']}"
    yield f"How to verify: {rule['verification']}"
    if guidance := rule.get("intent_guidance"):
        yield f"Intent check: {guidance}"
    yield f"Evidence: {rule['basis']}"
    if tier_label := rule.get("tier_label"):
        yield f"Tier: {tier_label}"
    if axiom_label := rule.get("axiom_label"):
        yield f"Axiom: {axiom_label}"
    if ceiling_label := rule.get("proof_ceiling_label"):
        yield f"Proof ceiling: {ceiling_label}"
    if calc_label := rule.get("verification_calculus_label"):
        yield f"Verification calculus: {calc_label}"
    if override := rule.get("override_when"):
        yield f"Override when: {override}"
    if "evidence" in rule:
        yield from _sources(rule["evidence"])
    yield from model_lines(rule)
    yield f"Remedy: {rule['remedy']}"
    yield f"Rule and examples: {rule['url']}"


def _looks(report):
    if "looks" in report:
        yield "Looks a design can claim. The audit tests each claim and never takes it on trust."
        yield ""
        rows = [("LOOK", "IN THE BRIEF", "MEANS"),
                *((look["id"], look_switch(look), look["means"]) for look in report["looks"])]
        widths = [max(map(len, column)) for column in zip(*rows)]
        for name, switch, means in rows:
            yield f"{name.ljust(widths[0])}  {switch.ljust(widths[1])}  {means}"
        yield ""
        yield "Read one in full: designverify look LOOK"
        return
    yield f"{report['name']}: {report['means']}"
    yield f"In the brief: {look_switch(report)}"
    yield f"Beware: {report['beware']}"
    for label, rows in look_groups(report):
        yield ""
        yield label
        for row in rows:
            yield f"  {row['id']} [{row['level'].upper()}] {row['title']}"
            if "test" in row:
                yield f"    {row['test']}"
    yield ""
    yield "Sources:"
    yield from _sources(report["evidence"])
    yield ""
    yield "Read one in full: designverify explain RULE"


def _listing(report):
    for look in report.get("looks", ()):
        yield f"{look['name']}: {look['means']}"
        for label, refs in look_groups(look):
            yield f"  {label}: {', '.join(refs)}"
        yield f"  Beware: {look['beware']}"
        yield ""
    rows = report["rules"]
    levels = Counter(row["level"] for row in rows)
    yield f"{len(rows)} rules: {levels['must']} must, {levels['should']} should. CHECK says whether `check` measures any of it."
    yield ""
    header = ("RULE", "LEVEL", "TIER", "AXIOM", "CHECK", "SCOPE", "TITLE")
    body = [
        (row["id"], row["level"], row.get("tier") or "", row.get("axiom") or "", row["check"], row["scope"], row["title"])
        for row in rows
    ]
    widths = [max(map(len, column)) for column in zip(header[:-1], *(r[:-1] for r in body))]
    for cells in (header, *body):
        yield "  ".join((*(cell.ljust(width) for cell, width in zip(cells[:-1], widths)), cells[-1]))
    if questions := report.get("questions"):
        yield ""
        yield "Undecided. Answer each one; the rules it would add are not listed above."
        for row in questions:
            yield f"  {row['name']}: {row['question']} (+{row['must']} must, {row['should']} should)"
        yield ("Add each yes to `features` in the brief, or set `style`. "
               "Record each no under `absent` in the evidence file, with how you know.")
    if on := report.get("implied"):
        yield ""
        yield f"Switched on by the brief: {ledger.switched(on)}."
    if outside := report.get("outside"):
        yield ""
        yield "Outside this brief: " + "; ".join(f"{row['scope']} ({row['rules']})" for row in outside) + "."
    yield ""
    yield "Read one in full: designverify explain RULE"


def _gaps(report, rows):
    """What wasn't measured. With their names, nobody needs to hear that some file didn't load."""
    yield from report["unloaded"]
    for row in rows:
        if row.get("reason") == "scripts" and not report.get("live"):
            yield ledger.SCRIPTED
        elif row.get("reason") != "resources":
            decision, reason = ledger.assessment(row)
            note = f" — {row['status']} ({decision}); preserve: {reason}" if reason else ""
            yield f"{row['observed']}. At {ledger.located(row.get('places') or [row['where']], report.get('names', {}))}{note}"
        elif not report["unloaded"]:
            yield "Files that didn't load, such as pictures, media or frames"


def _glance(report):
    """What is wrong with the page, in brief."""
    names, listed = report.get("names", {}), ledger.kinds(report["findings"])
    rules_map = report.get("rules", {})
    yield from _sample_header(report)
    for kind, rows in listed.items():
        gaps = list(_gaps(report, rows)) if kind == "not measured" else []
        if rows or gaps:
            yield ""
            yield "What this couldn't measure" if kind == "not measured" else kind.capitalize()
        if kind == "not measured":
            yield from (f"  {gap}" for gap in gaps)
            continue
        found = defaultdict(list)
        for row in rows:
            found[row["rule"]].append(row)
        ordered = sorted(
            found.items(),
            key=lambda item: min(_finding_sort_key(r, rules_map) for r in item[1]),
        )
        for rid, alike in ordered:
            yield f"  {rid} [{rules_map[rid]['level'].upper()}]: {rules_map[rid]['title']}"
            yield from ledger.seen(alike, names, limit=_FEW)
            if kind == "failed":
                yield from (f"    Fix: {text}" for text in dict.fromkeys(row["next"] for row in alike))
    if looks := report.get("looks"):
        yield ""
        yield "Look"
        yield from (f"  {look['name']}: {look['says']}" for look in looks)
    yield ""
    if report["above"]:
        yield "This page uses files from outside its own folder, which this left out. To include them, run:"
    elif any(listed.values()):
        yield "For the reasons, remedies and sources, run:"
    if report["above"] or any(listed.values()):
        yield report["check"]
        yield ""
    yield f"Nothing is verified yet: {report['rules_not_tested']} rules weren't tested, and the others only in part."


def _started(report):
    before, extra = report["checked_before"], report["recommended"]
    claims = report["blank"] - report["required"] - before - extra
    more = [f"{count} {what}" for count, what in ((claims, "for the looks you claim"), (before, "checked before"),
                                                  (extra, "recommended")) if count]
    yield (f"Wrote {report['evidence']} with {report['required']} required rules to check"
           + (f", plus {', '.join(more[:-1])}{' and ' * (len(more) > 1)}{more[-1]}" if more else "") + ". Nothing is verified yet.")
    if user_test_must := report.get("user_test_must"):
        noun = "rule requires" if len(user_test_must) == 1 else "rules require"
        yield (f"Warning: {len(user_test_must)} required {noun} a user test with people (`people:` field): "
               f"{', '.join(user_test_must)}.")
    if report["earlier"]:
        yield "Above each record it shows what your earlier files say" + (
            f". What is already answered for this version comes last ({report['answered']})." if report["answered"]
            else ", and it starts with what failed. An earlier pass doesn't count until someone checks it again.")
    if report["left_out"]:
        yield (f"It leaves out {report['left_out']} recommended rules, which don't change the verdict. To have them too, start another "
               "file with --recommended.")
    yield f"Files covered: {ledger.listed(report['files'])}"
    if report["not_covered"]:
        yield f"Not covered by any evidence: {ledger.listed(report['not_covered'])}"
    yield from ledger.lost(report["missing"], "root" in report["version"])


def _lint_lines(report):
    yield report["message"]
    for issue in report["issues"]:
        label = issue.get("rule") or issue.get("absent") or issue.get("overruled") or "issue"
        prefix = f"{issue['file']}: " if "file" in issue else ""
        yield f"  {prefix}{label}: {'; '.join(issue['reasons'])}"


def _summary_lines(report):
    must = report["counts"]["must"]
    yield f"Verdict: {report['verdict']}"
    yield f"Required rules: {', '.join(f'{c} {s}' for s, c in must.items())}, of {sum(must.values())}."
    if counts := report.get("dispositions"):
        yield "Shown finding dispositions: " + ", ".join(f"{n} {decision}" for decision, n in counts.items()) + "."
    for section in ("failed", "unverified"):
        if section in report:
            yield ""
            yield section.capitalize()
            for row in report[section]:
                yield f"  {row['id']} [{row['level'].upper()}]: {row['title']}"
                yield from ledger.seen(row["findings"], report["names"])
    if "open" in report:
        yield ""
        yield "Open questions"
        for row in report["open"]:
            yield f"  {row['name']}: {row['question']}"
    if "outside" in report and isinstance(report["outside"], list) and report["outside"] and "id" in report["outside"][0]:
        yield ""
        yield "Outside failures"
        for row in report["outside"]:
            yield f"  {row['id']} [{row['level'].upper()}]: {row['title']}"
            yield from ledger.seen(row["findings"], report["names"])
    if "not_counted" in report:
        yield ""
        yield "Not counted"
        for row in report["not_counted"]:
            yield f"  {row['file']}: {row['rule']}: {'; '.join(row['reasons'])}"


def _ledger(report):
    if report.get("lint"):
        yield from _lint_lines(report)
        return
    if "findings" in report:
        yield from _glance(report)
    else:
        lines = (_summary_lines if report.get("summary") or "only" in report
                 else _started if "evidence" in report else ledger.lines)(report)
        yield next(lines)  # Lead with the ledger verdict or the new evidence file.
        yield from _sample_header(report)
        yield from lines
    if diag := report.get("diagnosis"):
        yield ""
        yield from _diagnosis_lines(diag, show_measurement=False)
    yield ""
    yield from report["next"]


def _totals(counts):
    return ", ".join(f"{counts.get(key, '—')} {key}" for key in ("FAIL", "REVIEW", "UNKNOWN"))


def _sample_amount(measured, missing, noun):
    if measured is None:
        return f"{noun} not recorded"
    if missing is None:
        return f"{measured} {noun} (total not recorded)"
    return f"{measured} of {measured + missing} {noun}"


def _coverage(counts):
    runs = _sample_amount(counts.get("text_runs"), counts.get("text_unmeasured"), "text runs")
    targets = _sample_amount(counts.get("targets"), counts.get("targets_unmeasured"), "targets")
    if skipped := counts.get("text_skipped"):
        runs += f" ({skipped} more skipped: hidden, folded or disabled)"
    return f"Measured: {runs} and {targets}."


def _sample_notes(sample):
    if decisions := [f"{n} {key}" for key, n in sample.get("reviews", {}).items() if n]:
        yield "Reviews: " + ", ".join(decisions) + "."
    if sample.get("gaps"):
        def gap(row):
            states = f" ({ledger.listed(row['states'])})" if row["states"] else ""
            return f"{row['reason']} × {row['count']}{states}"

        yield "Missing evidence: " + "; ".join(map(gap, sample["gaps"])) + "."


def _measurement_lines(sample, label="Full sample"):
    # A saved verify-fix input may predate the detector and capture fields.
    page, ui = sample.get("page"), sample.get("ui")
    if page is False and ui is False:
        yield f"{label}: no measurements available."
        return
    detectors = "page and UI" if page and ui else "page only" if page else "UI only" if ui else "scope not recorded"
    coverage = "no gaps reported in selected checks" if sample.get("complete") is True else "coverage incomplete"
    yield f"{label} ({detectors}): {_totals(sample.get('counts', {}))} findings; {coverage}."
    yield from _sample_notes(sample)
    if page or sample.get("text_runs") is not None:
        yield _coverage(sample)
    mode = sample.get("settings") or {}
    options = []
    if "live" in mode:
        options.append("live" if mode["live"] else "static")
    if "touch" in mode:
        options.append("touch" if mode["touch"] else "pointer")
    if mode.get("pixels"):
        options.append("pixel contrast")
    if mode.get("ax"):
        options.append("accessibility tree")
    if states := sample.get("states") or sample.get("ui_states"):
        options.append("states: " + ledger.listed(states))
    if options:
        yield "Capture: " + ", ".join(options) + "."


def _sample_header(report):
    baseline = report.get("baseline")
    if "findings" in report and not baseline:
        yield _headline(report)
    if sample := report.get("measurement"):
        yield from _measurement_lines(sample)
        if (baseline or "findings" not in report) and "rules_not_tested" in report:
            yield f"Page rules not tested: {report['rules_not_tested']}."
    if baseline:
        if "findings" in report:
            yield f"New findings only: {_totals(report['counts'])}."
        yield f"Baseline delta: {baseline['new_count']} new occurrences, {baseline['suppressed']} already present and hidden."
        if "exit_code" in baseline["filtered"]:
            yield "The check exit code reflects new findings only, not the full sample."
        else:
            yield "The audit verdict and exit code still use all evidence."


def _headline(report):
    """What was found, in the Audit page's words. Never a bare "nothing failed": say in the same breath how much wasn't measured."""
    failed, review, missed = ledger.tally(report).values()
    runs, unread = report["counts"]["text_runs"], report["counts"].get("text_unmeasured", 0)
    unstyled, unscripted = (any(row.get("reason") == lost for row in report["findings"]) for lost in ("styles", "scripts"))
    # Scripts can build most of a page, and what they build wasn't there to fail.
    parts = [f"{failed} failed" if failed else "Nothing failed" + (" without the page's scripts" if unscripted and not report.get("live") else "") if runs
             else "No text could be measured" + (f" (0 of {unread})" if unread else "")]
    if review:
        parts.append(f"{review} to review")
    if missed and (failed or runs):
        parts.append(f"{missed} not measured")
    if unstyled:
        parts.append("some CSS missing")
    if unscripted and report.get("live"):
        parts.append("some scripts unavailable")
    elif unscripted and (failed or not runs):
        parts.append("scripts not run")
    if "rules_not_tested" in report:
        parts.append(f"{report['rules_not_tested']} rules not tested")
    return ", ".join(parts)


def _finding_advice(expected, next_step, decision, reason):
    yield f"    Expected: {expected}"
    yield f"    Disposition: {decision}" + (f" — preserve: {reason}" if reason else "")
    if not reason:
        yield f"    Next: {next_step}"


def _observations(report):
    if design := report.get("design"):
        yield f"Blueprint: {design['nodes']} nodes; {design['styles']} styles. {design['scope']}"
        yield "Omissions: " + (", ".join(design["omissions"]) or "none listed")
        for adjustment in design["adjustments"]:
            yield f"Adjustment: {adjustment}"
        if utility := design.get("utility"):
            levels = ", ".join(utility["heading_levels"]) or "none"
            yield (f"Utility preset '{utility['preset']}': scale ratio {utility['scale_ratio_achieved']}×, "
                   f"min contrast {utility['min_contrast_ratio']}:1, "
                   f"contrast floor {'met' if utility['contrast_floor_met'] else 'not met'}, "
                   f"leaves {utility['leaf_count']}, headings [{levels}], "
                   f"optical shimmer pairs {utility['optical_shimmer_pairs']} (descriptive)")
        yield ""
        yield f"Measurements: {design['measured']}"
    names = report.get("names", {})
    rules_map = report.get("rules", {})
    yield from _sample_header(report)
    if "measurement" not in report:
        yield _coverage(report["counts"])
    yield f"Scope: {report['scope']}"
    yield from report.get("unloaded", ())
    grouped = defaultdict(lambda: defaultdict(list))
    for row in report["findings"]:
        decision, reason = ledger.assessment(row)
        grouped[row["rule"]][row["expected"], row["next"], decision, reason].append(row)
    ordered_rules = sorted(
        grouped.items(),
        key=lambda item: min(
            _finding_sort_key(row, rules_map)
            for rows in item[1].values()
            for row in rows
        ),
    )
    for rid, criteria in ordered_rules:
        rule = rules_map[rid]
        yield ""
        yield f"{rid} [{rule['level'].upper()}]"
        ordered_criteria = sorted(
            criteria.items(),
            key=lambda item: min(_STATUS_RANK.get(r.get("status"), 99) for r in item[1]),
        )
        for criterion, rows in ordered_criteria:
            alike = defaultdict(list)
            for row in rows:
                alike[row["status"], row["observed"], row.get("state")] += row.get("places") or [row["where"]]
            for (status, observed, state), places in sorted(alike.items(), key=lambda item: _STATUS_RANK.get(item[0][0], 99)):
                if state:
                    observed = f"{observed} (state: {state})"
                places = ledger.elements(places)
                shown, more = ledger.places(places, names, _LISTED)
                if len(shown) == 1:
                    yield f"  {status} at {shown[0]}: {observed}"
                    continue
                yield f"  {status} at {len(places)} places: {observed}"
                yield from (f"    {place}" for place in shown)
                if more:
                    yield f"    and {more} more, listed with --json"
            yield from _finding_advice(*criterion)
        yield f"  Why: {rule['rationale']}"
        if not any(reason for _, _, _, reason in criteria):
            yield f"  Remedy: {rule['remedy']}"
        elif any(decision == "violation" for _, _, decision, _ in criteria):
            yield f"  Remedy for FAIL only: {rule['remedy']}"
        sources = ", ".join(s["id"] + (" (unverified)" if "verify" in s else "") for s in rule["evidence"])
        yield f"  Basis: {rule['basis']}" + (f". Sources: {sources}" if sources else "")
        yield f"  Rule and examples: {rule['url']}"
    if looks := report.get("looks"):
        yield ""
        yield "Look"
        yield from (f"  {look['name']}: {look['says']}" for look in looks)
        yield "  See what each asks for with: designverify look LOOK"
    if "verdict" in report:
        yield ""
        yield "Not a pass: `designverify audit` tracks every rule that applies."
    if diag := report.get("diagnosis"):
        yield ""
        yield from _diagnosis_lines(diag, show_measurement=False)


def _diagnosis_lines(diag, *, show_measurement=True):
    ded, ind, abd = diag["deduction"], diag["induction"], diag["abduction"]
    if show_measurement:
        yield from _sample_header(diag)
    yield f"Deduction: verdict={ded['verdict']}, failed={len(ded['failed_rules'])}, conflicts={len(ded['conflicts'])}, unknown={len(ded['unknown_rules'])}"
    if ded["conflicts"]:
        yield "  Conflicts:"
        for c in ded["conflicts"]:
            yield f"    - {c['rule']}: {c['reason']}"
    if ded["active_caveats"]:
        yield f"  Active caveats: {', '.join(ded['active_caveats'])} (masked {len(ded['masking'])} rule(s))"
    if ded["compromised_downstream"]:
        yield f"  Compromised downstream: {', '.join(sorted(ded['compromised_downstream']))}"
    if ded.get("scope_closure") and ded["scope_closure"]["tensions"]:
        yield "  Context tensions:"
        for t in ded["scope_closure"]["tensions"]:
            yield f"    - {t['scope']}: {', '.join(t['rules'][:6])}"
    if ind["element_bounds"] or ind["rule_bounds"]:
        yield "Induction (pessimistic finite-sample bounds):"
        for key, b in {**ind["element_bounds"], **ind["rule_bounds"]}.items():
            zd = f", zero-defect<= {b['zero_defect_upper']:.3f}" if b["zero_defect_upper"] is not None else ""
            yield f"  {key}: {b['passed']}/{b['observed']} observed (total {b['total']}), pessimistic LCL={b['pessimistic_lcl']:.3f}{zd}"
    yield "Abduction (ranked minimal root-cause hypotheses):"
    if not abd["hypotheses"]:
        yield "  No fault mechanisms triggered."
    for i, h in enumerate(abd["hypotheses"], 1):
        ref = f" [REFUTED by {', '.join(h['refuted_by'])}]" if h["refuted_count"] else ""
        shared = f" shared={', '.join(h['shared_elements'][:3])}" if h["shared_elements"] else ""
        yield f"  {i}. {', '.join(h['mechanisms'])} ({h['mdl_bits']:.2f} bits, covers {len(h['covered_rules'])} rules){shared}{ref}"
    if abd["unexplained_rules"]:
        yield f"  Unexplained rules: {', '.join(abd['unexplained_rules'])}"
    if abd["discriminating_tests"]:
        yield "  Next discriminating tests:"
        for test in abd["discriminating_tests"][:5]:
            yield f"    [{test['priority']}] {test['target']}: {test['action']}"
    if ui := diag.get("ui_audit"):
        st, cnt = ui["stats"], ui["counts"]
        yield (f"UI logic tree: {st['nodes']} nodes, {st['transitions']} transitions, "
               f"{cnt['FAIL']} FAIL, {cnt['REVIEW']} REVIEW, {cnt['UNKNOWN']} UNKNOWN "
               f"(ontology ok={ui['ontology_validation']['ok']}).")
    if ana := diag.get("analogy"):
        probes = ana.get("analogical_probes") or ()
        if probes:
            yield "Analogy (advisory unmeasured blindspot probes — never PASS/FAIL):"
            for p in probes[:5]:
                bridges = []
                if p.get("shared_theorems"):
                    bridges.append(f"theorems={','.join(p['shared_theorems'][:2])}")
                if p.get("shared_mechanisms"):
                    bridges.append(f"mechs={','.join(p['shared_mechanisms'][:2])}")
                yield f"  - {p['target_rule']} (from {p['source_failed_rule']} via {'; '.join(bridges) or 'relation'})"


def _ontology_lines(report):
    if report.get("format") in ("turtle", "clif", "dot", "mermaid", "ontopsy-dsl") and "text" in report:
        yield from report["text"].rstrip("\n").splitlines()
        return
    if "has_breaking_changes" in report and "invalidated_rule_ids" in report:
        yield (
            f"Ontology diff ({report.get('engine')}): breaking={len(report.get('breaking_changes') or ())}, "
            f"non_breaking={len(report.get('non_breaking_changes') or ())}, "
            f"invalidated_rules={len(report.get('invalidated_rule_ids') or ())}."
        )
        return
    if "analogies" in report and "theorems" in report:
        yield f"Analogies for {report['rule']} (axiom: {report['axiom'] or 'none'}):"
        for item in report["analogies"]:
            brk = f" | breaks: {len(item['breaks_where'])}" if item["breaks_where"] else ""
            yield f"  - {item['rule']} (theorems={len(item['shared_theorems'])}, mechs={len(item['shared_mechanisms'])}, principles={len(item['shared_principles'])}{brk})"
        return
    if "pairs" in report and "blocking" in report:
        yield f"Orthogonality overlap audit (non-blocking): {report['pair_count']} pairs"
        for pair in report["pairs"][:10]:
            yield f"  - {' vs '.join(pair['rules'])} ({pair['element']}, {pair['axiom'] or 'none'}, {pair['check']})"
        return
    if "wilson_n" in report:
        yield (f"Sample size for minimum={report['minimum']}, margin={report['margin']}, "
               f"max_width={report['max_interval_width']}, assumed_rate={report['assumed_rate']}:")
        yield f"  Wilson n >= {report['wilson_n']} (CI={report['wilson_interval']})"
        yield f"  Clopper-Pearson n >= {report['clopper_pearson_n']} (CI={report['clopper_pearson_interval']})"
        return
    if "cells_total" in report and "primitives_count" in report:
        yield (
            f"Completeness atlas ({report['engine']}): {report['cells_covered']} covered, "
            f"{report['cells_vacuous']} vacuous, {report['cells_tier3']} Tier 3 "
            f"({report['cells_total']} total, ok={report['ok']})."
        )
        for error in report.get("errors") or ():
            yield f"  - {error}"
        return
    if "ok" in report and "errors" in report:
        yield "Ontology valid." if report["ok"] else f"Ontology invalid ({len(report['errors'])} errors):"
        for err in report["errors"]:
            yield f"  - {err}"
        yield f"Stats: {report['stats']}"
        return
    if "derived" in report and "asserted_count" in report:
        yield (f"Closure: {report['derived_count']} derived triple(s) from "
               f"{report['asserted_count']} asserted in {report['iterations']} iteration(s)"
               + (" [truncated]" if report.get("truncated") else "") + ".")
        for item in report["derived"][:30]:
            pred, s, o = item["fact"]
            yield f"  [s{item['stratum']}] ({s}, {pred}, {o}) via {item['rule']}"
        if len(report["derived"]) > 30:
            yield f"  ... ({len(report['derived']) - 30} more)"
        return
    if "active_rules" in report and "derivations" in report:
        yield f"Active rules: {len(report['active_rules'])}, conditional: {len(report['conditional_rules'])}, outside: {len(report['outside_rules'])}"
        if report["active_looks"]:
            yield f"Active looks: {', '.join(report['active_looks'])}"
        if report["tensions"]:
            yield "Tensions:"
            for t in report["tensions"]:
                yield f"  {t['scope']}: {', '.join(t['rules'])}"
        return
    if "primary" in report and "discriminating_test" in report:
        yield f"{report['id']} — {report['name']}"
        yield f"Summary: {report['summary']}"
        yield f"Primary: {', '.join(report['primary'])}"
        if report["secondary"]:
            yield f"Secondary: {', '.join(report['secondary'])}"
        if report["necessary"]:
            yield f"Necessary: {', '.join(report['necessary'])}"
        yield f"Discriminating test: {report['discriminating_test']}"
        yield f"Remedy: {report['remedy']}"
        return
    if "direct_prerequisites" in report:
        yield f"{report['id']} — {report['title']}"
        yield f"Tier: {report['tier_label']}"
        yield f"Axiom: {report['axiom_label'] or 'Ungrounded (Tier 2 hygiene or local trigger)'}"
        yield f"Proof ceiling: {report['proof_ceiling_label']}"
        yield f"Verification calculus: {report['verification_calculus_label']}"
        yield f"Scope: {report['scope_label']} (decision {report['decision']})"
        yield f"Prerequisites: {', '.join(report['direct_prerequisites']) or 'none'}"
        yield f"Downstream: {', '.join(report['direct_downstream']) or 'none'}"
        yield f"Mechanisms: {', '.join(m['id'] + ' (' + m['role'] + ')' for m in report['mechanisms']) or 'none'}"
        yield f"Masked by caveats: {', '.join(c['caveat'] for c in report['masked_by']) or 'none'}"
        return
    s = report["stats"]
    if report.get("scope") == "ui":
        yield _ui_ontology_summary(s)
        return
    yield (f"Ontology: {s['classes']} classes, {s['relations']} relations, {s['rules']} rules, "
           f"{s['mechanisms']} mechanisms ({s['mechanism_covered_rules']}/{s['rules']} covered), "
           f"{s['caveats']} caveats, {s['prerequisite_edges']} prerequisite edges, {s['triples']} triples.")
    yield f"Verification calculi: {s['verification_calculi']}"
    yield f"Proof ceilings: {s['proof_ceilings']}"


def _ui_ontology_summary(stats):
    return (f"Target-UI ontology: {stats['classes']} classes, {stats['relations']} relations, "
            f"{stats['property_chains']} property chains.")


def _ui_lines(report):
    if "schema_versions" in report and "snapshot_contract" in report:
        yield _ui_ontology_summary(report["ontology"]["stats"])
        yield f"Schemas: {report['schema_versions']}"
        yield "Provenance rules:"
        for key, text in report["epistemic_rules"].items():
            yield f"  {key}: {text}"
        return
    c = report["counts"]
    st = report["stats"]
    ep = report["epistemic"]
    yield (f"UI audit ({ep['authority']}): {c['FAIL']} failed, {c['REVIEW']} to review, {c['UNKNOWN']} unknown "
           f"({st['snapshots']} snapshot(s), {st['nodes']} node(s), {st['transitions']} transition(s), "
           f"{st['intents']} intent(s), {st['journeys']} journey(s)).")
    if sample := report.get("measurement"):
        yield from _sample_notes(sample)
    if not report["ontology_validation"]["ok"]:
        yield "Validation errors:"
        for err in report["ontology_validation"]["errors"]:
            yield f"  - {err}"
    for f in report["findings"]:
        yield f"  {f['status']} {f['rule']} [{f['audit']}] at {f['where']}: {f['observed']}"
        yield from _finding_advice(f["expected"], f["next"], *ledger.assessment(f))
    if st.get("derived_triples"):
        yield f"Ontology closure: {st['derived_triples']} derived triple(s) from {st['asserted_triples']} asserted."
    if ct := report.get("code_traceability"):
        yield (
            f"Code traceability: {len(ct['matched_links'])} matched, "
            f"{len(ct['unmatched_ui_targets'])} unmatched, "
            f"{len(ct['unguarded_destructive_links'])} unguarded destructive, "
            f"{len(ct['orphaned_backend_routes'])} orphaned backend route(s)."
        )
    if diag := report.get("diagnosis"):
        yield ""
        yield from _diagnosis_lines(diag, show_measurement=False)


def _presets(report):
    yield "Opt-in utility presets (composition choices, not audit requirements):"
    for name, spec in report["presets"].items():
        yield f"  {name}: scale={spec['scale']}, composition={spec['composition']}, harmony={spec['harmony']}"
    yield "Scales: " + ", ".join(f"{name} ({val})" if val is not None else f"{name}" for name, val in report["scales"].items())
    yield "Compositions: " + ", ".join(report["compositions"])
    yield "Harmonies: " + ", ".join(report["harmonies"])


def _evidence_recorded(report):
    updated = report["updated"]
    parts = []
    if updated["rule"]:
        parts.append(f"rule {updated['rule']}" + (f" ({updated['result']})" if updated["result"] else ""))
    if updated["absent"]:
        parts.append("absent: " + ", ".join(updated["absent"]))
    if updated["made_by"]:
        parts.append(f"made_by={updated['made_by']}")
    if updated["checked_by"]:
        parts.append(f"checked_by={updated['checked_by']}")
    detail = "; ".join(parts) or "no fields changed"
    yield f"Updated {report['evidence']}: {detail} ({report['record_count']} records total)."


def _benchmark_verdicts(report):
    yield f"  Gate 4: {'PASS' if report['gate4']['passes_gate4'] else 'FAIL'}"
    reg = report["regressions"]
    if not reg["count"]:
        yield "  Regressions: NOT RUN (0 cases)"
        return
    yield f"  Regressions: {'PASS' if reg['passed'] else 'FAIL'} ({reg['count']} cases)"
    if reg["failed_ids"]:
        yield "    Failed cases: " + ", ".join(reg["failed_ids"])


def _benchmark_lines(report):
    if report.get("schema_version") == "benchmark-repro/1":
        exp = ", ".join(report["expected_rules"]) or "none (clean regression)"
        yield f"Added benchmark repro '{report['id']}' ({report['kind']}) -> {report['file']}"
        yield f"  Manifest: {report['manifest']}"
        yield f"  Expected rules: {exp}"
        yield f"  Next: {report['next_command']}"
        return
    agg, g4 = report["aggregate"], report["gate4"]
    yield f"Benchmark ({report['corpus_size']} pages, include_ui={report['include_ui']}): {'PASS' if report['passed'] else 'FAIL'}"
    yield from _benchmark_verdicts(report)
    yield f"  Calibration: TP={agg['tp']} FN={agg['fn']} FP={agg['fp']} TN={agg['tn']} | sensitivity={g4['sensitivity']:.2f} specificity={g4['specificity']:.2f} youden_j={g4['youden_j']:.2f}"
    by_slice = report.get("by_slice") or {}
    if len(by_slice) > 1:
        for name, row in by_slice.items():
            yield f"  slice {name} ({row['count']}): TP={row['tp']} FN={row['fn']} FP={row['fp']} TN={row['tn']}"
    for page in report["pages"]:
        if not page["complete"]:
            if page.get("paint_gap") and page["id"] not in report["regressions"]["failed_ids"]:
                yield f"  - {page['id']}: detector only; {page['paint_gap']} contrast unmeasured"
            else:
                yield f"  - {page['id']}: incomplete measurements"
        if page["missed_rules"] or page["false_positive_rules"]:
            yield f"  - {page['id']}: missed={page['missed_rules']} fp={page['false_positive_rules']}"


def _repair_visual_lines(report):
    def side(image):
        if not image:
            return "missing"
        width, height = image["size"]
        return f"{width}x{height} ({image['sha256'][:10]})"

    yield f"  Visual comparison: {report['visual_scope']}"
    for state, schemes in report["visuals"].items():
        for scheme, pair in schemes.items():
            changed, total = pair["different_pixels"], pair["compared_pixels"]
            result = f"{changed}/{total} pixels changed" if total and changed is not None else "not compared"
            yield f"    {state}/{scheme}: {side(pair['before'])} -> {side(pair['after'])}; {result}."


def _self_verify_lines(report):
    loops = report["loops"]
    verdict = "PASS" if report["passed"] else "FAIL"
    yield f"Closed-loop self-verification: {verdict}"
    fo = loops["formal_ontology"]
    yield (
        f"  formal_ontology: {'PASS' if fo['passed'] else 'FAIL'} "
        f"(rulebook_errors={len(fo['rulebook_errors'])}, ui_errors={len(fo['ui_ontology_errors'])}, "
        f"intents={fo['intents_count']}, journeys={fo['journeys_count']})"
    )
    sa = loops["surface_audit"]
    yield (
        f"  surface_audit: {'PASS' if sa['passed'] else 'FAIL'} "
        f"(pages={sa['pages_checked']}, unwaived_fails={sa['unwaived_fails']}, "
        f"waived_specimens={sa['waived_specimens']}, unresolved_touchpoints={sa['unresolved_touchpoints']})"
    )
    for issue in sa["journey_details"]:
        yield f"    - {issue['rule']} at {issue['where']}: {issue['observed']}"
    for row in sa["pages"]:
        if not row["passed"]:
            detail = row.get("error") or f"{row['unwaived_fails']} unwaived FAIL(s)"
            yield f"    - {row['page']}: {detail}"
    le = loops["live_explore"]
    if le["enabled"]:
        yield (
            f"  live_explore: {'PASS' if le['passed'] else 'FAIL'} "
            f"(states={le['states_explored']}, transitions={le['transitions_explored']}, "
            f"unwaived_fails={le['unwaived_fails']}, waived_specimens={le['waived_specimens']})"
        )
    else:
        yield "  live_explore: SKIPPED"
    rc = loops["repair_convergence"]
    yield (
        f"  repair_convergence: {'PASS' if rc['passed'] else 'FAIL'} "
        f"(seeded specimen: {rc['initial_fail_count']} FAILs, missing seeds={len(rc['missing_seeded_rules'])}; "
        f"same-site repairs={len(rc['same_site_repairs'])}, remaining FAILs={rc['repaired_fail_count']}; "
        f"rewrite={rc['rewritten_specimen']})"
    )
    yield from _repair_visual_lines(rc)
    for reason in rc["incomplete_reasons"]:
        yield f"    Incomplete: {reason}"
    if not rc["rewritten_visuals_complete"]:
        yield "    Incomplete: missing visual comparison for the rewritten specimen."
    if rc["review_regressions"]:
        yield f"    New unresolved REVIEW items: {len(rc['review_regressions'])}"
    gb = loops["gate4_benchmark"]
    if gb["enabled"]:
        agg, g4 = gb["aggregate"], gb["gate4"]
        yield (
            f"  Benchmark: {'PASS' if gb['passed'] else 'FAIL'} "
            f"(calibration: TP={agg['tp']} FN={agg['fn']} FP={agg['fp']} TN={agg['tn']}, "
            f"youden_j={g4['youden_j']:.2f})"
        )
        for line in _benchmark_verdicts(gb):
            yield "  " + line
    else:
        yield "  Benchmark: SKIPPED"
    yield f"  Boundary: {report['epistemic_boundary']}"


def _verify_fix_lines(report):
    yield (
        f"Verify-fix: {report['verdict'].upper()} "
        f"({report['before_fail_count']} -> {report['after_fail_count']} FAILs; "
        f"fixed={len(report['fixed_fails'])}, remaining={len(report['remaining_fails'])}, "
        f"new FAILs={len(report['regressions'])}, new unresolved REVIEWs={len(report['review_regressions'])})"
    )
    for key, label in (("before_measurement", "Before"), ("after_measurement", "After")):
        if sample := report.get(key):
            yield from _measurement_lines(sample, label)
    yield from _repair_visual_lines(report)
    for reason in report["incomplete_reasons"]:
        yield f"  Incomplete: {reason}"
    for key, label in (("fixed_fails", "Fixed"), ("regressions", "Regressions"),
                       ("review_regressions", "New unresolved REVIEW items"),
                       ("remaining_fails", "Remaining"), ("unverified_fails", "Unverified")):
        if report[key]:
            yield f"  {label}:"
            for f in report[key][:10]:
                yield f"    - {f['rule']} at {f['where']}: {f['observed']}"
    pc = report.get("premise_check") or {}
    if pc.get("triggered"):
        yield f"  PREMISE CHECK (attempt {pc['attempt']}): {pc['reason']}"
        yield f"    Action: {pc['action']}"
    yield f"  Boundary: {report['epistemic_boundary']}"


def _compare_lines(report):
    variants = report.get("variants") or []
    pareto = set(report.get("pareto_frontier") or ())
    yield f"Variant comparison ({len(variants)} variants)"
    if report.get("brief"):
        yield f"  Brief: {report['brief']}"
    header = ("VARIANT", "FAIL", "REVIEW", "UNKNOWN", "AI-SLOP", "TEXT", "SKIPPED", "TARGETS", "COMPLETE", "PARETO")
    rows = []
    for v in variants:
        c = v["counts"]
        tx = f"{v['text_runs']}/{v['text_runs'] + v['text_unmeasured']}"
        tg = f"{v['targets']}/{v['targets'] + v['targets_unmeasured']}"
        rows.append((
            str(v["label"]),
            str(c["FAIL"]),
            str(c["REVIEW"]),
            str(c["UNKNOWN"]),
            str(v["ai_slop_findings"]),
            tx,
            str(skipped) if (skipped := v.get("measurement", {}).get("text_skipped")) is not None else "-",
            tg,
            "yes" if v["complete"] else "no",
            "yes" if v["label"] in pareto else "-",
        ))
    widths = [max(len(x) for x in col) for col in zip(header, *rows)] if rows else [len(x) for x in header]
    yield "  " + "  ".join(cell.ljust(w) for cell, w in zip(header, widths))
    for r in rows:
        yield "  " + "  ".join(cell.ljust(w) for cell, w in zip(r, widths))
    for variant in variants:
        if sample := variant.get("measurement"):
            for note in _sample_notes(sample):
                yield f"  {variant['label']}: {note}"
        adverse = variant.get("adverse_ai_slop_findings")
        if adverse is not None and adverse != variant["ai_slop_findings"]:
            yield f"  {variant['label']}: Adverse AI-slop findings: {adverse}."
    diff = report.get("differing_rules") or []
    if diff:
        yield f"  Differing rules ({len(diff)}): {', '.join(diff[:12])}" + (" ..." if len(diff) > 12 else "")
    yield f"  Pareto frontier (auto): {', '.join(report.get('pareto_frontier') or ()) or 'none'}"
    yield f"  Boundary: {report['epistemic_boundary']}"

