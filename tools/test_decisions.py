import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

import catalog
from decisions import QUESTIONS, TASKS, blank_brief, context_from, implied, load_brief, load_decisions, load_looks, select


EDITOR = dict(platform="desktop", product="node-editor", density="high", input=["mouse", "keyboard"],
              audience="professional", theme="dark")


def family(name, priority="task", **changes):
    return dict(id=name, priority=priority, intent="Know what will change.", symptom=f"I can’t use {name}.",
                remedy="Show a preview next to the action.", rules=[name]) | changes


class DecisionLoadingTests(unittest.TestCase):
    rules = {"preview": {"level": "should", "rule": "Explain the effect."},
             "undo": {"status": "adopted", "level": "must"}, "future": {"status": "proposed"}}

    def load(self, data):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "decisions.yaml"
            path.write_text(data if isinstance(data, str) else yaml.safe_dump(data), encoding="utf-8")
            return load_decisions(path, self.rules)

    def test_only_adopted_rules_have_exactly_one_owner(self):
        preview, undo = family("preview"), family("undo", "safety", when="editing")
        decisions = self.load([preview, undo])
        active = select(context_from({"context": EDITOR}, decisions), decisions)
        self.assertEqual([d["rules"] for d in active if d["status"] == "active"], [["undo"], ["preview"]])
        for records, error in (
            ([preview], "missing.*undo"), ([undo], "missing.*preview"),
            ([preview, undo, family("future")], "unadopted.*future"),
            ([preview, undo, family("typo")], "unknown.*typo"),
            ([preview, dict(undo, id="preview")], "duplicate decision"),
            ([preview, dict(undo, rules=["preview", "undo"])], "duplicate rule preview"),
            ([preview, dict(undo, rules=["undo", "undo"])], "duplicate rule undo"),
        ):
            with self.subTest(records=records), self.assertRaisesRegex(ValueError, error):
                self.load(records)

    def test_symptoms_are_short_sentences_that_tell_goals_apart(self):
        longest = "x" * 69 + "."
        self.assertEqual(self.load([family("preview", symptom=longest), family("undo")])[0]["symptom"], longest)
        missing = family("preview")
        del missing["symptom"]
        for record, error in (
            (missing, "preview.symptom.*nonempty"),
            (family("preview", symptom=" "), "preview.symptom.*nonempty"),
            (family("preview", symptom=False), "preview.symptom.*nonempty"),
            (family("preview", symptom="x" + longest), "preview.symptom.*70"),
            (family("preview", symptom="It failed"), "preview.symptom.*full stop"),
            (family("preview", symptom=family("undo")["symptom"]), "duplicate symptom.*preview and undo"),
        ):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, error):
                self.load([record, family("undo")])

    def test_invalid_mapping_cannot_silently_change_scope_or_remedy(self):
        with self.assertRaisesRegex(ValueError, "duplicate mapping key"):
            self.load("- id: preview\n  when: drag\n  when: graph\n")
        for data in (None, [], {}, [False], "[broken"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.load(data)
        for key, invalid in {
            "id": (None, False, "Bad ID", "two--words"), "priority": ([], True, "urgent"),
            "intent": (" ", 0), "remedy": (None, [], "Explain the effect."),
            "when": (None, ["drag"], True, "baseline", "universal", "hover", "mobile", "utility",
                     "platform:tablet", "platform: mobile", "style", "style:Utility", "style:utility ",
                     "style:compact", "style:utility:mobile", {"style": "utility"}),
            "unless": ("drag",),
            "rules": ("preview", [], [True], [{}]),
        }.items():
            for value in invalid:
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, key):
                    self.load([family("preview", **{key: value}), family("undo")])


    def test_only_declared_platform_and_style_select_even_when_other_cues_disagree(self):
        decisions = self.load([family("preview", when="style:editorial"), family("undo", when="platform:mobile")])
        for changes, preview, undo in (
            (dict(product="reader", input=["touch"], goal="Editorial style on mobile."), "conditional", "outside"),
            (dict(style="editorial", platform="mobile", input=["keyboard"]), "active", "active"),
            (dict(style="utility", platform="mobile", product="reader"), "outside", "active"),
            (dict(style="editorial", theme="light"), "active", "outside"),
        ):
            with self.subTest(context=changes):
                context = context_from({"context": EDITOR | changes}, decisions)
                selected = select(context, decisions)
                self.assertEqual([(d["id"], d["status"]) for d in selected], [("preview", preview), ("undo", undo)])
                if preview == "conditional":
                    self.assertIn("context.style", selected[0]["reason"])
        for feature in ("style:editorial", "editorial", "platform:mobile", "mobile"):
            with self.subTest(feature=feature), self.assertRaisesRegex(ValueError, "features"):
                context_from({"context": dict(EDITOR, style="utility", features=[feature])}, decisions)


class LookTests(unittest.TestCase):
    rules = {name: {} for name in ("focus", "contrast", "backdrop", "solid", "one-hue", "first-paint")}
    decisions = [family("general", rules=["focus", "contrast"]), family("clear", when="look:glass", rules=["solid", "backdrop"]),
                 family("hue", when="look:monochrome", rules=["one-hue"]), family("night", when="look:dark", rules=["first-paint"])]
    glass, monochrome, dark = looks = [
        dict(id=name, name=name.title(), means="One plain sentence.", evidence=["study"], claim=claim, watch=["contrast"],
             beware="What the test can miss.") for name, claim in (
            ("glass", "backdrop"), ("monochrome", "one-hue"), ("dark", "first-paint"))]
    dark["set_by"] = "theme:dark"

    def load(self, looks=None, decisions=None):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "decisions.yaml"
            path.write_text(yaml.safe_dump(decisions or self.decisions), encoding="utf-8")
            path.with_name("looks.yaml").write_text(yaml.safe_dump(looks or self.looks), encoding="utf-8")
            loaded = load_decisions(path, self.rules)
            return loaded, load_looks(path.with_name("looks.yaml"), loaded, {"study": {}})

    def test_a_brief_gets_the_rules_of_the_looks_it_claims_and_no_others(self):
        decisions, _ = self.load()
        for changes, active in (
            (dict(theme="light"), set()), (dict(theme="light", look=[]), set()), (dict(theme="light", look=["glass"]), {"clear"}),
            (dict(theme="light", look=["monochrome", "glass"]), {"clear", "hue"}), ({}, {"night"}),
            (dict(look=["glass"], goal="A soft monochrome page."), {"clear", "night"}),
        ):
            with self.subTest(context=changes):
                statuses = {d["id"]: d["status"] for d in
                            select(context_from({"context": EDITOR | changes}, decisions), decisions)}
                self.assertEqual({name for name, status in statuses.items() if status == "active"}, active | {"general"})
                self.assertNotIn("conditional", statuses.values())

    def test_a_brief_cannot_misname_repeat_or_smuggle_in_a_look(self):
        decisions, _ = self.load()
        for changes, error in (
            (dict(look="glass"), "context.look.*list"), (dict(look=None), "context.look.*list"),
            (dict(look=["glass", "glass"]), "context.look.*duplicate"), (dict(look=["Glass"]), "context.look.*Glass"),
            (dict(look=["flat"]), "context.look.*flat"), (dict(look=[["glass"]]), "context.look"),
            (dict(look=["dark"]), "context.look.*theme: dark"), (dict(theme="light", look=["dark"]), "context.look.*theme: dark"),
            (dict(features=["glass"]), "context.features"), (dict(features=["look:glass"]), "context.features"),
        ):
            with self.subTest(context=changes), self.assertRaisesRegex(ValueError, error):
                context_from({"context": EDITOR | changes}, decisions)

    def test_each_look_lists_its_other_rules_once_the_decisions_name_them(self):
        _, looks = self.load()
        self.assertEqual([(look["id"], look["rules"], look["set_by"]) for look in looks],
                         [("glass", ["solid"], None), ("monochrome", [], None), ("dark", [], "theme:dark")])

    def test_an_incomplete_or_contradictory_look_is_rejected(self):
        for changes, error in (
            (dict(id="Glass"), "lowercase"), (dict(id='glass"'), "lowercase"), (dict(id="monochrome"), "duplicate look"),
            (dict(id="frosted"), "look:glass|when"), (dict(rules=["solid"]), "unknown field.*rules"),
            (dict(means=" "), "glass.means"), (dict(beware=None), "glass.beware"),
            (dict(claim="contrast"), "glass.claim"), (dict(claim="one-hue"), "glass.claim"), (dict(claim=None), "glass.claim"),
            (dict(watch=[]), "glass.watch"), (dict(watch=["solid"]), "glass.watch.*solid"), (dict(watch="contrast"), "glass.watch"),
            (dict(watch=["contrast", "contrast"]), "glass.watch.*duplicate"), (dict(watch=["typo"]), "glass.watch.*typo"),
            (dict(evidence=[]), "glass.evidence"), (dict(evidence=["rumour"]), "glass.evidence.*rumour"),
            (dict(set_by="theme:blue"), "glass.set_by"), (dict(set_by="style:utility"), "glass.set_by"),
            (dict(set_by=True), "glass.set_by"),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, error):
                self.load([self.glass | changes, self.monochrome, self.dark])
        with self.assertRaisesRegex(ValueError, "monochrome.claim"):  # a record that no decision uses
            self.load(decisions=[self.decisions[0] | dict(rules=["focus", "contrast", "one-hue"]),
                                 self.decisions[1], self.decisions[3]])


class SelectionTests(unittest.TestCase):
    decisions = [family("keyboard", "access")]
    decisions += [family(scope, when=scope) for scope in
                  ("graph", "professional", "pointer", "forms", "editing", "reading", "data", "search", "drag")]

    def context(self, **changes):
        return context_from({"context": EDITOR | changes}, self.decisions)

    def statuses(self, **changes):
        return {d["id"]: d["status"] for d in select(self.context(**changes), self.decisions)}

    def test_six_fields_select_without_inventing_features_or_losing_obligations(self):
        context = self.context()
        self.assertEqual(context["task"], "connect")
        self.assertEqual(context["features"], [])
        self.assertEqual(self.statuses(), {
            "keyboard": "active", "graph": "active", "professional": "active", "pointer": "active",
            "editing": "active", "forms": "conditional", "reading": "conditional", "data": "conditional",
            "search": "conditional", "drag": "conditional",
        })
        self.assertEqual(self.statuses(goal="Find a port and drag it."), self.statuses())
        self.assertEqual(self.statuses(features=["drag"])["drag"], "active")

    def test_product_and_task_implications_are_distinct_from_explicit_exclusions(self):
        for product, task, expected_implied in (("form", "submit", {"forms", "editing"}), ("reader", "read", {"reading"}),
                                       ("dashboard", "compare", {"data"})):
            with self.subTest(product=product):
                self.assertEqual(self.context(product=product)["task"], task)
                statuses = self.statuses(product=product, input=["keyboard"], audience="general")
                self.assertEqual({key for key, status in statuses.items() if status == "outside"},
                                 {"professional", "pointer"})
                self.assertEqual({key for key, status in statuses.items() if status == "active"}, expected_implied | {"keyboard"})
        for product in ("node-editor", "reader", "dashboard"):
            self.assertEqual(self.statuses(product=product, task="find")["search"], "active")
        self.assertEqual(self.statuses(task="trace")["search"], "conditional")
        for inputs in (["touch"], ["pen", "keyboard"]):
            statuses = self.statuses(input=inputs)
            self.assertEqual((statuses["pointer"], statuses["keyboard"]), ("active", "active"))

    def test_a_blank_brief_says_what_each_choice_switches_on(self):
        _, _, _, evidence, _, rules = catalog.catalog("default")
        decisions = load_decisions(catalog.GRAPH / "decisions.yaml", rules)
        text = blank_brief(decisions, load_looks(catalog.GRAPH / "looks.yaml", decisions, evidence))
        for product, tasks in TASKS.items():
            for task in tasks:
                with self.subTest(product=product, task=task):
                    context = context_from({"context": EDITOR | dict(product=product, task=task)}, decisions)
                    on = {d.get("when") for d in select(context, decisions) if d["status"] == "active"} & QUESTIONS.keys()
                    self.assertEqual(implied(context).keys(), on)
                    for name, line in implied(context).items():
                        self.assertRegex(text, rf"#   {product}: .*Switches on .*\b{name}\b" if line.startswith("product")
                                         else rf"\b{task} also switches on {name}\b")
        self.assertRegex(text, r"density: .*\bhigh also claims the dense look\n")
        self.assertRegex(text, r"theme: .*\bdark also claims the dark look\n")

    def test_graph_adds_only_graph_scope_without_changing_the_product_task(self):
        for product in ("dashboard", "reader", "form"):
            with self.subTest(product=product):
                base = self.statuses(product=product, goal="Trace a graph.")
                self.assertEqual(base["graph"], "conditional")
                declared = dict(product=product, features=["graph"])
                self.assertEqual(self.statuses(**declared), base | {"graph": "active"})
                self.assertEqual(self.context(**declared)["task"], self.context(product=product)["task"])
        with self.assertRaisesRegex(ValueError, "task"):
            self.context(product="dashboard", features=["graph"], task="connect")

    def test_private_offline_access_does_not_imply_collecting_answers_or_editing(self):
        families = [family(scope, when=scope) for scope in ("offline", "sensitive", "forms", "editing")]
        for product, expected in (("reader", "conditional"), ("form", "active")):
            with self.subTest(product=product):
                data = dict(EDITOR, product=product, features=["offline", "sensitive"])
                selected = select(context_from({"context": data}, families), families)
                self.assertEqual({d["id"]: d["status"] for d in selected},
                                 {"offline": "active", "sensitive": "active", "forms": expected, "editing": expected})

    def test_priority_precedes_authored_order_but_ties_keep_it_even_when_conditional(self):
        decisions = [family("accent", "expression"), family("labels", "clarity"), family("undo", "safety"),
                     family("zoom", "access", when="drag"), family("focus", "access"),
                     family("align", "consistency"), family("find", "task")]
        selected = select(self.context(), decisions)
        self.assertEqual([d["id"] for d in selected], ["undo", "zoom", "focus", "find", "labels", "align", "accent"])
        self.assertEqual(selected[1]["status"], "conditional")
        self.assertIn("drag", selected[1]["reason"])

    def test_no_unknown_fields_coercions_or_unsupported_features(self):
        for document in (None, [], {}, {"context": []}, {"context": EDITOR, "task": "connect"}):
            with self.subTest(document=document), self.assertRaises(ValueError):
                context_from(document, self.decisions)
        for key in EDITOR:
            incomplete = EDITOR.copy()
            del incomplete[key]
            with self.subTest(missing=key), self.assertRaisesRegex(ValueError, key):
                context_from({"context": incomplete}, self.decisions)
        for key, invalid in {
            "product": ("graph", {}), "platform": (True, "tablet"), "density": ("low",), "theme": ("Dark",),
            "style": (None, True, "", "compact", "Utility", "style:utility", ["editorial"], {}),
            "audience": (["general"],), "task": ("submit", None), "goal": (" ", False), "goals": ([],),
            "input": (None, [], "mouse", ["mouse", "mouse"], ["stylus"], [False], [{}]),
            "features": (None, "drag", ["drag", "drag"], ["graph", "graph"], ["pointer"], ["professional"],
                         ["motion"], [True], [[]]),
            "row_limit_px": (None, True, 0, -1, "24", float("nan"), float("inf"), 10**500),
        }.items():
            for value in invalid:
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, key):
                    self.context(**{key: value})
        with self.assertRaisesRegex(ValueError, "task"):
            self.context(product="form", task="find")

    def test_one_message_names_every_blank_field_with_its_choices_and_every_wrong_one(self):
        half = dict(product="shop", theme="dark", density="", input=[], look="glass", features=["telepathy"], colour="blue")
        with self.assertRaises(ValueError) as error:
            context_from({"context": half}, self.decisions)
        for part in ("platform (desktop or mobile), density (high or regular), audience (professional, general or beginner), "
                     "input (one or more of mouse, touch, pen, keyboard)", "node-editor, form, reader, dashboard, got 'shop'",
                     "unknown field 'colour'", "got 'telepathy'", "context.look: expected a list"):
            self.assertIn(part, str(error.exception))
        self.assertNotIn("theme", str(error.exception))
        with self.assertRaisesRegex(ValueError, r"needs platform \(.*theme \(dark or light\), input \("):
            context_from({"context": None}, self.decisions)

    def test_a_field_left_blank_in_the_file_counts_as_left_out(self):
        with TemporaryDirectory() as folder:
            brief = Path(folder) / "brief.yaml"
            brief.write_text(yaml.safe_dump({"context": EDITOR | dict.fromkeys(("style", "features", "look", "task", "goal", "row_limit_px"))}),
                             encoding="utf-8")
            self.assertEqual(load_brief(brief), {"context": EDITOR})
