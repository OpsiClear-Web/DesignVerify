"""A page pasted into the Audit page: what the result says, and what happens when things overlap or go wrong."""
import importlib.util
import json
from pathlib import Path
import re
import unittest

import policy

ROOT = Path(__file__).resolve().parents[1]
AUDIT = (ROOT / "audit.html").as_uri()
CHROME = API = None


def setUpModule():
    if not importlib.util.find_spec("playwright"):
        raise unittest.SkipTest("Install Playwright and Chrome for browser checks")
    global API, CHROME, expect
    from playwright.sync_api import expect, sync_playwright
    API = sync_playwright().start()
    unittest.addModuleCleanup(API.stop)
    # Most people's browsers show scroll bars. Playwright hides them unless told not to.
    CHROME = API.chromium.launch(channel="chrome", chromium_sandbox=True, ignore_default_args=["--hide-scrollbars"])
    unittest.addModuleCleanup(CHROME.close)
    expect.set_options(timeout=60_000)
    unittest.addModuleCleanup(expect.set_options, timeout=5_000)


PHONE = '<meta name="viewport" content="width=device-width">'


def page(body, css=""):
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>Ward list</title>{PHONE}'
            f"<style>body {{ background: #fff; color: #222; font: 16px/1.5 Arial }} {css}</style>{body}")


FAINT = '<p style="color: #999">Due today</p>'
SHADED = '<p style="background: linear-gradient(#fff, #eee)">Ward 4</p>'
# Bigger than the page once accepted: over 1 MiB, 5,000 nodes and 10,000 tags.
LONG = page("".join(f'<p data-note="{"x" * 360}"><b>Bed</b> <i>{n}</i></p>' for n in range(3000)) + FAINT)


class Page(unittest.TestCase):
    def open(self, browser):
        self.page = browser.new_page(viewport={"width": 1280, "height": 800}, reduced_motion="reduce")
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(60_000)
        errors = []
        self.page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        self.page.goto(AUDIT)

    def expect(self, selector):
        return expect(self.page.locator(selector))

    def paste(self, html):
        self.page.get_by_role("radio", name="Page HTML").check()
        self.page.locator("#source-html").evaluate("(box, html) => { box.value = html; }", html)

    def audit(self, html):
        self.paste(html)
        self.page.locator("#audit").press("Enter")
        self.expect("#findings-title").to_be_focused()
        return self.page.locator("#findings-title").inner_text()


class PastedPageTests(Page):
    def setUp(self):
        self.open(CHROME)

    def test_the_headline_says_how_much_was_not_measured(self):
        for body, headline in (
                ("<p>Due today</p>", r"Nothing failed, \d+ rules not tested"),
                ("<p>Due today</p>" + SHADED, "Nothing failed, 1 not measured"),
                ('<link rel="stylesheet" href="app.css"><p>Due today</p>', "Nothing failed, some CSS missing"),
                (FAINT + SHADED * 2, "1 failed, 2 not measured"),
                (SHADED * 3, "No text could be measured")):
            with self.subTest(headline):
                self.assertRegex(self.audit(page(body)), f"^{headline}$")

    def test_a_page_that_phones_shrink_or_lock_is_to_review(self):
        for viewport, words in (("", "15 px text looks like 6 px"), (PHONE.replace('width">', 'width, user-scalable=no">'), "Zooming is switched off")):
            with self.subTest(words):
                self.assertIn("Nothing failed, 1 to review", self.audit(page("<p>Due today</p>").replace(PHONE, viewport)))
                self.expect("#findings").to_contain_text(words)

    def test_rules_with_has_and_long_lists_of_selectors_count(self):
        many = ", ".join(f".state-{n}-of-the-imported-stylesheet" for n in range(60))
        self.assertGreater(len(many), 512)
        self.audit(page('<p>Checked <b>twice</b></p><p class="late">Late</p>',
                        f"p:has(b) {{ color: #aaa }} {many}, .late {{ color: #bbb }}"))
        for colour in ("#aaaaaa", "#bbbbbb"):
            self.expect("#findings").to_contain_text(f"{policy.contrast(colour, '#ffffff'):.2f}:1")
        self.expect("#findings").not_to_contain_text("CSS left out")

    def test_css_that_cannot_be_read_leaves_the_text_to_a_person(self):
        self.audit(page('<p data-ink="#777" style="color: attr(data-ink type(<color>), #aaa)">Late</p>' + FAINT))
        self.expect("#findings").to_contain_text("CSS left out: color. It can change how text looks")
        self.expect("#findings-title").to_contain_text("Nothing failed, 1 to review")

    def test_what_fonts_and_icons_put_in_variables_is_no_reason_for_doubt(self):
        self.audit(page('<p><i></i>Late</p>', r"""
            i { --icon: "\f017"; --ease: cubic-bezier(0, 0, .2, 1); --none: /*!*/; --shape: url("data:image/svg+xml,%3Csvg/%3E");
                --sass: lighten(#2b333f, 33%); background: var(--shape) } p { color: #aaa }"""))
        self.expect("#findings-title").to_contain_text("1 failed")
        self.expect("#findings").not_to_contain_text("CSS left out")

    def test_a_long_page_shows_how_far_it_is_and_can_be_cancelled(self):
        self.assertGreater(len(LONG), 1024 * 1024)
        self.paste(LONG)
        self.page.locator("#audit").press("Enter")
        self.expect("#progress").to_contain_text(re.compile(r"Auditing your page\. Now measuring screen \d+ of \d+"))
        self.expect("#audit").to_have_attribute("aria-disabled", "true")
        self.page.locator("#cancel").press("Enter")
        self.expect("#progress").to_have_text("Cancelled.")
        self.expect("#audit").to_be_focused()
        self.expect("#audit").not_to_have_attribute("aria-disabled", "true")
        self.expect("#results").to_be_hidden()
        # Nothing of the cancelled audit turns up later, and the next one is complete.
        self.assertIn("1 failed", self.audit(page(FAINT)))
        self.page.wait_for_timeout(1000)
        self.expect("#findings-title").to_contain_text("1 failed")

        self.audit(LONG)
        self.expect("#measured").to_contain_text("Measured: ")

    def test_changes_made_while_measuring_are_not_mistaken_for_what_was_measured(self):
        start = """([html, change]) => {
            const box = document.querySelector('#source-html');
            box.value = html;
            document.querySelector('#audit').click();
            const files = new DataTransfer();
            if (change === 'type') {
                box.value += ' ';
                box.dispatchEvent(new Event('input', {bubbles: true}));
                return;
            }
            files.items.add(new File(['Notes'], 'notes.txt'));
            const input = document.querySelector('#source-file');
            input.files = files.files;
            input.dispatchEvent(new Event('change', {bubbles: true}));
        }"""
        self.paste("")
        self.page.evaluate(start, [LONG, "type"])
        self.expect("#stale").to_contain_text("You changed the HTML")
        self.expect("#findings-title").to_contain_text("failed")
        # A wrong file is refused, and what was being measured still arrives.
        self.page.evaluate(start, [LONG, "file"])
        self.expect("#audit-error").to_contain_text("Choose a .html or .htm file up to 4 MiB")
        self.expect("#findings-title").to_contain_text("failed")
        self.expect("#stale").to_be_empty()

    def test_words_edited_while_the_copy_is_checked_are_not_in_the_verdict(self):
        self.audit(page(FAINT))
        self.page.locator("#make-copy").press("Enter")
        self.expect("#copy-verdict").to_contain_text("Nothing failed")
        self.expect("#download-html").to_be_enabled()
        self.page.evaluate("""() => {
            document.querySelector('#recheck').click();
            const field = document.querySelector('#copy-fields textarea');
            field.value = 'Due tomorrow';
            field.dispatchEvent(new Event('input', {bubbles: true}));
        }""")
        self.expect("#copy-verdict").to_have_text("Edited. Check the copy again.")
        self.page.wait_for_timeout(1500)
        self.expect("#copy-verdict").to_have_text("Edited. Check the copy again.")
        self.expect("#download-html").to_be_disabled()
        self.page.evaluate("document.querySelector('#recheck').click()")
        self.expect("#copy-verdict").to_contain_text("Nothing failed")
        expect(self.page.frame_locator("#copy-preview .whole iframe").get_by_text("Due tomorrow")).to_be_visible()

    def test_a_failure_names_its_stage_and_never_quotes_the_page(self):
        for name, fault, stage in (
                ("samplePage", "throw new TypeError('Due today')", "measuring screen 1 of 1"),
                ("extractBlueprint", "throw new TypeError('Due today')", "reading its layout"),
                ("pageLooks", "return null", "listing the findings")):
            with self.subTest(stage):
                self.page.goto(AUDIT)
                self.page.evaluate(f"() => {{ window.{name} = () => {{ {fault}; }}; }}")
                self.paste(page(FAINT))
                self.page.locator("#audit").press("Enter")
                self.expect("#audit-error").to_contain_text(f"The audit failed while {stage} (TypeError). The fault is ours")
                self.expect("#audit-error").not_to_contain_text("Due today")
                self.expect("#source-html").not_to_have_attribute("aria-invalid", "true")
                self.expect("#results").to_be_hidden()
        self.page.goto(AUDIT)
        self.paste(page("<!--" + "x" * 4 * 1024 * 1024 + "-->"))
        self.page.locator("#audit").press("Enter")
        self.expect("#audit-error").to_contain_text("Use HTML up to 4 MiB")

    def test_on_a_phone_a_chosen_finding_stays_in_view_with_its_picture(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        # Each has its own colour, so each has its own row.
        self.audit(page("".join(f'<p style="color: #99{n:x}">Bed {n:x}</p>' for n in range(16)) + '<p style="height: 2000px">'))
        rows, picture = self.page.locator("#findings button"), self.page.locator("#page-preview")
        rows.nth(2).scroll_into_view_if_needed()
        before = rows.nth(2).bounding_box()["y"]
        rows.nth(2).click()
        self.expect('#findings [aria-pressed="true"]').to_have_count(1)
        self.assertAlmostEqual(rows.nth(2).bounding_box()["y"], before, delta=1)
        expect(picture.locator(".close")).to_be_in_viewport(ratio=1)
        # With the keyboard, no row takes focus behind the picture.
        for _ in range(12):
            self.page.keyboard.press("Tab")
            focused = self.page.locator(":focus").bounding_box()
            self.assertLessEqual(focused["y"] + focused["height"], picture.bounding_box()["y"])

    def test_visible_scroll_bars_are_not_counted_as_overflow(self):
        # The bar takes room on this very page, so the browser does show them.
        self.assertGreater(self.page.evaluate("innerWidth - document.documentElement.clientWidth"), 0)
        html = page("<p>Due today</p>" * 200, "p { width: 100% }")
        self.assertIn("Nothing failed", self.audit(html))


class WebKitTests(Page):
    """The engine in Safari, which every browser on an iPhone or iPad uses."""

    def setUp(self):
        try:
            browser = API.webkit.launch()
        except Exception as error:
            if "Executable doesn't exist" not in str(error):
                raise
            raise unittest.SkipTest("Run playwright install webkit for this check")
        self.addCleanup(browser.close)
        self.open(browser)

    def test_both_ways_to_audit_work_in_webkit(self):
        self.assertEqual(self.audit(page(FAINT + SHADED)), "1 failed, 1 not measured")
        self.expect("#findings").to_contain_text(f"{policy.contrast('#999999', '#ffffff'):.2f}:1")
        expect(self.page.frame_locator("#page-preview .whole iframe").get_by_text("Due today")).to_be_visible()

        report = (ROOT / "tools/test_audit_address.json").read_text(encoding="utf-8")
        self.page.route("https://api.microlink.io/**", lambda route: route.fulfill(
            body=report, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"}))
        self.page.get_by_role("radio", name="Web address").check()
        self.page.locator("#source-address").fill(json.loads(report)["data"]["insights"]["lighthouse"]["finalDisplayedUrl"])
        self.page.locator("#audit").press("Enter")
        self.expect("#measured").to_contain_text("Microlink’s Lighthouse")
        self.expect("#findings").to_contain_text("“Free Penguins”")
        self.assertGreater(self.page.locator("#page-preview img").first.evaluate("image => image.naturalWidth"), 0)


if __name__ == "__main__":
    unittest.main()
