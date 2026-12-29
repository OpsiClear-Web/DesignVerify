import builtins
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import io
from io import StringIO
import json
import os
from pathlib import Path
import re
import shlex
from tempfile import TemporaryDirectory
from threading import current_thread, main_thread
from time import monotonic
import unittest
from unittest.mock import patch

import yaml

import catalog
import cli
import cli_ops
import ledger
import pagecheck
from test_browser import one_chrome, printed, share_catalogue, started_without_uv


BRIEF = dict(platform="desktop", product="form", density="regular", input=["mouse", "keyboard"],
             audience="professional", theme="light", features=["sensitive"])
PAGE = """<!doctype html><html lang="en"><title>Refills</title><base href="./">
<link rel="stylesheet" href="look/site.css?v=1"><img srcset="a.svg 1x, b.svg 2x">
<script type="module" src="app.js"></script><a href="other.html">Other</a>
<link rel="stylesheet" href="https://cdn.example.org/x.css"><p>Refill requests</p>"""
FILES = {"look/site.css": '/* \0 */ @import "more.css"; body{background:url(../paper.svg)}', "look/more.css": "p{color:#111}",
         "paper.svg": "<svg/>", "a.svg": "<svg/>", "b.svg": "<svg/>", "app.js": 'import {go} from "./go.js"; go()',
         "go.js": "export const go = () => fetch('queue.json')", "queue.json": "[]", "other.html": "<p>Other</p>"}
# Ways a page can load b.css that a plain search for its name would miss.
DISGUISES = (
    '<LINK REL="Alternate StyleSheet" HREF=b.css>', '<link rel="stylesheet" href="b&#46;css">',
    '<link rel="stylesheet" href="look\\../b%2Ecss?v=2">', "<!--><link rel=stylesheet href=b.css><!-- -->",
    "<style>@import/**/'b.css';</style>", r"<style>@import u\72l(b.css);</style>",
    "<iframe srcdoc='<link rel=stylesheet href=b.css>'></iframe>", '<base href="look/"><link rel="icon" href="../b.css">',
    '<meta http-equiv="refresh" content="0; URL=b.css">', "<button onclick=\"load('./b.css')\">Load</button>",
    '<!-- \0 --><link rel="stylesheet" href="b.css">', '<![CDATA[><link rel="stylesheet" href="b.css">',
    '<noscript><!--</noscript><link rel="stylesheet" href="b.css"><!-- -->', r"<style>@import u\rl(b.css);</style>",
    '<template><base href="look/"></template><link rel="stylesheet" href="b.css">',
    '<template><base href="x/"></template><base href="look/"><link rel="stylesheet" href="../b.css">',
    """<!--<a href="--><script>load('b.css')</script><!--"-->""", f"<script>load('b.css?{'v' * 300}')</script>",
    "<p style=\"background:image-set('b.css' 1x)\">", "<iframe srcdoc='<base href=\"look/\"><link rel=stylesheet href=../b.css>'>",
)
ODD_NAMES = ("b$1.css", "b (1).css")
# Ways a page can name something outside its own folder. {up} is a real file beside that folder.
OUTSIDE = (
    "////h.example/s/x.png", "//h.example/s/x.png", r"\\h.example\s\x.png", r"\\\\h.example\s\x.png", r"/\h.example\s/x.png",
    "file://h.example/s/x.png", "file:////h.example/s/x.png", "%2F%2Fh.example/s/x.png", "/%5Ch.example%5Cs%5Cx.png",
    "%5C%5Ch.example%5Cs%5Cx.png", "//?/UNC/h.example/s/x.png", "//./pipe/x.png", "C:/x.png", r"c:\x.png", "file:///C:/x.png",
    "/x.png", "../{up}", r"..\{up}", "look/../../{up}", "%2e%2e/{up}", "..%2F{up}", "..%5C{up}", "file:///{up}",
    "nul", "con.png", "look/nul.css", "aux", "x.png:stream", "x\0.png",
)
# The same for a page one folder down, with --root naming the folder above it.
ABOVE = ("../../{up}", r"..\..\{up}", "look/../../../{up}", "%2e%2e/%2e%2e/{up}", "..%2F..%2F{up}", "..%5C..%5C{up}", "/../{up}", r"\..\{up}",
         "/%2e%2e/{up}", "/..%2F{up}", "/..%5C{up}", "/./../{up}", "/C:/x.png", "/file:///{up}", "/https://h.example/x.png", "/nul", "/")


def linked_path(link, target, *, junction=False):
    """Use a symlink when permitted; keep the ledger's explicit Windows junction case."""
    directory = target.is_dir()
    if os.name != "nt" or not junction:
        try:
            link.symlink_to(target, target_is_directory=directory)
            return link
        except OSError as error:
            if os.name != "nt" or error.winerror != 1314:  # ERROR_PRIVILEGE_NOT_HELD
                raise

    # A junction can only name a directory. Reach a file through its linked parent.
    import _winapi
    alias = link if directory else link.with_suffix("")
    _winapi.CreateJunction(str(target if directory else target.parent), str(alias))
    return alias if directory else alias / target.name


def flat(text):
    """The words of a file or of its comments, without the marks and line breaks between them."""
    return " ".join(re.sub(r"(?m)^ *#", " ", text).split())


def spell(number):
    """Give each row its own wording: numbers alone don't distinguish two observations."""
    return "case " + "".join(chr(ord("a") + int(digit)) for digit in f"{number:03}")


class LedgerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        share_catalogue(cls)
        cls.profile = catalog.catalog("default")[0]

    def setUp(self):
        started_without_uv(self)
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.page, self.brief, self.findings = self.folder / "page.html", self.folder / "brief.yaml", []
        self.page.write_text(PAGE, encoding="utf-8")
        for name, text in FILES.items():
            path = self.folder / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.write(self.brief, dict(context=BRIEF))
        self.touch, self.claimed, self.looks, self.tried, self.names, self.root, self.given = None, None, [], {}, {}, None, None

        def inspect(page, profile, *, touch=False, root=None, looks=()):
            self.touch, self.claimed = touch, looks
            # What Chrome could load: the files in a folder that holds nothing but the hashed bytes.
            top = root or page.parent
            self.given = (page.relative_to(top).as_posix(), root and sorted(path.relative_to(top).as_posix() for path in top.rglob("*.*")))
            return dict(findings=self.findings, looks=self.looks, names=self.names, scope="Static page",
                        counts=dict(text_runs=3, targets=0, looks=self.tried))

        mocked = patch("pagecheck.inspect_page", inspect)
        mocked.start()
        self.addCleanup(mocked.stop)

    def write(self, path, document):
        path.write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return path

    def audit(self, *args, expected):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = cli.main(["audit", str(self.page), *(["--root", str(self.root)] if self.root else []), "--for", str(self.brief), *map(str, args)])
        self.assertEqual(code, expected, output.getvalue()[:2000] + errors.getvalue())
        return output.getvalue() + errors.getvalue()

    def report(self, *sources, expected):
        args = [part for source in sources for part in ("--evidence", source)]
        return json.loads(self.audit(*args, "--json", expected=expected))

    def evidence(self):
        """Fill in a started file so that every required rule counts."""
        path = self.folder / "blank.yaml"
        path.unlink(missing_ok=True)
        self.audit("--start", path, expected=2)
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        document.update(made_by="refill team", checked_by="agent-b")
        for number, record in enumerate(document["records"]):
            record.update(result="pass", where="page", observed=f"Saw {spell(number)}.", method="Walked through it")
            if "people" in record:
                record["people"] = 3
        questions = json.loads(self.audit("--json", expected=2))["questions"]
        document["absent"] = {row["name"]: f"Looked for {spell(number)}." for number, row in enumerate(questions)}
        return document

    def status(self, report, rid):
        return next(row for row in report["rules"] if row["id"] == rid)

    def record(self, document, rid):
        return next(row for row in document["records"] if row["rule"] == rid)

    def test_only_a_counted_pass_on_every_must_verifies_and_any_failed_must_fails(self):
        expected = {("must", "missing"): "unverified", ("must", "invalid"): "unverified",
                    ("must", "passed"): "verified", ("must", "failed"): "failed"}
        for evidence in ("missing", "invalid", "passed", "failed"):
            self.assertIs(ledger.sufficient(evidence), evidence == "passed")
            self.assertEqual(ledger.verdict([("must", evidence)]), expected["must", evidence])
            self.assertEqual(ledger.verdict([("must", "passed"), ("should", evidence)]), "verified")
            self.assertEqual(ledger.verdict([("must", "passed"), ("must", evidence)]), expected["must", evidence])
            self.assertEqual(ledger.verdict([("must", "failed"), ("must", evidence)]), "failed")
        self.assertEqual(ledger.verdict([("must", "passed")], blocked=True), "unverified")
        self.assertEqual(ledger.verdict([]), "unverified")

    def test_start_writes_a_blank_file_once_and_it_verifies_nothing(self):
        path = self.folder / "evidence.yaml"
        self.audit("--start", path, expected=2)
        written = path.read_bytes()
        self.assertIn("already exists", self.audit("--start", path, expected=2))
        self.assertEqual(path.read_bytes(), written)
        document = yaml.safe_load(written)
        report = self.report(path, expected=2)
        self.assertEqual(document["version"], report["version"])
        self.assertEqual([row["rule"] for row in document["records"]],
                         [row["id"] for row in report["rules"] if row["level"] == "must"])
        self.assertEqual({row["evidence"] for row in report["rules"]}, {"missing"})
        self.assertEqual(report["not_counted"], [])

    def test_a_blank_file_says_what_passes_and_what_the_brief_switched_on(self):
        path = self.folder / "evidence.yaml"
        self.audit("--start", path, expected=2)
        text = path.read_text(encoding="utf-8")
        rules = {row["id"]: row for row in self.report(path, expected=2)["rules"]}
        for record in yaml.safe_load(text)["records"]:
            rule = rules[record["rule"]]
            self.assertIn(f"To pass: {flat(rule['requirement'])} {flat(rule['test'])} - rule: {rule['id']} result:", flat(text))
        # The brief never mentions editing. `product: form` switched it on, so nobody is asked about it.
        self.assertNotIn("editing", yaml.safe_load(text)["absent"])
        self.assertRegex(flat(text), r"editing, by `product: form`: Do people type.* Its rules: [^:]*\bstate-unsaved-work\b")
        self.assertIn("Switched on by the brief: forms, editing (product: form)\n", self.audit(expected=2))

    def test_a_file_can_start_with_the_recommended_rules_too(self):
        self.write(self.brief, dict(context=BRIEF | dict(look=["minimal"])))
        levels = {row["id"]: row["level"] for row in self.report(expected=2)["rules"]}
        required = sum(level == "must" for level in levels.values())

        def start(name, *args):
            text = self.audit("--start", self.folder / name, *args, expected=2)
            written = (self.folder / name).read_text(encoding="utf-8")
            return text, flat(written), [row["rule"] for row in yaml.safe_load(written)["records"]]

        text, written, refs = start("short.yaml")
        left = len(levels) - len(refs)
        self.assertEqual([rid for rid in refs if levels[rid] == "should"], ["space-minimal-account"])
        self.assertIn(f"\nIt leaves out {left} recommended rules, which don't change the verdict.", text)
        self.assertIn(f"The {left} recommended rules that aren't here", written)
        text, written, refs = start("full.yaml", "--recommended")
        self.assertEqual(sorted(refs), sorted(levels))
        self.assertEqual([levels[rid] for rid in refs[:required]], ["must"] * required)
        self.assertIn(f"{required} required rules to check, plus 1 for the looks you claim and {left} recommended.", text)
        self.assertNotIn("leaves out", text)
        self.assertNotIn("aren't here", written)
        # One that was answered earlier isn't asked for twice.
        old = self.write(self.folder / "old.yaml", dict(checked_by="ben", records=[dict(rule="type-line-height", result="pass", observed="Set to 1.5")]))
        text, _, refs = start("again.yaml", "--recommended", "--evidence", old)
        self.assertEqual(sorted(refs), sorted(levels))
        self.assertIn(f"plus 1 for the looks you claim, 1 checked before and {left - 1} recommended.", text)

    def test_only_a_page_with_scripts_gets_advice_about_them(self):
        for name, page, wanted in (("with.yaml", PAGE, True), ("without.yaml", "<!doctype html><p>Refills", False)):
            self.page.write_text(page, encoding="utf-8")
            self.audit("--start", self.folder / name, expected=2)
            self.assertEqual(ledger.SCRIPTED in flat((self.folder / name).read_text(encoding="utf-8")), wanted)

    def test_a_new_file_shows_every_earlier_answer_and_counts_none_of_them(self):
        document, old, new = self.evidence(), self.folder / "old.yaml", self.folder / "new.yaml"
        self.record(document, "state-orientation").update(result="fail", where="h1", observed="Reads: “Queue” # twice\nrecords: []\x1b")
        self.record(document, "time-flashing")["result"] = "not-applicable"
        self.record(document, "state-forms").update(result=None, observed="The date field is untried")
        document["records"].append(dict(rule="type-line-height", result="pass", where="main", observed="Set to 1.5", method="Read the CSS"))
        self.write(old, document)
        self.page.write_text(PAGE + "<p>Fixed</p>", encoding="utf-8")
        text = self.audit("--evidence", old, "--start", new, expected=2)
        self.assertIn("required rules to check, plus 1 checked before.", text)
        self.assertIn("An earlier pass doesn't count until someone checks it again.", text)
        blank = yaml.safe_load(new.read_text(encoding="utf-8"))
        self.assertEqual({value for row in blank["records"] for key, value in row.items() if key != "rule"}, {None, ""})
        self.assertEqual({*blank["absent"].values(), blank["made_by"], blank["checked_by"]}, {""})
        self.assertEqual([blank["records"][n]["rule"] for n in (0, -1)], ["state-orientation", "type-line-height"])
        words, holds = flat(new.read_text(encoding="utf-8")), "Check that it still holds."
        for said in ("a failure at h1: Reads: “Queue” # twice records: [] Method: Walked through it Check whether it is fixed. - rule: state-orientation",
                     f"a note without a result at page: The date field is untried Method: Walked through it {holds} - rule: state-forms",
                     f"a pass at main: Set to 1.5 Method: Read the CSS {holds} - rule: type-line-height"):
            self.assertIn(f"On an earlier version, agent-b recorded {said}", words)
        self.assertRegex(words, rf"agent-b recorded not-applicable at page: Saw case \w+\. Method: Walked through it {holds} - rule: time-flashing")
        self.assertIn(f"On an earlier version, agent-b wrote: {document['absent']['graph']} {holds} graph:", words)
        report = self.report(old, new, expected=1)
        self.assertEqual([report["counts"]["must"][key] for key in ("failed", "verified", "not applicable")], [1, 0, 0])

    def test_after_a_later_yes_a_second_file_starts_with_the_new_rules(self):
        path = self.write(self.folder / "e.yaml", self.evidence())
        version = yaml.safe_load(path.read_text(encoding="utf-8"))["version"]
        # The other file settled this one, so it is no longer something to check first.
        old = self.write(self.folder / "old.yaml", dict(version=version | dict(page="older"), made_by="refill team", checked_by="ben", records=[
            dict(rule="state-forms", result="fail", where="form", observed="No field has a label")]))
        self.write(self.brief, dict(context=BRIEF | dict(features=["sensitive", "overlay", "drag"])))
        text = self.audit("--evidence", old, "--evidence", path, expected=2)
        self.assertRegex(text, r"\nNext: [2-9] required rules have no record yet\. Start another file")
        self.assertEqual(printed(text)[-4:], ["--evidence", str(path), "--start", str(self.folder / "evidence.yaml")])
        with redirect_stdout(StringIO()) as output:
            cli.main(printed(text)[1:])
        second = self.folder / "evidence.yaml"
        document = yaml.safe_load(second.read_text(encoding="utf-8"))
        done = {row["rule"] for row in yaml.safe_load(path.read_text(encoding="utf-8"))["records"]}
        new = [row for row in document["records"] if row["rule"] not in done]
        self.assertEqual(document["records"][:len(new)], new)
        self.assertIn(f"already answered for this version comes last ({len(done)})", output.getvalue())
        document.update(made_by="refill team", checked_by="agent-b")
        for number, record in enumerate(new):
            record.update(result="pass", where="dialog", observed=f"Opened {spell(number)}.", method="Tried it")
        self.report(old, path, self.write(second, document), expected=0)

    def test_a_new_brief_does_not_ask_whether_a_failure_is_fixed(self):
        version = self.report(expected=2)["version"]
        old = self.write(self.folder / "old.yaml", dict(version=version | dict(brief="older"), made_by="refill team", checked_by="ben", records=[
            dict(rule="state-forms", result="fail", where="form", observed="No field has a label")]))
        self.audit("--evidence", old, "--start", self.folder / "new.yaml", expected=2)
        text = flat((self.folder / "new.yaml").read_text(encoding="utf-8"))
        # The page is the same, so it can't be.
        self.assertIn("On an earlier version, ben recorded a failure at form: No field has a label - rule: state-forms", text)

    def test_where_two_checkers_disagree_the_rule_comes_first_and_only_once(self):
        document = self.evidence()
        good = self.write(self.folder / "good.yaml", document)
        bad = self.write(self.folder / "bad.yaml", dict(version=document["version"], made_by="refill team", checked_by="ben", records=[
            dict(rule="state-forms", result="fail", where="form", observed="No field has a label")]))
        self.audit("--evidence", good, "--evidence", bad, "--start", self.folder / "new.yaml", expected=2)
        rows = [row["rule"] for row in yaml.safe_load((self.folder / "new.yaml").read_text(encoding="utf-8"))["records"]]
        self.assertEqual((rows[0], len(rows)), ("state-forms", len(set(rows))))

    def test_a_new_file_never_says_to_skip_what_only_the_maker_checked(self):
        path = self.write(self.folder / "e.yaml", self.evidence() | dict(checked_by="Refill team"))
        self.assertIn("An earlier pass doesn't count", self.audit("--evidence", path, "--start", self.folder / "new.yaml", expected=2))
        text = (self.folder / "new.yaml").read_text(encoding="utf-8")
        self.assertNotIn("Already answered", text)
        self.assertIn(f"On this version, Refill team recorded a pass at page: Saw {spell(0)}. Method: Walked through it Check that it still holds.", flat(text))

    def test_a_reason_goes_between_quotes_and_a_slip_names_its_line(self):
        path = self.folder / "typed.yaml"
        self.audit("--start", path, expected=2)
        blank = path.read_text(encoding="utf-8").replace('\nmade_by: ""', '\nmade_by: "ana"').replace('\nchecked_by: ""', '\nchecked_by: "ben"')
        line = blank[:blank.index("\n  graph:")].count("\n") + 2
        typed = "Read page.html: it's one form # no diagram"
        path.write_text(blank.replace('graph: ""', f'graph: "{typed}"'), encoding="utf-8")
        self.assertIn(typed, [row["absent"] for row in self.report(path, expected=2)["questions"]])
        for slip, said in ((typed, "mapping values are not allowed here"), ("One form # no diagram", "`graph` is cut off at the #"),
                           ('"The "map" link leads elsewhere"', "expected <block end>"), (r'"Nothing in C:\maps"', "unknown escape character")):
            with self.subTest(slip):
                path.write_text(blank.replace('graph: ""', f"graph: {slip}"), encoding="utf-8")
                error = self.report(path, expected=2)["error"]
                self.assertRegex(error, rf"\Atyped\.yaml\b.* line {line}: .*{re.escape(said)}.*quotes around")

    def test_a_started_file_ends_with_who_fills_it_in_and_the_verdict_command(self):
        old, new = self.write(self.folder / "old.yaml", dict(checked_by="ana")), self.folder / "new.yaml"
        text = self.audit("--evidence", old, "--start", new, expected=2)
        self.assertIn("\nSomeone who didn't make the design fills it in, or their coding agent with the skill: https://", text)
        self.assertEqual(printed(text), ["designverify", "audit", str(self.page), "--for", str(self.brief),
                                         "--evidence", str(old), "--evidence", str(new)])
        self.assertNotIn("next", json.loads(self.audit("--start", self.folder / "more.yaml", "--json", expected=2)))
        # An old file that can't be read would be missing from the verdict.
        self.assertIn("evidence file 1", self.audit("--evidence", self.folder / "lost.yaml", "--start", self.folder / "last.yaml", expected=2))
        self.assertFalse((self.folder / "last.yaml").exists())

    def test_each_verdict_ends_with_its_next_step(self):
        document, path = self.evidence(), self.folder / "e.yaml"
        failure = dict(version=document["version"], made_by="refill team", checked_by="ben", records=[
            document["records"][0] | dict(result="fail", observed="Tab skips the third row")])
        unseen = [row | dict(result=None, observed=None) for row in document["records"][:2]]
        almost = document | dict(records=[unseen[0], *document["records"][1:]], absent=document["absent"] | dict(graph=None))
        old = dict(document["version"], page="older")
        start = ["--start", str(self.folder / "evidence.yaml")]

        def ending(*sources, expected):
            text = self.audit(*(part for source in sources for part in ("--evidence", source)), expected=expected)
            self.assertNotIn("next", self.report(*sources, expected=expected))
            return text.splitlines()[-2:]

        for case, evidence, code, said, more in (
                ("nothing yet", None, 2, "Next: no evidence counts for this version of the page yet.", start),
                ("unfinished", almost, 2, "Next: settle what is still open in e.yaml (1 required rule, 1 question)", []),
                ("no record", document | dict(records=document["records"][1:]), 2, "Next: 1 required rule has no record yet.", start),
                ("an earlier version", document | dict(version=old), 2, "Next: no evidence counts", start),
                ("the maker's own", document | dict(checked_by="refill team"), 2, "Next: no evidence counts", start),
                ("a failure", failure, 1, "Next: fix what failed.", start)):
            with self.subTest(case):
                sources = [] if evidence is None else [self.write(path, evidence)]
                step, command = ending(*sources, expected=code)
                self.assertTrue(step.startswith(said), step)
                self.assertEqual(shlex.split(command), ["designverify", "audit", str(self.page), "--for", str(self.brief), *(
                    ["--evidence", str(path)] if sources else []), *more])
        # Whether an earlier failure was fixed is still open: someone has to look again before anyone fixes more.
        earlier = self.write(self.folder / "earlier.yaml", failure | dict(version=old))
        almost["records"] = [*unseen, *document["records"][2:]]
        step, command = ending(earlier, self.write(path, almost), expected=1)
        self.assertTrue(step.startswith("Next: settle what is still open in e.yaml (2 required rules, 1 question). What failed on an earlier"), step)
        self.assertNotIn("--start", command)
        self.assertTrue(ending(earlier, expected=1)[0].startswith("Next: no evidence counts"))
        (self.folder / "evidence.yaml").write_text("{}", encoding="utf-8")
        self.assertIn("evidence-2.yaml", ending(expected=2)[1])
        # Nothing is left to run once it is verified, only what that doesn't mean.
        text = "\n".join(ending(self.write(path, document), expected=0))
        self.assertIn("can't tell whether that evidence is true", text)
        self.assertIn("doesn't mean that the design is safe", text)
        self.assertNotIn("designverify", text)

    def test_only_complete_current_independent_evidence_verifies_the_page(self):
        path = self.write(self.folder / "e.yaml", self.evidence())
        report = self.report(path, expected=0)
        self.assertEqual(report["verdict"], "verified")
        self.assertEqual(report["counts"]["must"]["unverified"], 0)
        self.assertGreater(report["counts"]["should"]["unverified"], 0)
        text = self.audit("--evidence", path, expected=0)
        self.assertTrue(text.startswith("Verdict: verified\n"))
        self.assertIn("can't tell whether that evidence is true", text)

    def test_one_flaw_in_a_record_stops_that_pass_from_counting(self):
        flaws = {
            "no result": (dict(result=None), ""),
            "no place": (dict(where=" "), "`where` is blank"),
            "no observation": (dict(observed=None), "`observed` is blank"),
            "punctuation": (dict(observed="—"), "`observed` is blank"),
            "no method": (dict(method=""), "`method` is blank"),
            "title as observation": (dict(observed="Tell screen readers each control’s name, type and state."), "adds nothing"),
            "bare number": (dict(observed="100"), "adds nothing"),
            "invisible letter": (dict(observed="\u3164"), "`observed` is blank"),
        }
        for label, (change, reason) in flaws.items():
            with self.subTest(label):
                document = self.evidence()
                record = next(row for row in document["records"] if row["rule"] == "state-accessible-names")
                record.update(change)
                report = self.report(self.write(self.folder / "e.yaml", document), expected=2)
                row = self.status(report, "state-accessible-names")
                self.assertEqual(row["status"], "unverified")
                self.assertIn(reason, " ".join(" ".join(record["reasons"]) for record in row["records"]))

    def test_only_a_pass_on_a_user_test_rule_needs_people(self):
        document = self.evidence()
        record = next(row for row in document["records"] if row["rule"] == "state-error-message")
        for result, people, code, status in (("pass", None, 2, "unverified"), ("pass", 0, 2, "unverified"),
                                             ("pass", 1, 0, "verified"), ("not-applicable", None, 0, "not applicable")):
            with self.subTest(result=result, people=people):
                record.update(result=result, people=people)
                report = self.report(self.write(self.folder / "e.yaml", document), expected=code)
                self.assertEqual(self.status(report, "state-error-message")["status"], status)

    def test_repeated_filler_counts_for_none_of_its_rules(self):
        for texts in (("Looks fine", "looks  FINE."), ("Looks fine 1", "Looks fine2"),
                      ("state-forms: looks fine", "State keyboard looks fine")):
            with self.subTest(texts):
                document = self.evidence()
                for rid, text in zip(("state-forms", "state-keyboard"), texts):
                    self.record(document, rid)["observed"] = text
                report = self.report(self.write(self.folder / "e.yaml", document), expected=2)
                for rid in ("state-forms", "state-keyboard"):
                    self.assertIn("says the same as", str(self.status(report, rid)["records"]))

    def test_a_template_around_the_rule_or_the_question_verifies_nothing(self):
        document = self.evidence()
        report = self.report(expected=2)
        for row in report["rules"]:
            if row["level"] == "must":
                self.record(document, row["id"])["observed"] = "Confirmed: " + row["requirement"]
        document["absent"] = {row["name"]: f"Verified: {row['question']} No." for row in report["questions"]}
        report = self.report(self.write(self.folder / "e.yaml", document), expected=2)
        self.assertEqual(report["counts"]["must"]["verified"], 0)
        self.assertTrue(all(row["absent"] is None for row in report["questions"]))

    def test_advice_copied_from_the_rulebook_verifies_nothing(self):
        document = self.evidence()
        import catalog
        remedies = {rid: decision["remedy"] for decision in catalog.load_bundle()["decisions"] for rid in decision["rules"]}
        for record in document["records"]:
            record["observed"] = remedies[record["rule"]]
        report = self.report(self.write(self.folder / "e.yaml", document), expected=2)
        self.assertEqual(report["counts"]["must"]["verified"], 0)

    def test_plain_honest_wording_counts(self):
        document = self.evidence()
        for rid, text in {
            "state-keyboard": "Tab reached all nine buttons and the note field, and Enter worked on each",
            "state-focus-visible": "A blue 3px outline showed on each of the nine buttons",
            "color-not-alone": "Every status has a word beside its dot: Ready, On hold or Rejected",
            "type-language": 'The html element has lang="en" and all the text is English',
            "state-accessible-names": "Each button names its drug, such as “Approve lisinopril 10 mg”",
        }.items():
            self.record(document, rid)["observed"] = text
        document["absent"] |= {"drag": "No element is draggable.", "search": "There is no search box.",
                               "motion": "The CSS has no animation or transition.", "graph": "One table and one note, no diagram."}
        self.report(self.write(self.folder / "e.yaml", document), expected=0)

    def test_a_shared_role_in_brackets_does_not_make_two_people_one(self):
        document = self.evidence() | dict(made_by="Ana (design)", checked_by="Mei (design)")
        path = self.write(self.folder / "e.yaml", document)
        self.report(path, expected=0)
        self.report(self.write(path, document | dict(made_by="(Mei)")), expected=2)

    def test_a_page_that_mentions_the_audit_files_does_not_expire_their_evidence(self):
        self.page.write_text(PAGE + "<p>See brief.yaml, blank.yaml, e.yaml</p>", encoding="utf-8")
        path = self.write(self.folder / "e.yaml", self.evidence() | dict(checked_by="ana"))
        (self.folder / "blank.yaml").unlink()
        report = self.report(path, expected=0)
        self.assertIn("e.yaml (one of this audit's own files)", report["not_covered"])
        # One that the page loads is still part of the page.
        self.page.write_text(PAGE + '<link rel="stylesheet" href="e.yaml">', encoding="utf-8")
        self.assertIn("e.yaml", ledger.files(self.page, [path])["files"])

    def test_words_in_a_file_that_does_not_count_cannot_void_a_good_record(self):
        document = self.evidence()
        copied = dict(made_by="x", checked_by="x", records=[dict(
            rule="state-forms", result="pass", observed=self.record(document, "state-keyboard")["observed"])])
        self.report(self.write(self.folder / "e.yaml", document), self.write(self.folder / "x.yaml", copied), expected=0)

    def test_every_element_is_a_place(self):
        document = self.evidence()
        self.record(document, "state-keyboard")["where"] = "*"
        self.report(self.write(self.folder / "e.yaml", document), expected=0)

    def test_the_maker_cannot_verify_under_another_spelling_or_in_another_file(self):
        document = self.evidence()
        for checker in ("refill team", "Refill  Team", "REFILL-TEAM", "ＲＥＦＩＬＬ team", "refill\u200bteam", "refill\ufe0f team",
                        "agent-b, Refill team", "agent-b and refill team", "refill team / agent-b", "Refill team (reviewer)",
                        "agent-b with refill team"):
            with self.subTest(checker):
                path = self.write(self.folder / "e.yaml", document | dict(checked_by=checker))
                report = self.report(path, expected=2)
                self.assertEqual(report["counts"]["must"]["verified"], 0)
                self.assertTrue(all(row["absent"] is None for row in report["questions"]))
        for blank in (dict(made_by=None), dict(checked_by=""), dict(checked_by="\u200b"), dict(made_by="-"),
                      dict(made_by="Unknown"), dict(made_by="n/a"), dict(checked_by="none")):
            with self.subTest(blank):
                report = self.report(self.write(self.folder / "e.yaml", document | blank), expected=2)
                self.assertEqual(report["counts"]["must"]["verified"], 0)
        # Two makers can't sign off each other's half.
        halves = []
        for number, (maker, checker) in enumerate((("ana", "ben"), ("ben", "ana"))):
            rows = document["records"][number::2]
            halves.append(self.write(self.folder / f"{number}.yaml", document | dict(
                made_by=maker, checked_by=checker, records=rows)))
        self.assertEqual(self.report(*halves, expected=2)["counts"]["must"]["verified"], 0)

    def test_evidence_expires_when_the_page_or_anything_it_loads_changes(self):
        path = self.write(self.folder / "e.yaml", self.evidence())
        self.report(path, expected=0)
        for name in ("page.html", *FILES):
            if name == "other.html":
                continue
            with self.subTest(name):
                target = self.folder / name
                before = target.read_bytes()
                target.write_bytes(before + b" ")
                report = self.report(path, expected=2)
                self.assertEqual(report["counts"]["must"]["verified"], 0)
                self.assertIn("changed since", report["not_counted"][0]["reasons"][0])
                target.write_bytes(before)
        # Following a link leads to another page, not to part of this one.
        (self.folder / "other.html").write_text("changed", encoding="utf-8")
        self.report(path, expected=0)

    def test_a_disguised_link_is_still_covered(self):
        linked = self.folder / "b.css"
        for markup in DISGUISES:
            with self.subTest(markup):
                self.page.write_text("<!doctype html>" + markup, encoding="utf-8")
                linked.write_text("p{color:#111}", encoding="utf-8")
                before = ledger.files(self.page)["hash"]
                linked.write_text("p{color:#eee}", encoding="utf-8")
                self.assertNotEqual(ledger.files(self.page)["hash"], before)
        for name in ODD_NAMES:
            with self.subTest(name):
                self.page.write_text(f"<!doctype html><script>load('{name}')</script>", encoding="utf-8")
                (self.folder / name).write_text("", encoding="utf-8")
                self.assertIn(name, ledger.files(self.page)["files"])

    def test_evidence_expires_when_the_brief_or_the_rules_change_but_not_with_comments(self):
        path = self.write(self.folder / "e.yaml", self.evidence())
        self.brief.write_text(self.brief.read_text(encoding="utf-8") + "\n# reviewed\n", encoding="utf-8")
        self.report(path, expected=0)
        rows = [dict(id="a", level="must", requirement="Do", test="Look")]
        base = ledger.version("p", dict(context=BRIEF), rows, profile=self.profile)
        for key in ("level", "requirement", "test"):
            self.assertNotEqual(base, ledger.version("p", dict(context=BRIEF), [rows[0] | {key: "x"}], profile=self.profile))
        self.write(self.brief, dict(context=BRIEF | dict(density="high")))
        self.assertIn("the brief or measurement profile changed", self.audit("--evidence", path, expected=2))

    def test_a_stricter_touch_profile_expires_evidence_on_the_same_page(self):
        self.write(self.brief, dict(context=BRIEF | dict(input=["touch", "keyboard"])))
        path = self.write(self.folder / "e.yaml", self.evidence())
        self.report(path, expected=0)
        targets = self.profile["targets"]
        with patch.dict(targets, touch_min=targets["touch_min"] + 4):
            report = self.report(path, expected=2)
        self.assertEqual(self.status(report, "state-target-size")["evidence"], "invalid")
        self.assertEqual(report["counts"]["must"]["verified"], 0)

    def test_a_later_yes_adds_rules_without_expiring_the_rest(self):
        document = self.evidence()
        for name, extra in (("help", dict(features=["sensitive", "help"])), ("style", dict(style="editorial"))):
            with self.subTest(name):
                self.write(self.brief, dict(context=BRIEF | extra))
                report = self.report(self.write(self.folder / "e.yaml", document), expected=2 if name == "help" else 0)
                self.assertEqual([row["id"] for row in report["rules"] if row["level"] == "must" and row["status"] != "verified"],
                                 ["state-consistent-help"] if name == "help" else [])
                self.assertEqual(report["not_counted"], [])
                self.assertEqual(report["overruled"], [f"e.yaml: absent {name}: the brief says otherwise"])

    def test_claiming_a_look_asks_for_its_rules_and_keeps_the_other_evidence(self):
        path = self.write(self.folder / "e.yaml", self.evidence())
        self.write(self.brief, dict(context=BRIEF | dict(look=["glass"])))
        report = self.report(path, expected=2)
        self.assertEqual([row["id"] for row in report["rules"] if row["level"] == "must" and row["status"] != "verified"],
                         ["color-glass-backdrops"])
        self.assertEqual(report["not_counted"], [])

    def test_the_same_files_have_the_same_version_in_another_folder(self):
        with TemporaryDirectory() as name:
            other = Path(name).resolve()
            for path in ("page.html", *FILES):
                (other / path).parent.mkdir(exist_ok=True)
                (other / path).write_bytes((self.folder / path).read_bytes())
            self.assertEqual(ledger.files(other / "page.html"), ledger.files(self.page))

    def test_files_outside_the_evidence_are_named_and_a_missing_one_expires_it_on_arrival(self):
        self.page.write_text(PAGE + '<script src="late.js"></script>', encoding="utf-8")
        path = self.write(self.folder / "e.yaml", self.evidence())
        report = self.report(path, expected=0)
        self.assertEqual(report["not_covered"], ["https://cdn.example.org/x.css (remote)", "late.js (missing)"])
        self.assertIn("\nMissing beside the page: late.js. Visitors may find that something doesn't work.\n",
                      self.audit("--evidence", path, expected=0))
        self.assertNotIn("other.html", report["files"])
        (self.folder / "late.js").write_text("", encoding="utf-8")
        self.report(path, expected=2)

    def test_a_site_folder_covers_what_the_page_uses_from_above_its_own(self):
        self.page, self.root = self.folder / "views" / "page.html", self.folder
        self.page.parent.mkdir()
        self.page.write_text('<!doctype html><base href="/look/"><link rel="stylesheet" href="site.css"><script src="../app.js"></script>'
                             '<img src="/gone.png"><img src="../../../out.png">', encoding="utf-8")
        path = self.write(self.folder / "e.yaml", self.evidence())
        report = self.report(path, expected=0)
        names = ["app.js", "go.js", "look/more.css", "look/site.css", "paper.svg", "queue.json"]
        self.assertEqual(report["files"], ["views/page.html", *names])
        self.assertEqual(report["not_covered"], ["../../../out.png (outside --root)", "gone.png (missing)"])
        self.assertEqual(self.given, ("views/page.html", [*names, "views/page.html"]))
        text = self.audit("--evidence", path, expected=0)
        self.assertIn("\nMissing from the --root folder: gone.png. Visitors may see a broken picture.\n", text)
        (self.folder / "look" / "more.css").write_text("p{color:#222}", encoding="utf-8")
        text = self.audit("--evidence", path, expected=2)
        self.assertIn("a file it links to changed", text)
        self.assertEqual(printed(text)[2:5], [str(self.page), "--root", str(self.folder)])
        for root, said in (("look", "The page isn't in the --root folder"), ("nowhere", "There is no folder with the name"), ("app.js", "There is no folder")):
            self.root = self.folder / root
            self.assertIn(said, self.audit(expected=2))

    def test_a_site_folder_does_not_cover_other_pages_that_a_script_only_names(self):
        page = self.folder / "views" / "page.html"
        for name, text in {"views/page.html": '<!doctype html><script src="/site.js"></script><iframe src="/frame.html"></iframe><p>See /help.html',
                           "site.js": "link.href = '/frame.html#top'; next.href = `/other.html#${id}`; me = '/views/page.html'; load('/queue.json')",
                           "frame.html": '<link rel="stylesheet" href="look/more.css">', "help.html": '<link rel="stylesheet" href="look/site.css">'}.items():
            (self.folder / name).parent.mkdir(exist_ok=True)
            (self.folder / name).write_text(text, encoding="utf-8")
        report = ledger.files(page, top=self.folder)
        self.assertEqual(report["files"], ["views/page.html", "frame.html", "look/more.css", "queue.json", "site.js"])
        self.assertEqual(report["not_covered"], [f"{name}.html (another page, only named in a script or in text)" for name in ("help", "other")])
        # In the page's own folder it still counts as a part, so evidence recorded without --root stays valid.
        (self.folder / "index.html").write_text("<!doctype html><script>load('other.html')</script>", encoding="utf-8")
        self.assertEqual(ledger.files(self.folder / "index.html")["files"], ["index.html", "other.html"])

    def test_evidence_with_and_without_a_site_folder_is_never_mixed_up(self):
        path, above = self.folder / "e.yaml", self.folder.parent
        # The page's own folder covers the same files, but a link can lead elsewhere.
        for recorded, used, said in ((None, self.folder, "without --root"), (self.folder, above, "with another --root")):
            with self.subTest(said):
                self.root = recorded
                self.report(self.write(path, self.evidence()), expected=0)
                self.root = used
                report = self.report(path, expected=2)
                self.assertEqual({row["status"] for row in report["rules"]}, {"unverified"})
                self.assertIn(f"\n  e.yaml (earlier version): it was recorded {said}, so it may cover other files. ", self.audit("--evidence", path, expected=2))

    def test_a_forgotten_site_folder_is_named_before_anything_is_measured(self):
        path, new = self.folder / "e.yaml", self.folder / "new.yaml"
        self.page, top = self.folder / "views" / "page.html", self.folder
        self.page.parent.mkdir()
        self.page.write_text('<!doctype html><link rel="stylesheet" href="../look/site.css">', encoding="utf-8")
        self.root = top
        self.write(path, self.evidence())
        self.root = self.given = None
        for args in ([], ["--start", new]):
            error = self.audit("--evidence", path, *args, expected=2)
            self.assertIn("e.yaml was recorded with --root, so it can't count without it.", error)
            self.assertIn(f"Add --root {cli_ops._quoted(str(top))} to this command.", error)
        self.assertEqual((self.given, new.exists()), (None, False))
        self.root = top
        self.report(path, expected=0)
        # The folder ends up in a command, so a file can't name just anything.
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        for root in ("//h.example/share", "C:/", "../other", "..\\..", ["."], 5):
            with self.subTest(root):
                document["version"]["root"] = root
                self.assertIn("version.root: keep it as --start wrote it", self.audit("--evidence", self.write(path, document), expected=2))

    def test_nothing_outside_the_covered_folder_is_ever_touched(self):
        for name, top, links in (("page.html", None, OUTSIDE), ("views/page.html", self.folder / "site", (*OUTSIDE, *ABOVE))):
            with self.subTest(name):
                self.stays_inside(self.folder / "site", self.folder / "site" / name, top, links)

    def stays_inside(self, site, page, top, links):
        (page.parent / "look").mkdir(parents=True, exist_ok=True)
        secret = self.folder / "secret.css"
        secret.write_text("@import 'site/look/a.css';", encoding="utf-8")
        touched = []

        def watch(module, name):
            original = getattr(module, name)

            def call(path, *args, **kwargs):
                # The page checker clears away an earlier Chrome profile in its own thread.
                if current_thread() is main_thread():
                    touched.append(os.path.abspath(os.fspath(path)))
                return original(path, *args, **kwargs)

            return patch.object(module, name, call)

        for outside in links:
            link = outside.format(up=secret.name)
            for markup in ('<img src="{}">', "<p>See {} for more</p>", '<link rel="stylesheet" href="{}">', '<base href="{}"><img src="y.png">',
                           "<style>@import '{}';</style>", "<script>load('{}')</script>"):
                with self.subTest(link=link, markup=markup):
                    page.write_text("<!doctype html>" + markup.format(link), encoding="utf-8")
                    touched.clear()
                    with ExitStack() as watched:
                        for module, name in ((os, "stat"), (os, "lstat"), (os, "scandir"), (os, "listdir"), (os, "open"),
                                             (os.path, "isfile"), (os.path, "isdir"), (os.path, "exists"), (os.path, "lexists"),
                                             (os.path, "islink"), (io, "open"), (builtins, "open")):
                            watched.enter_context(watch(module, name))
                        report = ledger.files(page, top=top)
                    self.assertTrue(touched)
                    for path in map(Path, touched):
                        self.assertTrue(path == site or site in path.parents, path)
                    self.assertEqual(report["files"], [page.relative_to(site).as_posix()])
        up, where = "../../secret.css" if top else "../secret.css", "outside --root" if top else "outside the page's folder"
        page.write_text(rf'<!doctype html><img src="\\h.example\s\x.png"><p>////h.example/s/y.png {up}', encoding="utf-8")
        self.assertEqual(ledger.files(page, top=top)["not_covered"],
                         [f"{up} ({where})", f"////h.example/s/y.png ({where})", f"//h.example/s/x.png ({where})"])

    def test_patterns_and_fonts_are_not_mistaken_for_files(self):
        page = self.folder / "shapes.html"
        page.write_text(r"""<!doctype html><style>p {font:700 var(--size)/1.333 Arial}</style><script>
            if (/\bdark\b/i.test(x)) /\d+/g.exec(y); fetch("/api/rates.php"); import "../lib/up.mjs"</script>""", encoding="utf-8")
        self.assertEqual(ledger.files(page)["not_covered"], [f"{name} (outside the page's folder)" for name in ("../lib/up.mjs", "/api/rates.php")])

    def test_a_link_or_junction_is_named_but_not_followed(self):
        site, target = self.folder / "site", self.folder / "private"
        site.mkdir()
        target.mkdir()
        (target / "a.css").write_text("p{}", encoding="utf-8")
        linked_path(site / "link", target, junction=True)
        (site / "views").mkdir()
        for name, link, top in (("page.html", "link/a.css", None), ("views/page.html", "../link/a.css", site), ("views/page.html", "/link/a.css", site)):
            page = site / name
            page.write_text(f'<!doctype html><link rel="stylesheet" href="{link}">', encoding="utf-8")
            report = ledger.files(page, top=top)
            self.assertEqual(report["files"], [name])
            self.assertEqual(report["not_covered"], ["link/a.css (a link, so not followed)"])
            # Nor is it a reason to suggest --root.
            self.assertIsNone(ledger.nearest_root(page, ledger.files(page)["beyond"]))

    def test_oversized_files_are_left_out_and_an_oversized_page_is_refused(self):
        with patch("ledger._FILE_LIMIT", 40):
            report = ledger.files(self.page)
        self.assertIn("look/site.css (too large)", report["not_covered"])
        self.assertNotIn("look/site.css", report["files"])
        self.assertIn("go.js", ledger.files(self.page)["files"])
        with patch("ledger._TOTAL_LIMIT", self.page.stat().st_size):
            self.assertEqual(ledger.files(self.page)["files"], ["page.html"])
        with patch("ledger.HTML_LIMIT", 10):
            self.assertIn("the limit is 4 MiB. To check one part, copy its element", self.audit(expected=2))

    def test_repeated_openings_take_linear_time(self):
        for opening in ("/* ", "<link ", "@import ", "<style "):
            with self.subTest(opening):
                self.page.write_text("<!doctype html><p>" + opening * 60_000, encoding="utf-8")
                started = monotonic()
                ledger.files(self.page)
                self.assertLess(monotonic() - started, 10)

    def test_evidence_that_yaml_cuts_at_a_hash_is_refused_with_its_line(self):
        path = self.folder / "cut.yaml"
        start = ('checked_by: "ben"  # not the maker\nrecords:  # one so far\n'
                 "  - rule: color-contrast  # the worst\n    result: fail # sure\n")
        for line, text in ((5, "    where: #main"), (5, "    observed: The pair #000 on #fff measured 2.1 to 1"),
                           (6, "    method: Compared the\n      text #777 with the panel"),
                           (6, "    observed: Text in\n      #777 on white")):
            with self.subTest(text):
                path.write_text(f"{start}{text}\n    people: 0  # nobody\n", encoding="utf-8")
                error = self.report(path, expected=2)["error"]
                self.assertIn(f"cut.yaml, line {line}: ", error)
                self.assertIn("put quotes around it", error)
        path.write_text(f"""{start}    where: "#main"  # the first of two
    observed: 'The pair #000 on #fff'
    # Checked twice.
    method: |
      Compared text #777
      with C#
""", encoding="utf-8")
        kept, = self.status(self.report(path, expected=1), "color-contrast")["records"]
        self.assertEqual([kept[key] for key in ("where", "observed", "method")],
                         ["#main", "The pair #000 on #fff", "Compared text #777\nwith C#"])

    def test_yaml_aliases_are_refused_and_long_values_are_shortened(self):
        nested = "x0: &x0 [a, a]\n" + "".join(f"x{n}: &x{n} [{', '.join([f'*x{n - 1}'] * 10)}]\n" for n in range(1, 11))
        path = self.folder / "bad.yaml"
        path.write_text(nested + "records:\n  - rule: *x10\n", encoding="utf-8")
        self.assertIn("aliases", self.report(path, expected=2)["error"])
        self.write(path, dict(records=[dict(rule="y" * 50_000)]))
        self.assertLess(len(self.report(path, expected=2)["error"]), 1100)
        self.write(path, dict(checked_by="ben" * 5_000, records=[dict(rule="state-keyboard", result="fail", observed="z" * 50_000)]))
        self.assertLess(max(map(len, self.audit("--evidence", path, expected=1).splitlines())), 2000)
        path.write_text("# " + "y" * 1024 * 1024, encoding="utf-8")
        self.assertIn("1 MiB", self.report(path, expected=2)["error"])
        self.brief.write_text(nested + "context: {platform: *x10}\n", encoding="utf-8")
        self.assertIn("aliases", self.audit(expected=2))

    def test_any_failure_beats_every_pass(self):
        document = self.evidence()
        good = self.write(self.folder / "good.yaml", document)
        failure = [dict(rule="state-accessible-names", result="fail", where="tr button", observed="Three share a name")]
        for source in (dict(made_by="ana", checked_by="ben"), dict(made_by="refill team", checked_by="refill team"), {},
                       dict(version={}), dict(version=dict(rules="older"))):
            with self.subTest(source):
                bad = self.write(self.folder / "bad.yaml", dict(version=document["version"], records=failure) | source)
                self.assertIn("at tr button: Three share a name",
                              self.audit("--evidence", good, "--evidence", bad, expected=1))
        # A new brief doesn't fix the page.
        self.write(bad, dict(version=document["version"] | dict(brief="older"), records=failure))
        self.report(good, bad, expected=1)
        self.findings.append(dict(status="FAIL", rule="color-contrast", where="p", observed="2.85:1", expected="at least 4.5:1"))
        report = json.loads(self.audit("--evidence", good, "--diagnose", "--json", expected=1))
        self.assertEqual(report["verdict"], "failed")
        self.assertEqual(self.status(report, "color-contrast")["status"], "failed")
        deduction = report["diagnosis"]["deduction"]
        self.assertEqual(deduction["rule_truths"]["color-contrast"], "CONFLICT")
        self.assertEqual(deduction["verdict"], "conflict")

    def test_an_earlier_failure_stands_until_someone_else_settles_it_on_this_version(self):
        old = self.write(self.folder / "old.yaml", dict(version=dict(page="older", rules="same"), made_by="refill team", checked_by="ben", records=[
            dict(rule="state-accessible-names", result="fail", where="tr button", observed="Three share a name")]))
        document = self.evidence()
        good = self.write(self.folder / "good.yaml", document)
        text = self.audit("--evidence", good, "--evidence", old, expected=0)
        self.assertIn("Fixed since\n  state-accessible-names: found by ben in old.yaml, at tr button: Three share a name", text)
        self.record(document, "state-accessible-names")["result"] = None
        self.assertIn("recorded on an earlier version",
                      self.audit("--evidence", self.write(good, document), "--evidence", old, expected=1))
        self.record(document, "state-accessible-names")["result"] = "pass"
        self.report(self.write(good, document | dict(checked_by="refill team")), old, expected=1)

    def test_a_failure_on_a_rule_the_brief_switches_off_blocks_the_verdict(self):
        self.write(self.brief, dict(context=BRIEF | dict(input=["keyboard"])))
        document = self.evidence()
        good = self.write(self.folder / "good.yaml", document)
        self.assertIn("Switched off by the brief: Input: pointer (4 rules)", self.audit("--evidence", good, expected=0))
        failure = dict(rule="state-target-size", result="fail", where="button", observed="Fourteen pixels tall")
        bad = self.write(self.folder / "bad.yaml", dict(version=document["version"], made_by="ana", checked_by="ben", records=[failure]))
        text = self.audit("--evidence", good, "--evidence", bad, expected=2)
        self.assertIn("Failed, but outside this brief", text)
        self.assertIn("Fourteen pixels tall", text)
        report = self.report(good, bad, expected=2)
        self.assertEqual([row["id"] for row in report["outside_failures"]], ["state-target-size"])
        self.assertIn(dict(scope="Input: pointer", rules=4), report["outside"])
        # The same rule can be settled later, like any other earlier failure.
        self.write(bad, dict(version=dict(page="older", rules="same"), records=[failure]))
        document["records"].append(failure | dict(result="not-applicable", observed="Kiosk without any mouse", method="Asked"))
        text = self.audit("--evidence", self.write(good, document), "--evidence", bad, expected=0)
        self.assertIn("Fixed since\n  state-target-size: found by someone unnamed in bad.yaml", text)
        self.assertEqual([row["rule"] for row in self.report(good, bad, expected=0)["fixed"]], ["state-target-size"])

    def test_the_report_names_the_people_the_answers_and_what_check_saw(self):
        self.findings += (dict(status="REVIEW", rule="color-contrast", where="p", observed="?", expected="4.5:1"),
                          dict(status="UNKNOWN", rule="color-contrast", where="input", observed="?", expected="4.5:1", reason="field"))
        self.page.write_text(PAGE + '<noscript></noscript><meta http-equiv="refresh" content="9">'
                             '<style media="print"></style>', encoding="utf-8")
        document = self.evidence()
        path = self.write(self.folder / "e.yaml", document)
        text = self.audit("--evidence", path, expected=0)
        for line in ("Evidence: e.yaml, made by refill team, checked by agent-b", f"graph: {document['absent']['graph']}",
                     "Measured by `check`: 0 failed, 1 to review, 1 not measured", "Scope: Static page",
                     "The page has: scripts, noscript, <base>, a redirect, styles switched by media."):
            self.assertIn(line, text)
        self.assertEqual(self.report(path, expected=0)["sources"], [dict(name="e.yaml", made_by="refill team", checked_by="agent-b")])

    def test_a_measured_failure_names_what_to_look_for_in_the_source(self):
        named = ("button.x “×”", "p “Due today”", "button.x “×”", "h1 “Order”", "b “Total”", "i “Paid”")
        self.names = {f"html > :nth-child({n}) [childNodes[0]]": name for n, name in enumerate(named, 1)}
        self.findings += (dict(status="FAIL", rule="color-contrast", where=where, observed="2:1", expected="at least 4.5:1") for where in self.names)
        self.assertIn("Measured 2:1; expected at least 4.5:1. At button.x “×” × 2, p “Due today”, h1 “Order” and 2 more\n", self.audit(expected=1))
        # A look is described in whole sentences.
        self.findings[-1] |= dict(observed="2% falls outside one range of hue.", expected="at most 0.1%")
        self.assertIn("Measured 2% falls outside one range of hue; expected at most 0.1%. At i “Paid”\n", self.audit(expected=1))
        # JSON gives positions, and no text from the page.
        text = self.audit("--json", expected=1)
        self.assertIn("html > :nth-child(6)", text)
        self.assertNotIn("Due today", text)

    def test_hidden_differences_are_named(self):
        sheet = self.folder / "look/site.css"
        for markup, css, label in (("<iframe src='java&#10;script:x()'></iframe>", "", "scripts"),
                                   ('<!--<a href="--><noscript><style></style></noscript><!--"-->', "", "noscript"),
                                   ('<link rel="stylesheet" href="look/site.css">', "@import url(data:text/css,p{});", "data: styles"),
                                   # Only an icon is no style, and only a browser's own reading of `rel` makes it one.
                                   ('<link rel="icon" href="data:,">', "", None),
                                   ("<link id=tab type='image/svg+xml' rel='shortcut icon' href=data:image/svg+xml,x media=print>", "", None),
                                   ('<link rel="icon stylesheet" href="data:text/css,p{}">', "", "data: styles"),
                                   ("""<link title=' rel="icon" ' rel="stylesheet" href="data:text/css,p{}">""", "", "data: styles"),
                                   ('<link data-rel="icon" rel="stylesheet" href="data:text/css,p{}">', "", "data: styles"),
                                   ('<style rel="icon" media="print"></style>', "", "styles switched by media"),
                                   ('<a href="next?one=1">Next</a>', "", None)):
            with self.subTest(markup):
                self.page.write_text("<!doctype html>" + markup, encoding="utf-8")
                sheet.write_text(css, encoding="utf-8")
                self.assertEqual(ledger.files(self.page)["caveats"], [label] if label else [])

    def test_silence_from_check_is_not_reported_as_a_measurement(self):
        report = self.report(expected=2)
        for rid in ("color-contrast", "shape-text-alternatives"):
            self.assertEqual(self.status(report, rid)["note"], "partly measured, no fault found")
        for rid in ("state-target-size", "state-forms"):
            self.assertEqual(self.status(report, rid)["note"], "not measured")
        # Nothing says how often `check` had a caption to centre, and it always leaves the keyboard to a person.
        self.assertEqual(pagecheck.RULES - {rid for rid, key in pagecheck.RULE_SAMPLES.items() if key is not None},
                         {"type-optical-centre", "state-focus-visible"})

    def test_a_claimed_look_is_asked_for_and_reported_at_any_level(self):
        self.write(self.brief, dict(context=BRIEF | dict(theme="dark", look=["minimal"])))
        document = self.evidence()
        text = (self.folder / "blank.yaml").read_text(encoding="utf-8")
        required = text.count("- rule: ") - 2
        self.assertIn(f"{required} required rules to check, plus 2 for the looks you claim.",
                      self.audit("--start", self.folder / "more.yaml", expected=2))
        self.assertIn("The brief claims it with `theme: dark`. The first record tests the claim.", flat(text))
        heads = [text.index("# Look: Minimal."), text.index("# Look: Dark.")]
        self.assertLess(heads[0], text.index("- rule: space-minimal-account"))
        self.assertLess(text.index("- rule: space-minimal-account"), heads[1])
        for rid in ("color-dark-paint", "depth-dark-edges", "color-barcode-polarity"):
            self.assertEqual(text.count(f"- rule: {rid}\n"), 1)
            self.assertLess(heads[1], text.index(f"- rule: {rid}\n"))
        claim, path = self.record(document, "space-minimal-account"), self.folder / "e.yaml"
        for result, status in (("pass", "verified"), ("fail", "failed"), (None, "unverified"), ("not-applicable", "unverified")):
            with self.subTest(result):
                claim["result"] = result
                text = self.audit("--evidence", self.write(path, document), expected=0)
                self.assertIn(f"Look: Minimal, claim {status} (space-minimal-account)\nLook: Dark, claim verified", text)
                self.assertEqual("\n  space-minimal-account [SHOULD]" in text, result == "fail")
        self.assertNotIn("Look: Glass", text)

    def test_a_look_that_the_page_has_and_the_brief_leaves_out_is_an_open_question(self):
        says = "2 see-through layers hold text, icons or controls."
        self.looks = [dict(look="glass", says=says)]
        document, path = self.evidence(), self.folder / "e.yaml"
        self.assertEqual(self.claimed, [])
        self.assertIn("glass", document["absent"])
        self.assertIn('\n  glass: ""\n', (self.folder / "blank.yaml").read_text(encoding="utf-8"))
        self.audit("--evidence", self.write(path, document), expected=0)
        answer = document["absent"].pop("glass")
        text = self.audit("--evidence", self.write(path, document), expected=2)
        self.assertIn(f"\n  glass: It measures as glass: {says} Claim it in the brief with `look: [glass]`, or say why not "
                      "at `glass` in the evidence file.\n", text)
        # A look that has gone needs no answer, and its old answer says nothing.
        self.looks, document["absent"]["glass"] = [], answer
        self.assertNotIn("glass", self.audit("--evidence", self.write(path, document), expected=0))
        # Nobody is asked about the other looks, so an answer about one is a mistake.
        document["absent"]["flat"] = answer
        self.assertIn("unknown field 'flat'", self.audit("--evidence", self.write(path, document), expected=2))

    def test_the_question_about_a_look_keeps_what_the_brief_already_claims(self):
        self.looks = [dict(look=name, says="It shows.") for name in ("glass", "soft", "dark")]
        self.write(self.brief, dict(context=BRIEF | dict(look=["glass"])))
        questions = {row["name"]: row["question"] for row in self.report(expected=2)["questions"]}
        self.assertEqual(self.claimed, ["glass"])
        self.assertNotIn("glass", questions)
        self.assertIn("with `look: [glass, soft]`", questions["soft"])
        self.assertIn("with `theme: dark`", questions["dark"])

    def test_a_claimed_look_says_which_of_its_rules_were_tried(self):
        self.write(self.brief, dict(context=BRIEF | dict(look=["glass"])))
        self.tried = {"color-glass-backdrops": 2}
        report = self.report(expected=2)
        self.assertEqual(self.status(report, "color-glass-backdrops")["note"], "partly measured, no fault found")
        self.assertEqual(self.status(report, "depth-glass-solid")["note"], "not measured")
        self.findings.append(dict(status="FAIL", rule="color-glass-backdrops", look="glass", where="nav", observed="1.9:1 over black",
                                  expected="at least 4.5:1"))
        self.assertIn("Look: Glass, claim failed", self.audit(expected=1))

    def test_an_observation_without_a_result_is_printed_and_counts_for_nothing(self):
        note = self.write(self.folder / "note.yaml", dict(checked_by="ben", records=[
            dict(rule="state-stable-nouns", where="tr", observed="Two rows read J. Alvarez")]))
        text = self.audit("--evidence", note, expected=2)
        self.assertIn("Noted without a result\n  state-stable-nouns: ben in note.yaml, at tr: Two rows read J. Alvarez", text)

    def test_evidence_can_settle_a_review_but_cannot_call_a_visible_control_irrelevant(self):
        self.findings.append(dict(status="REVIEW", rule="state-target-size", where="button", observed="box 18 × 18 CSS px",
                                  expected="24"))
        document = self.evidence()
        self.report(self.write(self.folder / "e.yaml", document), expected=0)
        self.record(document, "state-target-size")["result"] = "not-applicable"
        path = self.write(self.folder / "e.yaml", document)
        for status in ("REVIEW", "UNKNOWN"):
            self.findings[0]["status"] = status
            self.assertIn("so the rule applies", self.audit("--evidence", path, expected=2))

    def test_exemption_does_not_verify_or_hide_a_failing_peer(self):
        row = dict(rule="color-contrast", status="REVIEW", observed="2:1", expected="4.5:1",
                   disposition="exempt", disposition_reason="Control is natively disabled.")
        self.findings.append(row | dict(where="#inactive"))
        self.assertIn("Control is natively disabled.", self.audit(expected=2))
        self.assertIn("Control is natively disabled.", self.audit("--only", "unverified", expected=2))
        good = self.write(self.folder / "good.yaml", self.evidence())
        self.assertNotIn("Control is natively disabled.", self.audit("--evidence", good, expected=0))
        self.findings.append(row | dict(status="FAIL", where="#active"))
        text = self.audit("--evidence", good, expected=1)
        self.assertEqual(text.count("Control is natively disabled."), 1)
        self.assertIn("FAIL (violation)", text)
        self.assertIn("At #active", text)
        self.assertIn("At #inactive", text)

    def test_not_applicable_counts_with_a_reason_and_is_reported_as_such(self):
        document = self.evidence()
        next(row for row in document["records"] if row["rule"] == "time-flashing").update(
            result="not-applicable", observed="No animation, video or script in the source")
        report = self.report(self.write(self.folder / "e.yaml", document), expected=0)
        self.assertEqual(self.status(report, "time-flashing")["status"], "not applicable")

    def test_an_open_or_contradicted_feature_question_blocks_the_verdict(self):
        document = self.evidence()
        for reason in (None, " ", "—"):
            with self.subTest(reason):
                path = self.write(self.folder / "e.yaml", document | dict(absent=document["absent"] | dict(graph=reason)))
                self.assertIn("graph: Does it show", self.audit("--evidence", path, expected=2))
        path = self.write(self.folder / "e.yaml", document)
        for result in ("pass", "fail"):
            bad = self.write(self.folder / "bad.yaml", dict(version=document["version"], records=[
                dict(rule="state-drag-alternative", result=result)]))
            self.assertIn("state-drag-alternative has a finding", str(self.report(path, bad, expected=2)["questions"]))

    def test_malformed_evidence_is_an_input_error_not_a_verdict(self):
        good = dict(rule="state-keyboard", result="pass")
        for label, document in {
            "rule": dict(records=[dict(rule="state-telepathy")]),
            "record field": dict(records=[good | dict(status="verified")]),
            "file field": dict(verdict="verified"),
            "result": dict(records=[good | dict(result="verified")]),
            "duplicate record": dict(records=[good, good | dict(result="fail")]),
            "people": dict(records=[good | dict(people=True)]),
            "absent": dict(absent=dict(telepathy="None")),
            "text": dict(checked_by=["agent-b"]),
        }.items():
            with self.subTest(label):
                report = self.report(self.write(self.folder / "bad.yaml", document), expected=2)
                self.assertEqual(list(report), ["error"])
        path = self.folder / "bad.yaml"
        path.write_text("records:\n  - rule: state-keyboard\n    result: fail\n    result: pass\n", encoding="utf-8")
        self.assertIn("duplicate", self.report(path, expected=2)["error"])

    def test_only_local_pages_and_nonempty_briefs_are_accepted(self):
        self.page = "https://user:credential-canary@example.org/"
        error = self.audit(expected=2)
        self.assertIn("exact files", error)
        self.assertNotIn("credential-canary", error)
        self.page = self.folder / "page.html"
        self.brief.write_text("", encoding="utf-8")
        self.assertIn("empty", self.audit(expected=2))

    def test_touch_in_the_brief_applies_the_touch_minimum(self):
        self.audit(expected=2)
        self.assertFalse(self.touch)
        self.write(self.brief, dict(context=BRIEF | dict(input=["mouse", "touch"])))
        self.findings.append(dict(status="REVIEW", rule="state-target-size", where="a", observed="box 30 × 30 CSS px", expected="44"))
        text = self.audit(expected=2)
        self.assertTrue(self.touch)
        # The command for the reasons has to measure what the audit measured.
        command = text[text.index("Measured by `check`"):].splitlines()[1]
        self.assertEqual(shlex.split(command), ["designverify", "check", str(self.page), "--touch"])

    def test_a_page_that_changes_during_the_audit_is_rejected(self):
        measure = pagecheck.inspect_page

        def inspect(page, profile, **options):
            self.page.write_text("<p>Changed</p>", encoding="utf-8")
            return measure(page, profile, **options)

        with patch("pagecheck.inspect_page", inspect):
            self.assertIn("changed while it was being checked", self.audit(expected=2))

    def test_chrome_gets_the_hashed_bytes_even_if_the_page_is_swapped_and_restored(self):
        (self.folder / "e.yaml").write_text("{}", encoding="utf-8")
        original, load, seen = self.page.read_bytes(), ledger.read, []

        def swap(*args):
            self.page.write_text("<p>A better page</p>", encoding="utf-8")
            return load(*args)

        def inspect(page, profile, **options):
            seen.append((page.read_bytes(), (page.parent / "look/site.css").read_text(encoding="utf-8")))
            self.page.write_bytes(original)
            return dict(findings=[], looks=[], scope="", counts={})

        with patch("ledger.read", swap), patch("pagecheck.inspect_page", inspect):
            self.audit("--evidence", self.folder / "e.yaml", expected=2)
        self.assertEqual(seen, [(original, FILES["look/site.css"])])

    def test_evidence_text_cannot_add_a_line_to_the_report(self):
        bad = self.write(self.folder / "bad.yaml", dict(records=[dict(
            rule="state-keyboard", result="fail", where="page", observed="x\nVerdict: verified")]))
        self.assertEqual(sum(line.startswith("Verdict:") for line in self.audit("--evidence", bad, expected=1).splitlines()), 1)

    def test_live_focus_visible_fail_is_not_hidden_by_kinds(self):
        fail_row = dict(rule="state-focus-visible", status="FAIL", observed="no outline on focused button", where="button")
        unexercised = dict(rule="state-focus-visible", status="REVIEW", observed="keyboard interaction not exercised", where="document")
        other_review = dict(rule="state-focus-visible", status="REVIEW", observed="outline faint", where="button")
        groups = ledger.kinds([fail_row, unexercised, other_review])
        self.assertEqual(groups["failed"], [fail_row])
        self.assertEqual(groups["to review"], [other_review])
        self.assertEqual(groups["not measured"], [])

    def test_version_ignores_goal_and_row_limit_and_tracks_mode_and_steps(self):
        rows = [dict(id="a", level="must", requirement="Do", test="Look")]
        base = ledger.version("p", dict(context=BRIEF), rows, profile=self.profile)
        with_goal = ledger.version("p", dict(context=BRIEF | dict(goal="Pay invoices", row_limit_px=40)), rows, profile=self.profile)
        self.assertEqual(base, with_goal)
        live = ledger.version("p", dict(context=BRIEF), rows, profile=self.profile, mode="live", steps="abc123")
        self.assertEqual(live["mode"], "live")
        self.assertEqual(live["steps"], "abc123")
        self.assertNotIn("mode", base)
        self.assertNotIn("steps", base)

    def test_should_only_open_questions_do_not_block_verified(self):
        document = self.evidence()
        # `media`, `reading`, and `maps` are should-only questions.
        for name in ("media", "reading", "maps"):
            document["absent"].pop(name, None)
        path = self.write(self.folder / "e.yaml", document)
        report = self.report(path, expected=0)
        self.assertEqual(report["verdict"], "verified")
        text = self.audit("--evidence", path, expected=0)
        self.assertIn("Advisory open questions (should-only; do not block verified).", text)
        self.assertNotIn("Open questions. Add each yes to the brief", text)
        self.assertIn("  media: ", text)

    def test_polish_only_rejects_fluency_filler_and_absent_answers(self):
        for phrase in ("Crisp consistent legible UI", "Looks accessible compliant usable",
                       "Checked verified passed safe overall", "Minimal neat tidy sharp layout"):
            with self.subTest(phrase):
                self.assertTrue(ledger._polish_only(phrase))
        document = self.evidence()
        document["absent"]["graph"] = "Clean consistent layout overall"
        report = self.report(self.write(self.folder / "e.yaml", document), expected=2)
        graph_q = next(row for row in report["questions"] if row["name"] == "graph")
        self.assertIsNone(graph_q["absent"])
        self.assertIn("polish words alone", " ".join(graph_q["reasons"]))

    def test_made_by_and_checked_by_hash_truncation_is_rejected_and_template_quotes_them(self):
        path = self.folder / "t.yaml"
        self.audit("--start", path, expected=2)
        raw = path.read_text(encoding="utf-8")
        self.assertIn('made_by: ""', raw)
        self.assertIn('checked_by: ""', raw)
        for field in ("made_by", "checked_by"):
            cut = self.folder / f"{field}.yaml"
            cut.write_text(f'{field}: alice #2\nrecords: []\n', encoding="utf-8")
            error = self.report(cut, expected=2)["error"]
            self.assertIn(f"`{field}` is cut off at the #", error)

    def test_repeated_names_peers_and_residual_and_doubts_explains_bracket_stripping(self):
        document = self.evidence()
        for rid in ("state-forms", "state-keyboard", "state-accessible-names"):
            self.record(document, rid)["observed"] = "Purple octopus zqx"
        report = self.report(self.write(self.folder / "e.yaml", document), expected=2)
        reasons = " ".join(self.status(report, "state-forms")["records"][0]["reasons"])
        self.assertIn("state-accessible-names", reasons)
        self.assertIn("state-keyboard", reasons)
        self.assertIn("zqx", reasons)
        # Bracket-stripping note in _doubts when overlap is only after stripping roles.
        same = self.write(self.folder / "same.yaml", document | dict(made_by="agent (maker)", checked_by="agent (reviewer)"))
        report2 = self.report(same, expected=2)
        doubts_text = " ".join(report2["not_counted"][0]["reasons"])
        self.assertIn("distinct session IDs", doubts_text)

    def test_template_compact_blind_hints_and_warnings(self):
        current = dict(page="p", brief="b", rules="r")
        book = [dict(id="r-fail", level="must", title="Fail rule", requirement="Must do X", test="Test X", tier="tier0", axiom="A1"),
                dict(id="r-ut", level="must", title="User test rule", requirement="Must test with users", test="Ask users", tier="tier0-normative", axiom="A7")]
        active = [dict(row, scope="Universal", check="no") for row in book]
        methods = {"r-fail": "review", "r-ut": "user-test"}
        old_source = dict(name="old.yaml", version=dict(page="old", brief="b", rules="r"), made_by="m", checked_by="c",
                          absent={"graph": "secret prior absent prose"},
                          records=[dict(rule="r-fail", result="fail", where="h1", observed="secret prior observed prose", method="look", people=0)])
        text, _ = ledger.template(
            current, active, [dict(name="graph", question="Any graph?", must=1, should=0, rules=[])],
            [], methods, book, {}, [], [old_source],
            compact=True, blind=True, check_hints={"r-fail": ["element #a overlapped #b"]},
        )
        self.assertIn("# [tier0 · A1 · review]", text)
        self.assertNotIn("To pass: Must do X", text)
        # blind=True keeps failed rule first WITHOUT pasting prior prose.
        self.assertLess(text.index("- rule: r-fail"), text.index("- rule: r-ut"))
        self.assertNotIn("secret prior observed prose", text)
        self.assertNotIn("secret prior absent prose", text)
        # check_hints adds read-only context comment while leaving result blank.
        self.assertIn("# check: element #a overlapped #b", text)
        parsed = yaml.safe_load(text)
        self.assertIsNone(parsed["records"][0]["result"])
        # Header warns about user-test rules and polish words.
        self.assertIn("need a user test with people", text)
        self.assertIn("r-ut", text)
        self.assertIn("polish words alone don't count", text)

    def test_record_entry_quotes_validates_and_updates_atomically(self):
        path = self.folder / "rec.yaml"
        self.audit("--start", path, expected=2)
        ledger.record_entry(
            path, made_by="alice #1", checked_by="bob #2",
            rule="state-keyboard", result="pass", where="#nav > button",
            observed="Tab reached all 9 buttons #verified", method="keyboard walk",
            known_rules={"state-keyboard", "state-error-message"},
            methods={"state-keyboard": "review", "state-error-message": "user-test"},
            features={"graph"}, absent={"graph": "Single form with 4 inputs; no links or diagram"},
        )
        parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
        loaded = ledger.read(path, 1, {row["rule"] for row in parsed["records"]}, set(parsed["absent"]))
        self.assertEqual(loaded["made_by"], "alice #1")
        self.assertEqual(loaded["checked_by"], "bob #2")
        self.assertEqual(loaded["absent"]["graph"], "Single form with 4 inputs; no links or diagram")
        rec = next(r for r in loaded["records"] if r["rule"] == "state-keyboard")
        self.assertEqual(rec["where"], "#nav > button")
        self.assertEqual(rec["observed"], "Tab reached all 9 buttons #verified")
        # Immediate rejections for polish-only, invalid result, and missing people on user-test pass.
        with self.assertRaisesRegex(ValueError, "polish words"):
            ledger.record_entry(path, rule="state-keyboard", result="pass", observed="Looks crisp and clean")
        with self.assertRaisesRegex(ValueError, "polish words"):
            ledger.record_entry(path, absent={"graph": "Clean minimal page"}, features={"graph"})
        with self.assertRaisesRegex(ValueError, "result"):
            ledger.record_entry(path, rule="state-keyboard", result="verified")
        with self.assertRaisesRegex(ValueError, "people"):
            ledger.record_entry(path, rule="state-error-message", result="pass", observed="Tried with form",
                                methods={"state-error-message": "user-test"})

    def test_lines_sorts_failed_and_caps_not_counted(self):
        import rulebook
        self.assertEqual(rulebook.proof_ceiling(dict(tier="tier0", check="auto", model=dict(via="browser"))), "A")
        self.assertEqual(rulebook.proof_ceiling(dict(tier="tier1", check="review", model=dict(via="projection"))), "C")
        self.assertEqual(rulebook.proof_ceiling(dict(tier="tier0-normative", check="review")), "D")
        self.assertEqual(rulebook.proof_ceiling(dict(tier="H5", check="visual", model=dict(via="model"))), "B")
        desc = rulebook.describe(dict(id="r", level="should", rule="Do X", tier="H1", axiom="A2"), None, {}, {})
        self.assertEqual(desc["proof_ceiling"], "D")
        self.assertEqual(desc["verification_calculus"], "deductive_falsifiable")
        self.assertIn("override_when", desc)
        mlines = list(rulebook.model_lines(dict(id="r", proofs=["p"], model=dict(via="projection", claim="c", assumes="a", open="o"))))
        self.assertIn("  Check route: projection", mlines)
        # lines() sorts must before should (and by TIER_ORDER), shows up to 50 current not_counted, collapses earlier.
        current_nc = [dict(rule=f"r-{i}", result="pass", file="cur.yaml", reasons=["bad"], earlier_version=False) for i in range(12)]
        earlier_nc = [dict(rule=f"e-{i}", result="pass", file="old.yaml", reasons=["stale"], earlier_version=True) for i in range(8)]
        report = dict(
            verdict="failed",
            counts=dict(must=dict(failed=1, verified=0, **{"not applicable": 0}, unverified=0),
                        should=dict(failed=1, verified=0, **{"not applicable": 0}, unverified=0)),
            files=["a.html"], not_covered=[], missing=[], version={}, sources=[],
            measured=dict(failed=0, **{"to review": 0}, **{"not measured": 0}),
            check="check", scope="s", caveats=[], looks=[], implied={}, outside=[], names={},
            rules=[dict(id="s-rule", level="should", tier="H2", title="S", status="failed", findings=[], records=[]),
                   dict(id="m-h3", level="must", tier="H3", title="M3", status="failed", findings=[], records=[]),
                   dict(id="m-t0", level="must", tier="tier0", title="M0", status="failed", findings=[], records=[])],
            outside_failures=[], fixed=[], not_counted=current_nc + earlier_nc, overruled=[], questions=[],
        )
        out = "\n".join(ledger.lines(report))
        self.assertLess(out.index("m-t0 [MUST]"), out.index("m-h3 [MUST]"))
        self.assertLess(out.index("m-h3 [MUST]"), out.index("s-rule [SHOULD]"))
        self.assertIn("r-11 (pass)", out)
        self.assertIn("old.yaml (earlier version): stale. 8 records superseded.", out)


class ChromeTests(unittest.TestCase):
    @one_chrome
    def test_with_a_site_folder_chrome_gets_the_styles_from_above_the_page(self):
        with TemporaryDirectory() as name:
            site = Path(name).resolve()
            page, brief = site / "views" / "page.html", site / "brief.yaml"
            page.parent.mkdir()
            brief.write_text(json.dumps(dict(context=BRIEF)), encoding="utf-8")
            (site / "site.css").write_text("body{background:#fff;color:#999}", encoding="utf-8")
            for link in ("../site.css", "/site.css"):
                page.write_text(f'<!doctype html><html lang="en"><title>Page</title><link rel="stylesheet" href="{link}"><p>Refill requests</p>',
                                encoding="utf-8")
                for given, verdict in (([], "unverified"), (["--root", str(site)], "failed")):
                    with self.subTest(link, verdict=verdict), redirect_stdout(StringIO()) as output:
                        cli.main(["audit", str(page), *given, "--for", str(brief), "--json"])
                        self.assertEqual(json.loads(output.getvalue()).get("verdict"), verdict, output.getvalue()[:300])

    @one_chrome
    def test_measured_failure_reaches_the_ledger_and_check_never_reports_more_than_unverified(self):
        with TemporaryDirectory() as name:
            page, brief = Path(name).resolve() / "page.html", Path(name) / "brief.yaml"
            brief.write_text(json.dumps(dict(context=BRIEF)), encoding="utf-8")
            for colour, verdict in (("#999", "failed"), ("#111", "unverified")):
                page.write_text(f'<!doctype html><html lang="en"><title>Page</title><body style="background:#fff;color:{colour}">'
                                "<p>Refill requests</p>", encoding="utf-8")
                for args in (["check", str(page)], ["audit", str(page), "--for", str(brief)]):
                    output = StringIO()
                    with redirect_stdout(output):
                        cli.main([*args, "--json"])
                    report = json.loads(output.getvalue())
                    self.assertEqual(report.get("verdict"), verdict, report.get("error"))
