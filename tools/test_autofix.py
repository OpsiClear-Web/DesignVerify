"""Unit and headless Chrome tests for deterministic mechanical autofix previews."""
from __future__ import annotations

from base64 import b64decode
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

import autofix
import catalog
import pagecheck
import preview_capture
from test_browser import shared_chrome


ROOT = Path(__file__).resolve().parents[1]


class AutofixMathTests(unittest.TestCase):
    def test_solve_contrast_color_darkens_on_light_ground(self):
        fixed = autofix.solve_contrast_color("#999999", ["#ffffff"], 4.5)
        self.assertIsNotNone(fixed)
        ratio = autofix.contrast_ratio(
            autofix._parse_hex(fixed)[:3],
            autofix.composite_background(["#ffffff"]),
        )
        self.assertGreaterEqual(ratio, 4.5)

    def test_solve_contrast_color_lightens_on_dark_ground(self):
        fixed = autofix.solve_contrast_color("#555555", ["#111827"], 4.5)
        self.assertIsNotNone(fixed)
        ratio = autofix.contrast_ratio(
            autofix._parse_hex(fixed)[:3],
            autofix.composite_background(["#111827"]),
        )
        self.assertGreaterEqual(ratio, 4.5)

    def test_solve_contrast_color_skips_passing_pair(self):
        self.assertIsNone(autofix.solve_contrast_color("#111111", ["#ffffff"], 4.5))

    def test_solve_protan_contrast_color_clears_both_metrics(self):
        fixed = autofix.solve_protan_contrast_color("#b91c1c", ["#2a2a2a"], 4.5, projection=4.5)
        self.assertIsNotNone(fixed)
        fg_rgb = autofix._parse_hex(fixed)[:3]
        bg_rgb = autofix.composite_background(["#2a2a2a"])
        self.assertGreaterEqual(autofix.contrast_ratio(fg_rgb, bg_rgb), 4.5)
        self.assertGreaterEqual(autofix.protan_contrast_ratio(fg_rgb, bg_rgb), 4.5)

    def test_projection_floor_is_distinct_from_body_text_floor(self):
        # The projected contrast is ~4.44:1. Don't lighten this masthead to
        # meet the *standard* text floor under the wrong projection.
        self.assertEqual(autofix.solve_protan_pair("#000000", ["#ff6600"], 4.5), (None, None))
        fixed, bg = autofix.solve_protan_pair("#ff0000", ["#000000"], 4.5)
        self.assertIsNone(bg)
        ink = autofix._parse_hex(fixed)[:3]
        self.assertGreaterEqual(autofix.contrast_ratio(ink, (0, 0, 0)), 4.5)
        self.assertGreaterEqual(autofix.protan_contrast_ratio(ink, (0, 0, 0)), 3)

    def test_solve_protan_pair_can_adjust_background_for_stricter_profiles(self):
        fixed_fg, fixed_bg = autofix.solve_protan_pair("#000000", ["#ff6600"], 4.5, projection=4.5)
        self.assertIsNotNone(fixed_fg)
        self.assertIsNotNone(fixed_bg)
        fg_rgb = autofix._parse_hex(fixed_fg)[:3]
        bg_rgb = autofix._parse_hex(fixed_bg)[:3]
        self.assertGreaterEqual(autofix.contrast_ratio(fg_rgb, bg_rgb), 4.5)
        self.assertGreaterEqual(autofix.protan_contrast_ratio(fg_rgb, bg_rgb), 4.5)

    def test_build_patch_scopes_light_and_dark_and_disables_transitions(self):
        report = {
            "findings": [
                {
                    "status": "FAIL",
                    "rule": "color-contrast",
                    "scheme": "light",
                    "where": "html > body > p [childNodes[0]]",
                    "foreground": "#999999",
                    "background": ["#ffffff"],
                    "limit": 4.5,
                },
                {
                    "status": "FAIL",
                    "rule": "color-contrast",
                    "scheme": "dark",
                    "where": "html > body > p [childNodes[0]]",
                    "foreground": "#555555",
                    "background": ["#111827"],
                    "limit": 4.5,
                },
            ]
        }
        css, _js, actions = autofix.build_patch(report)
        for scheme, action in zip(("light", "dark"), actions, strict=True):
            self.assertEqual(action["media"], f"(prefers-color-scheme: {scheme})")
            self.assertIn(action["declaration"], css)
        self.assertIn("@media (prefers-color-scheme: light)", css)
        self.assertIn("@media (prefers-color-scheme: dark)", css)
        self.assertIn("transition: none !important;", css)

    def test_build_patch_synthesizes_css_and_dom_ops(self):
        report = {
            "observations": {"targets": [
                dict(where="html > body > button", w=18, h=22, hit=True, minimum_px=24, square_failed=True),
            ]},
            "findings": [
                {
                    "status": "FAIL",
                    "rule": "color-contrast",
                    "where": "html > body > p [childNodes[0]]",
                    "foreground": "#999999",
                    "background": ["#ffffff"],
                    "limit": 4.5,
                },
                {
                    "status": "REVIEW",
                    "rule": "state-aria-reference-integrity",
                    "audit": "dangling-aria-ref",
                    "where": "html > body > input",
                },
                {
                    "status": "REVIEW",
                    "rule": "state-placeholder-content",
                    "audit": "placeholder-stub-text",
                    "where": "html > body > p",
                },
                dict(rule="state-target-size", status="REVIEW", where="html > body > button",
                     w=18, h=22, limit=24),
            ]
        }
        css, js, actions = autofix.build_patch(report)
        self.assertIn("color: #", css)
        self.assertIn("size_target", js)
        self.assertEqual({a["rule"] for a in actions}, {"color-contrast", "state-target-size"})

    def test_box_alone_never_justifies_growth_and_probe_is_site_specific(self):
        small = dict(rule="state-target-size", where="html > body > button", status="REVIEW",
                     w=12, h=18, limit=24)
        target = dict(where=small["where"], hit=True, minimum_px=24, sampled_square=None)
        for sample in (target, dict(target, hit=False), dict(target, sampled_square=24),
                       dict(target, square_failed=True, where="html > body > a")):
            with self.subTest(sample=sample):
                report = {"findings": [small], "observations": {"targets": [sample]}}
                self.assertEqual(autofix.build_patch(report), ("", "", []))

    def test_no_mechanical_rewrite_for_unproven_contrast_or_size_exceptions(self):
        text = dict(rule="color-contrast", where="html > body > p", status="REVIEW",
                    foreground="#bbbbbb", background=["#ffffff"], limit=4.5)
        size = dict(rule="state-target-size", where="html > body > a", status="REVIEW",
                    w=12, h=18, limit=24)
        for row in (
            text, dict(text, status="UNKNOWN"), dict(text, audit="pixel-contrast"),
            dict(text, review="aria-disabled"), dict(text, review="inactive"),
            dict(text, review="decoration"), dict(text, review="symbol"),
            dict(size, count=1, places=[size["where"]]), dict(size, status="UNKNOWN"),
            dict(size, disposition="exempt", disposition_reason="Link occurs in a sentence."),
            dict(size, disposition="intentional", disposition_reason="Verified equivalent hit area."),
        ):
            for reviewed in (False, True):
                with self.subTest(row=row, reviewed=reviewed):
                    sample = dict(where=size["where"], minimum_px=24, hit=True, square_failed=True)
                    report = {"findings": [row], "observations": {"targets": [sample]}}
                    self.assertEqual(autofix.build_patch(report, mechanical_only=reviewed), ("", "", []))

    def test_build_patch_does_not_invent_missing_behavior_content_or_states(self):
        report = {
            "findings": [
                {
                    "status": "FAIL",
                    "rule": "state-keyboard",
                    "audit": "unfocusable-aria-control",
                    "where": "html > body > main > div",
                },
                {
                    "status": "FAIL",
                    "rule": "state-semantic-structure",
                    "audit": "nested-interactive",
                    "where": "html > body > main > a > button",
                },
                {
                    "status": "FAIL",
                    "rule": "state-aria-reference-integrity",
                    "audit": "aria-state-mismatch",
                    "where": "html > body > main > button",
                },
                {
                    "status": "REVIEW",
                    "rule": "state-dead-controls",
                    "audit": "stub-click-handler",
                    "where": "html > body > main > button",
                },
                {
                    "status": "REVIEW",
                    "rule": "state-placeholder-content",
                    "audit": "placeholder-asset-url",
                    "where": "html > body > main > img",
                },
                dict(status="UNKNOWN", rule="type-user-scaling", audit="meta-viewport", reason="viewport", where="document"),
            ]
        }
        css, _, actions = autofix.build_patch(report)
        self.assertEqual(css, "")
        self.assertEqual([a["rule"] for a in actions], ["state-semantic-structure"])

    def test_regressions_include_escalations_group_growth_and_unknown_swaps(self):
        first = "html > :nth-child(2) > :nth-child(1)"
        second = "html > :nth-child(2) > :nth-child(2)"
        third = "html > :nth-child(2) > :nth-child(3)"
        review = dict(status="REVIEW", rule="state-forms", audit="label", where=first)
        fail = dict(review, status="FAIL", where=second)
        gap = dict(status="UNKNOWN", rule="color-contrast", reason="field", where=first)
        overlap = dict(status="REVIEW", rule="space-no-overlap", places=[first, second, third], count=2)
        baseline = autofix._risks({"findings": [review, fail, gap, overlap]}, {})
        for changed in (
            dict(review, status="FAIL"),
            dict(review, where=second),
            dict(review, audit="autocomplete-valid"),
            dict(review, state="other"),
            dict(fail, audit="select-name"),
            dict(fail, places=[second, third]),
            dict(gap, reason="covered"),
            dict(gap, where=second),
            dict(gap, scheme="dark"),
            dict(overlap, count=3),
        ):
            with self.subTest(changed=changed):
                self.assertTrue(autofix._risks({"findings": [changed]}, {}) - baseline)

    def test_overlap_pairs_keep_identity_even_when_control_set_and_total_tie(self):
        before = [("a", "b"), ("c", "d")]
        baseline = autofix._risks({}, {"a": "moved"}, before)
        shifted = autofix._risks({}, {}, [("b", "moved"), ("c", "d")])
        swapped = autofix._risks({}, {}, [("c", "moved"), ("b", "d")])
        self.assertEqual(shifted, baseline)
        self.assertTrue(swapped - baseline)

    def test_repaint_can_switch_measurement_methods_but_not_text_nodes(self):
        parent = "html > :nth-child(2) > :nth-child(3)"
        text = parent + " [childNodes[1]]"
        report = {"counts": {"text_runs": 1}}
        flat = {"sampled_text": pagecheck._sampled_text({"light": [{"runs": [{"id": text}]}]})}
        shot = {"runs": [], "pixel_ids": [text]}
        pixel = {"sampled_text": pagecheck._sampled_text({"light": [shot]})}
        self.assertFalse(autofix._coverage_lost(report, report, flat, pixel))
        self.assertFalse(autofix._coverage_lost(report, report, pixel, flat))
        other = parent + " [childNodes[2]]"
        shot["pixel_ids"] = [other]
        pixel["sampled_text"] = pagecheck._sampled_text({"light": [shot]})
        self.assertTrue(autofix._coverage_lost(report, report, flat, pixel))
        pixel["moved"] = {text: other}
        self.assertFalse(autofix._coverage_lost(report, report, flat, pixel))

    def test_missing_preview_image_is_not_evidence_of_an_unchanged_picture(self):
        before = {"_screenshot": "before", "_screenshot_size": [1280, 1600], "_screenshot_mime": "image/webp"}
        missing = autofix._screenshots(before.copy(), {})
        self.assertIsNone(missing["after_screenshot"])
        self.assertIsNone(missing["after_size"])
        shared = autofix._screenshots(before, before)
        self.assertEqual(shared["after_screenshot"], "before")
        self.assertEqual(shared["after_size"], (1280, 1600))

    def test_no_remeasurement_from_siblings_other_themes_or_uncertain_ink(self):
        path, sibling = "paragraph [childNodes[0]]", "paragraph [childNodes[1]]"
        tracked = {("dark", path): path}
        caption = dict(scheme="dark", where=path, ratio=7, minimum_ratio=None)
        pixel = dict(scheme="dark", id=path, min_ratio=6, limit=4.5, needs_fg_diff=False, unstyled=False, review=None)
        capture = {"sampled_text": {("dark", path), ("light", path), ("dark", sibling)}, "identical_dark": set()}
        for caveat in ({"review": "symbol"}, {"needs_fg_diff": True}, {"unstyled": True}):
            with self.subTest(caveat=caveat):
                after = {"observations": {
                    "text_runs": [dict(caption, scheme="light", minimum_ratio=4.5), caption,
                                  dict(caption, where=sibling, minimum_ratio=4.5)],
                    "pixel_runs": [pixel | caveat],
                }}
                self.assertEqual(autofix._remeasured(tracked, after, capture), [])

    def test_measured_content_cannot_be_replaced_to_keep_coverage_totals(self):
        before = {"counts": {"text_coverage": 1, "target_coverage": 1},
                  "observations": {"targets": [{"where": "control"}]}}
        baseline = {"sampled_text": {("light", "paragraph"), ("dark", "paragraph")}}
        for changed, capture in (
            ({}, {"sampled_text": {("light", "paragraph"), ("dark", "label")}}),
            ({"observations": {"targets": [{"where": "other"}]}}, baseline),
            ({"counts": {"text_coverage": 0.9, "target_coverage": 1}}, baseline),
            ({"counts": {"text_coverage": 1, "target_coverage": 0.9}}, baseline),
        ):
            with self.subTest(changed=changed, capture=capture):
                self.assertTrue(autofix._coverage_lost(before, before | changed, baseline, capture))

    def test_preserved_review_cannot_change_scope_or_earn_progress(self):
        for disposition in ("intentional", "exempt"):
            row = dict(status="REVIEW", rule="color-contrast", review="inactive", audit="caption",
                       state="initial", where="control", scheme="dark",
                       disposition=disposition, disposition_reason="Native disabled control.")
            report = dict(counts={"REVIEW": 1}, findings=[row])
            capture = {"sampled_text": set()}
            self.assertFalse(autofix._rule_sites(report, row["rule"], ()))
            for changes in ([], [dict(row, state="other")], [dict(row, scheme="light")], [dict(row, audit="other")]):
                self.assertTrue(autofix._coverage_lost(report, dict(report, findings=changes), capture, capture))

    def test_demotion_does_not_claim_a_rule_resolved(self):
        for status in ("REVIEW", "UNKNOWN"):
            with self.subTest(status=status):
                before = {"counts": {"FAIL": 1}, "findings": [{"status": "FAIL", "rule": "color-contrast"}]}
                after = {"counts": {status: 1}, "findings": [{"status": status, "rule": "color-contrast"}]}
                self.assertEqual(autofix._delta_summary(before, after)["resolved_rules"], [])

    def test_reviewed_mode_never_invents_a_backdrop_or_chooses_a_language(self):
        report = {"findings": [
            dict(rule="color-contrast", status="UNKNOWN", reason="surface", where="html > body"),
            dict(rule="color-contrast", status="FAIL", where="html > body > p", scheme="dark",
                 foreground="#aaaaaa", background=["#ffffff80"], limit=4.5),
            dict(rule="type-language", audit="html-has-lang", status="FAIL", where="html"),
        ]}
        self.assertEqual(autofix.build_patch(report, mechanical_only=True), ("", "", []))

    def test_script_dependent_template_is_not_replaced_with_empty_state(self):
        row = dict(status="REVIEW", rule="state-placeholder-content", audit="placeholder-stub-text",
                   where="html > body > p", unless=["scripts"])
        self.assertEqual(autofix.build_patch({"findings": [row]}), ("", "", []))


class AutofixBrowserTests(unittest.TestCase):
    def setUp(self):
        self.wait, self.browser = shared_chrome()
        self.bounds = pagecheck.limits(catalog.load(catalog.PROFILES / "default.yaml")["targets"])

    def _source(self, html):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "fixture.html"
        path.write_text(html, encoding="utf-8")
        return pagecheck._source(str(path))

    def _run(self, html, **options):
        contexts = self.browser.contexts
        result = self.wait(autofix.run_before_after_async(self.browser, self._source(html), self.bounds, **options))
        self.assertEqual(self.browser.contexts, contexts)
        return result

    def _preview(self, body, *, styles="", inspect_patch=None, proposals=None):
        html = f"""<!doctype html><html lang="en"><head><title>Preview</title>
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <style>body {{margin:0; color:#111; background:white; font:16px/1.5 Arial}}
        input, button {{box-sizing:border-box; height:32px; background:white; color:#123456}}
        {styles}</style></head><body><h1>Preview</h1>{body}</body></html>"""
        result = self._run(html, pixels=False, full_page=False, max_passes=1, proposals=proposals)
        if inspect_patch is None:
            return result
        # Exercise generated edits on the trusted fixture with native browser
        # actions enabled, independently of the isolated measurement sandbox.
        wait = self.wait
        page = wait(self.browser.new_page(offline=True))
        try:
            wait(page.set_content(html))
            css, js, _ = autofix.build_patch(result["before_report"])
            if js:
                wait(page.evaluate(js))
            if css:
                wait(page.add_style_tag(content=css))
            return result, wait(page.evaluate(inspect_patch))
        finally:
            wait(page.close())

    gray_buttons = (
        '<button class="gray" id="enabled">Export</button>'
        '<button class="gray" id="inactive" disabled>Later</button>'
        '<button class="gray" id="uncertain" aria-disabled="true">Paused</button>'
    )
    gray_styles = 'button.gray {appearance:none; color:#aaa; border:0; width:96px; font:16px/32px Arial}'

    def test_only_measured_active_ink_changes_in_a_shared_gray_style(self):
        result, colors = self._preview(
            self.gray_buttons,
            styles=self.gray_styles,
            inspect_patch="() => Array.from(document.querySelectorAll('.gray'), b => getComputedStyle(b).color)",
        )
        self.assertNotEqual(colors[0], "rgb(170, 170, 170)")
        self.assertEqual(colors[1:], ["rgb(170, 170, 170)"] * 2)
        remaining = [f for f in result["after_report"]["findings"] if f["rule"] == "color-contrast"]
        self.assertEqual({(f["status"], f["disposition"]) for f in remaining},
                         {("REVIEW", "exempt"), ("REVIEW", "unresolved")})
        self.assertNotIn("color-contrast", result["delta"]["resolved_rules"])

    def test_reviewed_css_introducing_dark_mode_is_measured_before_acceptance(self):
        group = dict(rule="color-contrast", selector="#faint")
        result = self._preview(
            '<p id="faint">Intro</p><p id="other">Instructions</p>',
            styles="#faint {color:#aaa}",
            proposals=[
                dict(group, detail="Dark regression", css="#faint {color:#333} "
                     "@media (prefers-color-scheme: dark) { #other {color:#aaa} }"),
                dict(group, detail="Both readable", css="#faint {color:#333} "
                     "@media (prefers-color-scheme: dark) { #faint {color:#444} }"),
            ],
        )
        self.assertIn("dark", result["rejected"][0]["reason"])
        self.assertEqual([a["detail"] for a in result["actions"]], ["LLM: Both readable"])
        self.assertTrue(any(run["scheme"] == "dark" for run in result["after_report"]["observations"]["text_runs"]))

    def test_reviewed_byline_rechecks_its_symbol_as_well_as_the_text(self):
        group = dict(rule="color-contrast", selector=".byline")
        result = self._preview(
            '<p class="byline">Published <span>|</span> Yesterday</p>',
            styles="html {color-scheme:light dark} .byline {color:#aaa}",
            proposals=[
                dict(group, detail="Lose the separator", css=".byline {color:#555} span {display:none}"),
                dict(group, detail="Only meet the symbol floor",
                     css=".byline {color:#555} span {font-size:26px; color:#888}"),
                dict(group, detail="Darken the byline", css=".byline {color:#555}"),
            ],
        )
        lost, weak = result["rejected"]
        self.assertIn("coverage", lost["reason"])
        self.assertIn("direct", weak["reason"])
        self.assertEqual([a["detail"] for a in result["actions"]], ["LLM: Darken the byline"])
        symbol, = [r for r in result["before_report"]["findings"] if r.get("review") == "symbol"]
        after, = [r for r in result["after_report"]["observations"]["text_runs"] if r["where"] == symbol["where"]]
        self.assertGreaterEqual(after["ratio"], self.bounds["text_ratio"])
        self.assertIsNone(after["minimum_ratio"])
        self.assertNotIn(symbol["where"], {r["where"] for r in result["remeasured"]})

    def test_preview_measures_and_photographs_the_end_of_ink_transitions(self):
        html = """<!doctype html><html lang="en"><title>Links</title>
            <style>body {font:16px/1.5 Arial; background:white; color:#111}
            #note {color:#ddd; background:#fff; transition:background-color 60s linear}
            @media (prefers-color-scheme:dark) {#note {color:#eee}}
            @keyframes fade {from {color:#111} to {color:white}}
            h1 {animation:fade 60s paused both}</style>
            <h1>Links</h1><p id="note">Instructions</p></html>"""
        css = "#note {background:#2a211d}"
        result = self._run(
            html, pixels=True, full_page=False,
            proposals=[dict(rule="color-contrast", selector="#note", detail="Dark backing", css=css)],
            archive=partial(preview_capture.collect, slug="fixture", collected="2026-02-01T00:00:00Z"),
        )
        self.assertEqual([a["detail"] for a in result["actions"]], ["LLM: Dark backing"])
        readings = {r["scheme"]: r["ratio"] for r in result["remeasured"]}
        for scheme, ink in (("light", 221), ("dark", 238)):
            self.assertAlmostEqual(readings[scheme], autofix.contrast_ratio((ink,) * 3, (42, 33, 29)))
        # The archive must carry the exact files that verified this edit.
        dark = result["actions"][0]["verification"]["visuals"]["dark"]
        self.assertEqual(dark, result["capture"]["visuals"]["dark"])
        for side in ("before", "after"):
            image = b64decode(result["dark_screenshots"][side])
            self.assertEqual(sha256(image).hexdigest(), dark[side]["sha256"])
        self.assertGreater(dark["different_pixels"], 0)

    def test_hide_in_dark_is_rejected_but_a_measured_match_to_light_is_accepted(self):
        group = dict(rule="color-contrast", selector="#note")
        dark = "@media (prefers-color-scheme:dark)"
        result = self._preview(
            '<p id="note">Instructions</p>', styles=dark + " {#note {color:#aaa}}",
            proposals=[
                dict(group, detail="Hide it", css=dark + " {#note {display:none}}"),
                dict(group, detail="Match the day ink", css=dark + " {#note {color:#111}}"),
            ],
        )
        rejected, = result["rejected"]
        self.assertEqual(rejected["detail"], "Hide it")
        self.assertIn("coverage", rejected["reason"])
        self.assertEqual([action["detail"] for action in result["actions"]], ["LLM: Match the day ink"])
        fault, = [row for row in result["before_report"]["findings"] if row["status"] == "FAIL"]
        self.assertEqual(fault["scheme"], "dark")
        final, = [run for run in result["after_report"]["observations"]["text_runs"] if run["where"] == fault["where"]]
        self.assertEqual(final["scheme"], "light")
        self.assertEqual(result["remeasured"], [dict(where=fault["where"], scheme="dark", method="flat",
                                                    ratio=final["ratio"], limit=final["minimum_ratio"])])
        self.assertGreater(final["ratio"], final["minimum_ratio"])

    def test_merging_two_failing_themes_into_one_display_row_is_not_progress(self):
        dark = "@media (prefers-color-scheme:dark)"
        result = self._preview(
            '<p id="note">Instructions</p>', styles="#note {color:#aaa}" + dark + " {#note {color:#bbb}}",
            proposals=[dict(rule="color-contrast", selector="#note", detail="Still faint",
                            css=dark + " {#note {color:#aaa}}")],
        )
        self.assertEqual(result["delta"]["fail_before"], 2)
        self.assertIn("No progress", result["rejected"][0]["reason"])
        self.assertFalse(any(action.get("source") == "llm" for action in result["actions"]))

    def test_mechanical_move_cannot_remove_a_dark_only_measurement(self):
        result = self._preview(
            '<a href="#note">Details <button type="button">Copy</button></a><p id="note">Instructions</p>',
            styles="a {display:inline-flex;gap:12px;align-items:center}"
                   "@media (prefers-color-scheme:dark) {a + button ~ #note {display:none}}",
        )
        self.assertIn("state-semantic-structure", result["delta"]["remaining_rules"])
        self.assertEqual(result["actions"], [])
        self.assertEqual(result["remeasured"], [])

    def test_ink_can_be_remeasured_when_the_backing_changes_in_either_direction(self):
        html = """<!doctype html><html lang="en"><head><title>Comparison</title>
            <meta name="viewport" content="width=device-width">
            <style>body {background:white; color:#111; font:16px/1.5 Arial}
            p {color:#bbb;padding:8px} #shaded {background:linear-gradient(white,#eee)}</style>
            </head><body><h1>Instructions</h1><p id="flat">First</p><p id="shaded">Second</p></body></html>"""
        result = self._run(html, full_page=False, proposals=[
            dict(rule="color-contrast", selector="p", detail="Change both backings",
                 css="p {color:#222} #shaded {background:white} #flat {background:linear-gradient(white,#eee)}"),
        ])
        self.assertEqual(result["rejected"], [])
        self.assertEqual(result["delta"]["fail_after"], 0)
        original = result["before_report"]["observations"]
        final = result["after_report"]["observations"]
        shaded, = original["pixel_runs"]
        flat, = [r for r in original["text_runs"] if r["ratio"] < r["minimum_ratio"]]
        pixel, = final["pixel_runs"]
        now_flat, = [r for r in final["text_runs"] if r["where"] == shaded["id"]]
        self.assertCountEqual(result["remeasured"], [
            dict(where=flat["where"], scheme="light", method="pixel", ratio=pixel["min_ratio"], limit=pixel["limit"]),
            dict(where=shaded["id"], scheme="light", method="flat", ratio=now_flat["ratio"], limit=now_flat["minimum_ratio"]),
        ])

    def test_semantic_repair_requires_real_name_and_no_new_review_even_with_fewer_failures(self):
        group = dict(rule="state-accessible-names", selector="#save")
        result = self._preview(
            '<button id="save" type="button"></button><span id="empty"></span>',
            styles="#save {width:48px}",
            proposals=[dict(group, detail=detail, edits=[dict(selector="#save", set=attrs)]) for detail, attrs in (
                ("Empty reference", {"aria-labelledby": "empty"}),
                ("Reorder focus", {"aria-label": "Save", "tabindex": "2"}),
                ("Name button", {"aria-label": "Save"}),
            )],
        )
        empty, adverse = result["rejected"]
        self.assertIn("name", empty["reason"])
        self.assertIn("New REVIEW: state-focus-order", adverse["reason"])
        action, = result["actions"]
        self.assertEqual(action["detail"], "LLM: Name button")
        check = action["verification"]
        for side in ("before", "after"):
            counts = result[side + "_report"]["counts"]
            self.assertEqual(check[side], {s: counts[s] for s in ("FAIL", "REVIEW", "UNKNOWN")})
        self.assertLess(check["after"]["FAIL"], check["before"]["FAIL"])
        self.assertEqual(check["regressions"], [])
        self.assertEqual(check["visuals"], result["visuals"]["initial"])
        self.assertEqual(check["visuals"]["light"]["different_pixels"], 0)
        self.assertEqual(check["visuals"]["light"]["compared_pixels"], 1280 * 800)
        self.assertEqual(result["dark_screenshots"], {})

    def test_reviewed_image_alternatives_require_the_surviving_images_including_decoration(self):
        group = dict(rule="shape-text-alternatives", selector="img")
        chart = dict(selector=".chart", set={"alt": "Private diagram description"})
        decoration = dict(selector=".ornament", set={"alt": ""})
        result = self._preview(
            '<img class="chart" src="chart.png" width="64" height="48">'
            '<img class="ornament" src="rule.png" width="48" height="12">',
            proposals=[
                dict(group, detail="Stale image", edits=[dict(chart, selector=".missing")]),
                dict(group, detail="Hide an unlabelled image", edits=[chart], css=".ornament {display:none}"),
                dict(group, detail="Describe and mark decoration", edits=[chart, decoration]),
            ],
        )
        self.assertEqual([r["detail"] for r in result["rejected"]], ["Stale image", "Hide an unlabelled image"])
        self.assertEqual([a["detail"] for a in result["actions"]], ["LLM: Describe and mark decoration"])
        self.assertIn(group["rule"], result["delta"]["resolved_rules"])
        self.assertNotIn("Private diagram description", json.dumps(result["after_report"]["samples"]))

    def test_image_only_link_needs_a_visible_nonempty_child_name_on_replay(self):
        group = dict(rule="state-accessible-names", selector=".home")
        name = dict(selector=".home img", set={"alt": "News home"})
        result = self._preview(
            '<a class="home" href="news.html"><img src="logo.png" width="32" height="32"></a>'
            '<button type="button"></button>',
            styles=".home {display:inline-grid; width:40px; height:40px} button {width:48px}",
            proposals=[
                dict(group, detail="Drop the link", edits=[dict(selector=".home", remove=["href"])]),
                dict(group, detail="Empty alternative", edits=[dict(name, set={"alt": ""})]),
                dict(group, detail="Hidden name", edits=[name], css="img {visibility:hidden}"),
                dict(group, detail="Name the link", edits=[name]),
                dict(group, selector="button", detail="Lose the name later", css="img {visibility:hidden}",
                     edits=[dict(selector="button", set={"aria-label": "Save"})]),
            ],
        )
        self.assertEqual([r["detail"] for r in result["rejected"]],
                         ["Drop the link", "Empty alternative", "Hidden name", "Lose the name later"])
        self.assertEqual([a["detail"] for a in result["actions"]], ["LLM: Name the link"])
        names = [r["audit"] for r in result["after_report"]["findings"] if r["rule"] == group["rule"]]
        self.assertEqual(names, ["button-name"])

    def test_missing_or_undecodable_dark_candidate_rejects_even_a_semantic_repair(self):
        inspect = pagecheck._inspect

        async def damage_candidate(*args, **kwargs):
            report = await inspect(*args, **kwargs)
            if kwargs.get("inject_steps"):
                frames = kwargs["visuals"]["initial"]
                frames["dark"] = (damaged, frames["dark"][1])
            return report

        for damaged in (None, "UklGRgAAAABXRUJQ"):
            with self.subTest(damaged=damaged), patch.object(pagecheck, "_inspect", damage_candidate):
                result = self._preview(
                    '<button id="save" type="button"></button>',
                    styles="html {color-scheme:light dark} #save {width:48px}",
                    proposals=[dict(rule="state-accessible-names", selector="#save", detail="Name button",
                                    edits=[dict(selector="#save", set={"aria-label": "Save"})])],
                )
                self.assertIn("visual comparison", result["rejected"][0]["reason"])
                self.assertEqual(result["actions"], [])
                self.assertIn("state-accessible-names", result["delta"]["remaining_rules"])
                self.assertGreater(result["visuals"]["initial"]["dark"]["compared_pixels"], 0)

    def test_reviewed_preview_never_fetches_an_asset_added_by_a_proposal(self):
        url, body, _ = self._source(
            '<!doctype html><html lang="en"><title>Search</title><style>button {width:48px;height:36px}</style>'
            '<h1>Search</h1><button id="search"></button></html>'
        )
        reads = []

        def read(url, mime, limit):
            reads.append(mime)
            return b"button {color:black}"

        proposal = dict(rule="state-accessible-names", selector="#search", detail="Change inputs",
                        css="@import 'later.css';", edits=[dict(selector="#search", set={"aria-label": "Find"})])
        result = self.wait(autofix.run_before_after_async(
            self.browser, (url, body, read), self.bounds, proposals=[proposal], pixels=False, full_page=False,
        ))
        self.assertEqual(reads, [])
        self.assertIn("resource", result["rejected"][0]["reason"])
        self.assertNotIn("later.css", result["patch_css"])

    def test_removing_the_direct_dark_reading_is_not_a_contrast_repair(self):
        dark = "@media (prefers-color-scheme:dark)"
        note = dict(rule="color-contrast", selector="#note")
        result = self._preview(
            '<p id="note">Instructions</p>',
            styles=dark + " {#note {color:#aaa}}",
            proposals=[
                dict(note, detail="Suppress the reading", css=dark + " {#note {font-family:Icon, Arial;color:#111}}"),
                dict(note, detail="Fix the ink", css=dark + " {#note {color:#111}}"),
            ],
        )
        rejected, = result["rejected"]
        self.assertEqual(rejected["detail"], "Suppress the reading")
        self.assertIn("direct", rejected["reason"])
        accepted, = result["actions"]
        self.assertEqual(accepted["detail"], "LLM: Fix the ink")
        self.assertEqual(accepted["verification"]["visuals"]["light"]["different_pixels"], 0)
        self.assertGreater(accepted["verification"]["visuals"]["dark"]["different_pixels"], 0)

    def test_mechanical_followup_cannot_turn_verified_text_into_unclassified_ink(self):
        result = self._preview(
            '<a href="#note">Details <button type="button">Copy</button></a><p id="note">Instructions</p>',
            styles="a {display:inline-flex;gap:12px;align-items:center} #note {color:#bbb} "
                   "a + button ~ #note {font-family:Icon, Arial}",
            proposals=[dict(rule="color-contrast", selector="#note", detail="Readable ink", css="#note {color:#333}")],
        )
        self.assertEqual([a["detail"] for a in result["actions"]], ["LLM: Readable ink"])
        self.assertIn("state-semantic-structure", result["delta"]["remaining_rules"])
        reading, = result["remeasured"]
        self.assertGreaterEqual(reading["ratio"], reading["limit"])

    def test_grouped_names_require_progress_at_each_reviewed_button(self):
        rule = "state-accessible-names"

        def name(selector, label):
            return dict(rule=rule, selector=selector, detail=label,
                        edits=[dict(selector=selector, set={"aria-label": label})])

        result = self._preview(
            '<button type="button" id="back"></button><button type="button" id="next"></button>',
            styles="button {width:48px}",
            proposals=[
                dict(rule=rule, selector="#back", detail="Cosmetic", css="#back {border-radius:6px}"),
                dict(name("#next", "Next page"), selector="#back", detail="Wrong button"),
                name("#back", "Previous page"), name("#next", "Next page"),
            ],
        )
        self.assertEqual([r["detail"] for r in result["rejected"]], ["Cosmetic", "Wrong button"])
        self.assertEqual([a["selector"] for a in result["actions"] if a["rule"] == rule], ["#back", "#next"])
        first, last = [a["verification"] for a in result["actions"] if a["rule"] == rule]
        self.assertEqual(first["before"], first["after"])  # A grouped row is still open.
        self.assertEqual(first["after"], last["before"])
        self.assertLess(last["after"]["FAIL"], last["before"]["FAIL"])
        self.assertIn(rule, result["delta"]["resolved_rules"])

    def test_failed_inspection_closes_only_its_own_context(self):
        caller = self.wait(self.browser.new_context(offline=True))
        try:
            contexts = self.browser.contexts
            source = self._source("<p>Instructions</p>")
            with self.assertRaisesRegex(ValueError, "could not read"):
                self.wait(pagecheck._inspect(self.browser, source, self.bounds, inject_js_patch="throw Error('bad patch')"))
            self.assertEqual(self.browser.contexts, contexts)
            self.wait(pagecheck._inspect(self.browser, source, self.bounds))
            self.assertEqual(self.browser.contexts, contexts)
        finally:
            self.wait(caller.close())

    def test_authored_changes_cannot_spend_progress_elsewhere_on_protected_controls(self):
        group = dict(rule="color-contrast", selector="#enabled", css="#enabled { color: #555 }")
        proposals = [
            dict(group, detail="Broad", css=".gray { color:#555 !important }"),
            dict(group, detail="ARIA", css="#enabled, #uncertain { color:#555 }"),
            dict(group, detail="Dark", css="#enabled { color:#555 } @media (prefers-color-scheme: dark) "
                                           "{ #inactive { color:#555 } }"),
            dict(group, detail="Unrelated edit", edits=[dict(selector="#inactive", text="Activate")]),
            dict(group, detail="Stale", selector="#inactive"),
            dict(group, detail="Scoped"),
        ]
        styles = "html {color-scheme:light dark} button {transition:color 60s linear}" + self.gray_styles
        result = self._preview(self.gray_buttons, styles=styles, proposals=proposals)
        self.assertEqual([entry["detail"] for entry in result["rejected"]],
                         ["Broad", "ARIA", "Dark", "Unrelated edit", "Stale"])
        self.assertEqual([a["detail"] for a in result["actions"] if a.get("source") == "llm"], ["LLM: Scoped"])
        self.assertNotIn("#inactive", result["patch_css"])

    def test_authored_ink_does_not_spill_into_inactive_labels_or_unclassified_art(self):
        result = self._preview(
            '<p id="active">Open report</p><label for="notify">Subscribe</label><input id="notify" disabled>'
            '<span aria-hidden="true">Watermark</span>',
            styles='p, label, span { color:#aaa }',
            proposals=[
                dict(rule="color-contrast", selector="#active", detail="Also label", css="p, label {color:#555}"),
                dict(rule="color-contrast", selector="#active", detail="Also art", css="p, span {color:#555}"),
            ],
        )
        self.assertEqual([r["detail"] for r in result["rejected"]], ["Also label", "Also art"])
        self.assertEqual({f.get("review") for f in result["after_report"]["findings"] if f.get("review")},
                         {"decoration", "inactive"})
        self.assertEqual(result["delta"]["fail_after"], 0)

    def test_proposal_must_improve_the_reviewed_site_not_just_its_rule(self):
        result = self._preview(
            '<p id="first" class="gray">First</p><p id="other" class="gray">Other</p>',
            styles=".gray {color:#aaa}",
            proposals=[dict(rule="color-contrast", selector="#first", detail="Wrong paragraph.",
                            css="#other {color:#555}")],
        )
        self.assertIn("no progress", result["rejected"][0]["reason"].lower())
        self.assertNotIn("#other", result["patch_css"])
        self.assertEqual(result["delta"]["fail_after"], 0)

    def test_moving_a_nested_button_keeps_css_on_the_original_paragraph(self):
        result, rendered = self._preview(
            '<label for="field">Name</label><input id="field">'
            '<a href="#target">Details <button type="button">Copy</button></a>'
            '<p id="target" style="color:#aaa">Read me</p>',
            styles="a {display:inline-flex; gap:12px; align-items:center}",
            inspect_patch="""() => ({
                label: document.querySelector('input').labels[0]?.textContent,
                detached: document.querySelector('a + button')?.textContent,
                input: getComputedStyle(document.querySelector('input')).color,
                paragraph: getComputedStyle(document.querySelector('p')).color,
            })""",
        )
        self.assertEqual(rendered["label"], "Name")
        self.assertEqual(rendered["detached"], "Copy")
        self.assertEqual(rendered["input"], "rgb(18, 52, 86)")
        self.assertNotEqual(rendered["paragraph"], "rgb(170, 170, 170)")
        self.assertGreater(result["delta"]["fail_before"], 0)
        self.assertEqual(result["delta"]["fail_after"], 0, result["after_report"]["findings"])
        fault, = [row for row in result["before_report"]["findings"]
                  if row["rule"] == "color-contrast" and row["status"] == "FAIL"]
        paragraph = result["after_report"]["observations"]["text_runs"][-1]
        self.assertNotEqual(fault["where"], paragraph["where"])
        self.assertEqual(result["remeasured"], [dict(where=fault["where"], scheme="light", method="flat",
                                                    ratio=paragraph["ratio"], limit=paragraph["minimum_ratio"])])
        # The unmeasured field is neither a new gap nor resolved.
        self.assertTrue(any(f.get("reason") == "field" for f in result["after_report"]["findings"]))
        self.assertNotIn("color-contrast", result["delta"]["resolved_rules"])

    def test_stub_submitters_cannot_submit_and_valid_actions_survive(self):
        result, rendered = self._preview(
            """<form id="save">
              <button id="stub" onclick="return false">Not ready</button>
              <input id="blocked" type="submit" onclick="return false;" value="Not yet">
              <button id="working" onclick="void 0">Save</button>
              <input id="send" type="submit" onclick="void 0" value="Send">
            </form>
            <a href="#save" onclick="void 0">Back to form</a>""",
            inspect_patch="""() => {
                const submitted = [];
                document.forms[0].addEventListener('submit', e => {
                    e.preventDefault();
                    submitted.push(e.submitter.id);
                });
                for (const el of document.querySelectorAll('button,input')) el.click();
                return {
                    submitted,
                    disabled: Array.from(document.querySelectorAll(':disabled'), el => el.id),
                    href: document.querySelector('a').getAttribute('href'),
                };
            }""",
        )
        self.assertEqual(rendered["submitted"], ["working", "send"])
        self.assertEqual(rendered["disabled"], [])
        self.assertEqual(rendered["href"], "#save")
        self.assertIn("state-dead-controls", result["delta"]["remaining_rules"])

    def test_final_fallback_rejects_detached_button_covering_input(self):
        result, overlap = self._preview(
            '<a href="#field">Details <button type="button">Copy</button></a><input id="field" aria-label="Name">',
            styles="""a {display:inline-flex; gap:12px; align-items:center}
                      input, a + button {position:absolute;left:0;top:150px;width:100px}""",
            inspect_patch="""() => {
                const field = document.querySelector('input').getBoundingClientRect();
                const button = document.querySelector('button').getBoundingClientRect();
                return field.bottom - button.top;
            }""",
        )
        self.assertGreater(overlap, 2)
        self.assertGreater(result["delta"]["fail_before"], 0)
        self.assertEqual(result["actions"], [])
        self.assertEqual(result["after_report"], result["before_report"])

    def _preview_target_growth(self, proposals):
        return self._preview(
            """<input id="field" placeholder="Name">
            <a href="#field">Details <button type="button">Copy</button></a>
            <button class="tiny" aria-label="First"></button>
            <button class="neighbor" aria-label="Second"></button>
            <button class="tiny safe" aria-label="Third"></button>""",
            styles="""a {display:inline-flex; gap:12px; align-items:center}
                      :where(button[aria-label]) {position:absolute; top:200px; left:0; width:32px; padding:0; border:0}
                      .tiny {width:16px; height:16px} .neighbor {left:16px} .safe {left:100px}""",
            proposals=proposals,
        )

    def test_fallback_keeps_safe_target_growth_after_sibling_shift(self):
        result = self._preview_target_growth(None)
        targets = result["after_report"]["observations"]["targets"]
        widths = {box["x"]: box["w"] for box in targets if box["y"] == 200}
        self.assertEqual(widths[0], 16)
        self.assertGreaterEqual(widths[100], 24)
        self.assertIn("state-semantic-structure", result["delta"]["resolved_rules"])
        self.assertIn("state-forms", result["delta"]["remaining_rules"])
        self.assertFalse(any(f["rule"] == "space-no-overlap" for f in result["after_report"]["findings"]))

    def test_contrast_survives_rejected_structural_regressions(self):
        body = ('<a href="#readable">Details <button type="button">Copy</button></a>'
                '<p style="color:#bbb">Faint text</p><p id="readable">Important</p>')
        for declaration in ("color:#ccc", "visibility:hidden", "background:linear-gradient(white,#eee)",
                            "height:1px;overflow:hidden"):
            with self.subTest(declaration=declaration):
                styles = "a {display:inline-flex; gap:12px; align-items:center} a + button ~ #readable {"
                result = self._preview(body, styles=styles + declaration + "}")
                self.assertGreaterEqual(result["delta"]["fail_before"], 2)
                self.assertEqual({a["rule"] for a in result["actions"]}, {"color-contrast"})
                self.assertIn("state-semantic-structure", result["delta"]["remaining_rules"])
                self.assertNotIn("color-contrast", result["delta"]["remaining_rules"])
                before, after = result["before_report"], result["after_report"]
                baseline, current = ({"sampled_text": {(r["scheme"], r["where"]) for r in report["observations"]["text_runs"]}}
                                     for report in (before, after))
                self.assertFalse(autofix._coverage_lost(before, after, baseline, current))

    def test_reviewed_groups_are_atomic_and_replayed_before_mechanical_contrast(self):
        name = dict(rule="state-accessible-names", selector="#search", detail="Name the search button.",
                    edits=[{"selector": "#search", "set": {"aria-label": "Search catalog"}}])
        label = dict(rule="state-forms", selector="#query", detail="Name the field but hide instructions.",
                     edits=[{"selector": "#query", "set": {"aria-label": "Catalog query"}}],
                     css="#instructions {visibility:hidden}")
        result = self._preview(
            '<input id="query" placeholder="Query"><button id="search" type="button"></button>'
            '<p id="instructions">Enter a title</p><p style="color:#bbb">Faint text</p>',
            styles="#search {width:40px}",
            proposals=[
                name,
                dict(rule=name["rule"], selector="p", detail="No longer flagged.", css="p {display:none}"),
                label,
                dict(rule="state-forms", selector="#missing", detail="Stale selector.",
                     edits=[{"selector": "#missing", "set": {"aria-label": "Query"}}]),
                dict(rule="state-forms", selector="#query", detail="Cosmetic.", css="#query {border-radius:0}"),
            ],
        )
        self.assertIn("state-accessible-names", result["delta"]["resolved_rules"])
        self.assertEqual(result["delta"]["remaining_rules"], ["state-forms"])
        self.assertEqual({a["rule"] for a in result["actions"]}, {"state-accessible-names", "color-contrast"})
        self.assertNotIn("#instructions", result["patch_css"])
        self.assertNotIn("border-radius", result["patch_css"])
        rejected = {entry["detail"]: entry["reason"].lower() for entry in result["rejected"]}
        self.assertEqual(set(rejected), {label["detail"], "No longer flagged.", "Stale selector.", "Cosmetic."})
        self.assertIn("no applicable", rejected["No longer flagged."])
        self.assertIn("coverage", rejected[label["detail"]])
        self.assertIn("lost", rejected["Stale selector."])
        self.assertIn("no progress", rejected["Cosmetic."])

    def test_reviewed_link_uses_the_final_destination_in_its_group(self):
        def link(fragment):
            return dict(rule="state-keyboard", selector=".jump", detail="Link to " + fragment,
                        css=".jump {display:inline-block; min-height:24px}",
                        edits=[dict(selector=".jump", tag="a", set={"href": fragment}),
                               dict(selector="p", set={"id": "details"})])

        result = self._preview('<div role="button" class="jump">Details</div><p id="old">Details here</p>',
                               proposals=[link("#old"), link("#details")])
        self.assertEqual([r["detail"] for r in result["rejected"]], ["Link to #old"])
        self.assertIn("state-keyboard", result["delta"]["resolved_rules"])

    def test_reviewed_mode_separates_a_button_from_its_named_link(self):
        result = self._preview(
            '<a href="#target">Details <button type="button">Copy link</button></a><p id="target">Details</p>',
            styles="a {display:inline-flex; gap:12px; align-items:center}",
            proposals=[],
        )
        self.assertIn("state-semantic-structure", result["delta"]["resolved_rules"])
        self.assertEqual(len(result["after_report"]["observations"]["targets"]), 2)

    def test_empty_review_keeps_only_safe_target_growth_and_never_guesses_labels(self):
        result = self._preview_target_growth([])
        targets = result["after_report"]["observations"]["targets"]
        widths = {box["x"]: box["w"] for box in targets if box["y"] == 200}
        self.assertEqual(widths[0], 16)
        self.assertGreaterEqual(widths[100], 24)
        self.assertIn("state-forms", result["delta"]["remaining_rules"])
        self.assertFalse(any(f["rule"] == "space-no-overlap" for f in result["after_report"]["findings"]))

    def test_before_after_reduces_real_faults_in_chrome(self):
        html = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Autofix Specimen</title>
<style>
  body { margin: 0; font: 16px/1.5 Arial, sans-serif; color: #111827; background: #ffffff; }
  main { max-width: 680px; margin: 0 auto; padding: 24px; }
  .faint { color: #9a9a9a; }
  a.dead { color: #0a4d8c; }
</style></head>
<body><main>
  <h1>Sample</h1>
  <p class="faint">Low contrast paragraph text for autofix verification.</p>
  <p>Lorem ipsum dolor sit amet.</p>
  <a class="dead" href="javascript:void(0)">No-op action</a>
  <input type="text" placeholder="Email" aria-describedby="missing-desc">
</main></body></html>"""

        result = self._run(html, pixels=False, full_page=True, shot_format="webp")
        self.assertGreater(result["delta"]["fail_before"], 0)
        self.assertLess(result["delta"]["fail_after"], result["delta"]["fail_before"])
        self.assertEqual(result["screenshot_mime"], "image/webp")
        self.assertTrue(result["before_screenshot"])
        self.assertTrue(result["after_screenshot"])
        self.assertIn("state-forms", result["delta"]["remaining_rules"])
        self.assertIn("state-dead-controls", result["delta"]["remaining_rules"])
        self.assertNotIn("color-contrast", result["delta"]["remaining_rules"])
        self.assertNotIn("color-contrast", result["delta"]["resolved_rules"])

    def test_narrow_preview_wraps_a_word_wider_than_the_viewport(self):
        result = self._preview(
            "<h2>Internationalization</h2>",
            styles="h2 {font: 48px monospace}",
        )
        self.assertTrue(any(f.get("overflow_px") for f in result["before_report"]["findings"]))
        self.assertFalse([f for f in result["after_report"]["findings"] if f["rule"] == "type-user-scaling"])

    def test_archived_no_edit_repeats_measurement_and_observes_tab_without_field_data(self):
        result = self._run(
            """<!doctype html><html lang="en"><title>Account</title>
            <style>body {color:#111;background:white;font:16px/1.5 Arial}
            input, button {min-width:80px;height:40px} :focus {outline:2px solid #222}</style>
            <h1>Account</h1><button disabled>Unavailable</button>
            <input id="private-identifier" aria-label="Name" value="private-value">
            <button type="button">Open</button></html>""",
            pixels=False, full_page=False, proposals=[],
            archive=partial(preview_capture.collect, slug="fixture", collected="2026-02-01T00:00:00Z"),
        )
        self.assertEqual(result["actions"], [])
        self.assertIsNot(result["before_report"], result["after_report"])
        capture = result["capture"]
        tab = capture["behavior"]
        for side in ("before", "after"):
            self.assertEqual([s["tag"] for s in tab[side]["tab"]["steps"][:2]], ["input", "button"])
        self.assertNotIn("private-", json.dumps(capture))
        sample, = capture["contrast_samples"]
        self.assertGreater(sample["before"]["ratio"], sample["before"]["limit"])
        self.assertEqual(sample["after"], sample["before"])

    def test_archive_observes_real_fragment_activation_and_dark_only_paint(self):
        selector = "nav > a:nth-of-type(3)"
        result = self._run(
            """<!doctype html><html lang="en"><title>Links</title>
            <style>body {color:#111;background:white;font:16px/1.5 Arial}
            a {color:#111;display:inline-block;padding:6px} a:focus {outline:2px solid black}
            @media (prefers-color-scheme:dark){p {color:#aaa}}</style>
            <h1>Links</h1><nav><a href="#one">One</a><a href="#two">Two</a><a href="#">More</a></nav>
            <div id="one">Start</div><div id="two">Continue</div><p id="sla-details">Details</p></html>""",
            pixels=False, full_page=False,
            proposals=[dict(rule="state-dead-controls", selector=selector, detail="Link to the details",
                            edits=[dict(selector=selector, set={"href": "#sla-details"})])],
            archive=partial(preview_capture.collect, slug="ai-slop-demo", collected="2026-02-01T00:00:00Z"),
        )
        capture = result["capture"]
        before, after = (capture["behavior"][key]["anchor"] for key in ("before", "after"))
        self.assertFalse(before["targeted"])
        self.assertEqual(after, dict(fragment="#sla-details", targeted=True, in_view=True))
        dark = capture["visuals"]["dark"]
        reviewed, = [a for a in result["actions"] if a.get("source") == "llm"]
        first = reviewed["verification"]["visuals"]["dark"]
        self.assertEqual(first["different_pixels"], 0)
        self.assertEqual(first["before"], dark["before"])
        self.assertNotEqual(first["after"], dark["after"])
        self.assertGreater(dark["different_pixels"], 0)
        self.assertEqual(dark["compared_pixels"], 1280 * 800)
        self.assertNotEqual(dark["before"]["sha256"], dark["after"]["sha256"])
        paired = next(row for row in capture["contrast_samples"] if row["scheme"] == "dark")
        self.assertLess(paired["before"]["ratio"], paired["before"]["limit"])
        self.assertGreaterEqual(paired["after"]["ratio"], paired["after"]["limit"])

    def test_offline_search_runs_only_the_captured_handler_and_never_submits(self):
        source = self._source("""<!doctype html><title>Search</title>
            <a href="javascript:void(0)" onclick="toggle_search()">Search</a>
            <div id="searchmenu" style="display:none"><form>
              <input id="searchbox" type="search"><button>Go</button></form></div>
            <script>function toggle_search() {
                document.getElementById('searchmenu').style.display = 'block';
                setTimeout(() => document.getElementById('searchbox').focus(), 30);
            }
            document.addEventListener('submit', () => document.getElementById('searchbox').remove());
            </script>
            <script>document.getElementById('searchbox').remove()</script>""")

        async def exercise():
            async with preview_capture._replay(self.browser, source, ()) as (_, _, evaluate):
                policy = await preview_capture._search_policy(evaluate)
            self.assertIsNotNone(policy)
            return await preview_capture._sqlite_search(self.browser, source, (), policy)

        action = self.wait(exercise())
        self.assertEqual(action["before"], dict(panel_visible=False, field_visible=False, focused=False))
        self.assertEqual(action["after"], dict(panel_visible=True, field_visible=True, focused=True))

    def test_reviewed_demo_clears_failures_without_erasing_inactive_state(self):
        specimen = ROOT / "web-example" / "ai-slop-demo" / "index.html"
        if not specimen.is_file():
            self.skipTest("ai-slop-demo specimen missing")

        res = self.wait(autofix.run_before_after_async(
            self.browser, pagecheck._source(str(specimen)), self.bounds, pixels=True, full_page=False, keyboard=True,
            proposals=yaml.safe_load(specimen.with_name("fixes.yaml").read_text(encoding="utf-8")),
        ))
        self.assertEqual(res["delta"]["fail_after"], 0)
        reviews = [f for f in res["after_report"]["findings"] if f["status"] == "REVIEW"]
        self.assertEqual([(r["rule"], r["disposition"]) for r in reviews], [("color-contrast", "exempt")], reviews)
        outside = [
            f for f in res["after_report"]["findings"]
            if f.get("status") == "UNKNOWN" and f.get("reason") == "outside"
        ]
        self.assertEqual(outside, [])

    def test_below_fold_pixel_run_is_not_double_counted_as_outside(self):
        html = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Below Fold Gradient</title>
<style>
  html, body { margin: 0; background: #ffffff; color: #0f172a; font: 16px/1.5 Arial, sans-serif; }
  .spacer { height: 1200px; }
  .grad { padding: 24px; background: linear-gradient(90deg, #e0e7ff, #f5f3ff); color: #1e293b; }
</style></head>
<body>
  <div class="spacer">Top content</div>
  <p class="grad">Measured below the fold over gradient.</p>
</body></html>"""

        report = self.wait(pagecheck._inspect(self.browser, self._source(html), self.bounds, pixels=True))
        self.assertTrue(report["observations"].get("pixel_runs"))
        outside = [
            f for f in report["findings"]
            if f.get("status") == "UNKNOWN" and f.get("reason") == "outside"
        ]
        self.assertEqual(outside, [])

    def test_inset_search_button_with_reserved_padding_is_not_rebuilt(self):
        html = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Search Input Group</title>
<style>
  html, body { margin: 0; background: #006dad; color: #0f172a; font: 16px/1.5 Arial, sans-serif; }
  main { padding: 48px 16px; }
  form.sf { position: relative; width: 320px; margin: 0 auto; text-align: center; }
  form.sf input { width: 320px; height: 44px; box-sizing: border-box; background: #ffffff; border: 1px solid #cccccc; border-radius: 2px; padding: 6px 44px 6px 10px; }
  form.sf button { position: absolute; top: 0; right: 0; width: 44px; height: 44px; border: 0; background: transparent; color: #475569; }
</style></head>
<body><main>
  <h1>Search</h1>
  <form class="sf">
    <label for="q" style="position:absolute;left:-9999px">Search</label>
    <input id="q" type="search" placeholder="Search packages">
    <button type="submit" aria-label="Search">Go</button>
  </form>
</main></body></html>"""

        res = self._run(html, pixels=False, full_page=False)

        async def render():
            ctx = await self.browser.new_context(offline=True, java_script_enabled=False, viewport={"width": 1280, "height": 800})
            try:
                page = await ctx.new_page()
                await page.set_content(html)
                css, js, _ = autofix.build_patch(res["before_report"])
                send = (await ctx.new_cdp_session(page)).send
                frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
                world = (await send("Page.createIsolatedWorld", {"frameId": frame}))["executionContextId"]
                if js:
                    await send("Runtime.evaluate", dict(expression=js, contextId=world, returnByValue=True))
                if css:
                    await send("Runtime.evaluate", dict(
                        expression="(() => { const s = document.createElement('style');"
                                   f" s.textContent = {json.dumps(css)};"
                                   " (document.head || document.documentElement).appendChild(s); })()",
                        contextId=world, returnByValue=True,
                    ))
                return await page.evaluate("""() => {
                    const inp = document.querySelector('#q');
                    const btn = document.querySelector('form.sf button');
                    const ir = inp.getBoundingClientRect();
                    const br = btn.getBoundingClientRect();
                    return {
                        parent: inp.parentElement.localName,
                        padding: parseFloat(getComputedStyle(inp).paddingRight),
                        ir: {left: ir.left, right: ir.right},
                        br: {left: br.left, right: br.right, top: br.top, bottom: br.bottom},
                    };
                }""")
            finally:
                await ctx.close()

        geom = self.wait(render())
        overlaps = [
            f for f in res["after_report"]["findings"]
            if f.get("rule") == "space-no-overlap"
        ]
        self.assertEqual([f["disposition"] for f in overlaps], ["intentional"])
        self.assertNotIn("space-no-overlap", [a["rule"] for a in res["actions"]])
        self.assertEqual(geom["parent"], "form")
        self.assertGreaterEqual(geom["br"]["left"], geom["ir"]["right"] - geom["padding"] - 0.5)
        self.assertLessEqual(geom["br"]["right"], geom["ir"]["right"] + 0.5)

    def test_autofix_separates_nested_button_without_inventing_content_or_behavior(self):

        html = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>New AI Slop Static Detectors</title>
<style>
  body { margin: 0; font: 16px/1.5 Arial, sans-serif; color: #0f172a; background: #ffffff; }
  main { max-width: 720px; margin: 0 auto; padding: 24px; }
  .row { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin: 12px 0; }
  .btn { min-height: 32px; padding: 6px 12px; border: 1px solid #334155; background: #ffffff; color: #0f172a; cursor: pointer; display: inline-flex; align-items: center; }
  .panel { padding: 12px; border: 1px solid #cbd5e1; background: #f8fafc; margin-top: 8px; }
  .link-wrap { display: inline-flex; align-items: center; gap: 8px; text-decoration: underline; color: #1d4ed8; padding: 4px 0; }
  label { display: block; font-weight: 600; margin-top: 12px; }
  input { min-height: 36px; padding: 6px 8px; border: 1px solid #334155; }
</style></head>
<body><main>
  <h1>AI Slop Verification Fixture</h1>
  <p>Metric leak: <strong>NaN%</strong> and <span>[object Object]</span></p>
  <div class="row">
    <div class="btn" role="button">Unfocusable action</div>
    <button type="button" class="btn" onclick="alert('Coming soon')">Stub action</button>
    <button type="button" class="btn" aria-expanded="false" aria-controls="panel-1">Details</button>
  </div>
  <div id="panel-1" class="panel">Visible controlled panel content.</div>
  <div class="row">
    <a href="#panel-1" class="link-wrap">View details <button type="button" class="btn">Copy</button></a>
  </div>
  <div class="row">
    <img src="https://via.placeholder.com/120x90" width="120" height="90" alt="">
    <a href="https://placehold.co/600x400" style="color:#1d4ed8;text-decoration:underline">Dummy link</a>
  </div>
  <form>
    <label for="bad-email">Email</label>
    <input id="bad-email" type="email" autocomplete="email" aria-invalid="true" aria-errormessage="bad-email-err">
    <div id="bad-email-err" hidden></div>
  </form>
</main></body></html>"""

        res = self._run(html, pixels=False, full_page=False, keyboard=True)
        before_audits = {f.get("audit") for f in res["before_report"]["findings"]}
        for expected in (
            "unfocusable-aria-control",
            "nested-interactive",
            "aria-state-mismatch",
            "stub-click-handler",
            "placeholder-stub-text",
            "placeholder-asset-url",
        ):
            self.assertIn(expected, before_audits, f"Missing before audit: {expected} in {before_audits}")
        remaining = {f.get("audit") for f in res["after_report"]["findings"]}
        self.assertNotIn("nested-interactive", remaining)
        self.assertTrue({"unfocusable-aria-control", "aria-state-mismatch", "stub-click-handler",
                         "placeholder-stub-text", "placeholder-asset-url"} <= remaining)
        self.assertIn("state-keyboard", res["delta"]["remaining_rules"])


if __name__ == "__main__":
    unittest.main()
