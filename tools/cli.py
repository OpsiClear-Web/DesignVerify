"""Look up the rules, audit one page or rebuild it from its design."""
import argparse
import errno
import json
import os
import sys
import webbrowser

import yaml

from cli_analysis import (
    COMPARE_EXIT_HELP, LIVE_HELP, ONTOLOGY_FORMATS, dispatch_report, on2_conflicts,
    summarize_check_report, summarize_diagnose_report,
)
from cli_format import (
    _benchmark_lines, _compare_lines, _diagnosis_lines, _evidence_recorded, _explanation, _ledger, _listing,
    _looks, _observations, _ontology_lines, _presets, _self_verify_lines, _ui_lines,
    _verify_fix_lines,
)
from cli_ops import (
    _ONLY_SECTIONS, _ROOT, WHERE, _file, _guide, _message, _pkg_version, _save,
)
from design import printable
import presets
from rulebook import AXIOMS, TIERS, VERIFICATION_CALCULI


_EXPLORE_HELP = "explore a sandboxed local file automatically (requires --live); use --steps for server URLs"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # Even an option value or an extra argument can contain credentials.
        if message.startswith("unrecognized arguments:") or ": ignored explicit argument " in message:
            message = "unrecognized or malformed arguments; see --help"
        super().error(printable(message))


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
    catalogue.add_argument("--axiom", choices=[*AXIOMS, "none"], help="list only this axiom (or 'none' for ungrounded H3/H4 rules)")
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
    for command in (check, audit):
        command.add_argument("--pixels", action="store_true", help="sample pixels on gradients and effects; static checks omit images by default")
        command.add_argument("--live", action="store_true", help=LIVE_HELP)
        command.add_argument("--steps", metavar="STEPS.yaml", help="YAML interaction steps to run after load (requires --live)")
        command.add_argument("--include-names", action="store_true",
                             help="with --json, include page element names (where_label) and next_action")
        command.add_argument("--sarif", action="store_true", help="write SARIF 2.1.0 JSON for CI code scanning")
        command.add_argument("--baseline", metavar="PREV.json", help="suppress findings already present in a prior --json report")
        command.add_argument("--report", metavar="OUT.html", help="write a self-contained annotated HTML report")
        command.add_argument("--diagnose", action="store_true",
                             help="attach deductive, inductive, abductive and analogical diagnosis")
    check.add_argument("--asset", dest="assets", action="append", metavar="HTTPS_URL",
                       help="with --pixels on public HTTPS, allow one exact linked or imported stylesheet "
                            "(4 MiB each, 8 MiB granted CSS total; for one same-host redirect to dependency-free CSS, "
                            "approve both URLs), cross-origin .ttf or .woff2 font with wildcard CORS "
                            "(2 MiB each, 8 MiB granted fonts total), static PNG/JPEG/WebP or simple path SVG "
                            "(other supported SVGs: size only); repeat for each URL "
                            "(up to 32, no credentials, ports, fragments or wildcards)")
    check.add_argument("--asset-plan", metavar="FILE.json",
                       help="with --pixels on public HTTPS, write missing stylesheet, font and image URLs including "
                            "observed stylesheet destinations to a new local file; keep query strings private, "
                            "review before using --asset. Grants nothing.")
    check.add_argument("--no-observations", action="store_true",
                       help="omit raw `observations` from --json output")
    check.add_argument("--summary", action="store_true",
                       help="with --json, omit raw observations and rule metadata; keep findings usable as a baseline")
    check.add_argument("--ax", action="store_true",
                       help="inspect Chrome's full accessibility tree via CDP")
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
    diagnose_cmd.add_argument("--live", action="store_true", help=LIVE_HELP)
    diagnose_cmd.add_argument("--steps", metavar="STEPS.yaml", help="YAML interaction steps (requires --live)")
    diagnose_cmd.add_argument("--for", dest="brief", metavar="BRIEF.yaml", help="optional design brief for scope closure")
    diagnose_cmd.add_argument("--intents", metavar="FILE", help="optional ui-intents/1 YAML/JSON file for journey checks")
    diagnose_cmd.add_argument("--no-ui", action="store_true", help="skip UI logic-tree semantic provers")
    diagnose_cmd.add_argument("--explore", action="store_true", help=_EXPLORE_HELP)
    diagnose_cmd.add_argument("--max-states", type=int, default=8, help="maximum states for --explore (1-25)")
    diagnose_cmd.add_argument("--evidence", metavar="FILE.yaml", action="append", default=[],
                              help="include recorded evidence status; repeat for several")
    diagnose_cmd.add_argument("--evidence-dir", metavar="DIR", help="load sorted evidence*.yaml files from DIR")
    diagnose_cmd.add_argument("--summary", action="store_true",
                              help="with --json, emit a compact context-safe summary omitting bulky raw arrays")
    diagnose_cmd.add_argument("--json", action="store_true", help="write JSON diagnosis")

    ont_cmd = commands.add_parser(
        "ontology", allow_abbrev=False,
        help="inspect the formal ontology, rule neighborhoods, mechanisms, scope chains, or sample sizes",
    )
    ont_cmd.add_argument("--ui", action="store_true", help="inspect or validate the Target-UI & Journey ontology (graph/ui_ontology.yaml)")
    ont_cmd.add_argument("--check", action="store_true", help="validate ontology integrity and invariants")
    ont_cmd.add_argument("--completeness", action="store_true",
                         help="verify the primitive×operator completeness matrix and lineage mappings")
    ont_cmd.add_argument("--diff", metavar="OLD_FILE.json",
                         help="compare a prior ontology IR JSON snapshot for A1.3 invalidations; "
                              "extract JSON from an ON2 archive first with ontopsy-on2 get")
    ont_cmd.add_argument("--umlxx-ir", action="store_true", help="export Unified Ontology IR (umlxx schema_version: 1)")
    ont_cmd.add_argument("--format", choices=ONTOLOGY_FORMATS,
                         help="ontology export format; on2 writes the full binary archive to redirected stdout "
                              "or returns base64 with --json")
    ont_cmd.add_argument("--output", metavar="FILE.on2",
                         help="write --format on2 to a new local file instead of stdout (without --json)")
    ont_cmd.add_argument("--closure", action="store_true", help="compute TBox property-chain fixpoint closure with provenance")
    ont_cmd.add_argument("--rule", metavar="RULE", help="inspect full ontological neighborhood for one rule ID")
    ont_cmd.add_argument("--analogies", metavar="RULE", help="find structurally analogous rules via Gentner mapping")
    ont_cmd.add_argument("--overlap-audit", action="store_true", help="non-blocking Gate 5/7 orthogonality overlap audit")
    ont_cmd.add_argument("--mechanism", metavar="MECH", help="inspect one abductive failure mechanism ID")
    ont_cmd.add_argument("--for", dest="brief", metavar="BRIEF.yaml", help="show deductive scope closure and tensions for a brief")
    ont_cmd.add_argument("--sample-size", type=float, metavar="MIN",
                         help="compute minimum sample size for target minimum pass rate MIN in (0, 1]")
    ont_cmd.add_argument("--margin", type=float, metavar="M", help="margin below MIN for --sample-size")
    ont_cmd.add_argument("--max-width", type=float, metavar="W",
                         help="maximum CI width for --sample-size")
    ont_cmd.add_argument("--json", action="store_true", help="write JSON output")

    ui_cmd = commands.add_parser(
        "ui", allow_abbrev=False,
        help="audit framework-agnostic UI logic trees, user intentions, journeys, and semantic contradictions",
    )
    ui_cmd.add_argument("target", nargs="?", metavar="TARGET", help="local .html/.htm, directory of HTML pages, localhost URL, or public HTTPS URL")
    ui_cmd.add_argument("--root", metavar="DIR", help=_ROOT)
    ui_cmd.add_argument("--live", action="store_true", help="run scripts and capture live interactive state transitions")
    ui_cmd.add_argument("--steps", metavar="STEPS.yaml", help="YAML interaction steps to run after load (requires --live)")
    ui_cmd.add_argument("--explore", action="store_true", help=_EXPLORE_HELP)
    ui_cmd.add_argument("--max-states", type=int, default=8, help="maximum states to discover with --explore (1-25)")
    ui_cmd.add_argument("--max-pages", type=int, default=25, help="maximum HTML pages to crawl when TARGET is a directory (1-100)")
    ui_cmd.add_argument("--allow-destructive", action="store_true", help="allow --explore to click destructive-looking controls on sandboxed local files only")
    ui_cmd.add_argument("--from", dest="from_path", metavar="FILE", help="ingest canonical ui-snapshot/1, bundle, or non-web UI tree")
    ui_cmd.add_argument("--adapter", choices=("auto", "flutter", "android-xml", "swiftui", "figma"), default=None,
                        help="non-web UI adapter for --from FILE")
    ui_cmd.add_argument("--behavior", metavar="FILE", help="optional ui-behavior/1 JSON/YAML state & transition graph")
    ui_cmd.add_argument("--intents", metavar="FILE", help="optional ui-intents/1 YAML/JSON user intentions & journeys")
    ui_cmd.add_argument("--from-umlxx", metavar="FILE", help="ingest a wire-compatible interchange IR JSON graph")
    ui_cmd.add_argument("--schema", action="store_true", help="print canonical UI IR schemas and Target-UI ontology summary")
    ui_cmd.add_argument("--dump-snapshot", metavar="OUT.json", help="write extracted/loaded UISnapshot JSON")
    ui_cmd.add_argument("--dump-behavior", metavar="OUT.json", help="write extracted/loaded BehaviorGraph JSON")
    ui_cmd.add_argument("--export-umlxx", metavar="OUT.json", help="write wire-compatible interchange IR JSON export")
    ui_cmd.add_argument("--link-code", metavar="REPO_DIR", help="link UI forms and API actions to backend routes in REPO_DIR")
    ui_cmd.add_argument("--diagnose", action="store_true", help="attach deductive, inductive, abductive and analogical diagnosis")
    ui_cmd.add_argument("--sarif", action="store_true", help="write SARIF 2.1.0 JSON for CI code scanning")
    ui_cmd.add_argument("--report", metavar="OUT.html", help="write a self-contained annotated HTML report")
    ui_cmd.add_argument("--json", action="store_true", help="write JSON output")

    bench_cmd = commands.add_parser(
        "benchmark", allow_abbrev=False,
        help="run Gate 4 calibration and separate regression checks",
        description="Run Gate 4 calibration and regression checks separately. Both must succeed when regressions are present.",
    )
    bench_cmd.add_argument("--corpus", metavar="DIR", help="optional directory with manifest.yaml and .html pages")
    bench_cmd.add_argument("--no-ui", action="store_true", help="skip UI logic-tree provers during benchmark")
    bench_cmd.add_argument("--add-repro", metavar="PAGE.html",
                           help="promote a minimized HTML repro into --corpus DIR/manifest.yaml")
    bench_cmd.add_argument("--id", metavar="SLUG", help="repro entry ID (lowercase slug) for --add-repro")
    bench_cmd.add_argument("--expect", metavar="RULE", action="append", default=[],
                           help="expected rule ID for a flawed repro (omit for clean false-positive regression); repeatable")
    bench_cmd.add_argument("--json", action="store_true", help="write JSON report")

    sv_cmd = commands.add_parser(
        "self-verify", allow_abbrev=False,
        help="run closed-loop self-verification across ontology, public surfaces, live exploration and repair convergence",
    )
    sv_cmd.add_argument("--no-pixels", action="store_true", help="skip screenshot pixel sampling on public surfaces")
    sv_cmd.add_argument("--no-live", action="store_true", help="skip live probes and autonomous BFS exploration")
    sv_cmd.add_argument("--max-states", type=int, default=6, help="maximum states per page for --explore (1-25)")
    sv_cmd.add_argument("--with-benchmark", action="store_true", help="also run Gate 4 calibration and regression checks")
    sv_cmd.add_argument("--json", action="store_true", help="write JSON report")

    vf_cmd = commands.add_parser(
        "verify-fix", allow_abbrev=False,
        help="compare measurements and screenshots before and after a repair; check for regressions",
    )
    vf_cmd.add_argument("target", metavar="PAGE.html", help="fixed local .html/.htm page or public HTTPS URL")
    vf_src = vf_cmd.add_mutually_exclusive_group(required=True)
    vf_src.add_argument("--before", metavar="PREV.json",
                        help="diagnostics only: check, diagnose, ui or audit JSON lacks comparable screenshots")
    vf_src.add_argument("--before-page", metavar="OLD.html",
                        help="measure the original page and compare screenshots (required for convergence)")
    vf_cmd.add_argument("--root", metavar="DIR", help=_ROOT)
    vf_cmd.add_argument("--pixels", action="store_true", help="also sample composited text contrast")
    vf_cmd.add_argument("--live", action="store_true", help=LIVE_HELP)
    vf_cmd.add_argument("--steps", metavar="STEPS.yaml", help="YAML interaction steps (requires --live)")
    vf_cmd.add_argument("--explore", action="store_true", help=_EXPLORE_HELP)
    vf_cmd.add_argument("--max-states", type=int, default=8, help="maximum states for --explore (1-25)")
    vf_cmd.add_argument("--no-ui", action="store_true", help="skip UI logic-tree provers")
    vf_cmd.add_argument("--intents", metavar="FILE", help="optional ui-intents/1 YAML/JSON file")
    vf_cmd.add_argument("--attempt", type=int, default=1,
                        help="fix iteration number (>= 1); attempt >= 2 with unchanged/regressed findings triggers a premise check")
    vf_cmd.add_argument("--json", action="store_true", help="write JSON report")

    cmp_cmd = commands.add_parser(
        "compare", allow_abbrev=False,
        help="compare 2-6 HTML variants side by side under identical checks (no composite score)",
        epilog=COMPARE_EXIT_HELP + " Invalid input or errors also exit 2.",
    )
    cmp_cmd.add_argument("targets", nargs="+", metavar="VARIANT", help="2-6 local .html/.htm paths or public HTTPS URLs")
    cmp_cmd.add_argument("--root", metavar="DIR", help=_ROOT)
    cmp_cmd.add_argument("--for", dest="brief", metavar="BRIEF.yaml", help="optional design brief to highlight active must failures")
    cmp_cmd.add_argument("--touch", action="store_true", help="emulate touch and apply the touch target minimum")
    cmp_cmd.add_argument("--pixels", action="store_true", help="sample rendered screenshot pixels")
    cmp_cmd.add_argument("--live", action="store_true", help=LIVE_HELP)
    cmp_cmd.add_argument("--steps", metavar="STEPS.yaml", help="YAML interaction steps (requires --live)")
    cmp_cmd.add_argument("--no-ui", action="store_true", help="skip UI logic-tree provers")
    cmp_cmd.add_argument("--intents", metavar="FILE", help="optional ui-intents/1 YAML/JSON file")
    cmp_cmd.add_argument("--report", metavar="OUT.html", help="write a self-contained side-by-side HTML comparison report")
    cmp_cmd.add_argument("--summary", action="store_true", help="with --json, omit per-variant findings arrays")
    cmp_cmd.add_argument("--json", action="store_true", help="write JSON comparison report")

    args = parser.parse_args(argv)
    if args.command == "ontology":
        if args.output is not None and (args.format != "on2" or args.json):
            ont_cmd.error("--output requires --format on2 without --json")
        if on2_conflicts(vars(args)):
            ont_cmd.error("--format on2 exports the full ontology; use it alone or with --output or --json")
        if args.margin is None:
            args.margin = 0.0
        if args.umlxx_ir or args.format in ("json", "jsonld", "umlxx-ir", "umlxx-overlay", "ontopsy-ir"):
            args.json = True
    if args.command == "ui":
        if args.steps and not args.live:
            ui_cmd.error("--steps requires --live")
        if args.explore and not args.live:
            ui_cmd.error("--explore requires --live")
        if not (1 <= args.max_states <= 25):
            ui_cmd.error("--max-states must be between 1 and 25")
        if not (1 <= args.max_pages <= 100):
            ui_cmd.error("--max-pages must be between 1 and 100")
        if args.adapter and not args.from_path:
            ui_cmd.error("--adapter requires --from FILE")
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
    if args.command == "check":
        if args.steps and not args.live:
            check.error("--steps requires --live")
        if (args.assets or args.asset_plan is not None) and (args.live or not args.pixels):
            option = "--asset-plan" if args.asset_plan is not None else "--asset"
            check.error(f"{option} requires --pixels and cannot be used with --live")
    if args.command == "diagnose":
        if args.steps and not args.live:
            diagnose_cmd.error("--steps requires --live")
        if args.explore and not args.live:
            diagnose_cmd.error("--explore requires --live")
        if not (1 <= args.max_states <= 25):
            diagnose_cmd.error("--max-states must be between 1 and 25")
        if (args.evidence or args.evidence_dir) and not args.brief:
            diagnose_cmd.error("--evidence and --evidence-dir require --for BRIEF.yaml")
    if args.command == "explain":
        if args.brief and args.rules:
            explain.error("provide either RULE IDs or --for BRIEF.yaml, not both")
        if not args.brief and not args.rules:
            explain.error("provide at least one RULE ID or --for BRIEF.yaml")
        if (args.level or args.tier) and not args.brief:
            explain.error("--level and --tier require --for BRIEF.yaml")
    if args.command == "self-verify" and not (1 <= args.max_states <= 25):
        sv_cmd.error("--max-states must be between 1 and 25")
    if args.command == "verify-fix":
        if args.steps and not args.live:
            vf_cmd.error("--steps requires --live")
        if args.explore and not args.live:
            vf_cmd.error("--explore requires --live")
        if not (1 <= args.max_states <= 25):
            vf_cmd.error("--max-states must be between 1 and 25")
        if args.attempt < 1:
            vf_cmd.error("--attempt must be >= 1")
    if args.command == "compare":
        if not (2 <= len(args.targets) <= 6):
            cmp_cmd.error("provide between 2 and 6 variant targets")
        if args.steps and not args.live:
            cmp_cmd.error("--steps requires --live")
    if args.command == "benchmark":
        if args.add_repro and (not args.corpus or not args.id):
            bench_cmd.error("--add-repro requires both --corpus DIR and --id SLUG")
        if (args.id or args.expect) and not args.add_repro:
            bench_cmd.error("--id and --expect require --add-repro PAGE.html")
    if args.command == "compose" and not args.list_presets:
        if not args.target:
            compose.error("target blueprint FILE.json is required (or use --list-presets)")
        if not args.out:
            compose.error("--out FILE.html is required (or use --list-presets)")
    return args


def _write(data):
    binary = isinstance(data, bytes)
    try:
        if not binary:
            print(data, flush=True)
            return
        stream = getattr(sys.stdout, "buffer", None)
        if stream is None or sys.stdout.isatty():
            raise ValueError("Binary ON2 output needs redirected stdout, --output FILE.on2 or --json.")
        # Unbuffered stdout may write only part of a large archive.
        remaining = memoryview(data)
        while remaining:
            written = stream.write(remaining)
            if written is None or written <= 0:
                raise OSError("Could not write the ON2 archive to stdout.")
            remaining = remaining[written:]
        stream.flush()
    except OSError as exc:
        # The reader, such as `head`, stopped early. Windows reports that as EINVAL.
        if exc.errno != errno.EPIPE and not (os.name == "nt" and exc.errno == errno.EINVAL):
            raise
        # Prevent another flush to the closed pipe at interpreter shutdown.
        if sys.stdout is sys.__stdout__:
            with open(os.devnull, "wb") as sink:
                os.dup2(sink.fileno(), sys.stdout.fileno())
        if binary:
            raise ValueError("The output pipe closed before the ON2 archive was written.") from exc


def main(argv=None):
    args = _arguments(argv)
    try:
        if args.command == "guide":
            return _guide(args.page, args.no_open)
        if args.command == "mcp":
            import mcp_server

            return mcp_server.main()
        plan_output = None
        if args.command == "check" and args.asset_plan is not None:
            plan_output = _file(args.asset_plan, (".json",), new=True)
            args._asset_plan = {}
        report, code = dispatch_report(args)
        if isinstance(report, bytes):
            if args.output is not None:
                _save(_file(args.output, (".on2",), new=True), report)
            else:
                _write(report)
            return code
        screenshot_b64 = report.pop("_screenshot", None)
        screenshot_size = report.pop("_screenshot_size", None)
        screenshot_mime = report.pop("_screenshot_mime", "image/png")
        compare_shots = report.pop("_screenshots", None)
        target_label = (
            getattr(args, "target", None)
            or getattr(args, "from_path", None)
            or getattr(args, "from_umlxx", None)
            or "ui-model"
        )
        if getattr(args, "report", None):
            import ci_report

            out_path = _file(args.report, (".html", ".htm"), new=True)
            if args.command == "compare":
                html_out = ci_report.render_compare_report(report, screenshots=compare_shots)
            else:
                html_out = ci_report.render_html_report(
                    report,
                    target_label,
                    screenshot_b64=screenshot_b64,
                    screenshot_size=tuple(screenshot_size) if screenshot_size else None,
                    screenshot_mime=screenshot_mime,
                    rules_meta=report.get("rules"),
                )
            _save(out_path, html_out.encode("utf-8"))
        if plan_output is not None:
            _save(plan_output, json.dumps(args._asset_plan, indent=2, allow_nan=False).encode("utf-8"))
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
            if args.command == "check" and getattr(args, "summary", False):
                payload = summarize_check_report(payload)
            elif args.command == "diagnose" and getattr(args, "summary", False):
                payload = summarize_diagnose_report(payload)
            elif args.command == "compare" and getattr(args, "summary", False):
                import compare as _cmp

                payload = _cmp.summarize_compare(payload)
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
                     "ui": _ui_lines, "benchmark": _benchmark_lines,
                     "self-verify": _self_verify_lines,
                     "verify-fix": _verify_fix_lines,
                     "compare": _compare_lines}.get(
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
