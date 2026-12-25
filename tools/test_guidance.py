import math
import unittest

import catalog
import profile_checks
from decisions import context_from, load_decisions, select
from guidance import recommend
from formal_target import row
from policy import LIMITS, target_minimum


class GuidanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile, *_, cls.rules = catalog.catalog("default")
        cls.decisions = load_decisions(catalog.GRAPH / "decisions.yaml", cls.rules)

    def brief(self, *, profile=None, decisions=None, rules=None, **fields):
        data = dict(platform="desktop", product="node-editor", density="high", input=["mouse", "keyboard"],
                    audience="professional", theme="dark") | fields
        families = self.decisions if decisions is None else decisions
        context = context_from({"context": data}, families)
        selected = select(context, families)
        catalog = self.rules if rules is None else rules
        active = {rid: catalog[rid] for d in selected if d["status"] == "active" for rid in d["rules"]}
        return recommend(context, self.profile if profile is None else profile, selected, active)

    def test_mixed_input_keeps_strictest_applicable_floor(self):
        pointer, touch = LIMITS["pointer_px"], LIMITS["touch_px"]
        for modes, local_pointer, local_touch, expected in (
            (["pen"], pointer - 1, touch, pointer),
            (["touch", "keyboard", "mouse"], pointer, touch - 1, touch),
            (["mouse", "touch"], pointer, touch + 4, touch + 4),
            (["pen", "touch"], touch + 8, touch, touch + 8),
            (["touch"], touch + 8, touch, touch + 8),
        ):
            with self.subTest(modes=modes):
                p = self.profile | {"targets": {"pointer_min": local_pointer, "touch_min": local_touch}}
                self.assertEqual(self.brief(input=modes, profile=p)["tokens"]["target_px"], expected)

    def test_partial_target_settings_keep_policy_but_do_not_repair_invalid_inputs(self):
        pointer, touch = LIMITS["pointer_px"], LIMITS["touch_px"]
        self.assertEqual(target_minimum(None, touch=False), pointer)
        self.assertEqual(target_minimum({}, touch=True), max(pointer, touch))
        self.assertEqual(target_minimum({"pointer_min": touch + 8}, touch=True), touch + 8)
        self.assertEqual(target_minimum({"touch_min": touch + 8}, touch=False), pointer)
        self.assertEqual(target_minimum({"touch_min": touch - 1}, touch=True), max(pointer, touch))
        for bad in (False, True, 0, -1, "52", math.inf, math.nan, None):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    target_minimum({"pointer_min": bad}, touch=True)
                with self.assertRaises(ValueError):
                    target_minimum({"touch_min": bad}, touch=True)
        with self.assertRaises(ValueError):
            target_minimum({}, touch=1)
        with self.assertRaises(profile_checks.UnknownInput):
            self.brief(profile=self.profile | {"targets": {"pointer_min": pointer}}, input=["touch"])

    def test_row_witness_is_the_minimum_not_the_cap(self):
        profile = self.profile | {"targets": {"pointer_min": 52, "touch_min": 44}}
        mixed = ["pen", "touch"]
        for modes, cap, status, minimum, witness in (
            (mixed, 48, "blocked", 52, None),
            (mixed, math.nextafter(52, 0), "blocked", 52, None),
            (mixed, 52, "witness", 52, 52),
            (["touch"], 52.25, "witness", 52, 52),
            (mixed, None, "no-cap", 52, None),
            (["keyboard"], 1, "no-pointer", None, None),
        ):
            with self.subTest(input=modes, cap=cap):
                context = {"input": modes}
                if cap is not None:
                    context["row_limit_px"] = cap
                advice = self.brief(profile=profile, **context)
                self.assertEqual(row(context, advice), dict(status=status, minimum_px=minimum,
                                 touch="touch" in modes, cap_px=cap, witness_px=witness))
                self.assertEqual(bool(advice["conflicts"]), status == "blocked")

    def test_dense_layout_saves_space_without_spending_text_or_hit_area(self):
        dense = self.brief(input=["touch"])
        regular = self.brief(input=["touch"], density="regular")
        a, b = dense["tokens"], regular["tokens"]
        self.assertLess(a["pad_px"], b["pad_px"])
        self.assertLess(a["gap_px"], b["gap_px"])
        self.assertEqual(a["type"]["body"], b["type"]["body"])
        self.assertEqual(a["target_px"], b["target_px"])
        self.assertIn("keyboard", " ".join(dense["checks"]).lower())
        self.assertNotEqual(dense["preferences"], regular["preferences"])
        self.assertNotEqual(dense["preferences"], self.brief(input=["touch"], platform="mobile")["preferences"])
        self.assertEqual(regular["undetermined"], [])
        self.assertEqual(dense["conflicts"], [])
        trade, = dense["undetermined"]
        self.assertIn("state-target-size", trade["rules"])
        self.assertIn("state-primary-actions", trade["rules"])
        inline, menu = trade["options"]
        self.assertIn("inline", inline)
        self.assertIn("labelled menu", menu)
        for option in trade["options"]:
            self.assertIn(str(a["target_px"]), option)
            self.assertIn(str(a["type"]["body"]["size"]), option)
        for criterion in ("frequency", "cost", "errors"):
            self.assertIn(criterion, trade["compare"])

    def test_changing_priority_or_level_cannot_choose_between_feasible_options(self):
        actions = "state-primary-actions"
        promoted = [d | {"priority": "safety"} if actions in d["rules"] else d for d in self.decisions]
        required = self.rules | {actions: self.rules[actions] | {"level": "must"}}
        for modes in (["keyboard"], ["mouse"]):
            normal = self.brief(input=modes)
            changed = self.brief(decisions=promoted, rules=required, input=modes)
            self.assertEqual(changed["conflicts"], [])
            self.assertEqual(changed["undetermined"], normal["undetermined"])
            trade, = changed["undetermined"]
            self.assertEqual("state-target-size" in trade["rules"], "mouse" in modes)

    def test_unconfirmed_features_and_goal_do_not_prescribe_actions(self):
        features = ["help", "filters", "motion", "authentication", "overlay", "gestures", "drag",
                    "timeouts", "sharing", "permissions", "bulk"]
        normal = self.brief()
        self.assertEqual(normal, self.brief(goal="sensitive offline search " + " ".join(features)))
        baseline = " ".join(normal["patterns"])
        confirmed = " ".join(self.brief(features=features)["patterns"])
        motion = next(d["remedy"] for d in self.decisions if "time-motion" in d["rules"])
        for action in ("access request", "Retry failed", "authorised source query", "Extend action",
                       "background inert", "pick-up and place", "discrete controls", "passkey",
                       motion, "removable filter chips", "short example"):
            self.assertNotIn(action, baseline)
            self.assertIn(action, confirmed)
        self.assertLess(confirmed.index("Retry failed"), confirmed.index("passkey"))
        self.assertLess(confirmed.index("passkey"), confirmed.index("removable filter chips"))
        self.assertIn("recheck access on commit and retry", confirmed)

    def test_effects_can_be_static_and_do_not_imply_motion(self):
        static = self.brief(features=["overlay"], goal="Animate the change.")
        moving = self.brief(features=["overlay", "motion"])
        for brief in (static, moving):
            effect, = (c for c in brief["checks"] if c.startswith("When using effects"))
            for outcome in ("turn it off", "contrast", "visible focus", "input"):
                self.assertIn(outcome, effect)
            race, = (c for c in brief["checks"] if "stale feedback" in c)
            for cue in ("cancel", "replies last", "progress", "controls", "accessible"):
                self.assertIn(cue, race)
        self.assertNotIn("motion", static["tokens"])
        self.assertNotIn("reduced motion", " ".join(static["checks"]))
        comparison, = (line for key in ("patterns", "checks") for line in moving[key] if "instant" in line)
        self.assertIn("changed item", comparison)
        playback, = (c for c in moving["checks"] if "reduced motion" in c)
        for cue in ("duration", "easing", "mid-transition", "rapid reversal", "state", "focus", "actions", "no-motion"):
            self.assertIn(cue, playback)

    def test_graph_viewer_preserves_comparison_and_checks_reachability_without_edits(self):
        fields = dict(product="dashboard", audience="general", density="regular")
        plain = self.brief(**fields)
        viewer = self.brief(**fields, features=["graph"])
        self.assertEqual(viewer["patterns"][0], plain["patterns"][0])
        self.assertEqual(viewer["counterexample"], plain["counterexample"])
        text = " ".join(viewer["patterns"])
        self.assertIn("source-linked table", text)
        self.assertRegex(text, r"\bstable [^.]*\bIDs?\b")
        for action in ("Connect from", "pick-up and place", "remap copies", "side-by-side merge"):
            self.assertNotIn(action, text)
        check = next(c for c in viewer["checks"] if "collapsed group" in c)
        for outcome in ("real path", "disconnected members", "false shortcut", "text equivalent"):
            self.assertIn(outcome, check)
        self.assertNotIn("collapsed group", " ".join(plain["checks"]))
        self.assertNotIn("zoom_min_px", plain["tokens"])

        private = self.brief(**fields, task="find", features=["graph", "sensitive"])
        self.assertIn("safe alias", private["patterns"][0])
        self.assertIn("Mask private query", " ".join(private["patterns"]))

    def test_missing_detail_slot_never_publishes_partial_graph_thresholds(self):
        roles = {"body": {"size": 14, "weight": 400}, "label": {"size": 16, "weight": 600}}
        profile = self.profile | {"type_roles": roles, "zoom": {"slots": [12, 14]}}
        with self.assertRaisesRegex(profile_checks.UnknownInput, "label"):
            self.brief(profile=profile)

    def test_sensitive_find_changes_what_is_shown_and_restored(self):
        for product, ordinary, private in (
            ("reader", "matching sentence", "masked snippet"),
            ("dashboard", "by key and period", "safe alias"),
            ("node-editor", "matching node's path", "redacted paths"),
        ):
            with self.subTest(product=product):
                fields = dict(product=product, task="find")
                baseline = " ".join(self.brief(**fields)["patterns"])
                self.assertIn(ordinary, baseline)
                self.assertIn("Count authorised matches", baseline)
                self.assertNotIn("redacted view", baseline)
                protected = self.brief(**fields, features=["sensitive", "permissions", "filters"])
                text = " ".join(protected["patterns"])
                self.assertNotIn(ordinary, text)
                self.assertNotIn("restores the query", text)
                self.assertIn(private, protected["patterns"][0])
                self.assertIn("redacted view", text)
                self.assertIn("Mask private query and filter terms", text)
                self.assertIn("out of history", text)
                self.assertIn("neutral unavailable view", text)

    def test_refusal_and_exit_trials_follow_independent_scopes(self):
        trials = {"sensitive": "decline", "permissions": "revoke access mid-task",
                  "sharing": "cancel an export", "bulk": "cancel a bulk action"}
        for features in ([], ["sensitive"], ["permissions"], ["sharing"], ["bulk"], list(trials)):
            with self.subTest(features=features):
                brief = self.brief(product="reader", features=features, goal=" ".join(trials))
                checks = " ".join(brief["checks"]).lower()
                for feature, action in trials.items():
                    self.assertEqual(action in checks, feature in features, action)
                self.assertEqual("still signed in" in checks, "permissions" in features)
                if "permissions" in features:
                    consent, = (c.lower() for c in brief["checks"] if "still signed in" in c)
                    for cue in ("eu gdpr", "withdraw", "grant", "stop", "lawful", "exception"):
                        self.assertIn(cue, consent)

    def test_form_checks_follow_handoffs_and_cancellations_beyond_submission(self):
        form = self.brief(product="form")
        handoff, = (c for c in form["checks"] if "handoff" in c)
        for cue in ("after acceptance", "owns", "outcome", "second case"):
            self.assertIn(cue, handoff)
        subscription, = (c for c in form["checks"] if "subscription" in c)
        for cue in ("cancel", "effective date", "access", "no charge", "renewal"):
            self.assertIn(cue, subscription)
        reader = self.brief(product="reader", goal="Cancel my subscription after handoff.")
        for check in (handoff, subscription):
            self.assertNotIn(check, reader["checks"])

    def test_private_ports_are_distinguished_without_disclosing_the_full_path(self):
        brief = self.brief(features=["sensitive", "search"])
        self.assertIn("Mask private query", " ".join(brief["patterns"]))
        example = brief["counterexample"]
        self.assertNotIn("full path", example["choice"])
        self.assertIn("non-sensitive aliases", example["choice"])
        self.assertIn("distinguishing segment", example["choice"])

    def test_same_checkout_reuses_an_address_without_persisting_private_drafts(self):
        for offline in (False, True):
            with self.subTest(offline=offline):
                features = ["sensitive", "permissions"] + (["offline"] if offline else [])
                private = self.brief(product="form", features=features)
                text = " ".join(private["patterns"])
                self.assertIn("private values out of saved drafts", text)
                self.assertIn("masked in-session choice", text)
                self.assertIn("same process", text)
                self.assertIn("prefill it or offer it for selection", text)
                for reason in ("essential", "secure the content", "no longer valid"):
                    self.assertIn(reason, text)
                self.assertNotIn("private values again", text)
                self.assertNotIn("fields that need re-entry", text)
                trial, = (c for c in private["checks"] if "autofill off" in c)
                self.assertEqual("Reconnect" in trial, offline)
                self.assertIn("forced repeat", trial)
                for cue in ("private values out of offline caches and persistent queues",
                            "pending until server acknowledgement", "resolve rejected changes",
                            "Recheck access before reopening cached records"):
                    self.assertEqual(cue in text, offline)

    def test_private_offline_reader_does_not_assume_a_form_or_editable_drafts(self):
        brief = self.brief(product="reader", features=["sensitive", "offline"])
        text = " ".join(brief["patterns"])
        self.assertIn("private values out of offline caches", text)
        self.assertNotIn("saved drafts", text)
        self.assertNotIn("in-session choice", text)
        self.assertNotIn("forced repeat", " ".join(brief["checks"]))

    def test_task_counterexamples_are_directional_even_when_both_sources_are_required(self):
        for product, task, first, second, good, bad in (
            ("node-editor", "connect", "shape-label-association", "type-path-truncation",
             r"distinguishing middle segment.*full path", "only the root and leaf"),
            ("node-editor", "trace", "shape-edge-direction", "shape-edge-crossings",
             r"endpoints and direction.*active path before.*total crossings", "more crossings on the active path"),
            ("form", "submit", "state-forms", "space-responsive-priority",
             r"format.*before entry.*link corrections", "hide entry guidance"),
            ("reader", "read", "type-user-scaling", "type-measure",
             r"narrow.*magnification.*shorter lines reflow", "force a minimum"),
            ("dashboard", "compare", "state-data-quality", "space-balance",
             r"uncertainty beside estimates.*missing.*zero.*partial coverage", "drill-down"),
            ("reader", "find", "state-search-semantics", "space-responsive-priority",
             r"search scope visible.*partial counts", "hide search scope"),
        ):
            with self.subTest(task=task):
                fields = dict(product=product, task=task, density="regular")
                normal = self.brief(**fields)
                self.assertEqual(normal["conflicts"], [])
                example = normal["counterexample"]
                self.assertNotIn("status", example)
                self.assertCountEqual(example["rules"], [first, second])
                self.assertRegex(example["choice"].lower(), good)
                self.assertIn(bad, example["avoid"].lower())

                promoted = [d | {"priority": "safety"} if second in d["rules"] else
                            d | {"priority": "expression"} if first in d["rules"] else d for d in self.decisions]
                required = self.rules | {rid: self.rules[rid] | {"level": "must"} for rid in (first, second)}
                changed = self.brief(decisions=promoted, rules=required, **fields)
                self.assertEqual(changed["conflicts"], [])
                self.assertEqual(changed["counterexample"], example)

    def test_stale_scope_cannot_turn_an_inactive_rule_into_a_recommendation(self):
        for rid, product, density in (
            ("state-forms", "form", "high"),
            ("space-responsive-priority", "form", "high"),
            ("state-primary-actions", "form", "high"),
            ("state-target-size", "form", "high"),
            ("shape-identity-stability", "node-editor", "regular"),
            ("state-character-shortcuts", "form", "regular"),
            ("state-stable-nouns", "dashboard", "regular"),
        ):
            with self.subTest(rule=rid):
                stale = [d | {"when": "reading"} if rid in d["rules"] else d for d in self.decisions]
                with self.assertRaisesRegex(ValueError, f"{rid}.*scope"):
                    self.brief(product=product, density=density, decisions=stale)

    def test_physical_limit_cannot_be_rounded_up_or_traded_away(self):
        modes = ["keyboard", "touch", "mouse"]
        floor = self.brief(input=modes)["tokens"]["target_px"]
        below = math.nextafter(floor, 0)
        brief = self.brief(input=modes, row_limit_px=below)
        self.assertEqual(brief["tokens"]["target_px"], floor)
        blocked, = [c for c in brief["conflicts"] if c["status"] == "blocked"]
        self.assertIn("state-target-size", blocked["rules"])
        self.assertIn(str(below), blocked["why"])
        self.assertEqual(brief["undetermined"], [])
        exact = self.brief(input=modes, row_limit_px=floor)
        self.assertEqual(exact["conflicts"], [])
        trade, = exact["undetermined"]
        for option in trade["options"]:
            self.assertIn("outside the capped row", option)

    def test_keyboard_only_does_not_infer_touch_from_mobile_or_block_on_pointer_height(self):
        brief = self.brief(platform="mobile", input=["keyboard"], row_limit_px=10, profile=self.profile | {"targets": None})
        self.assertIsNone(brief["tokens"]["target_px"])
        self.assertNotIn("blocked", [c["status"] for c in brief["conflicts"]])
        self.assertIn("focus", " ".join(brief["patterns"]).lower())

    def test_soft_keyboard_trial_depends_on_text_entry_support_not_device_category(self):
        for platform, product, modes in (
            ("desktop", "form", ["keyboard", "touch"]),
            ("desktop", "reader", ["mouse"]),
            ("mobile", "form", ["keyboard"]),
            ("mobile", "reader", ["touch"]),
        ):
            with self.subTest(platform=platform, product=product):
                brief = self.brief(platform=platform, product=product, input=modes)
                trial, = (line for line in brief["checks"] if "soft keyboard" in line)
                self.assertTrue(trial.startswith("Where text entry supports"))
                for observation in ("real keyboard", "caret", "error", "correction action",
                                    "without dismissing", "edit", "supported rotation", "closing"):
                    self.assertIn(observation, trial)
                self.assertNotIn("keyboard", " ".join(brief["preferences"]))

    def test_only_matching_platform_and_style_tactics_are_offered(self):
        def tactic(rid):
            return next(d["remedy"] for d in self.decisions if rid in d["rules"])

        desktop = self.brief()["patterns"]
        editorial = self.brief(platform="mobile", style="editorial")["patterns"]
        utility = self.brief(platform="mobile", style="utility")["patterns"]
        self.assertIn(tactic("space-zones"), desktop)
        for patterns in (editorial, utility):
            self.assertNotIn(tactic("space-zones"), patterns)
        for rid in ("type-families", "color-accent-budget"):
            self.assertIn(tactic(rid), utility)
            self.assertNotIn(tactic(rid), desktop)
            self.assertNotIn(tactic(rid), editorial)

    def test_canvas_mono_reports_the_signed_difference_without_changing_slots(self):
        # With 0.5 em sans at 14 px, exact mono equality would need 11.2 px
        # (too small), 17.5 px (not a slot) or 14 px (already equal).
        fonts = self.profile["fonts"]
        for fraction, expected in ((0.625, "+1.75"), (0.4, "-1.4"), (0.5, "+0")):
            with self.subTest(mono=fraction):
                profile = self.profile | {"fonts": {"sans": fonts["sans"] | {"x_height": 0.5},
                                                   "mono": {"x_height": fraction}},
                                          "type_roles": {"body": {"size": 14, "weight": 400},
                                                         "title": {"size": 16, "weight": 600}},
                                          "zoom": {"slots": [14, 18]}}
                brief = self.brief(profile=profile, style="utility")
                self.assertEqual(brief["tokens"]["zoom_min_px"], {"body": 14, "title": 18})
                trial, = (c for c in brief["checks"] if "mono minus sans" in c)
                self.assertIn(f"14 → {expected}", trial)
                self.assertIn("18 → ", trial)
                self.assertIn("slots at or above the role minimum", trial)
                self.assertFalse(brief["conflicts"])

    def test_no_slot_comparison_without_graph_and_utility_and_both_faces(self):
        for fields in (dict(style="editorial"), dict(style="utility", product="reader"),
                       dict(style="utility", profile=self.profile | {"fonts": {"sans": {"x_height": 0.5}}})):
            with self.subTest(fields=fields):
                self.assertNotIn("mono minus sans", " ".join(self.brief(**fields)["checks"]))

    def test_role_count_compares_names_not_sizes_and_cannot_certify_purposes(self):
        rid = "type-role-count"
        names = ("body", "heading", "subtitle", "caption", "label", "code", "price", "status")
        for count, expected in ((4, "FAIL"), (5, "REVIEW"), (7, "REVIEW"), (8, "FAIL")):
            with self.subTest(count=count):
                roles = {name: {"size": 14, "weight": 400} for name in names[:count]}
                status, _, detail = profile_checks.check_profile({"type_roles": roles}, {rid: self.rules[rid]})[0]
                self.assertEqual(status, expected)
                self.assertIn(f"{count} named type roles", detail)
                self.assertIn("distinct purposes", detail)
        roles[" "] = roles.pop("caption")
        self.assertEqual(profile_checks.check_profile({"type_roles": roles}, {rid: self.rules[rid]})[0][0], "UNKNOWN")

    def test_missing_or_malformed_role_tokens_are_input_errors(self):
        roles = self.profile["type_roles"]
        missing = {name: role for name, role in roles.items() if name != "body"}
        for records, field in (
            (missing, "body"),
            (roles | {"body": {"size": 14}}, "weight"),
            (roles | {"body": {"size": True, "weight": 400}}, "size"),
            (roles | {"body": {"size": 14, "weight": "bold"}}, "weight"),
        ):
            with self.subTest(records=records):
                with self.assertRaisesRegex(profile_checks.UnknownInput, field):
                    self.brief(profile=self.profile | {"type_roles": records})

    def test_theme_switch_updates_focus_and_surface_together(self):
        for theme in ("dark", "light"):
            token = self.brief(theme=theme)["tokens"]["color"]
            expected = self.profile["color"][theme]
            self.assertEqual(token["focus"], expected["focus"])
            self.assertEqual(token["surfaces"]["selected"], expected["surfaces"]["selected"])
        with self.assertRaisesRegex(profile_checks.UnknownInput, "focus"):
            self.brief(profile=self.profile | {"color": {"dark": self.profile["color"]["dark"] | {"focus": None}}})

    def test_task_choices_have_distinct_observable_failure_modes(self):
        for product, task, action, observation in (
            ("node-editor", "connect", "undo", "other link"),
            ("node-editor", "trace", "arrowheads", "reversed"),
            ("node-editor", "find", "path", "namesakes"),
            ("form", "submit", "retry", "one effect with the intended values"),
            ("reader", "read", "heading", "explain how it answers"),
            ("reader", "find", "sentence", "occurrence"),
            ("dashboard", "compare", "tabular", "missing and estimated values"),
            ("dashboard", "find", "period", "value and unit from the right row"),
        ):
            with self.subTest(product=product, task=task):
                brief = self.brief(product=product, task=task, density="regular", audience="general")
                self.assertIn(action, brief["patterns"][0].lower())
                self.assertIn(observation, brief["checks"][0].lower())
                if product != "node-editor":
                    self.assertNotIn("canvas", " ".join(brief["patterns"]).lower())
