"""Pure-stdlib JSON-RPC 2.0 stdio MCP server for DesignVerify.

Keeps the validated catalogue (`catalog.load_bundle("default")`), decisions, and looks
warm in memory across calls. Exposes 12 typed tools over standard MCP stdio
transport without external MCP dependencies.
"""
from __future__ import annotations

import argparse
import json
import sys

import yaml

import cli_analysis
import cli_ops
from primitives import json_float, unique_object


PROTOCOL_VERSION = "2024-11-05"

_LIVE = {"type": "boolean", "default": False, "description": cli_analysis.LIVE_HELP}
_EXPLORE = {
    "type": "boolean", "default": False,
    "description": "Explore a sandboxed local file automatically (requires live: true). Use steps for server URLs.",
}

_BEFORE_SOURCES = ("before_target", "before_path", "before_report")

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
                "baseline_path": {"type": "string", "description": "Show only new findings. Status counts and exit code reflect the delta; measurement and verdict retain the full sample."},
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
                "baseline_path": {"type": "string", "description": "Filter prior findings without changing the ledger, verdict, measurement or exit code."},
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
                "format": {
                    "type": "string", "enum": list(cli_analysis.ONTOLOGY_FORMATS),
                    "description": "Use on2 alone for the full ontology archive as base64 with its logical SHA-256 root.",
                },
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
                "snapshots": {"type": "array", "items": {"type": "object"}, "minItems": 1},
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
        "description": "Compare measurements and screenshots and check for repair regressions. Provide exactly one before source. Only before_target permits convergence; saved reports are diagnostic only.",
        "inputSchema": {
            "type": "object",
            "required": ["target"],
            "oneOf": [{"required": [key]} for key in _BEFORE_SOURCES],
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


_SCHEMAS = {tool["name"]: tool["inputSchema"] for tool in TOOLS}
_TYPES = {"boolean": bool, "integer": int, "string": str, "array": list, "object": dict}


def _arguments(name, supplied):
    """Validate the advertised input shapes before invoking any tool, especially live actions."""
    if name not in _SCHEMAS:
        raise ValueError(f"Unknown tool {name!r}.")
    if not isinstance(supplied, dict):
        raise ValueError("Tool arguments must be a JSON object.")
    schema = _SCHEMAS[name]
    fields = schema["properties"]
    for key in schema.get("required", ()):
        if key not in supplied:
            raise ValueError(f"Missing required argument `{key}`.")
    for key, value in supplied.items():
        if key not in fields:
            raise ValueError(f"Unknown argument `{key}`.")
        spec = fields[key]
        kind = spec["type"]
        if type(value) is not _TYPES[kind]:
            raise ValueError(f"`{key}` must have JSON type {kind}.")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"`{key}` must be one of: {', '.join(spec['enum'])}.")
        if kind == "integer" and not spec.get("minimum", value) <= value <= spec.get("maximum", value):
            raise ValueError(f"`{key}` is outside the allowed range.")
        if kind == "array":
            if not spec.get("minItems", 0) <= len(value) <= spec.get("maxItems", len(value)):
                raise ValueError(f"`{key}` has an invalid number of items.")
            item_type = spec["items"]["type"]
            if any(type(item) is not _TYPES[item_type] for item in value):
                raise ValueError(f"`{key}` items must have JSON type {item_type}.")
        if kind == "object" and "additionalProperties" in spec:
            item_type = spec["additionalProperties"]["type"]
            if any(type(item) is not _TYPES[item_type] for item in value.values()):
                raise ValueError(f"`{key}` values must have JSON type {item_type}.")
    if name == "verify_fix" and sum(key in supplied for key in _BEFORE_SOURCES) != 1:
        raise ValueError("Provide exactly one of `before_target`, `before_path` or `before_report`.")
    if name == "query_ontology" and cli_analysis.on2_conflicts(supplied):
        raise ValueError("Use `format: on2` alone to export the full ontology archive.")
    if not supplied.get("live"):
        for option in ("steps", "explore"):
            if supplied.get(option):
                raise ValueError(f"`{option}` requires `live: true`.")
    return argparse.Namespace(json=True, report=None, brief=supplied.get("brief_path"), **{
        key: supplied.get(key, spec.get("default")) for key, spec in fields.items()
    })


class ServerState(cli_analysis.Analysis):
    """Adapt MCP arguments to the same operations as the CLI, retaining MCP output conventions."""

    def report(self, name, args):
        if name == "query_ontology":
            import calculus

            if args.sample_size is not None:
                return calculus.min_sample_size(**args.sample_size)
            if args.pessimistic_coverage is not None:
                return calculus.pessimistic_coverage_bound(**args.pessimistic_coverage)
            if args.held_out_discrimination is not None:
                from benchmark import discrimination_json

                return discrimination_json(**args.held_out_discrimination)
            if args.family_wise_alpha is not None:
                return calculus.family_wise_alpha(**args.family_wise_alpha)
            args.check, args.diff = args.validate, args.diff_path
            report, code = cli_analysis._report_ontology(args, self)
            if args.completeness:
                report["exit_code"] = code
            return report

        if name == "audit_ui_model":
            if args.schema:
                import ui_model

                return ui_model.schema_contract()
            if args.snapshots is not None:
                if args.snapshot is not None or args.snapshot_path is not None:
                    raise ValueError("Provide only one of `snapshots`, `snapshot`, or `snapshot_path`.")
                args.snapshot = {"snapshots": args.snapshots}
            for key in ("snapshot", "umlxx", "behavior", "intents"):
                if getattr(args, key) is None:
                    setattr(args, key, getattr(args, key + "_path"))
            docs = cli_analysis._ui_documents(args, args.snapshot, args.umlxx, args.xml_text)
            report, code = cli_analysis._audit_ui(args, self, *docs)

        elif name in ("diagnose_page", "verify_fix", "compare_variants"):
            args.no_ui, args.intents = not args.include_ui, args.intents_path
            if name == "diagnose_page":
                args.command = "diagnose"
                args.evidence = args.evidence or ()
                report, code = cli_analysis._report_diagnose(args, self)
                if args.summary:
                    report = cli_analysis.summarize_diagnose_report(report)
            elif name == "verify_fix":
                args.before, args.before_page = args.before_path, args.before_target
                report, code = cli_analysis._report_verify_fix(args, before_report=args.before_report)
            else:
                import compare

                report, code = cli_analysis._report_compare(args)
                report.pop("_screenshots", None)
                if args.summary:
                    report = compare.summarize_compare(report)
        else:
            report, code = self._core_report(name, args)
            if args.command not in ("check", "audit"):
                return report
            for key in ("next", "check", "unloaded", "above", "_screenshot"):
                report.pop(key, None)
            if not args.include_names:
                report.pop("names", None)
            if args.command == "check":
                if args.no_observations:
                    report.pop("observations", None)
                if args.summary:
                    report = cli_analysis.summarize_check_report(report)
        report["exit_code"] = code
        return report

    def _core_report(self, name, args):
        if name == "rules_for_brief":
            args.command, args.calculus = "rules", None
        elif name == "explain_rules":
            if bool(args.rules) == bool(args.brief):
                raise ValueError("Provide either `rules` (non-empty list) or `brief_path`, not both.")
            args.command = "explain"
        elif name == "brief_tokens":
            args.command, args.layout = "brief", args.layout_path
            if args.profile != "default":
                return cli_ops._report(args)
        elif name == "record_evidence":
            args.command, args.file = "evidence", args.evidence_path
        elif name == "check_page":
            args.command, args.baseline = "check", args.baseline_path
        else:
            args.command, args.step0_brief, args.touch = "audit", None, False
            args.evidence = args.evidence or ()
            if name == "start_evidence":
                args.start, args.only = args.output_path, None
                args.include_names = args.summary = args.validate_evidence = False
            else:
                args.start, args.validate_evidence, args.baseline = None, args.validate_only, args.baseline_path
                args.recommended = args.compact = args.blind = args.with_check = False
                if args.validate_only and not args.brief:
                    raise ValueError("`validate_only` requires `brief_path`.")
        return cli_ops._report(args, bundle=self.bundle)


def call_tool(name: str, arguments: dict, state: ServerState) -> tuple[dict, bool]:
    """Dispatch a single MCP tool call. Returns `(payload, is_error)`."""
    try:
        return state.report(name, _arguments(name, arguments)), False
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
        payload, is_error = call_tool(tool_name, params.get("arguments", {}), state)
        try:
            text = json.dumps(payload, allow_nan=False)
        except (TypeError, ValueError, RecursionError) as exc:
            text = json.dumps({"error": cli_ops._message(exc)})
            is_error = True
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"content": [{"type": "text", "text": text}], "isError": is_error},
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
            message = json.loads(line, object_pairs_hook=unique_object, parse_float=json_float, parse_constant=json_float)
        except (ValueError, RecursionError):
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            response = handle_request(message, state)
        if response is not None:
            writer.write(json.dumps(response, allow_nan=False) + "\n")
            writer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
