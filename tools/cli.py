"""Look up the rules, audit one page or rebuild it from its design."""
import argparse
from collections import Counter, defaultdict
from difflib import get_close_matches
import errno
from importlib.metadata import PackageNotFoundError, distribution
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
from rulebook import describe, model_lines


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
                    "unverified. Nothing passes without evidence for these exact files from someone other than the maker. "
                    "Start with the page alone: that measures it, writes a blank brief.yaml and says what to run next.",
        epilog="Exit 1: failed. Exit 2: unverified, or the input failed. Exit 0: every required rule has counted "
               "evidence. --start always exits 2, because a blank file verifies nothing.")
    audit.add_argument("target", metavar="PAGE.html", help="local .html/.htm path")
    audit.add_argument("--root", metavar="DIR", help=_ROOT)
    audit.add_argument("--for", dest="brief", metavar="BRIEF.yaml", help="the design's brief")
    audit.add_argument("--start", metavar="EVIDENCE.yaml",
                       help="write a new, blank evidence file and stop; the next command it prints includes any --evidence")
    audit.add_argument("--recommended", action="store_true",
                       help="with --start, add a blank record for each recommended rule too; those don't change the verdict")
    audit.add_argument("--evidence", metavar="FILE.yaml", action="append", default=[],
                       help="count this evidence file; repeat for several")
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
    compose.add_argument("target", metavar="FILE.json", help="local blueprint with title, text and destinations")
    compose.add_argument("--out", required=True, metavar="FILE.html", help="new local .html/.htm file")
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
    for command in (look, explain, check, decompose, compose):
        command.add_argument("--json", action="store_true", help="write JSON including full source records")
    for command in (catalogue, audit):
        command.add_argument("--json", action="store_true", help="write JSON including each requirement and test in full")
    args = parser.parse_args(argv)
    if args.command == "audit" and not args.brief and (args.start or args.evidence):
        audit.error("--start and --evidence need --for BRIEF.yaml")
    if args.command == "audit" and args.recommended and not args.start:
        audit.error("--recommended needs --start EVIDENCE.yaml")
    if args.command == "check" and args.steps and not args.live:
        check.error("--steps requires --live")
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


def _inspect(args, profile):
    from pagecheck import HTML_LIMIT, inspect_page

    if args.command == "check" and getattr(args, "live", False):
        import livecheck

        return livecheck.inspect_live(args.target, profile, touch=args.touch, root=args.root, steps_path=args.steps)
    if args.command in ("check", "audit"):
        if args.command == "check" and getattr(args, "pixels", False):
            return inspect_page(args.target, profile, touch=args.touch, root=args.root, pixels=True)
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
        report["implied"] = implied(context)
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


def _brief_here(decisions):
    """The brief.yaml in this folder, what to do about it, and whether it says that people use touch."""
    brief = Path.cwd() / "brief.yaml"
    if not os.path.lexists(brief):
        return brief, "", False
    state, touch = "Check that it describes this page.", False
    try:
        touch = "touch" in context_from(load_brief(brief), decisions)["input"]
    except ValueError as exc:
        state = _message(exc)
    return brief, f"{brief} was already here, so it wasn't changed. {state}", touch


def _first_step(args, page, brief, state, report, decisions, looks):
    """Write a blank brief, unless there is one, and say what to do with it."""
    written = not state
    if written:
        try:
            blank = blank_brief(decisions, looks.values(), [look["id"] for look in report["looks"]])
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


def _audit(args, page, site, profile, rules, checks, decisions, looks):
    """Select as `rules --for`, measure as `check`, then let the ledger judge the evidence."""
    from pagecheck import inspect_page

    brief = load_brief(Path(args.brief))
    selected = _selection(brief, None, rules, checks, decisions)
    active, questions = selected["rules"], selected["questions"]
    claimed = [_claimed(looks[name], {row["id"] for row in active}) for name in selected["looks"]]
    book = _selection(None, None, rules, checks, decisions)["rules"]
    ours = [name for name in (args.brief, args.start, *args.evidence) if name]
    covered = ledger.files(page, ours, site)
    contents, _ = covered.pop("contents"), covered.pop("beyond")
    current = ledger.version(covered.pop("hash"), brief, book, site and Path(os.path.relpath(site, page.parent)).as_posix())
    methods = {rid: rule["check"] for rid, rule in rules.items() if "check" in rule}
    sources = [ledger.read(path, number, rules, (*QUESTIONS, *RECOGNISED)) for number, path in enumerate(args.evidence, 1)]
    # Without the files from above the page, nothing here could count, and the advice would be to start again.
    if rooted := [source for source in sources if "root" in source["version"] and not site]:
        folder = _typed(args, Path(os.path.normpath(page.parent / rooted[0]["version"]["root"])))
        raise ValueError(f"{rooted[0]['name']} was recorded with --root, so it can't count without it. Add --root {_quoted(folder)} to this command.")
    if args.start:
        output = _file(args.start, (".yaml", ".yml"), new=True)
        blank, records = ledger.template(current, active, questions, claimed, methods, book, selected["implied"],
                                         [name for name in RECOGNISED if name not in selected["looks"]], sources,
                                         recommended=args.recommended, scripted="scripts" in covered["caveats"])
        _save(output, blank.encode("utf-8"))
        return dict(verdict="unverified", version=current, evidence=str(output), files=covered["files"],
                    not_covered=covered["not_covered"], missing=covered["missing"], **records, next=[
                        f"Someone who didn't make the design fills it in, or their coding agent with the skill: {SKILL}",
                        "It counts only for these exact files. For the verdict, or to see what is still open, run:",
                        _command("audit", args, args.brief, (*args.evidence, args.start))]), 2
    touch = "touch" in brief["context"]["input"]
    with TemporaryDirectory() as folder:
        folder = Path(folder).resolve()
        ledger.copy(contents, folder)
        measured = inspect_page(folder / covered["files"][0], profile, touch=touch, root=site and folder, looks=selected["looks"])
    if ledger.files(page, ours, site)["hash"] != current["page"]:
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
    advice, new = ledger.step(report, sources, current)
    if new is not None:
        start = _next_evidence(args.brief) if new else ""
        advice.append(_command("audit", args, args.brief, args.evidence, start))
    return report | covered | dict(version=current, implied=selected["implied"], outside=selected["outside"], next=advice,
                                   check=_command("check", args, touch=touch)), ledger.EXIT[report["verdict"]]


def _report(args):
    profile, _, _, evidence, checks, rules = build.catalog("default")
    authored = load_decisions(build.GRAPH / "decisions.yaml", rules)
    if args.command in ("look", "rules", "audit", "check"):
        looks = {look["id"]: look for look in load_looks(build.GRAPH / "looks.yaml", authored, evidence)}
    if args.command in ("look", "rules"):
        if args.command == "look":
            return _look(args.look, looks, rules, checks, evidence), 0
        report = _selection(load_brief(Path(args.brief)) if args.brief else None, args.level, rules, checks, authored)
        if args.brief:
            listed = {row["id"] for row in report["rules"]}
            report["looks"] = [_claimed(looks[name], listed) for name in report["looks"]]
        return report, 0
    decisions = owners(authored)

    def explain(rid):
        if rid in rules and rules[rid].get("status") == "retired":
            retired = rules[rid]
            return {
                "id": rid,
                "status": "retired",
                "title": retired["title"],
                "requirement": retired["rule"],
                "reason": retired["why"],
                "replaced_by": list(retired.get("replaced_by", ())),
                "url": f"{_url(rid).split('#')[0]}#retired-rules",
            }
        if rid not in decisions:
            similar = ", ".join(_similar(rid, rules, decisions))
            raise ValueError(f"unknown adopted rule {rid!r}. " + (f"Close matches: {similar}. " if similar else "")
                             + "List them all with: designverify rules")
        return describe(rules[rid], decisions[rid], evidence, checks) | dict(title=rules[rid]["title"], url=_url(rid))

    if args.command == "explain":
        return explain(args.rule), 0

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
            return _audit(args, page, site, profile, rules, checks, authored, looks)
        brief, state, args.touch = _brief_here(authored)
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
    if args.command in ("check", "audit"):
        from pagecheck import RULES

        tested = RULES
        if args.command == "check" and getattr(args, "live", False):
            import livecheck

            tested = RULES | livecheck.LIVE_RULES
        report["looks"] = [dict(id=row["look"], name=looks[row["look"]]["name"], says=row["says"]) for row in seen]
        report["verdict"] = "failed" if report["counts"]["FAIL"] else "unverified"
        report["rules_not_tested"] = len(decisions) - len(tested)
        report["unloaded"], above = _unloaded(args)
    if args.command == "audit":
        report["above"] = bool(above)
        if above:
            args.root = _typed(args, above)
        report["check"] = _command("check", args, touch=args.touch)
        return report | _first_step(args, page, brief, state, report, authored, looks), ledger.EXIT[report["verdict"]]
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
    if rule.get("status") == "retired":
        yield f"{rule['id']} [RETIRED]"
        yield f"Title: {rule['title']}"
        yield f"Former requirement: {rule['requirement']}"
        yield f"Reason retired: {rule['reason']}"
        if rule.get("replaced_by"):
            yield f"Replaced by: {', '.join(rule['replaced_by'])}"
        yield f"Details: {rule['url']}"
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
        for rid, alike in found.items():
            yield f"  {rid} [{report['rules'][rid]['level'].upper()}]: {report['rules'][rid]['title']}"
            seen = list(ledger.seen(alike, names))
            yield from seen[:_FEW]
            if len(seen) > _FEW:
                yield f"    and {len(seen) - _FEW} more like this"
            if kind == "failed":
                yield from (f"    Fix: {text}" for text in dict.fromkeys(row["next"] for row in alike))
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


def _ledger(report):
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
            yield (f"Utility preset '{utility['preset']}': scale ratio {utility['scale_ratio_achieved']}×, "
                   f"min contrast {utility['min_contrast_ratio']}:1, "
                   f"centroid offset {utility['horizontal_centroid_offset']} (ungraded)")
        yield ""
        yield f"Measurements: {design['measured']}"
    counts, names = report["counts"], report.get("names", {})
    yield _headline(report)
    runs, targets, skipped = counts["text_runs"], counts["targets"], counts.get("text_skipped", 0)
    yield (f"Measured: {runs} of {runs + counts.get('text_unmeasured', 0)} text runs" + (f" ({skipped} more hidden or disabled)" if skipped else "")
           + f" and {targets} of {targets + counts.get('targets_unmeasured', 0)} targets.")
    yield f"Scope: {report['scope']}"
    yield from report.get("unloaded", ())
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
            # Names quote the page, and advice is for people. JSON carries neither.
            _write(json.dumps({key: value for key, value in report.items()
                               if key not in ("names", "next", "check", "unloaded", "above")}, allow_nan=False))
        else:
            lines = {"explain": _explanation, "look": _looks, "rules": _listing,
                     "audit": _ledger}.get(args.command, _observations)(report)
            _write("\n".join(map(printable, lines)))
        return code
    except (OSError, ValueError, ArithmeticError, RecursionError, yaml.YAMLError, webbrowser.Error) as exc:
        message = printable(_message(exc))
        if args.command != "guide" and args.json:
            print(json.dumps({"error": message}))
        else:
            print(f"designverify: {message}", file=sys.stderr)
        return 2
