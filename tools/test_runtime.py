import json
import struct
import unittest
import zlib
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from verification.runtime import (
    PLAYWRIGHT_VERSION, png_rows, sample_centres, sample_pixels, validate_delivery, validate_recipe, verify_runtime,
)
from verification.scopecheck import digest


def png(w, h, raster, colour=2):
    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload)))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, colour, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raster)) + chunk(b"IEND", b""))


def region(name, ink=(5, 7, "#000000"), base=(3, 6, "#ffffff"), *, kind="text"):
    def point(x, y, rgb):
        return dict(x=x, y=y, rgb=rgb)
    pair = dict(id=name, kind=kind, ink=point(*ink), base=point(*base))
    if kind == "text":
        pair.update(text_px=16, weight=400)
    return pair


def screenshot(ink=0, scale=1, *, hole=False, focus=None, marker=b"\x00\x70\xff", gap=False, pixels=(), size=44,
               page=255):
    # A black border remains even when the label has disappeared. The second
    # control is a solid rectangle with a white exterior, not white interior.
    raster = bytearray()
    width, height, second = 2 * size + 8, size + 8, size + 4
    for y in range(height):
        line = bytearray([page]) * (width * 3 * scale)
        if 4 <= y < size + 4:
            line[6 * scale:(size + 2) * 3 * scale] = b"\xff" * (size * 3 * scale)
            line[6 * scale:9 * scale] = bytes(3 * scale)
            line[second * 3 * scale:(second + size) * 3 * scale] = bytes(size * 3 * scale)
        if 7 <= y < 12:
            line[5 * 3 * scale:9 * 3 * scale] = bytes([ink]) * (4 * 3 * scale)
            if hole:
                line[(second + 6) * 3 * scale] = 255
        if focus:
            left, top = focus["x"], focus["y"]
            right, bottom = left + focus["w"], top + focus["h"]
            if top - 2 <= y < bottom + 2:
                edges = [(left - 2, right + 2)] if y < top or y >= bottom else [
                    (left - 2, left), (right, right + 2)]
                if gap and y == top + focus["h"] // 2:
                    edges.pop()
                for start, end in edges:
                    line[start * 3 * scale:end * 3 * scale] = marker * ((end - start) * scale)
        for x, py, rgb in pixels:
            if y == py:
                line[x * 3 * scale:(x + 1) * 3 * scale] = bytes.fromhex(rgb[1:]) * scale
        raster.extend((b"\x00" + line) * scale)
    return png(width * scale, height * scale, raster)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.folder = self.root / "session"
        self.folder.mkdir()
        self.capture(44)

    def capture(self, size):
        device = dict(refresh_hz=120, dpr=1, scale=1, viewport=dict(w=2 * size + 8, h=size + 8),
                      forced_colors=False, reduced_motion=False)
        relationships = dict(
            save=dict(labels=[], labelledby=[], describedby=["tip", "shortcut"], description="Save now. Ctrl+S", controls=[]),
            more=dict(labels=[], labelledby=["more-label"], describedby=[], description=None, controls=["menu"]))
        elements = dict(save=dict(selector="#save", role="button", name="Save", font="Arial", **relationships["save"]),
                        more=dict(selector="#more", role="button", name="More", font=None, **relationships["more"]))
        self.case = dict(conditions=dict(input="mouse", language="en"), device=device,
                         expected=dict(items=dict(save="text", more="ui")),
                         browser=dict(elements=elements, focus=["save", "more"], peers=[["save", "more"]]))
        self.row = dict(device=deepcopy(device), artifact="session/capture.json")
        self.run = dict(build="B1", capture_id="receipt-1", plan_sha256="e" * 64, runtime=dict(editor=self.row))
        url = "https://example.org/"
        self.delivery = dict(url=url, resources={url: "a" * 64, url + "style.css": "b" * 64},
                             browser_version="141.0.7390.37", playwright_version=PLAYWRIGHT_VERSION)
        self.report = dict(build="B1", capture_id="receipt-1", scope="editor", case_sha256=digest(self.case),
                           locale="en", url=url, delivery=deepcopy(self.delivery), device=deepcopy(device),
                           plan_sha256=self.run["plan_sha256"], shifts=[], max_touch_points=0,
                           controls=["save", "more"], focusable=["save", "more"],
                           contrast=dict(items=[], viewport=device["viewport"].copy()), elements={}, focus=[])
        self.items = self.report["contrast"]["items"]
        for key, x in (("save", 2), ("more", size + 4)):
            box = dict(x=x, y=4, w=size, h=size)
            text = key == "save"
            item = dict(id=key, **box, foreground="#000000", background=["#ffffff"])
            if text:
                item.update(text_px=16, weight=400)
            self.items.append(item)
            self.report["elements"][key] = dict(
                box=box, paint=dict(x=3, y=6, w=8, h=8) if text else box.copy(), visible=True, clipped=False,
                overflow=False, occluded=False, role="button", name=key.title(), fonts=["Arial"] if text else [],
                ink=dict(x=5 if text else x, y=7 if text else 4, rgb="#000000"),
                base=dict(x=3 if text else x, y=6 if text else 3, rgb="#ffffff"), **deepcopy(relationships[key]))
            tab = dict(id=key, box=box.copy(), visible=True, occluded=False,
                       paint=self.report["elements"][key]["paint"].copy(),
                       contrast={k: v for k, v in item.items() if k not in ("id", "x", "y", "w", "h")},
                       marker="#0070ff", width=2, offset=0)
            self.report["focus"].append(tab)
            self.pin_screenshot(screenshot(focus=box, size=size), tab)
        self.save = self.report["elements"]["save"]
        self.pin_screenshot(screenshot(size=size))

    def pin_screenshot(self, data, tab=None):
        name = "screen.png" if tab is None else f"focus-{tab['id']}.png"
        (self.folder / name).write_bytes(data)
        target = self.report if tab is None else tab
        target["screenshot"] = dict(artifact=name, sha256=sha256(data).hexdigest())

    def verify(self, **kwargs):
        data = json.dumps(self.report).encode()
        (self.folder / "capture.json").write_bytes(data)
        self.row["sha256"] = sha256(data).hexdigest()
        kwargs.setdefault("delivery", self.delivery)
        return verify_runtime(self.case, "editor", self.run, self.root, **kwargs)

    def reject_changes(self, obj, **changes):
        for key, value in changes.items():
            with self.subTest(key=key, value=value):
                before = obj[key]
                obj[key] = value
                with self.assertRaises(ValueError):
                    self.verify()
                obj[key] = before

    def test_native_needs_actual_device_only(self):
        self.case["browser"] = None
        self.row.pop("artifact")
        validate_recipe(self.case)
        self.assertIsNone(verify_runtime(self.case, "editor", self.run, self.root))
        with self.assertRaises(ValueError):
            verify_runtime(self.case, "editor", self.run, self.root, delivery=self.delivery)
        for field, value in dict(refresh_hz=60, dpr=True, scale=1.01, viewport=dict(w=96, h=53),
                                 reduced_motion=True, forced_colors=0).items():
            self.row["device"] = self.case["device"] | {field: value}
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_runtime(self.case, "editor", self.run, self.root)
        self.row.update(device=self.case["device"], artifact="capture.json", sha256="a" * 64)
        with self.assertRaises(ValueError):
            verify_runtime(self.case, "editor", self.run, self.root)

    def test_delivery_requires_exact_versions_and_private_input_free_resources(self):
        url = self.delivery["url"]
        for patch in (dict(browser_version="latest"), dict(playwright_version="1.45.0"), dict(extra="field"),
                      dict(resources={}), dict(resources={url: "A" * 64}), dict(resources={url: "a" * 63}),
                      dict(resources={url: 1}), dict(resources={url + "other": "a" * 64})):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_delivery(self.delivery | patch)
        for bad in ("app.js", "http:///app", "https://me@example.org/", "https://me:pass@example.org/",
                    "https://example.org:bad/", "https://example.org:65536/", "file://server/page",
                    "file:////server/page", "data:text/plain,hello", "file:///index.html#part",
                    url + "?private=value", url + "?", url + "#", url + "bad path", url + "\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_delivery(dict(self.delivery, resources={url: "a" * 64, bad: "b" * 64}))

    def test_capture_binds_document_versions_and_all_delivered_bytes(self):
        with self.assertRaises(ValueError):
            self.verify(delivery=None)
        self.reject_changes(self.report, url="https://example.org/other")
        observed = self.report["delivery"]
        self.reject_changes(observed, url="https://example.org/other", browser_version="141.0.7390.38",
                            playwright_version="9.0.0")
        url = self.delivery["url"]
        for resources in ({url: "a" * 64}, {url: "a" * 64, url + "style.css": "c" * 64},
                          observed["resources"] | {url + "script.js": "d" * 64}):
            self.reject_changes(observed, resources=resources)
        local = "file:///C:/fixture/index.html"
        self.report.update(url=local, delivery=dict(self.delivery, url=local, resources={local: "a" * 64}))
        with self.assertRaises(ValueError):
            self.verify()
        self.assertEqual(self.verify(delivery=self.report["delivery"]), self.report["contrast"])

    def test_recipe_binds_controls_and_pairs_to_expected_ids(self):
        validate_recipe(self.case)
        recipe = self.case["browser"]
        for patch in (dict(focus=["more", "more"]), dict(focus=["missing"]), dict(peers=[["save", "save"]]),
                      dict(peers=[["save", "more"], ["more", "save"]]), dict(elements={}), dict(script="x")):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_recipe(self.case | {"browser": recipe | patch})
        for key, patch in (("save", dict(selector="#more ")), ("save", dict(selector="#frame >>>   >>> #save")),
                           ("save", dict(selector=">>> #save")), ("save", dict(selector="#host >>>")),
                           ("save", dict(role=None)), ("more", dict(name=" ")),
                           ("save", dict(font=None)), ("more", dict(font="Arial")), ("save", dict(description=None)),
                           ("save", dict(description=" ")), ("save", dict(labels=["label", "label"])),
                           ("more", dict(labelledby="more-label")), ("more", dict(controls=[1])),
                           ("more", dict(describedby=["two ids"], description="Open"))):
            bad = deepcopy(self.case)
            bad["browser"]["elements"][key].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_recipe(bad)

    def test_sample_recipe_needs_unique_named_pixel_pairs_in_visual_viewport(self):
        spec = self.case["browser"]["elements"]["save"]
        spec.update(selector="#frame >>> #host >>> #save", samples=[region("label")])
        validate_recipe(self.case)
        for samples in (None, [], {}, [region("")], [dict(region("label"), threshold=1)],
                        [region("label"), region("label", (6, 7, "#000000"))],
                        [region("label"), region("other", (5.9, 7, "#000000"))],
                        [region("label"), region("other", (3, 6, "#ffffff"), (5, 7, "#000000"))],
                        [region("label", (3.9, 6.1, "#000000"))]):
            spec["samples"] = samples
            with self.subTest(samples=samples), self.assertRaises(ValueError):
                validate_recipe(self.case)
        pair = region("label")
        spec["samples"] = [pair]
        for patch in (dict(x=True), dict(y=-1), dict(y=52), dict(x=96), dict(rgb="#FFFFFF"),
                      dict(rgb="#ffffffff"), dict(rgb=1), dict(extra=0)):
            pair["base"] = region("label")["base"] | patch
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_recipe(self.case)
        self.case["device"]["scale"] = 2
        pair["base"] = dict(x=48, y=8, rgb="#ffffff")
        with self.assertRaisesRegex(ValueError, "visual viewport"):
            validate_recipe(self.case)

    def test_approved_sample_kind_and_typography_are_required_not_guessed(self):
        text = self.case["browser"]["elements"]["save"]
        surface = self.case["browser"]["elements"]["more"]
        label, cue = region("label"), region("edge", kind="ui")
        text["samples"], surface["samples"] = [label], [cue]
        validate_recipe(self.case)
        for spec, bad in ((text, cue), (surface, dict(cue, text_px=12)), (surface, dict(cue, kind="auto")),
                          (surface, {k: v for k, v in cue.items() if k != "kind"}),
                          (surface, dict(cue, kind="text")), (surface, {k: v for k, v in label.items() if k != "weight"}),
                          (surface, dict(label, text_px=True)),
                          (surface, dict(label, text_px=0)), (surface, dict(label, weight=0.5)),
                          (surface, dict(label, weight=1001)), (surface, dict(label, weight=False))):
            before, spec["samples"] = spec["samples"], [bad]
            with self.subTest(pair=bad), self.assertRaises(ValueError):
                validate_recipe(self.case)
            spec["samples"] = before

    def test_hit_and_replay_use_the_same_decimal_pixel_boundary(self):
        # 65.6 × 1.25 × 1.5 is pixel 123, not 122.999... floored to 122.
        self.case["device"].update(dpr=1.25, scale=1.5, viewport=dict(w=144, h=78))
        pair = region("edge", (65.6, 8, "#000000"), (65.5, 8, "#ffffff"), kind="ui")
        self.case["browser"]["elements"]["more"]["samples"] = [pair]
        validate_recipe(self.case)
        centres = sample_centres([pair], self.case["device"])[0]
        self.assertEqual((centres["ink"]["x"], centres["base"]["x"]), (988 / 15, 980 / 15))
        pair["base"]["x"] = 65.61
        with self.assertRaisesRegex(ValueError, "distinct pair"):
            validate_recipe(self.case)

    def test_capture_requires_the_exact_run_plan_pin(self):
        self.reject_changes(self.report, plan_sha256="b" * 64)
        del self.run["plan_sha256"]
        with self.assertRaisesRegex(ValueError, "plan_sha256"):
            self.verify()
        for invalid in ("A" * 64, "e" * 63, "x" * 64, True):
            self.report["plan_sha256"] = self.run["plan_sha256"] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.verify()
        self.run["plan_sha256"] = "e" * 64
        del self.report["plan_sha256"]
        with self.assertRaises(ValueError):
            self.verify()

    def test_capture_and_screenshot_pins_are_independent_of_report_binding(self):
        self.assertEqual(self.verify(), self.report["contrast"])
        self.row["sha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            verify_runtime(self.case, "editor", self.run, self.root, delivery=self.delivery)
        self.reject_changes(self.report, scope="other", capture_id="old", build="B0", case_sha256="b" * 64,
                            locale="fr", url="javascript:void(0)", device=self.case["device"] | dict(dpr=2))
        self.reject_changes(self.report["device"], viewport=dict(w=96.0, h=52), forced_colors=0)
        self.reject_changes(self.report["screenshot"], artifact="../screen.png", sha256="0" * 64)
        self.reject_changes(self.row, device=self.case["device"] | dict(reduced_motion=True))

    def test_contrast_requires_exact_kind_geometry_and_fields(self):
        contrast = self.report["contrast"]
        self.reject_changes(contrast, viewport=dict(w=95, h=52), items=self.items[:1])
        first, second = self.items
        for changed in ([first, first], [dict(first, id="unknown"), second], [dict(first, x=1), second],
                        [dict(first, contrast=21), second], [first, dict(second, text_px=26, weight=800)],
                        [dict(first, foreground="#777777"), second], [dict(first, background=["#00000000"]), second],
                        [dict(first, weight=1100), second],
                        [{k: v for k, v in first.items() if k != "weight"}, second]):
            self.reject_changes(contrast, items=changed)

    def test_control_identity_visibility_focus_and_stability(self):
        self.reject_changes(self.save, visible=1, occluded=True, clipped=True, overflow=True, role="link", name="",
                            fonts=["Arial", "fallback"], paint=dict(x=42, y=5, w=8, h=8))
        focus = self.report["focus"]
        self.reject_changes(self.report, focus=focus[::-1], shifts=[0.01])
        self.reject_changes(focus[0], visible=False, occluded=True, box=dict(self.save["box"], y=5))
        self.report["frames"] = [8.2]
        with self.assertRaises(ValueError):
            self.verify()
        del self.report["frames"]
        focus[0]["input_ms"] = 12
        with self.assertRaises(ValueError):
            self.verify()

    def test_discovery_rejects_omitted_controls_and_additional_tab_targets(self):
        for ids in (["save"], ["save", "save"], ["save", "more", "extra"], ["save", "unknown"], [[], "more"]):
            self.reject_changes(self.report, controls=ids, focusable=ids)
        self.reject_changes(self.report, focusable=["more", "save"])
        # DOM order and the approved Tab order can differ.
        self.report.update(controls=["more", "save"], focusable=["more", "save"])
        self.assertEqual(self.verify(), self.report["contrast"])
        self.case["browser"]["focus"].pop()
        self.report["case_sha256"] = digest(self.case)
        self.report["focus"].pop()
        with self.assertRaisesRegex(ValueError, "keyboard targets"):
            self.verify()

    def test_modal_must_be_approved_with_an_entry_and_nonempty_tab_cycle(self):
        recipe = self.case["browser"]
        dialog = dict(id="edit-note", name="Edit note", opener="edit", initial="more")
        recipe["modal"] = dialog
        validate_recipe(self.case)
        for bad in (None, {}, dict(dialog, initial="missing"), dict(dialog, initial="save"),
                    dict(dialog, opener="edit-note"), dict(dialog, opener="two ids"),
                    dict(dialog, id=""), dict(dialog, name=None), dict(dialog, trapped=True)):
            with self.subTest(modal=bad), self.assertRaisesRegex(ValueError, "modal"):
                validate_recipe(self.case | {"browser": recipe | dict(modal=bad)})
        with self.assertRaisesRegex(ValueError, "cycle"):
            validate_recipe(self.case | {"browser": recipe | dict(focus=[])})

    def test_already_focused_modal_wrap_reverse_dismissal_and_exact_return(self):
        # Leave space between the rings. The baseline already shows Save focused;
        # its own Tab screenshot alone cannot establish a visible change.
        self.resize(w=36)
        save = self.report["focus"][0]
        self.pin_screenshot(screenshot(focus=save["box"]), save)
        self.report["screenshot"] = save["screenshot"].copy()
        recipe = self.case["browser"]
        recipe.update(focus=["more", "save"],
                      modal=dict(id="edit-note", name="Edit note", opener="edit", initial="save"))
        validate_recipe(self.case)
        self.report["case_sha256"] = digest(self.case)
        self.report["focus"].reverse()
        with self.assertRaisesRegex(ValueError, "modal"):
            self.verify()
        observed = self.report["modal"] = dict(id="edit-note", name="Edit note", mode="native", role="dialog",
                                              initial="save", wrap="more", backward=["save", "more"],
                                              escape=dict(open=[], focus="edit"))
        self.assertEqual(self.verify(certificates=[]), self.report["contrast"])
        self.reject_changes(observed, id="other", name="Other", mode="overlay", role="group", initial="more")
        for patch, reason in ((dict(wrap="save"), "wrap"), (dict(wrap="edit"), "wrap"),
                              (dict(backward=["save"]), "Shift"), (dict(backward=["more", "save"]), "Shift"),
                              (dict(backward=["save", "outside"]), "Shift"),
                              (dict(escape=dict(open=["edit-note"], focus="edit")), "Escape"),
                              (dict(escape=dict(open=[], focus="more")), "Escape"),
                              (dict(escape=dict(open=[], focus="backup")), "Escape"),
                              (dict(escape=True), "Escape")):
            self.report["modal"] = observed | patch
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, reason):
                self.verify()
        self.report["modal"] = observed
        del recipe["modal"]
        self.report["case_sha256"] = digest(self.case)
        with self.assertRaisesRegex(ValueError, "expected"):
            self.verify()

    def test_accessibility_edges_must_match_even_when_role_and_name_match(self):
        self.reject_changes(self.save, description="Save a copy", labels=["elsewhere"],
                            describedby=["shortcut", "tip"], labelledby=["elsewhere"])
        more = self.report["elements"]["more"]
        self.reject_changes(more, labelledby=[], description="Unexpected", controls=["wrong-menu"])
        del more["controls"]
        with self.assertRaises(ValueError):
            self.verify()

    def test_focus_needs_independently_pinned_visible_outlines_on_all_sides(self):
        first, second = self.report["focus"]
        self.reject_changes(first, marker="#ffffff", width=0, offset=-1, screenshot=second["screenshot"])
        self.reject_changes(second, width=5, offset=True, marker="#0000ff00", screenshot=first["screenshot"])
        self.reject_changes(first["screenshot"], artifact="../screen.png", sha256="0" * 64)
        self.pin_screenshot(screenshot(focus=first["box"], gap=True), first)
        with self.assertRaisesRegex(ValueError, "all sides"):
            self.verify()
        self.pin_screenshot(screenshot(focus=first["box"], marker=b"\xee" * 3), first)
        first["marker"] = "#eeeeee"
        with self.assertRaisesRegex(ValueError, "visible change"):
            self.verify()
        del first["screenshot"]
        with self.assertRaises(ValueError):
            self.verify()

    def test_focus_change_does_not_replace_adjacent_contrast_even_on_one_side(self):
        tab = self.report["focus"][0]
        # At x=0 only the inside neighbour of the left outline exists.
        self.assertEqual(self.verify(), self.report["contrast"])
        for x, y in ((2, 26), (48, 26), (24, 1), (24, 50)):
            self.pin_screenshot(screenshot(focus=tab["box"], pixels=[(x, y, tab["marker"])]), tab)
            with self.subTest(x=x, y=y), self.assertRaisesRegex(ValueError, "adjacent focus contrast"):
                self.verify()
        # A page-wide :focus-within colour change gives black-on-black a 21:1 change.
        tab["marker"] = "#000000"
        self.pin_screenshot(screenshot(focus=tab["box"], marker=bytes(3), page=0), tab)
        with self.assertRaisesRegex(ValueError, "adjacent focus contrast"):
            self.verify()

    def test_adjacent_and_cross_state_contrast_are_independent(self):
        tab = self.report["focus"][0]
        # Strong current contrast cannot show change at an already blue pixel.
        self.pin_screenshot(screenshot(pixels=[(1, 26, tab["marker"])]))
        with self.assertRaisesRegex(ValueError, "visible change"):
            self.verify()
        # WCAG Focus Appearance, Figure 18: a black-to-pale change on a light backing.
        before = [(1, 26), (47, 26), (24, 3), (24, 49)]
        self.pin_screenshot(screenshot(pixels=[(x, y, "#000000") for x, y in before]))
        tab["marker"] = "#eeeeee"
        self.pin_screenshot(screenshot(focus=tab["box"], marker=b"\xee" * 3), tab)
        with self.assertRaisesRegex(ValueError, "adjacent focus contrast"):
            self.verify()

    def test_focus_rechecks_current_text_size_css_and_rendered_pixels(self):
        tab = self.report["focus"][0]
        paint = tab["contrast"]
        # A changed style need not fail: #777 on white passes at 24px but not 23.99px.
        paint.update(foreground="#777777", text_px=24)
        self.pin_screenshot(screenshot(119, focus=tab["box"]), tab)
        self.assertEqual(self.verify(), self.report["contrast"])
        self.reject_changes(paint, text_px=23.99, weight=True)
        self.reject_changes(paint, weight=1000.01)
        self.reject_changes(tab, contrast={}, paint=dict(x=0, y=6, w=8, h=8))
        paint.update(foreground="#767676", text_px=16)
        with self.assertRaisesRegex(ValueError, "screenshot contrast"):
            self.verify()
        self.pin_screenshot(screenshot(255, focus=tab["box"]), tab)
        paint.update(foreground="#ffffff")
        with self.assertRaisesRegex(ValueError, "CSS contrast"):
            self.verify()
        # A stale passing claim cannot borrow the black control border as text ink.
        paint.update(foreground="#000000")
        with self.assertRaisesRegex(ValueError, "solid screenshot pixel"):
            self.verify()

    def test_focus_ui_needs_the_actual_fill_not_an_outline_or_a_smaller_patch(self):
        tab = self.report["focus"][1]
        self.assertEqual(self.verify(), self.report["contrast"])
        self.reject_changes(tab, paint=dict(tab["box"], w=10))
        self.pin_screenshot(screenshot(focus=tab["box"], hole=True), tab)
        with self.assertRaisesRegex(ValueError, "solid UI fill"):
            self.verify()

    def resize(self, **patch):
        for obj in (self.items[0], self.save["box"], self.report["focus"][0]["box"]):
            obj.update(patch)

    def input_mode(self, label, points):
        self.case["conditions"]["input"] = label
        self.report.update(case_sha256=digest(self.case), max_touch_points=points)

    def test_browser_requires_observed_touch_support_even_on_mixed_input(self):
        for label, points, mismatch in (("pen + TOUCH/keyboard", 5, 0), ("touchpad", 0, 1)):
            self.input_mode(label, points)
            self.assertEqual(self.verify(), self.report["contrast"])
            for bad in (mismatch, -1, 2**31, bool(points), float(points), str(points), None):
                self.report["max_touch_points"] = bad
                with self.subTest(label=label, points=bad), self.assertRaisesRegex(ValueError, "maxTouchPoints"):
                    self.verify()
            del self.report["max_touch_points"]
            with self.assertRaisesRegex(ValueError, "max_touch_points"):
                self.verify()

    def test_interactive_targets_obey_both_policy_and_profile(self):
        self.resize(w=24, h=24)
        tab = self.report["focus"][0]
        self.pin_screenshot(screenshot(focus=tab["box"]), tab)
        self.assertEqual(self.verify(), self.report["contrast"])
        with self.assertRaisesRegex(ValueError, "pointer target"):
            self.verify(targets=dict(pointer_min=28))
        self.resize(h=23.9)
        with self.assertRaisesRegex(ValueError, "pointer target"):
            self.verify(targets=dict(pointer_min=20))
        self.input_mode("touch + keyboard", 1)
        self.resize(w=44, h=44)
        self.pin_screenshot(screenshot(focus=tab["box"]), tab)
        self.assertEqual(self.verify(), self.report["contrast"])
        with self.assertRaisesRegex(ValueError, "touch target"):
            self.verify(targets=dict(touch_min=48))
        self.resize(w=43.9)
        with self.assertRaisesRegex(ValueError, "touch target"):
            self.verify()

    def test_stricter_pointer_minimum_survives_touch_and_mixed_input(self):
        targets = dict(pointer_min=52, touch_min=44)
        for size in (48, 52):
            self.capture(size)
            for mode, points in (("pen + touch", 1), ("touch", 5), ("keyboard", 0)):
                with self.subTest(size=size, mode=mode):
                    self.input_mode(mode, points)
                    if size == 48:
                        with self.assertRaisesRegex(ValueError, "target smaller than 52 CSS px"):
                            self.verify(targets=targets)
                    else:
                        self.assertEqual(self.verify(targets=targets, certificates=[]), self.report["contrast"])

    def test_touch_requires_a_declared_mode_not_a_substring(self):
        targets = dict(pointer_min=44, touch_min=48)
        for mode in ("touch", "pen+TOUCH", "touch / keyboard", "mouse,touch"):
            self.input_mode(mode, 1)
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "touch target"):
                self.verify(targets=targets)
        for mode in ("keyboard", "touchpad", "non-touch + pen", "untouched"):
            self.input_mode(mode, 0)
            with self.subTest(mode=mode):
                self.assertEqual(self.verify(targets=targets), self.report["contrast"])
                with self.assertRaisesRegex(ValueError, "pointer target"):
                    self.verify(targets=dict(pointer_min=48))

    def test_focus_capture_cannot_round_away_an_unrepresentable_formal_margin(self):
        self.report["focus"][1]["offset"] = 1e-80
        with self.assertRaisesRegex(ValueError, "128-bit"):
            self.verify(certificates=[])

    def test_decimal_peers_touch_but_cannot_share_an_interior(self):
        from verification.runtime import _elements

        for item, x in zip(self.items, (12.8, 38.4)):
            element = self.report["elements"][item["id"]]
            for box in (item, element["box"], element["paint"]):
                box.update(x=x, w=25.6)
        controls, _, _ = _elements(self.report, self.case, None)
        self.assertEqual(controls, {"save", "more"})
        self.items[0]["w"] = self.save["box"]["w"] = 25.600000000000005
        with self.assertRaisesRegex(ValueError, "overlapping peers"):
            _elements(self.report, self.case, None)

    def test_overlap_and_out_of_viewport_even_if_all_boxes_agree(self):
        self.resize(w=49)
        with self.assertRaisesRegex(ValueError, "overlapping peers"):
            self.verify()
        self.resize(w=44, h=49)
        with self.assertRaisesRegex(ValueError, "outside visible bounds"):
            self.verify()

    def test_painted_range_and_actual_pixels_not_reported_swatches(self):
        self.reject_changes(self.save["ink"], rgb="#111111", x=0, y=True)
        self.pin_screenshot(screenshot(hole=True))
        with self.assertRaisesRegex(ValueError, "solid UI fill"):
            self.verify()
        self.pin_screenshot(screenshot(255))
        with self.assertRaisesRegex(ValueError, "solid screenshot pixel"):
            self.verify()
        self.pin_screenshot(screenshot(119))
        self.items[0]["foreground"] = "#767676"  # CSS passes; one quantisation step later, the pixels fail.
        with self.assertRaisesRegex(ValueError, "screenshot contrast"):
            self.verify()
        self.pin_screenshot(screenshot(63))
        self.items[0]["foreground"] = "#000000c0"
        self.save["ink"]["rgb"] = "#3f3f3f"
        self.assertEqual(self.verify(), self.report["contrast"])

    def approve_samples(self, key, samples):
        self.case["browser"]["elements"][key]["samples"] = samples
        validate_recipe(self.case)
        self.report["case_sha256"] = digest(self.case)
        tab = next(row for row in self.report["focus"] if row["id"] == key)
        tab["contrast"] = {k: v for k, v in tab["contrast"].items() if k in ("text_px", "weight")}
        return tab

    def test_every_graph_region_is_replayed_and_only_the_weakest_pair_is_scored(self):
        node = region("node", (55, 8, "#000000"), (56, 8, "#ffffff"), kind="ui")
        edge = region("edge", (66, 8, "#777777"), (67, 8, "#eeeeee"), kind="ui")
        tab = self.approve_samples("more", [node, edge])
        pixels = [(56, 8, "#ffffff"), (66, 8, "#777777"), (67, 8, "#eeeeee")]
        data = screenshot(pixels=pixels)
        self.pin_screenshot(data)
        self.pin_screenshot(screenshot(focus=tab["box"], pixels=pixels), tab)
        item, element = self.items[1], self.report["elements"]["more"]
        del item["foreground"], item["background"], element["ink"], element["base"]
        sample_pixels(data, self.report, self.case)
        scored = self.verify()["items"][1]
        self.assertEqual((scored["foreground"], scored["background"]), ("#777777", ["#eeeeee"]))
        self.assertEqual(element["ink"], edge["ink"])
        self.reject_changes(item, foreground="#000000", background=["#eeeeeeff"])
        self.reject_changes(element, ink=node["ink"], base=node["base"])

        # The weaker edge still matches: losing the stronger node in either state must fail.
        self.pin_screenshot(screenshot(focus=tab["box"], pixels=pixels + [(55, 8, "#ffffff")]), tab)
        with self.assertRaisesRegex(ValueError, "node ink"):
            self.verify()
        self.pin_screenshot(screenshot(focus=tab["box"], pixels=pixels), tab)
        self.pin_screenshot(screenshot(pixels=pixels + [(55, 8, "#ffffff")]))
        with self.assertRaisesRegex(ValueError, "node ink"):
            self.verify()
        self.pin_screenshot(screenshot(pixels=pixels[1:]))
        with self.assertRaisesRegex(ValueError, "node base"):
            self.verify()
        node["ink"]["rgb"] = "#aaaaaa"
        self.report["case_sha256"] = digest(self.case)
        self.pin_screenshot(screenshot(pixels=pixels + [(55, 8, "#aaaaaa")]))
        with self.assertRaisesRegex(ValueError, "node: insufficient screenshot contrast"):
            self.verify()

    def test_canvas_text_uses_its_own_floor_even_beside_a_lower_contrast_ui_cue(self):
        edge = region("edge", (55, 8, "#888888"), (56, 8, "#ffffff"), kind="ui")
        label = region("label", (66, 8, "#777777"), (67, 8, "#ffffff"))
        tab = self.approve_samples("more", [edge, label])
        pixels = [(55, 8, "#888888"), (56, 8, "#ffffff"), (66, 8, "#777777"), (67, 8, "#ffffff")]
        data = screenshot(pixels=pixels)
        self.pin_screenshot(data)
        self.pin_screenshot(screenshot(focus=tab["box"], pixels=pixels), tab)
        with self.assertRaisesRegex(ValueError, "label: insufficient screenshot contrast"):
            sample_pixels(data, self.report, self.case)
        label.update(text_px=24)
        self.report["case_sha256"] = digest(self.case)
        sample_pixels(data, self.report, self.case)
        self.assertEqual(self.verify()["items"][1]["foreground"], "#888888")
        for size, weight, passes in ((23.999, 400, False), (18.66, 700, False), (18.67, 699, False),
                                     (18.67, 700, True), (18.67, 700.5, True), (14, 400, False)):
            label.update(text_px=size, weight=weight)
            self.report["case_sha256"] = digest(self.case)
            with self.subTest(size=size, weight=weight):
                if passes:
                    self.assertEqual(self.verify(), self.report["contrast"])
                else:
                    with self.assertRaisesRegex(ValueError, "label: insufficient screenshot contrast"):
                        self.verify()

        # Darkening the 14px text by one level clears 4.5:1; the UI cue stays below 4.5:1.
        label["ink"]["rgb"] = "#767676"
        self.report["case_sha256"] = digest(self.case)
        pixels[2] = (66, 8, "#767676")
        self.pin_screenshot(screenshot(pixels=pixels))
        self.pin_screenshot(screenshot(focus=tab["box"], pixels=pixels), tab)
        self.assertEqual(self.verify()["items"][1]["foreground"], "#888888")

    def test_sampled_text_cannot_borrow_ink_from_the_border_or_base_outside_the_element(self):
        pair = region("label", (5.75, 7, "#000000"), (12, 6, "#ffffff"))
        tab = self.approve_samples("save", [pair])
        self.save["base"]["x"] = 12
        self.assertEqual(self.verify(), self.report["contrast"])
        self.reject_changes(self.items[0], text_px=24, weight=700)
        self.reject_changes(tab["contrast"], text_px=24, weight=700)
        for side, x in (("ink", 2), ("base", 46)):
            before = pair[side]["x"]
            pair[side]["x"] = x
            self.report["case_sha256"] = digest(self.case)
            with self.subTest(side=side), self.assertRaisesRegex(ValueError, "outside visible region"):
                self.verify()
            pair[side]["x"] = before
        self.report["case_sha256"] = digest(self.case)
        self.save["paint"].update(x=5.5, w=5.5)
        with self.assertRaisesRegex(ValueError, "outside visible region"):
            self.verify()

    def test_scale_maps_css_to_pixels_without_resizing_layout_or_ignoring_dpr(self):
        for obj in (self.case, self.report, self.row):
            obj["device"].update(scale=1.5, dpr=2, viewport=dict(w=144, h=78))
        self.report["case_sha256"] = digest(self.case)
        self.report["contrast"]["viewport"] = dict(w=144, h=78)
        with self.assertRaisesRegex(ValueError, "screenshot dimensions"):
            self.verify()
        self.pin_screenshot(screenshot(scale=3))
        for element in self.report["elements"].values():
            for point in (element["ink"], element["base"]):
                point["x"] *= 3
                point["y"] *= 3
        self.report["elements"]["more"]["base"]["y"] = 11
        with self.assertRaisesRegex(ValueError, "screenshot dimensions"):
            self.verify()
        for tab in self.report["focus"]:
            self.pin_screenshot(screenshot(scale=3, focus=tab["box"]), tab)
        self.assertEqual(self.verify(), self.report["contrast"])
        self.approve_samples("save", [region("label", (5.6, 7.6, "#000000"))])
        self.save["ink"].update(x=16, y=22)
        self.assertEqual(self.verify(), self.report["contrast"])
        self.reject_changes(self.save["ink"], x=15, y=21)

    def test_replay_all_scanline_filters_and_reject_corrupt_or_transparent_images(self):
        def pair(a, b):
            return bytes([a] * 3 + [b] * 3)

        device = dict(viewport=dict(w=2, h=5), dpr=1)
        raster = b"".join(bytes([i]) + pair(a, b) for i, (a, b) in enumerate(((10, 20), (5, 25), (95, 2), (50, 4), (4, 5))))
        data = png(2, 5, raster)
        self.assertEqual(list(png_rows(data, device)), [pair(10, 20), pair(5, 30), pair(100, 32), pair(100, 70), pair(104, 75)])
        for invalid in (data[:-1], data[:-1] + b"x", png(2, 5, raster + b"x"), png(2, 5, bytes(45), 6)):
            with self.assertRaises(ValueError):
                list(png_rows(invalid, device))
