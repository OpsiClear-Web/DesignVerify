"""Look up the rules, audit one page or rebuild it from its design."""
import argparse
from collections import Counter, defaultdict
from difflib import get_close_matches
import errno
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, distribution, version as pkg_version
from itertools import chain, count
import json
import os
from pathlib import Path
import re
import shlex
import sys
from tempfile import TemporaryDirectory
from urllib.parse import quote
import webbrowser

import yaml

import build
from decisions import (QUESTIONS, blank_brief, context_from, implied, load_brief, load_decisions, load_looks, owners, scope_label,
                       select)
from design import printable
import ledger
import lookcheck
import presets
from rulebook import (AXIOMS, TIERS, TIER_ORDER, VERIFICATION_CALCULI, automated_by, automation_sets, describe,
                      model_lines, proof_ceiling, verification_calculus)


# The looks that lookcheck.js names without a claim. For the rest a wrong guess would only add work.
RECOGNISED = ("glass", "monochrome", "dark", "soft")
WHERE = ("Each finding names an element by its tag, its ID or first class, and how its text begins. With --json, `where` "
         "is its CSS selector instead. A text finding adds ` [childNodes[N]]` for the text node: drop that suffix to get "
         "the selector. `document` and the 320 px viewport stand for the whole page.")
_LISTED, _FEW = 20, 3
_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]+:", re.I)
SKILL = "https://github.com/OpsiClear-Web/DesignVerify/blob/main/skills/designverify/SKILL.md"
_ROOT = "the site's folder, if the page uses files from above its own folder; links that start with / begin there"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # Even an option value or an extra argument can contain credentials.
        if message.startswith("unrecognized arguments:") or ": ignored explicit argument " in message:
            message = "unrecognized or malformed arguments; see --help"
        super().error(printable(message))


_STATUS_RANK = {"FAIL": 0, "UNKNOWN": 1, "REVIEW": 2}
_LEVEL_RANK = {"must": 0, "should": 1}
_ONLY_SECTIONS = ("failed", "unverified", "open", "outside", "not_counted")


def _pkg_version():
    try:
        return pkg_version("designverify")
    except PackageNotFoundError:
        pyproject = build.ROOT / "pyproject.toml"
        if pyproject.is_file():
            match = re.search(r'^version = "(.+)"$', pyproject.read_text(encoding="utf-8"), re.M)
            if match:
                return match[1]
        return "unknown"


def _rule_fields(rid, rule, decision=None, *, sets=None):
    sets = sets or automation_sets()
    method = rule.get("check", "")
    fields = dict(
        tier=rule.get("tier"),
        axiom=rule.get("axiom"),
        proof_ceiling=proof_ceiling(rule),
        verification_calculus=verification_calculus(rule),
        check_method=method,
        requires_people=(method == "user-test"),
        automated_by=automated_by(rid, sets, style="cli"),
    )
    if decision is not None:
        fields["priority"] = decision.get("priority")
        fields["remedy"] = decision.get("remedy")
    return fields


def explain_rule(rid, rules, decisions, evidence, checks, *, sets=None, compact=False):
    """Build the full (or compact) explanation record for one adopted rule."""
    if rid not in decisions:
        similar = ", ".join(_similar(rid, rules, decisions))
        raise ValueError(f"unknown adopted rule {rid!r}. " + (f"Close matches: {similar}. " if similar else "")
                         + "List them all with: designverify rules")
    rule = rules[rid]
    entry = describe(rule, decisions[rid], evidence, checks) | dict(
        title=rule["title"],
        url=_url(rid),
        priority=decisions[rid].get("priority"),
        check_method=rule.get("check", ""),
        requires_people=(rule.get("check") == "user-test"),
        automated_by=automated_by(rid, sets, style="cli"),
    )
    if compact:
        for key in ("evidence", "model", "proofs"):
            entry.pop(key, None)
    return entry


def _run_diagnosis(catalog, decisions, looks, measured, *, brief=None, audit_report=None, live=False):
    """Run unified deduction, induction, abduction, and analogy over measured findings."""
    import calculus
    import ontology as ont_mod
    from pagecheck import RULES as STATIC_RULES

    ont_data = ont_mod.load_ontology(catalog=catalog, decisions=decisions, looks=looks)
    caveats = [row["reason"] for row in measured.get("findings", ()) if row.get("status") == "UNKNOWN" and row.get("reason")]
    tested = STATIC_RULES
    if live:
        import livecheck

        tested = STATIC_RULES | livecheck.LIVE_RULES
    context = context_from(brief, decisions) if brief is not None else None
    ev_status = (
        {row["id"]: row["status"] for row in audit_report.get("rules", ())}
        if audit_report is not None else None
    )
    return calculus.diagnose(
        ont_data,
        findings=measured.get("findings", ()),
        caveats=caveats,
        context=context,
        decisions=decisions if context is not None else None,
        looks=looks,
        evidence_status=ev_status,
        check_result=measured,
        audit_result=audit_report,
        measured_rules=tested,
    )


def _finding_sort_key(row, rules_map):
    rule = rules_map.get(row["rule"], {})
    return (
        _STATUS_RANK.get(row.get("status"), 99),
        _LEVEL_RANK.get(rule.get("level"), 99),
        TIER_ORDER.get(rule.get("tier"), 99),
        row["rule"],
    )


def _arguments(argv):
    parser = _Parser(prog="designverify", description=__doc__, allow_abbrev=False)
    parser.add_argument("--version", action="version", version=f"designverify {_pkg_version()}")
    commands = parser.add_subparsers(dest="command", required=True)
    guide = commands.add_parser("guide", allow_abbrev=False, help="open the local introduction or the audit page")
    guide.add_argument("page", nargs="?", choices=("audit",), help="open the audit page instead of the introduction")
    guide.add_argument("--no-open", action="store_true", help="print its file URI instead of opening a browser")
    catalogue = commands.add_parser(
        "rules", allow_abbrev=False, help="list the rules, or only those a design brief needs",
        description="List each rule's ID, level, tier, axiom, scope and title, and whether `check` measures any of it.")
    catalogue.add_argument("--for", dest="brief", metavar="BRIEF.yaml",
                           help="list the rules active for this brief, then ask about what it leaves undecided")
    catalogue.add_argument("--level", choices=("must", "should"), help="list only this level")
    catalogue.add_argument("--tier", choices=list(TIERS), help="list only this tier")
    catalogue.add_argument("--axiom", choices=list(AXIOMS), help="list only this axiom")
    catalogue.add_argument("--automated", nargs="?", const="any", choices=("any", "static", "live", "look"),
                           help="list only rules with automated checks (optionally: static, live or look)")
    catalogue.add_argument("--calculus", choices=list(VERIFICATION_CALCULI),
                           help="list only rules with this Popperian verification calculus")
    look = commands.add_parser(
        "look", allow_abbrev=False, help="list the looks a design can claim, or read how to test one",
        description="A look, such as glass, is a claim about a design. Each has a test and its own rules.")
    look.add_argument("look", nargs="?", metavar="LOOK", help="look ID, for example glass")
    explain = commands.add_parser("explain", allow_abbrev=False, help="read one or more adopted rules and their sources")
    explain.add_argument("rules", nargs="*", metavar="RULE", help="rule ID(s), for example color-contrast")
    explain.add_argument("--for", dest="brief", metavar="BRIEF.yaml", help="explain all active rules for this brief")
    explain.add_argument("--level", choices=("must", "should"), help="with --for, explain only this level")
    explain.add_argument("--tier", choices=list(TIERS), help="with --for, explain only this tier")
    explain.add_argument("--compact", action="store_true", help="omit evidence citations, model and proofs")
    check = commands.add_parser(
        "check", allow_abbrev=False, help="inspect one page in Chrome", description="Inspect one page in Chrome. " + WHERE,
        epilog="Exit 1: a measured FAIL. Exit 2: something is UNKNOWN, or the input failed (with --json, an `error`). "
               "Exit 0: neither, which is not a pass.")
    audit = commands.add_parser(
        "audit", allow_abbrev=False, help="track evidence for every rule that applies to one local page",
        description="Give every rule that applies to a local page one status: failed, verified, not applicable or "
                    "unverified. Nothing passes without evidence for these exact files from someone other than the maker. "
                    "Start with the page alone: that measures it, writes a blank brief.yaml and says what to run next.",
        epilog="Exit 1: failed. Exit 2: unverified, or the input failed. Exit 0: every required rule has counted "
               "evidence. --start always exits 2, because a blank file verifies nothing.")
    audit.add_argument("target", metavar="PAGE.html", help="local .html/.htm path")
    audit.add_argument("--root", metavar="DIR", help=_ROOT)
    audit.add_argument("--for", dest="brief", metavar="BRIEF.yaml", help="the design's brief")
    audit.add_argument("--brief", dest="step0_brief", metavar="BRIEF.yaml",
                       help="at Step 0 (without --for), write or read this brief path instead of ./brief.yaml")
    audit.add_argument("--start", metavar="EVIDENCE.yaml",
                       help="write a new, blank evidence file and stop; the next command it prints includes any --evidence")
    audit.add_argument("--recommended", action="store_true",
                       help="with --start, add a blank record for each recommended rule too; those don't change the verdict")
    audit.add_argument("--compact", action="store_true",
                       help="with --start, emit concise [tier · axiom · check] headers per record")
    audit.add_argument("--blind", action="store_true",
                       help="with --start, put previously failed rules first without pasting prior observed prose")
    audit.add_argument("--with-check", action="store_true",
                       help="with --start, run the page check and include read-only # check: hints per record")
    audit.add_argument("--evidence", metavar="FILE.yaml", action="append", default=[],
                       help="count this evidence file; repeat for several")
    audit.add_argument("--evidence-dir", metavar="DIR",
                       help="load all sorted evidence*.yaml files from this local directory")
    audit.add_argument("--validate-evidence", action="store_true",
                       help="fast offline lint of evidence files without launching Chrome (always exits 2)")
    audit.add_argument("--summary", action="store_true",
                       help="with --for, show compact counts, verdict and next action")
    audit.add_argument("--only", metavar="SECTIONS",
                       help="with --for, comma-separated subset of: failed,unverified,open,outside,not_counted")
    audit.add_argument("--pixels", action="store_true",
                       help="sample rendered screenshot pixels for text on gradients, images or effects")
    audit.add_argument("--live", action="store_true",
                       help="run page scripts, load real images, emulate forced-colors and probe keyboard focus")
    audit.add_argument("--steps", metavar="STEPS.yaml",
                       help="YAML interaction steps to run after load (requires --live)")
    audit.add_argument("--include-names", action="store_true",
                       help="with --json, include page element names (where_label) and next_action")
    # Without a brief it measures as `check` does.
    audit.set_defaults(touch=False)
    decompose = commands.add_parser("decompose", allow_abbrev=False,
                                    help="check a page and save an editable design with blank content")
    compose = commands.add_parser("compose", allow_abbrev=False,
                                  help="create static HTML from a filled design and check the new page")
    for command in (check, decompose):
        command.add_argument("target", metavar="TARGET", help="public HTTPS URL or local .html/.htm path")
        command.add_argument("--root", metavar="DIR", help=_ROOT)
    decompose.add_argument("--out", required=True, metavar="FILE.json", help="new local blueprint file")
    compose.add_argument("target", nargs="?", metavar="FILE.json", help="local blueprint with title, text and destinations")
    compose.add_argument("--out", metavar="FILE.html", help="new local .html/.htm file")
    compose.add_argument("--list-presets", action="store_true",
                         help="list available utility presets, scales, compositions and harmonies")
    compose.add_argument("--preset", choices=sorted(presets.PRESETS),
                         help="optional utility preset (composition choice, not an audit requirement)")
    compose.add_argument("--scale", choices=list(presets.SCALES), help="optional type-scale ratio override")
    compose.add_argument("--composition", choices=list(presets.COMPOSITIONS), help="optional responsive layout preset")
    compose.add_argument("--harmony", choices=list(presets.HARMONIES), help="optional contrast-safe palette preset")
    for command in (check, decompose, compose):
        command.add_argument("--touch", action="store_true", help="emulate touch and apply the touch target minimum")
    check.add_argument("--pixels", action="store_true", help="sample rendered screenshot pixels for text on gradients, images or effects")
    check.add_argument("--live", action="store_true", help="run page scripts, load real images, emulate forced-colors and probe keyboard focus")
    check.add_argument("--steps", metavar="STEPS.yaml", help="YAML interaction steps to run after load (requires --live)")
    check.add_argument("--include-names", action="store_true",
                       help="with --json, include page element names (where_label) and next_action")
    check.add_argument("--no-observations", action="store_true",
                       help="omit raw `observations` from --json output")
    check.add_argument("--ax", action="store_true",
                       help="inspect Chrome's full accessibility tree via CDP")
    check.add_argument("--sarif", action="store_true",
                       help="write SARIF 2.1.0 JSON for CI code scanning")
    check.add_argument("--baseline", metavar="PREV.json",
                       help="suppress findings already present in a prior --json report")
    check.add_argument("--report", metavar="OUT.html",
                       help="write a self-contained annotated HTML report")
    check.add_argument("--diagnose", action="store_true",
                       help="attach deductive, inductive, abductive and analogical diagnosis")
    audit.add_argument("--sarif", action="store_true",
                       help="write SARIF 2.1.0 JSON for CI code scanning")
    audit.add_argument("--baseline", metavar="PREV.json",
                       help="suppress findings already present in a prior --json report")
    audit.add_argument("--report", metavar="OUT.html",
                       help="write a self-contained annotated HTML report")
    audit.add_argument("--diagnose", action="store_true",
                       help="attach deductive, inductive, abductive and analogical diagnosis")
    for command in (look, explain, check, decompose, compose):
        command.add_argument("--json", action="store_true", help="write JSON including full source records")
    for command in (catalogue, audit):
        command.add_argument("--json", action="store_true", help="write JSON including each requirement and test in full")

    evidence_cmd = commands.add_parser("evidence", allow_abbrev=False, help="update evidence YAML files atomically")
    evidence_sub = evidence_cmd.add_subparsers(dest="evidence_action", required=True)
    record_cmd = evidence_sub.add_parser("record", allow_abbrev=False,
                                         help="record or update one rule, absent reason or actor in an evidence file")
    record_cmd.add_argument("file", metavar="EVIDENCE.yaml", help="existing local evidence YAML file")
    record_cmd.add_argument("--rule", metavar="RULE", help="rule ID to record or update")
    record_cmd.add_argument("--result", choices=("pass", "fail", "not-applicable"), help="result for --rule")
    record_cmd.add_argument("--where", metavar="WHERE", help="CSS selector or page location")
    record_cmd.add_argument("--observed", metavar="TEXT", help="concrete measurement or observation")
    record_cmd.add_argument("--method", metavar="TEXT", help="how the check was performed")
    record_cmd.add_argument("--people", type=int, metavar="N", help="number of participants (for user-test rules)")
    record_cmd.add_argument("--absent", nargs=2, action="append", default=[], metavar=("NAME", "REASON"),
                            help="mark a feature or look absent with a concrete reason; repeatable")
    record_cmd.add_argument("--made-by", dest="made_by", metavar="NAME", help="maker identity")
    record_cmd.add_argument("--checked-by", dest="checked_by", metavar="NAME", help="independent checker identity")
    record_cmd.add_argument("--json", action="store_true", help="write JSON summary")

    brief_cmd = commands.add_parser("brief", allow_abbrev=False,
                                    help="turn a design brief into tokens and guidance (compact JSON by default)")
    brief_cmd.add_argument("brief", metavar="BRIEF.yaml", help="YAML file with a context mapping")
    brief_cmd.add_argument("--layout", metavar="FILE.json", help="optional layout JSON to inspect")
    brief_cmd.add_argument("--profile", default="default", help="profile name in profiles/ without .yaml")
    brief_cmd.add_argument("--full", action="store_true", help="include the full graph in --json output")
    brief_cmd.add_argument("--json", action="store_true", help="write JSON output")

    mcp_cmd = commands.add_parser("mcp", allow_abbrev=False, help="run the stdio JSON-RPC 2.0 MCP server")
    mcp_cmd.set_defaults(json=False)

    diagnose_cmd = commands.add_parser(
        "diagnose", allow_abbrev=False,
        help="run deductive, inductive, abductive and analogical diagnosis on one page",
    )
    diagnose_cmd.add_argument("target", metavar="TARGET", help="public HTTPS URL or local .html/.htm path")
    diagnose_cmd.add_argument("--root", metavar="DIR", help=_ROOT)
    diagnose_cmd.add_argument("--touch", action="store_true", help="emulate touch and apply the touch target minimum")
    diagnose_cmd.add_argument("--pixels", action="store_true", help="sample rendered screenshot pixels")
    diagnose_cmd.add_argument("--live", action="store_true", help="run scripts, live images, forced-colors and keyboard probes")
    diagnose_cmd.add_argument("--steps", metavar="STEPS.yaml", help="YAML interaction steps (requires --live)")
    diagnose_cmd.add_argument("--for", dest="brief", metavar="BRIEF.yaml", help="optional design brief for scope closure")
    diagnose_cmd.add_argument("--evidence", metavar="FILE.yaml", action="append", default=[],
                              help="include recorded evidence status; repeat for several")
    diagnose_cmd.add_argument("--evidence-dir", metavar="DIR", help="load sorted evidence*.yaml files from DIR")
    diagnose_cmd.add_argument("--json", action="store_true", help="write JSON diagnosis")

    ont_cmd = commands.add_parser(
        "ontology", allow_abbrev=False,
        help="inspect the formal ontology, rule neighborhoods, mechanisms, scope chains, or sample sizes",
    )
    ont_cmd.add_argument("--ui", action="store_true", help="inspect or validate the Target-UI & Journey ontology (graph/ui_ontology.yaml)")
    ont_cmd.add_argument("--check", action="store_true", help="validate ontology integrity and invariants")
    ont_cmd.add_argument("--closure", action="store_true", help="compute TBox property-chain fixpoint closure with provenance")
    ont_cmd.add_argument("--rule", metavar="RULE", help="inspect full ontological neighborhood for one rule ID")
    ont_cmd.add_argument("--analogies", metavar="RULE", help="find structurally analogous rules via Gentner mapping")
    ont_cmd.add_argument("--overlap-audit", action="store_true", help="non-blocking Gate 5/7 orthogonality overlap audit")
    ont_cmd.add_argument("--mechanism", metavar="MECH", help="inspect one abductive failure mechanism ID")
    ont_cmd.add_argument("--for", dest="brief", metavar="BRIEF.yaml", help="show deductive scope closure and tensions for a brief")
    ont_cmd.add_argument("--sample-size", type=float, metavar="MIN",
                         help="compute minimum sample size for target minimum pass rate MIN in (0, 1]")
    ont_cmd.add_argument("--margin", type=float, default=0.0, metavar="M", help="margin below MIN for --sample-size")
    ont_cmd.add_argument("--max-width", type=float, default=None, metavar="W",
                         help="maximum CI width for --sample-size")
    ont_cmd.add_argument("--json", action="store_true", help="write JSON output")

    ui_cmd = commands.add_parser(
        "ui", allow_abbrev=False,
        help="audit framework-agnostic UI logic trees, user intentions, journeys, and semantic contradictions",
    )
    ui_cmd.add_argument("target", nargs="?", metavar="TARGET", help="local .html/.htm, localhost URL, or public HTTPS URL")
    ui_cmd.add_argument("--root", metavar="DIR", help=_ROOT)
    ui_cmd.add_argument("--live", action="store_true", help="run scripts and capture live interactive state transitions")
    ui_cmd.add_argument("--steps", metavar="STEPS.yaml", help="YAML interaction steps to run after load (requires --live)")
    ui_cmd.add_argument("--from", dest="from_path", metavar="FILE", help="ingest canonical ui-snapshot/1 or bundle JSON/YAML")
    ui_cmd.add_argument("--behavior", metavar="FILE", help="optional ui-behavior/1 JSON/YAML state & transition graph")
    ui_cmd.add_argument("--intents", metavar="FILE", help="optional ui-intents/1 YAML/JSON user intentions & journeys")
    ui_cmd.add_argument("--from-umlxx", metavar="FILE", help="ingest a wire-compatible ../umlxx JSON graph")
    ui_cmd.add_argument("--schema", action="store_true", help="print canonical UI IR schemas and Target-UI ontology summary")
    ui_cmd.add_argument("--dump-snapshot", metavar="OUT.json", help="write extracted/loaded UISnapshot JSON")
    ui_cmd.add_argument("--dump-behavior", metavar="OUT.json", help="write extracted/loaded BehaviorGraph JSON")
    ui_cmd.add_argument("--export-umlxx", metavar="OUT.json", help="write wire-compatible ../umlxx JSON export")
    ui_cmd.add_argument("--diagnose", action="store_true", help="attach deductive, inductive, abductive and analogical diagnosis")
    ui_cmd.add_argument("--sarif", action="store_true", help="write SARIF 2.1.0 JSON for CI code scanning")
    ui_cmd.add_argument("--report", metavar="OUT.html", help="write a self-contained annotated HTML report")
    ui_cmd.add_argument("--json", action="store_true", help="write JSON output")

    args = parser.parse_args(argv)
    if args.command == "ui":
        if args.steps and not args.live:
            ui_cmd.error("--steps requires --live")
        sources = sum(bool(x) for x in (args.target, args.from_path, args.from_umlxx))
        if args.schema and sources:
            ui_cmd.error("--schema cannot be combined with a target, --from, or --from-umlxx")
        if not args.schema and sources == 0:
            ui_cmd.error("give a TARGET, --from FILE, --from-umlxx FILE, or --schema")
        if not args.schema and sources > 1:
            ui_cmd.error("choose only one of TARGET, --from, or --from-umlxx")
    if args.command == "audit":
        if not args.brief and (args.start or args.evidence or args.evidence_dir or args.validate_evidence):
            audit.error("--start, --evidence, --evidence-dir and --validate-evidence need --for BRIEF.yaml")
        if args.brief and args.step0_brief:
            audit.error("use --for BRIEF.yaml to audit against a brief, or --brief PATH for Step 0")
        if args.recommended and not args.start:
            audit.error("--recommended needs --start EVIDENCE.yaml")
        if (args.compact or args.blind or args.with_check) and not args.start:
            audit.error("--compact, --blind and --with-check need --start EVIDENCE.yaml")
        if args.steps and not args.live:
            audit.error("--steps requires --live")
        if (args.summary or args.only) and not args.brief:
            audit.error("--summary and --only need --for BRIEF.yaml")
        if args.only:
            requested = [part.strip() for part in args.only.split(",") if part.strip()]
            if not requested or any(part not in _ONLY_SECTIONS for part in requested):
                audit.error(f"--only expects a comma-separated subset of: {', '.join(_ONLY_SECTIONS)}")
    if args.command == "check" and args.steps and not args.live:
        check.error("--steps requires --live")
    if args.command == "diagnose":
        if args.steps and not args.live:
            diagnose_cmd.error("--steps requires --live")
        if (args.evidence or args.evidence_dir) and not args.brief:
            diagnose_cmd.error("--evidence and --evidence-dir require --for BRIEF.yaml")
    if args.command == "explain":
        if args.brief and args.rules:
            explain.error("provide either RULE IDs or --for BRIEF.yaml, not both")
        if not args.brief and not args.rules:
            explain.error("provide at least one RULE ID or --for BRIEF.yaml")
        if (args.level or args.tier) and not args.brief:
            explain.error("--level and --tier require --for BRIEF.yaml")
    if args.command == "compose" and not args.list_presets:
        if not args.target:
            compose.error("target blueprint FILE.json is required (or use --list-presets)")
        if not args.out:
            compose.error("--out FILE.html is required (or use --list-presets)")
    return args


def _guide(name, no_open):
    page = build.ROOT / f"{name or 'index'}.html"
    if not page.is_file():
        raise ValueError(f"missing {name or 'introduction'}: {page}")
    uri = page.as_uri()
    if no_open:
        print(uri)
    elif not webbrowser.open(uri):
        raise ValueError(f"could not open a browser; open {uri} manually")
    return 0


def _check_exit(counts):
    if counts["FAIL"]:
        return 1
    return 2 if counts["UNKNOWN"] else 0


def _file(name, suffixes, *, new=False):
    from pagecheck import local_path

    try:
        return local_path(Path(name), suffixes, new=new)
    except (OSError, ValueError) as exc:
        if new:
            try:
                local_path(Path(name), suffixes)
            except (OSError, ValueError):
                pass
            else:
                raise ValueError(f"That file already exists. Choose a new local {'/'.join(suffixes)} name.") from None
        elif isinstance(exc.__context__, FileNotFoundError):
            raise ValueError("There is no such file. Check its name and the folder you are in.") from None
        kind, place = ("a new", " in an existing folder,") if new else ("an existing", "")
        raise ValueError(f"Use {kind} local {'/'.join(suffixes)} file{place} without links, shares or devices.") from None


def _save(path, data):
    # Exclusive creation is still necessary after checking the destination.
    try:
        with open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
            stream.write(data)
    except OSError:
        raise ValueError("Could not create the output. Use a new file in a writable local directory.") from None


def _inspect(args, profile, *, looks=()):
    from pagecheck import HTML_LIMIT, inspect_page

    if args.command in ("check", "audit", "diagnose") and getattr(args, "live", False):
        import livecheck

        return livecheck.inspect_live(args.target, profile, touch=args.touch, root=args.root,
                                      looks=looks, steps_path=args.steps)
    if args.command in ("check", "audit", "diagnose"):
        kwargs = dict(touch=args.touch, root=args.root)
        if getattr(args, "pixels", False):
            kwargs["pixels"] = True
        if getattr(args, "ax", False):
            kwargs["ax"] = True
        if getattr(args, "report", None):
            kwargs["screenshot"] = True
        return inspect_page(args.target, profile, **kwargs)

    if args.command == "decompose":
        output = _file(args.out, (".json",), new=True)
        report = inspect_page(args.target, profile, touch=args.touch, decompose=True, root=args.root)
        pattern = report.pop("blueprint")
        if not pattern["content"]["items"]:
            raise ValueError("No usable visible content in the static viewport. No blueprint written.")
        _save(output, json.dumps(pattern, indent=2, allow_nan=False).encode("utf-8"))
        measured = "source page"
        scope = ("Blank blueprint written from the visible 1280 × 800 layout, not assets or behavior. "
                 "Set content.title, content.lang and each item's text and any href before composing.")
        adjustments = []
    else:
        import blueprint

        output = _file(args.out, (".html", ".htm"), new=True)
        source = _file(args.target, (".json",))
        try:
            pattern = blueprint.load(source)
        except OSError:
            raise ValueError("Could not read the local blueprint.") from None
        html, adjustments, utility = blueprint.render_with_utility(
            pattern, profile, touch=args.touch,
            preset=args.preset, scale=args.scale, composition=args.composition, harmony=args.harmony,
        )
        data = html.encode("utf-8")
        if len(data) > HTML_LIMIT:
            raise ValueError("Generated HTML exceeds the 4 MiB inspection limit. No page written.")
        _save(output, data)
        try:
            report = inspect_page(output, profile, touch=args.touch)
        except ValueError as exc:
            raise ValueError(f"HTML written but not measured. {exc}") from None
        measured = "generated HTML"
        scope = ("Static HTML written from an editable blueprint, not a reconstruction of behavior. "
                 "Omissions are supplied by the blueprint; adjustments are design choices, not measurements.")
    design_info = dict(measured=measured, scope=scope, nodes=len(pattern["nodes"]), styles=len(pattern["styles"]),
                       omissions=pattern["omissions"], adjustments=adjustments)
    if args.command == "compose" and utility is not None:
        design_info["preset"] = utility["preset"]
        design_info["utility"] = utility
    report["design"] = design_info
    return report


def _site(root, page):
    """The folder that --root names. The page's own path has no links, so any folder on it is a plain one."""
    folder = Path(os.path.abspath(root)) if root else None
    if folder and folder not in page.parents:
        # Asking about a share would make Windows sign in to that server.
        raise ValueError("The page isn't in the --root folder, or in a folder below it." if folder.drive.startswith("\\\\") or folder.is_dir()
                         else "There is no folder with the name that --root gives.")
    # Compare paths in the page's own spelling: Windows ignores case, but the text of a link doesn't.
    return next((parent for parent in page.parents if parent == folder), None)


def _unloaded(args):
    """Name the files that a local page asks for and `check` can't load, and the folder above it that would cover more of
    them. If they can't be followed, the findings still stand."""
    if _ADDRESS.match(args.target):
        return [], None
    try:
        page = _file(args.target, (".html", ".htm"))
        covered = ledger.files(page, top=_site(args.root, page))
    except (OSError, ValueError):
        return [], None
    others = [name for name in covered["not_covered"] if not name.endswith(" (missing)")]
    return ([*ledger.lost(covered["missing"], args.root), *([f"Not loaded: {ledger.listed(others)}"] if others else [])],
            None if args.root else ledger.nearest_root(page, covered["beyond"]))


def _url(rid):
    # The rule directory links to the actual examples, even when a rule
    # has no example in the reader's first product.
    return "https://opsiclear-web.github.io/DesignVerify/views/rules.html#rule-" + quote(rid, safe="")


def _similar(term, rules, decisions):
    """Suggest rules whose ID, title or goal has every word, or else a similar ID."""
    words = term.lower().replace("-", " ").split()

    def matches(rid, *texts):
        text = " ".join((rid, *texts)).lower()
        return bool(words) and all(word in text for word in words)

    found = [rid for rid in decisions if matches(rid)]
    found += [rid for rid, d in decisions.items() if rid not in found
              and matches(rid, rules[rid]["title"], d["intent"], d["symptom"])]
    return (found or get_close_matches(term.lower(), decisions))[:5]


def _selection(brief, level, rules, checks, decisions, *, tier=None, axiom=None, automated=None, calculus=None):
    """List the rules in scope. With a brief, account for every rule left out."""
    if brief is not None:
        context = context_from(brief, decisions)
        decisions = select(context, decisions)
    sets = automation_sets()
    static_rules, look_rules, live_rules = sets
    measured_static = static_rules | look_rules

    listed, undecided, outside = [], defaultdict(list), Counter()
    for decision in decisions:
        when = decision.get("when")
        status = "active" if brief is None else decision["status"]
        for rid in decision["rules"]:
            rule = rules[rid]
            if status == "conditional":
                undecided[when.partition(":")[0]].append(rid)
            elif level not in (None, rule["level"]):
                continue
            elif status == "outside":
                outside[scope_label(when)] += 1
            else:
                meta = _rule_fields(rid, rule, decision, sets=sets)
                if tier is not None and meta["tier"] != tier:
                    continue
                if axiom is not None and meta["axiom"] != axiom:
                    continue
                if automated == "any" and not meta["automated_by"]:
                    continue
                if automated not in (None, "any") and automated not in meta["automated_by"]:
                    continue
                if calculus is not None and meta["verification_calculus"] != calculus:
                    continue
                if rid in measured_static:
                    check_col = "in part"
                elif rid in live_rules:
                    check_col = "live"
                else:
                    check_col = "no"
                listed.append(dict(id=rid, level=rule["level"], title=rule["title"], scope=scope_label(when),
                                   check=check_col, requirement=rule["rule"],
                                   test=f"{checks[rule['check']]['name']}: {rule['metric']}", url=_url(rid), **meta))
    report = dict(rules=listed)
    if brief is not None:
        levels = {name: Counter(rules[rid]["level"] for rid in found) for name, found in undecided.items()}
        report["questions"] = [dict(name=name, question=QUESTIONS[name], must=levels[name]["must"],
                                    should=levels[name]["should"], rules=found) for name, found in undecided.items()]
        report["outside"] = [dict(scope=scope, rules=count) for scope, count in outside.items()]
        report["implied"] = implied(context)
        report["looks"] = context["look"]
    return report


def _look(name, looks, rules, checks, evidence, decisions=None):
    """List the looks, or gather what it takes to audit one."""
    if name is None:
        return dict(looks=[{key: look[key] for key in ("id", "name", "means", "set_by")} for look in looks.values()])
    if name not in looks:
        raise ValueError(f"unknown look {name!r}. Choose from: {', '.join(looks)}.")
    sets = automation_sets()

    def row(rid):
        decision = decisions.get(rid) if decisions else None
        return dict(id=rid, level=rules[rid]["level"], title=rules[rid]["title"], url=_url(rid),
                    **_rule_fields(rid, rules[rid], decision, sets=sets))

    look = looks[name]
    claim = rules[look["claim"]]
    return look | dict(claim=row(claim["id"]) | dict(test=f"{checks[claim['check']]['name']}: {claim['metric']}"),
                       rules=list(map(row, look["rules"])), watch=list(map(row, look["watch"])),
                       evidence=[evidence[ref] for ref in look["evidence"]])


def _claimed(look, listed):
    """What one look asks of a brief, limited to the rules listed below it."""
    kept = {key: [rid for rid in look[key] if rid in listed] for key in ("rules", "watch")}
    return {key: look[key] for key in ("id", "name", "means", "beware", "set_by")} | kept | dict(
        claim=look["claim"] if look["claim"] in listed else None)


def _unclaimed(look, says, context, rules):
    """Ask about a look that the page has and the brief doesn't claim."""
    refs = [look["claim"], *look["rules"]]
    levels = Counter(rules[rid]["level"] for rid in refs)
    claim = build.look_switch(look) if look["set_by"] else f"look: [{', '.join([*context.get('look', []), look['id']])}]"
    return dict(name=look["id"], question=f"It measures as {look['id']}: {says[0].lower()}{says[1:]} Claim it in the brief "
                f"with `{claim}`, or say why not at `{look['id']}` in the evidence file.",
                must=levels["must"], should=levels["should"], rules=refs)


def _quoted(text):
    """Quote an argument that a shell would misread."""
    if os.name != "nt":
        return shlex.quote(text)
    if re.fullmatch(r"[\w./:+-][\w./:+@-]*", text):
        return text
    # Double quotes work in every shell on Windows, but PowerShell and Git Bash still read these two inside them.
    mark = "'" if re.search("[$`]", text) else '"'
    return mark + text + mark


def _launcher():
    """What was typed before `audit`, as far as uv tells the programs it starts. Otherwise the plain name."""
    plain = "designverify"
    if "UV" not in os.environ:
        return plain
    try:
        origin = json.loads(distribution(plain).read_text("direct_url.json") or "{}")
    except PackageNotFoundError:
        return plain
    if origin.get("dir_info", {}).get("editable"):
        here = Path.cwd()
        project = "" if build.ROOT in (here, *here.parents) else f"--project {_quoted(str(build.ROOT))} "
        return f"uv run {project}{plain}"
    url, git = origin.get("url", ""), origin.get("vcs_info", {})
    # uv masks a password in an address, so that address no longer works.
    if not url or re.match(r"https?://[^/]*@", url):
        return plain
    revision = f"@{git['requested_revision']}" if "requested_revision" in git else ""
    return f"uvx --from {_quoted(f'git+{url}{revision}' if git else url)} {plain}"


def _command(verb, args, brief="", evidence=(), start="", touch=False):
    """A whole command for this page, ready to copy."""
    options = (("--root", args.root), ("--for", brief), *(("--evidence", name) for name in evidence), ("--start", start))
    given = chain([args.target], *(option for option in options if option[1]), ["--touch"] * touch)
    return f"  {_launcher()} {verb} {' '.join(map(_quoted, given))}"


def _typed(args, folder):
    """A folder above the page, written the way the page's own path was typed."""
    return str(folder) if os.path.isabs(args.target) else Path(os.path.relpath(folder)).as_posix()


def _next_evidence(brief):
    """A free name for an evidence file, beside the brief."""
    names = chain(["evidence.yaml"], (f"evidence-{number}.yaml" for number in count(2)))
    return next(path for name in names if not os.path.lexists(path := str(Path(brief).with_name(name))))


def _message(exc):
    return ledger.short(" ".join(str(exc).split()), 1000)


def _brief_here(decisions, brief_path=None):
    """The brief.yaml in this folder (or custom --brief path), what to do about it, and whether it says people use touch."""
    brief = Path(brief_path) if brief_path else Path.cwd() / "brief.yaml"
    if not os.path.lexists(brief):
        return brief, "", False
    state, touch = "Check that it describes this page.", False
    try:
        touch = "touch" in context_from(load_brief(brief), decisions)["input"]
    except ValueError as exc:
        state = _message(exc)
    return brief, f"{brief} was already here, so it wasn't changed. {state}", touch


def _first_step(args, page, brief, state, report, decisions, looks, rules=None):
    """Write a blank brief, unless there is one, and say what to do with it."""
    written = not state
    if written:
        try:
            blank = blank_brief(decisions, looks.values(), [look["id"] for look in report["looks"]], rules=rules)
            _save(_file(brief, (".yaml",), new=True), blank.encode("utf-8"))
        except ValueError:
            args.target, args.root = str(page), args.root and os.path.abspath(args.root)
            return dict(brief=None, written=False, next=["Couldn't write brief.yaml here. Go to a folder where you can create "
                                                         "files, then run:", _command("audit", args)])
        state = f"Wrote {brief}, which asks what this page is for. Fill it in."
    fix = f"If you are going to fix {'what that shows' if report['above'] else 'what failed'}, do it first: a changed page needs new evidence."
    return dict(brief=str(brief), written=written, next=[
        state, *([fix] if report["above"] or report["verdict"] == "failed" else []), "When that is done, run:",
        _command("audit", args, brief.name, start=_next_evidence(brief.name))])


def _evidence_from_dir(folder_arg):
    """Return sorted evidence*.yaml files from a verified local directory (no links, junctions or shares)."""
    if not folder_arg:
        return []
    raw = os.path.abspath(folder_arg)
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise ValueError("Use a local directory for --evidence-dir without network shares.")
    folder = Path(raw)
    if not folder.is_dir():
        raise ValueError("There is no such directory for --evidence-dir.")
    import stat

    for candidate in (folder, *folder.parents):
        try:
            info = os.lstat(candidate)
        except OSError:
            raise ValueError("Could not access --evidence-dir.") from None
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Use a local --evidence-dir without links or junctions.")
    return [str(path) for path in sorted(folder.glob("evidence*.yaml")) if path.is_file() and not path.is_symlink()]


def _build_check_hints(measured):
    """Build compact read-only `# check:` hint lines per rule ID from pagecheck/livecheck findings."""
    names = measured.get("names", {})
    hints = defaultdict(list)
    for row in measured.get("findings", ()):
        if row["rule"] == "state-focus-visible" and row["status"] == "REVIEW" and row["observed"] == "keyboard interaction not exercised":
            continue
        rid = row["rule"]
        if len(hints[rid]) >= 5:
            continue
        place = ledger.located(row.get("places") or [row["where"]], names)
        hints[rid].append(f"{row['status']} at {place}: {ledger.short(row['observed'], 160)}")
    return dict(hints)


def _validate_evidence(active, questions, claimed, book, wording, current, sources, methods, covered):
    """Fast offline lint of evidence files without launching Chrome. Always exits 2."""
    empty_measured = dict(
        findings=[],
        counts=dict(FAIL=0, UNKNOWN=0, REVIEW=0, text_runs=0, targets=0),
        scope="offline lint (Chrome not launched)",
        names={},
    )
    lint_report = ledger.audit(active, questions, claimed, book, wording, current, empty_measured, sources, methods)
    issues = []
    for record in lint_report["not_counted"]:
        if record["reasons"]:
            issues.append(dict(file=record["file"], rule=record["rule"], reasons=list(record["reasons"])))
    for row in lint_report["questions"]:
        if row["reasons"]:
            issues.append(dict(absent=row["name"], reasons=list(row["reasons"])))
    for text in lint_report["overruled"]:
        issues.append(dict(overruled=text, reasons=[text]))
    status_line = ("Lint passed; run full audit for verdict." if not issues
                   else f"Lint found {len(issues)} issue{'s' if len(issues) != 1 else ''}; fix them before running full audit.")
    return dict(
        lint=True,
        verdict="unverified",
        passed=not issues,
        message=status_line,
        issues=issues,
        version=current,
        sources=lint_report["sources"],
        files=covered["files"],
        not_covered=covered["not_covered"],
        missing=covered["missing"],
    ), 2


def _audit_filter(report, *, summary=False, only=None):
    """Return a compact summary or requested subset of sections for `audit --for`."""
    base_keys = ("verdict", "counts", "version", "measured", "files", "not_covered", "missing",
                 "caveats", "looks", "sources", "implied", "outside", "next", "limit", "scope",
                 "check", "next_action", "names")
    if not summary and not only:
        return report
    filtered = {key: report[key] for key in base_keys if key in report}
    sections = [part.strip() for part in only.split(",") if part.strip()] if only else []
    if sections:
        filtered["only"] = sections
        for section in sections:
            if section == "failed":
                filtered["failed"] = [row for row in report["rules"] if row["status"] == "failed"]
            elif section == "unverified":
                filtered["unverified"] = [row for row in report["rules"] if row["status"] == "unverified"]
            elif section == "open":
                filtered["open"] = [row for row in report["questions"] if row["absent"] is None]
            elif section == "outside":
                filtered["outside"] = report["outside_failures"]
            elif section == "not_counted":
                filtered["not_counted"] = report["not_counted"]
    if summary:
        filtered["summary"] = True
    return filtered


def _audit(args, page, site, catalog, decisions, looks):
    """Select as `rules --for`, measure as `check`, then let the ledger judge the evidence."""
    from pagecheck import inspect_page

    profile, _, _, _, checks, rules = catalog

    brief = load_brief(Path(args.brief))
    selected = _selection(brief, None, rules, checks, decisions)
    active, questions = selected["rules"], selected["questions"]
    claimed = [_claimed(looks[name], {row["id"] for row in active}) for name in selected["looks"]]
    book = _selection(None, None, rules, checks, decisions)["rules"]
    evidence_paths = [*args.evidence, *_evidence_from_dir(args.evidence_dir)]
    ours = [name for name in (args.brief, args.start, *evidence_paths) if name]
    covered = ledger.files(page, ours, site)
    contents, _ = covered.pop("contents"), covered.pop("beyond")
    mode = "live" if getattr(args, "live", False) else "pixels" if getattr(args, "pixels", False) else None
    steps_hash = None
    if getattr(args, "steps", None):
        steps_file = _file(args.steps, (".yaml", ".yml"))
        steps_hash = sha256(steps_file.read_bytes()).hexdigest()
    current = ledger.version(
        covered.pop("hash"), brief, book,
        site and Path(os.path.relpath(site, page.parent)).as_posix(),
        mode=mode, steps=steps_hash,
    )
    methods = {rid: rule["check"] for rid, rule in rules.items() if "check" in rule}
    user_test_must = [row["id"] for row in active if row["level"] == "must" and methods.get(row["id"]) == "user-test"]
    sources = [ledger.read(path, number, rules, (*QUESTIONS, *RECOGNISED)) for number, path in enumerate(evidence_paths, 1)]
    wording = [*QUESTIONS.values(), *(rule[key] for rule in rules.values() for key in ("title", "rule", "metric", "why") if key in rule),
               *(decision[key] for decision in decisions for key in ("intent", "symptom", "remedy")),
               *(look[key] for look in looks.values() for key in ("means", "beware"))]
    if args.validate_evidence:
        return _validate_evidence(active, questions, claimed, book, wording, current, sources, methods, covered)
    # Without the files from above the page, nothing here could count, and the advice would be to start again.
    if rooted := [source for source in sources if "root" in source["version"] and not site]:
        folder = _typed(args, Path(os.path.normpath(page.parent / rooted[0]["version"]["root"])))
        raise ValueError(f"{rooted[0]['name']} was recorded with --root, so it can't count without it. Add --root {_quoted(folder)} to this command.")
    touch = "touch" in brief["context"]["input"]
    if args.start:
        check_hints = None
        if args.with_check:
            with TemporaryDirectory() as folder:
                folder = Path(folder).resolve()
                ledger.copy(contents, folder)
                if args.live:
                    import livecheck

                    measured = livecheck.inspect_live(folder / covered["files"][0], profile, touch=touch,
                                                      root=site and folder, looks=selected["looks"], steps_path=args.steps)
                else:
                    measured = inspect_page(folder / covered["files"][0], profile, touch=touch,
                                            root=site and folder, looks=selected["looks"], pixels=args.pixels)
            check_hints = _build_check_hints(measured)
        output = _file(args.start, (".yaml", ".yml"), new=True)
        blank, records = ledger.template(
            current, active, questions, claimed, methods, book, selected["implied"],
            [name for name in RECOGNISED if name not in selected["looks"]], sources,
            recommended=args.recommended, scripted="scripts" in covered["caveats"],
            compact=args.compact, blind=args.blind, check_hints=check_hints,
        )
        _save(output, blank.encode("utf-8"))
        return dict(verdict="unverified", version=current, evidence=str(output), files=covered["files"],
                    not_covered=covered["not_covered"], missing=covered["missing"], user_test_must=user_test_must,
                    **records, next=[
                        f"Someone who didn't make the design fills it in, or their coding agent with the skill: {SKILL}",
                        "It counts only for these exact files. For the verdict, or to see what is still open, run:",
                        _command("audit", args, args.brief, (*evidence_paths, args.start))]), 2
    with TemporaryDirectory() as folder:
        folder = Path(folder).resolve()
        ledger.copy(contents, folder)
        if args.live:
            import livecheck

            measured = livecheck.inspect_live(folder / covered["files"][0], profile, touch=touch,
                                              root=site and folder, looks=selected["looks"], steps_path=args.steps)
        else:
            kwargs = dict(touch=touch, root=site and folder, looks=selected["looks"])
            if args.pixels:
                kwargs["pixels"] = True
            if getattr(args, "report", None):
                kwargs["screenshot"] = True
            measured = inspect_page(folder / covered["files"][0], profile, **kwargs)
    if ledger.files(page, ours, site)["hash"] != current["page"]:
        raise ValueError("The page or a file it loads changed while it was being checked. Run the audit again.")
    shown = {row["look"]: row["says"] for row in measured["looks"]}
    questions += [_unclaimed(looks[name], says, brief["context"], rules) for name, says in shown.items()
                  if name not in selected["looks"]]
    # Nobody needs to explain a look that the page no longer has.
    for source in sources:
        for name in {*RECOGNISED}.difference(shown, selected["looks"]):
            source["absent"].pop(name, None)
    report = ledger.audit(active, questions, claimed, book, wording, current, measured, sources, methods)
    advice, new = ledger.step(report, sources, current)
    if new is not None:
        start = _next_evidence(args.brief) if new else ""
        advice.append(_command("audit", args, args.brief, evidence_paths, start))
    full_report = report | covered | dict(version=current, implied=selected["implied"], outside=selected["outside"], next=advice,
                                          check=_command("check", args, touch=touch))
    if args.include_names:
        next_cmd = next((line.strip() for line in reversed(advice) if line.startswith("  ")), full_report["check"].strip())
        full_report["next_action"] = dict(command=next_cmd, suggested_root=None, unloaded=[])
        names_map = full_report.get("names", {})
        for rule_row in full_report.get("rules", ()):
            for finding in rule_row.get("findings", ()):
                finding["where_label"] = names_map.get(finding["where"], finding["where"].partition(" [childNodes[")[0])
    filtered = _audit_filter(full_report, summary=args.summary, only=args.only)
    if getattr(args, "diagnose", False):
        filtered["diagnosis"] = _run_diagnosis(
            catalog, decisions, looks, measured,
            brief=brief, audit_report=report, live=args.live,
        )
        filtered["diagnosis"]["counts"] = measured.get("counts", {})
    if getattr(args, "baseline", None):
        import ci_report

        base_path = _file(args.baseline, (".json",))
        base_doc = json.loads(base_path.read_text(encoding="utf-8"))
        ci_report.apply_baseline(filtered, base_doc)
    if measured.get("_screenshot"):
        filtered["_screenshot"] = measured["_screenshot"]
    return filtered, ledger.EXIT[report["verdict"]]


def _report(args):
    if args.command == "compose" and args.list_presets:
        return presets.list_presets(), 0
    if args.command == "brief":
        import design

        brief_path = _file(args.brief, (".yaml", ".yml"))
        layout_path = _file(args.layout, (".json",)) if args.layout else None
        if args.json and not args.full:
            data = design.compact_report(brief_path, layout_path=layout_path, profile_name=args.profile)
        else:
            ns = argparse.Namespace(
                context=brief_path,
                profile=args.profile,
                layout=layout_path,
                verify=False,
                all=False,
                json=args.json,
                explain=None,
            )
            data = design.report(ns)
        return data, {"guidance": 0, "blocked": 1, "unusable": 2}[data["status"]]

    catalog = build.catalog("default")
    profile, elements, principles, evidence, checks, rules = catalog
    if args.command == "evidence":
        target = _file(args.file, (".yaml", ".yml"))
        methods = {rid: rule["check"] for rid, rule in rules.items() if "check" in rule}
        absent = dict(args.absent) if args.absent else None
        doc = ledger.record_entry(
            target,
            rule=args.rule,
            result=args.result,
            where=args.where,
            observed=args.observed,
            method=args.method,
            people=args.people,
            absent=absent,
            made_by=args.made_by,
            checked_by=args.checked_by,
            known_rules=rules,
            features=(*QUESTIONS, *RECOGNISED),
            methods=methods,
        )
        return dict(
            evidence=str(target),
            updated=dict(
                rule=args.rule,
                result=args.result,
                absent=list(absent.keys()) if absent else [],
                made_by=doc.get("made_by", ""),
                checked_by=doc.get("checked_by", ""),
            ),
            record_count=len(doc.get("records") or ()),
        ), 0

    authored = load_decisions(build.GRAPH / "decisions.yaml", rules)
    decisions = owners(authored)
    sets = automation_sets()
    if args.command in ("look", "rules", "audit", "check", "diagnose", "ontology", "ui"):
        looks = {look["id"]: look for look in load_looks(build.GRAPH / "looks.yaml", authored, evidence)}
    if args.command == "ontology":
        import calculus
        import ontology as ont_mod

        if args.ui:
            import ui_model

            ui_ont = ui_model.load_ui_ontology()
            if args.check:
                errors = ui_model.validate_ui_ontology(ui_ont)
                return {"ok": not errors, "errors": errors, "stats": ui_ont["stats"], "scope": "ui"}, (1 if errors else 0)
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
                "vocabularies": ui_ont["vocabularies"],
            }, 0

        ont_data = ont_mod.load_ontology(
            catalog=(profile, elements, principles, evidence, checks, rules),
            decisions=authored,
            looks=looks,
        )
        if args.sample_size is not None:
            return calculus.min_sample_size(args.sample_size, margin=args.margin, max_interval_width=args.max_width), 0
        if args.analogies:
            return calculus.analogize_rule(ont_data, args.analogies), 0
        if args.overlap_audit:
            return calculus.analogize_overlap_audit(ont_data), 0
        if args.rule:
            hood = ont_mod.rule_neighborhood(ont_data, args.rule)
            if hood is None:
                similar = ", ".join(_similar(args.rule, rules, decisions))
                raise ValueError(f"unknown adopted rule {args.rule!r}." + (f" Close matches: {similar}." if similar else ""))
            return hood, 0
        if args.mechanism:
            mech = ont_data["mechanisms"].get(args.mechanism)
            if mech is None:
                raise ValueError(f"unknown mechanism {args.mechanism!r}. Choose from: {', '.join(sorted(ont_data['mechanisms']))}")
            return mech, 0
        if args.brief:
            ctx = context_from(load_brief(Path(args.brief)), authored)
            return calculus.deduce_scope_closure(ctx, authored, looks, ont_data), 0
        if args.closure:
            return ont_mod.derive_closure(ont_data), 0
        if args.check:
            errors = ont_mod.validate_ontology(ont_data)
            return {"ok": not errors, "errors": errors, "stats": ont_data["stats"]}, (1 if errors else 0)
        return {"stats": ont_data["stats"], "classes": ont_data["tbox"]["classes"],
                "relations": ont_data["tbox"]["relations"], "mechanisms": sorted(ont_data["mechanisms"])}, 0
    if args.command == "ui":
        import ui_model

        if args.schema:
            return ui_model.schema_contract(), 0

        behavior = None
        intents = None
        snapshots = []
        if args.from_umlxx:
            umlxx_doc = ui_model.load_json_or_yaml(_file(args.from_umlxx, (".json", ".yaml", ".yml")))
            snapshots, behavior, intents = ui_model.from_umlxx(umlxx_doc)
        elif args.from_path:
            loaded = ui_model.load_json_or_yaml(_file(args.from_path, (".json", ".yaml", ".yml")))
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

            snapshots, behavior = ui_extract.extract_ui(
                args.target,
                root=args.root,
                live=args.live,
                steps_path=args.steps,
            )

        if args.behavior:
            behavior = ui_model.load_json_or_yaml(_file(args.behavior, (".json", ".yaml", ".yml")))
        if args.intents:
            intents = ui_model.load_json_or_yaml(_file(args.intents, (".json", ".yaml", ".yml")))

        if args.dump_snapshot:
            out_snap = _file(args.dump_snapshot, (".json",), new=True)
            payload_snap = snapshots[0] if len(snapshots) == 1 else snapshots
            _save(out_snap, json.dumps(payload_snap, indent=2, allow_nan=False).encode("utf-8"))
        if args.dump_behavior and behavior is not None:
            out_beh = _file(args.dump_behavior, (".json",), new=True)
            _save(out_beh, json.dumps(behavior, indent=2, allow_nan=False).encode("utf-8"))
        if args.export_umlxx:
            out_uml = _file(args.export_umlxx, (".json",), new=True)
            _save(out_uml, json.dumps(ui_model.to_umlxx(snapshots, behavior, intents), indent=2, allow_nan=False).encode("utf-8"))

        adopted_ids = frozenset(decisions)
        report = ui_model.audit_ui_model(snapshots, behavior=behavior, intents=intents, adopted_rules=adopted_ids)
        report["rules"] = {
            f["rule"]: explain_rule(f["rule"], rules, decisions, evidence, checks, sets=sets)
            for f in report["findings"]
            if f["rule"] in decisions
        }
        if args.diagnose:
            report["diagnosis"] = _run_diagnosis(catalog, authored, looks, report, live=bool(args.live))
        if not report["ontology_validation"]["ok"] or report["counts"]["UNKNOWN"] > 0:
            return report, 2
        if report["counts"]["FAIL"] > 0:
            return report, 1
        return report, 0

    if args.command in ("look", "rules"):
        if args.command == "look":
            return _look(args.look, looks, rules, checks, evidence, decisions), 0
        report = _selection(
            load_brief(Path(args.brief)) if args.brief else None, args.level, rules, checks, authored,
            tier=args.tier, axiom=args.axiom, automated=args.automated, calculus=args.calculus,
        )
        if args.brief:
            listed = {row["id"] for row in report["rules"]}
            report["looks"] = [_claimed(looks[name], listed) for name in report["looks"]]
        return report, 0

    if args.command == "explain":
        if args.brief:
            selected = _selection(
                load_brief(Path(args.brief)), args.level, rules, checks, authored, tier=args.tier,
            )
            return {"rules": [explain_rule(row["id"], rules, decisions, evidence, checks, sets=sets, compact=args.compact)
                              for row in selected["rules"]]}, 0
        if len(args.rules) == 1:
            return explain_rule(args.rules[0], rules, decisions, evidence, checks, sets=sets, compact=args.compact), 0
        return {"rules": [explain_rule(rid, rules, decisions, evidence, checks, sets=sets, compact=args.compact)
                          for rid in args.rules]}, 0

    if args.command == "diagnose":
        if (args.evidence or args.evidence_dir) and _ADDRESS.match(args.target):
            raise ValueError("Evidence must be tied to exact local HTML files, not an address.")
        if args.brief and not _ADDRESS.match(args.target):
            page = _file(args.target, (".html", ".htm"))
            site = _site(args.root, page)
            audit_ns = argparse.Namespace(
                command="audit", target=args.target, root=args.root, brief=args.brief,
                step0_brief=None, start=None, recommended=False, compact=False, blind=False,
                with_check=False, evidence=list(args.evidence), evidence_dir=args.evidence_dir,
                validate_evidence=False, summary=False, only=None, pixels=args.pixels,
                live=args.live, steps=args.steps, include_names=False, touch=args.touch,
                diagnose=True, json=args.json,
            )
            audited, _ = _audit(audit_ns, page, site, catalog, authored, looks)
            diag = audited["diagnosis"]
        else:
            brief_data = load_brief(Path(args.brief)) if args.brief else None
            inspected = _inspect(args, profile)
            diag = _run_diagnosis(catalog, authored, looks, inspected, brief=brief_data, live=args.live)
            diag["counts"] = inspected.get("counts", {})
        diag["target"] = args.target
        exit_code = 1 if diag["deduction"]["verdict"] in ("failed", "conflict") else (
            2 if diag["deduction"]["verdict"] == "unverified" else 0
        )
        return diag, exit_code

    status, detail = build.targets(profile)
    if status != "PASS":
        raise ValueError(f"invalid default target settings: {detail}")
    if args.command == "audit":
        if _ADDRESS.match(args.target):
            raise ValueError("Evidence must be tied to exact files. Give the path of a saved HTML file, not an address. "
                             "To measure an address, use `check`.")
        page = _file(args.target, (".html", ".htm"))
        site = _site(args.root, page)
        if args.brief:
            return _audit(args, page, site, catalog, authored, looks)
        brief, state, args.touch = _brief_here(authored, args.step0_brief)
    report = _inspect(args, profile)
    # A page can contain many occurrences of one problem. Keep the observations
    # independent and attach their shared source records and remedies just once.
    details = {}
    for finding in report["findings"]:
        rid = finding["rule"]
        if rid not in details:
            details[rid] = explain_rule(rid, rules, decisions, evidence, checks, sets=sets)
    report["rules"] = details
    seen = report.pop("looks")
    above = None
    if args.command in ("check", "audit", "compose", "decompose"):
        from pagecheck import RULES

        tested = RULES
        if args.command in ("check", "audit") and getattr(args, "live", False):
            import livecheck

            tested = RULES | livecheck.LIVE_RULES
        report["verdict"] = "failed" if report["counts"]["FAIL"] else "unverified"
        report["rules_not_tested"] = len(decisions) - len(tested)
    if args.command in ("check", "audit"):
        report["looks"] = [dict(id=row["look"], name=looks[row["look"]]["name"], says=row["says"]) for row in seen]
        report["unloaded"], above = _unloaded(args)
        if getattr(args, "include_names", False):
            names_map = report.get("names", {})
            for finding in report["findings"]:
                finding["where_label"] = names_map.get(finding["where"], finding["where"].partition(" [childNodes[")[0])
            suggested_root = _typed(args, above) if above else None
            report["next_action"] = dict(
                command=_command("check" if args.command == "check" else "audit", args, touch=args.touch).strip(),
                suggested_root=suggested_root,
                unloaded=list(report["unloaded"]),
            )
    if args.command == "audit":
        if getattr(args, "baseline", None):
            import ci_report

            base_path = _file(args.baseline, (".json",))
            base_doc = json.loads(base_path.read_text(encoding="utf-8"))
            ci_report.apply_baseline(report, base_doc)
            report["verdict"] = "failed" if report["counts"]["FAIL"] else "unverified"
        report["above"] = bool(above)
        if above:
            args.root = _typed(args, above)
        report["check"] = _command("check", args, touch=args.touch)
        first = _first_step(args, page, brief, state, report, authored, looks, rules=rules)
        if getattr(args, "include_names", False):
            next_cmd = next((line.strip() for line in reversed(first["next"]) if line.startswith("  ")), report["check"].strip())
            report["next_action"] = dict(
                command=next_cmd,
                suggested_root=_typed(args, above) if above else None,
                unloaded=list(report["unloaded"]),
            )
        if getattr(args, "diagnose", False):
            report["diagnosis"] = _run_diagnosis(catalog, authored, looks, report, live=getattr(args, "live", False))
        return report | first, ledger.EXIT[report["verdict"]]
    if args.command == "check" and getattr(args, "diagnose", False):
        report["diagnosis"] = _run_diagnosis(catalog, authored, looks, report, live=getattr(args, "live", False))
    if args.command == "check" and getattr(args, "baseline", None):
        import ci_report

        base_path = _file(args.baseline, (".json",))
        base_doc = json.loads(base_path.read_text(encoding="utf-8"))
        ci_report.apply_baseline(report, base_doc)
    return report, _check_exit(report["counts"])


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
                *((look["id"], build.look_switch(look), look["means"]) for look in report["looks"])]
        widths = [max(map(len, column)) for column in zip(*rows)]
        for name, switch, means in rows:
            yield f"{name.ljust(widths[0])}  {switch.ljust(widths[1])}  {means}"
        yield ""
        yield "Read one in full: designverify look LOOK"
        return
    yield f"{report['name']}: {report['means']}"
    yield f"In the brief: {build.look_switch(report)}"
    yield f"Beware: {report['beware']}"
    for label, rows in build.look_groups(report):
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
        for label, refs in build.look_groups(look):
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
        if row.get("reason") == "scripts":
            yield ledger.SCRIPTED
        elif row.get("reason") != "resources":
            yield f"{row['observed']}. At {ledger.located(row.get('places') or [row['where']], report.get('names', {}))}"
        elif not report["unloaded"]:
            yield "Files that didn't load, such as pictures, media or frames"


def _glance(report):
    """What is wrong with the page, in brief."""
    names, listed = report.get("names", {}), ledger.kinds(report["findings"])
    rules_map = report.get("rules", {})
    yield _headline(report)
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
            seen = list(ledger.seen(alike, names))
            yield from seen[:_FEW]
            if len(seen) > _FEW:
                yield f"    and {len(seen) - _FEW} more like this"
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
    if "failed" in report:
        yield ""
        yield "Failed"
        for row in report["failed"]:
            yield f"  {row['id']} [{row['level'].upper()}]: {row['title']}"
    if "unverified" in report:
        yield ""
        yield "Unverified"
        for row in report["unverified"]:
            yield f"  {row['id']} [{row['level'].upper()}]: {row['title']}"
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
    if "not_counted" in report:
        yield ""
        yield "Not counted"
        for row in report["not_counted"]:
            yield f"  {row['file']}: {row['rule']}: {'; '.join(row['reasons'])}"


def _ledger(report):
    if report.get("lint"):
        yield from _lint_lines(report)
        return
    if report.get("summary") or "only" in report:
        yield from _summary_lines(report)
        yield ""
        yield from report["next"]
        return
    yield from (_glance if "findings" in report else _started if "evidence" in report else ledger.lines)(report)
    yield ""
    yield from report["next"]


def _headline(report):
    """What was found, in the Audit page's words. Never a bare "nothing failed": say in the same breath how much wasn't measured."""
    failed, review, missed = ledger.tally(report).values()
    runs, unread = report["counts"]["text_runs"], report["counts"].get("text_unmeasured", 0)
    unstyled, unscripted = (any(row.get("reason") == lost for row in report["findings"]) for lost in ("styles", "scripts"))
    # Scripts can build most of a page, and what they build wasn't there to fail.
    parts = [f"{failed} failed" if failed else "Nothing failed" + (" without the page's scripts" if unscripted else "") if runs
             else "No text could be measured" + (f" (0 of {unread})" if unread else "")]
    if review:
        parts.append(f"{review} to review")
    if missed and (failed or runs):
        parts.append(f"{missed} not measured")
    if unstyled:
        parts.append("some CSS missing")
    if unscripted and (failed or not runs):
        parts.append("scripts not run")
    if "rules_not_tested" in report:
        parts.append(f"{report['rules_not_tested']} rules not tested")
    return ", ".join(parts)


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
    counts, names = report["counts"], report.get("names", {})
    rules_map = report.get("rules", {})
    yield _headline(report)
    runs, targets, skipped = counts["text_runs"], counts["targets"], counts.get("text_skipped", 0)
    yield (f"Measured: {runs} of {runs + counts.get('text_unmeasured', 0)} text runs" + (f" ({skipped} more hidden or disabled)" if skipped else "")
           + f" and {targets} of {targets + counts.get('targets_unmeasured', 0)} targets.")
    yield f"Scope: {report['scope']}"
    yield from report.get("unloaded", ())
    grouped = defaultdict(lambda: defaultdict(list))
    for row in report["findings"]:
        grouped[row["rule"]][row["expected"], row["next"]].append(row)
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
        for (expected, next_step), rows in ordered_criteria:
            alike = defaultdict(list)
            for row in rows:
                alike[row["status"], row["observed"]] += row.get("places") or [row["where"]]
            for (status, observed), places in sorted(alike.items(), key=lambda item: _STATUS_RANK.get(item[0][0], 99)):
                places = ledger.elements(places)
                shown, more = ledger.places(places, names, _LISTED)
                if len(shown) == 1:
                    yield f"  {status} at {shown[0]}: {observed}"
                    continue
                yield f"  {status} at {len(places)} places: {observed}"
                yield from (f"    {place}" for place in shown)
                if more:
                    yield f"    and {more} more, listed with --json"
            yield f"    Expected: {expected}"
            yield f"    Next: {next_step}"
        yield f"  Why: {rule['rationale']}"
        yield f"  Remedy: {rule['remedy']}"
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
        yield from _diagnosis_lines(diag)


def _diagnosis_lines(diag):
    ded, ind, abd = diag["deduction"], diag["induction"], diag["abduction"]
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
    if "analogies" in report and "theorems" in report:
        yield f"Analogies for {report['rule']} (axiom: {report['axiom']}):"
        for item in report["analogies"]:
            brk = f" | breaks: {len(item['breaks_where'])}" if item["breaks_where"] else ""
            yield f"  - {item['rule']} (theorems={len(item['shared_theorems'])}, mechs={len(item['shared_mechanisms'])}, principles={len(item['shared_principles'])}{brk})"
        return
    if "pairs" in report and "blocking" in report:
        yield f"Orthogonality overlap audit (non-blocking): {report['pair_count']} pairs"
        for pair in report["pairs"][:10]:
            yield f"  - {' vs '.join(pair['rules'])} ({pair['element']}, {pair['axiom']}, {pair['check']})"
        return
    if "wilson_n" in report:
        yield (f"Sample size for minimum={report['minimum']}, margin={report['margin']}, "
               f"max_width={report['max_interval_width']}, assumed_rate={report['assumed_rate']}:")
        yield f"  Wilson n >= {report['wilson_n']} (CI={report['wilson_interval']})"
        yield f"  Clopper-Pearson n >= {report['clopper_pearson_n']} (CI={report['clopper_pearson_interval']})"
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
        yield f"Axiom: {report['axiom_label']}"
        yield f"Proof ceiling: {report['proof_ceiling_label']}"
        yield f"Verification calculus: {report['verification_calculus_label']}"
        yield f"Scope: {report['scope_label']} (decision {report['decision']})"
        yield f"Prerequisites: {', '.join(report['direct_prerequisites']) or 'none'}"
        yield f"Downstream: {', '.join(report['direct_downstream']) or 'none'}"
        yield f"Mechanisms: {', '.join(m['id'] + ' (' + m['role'] + ')' for m in report['mechanisms']) or 'none'}"
        yield f"Masked by caveats: {', '.join(c['caveat'] for c in report['masked_by']) or 'none'}"
        return
    s = report["stats"]
    yield (f"Ontology: {s['classes']} classes, {s['relations']} relations, {s['rules']} rules, "
           f"{s['mechanisms']} mechanisms ({s['mechanism_covered_rules']}/{s['rules']} covered), "
           f"{s['caveats']} caveats, {s['prerequisite_edges']} prerequisite edges, {s['triples']} triples.")
    yield f"Verification calculi: {s['verification_calculi']}"
    yield f"Proof ceilings: {s['proof_ceilings']}"


def _ui_lines(report):
    if "schema_versions" in report and "snapshot_contract" in report:
        s = report["ontology"]["stats"]
        yield (f"Target-UI ontology: {s['classes']} classes, {s['relations']} relations, "
               f"{s['property_chains']} property chains.")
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
    if not report["ontology_validation"]["ok"]:
        yield "Validation errors:"
        for err in report["ontology_validation"]["errors"]:
            yield f"  - {err}"
    for f in report["findings"]:
        yield f"  {f['status']} {f['rule']} [{f['audit']}] at {f['where']}: {f['observed']}"
        yield f"    Expected: {f['expected']}"
        yield f"    Next: {f['next']}"
    if st.get("derived_triples"):
        yield f"Ontology closure: {st['derived_triples']} derived triple(s) from {st['asserted_triples']} asserted."
    if diag := report.get("diagnosis"):
        yield ""
        yield from _diagnosis_lines(diag)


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


def _write(text):
    try:
        print(text, flush=True)
    except OSError as exc:
        # The reader, such as `head`, stopped early. Windows reports that as EINVAL.
        if exc.errno != errno.EPIPE and not (os.name == "nt" and exc.errno == errno.EINVAL):
            raise
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def main(argv=None):
    args = _arguments(argv)
    try:
        if args.command == "guide":
            return _guide(args.page, args.no_open)
        if args.command == "mcp":
            import mcp_server

            return mcp_server.main()
        report, code = _report(args)
        screenshot_b64 = report.pop("_screenshot", None)
        target_label = (
            getattr(args, "target", None)
            or getattr(args, "from_path", None)
            or getattr(args, "from_umlxx", None)
            or "ui-model"
        )
        if getattr(args, "report", None):
            import ci_report

            out_path = _file(args.report, (".html", ".htm"), new=True)
            html_out = ci_report.render_html_report(
                report, target_label, screenshot_b64=screenshot_b64, rules_meta=report.get("rules"),
            )
            _save(out_path, html_out.encode("utf-8"))
        if getattr(args, "sarif", False):
            import ci_report

            sarif = ci_report.to_sarif(
                report, target_label, version=_pkg_version(), rules_meta=report.get("rules"),
            )
            _write(json.dumps(sarif, allow_nan=False))
        elif args.json:
            strip = ("next", "check", "unloaded", "above") if getattr(args, "include_names", False) else (
                "names", "next", "check", "unloaded", "above"
            )
            payload = {key: value for key, value in report.items() if key not in strip}
            if args.command == "check" and args.no_observations:
                payload.pop("observations", None)
            _write(json.dumps(payload, allow_nan=False))
        elif args.command == "compose" and args.list_presets:
            _write("\n".join(map(printable, _presets(report))))
        elif args.command == "evidence":
            _write("\n".join(map(printable, _evidence_recorded(report))))
        elif args.command == "brief":
            import design

            ns = argparse.Namespace(explain=None, all=False)
            _write("\n".join(map(printable, design.render(report, ns))))
        else:
            lines = {"explain": _explanation, "look": _looks, "rules": _listing,
                     "audit": _ledger, "diagnose": _diagnosis_lines, "ontology": _ontology_lines,
                     "ui": _ui_lines}.get(
                         args.command, _observations
                     )(report)
            _write("\n".join(map(printable, lines)))
        return code
    except (OSError, ValueError, ArithmeticError, RecursionError, yaml.YAMLError, webbrowser.Error) as exc:
        message = printable(_message(exc))
        if args.command not in ("guide", "mcp") and args.json:
            print(json.dumps({"error": message}))
        else:
            print(f"designverify: {message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
