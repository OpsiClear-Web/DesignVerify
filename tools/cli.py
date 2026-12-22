"""Look up the rules, audit one page or rebuild it from its design."""
import argparse
from collections import Counter, defaultdict
from difflib import get_close_matches
import errno
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from urllib.parse import quote
import webbrowser

import yaml

import build
from decisions import QUESTIONS, context_from, load_decisions, load_looks, owners, scope_label, select
from design import printable
import ledger
import lookcheck
from measure import load_yaml
from rulebook import describe, model_lines


# The looks that lookcheck.js names without a claim. For the rest a wrong guess would only add work.
RECOGNISED = ("glass", "monochrome", "dark", "soft")
WHERE = ("Each finding names an element by its tag, its ID or first class, and how its text begins. With --json, `where` "
         "is its CSS selector instead. A text finding adds ` [childNodes[N]]` for the text node: drop that suffix to get "
         "the selector. `document` and the 320 px viewport stand for the whole page.")
_LISTED = 20


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # Even an option value or an extra argument can contain credentials.
        if message.startswith("unrecognized arguments:") or ": ignored explicit argument " in message:
            message = "unrecognized or malformed arguments; see --help"
        super().error(printable(message))


def _arguments(argv):
    parser = _Parser(prog="designverify", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    guide = commands.add_parser("guide", allow_abbrev=False, help="open the local introduction or the audit page")
    guide.add_argument("page", nargs="?", choices=("audit",), help="open the audit page instead of the introduction")
    guide.add_argument("--no-open", action="store_true", help="print its file URI instead of opening a browser")
    catalogue = commands.add_parser(
        "rules", allow_abbrev=False, help="list the rules, or only those a design brief needs",
        description="List each rule's ID, level, scope and title, and whether `check` measures any of it.")
    catalogue.add_argument("--for", dest="brief", metavar="BRIEF.yaml",
                           help="list the rules active for this brief, then ask about what it leaves undecided")
    catalogue.add_argument("--level", choices=("must", "should"), help="list only this level")
    look = commands.add_parser(
        "look", allow_abbrev=False, help="list the looks a design can claim, or read how to test one",
        description="A look, such as glass, is a claim about a design. Each has a test and its own rules.")
    look.add_argument("look", nargs="?", metavar="LOOK", help="look ID, for example glass")
    explain = commands.add_parser("explain", allow_abbrev=False, help="read one adopted rule and its sources")
    explain.add_argument("rule", metavar="RULE", help="rule ID, for example color-contrast")
    check = commands.add_parser(
        "check", allow_abbrev=False, help="inspect one page in Chrome", description="Inspect one page in Chrome. " + WHERE,
        epilog="Exit 1: a measured FAIL. Exit 2: something is UNKNOWN, or the input failed (with --json, an `error`). "
               "Exit 0: neither, which is not a pass.")
    audit = commands.add_parser(
        "audit", allow_abbrev=False, help="track evidence for every rule that applies to one local page",
        description="Give every rule that applies to a local page one status: failed, verified, not applicable or "
                    "unverified. Nothing passes without evidence for these exact files from someone other than the maker.",
        epilog="Exit 1: failed. Exit 2: unverified, or the input failed. Exit 0: every required rule has counted "
               "evidence. --start always exits 2, because a blank file verifies nothing.")
    audit.add_argument("target", metavar="PAGE.html", help="local .html/.htm path")
    audit.add_argument("--for", dest="brief", metavar="BRIEF.yaml", required=True, help="the design's brief")
    record = audit.add_mutually_exclusive_group()
    record.add_argument("--start", metavar="EVIDENCE.yaml", help="write a new, blank evidence file and stop")
    record.add_argument("--evidence", metavar="FILE.yaml", action="append", default=[],
                        help="count this evidence file; repeat for several")
    decompose = commands.add_parser("decompose", allow_abbrev=False,
                                    help="check a page and save an editable design with blank content")
    compose = commands.add_parser("compose", allow_abbrev=False,
                                  help="create static HTML from a filled design and check the new page")
    for command in (check, decompose):
        command.add_argument("target", metavar="TARGET", help="public HTTPS URL or local .html/.htm path")
        command.add_argument("--root", metavar="DIR", help="local site folder that links starting with / refer to")
    decompose.add_argument("--out", required=True, metavar="FILE.json", help="new local blueprint file")
    compose.add_argument("target", metavar="FILE.json", help="local blueprint with title, text and destinations")
    compose.add_argument("--out", required=True, metavar="FILE.html", help="new local .html/.htm file")
    for command in (check, decompose, compose):
        command.add_argument("--touch", action="store_true", help="emulate touch and apply the touch target minimum")
    for command in (look, explain, check, decompose, compose):
        command.add_argument("--json", action="store_true", help="write JSON including full source records")
    for command in (catalogue, audit):
        command.add_argument("--json", action="store_true", help="write JSON including each requirement and test in full")
    return parser.parse_args(argv)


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
    except (OSError, ValueError):
        if new:
            try:
                local_path(Path(name), suffixes)
            except (OSError, ValueError):
                pass
            else:
                raise ValueError(f"That file already exists. Choose a new local {'/'.join(suffixes)} name.") from None
        kind, place = ("a new", " in an existing folder,") if new else ("an existing", "")
        raise ValueError(f"Use {kind} local {'/'.join(suffixes)} file{place} without links, shares or devices.") from None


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
        return inspect_page(args.target, profile, touch=args.touch, root=args.root)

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


def _brief(path):
    try:
        document = load_yaml(Path(path))
    except (OSError, UnicodeDecodeError):
        raise ValueError("Could not read the brief. Use an existing local UTF-8 YAML file.") from None
    if document is None:
        raise ValueError("The brief is empty.")
    return document


def _selection(brief, level, rules, checks, decisions):
    """List the rules in scope. With a brief, account for every rule left out."""
    if brief is not None:
        context = context_from(brief, decisions)
        decisions = select(context, decisions)
    from pagecheck import RULES

    listed, undecided, outside, measured = [], defaultdict(list), Counter(), RULES | lookcheck.RULES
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
                listed.append(dict(id=rid, level=rule["level"], title=rule["title"], scope=scope_label(when),
                                   check="in part" if rid in measured else "no", requirement=rule["rule"],
                                   test=f"{checks[rule['check']]['name']}: {rule['metric']}", url=_url(rid)))
    report = dict(rules=listed)
    if brief is not None:
        levels = {name: Counter(rules[rid]["level"] for rid in found) for name, found in undecided.items()}
        report["questions"] = [dict(name=name, question=QUESTIONS[name], must=levels[name]["must"],
                                    should=levels[name]["should"], rules=found) for name, found in undecided.items()]
        report["outside"] = [dict(scope=scope, rules=count) for scope, count in outside.items()]
        report["looks"] = context["look"]
    return report


def _look(name, looks, rules, checks, evidence):
    """List the looks, or gather what it takes to audit one."""
    if name is None:
        return dict(looks=[{key: look[key] for key in ("id", "name", "means", "set_by")} for look in looks.values()])
    if name not in looks:
        raise ValueError(f"unknown look {name!r}. Choose from: {', '.join(looks)}.")

    def row(rid):
        return dict(id=rid, level=rules[rid]["level"], title=rules[rid]["title"], url=_url(rid))

    look = looks[name]
    claim = rules[look["claim"]]
    return look | dict(claim=row(claim["id"]) | dict(test=f"{checks[claim['check']]['name']}: {claim['metric']}"),
                       rules=list(map(row, look["rules"])), watch=list(map(row, look["watch"])),
                       evidence=[evidence[ref] for ref in look["evidence"]])


def _claimed(look, listed):
    """What one look asks of a brief, limited to the rules listed below it."""
    kept = {key: [rid for rid in look[key] if rid in listed] for key in ("rules", "watch")}
    return {key: look[key] for key in ("id", "name", "means", "beware")} | kept | dict(
        claim=look["claim"] if look["claim"] in listed else None)


def _unclaimed(look, says, context, rules):
    """Ask about a look that the page has and the brief doesn't claim."""
    refs = [look["claim"], *look["rules"]]
    levels = Counter(rules[rid]["level"] for rid in refs)
    claimed = context.get("look", [])
    claim = build.look_switch(look) if look["set_by"] else f"look: [{', '.join([*claimed, look['id']])}]"
    return dict(name=look["id"], question=f"It measures as {look['id']}: {says[0].lower()}{says[1:]} "
                f"{'Set' if claimed or look['set_by'] else 'Add'} `{claim}`, or say why not.",
                must=levels["must"], should=levels["should"], rules=refs)


def _audit(args, profile, rules, checks, decisions, looks):
    """Select as `rules --for`, measure as `check`, then let the ledger judge the evidence."""
    from pagecheck import inspect_page

    if re.match(r"[a-z][a-z0-9+.-]+:", args.target, re.I):
        raise ValueError("Evidence must be tied to exact files. Give the path of a saved HTML file, not an address.")
    page = _file(args.target, (".html", ".htm"))
    brief = _brief(args.brief)
    selected = _selection(brief, None, rules, checks, decisions)
    active, questions = selected["rules"], selected["questions"]
    claimed = [_claimed(looks[name], {row["id"] for row in active}) for name in selected["looks"]]
    book = _selection(None, None, rules, checks, decisions)["rules"]
    ours = [name for name in (args.brief, args.start, *args.evidence) if name]
    covered = ledger.files(page, ours)
    contents = covered.pop("contents")
    current = ledger.version(covered.pop("hash"), brief, book)
    methods = {rid: rule["check"] for rid, rule in rules.items()}
    if args.start:
        output = _file(args.start, (".yaml", ".yml"), new=True)
        blank = ledger.template(current, active, questions, claimed, methods)
        _save(output, blank.encode("utf-8"))
        return dict(verdict="unverified", version=current, evidence=str(output), files=covered["files"],
                    not_covered=covered["not_covered"], blank=blank.count("\n  - rule: "),
                    required=sum(row["level"] == "must" for row in active)), 2
    sources = [ledger.read(path, number, rules, (*QUESTIONS, *RECOGNISED)) for number, path in enumerate(args.evidence, 1)]
    with TemporaryDirectory() as folder:
        folder = Path(folder).resolve()
        ledger.copy(contents, folder)
        measured = inspect_page(folder / page.name, profile, touch="touch" in brief["context"]["input"], looks=selected["looks"])
    if ledger.files(page, ours)["hash"] != current["page"]:
        raise ValueError("The page or a file it loads changed while it was being checked. Run the audit again.")
    shown = {row["look"]: row["says"] for row in measured["looks"]}
    questions += [_unclaimed(looks[name], says, brief["context"], rules) for name, says in shown.items()
                  if name not in selected["looks"]]
    # Nobody needs to explain a look that the page no longer has.
    for source in sources:
        for name in {*RECOGNISED}.difference(shown, selected["looks"]):
            source["absent"].pop(name, None)
    wording = [*QUESTIONS.values(), *(rule[key] for rule in rules.values() for key in ("title", "rule", "metric", "why") if key in rule),
               *(decision[key] for decision in decisions for key in ("intent", "symptom", "remedy")),
               *(look[key] for look in looks.values() for key in ("means", "beware"))]
    report = ledger.audit(active, questions, claimed, book, wording, current, measured, sources, methods)
    return report | covered | dict(version=current, outside=selected["outside"]), ledger.EXIT[report["verdict"]]


def _report(args):
    profile, _, _, evidence, checks, rules = build.catalog("default")
    authored = load_decisions(build.GRAPH / "decisions.yaml", rules)
    if args.command in ("look", "rules", "audit", "check"):
        looks = {look["id"]: look for look in load_looks(build.GRAPH / "looks.yaml", authored, evidence)}
    if args.command in ("look", "rules"):
        if args.command == "look":
            return _look(args.look, looks, rules, checks, evidence), 0
        report = _selection(_brief(args.brief) if args.brief else None, args.level, rules, checks, authored)
        if args.brief:
            listed = {row["id"] for row in report["rules"]}
            report["looks"] = [_claimed(looks[name], listed) for name in report["looks"]]
        return report, 0
    decisions = owners(authored)

    def explain(rid):
        if rid not in decisions:
            similar = ", ".join(_similar(rid, rules, decisions))
            raise ValueError(f"unknown adopted rule {rid!r}. " + (f"Close matches: {similar}. " if similar else "")
                             + "List them all with: designverify rules")
        rule = describe(rules[rid], decisions[rid], evidence, checks)
        rule["url"] = _url(rid)
        return rule

    if args.command == "explain":
        return explain(args.rule), 0

    status, detail = build.targets(profile)
    if status != "PASS":
        raise ValueError(f"invalid default target settings: {detail}")
    if args.command == "audit":
        return _audit(args, profile, rules, checks, authored, looks)
    report = _inspect(args, profile)
    # A page can contain many occurrences of one problem. Keep the observations
    # independent and attach their shared source records and remedies just once.
    details = {}
    for finding in report["findings"]:
        rid = finding["rule"]
        if rid not in details:
            details[rid] = explain(rid)
    report["rules"] = details
    seen = report.pop("looks")
    if args.command == "check":
        from pagecheck import RULES

        report["looks"] = [dict(id=row["look"], name=looks[row["look"]]["name"], says=row["says"]) for row in seen]
        report["verdict"] = "failed" if report["counts"]["FAIL"] else "unverified"
        report["rules_not_tested"] = len(decisions) - len(RULES)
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
    yield f"{rule['id']} [{rule['level'].upper()}]"
    yield f"Requirement: {rule['requirement']}"
    yield f"Rationale: {rule['rationale']}"
    yield f"Applicability: {rule['applicability']}"
    yield f"How to verify: {rule['verification']}"
    yield f"Evidence: {rule['basis']}"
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
    widths = [max(map(len, column)) for column in zip(("RULE", "LEVEL", "CHECK", "SCOPE"), *(
        (row["id"], row["level"], row["check"], row["scope"]) for row in rows))]
    for cells in (("RULE", "LEVEL", "CHECK", "SCOPE", "TITLE"),
                  *((row["id"], row["level"], row["check"], row["scope"], row["title"]) for row in rows)):
        yield "  ".join((*(cell.ljust(width) for cell, width in zip(cells, widths)), cells[-1]))
    if questions := report.get("questions"):
        yield ""
        yield "Undecided. Answer each one; the rules it would add are not listed above."
        for row in questions:
            yield f"  {row['name']}: {row['question']} (+{row['must']} must, {row['should']} should)"
        yield ("Add each yes to `features` in the brief, or set `style`. "
               "Record each no under `absent` in the evidence file, with how you know.")
    if outside := report.get("outside"):
        yield ""
        yield "Outside this brief: " + "; ".join(f"{row['scope']} ({row['rules']})" for row in outside) + "."
    yield ""
    yield "Read one in full: designverify explain RULE"


def _ledger(report):
    if "evidence" not in report:
        yield from ledger.lines(report)
        return
    extra = report["blank"] - report["required"]
    yield (f"Wrote {report['evidence']} with {report['blank']} rules to check: {report['required']} required"
           + (f" and {extra} for the looks you claim" if extra else "") + ". Nothing is verified yet.")
    yield "To check another recommended rule, add a record for it by hand."
    yield f"Files covered: {ledger.listed(report['files'])}"
    if report["not_covered"]:
        yield f"Not covered by any evidence: {ledger.listed(report['not_covered'])}"


def _headline(report):
    """What was found, in the Audit page's words. Never a bare "nothing failed": say in the same breath how much wasn't measured."""
    failed, review, missed = ledger.tally(report).values()
    runs, unread = report["counts"]["text_runs"], report["counts"].get("text_unmeasured", 0)
    unstyled = any(row.get("reason") == "styles" for row in report["findings"])
    parts = [f"{failed} failed" if failed else "Nothing failed" if runs
             else "No text could be measured" + (f" (0 of {unread})" if unread else "")]
    if review:
        parts.append(f"{review} to review")
    if missed and (failed or runs):
        parts.append(f"{missed} not measured")
    if unstyled:
        parts.append("some CSS missing")
    elif not missed and "rules_not_tested" in report:
        parts.append(f"{report['rules_not_tested']} rules not tested")
    return ", ".join(parts)


def _observations(report):
    if design := report.get("design"):
        yield f"Blueprint: {design['nodes']} nodes; {design['styles']} styles. {design['scope']}"
        yield "Omissions: " + (", ".join(design["omissions"]) or "none listed")
        for adjustment in design["adjustments"]:
            yield f"Adjustment: {adjustment}"
        yield ""
        yield f"Measurements: {design['measured']}"
    counts, names = report["counts"], report.get("names", {})
    yield _headline(report)
    runs, targets, skipped = counts["text_runs"], counts["targets"], counts.get("text_skipped", 0)
    yield (f"Measured: {runs} of {runs + counts.get('text_unmeasured', 0)} text runs" + (f" ({skipped} more hidden or disabled)" if skipped else "")
           + f" and {targets} of {targets + counts.get('targets_unmeasured', 0)} targets. "
           f"Findings: {counts['FAIL']} FAIL, {counts['REVIEW']} REVIEW, {counts['UNKNOWN']} UNKNOWN.")
    yield f"Scope: {report['scope']}"
    grouped = defaultdict(lambda: defaultdict(list))
    for row in report["findings"]:
        grouped[row["rule"]][row["expected"], row["next"]].append(row)
    for rid, criteria in grouped.items():
        rule = report["rules"][rid]
        yield ""
        yield f"{rid} [{rule['level'].upper()}]"
        for (expected, next_step), rows in criteria.items():
            alike = defaultdict(list)
            for row in rows:
                alike[row["status"], row["observed"]] += row.get("places") or [row["where"]]
            for (status, observed), places in alike.items():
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
        report, code = _report(args)
        if args.json:
            # Names quote the page. JSON carries no text from it.
            report.pop("names", None)
            _write(json.dumps(report, allow_nan=False))
        else:
            lines = {"explain": _explanation, "look": _looks, "rules": _listing,
                     "audit": _ledger}.get(args.command, _observations)(report)
            _write("\n".join(map(printable, lines)))
        return code
    except (OSError, ValueError, ArithmeticError, RecursionError, yaml.YAMLError, webbrowser.Error) as exc:
        message = printable(ledger.short(" ".join(str(exc).split()), 1000))
        if args.command != "guide" and args.json:
            print(json.dumps({"error": message}))
        else:
            print(f"designverify: {message}", file=sys.stderr)
        return 2
