"""Explore the guide, inspect a page or create a new page from its design."""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import sys
from urllib.parse import quote
import webbrowser

import yaml

import build
from decisions import load_decisions, owners
from design import printable
from rulebook import describe


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # Even an option value or an extra argument can contain credentials.
        if message.startswith("unrecognized arguments:") or ": ignored explicit argument " in message:
            message = "unrecognized or malformed arguments; see --help"
        super().error(printable(message))


def _arguments(argv):
    parser = _Parser(prog="designverify", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    guide = commands.add_parser("guide", allow_abbrev=False, help="open the local introduction or a demo")
    guide.add_argument("demo", nargs="?", choices=("language", "style", "preferences", "rebuild"),
                       help="open this standalone demo instead of the introduction")
    guide.add_argument("--no-open", action="store_true", help="print its file URI instead of opening a browser")
    explain = commands.add_parser("explain", allow_abbrev=False, help="read one adopted rule and its sources")
    explain.add_argument("rule", metavar="RULE", help="rule ID, for example color-contrast")
    check = commands.add_parser("check", allow_abbrev=False, help="inspect one page in Chrome")
    decompose = commands.add_parser("decompose", allow_abbrev=False,
                                    help="check a page and save an editable design with blank content")
    compose = commands.add_parser("compose", allow_abbrev=False,
                                  help="create static HTML from a filled design and check the new page")
    for command in (check, decompose):
        command.add_argument("target", metavar="TARGET", help="public HTTPS URL or local .html/.htm path")
    decompose.add_argument("--out", required=True, metavar="FILE.json", help="new local blueprint file")
    compose.add_argument("target", metavar="FILE.json", help="local blueprint with title, text and destinations")
    compose.add_argument("--out", required=True, metavar="FILE.html", help="new local .html/.htm file")
    for command in (check, decompose, compose):
        command.add_argument("--touch", action="store_true", help="emulate touch and apply the touch target minimum")
    for command in (explain, check, decompose, compose):
        command.add_argument("--json", action="store_true", help="write JSON including full source records")
    return parser.parse_args(argv)


def _guide(demo, no_open):
    page = build.ROOT / (f"examples/{demo}.html" if demo else "index.html")
    if not page.is_file():
        raise ValueError(f"missing {demo or 'introduction'}: {page}")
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
    except (OSError, ValueError):
        kind = "a new" if new else "an existing"
        raise ValueError(f"Use {kind} local {'/'.join(suffixes)} file without links, shares or devices.") from None


def _save(path, data):
    # Exclusive creation is still necessary after checking the destination.
    try:
        with open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
            stream.write(data)
    except OSError:
        raise ValueError("Could not create the output. Use a new file in a writable local directory.") from None


def _inspect(args, profile):
    from pagecheck import HTML_LIMIT, inspect_page

    if args.command == "check":
        return inspect_page(args.target, profile, touch=args.touch)

    if args.command == "decompose":
        output = _file(args.out, (".json",), new=True)
        report = inspect_page(args.target, profile, touch=args.touch, decompose=True)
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
        html, adjustments = blueprint.render(pattern, profile, touch=args.touch)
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
    report["design"] = dict(measured=measured, scope=scope, nodes=len(pattern["nodes"]), styles=len(pattern["styles"]),
                            omissions=pattern["omissions"], adjustments=adjustments)
    return report


def _report(args):
    profile, _, _, evidence, checks, rules = build.catalog("default")
    decisions = owners(load_decisions(build.GRAPH / "decisions.yaml", rules))

    def explain(rid):
        if rid not in decisions:
            raise ValueError(f"unknown adopted rule {rid!r}; see Rules in designverify guide")
        rule = describe(rules[rid], decisions[rid], evidence, checks)
        # The rule directory links to the actual examples, even when a rule
        # has no example in the reader's first product.
        rule["url"] = "https://opsiclear-web.github.io/DesignVerify/views/rules.html#rule-" + quote(rid, safe="")
        return rule

    if args.command == "explain":
        return explain(args.rule), 0

    status, detail = build.targets(profile)
    if status != "PASS":
        raise ValueError(f"invalid default target settings: {detail}")
    report = _inspect(args, profile)
    # A page can contain many occurrences of one problem. Keep the observations
    # independent and attach their shared source records and remedies just once.
    details = {}
    for finding in report["findings"]:
        rid = finding["rule"]
        if rid not in details:
            details[rid] = explain(rid)
    report["rules"] = details
    return report, _check_exit(report["counts"])


def _explanation(rule):
    yield f"{rule['id']} [{rule['level'].upper()}]"
    yield f"Requirement: {rule['requirement']}"
    yield f"Rationale: {rule['rationale']}"
    yield f"Applicability: {rule['applicability']}"
    yield f"How to verify: {rule['verification']}"
    yield f"Evidence: {rule['basis']}"
    for source in rule["evidence"]:
        yield f"  {source['id']}: {source['claim']}"
        yield f"    Source: {source['cite']}"
        if "scope" in source:
            yield f"    Limits: {source['scope']}"
        if "verify" in source:
            yield f"    Needs verification: {source['verify']}"
    if model := rule.get("model"):
        yield f"Conditional model: {model['claim']}"
        yield f"  Assumptions: {model['assumes']}"
        yield f"  Still open: {model['open']}"
    yield f"Remedy: {rule['remedy']}"
    yield f"Rule and examples: {rule['url']}"


def _observations(report):
    if design := report.get("design"):
        yield f"Blueprint: {design['nodes']} nodes; {design['styles']} styles. {design['scope']}"
        yield "Omissions: " + (", ".join(design["omissions"]) or "none listed")
        for adjustment in design["adjustments"]:
            yield f"Adjustment: {adjustment}"
        yield ""
        yield f"Measurements: {design['measured']}"
    counts = report["counts"]
    yield f"Scope: {report['scope']}"
    yield (f"Measured text runs: {counts['text_runs']}; targets: {counts['targets']}. "
           f"FAIL {counts['FAIL']} | UNKNOWN {counts['UNKNOWN']} | REVIEW {counts['REVIEW']}")
    grouped = defaultdict(lambda: defaultdict(list))
    for row in report["findings"]:
        grouped[row["rule"]][row["expected"], row["next"]].append(row)
    for rid, criteria in grouped.items():
        rule = report["rules"][rid]
        yield ""
        yield f"{rid} [{rule['level'].upper()}]"
        for (expected, next_step), rows in criteria.items():
            for row in rows:
                yield f"  {row['status']} at {row['where']}: {row['observed']}"
            yield f"    Expected: {expected}"
            yield f"    Next: {next_step}"
        yield f"  Why: {rule['rationale']}"
        yield f"  Remedy: {rule['remedy']}"
        sources = ", ".join(s["id"] + (" (unverified)" if "verify" in s else "") for s in rule["evidence"])
        yield f"  Basis: {rule['basis']}" + (f". Sources: {sources}" if sources else "")
        yield f"  Rule and examples: {rule['url']}"


def main(argv=None):
    args = _arguments(argv)
    try:
        if args.command == "guide":
            return _guide(args.demo, args.no_open)
        report, code = _report(args)
        if args.json:
            print(json.dumps(report, allow_nan=False))
        else:
            lines = _explanation(report) if args.command == "explain" else _observations(report)
            for line in lines:
                print(printable(line))
        return code
    except (OSError, ValueError, ArithmeticError, RecursionError, yaml.YAMLError, webbrowser.Error) as exc:
        print(f"designverify: {printable(str(exc))}", file=sys.stderr)
        return 2
