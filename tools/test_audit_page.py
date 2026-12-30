"""A page pasted into the Audit page: what the result says, and what happens when things overlap or go wrong."""
import importlib.util
import json
from pathlib import Path
import re
import unittest
from urllib.parse import urlsplit

import catalog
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

# The headline, and each finding with its number and how many elements it names.
ROWS = r"""() => {
    const rows = [];
    let section;
    for (const node of document.querySelectorAll('#findings :is(h3, li:not(.site-note))')) {
        if (node.matches('h3')) { section = node.textContent; continue; }
        const words = node.lastElementChild.textContent, names = [...node.querySelectorAll('bdi')];
        const times = name => Number(/^\s×\s(\d+)/.exec(name.nextSibling?.textContent)?.[1] || 1);
        rows.push({section, words, number: section === 'Not measured' ? node.querySelector('strong').textContent : /^\d+(?= element)/.exec(words)?.[0],
            named: names.length && names.reduce((sum, name) => sum + times(name), Number(/ and (\d+) more/.exec(words)?.[1] || 0))});
    }
    return [document.querySelector('#findings-title').textContent, rows];
}"""


class Page(unittest.TestCase):
    def open(self, browser, width=1280, height=800, url=AUDIT, **options):
        self.page = browser.new_page(viewport={"width": width, "height": height}, reduced_motion="reduce", **options)
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(60_000)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(self.errors, []))
        # No test may reach another host. One that needs an answer gives it itself.
        self.page.route(lambda url: bool(urlsplit(url).hostname), lambda route: route.abort())
        self.page.goto(url)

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

    def audit_address(self):
        """An audit of W3C's page with faults, from the saved report."""
        report = (ROOT / "tools/test_audit_address.json").read_text(encoding="utf-8")
        self.page.route("https://api.microlink.io/**", lambda route: route.fulfill(
            body=report, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"}))
        self.page.get_by_role("radio", name="Web address").check()
        self.page.locator("#source-address").fill(json.loads(report)["data"]["insights"]["lighthouse"]["finalDisplayedUrl"])
        self.page.locator("#audit").press("Enter")
        self.expect("#findings-title").to_be_focused()


class PastedPageTests(Page):
    def setUp(self):
        self.open(CHROME)

    def test_the_headline_says_how_much_was_not_measured(self):
        for body, headline in (
                ("<p>Due today</p>", "Nothing failed"),
                ("<p>Due today</p>" + SHADED, "Nothing failed, 1 not measured"),
                ('<link rel="stylesheet" href="app.css"><p>Due today</p>', "Nothing failed, some CSS missing"),
                ("<p>Loading</p><script>start()</script>", "Nothing failed without the page’s scripts"),
                (FAINT + SHADED * 2, "1 failed, 2 not measured"),
                (FAINT + "<script>start()</script>", "1 failed, scripts not run"),
                (SHADED * 3, "No text could be measured")):
            with self.subTest(headline):
                self.assertRegex(self.audit(page(body)), rf"^{headline}, \d+ rules not tested$")

    def test_every_number_in_the_headline_is_the_sum_of_its_rows(self):
        mixed = page("""<p>Due <b>today</b> or <b>tomorrow</b> at noon</p><div class="photo">Ward <i>4</i> has <i>two</i> beds</div>
            <div class="photo">Ward 5</div><p style="color: #999">Late <u>again</u> and again</p><input placeholder="Name"><input placeholder="Bed">
            <a href="tel:1"><img src="phone.png" alt="Call"></a><button><svg width="24" height="24"></svg></button><button></button>
            <p hidden>Closed</p><button disabled>Send</button><img src="map.png" alt="Map" width="40" height="40">
            <div style="width: 700px"><p style="width: 690px">Too wide</p></div>""", ".photo { background: linear-gradient(#fff, #eee) }")
        for name, way in (("mixed", lambda: self.audit(mixed)), ("sample", lambda: self.page.locator("#sample").press("Enter")),
                          ("without its CSS", lambda: self.audit(mixed.replace("<title>", '<link rel="stylesheet" href="app.css"><title>'))),
                          ("report", self.audit_address)):
            with self.subTest(name):
                way()
                self.expect("#findings-title").to_be_focused()
                headline, rows = self.page.evaluate(ROWS)
                for section, words in (("Failed", "failed"), ("To review", "to review"), ("Not measured", "not measured")):
                    said = re.search(rf"(\d+) {words}", headline)
                    self.assertEqual(int(said[1]) if said else 0, sum(int(row["number"] or 1) for row in rows if row["section"] == section), (headline, rows))
                for row in rows:
                    if row["number"] and row["named"]:
                        self.assertEqual(int(row["number"]), row["named"], row)

    def test_a_missing_stylesheet_leaves_open_only_what_css_could_change(self):
        self.audit(page('<button></button><a href="tel:1"><img src="phone.png" alt="Call"></a>')
                   .replace("<title>", '<link rel="stylesheet" href="app.css"><title>').replace(' lang="en"', ""))
        self.expect("#findings-title").to_contain_text("1 failed")
        failed = self.page.locator("#findings h3:text-is('Failed') + h4 + ul")
        expect(failed).to_contain_text("The root lang attribute is missing or blank in the supplied HTML")
        expect(failed).not_to_contain_text("may change this")
        self.expect("#findings").to_contain_text("Screen readers can’t say what it’s for. A stylesheet may change this.")
        self.expect("#findings").to_contain_text("Controls whose picture didn’t load“Call”")
        # The controls are there, though none has a size yet.
        self.expect("#measured").to_contain_text("0 controls")
        self.expect("#findings").to_contain_text("Keyboard focus not tested")

    def test_the_limit_for_touch_stands_beside_the_one_measured(self):
        self.page.locator("#sample").press("Enter")
        self.expect("#findings").to_contain_text(f"limit {policy.LIMITS['pointer_px']} px")
        self.expect("#findings").to_contain_text(f"On touch screens the limit is {policy.LIMITS['touch_px']} px.")

    def test_scripted_metadata_is_judged_only_in_the_supplied_html(self):
        html = page("<p>Due today</p><script>document.title='Ready'; document.documentElement.lang='en'</script>")
        self.assertIn("2 failed, scripts not run", self.audit(html.replace('lang="en"', '').replace("Ward list", " ")))
        for item in ("root lang attribute", "page title"):
            self.expect("#findings").to_contain_text(f"The {item} is missing or blank in the supplied HTML. The live page may differ.")
        self.expect("#findings").to_contain_text("1 script not run")

    def test_viewport_zoom_limits_are_not_phone_layout_reviews(self):
        html = page("<p>Due today</p>")
        self.assertIn("Nothing failed, 1 to review", self.audit(html.replace(PHONE, "")))
        self.expect("#findings").to_contain_text("15 px text looks like 6 px")
        restricted = html.replace("width=device-width", "width=device-width, user-scalable=no")
        self.assertIn("1 failed, scripts not run", self.audit(restricted + "<script>start()</script>"))
        self.expect("#findings").to_contain_text("The viewport requests a zoom limit below 200%. Device enforcement was not tested.")
        self.audit(html.replace("width=device-width", "width=device-width, minimum-scale=1.0 maximum-scale=1.6, user-scalable=1"))
        self.expect("#findings").to_contain_text("Repeated or malformed viewport settings leave the requested zoom limit unclear. Unresolved (UNKNOWN)")
        self.expect("#findings").not_to_contain_text("Cut off")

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

    def test_leaving_out_what_runs_or_loads_loses_no_name_and_no_fault(self):
        self.audit(page("""<h1>Ward 4</h1><button><svg><title>Close</title></svg></button> <canvas role="img">Beds by day</canvas>
            <a href="/home"><img src="logo.png" alt="Home"></a> <svg role="img" aria-labelledby="t"><title id="t">Beds</title></svg>
            <form><label for="children">Children</label><input id="children"></form> <a href="#notes">Notes</a><a name="notes"></a>"""))
        self.expect("#findings").not_to_contain_text(re.compile("No name|No label|No text|Broken"))
        # The name of a missing picture doesn't take its place on the page.
        picture = self.page.frame_locator("#page-preview .whole iframe").locator("img")
        self.assertEqual(picture.evaluate("img => img.getBoundingClientRect().width"), 0)

        self.audit(page('<label>Code <input onpaste="return false"></label><iframe src="map.html"></iframe>')
                   .replace("<title>", '<meta http-equiv="refresh" content="60"><title>'))
        for fault in ("reloads or moves on by itself", "blocks pasted text", "can’t say what the embedded page is"):
            self.expect("#findings").to_contain_text(fault)

    def test_preview_keeps_native_actions_id_counts_and_script_uncertainty(self):
        self.audit(page("""
            <a href="/orders" onclick="console.log('orders')">Orders</a>
            <form id="checkout"><button onclick="void 0">Pay</button><button type="button" onclick="void 0">Stub</button></form>
            <button form="checkout" onclick="console.log('submit')">Confirm</button>
            <button type="button" popovertarget="help" onclick="void 0">Help</button><p popover id="help">Help text</p>
            <button type="button" commandfor="dialog" command="show-modal" onclick="void 0">Show</button><dialog id="dialog">Details</dialog>
            <button aria-controls="panel" aria-expanded="false">Toggle</button>
            <div id="panel" hidden></div><script id="panel" type="application/json">{}</script>
            <p>{{customer.name}}</p><p>TODO: add email</p><script>render()</script>"""))
        _, rows = self.page.evaluate(ROWS)
        dead, = [row for row in rows if "click handler" in row["words"]]
        self.assertEqual((dead["section"], dead["named"]), ("Failed", 1))
        self.assertIn("Stub", dead["words"])
        shared, = [row for row in rows if "ID shared" in row["words"]]
        self.assertEqual(shared["section"], "Failed")
        self.assertIn("Toggle", shared["words"])
        template, = [row for row in rows if "{{customer.name}}" in row["words"] and "template tokens" in row["words"]]
        self.assertIn("script may change this", template["words"])
        self.assertEqual(template["section"], "To review")
        self.assertTrue(any(row["section"] == "Failed" and "TODO: add email" in row["words"] for row in rows))
        frame = self.page.frame_locator("#page-preview .whole iframe")
        self.assertEqual(frame.locator("script,[onclick],[commandfor],[popovertarget],button[type=submit]").count(), 0)

    def test_a_long_page_shows_how_far_it_is_and_can_be_cancelled(self):
        self.assertGreater(len(LONG), 1024 * 1024)
        self.paste(LONG)
        self.page.locator("#audit").press("Enter")
        self.expect("#progress").to_contain_text(re.compile(r"Checking the page you pasted\. Now measuring screen \d+ of \d+"))
        self.expect("#audit").to_have_attribute("aria-disabled", "true")
        self.page.locator("#cancel").press("Enter")
        self.expect("#progress").to_have_text("Cancelled.")
        self.expect("#audit").to_be_focused()
        self.expect("#audit").not_to_have_attribute("aria-disabled", "true")
        self.expect("#results").to_be_hidden()
        self.page.wait_for_timeout(500)  # The page moved the focus. A press before this counts as a double press.
        # Nothing of the cancelled audit turns up later, and the next one is complete.
        self.assertIn("1 failed", self.audit(page(FAINT)))
        self.page.wait_for_timeout(1000)
        self.expect("#findings-title").to_contain_text("1 failed")

        self.audit(LONG)
        self.expect("#measured").to_contain_text("Measured at 1280 px wide: ")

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
        self.expect("#file-error").to_contain_text("notes.txt isn’t a web page")
        self.expect("#findings-title").to_contain_text("failed")
        self.expect("#stale").to_be_empty()

    def test_a_failure_names_its_stage_and_never_quotes_the_page(self):
        for name, stage in (
                ("window.samplePage.countIds", "reading the page"),
                ("window.samplePage", "measuring screen 1 of 1"),
                ("Document.prototype.createDocumentFragment", "listing the findings")):
            with self.subTest(stage):
                self.page.goto(AUDIT)
                # Fail only the call, keeping the sampler's helpers available while reading the page.
                self.page.evaluate(f"""() => {{
                    {name} = new Proxy({name}, {{apply() {{ throw new TypeError('Due today'); }}}});
                }}""")
                self.paste(page('<div id="ward">' + FAINT + '</div>'))
                self.page.locator("#audit").press("Enter")
                self.expect("#audit-error").to_contain_text(f"The check failed while {stage} (TypeError). The fault is ours")
                self.expect("#audit-error").not_to_contain_text("Due today")
                self.expect("#source-html").not_to_have_attribute("aria-invalid", "true")
                self.expect("#results").to_be_hidden()
        self.page.goto(AUDIT)
        self.paste(page("<!--" + "x" * 4 * 1024 * 1024 + "-->"))
        self.page.locator("#audit").press("Enter")
        self.expect("#audit-error").to_contain_text("Use HTML up to 4 MiB")

    def test_the_full_audit_is_one_step_away_as_soon_as_results_appear(self):
        link = self.page.locator("#results").get_by_role("link", name="Run the full audit", exact=True)
        for width, height in ((1366, 768), (390, 844)):
            self.page.set_viewport_size({"width": width, "height": height})
            for way in (lambda: self.page.locator("#sample").press("Enter"), lambda: self.audit(page(FAINT + SHADED)), self.audit_address):
                self.page.goto("about:blank")
                self.page.goto(AUDIT)
                way()
                self.expect("#findings-title").to_be_focused()
                expect(link).to_be_in_viewport(ratio=1)
                # Nothing lies over it, such as the picture on a phone.
                self.assertTrue(link.evaluate("""link => {
                    const {x, y, width, height} = link.getBoundingClientRect();
                    return document.elementFromPoint(x + width / 2, y + height / 2) === link;
                }"""))
            link.press("Enter")
            expect(self.page.get_by_role("heading", name="Run the full audit on your computer")).to_be_in_viewport(ratio=1)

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

    def choose(self, name, html):
        self.page.locator("#source-file").set_input_files({"name": name, "mimeType": "text/html", "buffer": html.encode()})

    def test_dark_only_text_is_measured_and_its_failure_can_be_exported(self):
        html = page(FAINT, "p {display:none} @media (prefers-color-scheme:dark) {p {display:block}}")
        self.assertIn("1 failed", self.audit(html))
        self.expect("#measured").to_contain_text("1 piece of text")
        with self.page.expect_download() as download:
            self.page.locator("#download-json").click()
        report = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
        failure, = [r for r in report["findings"] if r["status"] == "FAIL"]
        self.assertEqual(failure["rule"], "color-contrast")
        self.assertIn("in the dark theme", failure["detail"])

    def test_a_failed_check_keeps_the_last_findings_and_says_whose_they_are(self):
        self.paste("")
        self.choose("good.html", page(FAINT))
        self.expect("#findings-title").to_be_focused()
        found = self.page.locator("#findings").inner_text()
        for name, html, reason in (("empty.html", "", "empty.html is empty"), ("text.html", "Notes", "no HTML in it"),
                                   ("page.txt", FAINT, "page.txt isn’t a web page"), ("blank.html", "<p hidden>x</p>", "No visible text")):
            with self.subTest(name):
                self.choose(name, html)
                self.expect("#file-error").to_contain_text(reason)
                self.expect("#stale").to_have_text("These findings are still about good.html.")
                self.expect("#measured").to_contain_text("From good.html")
                self.assertEqual(self.page.locator("#findings").inner_text(), found)
                # Its picture still works, too.
                self.assertEqual(self.page.locator("#page-preview .whole .marks span").count(), 1)
        self.assertIn("Nothing failed", self.audit(page("<p>Due today</p>")))
        self.expect("#stale").to_be_empty()
        self.expect("#file-error").to_be_empty()

    def test_neither_the_sample_nor_a_file_replaces_what_was_typed(self):
        self.paste("<p>Mine</p>")
        self.page.locator("#sample").press("Enter")
        self.expect("#measured").to_contain_text("From the page with faults")
        self.expect("#source-html").to_have_value("<p>Mine</p>")
        self.choose("ward.html", page(FAINT))
        self.expect("#measured").to_contain_text("From ward.html")
        self.expect("#source-html").to_have_value("<p>Mine</p>")

    def test_without_a_script_the_page_says_that_the_form_cannot_be_used(self):
        for script in ("examples/audit.js", "examples/audit-findings.js", "examples/audit-frame.js", "examples/audit-address.js",
                       "examples/audit-preview.js", "tools/colour.js", "tools/pagecheck.js", "tools/findings.js"):
            with self.subTest(script):
                self.page.route(f"**/{script}", lambda route: route.abort())
                self.page.goto(AUDIT)
                self.expect("#unready").to_be_visible()
                self.expect("#unready").to_contain_text("The quick check needs JavaScript")
                self.expect("#source").to_be_hidden()
                self.page.unroute(f"**/{script}")
        # The missing script is why the others stopped.
        self.errors.clear()

    def test_nothing_of_a_pasted_or_opened_page_is_kept(self):
        kept = "() => JSON.stringify([history.state, {...sessionStorage}, {...localStorage}])"
        html = page('<p style="color: #999">Mira Bell</p>').replace("Ward list", "Mira Bell")
        for way in (lambda: self.audit(html), lambda: self.choose("Mira Bell.html", html)):
            way()
            self.expect("#findings").to_contain_text("Mira Bell")
            self.page.reload()
            self.expect("#progress").to_contain_text("wasn’t saved")
            self.expect("#results").to_be_hidden()
            self.expect("#source-html").to_have_value("")
            self.assertNotIn("Mira", self.page.evaluate(kept))
        # Browsers write the state of form controls to disk too, also those of the page in the preview.
        self.audit(page("""<p>Ward</p><select><option>Diabetes</option><option selected>Asthma</option></select>
            <input type="radio" name="hiv-status" checked> <input type="radio" name="hiv-status"> <input type="radio" name="sex" checked>"""))
        for view in (".whole", ".close"):
            controls = self.page.frame_locator(f"#page-preview {view} iframe").locator("select, input")
            self.assertEqual(controls.evaluate_all("controls => controls.map(({name, value, checked}) => [name, value, checked])"),
                             [["", "-", None], ["dv-0", "on", True], ["dv-0", "on", False], ["dv-1", "on", True]])
        # The same goes for what is typed, unless the field says otherwise.
        fields = self.page.locator("#source, #source :is(textarea, input:not([type=radio]))")
        self.assertEqual(fields.evaluate_all("fields => fields.map(field => field.autocomplete)"), ["off"] * 4)

    def test_the_browser_asks_before_typed_code_is_lost(self):
        asked = []
        self.page.on("dialog", lambda dialog: (asked.append(dialog.type), dialog.dismiss() if len(asked) == 1 else dialog.accept()))
        self.page.get_by_role("radio", name="Page HTML").check()
        self.page.locator("#source-html").press_sequentially("<p style='color:#999;background:#fff'>Mine</p>")
        self.page.locator(".site-links").get_by_role("link", name="Rules").press("Enter")
        self.page.wait_for_timeout(500)
        self.assertEqual(asked, ["beforeunload"])
        self.expect("#source-html").to_have_value(re.compile("Mine"))
        self.page.locator("#audit").press("Enter")
        self.expect("#findings-title").to_be_focused()
        self.page.locator("#findings h4 a").first.press("Enter")
        self.page.wait_for_url("**/views/**")
        self.assertEqual(asked, ["beforeunload"] * 2)
        self.page.go_back()
        # Once the box is empty, there is nothing to ask about.
        self.page.get_by_role("radio", name="Page HTML").check()
        self.page.locator("#source-html").press_sequentially("x")
        self.page.locator("#source-html").press("Backspace")
        self.page.reload()
        self.assertEqual(asked, ["beforeunload"] * 2)

    def test_lost_code_is_never_lost_without_a_word(self):
        self.page.set_viewport_size({"width": 390, "height": 700})
        self.page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        asked = []
        self.page.on("dialog", lambda dialog: (asked.append(dialog.type), dialog.accept()))
        box, link = self.page.locator("#source-html"), self.page.locator("#findings h4 a").first
        for by_hand in (False, True):
            with self.subTest(by_hand=by_hand):
                self.page.goto(AUDIT)
                self.page.get_by_role("radio", name="Page HTML").check()
                self.page.evaluate("text => navigator.clipboard.writeText(text)", page(FAINT))
                box.press("Control+v")
                if by_hand:
                    box.press("End")
                    self.page.keyboard.type(" ")
                self.page.locator("#audit").press("Enter")
                self.expect("#findings-title").to_be_focused()
                asked.clear()
                link.press("Enter")
                self.page.wait_for_url("**/views/**")
                # What was only pasted can be pasted again.
                self.assertEqual(asked, ["beforeunload"] * by_hand)
                self.page.get_by_role("link", name="Audit", exact=True).first.press("Enter")
                self.page.wait_for_url("**/audit.html")
                self.expect("#progress").to_contain_text("wasn’t saved")
                self.expect("#progress").to_be_in_viewport(ratio=1)

    def test_the_rest_of_a_double_press_marks_no_finding(self):
        self.page.locator("#sample").evaluate("button => button.scrollIntoView({block: 'start'})")
        self.page.locator("#sample").press("Enter")
        self.expect("#findings-title").to_be_focused()
        row = self.page.locator("#findings li", has_text="3.25:1").locator("p").first
        row.scroll_into_view_if_needed()
        spot = row.bounding_box()
        # As if the button had been where that row is now. The page can't tell the difference.
        self.page.wait_for_timeout(600)
        self.page.evaluate("""([x, y]) => {
            const button = document.body.appendChild(document.createElement('button'));
            button.style.cssText = `position: fixed; left: ${x - 40}px; top: ${y - 20}px; width: 80px; height: 40px`;
            button.onclick = () => button.remove();
        }""", [spot["x"] + 30, spot["y"] + 10])
        # A double click would also select a word, which marks no finding anyway. Two taps don't.
        for _ in range(2):
            self.page.mouse.click(spot["x"] + 30, spot["y"] + 10)
        self.expect('#findings [aria-pressed="true"]').not_to_contain_text("3.25:1")
        self.page.wait_for_timeout(600)
        self.page.mouse.click(spot["x"] + 30, spot["y"] + 10)
        self.expect('#findings [aria-pressed="true"]').to_contain_text("3.25:1")

    def test_a_reload_and_going_back_restore_the_view_of_what_may_be_kept(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.locator("#sample").press("Enter")
        self.expect("#findings-title").to_be_focused()
        row = self.page.locator("#findings button", has_text="3.25:1")
        row.press("Enter")
        down, caption = self.page.get_by_role("button", name="Down", exact=True), self.page.locator("#page-preview figcaption")
        for _ in range(4):
            down.press("Enter")
        expect(caption).to_contain_text("Place 5 of 15")
        at = self.page.evaluate("scrollY")
        self.page.reload()
        expect(caption).to_contain_text("Place 5 of 15")
        expect(row).to_have_attribute("aria-pressed", "true")
        self.assertAlmostEqual(self.page.evaluate("scrollY"), at, delta=2)
        link = self.page.locator("#findings h4 a").last
        link.press("Enter")
        self.page.wait_for_url("**/views/**")
        self.page.go_back()
        expect(link).to_be_focused()
        expect(caption).to_contain_text("Place 5 of 15")
        expect(link).to_be_in_viewport()

    def test_restored_findings_leave_a_reader_who_has_scrolled_where_they_are(self):
        self.page.locator("#sample").press("Enter")
        self.expect("#findings-title").to_be_focused()
        self.page.locator("#findings button").last.press("Enter")
        self.page.add_init_script("""if (window === top) addEventListener('load', () => {
            const {inspect} = AuditFrame;
            AuditFrame.inspect = async (...parts) => { await new Promise(done => { window.go = done; }); return inspect(...parts); };
        })""")
        self.page.reload()
        self.page.evaluate("() => new Promise(done => { const look = () => window.go ? done() : setTimeout(look, 20); look(); })")
        self.expect("#cancel").to_be_visible()
        command = self.page.locator("#agent-command")
        self.page.evaluate("() => scrollTo(0, 100)")
        before = command.bounding_box()["y"]
        self.page.evaluate("() => { go(); }")
        self.expect("#findings-title").to_contain_text("failed")
        self.page.wait_for_timeout(300)
        self.assertAlmostEqual(command.bounding_box()["y"], before, delta=2)

    def test_new_findings_take_the_focus_from_the_old_ones(self):
        self.audit(page(FAINT))
        self.paste(LONG)
        self.page.locator("#audit").press("Enter")
        self.expect("#cancel").to_be_visible()
        self.page.locator("#findings button").first.focus()
        self.expect("#stale").not_to_be_empty()
        self.expect("#findings-title").to_be_focused()
        self.expect("#stale").to_be_empty()
        self.expect("#findings-title").to_be_in_viewport()

    def test_without_its_stylesheet_the_page_asks_for_a_reload(self):
        self.page.route("**/examples/audit.css", lambda route: route.abort())
        self.page.goto(AUDIT)
        self.expect("#unready").to_have_text("Part of this page didn’t load. Reload it, or run the full audit below.")
        self.expect("#source").to_be_hidden()

    def test_the_step_buttons_keep_their_words_whole_with_larger_text(self):
        self.page.set_viewport_size({"width": 320, "height": 720})
        self.audit(page(FAINT * 3))
        self.page.add_style_tag(content="html { font-size: 200% }")
        for name in ("Up", "Down"):
            button = self.page.get_by_role("button", name=name, exact=True)
            lines = button.evaluate("node => { const range = document.createRange(); range.selectNodeContents(node); return range.getClientRects().length; }")
            self.assertEqual(lines, 1)
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)

    def test_names_are_cut_between_letters_and_spelled_out_on_hover_and_focus(self):
        start = "Bed " * 9 + "ab"
        whole = [start + letter for letter in ("\U0001f600", "\U0001f1e9\U0001f1ea", "\U0001f469\u200d\u2695\ufe0f")] + ["SSN 078-05-1120, card"]
        names = [name + " 4111 1111 1111 1111 expires" for name in whole]
        arabic = "\u0625\u0631\u0633\u0627\u0644"
        self.audit(page(f'<p lang="ar" style="color: #ccc">{arabic}</p>' + "".join(f'<p style="color: #99{n}">{name}</p>' for n, name in enumerate(names))))
        self.expect("#findings [lang=ar]").to_have_text(f"“{arabic}”")
        shown = self.page.locator("#findings bdi").all_inner_texts()
        for name in whole:
            self.assertIn(f"“{name}…”", shown)
        row = self.page.locator("#findings li", has_text="SSN").first
        expect(row.locator("bdi")).to_have_attribute("title", f"“{names[-1]}”")
        row.get_by_role("button").focus()
        expect(row.locator("bdi")).to_have_text(f"“{names[-1]}”")

    def test_it_only_says_what_it_can_know(self):
        self.audit('<h2>Beds</h2><p style="color: #222; background: #fff">Due today, <a href="#prices">prices below</a></p>')
        self.expect("#findings").to_contain_text("This is a section of a page")
        self.expect("#findings").not_to_contain_text(re.compile("The page title|The root lang attribute|Phones lay|isn’t on the page"))
        self.audit(page("<p>Due today</p>").replace('lang="en"', 'lang="en_US"'))
        self.expect("#findings").to_contain_text("The page’s language code isn’t a real one")
        self.audit(page('<div style="width: 700px">Ward</div>').replace("<title>", '<link rel="stylesheet" href="app.css"><title>'))
        self.expect("#findings").to_contain_text("The page at 320 px wide, because some CSS is missing")
        self.expect("#findings").not_to_contain_text("Sideways scrolling")

    def test_a_finding_and_its_place_are_in_view_together_in_any_window(self):
        for width, height in ((1366, 768), (683, 384), (844, 390), (390, 844), (341, 192)):
            with self.subTest(width=width, height=height):
                self.page.set_viewport_size({"width": width, "height": height})
                self.audit(page("".join(f'<p style="color: #99{n:x}">Bed {n:x}</p>' for n in range(8)) + FAINT * 4))
                button = self.page.locator("#findings button").nth(4)
                button.press("Enter")
                row, picture = button.bounding_box(), self.page.locator("#page-preview .close").bounding_box()
                self.assertGreaterEqual(row["y"], 0)
                self.assertGreaterEqual(picture["y"], 0)
                self.assertLessEqual(row["y"] + row["height"], height)
                self.assertLessEqual(picture["y"] + picture["height"], height + 1)

    def test_the_close_up_reaches_every_place_where_it_is_alone(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.audit(page("".join(f'<p style="color: #999; margin: 90px 0">Bed {n}</p>' for n in range(3))))
        picture = self.page.locator("#page-preview")
        down = picture.get_by_role("button", name="Down", exact=True)
        for n in (1, 2, 3):
            expect(picture.locator("figcaption")).to_have_text(re.compile(rf"^Place {n} of 3\."))
            shown = picture.locator(".close").bounding_box()
            place = self.page.frame_locator("#page-preview .close iframe").get_by_text(f"Bed {n - 1}").bounding_box()
            self.assertLess(shown["y"], place["y"])
            self.assertLess(place["y"] + place["height"], shown["y"] + shown["height"])
            down.press("Enter")
        # At the end it keeps the focus.
        expect(down).to_have_attribute("aria-disabled", "true")
        expect(down).to_be_focused()

    def test_new_findings_leave_a_reader_further_down_where_they_are(self):
        self.audit(page(FAINT))
        self.paste(LONG)
        self.page.locator("#audit").press("Enter")
        self.expect("#cancel").to_be_visible()
        link = self.page.get_by_role("link", name="uv", exact=True)
        link.focus()
        before = link.bounding_box()["y"]
        self.expect("#progress").to_have_text("The findings are ready.")
        expect(link).to_be_focused()
        self.page.wait_for_timeout(200)
        self.assertAlmostEqual(link.bounding_box()["y"], before, delta=2)

    def test_visible_scroll_bars_are_not_counted_as_overflow(self):
        # The bar takes room on this very page, so the browser does show them.
        self.assertGreater(self.page.evaluate("innerWidth - document.documentElement.clientWidth"), 0)
        html = page("<p>Due today</p>" * 200, "p { width: 100% }")
        self.assertIn("Nothing failed", self.audit(html))

    def test_frame_preserves_forced_colors_object_fit_and_svg_aspect(self):
        html = page(
            '<button class="cta">Save</button>'
            '<img class="cover" src="x.png" alt="Photo" width="200" height="100">'
            '<svg width="40" height="40" viewBox="0 0 100 50" preserveAspectRatio="none"><rect width="100" height="50"/></svg>',
            ".cta { background: #123; color: #fff; border: 0 } "
            "@media (forced-colors: active) { .cta { outline: 2px solid ButtonText } } "
            ".cover { object-fit: cover; object-position: top center }"
        )
        self.audit(html)
        frame = self.page.frame_locator("#page-preview .whole iframe")
        # object-fit and object-position survive CSS pruning.
        fit = frame.locator(".cover").evaluate("el => [getComputedStyle(el).objectFit, getComputedStyle(el).objectPosition]")
        self.assertEqual(fit, ["cover", "50% 0%"])
        # preserveAspectRatio survives SVG attribute copying.
        self.assertEqual(frame.locator("svg").get_attribute("preserveAspectRatio"), "none")
        # @media (forced-colors: active) is not rewritten to (width < 0px).
        media_texts = frame.locator("body").evaluate("""() => {
            const texts = [];
            for (const sheet of document.adoptedStyleSheets)
                for (const rule of sheet.cssRules)
                    if (rule.media) texts.push(rule.media.mediaText);
            return texts;
        }""")
        self.assertTrue(any("forced-colors: active" in text for text in media_texts), media_texts)
        self.assertFalse(any("width < 0px" in text for text in media_texts), media_texts)

    def test_lighthouse_badges_distinguish_normative_and_heuristic_rules_and_name_the_axiom(self):
        self.audit_address()
        self.expect('#findings a[href$="shape-text-alternatives"] + .rule-meta').to_have_text("Required · Tier 0-N")
        self.expect('#findings a[href$="state-link-purpose"] + .rule-meta').to_have_text("Required · Tier 2 (H6)")
        self.page.get_by_role("link", name="Make controls big enough to tap or click", exact=True).press("Enter")
        self.expect(".subject-axiom").to_have_attribute("title", f"Axiom {catalog.AXIOMS['A5']}")

    def test_zoom_overflow_dark_keying_unmeasured_and_rule_ordering(self):
        result = self.page.evaluate("""() => {
            const grouped = AuditFindings.group({
                findings: [
                    {status: 'REVIEW', rule: 'type-user-scaling', where: '1280 × 800 at 200% text', overflow_px: 48, at: []},
                    {status: 'REVIEW', rule: 'color-polarity', audit: 'dark-ink-halation', scheme: 'light', at: [{where: 'html > body > p#a', label: '“Light”'}]},
                    {status: 'REVIEW', rule: 'color-polarity', audit: 'dark-ink-halation', scheme: 'dark', at: [{where: 'html > body > p#b', label: '“Dark”'}]},
                    {status: 'REVIEW', rule: 'color-contrast', audit: 'chromostereopsis-pair', scheme: 'dark', at: [{where: 'html > body > p#c', label: '“Chromo”'}]},
                    {status: 'REVIEW', rule: 'color-contrast', audit: 'pixel-contrast', scheme: 'dark', at: [{where: 'html > body > p#d', label: '“Pixel”'}]}
                ],
                observations: {targets: [], text_runs: []},
                counts: {text_runs: 1},
                left: {stylesheets: 0, embeds: 0, scripts: 0, markup: 0, css: new Set(), unsure: false}
            });
            return {
                order: Object.keys(AuditFindings.rules),
                measured: grouped.measured,
                unmeasured: grouped.unmeasured,
                review: grouped.review.map(r => ({rule: r.rule, value: r.value, detail: r.detail, narrow: r.narrow, dark: r.dark, count: r.count}))
            };
        }""")
        # All must rules precede all should rules.
        order = result["order"]
        should = {r["id"] for r in catalog.load(catalog.GRAPH / "rules.yaml") if r.get("level") == "should"} & set(order)
        first_should = min(order.index(r) for r in should)
        last_must = max(i for i, r in enumerate(order) if r not in should)
        self.assertLess(last_must, first_should)
        # 200% zoom overflow wording and non-narrow flag.
        self.assertIn("200% text size", result["measured"])
        self.assertIn("Not a pass.", result["unmeasured"])
        zoom_row = next(r for r in result["review"] if r["rule"] == "type-user-scaling")
        self.assertEqual(zoom_row["detail"], "Sideways scrolling at 200% text size")
        self.assertFalse(zoom_row["narrow"])
        # Light and dark faults do not collide and carry dark boolean.
        halations = [r for r in result["review"] if r["value"] == "Bright dark-mode ink"]
        self.assertEqual(len(halations), 2)
        self.assertEqual({r["dark"] for r in halations}, {False, True})
        for value in ("Red/blue shimmer", "Low pixel contrast"):
            self.assertTrue(next(r for r in result["review"] if r["value"] == value)["dark"])

    def test_greyscale_toggle_and_desktop_closeup_stepping(self):
        self.audit(page("".join(f'<p style="color: #999; margin: 90px 0">Bed {n}</p>' for n in range(3))))
        preview = self.page.locator("#page-preview")
        grey = preview.get_by_role("button", name="Greyscale")
        self.assertEqual(grey.get_attribute("aria-pressed"), "false")
        grey.click()
        self.assertEqual(grey.get_attribute("aria-pressed"), "true")
        self.assertTrue(preview.locator(".whole").evaluate("el => el.classList.contains('greyscale') && getComputedStyle(el).filter.includes('grayscale')"))
        self.assertTrue(preview.locator(".close").evaluate("el => el.classList.contains('greyscale')"))
        grey.click()
        self.assertEqual(grey.get_attribute("aria-pressed"), "false")
        # Desktop close-up steps via Down button and clickable mark.
        caption = preview.locator("figcaption")
        expect(caption).to_contain_text("Place 1 of 3.")
        preview.get_by_role("button", name="Down", exact=True).click()
        expect(caption).to_contain_text("Place 2 of 3.")
        preview.locator(".whole .marks span").nth(2).click()
        expect(caption).to_contain_text("Place 3 of 3.")

    def test_cancel_clears_stale_copy_summary_and_agent_command(self):
        self.expect("#agent-command").to_have_text("uv run designverify audit page.html")
        # Link to constitution in #full-audit.
        self.assertTrue(self.page.locator('#full-audit a[href="views/constitution.html"]').is_visible())
        self.choose("good.html", page(FAINT))
        self.expect("#findings-title").to_be_focused()
        self.expect("#unmeasured").to_contain_text("Not a pass.")
        self.paste(LONG)
        self.page.locator("#audit").press("Enter")
        self.expect("#cancel").to_be_visible()
        self.page.locator("#cancel").press("Enter")
        self.expect("#progress").to_have_text("Cancelled.")
        self.expect("#stale").to_be_empty()
        # Copy summary copies Markdown.
        self.page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        self.page.locator("#copy-summary").click()
        self.expect("#copy-summary-status").to_have_text("Copied")
        copied = self.page.evaluate("() => navigator.clipboard.readText()")
        self.assertTrue(copied.startswith("# 1 failed"))
        self.assertIn("## Failed", copied)
        self.audit_address()
        self.expect("#agent-command").to_have_text("uv run designverify check https://www.w3.org/WAI/demos/bad/before/home.html")

    def test_abductive_exports_and_destyle_toggle(self):
        # Sample page triggers abductive hypotheses, JSON/SARIF exports, and De-style wireframe mode.
        self.page.locator("#sample").press("Enter")
        self.expect("#findings-title").to_be_focused()
        self.expect("#abductive-summary").to_be_visible()
        self.page.locator("#abductive-summary summary").click()
        self.expect("#abductive-list").to_contain_text("Advisory hypotheses only")

        with self.page.expect_download() as dl_json:
            self.page.locator("#download-json").click()
        jdata = json.loads(Path(dl_json.value.path()).read_text(encoding="utf-8"))
        self.assertEqual(jdata["version"], "0.1.0")
        self.assertTrue(jdata["findings"])
        self.assertTrue(jdata["hypotheses"])

        with self.page.expect_download() as dl_sarif:
            self.page.locator("#download-sarif").click()
        sdata = json.loads(Path(dl_sarif.value.path()).read_text(encoding="utf-8"))
        self.assertEqual(sdata["version"], "2.1.0")
        self.assertTrue(sdata["runs"][0]["results"])

        destyle = self.page.get_by_role("button", name="De-style", exact=True)
        self.assertEqual(destyle.get_attribute("aria-pressed"), "false")
        destyle.click()
        self.assertEqual(destyle.get_attribute("aria-pressed"), "true")
        has_style = self.page.locator("#page-preview .whole iframe").first.evaluate(
            "fr => !!fr.contentDocument?.head?.querySelector('style[data-dv-destyle]')"
        )
        self.assertTrue(has_style)
        destyle.click()
        has_style_off = self.page.locator("#page-preview .whole iframe").first.evaluate(
            "fr => !!fr.contentDocument?.head?.querySelector('style[data-dv-destyle]')"
        )
        self.assertFalse(has_style_off)

        # Clean page hides abductive hypotheses panel.
        self.audit(page("<main><h1>Title</h1><p>Plain readable copy.</p></main>"))
        self.expect("#abductive-summary").to_be_hidden()


class WebKitTests(Page):
    """The engine in Safari, which every browser on an iPhone or iPad uses. It doesn't focus a button that is pressed."""

    def setUp(self):
        try:
            browser = API.webkit.launch()
        except Exception as error:
            if "Executable doesn't exist" not in str(error):
                raise
            raise unittest.SkipTest("Run playwright install webkit for this check")
        self.addCleanup(browser.close)
        self.browser = browser

    def open(self, *args, **options):
        super().open(*args, **options)
        # WebKit on Linux does focus what is pressed. Safari focuses the page's main part instead, so do that here.
        self.page.evaluate("""() => document.addEventListener('mousedown', event => {
            if (!event.target.closest('a, button')) return;
            event.preventDefault();
            document.querySelector('main').focus({preventScroll: true});
        })""")

    def test_a_press_by_mouse_or_finger_brings_the_findings_into_view(self):
        report = json.loads((ROOT / "tools/test_audit_address.json").read_text(encoding="utf-8"))
        rows = "".join(f'<p style="color: #99{n:x}">Bed {n:x}</p>' for n in range(16))

        def sample(press):
            press("#sample")

        def address(press):
            self.page.locator("#source-address").fill(report["data"]["insights"]["lighthouse"]["finalDisplayedUrl"])
            press("#audit")

        def paste(press):
            press("#html-label")
            self.page.locator("#source-html").fill(page(rows))
            press("#audit")

        # No button is pressed here, so don't count on this one for the focus: on Linux it passes without the fix.
        def file(press):
            press("#html-label")
            self.page.locator("#source-file").set_input_files({"name": "ward.html", "mimeType": "text/html", "buffer": page(rows).encode()})

        for size, press in (((1280, 800), lambda at: self.page.locator(at).click()), ((390, 844), lambda at: self.page.locator(at).tap())):
            for way in (sample, address, paste, file):
                with self.subTest(size=size, way=way.__name__):
                    self.open(self.browser, *size, has_touch=size[0] == 390)
                    self.page.route("https://api.microlink.io/**", lambda route: route.fulfill(
                        json=report, headers={"Access-Control-Allow-Origin": "*"}))
                    way(press)
                    self.expect("#findings").to_contain_text("limit")
                    self.expect("#findings-title").to_be_focused(timeout=5000)
                    self.assertTrue(0 <= self.page.locator("#findings-title").bounding_box()["y"] < 200)

    def test_a_press_that_is_refused_keeps_its_button_in_view(self):
        self.open(self.browser, 320, 640, has_touch=True)
        self.page.locator("#html-label").tap()
        # At the lower edge, so that the message above it pushes it out.
        self.page.locator("#audit").evaluate("button => button.scrollIntoView({block: 'end'})")
        self.page.locator("#audit").tap()
        self.expect("#audit-error").to_be_in_viewport(ratio=1)
        self.expect("#audit").to_be_in_viewport(ratio=1)

    def test_going_back_in_the_reader_returns_to_the_link_that_was_pressed(self):
        # In a new page each time, because the reader ignores a second press on a link within half a second.
        self.open(self.browser, url=(ROOT / "views/examples.html").as_uri() + "#ehr-color-contrast")
        lesson = self.page.locator("#ehr-color-contrast")
        lesson.get_by_text("Fix, reasons and sources", exact=True).click()
        source = lesson.get_by_role("link", name="WCAG 2.2 SC 1.4.3 (AA)", exact=True)
        source.click()
        self.expect("[id='evidence-wcag-1.4.3']").to_be_in_viewport()
        self.page.go_back()
        expect(source).to_be_focused(timeout=5000)
        expect(source).to_be_in_viewport()

    def test_both_ways_to_audit_work_in_webkit(self):
        self.open(self.browser)
        self.assertIn("1 failed, 1 not measured", self.audit(page(FAINT + SHADED)))
        self.expect("#findings").to_contain_text(f"{policy.contrast('#999999', '#ffffff'):.2f}:1")
        expect(self.page.frame_locator("#page-preview .whole iframe").get_by_text("Due today")).to_be_visible()

        self.audit_address()
        self.expect("#measured").to_contain_text("Lighthouse ")
        self.expect("#findings").to_contain_text("“Free Penguins”")
        self.assertGreater(self.page.locator("#page-preview img").first.evaluate("image => image.naturalWidth"), 0)


if __name__ == "__main__":
    unittest.main()
