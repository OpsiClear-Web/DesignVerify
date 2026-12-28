from html.parser import HTMLParser
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import blueprint
import policy


_PROFILE = {"targets": {"pointer_min": 32, "touch_min": 52}, "type_roles": {"body": {"size": 17}}}


def _node(parent, kind, style=0, layout="stack"):
    return dict(parent=parent, kind=kind, layout=layout, style=style, box=[12, 44, 270, 60])


def _pattern():
    base = dict(paper="#ffffff", ink="#222222", font="sans", size=16, weight=400, leading=1.5,
                align="start", padding=[0, 0, 0, 0], gap=12, radius=0)
    styles = [dict(base, padding=[20, 24, 20, 24]), dict(base, size=32, font="serif", weight=700),
              dict(base, paper="#182637", padding=[16, 16, 16, 16], radius=12, gap=18),
              dict(base, paper=None, ink="#333333", size=8, leading=0), dict(base, paper=None, ink="#eafaff")]
    nodes = [_node(None, "group"), _node(0, "h1", 1), _node(0, "group", 2, "grid"),
             _node(2, "group", 4), _node(3, "h3", 4), _node(3, "p", 3), _node(2, "group", 4, "row"),
             _node(6, "link", 4), _node(6, "action", 4)]
    items = [dict(node=1, text="Collection"), dict(node=4, text="Shelves"), dict(node=5, text="Find B-17"),
             dict(node=7, text="Hours", href="https://example.org/hours?x=1&y=2"),
             dict(node=8, text="Back to shelves", href="#block-4")]
    return dict(version=1, viewport=[1280, 800], omissions=[], styles=styles, nodes=nodes,
                content=dict(title="Library pickup", lang="en", items=items))


class _Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.elements, self.text = {}, {}
        self.tags = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        attrs = dict(attrs)
        self.current = attrs.get("id", tag)
        self.elements[self.current] = (tag, attrs)

    def handle_data(self, data):
        if data.strip():
            self.text[self.current] = data


class BlueprintTests(unittest.TestCase):
    def test_rejects_ambiguous_or_excessive_files_without_disclosing_input(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "pattern.json"
            data = _pattern()
            data["content"]["title"] = "Étagères"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(blueprint.load(path)["content"]["title"], "Étagères")
            for raw in (b'{"a":{"private":1,"private":2}}', b'{"a":NaN}', b'{"a":1e999}',
                        b'{"a":-Infinity}', b'{"private":"\xff"}', b'[]', b'[' * 2000 + b']' * 2000,
                        b'{}' + b' ' * (1024 * 1024)):
                path.write_bytes(raw)
                with self.assertRaises(ValueError) as failed:
                    blueprint.load(path)
                self.assertNotIn("private", str(failed.exception))

    def test_fresh_words_remain_text_and_both_destinations_work_as_links(self):
        pattern = _pattern()
        content = pattern["content"]
        content["title"] = 'Tea & </title><script>alert("private")</script>'
        content["lang"] = "zh-Hant-TW"
        content["items"][2]["text"] = '<img src=x onerror="private"> & </p>'
        html, changes = blueprint.render(pattern, _PROFILE)
        page = _Page(html)
        self.assertEqual(page.elements["html"][1]["lang"], "zh-Hant-TW")
        self.assertEqual(page.text["title"], content["title"])
        self.assertEqual(page.text["block-5"], content["items"][2]["text"])
        self.assertFalse({"img", "script", "button", "form"}.intersection(page.tags))
        for item in content["items"][3:]:
            tag, attrs = page.elements[f'block-{item["node"]}']
            self.assertEqual(tag, "a")
            self.assertEqual(attrs["href"], item["href"])
        self.assertEqual(page.elements["block-4"][1]["tabindex"], "-1")
        self.assertNotIn("private", str(changes))
        self.assertNotIn("example.org", str(changes))

    def test_rejects_unsafe_links_ambiguous_hosts_and_nonexistent_fragments(self):
        pattern = _pattern()
        for href in (None, [], "", "javascript:private", "data:text/html,private", "http://example.org/",
                     "//example.org/", "https://private@host.example", "https://@example.org/", "https://localhost/",
                     "https://sub.local/", "https://127.0.0.1/", "https://0x7f.1/", "https://[::1]/",
                     "https://[::ffff:127.0.0.1]/", "https://example..org", "https://[private", "https://%31%32%37.0.0.1/",
                     "https://example.org:99999/", "https://example.org\\@private", "https://example.org/%0aprivate",
                     "https://example.org/\tprivate", 'https://example.org/" onclick="private', "https://example.org/%5c",
                     "#block-09", "#block-7", "#block-9", "#anything", "https://example.org/" + "a" * 2048):
            with self.subTest(href=href):
                pattern["content"]["items"][3]["href"] = href
                with self.assertRaises(ValueError) as failed:
                    blueprint.render(pattern, _PROFILE)
                self.assertNotIn("private", str(failed.exception))

    def test_rejects_invalid_tree_slots_styles_and_content_before_emitting_markup(self):
        for change in (
            lambda p: p.update(version=True), lambda p: p.update(viewport=[320, 800]),
            lambda p: p.update(omissions=["media", "media"]), lambda p: p.update(omissions=[{}]),
            lambda p: p["nodes"][0].update(parent=0), lambda p: p["nodes"][6].update(parent=2.0),
            lambda p: p["nodes"][7].update(parent=3), lambda p: p["nodes"][4].update(parent=1),
            lambda p: p["nodes"][5].update(layout="row"), lambda p: p["nodes"][6].update(layout="fixed"),
            lambda p: p["nodes"][4].update(style=-1), lambda p: p["nodes"][2].update(box=[0, 0, 0, 10]),
            lambda p: p["styles"][0].update(font="serif</style>"), lambda p: p["styles"][1].update(ink="#0008"),
            lambda p: p["styles"][1].update(size=True), lambda p: p["styles"][1].update(leading=float("nan")),
            lambda p: p["styles"][2].update(gap=float("inf")), lambda p: p["styles"][2].update(padding=[0, 2, 3]),
            lambda p: p["styles"].append(p["styles"][0]), lambda p: p["styles"][3].update(css="private"),
            lambda p: p["content"].update(lang='en" onload="private'), lambda p: p["content"].update(title=" \t"),
            lambda p: p["content"]["items"].pop(), lambda p: p["content"]["items"][0].update(node=True),
            lambda p: p["content"]["items"][2].update(node=4), lambda p: p["content"]["items"][0].update(href="#block-0"),
            lambda p: p["content"]["items"][1].update(text="\u200b"), lambda p: p["content"]["items"][2].update(text="\udfff"),
        ):
            pattern = _pattern()
            change(pattern)
            with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                blueprint.render(pattern, _PROFILE)

    def test_depth_includes_root_and_leaf_and_groups_must_not_be_empty(self):
        pattern = _pattern()
        pattern["nodes"] = [_node(None, "group")] + [_node(i, "group") for i in range(10)] + [_node(10, "p")]
        pattern["content"]["items"] = [dict(node=11, text="Deep content")]
        html, _ = blueprint.render(pattern, _PROFILE)
        self.assertEqual(_Page(html).text["block-11"], "Deep content")
        pattern["nodes"].append(_node(11, "p"))
        pattern["nodes"][11] = _node(10, "group")
        pattern["content"]["items"][0]["node"] = 12
        with self.assertRaises(ValueError):
            blueprint.render(pattern, _PROFILE)
        pattern["nodes"][12]["parent"] = 0
        with self.assertRaises(ValueError):
            blueprint.render(pattern, _PROFILE)

    def test_dark_ground_repair_prefers_off_white_and_skips_group_telemetry(self):
        base = dict(paper="#121212", ink="#222222", font="sans", size=16, weight=400, leading=1.5,
                    align="start", padding=[20, 24, 20, 24], gap=12, radius=0)
        # Group node 0 has #ffffff on #000000 (luminance 1.0 > ink_max 0.9), which must NOT enter leaf telemetry.
        styles = [
            dict(base, paper="#000000", ink="#ffffff"),
            dict(base, paper="#121212", ink="#222222"),
            dict(base, paper="#121212", ink="#222222", size=48, weight=700),
        ]
        pattern = dict(
            version=1,
            viewport=[1280, 800],
            omissions=[],
            styles=styles,
            nodes=[
                _node(None, "group", 0),
                _node(0, "h1", 2),
                _node(0, "p", 1),
            ],
            content=dict(
                title="Dark repair",
                lang="en",
                items=[dict(node=1, text="Title"), dict(node=2, text="Body copy")],
            ),
        )
        html, changes, utility = blueprint.render_with_utility(pattern, _PROFILE, harmony="preserve")
        self.assertIn("color: #e6e6e6", html)
        self.assertIn("Replaced low-contrast ink with #e6e6e6", " ".join(changes))
        self.assertIn("clamp(2rem,", html)
        self.assertEqual(utility["leaf_count"], 2)
        self.assertEqual(utility["heading_levels"], ["h1"])
        self.assertLessEqual(utility["max_dark_ink_luminance"], policy.LIMITS["ink_max"])
        self.assertEqual(utility["max_dark_ink_luminance"], round(policy.luminance("#e6e6e6"), 3))
        self.assertTrue(utility["contrast_floor_met"])

    def test_fluid_heading_uses_clamp_with_rem_bounds(self):
        pattern = _pattern()
        pattern["styles"][1]["size"] = 48
        html, _ = blueprint.render(pattern, _PROFILE)
        self.assertIn("clamp(2rem, 2rem + 1.25vw, 3rem)", html)

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright and Chrome for layout checks")
    def test_centred_body_and_ticket_keep_grid_columns_until_space_runs_out(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as api:
            browser = api.chromium.launch(channel="chrome", chromium_sandbox=True,
                                          args=["--host-resolver-rules=MAP * ~NOTFOUND"])
            try:
                page = browser.new_page(java_script_enabled=False)
                for body, width, columns in ((950, 950, 2), (1280, 704, 4)):
                    with self.subTest(body=body, columns=columns):
                        pattern = _pattern()
                        pattern["styles"][0]["padding"] = [0] * 4
                        x = (1280 - width) / 2
                        nodes = pattern["nodes"] = [
                            dict(_node(None, "group"), box=[(1280 - body) / 2, 0, body, 800]),
                            dict(_node(0, "p"), box=[(1280 - body) / 2 + 8, 8, body - 16, 30]),
                            dict(_node(0, "group", 2, "grid"), box=[x, 50, width, 200]),
                        ]
                        items = pattern["content"]["items"] = [dict(node=1, text="Bookings")]
                        top = 66
                        if columns == 2:
                            nodes.append(dict(_node(2, "h1", 4), box=[x + 16, top, width - 32, 40]))
                            items.append(dict(node=3, text="Departures"))
                            top += 58
                        track = (width - 32 - (columns - 1) * 18) / columns
                        for j in range(columns + 2):
                            row, col = divmod(j, columns)
                            box = [x + 16 + col * (track + 18), top + row * 78, track, 60]
                            items.append(dict(node=len(nodes), text="Reservation" * 8))
                            nodes.append(dict(_node(2, "p", 4), box=box))
                        html, _ = blueprint.render(pattern, _PROFILE)
                        page.set_viewport_size({"width": 1280, "height": 800})
                        page.set_content(html)
                        grid = page.locator(".grid")
                        self.assertAlmostEqual(grid.bounding_box()["x"], x, delta=1)
                        self.assertAlmostEqual(grid.bounding_box()["width"], width, delta=1)
                        self.assertGreater(page.locator("main > p").bounding_box()["x"], 0)
                        cells = grid.locator("p")
                        tops = "cells => cells.map(e => e.getBoundingClientRect().top)"
                        desktop = cells.evaluate_all(tops)
                        self.assertEqual(desktop.count(desktop[0]), columns)
                        if columns == 2:
                            heading = grid.locator("h1").bounding_box()
                            self.assertAlmostEqual(heading["width"], width - 32, delta=1)
                            self.assertLessEqual(heading["y"] + heading["height"], desktop[0])
                        page.set_viewport_size({"width": 320, "height": 800})
                        mobile = cells.evaluate_all(tops)
                        self.assertLess(mobile.count(mobile[0]), columns)
                        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
                        self.assertTrue(cells.evaluate_all("""cells => cells.every(e =>
                            e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight)"""))
            finally:
                browser.close()

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright and Chrome for layout checks")
    def test_nested_groups_reflow_and_text_is_repaired_against_its_own_surface(self):
        from playwright.sync_api import sync_playwright

        pattern = _pattern()
        pattern["content"]["items"][2]["text"] = "Shelf" * 64
        html, changes = blueprint.render(pattern, _PROFILE, touch=True)
        self.assertIn("contrast", " ".join(changes))
        with sync_playwright() as api:
            browser = api.chromium.launch(channel="chrome", chromium_sandbox=True,
                                          args=["--host-resolver-rules=MAP * ~NOTFOUND"])
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800}, java_script_enabled=False)
                page.set_content(html)
                self.assertEqual(page.locator("main > #block-2 > section > h2").inner_text(), "Shelves")
                left, right = (page.locator(f"#block-{i}").bounding_box() for i in (3, 6))
                self.assertAlmostEqual(right["x"] - left["x"] - left["width"], 18, delta=1)
                self.assertEqual(page.locator("#block-2").evaluate("e => getComputedStyle(e).borderRadius"), "12px")
                self.assertEqual(page.locator("#block-1").evaluate("e => getComputedStyle(e).fontSize"), "32px")
                self.assertEqual(page.locator("#block-4").evaluate("e => getComputedStyle(e).color"), "rgb(234, 250, 255)")
                fg = page.locator("#block-5").evaluate("e => getComputedStyle(e).color.match(/[0-9]+/g).map(Number)")
                self.assertGreaterEqual(policy.contrast(fg, "#182637"), policy.LIMITS["text_ratio"])
                self.assertEqual(page.locator("#block-5").evaluate("e => getComputedStyle(e).fontSize"), "17px")
                a, b = (page.locator(f"#block-{i}").bounding_box() for i in (7, 8))
                self.assertAlmostEqual(a["y"], b["y"], delta=1)
                self.assertGreaterEqual(min(a["width"], a["height"]), 52)
                page.set_viewport_size({"width": 320, "height": 800})
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
                self.assertGreater(page.locator("#block-6").bounding_box()["y"],
                                   page.locator("#block-3").bounding_box()["y"])
            finally:
                browser.close()
