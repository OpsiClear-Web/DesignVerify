from copy import deepcopy
import json
import shutil
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

import catalog
import design
from policy import LIMITS
import profile_checks


class DesignCommandTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.context = self.root / "context.yaml"
        self.editor = dict(platform="desktop", product="node-editor", density="high",
                           input=["mouse", "keyboard"], audience="professional", theme="dark")
        self.context.write_text(yaml.safe_dump({"context": self.editor}), encoding="utf-8")

    def command(self, *flags, status=0):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = design.main([str(self.context), *map(str, flags)])
        self.assertEqual(code, status, output.getvalue())
        return output.getvalue()

    def custom_profile(self):
        template = catalog.PROFILES / "default.yaml"
        shutil.copyfile(template, self.root / "default.yaml")
        self.addCleanup(setattr, catalog, "PROFILES", catalog.PROFILES)
        catalog.PROFILES = self.root
        return catalog.load(template)

    def test_missing_colours_and_small_control_need_independent_repairs(self):
        layout = self.root / "layout.json"
        item = dict(id="port\nPASS\x1b[0m", x=0, y=0, w=8, h=8, interactive=True)
        layout.write_text(json.dumps({"items": [item]}), encoding="utf-8")
        brief = self.command("--layout", layout)
        self.assertIn("connect (default)", brief)
        self.assertNotIn("\nPASS", brief)
        self.assertNotIn("\x1b", brief)
        data = json.loads(self.command("--json", "--layout", layout))
        self.assertNotIn("experience", data["layout"])
        findings = {f["rule"]: f for f in data["layout"]["findings"]}
        self.assertEqual(findings["color-contrast"]["status"], "unknown")
        self.assertEqual(findings["state-target-size"]["status"], "below")
        for rid, finding in findings.items():
            self.assertEqual(finding["item"], item["id"])
            owner = next(d for d in data["decisions"] if rid in d["rules"])
            self.assertEqual(finding["remedy"], owner["remedy"])
        self.assertNotEqual(findings["color-contrast"]["remedy"], findings["state-target-size"]["remedy"])

    def test_high_caption_is_reviewed_even_when_target_and_contrast_are_adequate(self):
        layout = self.root / "toolbar.json"
        button = dict(id="compare", x=50, y=100, w=120, h=40, interactive=True, text_px=16,
                      foreground="#000000", background=["#ffffff"],
                      label_bounds=dict(x=80, y=103, w=60, h=14))
        layout.write_text(json.dumps({"items": [button]}), encoding="utf-8")
        report = json.loads(self.command("--layout", layout, "--json"))["layout"]
        issue, = report["findings"]
        self.assertEqual((issue["rule"], issue["item"], issue["status"]), ("type-optical-centre", "compare", "review"))
        self.assertEqual((issue["offset_px"], issue["top_gap_px"], issue["bottom_gap_px"]), (10, 3, 23))
        self.assertIn("compare [review type-optical-centre]", self.command("--layout", layout))
        button["label_bounds"]["y"] = 113
        layout.write_text(json.dumps({"items": [button]}), encoding="utf-8")
        report = json.loads(self.command("--layout", layout, "--json"))["layout"]
        self.assertEqual(report["findings"], [])
        row, = (m for m in report["metrics"] if m["rule"] == "type-optical-centre")
        self.assertEqual((row["grade"], row["offset_px"], row["status"]), ("heuristic", 0, "within"))

    def test_layout_separates_failed_operations_and_gives_specific_retries(self):
        layout = catalog.ROOT / "examples" / "messy.json"
        report = json.loads(self.command("--layout", layout, "--json"))["layout"]
        self.assertEqual(report["action_count"], 5)
        self.assertTrue(any(f["item"] == "a3" for f in report["findings"]))
        failed = {f["action"]: f for f in report["action_findings"]}
        self.assertEqual(set(failed), {"collapse-group", "delete-edge", "delete-project"})
        brief = self.command("--layout", layout)
        for action, cause in (("collapse-group", "open"), ("delete-edge", "edges"), ("delete-project", "loss")):
            row = failed[action]
            self.assertEqual((row["rule"], row["status"]), ("state-undo-over-confirm", "failed"))
            self.assertIn(cause, (row["expected"] + row["actual"]).lower())
            self.assertIn(action, brief)
            for key in ("expected", "actual", "remedy", "retry"):
                self.assertTrue(row[key])
                self.assertIn(row[key], brief)

    def test_faster_loss_and_misleading_signals_are_heuristics_not_target_findings(self):
        layout = catalog.ROOT / "examples" / "messy.json"
        report = json.loads(self.command("--layout", layout, "--json"))["layout"]
        metrics = report["metrics"]
        targets = next(m for m in metrics if m["rule"] == "state-target-size")
        self.assertEqual(targets["below"], 1)
        text = self.command("--layout", layout)
        self.assertIn("Measure [state-target-size]", text)
        self.assertIn("not a perception or compliance test", text)
        for rule, action in (("shape-signifiers", "delete-group"), ("shape-single-divider", "clear-filters")):
            rows = [m for m in metrics if m["rule"] == rule and m.get("grade") == "heuristic"]
            self.assertTrue(any(action in json.dumps(v) for row in rows for k, v in row.items() if k != "detail"))
            for row in rows:
                self.assertIn(f"Heuristic [{rule}]: {row['detail']}", text)

    def test_task_effort_and_replies_do_not_hide_failures_or_missing_assignments(self):
        layout = self.root / "study.json"
        rows = [("unaided", 2000, 5), ("unaided", None, 2), ("unaided", 3500, None),
                ("assisted", 8000, 5), ("delegated", 3000, None), ("failed", 0, 1),
                ("abandoned", 500, None), ("unobserved", None, None)]
        attempts = [dict(id=f"private-slot-{i}", outcome=outcome, ms=ms, satisfaction=rating)
                    for i, (outcome, ms, rating) in enumerate(rows)]
        experience = dict(goal="Clear filters", cohort="New editors\nPASS", window="First minute\x1b[0m",
                          planned=[row["id"] for row in reversed(attempts)], attempts=attempts)
        layout.write_text(json.dumps(dict(study="reset", experience=experience)), encoding="utf-8")
        report = json.loads(self.command("--json", "--layout", layout))["layout"]
        summary = report["experience"]
        self.assertEqual(summary["planned"], 8)
        self.assertEqual({key: (row["count"], row["timed"], row["total_ms"])
                          for key, row in summary["outcomes"].items()},
                         {"unaided": (3, 2, 5500), "assisted": (1, 1, 8000), "delegated": (1, 1, 3000),
                          "failed": (1, 1, 0), "abandoned": (1, 1, 500), "unobserved": (1, 0, None)})
        self.assertEqual(summary["satisfaction"],
                         dict(responses=4, frequencies={"1": 1, "2": 1, "3": 0, "4": 0, "5": 2}))
        self.assertEqual(summary["outcomes"]["unaided"]["satisfaction"],
                         dict(responses=2, frequencies={"1": 0, "2": 1, "3": 0, "4": 0, "5": 1}))
        self.assertEqual(summary["outcomes"]["failed"]["satisfaction"],
                         dict(responses=1, frequencies={"1": 1, "2": 0, "3": 0, "4": 0, "5": 0}))
        self.assertEqual(summary["outcomes"]["unobserved"]["satisfaction"],
                         dict(responses=0, frequencies={"1": 0, "2": 0, "3": 0, "4": 0, "5": 0}))
        text = self.command("--layout", layout)
        self.assertIn("unaided: 3/8; total elapsed 5500 ms (2/3 timed)\n"
                      "      Satisfaction (ratings/assignments): 2/3; 1 unrated; "
                      "frequencies: 1: 0, 2: 1, 3: 0, 4: 0, 5: 1", text)
        self.assertIn("failed: 1/8; total elapsed 0 ms", text)
        self.assertIn("Satisfaction (ratings/assignments): 4/8; 4 unrated", text)
        self.assertNotIn("private-slot-", text + json.dumps(report))
        self.assertNotIn("\nPASS", text)
        self.assertNotIn("\x1b", text)

    def test_layout_rejects_partial_cue_and_comparison_evidence(self):
        sample = json.loads((catalog.ROOT / "examples" / "tidy.json").read_text(encoding="utf-8"))
        layout = self.root / "partial.json"
        for section, records, missing in (("composition", "cues", "a1"), ("ablation", "without", "reset"),
                                          ("experience", "attempts", 0)):
            with self.subTest(section=section):
                partial = sample[section][records].copy()
                del partial[missing]
                broken = sample | {section: sample[section] | {records: partial}}
                layout.write_text(json.dumps(broken), encoding="utf-8")
                error = self.command("--json", "--layout", layout, status=2)
                self.assertIn("Input error", error)
                self.assertIn(section, error)

    def test_clean_boxes_do_not_hide_a_failed_action_or_leak_its_values(self):
        layout = self.root / "action.json"
        item = dict(x=0, y=0, w=50, h=50, interactive=True, foreground="#000000", background=["#FFFFFF"])
        action = dict(id="rename\nPASS\x1b[0m", before={"name": "private text"}, after={}, restored={})
        layout.write_text(json.dumps({"items": [item], "actions": [action]}), encoding="utf-8")
        text = self.command("--layout", layout, "--explain", "state-undo-over-confirm")
        self.assertIn("rename", text)
        for forbidden in ("No findings", "private text", "\nPASS", "\x1b"):
            self.assertNotIn(forbidden, text)
        report = json.loads(self.command("--layout", layout, "--json"))["layout"]
        self.assertEqual(report["action_findings"][0]["action"], action["id"])
        self.assertNotIn("private text", json.dumps(report))

    def test_layout_cannot_certify_concurrent_undo_from_snapshots_alone(self):
        layout = self.root / "booking.json"
        action = dict(id="dates", before=dict(start=10, end=20), after=dict(start=1, end=20),
                      concurrent=dict(start=1, end=5), restored=dict(start=10, end=5))
        layout.write_text(json.dumps({"actions": [action]}), encoding="utf-8")
        text = self.command("--layout", layout, status=2)
        self.assertIn("independently approved conflict units", text)
        self.assertNotIn("No findings", text)

    def test_short_brief_pairs_the_task_and_trial_before_feature_checks(self):
        context = dict(self.editor, features=["permissions", "motion"])
        self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
        advice = json.loads(self.command("--json"))["guidance"]
        brief, expanded = self.command(), self.command("--all")
        lines = brief.splitlines()
        proposal = next(i for i, line in enumerate(lines) if advice["patterns"][0] in line)
        self.assertIn(advice["checks"][0], lines[proposal + 1])
        for cue in ("still signed in", "rapid reversal", "stale feedback", "soft keyboard"):
            check = next(c for c in advice["checks"] if cue in c)
            self.assertLess(brief.index(advice["checks"][0]), brief.index(check))
            self.assertIn(check, expanded)
        for cue in ("untimed", "delegated", "repeated navigation"):
            check = next(c for c in advice["checks"] if cue in c)
            self.assertIn(check, expanded)
            self.assertNotIn(check, brief)
        self.assertIn("screen reader", brief)

    def test_no_items_and_no_pointer_are_not_evidence_or_feature_waivers(self):
        self.editor["input"] = ["keyboard"]
        self.context.write_text(yaml.safe_dump({"context": self.editor}), encoding="utf-8")
        layout = self.root / "empty.json"
        layout.write_text("{}", encoding="utf-8")
        data = json.loads(self.command("--layout", layout, "--json"))
        scope = {rid: d["status"] for d in data["decisions"] for rid in d["rules"]}
        self.assertEqual(scope["state-target-size"], "outside")
        self.assertEqual(scope["state-keyboard"], "active")
        self.assertEqual(scope["state-forms"], "conditional")
        self.assertIsNone(data["guidance"]["tokens"]["target_px"])
        self.assertIn("unknown", " ".join(data["layout"]["limits"]))

    def test_mobile_editorial_keeps_universal_safeguards_and_explains_mismatches(self):
        context = dict(self.editor, platform="mobile", style="editorial", input=["keyboard"])
        self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
        data = json.loads(self.command("--json"))
        owners = {d["id"]: d for d in data["decisions"]}
        for rid, scope, status in (
            ("state-keyboard", "universal", "active"),
            ("color-contrast", "universal", "active"),
            ("depth-effects", "universal", "active"),
            ("time-motion", "motion", "conditional"),
            ("time-choreography", "motion", "conditional"),
            ("state-target-size", "pointer", "outside"),
            ("space-soft-keyboard", "universal", "active"),
            ("space-zones", "platform:desktop", "outside"),
            ("type-families", "style:utility", "outside"),
            ("type-role-count", "style:utility", "outside"),
            ("type-card-tiers", "style:utility", "outside"),
            ("color-accent-budget", "style:utility", "outside"),
            ("color-dark-paint", "look:dark", "active"),
            ("color-glass-backdrops", "look:glass", "outside"),
        ):
            with self.subTest(rule=rid):
                rule = data["rules"][rid]
                self.assertEqual((rule["design_scope"], rule["applicability"]), (scope, status))
                owner = owners[rule["decision"]]
                self.assertEqual(owner["status"], status)
                self.assertTrue(owner["reason"])
        text = self.command("--all")
        self.assertIn("active (Universal)", text)
        self.assertIn("outside (Platform: desktop)", text)
        self.assertIn("outside (Style: utility)", text)
        keyboard = owners[data["rules"]["space-soft-keyboard"]["decision"]]
        self.assertEqual(text.count(keyboard["remedy"]), 1)
        brief = self.command()
        self.assertIn("style: editorial | look: dark", brief)
        self.assertIn("soft keyboard", brief)
        self.assertIn("must (required)", brief)
        self.assertIn("should (recommended)", brief)
        self.assertIn("optional tactics", brief)

    def test_desktop_convertible_can_correct_a_field_with_the_keyboard_open(self):
        context = dict(self.editor, product="form", input=["keyboard", "touch"])
        self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
        text = self.command("--explain", "space-soft-keyboard")
        self.assertIn("active (Universal)", text)
        self.assertIn("Where text entry supports an on-screen keyboard", text)
        self.assertIn("without dismissing the keyboard", text)

    def test_short_utility_palette_warns_but_does_not_block_or_apply_to_editorial(self):
        profile = self.custom_profile()
        profile["type_roles"] = {
            "body": {"size": 14, "weight": 400}, "title": {"size": 16, "weight": 700},
            "label": {"size": 12, "weight": 600, "case": "upper"}, "note": {"size": 12, "weight": 400},
        }
        (self.root / "compact.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
        for style in ("editorial", "utility"):
            with self.subTest(style=style):
                context = dict(self.editor, style=style)
                self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
                checks = json.loads(self.command("--profile", "compact", "--json"))["profile"]["checks"]
                if style == "utility":
                    row = checks["type-role-count"]
                    self.assertEqual((row["status"], row["level"], row["blocking"]), ("FAIL", "should", False))
                    self.assertIn("4 named type roles", row["detail"])
                    self.assertIn("local advisory", row["detail"])
                    self.assertEqual(checks["type-mono-scale"]["status"], "REVIEW")
                    self.assertIn("not a size token", checks["type-mono-scale"]["detail"])
                else:
                    self.assertNotIn("type-role-count", checks)

    def test_utility_checks_warn_only_when_selected_and_do_not_gate_shared_checks(self):
        profile = self.custom_profile()
        del profile["fonts"]["mono"]
        (self.root / "no-mono.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
        flags = ("--profile", "no-mono")
        for style, status in ((None, "conditional"), ("editorial", "outside"), ("utility", "active")):
            with self.subTest(style=style):
                context = self.editor if style is None else dict(self.editor, style=style)
                self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
                data = json.loads(self.command(*flags, "--json"))
                checks = data["profile"]["checks"]
                self.assertIn("color-contrast", checks)
                self.assertIn("type-stem-floor", checks)
                rule = data["rules"]["type-mono-scale"]
                self.assertEqual((rule["design_scope"], rule["applicability"]), ("style:utility", status))
                if status == "active":
                    row = checks["type-mono-scale"]
                    self.assertEqual((row["status"], row["level"], row["blocking"]), ("UNKNOWN", "should", False))
                    text = self.command(*flags)
                    self.assertIn("Warning: UNKNOWN type-mono-scale", text)
                    self.assertEqual(text.count(row["remedy"]), 1)
                else:
                    self.assertNotIn("type-mono-scale", checks)
                explanation = self.command(*flags, "--explain", "type-families")
                self.assertIn("type-families [SHOULD]", explanation)
                self.assertIn(f"{status} (Style: utility)", explanation)
                if style is None:
                    self.assertIn("style: unconfirmed", explanation)
                    self.assertIn("context.style", explanation)

    def test_explain_separates_flash_alternatives_from_the_generic_range_guarantee(self):
        rules = json.loads(self.command("--json"))["rules"]
        model = rules["time-flashing"]["model"]
        self.assertEqual(rules["time-flashing"]["proofs"], ["sample_range_exact"])
        calculation = model["computed"].lower()
        for term in ("general", "red", " or ", "area"):
            self.assertIn(term, calculation)
        for limit in ("flash_count", "flash_area_sr"):
            self.assertIn(str(LIMITS[limit]), calculation)
            self.assertNotIn(str(LIMITS[limit]), model["claim"])
        text = self.command("--explain", "time-flashing")
        self.assertIn(f"Assumptions: {model['assumes']}", text)
        self.assertIn(f"Computed by Python: {model['computed']}", text)
        self.assertIn(f"Still to observe: {model['open']}", text)
        self.assertNotIn("Supporting lemmas:", text)

        self.assertNotIn("computed", rules["type-line-height"]["model"])
        abstract = self.command("--explain", "type-line-height")
        self.assertIn("line_ink_nonoverlap", abstract)
        self.assertNotIn("Computed by Python:", abstract)

    def test_explain_credits_both_rules_for_the_recommendation_only(self):
        cases = (
            ("node-editor", "trace", "shape-edge-crossings", "shape-edge-direction", "direction", "crossings"),
            ("reader", "read", "type-measure", "type-user-scaling", "shorter", "width"),
            ("node-editor", "connect", "type-path-truncation", "shape-label-association", "distinguish", "leaf"),
        )
        for product, task, rule, partner, good, bad in cases:
            with self.subTest(task=task):
                context = dict(self.editor, product=product, task=task)
                self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
                text = self.command("--explain", rule)
                self.assertNotIn("RESOLVED [", text)
                self.assertNotIn("BLOCKED [", text)
                choice = next(line for line in text.splitlines() if line.startswith("Recommended ["))
                support, action = choice.split("]: ", 1)
                self.assertIn(rule, support)
                self.assertIn(partner, support)
                self.assertIn(good, action.lower())
                self.assertRegex(text, rf"Counterexample \(avoid\): [^\n]*{bad}[^\n]* Why: \S")

    def test_sensitive_find_changes_the_brief_not_just_the_rule_list(self):
        context = dict(self.editor, product="reader", task="find")
        self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
        plain = self.command()
        context["features"] = ["sensitive"]
        self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
        private = self.command()
        self.assertNotIn("redacted view", plain)
        self.assertIn("redacted view", private)
        self.assertNotIn("Show the heading and matching sentence", private)

    def test_dense_options_are_open_and_separate_from_the_counterexample(self):
        report = json.loads(self.command("--json"))
        advice = report["guidance"]
        example = advice["counterexample"]
        self.assertCountEqual(example["rules"], ["shape-label-association", "type-path-truncation"])
        self.assertNotIn("status", example)
        self.assertEqual(advice["conflicts"], [])
        choice = next(u for u in advice["undetermined"] if "state-primary-actions" in u["rules"])
        self.assertGreaterEqual(len(set(choice["options"])), 2)
        for flags in ((), ("--all",), ("--explain", "state-primary-actions")):
            with self.subTest(flags=flags):
                text = self.command(*flags)
                options = next(line for line in text.splitlines() if line.startswith("Undetermined ["))
                for rid in choice["rules"]:
                    self.assertIn(f"{rid}: {report['rules'][rid]['basis']}", options)
                self.assertNotIn("RESOLVED [", text)
                for option in choice["options"]:
                    self.assertIn(option, text)
                self.assertIn(f"Compare: {choice['compare']}", text)
                if "--explain" not in flags:
                    self.assertIn("Preference: ", text)
                    self.assertIn(f"]: {example['choice']}", text)
                    self.assertIn(f"Counterexample (avoid): {example['avoid']} Why: {example['why']}", text)
        self.assertNotIn("Undetermined [", self.command("--explain", "color-contrast"))

    def test_hard_row_limit_blocks_the_brief_but_keeps_the_repair(self):
        self.editor["row_limit_px"] = 1
        self.context.write_text(yaml.safe_dump({"context": self.editor}), encoding="utf-8")
        data = json.loads(self.command("--json", status=1))
        self.assertEqual(data["status"], "blocked")
        self.assertTrue(any(c["status"] == "blocked" and "state-target-size" in c["rules"] and c["choice"]
                            for c in data["guidance"]["conflicts"]))
        explanation = self.command("--explain", "color-contrast", status=1)
        self.assertIn(f"BLOCKED [state-target-size: {data['rules']['state-target-size']['basis']}]", explanation)
        self.assertNotIn("Counterexample", explanation)

    def test_verify_does_not_publish_a_witness_for_unusable_input(self):
        profile = self.custom_profile()
        profile["targets"]["pointer_min"] = False
        (self.root / "bad.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
        data = json.loads(self.command("--profile", "bad", "--verify", "--json", status=2))
        self.assertEqual(data["status"], "unusable")
        self.assertTrue(data["profile"]["checks"]["state-target-size"]["blocking"])
        self.assertNotIn("verification", data)

        self.editor["row_limit_px"] = True
        self.context.write_text(yaml.safe_dump({"context": self.editor}), encoding="utf-8")
        self.assertIn("context.row_limit_px", self.command("--verify", "--json", status=2))

    def test_verify_rejects_a_cap_that_cannot_be_encoded_exactly(self):
        self.editor["row_limit_px"] = 1e-60
        self.context.write_text(yaml.safe_dump({"context": self.editor}), encoding="utf-8")
        self.assertIn("128-bit rational", self.command("--verify", "--json", status=2))

    def test_verify_does_not_silently_drop_unrepresentable_viewport_sample(self):
        layout = self.root / "tiny.json"
        item = dict(x=1e-60, y=0, w=1, h=1)
        layout.write_text(json.dumps(dict(viewport=dict(w=2, h=2), items=[item])), encoding="utf-8")
        error = self.command("--verify", "--layout", layout, "--json", status=2)
        self.assertIn("128-bit rational", error)

    def test_fractional_target_is_not_rounded_down_for_fit_or_layout(self):
        profile = self.custom_profile()
        profile["targets"] = {"pointer_min": 52.125, "touch_min": 44}
        (self.root / "fraction.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
        self.editor.update(input=["touch", "pen"], row_limit_px=52)
        self.context.write_text(yaml.safe_dump({"context": self.editor}), encoding="utf-8")
        layout = self.root / "layout.json"
        item = dict(x=0, y=0, w=52, h=53, interactive=True)
        layout.write_text(json.dumps({"items": [item]}), encoding="utf-8")
        data = json.loads(self.command("--profile", "fraction", "--layout", layout, "--json", status=1))
        self.assertEqual(data["guidance"]["tokens"]["target_px"], 52.125)
        self.assertTrue(any(f["rule"] == "state-target-size" and f["status"] == "below"
                            for f in data["layout"]["findings"]))
        self.assertNotIn("verification", data)

    def test_named_scales_and_first_detail_slots_reach_a_graph_brief(self):
        profile = self.custom_profile()
        profile["shape"] = {"radius": {"flat": 0}, "stroke": {"hairline": 0.5}}
        profile["motion"] = {"duration_ms": {"skip": 0, "slide": 230}, "easing": {"settle": "ease-out"}}
        profile["zoom"]["slots"] = [14, 19, 50]
        (self.root / "viewer.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
        context = dict(self.editor, product="dashboard", features=["graph", "motion"])
        self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
        flags = ("--profile", "viewer")
        report = json.loads(self.command(*flags, "--json"))
        tokens = report["guidance"]["tokens"]
        self.assertEqual(tokens["shape"], profile["shape"])
        self.assertEqual(tokens["motion"], profile["motion"])
        self.assertEqual(tokens["zoom_min_px"]["body"], 14)
        self.assertEqual(tokens["zoom_min_px"]["cardTitle"], 19)
        checks = report["profile"]["checks"]
        self.assertEqual(checks["type-zoom-floor"]["status"], "REVIEW")
        self.assertEqual(checks["type-zoom-slots"]["status"], "FAIL")
        text = self.command(*flags)
        self.assertIn("compare (default)", text)
        self.assertRegex(text, r"Shape \(CSS px\).*radius flat 0.*stroke hairline 0\.5")
        self.assertRegex(text, r"Motion:.*\(ms\).*slide 230.*settle ease-out")
        self.assertRegex(text, r"first detail slot, CSS px.*body 14.*cardTitle 19")
        self.assertIn("summary with full detail available on selection or zoom", text)
        self.assertIn("Enable reduced motion", text)

    def test_invalid_shape_warns_but_motion_and_zoom_block_only_when_active(self):
        profile = self.custom_profile()
        profile["shape"]["stroke"] = {"broken": False}
        profile["motion"]["easing"] = {"broken": "fast"}
        profile["zoom"]["slots"] = [14, 14, 18]
        (self.root / "bad.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
        flags = ("--profile", "bad")
        context = dict(self.editor, product="dashboard")
        self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
        report = json.loads(self.command(*flags, "--json"))
        checks = report["profile"]["checks"]
        self.assertFalse(checks["shape-radius-stroke"]["blocking"])
        self.assertNotIn("time-motion", checks)
        self.assertNotIn("type-zoom-floor", checks)
        tokens = report["guidance"]["tokens"]
        self.assertIn("body", tokens["type"])
        for key in ("shape", "motion", "zoom_min_px"):
            self.assertNotIn(key, tokens)
        text = self.command(*flags)
        self.assertIn("Warning: UNKNOWN shape-radius-stroke", text)
        for label in ("Shape (CSS px)", "Canvas zoom", "Motion:", "Enable reduced motion"):
            self.assertNotIn(label, text)

        for feature, rid in (("motion", "time-motion"), ("graph", "type-zoom-floor")):
            with self.subTest(feature=feature):
                context["features"] = [feature]
                self.context.write_text(yaml.safe_dump({"context": context}), encoding="utf-8")
                report = json.loads(self.command(*flags, "--json", status=2))
                self.assertIsNone(report["guidance"])
                row = report["profile"]["checks"][rid]
                self.assertEqual(row["status"], "UNKNOWN")
                self.assertTrue(row["blocking"])

    def test_card_warning_preserves_reader_guidance_and_actual_layout_inspection(self):
        reader = dict(self.editor, product="reader", density="regular", audience="general")
        self.context.write_text(yaml.safe_dump({"context": reader}), encoding="utf-8")
        layout = self.root / "reader.json"
        link = dict(id="note", x=0, y=0, w=12, h=12, interactive=True)
        layout.write_text(json.dumps({"items": [link]}), encoding="utf-8")
        profile = self.custom_profile()
        profile["card"]["anatomy"] = {"small": [13]}
        flags = ("--profile", "reader", "--layout", layout)
        for status in ("FAIL", "UNKNOWN"):
            with self.subTest(status=status):
                if status == "UNKNOWN":
                    del profile["card"]
                (self.root / "reader.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
                data = json.loads(self.command(*flags, "--json"))
                row = data["profile"]["checks"]["space-card-height"]
                self.assertEqual((row["status"], row["level"], row["blocking"]), (status, "should", False))
                self.assertEqual(data["status"], "guidance")
                self.assertIn("body", data["guidance"]["tokens"]["type"])
                self.assertTrue(any(f["item"] == "note" and f["rule"] == "state-target-size"
                                    for f in data["layout"]["findings"]))
                brief = self.command(*flags)
                self.assertIn(f"Warning: {status} space-card-height", brief)
                self.assertIn(row["remedy"], brief)
                self.assertIn("note [below state-target-size]", brief)

    def test_required_type_inputs_cannot_be_downgraded_to_preferences(self):
        profile = self.custom_profile()
        for body in (None, {"size": "14", "weight": 400}, {"size": 14, "weight": False}):
            with self.subTest(body=body):
                if body is None:
                    del profile["type_roles"]["body"]
                else:
                    profile["type_roles"]["body"] = body
                (self.root / "bad.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
                data = json.loads(self.command("--profile", "bad", "--json", status=2))
                self.assertEqual(data["status"], "unusable")
                self.assertIsNone(data["guidance"])
                if body is None:
                    self.assertIn("body", data["profile"]["input_error"])
                else:
                    self.assertTrue(data["profile"]["checks"]["type-stem-floor"]["blocking"])

    def test_target_failure_blocks_only_with_pointer_input_even_alongside_a_warning(self):
        profile = self.custom_profile()
        del profile["card"]
        profile["targets"]["pointer_min"] = 1
        (self.root / "bad.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
        text = self.command("--profile", "bad", "--explain", "color-contrast", status=2)
        self.assertIn("Blocking: FAIL state-target-size", text)
        self.assertIn("Warning: UNKNOWN space-card-height", text)

        self.editor["input"] = ["keyboard"]
        self.context.write_text(yaml.safe_dump({"context": self.editor}), encoding="utf-8")
        data = json.loads(self.command("--profile", "bad", "--json"))
        self.assertNotIn("state-target-size", data["profile"]["checks"])
        self.assertIsNone(data["guidance"]["tokens"]["target_px"])

    def test_unusable_profile_reports_both_unknown_and_failure_instead_of_tokens(self):
        profile = self.custom_profile()
        del profile["type_roles"]["body"]
        profile["targets"]["pointer_min"] = 1
        (self.root / "bad.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
        data = json.loads(self.command("--profile", "bad", "--json", status=2))
        self.assertIsNone(data["guidance"])
        results = data["profile"]["checks"]
        self.assertEqual(results["type-body-size"]["status"], "UNKNOWN")
        self.assertEqual(results["state-target-size"]["status"], "FAIL")
        self.assertEqual(results["state-target-size"]["level"], "must")
        self.assertTrue(results["state-target-size"]["blocking"])
        self.assertFalse(results["type-body-size"]["blocking"])
        for rid in ("type-body-size", "state-target-size"):
            self.assertTrue(results[rid]["remedy"])

    def test_open_citation_question_survives_direct_and_diagnostic_paths(self):
        graph = shutil.copytree(catalog.GRAPH, self.root / "graph")
        self.addCleanup(setattr, catalog, "GRAPH", catalog.GRAPH)
        catalog.GRAPH = graph
        sources = catalog.load(graph / "evidence.yaml")
        source = next(s for s in sources if s["id"] == "wcag-1.4.3")
        source["verify"] = "Which edition supports this claim?"
        (graph / "evidence.yaml").write_text(yaml.safe_dump(sources), encoding="utf-8")
        # The other standard still supports the diagnostic, but not this version of the rule.
        rules = catalog.load(graph / "rules.yaml")
        next(r for r in rules if r["id"] == "color-contrast")["evidence"] = ["wcag-1.4.3"]
        (graph / "rules.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
        explanation = self.command("--explain", "color-contrast")
        self.assertIn("wcag-1.4.3 [Standard via rule, Contrast diagnostic]", explanation)
        self.assertIn("wcag-1.4.11 [Standard via Contrast diagnostic]", explanation)
        self.assertIn("Needs verification: Which edition", explanation)
        self.assertEqual(explanation.count(source["claim"]), 1)
        data = json.loads(self.command("--json"))
        self.assertTrue(data["evidence"]["wcag-1.4.3"]["needs_verification"])
        rule = data["rules"]["color-contrast"]
        self.assertEqual(rule["evidence"], ["wcag-1.4.3"])
        self.assertNotIn("Standard", rule["basis"])
        self.assertIn(f"Rule basis: {rule['basis']}", explanation)
        diagnostic = data["principles"]["contrast"]["measure"]
        self.assertIn(diagnostic["threshold_basis"], explanation)
        self.assertIn(diagnostic["assumes"], explanation)
        self.assertIn(diagnostic["formula"], explanation)

    def test_invalid_style_or_selector_in_features_is_an_input_error(self):
        for fields, error in ((dict(style="unknown"), "context.style"),
                              (dict(style="editorial", features=["style:utility"]), "context.features"),
                              (dict(features=["platform:mobile"]), "context.features")):
            with self.subTest(fields=fields):
                self.context.write_text(yaml.safe_dump({"context": self.editor | fields}), encoding="utf-8")
                self.assertIn(error, self.command("--json", status=2))

    def test_a_field_left_blank_counts_as_left_out(self):
        expected = self.command()
        self.context.write_text(yaml.safe_dump({"context": self.editor | dict(task=None, style=None, features=None)}), encoding="utf-8")
        self.assertEqual(self.command(), expected)

    def test_rejects_path_as_profile_bad_layout_unknown_rule_and_duplicate_context(self):
        layout = self.root / "layout.json"
        layout.write_text('{"items": [], "items": []}', encoding="utf-8")
        for flags in (("--profile", "../profiles/default"), ("--layout", layout), ("--explain", "not-a-rule")):
            with self.subTest(flags=flags):
                self.assertIn("Input error", self.command(*flags, status=2))
        self.context.write_text("context: {}\ncontext: {}", encoding="utf-8")
        self.assertIn("duplicate", self.command(status=2))

    def test_events_and_trials_emit_explicit_warning_in_json_and_text(self):
        layout = self.root / "with_events.json"
        layout.write_text(json.dumps({"items": [], "events": [], "trials": {}}), encoding="utf-8")
        data = json.loads(self.command("--layout", layout, "--json"))
        self.assertTrue(data["warnings"])
        self.assertTrue(any("events" in w and "trials" in w for w in data["warnings"]))
        self.assertEqual(data["layout"]["warnings"], data["warnings"])
        text = self.command("--layout", layout)
        self.assertIn("Warning: Layout contains 'events' and 'trials'", text)

    def test_compact_report_is_small_and_preserves_guidance_and_warnings(self):
        layout = self.root / "events_only.json"
        layout.write_text(json.dumps({"items": [], "events": []}), encoding="utf-8")
        compact = design.compact_report(self.context, layout_path=layout)
        self.assertEqual(set(compact), {"status", "context", "profile", "guidance", "warnings", "layout"})
        self.assertEqual(set(compact["profile"]), {"name", "checks"})
        self.assertTrue(any("events" in w for w in compact["warnings"]))
        full = self.command("--json")
        self.assertLess(len(json.dumps(compact)), len(full) // 10)

    def test_tier_axiom_and_proof_ceiling_surface_in_text_modes(self):
        explain_text = self.command("--explain", "color-contrast")
        self.assertIn("Tier:", explain_text)
        self.assertIn("Axiom:", explain_text)
        self.assertIn("Proof ceiling:", explain_text)
        all_text = self.command("--all")
        self.assertIn("ceiling ", all_text)
        profile = self.custom_profile()
        del profile["card"]
        (self.root / "nocard.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
        render_text = self.command("--profile", "nocard")
        self.assertRegex(render_text, r"Warning: UNKNOWN space-card-height \[[^\]]*ceiling [ABCD]")

    def test_profile_checks_adversarial_and_empty_inputs_never_crash(self):
        valid_statuses = frozenset(("PASS", "FAIL", "REVIEW", "UNKNOWN"))
        profile = yaml.safe_load((catalog.ROOT / "profiles" / "default.yaml").read_text(encoding="utf-8"))
        rules = catalog.catalog("default")[-1]
        for bad_profile in ({}, {"type_roles": None}, {"viewing": "bad"}, {"colors": []}):
            for name, fn in profile_checks.PROFILE_CHECKS.items():
                try:
                    status, detail = fn(bad_profile)
                except profile_checks.UnknownInput:
                    continue
                self.assertIn(status, valid_statuses, f"{name} returned {status!r}")
                self.assertIsInstance(detail, str)
            for status, rid, detail in profile_checks.check_profile(bad_profile, rules):
                self.assertIn(status, valid_statuses, f"check_profile {rid}: {status!r}")
                self.assertIsInstance(detail, str)

        def leaf_paths(obj, prefix=()):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    yield from leaf_paths(v, (*prefix, k))
            elif isinstance(obj, list):
                for idx, v in enumerate(obj):
                    yield from leaf_paths(v, (*prefix, idx))
            else:
                yield prefix

        for path in leaf_paths(profile):
            for bad_val in (None, -1, float("nan"), "bad", []):
                mutated = deepcopy(profile)
                cur = mutated
                for key in path[:-1]:
                    cur = cur[key]
                cur[path[-1]] = bad_val
                for name, fn in profile_checks.PROFILE_CHECKS.items():
                    try:
                        status, detail = fn(mutated)
                    except profile_checks.UnknownInput:
                        continue
                    self.assertIn(status, valid_statuses, f"{name} at {path}={bad_val!r}: {status!r}")
                    self.assertIsInstance(detail, str)
