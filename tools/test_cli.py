import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

import cli


class CommandTests(unittest.TestCase):
    def command(self, *args, invalid=False):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = cli.main(args)
        self.assertEqual(code, 2 if invalid else 0, errors.getvalue())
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
        for name in ("language", "style", "preferences"):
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
        self.assertNotIn("Conditional model:", text)

    def test_explanation_keeps_the_assumptions_and_open_questions_with_the_claim(self):
        rule = json.loads(self.command("explain", "color-contrast", "--json"))
        text = self.command("explain", "color-contrast")
        self.assertEqual(rule["url"], "https://opsiclear-web.github.io/DesignVerify/views/rules.html#rule-color-contrast")
        self.assertIn(rule["url"], text)
        for field in ("claim", "assumes", "open"):
            self.assertIn(rule["model"][field], text)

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

    def test_unknown_does_not_hide_a_measured_failure_and_review_stays_open(self):
        self.assertEqual(cli._check_exit(dict(FAIL=1, UNKNOWN=2, REVIEW=3)), 1)
        self.assertEqual(cli._check_exit(dict(FAIL=0, UNKNOWN=2, REVIEW=3)), 2)
        self.assertEqual(cli._check_exit(dict(FAIL=0, UNKNOWN=0, REVIEW=3)), 0)
