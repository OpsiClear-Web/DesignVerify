import unittest

from reviewed_changes import compile_group


class ReviewedChangesTests(unittest.TestCase):
    proposal = {"rule": "state-action-labels", "selector": "a", "detail": "Name the destination."}

    def test_rejects_active_attributes_and_nonlocal_destinations(self):
        for operation in (
            {"set": {"onclick": "submit()"}}, {"remove": ["style"]},
            {"set": {"src": "#main"}}, {"remove": ["onload"]},
            {"set": {"aria-label onclick": "submit()"}}, {"set": {"HREF": "javascript:submit()"}},
            {"set": {"href": "javascript:submit()"}}, {"set": {"href": "other.html#main"}},
            {"html": "<b>Home</b>"},
        ):
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                compile_group(self.proposal | {"edits": [{"selector": "a", **operation}]})

    def test_review_cannot_manufacture_an_exception(self):
        for key in ("aria-hidden", "aria-disabled"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                compile_group(self.proposal | {"edits": [{"selector": "a", "set": {key: "True"}}]})
        for field in ("disposition", "disposition_reason"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                compile_group(self.proposal | {"css": "a {color:navy}", field: "intentional"})

    def test_conversion_requires_an_anchor_and_a_nonempty_local_destination(self):
        for conversion in (
            {"tag": "a"}, {"tag": "a", "set": {"href": "#"}},
            {"tag": "a", "set": {"href": "https://example.org/#main"}},
            {"tag": "script", "set": {"href": "#main"}},
        ):
            with self.subTest(conversion=conversion), self.assertRaises(ValueError):
                compile_group(self.proposal | {"edits": [{"selector": "button", **conversion}]})

    def test_invalid_edit_cannot_be_silently_dropped_from_a_css_group(self):
        for edit in (
            {"selector": "a"}, {"selector": " ", "text": "Home"},
            {"selector": "a", "set": {"aria-expanded": False}},
            {"selector": "a", "remove": "title"}, {"selector": "a", "text": ["Home"]},
            {"selector": "a", "leading_text": " "}, {"selector": "a", "text": "Home", "leading_text": "Go "},
            {"selector": "a", "set": {"role": "link"}, "remove": ["role"]},
        ):
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, r"edits\[0\]"):
                compile_group(self.proposal | {"css": "a { color: navy }", "edits": [edit]})

    def test_combined_change_keeps_the_exact_reviewer_instructions_in_one_audit_record(self):
        group = self.proposal | {
            "css": "a { color: navy }",
            "edits": [{"selector": "a", "set": {"href": "#main"}},
                      {"selector": "a span", "text": "Main content"},
                      {"selector": "a img", "set": {"alt": ""}}],
        }
        _, _, actions = compile_group(group)
        self.assertEqual(actions, [group | {"source": "llm", "action": "HTML",
                                            "detail": "LLM: Name the destination."}])
