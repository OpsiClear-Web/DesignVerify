import importlib.util
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

import cli


class CommandTests(unittest.TestCase):
    def command(self, *args, invalid=False, expected=0):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = cli.main(args)
        self.assertEqual(code, 2 if invalid else expected, errors.getvalue())
        if invalid:
            self.assertEqual(output.getvalue(), "")
            return errors.getvalue()
        self.assertEqual(errors.getvalue(), "")
        return output.getvalue()

    def test_no_open_points_to_the_introduction_not_a_demo_or_reader(self):
        intro = Path(__file__).resolve().parents[1] / "index.html"
        self.assertEqual(self.command("guide", "--no-open").strip(), intro.as_uri())

    def test_named_guides_print_the_bundled_demo_file_uri(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        for name in ("language", "style", "preferences", "rebuild"):
            with self.subTest(demo=name):
                page = examples / f"{name}.html"
                self.assertEqual(self.command("guide", name, "--no-open"), page.as_uri() + "\n")

    def test_guide_rejects_paths_and_extra_destinations(self):
        for args in (("../index",), ("examples/style.html",), ("language", "preferences")):
            with self.subTest(args=args):
                output = StringIO()
                with redirect_stdout(output), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                    cli.main(["guide", "--no-open", *args])
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(output.getvalue(), "")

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

    def test_repeated_findings_keep_each_location_but_share_one_route_to_examples(self):
        rule = json.loads(self.command("explain", "state-target-size", "--json"))
        findings = [
            dict(rule=rule["id"], status="REVIEW", where=selector, observed="18 by 18 CSS px",
                 expected="24 by 24 CSS px", next="Check the actual hit area.")
            for selector in ("button#add", "button#remove")
        ]
        counts = dict(text_runs=0, targets=2, FAIL=0, UNKNOWN=0, REVIEW=2)
        report = dict(scope="Pointer", counts=counts, findings=findings, rules={rule["id"]: rule})
        text = "\n".join(cli._observations(report))
        self.assertIn("button#add", text)
        self.assertIn("button#remove", text)
        self.assertEqual(text.count(rule["url"]), 1)
        self.assertEqual(text.count(rule["remedy"]), 1)

    def test_unknown_rule_cannot_inject_another_result(self):
        error = self.command("explain", "missing\nPASS\x1b[0m", "--json", invalid=True)
        self.assertIn("unknown adopted rule", error)
        self.assertNotIn("\nPASS", error)
        self.assertNotIn("\x1b", error)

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

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright 1.56.0 and Chrome")
    def test_empty_static_capture_does_not_create_a_blueprint(self):
        folder = self._folder()
        source, pattern = folder / "source.html", folder / "pattern.json"
        source.write_text("<!doctype html><p hidden>source-canary</p>", encoding="utf-8")
        error = self.command("decompose", str(source), "--out", str(pattern), invalid=True)
        self.assertIn("No usable visible content", error)
        self.assertNotIn("source-canary", error)
        self.assertFalse(pattern.exists())

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright 1.56.0 and Chrome")
    def test_unknown_paint_does_not_discard_usable_structure_or_look_like_success(self):
        folder = self._folder()
        source, pattern = folder / "source.html", folder / "pattern.json"
        source.write_text('<!doctype html><p style="background:linear-gradient(red,blue)">source-canary</p>',
                          encoding="utf-8")
        text = self.command("decompose", str(source), "--out", str(pattern), expected=2)
        self.assertIn("Measurements: source page", text)
        self.assertIn("UNKNOWN at", text)
        self.assertNotIn("source-canary", text)
        self.assertTrue(json.loads(pattern.read_text(encoding="utf-8"))["content"]["items"])

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright 1.56.0 and Chrome")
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
