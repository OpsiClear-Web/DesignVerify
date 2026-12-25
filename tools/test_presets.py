"""Tests for optional measurable utility presets in automated design replacement generation."""
import asyncio
from contextlib import redirect_stderr
import importlib.util
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import blueprint
import cli
import pagecheck
import policy
import presets
from test_blueprint import _pattern
import test_browser


PROFILE = {"targets": {"pointer_min": 24, "touch_min": 44}, "type_roles": {"body": {"size": 16}}}


class PresetUnitTests(unittest.TestCase):
    def test_all_harmony_palettes_meet_safety_invariants(self):
        for name, pal in presets.HARMONIES.items():
            if pal is None:
                continue
            with self.subTest(harmony=name):
                for fg_key, bg_key in (("ink", "canvas"), ("ink", "surface"), ("muted", "canvas"), ("action_ink", "action_bg")):
                    ratio = policy.contrast(pal[fg_key], pal[bg_key])
                    self.assertGreaterEqual(ratio, 4.5, f"{name}: {fg_key} on {bg_key} is {ratio:.2f}:1")
                if name == "dark-safe":
                    self.assertLessEqual(policy.luminance(pal["ink"]), policy.LIMITS["ink_max"])
                    self.assertGreaterEqual(policy.luminance(pal["ink"]), policy.LIMITS["ink_min"])

    def test_default_render_returns_none_utility(self):
        html, notes, utility = blueprint.render_with_utility(_pattern(), PROFILE)
        self.assertIsNone(utility)
        self.assertIn("<!DOCTYPE html>", html)
        self.assertTrue(notes)

    def test_all_named_presets_and_custom_overrides_compute_utility(self):
        pattern = _pattern()
        for name in presets.PRESETS:
            with self.subTest(preset=name):
                html, notes, utility = blueprint.render_with_utility(pattern, PROFILE, preset=name)
                self.assertIn("<!DOCTYPE html>", html)
                self.assertEqual(utility["preset"], name)
                self.assertEqual(utility["leaf_count"], 5)
                self.assertEqual(utility["heading_levels"], ["h1", "h2"])
                self.assertTrue(utility["contrast_floor_met"], utility)
                self.assertGreaterEqual(utility["min_contrast_ratio"], 4.5)
                self.assertEqual(utility["optical_shimmer_pairs"], 0)
                self.assertNotIn("safety_invariants_passed", utility)
                self.assertNotIn("chromostereopsis_pairs", utility)
                self.assertNotIn("horizontal_centroid_offset", utility)
                self.assertNotIn("horizontal_centroid_threshold", utility)
                self.assertTrue(any(name in n for n in notes))

        _, _, custom = blueprint.render_with_utility(
            pattern, PROFILE, scale="golden", composition="thirds", harmony="triadic"
        )
        self.assertEqual(custom["preset"], "custom")
        self.assertEqual(custom["scale_ratio_target"], 1.618)
        self.assertTrue(custom["contrast_floor_met"])

    def test_list_presets_returns_defensive_metadata_copies(self):
        meta = presets.list_presets()
        self.assertEqual(set(meta), {"presets", "scales", "compositions", "harmonies"})
        self.assertEqual(set(meta["presets"]), set(presets.PRESETS))
        self.assertEqual(set(meta["scales"]), set(presets.SCALES))
        self.assertEqual(meta["compositions"], list(presets.COMPOSITIONS))
        self.assertEqual(set(meta["harmonies"]), set(presets.HARMONIES))
        meta["compositions"].append("invalid")
        meta["scales"]["preserve"] = 9.9
        self.assertNotIn("invalid", presets.COMPOSITIONS)
        self.assertIsNone(presets.SCALES["preserve"])

    def test_measure_utility_adjacent_step_ratio_and_shimmer_is_descriptive(self):
        spec = presets.resolve(scale="major-third")
        # h1/h2 = 1.25, h2/h3 = 1.25, h3/p = 1.25 -> median 1.25 (not 1.953 top/body).
        kinds = ["group", "h1", "h2", "h3", "p"]
        sizes = [16.0, 31.25, 25.0, 20.0, 16.0]
        # Small red on blue triggers optical shimmer telemetry and fails contrast floor on contrast alone.
        pairs = [("#ff0000", "#0000ff", 14.0), ("#0f172a", "#ffffff", 16.0)]
        utility_low = presets.measure_utility([], kinds, sizes, pairs, spec)
        self.assertEqual(utility_low["scale_ratio_achieved"], 1.25)
        self.assertEqual(utility_low["heading_levels"], ["h1", "h2", "h3"])
        self.assertEqual(utility_low["leaf_count"], 4)
        self.assertEqual(utility_low["optical_shimmer_pairs"], 1)
        self.assertFalse(utility_low["contrast_floor_met"])

        # Single-heading fallback uses top_head / body_ref.
        single = presets.measure_utility(
            [], ["group", "h1", "p"], [16.0, 24.0, 16.0], [("#0f172a", "#ffffff", 16.0)], spec
        )
        self.assertEqual(single["scale_ratio_achieved"], 1.5)
        self.assertEqual(single["heading_levels"], ["h1"])
        self.assertEqual(single["leaf_count"], 2)
        self.assertTrue(single["contrast_floor_met"])

        # Optical shimmer on its own never flips contrast_floor_met to False.
        patched = presets._is_optical_shimmer_pair
        try:
            presets._is_optical_shimmer_pair = lambda fg, bg, sz: True
            shimmer_only = presets.measure_utility(
                [], ["group", "h1", "p"], [16.0, 24.0, 16.0], [("#0f172a", "#ffffff", 16.0)], spec
            )
            self.assertEqual(shimmer_only["optical_shimmer_pairs"], 1)
            self.assertTrue(shimmer_only["contrast_floor_met"])
        finally:
            presets._is_optical_shimmer_pair = patched

    def test_composition_css_scopes_grid_away_from_multi_link_rows(self):
        for mode in ("thirds", "golden"):
            css = presets.composition_css(mode)
            self.assertIn(".page .row:not(:has(> a:nth-child(3)))", css)
            self.assertIn("display: grid", css)

    def test_cli_compose_parses_preset_flags_and_rejects_unknown_preset(self):
        args = cli._arguments(["compose", "bp.json", "--out", "out.html", "--preset", "editorial-golden", "--harmony", "dark-safe"])
        self.assertEqual(args.preset, "editorial-golden")
        self.assertEqual(args.harmony, "dark-safe")
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            cli._arguments(["compose", "bp.json", "--out", "out.html", "--preset", "bogus"])


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright and Chrome for browser checks")
class PresetBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wait, cls.browser = test_browser.shared_chrome()

    def test_every_named_preset_passes_pagecheck_without_fail_or_regression(self):
        bounds = pagecheck.limits(PROFILE["targets"])
        pattern = _pattern()
        with TemporaryDirectory() as tmp:
            for name in presets.PRESETS:
                with self.subTest(preset=name):
                    html, _, utility = blueprint.render_with_utility(pattern, PROFILE, preset=name)
                    out = Path(tmp) / f"{name}.html"
                    out.write_text(html, encoding="utf-8")
                    kept = list(self.browser.contexts)
                    try:
                        report = self.wait(
                            pagecheck._inspect(self.browser, pagecheck._source(str(out)), bounds)
                        )
                    finally:
                        for ctx in self.browser.contexts:
                            if ctx not in kept:
                                self.wait(ctx.close())
                    fails = [f for f in report["findings"] if f["status"] == "FAIL"]
                    self.assertEqual(fails, [], f"{name} produced FAIL: {fails}")
                    audits = {f.get("audit") for f in report["findings"]}
                    self.assertNotIn("dark-ink-halation", audits)
                    self.assertNotIn("forced-colors-boundary", audits)
                    self.assertNotIn("chromostereopsis-pair", audits)
                    self.assertTrue(utility["contrast_floor_met"])

    def test_multi_link_row_stays_flex_under_thirds_and_golden(self):
        pattern = _pattern()
        pattern["nodes"].append(dict(parent=6, kind="link", layout="stack", style=4, box=[12, 44, 120, 44]))
        pattern["content"]["items"].append(dict(node=9, text="Contact", href="https://example.org/contact"))

        async def check_display(html):
            ctx = await self.browser.new_context(viewport={"width": 1280, "height": 800}, java_script_enabled=False)
            try:
                page = await ctx.new_page()
                await page.set_content(html)
                return await page.locator("#block-6").evaluate("e => getComputedStyle(e).display")
            finally:
                await ctx.close()

        for mode in ("thirds", "golden"):
            with self.subTest(composition=mode):
                html, _, _ = blueprint.render_with_utility(pattern, PROFILE, composition=mode)
                display = self.wait(check_display(html))
                self.assertEqual(display, "flex")

    def test_dark_ground_preserve_harmony_avoids_halation(self):
        bounds = pagecheck.limits(PROFILE["targets"])
        base = dict(paper="#121212", ink="#262626", font="sans", size=16, weight=400, leading=1.5,
                    align="start", padding=[20, 24, 20, 24], gap=12, radius=0)
        pattern = dict(
            version=1,
            viewport=[1280, 800],
            omissions=[],
            styles=[base, dict(base, size=32, weight=700)],
            nodes=[
                dict(parent=None, kind="group", layout="stack", style=0, box=[0, 0, 1280, 800]),
                dict(parent=0, kind="h1", layout="stack", style=1, box=[24, 20, 600, 48]),
                dict(parent=0, kind="p", layout="stack", style=0, box=[24, 80, 600, 32]),
            ],
            content=dict(
                title="Dark preserve",
                lang="en",
                items=[dict(node=1, text="Evening schedule"), dict(node=2, text="Doors open at seven.")],
            ),
        )
        html, _, utility = blueprint.render_with_utility(pattern, PROFILE, harmony="preserve")
        self.assertTrue(utility["contrast_floor_met"], utility)
        self.assertLessEqual(utility["max_dark_ink_luminance"], policy.LIMITS["ink_max"])
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "dark-preserve.html"
            out.write_text(html, encoding="utf-8")
            kept = list(self.browser.contexts)
            try:
                report = self.wait(
                    pagecheck._inspect(self.browser, pagecheck._source(str(out)), bounds)
                )
            finally:
                for ctx in self.browser.contexts:
                    if ctx not in kept:
                        self.wait(ctx.close())
            audits = {f.get("audit") for f in report["findings"]}
            self.assertNotIn("dark-ink-halation", audits)


if __name__ == "__main__":
    unittest.main()
