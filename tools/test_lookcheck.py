import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from primitives import load_yaml
import cli_ops
import lookcheck
import policy
import test_browser


SOURCE = Path(__file__).with_name("lookcheck.js")
GRAPH = SOURCE.parents[1] / "graph"
LOOKS = ("glass", "monochrome", "dark", "soft", "minimal", "flat", "grid", "dense")
CSP = ("sandbox allow-same-origin; default-src 'none'; base-uri 'none'; form-action 'none'; "
       "style-src 'unsafe-inline'")
UNSURE = "can’t tell"
BASE = "<style>body{margin:0;font:16px Arial;background:#fff;color:#111} %s</style>"
LINES = "<p>Ordinary words that scroll with the page.</p>" * 60


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright 1.56.0 and Chrome for browser checks")
class LookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wait, browser = test_browser.shared_chrome()
        # As `check` does: no network, no page scripts, and an isolated world for ours.
        cls.context = cls.wait(browser.new_context(offline=True, java_script_enabled=False, service_workers="block",
                                                   viewport={"width": 1280, "height": 800}))
        cls.addClassCleanup(lambda: cls.wait(cls.context.close()))
        cls.wait(cls.context.route("**/*", cls.serve))
        cls.page = cls.wait(cls.context.new_page())
        cls.page.set_default_timeout(120000)
        cls.send = cls.wait(cls.context.new_cdp_session(cls.page)).send
        cls.state = None
        cls.source = "\n".join(path.read_text(encoding="utf-8") for path in
                               (SOURCE.with_name("colour.js"), SOURCE.with_name("pagecheck.js"), SOURCE))
        cls.rules = {rule["id"] for rule in load_yaml(GRAPH / "rules.yaml")}

    @classmethod
    async def serve(cls, route):
        if route.request.resource_type == "document":
            await route.fulfill(body=cls.html, content_type="text/html; charset=utf-8", headers={"Content-Security-Policy": CSP})
        else:
            await route.abort()

    def evaluate(self, expression):
        result = self.wait(self.send("Runtime.evaluate", dict(expression=expression, contextId=self.world, returnByValue=True,
                                                              timeout=20000)))
        self.assertNotIn("exceptionDetails", result, result.get("exceptionDetails"))
        return result["result"].get("value")

    def sample(self, html, css="", *, scheme="light", size=(1280, 800), base=BASE):
        type(self).html = "<!doctype html><html lang=en><title>Sample</title>" + (base % css if base else "") + html
        if self.state != (size, scheme):
            self.wait(self.page.set_viewport_size(dict(zip(("width", "height"), size))))
            self.wait(self.page.emulate_media(color_scheme=scheme))
            type(self).state = size, scheme
        self.wait(self.page.goto("https://designverify.invalid/"))
        frame = self.wait(self.send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
        type(self).world = self.wait(self.send("Page.createIsolatedWorld", {"frameId": frame}))["executionContextId"]
        self.evaluate(self.source + ";0")
        return self.evaluate("sampleLook(globalThis)") | dict(unstyled=False)

    def judge(self, facts, *claims, **options):
        report = self.evaluate(f"judgeLook({json.dumps(facts)}, {json.dumps(dict(claims=claims, **options))})")
        # Python has to reach every answer that these tests get from the engine.
        if not options.keys() & {"grid", "behind"}:
            self.assertTrue(lookcheck.agrees(facts, report))
        self.assertLessEqual({row["rule"] for row in report["findings"]}, self.rules)
        report["fits"] = {row["look"]: row["fits"] for row in report["looks"]}
        report["by"] = {row["look"]: row for row in report["looks"]}
        return report

    def look(self, html, *claims, css="", options=None, **sample):
        return self.judge(self.sample(html, css, **sample), *claims, **options or {})

    def found(self, report, rule):
        return [(row["status"], row["observed"]) for row in report["findings"] if row["rule"] == rule]

    # ------------------------------------------------------------------ glass
    def bar(self, style, text="Next train 09:12"):
        return f'<nav style="position:fixed;inset:0 0 auto;height:48px;{style}"><b style="font-weight:400">{text}</b></nav>' + LINES

    def test_glass_text_must_pass_over_black_and_over_white(self):
        for style, passes in (("background:color(srgb 1 1 1/.456);color:#000", True),
                              ("background:color(srgb 1 1 1/.455);color:#000", False),
                              ("background:color(srgb 0 0 0/.535);color:#fff", True),
                              ("background:color(srgb 0 0 0/.534);color:#fff", False),
                              # Chrome paints rgba() opacity in 255ths, so 45.6% is really 45.5%.
                              ("background:rgba(255,255,255,.456);color:#000", False),
                              ("background:rgba(255,255,255,.46);color:#000", True),
                              ("background:rgb(11 21 38/.75);color:#fff;backdrop-filter:blur(4px)", True),
                              ("background:rgba(255,255,255,.2);color:#fff;backdrop-filter:blur(4px)", False),
                              # Large text needs 3:1.
                              ("background:rgba(255,255,255,.4);color:#000;font-size:24px", True),
                              # The filter darkens what is behind before the tint goes on.
                              ("background:rgba(0,0,0,.4);color:#fff;backdrop-filter:brightness(.5)", True),
                              ("background:rgba(0,0,0,.4);color:#fff;backdrop-filter:blur(9px) saturate(1.8)", False),
                              ("background:rgba(0,0,0,.4);color:#fff;backdrop-filter:brightness(.6) saturate(1.8)", True),
                              # Black and white pass here, but the filter makes a strong green lighter than white.
                              ("background:rgba(0,0,0,.1);color:#fff;backdrop-filter:brightness(.5)", True),
                              ("background:rgba(0,0,0,.1);color:#fff;backdrop-filter:brightness(.5) saturate(5)", False),
                              # See-through text passes over black and white, and fails over a strong blue.
                              ("background:rgba(255,255,255,.5);color:rgba(0,0,0,.9)", True),
                              ("background:rgba(0,0,0,.6);color:rgba(255,255,255,.3)", False)):
            with self.subTest(style=style):
                report = self.look(self.bar(style))
                self.assertEqual(report["fits"]["glass"], "yes")
                self.assertEqual([status for status, _ in self.found(report, "color-glass-backdrops")],
                                 [] if passes else ["FAIL"])

    def test_glass_ratios_match_the_policy_arithmetic(self):
        facts = self.sample(self.bar("background:rgba(255,255,255,.4);color:#222"))
        read, = facts["reads"]
        red, green, blue, alpha = read["on"]["part"]
        ink = policy.luminance(read["ink"])
        ratios = [policy.luminance_ratio(ink, policy.luminance([min(255, c + (1 - alpha) * back) for c in (red, green, blue)]))
                  for back in (0, 255)]
        finding, = self.judge(facts)["findings"]
        self.assertAlmostEqual(finding["ratio"], min(ratios), places=3)
        self.assertEqual((finding["limit"], finding["basis"]), (policy.LIMITS["text_ratio"], "WCAG 1.4.3"))
        # The advice has to work: repeat with the opacity it asks for.
        needed = finding["needed_opacity"]
        self.assertEqual(self.found(self.look(self.bar(f"background:rgba(255,255,255,{needed});color:#222")),
                                    "color-glass-backdrops"), [])

    def test_a_layer_that_hides_nearly_all_behind_it_is_not_named_glass(self):
        for opacity, clear in ((.96, False), (.92, False), (.9, True), (.7, True)):
            with self.subTest(opacity=opacity):
                row = self.look(self.bar(f"background:rgba(255,255,255,{opacity})"))["by"]["glass"]
                # It still is see-through, for a design that claims so.
                self.assertEqual((row["fits"], row["clear"]), ("yes", clear))

    def test_ink_between_the_two_results_is_hidden_by_some_background(self):
        # #777 is at least 4.4:1 from both ends of clear glass, yet a mid grey behind hides it.
        status, observed = self.found(self.look(self.bar("backdrop-filter:blur(8px);color:#777;font-size:30px")),
                                      "color-glass-backdrops")[0]
        self.assertEqual(status, "FAIL")
        self.assertIn("hide", observed)

    def test_only_what_can_change_behind_a_layer_makes_it_glass(self):
        card = '<div style="width:300px;padding:20px;background:rgba(0,0,0,.7);color:#fff">Card words</div>'
        glass = {
            "a bar that stays": self.bar("background:rgba(0,0,0,.7);color:#fff"),
            "a sticky bar": '<div style="position:sticky;top:0;background:rgba(0,0,0,.7);color:#fff">Bar</div>' + LINES,
            "a picture beside it in the source": '<div style="position:relative"><img src=x width=800 height=300 '
                                                 f'style="position:absolute"><div style="position:relative">{card}</div></div>',
            "a picture as background": f'<div style="background:url(x.jpg);padding:40px;height:300px">{card}</div>',
            "a gradient": f'<div style="background:linear-gradient(#123,#456);padding:40px">{card}</div>',
            "a list that scrolls below it": '<div style="position:relative"><div style="position:absolute;top:0;z-index:1;'
                                            'background:rgba(0,0,0,.7);color:#fff">Bar</div>'
                                            f'<main style="height:300px;overflow:auto">{LINES}</main></div>',
            "a dialog": LINES + '<dialog open style="position:fixed;top:90px;background:rgba(0,0,0,.7);color:#fff">Sure?</dialog>',
            "a generated layer": '<div class=g><p>Words</p></div>' + LINES,
            "opacity on the whole bar": self.bar("background:#000;color:#fff;opacity:.9"),
        }
        css = ".g{position:sticky;top:0;isolation:isolate;color:#fff}.g::before{content:'';position:absolute;inset:0;" \
              "z-index:-1;background:rgba(0,0,0,.7)}"
        for name, html in glass.items():
            with self.subTest(name):
                self.assertEqual(self.look(html, css=css)["fits"]["glass"], "yes")
        for name, html in {
            "a flat page": card,
            "its own scrolling list": f'<main style="height:300px;overflow:auto">{card}{LINES}</main>',
            "an opaque panel on glass": self.bar("background:rgba(0,0,0,.3)", '<span style="background:#fff">Panel</span>'),
            "a bar without a fill": self.bar("color:#000"),
            "a tint on a solid bar": self.bar("background:#fff", '<span style="background:rgba(0,0,0,.1)">Tag</span>'),
            "text on a picture": '<div style="background:url(x.jpg);height:300px">Words</div>',
            "an empty layer": '<div style="position:fixed;inset:0 0 auto;height:9px;background:rgba(0,0,0,.2)"></div>' + LINES,
        }.items():
            with self.subTest(name):
                self.assertEqual(self.look(html)["fits"]["glass"], "no")
        # A blur over flat colour hints that something else is meant to pass.
        self.assertEqual(self.look('<div style="background:rgba(0,0,0,.7);backdrop-filter:blur(8px);color:#fff">Bar</div>')
                         ["fits"]["glass"], UNSURE)

    def test_a_still_gradient_is_tested_against_its_own_colours_only(self):
        page = '<div style="background:linear-gradient(135deg,%s);padding:40px"><p style="background:rgba(255,255,255,.1);' \
               'color:#fff">Words</p></div>'
        self.assertEqual(self.look(page % "#1e3a8a,#5b21b6")["findings"], [])
        (status, observed), = self.found(self.look(page % "#1e3a8a,#fde68a"), "color-glass-backdrops")
        self.assertEqual(status, "FAIL")
        self.assertIn("#fde68a", observed)

    def test_icons_and_empty_fields_on_glass_need_three_to_one(self):
        page = self.bar("background:rgba(255,255,255,.5)", '<svg width=24 height=24><path d="M0 0h24v24H0z" fill="%s"/></svg>'
                        '<input style="background:none;border:2px solid %s">')
        self.assertEqual(self.look(page % ("#000", "#000"))["findings"], [])
        found = self.found(self.look(page % ("#888", "#bbb")), "color-glass-backdrops")
        self.assertEqual([observed.split()[0] for _, observed in found], ["icon", "field"])

    def test_glass_contrast_distinguishes_native_inactivity_from_unverified_hints(self):
        html = self.bar("background:rgba(255,255,255,.5);color:white",
                        '<button disabled>Inactive</button><button aria-disabled="true">Pending</button>'
                        '<span aria-hidden="true">Decoration?</span><button>Active</button>')
        report = self.look(html, "glass", css="button {appearance:none;color:white;background:none;border:0;font:inherit}")
        rows = [r for r in report["findings"] if r["rule"] == "color-glass-backdrops" and r["observed"].startswith("text on glass")]
        self.assertCountEqual([(r.get("review"), r["status"], r["disposition"]) for r in rows],
                              [("aria-disabled", "REVIEW", "unresolved"), ("decoration", "REVIEW", "unresolved"),
                               (None, "FAIL", "violation")])
        self.assertTrue(all(":nth-child(1) > :nth-child(1) [childNodes" not in r["where"] for r in rows))
        self.assertTrue(all(r["disposition_reason"].strip() for r in rows))

    def test_glass_distinguishes_shared_and_inactive_labels_from_decorative_ink(self):
        html = self.bar("background:rgba(255,255,255,.5);color:white",
                        '<button aria-hidden=true>Pay now</button>'
                        '<label for=old>Old card <a href="/help">Learn why</a></label>'
                        '<input disabled id=old aria-labelledby=shared>'
                        '<span id=shared aria-hidden=true>Amount</span><input aria-labelledby=shared>'
                        '<button aria-label=Next><span aria-hidden=true>&gt;</span></button>')
        facts = self.sample(html, "a,button {appearance:none;color:inherit;background:none;border:0;font:inherit}"
                                  "button[aria-label] {border:2px solid black}")
        self.assertCountEqual([(r["kind"], r.get("review"), r["n"]) for r in facts["reads"]],
                              [("text", None, 3), ("text", "inactive", 1), ("icon", "decoration", 1)])
        rows = [r for r in self.judge(facts, "glass")["findings"] if r["rule"] == "color-glass-backdrops"]
        self.assertCountEqual([(r.get("review"), r["status"]) for r in rows if r["observed"].startswith(("text", "icon"))],
                              [(None, "FAIL"), ("inactive", "REVIEW"), ("decoration", "REVIEW")])
        self.assertTrue(any(r["status"] == "FAIL" and r["observed"].startswith("button on glass") for r in rows))

    def test_known_backgrounds_can_narrow_the_glass_test(self):
        facts = self.sample(self.bar("background:rgba(0,0,0,.3);color:#fff"))
        self.assertEqual(len(self.found(self.judge(facts), "color-glass-backdrops")), 1)
        dim = dict(lo=[0, 0, 0], hi=[90, 90, 90])
        self.assertEqual(self.found(self.judge(facts, behind=dim), "color-glass-backdrops"), [])

    def test_glass_that_ignores_a_request_for_less_transparency_is_found(self):
        html = self.bar("background:rgba(0,0,0,.8);color:#fff")
        calm = "@media (prefers-reduced-transparency:reduce){nav{background:#000!important}}"
        for css, count in ((calm, 0), ("", 1)):
            with self.subTest(css=css):
                facts = self.sample(html, css)
                self.assertTrue(any("less transparency" in text for text in self.judge(facts)["by"]["glass"]["missing"]))
                self.wait(self.send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-transparency", "value": "reduce"}]}))
                try:
                    asked = self.evaluate("sampleLook(globalThis)")
                finally:
                    self.wait(self.send("Emulation.setEmulatedMedia", {"features": []}))
                report = self.judge(facts, asked={"less transparency": asked})
                self.assertEqual(len(self.found(report, "depth-glass-solid")), count)

    # ------------------------------------------------------------- monochrome
    def test_one_hue_allows_a_tenth_of_a_percent_of_other_colours(self):
        page = '<h1 style="background:#2563eb;color:#fff">Blue</h1><p style="color:#1d4ed8">Words</p>%s'
        block = '<i style="display:block;width:%dpx;height:20px;background:#dc2626"></i>'
        # 0.1% of 1280 × 800 px is 1,024 px.
        for extra, fits in (("", "yes"), (block % 48, "yes"), (block % 56, "no"),
                            ('<p style="color:#dc2626">Required</p>', "yes"),
                            ('<h2 style="color:#dc2626;font-size:60px">Everything must go</h2>', "no"),
                            (f'<div role=alert>{block % 400}</div>', "yes"),
                            ('<img src=x width=500 height=300>', "yes"),
                            # A filled child must not hide the border around it.
                            ('<div style="border:5px solid #dc2626"><p style="margin:0;background:#fff">Words</p></div>', "no"),
                            ('<h2 style="font-size:90px;color:transparent;-webkit-background-clip:text;'
                             'background-image:linear-gradient(90deg,#2563eb,#db2777)">Words</h2>', "no"),
                            # Emoji ignore the text colour.
                            ('<p style="font-size:40px">\U0001F680 Launch</p>', UNSURE), ("<p>\u2713 Done</p>", "yes"),
                            ('<p style="background:linear-gradient(90deg,#2563eb,#db2777)">Words</p>', "no"),
                            ('<div style="mix-blend-mode:multiply;background:#fcc;height:90px">Words</div>', UNSURE)):
            with self.subTest(extra=extra):
                report = self.look(page % extra)
                self.assertEqual(report["fits"]["monochrome"], fits)
        row = self.look(page % (block % 56), "monochrome")["by"]["monochrome"]
        self.assertEqual([entry["where"] for entry in row["breaks"]], ["html > :nth-child(2) > :nth-child(3)"])
        for extra, says in (("", "The page is one hue."),
                            (block % 4, "The page is one hue, with less than 0.01% in other colours."),
                            (block % 24, "The page is one hue, with 0.047% in other colours.")):
            self.assertEqual(self.look(page % extra)["by"]["monochrome"]["says"], says)
        # Error colours don't decide the label, but they are named.
        row = self.look(page % f'<div role=alert>{block % 400}</div>')["by"]["monochrome"]
        self.assertIn("marks errors or status", row["says"])
        self.assertIn("#dc2626", row["breaks"][0]["observed"])

    def test_a_large_pale_fill_has_a_hue_and_grey_text_has_none(self):
        body = "<h1>Our clinic</h1><p>We are open from Monday to Friday.</p>"
        says = lambda html, css="": (row := self.look(html, css=css)["by"]["monochrome"])["fits"] + ": " + row["says"]
        # Greys and the palest tints of Tailwind, Open Color, Material, Carbon and Radix part at a chroma of about 0.01.
        for fill, hue in (("#e9f3ff", True), ("#fdf6ec", True), ("#fff0f0", True), ("#f0f9ff", True), ("#f1f5f9", False), ("#d1d5db", False), ("#f3f2f1", False)):
            with self.subTest(fill=fill):
                self.assertEqual(says(body, f"body{{background:{fill}}}"), f"yes: The page is {'one hue' if hue else 'grey, black and white'}.")
        half = '<div style="height:300px;background:%s"></div>'
        self.assertRegex(says(body + half % "#e9f3ff" + half % "#fff3ee"), "^no: .* falls outside one range of hue")
        # Two tints that nobody can tell apart are one, and a pale page with one strong colour has that colour.
        self.assertEqual(says(body + half % "#e6f0ee" + half % "#eceee6"), "yes: The page is one hue.")
        row = self.look(body + half % "#e9f3ff" + '<button style="background:#ea580c;color:#fff;border:0;padding:12px">Book</button>')["by"]["monochrome"]
        self.assertRegex(row["says"], "^The page is one hue, apart from faintly tinted fills on 3[0-9]%.$")
        self.assertEqual((row["fits"], row["clear"]), ("yes", False))
        # What a palette calls grey stays grey in text, beside any other colour.
        self.assertEqual(says(body, "p{color:#5b696b}"), "yes: The page is grey, black and white.")
        self.assertEqual(says(body + '<button style="background:#ea580c;color:#fff;border:0;padding:12px">Book</button>', "p{color:#71717a}"),
                         "yes: The page is one hue.")
        # Many small cards add up. A single one is too small to give the page a hue, but it is mentioned.
        card = '<i style="display:inline-block;width:40px;height:%dpx;margin:4px;background:#e9f3ff"></i>'
        self.assertEqual(says(body + card % 20 * 40), "yes: The page is one hue.")
        self.assertRegex(says(body + card % 40), "^yes: The page is grey, black and white, with 0.1[0-9]% in faint tints.$")

    def test_pictures_are_left_out_aloud_and_drawings_are_read(self):
        says = lambda html, *claims: (row := self.look(html, *claims)["by"]["monochrome"])["fits"] + ": " + row["says"]
        for picture in "<img src=x.jpg width=500 height=300>", "<img src=x.jpg>", '<div style="height:200px;background:url(x.jpg)"></div>':
            self.assertEqual(says("<p>Words</p>" + picture), "yes: Apart from its pictures, the page is grey, black and white.")
        # Two orange mugs, one of them a copy, with a gradient for their glaze.
        mugs = """<svg width=112 height=84 viewBox="0 0 112 84"><defs><linearGradient id=glaze><stop stop-color="#ca603a"/><stop offset=1 stop-color="#923921"/>
            </linearGradient><g id=mug><rect width=50 height=60 fill="url(#glaze)"/><path d="M5 55h40v5H5z" fill="%s"/></g></defs><use href="#mug"/><use href="#mug" x=56 /></svg>"""
        self.assertRegex(says(mugs % "#cb915f"), "^yes: The page is one hue.$")
        blue = '<h1 style="background:#2563eb;color:#fff">Blue</h1>'
        self.assertRegex(says(blue + mugs % "#cb915f"), "^no: ")
        # Nor does a label over its middle hide the whole drawing, or a bar over one side of a ring the ring.
        label = '<div style="position:relative;width:200px;height:120px"><svg width=200 height=120><rect width=200 height=120 fill="#16a34a"/></svg>' \
                '<b style="position:absolute;inset:40px;background:#fff">Exit</b></div>'
        self.assertRegex(says(blue + label), "^no: ")
        ring = '<p style="margin:20px;height:40px;background:#fff;box-shadow:0 0 0 4px #dc2626">Express</p><p style="position:relative;margin:-20px 0 0;height:40px;background:#fff">Total</p>'
        self.assertRegex(says(blue + ring), "^no: ")
        self.assertRegex(says(blue + '<p style="margin:20px;height:40px;outline:3px dashed #dc2626">Seat 4B</p>'), "^no: ")
        # A copy takes its colour from where it stands, unless the original has one.
        icon = '<svg hidden><symbol id=dot><path d="M0 0h80v80H0z"%s/></symbol></svg>' + blue + '<svg width=90 height=90 style="fill:%s;color:%s"><use href="#dot"/></svg>'
        for paint, fill, color, fits in (("", "#dc2626", "#000", "no"), ("", "#2563eb", "#dc2626", "yes"), (' fill="currentColor"', "#000", "#dc2626", "no"), (' fill="#dc2626"', "#000", "#000", "no")):
            with self.subTest(paint=paint, fill=fill):
                self.assertEqual(says(icon % (paint, fill, color))[:len(fits)], fits)
        # Two pale halves are two hues in a drawing as well, and a stroke is as large as it is shown.
        self.assertRegex(says('<svg width=900 height=400><path d="M0 0h450v400H0z" fill="#f3f4eb"/><path d="M450 0h450v400H450z" fill="#e9f3ff"/></svg>'), "^no: ")
        for stroke, px in (('d="M1 5H9" stroke-width="1"', 240 * 30), ('d="M1 5H9" stroke-width="1" stroke-dasharray="3 1"', 180 * 30),
                           ('d="M1 1L9 9" stroke-width="20" vector-effect="non-scaling-stroke"', 339.4 * 20)):
            with self.subTest(stroke=stroke):
                numbers = self.look(f'<p>Words</p><svg viewBox="0 0 10 10" width=300 height=300><path {stroke} stroke="#dc2626"/></svg>')["by"]["monochrome"]["numbers"]
                share = next(row["value"] for row in numbers if row["name"] == "coloured share")
                self.assertAlmostEqual(share, px / (1280 * 800), delta=.0001)
        # Nobody has seen what a pattern paints, so it can't meet the claim.
        report = self.look('<p>Words</p><svg width=200 height=200><rect width=200 height=200 fill="url(#none)"/></svg>', "monochrome")
        self.assertEqual([(row["status"], row["rule"]) for row in report["findings"]], [("UNKNOWN", "color-one-hue")])
        self.assertIn("drawing at html > :nth-child(2) > :nth-child(2)", report["findings"][0]["next"])

    def test_the_edges_of_smoothed_text_have_a_hue_of_their_own(self):
        # Teal and slate lie 27° apart. On white, the edges of teal letters look greener than their middle.
        page = '<h1 style="font-size:24px;color:%s">Medication round for today</h1>' + '<p style="color:#4e5c70">Lisinopril 20 mg, once daily</p>' * 9
        for ink, fits in (("#005a78", "no"), ("#1e4f8f", "yes")):
            with self.subTest(ink=ink):
                self.assertEqual(self.look(page % ink)["fits"]["monochrome"], fits)
        finding, = self.look(page % "#005a78", "monochrome")["findings"]
        self.assertIn("html > :nth-child(2) > :nth-child(1)", [finding["where"], *finding.get("places", [])])

    def test_a_broken_claim_names_every_element(self):
        block = '<i style="display:block;height:40px;background:%s"></i>'
        finding, = self.look('<h1 style="background:#2563eb;color:#fff">Blue</h1>' + block % "#16a34a" + block % "#dc2626", "monochrome")["findings"]
        self.assertEqual(finding["places"], [f"html > :nth-child(2) > :nth-child({n})" for n in (2, 3)])

    def test_grey_pages_and_filtered_pages_are_one_hue(self):
        self.assertIn("grey", self.look("<h1>Grey</h1><p style='color:#555'>Words</p>")["by"]["monochrome"]["says"])
        page = '<div style="background:red;height:300px">Words</div>'
        self.assertEqual(self.look(page + '<div style="background:blue">Words</div>')["fits"]["monochrome"], "no")
        report = self.look(page + '<div style="background:blue">Words</div>', css="body{filter:grayscale(1)}")
        self.assertEqual(report["fits"]["monochrome"], "yes")

    def test_modern_colour_syntax_is_read_as_chrome_paints_it(self):
        ramp = '<div style="background:oklch(%s);height:300px">Words</div>'
        self.assertEqual(self.look(ramp % ".6 .15 150" + ramp % ".9 .07 165")["fits"]["monochrome"], "yes")
        self.assertEqual(self.look(ramp % ".6 .15 150" + ramp % ".9 .07 250")["fits"]["monochrome"], "no")

    def test_solid_buttons_and_disabled_twins_are_reviewed_on_a_grey_page(self):
        solid = '<p><button style="background:#000;color:#fff;border:0;padding:12px">%s</button></p>'
        rows = lambda *names: self.found(self.look("".join(solid % name for name in names)), "state-primary-actions")
        self.assertEqual(rows("Add to bag", "Find a store"), [])
        self.assertEqual([status for status, _ in rows("Add to bag", "Find a store", "Join")], ["REVIEW"])
        # The same words on every card are one choice.
        self.assertEqual(rows(*["Add to bag"] * 9), [])
        send = '<input type=submit value="%s" style="background:#000;color:#fff;border:0">'
        for names, count in ((["Send"] * 3, 0), (["Send", "Save", "Print"], 1)):
            with self.subTest(names=names):
                report = self.look("".join(send % name for name in names))
                self.assertEqual(len(self.found(report, "state-primary-actions")), count)
        twin = '<button style="color:%s;border:1px solid #aaa;background:#fff">Cancel</button>' \
               '<button disabled style="color:#767676;border:1px solid #aaa;background:#fff">Change</button>'
        self.assertEqual(len(self.found(self.look(twin % "#767676"), "state-quiet-disabled")), 1)
        self.assertEqual(self.found(self.look(twin % "#111"), "state-quiet-disabled"), [])

    def test_a_chart_in_tones_alone_is_reviewed(self):
        chart = '<svg width=400 height=200 fill=none stroke-width=3><path d="M0 9L90 60" stroke="#222"/>' \
                '<path d="M0 60L90 9" stroke="#777"%s/><text x=9 y=99>Mon</text><text x=60 y=99>Tue</text></svg>'
        self.assertEqual([s for s, _ in self.found(self.look(chart % ""), "color-tone-series")], ["REVIEW"])
        self.assertEqual(self.found(self.look(chart % ' stroke-dasharray="4 4"'), "color-tone-series"), [])

    # ------------------------------------------------------------------- dark
    DARK = "html{color-scheme:dark}body{background:#121212;color:#e6e6e6}"

    def test_dark_needs_half_the_area_and_half_the_letters(self):
        band = '<div style="background:#111;color:#fff;height:%dpx">%s</div>'
        for name, html, fits in (
                ("both", band % (404, "word " * 30) + "<p>word</p>", "yes"),
                ("48% of the area", band % (384, "word " * 30) + "<p>word</p>", "no"),
                ("a third of the letters", band % (600, "word " * 10) + "<p>" + "word " * 20 + "</p>", "no"),
                ("no letters", band % (600, ""), UNSURE),
                ("most letters over a picture", band % (600, "word") + f'<p style="background:url(x)">{"word " * 9}</p>', UNSURE)):
            with self.subTest(name):
                self.assertEqual(self.look(html)["fits"]["dark"], fits)
        # People call a strong red or blue page red or blue.
        for colour, clear in (("#b3261e", False), ("#1e40af", False), ("#5c1a1a", True), ("#0f172a", True), ("#444", True)):
            with self.subTest(colour=colour):
                self.assertEqual(self.look(band % (800, "word " * 30) , css=f"div{{background:{colour}!important}}")["by"]["dark"]["clear"], clear)
        # #757575 is the lightest grey on which white text beats black text.
        page = '<div style="background:%s;color:#fff;height:800px">Words</div>'
        self.assertEqual([self.look(page % grey)["fits"]["dark"] for grey in ("#757575", "#767676")], ["yes", "no"])

    def test_dark_menus_need_a_fill_or_border_not_a_shadow(self):
        menu = '<div role=menu style="position:absolute;top:90px;left:90px;width:200px;%s"><a role=menuitem href=x>Move</a></div>'
        for style, statuses in (("background:#121212;box-shadow:0 8px 24px rgba(0,0,0,.5)", ["FAIL"]),
                                ("background:#181818;box-shadow:0 8px 24px #000", ["FAIL"]),
                                ("background:#1e1e1e;box-shadow:0 8px 24px #000", []),
                                ("background:#121212;border:1px solid #666", []),
                                ("background:#121212;border:1px solid #171717", ["FAIL"])):
            with self.subTest(style=style):
                report = self.look(LINES + menu % style, css=self.DARK)
                self.assertEqual([status for status, _ in self.found(report, "depth-dark-edges")], statuses)
        # Not marked up as a menu, so a person has to say what it is.
        panel = '<div style="position:absolute;top:90px;width:200px;background:#121212;box-shadow:0 8px 24px #000">Move</div>'
        self.assertEqual([s for s, _ in self.found(self.look(LINES + panel, css=self.DARK), "depth-dark-edges")], ["REVIEW"])
        # Dimming the page doesn't give a dialog an edge.
        page = "html{color-scheme:dark}body{background:#2a2a2a;color:#e6e6e6}"
        dialog = '<div role=dialog style="width:300px;margin:90px auto;background:%s">Sure?</div>'
        veil = '<div style="position:fixed;inset:0;background:rgba(0,0,0,.6)">%s</div>'
        for name, html, statuses in (("around it", veil % (dialog % "#2a2a2a"), ["FAIL"]),
                                     ("a lighter fill", veil % (dialog % "#3a3a3a"), []),
                                     ("before it", veil % "" + '<div style="position:fixed;inset:0">'
                                      + dialog % "#2a2a2a" + "</div>", ["FAIL"])):
            with self.subTest(name):
                self.assertEqual([s for s, _ in self.found(self.look(LINES + html, css=page), "depth-dark-edges")], statuses)

    def test_a_dark_page_declares_it_and_has_no_light_areas(self):
        rows = lambda html, css: self.found(self.look(LINES + html, css=css), "color-dark-paint")
        self.assertEqual(rows("", self.DARK), [])
        self.assertEqual([status for status, _ in rows("", self.DARK.replace("html{color-scheme:dark}", ""))], ["FAIL"])
        sheet = '<div style="position:absolute;top:0;right:0;width:%dpx;height:100px;background:#fff;color:#111">Preview</div>'
        # 1% of the view is 10,240 px.
        self.assertEqual(rows(sheet % 100, self.DARK), [])
        self.assertEqual([status for status, _ in rows(sheet % 106, self.DARK)], ["REVIEW"])
        self.assertEqual(self.look("<p>Words</p>", css="html{color-scheme:dark}body{background:none;color:CanvasText}")
                         ["fits"]["dark"], "yes")

    def test_a_reversed_barcode_is_reviewed(self):
        bars = "".join(f"M{4 * i} 0h2v60h-2z" for i in range(30))
        code = '<div style="background:%s;padding:20px;width:120px"><svg width=120 height=60><path fill="%s" d="' + bars + '"/></svg></div>'
        self.assertEqual(len(self.found(self.look(LINES + code % ("#121212", "#fff"), css=self.DARK), "color-barcode-polarity")), 1)
        self.assertEqual(self.found(self.look(LINES + code % ("#fff", "#000"), css=self.DARK), "color-barcode-polarity"), [])

    # ------------------------------------------------------------------- soft
    RAISED = "background:#e0e0e0;border:0;box-shadow:20px 20px 60px #bebebe,-20px -20px 60px #fff"
    SUNK = "background:#e0e0e0;border:0;box-shadow:inset 6px 6px 12px #bebebe,inset -6px -6px 12px #fff"

    def test_soft_means_most_cards_and_buttons_have_only_a_light_and_a_dark_shadow(self):
        card = '<div style="width:300px;margin:40px;padding:20px;%s">Card</div>'
        plain = "background:#fff;border:1px solid #888"
        for name, styles, fits in (("all", [self.RAISED] * 2, "yes"), ("two of three", [self.RAISED, self.RAISED, plain], "yes"),
                                   ("half", [self.RAISED, plain], "yes"), ("one of three", [self.RAISED, plain, plain], "no"),
                                   ("none", [plain], "no"), ("a ring", [self.RAISED + ",0 0 0 1px #888"], "no"),
                                   ("a visible border", [self.RAISED.replace("border:0", "border:1px solid #888")], "no"),
                                   ("shadows on one side", [self.RAISED.replace("-20px -20px", "20px 20px")], "no"),
                                   ("another fill", [self.RAISED.replace("#e0e0e0", "#fff")], "no")):
            with self.subTest(name):
                self.assertEqual(self.look("".join(card % s for s in styles), css="body{background:#e0e0e0}")["fits"]["soft"], fits)

    def test_a_soft_shadow_is_not_enough_edge_for_an_empty_control(self):
        page = f'<div style="width:300px;padding:30px;{self.RAISED}"><p>Now playing</p>%s</div>'
        rows = lambda html, ground="#e0e0e0", shade="#bebebe": self.found(self.look(
            (page % html).replace("#e0e0e0", ground).replace("#bebebe", shade), css=f"body{{background:{ground}}}"),
            "shape-soft-edges")
        field, slider = f'<input type=search style="{self.SUNK}%s">', f'<div role=slider style="height:12px;{self.SUNK}"></div>'
        button = f'<button style="{self.SUNK};color:#333;width:40px">%s</button>'
        for name, html, statuses in (
                ("an empty field and a slider", field % "" + slider, ["FAIL", "FAIL"]),
                ("a ring is a shadow too", field % ",0 0 0 1px #000", ["FAIL"]),
                ("a border", field % ";border:1px solid #6f6f6f", []),
                ("a fill", field % ";background:#6f6f6f", []),
                ("a readable value", field.replace("<input", '<input value="Song"') % ";color:#333", []),
                # Once people type, the hint is gone and so is the only sign of the field.
                ("a readable hint", "<style>::placeholder{color:#333}</style>"
                 + field.replace("<input", '<input placeholder="Song"') % "", ["REVIEW"]),
                ("Chrome's own pale hint", field.replace("<input", '<input placeholder="Song"') % "", ["FAIL"]),
                ("a readable label", button % "Play", []),
                ("a readable icon", button % '<svg width=20 height=20><path fill="#333" d="M2 2l16 8-16 8z"/></svg>', []),
                ("an emoji", button % "\U0001F3B5", ["REVIEW"]),
                ("no label", button % "", ["FAIL"])):
            with self.subTest(name):
                self.assertEqual([status for status, _ in rows(html)], statuses)
        # Even a shadow that people can see goes away in forced colours.
        self.assertEqual([status for status, _ in rows(field % "", "#909090", "#111111")], ["FAIL"])

    def test_a_dark_unreadable_hint_fails_even_if_the_light_hint_was_readable(self):
        css = """body {background:#e0e0e0} ::placeholder {color:#333}
                 @media (prefers-color-scheme:dark) {::placeholder {color:#ddd}}"""
        with TemporaryDirectory() as folder:
            path = Path(folder) / "player.html"
            path.write_text('<!doctype html><html lang=en><title>Player</title>' + BASE % css +
                            f'<div style="width:300px;padding:30px;{self.RAISED}"><p>Now playing</p>'
                            f'<input type=search placeholder="Song" style="{self.SUNK}"></div>', encoding="utf-8")
            report = test_browser.inspect_in_shared_chrome(path, {"targets": None}, looks=["soft"])
        light, dark = [r for r in report["findings"] if r["rule"] == "shape-soft-edges" and "ratio" in r]
        self.assertEqual((light["where"], light["ratio"]), (dark["where"], dark["ratio"]))
        self.assertEqual((light["status"], dark["scheme"], dark["status"]), ("REVIEW", "dark", "FAIL"))

    # ------------------------------------------------------------------- flat
    def test_flat_allows_no_drawn_depth(self):
        for name, html, fits in (
                ("fills and borders", '<p style="background:#06c;color:#fff;border:2px solid #024">Words</p><button>Go</button>', "yes"),
                ("a ring", '<p style="box-shadow:0 0 0 1px #888">Words</p>', "yes"),
                ("a clear shadow", '<p style="box-shadow:0 0 #0000,0 4px 6px rgba(0,0,0,0)">Words</p>', "yes"),
                ("stripes", '<p style="background:linear-gradient(90deg,red 50%,blue 50%)">Words</p>', "yes"),
                ("one faint shadow", '<p style="box-shadow:0 1px 2px rgba(0,0,0,.05)">Words</p>', "no"),
                ("a gradient", '<p style="background:linear-gradient(#5af,#06c)">Words</p>', "no"),
                ("a bevel", '<button style="background:#06c">Go</button>', "no"),
                ("a text shadow", '<p style="text-shadow:0 1px 1px #888">Words</p>', "no"),
                ("below the first view", LINES + '<p style="box-shadow:0 1px 2px #000">Words</p>', "no"),
                ("a pictured button", '<a href=x style="display:block;width:90px;background:url(b.png)">Buy</a>', UNSURE)):
            with self.subTest(name):
                self.assertEqual(self.look(html)["fits"]["flat"], fits)

    # ------------------------------------------------------------------- grid
    def test_a_grid_is_judged_only_against_declared_columns(self):
        cell = '<section style="grid-column:span %d"><p>Block</p></section>'
        page = lambda spans, columns=12: '<main style="margin:0 40px;display:grid;gap:24px;grid-template-columns:' \
            f'repeat({columns},1fr)">' + "".join(cell % span for span in spans) + "</main>"
        mixed, declared = [4, 4, 4, 3, 3, 6, 8, 4, 2, 5, 5], dict(columns=12, gutter=24, margin=40)
        drift = page(mixed).replace("span 5", "span 5;margin-left:3px")
        for name, html, grid, fits in (
                ("on it", page(mixed), declared, "yes"),
                ("one of eleven off", drift.replace(";margin-left:3px", "", 1), declared, "yes"),
                ("two of eleven off", drift, declared, "no"),
                ("ten columns", page([2, 3, 5, 4, 3, 3, 5, 5], 10), declared, "no"),
                ("halves fit any even grid", page([6] * 8), declared, UNSURE),
                ("two blocks", page([4, 8]), declared, UNSURE),
                ("not declared", page(mixed), None, UNSURE),
                ("declared without room", page(mixed), dict(columns=12, gutter=200, margin=40), UNSURE),
                ("declared with no columns", page(mixed), dict(declared, columns=0), UNSURE),
                ("declared for phones", page(mixed), [dict(declared, view=390)], UNSURE),
                ("declared for this width", page(mixed), [dict(declared, view=390, columns=4), dict(declared, view=1280)], "yes")):
            with self.subTest(name):
                self.assertEqual(self.look(html, options=dict(grid=grid))["fits"]["grid"], fits)

    # ------------------------------------------------------- dense and minimal
    def test_dense_counts_eighty_things_in_the_first_view(self):
        page = lambda count, more="": f'<div style="columns:4">{"<p style=margin:0>One</p>" * count}</div>{more}'
        button = '<button><svg width=16 height=16><path d="M0 0h16v16H0z"/></svg> Go</button>'
        for name, html, fits in (("80", page(80), "yes"), ("79", page(79), "no"),
                                 ("79 and a field", page(79, "<input>"), "yes"),
                                 ("40 labelled icons", button * 40, "no"),
                                 ("below the first view", '<div style="height:900px">One</div>' + page(90), "no"),
                                 ("images that take no space", page(79, '<img src=x alt="">' * 2), UNSURE)):
            with self.subTest(name):
                self.assertEqual(self.look(html)["fits"]["dense"], fits)
        self.assertEqual(self.look(page(90), size=(390, 800))["fits"]["dense"], UNSURE)

    def test_minimal_always_needs_a_list_of_needs(self):
        for name, html, word in (("few", "<h1>Tea</h1><p>Daily</p>", ": sparse"), ("many", "<p style=margin:0>One</p>" * 31, "too much"),
                                 ("three hues", '<p style="color:#c00">A</p><p style="color:#080">B</p><p style="color:#00c">C</p>', "too much"),
                                 ("between", "<p style=margin:0>One</p>" * 25, "neither")):
            with self.subTest(name):
                report = self.look(html, "minimal")
                self.assertIn(word, report["by"]["minimal"]["says"])
                self.assertEqual([(row["status"], row["rule"]) for row in report["findings"]],
                                 [("UNKNOWN", "space-minimal-account")])
                self.assertIn("need", report["findings"][0]["next"])

    # ---------------------------------------------------------- claims, safety
    def test_a_claim_is_tested_and_an_unclaimed_look_is_asked_about(self):
        html = self.bar("background:rgba(255,255,255,.2);color:#fff")
        report = self.look(html, "flat", "dense")
        self.assertEqual([row["look"] for row in report["looks"] if row["clear"] and not row["claimed"]], ["glass", "monochrome"])
        self.assertEqual([(row["status"], row["rule"]) for row in report["findings"]],
                         [("FAIL", "color-glass-backdrops"), ("FAIL", "space-dense-claim")])
        for row in report["findings"]:
            self.assertLessEqual({"status", "rule", "look", "where", "observed", "expected", "next"}, set(row))
            self.assertTrue(all(isinstance(row[key], str) and row[key] for key in ("where", "observed", "expected", "next")))
        for row in report["looks"]:
            self.assertIn(row["fits"], ("yes", "no", UNSURE))
            self.assertTrue(row["fits"] != UNSURE or row["missing"], row["look"])

    def test_a_page_shows_only_its_plain_looks_and_dark_in_either_scheme(self):
        row = lambda look, says="It shows.", clear=True: dict(look=look, says=says, fits="yes" if clear else "no", clear=clear)
        seen = lambda *schemes: [(entry["look"], entry["says"]) for entry in self.evaluate(
            f"pageLooks({', '.join(json.dumps(dict(looks=rows)) for rows in schemes)})")]
        self.look("")
        day = [row("glass"), row("dark", "8% is dark.", False), row("flat") | dict(clear=False)]
        night = [row("soft"), row("dark", "96% is dark.")]
        self.assertEqual(seen(day), [("glass", "It shows.")])
        self.assertEqual(seen(day, night), [("glass", "It shows."), ("dark", "In its dark scheme, 96% is dark.")])
        self.assertEqual(seen(night, night), [("soft", "It shows."), ("dark", "96% is dark.")])
        # Scripts can draw the rest of a page, and in any colour.
        says = self.evaluate(f"pageLooks({json.dumps(dict(looks=day, unscripted=True))})")
        self.assertEqual(says, [dict(look="glass", says="Without its scripts: It shows.")])
        self.assertEqual([self.sample(html)["scripts"] for html in ("<p>Words</p><script type='application/ld+json'>{}</script>", "<script>1</script><p>Words</p>")], [0, 1])

    def test_a_page_that_was_mostly_not_read_has_no_look(self):
        photo = '<div style="height:%dpx;background:url(sea.jpg)"></div><p>Words</p>'
        for height, fits in ((300, "yes"), (700, UNSURE)):
            with self.subTest(height=height):
                report = self.look(photo % height)
                self.assertEqual([report["fits"][look] for look in ("monochrome", "flat")], [fits] * 2)
        self.assertIn("area could be read", report["by"]["flat"]["missing"][0])
        # What was seen is still certain: a shadow, and glass over the photo.
        report = self.look(self.bar("background:rgba(0,0,0,.8);color:#fff;box-shadow:0 1px 2px #000") + photo % 9000)
        self.assertEqual((report["fits"]["flat"], report["fits"]["glass"]), ("no", "yes"))
        facts = self.sample("<p>Words</p>")
        report = self.judge(facts | dict(unstyled=True), *LOOKS)
        self.assertEqual(set(report["fits"].values()), {UNSURE})
        self.assertIn("stylesheet", report["findings"][0]["observed"])
        self.assertEqual({r["disposition"] for r in report["findings"]}, {"unresolved"})
        self.assertTrue(all("stylesheet" in r["disposition_reason"] for r in report["findings"]))

    def test_only_the_looks_that_python_expects_can_become_questions(self):
        pages = {"glass": self.bar("background:rgba(0,0,0,.8);color:#fff"), "monochrome": "<p>Words</p>",
                 "dark": '<div style="background:#111;color:#fff;height:800px">Words</div>',
                 "soft": '<main style="background:#e0e0e0;padding:40px">' + f'<p style="padding:20px;{self.RAISED}">Card</p>' * 2 + "</main>",
                 "dense": '<div style="columns:4">' + "<p style=margin:0>One</p>" * 90 + "</div>"}
        rows = [row for html in pages.values() for row in self.look(html)["looks"]]
        self.assertEqual({row["look"] for row in rows if row["clear"]}, set(cli_ops.RECOGNISED))
        self.assertEqual({rid for row in rows for rid in row["tried"]}, lookcheck.RULES)

    def test_python_notices_any_answer_that_the_facts_do_not_give(self):
        faint = "background:rgba(255,255,255,.2);color:#fff"
        facts = self.sample(self.bar(faint) + f'<button style="{self.SUNK};width:90px"></button>')
        claims = [look for look in LOOKS if look != "grid"]
        report = self.evaluate(f"judgeLook({json.dumps(facts)}, {json.dumps(dict(claims=claims))})")
        self.assertTrue(lookcheck.agrees(facts, report))
        row = lambda copy, look: next(row for row in copy["looks"] if row["look"] == look)
        failure = next(i for i, finding in enumerate(report["findings"]) if "ratio" in finding)
        wrong = {
            "a lost failure": lambda copy: copy["findings"].pop(failure),
            "a failure made a review": lambda copy: copy["findings"][failure].update(status="REVIEW"),
            "a better ratio": lambda copy: copy["findings"][failure].update(ratio=4.4),
            "the wrong place": lambda copy: copy["findings"][failure].update(where="html"),
            "a look that isn't there": lambda copy: row(copy, "dark").update(fits="yes"),
            "a look passed over": lambda copy: row(copy, "glass").update(fits="no"),
            "a smaller stray share": lambda copy: row(copy, "monochrome")["numbers"][0].update(value=0.5),
            "more things in view": lambda copy: row(copy, "dense")["numbers"][0].update(value=81),
        }
        for name, change in wrong.items():
            with self.subTest(name):
                copy = json.loads(json.dumps(report))
                change(copy)
                self.assertFalse(lookcheck.agrees(facts, copy))
        # Nor may a page have a look that nobody could have seen all of.
        self.assertFalse(lookcheck.agrees(facts | dict(cut="it was cut short"), self.evaluate(f"judgeLook({json.dumps(facts)})")))

    def test_every_finding_points_to_its_element(self):
        report = self.look(self.bar("background:rgba(255,255,255,.2);color:#fff"))
        path, _, child = report["findings"][0]["where"].partition(" [childNodes[")
        self.assertEqual(self.evaluate(f"document.querySelector({json.dumps(path)}).childNodes[{child.rstrip(']')}].data"),
                         "Next train 09:12")

    def test_each_claim_is_tested_by_its_adopted_rule(self):
        findings, looks = self.look("", *LOOKS)["findings"], load_yaml(GRAPH / "looks.yaml")
        self.assertEqual({row["look"]: row["rule"] for row in findings}, {look["id"]: look["claim"] for look in looks})
        # The Audit page builds each name from the ID.
        self.assertEqual([look["name"] for look in looks], [look["id"].capitalize() for look in looks])

    def test_a_page_in_a_frame_gives_the_same_facts(self):
        html = f'<main style="background:#e0e0e0;padding:40px"><div style="{self.RAISED}">Card</div></main>' + self.bar(
            "background:rgba(0,0,0,.5);color:#fff")
        direct = self.sample(html)
        source = ("<!doctype html><html lang=en><title>Sample</title>" + BASE % "" + html).replace("&", "&amp;").replace('"', "&quot;")
        self.sample(f'<iframe srcdoc="{source}" style="width:1280px;height:800px;border:0"></iframe>')
        self.assertEqual(self.evaluate("sampleLook(frames[0])") | dict(unstyled=False), direct)

    def test_sections_that_chrome_has_not_drawn_yet_are_read_too(self):
        page = '<div style="height:4000px">Words</div><section style="content-visibility:auto;contain-intrinsic-size:1px %dpx">' \
               '<p style="%s">More</p></section>'
        for name, height, style, fits in (("room for a guess", 900, "", "yes"), ("a shadow", 900, "box-shadow:0 1px 2px #000", "no"),
                                          # Its real height will move whatever follows.
                                          ("taller than the guess", 9, "height:300px", UNSURE)):
            with self.subTest(name):
                self.assertEqual(self.look(page % (height, style))["fits"]["flat"], fits)

    def test_empty_pages_are_unknown_not_passes(self):
        for name, html in (("blank", ""), ("hidden", "<p hidden>Words</p>"), ("waiting for scripts", "<div id=app></div>")):
            with self.subTest(name):
                report = self.look(html, *LOOKS)
                self.assertEqual(set(report["fits"].values()), {UNSURE})
                self.assertEqual({row["status"] for row in report["findings"]}, {"UNKNOWN"})
        self.assertEqual(set(self.look("", base=None)["fits"].values()), {UNSURE})

    def test_sampling_returns_no_page_content_and_changes_nothing(self):
        html = '<form id=private class=private action="/private"><label>private<input name=private value=private placeholder=private>' \
               '</label><button aria-label=private>private</button><textarea>private</textarea></form>' \
               '<a href="https://private.invalid/private">private</a><img alt=private src="private.png">' \
               '<p style="background:url(private.png)">private</p><svg width=200 height=200><text y=20>private</text></svg>'
        facts = self.sample(html, "p::before{content:'private'}")
        self.assertNotIn("private", json.dumps([facts, self.judge(facts, *LOOKS)]))
        state = "[document.documentElement.outerHTML, scrollX, scrollY, document.adoptedStyleSheets.length].join()"
        before = self.evaluate(state)
        self.evaluate("sampleLook(globalThis)")
        self.assertEqual(self.evaluate(state), before)

    def test_a_page_of_many_cards_is_read_in_full(self):
        card = '<div style="display:inline-block;width:200px;margin:4px;padding:12px;border:1px solid #888"><h3>Card {0}</h3>' \
               '<button style="background:#fff;border:1px solid #888">Open {0}</button></div>'
        facts = self.sample("".join(map(card.format, range(500))))
        self.assertIsNone(facts["cut"])
        # Cards that differ only in place and words are one entry with a count.
        self.assertLess(len(facts["boxes"]), 60)
        report = self.judge(facts)
        self.assertEqual({number["name"]: number["value"] for number in report["by"]["soft"]["numbers"]}["cards and buttons"], 1000)
        self.assertEqual([report["fits"][look] for look in ("monochrome", "flat", "soft")], ["yes", "yes", "no"])

    def test_hostile_pages_stay_bounded_and_uncertain(self):
        names = ("parentElement", "parentNode", "childNodes", "shadowRoot", "localName", "nodeType", "matches", "getAttribute",
                 "getBoundingClientRect", "checkVisibility", "scrollHeight", "textContent", "style")
        fields = "".join(f'<input name="{name}">' for name in names)
        others = "".join(f'<form name="{name}"></form>' for name in ("createElement", "createRange", "documentElement", "body"))
        report = self.look(f'<form style="box-shadow:0 1px 2px #000">{fields}<p>Words</p></form>{others}')
        self.assertEqual(report["by"]["flat"]["breaks"][0]["where"], "html > :nth-child(2) > :nth-child(1)")
        layer = '<div style="position:absolute;inset:0;height:9000px;background:%s;opacity:%s"></div>'
        for name, html in (("too many elements", "<i></i>" * 12000 + "<p>Words</p>"),
                           ("stacked layers", "<p>Words</p>" + layer % ("rgba(9,9,9,.01)", 1) * 3000),
                           ("stacked groups", "<p>Words</p>" + layer % ("#fff", .5) * 3000),
                           ("a very long page", '<div style="height:90000px">Words</div>')):
            with self.subTest(name):
                facts = self.sample(html)
                self.assertTrue(facts["cut"] or facts["beyond"])
                self.assertLess(len(json.dumps(facts)), 2_000_000)
                self.assertNotEqual(self.judge(facts)["fits"]["monochrome"], "yes")
        long = ",".join(["red", "blue"] * 20000)
        report = self.look(f'<p style="background:linear-gradient({long})">Words</p><p style="background:url(&quot;a\\&quot;,(b.png&quot;)">Words</p>')
        self.assertEqual(report["fits"]["monochrome"], UNSURE)

    # ------------------------------------------------------------ shared facts
    def test_limits_that_policy_already_holds_are_the_same_here(self):
        facts = self.sample(self.bar("background:rgba(255,255,255,.2);color:#fff"))
        limits = [self.judge(dict(facts, reads=[dict(facts["reads"][0], px=px, weight=weight)]))["findings"][0]["limit"]
                  for px, weight in ((policy.LIMITS["large_pt"] * 4 / 3, 400), (policy.LIMITS["large_pt"] * 4 / 3 - .1, 400),
                                     (policy.LIMITS["bold_pt"] * 4 / 3, policy.LIMITS["bold_weight"]),
                                     (policy.LIMITS["bold_pt"] * 4 / 3, policy.LIMITS["bold_weight"] - 1))]
        small, large = policy.LIMITS["text_ratio"], policy.LIMITS["ui_ratio"]
        self.assertEqual(limits, [large, small, large, small])
        solid = "".join(f'<button style="background:#000;color:#fff;border:0">{name}</button>' for name in ("Go", "Stop", "Wait"))
        facts = self.sample(solid)
        answers = lambda **limits: [self.judge(facts, *LOOKS, limits=limits)[key] for key in ("looks", "findings")]
        self.assertEqual(answers(**policy.LIMITS), answers())
        self.assertNotEqual(answers(dense_things=3), answers())


if __name__ == "__main__":
    unittest.main()
