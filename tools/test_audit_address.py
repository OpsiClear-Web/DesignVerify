"""Audit an address through the checking services. These tests answer in their place; none of them contacts either service."""
from copy import deepcopy
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import re
from threading import Thread
from time import time
import unittest
from urllib.parse import parse_qsl, quote, urlsplit

from primitives import load_yaml
import policy

ROOT = Path(__file__).resolve().parents[1]
AUDIT = (ROOT / "audit.html").as_uri()
ADDRESS = "https://www.w3.org/WAI/demos/bad/before/home.html"
SERVICE = "https://api.microlink.io/"
PAGESPEED = "https://pagespeedonline.googleapis.com/pagespeedonline/v5/runPagespeed"
ANSWER = json.loads((ROOT / "tools/test_audit_address.json").read_text(encoding="utf-8"))
BROWSER = None


def setUpModule():
    if not importlib.util.find_spec("playwright"):
        raise unittest.SkipTest("Install Playwright and Chrome for browser checks")
    global BROWSER, expect
    from playwright.sync_api import expect, sync_playwright
    api = sync_playwright().start()
    unittest.addModuleCleanup(api.stop)
    # Whatever a test forgets to answer, this Chrome can't find the service.
    BROWSER = api.chromium.launch(channel="chrome", chromium_sandbox=True, args=[
        "--host-resolver-rules=MAP microlink.io ~NOTFOUND, MAP *.microlink.io ~NOTFOUND, MAP pagespeedonline.googleapis.com ~NOTFOUND"])
    unittest.addModuleCleanup(BROWSER.close)
    expect.set_options(timeout=60_000)
    unittest.addModuleCleanup(expect.set_options, timeout=5_000)


def answer(change=None, **top):
    """The saved answer, with `change` applied to its Lighthouse report."""
    saved = deepcopy(ANSWER)
    if change:
        change(saved["data"]["insights"]["lighthouse"])
    return json.dumps(saved | top)


def pagespeed_answer(change=None, **top):
    """The saved Lighthouse report wrapped as a Google PageSpeed Insights response."""
    report = deepcopy(ANSWER["data"]["insights"]["lighthouse"])
    if change:
        change(report)
    return json.dumps({"lighthouseResult": report} | top)


def passed(report):
    """Nothing wrong that Lighthouse can see."""
    for audit in report["audits"].values():
        audit.update(score=1, scoreDisplayMode="binary", details={"type": "table", "items": []})
    report["fullPageScreenshot"]["screenshot"]["width"] = report["configSettings"]["screenEmulation"]["width"]


class Page(unittest.TestCase):
    def setUp(self):
        self.page = BROWSER.new_page(viewport={"width": 1280, "height": 800}, reduced_motion="reduce")
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(60_000)
        self.errors, self.outside = [], []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("console", lambda message: self.errors.append(message.text)
                     if "Content Security Policy" in message.text else None)
        self.page.on("request", lambda request: self.outside.append(request)
                     if urlsplit(request.url).scheme not in ("file", "data", "blob", "about") else None)
        self.addCleanup(lambda: self.assertEqual(self.errors, []))


class ReportTests(Page):
    """Reading a Lighthouse result. It needs neither the page nor the service."""

    def setUp(self):
        super().setUp()
        self.page.goto("about:blank")
        for name in ("tools/findings", "examples/audit-frame", "examples/audit-findings", "examples/audit-address"):
            self.page.add_script_tag(path=ROOT / f"{name}.js")

    def read(self, change=None, asked=ADDRESS):
        report = json.loads(answer(change))["data"]["insights"]["lighthouse"]
        return self.page.evaluate("""([report, asked]) => {
            try { return AuditAddress.read(report, asked); }
            catch (error) {
                if (!(error instanceof AuditAddress.AddressError)) throw error;
                return error.message;
            }
        }""", [report, asked])

    def test_every_mapped_audit_names_a_rule_by_its_own_title(self):
        titles = {rule["id"]: rule["title"] for rule in load_yaml(ROOT / "graph/rules.yaml")
                  if rule.get("status", "adopted") == "adopted"}
        tables, shown = self.page.evaluate(
            "[{...AuditFindings.failures, ...AuditFindings.reviews}, AuditFindings.titles]")
        mapped = {rule for rule, *_ in tables.values()}
        self.assertLessEqual(mapped, shown.keys())
        self.assertEqual(shown, {rule: titles.get(rule) for rule in shown})
        # The saved report has every audit the table names, so a typing error can't pass as "not tested".
        self.assertLessEqual(tables.keys(), ANSWER["data"]["insights"]["lighthouse"]["audits"].keys())

    def test_the_saved_report_gives_the_faults_w3c_put_in_its_demo(self):
        report = self.read()
        count = {}
        for row in report["findings"]:
            key = row["status"], row["rule"]
            count[key] = count.get(key, 0) + (len(row["at"]) or 1)
        self.assertEqual(count, {
            ("FAIL", "color-contrast"): 2, ("FAIL", "state-target-size"): 2, ("FAIL", "type-language"): 1,
            ("FAIL", "state-accessible-names"): 7, ("FAIL", "state-forms"): 1, ("FAIL", "shape-text-alternatives"): 33,
            ("REVIEW", "state-semantic-structure"): 1, ("REVIEW", "state-link-purpose"): 4,
            # It was built for wide screens and says nothing about narrow ones.
            ("REVIEW", "type-user-scaling"): 1})
        self.assertEqual((report["tool"], report["browser"], report["final"], report["untested"], report["screen"]),
                         ("Lighthouse 13.7.0", "Chrome 159", ADDRESS, [], 412))
        faint = next(row for row in report["findings"] if row["rule"] == "color-contrast")
        self.assertEqual((faint["foreground"], faint["background"], faint["limit"]),
                         ("#41545d", ["#a9b8bf"], policy.LIMITS["text_ratio"]))
        self.assertAlmostEqual(faint["ratio"], policy.contrast("#41545d", "#a9b8bf"), delta=.01)
        small = next(row for row in report["findings"] if row["rule"] == "state-target-size")
        self.assertEqual((min(small["w"], small["h"]), small["limit"]), (20, policy.LIMITS["pointer_px"]))

    def test_numbers_that_dont_add_up_are_left_to_a_person(self):
        def claim(text):
            def change(report):
                table = report["audits"]["color-contrast"]["details"]
                table["items"] = [{"node": table["items"][0]["node"] | {"explanation": text}}]
            row, = (row for row in self.read(change)["findings"] if row["rule"] == "color-contrast")
            return row["status"], "ratio" in row and round(row["ratio"], 2), row.get("limit")

        text = ("Element has insufficient color contrast of {} (foreground color: {}, background color: #ffffff, "
                "font size: {}, font weight: {}). Expected contrast ratio of 4.5:1")
        self.assertEqual(claim(text.format(2.84, "#999999", "9.0pt (12px)", "normal")), ("FAIL", 2.85, 4.5))
        self.assertEqual(claim(text.format(2.84, "#999999", "18.0pt (24px)", "normal")), ("FAIL", 2.85, 3))
        self.assertEqual(claim(text.format(2.84, "#999999", "14.0pt (18.6667px)", "bold")), ("FAIL", 2.85, 3))
        for wrong in (text.format(2.84, "#000000", "9.0pt (12px)", "normal"),      # another colour
                      text.format(3.54, "#888888", "18.0pt (24px)", "normal"),     # enough for large text
                      "Element has insufficient color contrast between the shadow and background", ""):
            with self.subTest(wrong=wrong):
                self.assertEqual(claim(wrong), ("REVIEW", False, None))

    def test_only_an_audit_that_ran_can_say_nothing_was_found(self):
        self.assertEqual((self.read(passed)["findings"], self.read(passed)["untested"]), ([], []))

        def broken(report):
            passed(report)
            report["audits"]["image-alt"].update(score=None, scoreDisplayMode="error", errorMessage="axe-core Error")
            del report["audits"]["color-contrast"]

        self.assertCountEqual(self.read(broken)["untested"], ["color-contrast", "shape-text-alternatives"])
        self.assertIn("usable report", self.read(lambda report: report.update(audits={})))
        # A failure without elements is still a failure.
        def bare(report):
            passed(report)
            report["audits"]["image-alt"].update(score=0, details=None)
        self.assertEqual([row["rule"] for row in self.read(bare)["findings"]], ["shape-text-alternatives"])

    def test_missing_results_and_empty_lists_are_not_samples(self):
        for audit in (dict(scoreDisplayMode="binary"), dict(scoreDisplayMode="binary", score=None),
                      dict(scoreDisplayMode="binary", score="1"), dict(scoreDisplayMode="binary", score=.5),
                      dict(scoreDisplayMode="binary", score=1, errorMessage="broken"),
                      dict(scoreDisplayMode="binary", score=1, id="document-title"),
                      dict(scoreDisplayMode="notApplicable", score=None), dict(scoreDisplayMode="manual", score=1),
                      dict(scoreDisplayMode="informative", score=None, details={"items": []}),
                      dict(scoreDisplayMode="informative", score=1, details={"items": [None, {}, {"node": {}}]}),
                      dict(scoreDisplayMode="metricSavings", score=1)):
            with self.subTest(audit=audit):
                self.assertIn("usable report", self.read(lambda r: r.update(audits={"color-contrast": audit})))

        def partial(report):
            passed(report)
            audits = report["audits"]
            audits["color-contrast"]["score"] = None
            audits["target-size"].update(scoreDisplayMode="notApplicable", score=None)
            audits["document-title"].update(errorMessage="not checked")
            audits["image-alt"].update(score=0, details=None)

        result = self.read(partial)
        self.assertFalse(result["text"])
        self.assertCountEqual(result["untested"], ["color-contrast", "state-orientation"])
        self.assertEqual(result["notApplicable"], ["state-target-size"])
        self.assertEqual(result["tested"], self.read(passed)["tested"] - 3)
        failure, = result["findings"]
        self.assertEqual((failure["status"], failure["rule"]), ("FAIL", "shape-text-alternatives"))

    def test_advisory_evidence_is_not_a_binary_failure(self):
        def advisory(report):
            links = report["audits"]["identical-links-same-purpose"]
            links["score"] = None
            report["audits"] = {"identical-links-same-purpose": links,
                                "layout-shifts": dict(scoreDisplayMode="metricSavings", score=0, metricSavings={"CLS": .25})}
            del report["fullPageScreenshot"]

        result = self.read(advisory)
        self.assertEqual(result["tested"], 2)
        self.assertEqual([(row["status"], row["rule"]) for row in result["findings"]],
                         [("REVIEW", "state-link-purpose"), ("REVIEW", "state-no-focus-stealing")])

    def test_the_reason_lighthouse_gives_up_reaches_the_reader(self):
        for code, message, expected in (
                ("ERRORED_DOCUMENT_REQUEST", "Lighthouse was unable to load the page. (Status code: 401)", "sign-in"),
                ("ERRORED_DOCUMENT_REQUEST", "(Status code: 403)", "sign-in"),
                ("ERRORED_DOCUMENT_REQUEST", "(Status code: 404)", "404"),
                ("ERRORED_DOCUMENT_REQUEST", "(Status code: 429)", "automated visits"),
                ("DNS_FAILURE", "DNS servers could not resolve the provided domain.", "didn’t answer"),
                ("FAILED_DOCUMENT_REQUEST", "(Details: net::ERR_CONNECTION_REFUSED)", "didn’t answer"),
                ("FAILED_DOCUMENT_REQUEST", "(Details: net::ERR_ABORTED)", "a file, not a web page"),
                ("PAGE_HUNG", "", "didn’t finish loading"), ("NOT_HTML", "", "a file, not a web page"),
                ("INSECURE_DOCUMENT_REQUEST", "", "certificate"), ("ERRORED_DOCUMENT_REQUEST", "(Status code: 503)", "error of its own (503). Try again later"),
                ("NO_FCP", {"toString": 1}, "couldn’t check")):
            with self.subTest(code=code, message=message):
                self.assertIn(expected, self.read(lambda r: r.update(runtimeError=dict(code=code, message=message))))

        def error_page(report):
            report["audits"]["http-status-code"] = dict(score=0, scoreDisplayMode="binary", displayValue="404")
        self.assertIn("answered with an error (404)", self.read(error_page))

    def test_any_value_of_the_wrong_type_or_size_is_refused_or_ignored(self):
        problems = self.page.evaluate("""report => {
            const wrong = [null, 0, -1, 1e308, true, '', 'x', '<b>', 'x'.repeat(5000), [], [null], {}, {toString: 1}, {length: 1e9}];
            const paths = new Map(), problems = [];
            (function walk(value, path) {
                // One element of a list stands for the rest.
                paths.set(path.map(key => typeof key === 'number' ? '*' : key).join('/'), path);
                if (value && typeof value === 'object')
                    for (const key of Object.keys(value)) walk(value[key], [...path, Array.isArray(value) ? Number(key) : key]);
            })(report, []);
            for (const [name, path] of paths) for (const value of wrong) {
                let parent = report;
                for (const key of path.slice(0, -1)) parent = parent[key];
                const last = path.at(-1), kept = path.length ? parent[last] : report;
                if (path.length) parent[last] = value;
                try {
                    const {findings, picture, final} = AuditAddress.read(path.length ? report : value, 'https://example.com/');
                    const {width, height} = picture || {};
                    for (const {rule, at} of findings) for (const {where, label, box} of at) {
                        const {x, y, width: w, height: h} = box || {};
                        if (!AuditFindings.titles[rule] || typeof where !== 'string' || typeof label !== 'string' || label.length > 302 ||
                            (box && !(x >= 0 && y >= 0 && w > 0 && h > 0 && x + w <= width + 1 && y + h <= height + 1)))
                            problems.push([name, value, rule, label, box]);
                    }
                    for (const {value: shown, detail} of Object.values(AuditFindings.lighthouse({findings, untested: [], cut: false, text: true})).slice(0, 2).flat())
                        if (!shown || !detail) problems.push([name, value, shown, detail]);
                    if (!/^https?:/.test(final) || (picture && !picture.data.startsWith('data:image/'))) problems.push([name, value]);
                } catch (error) {
                    if (!(error instanceof AuditAddress.AddressError)) problems.push([name, value, String(error)]);
                }
                if (path.length) parent[last] = kept;
            }
            return [paths.size, problems.slice(0, 20)];
        }""", json.loads(answer())["data"]["insights"]["lighthouse"])
        self.assertGreater(problems[0], 100)
        self.assertEqual(problems[1], [])

    def test_only_a_raster_picture_of_a_sensible_size_is_shown(self):
        png = "data:image/png;base64,iVBORw0KGgo="
        self.assertTrue(self.read(lambda r: r["fullPageScreenshot"]["screenshot"].update(data=png))["picture"])
        for data in ("https://tracker.invalid/pixel.png", "javascript:alert(1)", "data:text/html;base64,PGI+",
                     "data:image/svg+xml;base64,PHN2Zz4=", "data:image/svg+xml,<svg onload=alert(1)>",
                     png + '" onerror="alert(1)', png + "\nhttps://tracker.invalid", "data:image/png," + "A" * 8,
                     "data:image/png;base64," + "A" * 12_000_001):
            with self.subTest(data=data[:60]):
                report = self.read(lambda r: r["fullPageScreenshot"]["screenshot"].update(data=data))
                self.assertIsNone(report["picture"])
                self.assertTrue(report["findings"])
        self.assertIsNone(self.read(lambda r: r["fullPageScreenshot"]["screenshot"].update(height=1e9))["picture"])

    def test_long_lists_are_cut_and_the_reader_is_told(self):
        def flood(report):
            items = report["audits"]["image-alt"]["details"]["items"]
            items *= 31
        report = self.read(flood)
        self.assertTrue(report["cut"])
        self.assertLessEqual(max(len(row["at"]) for row in report["findings"]), 1000)
        self.assertFalse(self.read()["cut"])

    def test_only_a_public_https_address_leaves_and_without_its_fragment(self):
        parse = """text => {
            try { return AuditAddress.parse(text); }
            catch (error) { return {no: error.message}; }
        }"""
        for typed, sent in (("example.com", "https://example.com/"), (" EXAMPLE.com:8443/a b ", "https://example.com:8443/a%20b"),
                            ("https://example.com/?q=a|b&x={1}#private", "https://example.com/?q=a%7Cb&x=%7B1%7D"),
                            ("sub_domain.example.com", "https://sub_domain.example.com/"), ("https://www.example.com./a", "https://www.example.com/a"),
                            ("münchen.de/größe", "https://xn--mnchen-3ya.de/gr%C3%B6%C3%9Fe")):
            with self.subTest(typed=typed):
                self.assertEqual(self.page.evaluate(parse, typed), sent)
        for typed, reason in (
                ("", "Enter a web address"), ("<p>Hello</p>", "Choose Page HTML"), ("http://example.com/", "https address"),
                ("http://localhost:3000", "designverify check --live"),
                ("http://127.0.0.1:8080/app", "designverify check --live"),
                ("https://someone:secret@example.com/", "user name or password"), ("me@example.com", "email address"), ("ftp://example.com/", "isn’t a web address"),
                ("javascript:alert(1)", "isn’t a web address"), ("two words", "isn’t a web address"),
                ("https://example.com/" + "a" * 2048, "too long to send"), ("https://example.com/%0d%0a", "can’t be sent"),
                *((private, "only open public sites") for private in (
                    "localhost:3000", "https://127.0.0.1/", "0x7f.1", "https://[::1]/", "192.168.0.10", "10.0.0.1:8080/x",
                    "https://intranet/", "printer.local", "wiki.corp", "https://169.254.169.254/latest"))):
            with self.subTest(typed=typed[:60]):
                refused = self.page.evaluate(parse, typed)
                self.assertIn(reason, refused["no"])
                self.assertNotIn("secret", refused["no"])


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class PageTests(Page):
    """The Audit page, from the address box to the findings."""

    def setUp(self):
        super().setUp()
        self.held, self.reply, self.pagespeed_reply = [], dict(body=answer()), "unreachable"
        self.page.route(re.compile("^https?:"), self.serve)
        self.addCleanup(self.page.unroute_all, behavior="ignoreErrors")
        self.addCleanup(self.release)

    def release(self):
        """End what a test left waiting, so that closing the page cancels nothing."""
        for route in self.held:
            route.abort()

    def serve(self, route):
        url = urlsplit(route.request.url)
        if url.hostname == "127.0.0.1":
            route.continue_()
        elif route.request.url.startswith(SERVICE):
            reply = self.reply
            if reply is None:
                self.held.append(route)
            elif reply == "unreachable":
                route.abort("connectionrefused")
            else:
                self.send(route, **reply)
        elif route.request.url.startswith(PAGESPEED):
            reply = self.pagespeed_reply
            if reply is None:
                self.held.append(route)
            elif reply == "unreachable":
                route.abort("connectionrefused")
            elif reply == "abort":
                route.abort()
            else:
                self.send(route, **reply)
        else:
            route.abort()

    @staticmethod
    def send(route, body="", status=200, **headers):
        exposed = {"Access-Control-Allow-Origin": "*", "Access-Control-Expose-Headers": ", ".join(headers) or "x"}
        route.fulfill(status=status, body=body, content_type="application/json", headers=headers | exposed)

    def open(self, address=ADDRESS, url=AUDIT):
        self.page.goto(url)
        self.page.locator("#source-address").fill(address)

    def ask(self, address=ADDRESS):
        self.open(address)
        self.page.locator("#audit").press("Enter")

    def show(self, change=None):
        self.reply = dict(body=answer(change))
        self.ask()
        self.expect("#findings-title").to_be_focused()

    def expect(self, selector):
        return expect(self.page.locator(selector))

    def refused(self, *parts):
        """The reason is beside the button, on screen, with nothing else shown and the button ready again."""
        for part in parts:
            self.expect("#audit-error").to_contain_text(part)
        self.expect("#audit-error").to_be_in_viewport(ratio=1)
        self.expect("#results").to_be_hidden()
        self.expect("#cancel").to_be_hidden()
        self.expect("#audit").not_to_have_attribute("aria-disabled", "true")
        self.assertEqual(self.page.locator("#progress").inner_text(), "")

    def test_nothing_is_sent_until_the_button_is_pressed(self):
        secret = "https://example.com/reset?token=abc&force=false&insights.technologies=true#part"
        self.page.goto(f"{AUDIT}?address={quote(secret, safe='')}")
        self.expect("#source-address").to_have_value(secret)
        self.expect("#address-note").to_contain_text(secret.partition("#")[0] + " goes to an outside service")
        self.expect("#address-note").to_contain_text("may be private, or work only once")
        self.assertEqual(self.page.locator("#audit").inner_text().lower(), "check this address")
        for hidden in ("microlink", "pagespeed", "google"):
            self.assertNotIn(hidden, self.page.locator("#address-note").inner_text().lower())
        self.page.locator("#source-address").fill("example.com/page#part")
        self.expect("#address-note").to_contain_text("https://example.com/page goes to an outside service")
        self.expect("#address-query").to_be_hidden()
        self.expect("#address-note").to_contain_text("The part after the # isn’t sent")
        self.page.reload()
        self.page.goto(AUDIT)
        self.page.go_back()
        self.page.wait_for_timeout(300)
        self.assertEqual(self.outside, [])

        self.page.locator("#source-address").fill(secret)
        self.page.locator("#audit").press("Enter")
        self.expect("#findings-title").to_be_focused()
        sent, = self.outside
        # The address can't add options of its own.
        self.assertEqual(parse_qsl(urlsplit(sent.url).query), [
            ("url", secret.partition("#")[0]), ("meta", "false"), ("force", "true"),
            ("insights.lighthouse", "true"), ("insights.technologies", "false")])
        self.assertEqual((sent.method, sent.post_data), ("GET", None))
        self.assertFalse({"cookie", "referer", "authorization", "x-api-key"} & sent.all_headers().keys())

    def test_pasted_html_never_leaves(self):
        self.page.goto(AUDIT)
        self.page.get_by_role("radio", name="Page HTML").check(force=True)
        self.page.locator("#source-html").fill("<p style='color: #999; background: #fff'>private words</p>")
        self.assertEqual(self.page.locator("#audit").inner_text().lower(), "check this page")
        self.page.locator("#audit").press("Enter")
        self.expect("#findings-title").to_be_focused()
        self.page.get_by_role("radio", name="Web address").check(force=True)
        self.page.locator("#source-address").fill("<p>private words</p>")
        self.page.locator("#audit").press("Enter")
        self.expect("#audit-error").to_contain_text("Choose Page HTML")
        self.expect("#source-address").to_have_attribute("aria-invalid", "true")
        self.assertEqual(self.outside, [])

    def test_a_report_names_its_source_and_outlines_the_elements_it_lists(self):
        self.show()
        for part in ("Lighthouse 13.7.0 report", ADDRESS, "Chrome 159", "at 412 px wide", "22 Dec 2026"):
            self.expect("#measured").to_contain_text(part)
        for hidden in ("microlink", "pagespeed", "google"):
            self.assertNotIn(hidden, self.page.locator("#measured").inner_text().lower())
        self.expect("#unmeasured").to_contain_text("Not a pass")
        self.expect("#findings").to_contain_text("Text that Lighthouse couldn’t judge")
        self.expect("#detour").to_be_empty()
        picture = self.page.locator("#page-preview .whole img")
        self.assertEqual(picture.get_attribute("src"),
                         ANSWER["data"]["insights"]["lighthouse"]["fullPageScreenshot"]["screenshot"]["data"])
        row = self.page.locator("#findings li", has_text="No text alternative")
        expect(row).to_contain_text("33 elements: “border_left_top.gif”")
        row.get_by_role("button").press("Enter")
        marks = self.page.locator("#page-preview .whole .marks span")
        self.assertEqual(marks.count(), 33)
        # The first is a 10 px corner of the page, 90 px in and 200 px down.
        mark, whole = marks.first.bounding_box(), picture.bounding_box()
        scale = whole["width"] / 980
        self.assertAlmostEqual(mark["x"] - whole["x"], 90 * scale, delta=1)
        self.assertAlmostEqual(mark["y"] - whole["y"], 200 * scale, delta=1)
        self.assertAlmostEqual(mark["width"], 10 * scale, delta=1)

    def test_nothing_found_is_not_shown_as_a_pass(self):
        self.show(passed)
        rules = {rule for rule, *_ in self.page.evaluate("Object.values({...AuditFindings.failures, ...AuditFindings.reviews})")}
        total = sum(rule.get("status", "adopted") == "adopted" for rule in load_yaml(ROOT / "graph/rules.yaml"))
        self.expect("#findings-title").to_have_text(f"Nothing failed, {total - len(rules)} rules not tested")
        self.expect("#unmeasured").to_contain_text("Not a pass")
        self.expect("#findings").to_contain_text("Text that Lighthouse couldn’t judge")

        def wordless(report):
            passed(report)
            report["audits"]["color-contrast"].update(score=None, scoreDisplayMode="notApplicable")
        self.show(wordless)
        self.expect("#findings-title").to_contain_text("No text could be measured")

    def test_an_incomplete_run_never_makes_a_clean_claim(self):
        def missing(report):
            passed(report)
            report["audits"]["color-contrast"]["score"] = None
            report["audits"]["http-status-code"].update(score=None, scoreDisplayMode="error")

        self.show(missing)
        self.expect("#findings-title").to_contain_text("No text could be measured")
        self.expect("#findings-title").to_contain_text("incomplete report")
        self.expect("#unmeasured").to_contain_text("didn’t confirm the page’s HTTP status")

        def warned(report):
            passed(report)
            report["runWarnings"] = ["Page took too long to load https://example.org/?token=secret"]
            report.update(finalUrl=report.pop("finalDisplayedUrl"))

        self.show(warned)
        self.expect("#findings-title").to_contain_text("Incomplete report")
        self.expect("#findings-title").not_to_contain_text("Nothing failed")
        self.expect("#unmeasured").to_contain_text("Lighthouse reported a warning")
        self.expect("#results").not_to_contain_text("secret")
        self.assertNotIn("secret", self.page.evaluate("JSON.stringify(history.state)"))

        self.show(lambda r: r["audits"]["image-alt"].update(warnings=["secret"]))
        self.expect("#findings-title").to_contain_text("failed")
        self.expect("#findings").to_contain_text("33 elements")
        self.expect("#unmeasured").to_contain_text("Lighthouse reported a warning")
        self.expect("#results").not_to_contain_text("secret")

    def test_an_error_page_is_not_a_report_on_the_requested_page(self):
        self.open()
        for audit, expected in ((dict(scoreDisplayMode="binary", score=0), "unsuccessful HTTP status"),
                                (dict(score=0, numericValue=503), "error of its own (503)"),
                                (dict(displayValue=404), "answered with an error (404)")):
            with self.subTest(audit=audit):
                self.reply = dict(body=answer(lambda r: r["audits"].update({"http-status-code": audit})))
                self.page.locator("#audit").press("Enter")
                self.refused(expected)
        self.reply = dict(body=answer(lambda r: r.update(audits={}, runtimeError={"code": "ERRORED_DOCUMENT_REQUEST",
                                                                                "message": "Status code: 403 secret"})))
        self.page.locator("#audit").press("Enter")
        self.refused("sign-in")
        self.expect("#audit-error").not_to_contain_text("secret")
        self.assertEqual(len(self.outside), 4)
        self.assertTrue(all(request.url.startswith(SERVICE) for request in self.outside))

    def test_each_failure_says_what_to_do_next(self):
        def fail(code, status=400, **headers):
            return dict(status=status, body=json.dumps(dict(status="fail", code=code, message="<b>No</b>")), **headers)

        soon = {"x-rate-limit-reset": str(int(time()) + 3600)}
        self.open()
        for reply, *parts in (
                (fail("ERATE", 429, **soon), "reached its limit", "resets at", "paste"),
                (fail("ERATE", 429), "within a day", "full audit below"),
                (fail("ERATE", 429, **{"x-rate-limit-reset": "soon"}), "within a day"),
                (fail("ECONCURRENCY", 429), "Wait a few seconds"),
                (dict(status=429, body="<h1>Slow down</h1>"), "within a day"),
                (fail("EFATAL", 500), "couldn’t check www.w3.org", "try again", "paste"),
                (dict(status=500, body="<h1>Internal error</h1>"), "isn’t working", "Try again later", "paste"),
                (fail("EBRWSRTIMEOUT", 504), "www.w3.org didn’t finish loading", "paste"),
                (fail("EUNREACHABLE", 424), "www.w3.org didn’t answer", "paste"),
                (fail("EPROXYNEEDED", 403), "automated visits", "paste"),
                (fail("EFORBIDDENURL"), "only open public sites", "full audit below"),
                (fail("EINVALURL"), "doesn’t accept this address"),
                (fail("constructor"), "couldn’t check"),
                ("unreachable", "Couldn’t reach the checking service", "Paste"),
                (dict(status=302, body="", Location="https://elsewhere.invalid/"), "Couldn’t reach the checking service"),
                (dict(body="not json"), "usable report"), (dict(body="null"), "usable report"), (dict(body=""), "usable report"),
                (dict(body='{"status": "success", "data": {"insights": {"lighthouse": []}}}'), "usable report"),
                (dict(body='{"data": {"insights": {"lighthouse": {"toString": 1}}}}'), "usable report")):
            with self.subTest(parts=parts, reply=str(reply)[:80]):
                self.reply = reply
                self.page.locator("#audit").press("Enter")
                self.refused(*parts)
                for hidden in ("microlink", "pagespeed", "google"):
                    self.assertNotIn(hidden, self.page.locator("#audit-error").inner_text().lower())
        # A fault in this page is named as ours. It can quote the report, so the message leaves it out.
        self.reply = dict(body=answer())
        self.page.evaluate("() => { window.contrastOf = () => { throw new TypeError('Penguins'); }; }")
        self.page.locator("#audit").press("Enter")
        self.refused("failed while reading the report (TypeError)", "fault is ours")
        self.expect("#audit-error").not_to_contain_text("Penguins")
        self.assertTrue(all(request.url.startswith((SERVICE, PAGESPEED)) for request in self.outside))

    def test_offline_says_that_pasting_still_works(self):
        self.open()
        self.reply = "unreachable"
        self.page.context.set_offline(True)
        self.page.locator("#audit").press("Enter")
        self.refused("You’re offline", "paste the page’s HTML")

    def test_a_page_that_never_finishes_ends_after_a_minute(self):
        self.reply = None
        self.pagespeed_reply = None
        self.page.clock.install()
        self.ask()
        self.expect("#progress").to_contain_text("Opening www.w3.org in Chrome")
        self.page.clock.fast_forward(31_000)
        self.expect("#progress").to_contain_text("slower than usual")
        self.page.clock.fast_forward(5_000)
        # Microlink timed out at 35 s, so fallback now has its own 35 s budget.
        self.expect("#cancel").to_be_visible()
        self.assertTrue(any(req.url.startswith(PAGESPEED) for req in self.outside))
        self.page.clock.fast_forward(35_000)
        # Neither service answered within its budget.
        self.refused("The checking service didn’t answer in time", "paste")

    def test_slow_microlink_falls_back_to_pagespeed_after_35s(self):
        self.reply = None
        self.pagespeed_reply = dict(body=pagespeed_answer())
        self.page.clock.install()
        self.ask()
        self.page.clock.fast_forward(36_000)
        self.expect("#findings-title").to_be_focused()
        google = [req for req in self.outside if req.url.startswith(PAGESPEED)]
        self.assertEqual(len(google), 1)
        self.assertIn(("strategy", "mobile"), parse_qsl(urlsplit(google[0].url).query))

    def test_a_refusal_keeps_the_last_report_and_the_place_of_the_focus(self):
        self.show()
        found = self.page.locator("#findings").inner_text()
        self.reply = None
        self.page.locator("#source-address").fill("example.com")
        self.page.locator("#audit").press("Enter")
        self.expect("#cancel").to_be_visible()
        self.page.locator("#cancel").focus()
        self.send(self.held.pop(), status=429, body='{"code": "ERATE"}')
        self.expect("#audit-error").to_contain_text("reached its limit")
        self.expect("#audit").to_be_focused()
        self.expect("#stale").to_have_text(f"These findings are still about {ADDRESS}.")
        self.assertEqual(self.page.locator("#findings").inner_text(), found)
        self.expect("#page-preview img").to_have_count(2)

    def test_an_oversized_answer_is_given_up(self):
        self.reply = dict(body=answer(padding="x" * (16 * 1024 * 1024)))
        self.ask()
        self.refused("too large to read here", "full audit below")

    def test_waiting_can_be_cancelled_and_a_late_answer_is_dropped(self):
        self.reply = None
        self.ask()
        self.expect("#audit").to_have_attribute("aria-disabled", "true")
        # Pressing again would use up another of the five.
        self.page.locator("#audit").press("Enter")
        self.page.locator("#source-address").press("Enter")
        self.expect("#audit").to_have_attribute("aria-disabled", "true")
        self.assertEqual(len(self.outside), 1)
        self.page.locator("#cancel").press("Enter")
        self.expect("#progress").to_contain_text("Cancelled")
        self.expect("#audit").to_be_focused()
        self.expect("#audit-error").to_be_empty()
        self.expect("#results").to_be_hidden()

        self.page.wait_for_timeout(500)  # The page moved the focus. A press before this counts as a double press.
        # Another audit replaces the one being waited for, even if its answer still arrives.
        self.page.evaluate("""() => {
            const real = window.fetch;
            window.fetch = (url, {signal, ...options}) => real(url, options);
        }""")
        with self.page.expect_request(SERVICE + "**"):
            self.page.locator("#audit").press("Enter")
        self.page.get_by_role("radio", name="Page HTML").check(force=True)
        self.page.locator("#source-html").fill("<p style='color: #999; background: #fff'>Pasted</p>")
        self.page.locator("#audit").press("Enter")
        self.expect("#findings").to_contain_text("“Pasted”")
        with self.page.expect_response(SERVICE + "**") as late:
            self.send(self.held.pop(), body=answer())
        late.value.body()
        self.page.wait_for_timeout(500)
        self.expect("#findings").to_contain_text("“Pasted”")
        self.expect("#measured").not_to_contain_text("Lighthouse")
        self.expect("#cancel").to_be_hidden()

    def test_another_page_than_the_one_asked_for_is_named(self):
        for final, *parts in (("https://news.example.org/", "www.w3.org sent Chrome to news.example.org"),
                              ("https://www.w3.org/users/sign_in?next=home", "sign-in page at www.w3.org", "paste its HTML"),
                              ("https://www.w3.org/login.php", "sign-in page at www.w3.org"),
                              ("https://login.example.org/start", "sign-in page at login.example.org")):
            with self.subTest(final=final):
                self.show(lambda report: report.update(finalDisplayedUrl=final))
                for part in parts:
                    self.expect("#detour").to_contain_text(part)
                self.expect("#measured").to_contain_text(final.replace("?next=home", "?…"))
        for final in ("https://w3.org/WAI/", "https://www.w3.org/how-to-log-in-safely"):
            self.show(lambda report: report.update(finalDisplayedUrl=final))
            self.expect("#detour").to_contain_text(ADDRESS)
            self.expect("#detour").not_to_contain_text("sign-in page")
            self.expect("#measured").to_contain_text(final)

    def test_unsafe_destinations_do_not_replace_the_requested_page(self):
        self.open()
        for final, expected in (("http://www.w3.org/home?key=secret", "insecure http"),
                                ("https://somebody:secret@www.w3.org/", "public https"),
                                ("https://127.0.0.1/private?key=secret", "public https"),
                                ("file:///secret", "public https")):
            with self.subTest(final=final):
                self.reply = dict(body=answer(lambda r: r.update(finalDisplayedUrl=final)))
                self.page.locator("#audit").press("Enter")
                self.refused(expected)
                self.expect("#audit-error").not_to_contain_text("secret")
        self.assertEqual(len(self.outside), 4)

    def test_changed_query_and_gaps_survive_exports_but_private_values_do_not(self):
        asked = ADDRESS + "?token=secret1"

        def changed(report):
            report.update(requestedUrl=asked, finalDisplayedUrl=ADDRESS + "?token=secret2#secret3",
                          runWarnings=[{"id": "secret4"}])
            report["audits"]["color-contrast"]["score"] = None
            field = report["audits"]["select-name"]["details"]["items"][0]["node"]
            field.update(nodeLabel="secret5", selector="select[value='secret5']", lhId="id?value=secret5")
            report["audits"]["link-text"]["details"]["items"][0]["text"] = ADDRESS + "?token=secret6"

        self.reply = dict(body=answer(changed))
        self.ask(asked)
        self.expect("#findings-title").to_be_focused()
        self.expect("#detour").to_contain_text("query or fragment changed")
        self.expect("#measured").to_contain_text(ADDRESS + "?…")
        self.expect("#results").not_to_contain_text("secret")
        self.assertNotIn("secret", self.page.evaluate("JSON.stringify(history.state)"))
        for kind in ("json", "sarif"):
            with self.page.expect_download() as file:
                self.page.locator(f"#download-{kind}").click()
            content = Path(file.value.path()).read_text(encoding="utf-8")
            self.assertNotIn("secret", content)
            data = json.loads(content)
            scope = (data if kind == "json" else data["runs"][0]["properties"])["lighthouse"]
            self.assertEqual((scope["requested"], scope["final"]), (ADDRESS + "?…", ADDRESS + "?…"))
            self.assertTrue(scope["changed"] and scope["partial"] and scope["warning"])
            self.assertEqual(scope["untested"], ["color-contrast"])
        self.page.reload()
        self.expect("#detour").to_contain_text("query or fragment changed")
        self.expect("#unmeasured").to_contain_text("Lighthouse reported a warning")
        self.assertEqual(len(self.outside), 1)

    def test_what_the_audited_page_wrote_stays_text(self):
        script = "<img src=x onerror=\"document.documentElement.dataset.executed = 'yes'\"><script>alert(1)</script>"

        def hostile(report):
            for audit in report["audits"].values():
                audit.update(title=script, displayValue=script)
            links = report["audits"]["link-name"]["details"]["items"]
            for item, key, words in zip(links, ("__proto__", "constructor", "toString", "valueOf"), (
                    script, "\u202eevil\u2066\n\x07 words", "w" * 100_000, "*[a link](https://evil.invalid)*")):
                item["node"].update(nodeLabel=words, selector="html'],*{color:red}", snippet=script, lhId=key)
            report.update(userAgent="Chrome/9" + script, lighthouseVersion="13.7.0" + script, runWarnings=[script],
                          finalDisplayedUrl="https://www.w3.org/" + quote(script))
        self.show(hostile)
        self.assertIsNone(self.page.locator("html").get_attribute("data-executed"))
        # Only our own markup: links to rules, and pictures in the preview.
        self.assertEqual(self.page.locator("#findings :is(img, script, iframe), #measured *:not(strong)").count(), 0)
        for link in self.page.locator("#findings a").all():
            self.assertRegex(link.get_attribute("href"), r"^views/examples\.html#ehr-[a-z-]+$")
        named = self.page.locator("#findings li", has_text="can’t say what it’s for").locator("bdi")
        shown = named.all_inner_texts()
        self.assertIn("“evil words”", shown)
        self.assertTrue(any(words.startswith("“<img src=x") for words in shown), shown)
        # state-accessible-names is now first (tier0 before tier1), so its row is pre-selected and spelled out.
        self.assertTrue(all(len(words) <= 302 for words in shown), shown)
        shortened = self.page.evaluate("items => items.map(AuditFindings.shorten)", shown)
        self.assertTrue(all(len(words) <= 42 for words in shortened), shortened)

    def test_coming_back_from_a_rule_costs_nothing(self):
        self.show()
        found = self.page.locator("#findings").inner_text()
        # A link within the page is a step in the history too.
        self.page.locator('#results a[href="#full-audit"]').press("Enter")
        self.page.wait_for_url("**/audit.html#full-audit")
        self.page.locator("#findings a").first.press("Enter")
        self.page.wait_for_url("**/views/examples.html*")
        self.page.go_back()
        self.expect("#findings").to_contain_text("No text alternative")
        self.assertEqual(self.page.locator("#findings").inner_text(), found)
        self.expect("#page-preview img").to_have_count(2)
        self.assertEqual(sum(request.url.startswith(SERVICE) for request in self.outside), 1)

    def test_no_private_part_of_an_address_is_shown_or_kept_after_the_check(self):
        self.reply = dict(body=answer(lambda report: report.update(finalDisplayedUrl="https://www.w3.org/visit?token=secret")))
        self.ask("https://www.w3.org/visit?token=secret#secret")
        self.expect("#findings-title").to_be_focused()
        self.expect("#measured").to_contain_text("https://www.w3.org/visit?…")
        self.page.reload()
        self.expect("#findings").to_contain_text("No text alternative")
        self.expect("#source-address").to_have_value("https://www.w3.org/visit")
        self.expect("#progress").to_contain_text("The part after the ? wasn’t saved")
        self.assertNotIn("secret", self.page.evaluate("() => JSON.stringify([history.state, {...sessionStorage}])") + self.page.locator("body").inner_text())
        # A name and password would never be sent, so they aren't kept either.
        self.page.locator("#source-address").fill("https://someone:secret@example.com/")
        self.page.reload()
        self.expect("#findings").to_contain_text("No text alternative")
        self.assertNotIn("secret", self.page.evaluate("() => JSON.stringify({...sessionStorage})"))

    def test_a_check_cut_off_by_a_reload_may_have_counted(self):
        self.reply = None
        self.ask("https://www.w3.org/visit?token=secret")
        self.expect("#cancel").to_be_visible()
        self.page.reload()
        self.expect("#progress").to_contain_text("Your check of https://www.w3.org/visit?… was interrupted.")
        self.expect("#progress").not_to_contain_text("today’s 5")
        self.assertEqual(len(self.outside), 1)
        self.page.reload()
        self.expect("#progress").not_to_contain_text("interrupted")

    def test_all_of_a_long_address_can_be_read_before_it_is_sent(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        usual, long = "https://example.com/visit?" + "a" * 230 + "&token=secret", "https://example.com/visit?" + "a" * 1900 + "&token=secret"
        self.open(usual)
        self.expect("#address-sent").to_have_text(usual)
        self.expect("#address-all").to_be_hidden()
        self.page.locator("#source-address").fill(long)
        self.expect("#address-sent").to_have_text(long[:200] + "…")
        self.expect("#audit").to_be_in_viewport()
        show = self.page.get_by_role("button", name=f"Show all {len(long)} letters")
        show.press("Enter")
        self.expect("#address-sent").to_have_text(long)
        # Nothing cuts it off.
        self.assertEqual(self.page.locator("#address-sent").evaluate("node => node.scrollHeight - node.clientHeight"), 0)
        self.expect("#address-all").to_be_focused()
        self.expect("#address-all").to_have_attribute("aria-expanded", "true")

    def test_the_policy_blocks_other_hosts_and_nothing_the_page_needs(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(ROOT.parent)))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Thread(target=server.serve_forever, daemon=True).start()
        # GitHub Pages serves the site from a folder.
        for url in (AUDIT, f"http://127.0.0.1:{server.server_port}/{ROOT.name}/audit.html"):
            with self.subTest(url=url):
                self.page.goto(url)
                self.page.locator("#sample").press("Enter")
                self.expect("#findings-title").to_be_focused()
                self.expect("#findings").to_contain_text("“Approve”")
                self.page.get_by_role("radio", name="Web address").check(force=True)
                self.page.locator("#source-address").fill(ADDRESS)
                self.page.locator("#audit").press("Enter")
                self.expect("#findings").to_contain_text("No text alternative")
                self.assertGreater(self.page.locator("#page-preview img").first.evaluate("image => image.naturalWidth"), 0)
                self.assertTrue(self.page.evaluate("document.fonts.check('900 20px Roboto')"))
                self.assertEqual(self.errors, [])
                for directive, attempt in (
                        ("connect-src", "fetch('https://elsewhere.invalid/')"),
                        ("connect-src", "fetch('https://api.microlink.io.elsewhere.invalid/')"),
                        ("connect-src", "fetch('https://pagespeedonline.googleapis.com.elsewhere.invalid/')"),
                        ("img-src", "new Image().src = 'https://elsewhere.invalid/x.png'"),
                        ("script-src", "document.body.append(Object.assign(document.createElement('script'), {text: '1'}))")):
                    blocked = self.page.evaluate("""() => new Promise(blocked => {
                        document.addEventListener('securitypolicyviolation', event => blocked(event.effectiveDirective), {once: true});
                        setTimeout(() => blocked('nothing'), 5000);
                        %s;
                    })""" % attempt)
                    self.assertTrue(blocked.startswith(directive), (attempt, blocked))
                self.errors.clear()

    def test_automatic_fallback_succeeds_without_naming_either_service(self):
        def fail(code, status=400):
            return dict(status=status, body=json.dumps(dict(status="fail", code=code, message="No")))

        def nested_screenshot(report):
            captured = report.pop("fullPageScreenshot")
            report["audits"]["full-page-screenshot"] = {"scoreDisplayMode": "informative", "details": captured}

        # Recoverable failures automatically fall back to PageSpeed with a single button press.
        self.open()
        self.pagespeed_reply = dict(body=pagespeed_answer(nested_screenshot))
        for reply in (fail("ERATE", 429), fail("ECONCURRENCY", 429), fail("EBRWSRTIMEOUT", 504),
                      fail("EPROXYNEEDED", 403), fail("EFATAL", 500), "unreachable",
                      dict(body="not json"), dict(body='{"data": {"insights": {"lighthouse": []}}}')):
            with self.subTest(reply=str(reply)[:60]):
                self.outside.clear()
                self.reply = reply
                self.page.locator("#audit").press("Enter")
                self.expect("#findings-title").to_be_focused()
                google = [req for req in self.outside if req.url.startswith(PAGESPEED)]
                self.assertEqual(len(google), 1)
                sent = google[0]
                self.assertEqual(parse_qsl(urlsplit(sent.url).query), [
                    ("url", ADDRESS), ("strategy", "mobile"), ("category", "accessibility"), ("category", "best-practices"),
                    ("category", "seo"), ("category", "performance")])
                self.assertEqual((sent.method, sent.post_data), ("GET", None))
                self.assertFalse({"cookie", "referer", "authorization", "x-api-key"} & sent.all_headers().keys())
                measured = self.page.locator("#measured").inner_text()
                self.assertIn("Lighthouse 13.7.0 report", measured)
                for hidden in ("microlink", "pagespeed", "google"):
                    self.assertNotIn(hidden, measured.lower())
                self.assertEqual(self.page.locator("#page-preview .whole img").get_attribute("src"),
                                 ANSWER["data"]["insights"]["lighthouse"]["fullPageScreenshot"]["screenshot"]["data"])
        # Reload restores the report without calling either service again.
        self.outside.clear()
        self.page.reload()
        self.expect("#measured").to_contain_text("Lighthouse 13.7.0 report")
        self.assertEqual(self.outside, [])

        # Non-fallback errors never contact the second service.
        for address, reply in (("https://127.0.0.1/", dict(body=answer())),
                               (ADDRESS, fail("EFORBIDDENURL")),
                               (ADDRESS, fail("EINVALURL")),
                               (ADDRESS, fail("EUNREACHABLE")),
                               (ADDRESS, fail("EMAXREDIRECTS"))):
            with self.subTest(address=address, reply=str(reply)[:40]):
                self.outside.clear()
                self.reply = reply
                self.page.locator("#source-address").fill(address)
                self.page.locator("#audit").press("Enter")
                self.expect("#audit-error").not_to_be_empty()
                self.assertFalse(any(req.url.startswith(PAGESPEED) for req in self.outside))

        # Offline never contacts the second service.
        self.outside.clear()
        self.page.locator("#source-address").fill(ADDRESS)
        self.reply = "unreachable"
        self.page.context.set_offline(True)
        self.page.locator("#audit").press("Enter")
        self.expect("#audit-error").to_contain_text("You’re offline")
        self.assertFalse(any(req.url.startswith(PAGESPEED) for req in self.outside))
        self.page.context.set_offline(False)

    def test_both_services_failing_returns_a_neutral_error(self):
        self.open()
        self.reply = dict(status=429, body=json.dumps(dict(status="fail", code="ERATE")))
        for ps_reply, *parts in (
                (dict(status=429, body=json.dumps({"error": {"message": "Quota exceeded"}})), "reached its limit", "paste"),
                (dict(status=400, body=json.dumps({"error": {"message": "FAILED_DOCUMENT_REQUEST"}})), "didn’t answer"),
                (dict(status=400, body=json.dumps({"error": {"message": "PROTOCOL_TIMEOUT"}})), "didn’t finish loading"),
                (dict(status=400, body=json.dumps({"error": {"message": "Status code: 403"}})), "sign-in"),
                (dict(status=400, body=json.dumps({"error": {"message": "Secret detail"}})), "reached its limit"),
                ("unreachable", "reached its limit", "paste")):
            with self.subTest(parts=parts, ps_reply=str(ps_reply)[:60]):
                self.pagespeed_reply = ps_reply
                self.page.locator("#audit").press("Enter")
                self.refused(*parts)
                text = self.page.locator("#audit-error").inner_text().lower()
                self.assertNotIn("secret detail", text)
                for hidden in ("microlink", "pagespeed", "google"):
                    self.assertNotIn(hidden, text)

        # Timeout while waiting on the fallback service (35 s budget).
        self.pagespeed_reply = None
        self.page.clock.install()
        self.page.locator("#audit").press("Enter")
        self.expect("#progress").to_contain_text("Opening www.w3.org in Chrome")
        self.page.clock.fast_forward(36_000)
        self.refused("The checking service didn’t answer in time", "paste")

    def test_cancelling_during_fallback_drops_the_late_answer(self):
        self.open()
        self.reply = dict(status=429, body=json.dumps(dict(status="fail", code="ERATE")))
        self.pagespeed_reply = None
        self.page.evaluate("""() => {
            const real = window.fetch;
            window.fetch = (url, {signal, ...options}) => real(url, options);
        }""")
        with self.page.expect_request(PAGESPEED + "**"):
            self.page.locator("#audit").press("Enter")
        self.expect("#cancel").to_be_visible()
        self.page.locator("#cancel").press("Enter")
        self.expect("#progress").to_have_text("Cancelled.")
        with self.page.expect_response(PAGESPEED + "**") as late:
            self.send(self.held.pop(), body=pagespeed_answer())
        late.value.body()
        self.page.wait_for_timeout(500)
        self.expect("#results").to_be_hidden()
        self.expect("#cancel").to_be_hidden()

    def test_no_field_holding_the_page_is_spell_checked(self):
        # A cloud spell checker would send the words away.
        self.page.goto(AUDIT)
        self.page.locator("#sample").press("Enter")
        self.expect("#findings-title").to_be_focused()
        fields = self.page.locator("textarea, input:not([type=radio], [type=file])")
        self.assertEqual(fields.count(), 2)
        self.assertEqual(fields.evaluate_all("fields => fields.filter(field => field.spellcheck).map(field => field.id)"), [])


if __name__ == "__main__":
    unittest.main()
