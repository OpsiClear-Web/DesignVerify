"""Pure-stdlib JSON-RPC 2.0 stdio MCP server for DesignVerify.

Keeps the validated catalogue (`catalog.load_bundle("default")`), decisions, and looks
warm in memory across calls. Exposes 12 typed tools over standard MCP stdio
transport without external MCP dependencies.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import yaml

import catalog
import cli_analysis
import cli_ops
from decisions import QUESTIONS, load_brief
import design
import ledger
from livecheck import automation_sets


PROTOCOL_VERSION = "2024-11-05"

_LIVE = {"type": "boolean", "default": False, "description": cli_analysis.LIVE_HELP}
_EXPLORE = {
    "type": "boolean", "default": False,
    "description": "Explore a sandboxed local file automatically (requires live: true). Use steps for server URLs.",
}

TOOLS: list[dict] = [
    {
        "name": "rules_for_brief",
        "description": "List active DesignVerify rules for a brief YAML (with optional level, tier, axiom, or automated filters) plus undecided questions and outside scopes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "brief_path": {"type": "string", "description": "Path to brief YAML file. Omit to list the full catalogue."},
                "level": {"type": "string", "enum": ["must", "should"]},
                "tier": {"type": "string"},
                "axiom": {"type": "string"},
                "automated": {"type": "string", "enum": ["any", "static", "live", "look"]},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "explain_rules",
        "description": "Explain one or more adopted rules (or all active rules for a brief). Supports compact mode dropping citations, model, and proofs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "rules": {"type": "array", "items": {"type": "string"}, "description": "Rule IDs to explain."},
                "brief_path": {"type": "string", "description": "Optional brief YAML path instead of explicit rule IDs."},
                "level": {"type": "string", "enum": ["must", "should"]},
                "tier": {"type": "string"},
                "compact": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "brief_tokens",
        "description": "Turn a design brief YAML (and optional layout JSON) into compact tokens, profile checks, guidance, and warnings.",
        "inputSchema": {
            "type": "object",
            "required": ["brief_path"],
            "properties": {
                "brief_path": {"type": "string", "description": "Path to brief YAML file."},
                "layout_path": {"type": "string", "description": "Optional layout JSON file path."},
                "profile": {"type": "string", "default": "default"},
                "full": {"type": "boolean", "default": False, "description": "Return full graph report instead of compact report."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "check_page",
        "description": "Inspect one HTML file or public HTTPS URL in Chrome. Default strips page element names (names); set include_names=true to attach where_label and next_action.",
        "inputSchema": {
            "type": "object",
            "required": ["target"],
            "properties": {
                "target": {"type": "string"},
                "root": {"type": "string"},
                "touch": {"type": "boolean", "default": False},
                "pixels": {"type": "boolean", "default": False},
                "live": _LIVE,
                "steps": {"type": "string"},
                "ax": {"type": "boolean", "default": False},
                "baseline_path": {"type": "string"},
                "include_names": {"type": "boolean", "default": False},
                "no_observations": {"type": "boolean", "default": False},
                "summary": {"type": "boolean", "default": False, "description": "Omit raw observations and rule metadata; keep findings usable as a baseline."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "audit_status",
        "description": "Audit one local HTML page against a brief and evidence files, or run fast offline evidence lint with validate_only=true (no Chrome).",
        "inputSchema": {
            "type": "object",
            "required": ["target"],
            "properties": {
                "target": {"type": "string"},
                "brief_path": {"type": "string"},
                "root": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "evidence_dir": {"type": "string"},
                "pixels": {"type": "boolean", "default": False},
                "live": _LIVE,
                "steps": {"type": "string"},
                "summary": {"type": "boolean", "default": False},
                "only": {"type": "string", "description": "Comma-separated subset of: failed,unverified,open,outside,not_counted"},
                "include_names": {"type": "boolean", "default": False},
                "validate_only": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "start_evidence",
        "description": "Create a new blank evidence YAML tied to the exact page/brief/rules version hashes.",
        "inputSchema": {
            "type": "object",
            "required": ["target", "brief_path", "output_path"],
            "properties": {
                "target": {"type": "string"},
                "brief_path": {"type": "string"},
                "output_path": {"type": "string"},
                "root": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "evidence_dir": {"type": "string"},
                "pixels": {"type": "boolean", "default": False},
                "live": _LIVE,
                "steps": {"type": "string"},
                "recommended": {"type": "boolean", "default": False},
                "compact": {"type": "boolean", "default": False},
                "blind": {"type": "boolean", "default": False},
                "with_check": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "record_evidence",
        "description": "Atomically record or update one rule entry, absent reason, made_by, or checked_by inside an existing evidence YAML file.",
        "inputSchema": {
            "type": "object",
            "required": ["evidence_path"],
            "properties": {
                "evidence_path": {"type": "string"},
                "rule": {"type": "string"},
                "result": {"type": "string", "enum": ["pass", "fail", "not-applicable"]},
                "where": {"type": "string"},
                "observed": {"type": "string"},
                "method": {"type": "string"},
                "people": {"type": "integer", "minimum": 0},
                "absent": {"type": "object", "additionalProperties": {"type": "string"}},
                "made_by": {"type": "string"},
                "checked_by": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "diagnose_page",
        "description": "Run unified deductive, inductive, abductive, and analogical diagnosis over a local HTML file or public HTTPS URL.",
        "inputSchema": {
            "type": "object",
            "required": ["target"],
            "properties": {
                "target": {"type": "string"},
                "root": {"type": "string"},
                "touch": {"type": "boolean", "default": False},
                "pixels": {"type": "boolean", "default": False},
                "live": _LIVE,
                "steps": {"type": "string"},
                "explore": _EXPLORE,
                "max_states": {"type": "integer", "minimum": 1, "maximum": 25, "default": 8},
                "max_pages": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
                "include_ui": {"type": "boolean", "default": True},
                "intents_path": {"type": "string"},
                "brief_path": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "evidence_dir": {"type": "string"},
                "summary": {"type": "boolean", "default": False, "description": "Emit a compact context-safe diagnosis summary."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "query_ontology",
        "description": "Inspect the formal ontology, a rule neighborhood, an abductive mechanism, brief scope proof chains, validation status, or inductive calculators.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ui": {"type": "boolean", "default": False},
                "rule": {"type": "string"},
                "analogies": {"type": "string"},
                "overlap_audit": {"type": "boolean", "default": False},
                "mechanism": {"type": "string"},
                "brief_path": {"type": "string"},
                "validate": {"type": "boolean", "default": False},
                "completeness": {"type": "boolean", "default": False},
                "diff_path": {"type": "string"},
                "umlxx_ir": {"type": "boolean", "default": False},
                "format": {"type": "string", "enum": ["json", "umlxx-ir", "umlxx-overlay", "jsonld", "turtle", "clif", "ontopsy-ir", "ontopsy-dsl", "dot", "mermaid"]},
                "closure": {"type": "boolean", "default": False},
                "sample_size": {"type": "object"},
                "pessimistic_coverage": {"type": "object"},
                "held_out_discrimination": {"type": "object"},
                "family_wise_alpha": {"type": "object"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "audit_ui_model",
        "description": "Audit a framework-agnostic UI logic tree, behavior state graph, user intentions/journeys, or interchange IR graph. Returns canonical semantic faults, ontology closure, and Axiom A1.1 epistemic status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "schema": {"type": "boolean", "default": False},
                "target": {"type": "string"},
                "root": {"type": "string"},
                "live": {"type": "boolean", "default": False},
                "steps": {"type": "string"},
                "explore": _EXPLORE,
                "max_states": {"type": "integer", "minimum": 1, "maximum": 25, "default": 8},
                "max_pages": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
                "allow_destructive": {"type": "boolean", "default": False, "description": "Allow destructive-looking controls during local file exploration only."},
                "adapter": {"type": "string", "enum": ["auto", "flutter", "android-xml", "swiftui", "figma"]},
                "xml_text": {"type": "string"},
                "snapshot_path": {"type": "string"},
                "snapshot": {"type": "object"},
                "behavior_path": {"type": "string"},
                "behavior": {"type": "object"},
                "intents_path": {"type": "string"},
                "intents": {"type": "object"},
                "umlxx_path": {"type": "string"},
                "umlxx": {"type": "object"},
                "export_umlxx": {"type": "boolean", "default": False},
                "link_code": {"type": "string"},
                "diagnose": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "verify_fix",
        "description": "Verify that a fixed page reduces automated FAILs relative to a prior report or earlier page without introducing regressions.",
        "inputSchema": {
            "type": "object",
            "required": ["target"],
            "properties": {
                "target": {"type": "string"},
                "before_path": {"type": "string"},
                "before_report": {"type": "object"},
                "before_target": {"type": "string"},
                "root": {"type": "string"},
                "pixels": {"type": "boolean", "default": False},
                "live": _LIVE,
                "steps": {"type": "string"},
                "explore": _EXPLORE,
                "max_states": {"type": "integer", "minimum": 1, "maximum": 25, "default": 8},
                "max_pages": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
                "include_ui": {"type": "boolean", "default": True},
                "intents_path": {"type": "string"},
                "attempt": {"type": "integer", "minimum": 1, "default": 1, "description": "Fix iteration number (>= 1); attempt >= 2 with unchanged/regressed findings triggers a premise check."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "compare_variants",
        "description": "Compare 2-6 HTML variants under identical automated checks. Returns counts, completeness, AI-slop hits, differing rules and a Pareto frontier, not a score. " + cli_analysis.COMPARE_EXIT_HELP,
        "inputSchema": {
            "type": "object",
            "required": ["targets"],
            "properties": {
                "targets": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 6},
                "root": {"type": "string"},
                "brief_path": {"type": "string"},
                "touch": {"type": "boolean", "default": False},
                "pixels": {"type": "boolean", "default": False},
                "live": _LIVE,
                "steps": {"type": "string"},
                "include_ui": {"type": "boolean", "default": True},
                "intents_path": {"type": "string"},
                "summary": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    },
]


class ServerState:
    """Lazily loads and caches the validated DesignVerify catalogue in memory."""

    def __init__(self) -> None:
        self._loaded = False
        self.catalog = None
        self.profile = None
        self.elements = None
        self.principles = None
        self.evidence = None
        self.checks = None
        self.rules = None
        self.authored = None
        self.decisions = None
        self.looks = None
        self.sets = None
        self.methods = None
        self.ontology = None

    def ensure_loaded(self) -> None:
        if self._loaded:
            return
        import ontology as ont_mod

        bundle = catalog.load_bundle("default")
        self.catalog = bundle["catalog"]
        profile, elements, principles, evidence, checks, rules = self.catalog
        authored = bundle["decisions"]
        looks = bundle["looks"]
        self.profile = profile
        self.elements = elements
        self.principles = principles
        self.evidence = evidence
        self.checks = checks
        self.rules = rules
        self.authored = authored
        self.decisions = bundle["by_rule"]
        self.looks = looks
        self.sets = automation_sets()
        self.methods = {rid: rule["check"] for rid, rule in rules.items() if "check" in rule}
        self.ontology = ont_mod.load_ontology(
            catalog=self.catalog,
            decisions=authored,
            looks=looks,
        )
        self._loaded = True


def _explain_one(state: ServerState, rid: str, *, compact: bool = False) -> dict:
    return cli_ops.explain_rule(rid, state.rules, state.decisions, state.evidence, state.checks,
                            sets=state.sets, compact=compact)


def _strip_private(report: dict, *, include_names: bool = False, no_observations: bool = False) -> dict:
    drop = ("next", "check", "unloaded", "above") if include_names else ("names", "next", "check", "unloaded", "above")
    payload = {key: value for key, value in report.items() if key not in drop}
    if no_observations:
        payload.pop("observations", None)
    return payload


def call_tool(name: str, arguments: dict | None, state: ServerState) -> tuple[dict, bool]:
    """Dispatch a single MCP tool call. Returns `(payload, is_error)`."""
    args = arguments or {}
    if not isinstance(args, dict):
        return {"error": "Tool arguments must be a JSON object."}, True
    try:
        state.ensure_loaded()
        if name == "rules_for_brief":
            brief = load_brief(Path(args["brief_path"])) if args.get("brief_path") else None
            report = cli_ops._selection(
                brief, args.get("level"), state.rules, state.checks, state.authored,
                tier=args.get("tier"), axiom=args.get("axiom"), automated=args.get("automated"),
            )
            if brief is not None:
                listed = {row["id"] for row in report["rules"]}
                report["looks"] = [cli_ops._claimed(state.looks[lid], listed) for lid in report["looks"]]
            return report, False

        if name == "explain_rules":
            rule_ids = args.get("rules")
            brief_path = args.get("brief_path")
            compact = bool(args.get("compact", False))
            if bool(rule_ids) == bool(brief_path):
                raise ValueError("Provide either `rules` (non-empty list) or `brief_path`, not both.")
            if brief_path:
                selected = cli_ops._selection(
                    load_brief(Path(brief_path)), args.get("level"), state.rules, state.checks, state.authored,
                    tier=args.get("tier"),
                )
                return {"rules": [_explain_one(state, row["id"], compact=compact) for row in selected["rules"]]}, False
            if not isinstance(rule_ids, list) or not all(isinstance(r, str) for r in rule_ids):
                raise ValueError("`rules` must be a list of rule ID strings.")
            if len(rule_ids) == 1:
                return _explain_one(state, rule_ids[0], compact=compact), False
            return {"rules": [_explain_one(state, rid, compact=compact) for rid in rule_ids]}, False

        if name == "brief_tokens":
            brief_path = cli_ops._file(args["brief_path"], (".yaml", ".yml"))
            layout_path = cli_ops._file(args["layout_path"], (".json",)) if args.get("layout_path") else None
            profile_name = args.get("profile", "default")
            if args.get("full"):
                ns = argparse.Namespace(
                    context=brief_path, profile=profile_name, layout=layout_path,
                    verify=False, all=False, json=True, explain=None,
                )
                return design.report(ns), False
            return design.compact_report(brief_path, layout_path=layout_path, profile_name=profile_name), False

        if name == "check_page":
            target = args["target"]
            live = bool(args.get("live", False))
            steps = args.get("steps")
            if steps and not live:
                raise ValueError("`steps` requires `live: true`.")
            include_names = bool(args.get("include_names", False))
            ns = argparse.Namespace(
                command="check", target=target, root=args.get("root"),
                touch=bool(args.get("touch", False)), pixels=bool(args.get("pixels", False)),
                live=live, steps=steps, ax=bool(args.get("ax", False)),
                baseline=args.get("baseline_path"), sarif=False, report=None,
                include_names=include_names,
                no_observations=bool(args.get("no_observations", False)), json=True,
            )
            report, code = cli_ops._report(ns)
            report.pop("_screenshot", None)
            payload = _strip_private(report, include_names=include_names, no_observations=ns.no_observations)
            if args.get("summary"):
                payload = cli_analysis.summarize_check_report(payload)
            payload["exit_code"] = code
            return payload, False

        if name == "audit_status":
            live = bool(args.get("live", False))
            steps = args.get("steps")
            if steps and not live:
                raise ValueError("`steps` requires `live: true`.")
            include_names = bool(args.get("include_names", False))
            validate_only = bool(args.get("validate_only", False))
            brief_path = args.get("brief_path")
            if validate_only and not brief_path:
                raise ValueError("`validate_only` requires `brief_path`.")
            ns = argparse.Namespace(
                command="audit", target=args["target"], root=args.get("root"),
                brief=brief_path, step0_brief=None, start=None,
                recommended=False, compact=False, blind=False, with_check=False,
                evidence=list(args.get("evidence") or ()), evidence_dir=args.get("evidence_dir"),
                validate_evidence=validate_only, summary=bool(args.get("summary", False)),
                only=args.get("only"), pixels=bool(args.get("pixels", False)),
                live=live, steps=steps, include_names=include_names, touch=False,
                json=True,
            )
            report, code = cli_ops._report(ns)
            payload = _strip_private(report, include_names=include_names)
            payload["exit_code"] = code
            return payload, False

        if name == "start_evidence":
            live = bool(args.get("live", False))
            steps = args.get("steps")
            if steps and not live:
                raise ValueError("`steps` requires `live: true`.")
            ns = argparse.Namespace(
                command="audit", target=args["target"], root=args.get("root"),
                brief=args["brief_path"], step0_brief=None, start=args["output_path"],
                recommended=bool(args.get("recommended", False)),
                compact=bool(args.get("compact", False)),
                blind=bool(args.get("blind", False)),
                with_check=bool(args.get("with_check", False)),
                evidence=list(args.get("evidence") or ()), evidence_dir=args.get("evidence_dir"),
                validate_evidence=False, summary=False, only=None,
                pixels=bool(args.get("pixels", False)), live=live, steps=steps,
                include_names=False, touch=False, json=True,
            )
            report, code = cli_ops._report(ns)
            payload = _strip_private(report)
            payload["exit_code"] = code
            return payload, False

        if name == "record_evidence":
            target = cli_ops._file(args["evidence_path"], (".yaml", ".yml"))
            absent = args.get("absent")
            if absent is not None and not isinstance(absent, dict):
                raise ValueError("`absent` must be an object mapping feature names to reasons.")
            doc = ledger.record_entry(
                target,
                rule=args.get("rule"),
                result=args.get("result"),
                where=args.get("where"),
                observed=args.get("observed"),
                method=args.get("method"),
                people=args.get("people"),
                absent=absent,
                made_by=args.get("made_by"),
                checked_by=args.get("checked_by"),
                known_rules=state.rules,
                features=(*QUESTIONS, *cli_ops.RECOGNISED),
                methods=state.methods,
            )
            return {
                "evidence": str(target),
                "updated": {
                    "rule": args.get("rule"),
                    "result": args.get("result"),
                    "absent": list(absent.keys()) if absent else [],
                    "made_by": doc.get("made_by", ""),
                    "checked_by": doc.get("checked_by", ""),
                },
                "record_count": len(doc.get("records") or ()),
            }, False

        if name == "diagnose_page":
            live = bool(args.get("live", False))
            steps = args.get("steps")
            explore = bool(args.get("explore", False))
            max_states = int(args.get("max_states", 8))
            if steps and not live:
                raise ValueError("`steps` requires `live: true`.")
            if explore and not live:
                raise ValueError("`explore` requires `live: true`.")
            if not 1 <= max_states <= 25:
                raise ValueError("`max_states` must be between 1 and 25.")
            ns = argparse.Namespace(
                command="diagnose", target=args["target"], root=args.get("root"),
                touch=bool(args.get("touch", False)), pixels=bool(args.get("pixels", False)),
                live=live, steps=steps, explore=explore, max_states=max_states,
                no_ui=not bool(args.get("include_ui", True)), intents=args.get("intents_path"),
                brief=args.get("brief_path"),
                evidence=list(args.get("evidence") or ()), evidence_dir=args.get("evidence_dir"),
                json=True,
            )
            payload, code = cli_analysis._report_diagnose(
                ns, state.catalog, state.authored, state.decisions, state.looks, state.profile, ont_data=state.ontology,
            )
            if args.get("summary"):
                payload = cli_analysis.summarize_diagnose_report(payload)
            payload["exit_code"] = code
            return payload, False

        if name == "query_ontology":
            import calculus
            import ontology as ont_mod
            import tbox as tbox_mod

            fmt = args.get("format") or ("umlxx-ir" if args.get("umlxx_ir") else None)

            if "completeness" in args and not isinstance(args["completeness"], bool):
                raise ValueError("`completeness` must be a boolean.")
            if args.get("completeness"):
                import ontology_ir

                report = ontology_ir.audit_completeness(state.ontology)
                report["exit_code"] = 0 if report["ok"] else 1
                return report, False

            if fmt == "umlxx-overlay":
                import ui_bridge

                return tbox_mod.merge_umlxx_irs(
                    ont_mod.to_umlxx_ir(state.ontology),
                    ui_bridge.to_umlxx_ontology_ir(),
                    union_relations=tbox_mod.UMLXX_CONTAINS_UNION,
                ), False

            if args.get("diff_path"):
                import ontology_ir

                return ontology_ir.diff_ontology_ir(
                    cli_ops._file(args["diff_path"], (".json",)), state.ontology,
                ), False

            if fmt in ("dot", "mermaid"):
                import ontology_ir

                return ontology_ir.export_ontology_graph(fmt, state.ontology, ui_only=bool(args.get("ui"))), False

            if fmt in ("ontopsy-ir", "ontopsy-dsl"):
                import ontology_ir

                ir_doc = ontology_ir.build_ontopsy_ir(state.ontology)
                if fmt == "ontopsy-dsl":
                    return {"format": "ontopsy-dsl", "text": ontology_ir.export_ontopsy_dsl(ir_doc)}, False
                return ir_doc, False

            if args.get("ui"):
                import ui_model

                ui_ont = ui_model.load_ui_ontology()
                if args.get("validate"):
                    errs = ui_model.validate_ui_ontology(ui_ont)
                    return {"ok": not errs, "errors": errs, "stats": ui_ont["stats"], "scope": "ui"}, False
                if fmt in ("umlxx-ir", "jsonld", "turtle", "clif"):
                    import ui_bridge

                    return tbox_mod.format_ontology_ir(ui_bridge.to_umlxx_ontology_ir(ui_ont), fmt), False
                return {
                    "scope": "ui",
                    "stats": ui_ont["stats"],
                    "classes": ui_ont["tbox"]["classes"],
                    "relations": ui_ont["tbox"]["relations"],
                    "property_chains": ui_ont["tbox"]["property_chains"],
                    "disjoint_groups": ui_ont["tbox"].get("disjoint_groups") or [],
                    "vocabularies": ui_ont["vocabularies"],
                }, False

            if args.get("sample_size") is not None:
                spec = args["sample_size"]
                if not isinstance(spec, dict):
                    raise ValueError("`sample_size` must be an object.")
                return calculus.min_sample_size(
                    spec["minimum"],
                    margin=spec.get("margin", 0.0),
                    max_interval_width=spec.get("max_interval_width"),
                    alpha=spec.get("alpha", 0.05),
                    assumed_rate=spec.get("assumed_rate", 1.0),
                ), False
            if args.get("pessimistic_coverage") is not None:
                spec = args["pessimistic_coverage"]
                if not isinstance(spec, dict):
                    raise ValueError("`pessimistic_coverage` must be an object.")
                return calculus.pessimistic_coverage_bound(
                    int(spec["passed"]), int(spec["observed"]), int(spec["total"]),
                    alpha=spec.get("alpha", 0.05),
                ), False
            if args.get("held_out_discrimination") is not None:
                spec = args["held_out_discrimination"]
                if not isinstance(spec, dict):
                    raise ValueError("`held_out_discrimination` must be an object.")
                return calculus.held_out_discrimination(
                    int(spec["tp"]), int(spec["fn"]), int(spec["fp"]), int(spec["tn"]),
                    alpha=spec.get("alpha", 0.05),
                ), False
            if args.get("family_wise_alpha") is not None:
                spec = args["family_wise_alpha"]
                if not isinstance(spec, dict):
                    raise ValueError("`family_wise_alpha` must be an object.")
                return calculus.family_wise_alpha(
                    float(spec["per_test_alpha"]), int(spec["num_tests"]),
                ), False
            if args.get("analogies"):
                return calculus.analogize_rule(state.ontology, args["analogies"]), False
            if args.get("overlap_audit"):
                return calculus.analogize_overlap_audit(state.ontology), False
            if args.get("rule"):
                hood = ont_mod.rule_neighborhood(state.ontology, args["rule"])
                if hood is None:
                    raise ValueError(f"Unknown adopted rule {args['rule']!r}.")
                return hood, False
            if args.get("mechanism"):
                mech = state.ontology["mechanisms"].get(args["mechanism"])
                if mech is None:
                    raise ValueError(f"Unknown mechanism {args['mechanism']!r}.")
                return mech, False
            if args.get("brief_path"):
                from decisions import context_from

                ctx = context_from(load_brief(Path(args["brief_path"])), state.authored)
                return calculus.deduce_scope_closure(ctx, state.authored, state.looks, state.ontology), False
            if args.get("closure"):
                return ont_mod.derive_closure(state.ontology), False
            if args.get("validate"):
                errs = ont_mod.validate_ontology(state.ontology)
                return {"ok": not errs, "errors": errs, "stats": state.ontology["stats"]}, False
            if fmt in ("umlxx-ir", "jsonld", "turtle", "clif"):
                return tbox_mod.format_ontology_ir(ont_mod.to_umlxx_ir(state.ontology), fmt), False
            return {
                "stats": state.ontology["stats"],
                "classes": state.ontology["tbox"]["classes"],
                "relations": state.ontology["tbox"]["relations"],
                "disjoint_groups": state.ontology["tbox"].get("disjoint_groups") or [],
                "mechanisms": sorted(state.ontology["mechanisms"]),
            }, False

        if name == "audit_ui_model":
            import ui_model

            if args.get("schema"):
                return ui_model.schema_contract(), False

            live = bool(args.get("live", False))
            steps = args.get("steps")
            explore = bool(args.get("explore", False))
            max_states = int(args.get("max_states", 8))
            allow_destructive = bool(args.get("allow_destructive", False))
            adapter = args.get("adapter")
            if steps and not live:
                raise ValueError("`steps` requires `live: true`.")
            if explore and not live:
                raise ValueError("`explore` requires `live: true`.")

            snapshots = []
            behavior = None
            intents = None

            if args.get("xml_text") is not None:
                import ui_adapters

                if not isinstance(args["xml_text"], str):
                    raise ValueError("`xml_text` must be a string.")
                snapshots = [ui_adapters.adapt_ui(args["xml_text"], adapter=adapter or "android-xml")]
            elif args.get("umlxx") is not None:
                import ui_bridge

                if not isinstance(args["umlxx"], dict):
                    raise ValueError("`umlxx` must be an object.")
                snapshots, behavior, intents = ui_bridge.from_umlxx(args["umlxx"])
            elif args.get("umlxx_path"):
                import ui_bridge

                doc = ui_model.load_json_or_yaml(cli_ops._file(args["umlxx_path"], (".json", ".yaml", ".yml")))
                snapshots, behavior, intents = ui_bridge.from_umlxx(doc)
            elif args.get("snapshot") is not None:
                if not isinstance(args["snapshot"], dict):
                    raise ValueError("`snapshot` must be an object.")
                raw_snap = args["snapshot"]
                if adapter:
                    import ui_adapters

                    snapshots = [ui_adapters.adapt_ui(raw_snap, adapter=adapter)]
                elif raw_snap.get("schema_version") == "ui-snapshot/1":
                    snapshots = [raw_snap]
                elif isinstance(raw_snap.get("snapshots"), list):
                    snapshots = list(raw_snap["snapshots"])
                    behavior = raw_snap.get("behavior")
                    intents = raw_snap.get("intents")
                else:
                    raise ValueError("`snapshot` must be a ui-snapshot/1 object or bundle.")
            elif args.get("snapshot_path"):
                src_path = cli_ops._file(args["snapshot_path"], (".json", ".yaml", ".yml", ".xml"))
                if adapter or src_path.suffix.lower() == ".xml":
                    import ui_adapters

                    raw_in = src_path.read_text(encoding="utf-8") if src_path.suffix.lower() == ".xml" else ui_model.load_json_or_yaml(src_path)
                    snapshots = [ui_adapters.adapt_ui(raw_in, adapter=adapter or "auto")]
                else:
                    doc = ui_model.load_json_or_yaml(src_path)
                    if doc.get("schema_version") == "ui-snapshot/1":
                        snapshots = [doc]
                    elif isinstance(doc.get("snapshots"), list):
                        snapshots = list(doc["snapshots"])
                        behavior = doc.get("behavior")
                        intents = doc.get("intents")
                    else:
                        raise ValueError("`snapshot_path` must contain ui-snapshot/1 or a bundle.")
            elif args.get("target"):
                import ui_extract

                if Path(args["target"]).is_dir():
                    if explore or steps:
                        raise ValueError("`explore` and `steps` cannot be combined with a directory target.")
                    snapshots, behavior = ui_extract.extract_ui_directory(
                        args["target"], root=args.get("root"), live=live,
                        max_pages=int(args.get("max_pages", 25)),
                    )
                else:
                    snapshots, behavior = ui_extract.extract_ui(
                        args["target"], root=args.get("root"), live=live, steps_path=steps,
                        explore=explore, max_states=max_states, allow_destructive=allow_destructive,
                    )
            else:
                raise ValueError("Provide `schema: true`, `target`, `snapshot`/`snapshot_path`, `xml_text`, or `umlxx`/`umlxx_path`.")

            if args.get("behavior") is not None:
                if not isinstance(args["behavior"], dict):
                    raise ValueError("`behavior` must be an object.")
                behavior = args["behavior"]
            elif args.get("behavior_path"):
                behavior = ui_model.load_json_or_yaml(cli_ops._file(args["behavior_path"], (".json", ".yaml", ".yml")))

            if args.get("intents") is not None:
                if not isinstance(args["intents"], dict):
                    raise ValueError("`intents` must be an object.")
                intents = args["intents"]
            elif args.get("intents_path"):
                intents = ui_model.load_json_or_yaml(cli_ops._file(args["intents_path"], (".json", ".yaml", ".yml")))

            code_links = None
            if args.get("link_code"):
                import ui_bridge

                code_links = ui_bridge.link_ui_to_code(snapshots, behavior, args["link_code"])
            report = ui_model.audit_ui_model(
                snapshots, behavior=behavior, intents=intents, adopted_rules=frozenset(state.decisions),
            )
            if code_links is not None:
                import ui_bridge

                ui_bridge.attach_code_traceability(report, code_links)
            if args.get("export_umlxx"):
                import ui_bridge

                report["umlxx"] = ui_bridge.to_umlxx(snapshots, behavior=behavior, intents=intents, code_links=code_links)
            if args.get("diagnose"):
                report["diagnosis"] = cli_analysis.run_diagnosis(
                    state.catalog, state.authored, state.looks, report, ont_data=state.ontology,
                )
            report["exit_code"] = (
                2 if (not report["ontology_validation"]["ok"] or report["counts"]["UNKNOWN"] > 0)
                else (1 if report["counts"]["FAIL"] > 0 else 0)
            )
            return report, False

        if name == "verify_fix":
            import self_verify

            before_report = None
            before_target = args.get("before_target")
            if args.get("before_report") is not None:
                if not isinstance(args["before_report"], dict):
                    raise ValueError("`before_report` must be an object.")
                before_report = args["before_report"]
            elif args.get("before_path"):
                before_path = cli_ops._file(args["before_path"], (".json",))
                before_report = json.loads(before_path.read_text(encoding="utf-8"))
            report = self_verify.run_verify_fix(
                args["target"],
                before_report=before_report,
                before_target=before_target,
                root=args.get("root"),
                pixels=bool(args.get("pixels", False)),
                live=bool(args.get("live", False)),
                steps_path=args.get("steps"),
                explore=bool(args.get("explore", False)),
                max_states=int(args.get("max_states", 8)),
                include_ui=bool(args.get("include_ui", True)),
                intents_path=args.get("intents_path"),
                attempt=int(args.get("attempt", 1)),
            )
            report["exit_code"] = 0 if report["verdict"] in ("clean", "converged") else 1
            return report, False

        if name == "compare_variants":
            import compare

            targets = args.get("targets")
            if not isinstance(targets, list) or not all(isinstance(t, str) for t in targets):
                raise ValueError("`targets` must be a list of 2-6 path or URL strings.")
            report = compare.run_compare(
                targets,
                root=args.get("root"),
                brief_path=args.get("brief_path"),
                touch=bool(args.get("touch", False)),
                pixels=bool(args.get("pixels", False)),
                live=bool(args.get("live", False)),
                steps_path=args.get("steps"),
                include_ui=bool(args.get("include_ui", True)),
                intents_path=args.get("intents_path"),
                capture_screenshots=False,
            )
            report.pop("_screenshots", None)
            if args.get("summary", True):
                report = compare.summarize_compare(report)
            report["exit_code"] = cli_analysis._compare_exit(report["variants"])
            return report, False

        return {"error": f"Unknown tool {name!r}."}, True
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, RecursionError, yaml.YAMLError) as exc:
        return {"error": cli_ops._message(exc)}, True


def handle_request(message: dict, state: ServerState | None = None) -> dict | None:
    """Process one JSON-RPC 2.0 request dict. Returns None for notifications."""
    if state is None:
        state = ServerState()
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": message.get("id") if isinstance(message, dict) else None,
                "error": {"code": -32600, "message": "Invalid Request"}}
    method = message.get("method")
    msg_id = message.get("id")
    is_notification = "id" not in message

    if method == "notifications/initialized" or is_notification:
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "designverify", "version": cli_ops._pkg_version()},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = message.get("params")
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": "Invalid params"}}
        tool_name = params.get("name")
        if not isinstance(tool_name, str):
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": "Missing tool name"}}
        payload, is_error = call_tool(tool_name, params.get("arguments"), state)
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(payload, allow_nan=False)}],
                "isError": is_error,
            },
        }
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main(stdin=None, stdout=None) -> int:
    """Run the newline-delimited JSON-RPC 2.0 MCP server on stdio."""
    reader = stdin or sys.stdin
    writer = stdout or sys.stdout
    state = ServerState()
    for raw in reader:
        line = raw.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            response = handle_request(message, state)
        if response is not None:
            writer.write(json.dumps(response, allow_nan=False) + "\n")
            writer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
