"""Pure-stdlib JSON-RPC 2.0 stdio MCP server for DesignVerify.

Keeps the validated catalogue (`build.catalog("default")`), decisions, and looks
warm in memory across calls. Exposes 7 typed tools over standard MCP stdio
transport without external MCP dependencies.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import yaml

import build
import cli
from decisions import QUESTIONS, load_brief, load_decisions, load_looks, owners
import design
import ledger
from rulebook import describe


PROTOCOL_VERSION = "2024-11-05"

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
                "live": {"type": "boolean", "default": False},
                "steps": {"type": "string"},
                "include_names": {"type": "boolean", "default": False},
                "no_observations": {"type": "boolean", "default": False},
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
                "live": {"type": "boolean", "default": False},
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
                "live": {"type": "boolean", "default": False},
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
]


class ServerState:
    """Lazily loads and caches the validated DesignVerify catalogue in memory."""

    def __init__(self) -> None:
        self._loaded = False
        self.profile = None
        self.evidence = None
        self.checks = None
        self.rules = None
        self.authored = None
        self.decisions = None
        self.looks = None
        self.sets = None
        self.methods = None

    def ensure_loaded(self) -> None:
        if self._loaded:
            return
        profile, _, _, evidence, checks, rules = build.catalog("default")
        authored = load_decisions(build.GRAPH / "decisions.yaml", rules)
        looks = {look["id"]: look for look in load_looks(build.GRAPH / "looks.yaml", authored, evidence)}
        self.profile = profile
        self.evidence = evidence
        self.checks = checks
        self.rules = rules
        self.authored = authored
        self.decisions = owners(authored)
        self.looks = looks
        self.sets = cli._automated_sets()
        self.methods = {rid: rule["check"] for rid, rule in rules.items() if "check" in rule}
        self._loaded = True


def _explain_one(state: ServerState, rid: str, *, compact: bool = False) -> dict:
    if rid in state.rules and state.rules[rid].get("status") == "retired":
        retired = state.rules[rid]
        return {
            "id": rid,
            "status": "retired",
            "title": retired["title"],
            "requirement": retired["rule"],
            "reason": retired["why"],
            "replaced_by": list(retired.get("replaced_by", ())),
            "url": f"{cli._url(rid).split('#')[0]}#retired-rules",
        }
    if rid not in state.decisions:
        similar = ", ".join(cli._similar(rid, state.rules, state.decisions))
        hint = f" Close matches: {similar}." if similar else ""
        raise ValueError(f"unknown adopted rule {rid!r}.{hint}")
    rule = state.rules[rid]
    entry = describe(rule, state.decisions[rid], state.evidence, state.checks) | {
        "title": rule["title"],
        "url": cli._url(rid),
        "priority": state.decisions[rid].get("priority"),
        "check_method": rule.get("check", ""),
        "requires_people": (rule.get("check") == "user-test"),
        "automated_by": cli._automated_by(rid, *state.sets),
    }
    if compact:
        for key in ("evidence", "model", "proofs"):
            entry.pop(key, None)
    return entry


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
            report = cli._selection(
                brief, args.get("level"), state.rules, state.checks, state.authored,
                tier=args.get("tier"), axiom=args.get("axiom"), automated=args.get("automated"),
            )
            if brief is not None:
                listed = {row["id"] for row in report["rules"]}
                report["looks"] = [cli._claimed(state.looks[lid], listed) for lid in report["looks"]]
            return report, False

        if name == "explain_rules":
            rule_ids = args.get("rules")
            brief_path = args.get("brief_path")
            compact = bool(args.get("compact", False))
            if bool(rule_ids) == bool(brief_path):
                raise ValueError("Provide either `rules` (non-empty list) or `brief_path`, not both.")
            if brief_path:
                selected = cli._selection(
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
            brief_path = cli._file(args["brief_path"], (".yaml", ".yml"))
            layout_path = cli._file(args["layout_path"], (".json",)) if args.get("layout_path") else None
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
                live=live, steps=steps, include_names=include_names,
                no_observations=bool(args.get("no_observations", False)), json=True,
            )
            report, code = cli._report(ns)
            payload = _strip_private(report, include_names=include_names, no_observations=ns.no_observations)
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
                live=live, steps=steps, include_names=include_names, touch=False, json=True,
            )
            report, code = cli._report(ns)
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
            report, code = cli._report(ns)
            payload = _strip_private(report)
            payload["exit_code"] = code
            return payload, False

        if name == "record_evidence":
            target = cli._file(args["evidence_path"], (".yaml", ".yml"))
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
                features=(*QUESTIONS, *cli.RECOGNISED),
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

        return {"error": f"Unknown tool {name!r}."}, True
    except (OSError, ValueError, KeyError, ArithmeticError, RecursionError, yaml.YAMLError) as exc:
        return {"error": cli._message(exc)}, True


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
                "serverInfo": {"name": "designverify", "version": cli._pkg_version()},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = message.get("params") or {}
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
