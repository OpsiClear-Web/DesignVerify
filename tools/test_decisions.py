import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from decisions import context_from, load_decisions, select


EDITOR = dict(platform="desktop", product="node-editor", density="high", input=["mouse", "keyboard"],
              audience="professional", theme="dark")


def family(name, priority="task", **changes):
    return dict(id=name, priority=priority, intent="Know what will change.",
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
        for product, task, implied in (("form", "submit", {"forms", "editing"}), ("reader", "read", {"reading"}),
                                       ("dashboard", "compare", {"data"})):
            with self.subTest(product=product):
                self.assertEqual(self.context(product=product)["task"], task)
                statuses = self.statuses(product=product, input=["keyboard"], audience="general")
                self.assertEqual({key for key, status in statuses.items() if status == "outside"},
                                 {"professional", "pointer"})
                self.assertEqual({key for key, status in statuses.items() if status == "active"}, implied | {"keyboard"})
        for product in ("node-editor", "reader", "dashboard"):
            self.assertEqual(self.statuses(product=product, task="find")["search"], "active")
        self.assertEqual(self.statuses(task="trace")["search"], "conditional")
        for inputs in (["touch"], ["pen", "keyboard"]):
            statuses = self.statuses(input=inputs)
            self.assertEqual((statuses["pointer"], statuses["keyboard"]), ("active", "active"))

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
