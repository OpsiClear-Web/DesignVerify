import json
import os
import re
import shlex
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import yaml

import catalog
import cli
import cli_ops
import decisions
import ledger
import measurement
import pagecheck
from test_browser import one_chrome, printed, share_catalogue, started_without_uv
from test_ledger import linked_path


class ReleaseTests(unittest.TestCase):
    def test_every_install_command_names_the_packaged_release(self):
        root = Path(__file__).resolve().parents[1]
        release = re.search(r'^version = "(.+)"$', (root / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1]
        pages = (*root.glob("*.md"), *root.glob("*.html"), *root.glob("docs/*.md"), *root.glob("skills/**/*.md"))
        for page in pages:
            pins = re.findall(r"git\+https://github\.com/OpsiClear-Web/DesignVerify(\S*)", page.read_text(encoding="utf-8"))
            for pin in pins:
                self.assertEqual(pin, f"@v{release}", page.relative_to(root))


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
        self.assertIn(f"Intent check: {rule['intent_guidance']}", text)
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
        # Two pieces of text in one element are one place.
        findings += (findings[0] | dict(where=f"button#undo [childNodes[{n}]]", observed="20 by 20 CSS px") for n in (2, 4))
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
        fields = dict(status="UNKNOWN", rule="color-contrast", where="input", places=["input", "select", "p [childNodes[0]]", "p [childNodes[2]]"],
                      observed="?", reason="field", scheme="light")
        # This is about the page. No element of it was missed.
        note = dict(status="UNKNOWN", rule="color-contrast", where="document", places=["document"], observed="?", reason="resources")
        styles, scripts = (note | dict(reason=lost) for lost in ("styles", "scripts"))
        for measured, unread, findings, headline in (
                (0, 28, [fields], "No text could be measured (0 of 28)"), (0, 28, [small, fields], "No text could be measured (0 of 28), 2 to review"),
                (0, 5, [failed, fields], "1 failed, 3 not measured"), (3, 0, [], "Nothing failed"), (3, 0, [note], "Nothing failed"),
                (3, 0, [failed | dict(status="REVIEW"), styles], "Nothing failed, 1 to review, some CSS missing"),
                (3, 0, [fields | dict(reason="styles"), styles], "Nothing failed, 3 not measured, some CSS missing"),
                (3, 10, [failed, small, fields, fields | dict(scheme="dark"), note], "1 failed, 2 to review, 6 not measured"),
                # A page that scripts build may be an empty shell without them.
                (3, 0, [scripts, small], "Nothing failed without the page's scripts, 2 to review"),
                (3, 0, [scripts, styles, failed], "1 failed, some CSS missing, scripts not run"), (0, 0, [scripts], "No text could be measured, scripts not run")):
            with self.subTest(headline):
                counts = dict(text_runs=measured, text_unmeasured=unread, targets=0, FAIL=0, UNKNOWN=0, REVIEW=0)
                # However much was measured, most rules weren't.
                self.assertEqual(next(cli._observations(dict(scope="", counts=counts, findings=findings, rules_not_tested=180))),
                                 headline + ", 180 rules not tested")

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

    def test_grants_require_static_public_pixel_checks_without_echoing_urls(self):
        asset = "https://cdn.invalid/theme?key=private-canary"
        target = "https://page.invalid/"
        for option in (("--asset", asset), ("--asset-plan", "private-canary.json")):
            for flags in ((), ("--pixels", "--live")):
                errors = StringIO()
                with redirect_stderr(errors), self.assertRaises(SystemExit):
                    cli.main(["check", target, *option, *flags])
                self.assertNotIn("private-canary", errors.getvalue())
        for source, url in (("local.html", asset), (target, "https://private-canary@cdn.invalid/logo.png")):
            error = self.command("check", source, "--pixels", "--asset", url, "--json", invalid=True)
            self.assertIn("--asset", error)
            self.assertNotIn("private-canary", error)

    def test_asset_plan_requires_a_remote_static_page_and_a_new_private_file(self):
        folder = self._folder()
        plan = folder / "private-canary.json"
        for source, args in (("local.html", ()), ("http://page.invalid/", ()), ("https://page.invalid/", ("--root", "."))):
            error = self.command("check", source, "--pixels", "--asset-plan", str(plan), *args, "--json", invalid=True)
            self.assertIn("--asset-plan", error)
            self.assertNotIn("private-canary", error)
            self.assertFalse(plan.exists())
        plan.write_bytes(b"private-canary")
        for name in (str(plan), str(plan.with_suffix(".txt")), r"\\private-canary\share\plan.json"):
            error = self.command("check", "https://page.invalid/", "--pixels", "--asset-plan", name, "--json", invalid=True)
            self.assertIn("local", error)
            self.assertNotIn("private-canary", error)
        self.assertEqual(plan.read_bytes(), b"private-canary")

    def test_asset_plan_keeps_queries_out_of_reports_and_cannot_overwrite_a_racing_file(self):
        folder = self._folder()
        plan, report = folder / "private-canary.json", folder / "check.html"
        sheet = "https://cdn.invalid/stylesheet?key=private-canary"
        target = "https://cdn.invalid/v2/stylesheet?key=target-canary"
        font = "https://cdn.invalid/face.ttf?key=font-canary"
        args = ("check", "https://page.invalid/", "--pixels", "--asset", sheet, "--asset-plan", str(plan),
                "--json", "--include-names")

        def inspect(*_, _asset_plan, **options):
            _asset_plan.update(candidates=dict(stylesheet=[target], font=[font], image=[]),
                               failed_grants=dict(stylesheet=[sheet], font=[], image=[]))
            if not options.get("screenshot"):
                plan.write_bytes(b"concurrent writer")
            return dict(scope="Static", counts=dict(FAIL=1, UNKNOWN=0, REVIEW=0, text_runs=1, targets=0),
                        looks=[], names={}, findings=[dict(status="FAIL", rule="color-contrast", where="p",
                                                         observed="2:1", expected="4.5:1", next="Darken the text.")])

        with patch("pagecheck.inspect_page", inspect):
            raw = self.command(*args, "--report", str(report), expected=1)
            self.assertNotIn("-canary", raw + report.read_text(encoding="utf-8"))
            self.assertEqual(json.loads(raw)["verdict"], "failed")
            private = json.loads(plan.read_text(encoding="utf-8"))
            self.assertEqual(private["candidates"], dict(stylesheet=[target], font=[font], image=[]))
            self.assertEqual(private["failed_grants"]["stylesheet"], [sheet])
            plan.unlink()
            self.assertNotIn("private-canary", self.command(*args, invalid=True))
            self.assertEqual(plan.read_bytes(), b"concurrent writer")

    def test_saved_grants_do_not_authorize_a_recheck(self):
        folder = self._folder()
        before = folder / "before.json"
        mode = measurement.settings(pixels=True, asset_digest=sha256(b"approved inputs").hexdigest())
        before.write_text(json.dumps({"findings": [], "measurement": {"settings": mode}}), encoding="utf-8")
        error = self.command("verify-fix", "local.html", "--before", str(before), "--pixels", "--json", invalid=True)
        self.assertIn("--asset", error)
        mode["assets"] = ["https://cdn.invalid/private-canary"]
        before.write_text(json.dumps({"findings": [], "settings": mode}), encoding="utf-8")
        error = self.command("verify-fix", "local.html", "--before", str(before), "--pixels", "--json", invalid=True)
        self.assertIn("--asset", error)
        self.assertNotIn("private-canary", error)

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
        link = linked_path(folder / "credential-canary", real)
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
        self.assertEqual(cli_ops._check_exit(dict(FAIL=1, UNKNOWN=2, REVIEW=3)), 1)
        self.assertEqual(cli_ops._check_exit(dict(FAIL=0, UNKNOWN=2, REVIEW=3)), 2)
        self.assertEqual(cli_ops._check_exit(dict(FAIL=0, UNKNOWN=0, REVIEW=3)), 0)


class MeasurementTests(unittest.TestCase):
    def test_unavailable_coverage_is_not_zero_or_complete(self):
        saved = measurement.summarize({"counts": {"FAIL": 2, "UNKNOWN": 1}})
        self.assertEqual(saved["counts"]["FAIL"], 2)
        self.assertEqual(saved["status"], "failed")
        self.assertFalse(saved["complete"])
        self.assertIsNone(saved["text_runs"])
        self.assertIsNone(saved["targets_unmeasured"])
        self.assertEqual(saved["settings"], {})
        self.assertEqual(measurement.summarize(None)["status"], "incomplete")
        coverage = dict(complete=True, targets=1, targets_unmeasured=0, text_runs=1, text_unmeasured=0)
        self.assertEqual(measurement.summarize({"counts": coverage})["status"], "incomplete")

    def test_skipped_reviews_and_detector_gaps_are_independent(self):
        counts = dict(complete=True, text_runs=3, text_unmeasured=0, text_skipped=2, targets=2, targets_unmeasured=0)
        review = dict(status="REVIEW", rule="color-contrast", reason="skipped")
        page = dict(counts=counts, findings=[
            dict(review, disposition="exempt", disposition_reason="Natively disabled."),
            dict(review, disposition="exempt"),  # No supporting evidence.
            dict(review, disposition="intentional", disposition_reason="Reserved padding.", rule="space-no-overlap"),
        ])
        sample = measurement.summarize(page)
        self.assertEqual(sample["reviews"], dict(exempt=1, intentional=1, unresolved=1))
        self.assertEqual(sample["status"], "review")
        self.assertTrue(sample["complete"])
        self.assertEqual(sample["text_skipped"], 2)
        self.assertEqual(sample["gaps"], [])

        page["findings"] = []
        self.assertEqual(measurement.summarize(page)["status"], "no_fault_observed")
        self.assertFalse(measurement.summarize(dict(page, counts=dict(counts, targets_unmeasured=1)))["complete"])
        ui = dict(counts=dict(complete=False, text_runs=40, targets=7), findings=[])
        self.assertEqual(measurement.summarize(page, ui)["status"], "incomplete")
        ui["findings"] = [dict(status="UNKNOWN", reason="media", state=state, rule="shape-text-alternatives")
                          for state in ("state:cart", "state:order")]
        page["findings"].append(dict(status="FAIL", rule="color-contrast", places=["a", "b"]))
        sample = measurement.summarize(page, ui)
        self.assertEqual(sample["status"], "failed")
        self.assertFalse(sample["complete"])
        self.assertEqual(sample["counts"], dict(FAIL=1, REVIEW=0, UNKNOWN=2))
        self.assertEqual(sample["gaps"], [dict(reason="media", count=2, states=["state:cart", "state:order"])])
        self.assertEqual((sample["text_runs"], sample["targets"]), (3, 2))

    def test_step_identity_binds_values_and_order_not_yaml_spelling(self):
        import livecheck

        data = b'- name: draft\n  fill: "#email"\n  value: private-input\n- name: done\n  click: "#confirm"\n'
        steps = livecheck.parse_steps(data)
        alternative = livecheck.parse_steps(b'[{value: private-input, fill: "#email", name: draft}, {click: "#confirm", name: done}]')
        mode = measurement.settings(live=True, steps=steps)
        self.assertEqual(mode, measurement.settings(live=True, steps=alternative))
        self.assertNotEqual(mode, measurement.settings(live=True, steps=steps[::-1]))
        self.assertNotEqual(mode, measurement.settings(live=True, steps=livecheck.parse_steps(data.replace(b"private", b"other"))))
        self.assertNotIn("private-input", json.dumps(mode))
        self.assertNotIn("#email", json.dumps(mode))


class FirstAuditTests(unittest.TestCase):
    """Someone has one HTML file and has never heard of a brief."""

    @classmethod
    def setUpClass(cls):
        share_catalogue(cls)

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.folder = Path(folder.name).resolve()
        os.chdir(self.folder)
        started_without_uv(self)
        self.page = self.folder / "my site" / "order form.html"
        self.page.parent.mkdir()
        self.page.write_text("<p>Due today</p>", encoding="utf-8")
        self.findings = [
            dict(status="FAIL", rule="color-contrast", where=f"p:nth-child({n})", observed=f"{n}.5:1", expected="at least 4.5:1", next="Darken the text.")
            for n in range(5)]
        self.findings += (
            dict(status="REVIEW", rule="state-target-size", where="a", observed="box 18 × 18 CSS px", expected="24", next="Try it."),
            dict(status="REVIEW", rule="state-focus-visible", where="document", observed="keyboard interaction not exercised", expected="", next=""),
            dict(status="UNKNOWN", rule="color-contrast", where="input", observed="form field paint", expected="", next="", reason="field"))
        self.looks = [dict(look="monochrome", says="It is grey.")]

        def inspect(page, profile, *, touch=False, root=None, looks=(), pixels=False):
            self.touch, self.root, counts = touch, root, dict(FAIL=0, REVIEW=0, UNKNOWN=0, text_runs=6, targets=1)
            for row in self.findings:
                counts[row["status"]] += 1
            return dict(findings=self.findings, looks=self.looks, names={"a": "a “Order”"}, scope="Static page", counts=counts)

        mocked = patch("pagecheck.inspect_page", inspect)
        mocked.start()
        self.addCleanup(mocked.stop)

    def run_command(self, *args, expected):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = cli.main(args)
        self.assertEqual(code, expected, output.getvalue())
        return output.getvalue()

    def first(self, *args, expected=1):
        return self.run_command("audit", "my site/order form.html", *args, expected=expected)

    def follow(self, text, expected):
        """Do what the last line says, and nothing else."""
        program, *args = printed(text)
        self.assertEqual(program, "designverify")
        return self.run_command(*args, expected=expected)

    def test_unassisted_check_cannot_suppress_findings_using_a_granted_baseline(self):
        baseline = self.folder / "before.json"
        mode = measurement.settings(pixels=True, asset_digest=sha256(b"approved inputs").hexdigest())
        baseline.write_text(json.dumps({"findings": self.findings, "measurement": {"settings": mode}}), encoding="utf-8")
        raw = self.run_command("check", str(self.page), "--pixels", "--baseline", str(baseline), "--json", expected=2)
        self.assertIn("--asset", json.loads(raw)["error"])

    def test_compact_check_baselines_round_trip_between_cli_and_mcp(self):
        import mcp_server

        self.findings[0].update(scheme="dark", state="receipt", entity_id="invoice", places=["p:nth-child(0)", "p.total"])
        self.findings[-3].update(disposition="exempt", disposition_reason="Inline link in a sentence.")
        self.findings[-1]["state"] = "entry"
        args = ("check", str(self.page), "--summary", "--json")
        raw = self.run_command(*args, expected=1)
        baseline = self.folder / "baseline.json"
        baseline.write_text(raw, encoding="utf-8")
        full = json.loads(raw)
        rows = full["findings"]
        self.assertEqual(rows[0]["state"], "receipt")
        self.assertEqual(rows[0]["entity_id"], "invoice")
        self.assertEqual(rows[0]["places"], ["p:nth-child(0)", "p.total"])
        self.assertEqual(rows[-3]["disposition"], "exempt")
        self.assertEqual(rows[-3]["disposition_reason"], "Inline link in a sentence.")

        state = mcp_server.ServerState()
        request = {"target": str(self.page), "summary": True}
        result, error = mcp_server.call_tool("check_page", dict(request, baseline_path=str(baseline)), state)
        self.assertFalse(error, result)
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["counts"]["FAIL"], 0)
        self.assertEqual(result["counts"]["UNKNOWN"], 0)
        self.assertIn("exit_code", result["baseline"]["filtered"])
        self.assertEqual(result["verdict"], "failed")
        self.assertEqual(result["rules_not_tested"], full["rules_not_tested"])
        sample = result["measurement"]
        self.assertEqual(sample, full["measurement"])
        self.assertEqual(sample["counts"], dict(FAIL=5, REVIEW=2, UNKNOWN=1))
        self.assertEqual(sample["status"], "failed")
        self.assertFalse(sample["complete"])
        self.assertEqual(sample["reviews"]["exempt"], 1)
        self.assertEqual(sample["gaps"], [dict(reason="field", count=1, states=["entry"])])

        options = ("--baseline", str(baseline))
        text = self.run_command("check", str(self.page), *options, expected=0)
        self.assertNotIn("Nothing failed", text)
        self.assertIn("5 FAIL, 2 REVIEW, 1 UNKNOWN", text)
        self.assertIn("New findings only: 0 FAIL, 0 REVIEW, 0 UNKNOWN", text)
        self.assertIn("9 already present and hidden", text)
        self.assertIn("field × 1 (entry)", text)
        diagnosed = json.loads(self.run_command(*args, *options, "--diagnose", expected=0))
        self.assertEqual(diagnosed["diagnosis"]["counts"]["FAIL"], 5)
        self.assertEqual(diagnosed["diagnosis"]["measurement"], sample)

        compact, error = mcp_server.call_tool("check_page", request, state)
        self.assertFalse(error, compact)
        self.assertEqual(compact["findings"], rows)
        self.assertEqual(compact["findings"][-1]["state"], "entry")
        self.assertEqual(compact["findings"][-1]["reason"], "field")
        self.assertEqual(compact["findings"][0]["scheme"], "dark")
        baseline.write_text(json.dumps(compact), encoding="utf-8")
        self.findings[0]["scheme"] = "light"
        self.findings[-1]["reason"] = "resources"
        changed = json.loads(self.run_command(*args, "--baseline", str(baseline), expected=1))
        self.assertEqual([f["status"] for f in changed["findings"]], ["FAIL", "UNKNOWN"])

    def test_preserved_reviews_have_their_own_evidence_not_a_shared_fix(self):
        row = dict(rule="space-no-overlap", status="REVIEW", observed="button inside field",
                   expected="clear input area", next="Move the button.")
        self.findings[:] = [
            row | dict(where="#first", disposition="intentional", disposition_reason="Reserved end padding."),
            row | dict(where="#second", disposition="intentional", disposition_reason="Reserved start padding."),
        ]
        text = self.run_command("check", str(self.page), expected=0)
        self.assertNotIn("Move the button.", text)
        self.assertNotIn("Remedy:", text)
        self.findings.append(row | dict(where="#other"))
        check = self.run_command("check", str(self.page), expected=0)
        for text in (self.first(expected=2), check):
            self.assertIn("intentional", text)
            self.assertIn("Reserved end padding.", text)
            self.assertIn("Reserved start padding.", text)
            self.assertIn("unresolved", text)
            for where in ("#first", "#second", "#other"):
                self.assertIn(where, text)
        self.assertEqual(check.count("Move the button."), 1)

    def test_glance_shows_why_skipped_disabled_text_is_exempt(self):
        self.findings[:] = [dict(rule="color-contrast", status="REVIEW", where="button", reason="skipped",
                                 observed="disabled text", expected="readable when active", next="Check active state.",
                                 disposition="exempt", disposition_reason="Native disabled state applies.")]
        text = self.first(expected=2)
        self.assertIn("Native disabled state applies.", text)
        self.assertIn("exempt", text)
        self.assertNotIn("Fix:", text)

    def test_it_leads_with_the_faults_and_ends_with_one_command(self):
        text = self.first()
        lines = text.splitlines()
        self.assertRegex(lines[0], r"^5 failed, 1 to review, 1 not measured, \d+ rules not tested$")
        self.assertIn("    Measured 2.5:1; expected at least 4.5:1. At p:nth-child(2)\n    and 2 more like this\n    Fix: Darken the text.\n", text)
        self.assertIn("At a “Order”", text)
        self.assertIn("What this couldn't measure\n  form field paint. At input\n", text)
        self.assertNotIn("keyboard", text)
        self.assertIn("Nothing is verified yet", text)
        self.assertEqual(shlex.split(lines[lines.index("For the reasons, remedies and sources, run:") + 1]),
                         ["designverify", "check", "my site/order form.html"])
        self.assertEqual(text.count("designverify audit"), 1)
        self.assertEqual(printed(text), ["designverify", "audit", "my site/order form.html", "--for", "brief.yaml", "--start", "evidence.yaml"])

    def test_a_file_that_did_not_load_is_named(self):
        self.findings.append(dict(status="UNKNOWN", rule="color-contrast", where="document", observed="resource blocked or unavailable",
                                  expected="", next="", reason="resources"))
        self.assertIn("\n  Files that didn't load, such as pictures, media or frames\n", self.first())
        self.page.write_text('<img src="phone.png"><link rel="stylesheet" href="look/site.css"><img src="https://example.org/a.png">', encoding="utf-8")
        text = self.first()
        self.assertRegex(text.splitlines()[0], "^5 failed, 1 to review, 1 not measured, ")
        self.assertIn("What this couldn't measure\n"
                      "  Missing beside the page: look/site.css. Visitors may see the page without some of its styles.\n"
                      "  Missing beside the page: phone.png. Visitors may see a broken picture.\n"
                      "  Not loaded: https://example.org/a.png (remote)\n", text)
        self.assertNotRegex(text, "resource blocked|Files that didn't load")
        self.assertIn("\nMissing beside the page: phone.png. Visitors may see a broken picture.\n",
                      self.run_command("check", "my site/order form.html", expected=1))
        self.assertIn("\nMissing from the --root folder: my site/phone.png. Visitors may see a broken picture.\n",
                      self.run_command("check", "my site/order form.html", "--root", ".", expected=1))
        # JSON from `check` never quotes the page.
        self.assertNotIn("phone.png", self.run_command("check", "my site/order form.html", "--json", expected=1))

    def test_a_page_with_scripts_gets_advice_about_them(self):
        self.findings.append(dict(status="UNKNOWN", rule="color-contrast", where="document", observed="page scripts were not run",
                                  expected="", next="", reason="scripts"))
        self.assertIn(f"\n  {ledger.SCRIPTED}\n", self.first())

    def test_files_from_above_the_page_lead_to_commands_with_root(self):
        site = self.folder / "home" / "site"
        for name in ("views/cases.html", "assets/app.css", "views/own/app.js", "site.css", "../above.css"):
            path = site / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
        style = '<link rel="stylesheet" href="%s">'
        os.chdir(site)
        with patch("ledger.os.path.expanduser", return_value=str(self.folder / "home")):
            for markup, root in ((style % "../site.css", "."), (style % "/assets/app.css", "."), (style % "/own/app.js", "views"),
                                 (style % "/own/app.js" + style % "../site.css" + style % "/assets/app.css", "."),
                                 (style % "../gone.css", None), (style % "https://example.org/x.css", None), ("<p>See ../site.css</p>", None),
                                 # A home folder holds too much to suggest.
                                 (style % "../../above.css", None)):
                with self.subTest(markup):
                    (site / "views" / "cases.html").write_text(markup, encoding="utf-8")
                    text = self.run_command("audit", "views/cases.html", expected=1)
                    given = [] if root is None else ["--root", root]
                    self.assertEqual(printed(text), ["designverify", "audit", "views/cases.html", *given, "--for", "brief.yaml", "--start", "evidence.yaml"])
                    self.assertEqual("which this left out" in text, bool(given))
                    check = next(line for line in text.splitlines() if " check " in line)
                    self.assertEqual(shlex.split(check), ["designverify", "check", "views/cases.html", *given])
        # Someone who gives --root keeps it in every command, and gets no other suggestion.
        (site / "views" / "cases.html").write_text(style % "../site.css", encoding="utf-8")
        text = self.run_command("audit", str(site / "views" / "cases.html"), "--root", str(site), expected=1)
        self.assertEqual(self.root, str(site))
        self.assertNotIn("left out", text)
        self.assertEqual(printed(text)[3:5], ["--root", str(site)])
        with patch("cli_ops.os.open", side_effect=PermissionError):
            Path("brief.yaml").unlink()
            text = self.run_command("audit", "views/cases.html", "--root", ".", expected=1)
        self.assertEqual(printed(text)[2:], [str(site / "views" / "cases.html"), "--root", str(site)])

    def test_every_command_describes_root_in_the_same_words(self):
        said = set()
        for command in "check", "audit", "decompose":
            with redirect_stdout(StringIO()) as shown, self.assertRaises(SystemExit):
                cli.main([command, "--help"])
            said.add(re.search(r"--root DIR +(.*?)(?= --|$)", " ".join(shown.getvalue().split()))[1])
        self.assertEqual(len(said), 1, said)

    def test_a_brief_that_says_touch_sets_the_size_limit_from_the_start(self):
        context = dict(platform="mobile", product="form", density="regular", audience="general", theme="light", input=["touch"])
        for given, touch in ((context, True), (context | dict(input=["mouse"]), False), (context | dict(theme="blue"), False)):
            Path("brief.yaml").write_text(json.dumps(dict(context=given)), encoding="utf-8")
            text = self.first()
            self.assertIs(self.touch, touch)
            self.assertEqual("--touch" in text, touch)

    def test_nothing_failed_is_still_unverified(self):
        self.findings.clear()
        text = self.first(expected=2)
        self.assertRegex(text, r"\ANothing failed, \d+ rules not tested\n")
        self.assertNotIn("fix", text)

    def test_live_commands_replay_the_versioned_steps_beside_a_custom_brief(self):
        brief = Path("my site/order brief.yaml")
        brief.write_text("context: {platform: mobile, product: form, density: regular, audience: general, theme: light, input: [touch]}\n",
                         encoding="utf-8")
        path = Path("order steps.yaml")
        data = b'- name: receipt\r\n  click: "#pay"\r\n  fill: "#email"\r\n  value: private-input\r\n'
        path.write_bytes(data)
        static = json.loads(self.run_command("check", str(self.page), "--json", expected=1))

        def live(page, profile, *, steps, **options):
            report = pagecheck.inspect_page(page, profile, **options)
            report["live_rules"] = ["time-layout-shift"]
            report["findings"] = [dict(row, state=steps[0]["name"]) for row in report["findings"]]
            return report

        copy = ledger.copy

        def swap(contents, folder):
            path.write_bytes(data.replace(b"receipt", b"cart"))
            copy(contents, folder)

        with patch("livecheck.inspect_live", live):
            glance = self.first("--brief", str(brief), "--live", "--steps", str(path))
            check = next(line for line in glance.splitlines() if " check " in line)
            measured = json.loads(self.follow(check + " --json --summary", 1))
            self.assertTrue(self.touch)
            mode = measured["measurement"]["settings"]
            self.assertTrue(mode["live"] and mode["pixels"] and mode["ax"] and mode["touch"])
            self.assertNotIn("private-input", json.dumps(measured))
            self.assertNotIn("#email", json.dumps(measured))
            self.assertEqual(measured["rules_not_tested"], static["rules_not_tested"] - 1)
            started = self.follow(glance.rstrip() + " --with-check", 2)
            evidence = brief.with_name("evidence.yaml").read_bytes()
            self.assertIn(b"# check: FAIL", evidence)
            version = yaml.safe_load(evidence)["version"]
            self.assertEqual(version["steps"], sha256(data).hexdigest())
            with patch("ledger.copy", swap):
                report = json.loads(self.follow(started.rstrip() + " --only failed --json", 1))
        self.assertEqual(report["version"], version)
        self.assertEqual(report["measurement"]["settings"], mode)
        self.assertIn("steps", mode)
        self.assertNotIn("private-input", json.dumps(report))
        self.assertEqual(report["failed"][0]["findings"][0]["state"], "receipt")

    def test_the_printed_commands_alone_lead_to_a_verdict(self):
        text = self.first("--pixels")
        brief = Path("brief.yaml")
        # Type the first choice after each colon, and say yes to one thing in each list.
        filled = re.sub(r"^(  \w+: )( +# )([\w-]+)(?=,| or | for )", r"\1\3\2\3", brief.read_text(encoding="utf-8"), flags=re.M)
        filled = re.sub(r"^(  product: )(.+\n +#   )([\w-]+)(?=: )", r"\1\3\2\3", filled, flags=re.M)
        for yes in ("mouse", "search"):
            filled = filled.replace(f"#- {yes}", f"- {yes}")
        brief.write_text(filled, encoding="utf-8")
        text = self.follow(text, 2)
        self.assertEqual(yaml.safe_load(Path("evidence.yaml").read_bytes())["version"]["mode"], "pixels")
        self.assertIn("Someone who didn't make the design", text)
        text = self.follow(text, 1)
        self.assertTrue(text.startswith("Verdict: failed\n"))
        self.page.write_text("<p>Fixed</p>", encoding="utf-8")
        self.findings.clear()
        text = self.follow(text, 2)
        self.assertEqual(sorted(path.name for path in self.folder.glob("*.yaml")), ["brief.yaml", "evidence-2.yaml", "evidence.yaml"])
        text = self.follow(text, 2)
        self.assertTrue(text.startswith("Verdict: unverified\n"))
        self.assertIn("settle what is still open in evidence-2.yaml", text)

    def test_the_brief_asks_for_every_field_and_offers_only_answers_that_count(self):
        self.first()
        text = Path("brief.yaml").read_text(encoding="utf-8")
        self.assertEqual(yaml.safe_load(text)["context"], dict.fromkeys((*decisions._CONTEXT, "input", *decisions._OPTIONAL)))
        for question in decisions.QUESTIONS:
            self.assertRegex(text, rf"\n(  {question}:|    #- {question} ) +# \S")
        for choice in {*sum(map(tuple, decisions._CONTEXT.values()), ()), *decisions._STYLES, *sum(decisions.TASKS.values(), ())}:
            self.assertRegex(text, rf"#.*\b{choice}\b")
        self.assertRegex(text, "#- monochrome .*This page measures as monochrome")
        every = yaml.safe_load(text.replace("#- ", "- "))["context"]
        chosen = dict(platform="mobile", product="reader", density="regular", audience="general", theme="light")
        given = {key: value for key, value in (every | chosen).items() if value is not None}
        self.assertEqual(decisions.context_from({"context": given}, catalog.load_bundle("default")["decisions"])["look"], every["look"])

    def test_an_existing_brief_is_never_overwritten(self):
        brief = Path("brief.yaml")
        Path("evidence.yaml").write_text("{}", encoding="utf-8")
        good = "context: {platform: desktop, product: form, density: regular, audience: general, theme: light, input: [mouse]}\n"
        for text, said in ((good, "Check that it describes this page."), ("- platform: desktop\n", "The brief needs `context:` at the top"),
                           ("context:\n  platform:\n  theme: dark\n", "The brief still needs platform (desktop or mobile)")):
            with self.subTest(text):
                brief.write_text(text, encoding="utf-8")
                report = self.first()
                self.assertEqual(brief.read_text(encoding="utf-8"), text)
                self.assertEqual(report.count("was already here"), 1)
                self.assertIn(said, report)
                self.assertEqual(printed(report)[-4:], ["--for", "brief.yaml", "--start", "evidence-2.yaml"])

    def test_where_no_brief_can_be_written_the_faults_still_show(self):
        with patch("cli_ops.os.open", side_effect=PermissionError):
            text = self.first()
        self.assertTrue(text.startswith("5 failed"))
        self.assertIn("Couldn't write brief.yaml here", text)
        self.assertEqual(printed(text), ["designverify", "audit", str(self.page)])
        self.assertFalse(Path("brief.yaml").exists())

    def test_a_brief_that_is_no_use_gives_one_line_that_says_why(self):
        for text, said in (("", "empty"), ("notes about the page", "needs `context:`"), ("- platform: desktop", "needs `context:`"),
                           ("context: desktop", "below `context:`"), ("context:\n  platform:desktop\n  product: form\n", "isn't valid YAML near line 3"),
                           ("context:\n\tplatform: desktop\n", "isn't valid YAML near line 2"), ("context:\n", "still needs platform")):
            with self.subTest(text):
                Path("brief.yaml").write_text(text, encoding="utf-8")
                error = self.first("--for", "brief.yaml", "--start", "evidence.yaml", expected=2)
                self.assertRegex(error, r"\Adesignverify: .+\n\Z")
                self.assertIn(said, error)
                self.assertFalse(Path("evidence.yaml").exists())
        self.assertIn("no such brief", self.first("--for", "other.yaml", expected=2))

    def test_a_missing_page_is_called_missing(self):
        for page in ("order.html", "no site/order.html"):
            self.assertIn("There is no such file", self.run_command("audit", page, expected=2))
        self.assertFalse(Path("brief.yaml").exists())

    def test_evidence_without_a_brief_is_a_usage_error(self):
        for option in ("--start", "--evidence"):
            with self.subTest(option), redirect_stderr(StringIO()) as errors, self.assertRaises(SystemExit) as error:
                cli.main(["audit", "my site/order form.html", option, "evidence.yaml"])
            self.assertEqual(error.exception.code, 2)
            self.assertIn("--for", errors.getvalue().splitlines()[-1])
        with redirect_stderr(StringIO()) as errors, self.assertRaises(SystemExit):
            cli.main(["audit", "my site/order form.html", "--for", "brief.yaml", "--recommended"])
        self.assertIn("--recommended needs --start", errors.getvalue().splitlines()[-1])

    def test_json_says_where_the_brief_is_and_gives_no_advice(self):
        report = json.loads(self.first("--json"))
        self.assertEqual((report["brief"], report["written"], report["verdict"]), (str(self.folder / "brief.yaml"), True, "failed"))
        self.assertEqual(len(report["findings"]), len(self.findings))
        self.assertFalse({"next", "names", "check", "unloaded", "above"} & report.keys())
        self.assertIs(json.loads(self.first("--json"))["written"], False)

    def test_the_next_command_is_written_the_way_this_one_was_started(self):
        repository = "https://github.com/OpsiClear-Web/DesignVerify"
        git = dict(vcs="git", commit_id="0" * 40)
        for origin, expected in (
                (dict(url=repository, vcs_info=git | dict(requested_revision="v1.1.0")), ["uvx", "--from", f"git+{repository}@v1.1.0", "designverify"]),
                (dict(url=repository, vcs_info=git), ["uvx", "--from", f"git+{repository}", "designverify"]),
                (dict(url="file:///C:/My%20tools/DesignVerify", dir_info={}), ["uvx", "--from", "file:///C:/My%20tools/DesignVerify", "designverify"]),
                (dict(url=catalog.ROOT.as_uri(), dir_info=dict(editable=True)), ["uv", "run", "--project", str(catalog.ROOT), "designverify"]),
                (dict(url="https://ana:****@example.org/DesignVerify", vcs_info=git), ["designverify"]), (None, ["designverify"])):
            installed = SimpleNamespace(read_text=lambda name: origin and json.dumps(origin))
            with self.subTest(origin), patch("cli_ops.distribution", return_value=installed):
                self.assertEqual(shlex.split(cli_ops._launcher()), ["designverify"])
                with patch.dict(os.environ, UV="uv"):
                    self.assertEqual(shlex.split(cli_ops._launcher()), expected)
                    os.chdir(catalog.ROOT / "tools")
                    if expected[0] == "uv":
                        self.assertEqual(cli_ops._launcher(), "uv run designverify")
                    os.chdir(self.folder)

    def test_a_shell_reads_a_printed_path_as_it_was_typed(self):
        for name in ("page.html", "order form.html", "R&D (draft); 1,2.html", "../it's.html", "@home.html", "C:\\My site\\page.html"):
            with self.subTest(name):
                run = subprocess.run(f'"{sys.executable}" -c "import sys; print(sys.argv[1])" {cli_ops._quoted(name)}', shell=True,
                                     capture_output=True, encoding="utf-8")
                self.assertEqual(run.stdout.strip(), name, run.stderr)

    def test_check_accepts_pixels_live_and_rejects_steps_without_live(self):
        self.assertTrue(cli._arguments(["check", "page.html", "--pixels"]).pixels)
        self.assertTrue(cli._arguments(["check", "page.html", "--live"]).live)
        self.assertEqual(cli._arguments(["check", "page.html", "--live", "--steps", "flow.yaml"]).steps, "flow.yaml")
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            cli._arguments(["check", "page.html", "--steps", "flow.yaml"])

    def test_audit_glance_sorts_by_severity_and_prints_detected_looks(self):
        text = self.first()
        self.assertIn("\nLook\n  Monochrome: It is grey.\n", text)
        self.assertLess(text.index("Failed\n"), text.index("To review\n"))
        self.assertLess(text.index("To review\n"), text.index("What this couldn't measure\n"))

    def test_include_names_is_opt_in_and_default_json_still_strips_names(self):
        default_report = json.loads(self.first("--json"))
        self.assertNotIn("names", default_report)
        self.assertNotIn("next_action", default_report)
        for finding in default_report["findings"]:
            self.assertNotIn("where_label", finding)
        opted_in = json.loads(self.first("--json", "--include-names"))
        self.assertIn("names", opted_in)
        self.assertIn("next_action", opted_in)
        self.assertEqual(set(opted_in["next_action"]), {"command", "suggested_root", "unloaded"})
        labelled = [f for f in opted_in["findings"] if f["where"] == "a"]
        self.assertTrue(labelled and labelled[0]["where_label"] == "a “Order”")

    def test_audit_summary_and_only_filter_sections(self):
        brief = Path("brief.yaml")
        brief.write_text(
            "context: {platform: desktop, product: form, density: regular, audience: general, theme: light, input: [mouse]}\n",
            encoding="utf-8",
        )
        self.findings[-3].update(disposition="exempt", disposition_reason="Inline link in prose.")
        summary = json.loads(self.first("--for", "brief.yaml", "--summary", "--json"))
        self.assertTrue(summary["summary"])
        self.assertIn("verdict", summary)
        self.assertIn("counts", summary)
        self.assertNotIn("rules", summary)
        self.assertNotIn("questions", summary)
        self.assertEqual(summary["dispositions"]["violation"], 5)
        self.assertEqual(summary["dispositions"]["exempt"], 1)
        failures = json.loads(self.first("--for", "brief.yaml", "--summary", "--only", "failed", "--json"))
        self.assertEqual(failures["dispositions"], {"violation": 5, "unresolved": 1})
        self.assertIn("1 exempt", self.first("--for", "brief.yaml", "--summary"))

        only = json.loads(self.first("--for", "brief.yaml", "--only", "failed,open", "--json"))
        self.assertEqual(only["only"], ["failed", "open"])
        self.assertIn("failed", only)
        self.assertIn("open", only)
        self.assertNotIn("unverified", only)
        self.assertNotIn("not_counted", only)

        Path("previous.json").write_text(self.first("--for", "brief.yaml", "--json"), encoding="utf-8")
        self.findings[-3]["where"] = "button"  # New review outside the requested section.
        diff = json.loads(self.first("--for", "brief.yaml", "--baseline", "previous.json", "--only", "failed",
                                     "--summary", "--diagnose", "--json"))
        self.assertNotIn("findings", diff["diagnosis"]["deduction"])
        self.assertEqual(diff["diagnosis"]["measurement"], summary["measurement"])
        self.assertEqual(diff["failed"], [])
        self.assertEqual(diff["dispositions"], {})
        self.assertEqual(diff["baseline"]["new_count"], 1)
        self.assertEqual(diff["verdict"], "failed")
        self.assertEqual(diff["counts"], summary["counts"])
        self.assertEqual(diff["measurement"], summary["measurement"])
        self.assertEqual(diff["measurement"]["counts"]["FAIL"], 5)
        self.assertNotIn("exit_code", diff["baseline"]["filtered"])
        text = self.first("--for", "brief.yaml", "--baseline", "previous.json", "--summary")
        self.assertIn("5 FAIL, 2 REVIEW, 1 UNKNOWN", text)
        self.assertIn("audit verdict and exit code still use all evidence", text)

        import mcp_server

        result, error = mcp_server.call_tool("audit_status", {
            "target": str(self.page), "brief_path": str(brief), "baseline_path": "previous.json",
            "only": "failed", "summary": True,
        }, mcp_server.ServerState())
        self.assertFalse(error, result)
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual(result["failed"], [])
        self.assertEqual(result["measurement"], diff["measurement"])
        self.assertEqual(result["counts"], diff["counts"])

    def test_audit_start_blind_compact_and_user_test_warning(self):
        brief = Path("brief.yaml")
        brief.write_text(
            "context: {platform: desktop, product: form, density: regular, audience: general, theme: light, input: [mouse]}\n",
            encoding="utf-8",
        )
        # First start creates evidence.yaml with compact headers and user-test warning.
        text = self.first("--for", "brief.yaml", "--start", "ev1.yaml", "--compact", "--blind", expected=2)
        content = Path("ev1.yaml").read_text(encoding="utf-8")
        self.assertIn("# [", content)
        if "Warning:" in text:
            self.assertIn("people:", text)
        # Record a failure with distinctive prose, then ensure --blind omits the prose in ev2.yaml.
        self.run_command(
            "evidence", "record", "ev1.yaml",
            "--rule", "color-contrast", "--result", "fail",
            "--where", "p", "--observed", "BLIND-CANARY-PROSE 1.8:1", "--method", "check",
            "--made-by", "Alice", "--checked-by", "Bob",
            expected=0,
        )
        self.first("--for", "brief.yaml", "--evidence", "ev1.yaml", "--start", "ev2.yaml", "--blind", "--compact", expected=2)
        ev2 = Path("ev2.yaml").read_text(encoding="utf-8")
        self.assertNotIn("BLIND-CANARY-PROSE", ev2)

    def test_audit_validate_evidence_runs_offline_without_chrome(self):
        brief = Path("brief.yaml")
        brief.write_text(
            "context: {platform: desktop, product: form, density: regular, audience: general, theme: light, input: [mouse]}\n",
            encoding="utf-8",
        )
        self.first("--for", "brief.yaml", "--start", "ev.yaml", expected=2)
        # Record polish-only + maker==checker to ensure lint catches them offline.
        self.run_command(
            "evidence", "record", "ev.yaml",
            "--made-by", "Alice", "--checked-by", "Alice",
            expected=0,
        )
        with patch("pagecheck.inspect_page", side_effect=AssertionError("Chrome must not launch")):
            dirty = json.loads(self.first("--for", "brief.yaml", "--evidence", "ev.yaml", "--validate-evidence", "--json", expected=2))
            self.assertTrue(dirty["lint"])
            self.assertEqual(dirty["verdict"], "unverified")
            # Switch to distinct checker with zero records -> lint passes and prints required notice.
            self.run_command("evidence", "record", "ev.yaml", "--checked-by", "Bob", expected=0)
            clean_text = self.first("--for", "brief.yaml", "--evidence", "ev.yaml", "--validate-evidence", expected=2)
            self.assertIn("Lint passed; run full audit for verdict.", clean_text)
            clean_json = json.loads(self.first("--for", "brief.yaml", "--evidence", "ev.yaml", "--validate-evidence", "--json", expected=2))
            self.assertTrue(clean_json["passed"])
            self.assertEqual(clean_json["message"], "Lint passed; run full audit for verdict.")


class AgentCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        share_catalogue(cls)

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def _run(self, *args, expected=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(args)
        self.assertEqual(code, expected, err.getvalue() + out.getvalue())
        return out.getvalue(), err.getvalue()

    def _brief(self, **fields):
        ctx = dict(platform="desktop", product="form", density="regular", input=["mouse"], audience="general", theme="light") | fields
        path = self.folder / "brief.yaml"
        path.write_text(json.dumps(dict(context=ctx)), encoding="utf-8")
        return path

    def test_version_flag(self):
        out = StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as err:
            cli.main(["--version"])
        self.assertEqual(err.exception.code, 0)
        self.assertTrue(out.getvalue().startswith("designverify "))

    def test_rules_filters_and_columns(self):
        out, _ = self._run("rules", "--tier", "tier1", "--axiom", "A3", "--json")
        rows = json.loads(out)["rules"]
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(row["tier"], "tier1")
            self.assertEqual(row["axiom"], "A3")
            for key in ("proof_ceiling", "priority", "remedy", "check_method", "requires_people", "automated_by"):
                self.assertIn(key, row)

        live_out, _ = self._run("rules", "--automated", "live", "--json")
        live_rows = json.loads(live_out)["rules"]
        keyboard = next(r for r in live_rows if r["id"] == "state-keyboard")
        self.assertCountEqual(keyboard["automated_by"], ["static", "live"])
        self.assertEqual(keyboard["check"], "in part")
        self.assertTrue(any(r["id"] == "state-focus-visible" and r["automated_by"] == ["live"] for r in live_rows))
        self.assertTrue(any(r["id"] == "state-focus-recovery" and r["check"] == "live" for r in live_rows))

        text, _ = self._run("rules", "--automated", "live")
        self.assertIn("TIER", text.splitlines()[2])
        self.assertIn("AXIOM", text.splitlines()[2])

    def test_explain_batch_and_for_compact(self):
        single, _ = self._run("explain", "color-contrast", "--json")
        single_data = json.loads(single)
        self.assertEqual(single_data["id"], "color-contrast")
        self.assertIn("evidence", single_data)

        batch, _ = self._run("explain", "color-contrast", "type-face", "--json")
        batch_data = json.loads(batch)
        self.assertEqual([r["id"] for r in batch_data["rules"]], ["color-contrast", "type-face"])

        brief = self._brief()
        compact_out, _ = self._run("explain", "--for", str(brief), "--level", "must", "--tier", "tier0", "--compact", "--json")
        compact_rules = json.loads(compact_out)["rules"]
        self.assertTrue(compact_rules)
        for row in compact_rules:
            self.assertEqual(row["level"], "must")
            self.assertEqual(row["tier"], "tier0")
            self.assertNotIn("evidence", row)
            self.assertNotIn("model", row)
            self.assertNotIn("proofs", row)

    def test_compose_list_presets_and_validation(self):
        raw, _ = self._run("compose", "--list-presets", "--json")
        data = json.loads(raw)
        self.assertIn("presets", data)
        self.assertIn("scales", data)
        self.assertIn("compositions", data)
        self.assertIn("harmonies", data)
        text, _ = self._run("compose", "--list-presets")
        self.assertIn("editorial-golden", text)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as err:
            cli.main(["compose"])
        self.assertEqual(err.exception.code, 2)

    def test_observations_sort_severity_and_preset_line_drops_centroid(self):
        rules = {
            "r-review": dict(id="r-review", level="must", tier="tier0", title="R", rationale="", remedy="", evidence=[], basis="", url=""),
            "r-unknown": dict(id="r-unknown", level="must", tier="tier0", title="U", rationale="", remedy="", evidence=[], basis="", url=""),
            "r-fail": dict(id="r-fail", level="should", tier="H1", title="F", rationale="", remedy="", evidence=[], basis="", url=""),
        }
        findings = [
            dict(rule="r-review", status="REVIEW", where="a", observed="rev", expected="e1", next="n1"),
            dict(rule="r-unknown", status="UNKNOWN", where="b", observed="unk", expected="e2", next="n2"),
            dict(rule="r-fail", status="FAIL", where="c", observed="bad", expected="e3", next="n3"),
        ]
        design_info = dict(
            measured="generated HTML", scope="static", nodes=3, styles=2, omissions=[], adjustments=[],
            utility=dict(
                preset="swiss-symmetric", scale_ratio_achieved=1.25, min_contrast_ratio=7.0,
                contrast_floor_met=True, leaf_count=3, heading_levels=["h1", "h2"], optical_shimmer_pairs=0,
            ),
        )
        counts = dict(text_runs=3, targets=1, FAIL=1, UNKNOWN=1, REVIEW=1)
        report = dict(design=design_info, scope="Pointer", counts=counts, findings=findings, rules=rules,
                      verdict="failed", rules_not_tested=170)
        text = "\n".join(cli._observations(report))
        self.assertIn("contrast floor met", text)
        self.assertIn("leaves 3", text)
        self.assertIn("headings [h1, h2]", text)
        self.assertIn("optical shimmer pairs 0", text)
        self.assertNotIn("centroid", text)
        self.assertIn("Not a pass:", text)
        self.assertLess(text.index("r-fail ["), text.index("r-unknown ["))
        self.assertLess(text.index("r-unknown ["), text.index("r-review ["))

    def test_check_no_observations_and_include_names(self):
        fake = dict(
            findings=[dict(rule="color-contrast", status="FAIL", where="p#lead", observed="2:1", expected="4.5:1", next="Darken.")],
            looks=[], names={"p#lead": "p#lead “Secret”"}, scope="Static",
            counts=dict(text_runs=1, targets=0, FAIL=1, UNKNOWN=0, REVIEW=0),
            observations=dict(text_runs=[dict(where="p#lead", ratio=2, minimum_ratio=4.5)], targets=[]),
        )
        with patch("pagecheck.inspect_page", return_value=fake):
            page = self.folder / "p.html"
            page.write_text("<p id='lead'>Secret</p>", encoding="utf-8")
            default_out, _ = self._run("check", str(page), "--json", "--no-observations", expected=1)
            default_data = json.loads(default_out)
            self.assertNotIn("observations", default_data)
            self.assertNotIn("names", default_data)
            self.assertNotIn("next_action", default_data)
            self.assertNotIn("Secret", default_out)
            self.assertEqual(default_data["measurement"]["settings"], dict(live=False, pixels=False, ax=False, touch=False))

            named_out, _ = self._run("check", str(page), "--json", "--include-names", "--pixels", "--touch", "--ax", expected=1)
            named_data = json.loads(named_out)
            self.assertIn("names", named_data)
            command = shlex.split(named_data["next_action"]["command"])
            follow = cli._arguments(command[command.index("check"):])
            self.assertTrue(follow.pixels and follow.touch and follow.ax)
            self.assertEqual(named_data["measurement"]["settings"], dict(live=False, pixels=True, ax=True, touch=True))
            self.assertEqual(named_data["findings"][0]["where_label"], "p#lead “Secret”")

    def test_brief_subcommand_compact_by_default(self):
        brief = self._brief()
        compact_raw, _ = self._run("brief", str(brief), "--json")
        compact = json.loads(compact_raw)
        self.assertEqual(set(compact), {"status", "context", "profile", "guidance", "warnings"})
        full_raw, _ = self._run("brief", str(brief), "--full", "--json")
        full = json.loads(full_raw)
        self.assertIn("rules", full)
        self.assertLess(len(compact_raw), len(full_raw) // 10)

    def test_mcp_server_dispatch(self):
        import mcp_server

        state = mcp_server.ServerState()
        init = mcp_server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, state)
        self.assertEqual(init["result"]["serverInfo"]["name"], "designverify")
        self.assertIsNone(mcp_server.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}, state))
        self.assertEqual(mcp_server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "ping"}, state)["result"], {})

        listed = mcp_server.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}, state)
        tool_names = {t["name"] for t in listed["result"]["tools"]}
        self.assertEqual(tool_names, {
            "rules_for_brief", "explain_rules", "brief_tokens",
            "check_page", "audit_status", "start_evidence", "record_evidence",
            "diagnose_page", "query_ontology", "audit_ui_model", "verify_fix",
            "compare_variants",
        })

        brief = self._brief()
        for call_id, name, arguments, check_key in (
            (4, "rules_for_brief", {"brief_path": str(brief), "level": "must", "tier": "tier0"}, "rules"),
            (5, "explain_rules", {"rules": ["color-contrast"], "compact": True}, "id"),
            (6, "brief_tokens", {"brief_path": str(brief)}, "guidance"),
        ):
            with self.subTest(tool=name):
                resp = mcp_server.handle_request({
                    "jsonrpc": "2.0", "id": call_id, "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                }, state)
                self.assertFalse(resp["result"]["isError"], resp["result"]["content"][0]["text"])
                payload = json.loads(resp["result"]["content"][0]["text"])
                self.assertIn(check_key, payload)
                if name == "explain_rules":
                    self.assertNotIn("evidence", payload)

    def test_benchmark_reports_incomplete_regression_separately_from_gate4(self):
        report = dict(
            corpus_size=3, include_ui=True, passed=False,
            aggregate=dict(tp=1, tn=1, fp=0, fn=0),
            gate4=dict(passes_gate4=True, sensitivity=1, specificity=1, youden_j=1),
            regressions=dict(passed=False, count=1, failed_ids=["unmeasured-label"]),
            pages=[dict(id="unmeasured-label", complete=False, missed_rules=[], false_positive_rules=[])],
        )
        text = "\n".join(cli._benchmark_lines(report))
        self.assertIn("Gate 4: PASS", text)
        self.assertIn("Regressions: FAIL", text)
        self.assertIn("unmeasured-label", text)

    @one_chrome
    def test_ui_only_failure_survives_cli_and_mcp_diagnosis_summaries(self):
        import mcp_server

        page = self.folder / "order.html"
        page.write_text("""<!doctype html><html lang="en">
            <meta name="viewport" content="width=device-width, initial-scale=1"><title>Review order</title>
            <style>body, button {color:#111; background:white; font:16px/1.5 Arial}
            button {min-height:48px; padding:8px 16px; border:1px solid #111}</style>
            <body><main><h1>Review order</h1><div style="font:bold 28px Arial">Delivery address</div>
            <p>42 Test Street</p><p>Boston</p><button type="button">Continue</button></main></body></html>""", encoding="utf-8")
        raw, _ = self._run("diagnose", str(page), "--json", "--summary", expected=1)
        brief = self._brief(input=["touch"])
        via_brief, error = mcp_server.call_tool("diagnose_page", {
            "target": str(page), "summary": True, "brief_path": str(brief),
        }, mcp_server.ServerState())
        self.assertFalse(error, via_brief)
        self.assertEqual(via_brief["exit_code"], 1)
        for result, touch in ((json.loads(raw), False), (via_brief, True)):
            sample = result["measurement"]
            self.assertEqual(result["verdict"], "failed")
            self.assertIn("state-semantic-structure", result["deduction"]["failed_rules"])
            self.assertEqual(result["page_counts"]["FAIL"], 0)
            self.assertGreater(sample["counts"]["FAIL"], 0)
            self.assertEqual(result["counts"]["FAIL"], result["ui_audit"]["counts"]["FAIL"])
            self.assertEqual(sample["counts"]["FAIL"], result["counts"]["FAIL"])
            self.assertEqual(sample["targets"], 1)
            self.assertEqual(sample["samples"]["initial"]["targets"], 1)
            self.assertEqual(sample["status"], "failed")
            self.assertEqual(sample["settings"]["touch"], touch)
            self.assertGreater(result["rules_not_tested"], 0)

    def test_ui_step_settings_describe_extraction_not_imported_snapshots(self):
        import mcp_server

        page, steps, snapshots = (self.folder / name for name in ("form.html", "steps.yaml", "snapshots.json"))
        page.write_text('<!doctype html><title>Draft</title><main><label for="draft">Draft</label><input id="draft"></main>',
                        encoding="utf-8")
        steps.write_text('- name: edited\n  fill: "#draft"\n  value: private-field\n', encoding="utf-8")
        raw, _ = self._run("ui", str(page), "--live", "--steps", str(steps), "--dump-snapshot", str(snapshots), "--json")
        self.assertNotIn("private-field", raw)
        sample = json.loads(raw)["measurement"]
        self.assertTrue(sample["settings"]["live"])
        self.assertFalse(sample["settings"]["pixels"])
        self.assertIn("steps", sample["settings"])
        self.assertIsNone(sample["text_runs"])
        self.assertEqual(sample["ui_states"], ["state:initial", "state:edited"])
        imported, error = mcp_server.call_tool("audit_ui_model", {"snapshot_path": str(snapshots)}, mcp_server.ServerState())
        self.assertFalse(error, imported)
        self.assertEqual(imported["measurement"]["settings"], {})
        self.assertEqual(imported["measurement"]["counts"], sample["counts"])

    def test_diagnosis_rejects_invalid_intents_even_without_ui_findings(self):
        page = self.folder / "page.html"
        page.write_text("<!doctype html><html lang='en'><title>Order</title><main>Receipt</main></html>", encoding="utf-8")
        intents = self.folder / "intents.json"
        intents.write_text('{"schema_version":"ui-intents/1","provenance":"declared","intentions":[]}', encoding="utf-8")
        raw, _ = self._run("diagnose", str(page), "--intents", str(intents), "--json", "--summary", expected=2)
        self.assertIn("intentions", json.loads(raw)["error"])

    def test_compare_exit_requires_a_complete_variant_without_failures(self):
        import cli_analysis

        incomplete = dict(counts=dict(FAIL=0, UNKNOWN=0), complete=False, text_unmeasured=1)
        unknown = dict(counts=dict(FAIL=0, UNKNOWN=1), complete=False)
        failed = dict(counts=dict(FAIL=1, UNKNOWN=0), complete=True)
        clean = dict(counts=dict(FAIL=0, UNKNOWN=0), complete=True)
        self.assertEqual(cli_analysis._compare_exit([failed, incomplete]), 2)
        self.assertEqual(cli_analysis._compare_exit([incomplete, unknown]), 2)
        self.assertEqual(cli_analysis._compare_exit([failed, dict(failed, complete=False)]), 1)
        self.assertEqual(cli_analysis._compare_exit([unknown, clean]), 0)

    def test_summary_flags_and_mcp_compare_variants(self):
        import mcp_server

        page_a = self.folder / "cmp-a.html"
        page_b = self.folder / "cmp-b.html"
        page_a.write_text(
            "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>A</title>"
            "<style>body{font:16px/1.5 Arial;color:#111;background:#fff}p{background:linear-gradient(white,silver)}</style></head>"
            "<body><main><h1>A</h1><p>Gradient background.</p></main></body></html>",
            encoding="utf-8",
        )
        page_b.write_text(
            "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>B</title>"
            "<style>body{font:16px/1.5 Arial;color:#999;background:#fff}</style></head>"
            "<body><main><h1>B</h1><p>Faint copy.</p></main></body></html>",
            encoding="utf-8",
        )

        raw_chk, _ = self._run("check", str(page_b), "--json", "--summary", expected=1)
        chk = json.loads(raw_chk)
        self.assertNotIn("observations", chk)
        self.assertNotIn("rules", chk)
        self.assertIn("findings", chk)
        self.assertIn("counts", chk)

        raw_diag, _ = self._run("diagnose", str(page_b), "--json", "--summary", expected=1)
        diag = json.loads(raw_diag)
        self.assertIn("deduction", diag)
        self.assertNotIn("findings", diag["deduction"])
        self.assertNotIn("rule_states", diag["deduction"])
        self.assertIn("abduction", diag)
        self.assertNotIn("candidate_mechanisms", diag["abduction"])

        state = mcp_server.ServerState()
        for call_id, name, arguments, check_fn in (
            (10, "check_page", {"target": str(page_b), "summary": True}, lambda p: "observations" not in p and "rules" not in p and "findings" in p),
            (11, "diagnose_page", {"target": str(page_b), "summary": True}, lambda p: "deduction" in p and "rule_states" not in p["deduction"]),
            (12, "compare_variants", {"targets": [str(page_a), str(page_b)], "summary": True},
             lambda p: p["schema_version"] == "compare/1" and "findings" not in p["variants"][0]
             and not p["variants"][0]["complete"] and p["exit_code"] == 2),
        ):
            with self.subTest(tool=name):
                resp = mcp_server.handle_request({
                    "jsonrpc": "2.0", "id": call_id, "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                }, state)
                self.assertFalse(resp["result"]["isError"], resp["result"]["content"][0]["text"])
                payload = json.loads(resp["result"]["content"][0]["text"])
                self.assertTrue(check_fn(payload), payload)
