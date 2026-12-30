"""Look up the rules, audit one page or rebuild it from its design."""
import argparse
from collections import Counter, defaultdict
from difflib import get_close_matches
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, distribution
from itertools import chain, count
import json
import os
from pathlib import Path
import re
import shlex
from tempfile import TemporaryDirectory
from urllib.parse import quote
import webbrowser

import catalog as catalog_mod
from decisions import QUESTIONS, blank_brief, context_from, implied, load_brief, look_switch, scope_label, select
import intent
import ledger
import livecheck
import measurement
import pagecheck
import presets
from profile_checks import targets as profile_targets
from rulebook import automated_by, describe, intent_guidance, proof_ceiling, verification_calculus


# The looks that lookcheck.js names without a claim. For the rest a wrong guess would only add work.
RECOGNISED = ("glass", "monochrome", "dark", "soft")
WHERE = ("Each finding names an element by its tag, its ID or first class, and how its text begins. With --json, `where` "
         "is its CSS selector instead. A text finding adds ` [childNodes[N]]` for the text node: drop that suffix to get "
         "the selector. `document` and the 320 px viewport stand for the whole page.")
_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]+:", re.I)
SKILL = "https://github.com/OpsiClear-Web/DesignVerify/blob/main/skills/designverify/SKILL.md"
_ROOT = "the site's folder, if the page uses files from above its own folder; links that start with / begin there"
_ONLY_SECTIONS = ("failed", "unverified", "open", "outside", "not_counted")


def _pkg_version():
    return catalog_mod.package_version()


def _rule_fields(rid, rule, decision=None, *, sets=None):
    sets = sets or livecheck.automation_sets()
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
        fields["intent_guidance"] = intent_guidance(rule, decision)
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


def _guide(name, no_open):
    page = catalog_mod.ROOT / f"{name or 'index'}.html"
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
    try:
        return pagecheck.local_path(Path(name), suffixes, new=new)
    except (OSError, ValueError) as exc:
        if new:
            try:
                pagecheck.local_path(Path(name), suffixes)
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


def _measure(args, target, profile, *, touch, root, looks, steps):
    options = dict(touch=touch, root=root, looks=looks)
    ax = getattr(args, "ax", False)
    if args.live:
        report = livecheck.inspect_live(target, profile, **options, steps=steps)
    else:
        if args.pixels:
            options["pixels"] = True
        if ax:
            options["ax"] = True
        if getattr(args, "assets", None):
            options["assets"] = args.assets
        if getattr(args, "_asset_plan", None) is not None:
            options["_asset_plan"] = args._asset_plan
        if getattr(args, "report", None) and not getattr(args, "start", None):
            options["screenshot"] = True
        report = pagecheck.inspect_page(target, profile, **options)
    report["settings"] = measurement.settings(live=args.live, touch=touch, pixels=args.pixels, ax=ax, steps=steps,
                                              asset_digest=report.get("asset_digest"))
    return report


def _inspect(args, profile, *, looks=()):
    if args.command in ("check", "audit"):
        steps = livecheck.load_steps(args.steps) if args.steps is not None else ()
        return _measure(args, args.target, profile, touch=args.touch, root=args.root, looks=looks, steps=steps)

    if args.command == "decompose":
        output = _file(args.out, (".json",), new=True)
        report = pagecheck.inspect_page(args.target, profile, touch=args.touch, decompose=True, root=args.root)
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
        if len(data) > pagecheck.HTML_LIMIT:
            raise ValueError("Generated HTML exceeds the 4 MiB inspection limit. No page written.")
        _save(output, data)
        try:
            report = pagecheck.inspect_page(output, profile, touch=args.touch)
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
    sets = livecheck.automation_sets()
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
                if axiom is not None and (meta["axiom"] is not None if axiom == "none" else meta["axiom"] != axiom):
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
    sets = livecheck.automation_sets()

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
    claim = look_switch(look) if look["set_by"] else f"look: [{', '.join([*context.get('look', []), look['id']])}]"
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
        project = "" if catalog_mod.ROOT in (here, *here.parents) else f"--project {_quoted(str(catalog_mod.ROOT))} "
        return f"uv run {project}{plain}"
    url, git = origin.get("url", ""), origin.get("vcs_info", {})
    # uv masks a password in an address, so that address no longer works.
    if not url or re.match(r"https?://[^/]*@", url):
        return plain
    revision = f"@{git['requested_revision']}" if "requested_revision" in git else ""
    return f"uvx --from {_quoted(f'git+{url}{revision}' if git else url)} {plain}"


def _command(verb, args, brief="", evidence=(), start="", touch=False):
    """A whole command for this page, ready to copy."""
    given = [args.target]
    if args.root:
        given.extend(("--root", args.root))
    if args.live:
        given.append("--live")
        if args.steps:
            given.extend(("--steps", args.steps))
    if args.pixels:
        given.append("--pixels")
    if getattr(args, "diagnose", False):
        given.append("--diagnose")
    if verb == "check":
        if touch:
            given.append("--touch")
        if getattr(args, "ax", False):
            given.append("--ax")
    elif brief:
        given.extend(("--for", brief))
        for name in evidence:
            given.extend(("--evidence", name))
        if start:
            given.extend(("--start", start))
    elif args.step0_brief:
        given.extend(("--brief", args.step0_brief))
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
    path = args.step0_brief or brief.name
    if written:
        try:
            blank = blank_brief(decisions, looks.values(), [look["id"] for look in report["looks"]], rules=rules)
            _save(_file(brief, (".yaml", ".yml"), new=True), blank.encode("utf-8"))
        except ValueError:
            args.target, args.root = str(page), args.root and os.path.abspath(args.root)
            args.steps = args.steps and os.path.abspath(args.steps)
            advice = ("Choose a writable --brief path" if args.step0_brief else "Go to a folder where you can create files")
            return dict(brief=None, written=False, next=[f"Couldn't write {path} here. {advice}, then run:", _command("audit", args)])
        state = f"Wrote {brief}, which asks what this page is for. Fill it in."
    fix = f"If you are going to fix {'what that shows' if report['above'] else 'what failed'}, do it first: a changed page needs new evidence."
    return dict(brief=str(brief), written=written, next=[
        state, *([fix] if report["above"] or report["verdict"] == "failed" else []), "When that is done, run:",
        _command("audit", args, path, start=_next_evidence(path))])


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
        decision, reason = ledger.assessment(row)
        hint = f"{row['status']} at {place}: {ledger.short(row['observed'], 160)}"
        hints[rid].append(f"{hint} ({decision}; preserve: {reason})" if reason else hint)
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


def _apply_baseline(args, report):
    if name := getattr(args, "baseline", None):
        import ci_report

        baseline = json.loads(_file(name, (".json",)).read_text(encoding="utf-8"))
        if isinstance(baseline, dict) and measurement.asset_digest(report) != measurement.asset_digest(baseline):
            raise ValueError("The baseline and this check used different --asset inputs. Repeat the same explicit grants.")
        ci_report.apply_baseline(report, baseline)
        if "findings" in report:
            filtered = ["findings", "counts.FAIL", "counts.REVIEW", "counts.UNKNOWN"]
            if args.command == "check":
                filtered.append("exit_code")
        else:
            filtered = ["rules", "outside_failures"]
        report["baseline"]["filtered"] = filtered


def _label_findings(findings, names):
    for finding in findings:
        where = finding["where"]
        finding["where_label"] = names.get(where, where.partition(" [childNodes[")[0])


def _audit_filter(report, *, summary=False, only=None):
    """Return a compact summary or requested subset of sections for `audit --for`."""
    base_keys = ("verdict", "counts", "version", "measured", "files", "not_covered", "missing",
                 "caveats", "looks", "sources", "implied", "outside", "next", "limit", "scope",
                 "check", "next_action", "names", "baseline", "measurement", "rules_not_tested", "diagnosis")
    if not summary and not only:
        return report
    filtered = {key: report[key] for key in base_keys if key in report}
    sections = [part.strip() for part in only.split(",") if part.strip()] if only else []
    if sections:
        filtered["only"] = sections
        for section in sections:
            if section in ("failed", "unverified"):
                filtered[section] = [row for row in report["rules"] if row["status"] == section]
            elif section == "open":
                filtered["open"] = [row for row in report["questions"] if row["absent"] is None]
            elif section == "outside":
                filtered["outside"] = report["outside_failures"]
            elif section == "not_counted":
                filtered["not_counted"] = report["not_counted"]
    if summary:
        filtered["summary"] = True
        source = filtered if sections else report
        keys = (key for key in ("failed", "unverified", "outside") if key in sections) if sections else ("rules", "outside_failures")
        filtered["dispositions"] = Counter(
            intent.disposition(finding)
            for key in keys for rule in source[key] if rule["status"] in ("failed", "unverified")
            for finding in rule["findings"]
        )
    return filtered


def _audit_inputs(args):
    """Bind both diagnosis captures to the same brief and exact versioned steps."""
    brief = load_brief(Path(args.brief))
    if args.steps is None:
        return brief, (), None
    data = _file(args.steps, (".yaml", ".yml")).read_bytes()
    return brief, livecheck.parse_steps(data), sha256(data).hexdigest()


def _audit(args, page, site, catalog, decisions, looks, *, diagnose_fn=None, inputs=None):
    """Select as `rules --for`, measure as `check`, then let the ledger judge the evidence."""
    profile, _, _, _, checks, rules = catalog
    brief, steps, steps_hash = inputs or _audit_inputs(args)
    selected = _selection(brief, None, rules, checks, decisions)
    active, questions = selected["rules"], selected["questions"]
    claimed = []
    if selected["looks"]:
        listed = {row["id"] for row in active}
        claimed = [_claimed(looks[name], listed) for name in selected["looks"]]
    book = _selection(None, None, rules, checks, decisions)["rules"]
    evidence_paths = [*args.evidence, *_evidence_from_dir(args.evidence_dir)]
    ours = [name for name in (args.brief, args.start, args.steps, *evidence_paths) if name]
    covered = ledger.files(page, ours, site)
    contents = covered.pop("contents")
    covered.pop("beyond")
    current = ledger.version(
        covered.pop("hash"), brief, book,
        site and Path(os.path.relpath(site, page.parent)).as_posix(),
        profile=profile, mode="live" if args.live else "pixels" if args.pixels else None, steps=steps_hash,
    )
    methods = {rid: rule["check"] for rid, rule in rules.items() if "check" in rule}
    sources = [ledger.read(path, number, rules, (*QUESTIONS, *RECOGNISED)) for number, path in enumerate(evidence_paths, 1)]
    wording = chain(QUESTIONS.values(), (rule[key] for rule in rules.values() for key in ("title", "rule", "metric", "why") if key in rule),
                    (decision[key] for decision in decisions for key in ("intent", "symptom", "remedy")),
                    (look[key] for look in looks.values() for key in ("means", "beware")))
    if args.validate_evidence:
        return _validate_evidence(active, questions, claimed, book, wording, current, sources, methods, covered)
    # Without the files from above the page, nothing here could count, and the advice would be to start again.
    if rooted := [source for source in sources if "root" in source["version"] and not site]:
        folder = _typed(args, Path(os.path.normpath(page.parent / rooted[0]["version"]["root"])))
        raise ValueError(f"{rooted[0]['name']} was recorded with --root, so it can't count without it. Add --root {_quoted(folder)} to this command.")
    touch = "touch" in brief["context"]["input"]
    if not args.start or args.with_check:
        with TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            ledger.copy(contents, folder)
            measured = _measure(args, folder / covered["files"][0], profile, touch=touch,
                                root=site and folder, looks=selected["looks"], steps=steps)
        if ledger.files(page, ours, site)["hash"] != current["page"]:
            raise ValueError("The page or a file it loads changed while it was being checked. Run the audit again.")
        measured["measurement"] = measurement.summarize(measured)
        measured["rules_not_tested"] = len(book) - len(pagecheck.sampled_rules(measured))
    if args.start:
        output = _file(args.start, (".yaml", ".yml"), new=True)
        blank, records = ledger.template(
            current, active, questions, claimed, methods, book, selected["implied"],
            [name for name in RECOGNISED if name not in selected["looks"]], sources,
            recommended=args.recommended, scripted="scripts" in covered["caveats"],
            compact=args.compact, blind=args.blind, check_hints=_build_check_hints(measured) if args.with_check else None,
        )
        _save(output, blank.encode("utf-8"))
        command = _command("audit", args, args.brief, (*evidence_paths, args.start))
        report = dict(verdict="unverified", version=current, evidence=str(output), files=covered["files"],
                      not_covered=covered["not_covered"], missing=covered["missing"], **records,
                      user_test_must=[row["id"] for row in active if row["level"] == "must" and methods[row["id"]] == "user-test"],
                      next=[f"Someone who didn't make the design fills it in, or their coding agent with the skill: {SKILL}",
                            "It counts only for these exact files. For the verdict, or to see what is still open, run:", command])
        if args.with_check:
            report.update(measurement=measured["measurement"], rules_not_tested=measured["rules_not_tested"])
        if args.include_names:
            report["next_action"] = dict(command=command.strip(), suggested_root=None, unloaded=[])
        return report, 2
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
    full_report = report | covered
    full_report.update(version=current, implied=selected["implied"], outside=selected["outside"], next=advice,
                       check=_command("check", args, touch=touch), measurement=measured["measurement"],
                       rules_not_tested=measured["rules_not_tested"])
    if getattr(args, "diagnose", False) and diagnose_fn is not None:
        full_report["diagnosis"] = diagnose_fn(catalog, decisions, looks, measured, brief=brief, audit_report=report)
    # Filter the presentation only. The verdict, next step and diagnosis use the full ledger.
    _apply_baseline(args, full_report)
    if args.include_names:
        command = advice[-1] if new is not None else full_report["check"]
        full_report["next_action"] = dict(command=command.strip(), suggested_root=None, unloaded=[])
        for rule in chain(full_report["rules"], full_report["outside_failures"]):
            _label_findings(rule["findings"], full_report["names"])
    filtered = _audit_filter(full_report, summary=args.summary, only=args.only)
    if measured.get("_screenshot"):
        filtered["_screenshot"] = measured["_screenshot"]
    return filtered, ledger.EXIT[report["verdict"]]


def _report(args, *, diagnose_fn=None, bundle=None, audit_inputs=None):
    """Run a core command, optionally reusing a validated default catalogue bundle."""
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

    if args.command == "evidence":
        target = _file(args.file, (".yaml", ".yml"))
        rules = (bundle["catalog"] if bundle is not None else catalog_mod.catalog("default"))[-1]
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

    if bundle is None:
        bundle = catalog_mod.load_bundle("default")
    catalog = bundle["catalog"]
    profile, _, _, evidence, checks, rules = catalog
    authored, decisions, looks = bundle["decisions"], bundle["by_rule"], bundle["looks"]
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

    sets = livecheck.automation_sets()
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

    status, detail = profile_targets(profile)
    if status != "PASS":
        raise ValueError(f"invalid default target settings: {detail}")
    if args.command == "audit":
        if _ADDRESS.match(args.target):
            raise ValueError("Evidence must be tied to exact files. Give the path of a saved HTML file, not an address. "
                             "To measure an address, use `check`.")
        page = _file(args.target, (".html", ".htm"))
        site = _site(args.root, page)
        if args.brief:
            return _audit(args, page, site, catalog, authored, looks, diagnose_fn=diagnose_fn, inputs=audit_inputs)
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
    report["verdict"] = "failed" if report["counts"]["FAIL"] else "unverified"
    report["rules_not_tested"] = len(decisions) - len(pagecheck.sampled_rules(report))
    if args.command not in ("check", "audit"):
        return report, _check_exit(report["counts"])

    report["measurement"] = measurement.summarize(report)
    report["looks"] = [dict(id=row["look"], name=looks[row["look"]]["name"], says=row["says"]) for row in seen]
    report["unloaded"], above = _unloaded(args)
    if getattr(args, "diagnose", False) and diagnose_fn is not None:
        report["diagnosis"] = diagnose_fn(catalog, authored, looks, report)
    _apply_baseline(args, report)
    if args.command == "audit":
        report["above"] = bool(above)
        if above:
            args.root = _typed(args, above)
        report["check"] = _command("check", args, touch=args.touch)
        report.update(_first_step(args, page, brief, state, report, authored, looks, rules=rules))
    if args.include_names:
        _label_findings(report["findings"], report.get("names", {}))
        if "asset_digest" in report:
            report["next_action"] = dict(command=None, note="Repeat the original check with the same explicit --asset URLs.")
        else:
            command = report["next"][-1] if args.command == "audit" else _command("check", args, touch=args.touch)
            report["next_action"] = dict(command=command.strip(), suggested_root=_typed(args, above) if above else None,
                                         unloaded=report["unloaded"])
    return report, ledger.EXIT[report["verdict"]] if args.command == "audit" else _check_exit(report["counts"])
