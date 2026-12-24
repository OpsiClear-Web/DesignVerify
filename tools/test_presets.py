"""Tests for optional measurable utility presets in automated design replacement generation."""
import asyncio
from contextlib import redirect_stderr
import importlib.util
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import blueprint
import chrome
import cli
import pagecheck
import policy
import presets
from test_blueprint import _pattern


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
                self.assertTrue(utility["safety_invariants_passed"], utility)
                self.assertGreaterEqual(utility["min_contrast_ratio"], 4.5)
                self.assertEqual(utility["chromostereopsis_pairs"], 0)
                self.assertIsNone(utility["horizontal_centroid_threshold"])
                self.assertTrue(0.0 <= utility["horizontal_centroid_offset"] <= 1.0)
                self.assertTrue(any(name in n for n in notes))

        _, _, custom = blueprint.render_with_utility(
            pattern, PROFILE, scale="golden", composition="thirds", harmony="triadic"
        )
        self.assertEqual(custom["preset"], "custom")
        self.assertEqual(custom["scale_ratio_target"], 1.618)
        self.assertTrue(custom["safety_invariants_passed"])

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
        from playwright.async_api import async_playwright

        cls.loop = asyncio.new_event_loop()
        cls.playwright = cls.loop.run_until_complete(async_playwright().start())
        cls.browser = cls.loop.run_until_complete(chrome.launch(cls.playwright))

    @classmethod
    def tearDownClass(cls):
        cls.loop.run_until_complete(cls.browser.close())
        cls.loop.run_until_complete(cls.playwright.stop())
        cls.loop.close()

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
                        report = self.loop.run_until_complete(
                            pagecheck._inspect(self.browser, pagecheck._source(str(out)), bounds)
                        )
                    finally:
                        for ctx in self.browser.contexts:
                            if ctx not in kept:
                                self.loop.run_until_complete(ctx.close())
                    fails = [f for f in report["findings"] if f["status"] == "FAIL"]
                    self.assertEqual(fails, [], f"{name} produced FAIL: {fails}")
                    audits = {f.get("audit") for f in report["findings"]}
                    self.assertNotIn("dark-ink-halation", audits)
                    self.assertNotIn("forced-colors-boundary", audits)
                    self.assertNotIn("chromostereopsis-pair", audits)
                    self.assertTrue(utility["safety_invariants_passed"])


if __name__ == "__main__":
    unittest.main()
