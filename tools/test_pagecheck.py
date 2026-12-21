import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urljoin

import pagecheck


class LocalPage(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.site = self.root / "site"
        self.site.mkdir()
        self.page = self.site / "sample.html"


class PageSourceTests(LocalPage):
    def test_nonpublic_or_credentialled_targets_do_not_reach_a_page(self):
        for target in ("http://127.0.0.1/private.html", "https://127.0.0.1/private?token=private",
                       "https://[::1]/private", "https://[::ffff:127.0.0.1]/private",
                       "https://private@127.0.0.1/", "https://127.0.0.1:8443/private",
                       "file:///private.html", r"\\private\share\page.html", r"\\?\C:\private.html"):
            with self.subTest(target=target):
                with self.assertRaises(ValueError) as failed:
                    pagecheck._source(target)
                self.assertNotIn("private", str(failed.exception))

    def test_local_styles_cannot_read_other_files_or_contact_a_host(self):
        self.page.write_text("<!doctype html>", encoding="utf-8")
        (self.root / "private.css").write_text("p{color:red}", encoding="utf-8")
        home, _, read = pagecheck._source(str(self.page))
        for url in ("../private.css", "%2e%2e/private.css", "..%5cprivate.css", "%2fprivate.css",
                    "https://outside.invalid/private.css", "file:///private.css", "sample.html"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                read(urljoin(home, url), "text/css", 1024)

    def test_linked_styles_cannot_escape_the_page_folder(self):
        self.page.write_text("<!doctype html>", encoding="utf-8")
        outside = self.root / "private.css"
        outside.write_text("p{color:red}", encoding="utf-8")
        try:
            (self.site / "link.css").symlink_to(outside)
        except OSError:
            self.skipTest("Symlink creation unavailable")
        home, _, read = pagecheck._source(str(self.page))
        with self.assertRaises(ValueError):
            read(urljoin(home, "link.css"), "text/css", 1024)

    def test_output_requires_an_unused_name_in_an_existing_local_directory(self):
        output = self.site / "private.JSON"
        self.assertEqual(pagecheck.local_path(output, (".json",), new=True), output)
        output.write_text("{}", encoding="utf-8")
        self.assertEqual(pagecheck.local_path(output, (".json",)), output)
        for path in (output, self.site / "private.css", self.site / "missing" / "private.json",
                     self.site / "private:stream.json", Path(r"\\private\share\file.json")):
            with self.subTest(path=path), self.assertRaises(ValueError) as failed:
                pagecheck.local_path(path, (".json",), new=True)
            self.assertNotIn("private", str(failed.exception))

    def test_new_output_cannot_traverse_a_linked_directory(self):
        link = self.site / "alias"
        try:
            link.symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("Symlink creation unavailable")
        with self.assertRaises(ValueError):
            pagecheck.local_path(link / "output.html", (".html",), new=True)

    def test_cross_origin_styles_are_rejected_before_dns(self):
        read = pagecheck._remote(pagecheck._https("https://site.invalid/page"))
        for url in ("https://other.invalid/theme.css", "http://site.invalid/theme.css",
                    "https://site.invalid:8443/theme.css", "https://private@site.invalid/theme.css"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                read(url, "text/css", 1024)


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright 1.56.0 and Chrome for browser checks")
class PageObservationTests(LocalPage):
    def check(self, html, *, touch=False, decompose=False):
        self.page.write_text("<!doctype html>" + html, encoding="utf-8")
        return pagecheck.inspect_page(self.page, {"targets": {"pointer_min": 24, "touch_min": 44}},
                                      touch=touch, decompose=decompose)

    def test_visible_contrast_survives_unknown_paint_and_independent_reviews(self):
        (self.site / "type.css").write_text("""
            html {background:#fff;font:16px/1.5 Arial} body,p {margin:0}
            .grey {color:#777} .large {font-size:24px} .bold {font-size:19px;font-weight:700}
            .tint {color:white;background:#00000080}
            a {display:block;width:32px;height:32px;color:black}
            """, encoding="utf-8")
        report = self.check("""
            <link rel="stylesheet" href="type.css">
            <p class="grey" id="private">private</p><p class="grey large">Large</p>
            <p class="grey bold">Bold</p><p class="tint">Tint</p>
            <p style="background:linear-gradient(red,blue)">Unsupported</p>
            <a href="?token=private">Go</a><button disabled></button><button hidden></button>
            <p hidden style="color:white">Hidden</p><div style="width:600px;height:1px"></div>
            """, touch=True)
        rows = report["findings"]
        self.assertCountEqual([r["observed"] for r in rows if r["status"] == "FAIL"], ["4.48:1", "4:1"])
        self.assertEqual(report["counts"]["text_runs"], 5)
        self.assertEqual(report["counts"]["targets"], 1)
        self.assertTrue(any(r["status"] == "UNKNOWN" and "background" in r["observed"] for r in rows))
        reviews = {r["rule"]: r for r in rows if r["status"] == "REVIEW"}
        self.assertIn("44 × 44", reviews["state-target-size"]["expected"])
        self.assertEqual(report["observations"]["targets"][0]["minimum_px"], 44)
        self.assertEqual([run["criterion"] for run in report["observations"]["text_runs"][:3]],
                         ["text", "large_text", "large_text"])
        self.assertIn("type-user-scaling", reviews)
        self.assertIn("state-focus-visible", reviews)
        self.assertNotIn("private", json.dumps(report))

    def test_pointer_box_without_touch_floor_is_not_a_measured_failure(self):
        report = self.check("""
            <style>html {background:white} a {display:block;width:32px;height:32px;color:black}</style>
            <a href="#">Go</a>
            """)
        self.assertEqual(report["counts"]["targets"], 1)
        self.assertEqual(report["counts"]["UNKNOWN"], 0)
        self.assertEqual(report["counts"]["FAIL"], 0)
        self.assertNotIn("state-target-size", [r["rule"] for r in report["findings"]])
        target, = report["observations"]["targets"]
        self.assertEqual((target["w"], target["h"], target["minimum_px"], target["hit"]), (32, 32, 24, True))
        self.assertNotIn("blueprint", report)

    def test_clean_text_has_a_measured_pair_and_unrounded_ratio_without_disclosing_content(self):
        report = self.check("""
            <style>html {background:white} .private {font:24px/1.5 Arial; color:#777}</style>
            <p class="private" id="private">private</p>
            """)
        self.assertEqual(report["findings"], [])
        run, = report["observations"]["text_runs"]
        self.assertEqual((run["foreground"], run["background"]), ("#777777", ["#ffffff"]))
        self.assertEqual((run["criterion"], run["minimum_ratio"]), ("large_text", 3))
        self.assertGreater(run["ratio"], 4.47)
        self.assertLess(run["ratio"], 4.48)
        self.assertNotIn("private", json.dumps(report, allow_nan=False))

    def test_hidden_background_is_not_painted_but_ancestor_compositing_still_matters(self):
        report = self.check("""
            <style>html {background:black} div {visibility:hidden; background:white; padding:8px}
            span {visibility:visible}</style>
            <div><span style="color:white">Light</span> <span style="color:black">Dark</span></div>
            <div style="opacity:.5"><span>Composited</span></div>
            """)
        light, dark = report["observations"]["text_runs"]
        self.assertEqual((light["ratio"], dark["ratio"]), (21, 1))
        self.assertEqual([r["where"] for r in report["findings"] if r["status"] == "FAIL"], [dark["where"]])
        self.assertGreater(report["counts"]["UNKNOWN"], 0)

    def test_first_legend_input_and_explanation_survive_disabled_fieldset(self):
        report = self.check("""
            <style>html {background:white} p {color:#777}</style>
            <fieldset disabled>
              <legend><input type="email"></legend>
              <legend><input type="tel"></legend>
              <p>Read this explanation</p><input type="password"><button>Unavailable</button>
            </fieldset>
            """)
        target, = report["observations"]["targets"]
        self.assertEqual([r["where"] for r in report["findings"] if r["rule"] == "state-forms"], [target["where"]])
        explanation, = report["observations"]["text_runs"]
        self.assertEqual([r["where"] for r in report["findings"] if r["status"] == "FAIL"], [explanation["where"]])

    def test_symbolic_and_possibly_inactive_controls_do_not_exempt_other_language(self):
        report = self.check("""
            <style>html {background:white} button, div, p {display:block; appearance:none; border:0; padding:0;
              font:16px/36px monospace; color:#888; background:white; width:180px} span {display:inline-block}</style>
            <button aria-label="private">X</button>
            <div role="button"><span>&gt;</span> <span>Next</span></div>
            <div role="button" aria-disabled="true" style="color:#ccc"><span>private</span></div>
            <div role="button"><span>G</span><span>o</span></div>
            <button>Next &gt;</button>
            <p aria-disabled="true">Ordinary explanation</p>
            """)
        close, arrow, label, disabled, first, last, mixed, paragraph = report["observations"]["text_runs"]
        reviews = [r for r in report["findings"] if r["rule"] == "color-contrast" and r["status"] == "REVIEW"]
        self.assertEqual([r["where"] for r in reviews], [close["where"], arrow["where"], disabled["where"]])
        self.assertIn("aria-disabled", reviews[-1]["observed"])
        for run in (close, arrow, disabled):
            self.assertEqual(run["criterion"], "unclassified")
            self.assertIsNone(run["minimum_ratio"])
        self.assertEqual([r["where"] for r in report["findings"] if r["status"] == "FAIL"],
                         [run["where"] for run in (label, first, last, mixed, paragraph)])
        self.assertEqual(report["counts"]["targets"], 5)
        self.assertNotIn("private", json.dumps(report, allow_nan=False))

    def test_observations_share_the_capture_limit_even_for_symbols(self):
        report = self.check("""
            <style>html {background:white} body {display:grid;grid-template-columns:repeat(20,40px)}
            a {line-height:32px;text-align:center}</style>
            """ + '<a href="?private">&gt;</a>' * 130)
        observations = report["observations"]
        self.assertEqual(len(observations["text_runs"]) + len(observations["targets"]), 256)
        self.assertTrue(any(r["status"] == "UNKNOWN" and "limit" in r["observed"] for r in report["findings"]))
        self.assertNotIn("private", json.dumps(report))

    def test_decompose_captures_the_wide_render_and_keeps_source_findings(self):
        report = self.check("""
            <style>html {background:white} p {color:#777} @media(max-width:400px) {p {display:none}}</style>
            <p id="private">private</p>
            """, decompose=True)
        self.assertEqual(report["blueprint"]["viewport"], [1280, 800])
        self.assertIn("p", [node["kind"] for node in report["blueprint"]["nodes"]])
        self.assertEqual(report["counts"]["FAIL"], 1)
        self.assertNotIn("private", json.dumps(report, allow_nan=False))

    def test_decompose_distinguishes_grid_columns_and_keeps_enabled_fieldset_content(self):
        report = self.check("""
            <main style="display:grid;gap:16px">
              <h1>Title</h1>
              <section style="display:grid;grid-template-columns:1fr 1fr">
                <h2 style="grid-column:1/-1">Options</h2>
                <p>Left</p><p>Right</p>
              </section>
            </main>
            <fieldset disabled>
              <legend>Choose <a href="/private">Help</a></legend>
              <button>Blocked</button><input value="private"><p>Explanation</p>
            </fieldset>
            """, decompose=True)
        pattern = report["blueprint"]
        nodes = pattern["nodes"]
        slots = [nodes[item["node"]] for item in pattern["content"]["items"]]
        self.assertEqual([slot["kind"] for slot in slots], ["h1", "h2", "p", "p", "p", "link", "p"])
        title, heading, left, right = slots[:4]
        wrapper = nodes[title["parent"]]
        self.assertEqual(wrapper["layout"], "stack")
        self.assertEqual(pattern["styles"][wrapper["style"]]["gap"], 16)
        self.assertEqual(heading["parent"], left["parent"])
        self.assertEqual(left["parent"], right["parent"])
        grid = nodes[left["parent"]]
        self.assertEqual(grid["parent"], title["parent"])
        self.assertEqual(grid["layout"], "grid")
        self.assertIn("fields", pattern["omissions"])
        self.assertNotIn("private", json.dumps(report))

    def test_default_canvas_colour_is_not_a_measured_background(self):
        report = self.check('<p style="color:#777">No explicit surface</p>')
        self.assertEqual(report["counts"]["text_runs"], 0)
        self.assertIn(("UNKNOWN", "color-contrast"), [(r["status"], r["rule"]) for r in report["findings"]])

    def test_unclear_input_purposes_prompt_one_review_per_field_without_disclosure(self):
        report = self.check("""
            <input type="email" name="private" value="private@example.invalid">
            <input type="tel" autocomplete="off">
            <input type="password" id="private" autocomplete="on" value="private">
            <input type="email" autocomplete="section-private billing mobile tel">
            <input type="password" autocomplete="private">
            <input type="tel" autocomplete="webauthn">
            """)
        rows = [r for r in report["findings"] if r["rule"] == "state-forms"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(len({r["where"] for r in rows}), 6)
        self.assertIn("no specific", rows[-1]["observed"])
        self.assertEqual({r["status"] for r in rows}, {"REVIEW"})
        self.assertTrue(any("match" in r["observed"] for r in rows))
        self.assertNotIn("private", json.dumps(report))

    def test_contact_groups_credentials_and_ineligible_fields_do_not_trigger_purpose_reviews(self):
        report = self.check("""
            <input type="email" autocomplete="section-private shipping WORK EMAIL">
            <input type="email" autocomplete="username webauthn">
            <input type="tel" autocomplete="section-order billing mobile tel-local-prefix">
            <input type="tel" autocomplete="tel-extension">
            <input type="password" autocomplete="current-password webauthn">
            <input type="password" autocomplete="new-password">
            <input type="password" autocomplete="one-time-code">
            <input type="search"><input type="text"><textarea></textarea>
            <input type="email" multiple><input type="tel" readonly><input type="password" disabled>
            <input type="email" hidden><input type="tel" style="opacity:0"><input type="password" inert>
            """)
        self.assertNotIn("state-forms", [r["rule"] for r in report["findings"]])
        self.assertIn(("UNKNOWN", "color-contrast"), [(r["status"], r["rule"]) for r in report["findings"]])
        self.assertNotIn("private", json.dumps(report))

    def test_skipped_scripts_resources_fields_and_covered_controls_are_not_successes(self):
        report = self.check("""
            <link rel="stylesheet" href="missing.css">
            <link rel="stylesheet" href="https://outside.invalid/private.css">
            <p style="color:#ccc;background:white">private</p>
            <input value="private">
            <button style="position:absolute;left:20px;top:200px;width:48px;height:48px"></button>
            <div style="position:absolute;left:20px;top:200px;width:48px;height:48px"></div>
            <script>document.body.replaceChildren()</script>
            """)
        self.assertEqual(report["counts"]["FAIL"], 1)
        unknown = [r for r in report["findings"] if r["status"] == "UNKNOWN"]
        self.assertTrue(any(r["rule"] == "state-target-size" for r in unknown))
        self.assertTrue(any("resource" in r["observed"] for r in unknown))
        self.assertNotIn("private", json.dumps(report))
