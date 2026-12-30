"""Analysis CLI command handlers (`ontology`, `ui`, `benchmark`, `self-verify`, `verify-fix`, `diagnose`).

Kept separate from `cli_ops` so core lookup/audit/check/compose operations stay lean
and decoupled from ontology reasoning, UI extraction, and benchmarking.
"""
from __future__ import annotations

import argparse
from functools import cached_property, partial
import json
from pathlib import Path

import catalog as catalog_mod
import cli_ops
import intent
import ledger
from livecheck import automation_sets, load_steps
import measurement


LIVE_HELP = (
    "Run scripts, load images and emulate forced colors. Only sandboxed local files get automatic "
    "keyboard, focus, pointer, form, tab and button probes. Server URLs use passive checks and explicit steps."
)
COMPARE_EXIT_HELP = (
    "Exit 0: at least one complete variant has no automated FAILs (not a pass). "
    "Exit 1: every variant has a FAIL. Exit 2: all variants without FAILs are incomplete "
    "(UNKNOWN findings or unmeasured text or targets)."
)
ONTOLOGY_FORMATS = (
    "json", "umlxx-ir", "umlxx-overlay", "jsonld", "turtle", "clif", "ontopsy-ir", "ontopsy-dsl",
    "on2", "dot", "mermaid",
)


def on2_conflicts(options):
    """Only transport options can accompany a full ontology archive."""
    return options.get("format") == "on2" and any(
        key not in ("command", "format", "json", "output") and value is not None and value is not False
        for key, value in options.items()
    )


class Analysis:
    """Load shared default inputs only as needed, once per command or MCP session."""

    @cached_property
    def bundle(self):
        return catalog_mod.load_bundle("default")

    @cached_property
    def ontology(self):
        import ontology

        bundle = self.bundle
        return ontology.load_ontology(bundle["catalog"], bundle["decisions"], bundle["looks"])


def run_diagnosis(
    catalog, decisions, looks, measured, *, brief=None, audit_report=None,
    ui_report=None, ont_data=None,
):
    """Evaluate a single set of page and UI observations."""
    import calculus
    from pagecheck import sampled_rules

    if ont_data is None:
        import ontology as ont_mod

        ont_data = ont_mod.load_ontology(catalog=catalog, decisions=decisions, looks=looks)
    ui_only = measured.get("schema_version") == "ui-audit/1"
    sampled = () if ui_only else sampled_rules(measured)
    findings = measured.get("findings") or []
    if ui_report and ui_report["findings"]:
        def identity(row):
            return (intent.finding_key(row), row.get("reason"), row.get("observed"), row.get("disposition_reason"))

        findings = list(findings)
        seen = {identity(row) for row in findings}
        for row in ui_report["findings"]:
            key = identity(row)
            if key not in seen:
                seen.add(key)
                findings.append(row)
    caveats = [row["reason"] for row in findings if row.get("status") == "UNKNOWN" and row.get("reason")]
    context = cli_ops.context_from(brief, decisions) if brief is not None else None
    diag = calculus.diagnose(
        ont_data,
        findings=findings,
        caveats=caveats,
        context=context,
        decisions=decisions if context is not None else None,
        looks=looks,
        evidence_status=ledger.evidence_status(audit_report) if audit_report is not None else None,
        check_result=measured,
        audit_result=audit_report,
        measured_rules=sampled,
    )
    if ui_report is not None:
        summary = measurement.summarize(measured, ui_report, findings=findings)
        diag["page_counts"] = measured["counts"]
    elif ui_only:
        summary = measured.get("measurement") or measurement.summarize(None, measured)
    else:
        summary = measured.get("measurement") or measurement.summarize(measured)
    # Baseline filtering can later mutate the page's counts. Never let that
    # replace full diagnosis totals, or add UI nodes to the page denominators.
    diag["counts"] = dict(measured.get("counts", {}), **summary["counts"], complete=summary["complete"])
    diag["measurement"] = summary
    diag["verdict"] = diag["deduction"]["verdict"]
    if not ui_only:
        diag["rules_not_tested"] = len(ont_data["entities"]["rules"]) - len(sampled)
    for key in ("live", "states", "live_rules"):
        if key in measured:
            diag[key] = measured[key]
    if ui_report:
        diag["ui_audit"] = {
            key: ui_report[key] for key in ("stats", "counts", "epistemic", "reachability", "findings", "ontology_validation")
        }
    return diag


def _report_ontology(args, state):
    import calculus
    import ontology
    import ontology_ir
    import tbox

    fmt = args.format or ("umlxx-ir" if args.umlxx_ir else None)
    if args.completeness:
        report = ontology_ir.audit_completeness(state.ontology)
        return report, (0 if report["ok"] else 1)
    if fmt == "umlxx-overlay":
        return ontology_ir.combined_ir(state.ontology), 0
    if fmt in ("dot", "mermaid"):
        return ontology_ir.export_ontology_graph(fmt, state.ontology, ui_only=args.ui), 0
    if fmt in ("ontopsy-ir", "ontopsy-dsl", "on2"):
        ir_doc = ontology_ir.build_ontopsy_ir(state.ontology)
        if fmt == "ontopsy-dsl":
            return {"format": fmt, "text": ontology_ir.export_ontopsy_dsl(ir_doc)}, 0
        if fmt == "on2":
            import base64
            import ontology_on2

            archive, root = ontology_on2.snapshot(ontology_on2.encode(ir_doc), state.ontology)
            if not args.json:
                return archive, 0
            return {
                "format": fmt, "encoding": "base64", "data": base64.b64encode(archive).decode("ascii"),
                "sha256": root, "certified": False,
            }, 0
        return ir_doc, 0

    if args.ui:
        import ui_model

        ui_ont = ui_model.load_ui_ontology()
        if args.check:
            errors = ui_model.validate_ui_ontology(ui_ont)
            return {"ok": not errors, "errors": errors, "stats": ui_ont["stats"], "scope": "ui"}, (1 if errors else 0)
        if fmt in ("umlxx-ir", "jsonld", "turtle", "clif"):
            import ui_bridge

            return tbox.format_ontology_ir(ui_bridge.to_umlxx_ontology_ir(ui_ont), fmt), 0
        if args.closure:
            contract = ui_model.schema_contract()
            return {
                "asserted_count": 0,
                "derived_count": 0,
                "iterations": 0,
                "truncated": False,
                "derived": [],
                "property_chains": ui_ont["tbox"]["property_chains"],
                "stats": ui_ont["stats"],
                "schema_versions": contract["schema_versions"],
                "scope": "ui",
            }, 0
        return {
            "scope": "ui",
            "stats": ui_ont["stats"],
            "classes": ui_ont["tbox"]["classes"],
            "relations": ui_ont["tbox"]["relations"],
            "property_chains": ui_ont["tbox"]["property_chains"],
            "disjoint_groups": ui_ont["tbox"].get("disjoint_groups") or [],
            "vocabularies": ui_ont["vocabularies"],
        }, 0

    if args.diff:
        return ontology_ir.diff_ontology_ir(cli_ops._file(args.diff, (".json",)), state.ontology), 0
    if args.sample_size is not None:
        return calculus.min_sample_size(args.sample_size, margin=args.margin, max_interval_width=args.max_width), 0
    ont_data = state.ontology
    if args.analogies:
        return calculus.analogize_rule(ont_data, args.analogies), 0
    if args.overlap_audit:
        return calculus.analogize_overlap_audit(ont_data), 0
    if args.rule:
        hood = ontology.rule_neighborhood(ont_data, args.rule)
        if hood is None:
            similar = ", ".join(cli_ops._similar(args.rule, state.bundle["catalog"][-1], state.bundle["by_rule"]))
            raise ValueError(f"unknown adopted rule {args.rule!r}." + (f" Close matches: {similar}." if similar else ""))
        return hood, 0
    if args.mechanism:
        mech = ont_data["mechanisms"].get(args.mechanism)
        if mech is None:
            raise ValueError(f"unknown mechanism {args.mechanism!r}. Choose from: {', '.join(sorted(ont_data['mechanisms']))}")
        return mech, 0
    if args.brief:
        authored = state.bundle["decisions"]
        ctx = cli_ops.context_from(cli_ops.load_brief(Path(args.brief)), authored)
        return calculus.deduce_scope_closure(ctx, authored, state.bundle["looks"], ont_data), 0
    if args.closure:
        return ont_data["closure"], 0
    if args.check:
        errors = ontology.validate_ontology(ont_data)
        return {"ok": not errors, "errors": errors, "stats": ont_data["stats"]}, (1 if errors else 0)
    if fmt in ("umlxx-ir", "jsonld", "turtle", "clif"):
        return tbox.format_ontology_ir(ontology.to_umlxx_ir(ont_data), fmt), 0
    return {
        "stats": ont_data["stats"],
        "classes": ont_data["tbox"]["classes"],
        "relations": ont_data["tbox"]["relations"],
        "disjoint_groups": ont_data["tbox"].get("disjoint_groups") or [],
        "mechanisms": sorted(ont_data["mechanisms"]),
    }, 0


def _ui_document(source, *, xml=False):
    import ui_model

    if isinstance(source, dict):
        return source
    suffixes = (".json", ".yaml", ".yml")
    path = cli_ops._file(source, (*suffixes, ".xml") if xml else suffixes)
    if path.suffix.lower() == ".xml":
        return path.read_text(encoding="utf-8")
    return ui_model.load_json_or_yaml(path)


def _ui_source(args, snapshot, umlxx, xml_text, steps):
    """Read a file or inline model, or extract one from a target."""
    if xml_text is not None:
        import ui_adapters

        return [ui_adapters.adapt_ui(xml_text, adapter=args.adapter or "android-xml")], None, None
    if umlxx is not None:
        import ui_bridge

        return ui_bridge.from_umlxx(_ui_document(umlxx))
    if snapshot is not None:
        doc = _ui_document(snapshot, xml=True)
        if args.adapter or isinstance(doc, str):
            import ui_adapters

            return [ui_adapters.adapt_ui(doc, adapter=args.adapter or "auto")], None, None
        if doc.get("schema_version") == "ui-snapshot/1":
            return [doc], None, None
        if "snapshots" in doc:
            snapshots = doc["snapshots"]
            if "snapshot" in doc or not isinstance(snapshots, list) or not snapshots:
                raise ValueError("Expected a non-empty 'snapshots' list without a separate 'snapshot'.")
        elif isinstance(doc.get("snapshot"), dict):
            snapshots = [doc["snapshot"]]
        else:
            raise ValueError("Expected a ui-snapshot/1 document or a bundle containing 'snapshots'/'snapshot'.")
        return snapshots, doc.get("behavior"), doc.get("intents")
    if not args.target:
        raise ValueError("Provide a target, a UI snapshot or bundle, XML, an umlxx graph, or request the schema.")

    import ui_extract

    if Path(args.target).is_dir():
        if args.explore or args.steps:
            raise ValueError("Exploration and steps cannot be combined with a directory target.")
        snapshots, behavior = ui_extract.extract_ui_directory(
            args.target, root=args.root, live=args.live, max_pages=args.max_pages,
        )
    else:
        snapshots, behavior = ui_extract.extract_ui(
            args.target, root=args.root, live=args.live, steps=steps, explore=args.explore,
            max_states=args.max_states, allow_destructive=args.allow_destructive,
        )
    return snapshots, behavior, None


def _ui_documents(args, snapshot, umlxx, xml_text=None):
    extract = snapshot is None and umlxx is None and xml_text is None and args.target
    steps = load_steps(args.steps) if extract and args.steps else ()
    snapshots, behavior, intents = _ui_source(args, snapshot, umlxx, xml_text, steps)
    if args.behavior is not None:
        behavior = _ui_document(args.behavior)
    if args.intents is not None:
        intents = _ui_document(args.intents)
    mode = measurement.ui_settings(live=args.live, steps=steps) if extract else None
    return snapshots, behavior, intents, mode


def _audit_ui(args, state, snapshots, behavior, intents, mode):
    import ui_model

    bundle = state.bundle
    report = ui_model.audit_ui_model(
        snapshots, behavior=behavior, intents=intents, adopted_rules=frozenset(bundle["by_rule"]),
    )
    if mode is not None:
        report["settings"] = mode
        report["states"] = [snap["state_id"] for snap in snapshots]
    report["measurement"] = measurement.summarize(None, report)
    if args.link_code or args.export_umlxx:
        import ui_bridge

        ui_model.require_valid_audit(report)
        links = ui_bridge.link_ui_to_code(snapshots, behavior, args.link_code) if args.link_code else None
        ui_bridge.attach_code_traceability(report, links)
        if args.export_umlxx:
            report["umlxx"] = ui_bridge.to_umlxx(snapshots, behavior, intents, code_links=links)
    if args.diagnose:
        report["diagnosis"] = run_diagnosis(
            bundle["catalog"], bundle["decisions"], bundle["looks"], report, ont_data=state.ontology,
        )
    if not report["ontology_validation"]["ok"] or report["counts"]["UNKNOWN"]:
        return report, 2
    return report, (1 if report["counts"]["FAIL"] else 0)


def _save_json(path, doc):
    out = cli_ops._file(path, (".json",), new=True)
    cli_ops._save(out, json.dumps(doc, indent=2, allow_nan=False).encode("utf-8"))


def _report_ui(args, state):
    if args.schema:
        import ui_model

        return ui_model.schema_contract(), 0

    source = args.from_path
    if source and source.lstrip().startswith("{") and source.rstrip().endswith("}"):
        from primitives import parse_json

        source = parse_json(source.encode("utf-8"))
        args.from_path = None  # Do not use the full inline document as a SARIF or HTML target label.
    snapshots, behavior, intents, mode = _ui_documents(args, source, args.from_umlxx)
    if args.dump_snapshot:
        if len(snapshots) == 1:
            payload = snapshots[0]
        else:
            payload = {"snapshots": snapshots}
            if behavior is not None:
                payload["behavior"] = behavior
            if intents is not None:
                payload["intents"] = intents
        _save_json(args.dump_snapshot, payload)
    if args.dump_behavior and behavior is not None:
        _save_json(args.dump_behavior, behavior)

    report, code = _audit_ui(args, state, snapshots, behavior, intents, mode)
    if args.export_umlxx:
        _save_json(args.export_umlxx, report.pop("umlxx"))
    _, _, _, evidence, checks, rules = state.bundle["catalog"]
    decisions = state.bundle["by_rule"]
    details = report["rules"] = {}
    if report["findings"]:
        sets = automation_sets()
        for finding in report["findings"]:
            rid = finding["rule"]
            if rid in decisions and rid not in details:
                details[rid] = cli_ops.explain_rule(rid, rules, decisions, evidence, checks, sets=sets)
    return report, code


def summarize_check_report(report: dict) -> dict:
    """Return a context-safe summary of a check report omitting bulky raw observations/metadata."""
    compact_findings = []
    for f in report.get("findings") or ():
        if not isinstance(f, dict):
            continue
        item = {
            k: f[k]
            for k in ("status", "rule", "audit", "reason", "scheme", "state", "where", "where_label", "places",
                      "entity_id", "observed", "expected", "next", "disposition", "disposition_reason")
            if k in f and f[k] is not None
        }
        compact_findings.append(item)
    out = {
        "scope": report.get("scope"),
        "counts": report.get("counts"),
        "looks": [
            {k: lk[k] for k in ("id", "name", "says") if k in lk}
            for lk in (report.get("looks") or ())
            if isinstance(lk, dict)
        ],
        "findings": compact_findings,
    }
    if report.get("unloaded"):
        out["unloaded"] = list(report["unloaded"])
    for key in ("live", "states", "live_rules", "baseline", "measurement", "verdict", "rules_not_tested", "asset_counts"):
        if key in report:
            out[key] = report[key]
    if "diagnosis" in report and isinstance(report["diagnosis"], dict):
        out["diagnosis"] = summarize_diagnose_report(report["diagnosis"])
    return out


def summarize_diagnose_report(diag: dict) -> dict:
    """Return a context-safe summary of a diagnosis report omitting raw finding/rule-state arrays."""
    ded = diag.get("deduction") or {}
    abd = diag.get("abduction") or {}
    ana = diag.get("analogy") or {}
    keys = ("target", "counts", "page_counts", "live", "states", "live_rules", "baseline", "measurement", "verdict", "rules_not_tested")
    out = {key: diag[key] for key in keys if key in diag}
    out["deduction"] = {
        "verdict": ded.get("verdict"),
        "failed_rules": list(ded.get("failed_rules") or ()),
        "conflicts": list(ded.get("conflicts") or ()),
        "unknown_rules": list(ded.get("unknown_rules") or ()),
        "active_caveats": list(ded.get("active_caveats") or ()),
        "compromised_downstream": sorted(ded.get("compromised_downstream") or ()),
    }
    out["abduction"] = {
        "hypotheses": [
            {
                "mechanisms": list(h.get("mechanisms") or ()),
                "mdl_bits": h.get("mdl_bits"),
                "covered_rules": list(h.get("covered_rules") or ()),
                "refuted_count": h.get("refuted_count", 0),
                "remedies": list(h.get("remedies") or ()),
            }
            for h in (abd.get("hypotheses") or ())[:5]
            if isinstance(h, dict)
        ],
        "unexplained_rules": list(abd.get("unexplained_rules") or ()),
        "discriminating_tests": list((abd.get("discriminating_tests") or ())[:5]),
    }
    probes = list((ana.get("analogical_probes") or ())[:5])
    if probes:
        out["analogy"] = {"analogical_probes": probes}
    if isinstance(diag.get("ui_audit"), dict):
        ui = diag["ui_audit"]
        out["ui_audit"] = {
            "stats": ui.get("stats"),
            "counts": ui.get("counts"),
            "epistemic": ui.get("epistemic"),
            "ontology_validation": ui.get("ontology_validation"),
        }
    return out


def _report_benchmark(args):
    import benchmark

    if getattr(args, "add_repro", None):
        report = benchmark.scaffold_repro(
            Path(args.corpus),
            args.id,
            Path(args.add_repro),
            expected_rules=tuple(args.expect or ()),
        )
        return report, 0
    cdir = Path(args.corpus) if args.corpus else None
    if cdir is not None and not cdir.is_dir():
        raise ValueError(f"Corpus directory not found: {cdir}")
    report = benchmark.run_benchmark(include_ui=not args.no_ui, corpus_dir=cdir)
    return report, (0 if report["passed"] else 1)


def _compare_exit(variants):
    code = 1
    for variant in variants:
        if not variant["counts"]["FAIL"]:
            if variant["complete"]:
                return 0
            code = 2
    return code


def _report_compare(args):
    import compare

    report = compare.run_compare(
        args.targets,
        root=args.root,
        brief_path=args.brief,
        touch=args.touch,
        pixels=args.pixels,
        live=args.live,
        steps_path=args.steps,
        include_ui=not args.no_ui,
        intents_path=args.intents,
        capture_screenshots=bool(args.report),
    )
    return report, _compare_exit(report["variants"])


def _report_self_verify(args):
    import self_verify

    report = self_verify.run_self_verification(
        pixels=not args.no_pixels,
        live_explore=not args.no_live,
        max_states=args.max_states,
        with_benchmark=bool(args.with_benchmark),
    )
    return report, (0 if report["passed"] else 1)


def _report_verify_fix(args, *, before_report=None):
    import self_verify

    if args.before and before_report is None:
        before_path = cli_ops._file(args.before, (".json",))
        before_report = json.loads(before_path.read_text(encoding="utf-8"))
    report = self_verify.run_verify_fix(
        args.target,
        before_report=before_report,
        before_target=args.before_page,
        root=args.root,
        pixels=args.pixels,
        live=args.live,
        steps_path=args.steps,
        explore=args.explore,
        max_states=args.max_states,
        include_ui=not args.no_ui,
        intents_path=args.intents,
        attempt=args.attempt,
    )
    return report, (0 if report["verdict"] in ("clean", "converged") else 1)


def _report_diagnose(args, state):
    if args.evidence or args.evidence_dir:
        if not args.brief:
            raise ValueError("Evidence requires a brief.")
        if cli_ops._ADDRESS.match(args.target):
            raise ValueError("Evidence must be tied to exact local HTML files, not an address.")
    bundle = state.bundle
    audit_inputs = None
    if args.brief and not cli_ops._ADDRESS.match(args.target):
        audit_inputs = cli_ops._audit_inputs(args)
        brief_data, steps, _ = audit_inputs
        touch = "touch" in cli_ops.context_from(brief_data, bundle["decisions"])["input"]
    else:
        brief_data = cli_ops.load_brief(Path(args.brief)) if args.brief else None
        steps = load_steps(args.steps) if args.steps is not None else ()
        touch = args.touch
    ui_report = None
    if not args.no_ui:
        import ui_extract
        import ui_model

        intents_doc = _ui_document(args.intents) if args.intents else None
        snaps, beh = ui_extract.extract_ui(
            args.target, root=args.root, touch=touch, live=args.live, steps=steps,
            explore=args.explore, max_states=args.max_states,
        )
        ui_report = ui_model.audit_ui_model(
            snaps, behavior=beh, intents=intents_doc, adopted_rules=frozenset(bundle["by_rule"]),
        )
        ui_model.require_valid_audit(ui_report)
        ui_report["states"] = [snap["state_id"] for snap in snaps]
    diagnose = partial(run_diagnosis, ui_report=ui_report, ont_data=state.ontology)
    if audit_inputs is not None:
        audit_ns = argparse.Namespace(
            command="audit", target=args.target, root=args.root, brief=args.brief,
            step0_brief=None, start=None, recommended=False, compact=False, blind=False,
            with_check=False, evidence=args.evidence, evidence_dir=args.evidence_dir,
            validate_evidence=False, summary=False, only=None, pixels=args.pixels,
            live=args.live, steps=args.steps, include_names=False, touch=args.touch,
            diagnose=True, json=args.json,
        )
        audited, _ = cli_ops._report(audit_ns, bundle=bundle, diagnose_fn=diagnose, audit_inputs=audit_inputs)
        diag = audited["diagnosis"]
    else:
        inspected = cli_ops._measure(args, args.target, bundle["catalog"][0], touch=touch, root=args.root, looks=(), steps=steps)
        diag = diagnose(bundle["catalog"], bundle["decisions"], bundle["looks"], inspected, brief=brief_data)
    diag["target"] = args.target
    exit_code = 1 if diag["deduction"]["verdict"] in ("failed", "conflict") else (
        2 if diag["deduction"]["verdict"] == "unverified" else 0
    )
    return diag, exit_code


def dispatch_report(args):
    """Return a report and exit code. Binary ON2 reports are bytes rather than mappings."""
    if args.command == "benchmark":
        return _report_benchmark(args)
    if args.command == "compare":
        return _report_compare(args)
    if args.command == "self-verify":
        return _report_self_verify(args)
    if args.command == "verify-fix":
        return _report_verify_fix(args)
    if args.command == "ontology":
        return _report_ontology(args, Analysis())
    if args.command == "ui":
        return _report_ui(args, Analysis())
    if args.command == "diagnose":
        return _report_diagnose(args, Analysis())
    report, code = cli_ops._report(args, diagnose_fn=run_diagnosis)
    if args.command == "audit" and args.summary and args.json and "diagnosis" in report:
        report["diagnosis"] = summarize_diagnose_report(report["diagnosis"])
    return report, code
