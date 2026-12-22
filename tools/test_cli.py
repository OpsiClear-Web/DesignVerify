import importlib.util
import json
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cli
import pagecheck
from test_pagecheck import shared_chrome


def _inspect(target, profile, *, touch=False, decompose=False, root=None, looks=()):
    """Do what inspect_page does, in the Chrome that this module's tests share."""
    wait, browser = shared_chrome()
    source, bounds = pagecheck._source(str(target), root), pagecheck.limits(profile["targets"], touch=touch)
    try:
        return wait(pagecheck._inspect(browser, source, bounds, touch=touch, decompose=decompose, looks=looks))
    finally:
        for context in browser.contexts:
            wait(context.close())


def one_chrome(test):
    needs = unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright 1.56.0 and Chrome")
    return needs(patch("pagecheck.inspect_page", _inspect)(test))


def setUpModule():
    # Each module closes its Chrome when it ends, so don't reuse an earlier module's.
    shared_chrome.cache_clear()


tearDownModule = setUpModule


class ReleaseTests(unittest.TestCase):
    def test_every_install_command_names_the_packaged_release(self):
        root = Path(__file__).resolve().parents[1]
        release = re.search(r'^version = "(.+)"$', (root / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1]
        pages = (*root.glob("*.md"), *root.glob("*.html"), *root.glob("docs/*.md"), *root.glob("skills/**/*.md"))
        named = {page.name: re.findall(r"git\+https://github\.com/OpsiClear-Web/DesignVerify(\S*)", page.read_text(encoding="utf-8"))
                 for page in pages}
        self.assertTrue(named["SKILL.md"])
        self.assertEqual({}, {name: found for name, found in named.items() if set(found) - {f"@v{release}"}})


class CommandTests(unittest.TestCase):
    def command(self, *args, invalid=False, expected=0):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = cli.main(args)
        self.assertEqual(code, 2 if invalid else expected, errors.getvalue())
        if invalid and "--json" in args:
            self.assertEqual(errors.getvalue(), "")
            report = json.loads(output.getvalue())
            self.assertEqual(list(report), ["error"])
            return report["error"]
        if invalid:
            self.assertEqual(output.getvalue(), "")
            return errors.getvalue()
        self.assertEqual(errors.getvalue(), "")
        return output.getvalue()

    def test_no_open_points_to_the_introduction_not_a_demo_or_reader(self):
        intro = Path(__file__).resolve().parents[1] / "index.html"
        self.assertEqual(self.command("guide", "--no-open").strip(), intro.as_uri())

    def test_audit_guide_prints_the_bundled_page_uri(self):
        page = Path(__file__).resolve().parents[1] / "audit.html"
        self.assertEqual(self.command("guide", "audit", "--no-open"), page.as_uri() + "\n")

    def test_guide_rejects_paths_and_extra_destinations(self):
        for args in (("../index",), ("audit.html",), ("audit", "audit")):
            with self.subTest(args=args):
                output = StringIO()
                with redirect_stdout(output), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                    cli.main(["guide", "--no-open", *args])
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(output.getvalue(), "")

    def _brief(self, **fields):
        context = dict(platform="mobile", product="form", density="regular", input=["touch"],
                       audience="general", theme="light") | fields
        brief = self._folder() / "brief.yaml"
        brief.write_text(json.dumps(dict(context=context)), encoding="utf-8")
        return str(brief)

    def test_every_rule_is_listed_asked_about_or_reported_outside_the_brief(self):
        total = len(json.loads(self.command("rules", "--json"))["rules"])
        for product in ("form", "node-editor", "reader", "dashboard"):
            with self.subTest(product=product):
                report = json.loads(self.command("rules", "--for", self._brief(product=product), "--json"))
                asked = sum(row["must"] + row["should"] for row in report["questions"])
                self.assertEqual(len(report["rules"]) + asked + sum(row["rules"] for row in report["outside"]), total)

    def test_an_undecided_feature_is_a_question_until_the_brief_declares_it(self):
        text = self.command("rules", "--for", self._brief(), "--level", "must")
        self.assertIn("sensitive: Does it collect", text)
        self.assertIn("style: Is it", text)
        self.assertNotIn("state-sensitive-data", text)
        self.assertNotIn(" should  ", text)
        text = self.command("rules", "--for", self._brief(features=["sensitive"]), "--level", "must")
        self.assertNotIn("sensitive: Does it collect", text)
        self.assertIn("state-sensitive-data", text)

    def test_a_claimed_look_leads_the_list_with_only_the_rules_listed_below_it(self):
        brief = self._brief(theme="dark", look=["glass"])
        report = json.loads(self.command("rules", "--for", brief, "--level", "should", "--json"))
        glass, dark = report["looks"]
        self.assertEqual((glass["id"], glass["claim"], glass["rules"]), ("glass", None, ["depth-glass-solid"]))
        self.assertEqual((dark["id"], dark["claim"]), ("dark", "color-dark-paint"))
        listed = {row["id"] for row in report["rules"]}
        for look in (glass, dark):
            self.assertLessEqual({*look["rules"], *look["watch"]}, listed)
        text = self.command("rules", "--for", brief)
        self.assertLess(text.index("Test the claim: color-glass-backdrops"), text.index("color-glass-backdrops  "))
        self.assertIn("Look: monochrome (", text.partition("Outside this brief")[2])

    def test_a_look_says_how_to_claim_it_and_which_rule_tests_it(self):
        text = self.command("look")
        self.assertIn("look: [glass]", text)
        self.assertIn("theme: dark", text)
        report = json.loads(self.command("look", "glass", "--json"))
        self.assertEqual((report["claim"]["id"], report["set_by"]), ("color-glass-backdrops", None))
        self.assertIn(report["claim"]["test"], self.command("look", "glass"))
        self.assertIn("Choose from: glass", self.command("look", "Glass", "--json", invalid=True))

    def test_a_field_beside_context_is_named_with_where_it_goes(self):
        brief = Path(self._brief())
        brief.write_text(brief.read_text(encoding="utf-8")[:-1] + ', "look": ["glass"]}', encoding="utf-8")
        error = self.command("rules", "--for", str(brief), invalid=True)
        self.assertIn("Indent 'look' below it", error)

    def test_invalid_or_missing_brief_lists_no_rules(self):
        self.assertIn("context.features", self.command("rules", "--for", self._brief(features=["secret"]), "--json", invalid=True))
        error = self.command("rules", "--for", "https://user:credential-canary@example.org/brief.yaml", invalid=True)
        self.assertNotIn("credential-canary", error)

    def test_explanation_does_not_borrow_the_review_method_as_support(self):
        rule = json.loads(self.command("explain", "type-face", "--json"))
        sources = {source["id"]: source for source in rule["evidence"]}
        self.assertIn("scope", sources["dobres-2016"])
        self.assertNotIn("falsifiability", sources)
        self.assertNotIn("needs-affect", sources)
        self.assertNotIn("proofs", rule)
        self.assertNotIn("model", rule)
        text = self.command("explain", "type-face")
        self.assertIn(sources["dobres-2016"]["cite"], text)
        self.assertNotIn("Model conclusion:", text)

    def test_explanation_keeps_the_assumptions_and_open_questions_with_the_claim(self):
        rule = json.loads(self.command("explain", "color-contrast", "--json"))
        text = self.command("explain", "color-contrast")
        self.assertEqual(rule["url"], "https://opsiclear-web.github.io/DesignVerify/views/rules.html#rule-color-contrast")
        self.assertIn(rule["url"], text)
        for field in ("claim", "assumes", "computed", "open"):
            self.assertIn(rule["model"][field], text)
        self.assertIn("contrast_quantifier_gap", rule["proofs"])
        self.assertIn("not checked here", text)
        self.assertNotIn("Supporting lemmas:", text)

    def test_range_theorem_does_not_select_or_count_successful_extensions(self):
        rule = json.loads(self.command("explain", "time-limits", "--json"))
        model = rule["model"]
        self.assertEqual(rule["proofs"], ["sample_range_exact"])
        self.assertNotRegex(model["claim"].lower(), r"first (?:10|ten)")
        self.assertRegex(model["computed"].lower(), r"first (?:10|ten)")
        self.assertRegex(model["computed"].lower(), r"success|succeed|extended")
        self.assertIn("20", model["computed"])
        text = self.command("explain", "time-limits")
        self.assertIn(f"Model conclusion: {model['claim']}", text)
        self.assertIn(f"Computed by Python: {model['computed']}", text)
        self.assertIn("sample_range_exact", text)

    def test_equal_findings_share_one_line_and_keep_each_location(self):
        rule = json.loads(self.command("explain", "state-target-size", "--json"))
        findings = [
            dict(rule=rule["id"], status="REVIEW", where=selector, observed="18 by 18 CSS px",
                 expected="24 by 24 CSS px", next="Check the actual hit area.")
            for selector in ("button#add", "button#remove")
        ]
        findings.append(findings[0] | dict(where="button#undo [childNodes[2]]", observed="20 by 20 CSS px"))
        counts = dict(text_runs=0, targets=3, FAIL=0, UNKNOWN=0, REVIEW=3)
        report = dict(scope="Pointer", counts=counts, findings=findings, rules={rule["id"]: rule})
        text = "\n".join(cli._observations(report))
        self.assertIn("REVIEW at 2 places: 18 by 18 CSS px\n    button#add\n    button#remove\n", text)
        self.assertIn("REVIEW at button#undo: 20 by 20 CSS px", text)
        self.assertEqual(text.count(rule["url"]), 1)
        self.assertEqual(text.count(rule["remedy"]), 1)
        report["names"] = {"button#add": "button.x “×”", "button#remove": "button.x “×”", "button#undo [childNodes[2]]": "button#undo “Undo”"}
        text = "\n".join(cli._observations(report))
        self.assertIn("REVIEW at button.x “×” × 2: 18 by 18 CSS px", text)
        self.assertIn("REVIEW at button#undo “Undo”: 20 by 20 CSS px", text)

    def test_check_leads_with_what_it_found_and_how_much_it_missed(self):
        failed = dict(status="FAIL", rule="color-contrast", where="p", observed="2:1")
        small = dict(status="REVIEW", rule="state-target-size", where="a", places=["a", "b"], observed="2 links in sentences below the minimum")
        fields = dict(status="UNKNOWN", rule="color-contrast", where="input", places=["input", "select"], observed="?", reason="field")
        for measured, unread, findings, headline in (
                (0, 28, [], "No text could be measured (0 of 28)"), (0, 28, [small, fields], "No text could be measured (0 of 28), 2 to review"),
                (0, 5, [failed], "1 failed, 5 not measured"), (3, 0, [], "Nothing failed, 180 rules not tested"),
                (3, 0, [failed | dict(status="REVIEW"), fields | dict(where="document", reason="styles", count=0)], "Nothing failed, 1 to review, some CSS missing"),
                (3, 10, [failed, small, fields], "1 failed, 2 to review, 12 not measured")):
            with self.subTest(headline):
                counts = dict(text_runs=measured, text_unmeasured=unread, targets=0, FAIL=0, UNKNOWN=0, REVIEW=0)
                self.assertEqual(next(cli._observations(dict(scope="", counts=counts, findings=findings, rules_not_tested=180))), headline)

    def test_check_names_the_looks_a_page_has_and_says_nothing_of_the_others(self):
        counts = dict(text_runs=3, targets=0, FAIL=0, UNKNOWN=0, REVIEW=0)
        report = dict(scope="Pointer", counts=counts, findings=[], rules={}, verdict="unverified",
                      looks=[dict(id="glass", name="Glass", says="2 see-through layers hold text.")])
        self.assertIn("\nLook\n  Glass: 2 see-through layers hold text.\n", "\n".join(cli._observations(report)))
        self.assertNotIn("Look", "\n".join(cli._observations(report | dict(looks=[]))))

    def test_a_reader_that_stops_early_ends_the_command_quietly(self):
        script = "import sys, cli; sys.exit(cli.main(['rules', '--json']))"
        with subprocess.Popen([sys.executable, "-B", "-c", script], cwd=Path(__file__).parent,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            process.stdout.close()
            self.assertEqual(process.stderr.read(), b"")
        self.assertEqual(process.returncode, 0)

    def test_unknown_rule_cannot_inject_another_result(self):
        error = self.command("explain", "missing\nPASS\x1b[0m", "--json", invalid=True)
        self.assertIn("unknown adopted rule", error)
        self.assertNotIn("\nPASS", error)
        self.assertNotIn("\x1b", error)

    def test_unknown_rule_suggests_ids_from_a_word_a_symptom_or_a_typo(self):
        for term, rule in (("contrast", "color-contrast"), ("wrong button", "state-target-size"),
                           ("color-contrst", "color-contrast")):
            with self.subTest(term=term):
                self.assertIn(rule, self.command("explain", term, invalid=True))

    def test_rejected_page_does_not_disclose_credentials(self):
        url = "https://user:credential-canary@127.0.0.1/?token=query-canary"
        error = self.command("check", url, "--json", invalid=True)
        self.assertTrue(error.strip())
        self.assertNotIn("credential-canary", error)
        self.assertNotIn("query-canary", error)

    def _folder(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return Path(folder.name).resolve()

    def test_rejects_nonlocal_or_existing_files_without_disclosing_arguments(self):
        folder = self._folder()
        pattern = folder / "credential-canary.json"
        pattern.write_text("credential-canary", encoding="utf-8")
        page = folder / "new.html"
        private = "https://user:credential-canary@example.org/design.json"
        for args in (("decompose", "unused.html", "--out", str(pattern)),
                     ("decompose", "unused.html", "--out", private),
                     ("decompose", "unused.html", "--out", str(page)),
                     ("compose", private, "--out", str(page)),
                     ("compose", r"\\credential-canary\share\design.json", "--out", str(page)),
                     ("compose", str(pattern), "--out", r"\\?\C:\credential-canary.html"),
                     ("compose", str(pattern), "--out", str(folder / "credential-canary.js"))):
            with self.subTest(args=args):
                error = self.command(*args, "--json", invalid=True)
                self.assertIn("local", error)
                self.assertNotIn("credential-canary", error)
        self.assertEqual(pattern.read_text(encoding="utf-8"), "credential-canary")
        self.assertFalse(page.exists())

    def test_linked_input_and_output_directories_are_rejected_before_reading_or_writing(self):
        folder = self._folder()
        real = folder / "real"
        real.mkdir()
        link = folder / "credential-canary"
        try:
            link.symlink_to(real, target_is_directory=True)
        except (NotImplementedError, OSError):
            self.skipTest("Directory symlinks unavailable")
        (real / "design.json").write_text("credential-canary", encoding="utf-8")
        for source, output in ((link / "design.json", folder / "page.html"),
                               (real / "design.json", link / "page.html")):
            with self.subTest(source=source):
                error = self.command("compose", str(source), "--out", str(output), invalid=True)
                self.assertIn("local", error)
                self.assertNotIn("credential-canary", error)
                self.assertFalse(output.exists())

    def test_invalid_content_and_extra_arguments_do_not_leak_into_diagnostics(self):
        folder = self._folder()
        pattern = folder / "private-canary.json"
        pattern.write_text('{"content":{"title":"private-canary"}}', encoding="utf-8")
        output = folder / "page.html"
        args = ("compose", str(pattern), "--out", str(output), "--json")
        self.assertNotIn("private-canary", self.command(*args, invalid=True))
        errors = StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit) as error:
            cli.main([*args, "https://user:private-canary@example.org/"])
        self.assertEqual(error.exception.code, 2)
        self.assertNotIn("private-canary", errors.getvalue())
        self.assertFalse(output.exists())

    @one_chrome
    def test_empty_static_capture_does_not_create_a_blueprint(self):
        folder = self._folder()
        source, pattern = folder / "source.html", folder / "pattern.json"
        source.write_text("<!doctype html><p hidden>source-canary</p>", encoding="utf-8")
        error = self.command("decompose", str(source), "--out", str(pattern), invalid=True)
        self.assertIn("No usable visible content", error)
        self.assertNotIn("source-canary", error)
        self.assertFalse(pattern.exists())

    @one_chrome
    def test_unknown_paint_does_not_discard_usable_structure_or_look_like_success(self):
        folder = self._folder()
        source, pattern = folder / "source.html", folder / "pattern.json"
        source.write_text('<!doctype html><html lang="en"><title>Page</title><p style="background:linear-gradient(red,blue)">source-canary</p>',
                          encoding="utf-8")
        text = self.command("decompose", str(source), "--out", str(pattern), expected=2)
        self.assertIn("Measurements: source page", text)
        self.assertIn("UNKNOWN at p “source-canary”", text)
        self.assertNotIn("source-canary", pattern.read_text(encoding="utf-8"))
        self.assertTrue(json.loads(pattern.read_text(encoding="utf-8"))["content"]["items"])

    @one_chrome
    def test_failing_page_yields_blank_slots_then_fresh_html_is_measured_after_repairs(self):
        folder = self._folder()
        source, pattern, output = folder / "source.html", folder / "pattern.json", folder / "fresh.html"
        source.write_text("""<!doctype html>
            <style>html{background:#fff;color:#111;font:16px/1.5 Arial} p{color:#eee}</style>
            <h1 id="source-canary">source-canary title</h1><p>source-canary paragraph</p>
            <a href="https://example.org/source-canary">source-canary link</a>
            <input value="source-canary">""", encoding="utf-8")
        raw = self.command("decompose", str(source), "--out", str(pattern), "--json", expected=1)
        template = pattern.read_text(encoding="utf-8")
        self.assertNotIn("source-canary", template + raw)
        report, design = json.loads(raw), json.loads(template)
        self.assertNotIn("blueprint", report)
        self.assertIn("color-contrast", report["rules"])
        listed = json.loads(self.command("rules", "--json"))["rules"]
        self.assertLessEqual(report["rules"].keys(), {row["id"] for row in listed if row["check"] == "in part"})
        self.assertEqual(report["design"]["measured"], "source page")
        self.assertEqual(report["design"]["nodes"], len(design["nodes"]))
        self.assertEqual(report["design"]["styles"], len(design["styles"]))
        self.assertIn("fields", report["design"]["omissions"])
        self.assertEqual(design["content"]["title"], "")
        args = ("compose", str(pattern), "--out", str(output), "--json", "--touch")
        self.command(*args, invalid=True)
        self.assertFalse(output.exists())
        design["content"]["title"] = "Fresh title"
        for item in design["content"]["items"]:
            self.assertEqual(item["text"], "")
            item["text"] = f"Fresh-canary {item['node']}"
            if "href" in item:
                self.assertEqual(item["href"], "")
                item["href"] = "https://example.org/fresh-canary"
        pattern.write_text(json.dumps(design), encoding="utf-8")
        raw = self.command(*args)
        page = output.read_text(encoding="utf-8")
        self.assertNotIn("source-canary", page + raw)
        self.assertIn("Fresh-canary", page)
        self.assertIn("https://example.org/fresh-canary", page)
        self.assertNotIn("fresh-canary", raw.lower())
        generated = json.loads(raw)
        self.assertEqual(generated["design"]["measured"], "generated HTML")
        self.assertTrue(generated["design"]["adjustments"])
        self.assertEqual(generated["design"]["omissions"], design["omissions"])
        self.assertIn("touch", generated["scope"])
        self.assertGreaterEqual(generated["counts"]["text_runs"], 3)
        self.assertEqual(generated["counts"]["targets"], 1)
        self.assertEqual(generated["counts"]["FAIL"], 0)
        self.assertTrue(generated["observations"])
        self.assertNotIn("state-target-size", generated["rules"])
        self.assertIn("state-focus-visible", generated["rules"])
        self.command(*args, invalid=True)
        self.assertEqual(output.read_text(encoding="utf-8"), page)

    def test_unknown_does_not_hide_a_measured_failure_and_review_stays_open(self):
        self.assertEqual(cli._check_exit(dict(FAIL=1, UNKNOWN=2, REVIEW=3)), 1)
        self.assertEqual(cli._check_exit(dict(FAIL=0, UNKNOWN=2, REVIEW=3)), 2)
        self.assertEqual(cli._check_exit(dict(FAIL=0, UNKNOWN=0, REVIEW=3)), 0)
