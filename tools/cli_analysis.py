"""Analysis CLI command handlers (`ontology`, `ui`, `benchmark`, `self-verify`, `verify-fix`, `diagnose`).

Kept separate from `cli_ops` so core lookup/audit/check/compose operations stay lean
and decoupled from ontology reasoning, UI extraction, and benchmarking.
"""
from __future__ import annotations

import argparse
from functools import partial
import json
from pathlib import Path

import catalog as catalog_mod
import cli_ops
from livecheck import automation_sets


LIVE_HELP = (
    "Run scripts, load images and emulate forced colors. Only sandboxed local files get automatic "
    "keyboard, focus, pointer, form, tab and button probes. Server URLs use passive checks and explicit steps."
)
COMPARE_EXIT_HELP = (
    "Exit 0: at least one complete variant has no automated FAILs (not a pass). "
    "Exit 1: every variant has a FAIL. Exit 2: all variants without FAILs are incomplete "
    "(UNKNOWN findings or unmeasured text or targets)."
)


def run_diagnosis(
    catalog, decisions, looks, measured, *, brief=None, audit_report=None, live=False,
    ui_report=None, ont_data=None,
):
    """Evaluate a single set of page and UI observations."""
    import calculus

    if ont_data is None:
        import ontology as ont_mod

        ont_data = ont_mod.load_ontology(catalog=catalog, decisions=decisions, looks=looks)
    findings = measured.get("findings") or []
    if ui_report and ui_report["findings"]:
        def identity(row):
            return (row.get("rule"), row.get("audit"), row.get("where"), row.get("entity_id"),
                    row.get("state"), row.get("status"), row.get("reason"))

        findings = list(findings)
        seen = {identity(row) for row in findings}
        for row in ui_report["findings"]:
            key = identity(row)
            if key not in seen:
                seen.add(key)
                findings.append(row)
    caveats = [row["reason"] for row in findings if row.get("status") == "UNKNOWN" and row.get("reason")]
    tested = ()
    if measured.get("schema_version") != "ui-audit/1":
        from pagecheck import RULES as STATIC_RULES

        tested = STATIC_RULES
        if live:
            import livecheck

            tested = STATIC_RULES | livecheck.LIVE_RULES
    context = cli_ops.context_from(brief, decisions) if brief is not None else None
    ev_status = None
    if audit_report is not None:
        ev_status = {row["id"]: row["status"] for row in audit_report.get("rules", ())}
        ev_status.update((row["id"], row["status"]) for row in audit_report.get("outside_failures", ()))
    diag = calculus.diagnose(
        ont_data,
        findings=findings,
        caveats=caveats,
        context=context,
        decisions=decisions if context is not None else None,
        looks=looks,
        evidence_status=ev_status,
        check_result=measured,
        audit_result=audit_report,
        measured_rules=tested,
    )
    if ui_report:
        diag["ui_audit"] = {
            "stats": ui_report["stats"],
            "counts": ui_report["counts"],
            "epistemic": ui_report["epistemic"],
            "reachability": ui_report["reachability"],
            "findings": ui_report["findings"],
            "ontology_validation": ui_report["ontology_validation"],
        }
    return diag


def _report_ontology(args, catalog, authored, decisions, looks, rules):
    import calculus
    import ontology as ont_mod
    import ontology_ir
    import tbox as tbox_mod

    fmt = getattr(args, "format", None) or ("umlxx-ir" if getattr(args, "umlxx_ir", False) else None)

    if getattr(args, "completeness", False):
        ont_data = ont_mod.load_ontology(catalog=catalog, decisions=authored, looks=looks)
        report = ontology_ir.audit_completeness(ont_data)
        return report, (0 if report["ok"] else 1)

    if fmt == "umlxx-overlay":
        import ui_bridge

        ont_data = ont_mod.load_ontology(catalog=catalog, decisions=authored, looks=looks)
        combined = tbox_mod.merge_umlxx_irs(
            ont_mod.to_umlxx_ir(ont_data),
            ui_bridge.to_umlxx_ontology_ir(),
            union_relations=tbox_mod.UMLXX_CONTAINS_UNION,
        )
        return combined, 0

    if fmt in ("dot", "mermaid"):
        ont_data = ont_mod.load_ontology(catalog=catalog, decisions=authored, looks=looks)
        return ontology_ir.export_ontology_graph(fmt, ont_data, ui_only=bool(args.ui)), 0

    if fmt in ("ontopsy-ir", "ontopsy-dsl"):
        ont_data = ont_mod.load_ontology(catalog=catalog, decisions=authored, looks=looks)
        ir_doc = ontology_ir.build_ontopsy_ir(ont_data)
        if fmt == "ontopsy-dsl":
            return {"format": "ontopsy-dsl", "text": ontology_ir.export_ontopsy_dsl(ir_doc)}, 0
        return ir_doc, 0

    if args.ui:
        import ui_model

        ui_ont = ui_model.load_ui_ontology()
        if args.check:
            errors = ui_model.validate_ui_ontology(ui_ont)
            return {"ok": not errors, "errors": errors, "stats": ui_ont["stats"], "scope": "ui"}, (1 if errors else 0)
        if fmt in ("umlxx-ir", "jsonld", "turtle", "clif"):
            import ui_bridge

            return tbox_mod.format_ontology_ir(ui_bridge.to_umlxx_ontology_ir(ui_ont), fmt), 0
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

    ont_data = ont_mod.load_ontology(catalog=catalog, decisions=authored, looks=looks)
    if getattr(args, "diff", None):
        diff_path = cli_ops._file(args.diff, (".json",))
        return ontology_ir.diff_ontology_ir(diff_path, ont_data), 0
    if args.sample_size is not None:
        return calculus.min_sample_size(args.sample_size, margin=args.margin, max_interval_width=args.max_width), 0
    if args.analogies:
        return calculus.analogize_rule(ont_data, args.analogies), 0
    if args.overlap_audit:
        return calculus.analogize_overlap_audit(ont_data), 0
    if args.rule:
        hood = ont_mod.rule_neighborhood(ont_data, args.rule)
        if hood is None:
            similar = ", ".join(cli_ops._similar(args.rule, rules, decisions))
            raise ValueError(f"unknown adopted rule {args.rule!r}." + (f" Close matches: {similar}." if similar else ""))
        return hood, 0
    if args.mechanism:
        mech = ont_data["mechanisms"].get(args.mechanism)
        if mech is None:
            raise ValueError(f"unknown mechanism {args.mechanism!r}. Choose from: {', '.join(sorted(ont_data['mechanisms']))}")
        return mech, 0
    if args.brief:
        ctx = cli_ops.context_from(cli_ops.load_brief(Path(args.brief)), authored)
        return calculus.deduce_scope_closure(ctx, authored, looks, ont_data), 0
    if args.closure:
        return ont_mod.derive_closure(ont_data), 0
    if args.check:
        errors = ont_mod.validate_ontology(ont_data)
        return {"ok": not errors, "errors": errors, "stats": ont_data["stats"]}, (1 if errors else 0)
    if fmt in ("umlxx-ir", "jsonld", "turtle", "clif"):
        return tbox_mod.format_ontology_ir(ont_mod.to_umlxx_ir(ont_data), fmt), 0
    return {
        "stats": ont_data["stats"],
        "classes": ont_data["tbox"]["classes"],
        "relations": ont_data["tbox"]["relations"],
        "disjoint_groups": ont_data["tbox"].get("disjoint_groups") or [],
        "mechanisms": sorted(ont_data["mechanisms"]),
    }, 0


def _report_ui(args, catalog, authored, decisions, looks, rules, evidence, checks, sets):
    import ui_model

    if args.schema:
        return ui_model.schema_contract(), 0

    behavior = None
    intents = None
    snapshots = []
    if args.from_umlxx:
        import ui_bridge

        umlxx_doc = ui_model.load_json_or_yaml(cli_ops._file(args.from_umlxx, (".json", ".yaml", ".yml")))
        snapshots, behavior, intents = ui_bridge.from_umlxx(umlxx_doc)
    elif args.from_path:
        src_path = cli_ops._file(args.from_path, (".json", ".yaml", ".yml", ".xml"))
        if args.adapter or src_path.suffix.lower() == ".xml":
            import ui_adapters

            raw_in = src_path.read_text(encoding="utf-8") if src_path.suffix.lower() == ".xml" else ui_model.load_json_or_yaml(src_path)
            snapshots = [ui_adapters.adapt_ui(raw_in, adapter=args.adapter or "auto")]
        else:
            loaded = ui_model.load_json_or_yaml(src_path)
            if loaded.get("schema_version") == "ui-snapshot/1":
                snapshots = [loaded]
            elif "snapshots" in loaded or "snapshot" in loaded:
                if isinstance(loaded.get("snapshots"), list):
                    snapshots = list(loaded["snapshots"])
                elif isinstance(loaded.get("snapshot"), dict):
                    snapshots = [loaded["snapshot"]]
                behavior = loaded.get("behavior")
                intents = loaded.get("intents")
            else:
                raise ValueError("Expected a ui-snapshot/1 document or a bundle containing 'snapshots'/'snapshot'.")
    else:
        import ui_extract

        if Path(args.target).is_dir():
            if args.explore or args.steps:
                raise ValueError("--explore and --steps cannot be combined with a directory TARGET.")
            snapshots, behavior = ui_extract.extract_ui_directory(
                args.target,
                root=args.root,
                live=bool(args.live),
                max_pages=args.max_pages,
            )
        else:
            snapshots, behavior = ui_extract.extract_ui(
                args.target,
                root=args.root,
                live=args.live,
                steps_path=args.steps,
                explore=args.explore,
                max_states=args.max_states,
                allow_destructive=args.allow_destructive,
            )

    if args.behavior:
        behavior = ui_model.load_json_or_yaml(cli_ops._file(args.behavior, (".json", ".yaml", ".yml")))
    if args.intents:
        intents = ui_model.load_json_or_yaml(cli_ops._file(args.intents, (".json", ".yaml", ".yml")))

    if args.dump_snapshot:
        out_snap = cli_ops._file(args.dump_snapshot, (".json",), new=True)
        payload_snap = snapshots[0] if len(snapshots) == 1 else snapshots
        cli_ops._save(out_snap, json.dumps(payload_snap, indent=2, allow_nan=False).encode("utf-8"))
    if args.dump_behavior and behavior is not None:
        out_beh = cli_ops._file(args.dump_behavior, (".json",), new=True)
        cli_ops._save(out_beh, json.dumps(behavior, indent=2, allow_nan=False).encode("utf-8"))
    code_links = None
    if getattr(args, "link_code", None):
        import ui_bridge

        code_links = ui_bridge.link_ui_to_code(snapshots, behavior, args.link_code)
    if args.export_umlxx:
        import ui_bridge

        out_uml = cli_ops._file(args.export_umlxx, (".json",), new=True)
        cli_ops._save(out_uml, json.dumps(ui_bridge.to_umlxx(snapshots, behavior, intents, code_links=code_links), indent=2, allow_nan=False).encode("utf-8"))

    adopted_ids = frozenset(decisions)
    report = ui_model.audit_ui_model(snapshots, behavior=behavior, intents=intents, adopted_rules=adopted_ids)
    if code_links is not None:
        import ui_bridge

        ui_bridge.attach_code_traceability(report, code_links)
    report["rules"] = {
        f["rule"]: cli_ops.explain_rule(f["rule"], rules, decisions, evidence, checks, sets=sets)
        for f in report["findings"]
        if f["rule"] in decisions
    }
    if args.diagnose:
        report["diagnosis"] = run_diagnosis(catalog, authored, looks, report)
    if not report["ontology_validation"]["ok"] or report["counts"]["UNKNOWN"] > 0:
        return report, 2
    if report["counts"]["FAIL"] > 0:
        return report, 1
    return report, 0


def summarize_check_report(report: dict) -> dict:
    """Return a context-safe summary of a check report omitting bulky raw observations/metadata."""
    compact_findings = []
    for f in report.get("findings") or ():
        if not isinstance(f, dict):
            continue
        item = {
            k: f[k]
            for k in ("status", "rule", "audit", "reason", "scheme", "state", "where", "where_label",
                      "observed", "expected", "next", "disposition", "disposition_reason")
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
    for key in ("live", "states", "baseline"):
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
    out: dict = {}
    if "target" in diag:
        out["target"] = diag["target"]
    if "counts" in diag:
        out["counts"] = diag["counts"]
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
        touch=bool(args.touch),
        pixels=bool(args.pixels),
        live=bool(args.live),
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


def _report_verify_fix(args):
    import self_verify

    before_report = None
    if args.before:
        before_path = cli_ops._file(args.before, (".json",))
        before_report = json.loads(before_path.read_text(encoding="utf-8"))
    report = self_verify.run_verify_fix(
        args.target,
        before_report=before_report,
        before_target=args.before_page,
        root=args.root,
        pixels=bool(args.pixels),
        live=bool(args.live),
        steps_path=args.steps,
        explore=bool(args.explore),
        max_states=args.max_states,
        include_ui=not args.no_ui,
        intents_path=args.intents,
        attempt=args.attempt,
    )
    return report, (0 if report["verdict"] in ("clean", "converged") else 1)


def _report_diagnose(args, catalog, authored, decisions, looks, profile, *, ont_data=None):
    if args.evidence or args.evidence_dir:
        if not args.brief:
            raise ValueError("Evidence requires a brief.")
        if cli_ops._ADDRESS.match(args.target):
            raise ValueError("Evidence must be tied to exact local HTML files, not an address.")
    ui_report = None
    if not getattr(args, "no_ui", False):
        import ui_extract
        import ui_model

        intents_doc = (
            ui_model.load_json_or_yaml(cli_ops._file(args.intents, (".json", ".yaml", ".yml")))
            if getattr(args, "intents", None) else None
        )
        snaps, beh = ui_extract.extract_ui(
            args.target,
            root=args.root,
            touch=args.touch,
            live=bool(args.live),
            steps_path=args.steps,
            explore=bool(getattr(args, "explore", False)),
            max_states=getattr(args, "max_states", 8),
        )
        ui_report = ui_model.audit_ui_model(
            snaps, behavior=beh, intents=intents_doc, adopted_rules=frozenset(decisions),
        )
        ui_model.require_valid_audit(ui_report)
    diagnose = partial(run_diagnosis, ui_report=ui_report, ont_data=ont_data)
    if args.brief and not cli_ops._ADDRESS.match(args.target):
        page = cli_ops._file(args.target, (".html", ".htm"))
        site = cli_ops._site(args.root, page)
        audit_ns = argparse.Namespace(
            command="audit", target=args.target, root=args.root, brief=args.brief,
            step0_brief=None, start=None, recommended=False, compact=False, blind=False,
            with_check=False, evidence=list(args.evidence), evidence_dir=args.evidence_dir,
            validate_evidence=False, summary=False, only=None, pixels=args.pixels,
            live=args.live, steps=args.steps, include_names=False, touch=args.touch,
            diagnose=True, json=args.json,
        )
        audited, _ = cli_ops._audit(audit_ns, page, site, catalog, authored, looks, diagnose_fn=diagnose)
        diag = audited["diagnosis"]
    else:
        brief_data = cli_ops.load_brief(Path(args.brief)) if args.brief else None
        inspected = cli_ops._inspect(args, profile)
        diag = diagnose(catalog, authored, looks, inspected, brief=brief_data, live=args.live)
        diag["counts"] = inspected.get("counts", {})
    diag["target"] = args.target
    exit_code = 1 if diag["deduction"]["verdict"] in ("failed", "conflict") else (
        2 if diag["deduction"]["verdict"] == "unverified" else 0
    )
    return diag, exit_code


def dispatch_report(args):
    """Dispatch any CLI report command, delegating core commands to cli_ops._report."""
    if args.command == "benchmark":
        return _report_benchmark(args)
    if args.command == "compare":
        return _report_compare(args)
    if args.command == "self-verify":
        return _report_self_verify(args)
    if args.command == "verify-fix":
        return _report_verify_fix(args)
    if args.command in ("ontology", "ui", "diagnose"):
        catalog = catalog_mod.catalog("default")
        profile, _, _, evidence, checks, rules = catalog
        authored = cli_ops.load_decisions(catalog_mod.GRAPH / "decisions.yaml", rules)
        decisions = cli_ops.owners(authored)
        looks = {look["id"]: look for look in cli_ops.load_looks(catalog_mod.GRAPH / "looks.yaml", authored, evidence)}
        if args.command == "ontology":
            return _report_ontology(args, catalog, authored, decisions, looks, rules)
        if args.command == "ui":
            sets = automation_sets()
            return _report_ui(args, catalog, authored, decisions, looks, rules, evidence, checks, sets)
        return _report_diagnose(args, catalog, authored, decisions, looks, profile)
    return cli_ops._report(args, diagnose_fn=run_diagnosis)
