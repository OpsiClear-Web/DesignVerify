from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from email.message import Message
import importlib.util
import json
import os
from pathlib import Path
from random import Random
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from urllib.parse import urljoin

import chrome
import ledger
import livecheck
import pagecheck
from test_browser import shared_chrome
from test_ledger import linked_path
from test_pixelcheck import make_png


ROOT = Path(__file__).resolve().parents[1]
TARGETS = {"pointer_min": 24, "touch_min": 44}


def page(css, body, head='<title>Sample</title>'):
    return ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width">\n' + head + "\n<style>\nhtml {background:#fff} "
            "body {margin:16px; font:16px/24px Arial; color:#222}\n" + css + "\n</style>\n</head>\n<body>\n" + body + "\n</body>\n</html>\n")


# 2 × 3 black swatches encoded with libwebp. The ALPH plane is half opaque.
_VP8 = b"VP8 " + bytes.fromhex("18000000 3001009d012a0200030002003425a400037000fefbfd5000")
_VP8L = b"VP8L" + bytes.fromhex("0e000000 2f01800000071011fd0f4444ff03")
_VP8X = b"VP8X" + bytes.fromhex("0a000000 10000000 010000 020000")
_ALPH = b"ALPH" + bytes.fromhex("07000000 00 808080808080 00")


def _webp(chunks):
    return b"RIFF" + (4 + len(chunks)).to_bytes(4, "little") + b"WEBP" + chunks


class LocalPage(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.site = self.root / "site"
        self.site.mkdir()
        self.page = self.site / "sample.html"


class PageSourceTests(LocalPage):
    def test_nonpublic_or_credentialled_targets_do_not_reach_a_page(self):
        for target in ("http://127.0.0.1/private.html", "https://127.0.0.1/private?token=private",
                       "https://[::1]/private", "https://[::ffff:127.0.0.1]/private",
                       "https://private@127.0.0.1/", "https://127.0.0.1:8443/private",
                       "file:///private.html", r"\\private\share\page.html", r"\\?\C:\private.html"):
            with self.subTest(target=target):
                with self.assertRaises(ValueError) as failed:
                    pagecheck._source(target)
                self.assertNotIn("private", str(failed.exception))

    def test_local_styles_cannot_read_other_files_or_contact_a_host(self):
        self.page.write_text("<!doctype html>", encoding="utf-8")
        (self.root / "private.css").write_text("p{color:red}", encoding="utf-8")
        home, _, read = pagecheck._source(str(self.page))
        for url in ("../private.css", "%2e%2e/private.css", "..%5cprivate.css", "%2fprivate.css",
                    "https://outside.invalid/private.css", "file:///private.css", "sample.html"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                read(urljoin(home, url), "text/css", 1024)

    def test_linked_styles_cannot_escape_the_page_folder(self):
        self.page.write_text("<!doctype html>", encoding="utf-8")
        outside = self.root / "private" / "style.css"
        outside.parent.mkdir()
        outside.write_text("p{color:red}", encoding="utf-8")
        link = linked_path(self.site / "link.css", outside)
        self.assertTrue(link.samefile(outside))
        home, _, read = pagecheck._source(str(self.page))
        with self.assertRaisesRegex(ValueError, "Linked path"):
            read(urljoin(home, link.relative_to(self.site).as_posix()), "text/css", 1024)

    def test_a_site_root_contains_the_page_and_every_resource(self):
        self.page.write_text("<!doctype html>", encoding="utf-8")
        (self.root / "private.css").write_text("p{color:red}", encoding="utf-8")
        (self.site / "app.css").write_text("p{color:red}", encoding="utf-8")
        home, _, read = pagecheck._source(str(self.page), str(self.site))
        self.assertTrue(read(urljoin(home, "/app.css"), "text/css", 1024))
        for url in ("/../private.css", "/%2e%2e/private.css", "/..%5cprivate.css", "/%2fprivate.css", "/sample.html"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                read(urljoin(home, url), "text/css", 1024)
        other = self.root / "private"
        other.mkdir()
        for target, root in ((str(self.page), str(other)), ("https://site.invalid/", str(self.site))):
            with self.subTest(root=root), self.assertRaises(ValueError) as failed:
                pagecheck._source(target, root)
            self.assertNotIn("private", str(failed.exception))

    def test_a_page_that_cannot_be_opened_gets_the_one_reason(self):
        self.page.write_text("<!doctype html>", encoding="utf-8")
        other, broken = self.root / "other", self.site / "broken.html"
        other.mkdir()
        broken.write_bytes(b"\xff\xfe<p>")
        for target, root, said in (
                (self.page, other, "The page isn't in the --root folder"), (self.page, self.root / "gone", "There is no folder with the name"), (self.site / "gone.html", None, "There is no such file"),
                (self.site / "sample.txt", None, "an .html or .htm file"), (broken, None, "isn't in UTF-8"), ("page.example", None, "starts with https://"),
                ("http://site.invalid/", None, "has to start with https://"), ("https://site.invalid/", self.site, "--root is for a page on this computer"),
                ("https://me@site.invalid/", None, "without a port, a user name or a password"), ("https://127.0.0.1/", None, "isn't public")):
            with self.subTest(said), self.assertRaises(ValueError) as failed:
                pagecheck._source(str(target), root and str(root))
            self.assertIn(said, str(failed.exception))

    def test_a_page_over_the_limit_gets_that_reason_and_no_other(self):
        for extra, said in ((1, "over 4"), (3 * 512 * 1024, "5.5")):
            self.page.write_bytes(b" " * (pagecheck.HTML_LIMIT + extra))
            with self.subTest(said), self.assertRaises(ValueError) as failed:
                pagecheck._source(str(self.page))
            self.assertEqual(str(failed.exception), "The page is " + said + " MiB; the limit is 4 MiB. To check one part, copy its element in the browser's inspector "
                             "(Copy > Copy element). Save it as an .html file in the page's folder, after a copy of the page's <head>.")

    def test_output_requires_an_unused_name_in_an_existing_local_directory(self):
        output = self.site / "private.JSON"
        self.assertEqual(pagecheck.local_path(output, (".json",), new=True), output)
        output.write_text("{}", encoding="utf-8")
        self.assertEqual(pagecheck.local_path(output, (".json",)), output)
        for path in (output, self.site / "private.css", self.site / "missing" / "private.json",
                     self.site / "private:stream.json", Path(r"\\private\share\file.json")):
            with self.subTest(path=path), self.assertRaises(ValueError) as failed:
                pagecheck.local_path(path, (".json",), new=True)
            self.assertNotIn("private", str(failed.exception))

    def test_new_output_cannot_traverse_a_linked_directory(self):
        link = linked_path(self.site / "alias", self.root)
        with self.assertRaisesRegex(ValueError, "Linked path"):
            pagecheck.local_path(link / "output.html", (".html",), new=True)

    def test_only_a_public_address_gets_a_connection(self):
        for address in ("fec0::1", "fd00::1", "fe80::1", "::1", "::ffff:8.8.8.8", "10.0.0.1", "169.254.1.1", "224.0.0.1"):
            family = socket.AF_INET6 if ":" in address else socket.AF_INET
            answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
                       (family, socket.SOCK_STREAM, 6, "", (address, 443))]
            with self.subTest(address), patch("socket.getaddrinfo", return_value=answers), self.assertRaises(ValueError):
                pagecheck._endpoint("site.invalid")

    def test_asset_grants_require_exact_bounded_public_addresses(self):
        for bad in ("http://cdn.invalid/private", "https://private@cdn.invalid/a", "https://127.0.0.1/private",
                    "https://[::1]/private", "https://cdn.invalid:443/private", "https://cdn.invalid:8443/private",
                    "https://cdn.invalid/private.svg#view", "https://*.invalid/private", "https://cdn.invalid/private/*",
                    "https://cdn.invalid//private", "https://cdn.invalid/private?" + "x" * 8192):
            with self.subTest(url=bad[:50]), self.assertRaises(ValueError) as failure:
                pagecheck._asset_urls([bad])
            self.assertNotIn("private", str(failure.exception))
        with self.assertRaises(ValueError):
            pagecheck._asset_urls([f"https://cdn.invalid/{n}" for n in range(33)])

    def test_only_a_single_same_site_location_on_a_css_redirect_is_a_candidate(self):
        url = "https://cdn.invalid/css/main.css"
        headers = Message()
        headers["Location"] = "../v2/main.css?key=private-canary"
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status), self.assertRaises(pagecheck._StyleRedirect) as moved:
                pagecheck._response_type(url, "text/css", status, headers)
            self.assertEqual(moved.exception.target, "https://cdn.invalid/v2/main.css?key=private-canary")
            self.assertNotIn("private-canary", str(moved.exception))
        for mime, status in (("text/html", 302), ("font/ttf", 307), ("image/", 301), ("text/css", 304)):
            with self.subTest(mime=mime, status=status), self.assertRaises(pagecheck.Refused) as failure:
                pagecheck._response_type(url, mime, status, headers)
            self.assertNotIsInstance(failure.exception, pagecheck._StyleRedirect)
        for destinations in ((), ("/one", "/two"), (url,), ("//other.invalid/private",),
                             ("http://cdn.invalid/private",), ("https://private@cdn.invalid/style",),
                             ("https://cdn.invalid:8443/style",), ("///other.invalid/private",),
                             ("https:///other.invalid/private",), ("v2//private",),
                             ("/style#private",), ("\\private",), ("/bad\nprivate",)):
            headers = Message()
            for target in destinations:
                headers["Location"] = target
            with self.subTest(destinations), self.assertRaises(pagecheck.Refused) as failure:
                pagecheck._response_type(url, "text/css", 302, headers)
            self.assertNotIsInstance(failure.exception, pagecheck._StyleRedirect)
            self.assertNotIn("private", str(failure.exception))

    def test_redirected_sheets_cannot_change_the_base_of_a_dependency_or_follow_a_chain(self):
        sheet, target, other = (f"https://cdn.invalid/{name}" for name in ("main", "v2/style.css", "v3/style.css"))
        for body in (b'@IMPORT "more.css";', b'p{background:URL(p.png)}', br'p{background:u\72l(p.png)}',
                     b'p{background:-webkit-image-set("a.png" 1x)}', b'p{background:src("a.png")}', None):
            asked = []

            def read(url, mime, limit):
                asked.append(url)
                if url == sheet or body is None:
                    raise pagecheck._StyleRedirect(target if url == sheet else other)
                return body

            source = pagecheck._with_assets(("https://page.invalid/", "", read), [sheet, target, other], read=read)
            for _ in range(2):
                capture = pagecheck._StaticCapture(source)
                with self.subTest(body=body), self.assertRaises(ValueError):
                    capture._style_or_font(sheet, "text/css", pagecheck._GRANTED_CSS_LIMIT)
            self.assertEqual(asked, [sheet, target])

    def test_granted_fonts_require_a_public_matching_uncompressed_response(self):
        url = "https://cdn.invalid/font.ttf"
        headers = Message()
        headers["Content-Type"] = "font/ttf"
        headers["Access-Control-Allow-Origin"] = "*"
        self.assertEqual(pagecheck._response_type(url, "font/ttf", 200, headers), "font/ttf")
        for status, mime, encoding, origins in (
                (206, "font/ttf", "identity", ["*"]), (200, "font/woff2", "identity", ["*"]),
                (200, "application/octet-stream", "identity", ["*"]), (200, "font/ttf", "gzip", ["*"]),
                (200, "font/ttf", "identity", []), (200, "font/ttf", "identity", ["https://page.invalid"]),
                (200, "font/ttf", "identity", ["*", "*"])):
            headers = Message()
            headers["Content-Type"] = mime
            headers["Content-Encoding"] = encoding
            for origin in origins:
                headers["Access-Control-Allow-Origin"] = origin
            with self.subTest(status=status, headers=headers.items()), self.assertRaises(pagecheck.Refused):
                pagecheck._response_type(url, "font/ttf", status, headers)

    def test_granted_font_limits_and_signatures_apply_before_decoding_without_retry(self):
        good, wrong, huge, last = (f"https://cdn.invalid/{name}" for name in ("a.woff2", "b.ttf", "c.woff2", "d.ttf"))
        face = (ROOT / "fonts" / "roboto-mono-latin-400-normal.woff2").read_bytes()
        oversized = face[:16] + (pagecheck._FONT_LIMIT + 1).to_bytes(4, "big") + face[20:]
        asked = []

        def read(url, mime, limit):
            asked.append((url, limit))
            return (oversized if url == huge else face)[:limit + 1]

        source = ("https://page.invalid/", "", read)
        _, _, approved = pagecheck._with_assets(source, [good, wrong, huge, last], read=read)
        approved.font_left = 3 * len(face)
        for url, mime in ((good + "?other", "font/woff2"), (good, "font/ttf"), (wrong, "font/")):
            with self.subTest(url=url), self.assertRaises(ValueError):
                approved(url, mime, pagecheck._FONT_LIMIT)
        for _ in range(2):
            self.assertEqual(approved(good, "font/woff2", pagecheck._FONT_LIMIT), face)
            for url, mime in ((wrong, "font/ttf"), (huge, "font/woff2"), (last, "font/ttf")):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    approved(url, mime, pagecheck._FONT_LIMIT)
        self.assertEqual(asked, [(good, 3 * len(face)), (wrong, 2 * len(face)), (huge, len(face))])

    def test_granted_sheet_budget_binds_the_entire_source_before_reading(self):
        urls = [f"https://page.invalid/{n}.css" for n in range(4)]
        seen = []
        sheet = b" " * (3 * 1024 * 1024)

        def read(url, mime, limit):
            seen.append((url, limit))
            return sheet[:limit + 1]

        _, _, approved = pagecheck._with_assets(("https://page.invalid/", "", read), urls, read=read)
        for url in urls[:2]:
            self.assertEqual(approved(url, "text/css", 4 * 1024 * 1024), sheet)
        for url in urls[2:]:
            with self.assertRaises(ValueError):
                approved(url, "text/css", 4 * 1024 * 1024)
        self.assertEqual(seen[-1], (urls[2], 2 * 1024 * 1024))

    def test_webp_requires_a_complete_single_still_and_matching_frame_dimensions(self):
        for chunks in (_VP8, _VP8L, _VP8X + _ALPH + _VP8):
            self.assertEqual(pagecheck._raster(_webp(chunks)), ("image/webp", 6))
        bad = (
            _VP8[:-2], _VP8 + _VP8L, _VP8[:11] + b"bad" + _VP8[14:],
            _VP8[:14] + b"\xff\x3f" * 2 + _VP8[18:], _VP8L[:9] + b"\xff\xff\xff\x0f" + _VP8L[13:],
            _VP8L[:12] + b"\x20" + _VP8L[13:], _VP8X + _VP8, _VP8X + _ALPH[:-1] + b"\x01" + _VP8,
            _VP8X + _ALPH + _VP8[:14] + b"\x03" + _VP8[15:],
            _VP8X[:8] + b"\x12" + _VP8X[9:] + _ALPH + _VP8, _VP8X + _ALPH + _VP8 + b"ANMF" + bytes(4),
        )
        for data in (_webp(_VP8).replace(b"WEBP", b"WAVE"), _webp(_VP8) + b"xx", *map(_webp, bad)):
            with self.subTest(data=data), self.assertRaises(ValueError):
                pagecheck._raster(data)

    def test_webp_and_svg_share_the_raster_budget_without_double_charging(self):
        first, second, logo = ("https://cdn.invalid/" + name for name in ("first", "second", "logo.svg"))
        files = {first: _webp(_VP8L), second: _webp(_VP8),
                 logo: b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2 3"><path d="M0 0H2V3Z" fill="#000"/></svg>'}

        def read(url, mime, limit):
            return files[url]

        _, _, approved = pagecheck._with_assets(("https://page.invalid/", "", read), list(files), read=read)
        approved.remaining = 12
        for _ in range(2):
            approved(first, "image/", pagecheck._IMAGE_LIMIT)
        approved(logo, "image/svg+xml", pagecheck._SVG_LIMIT)
        with self.assertRaises(ValueError):
            approved(second, "image/", pagecheck._IMAGE_LIMIT)

    def test_svg_geometry_is_not_an_svg_passthrough(self):
        start = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 40"'
        for body in (b' width="40" height="40"/>', b' preserveAspectRatio="none"/>', b' style="width:1em"/>',
                     b'><style>svg{height:1px}</style></svg>', b'><set attributeName="width" to="40"/></svg>',
                     b'><style>.ink, .line{stroke:#000;width:1px}</style></svg>',
                     b'><style>.ink{stroke:url(#line)}</style></svg>', b'><style>.ink{stroke-width:var(--w)}</style></svg>',
                     b'><script>void 0</script></svg>', b'><image href="https://cdn.invalid/a"/></svg>'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                pagecheck._svg_size(start + body)
        for data in (b'<!DOCTYPE svg>' + start + b'/>', start.replace(b"80 40", b"80 0") + b'/>',
                     start.replace(b"80 40", b"8px 4px") + b'/>'):
            with self.subTest(data=data), self.assertRaises(ValueError):
                pagecheck._svg_size(data)

    def test_svg_geometry_needs_two_plain_lengths_or_a_viewbox(self):
        start = b'<svg xmlns="http://www.w3.org/2000/svg" '
        for attrs in (b'width="120"', b'width="20%" height="12"', b'width="0" height="20"',
                      b'viewBox="0 0 20 30" height="15"', b'width="10" height="15" fill="url(#external)"',
                      b'viewbox="0 0 20 30"', b'width="10" height="15" style="height:35px"'):
            with self.subTest(attrs=attrs), self.assertRaises(ValueError):
                pagecheck._svg_size(start + attrs + b'/>')

    def test_only_fixed_geometry_survives_local_svg_definitions(self):
        from base64 import b64encode
        import xml.etree.ElementTree as ET

        start = (b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                 b'width="30" height="20" viewBox="0 0 30 20" enable-background="new">')
        defs = (b'<defs><linearGradient id="a"><stop stop-color="#fff"/></linearGradient>'
                b'<radialGradient id="b" xlink:href="#a"/><filter id="f"><feGaussianBlur/></filter></defs>')
        png = b64encode(make_png(1, 1, [(0, 0, 0)]))
        drawing = (b'<rect fill="url(#b)"/><image filter="url(#f)" href="data:image/png;base64,' + png + b'"/>')
        markup, pixels = pagecheck._svg_size(start + defs + drawing + b'</svg>')
        blank = ET.fromstring(markup)
        self.assertEqual((pixels, len(blank), blank.attrib), (0, 0, {"width": "30", "height": "20"}))
        for body in (b'<linearGradient href="https://outside.invalid/#a"/>', b'<path fill="url(https://outside.invalid/)"/>',
                     b'<image href="data:image/svg+xml;base64,AAAA"/>', b'<image xlink:href="photo.png"/>',
                     b'<g xml:base="https://outside.invalid/"><linearGradient href="#a"/></g>',
                     b'<filter><feImage href="#a"/></filter>', b'<animate attributeName="width"/>'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                pagecheck._svg_size(start + defs + body + b'</svg>')

    def test_svg_rejects_active_or_nonliteral_path_styles(self):
        start = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 30"><path d="M0 0H20V30Z" '
        for attrs in (b'style="fill:#000;opacity:0"', b'style="fill:url(https://cdn.invalid/p)"',
                      b'style="fill:#000" onclick="void 0"', b'href="https://cdn.invalid/p"'):
            with self.subTest(attrs=attrs), self.assertRaises(ValueError):
                pagecheck._svg_size(start + attrs + b'/></svg>')

    def test_cross_origin_styles_are_rejected_before_dns(self):
        read = pagecheck._remote(pagecheck._https("https://site.invalid/page"))
        for url in ("https://other.invalid/theme.css", "http://site.invalid/theme.css",
                    "https://site.invalid:8443/theme.css", "https://private@site.invalid/theme.css"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                read(url, "text/css", 1024)


@unittest.skipUnless(os.name == "nt", "Only Windows is slow to remove an ended Chrome")
class TurnTests(unittest.TestCase):
    def test_checks_wait_for_a_place_and_say_so_when_there_is_none(self):
        name, ready, done = f"designverify-test-{os.getpid()}", Barrier(4), Event()

        def hold():
            with chrome.wait_for_turn(5, name):
                ready.wait(5)
                done.wait()

        def fail():
            with chrome.wait_for_turn(0.1, name):
                raise RuntimeError("failed check")

        # Three checks stay open. The main thread and a persistent worker must share the fourth place.
        with ThreadPoolExecutor(max_workers=4) as pool:
            checks = [pool.submit(hold) for _ in range(3)]
            try:
                ready.wait(5)
                with chrome.wait_for_turn(5, name):
                    with self.assertRaisesRegex(ValueError, "already running here"):
                        pool.submit(fail).result()
                with self.assertRaisesRegex(RuntimeError, "failed check"):
                    pool.submit(fail).result()
                with chrome.wait_for_turn(5, name):
                    with self.assertRaisesRegex(ValueError, "already running here"):
                        pool.submit(fail).result()
            finally:
                done.set()
            for check in checks:
                check.result()

    def test_invalid_mutex_name_does_not_admit_a_check(self):
        with self.assertRaises(OSError), chrome.wait_for_turn(0, r"invalid\name"):
            self.fail("A check ran without a Windows mutex")


class SamplingTests(unittest.TestCase):
    def test_broad_counts_and_exceptions_do_not_substitute_for_individual_trials(self):
        report = {
            "counts": {"text_runs": 1, "targets": 1, "looks": {"depth-flat-claim": 1, "depth-glass-solid": 0}},
            "observations": {
                "text_runs": [{"ratio": 8, "criterion": "unclassified", "minimum_ratio": None}],
                "targets": [{"hit": True, "minimum_px": None, "size_exception": "inline-link"}],
            },
            "findings": [
                {"status": "REVIEW", "rule": "state-focus-visible", "observed": "keyboard interaction not exercised"},
                {"status": "REVIEW", "rule": "color-contrast", "reason": "skipped", "disposition": "exempt"},
                {"status": "UNKNOWN", "rule": "type-user-scaling", "reason": "styles"},
            ],
            "live_rules": ["time-layout-shift"],
        }
        self.assertEqual(pagecheck.sampled_rules(report), {"depth-flat-claim", "time-layout-shift"})

    def test_screens_deduplicate_by_full_text_node_and_keep_empty_themes(self):
        first = "html > :nth-child(2) [childNodes[0]]"
        second = "html > :nth-child(2) [childNodes[1]]"
        samples = {
            "light": [{"runs": [{"id": first}]}, {"runs": [], "pixel_ids": [first, second]}],
            "dark": [{"runs": [], "pixel_candidates": [{"id": first}], "unread": [[first, "background"]]}],
        }
        self.assertEqual(pagecheck._sampled_text(samples), {("light", first), ("light", second)})
        self.assertEqual(pagecheck._sample_counts(samples, 0)["text"], {"light": 2, "dark": 0})
        self.assertEqual(pagecheck._sample_counts(samples | {"dark": None}, 0)["text"], {"light": 2})


class RecheckTests(unittest.TestCase):
    """findings.js judges in Chrome. Python has to notice any answer that its samples don't support."""
    def setUp(self):
        run = dict(x=0, y=0, w=50, h=20, background=["#ffffff"], text_px=16, weight=400)
        box = dict(x=0, y=0, h=20, hit=True, square=None, sentence=False, picture=False)
        screen = dict(runs=[run | dict(id="faint", foreground="#777777"), run | dict(id="dot", foreground="#999999", review="symbol"),
                            run | dict(id="clear", foreground="#767676")],
                      targets=[box | dict(where="small", w=20), box | dict(where="wide", w=24, h=24)], missing=[],
                      page=dict(live=False, language=False, lang_given=False, title=True, zoom_locked=False))
        self.samples = dict(light=[screen], dark=None, reflow=dict(overflow=0, wide=[], cut=[], gone=[]))

        def ratio(colour):
            return pagecheck.policy.contrast(colour, "#ffffff")

        self.report = dict(
            findings=[dict(status="FAIL", rule="color-contrast", where="faint", scheme="light", ratio=ratio("#777777")),
                      dict(status="REVIEW", rule="color-contrast", where="dot", scheme="light", ratio=ratio("#999999")),
                      dict(status="REVIEW", rule="state-target-size", where="small", w=20, h=20),
                      dict(status="FAIL", rule="type-language", where="html", audit="html-has-lang")],
            observations=dict(page=dict(language=False, title=True, zoom_locked=False), targets=[],
                              text_runs=[dict(where=run["id"], scheme="light", ratio=ratio(run["foreground"]))
                                         for run in screen["runs"]]))

    def recheck(self, report):
        pagecheck._recheck(self.samples, report, pagecheck.limits(TARGETS))

    def test_the_right_answer_passes(self):
        self.recheck(self.report)
        # Without one of its stylesheets, nothing certain can be said about the page's colours.
        self.samples["light"][0]["missing"] = [["document", "styles"]]
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.recheck(self.report)
        findings = self.report["findings"]
        findings[0]["status"] = "REVIEW"
        del findings[2]
        self.recheck(self.report)

    def test_viewport_recheck_distinguishes_restriction_ambiguity_and_missing_evidence(self):
        page = self.samples["light"][0]["page"]
        published = self.report["observations"]["page"]
        page["zoom_locked"] = published["zoom_locked"] = True
        row = dict(status="REVIEW", rule="type-user-scaling", where="document", audit="meta-viewport")
        self.report["findings"].append(row)
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.recheck(self.report)
        row["status"] = "FAIL"
        self.recheck(self.report)
        page["zoom_locked"] = published["zoom_locked"] = None
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.recheck(self.report)
        row.update(status="UNKNOWN", count=0, reason="viewport")
        self.recheck(self.report)
        for key, source in (("reason", row), ("audit", row), ("zoom_locked", published)):
            with self.subTest(key=key):
                value = source.pop(key)
                with self.assertRaisesRegex(ValueError, "disagree"):
                    self.recheck(self.report)
                source[key] = value

    def test_any_other_answer_stops_the_report(self):
        wrong = {
            "a lost failure": lambda found, runs: found.pop(0),
            "a failure made a review": lambda found, runs: found[0].update(status="REVIEW"),
            "a review made a failure": lambda found, runs: found[1].update(status="FAIL"),
            "a failure that isn't one": lambda found, runs: found.append(found[0] | dict(where="clear")),
            "the wrong place": lambda found, runs: found[0].update(where="clear"),
            "a small control passed over": lambda found, runs: found.pop(2),
            "a missing language passed over": lambda found, runs: found.pop(3),
            "a missing language called invalid": lambda found, runs: found[3].update(audit="html-lang-valid"),
            "a missing title made up": lambda found, runs: found.append(
                dict(status="FAIL", rule="state-orientation", where="document", audit="document-title")),
            "a ratio rounded up": lambda found, runs: runs[0].update(ratio=4.5),
            "a lost sample": lambda found, runs: runs.pop(2),
        }
        for name, change in wrong.items():
            with self.subTest(name):
                report = deepcopy(self.report)
                change(report["findings"], report["observations"]["text_runs"])
                with self.assertRaisesRegex(ValueError, "disagree"):
                    self.recheck(report)


# Hidden in a way that a sampler could take for a note for screen readers. The text is there to read.
FAINT = "color:#ccc"
SHOWN = {
    "clip without a position": ("", f'<p style="clip:rect(0 0 0 0);{FAINT}">private</p>'),
    "a closed box around positioned text": ("", f'<div style="height:0;overflow:hidden"><p style="position:absolute;{FAINT}">private</p></div>'),
    "opacity on an element without a box": ("", f'<div style="display:contents;opacity:0"><p style="{FAINT}">private</p></div>'),
    "a field named after its parent": ("", '<output form="f" name="parentElement" style="position:absolute;width:1px;height:1px;'
                                          f'overflow:hidden"></output><form id="f"><p style="{FAINT}">private</p></form>'),
    "fields named after the sampler's own calls": ("", '<form name="fonts"></form><form name="title"></form><img name="body"><form>'
                                                   + "".join(f'<input name="{name}">' for name in (
                                                       "children", "childNodes", "closest", "getBoundingClientRect", "matches", "nodeType"))
                                                   + f'<p style="{FAINT}">private</p></form>'),
}
UNREAD = {
    "a margin around a closed box": ("p {width:1px;height:1px;overflow:clip;overflow-clip-margin:300px;white-space:nowrap}", "<p>private</p>"),
    "a box closed in one direction": ("p {height:1px;overflow:clip visible}", "<p>private</p>"),
    "words before an element without a size": ("p {height:0;margin:0} p::before {content:'private'}", "<p></p>"),
    "words before an element off the page": ("p {position:absolute;left:-900px} p::before {content:'private';position:fixed;left:20px;top:90px}", "<p></p>"),
    "a closed shadow root": ("", '<div><template shadowrootmode="closed"><p>private</p></template></div>'),
    "words in a list marker": ("li {list-style-type:'private '}", "<ul><li></li></ul>"),
    "a marker with its own content": ("li::marker {content:'private '}", "<ul><li></li></ul>"),
    "a familiar marker with new words": ("@counter-style lower-roman {system:cyclic; symbols:'private'} li {list-style-type:lower-roman}",
                                         "<ol><li></li></ol>"),
}
UNSEEN = {
    "a note for screen readers": ("p {position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}", "<p>private</p>"),
    "text off the page": ("p {position:absolute;left:-900px}", "<p>private</p>"),
    "a closed menu": ("", "<div hidden><p>private</p></div>"),
    "a closed answer": ("", "<details><summary></summary>private</details>"),
    "a disabled button": ("", "<button disabled>private</button>"),
    "a disabled field": ("", "<textarea disabled>private</textarea>"),
}

# What may change the colours behind or in front of text, with the reason given. Guessing past one could report a
# colour that nobody sees.
UNSURE = {
    "opacity": ("p {opacity:.9}", "composited"),
    "a filter": ("body {filter:grayscale(1)}", "composited"),
    "a filter on what is behind": ("p {backdrop-filter:blur(2px)}", "composited"),
    "a blend mode": ("p {mix-blend-mode:multiply}", "composited"),
    "a mask": ("p {mask-image:linear-gradient(#000,#0000)}", "composited"),
    "a clip path": ("p {clip-path:inset(0)}", "composited"),
    "a turn": ("p {transform:rotate(1deg)}", "composited"),
    "an animation": ("p {animation:fade 9s}", "composited"),
    "text sent behind its own card": ("body {background:#fff;border:1px solid} p {position:relative;z-index:-1}", "covered"),
    "an inner shadow on its own box": ("p {background:#fff;box-shadow:inset 0 0 40px #000}", "composited"),
    "a first line of its own": ("p::first-line {color:#ccc}", "first-line"),
    "a first letter of its own": ("p::first-letter {background:#222}", "first-letter"),
    "a gradient": ("p {background:linear-gradient(#fff,#222)}", "non-flat"),
    "a picture behind the text": ("p {background:url(paper.png) no-repeat 0 0 / 40px}", "non-flat"),
    "a repeated picture": ("p {background:url(paper.png) 100% 0 / 12px}", "non-flat"),
    "a background only behind the letters": ("p {background:#222;background-clip:text}", "non-flat"),
    "a text shadow": ("p {text-shadow:0 0 2px #fff}", "text style"),
    "a fill of its own": ("p {-webkit-text-fill-color:#ccc}", "text style"),
    "an outline around letters": ("p {-webkit-text-stroke:1px #ccc}", "text style"),
    "text past its own background": ("p {width:20px;background:#eee;white-space:nowrap}", "outside its box"),
    "a painted box from ::before": ("p {position:relative} p::before {content:'';position:absolute;inset:0;background:#222}", "generated"),
    "an animated transparent frame": ("p::before {content:'';background:black;opacity:0;animation:fade 9s infinite}", "generated"),
    "words from ::after on top": ("p::after {content:'NEW';position:absolute;left:16px}", "generated"),
    "words from ::after over the text": ("p {position:relative} p::after {content:'NEW';position:absolute;left:0}", "generated"),
    "words from ::before pulled back": ("p::before {content:'NEW';margin-right:-40px}", "generated"),
    "a border picture": ("p {position:relative} p::before {content:'';position:absolute;inset:0;"
                         "border:20px solid transparent;border-image:linear-gradient(#000,#000) 1}", "generated"),
}
# None of these can, so the text is measured: its colour and what is behind it.
SURE = {
    "a colour in oklch()": ("p {color:oklch(0.5 0 0);background:oklch(1 0 0)}", ("#636363", ["#ffffff"])),
    "a colour in lab() that is half clear": ("p {color:lab(0 0 0 / .5)}", ("#00000080", ["#ffffff"])),
    "a colour in color()": ("p {color:color(srgb .2 .2 .2)}", ("#333333", ["#ffffff"])),
    "an inner shadow behind an opaque card": ("body {box-shadow:inset 0 0 40px #000} p {background:#eee}", ("#222222", ["#eeeeee"])),
    "a thin inner edge": ("p {padding:9px;background:#eee;box-shadow:inset 0 0 0 1px #222, inset 0 0 40px #0000}", ("#222222", ["#eeeeee"])),
    "a colour that stops at the border": ("p {padding:9px;border:2px solid;background:#eee padding-box}", ("#222222", ["#eeeeee"])),
    "a box that has only moved": ("p {transform:translateX(9px);translate:0 9px}", ("#222222", ["#ffffff"])),
    "text that the pointer passes through": ("body {pointer-events:none}", ("#222222", ["#ffffff"])),
    "an icon beside the text": ("p {padding-right:20px;background:url(icon.svg) no-repeat 100% 50% / 12px}", ("#222222", ["#ffffff"])),
    "a line from ::after under the text": ("p {position:relative;padding:9px} p::after {content:'';position:absolute;left:0;bottom:0;"
                                           "width:100%;height:2px;background:#222}", ("#222222", ["#ffffff"])),
    "a badge from ::after beside the text": ("p {position:relative} p::after {content:'NEW';position:absolute;right:0}", ("#222222", ["#ffffff"])),
    "an arrow from ::after beside the text": ("p {position:relative;padding-right:30px} p::after {content:'';position:absolute;right:9px;top:8px;"
                                             "width:8px;height:8px;border:solid;border-width:2px 2px 0 0;transform:rotate(45deg)}", ("#222222", ["#ffffff"])),
    "a frame from ::after around the text": ("p {position:relative;padding:9px} p::after {content:'';position:absolute;inset:0;border:1px solid;"
                                             "box-shadow:0 0 #0000}", ("#222222", ["#ffffff"])),
    "::before that only clears a float": ("p::before, p::after {content:' ';display:table}", ("#222222", ["#ffffff"])),
    "an idle transparent overlay": ("p::before {content:'';position:absolute;inset:0;background:black;opacity:0;transition:opacity 1s}",
                                    ("#222222", ["#ffffff"])),
    "words from ::before in their own place": ("p::before {content:'New: ';color:#ccc}", ("#222222", ["#ffffff"])),
    "a fixed bar over a painted box": ("p {position:fixed;top:0;left:0;right:0;background:#eee} body::after {content:none} "
                                       "div {position:absolute;inset:0 0 auto;height:90px;background:#222}", ("#222222", ["#eeeeee"])),
}
# By default an omitted photo without a size takes no room, but in use this text can lie on it.
ON_A_PHOTO = {
    "text placed by itself": "div {position:relative} p {position:absolute;top:40px}",
    "text in the same cell": "div {display:grid} div > * {grid-area:1/1}",
    "text across the same cells": "div {display:grid} img {grid-area:1/1/3/3} p {grid-row:2;grid-column:1/-1}",
    "text pulled up": "p {margin-top:-40px}",
    "text moved up": "p {position:relative;top:-40px}",
    "text shifted up": "p {transform:translateY(-40px)}",
    "text in a fixed bar": "p {position:fixed;top:0}",
    "a photo behind": "div {position:relative} img {position:absolute;top:0;left:0}",
    "a percentage shift hidden by the empty box": "div {display:flex} img {width:auto;transform:translateX(100%)}",
    "a fixed inset doesn't set intrinsic dimensions": "img {position:fixed;inset:0;width:auto}",
    "a move along a column": "div {display:flex;flex-direction:column} img {transform:translateY(20px)}",
    "a photo that pulls the text up": "img {display:block;margin-bottom:-40px}",
    "a photo with only a height": "div {position:relative} img {width:auto;height:90px} p {position:absolute;left:0}",
}
# Here it can't, so the text is measured.
BESIDE_A_PHOTO = {
    "text below": "",
    "text around it": "img {float:left;width:auto}",
    "a vertically aligned icon in a row": "div {display:flex;align-items:center} img {width:auto;transform:translateY(2px)}",
    "text in a cell of its own": "div {display:grid} img {grid-area:1/1} p {grid-area:2/1}",
    "text in an area of its own": "div {display:grid;grid-template:'photo' 'words'} img {grid-area:photo} p {grid-area:words}",
    "text on a card of its own": "div {position:relative} p {position:absolute;background:#fff}",
    "text placed in a box of its own": "p {position:relative;height:30px} b {position:absolute;top:0;left:0}",
    "a photo pulled up a little": "img {display:block;margin-bottom:-3px} p {padding-top:3px}",
    "a hidden photo": "div {position:relative} img {display:none} p {position:absolute}",
}
# A low ratio that may still be fine, so it can't be a FAIL. No evidence could clear one.
DOUBTFUL = {
    "the label around a disabled field": ("<label style='{}'>Name <input disabled></label>", "label of a disabled field"),
    "the label of a disabled field": ("<label for=a style='{}'>Name</label><input id=a disabled>", "label of a disabled field"),
    "text that names a disabled field": ("<span id=n style='{}'>Name</span><input aria-labelledby=n disabled>", "label of a disabled field"),
    "decoration": ("<p aria-hidden=true style='{}'>01</p>", "hidden from assistive technology"),
    "the name of an icon": ("<span style=\"{};font-family:'Material Icons'\">delete</span>", "possible symbol"),
    "text for people without scripts": ("<noscript><p style='{}'>Turn on scripts</p></noscript>", "without scripts"),
    "a page without its stylesheet": ("<link rel=stylesheet href=gone.css><p style='{}'>Text</p>", "stylesheet is missing"),
    "a stylesheet on another host": ("<link rel=stylesheet href=https://example.org/a.css><p style='{}'>Text</p>", "stylesheet is missing"),
    "a stylesheet that another host adds": ("<style>@import 'https://example.org/a.css'</style><p style='{}'>Text</p>", "stylesheet is missing"),
}

# Faults in the markup, by the code that their finding carries.
FAULTS = {
    "button-name": ["<button></button>", "<button><svg aria-hidden=true><title>Close</title></svg></button>",
        "<button><span aria-hidden=true>×</span></button>", "<button><img src=x.png alt=''></button>", "<button aria-label=' '></button>",
        "<button aria-label='   '></button>", "<button disabled></button>",
        "<style>i::before {content:'\\f00d'}</style><button><i></i></button>", "<details open><summary></summary>Text</details>"],
    "input-button-name": ["<input type=button>", "<input type=submit value=''>"],
    "input-image-alt": ["<input type=image src=go.png>"],
    "link-name": ["<a href=/x></a>", "<a href=/x><img src=x.png alt=''></a>", "<a href=/x><svg></svg></a>"],
    "aria-command-name": ["<span role=link tabindex=0></span>", "<div role=button tabindex=0></div>",
        "<div role=menu><div role=menuitem></div></div>"],
    "aria-required-attr": ["<div role=checkbox tabindex=0>Milk</div>", "<div role=slider tabindex=0 aria-label=Volume></div>",
        "<div role=switch tabindex=0>On</div>", "<div role=heading>Title</div>"],
    "aria-hidden-focus": ["<div aria-hidden=true><a href=/x>Go</a></div>", "<button aria-hidden=true>Go</button>",
        "<div aria-hidden=true><div tabindex=0>Go</div></div>"],
    "aria-roles": ["<div role=buton>Go</div>", "<div role=widget>Go</div>"],
    "aria-valid-attr": ["<p aria-lable=Go>Go</p>"],
    "ambiguous-aria-ref": ["<label for=a>Name</label><input id=a><input id=a aria-label=Two>",
        "<p id=b>One</p><p id=b>Two</p><input aria-label=x aria-describedby=b>"],
    "label": ["<input>", "<textarea></textarea>", "Name <input type=text>", "<label><input type=checkbox></label>",
        "<label for=b>Name</label><input id=a><span id=b></span>", "<input type=password>"],
    "select-name": ["<select><option>One</select>"],
    "aria-input-field-name": ["<div role=textbox contenteditable tabindex=0></div>",
        "<div role=listbox tabindex=0><div role=option>One</div></div>", "<div role=slider aria-valuenow=1 tabindex=0></div>"],
    "aria-toggle-field-name": ["<div role=checkbox aria-checked=true tabindex=0></div>",
        "<div role=radio aria-checked=true tabindex=0></div>"],
    "placeholder-only": ["<input placeholder=Email>", "<textarea placeholder=Note></textarea>",
        "<form role=search><input placeholder=Search></form>"],
    "image-alt": ["<img src=x.png>", "<img src=x.png width=40 height=40>",
        "<div role=img style='width:9px;height:9px;background:red'></div>", "<a href=/x>Home <img src=x.png></a>"],
    "svg-img-alt": ["<svg role=img width=9 height=9><path d='M0 0h9v9z'/></svg>"],
    "object-alt": ["<object data=x.svg width=9 height=9></object>"],
    "video-caption": ["<video src=x.mp4></video>", "<video controls><source src=x.mp4><track kind=chapters src=c.vtt></video>"],
    "frame-title": ["<iframe src=about:blank></iframe>", "<iframe srcdoc='<title>Map</title>Map'></iframe>"],
    "list": ["<ul><div>One</div></ul>", "<ul><li>One<li>Two</li><a href=/x>Three</a></ul>", "<ol>Loose<li>One</ol>",
        "<ul><li>One</li><ul><li>Two</ul></ul>"],
    "listitem": ["<div><li>One</div>", "<section><div><li>One</div></section>"],
    "definition-list": ["<dl><p>Loose</p><dt>A<dd>B</dl>", "<dl><p>Only words</p></dl>"],
    "dlitem": ["<div><dt>A</dt><dd>B</dd></div>"],
    "td-headers-attr": ["<table><tr><th id=a>A<tr><td headers=b>1</table>",
        "<p id=c>x</p><table><tr><th id=a>A<tr><td headers='a c'>1</table>"],
    "heading-order": ["<h1>One</h1><h3>Three</h3>", "<h2>Two</h2><h5>Five</h5>"],
    "no-heading": ["<p style='max-width:600px'>" + "word " * 120],
    "link-text": ["<a href=/x>Click here</a>", "<p>For prices, see <a href=/x>here</a>.</p>", "<a href=/x>https://example.org/a/b</a>",
        "<a href=/x>Read more…</a>"],
    "broken-fragment": ["<a href=/x>Home</a><a href=#gone>Part two</a>", "<a href=/x>Home</a><a href=#gone>Skip the table</a>"],
    "skip-link": ["<a href=#main>Skip to content</a><a href=/x>Home</a><main id=content>Text</main>",
        "<style>.s {position:absolute;left:-999px}</style><a class=s href=#main>Zum Inhalt</a><a href=/x>Home</a>"],
    "meta-refresh": ["<meta http-equiv=refresh content=300><p>Text</p>", "<meta http-equiv=Refresh content='30; url=/next'><p>Text</p>"],
    "link-in-text-block": [
        "<style>a {text-decoration:none;color:#333}</style><p style='color:#000'>Read the long guide <a href=/x>before</a> you start.</p>",
        "<style>a {text-decoration:none;color:#333}</style><p style='color:#000'>Read the long <i style='font-style:normal'><a href=/x>guide</a></i> before you start.</p>"],
    "accesskeys": ["<button accesskey=s>Save</button><button accesskey=S>Send</button>"],
    "paste-preventing-inputs": ["<label>Card <input onpaste='return false'></label>",
        "<label>Card <input onpaste='event.preventDefault();'></label>",
        "<form onpaste='return false;'><label>Card <input></label></form>"],
    "tabindex": ["<button tabindex=3>Go</button>"],
    "clickable-non-control": ["<div onclick='go()'>Act</div>", "<div style='cursor:pointer'>Act</div>"],
    "forced-colors-boundary": ["<button style='background:#1d4ed8;color:#fff;border:0;outline:none'>Save</button>"],
    "media-aspect-distorted": [
        "<img src=x.png alt=Chart width=100 height=100 style='width:220px;height:80px'>",
        "<svg viewBox='0 0 100 100' preserveAspectRatio='none' style='width:220px;height:80px'><rect width=100 height=100 fill='#1d4ed8'/></svg>",
    ],
    "value-hierarchy-flat": [
        "<div><button style='background:#007a5a;color:#fff;border:1px solid #000;height:36px;font-weight:400'>Save</button>"
        "<button style='background:#b84b00;color:#fff;border:1px solid #000;height:36px;font-weight:400'>Stop</button></div>",
    ],
    "scrollable-region-focusable": ["<div style='width:120px;height:60px;overflow:auto'><div style='height:200px'>Long</div></div>"],
    "dead-control": ["<a href='javascript:void(0)'>Dead</a>"],
    "silent-truncation": ["<div style='width:80px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis'>Very long clipped label text</div>"],
    "reading-order-diverged": ["<div style='display:flex;flex-direction:row-reverse'><span>A</span><span>B</span></div>"],
    "tight-line-height": ["<p style='font-size:16px;line-height:1.1;width:260px'>This paragraph wraps across multiple lines with cramped leading that makes scanning hard for readers.</p>"],
    "wide-prose-measure": ["<p style='font-size:16px;line-height:1.5;width:1100px'>This long paragraph intentionally spans far wider than ninety-five characters per line across a full desktop container so readers lose their place returning to the left edge at the end of every long line of text.</p>"],
    "cramped-line-box": ["<div style='font-size:16px;line-height:0.8;overflow:hidden'>Cramped</div>"],
    "non-tabular-table-numbers": ["<table><tbody><tr><td>100</td></tr><tr><td>250</td></tr><tr><td>999</td></tr></tbody></table>"],
    "missing-overscroll-containment": ["<dialog open tabindex='0' style='height:60px;overflow:auto;overscroll-behavior:auto'><div style='height:200px'>Modal body</div></dialog>"],
}
# A script could still add what these lack.
ABSENT = {
    "button-name", "input-button-name", "input-image-alt", "link-name", "aria-command-name", "aria-required-attr", "aria-hidden-focus",
    "label", "select-name", "aria-input-field-name", "aria-toggle-field-name", "placeholder-only", "image-alt", "svg-img-alt",
    "object-alt", "frame-title", "skip-link", "scrollable-region-focusable"
}
# These need a person's judgement.
DOUBTS = {
    "video-caption", "heading-order", "no-heading", "link-text", "broken-fragment", "tabindex",
    "clickable-non-control", "forced-colors-boundary", "media-aspect-distorted", "value-hierarchy-flat",
    "silent-truncation", "reading-order-diverged", "tight-line-height", "wide-prose-measure", "cramped-line-box",
    "non-tabular-table-numbers", "missing-overscroll-containment",
}
# Near misses: nothing is wrong with these, or nobody can be sure.
FINE = [
    "<button>Close</button>", "<button aria-label=Close></button>", "<button title=Close></button>",
    "<button><img src=x.png alt=Close></button>", "<button><svg><title>Close</title></svg></button>",
    "<button aria-labelledby=t></button><p id=t>Close</p>", "<label for=b>Close</label><button id=b></button>",
    "<style>button::before {content:'Close'}</style><button></button>", "<button hidden></button>", "<div inert><button></button></div>",
    "<div aria-hidden=true><button tabindex=-1></button></div>", "<button style='display:none'></button>",
    "<noscript><button></button><img src=x.png></noscript>", "<button><span style='display:none'>Close</span></button>",
    "<input type=submit>", "<input type=reset>", "<input type=button value=Go>", "<input type=hidden>", "<input type=image alt=Go src=x>",
    "<a name=part></a>", "<a id=part></a>", "<a href=/x><span aria-label=Home></span></a>",
    "<a href=/x aria-hidden=true tabindex=-1></a>", "<div role=checkbox aria-checked=false tabindex=0>Milk</div>",
    "<label><input type=checkbox role=switch>On</label>", "<h2 role=heading>Title</h2>", "<div role='doc-chapter'>x</div>",
    "<div role='none presentation'>x</div>", "<p role={{role}}>x</p>", "<div role='text button' tabindex=0>x</div>", "<p aria-labeledby=t>x</p>",
    "<p id=b>One</p><p id=b>Two</p>", "<label>Name <input></label>", "<label for=a>Name</label><input id=a>", "<input aria-label=Name>",
    "<input title=Name>", "<span id=s>Name</span><input aria-labelledby=s placeholder=Ana>",
    "<label for=a><img src=x alt=Name></label><input id=a>", "<div role=combobox aria-expanded=false><input aria-label=City></div>",
    "<img src=x alt=''>", "<img src=x alt>", "<img src=x alt=Dog>", "<img src=x role=presentation>", "<img src=x title=Dog>",
    "<img src=x width=1 height=1>", "<figure><img src=x><figcaption>Dog</figcaption></figure>", "<svg><path d='M0 0h9'/></svg>",
    "<svg role=img aria-label=Dog></svg>", "<svg role=img><title>Dog</title></svg>", "<object data=x>Dog</object>",
    "<video muted autoplay loop controls src=x></video>", "<video><track src=c.vtt></video>", "<iframe title=Map src=about:blank></iframe>",
    "<iframe src=about:blank style='display:none'></iframe>", "<iframe src=about:blank width=1 height=1></iframe>",
    "<iframe src=about:blank tabindex=-1></iframe>", "<ul><li>One</li><script></script><template></template></ul>",
    "<ul><li>One</li><div></div></ul>", "<menu><li>One</menu>", "<ul role=tablist><li role=tab>One</li></ul>",
    "<x-list><li>One</li></x-list>", "<div role=list><li>One</li></div>", "<ul role=menu><div>Head</div><li role=menuitem>One</li></ul>",
    "<ul><li>One</li><x-more>More</x-more></ul>", "<dl><dt>A<dd>B</dl>", "<dl><div><dt>A<dd>B</div></dl>",
    "<ul><li>One<ul><li>Two</ul></ul>", "<ul><li>One</li><div><li>Two</li></div></ul>", "<ul><div><div><li>One</li></div></div></ul>",
    "<table><tr><th id=a>A<tr><td headers=a>1</table>", "<h1>A</h1><h2>B</h2><h3>C</h3><h1>D</h1>", "<h3>A</h3><h4>B</h4>",
    "<h1>A</h1><h4 hidden>B</h4><h2>C</h2>", "<p>Short page</p>", "<a href=/x>Prices</a>",
    "<a href=/x aria-label='More about prices'>More</a>", "<a href=/x>Here come the prices</a>", "<a href=/top>Top</a><a href=#top>Top</a>",
    "<a href=#p>Part</a><h2 id=p>Part</h2>", "<a href=#old>Old</a><a name=old></a>", "<a href=#%C3%A9t%C3%A9>Summer</a><p id=été>x</p>",
    "<a href=#/route>Route</a><a href=#!/x>Route</a>", "<base href=https://example.org/><a href=#part>Part</a>",
    "<a href=#menu role=button>Menu</a>", "<a href=#main>Skip to content</a><a href=/x>Home</a><main id=main>Text</main>",
    "<meta http-equiv=refresh content=90000><p>Text</p>", "<noscript><meta http-equiv=refresh content=5></noscript><p>Text</p>",
    "<style>a {text-decoration:none;color:#333}</style><p style='color:#000'>Read the long guide <u><a href=/x>before</a></u> you start.</p>",
    "<p>Read the long guide <a href=/x>before</a> you start.</p>", "<img src=s.gif width=0 height=10>",
    "<a href=/x aria-describedby=d>More</a><p id=d>Prices</p>", "<a href=/x>Link</a>",
    "<style>a {text-decoration:none;color:#333}</style><p style='color:#000'><a href=/x>A long title</a> <em>by one of our own writers</em></p>",
    "<style>a {text-decoration:none;color:#333}</style><p style='color:#000'>Read the long guide <b><a href=/x>before</a></b> you start.</p>",
    "<style>a {text-decoration:none;color:#333}</style><p style='color:#000'>Read the long guide <a href=/x><u>before</u></a> you start.</p>",
    "<style>a {text-decoration:none;color:#333;border-bottom:1px solid}</style><p style='color:#000'>Read the long guide <a href=/x>before</a> you start.</p>",
    "<style>a {text-decoration:none;color:#333}</style><nav style='color:#000'><a href=/x>Guide</a> <a href=/y>Prices</a></nav>",
    "<style>a {text-decoration:none;color:#06c}</style><p style='color:#000'>Read the long guide <a href=/x>before</a> you start.</p>",
    "<style>a {text-decoration:none;color:inherit}</style><p style='color:#000'>Read the long guide <a href=/x>before</a> you start.</p>",
    "<button accesskey=s>Save</button><button accesskey=s hidden>Send</button><button accesskey=n>New</button>",
    "<label>Card <input onpaste='track(event)'></label>", "<label>Card <input onpaste='return false' readonly></label>",
    "<button tabindex=0>Go</button><p tabindex=-1>x</p>"
]


# The command line and the Audit page run one engine, so they must agree on each of these.
PAGES = {
    "the page with faults": re.search(r"const SAMPLE = `(.*?)`;", (ROOT / "examples/audit.js").read_text(encoding="utf-8"), re.S)[1],
    "faint text": page(".a {color:#777} .b {color:#999;font-size:24px} .c {font-size:18.66px;font-weight:700;color:#8a8a8a}",
                       '<p class="a">Below</p><p class="b">Large</p><p class="c">Nearly large</p><p style="color:#00000080">Tint</p>'),
    "gradients and effects": page("""
        .a {background:linear-gradient(#fff,#ccc)} .b {background:url(paper.png)} .c {opacity:.5} .d::before {content:"New "}
        .e {filter:blur(0)} .f {text-shadow:0 1px red} .g {transform:translateZ(0)} .h {animation:spin 1s} .i::after {content:counter(n)}
        .j {mask-image:url(mask.svg)} .k {clip-path:path("M0 0h9v9z")}""", "".join(f'<p class="{name}">Text</p>' for name in "abcdefghijk")),
    "glyphs": page("", '<p><b style="color:#3a3">●</b> On</p><p><b style="color:#bbb">✕</b> Off</p><p style="color:#999">Read <a href="#">this</a>.</p>'
                       '<button style="border:0;background:#fff;color:#999;width:48px;height:48px">X</button>'),
    "native and authored buttons": page("button {width:99px;height:40px} .own {color:#999;background:#fff;border:1px solid} .square {border-radius:0}",
                                        '<button>Native</button><button class="own">Own</button><button class="square">Square</button>'
                                        "<button disabled>Off</button>"),
    "native inactivity and uncertain actions": page(
        "button {display:block;width:160px;height:44px;border:0;color:#aaa;background:white}",
        '<button disabled>Inactive</button><button>Active</button><button aria-disabled="true">Pending</button>'
        '<p hidden>Hidden</p><a href="javascript:void(0)" onclick="toggle_search()">Search</a>'
        '<a href="javascript:open_help()">Help</a>'),
    "labels with more than one purpose": page(
        "button {appearance:none;display:block;font:inherit;background:none;border:0;padding:0}"
        ".ink {display:block;color:#aaa;background:white;padding:4px}",
        '<div aria-hidden=true><button class=ink id=save>Save changes</button></div>'
        '<button aria-label="Pay now"><span class=ink id=pay aria-hidden=true>Pay now</span></button>'
        '<label for=locked aria-disabled=true><span class=ink id=old>Old address</span>'
        '<a class=ink id=edit href="/edit">Change address</a></label>'
        '<input id=locked disabled aria-labelledby="shared street" aria-describedby="help">'
        '<span id=shared aria-hidden=true><span class=ink id=city>City</span></span>'
        '<label class=ink id=street for=current>Street</label><input id=current aria-labelledby=shared>'
        '<span class=ink id=help aria-hidden=true>Verify your address first</span>'
        '<button class=ink id=pending aria-disabled=true aria-labelledby=shared>Confirm</button>'
        '<span class=ink id=mark aria-hidden=true>Watermark</span>'
        '<button aria-label=Next><span class=ink id=arrow aria-hidden=true>&gt;</span></button>'),
    "inset search submit": page(
        "form {position:relative;width:300px} input {width:100%;height:44px;box-sizing:border-box;padding-right:44px}"
        "button {position:absolute;right:0;top:0;width:44px;height:44px}",
        '<form role="search"><input type="text" aria-label="Query"><button type="submit">Go</button></form>'),
    "links in sentences": page("nav a {margin-right:8px}", '<nav><a href="#">Guide</a><a href="#">Prices</a></nav>'
                               '<p>Read the <a href="#">long guide</a> before you <a href="#">start</a>.</p>'),
    "cut-off text and a wide box": page(".cut {white-space:nowrap;overflow:hidden} .wide {min-width:900px}",
                                        '<div class="cut">' + "word " * 30 + '</div><div class="wide">Wide</div>'),
    "a long page": page("", '<p>Top</p><script type="text/plain"></script><div style="height:3000px"></div><p style="color:#999">Low</p>'
                            '<div style="height:9000px"></div><p>Lost</p>'),
    "a dark scheme": page(":root {color-scheme:light dark} .b {color:light-dark(#222,#444)} "
                          "@media (prefers-color-scheme:dark) {html {background:#000} body {color:#333}}",
                          '<p>Text</p><p class="b">Switch</p><button>Native</button>'),
    "no language or title": "<!doctype html><style>html {background:#fff}</style><p>Text</p>",
    "scripts": "<!doctype html><style>html {background:#fff}</style><p>Text</p><script>document.title = 'x'</script><p>After</p>",
    "a wide layout and a zoom restriction": page("", "<p>Text</p>").replace("width=device-width", "width=1024, user-scalable=no"),
    "two viewport tags": page("", "<p>Text</p>", '<title>T</title><meta name="viewport" content="user-scalable=no">'),
    "missing viewport separator": page("", "<p>Text</p>").replace(
        "width=device-width", "width=device-width, minimum-scale=1.0 maximum-scale=1.6, user-scalable=1"),
    "nothing that can be measured": page("body {background:linear-gradient(#fff,#ccc)}", '<p>Text</p><p>More</p><input><a href="#">Go</a>'),
    "hidden focus stops": page(".away {position:absolute;left:-900px} .note {position:absolute;width:1px;height:1px;overflow:hidden}",
                               '<p>Text</p><div class="away"><a href="#">Menu</a></div><a class="note" href="#">Skip</a>'
                               '<a class="note" href="#" tabindex="-1">Not a stop</a><p hidden>Hidden</p>'
                               '<button aria-label="Close" style="width:200px;height:48px;background:#fff">Reset view</button>'),
    "fields": page("", '<label>Name <input></label><label>Email <input type="email"></label><input type="checkbox">'
                       "<select><option>One</option></select><textarea></textarea><input type=submit><input disabled>"),
    "glass over a picture, and a dark scheme": page(
        ":root {color-scheme:light dark} body {margin:0} .bar {position:sticky;top:0;background:#ffffff66;backdrop-filter:blur(8px)} "
        ".photo {height:900px;background:url(sea.jpg)} @media (prefers-color-scheme:dark) {html {background:#000} body {color:#ddd}}",
        '<div class="bar">Next train</div><div class="photo"></div><p>Text</p>'),
    "soft cards": page("html, .card {background:#e0e0e0} .card {width:200px;margin:40px;padding:20px;box-shadow:9px 9px 16px #bebebe,-9px -9px 16px #fff}",
                       '<div class="card">One</div><div class="card">Two</div><p>🚀 <span style="opacity:.5">Text</span></p>'),
    "pictures in controls": page("", '<p>Text</p><a href="#"><img src=a.png></a><a href="#"><img src=a.png alt="Home" width=90 height=40></a><button><img src=a.png alt="Go"></button>'
                                 '<input type=image src=a.png alt=Go><a href="#"><img src=a.png alt="" width=16 height=16> Home</a>'),
    "a tick box, a skip link and folded details": page(".skip {position:absolute;left:-9999px} .skip:focus {left:0}",
                                                       '<a class="skip" href="#main">Skip</a><main id="main"><label style="display:block;padding:12px"><input type="checkbox"> '
                                                       "I agree</label><details><summary>More</summary><p>Folded</p></details></main>"),
    "a language that isn't one": page("", "<p>Text</p>").replace('lang="en"', 'lang="en_US"'),
    "a section on its own": "<style>section {background:#fff}</style><section><p style='color:#999'>Low</p><a href=#prices>Prices</a></section>",
    "a missing stylesheet": page("", "<link rel=stylesheet href=gone.css><p>Read the <a href='#'>guide</a>.</p><button></button>", "<title>T</title>"),
    "a label off centre": page("button {width:220px;height:44px;border:0;background:#eee;font:16px/20px Arial;padding:0 0 16px}",
                               "<button>Set baseline</button>"),
    "text that may be exempt": page("", "".join(body.format("color:#bbb") for body, why in DOUBTFUL.values() if "stylesheet" not in why)),
    # A skip link has to come first.
    "every fault in the markup": page("", FAULTS["skip-link"][0] + "".join(body for bodies in FAULTS.values() for body in bodies)),
    "ai-slop static faults": page("", "<main><h1>Demo</h1><div role='button'>Save</div>"
                                      "<a href='#p'><span>Plan</span><button type='button'>Pick</button></a>"
                                      "<button type='button' aria-expanded='false' aria-controls='ep'>More</button><div id='ep'>Open</div>"
                                      "<button type='button' onclick=\"alert('Soon')\">Stub</button>"
                                      "<p>[object Object]</p><img src='https://via.placeholder.com/80x60' width='80' height='60' alt='Team'>"
                                      "<section id='p'><h2>P</h2></section></main>"),
    "colours in other spaces": page("", "".join(f"<p style='{css[3:-1]}'>Text</p>" for css, _ in SURE.values() if "(" in css and "::" not in css)),
    "a panel that scrolls": page(".panel {height:60px;overflow:auto} button {width:14px;height:14px;padding:0}",
                                 '<div class="panel"><p>Top</p><div style="height:2000px"></div><button aria-label="Delete">x</button></div>'),
    "overlay, heatmap and announcements": page(
        ".clip-box {position:relative;width:120px;height:40px;overflow:hidden} "
        ".pop {position:absolute;left:0;top:0;width:220px;height:80px;background:#fff;border:1px solid #111} "
        ".hm {display:grid;grid-template-columns:repeat(3,24px);gap:0;width:72px} .hm > div {height:24px}",
        '<div class="clip-box"><div class="pop" role="menu"><div role="menuitem">Action</div></div></div>'
        '<div class="hm">'
        '<div style="background:#fde0dd"></div><div style="background:#fa9fb5"></div><div style="background:#c51b8a"></div>'
        '<div style="background:#f7fcb9"></div><div style="background:#addd8e"></div><div style="background:#31a354"></div>'
        '<div style="background:#deebf7"></div><div style="background:#9ecae1"></div><div style="background:#3182bd"></div></div>'
        '<form><label for="em">Email</label><input id="em" aria-invalid="true" aria-errormessage="em-err">'
        '<p id="em-err" class="field-error">Enter a valid email address</p></form>',
    ),
    "spacing, hollow controls and sticky overlays": page(
        ".clip {height:20px;line-height:1.1;overflow:hidden} .bar {position:fixed;top:0;left:0;width:200px;height:60px;background:#fff;z-index:2} "
        ".cov {position:absolute;top:10px;left:10px;width:80px;height:36px}",
        '<div class="bar">Header</div><button class="cov">Covered</button>'
        '<div class="clip">Short label</div>'
        '<div style="cursor:pointer">Fake button</div><span onclick="go()">Act</span>'),
    "perturbations and visual geometry": page(
        ".zclip {height:26px;line-height:1.2;overflow:hidden;font-size:16px} "
        ".borderless {background:#1d4ed8;color:#fff;border:0;outline:none;padding:8px 14px;font-weight:400} "
        ".huea {background:#007a5a;color:#fff;border:0;padding:8px 14px;height:36px;font-weight:400} "
        ".hueb {background:#b84b00;color:#fff;border:0;padding:8px 14px;height:36px;font-weight:400} "
        ".ovwrap {position:relative;height:60px} .ova {position:absolute;left:0;top:0;width:80px;height:40px} "
        ".ovb {position:absolute;left:40px;top:10px;width:80px;height:40px} "
        ".darkbox {background:#050505;color:#ffffff;padding:8px}",
        '<div class="zclip">Zoom clip</div>'
        '<button class="borderless">Flat fill</button>'
        '<div><button class="huea">Save</button><button class="hueb">Stop</button></div>'
        '<img src="chart.png" width="100" height="100" style="width:220px;height:80px" alt="Chart">'
        '<div class="ovwrap"><button class="ova">First</button><button class="ovb">Second</button></div>'
        '<div class="darkbox"><p>Bright ink on near black</p></div>'),
    "llm flaws and typography hygiene": page(
        ".scr {width:120px;height:60px;overflow:auto;border:1px solid #ccc} "
        ".ellip {width:80px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} "
        ".rev {display:flex;flex-direction:row-reverse} "
        ".tight {font-size:16px;line-height:1.1;width:260px} "
        ".widep {font-size:16px;line-height:1.5;width:1100px} "
        ".cramp {font-size:16px;line-height:0.8;overflow:hidden} "
        "dialog {height:60px;overflow:auto;overscroll-behavior:auto}",
        '<div class="scr"><div style="height:200px">Scrollable text without focus stop</div></div>'
        '<a href="javascript:void(0)">Dead link</a>'
        '<div class="ellip">Very long text that gets silently cut off with ellipsis</div>'
        '<div class="rev"><span>Second</span><span>First</span></div>'
        '<p class="tight">This paragraph contains enough words to wrap across multiple lines with cramped leading that makes scanning hard for readers.</p>'
        '<p class="widep">This long paragraph intentionally spans far wider than ninety-five characters per line across a full desktop container so readers lose their place returning to the left edge at the end of every long line of text.</p>'
        '<div class="cramp">Cramped clipped line box</div>'
        '<table><tbody><tr><td>100</td></tr><tr><td>250</td></tr><tr><td>999</td></tr></tbody></table>'
        '<dialog open><div style="height:200px">Modal body content exceeding height</div></dialog>'),
    "a row pushed off the side": page("main {overflow-x:hidden} .row {display:grid;grid-template-columns:repeat(3,400px)}",
                                      '<main><div class="row"><b>Name</b><b>Dose</b><button>Approve</button></div></main>'),
    "orientation, pause, figure-ground and hover content": page(
        "html {background:#fff} @media (orientation:portrait) {main {display:none}} "
        "@keyframes dvpulse {from {opacity:.5} to {opacity:1}} .spin {animation:dvpulse 1s infinite} "
        ".faint {background:#f7f7f7;padding:12px;border:0;box-shadow:none} "
        ".tip:hover {pointer-events:none}",
        '<main><div class="spin">Loading</div>'
        '<aside class="faint">Subtle panel</aside>'
        '<span class="tip">Hover tip</span></main>'),
    "flashing, clipboard, error wrap and bidi": page(
        "html {background:#fff} "
        "@keyframes dvflash {from {opacity:0} to {opacity:1}} .flash {animation:dvflash 0.2s infinite;width:40px;height:40px} "
        ".nocopy {user-select:none} "
        ".errclip {width:110px;white-space:nowrap;overflow:hidden}",
        '<main><div class="flash">Alert</div>'
        '<code class="nocopy">REC-1042</code>'
        '<p role="alert" class="errclip">Invalid routing number entered on this form</p>'
        '<p dir="rtl">سجل المريض D-1042/A يحتاج مراجعة</p></main>'),
    "critical amounts and broken graphemes": page(
        "html {background:#fff}",
        '<main><p>Administer .5 mg or 5.0 mg orally.</p>'
        '<p>Truncated text: \uFFFD and split flag \U0001F1EF</p></main>'),
    "art history, optics and spatial rules": page(
        "header {position:fixed;top:0;left:0;right:0;height:56px;background:#eee;} "
        ".glare {width:240px;height:240px;background:repeating-linear-gradient(45deg,#fff 0 4px,#000 4px 8px);} "
        ".p3 {color:color(display-p3 1 0 0);} "
        ".snap {height:100px;overflow:auto;scroll-snap-type:y mandatory;}",
        "<header><a href='#sec'>Jump</a></header>"
        "<main style='padding-top:70px'>"
        "<p style='background:#111;color:#ff3838'>Protan</p>"
        "<div class='glare'></div>"
        "<p class='p3'>Wide gamut</p>"
        "<p style='text-align:justify;width:320px'>" + ("Long justified sentence without hyphenation creates distractingly wide spaces between words. " * 4) + "</p>"
        "<p dir='rtl' style='letter-spacing:2px'>مرحبا بالعالم</p>"
        "<p style='word-break:break-all'>LongLatinSentenceThatShouldNotBreakMidWordAnywhere</p>"
        "<section id='sec'><h2>Target</h2></section>"
        "<button aria-label='Icon' style='display:inline-flex;background:transparent;border:0;box-shadow:none;padding:24px'>"
        "<span style='display:block;width:20px;height:20px;background:#111'></span></button>"
        "<div class='snap'><div style='height:220px'>Tall snap</div></div>"
        "<div aria-live='polite' aria-atomic='true'><p>A</p><p>B</p><p>C</p></div>"
        "<p>x<sup style='vertical-align:baseline;font-size:1em'>2</sup></p>"
        "<button disabled title='Explain why'>Save</button>"
        "</main>",
        head='<title>Art</title>').replace("width=device-width", "width=device-width, viewport-fit=cover"),
    "pointer cancellation, drag alternative, captions and redundant entry": page(
        ".player {position:relative;width:320px} .caption-overlay {background:rgba(0,0,0,0.2);color:#fff}",
        "<main>"
        "<button type='button' onmousedown='window.__fire=1'>Commit</button>"
        "<ul><li draggable='true'>Item A</li></ul>"
        "<div class='player'><video width='320' height='180' aria-label='Demo'>"
        "<track kind='captions' srclang='en' label='EN'></video>"
        "<div class='caption-overlay' role='caption'>[Host] Hello world.</div></div>"
        "<form><label for='em1'>Email</label><input id='em1' type='email' autocomplete='email'>"
        "<label for='em2'>Confirm email</label><input id='em2' type='email' autocomplete='email'></form>"
        "</main>",
    ),
    "ai-slop rules": page(
        ".pill {display:inline-block;padding:6px 14px;border-radius:999px;background:#1d4ed8;color:#fff} "
        ".cta {background:#1d4ed8;color:#fff;border-radius:999px;border:1px solid #1d4ed8}",
        "<main>"
        "<p>Lorem ipsum dolor sit amet.</p>"
        "<span class='pill'>AI Powered</span>"
        "<button type='button' class='cta'>Start</button>"
        "<input type='text' aria-label='Field' aria-describedby='missing-desc'>"
        "</main>",
    ),
} | {name: page(*parts) for name, parts in (SHOWN | UNREAD).items() if name not in (
    # The Audit page renames such fields, and drops @counter-style and says so.
    "fields named after the sampler's own calls", "a familiar marker with new words")}
# The usual visitor, and one with a phone and every setting that could change an answer.
VISITORS = (dict(viewport=dict(width=1366, height=768)),
            dict(viewport=dict(width=390, height=844), device_scale_factor=3, has_touch=True, is_mobile=True,
                 color_scheme="dark", reduced_motion="reduce", contrast="more"))
AUDIT = """async html => {
    document.querySelector('#frame')?.remove();
    const frame = document.body.appendChild(document.createElement('iframe'));
    frame.id = 'frame';
    frame.style.cssText = 'position:absolute;top:0;left:0;width:1280px;height:800px;border:0';
    const report = await AuditFrame.inspect(frame, html), {below, review, missed, facts, counts} = AuditFindings.group(report);
    return {findings: report.findings, counts: report.counts, page: report.observations.page,
            nonrendered_text: report.observations.nonrendered_text, shown: {below, review, missed, facts, counts}};
}"""


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright 1.56.0 and Chrome for browser checks")
class PageObservationTests(LocalPage):
    def setUp(self):
        super().setUp()
        self.wait, self.browser = shared_chrome()

    def check(self, html, *, head='<html lang="en"><title>Sample</title><meta name=viewport content="width=device-width">', touch=False, decompose=False, root=None, looks=(), pixels=False):
        """Do what inspect_page does, except that Chrome is already open. Without a head, check only a section of a page."""
        self.page.write_text(html if html.startswith("<!doctype") or head is None else "<!doctype html>" + head + html, encoding="utf-8")
        report = self.wait(pagecheck._inspect(self.browser, pagecheck._source(str(self.page), root),
                                              pagecheck.limits(TARGETS, touch=touch), touch=touch, decompose=decompose,
                                              looks=looks, pixels=pixels))
        # Only the names quote the page. The command line prints them, and leaves them out of its JSON.
        self.names = report.pop("names")
        return report

    def found(self, report, rule, *statuses):
        return [row for row in report["findings"] if row["rule"] == rule and (not statuses or row["status"] in statuses)]

    def purposes(self, report):
        return [row for row in report["findings"] if row.get("audit", "").startswith("autocomplete")]

    def rows(self, report, rule, *statuses):
        return [row["observed"] for row in self.found(report, rule, *statuses)]

    def test_visible_contrast_survives_unknown_paint_and_independent_reviews(self):
        (self.site / "type.css").write_text("""
            html {background:#fff;font:16px/1.5 Arial} body,p {margin:0}
            .grey {color:#777} .large {font-size:24px} .bold {font-size:19px;font-weight:700}
            .tint {color:white;background:#00000080}
            a {display:block;width:32px;height:32px;color:black}
            """, encoding="utf-8")
        report = self.check("""
            <link rel="stylesheet" href="type.css">
            <p class="grey" id="private">private</p><p class="grey large">Large</p>
            <p class="grey bold">Bold</p><p class="tint">Tint</p>
            <p style="background:linear-gradient(red,blue)">Unsupported</p>
            <a href="?token=private">Go</a><button disabled></button><button hidden></button>
            <p hidden style="color:white">Hidden</p><div style="width:600px;height:1px"></div>
            """, touch=True)
        rows = report["findings"]
        self.assertCountEqual(self.rows(report, "color-contrast", "FAIL"), ["4.48:1", "4:1"])
        self.assertEqual(report["counts"]["text_runs"], 5)
        self.assertEqual(report["counts"]["targets"], 1)
        self.assertTrue(any(r["status"] == "UNKNOWN" and "background" in r["observed"] for r in rows))
        reviews = {r["rule"]: r for r in rows if r["status"] == "REVIEW"}
        self.assertIn("44 × 44", reviews["state-target-size"]["expected"])
        self.assertEqual(report["observations"]["targets"][0]["minimum_px"], 44)
        self.assertEqual([run["criterion"] for run in report["observations"]["text_runs"][:3]],
                         ["text", "large_text", "large_text"])
        self.assertIn("type-user-scaling", reviews)
        self.assertIn("state-focus-visible", reviews)
        self.assertNotIn("private", json.dumps(report))

    def test_pointer_box_without_touch_floor_is_not_a_measured_failure(self):
        report = self.check("""
            <style>html {background:white} a {display:block;width:32px;height:32px;color:black}</style>
            <a href="#">Go</a>
            """)
        self.assertEqual(report["counts"]["targets"], 1)
        self.assertEqual(report["counts"]["UNKNOWN"], 0)
        self.assertEqual(report["counts"]["FAIL"], 0)
        self.assertNotIn("state-target-size", [r["rule"] for r in report["findings"]])
        target, = report["observations"]["targets"]
        self.assertEqual((target["w"], target["h"], target["minimum_px"], target["hit"]), (32, 32, 24, True))
        self.assertNotIn("blueprint", report)

    def test_clean_text_has_a_measured_pair_and_unrounded_ratio_without_disclosing_content(self):
        report = self.check("""
            <style>html {background:white} .private {font:24px/1.5 Arial; color:#777}</style>
            <p class="private" id="private">private</p>
            """)
        self.assertEqual(report["findings"], [])
        run, = report["observations"]["text_runs"]
        self.assertEqual((run["foreground"], run["background"]), ("#777777", ["#ffffff"]))
        self.assertEqual((run["criterion"], run["minimum_ratio"]), ("large_text", 3))
        self.assertGreater(run["ratio"], 4.47)
        self.assertLess(run["ratio"], 4.48)
        self.assertNotIn("private", json.dumps(report, allow_nan=False))
        sampled = pagecheck.sampled_rules(report)
        self.assertTrue({"color-contrast", "type-language", "state-orientation", "type-spacing-override",
                         "type-user-scaling", "space-device-orientation"} <= sampled)
        self.assertTrue({"type-tabular-numerals", "time-caption-fidelity", "color-protan-contrast"}.isdisjoint(sampled))

    def test_hidden_background_is_not_painted_but_ancestor_compositing_still_matters(self):
        report = self.check("""
            <style>html {background:black} div {visibility:hidden; background:white; padding:8px}
            span {visibility:visible}</style>
            <div><span style="color:white">Light</span> <span style="color:black">Dark</span></div>
            <div style="opacity:.5"><span>Composited</span></div>
            """)
        light, dark = report["observations"]["text_runs"]
        self.assertEqual((light["ratio"], dark["ratio"]), (21, 1))
        self.assertEqual([r["where"] for r in report["findings"] if r["status"] == "FAIL"], [dark["where"]])
        self.assertGreater(report["counts"]["UNKNOWN"], 0)

    def test_nonrendered_text_is_evidence_for_exact_children_not_a_contrast_decision(self):
        html = page("""
            .wrap {display:block;height:48px;font-size:0;transition:all .2s}
            .wrap span {font-size:16px} nav {display:none}
            """, '<a class="wrap" href="?private">private<span>Visible</span>private</a>'
                 '<nav><a href="?private">private</a></nav><p style="opacity:0">private</p>')
        report = self.check(html)
        body = "html > :nth-child(2)"
        wrapper = body + " > :nth-child(1)"
        collapsed = body + " > :nth-child(2) > :nth-child(1) [childNodes[0]]"
        expected = [dict(where=f"{wrapper} [childNodes[{i}]]", scheme="light", reason="zero-font-size",
                         text_px=0, positive_rects=0) for i in (0, 2)]
        expected.append(dict(where=collapsed, scheme="light", reason="display-none", display="none", rects=0, positive_rects=0))
        self.assertEqual(report["observations"]["nonrendered_text"], expected)
        self.assertEqual(self.wait(self.tab().evaluate(AUDIT, html))["nonrendered_text"], expected)
        self.assertNotIn("private", json.dumps(report))
        skipped, = [row for row in self.found(report, "color-contrast", "REVIEW") if row.get("reason") == "skipped"]
        self.assertEqual((report["counts"]["text_skipped"], skipped["count"], skipped["disposition"]), (4, 3, "unresolved"))
        self.assertEqual(skipped["places"], [row["where"] for row in expected] + [body + " > :nth-child(3) [childNodes[0]]"])
        self.assertEqual([row["where"] for row in report["observations"]["text_runs"]],
                         [wrapper + " > :nth-child(1) [childNodes[0]]"])

    def test_uncertain_or_later_visible_skips_are_not_proof_of_nonrendered_text(self):
        html = page("""
            .off {position:absolute;left:-900px} .clip {height:1px;width:1px;overflow:hidden}
            .zero {font-size:0} .gone {display:none}
            @keyframes grow {from {font-size:0} to {font-size:16px}}
            .changing {animation:grow 30s steps(1,end) infinite}
            @media (prefers-color-scheme:dark) {.night {display:block}}
            """, """<p>Visible</p><p class="off">Off page</p><p class="clip">Clipped</p>
            <p style="visibility:hidden">Invisible</p><p style="opacity:0" class="zero">Transparent</p>
            <div style="content-visibility:auto"><p class="gone">Deferred</p></div>
            <p class="zero changing">Changing</p><p class="gone night">Night only</p>
            <details><summary>More</summary>Folded</details>
            <input class="gone" placeholder="Name"><textarea class="gone">Value</textarea>""")
        report = self.check(html)
        self.assertIn("dark", {row["scheme"] for row in report["observations"]["text_runs"]})
        self.assertNotIn("nonrendered_text", report["observations"])
        unstyled = self.check('<link rel="stylesheet" href="absent.css"><p>Visible</p><p style="display:none">Hidden</p>')
        self.assertNotIn("nonrendered_text", unstyled["observations"])

    def test_another_hidden_state_invalidates_the_first_screen_witness(self):
        before, after = self.wait(self.tab().evaluate("""limits => {
            const text = document.createElement('p');
            text.textContent = 'Details';
            text.hidden = true;
            document.body.replaceChildren(text);
            const first = samplePage(window, {floor: 24});
            text.hidden = false;
            text.style.visibility = 'hidden';
            const second = samplePage(window, {floor: 24});
            const judge = light => judgePage({light, reflow: {overflow: 0, wide: [], cut: [], gone: []}}, limits).observations;
            return [judge([first]), judge([first, second])];
        }""", pagecheck.limits(None)))
        self.assertEqual([row["reason"] for row in before["nonrendered_text"]], ["display-none"])
        self.assertNotIn("nonrendered_text", after)

    def test_first_legend_input_and_explanation_survive_disabled_fieldset(self):
        report = self.check("""
            <style>html {background:white} p {color:#777}</style>
            <fieldset disabled>
              <legend><input type="email"></legend>
              <legend><input type="tel"></legend>
              <p>Read this explanation</p><input type="password"><button>Unavailable</button>
            </fieldset>
            """)
        target, = report["observations"]["targets"]
        self.assertEqual([row["where"] for row in self.purposes(report)], [target["where"]])
        explanation, = report["observations"]["text_runs"]
        self.assertEqual([row["where"] for row in self.found(report, "color-contrast", "FAIL")], [explanation["where"]])
        skipped, = self.found(report, "color-contrast", "REVIEW")
        self.assertEqual((skipped["disposition"], skipped["count"]), ("exempt", 3))
        self.assertNotIn(target["where"], skipped["places"])

    def test_disabled_contrast_exception_excludes_first_legend_enabled_and_hidden_text(self):
        report = self.check(page(
            "button:not([hidden]) {appearance:none;display:block;width:180px;height:44px;font:16px Arial;border:0;background:white;color:#aaa}",
            """<fieldset disabled>
                <legend><button>Enabled</button></legend>
                <button><span>Unavailable</span></button>
            </fieldset>
            <button disabled>Inactive</button><button data-disposition="exempt">Active</button>
            <button hidden disabled>Hidden</button><p hidden>Hidden instructions</p>"""))
        enabled, active = report["observations"]["text_runs"]
        failures = self.found(report, "color-contrast", "FAIL")
        self.assertEqual([(f["where"], f["disposition"]) for f in failures],
                         [(run["where"], "violation") for run in (enabled, active)])
        skipped = [f for f in self.found(report, "color-contrast", "REVIEW") if f.get("reason") == "skipped"]
        self.assertEqual(report["counts"]["text_skipped"], 4)
        self.assertCountEqual([(f["disposition"], f["count"]) for f in skipped], [("exempt", 2), ("unresolved", 2)])
        exempt = next(f for f in skipped if f["disposition"] == "exempt")
        self.assertIn("1.4.3", exempt["disposition_reason"])
        self.assertIn("disabled", exempt["disposition_reason"])
        self.assertEqual({self.names[p].split(" ")[0] for p in exempt["places"]}, {"button", "span"})
        self.assertTrue(all("Hidden" not in self.names[p] for p in exempt["places"]))

    def test_symbolic_and_possibly_inactive_controls_do_not_exempt_other_language(self):
        report = self.check("""
            <style>html {background:white} button, div, p {display:block; appearance:none; border:0; padding:0;
              font:16px/36px monospace; color:#888; background:white; width:180px} span {display:inline-block}</style>
            <button aria-label="private">X</button>
            <div role="button" tabindex="0"><span>&gt;</span> <span>Next</span></div>
            <div role="button" aria-disabled="true" style="color:#ccc"><span>private</span></div>
            <div role="button" tabindex="0"><span>G</span><span>o</span></div>
            <button>Next &gt;</button>
            <p aria-disabled="true">Ordinary explanation</p>
            """)
        close, arrow, label, disabled, first, last, mixed, paragraph = report["observations"]["text_runs"]
        reviews = [r for r in report["findings"] if r["rule"] == "color-contrast" and r["status"] == "REVIEW"]
        self.assertEqual([r["where"] for r in reviews], [close["where"], arrow["where"], disabled["where"]])
        self.assertIn("aria-disabled", reviews[-1]["observed"])
        self.assertEqual({r["disposition"] for r in reviews}, {"unresolved"})
        self.assertIn("activation", reviews[-1]["disposition_reason"])
        for run in (close, arrow, disabled):
            self.assertEqual(run["criterion"], "unclassified")
            self.assertIsNone(run["minimum_ratio"])
        self.assertEqual([r["where"] for r in report["findings"] if r["status"] == "FAIL"],
                         [run["where"] for run in (label, first, last, mixed, paragraph)])
        self.assertEqual(report["counts"]["targets"], 5)
        self.assertNotIn("private", json.dumps(report, allow_nan=False))

    def test_only_a_painted_icon_ligature_adds_evidence_without_deciding_its_role(self):
        from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
        from fontTools.fontBuilder import FontBuilder
        from fontTools.pens.ttGlyphPen import TTGlyphPen

        # A triangle with a named ligature and a typographic one. Give the same
        # substitutions to an ordinary face under a misleading CSS alias.
        pen = TTGlyphPen(None)
        pen.moveTo((0, 0))
        pen.lineTo((0, 700))
        pen.lineTo((600, 350))
        pen.closePath()
        chars = {ord(c): c for c in "gotfi"} | {ord("_"): "underscore"}
        glyphs = [".notdef", *chars.values(), "marker"]
        font = FontBuilder(1000, isTTF=True)
        font.setupGlyphOrder(glyphs)
        font.setupCharacterMap(chars)
        font.setupGlyf(dict.fromkeys(glyphs, pen.glyph()))
        font.setupHorizontalMetrics(dict.fromkeys(glyphs, (600, 0)))
        font.setupHorizontalHeader(ascent=800, descent=-200)
        font.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
        font.setupPost()
        addOpenTypeFeaturesFromString(font.font, "feature liga { sub g o underscore t o by marker; sub f f i by marker; } liga;")
        for file, family in (("mark.ttf", "Private Icons"), ("body.ttf", "Private Serif")):
            font.setupNameTable(dict(familyName=family, styleName="Regular", fullName=family,
                                     psName=family.replace(" ", "") + "-Regular"))
            font.save(self.site / file)

        css = """
            @font-face {font-family:'Private Icons';src:url(mark.ttf)}
            @font-face {font-family:'Alias Icons';src:url(body.ttf)}
            i {display:inline-block;font:16px/24px 'Private Icons';color:#aaa}
            .mid {color:#888} .clear {color:black} .fallback {font-family:'Missing Icons',serif}
            .alias {font-family:'Alias Icons'} .clip {overflow:hidden;width:6px}
            @media (prefers-color-scheme:dark) {.swap {font-feature-settings:'liga' 0}}
        """
        body = """
            <p>Continue <i class="swap" aria-hidden="true">go_to</i></p>
            <p><i class="mid">go_to</i><span>Next</span></p>
            <p><i class="clear">go_to</i></p>
            <p><i class="fallback" aria-hidden="true">go_to</i></p>
            <p><i class="alias">go_to</i></p>
            <p><i>ffi</i></p><p><i>gogo</i></p>
            <p><i>go_to<b hidden>extra</b></i></p><p><i class="clip">go_to</i></p>
        """
        report = self.check(page(css, body))
        runs = report["observations"]["text_runs"]
        icons = [run for run in runs if "icon_ligature" in run]
        self.assertEqual([run["icon_ligature"] for run in icons],
                         [dict(glyphs=1, custom=True, token_length=5, aria_hidden=hidden) for hidden in (True, False, False)])
        self.assertTrue(all(run["criterion"] == "unclassified" and run["minimum_ratio"] is None for run in icons))
        self.assertEqual([run["foreground"] for run in icons], ["#aaaaaa", "#888888", "#000000"])
        rows = [row for row in self.found(report, "color-contrast") if "ratio" in row]
        self.assertEqual([(row["where"], row["ratio"]) for row in rows[:2]], [(run["where"], run["ratio"]) for run in icons[:2]])
        self.assertEqual({(row["status"], row["review"], row["disposition"], row["limit"], row["text_limit"]) for row in rows},
                         {("REVIEW", "symbol", "unresolved", 3, 4.5)})
        self.assertIn("aria-hidden", rows[0]["observed"])
        self.assertIn("below 3:1", rows[0]["observed"])
        self.assertIn("at or above 3:1", rows[1]["observed"])
        for row in rows[:2]:
            self.assertIn("text alongside", row["observed"])
            self.assertIn("decoration", row["next"])
        self.assertEqual((rows[-1]["scheme"], rows[-1]["where"]), ("dark", icons[0]["where"]))
        self.assertTrue(all("possible symbol" in row["observed"] for row in rows[2:]))
        self.assertNotRegex(json.dumps(report), "go_to|Private Icons|Private Serif|Alias Icons")
        missing = self.check(page(css, body, '<title>Sample</title><link rel="stylesheet" href="missing.css">'))
        self.assertFalse(any("icon_ligature" in run for run in missing["observations"]["text_runs"]))

    def test_active_captions_shared_labels_and_instructions_keep_their_contrast_floor(self):
        solid = PAGES["labels with more than one purpose"]
        for pixels in (False, True):
            with self.subTest(pixels=pixels):
                html = solid.replace("background:white", "background:linear-gradient(white,#eee)") if pixels else solid
                report = self.check(html, pixels=pixels)
                rows = {self.names[r["where"]].split(" ")[0].split("#")[-1]: r
                        for r in self.found(report, "color-contrast") if "limit" in r}
                self.assertEqual({key for key, row in rows.items() if row["status"] == "FAIL"},
                                 {"save", "pay", "edit", "city", "street", "help"})
                self.assertEqual({key: row.get("review") for key, row in rows.items() if row["status"] == "REVIEW"},
                                 {"old": "inactive", "pending": "aria-disabled", "mark": "decoration", "arrow": "symbol"})
                self.assertTrue(all((r.get("audit") == "pixel-contrast") == pixels for r in rows.values()))
                self.assertIn("keyboard and pointer", rows["pending"]["next"])
                self.assertIn("decoration", rows["arrow"]["next"])
                self.assertTrue(any(r.get("audit") == "aria-hidden-focus" for r in report["findings"]))

    def test_single_line_button_captions_are_reviewed_against_their_scrolled_target(self):
        report = self.check("""
            <style>html {background:white} body {margin:0}
            button,[role=button] {display:flex; align-items:center; justify-content:center;
                box-sizing:border-box; width:220px; height:44px; border:0; padding:0; font:16px/20px Arial}
            .high {padding-bottom:16px} .low {padding-top:16px}
            .clip {height:16px; overflow:hidden; font:28px/32px Arial}
            .edge {height:24px; overflow:hidden} .edge span {position:relative; top:15px}</style>
            <div style="height:780px"></div>
            <button class="high">Set baseline A</button>
            <div role="button" class="low"><span style="pointer-events:none">Set candidate B</span></div>
            <button><span>Compare</span></button>
            <div role="button" class="clip">private</div>
            <button class="edge"><span>Issues</span></button>
            """)
        high, low, centred, clipped, edge = report["observations"]["targets"]
        reviews = [r for r in report["findings"] if r["rule"] == "type-optical-centre"]
        self.assertEqual([(r["where"], r["status"]) for r in reviews],
                         [(t["where"], "REVIEW") for t in (high, low, clipped, edge)])
        self.assertGreater(high["label_alignment"]["offset_px"], 5)
        self.assertLess(low["label_alignment"]["offset_px"], -5)
        self.assertEqual(centred["label_alignment"]["status"], "within")
        self.assertIn("type-optical-centre", pagecheck.sampled_rules(report))
        self.assertFalse(clipped["label_alignment"]["contained"])
        self.assertFalse(edge["label_alignment"]["contained"])
        for target in (high, low, centred, clipped, edge):
            box = target["label_bounds"]
            self.assertGreater(box["y"], 770)
            self.assertAlmostEqual(target["label_alignment"]["offset_px"],
                                   target["y"] + target["h"] / 2 - box["y"] - box["h"] / 2)
        self.assertNotIn("private", json.dumps(report, allow_nan=False))

    def test_complex_or_ambiguous_button_contents_have_no_alignment_measurement(self):
        report = self.check("""
            <style>html {background:white}
            button,[role=button] {display:flex; align-items:flex-start; width:140px; height:54px;
                border:0; padding:0; font:16px/18px Arial}
            .icon::before {content:"+"}</style>
            <button>X</button><button>&#x2713;</button>
            <button class="icon">Next</button><button><svg width="12" height="12"></svg>Next</button>
            <div role="button"><span>Heading</span><span>Detail</span></div>
            <button>First<br>Second</button><button>More than one line of button text</button>
            <div style="transform:translateY(1px)"><button>Moved</button></div>
            <button><span style="writing-mode:vertical-rl">Side</span></button>
            <button><span style="opacity:0">Invisible</span></button>
            """)
        targets = report["observations"]["targets"]
        self.assertEqual(len(targets), 10)
        self.assertTrue(all("label_bounds" not in target for target in targets))
        self.assertEqual(self.rows(report, "type-optical-centre"), [])
        sampled = pagecheck.sampled_rules(report)
        self.assertIn("state-target-size", sampled)
        self.assertTrue({"type-optical-centre", "state-focus-visible", "state-forms"}.isdisjoint(sampled))

    def test_past_the_limit_on_one_screen_the_rest_is_still_counted(self):
        report = self.check(page("body {margin:0;font:5px/5px Arial} a {display:inline-block;width:20px}",
                                 "<span>i</span> " * 5000 + '<a href="?private">x</a>' * 50))
        counts = report["counts"]
        self.assertEqual(counts["text_runs"] + counts["targets"], 4096)
        self.assertEqual((counts["text_runs"] + counts["text_unmeasured"], counts["targets"] + counts["targets_unmeasured"]), (5050, 50))
        self.assertTrue(any("too much on one screen" in row["observed"] for row in report["findings"]))
        self.assertNotIn("private", json.dumps(report))

    def test_decompose_captures_the_wide_render_and_keeps_source_findings(self):
        report = self.check("""
            <style>html {background:white} p {color:#777} @media(max-width:400px) {p {display:none}}</style>
            <p id="private">private</p>
            """, decompose=True)
        self.assertEqual(report["blueprint"]["viewport"], [1280, 800])
        self.assertIn("p", [node["kind"] for node in report["blueprint"]["nodes"]])
        self.assertEqual(report["counts"]["FAIL"], 1)
        self.assertNotIn("private", json.dumps(report, allow_nan=False))

    def test_decompose_distinguishes_grid_columns_and_keeps_enabled_fieldset_content(self):
        report = self.check("""
            <main style="display:grid;gap:16px">
              <h1>Title</h1>
              <section style="display:grid;grid-template-columns:1fr 1fr">
                <h2 style="grid-column:1/-1">Options</h2>
                <p>Left</p><p>Right</p>
              </section>
            </main>
            <fieldset disabled>
              <legend>Choose <a href="/private">Help</a></legend>
              <button>Blocked</button><input value="private"><p>Explanation</p>
            </fieldset>
            """, decompose=True)
        pattern = report["blueprint"]
        nodes = pattern["nodes"]
        slots = [nodes[item["node"]] for item in pattern["content"]["items"]]
        self.assertEqual([slot["kind"] for slot in slots], ["h1", "h2", "p", "p", "p", "link", "p"])
        title, heading, left, right = slots[:4]
        wrapper = nodes[title["parent"]]
        self.assertEqual(wrapper["layout"], "stack")
        self.assertEqual(pattern["styles"][wrapper["style"]]["gap"], 16)
        self.assertEqual(heading["parent"], left["parent"])
        self.assertEqual(left["parent"], right["parent"])
        grid = nodes[left["parent"]]
        self.assertEqual(grid["parent"], title["parent"])
        self.assertEqual(grid["layout"], "grid")
        self.assertIn("fields", pattern["omissions"])
        self.assertNotIn("private", json.dumps(report))

    def test_default_canvas_colour_is_not_a_measured_background(self):
        report = self.check('<p style="color:#777">No explicit surface</p>')
        self.assertEqual(report["counts"]["text_runs"], 0)
        self.assertIn(("UNKNOWN", "color-contrast"), [(r["status"], r["rule"]) for r in report["findings"]])

    def test_pixels_measure_the_browser_canvas_in_each_colour_scheme(self):
        report = self.check(
            '<!doctype html><html lang="en"><title>Canvas</title><meta name="color-scheme" content="light dark">'
            '<p style="color:#aaa">Readable only on dark</p></html>', pixels=True,
        )
        dark, light = sorted(report["observations"]["pixel_runs"], key=lambda row: row["scheme"])
        self.assertEqual((dark["scheme"], light["scheme"]), ("dark", "light"))
        self.assertLess(light["min_ratio"], 4.5)
        self.assertGreater(dark["min_ratio"], 4.5)
        self.assertNotIn("ink_witness", dark)
        self.assertEqual([f["scheme"] for f in self.found(report, "color-contrast", "FAIL")], ["light"])

    def test_unclear_input_purposes_prompt_one_review_per_field_without_disclosure(self):
        report = self.check("""
            <input type="email" name="private" value="private@example.invalid">
            <input type="tel" autocomplete="off">
            <input type="password" id="private" autocomplete="on" value="private">
            <input type="email" autocomplete="section-private billing mobile tel">
            <input type="password" autocomplete="private">
            <input type="tel" autocomplete="webauthn">
            """)
        rows = self.purposes(report)
        self.assertEqual(len(rows), 6)
        self.assertEqual(len({r["where"] for r in rows}), 6)
        self.assertIn("no autocomplete value", rows[-1]["observed"])
        self.assertEqual({r["status"] for r in rows}, {"REVIEW"})
        self.assertTrue(any("match" in r["observed"] for r in rows))
        self.assertNotIn("private", json.dumps(report))

    def test_contact_groups_credentials_and_ineligible_fields_do_not_trigger_purpose_reviews(self):
        report = self.check("""
            <input type="email" autocomplete="section-private shipping WORK EMAIL">
            <input type="email" autocomplete="username webauthn">
            <input type="tel" autocomplete="section-order billing mobile tel-local-prefix">
            <input type="tel" autocomplete="tel-extension">
            <input type="password" autocomplete="current-password webauthn">
            <input type="password" autocomplete="new-password">
            <input type="password" autocomplete="one-time-code">
            <input type="search"><input type="text"><textarea></textarea>
            <input type="email" multiple><input type="tel" readonly><input type="password" disabled>
            <input type="email" hidden><input type="tel" style="opacity:0"><input type="password" inert>
            """)
        self.assertEqual(self.purposes(report), [])
        self.assertIn(("UNKNOWN", "color-contrast"), [(r["status"], r["rule"]) for r in report["findings"]])
        self.assertNotIn("private", json.dumps(report))

    def _granted(self, html, grants, files, *, redirects=None, plan=None):
        requested = []

        def read(url, mime, limit):
            requested.append((url, mime))
            if redirects and url in redirects:
                raise pagecheck._StyleRedirect(redirects[url])
            if url not in files:
                raise ValueError("Unavailable")
            return files[url][:limit + 1]

        source = pagecheck._with_assets(("https://page.invalid/", html, read), grants, read=read)
        report = self.wait(pagecheck._inspect(self.browser, source, pagecheck.limits(TARGETS), pixels=True, asset_plan=plan))
        return report, requested

    def test_exact_assets_recover_only_the_linked_sheet_and_loaded_picture(self):
        sheet = "https://cdn.invalid/css2?family=Example:wght@100..900&display=swap"
        image = "https://media.invalid/picture?resize=80&key=private-canary"
        other = image + "2"
        html = page("", '<p>Available</p><p class="missing">Unavailable</p>',
                    '<title>Check</title><link rel="stylesheet" href="' + sheet.replace("&", "&amp;") + '">')
        css = (f'p{{color:white;background:white url("{image}")}} .missing{{background-image:url("{other}")}}'
               '@media (prefers-color-scheme:dark) {body{margin:12px}}').encode()
        grants = [sheet, image, "https://cdn.invalid/unused.css"]
        files = {sheet: css, image: make_png(1, 1, [(0, 0, 0)])}
        report, requested = self._granted(html, grants, files)
        self.assertCountEqual(requested, [(sheet, "text/css"), (image, "image/")])
        self.assertEqual(report["asset_counts"], dict(granted=3, stylesheets=1, images=1, sized=0, failed=0, unused=1))
        self.assertEqual({r["min_ratio"] for r in report["observations"]["pixel_runs"]}, {21})
        self.assertEqual(report["counts"]["text_unmeasured"], 1)
        self.assertIn("resources", {r.get("reason") for r in report["findings"]})
        self.assertNotIn("private-canary", json.dumps(report))
        self.assertRegex(report["asset_digest"], r"^[0-9a-f]{64}$")
        changed, _ = self._granted(html, grants, files | {image: make_png(1, 1, [(255, 255, 255)])})
        self.assertNotEqual(report["asset_digest"], changed["asset_digest"])
        self.assertEqual({r["min_ratio"] for r in changed["observations"]["pixel_runs"]}, {1})

    def test_only_an_explicit_grant_lifts_the_same_origin_sheet_limit(self):
        url = "https://page.invalid/theme.css"
        html = page("", "<p>Details</p>", '<title>Example</title><link rel="stylesheet" href="/theme.css">')
        files = {url: b"/*" + b"x" * (512 * 1024) + b"*/p{color:#999;background:white}"}
        direct, _ = self._granted(html, [], files)
        self.assertIn("styles", {r.get("reason") for r in direct["findings"]})
        granted, _ = self._granted(html, [url], files)
        self.assertNotIn("styles", {r.get("reason") for r in granted["findings"]})
        self.assertEqual(self.rows(granted, "color-contrast", "FAIL"), ["2.85:1"])

    def test_an_import_can_be_granted_individually_on_another_origin(self):
        sheet, nested = "https://styles.invalid/theme", "https://other.invalid/colours?family=Test"
        html = page("", "<p>Details</p>", f'<title>Example</title><link rel="stylesheet" href="{sheet}">')
        report, requested = self._granted(html, [sheet, nested], {
            sheet: f'@import url("{nested}");'.encode(), nested: b"p{color:#999;background:white}",
        })
        self.assertCountEqual(requested, [(sheet, "text/css"), (nested, "text/css")])
        self.assertEqual(report["asset_counts"]["stylesheets"], 2)
        self.assertEqual(self.rows(report, "color-contrast", "FAIL"), ["2.85:1"])

    def test_stylesheet_redirect_requires_both_grants_and_binds_the_final_response(self):
        sheet = "https://page.invalid/theme.css"
        target = "https://page.invalid/v2/theme.css?key=private-canary"
        html = page("", "<p>Read</p>", '<title>Example</title><link rel="stylesheet" href="/theme.css">')
        css = b"p{color:#999;background:white}@media(prefers-color-scheme:dark){body{margin:0}}"
        for grants, missing in (([], [sheet, target]), ([sheet], [target]), ([target], [sheet])):
            plan = {}
            report, asked = self._granted(html, grants, {target: css}, redirects={sheet: target}, plan=plan)
            self.assertEqual(asked, [(sheet, "text/css")])
            self.assertCountEqual(plan["candidates"]["stylesheet"], missing)
            self.assertEqual(plan["failed_grants"]["stylesheet"], [sheet] if sheet in grants else [])
            self.assertIn("styles", {row.get("reason") for row in report["findings"]})
            self.assertNotIn("private-canary", json.dumps(report))
        grants = [sheet, target]
        report, asked = self._granted(html, grants, {target: css}, redirects={sheet: target})
        self.assertEqual(asked, [(sheet, "text/css"), (target, "text/css")])
        self.assertEqual(report["asset_counts"], dict(granted=2, stylesheets=1, redirects=1, images=0,
                                                      sized=0, failed=0, unused=0))
        self.assertEqual(self.rows(report, "color-contrast", "FAIL"), ["2.85:1"])
        self.assertNotIn("private-canary", json.dumps(report))
        changed, _ = self._granted(html, grants, {target: b"p{color:#222}"}, redirects={sheet: target})
        self.assertNotEqual(report["asset_digest"], changed["asset_digest"])
        plan = {}
        failed, _ = self._granted(html, grants, {}, redirects={sheet: target}, plan=plan)
        self.assertCountEqual(plan["failed_grants"]["stylesheet"], grants)
        self.assertEqual(failed["asset_counts"]["failed"], 2)
        self.assertNotIn("redirects", failed["asset_counts"])

    def test_a_different_redirect_is_not_the_same_input_even_when_both_targets_load_identical_css(self):
        sheet, first, second = (f"https://cdn.invalid/{name}.css" for name in ("base", "one", "two"))
        grants = [sheet, first, second]
        html = page("", "<p>Text</p>", '<title>Check</title>' + "".join(
            f'<link rel="stylesheet" href="{url}">' for url in grants))
        files = {first: b"p{color:black}", second: b"p{color:black}"}
        one, asked = self._granted(html, grants, files, redirects={sheet: first})
        two, _ = self._granted(html, grants, files, redirects={sheet: second})
        self.assertCountEqual(asked, [(url, "text/css") for url in grants])
        self.assertEqual(one["asset_counts"], two["asset_counts"])
        self.assertNotEqual(one["asset_digest"], two["asset_digest"])

    def test_only_an_exact_decodable_public_font_changes_the_rendering(self):
        url = "https://fonts.invalid/a.woff2?key=private-canary"
        other = url + "2"
        face = (ROOT / "fonts" / "roboto-mono-latin-400-normal.woff2").read_bytes()
        css = (f'@font-face{{font-family:Probe;src:url("{other}"),url("{url}")}}'
               'p{margin:0}.sample{font:20px/24px Probe,serif;width:150px;word-break:break-all}')
        html = page(css, '<p class="sample">iiiiiiiiiiiiiiiiiiii</p><p>After</p>')
        plan = {}
        report, asked = self._granted(html, [url], {url: face, other: face}, plan=plan)
        self.assertEqual(asked, [(url, "font/woff2")])
        self.assertEqual(plan["candidates"]["font"], [other])
        self.assertEqual(report["asset_counts"], dict(granted=1, fonts=1, stylesheets=0, images=0,
                                                      sized=0, failed=0, unused=0))
        # At 12px per glyph the probe wraps to two lines. The narrow fallback would fit on one.
        self.assertGreaterEqual(report["observations"]["text_runs"][-1]["y"], 60)
        self.assertNotIn("private-canary", json.dumps(report))
        broken = "https://fonts.invalid/b.ttf"
        plan = {}
        bad, asked = self._granted(html.replace(url, broken), [broken], {broken: b"\x00\x01\x00\x00" + bytes(48)}, plan=plan)
        self.assertEqual(asked, [(broken, "font/ttf")])
        self.assertEqual(plan["failed_grants"]["font"], [broken])
        self.assertNotIn("fonts", bad["asset_counts"])
        self.assertEqual(bad["asset_counts"]["failed"], 1)
        self.assertFalse(bad["counts"]["complete"])

    def test_granted_css_cannot_authorize_imports_fonts_or_other_images(self):
        sheet = "https://styles.invalid/theme"
        html = page("", "<p>Muted text</p><img alt='' src='https://styles.invalid/logo.png'>",
                    f'<title>Example</title><link rel="stylesheet" href="{sheet}">')
        css = (b'@import "theme?other";@import "https://other.invalid/extra.css";'
               b'@font-face{font-family:Extra;src:url("https://fonts.invalid/type.woff2")}'
               b'p{font-family:Extra,Arial;color:#999;background:white}')
        report, requested = self._granted(html, [sheet], {sheet: css})
        self.assertEqual(requested, [(sheet, "text/css")])
        self.assertIn("styles", {r.get("reason") for r in report["findings"]})
        self.assertNotIn("FAIL", {r["status"] for r in self.found(report, "color-contrast")})
        self.assertFalse(report["counts"]["complete"])

    def test_corrupt_animated_oversized_and_other_image_types_are_not_paint(self):
        png = make_png(1, 1, [(0, 0, 0)])
        files = {f"https://cdn.invalid/{index}": data for index, data in enumerate((
            png[:24], png[:33] + b"\0\0\0\x08acTL" + png[33:], png[:16] + b"\xff" * 8 + png[24:],
            b'<svg xmlns="http://www.w3.org/2000/svg"/>', png + b"\0" * pagecheck._IMAGE_LIMIT,
        ))}
        html = page("", "".join(f'<p style="background:white url({url})">Cannot use this paint</p>' for url in files))
        report, _ = self._granted(html, list(files), files)
        self.assertEqual(report["asset_counts"]["failed"], len(files))
        self.assertEqual(report["counts"]["text_unmeasured"], len(files))
        self.assertFalse(report["observations"].get("pixel_runs"))

    def test_webp_paint_requires_real_decode_and_composites_alpha(self):
        # The fourth has a complete container and VP8L header but no decodable bitstream.
        files = {f"https://cdn.invalid/{index}": _webp(chunks) for index, chunks in enumerate((
            _VP8, _VP8L, _VP8X + _ALPH + _VP8, _VP8L[:13] + bytes(9),
        ))}
        html = page("p{color:white}", "".join(f'<p style="background:white url({url})">Reading</p>' for url in files))
        report, _ = self._granted(html, list(files), files)
        self.assertEqual((report["asset_counts"]["images"], report["asset_counts"]["failed"]), (3, 1))
        self.assertEqual(report["counts"]["text_unmeasured"], 1)
        ratios = sorted(r["min_ratio"] for r in report["observations"]["pixel_runs"])
        self.assertEqual(ratios[1:], [21, 21])
        self.assertTrue(3.9 < ratios[0] < 4.1)

    def test_literal_svg_paths_are_paint_only_as_a_complete_drawing(self):
        start = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="10 20 100 60" data-name="private">'
        ink = b'<path d="M10 20C10 20 110 20 110 20v60h-100Z" style="fill:#000;"/>'
        files = {f"https://cdn.invalid/{index}.svg": start + ink + extra + b'</svg>'
                 for index, extra in enumerate((b'', b'<path fill="#fff" d="M0 0L10"/>',
                                                b'<path fill="#fff" opacity=".5" d="M10 20H110V80Z"/>'))}
        html = page("p{color:white;width:100px;height:60px}",
                    "".join(f'<p style="background:white url({url})">Reading</p>' for url in files))
        report, _ = self._granted(html, list(files), files)
        self.assertEqual((report["asset_counts"]["images"], report["asset_counts"]["sized"]), (1, 2))
        self.assertEqual(report["counts"]["text_unmeasured"], 2)
        self.assertEqual({r["min_ratio"] for r in report["observations"]["pixel_runs"]}, {21})

    def test_explicit_svg_lengths_preserve_natural_size_but_not_paint(self):
        files = {f"https://cdn.invalid/{index}.svg":
                 b'<svg xmlns="http://www.w3.org/2000/svg" width="80" height="32.5"' + extra +
                 b'><path d="M0 0H80V32Z" fill="#000"/></svg>'
                 for index, extra in enumerate((b'', b' viewbox="0 0 5 90"', b' viewBox="0 0 160 65" fill="none"'))}
        html = page("body,p{margin:0}img{display:block}", "".join(f'<img alt="" src="{url}">' for url in files)
                    + '<p>After</p>' + "".join(f'<p style="background:url({url})">On image</p>' for url in files))
        report, _ = self._granted(html, list(files), files)
        self.assertEqual((report["asset_counts"]["sized"], report["asset_counts"]["images"]), (3, 0))
        self.assertTrue(96 <= report["observations"]["text_runs"][0]["y"] < 122)
        self.assertEqual(report["counts"]["text_unmeasured"], 3)
        self.assertFalse(report["observations"].get("pixel_runs"))

    def test_approved_viewbox_restores_height_but_not_paint(self):
        url = "https://cdn.invalid/emblem.svg"
        logo = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 40" id="private-canary">'
                b'<defs><style>.ink, .line{fill:none;stroke-miterlimit:10;stroke-width:0.25px;}'
                b'.ink{fill:#000;stroke:#fff}</style></defs><rect class="ink" width="80" height="40"/></svg>')
        html = page("body,p{margin:0}img{display:block;width:100px;height:auto}",
                    f'<img alt="" src="{url}"><p>After</p><p style="background:url({url})">On the emblem</p>')
        report, requested = self._granted(html, [url], {url: logo})
        self.assertEqual(requested, [(url, "image/svg+xml")])
        self.assertEqual((report["asset_counts"]["sized"], report["asset_counts"]["images"]), (1, 0))
        self.assertGreaterEqual(report["observations"]["text_runs"][0]["y"], 50)
        self.assertEqual(report["counts"]["text_unmeasured"], 1)
        self.assertFalse(report["observations"].get("pixel_runs"))
        self.assertIn("resources", {r.get("reason") for r in report["findings"]})
        self.assertNotIn("private-canary", pagecheck._svg_size(logo)[0])

    def test_skipped_scripts_resources_fields_and_covered_controls_are_not_successes(self):
        report = self.check("""
            <link rel="stylesheet" href="missing.css">
            <link rel="stylesheet" href="https://outside.invalid/private.css">
            <p style="color:#ccc;background:white">private</p>
            <input value="private">
            <button style="position:absolute;left:20px;top:200px;width:48px;height:48px"></button>
            <div style="position:absolute;left:20px;top:200px;width:48px;height:48px"></div>
            <script>document.body.replaceChildren()</script>
            """)
        self.assertEqual(report["counts"]["FAIL"], 0)
        self.assertRegex(" ".join(self.rows(report, "color-contrast", "REVIEW")), "^1.61:1; a stylesheet is missing")
        unknown = [r for r in report["findings"] if r["status"] == "UNKNOWN"]
        self.assertTrue(any(r["rule"] == "state-target-size" for r in unknown))
        self.assertTrue(any("stylesheet" in r["observed"] for r in unknown))
        self.assertNotIn("private", json.dumps(report))

    def test_text_below_the_first_screen_is_measured_or_reported(self):
        style = "<style>html {background:white} p {margin:0;color:#999}</style>"
        report = self.check(style + '<div style="height:3000px"></div><p>Low</p>')
        self.assertEqual(self.rows(report, "color-contrast", "FAIL"), ["2.85:1"])
        self.assertEqual(report["counts"]["text_unmeasured"], 0)
        self.assertGreater(report["observations"]["text_runs"][0]["y"], 2900)
        report = self.check(style + '<div style="height:40000px"></div><p>Low</p>')
        self.assertEqual(report["counts"]["text_unmeasured"], 1)
        self.assertEqual(report["counts"]["text_runs"], 0)
        self.assertTrue(any("longer" in row for row in self.rows(report, "color-contrast", "UNKNOWN")))

    def test_a_control_on_the_edge_of_a_screen_is_whole_on_the_next_or_was_on_the_last(self):
        report = self.check(page("body {height:3000px} a {position:absolute;left:9px;width:40px;height:40px}",
                                 "".join(f'<a href="#" style="top:{top}px">A</a>' for top in (680, 780, 2960))))
        self.assertEqual([target["hit"] for target in report["observations"]["targets"]], [True] * 3)

    def test_a_page_that_its_reader_cannot_scroll_is_not_scrolled(self):
        report = self.check(page("html {overflow:hidden}", '<p>Top</p><div style="height:3000px"></div><p>Low</p>'))
        self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"]), (1, 1))
        self.assertIn("1 element outside the sampled screens", self.rows(report, "color-contrast", "UNKNOWN"))

    def test_a_missing_font_leaves_the_centring_of_labels_open(self):
        button = "button {width:200px;height:44px;border:0;background:#eee;font:16px/20px Late, Arial;padding:0 0 16px}"
        late = "@font-face {font-family:Late;src:url(gone.woff2)}"
        self.assertEqual(len(self.rows(self.check(page(button, "<button>Next</button>")), "type-optical-centre")), 1)
        report = self.check(page(late + button, "<button>Next</button>"))
        self.assertEqual(self.rows(report, "type-optical-centre"), [])
        self.assertTrue(any("fonts not settled" in row for row in self.rows(report, "color-contrast", "UNKNOWN")))

    def test_a_font_that_loads_while_measuring_is_waited_for(self):
        # Chrome lays out folded text, and asks for its font, only when something looks at it.
        (self.site / "mono.woff2").write_bytes((ROOT / "fonts" / "roboto-mono-latin-400-normal.woff2").read_bytes())
        css = "@font-face {font-family:Late;src:url(mono.woff2)} code {font:16px Late}"
        report = self.check(page(css, "<p>Bed 4</p><details><summary>Codes</summary><code>D-1042</code></details>"))
        self.assertFalse([row for row in self.rows(report, "color-contrast", "UNKNOWN") if "fonts" in row])
        self.assertEqual(report["counts"]["text_runs"], 2)

    def test_only_painted_overlaps_make_a_text_sample_unknown(self):
        page = """<style>html {background:white} body {margin:0} p {margin:40px;color:#999;position:relative}
            div {position:absolute;inset:0;pointer-events:none;%s}</style><p>One</p><p>Two</p><p>Three</p><div></div>"""
        self.assertEqual(len(self.rows(self.check(page % ""), "color-contrast", "FAIL")), 3)
        report = self.check(page % "background:#0008")
        self.assertEqual(report["counts"]["text_runs"], 0)
        unknown, = self.rows(report, "color-contrast", "UNKNOWN")
        self.assertIn("3 elements", unknown)
        # Two pieces of text in one element count once, as they do in the headline.
        report = self.check(page.replace("One", "One<br>and a half") % "background:#0008")
        unknown, = self.rows(report, "color-contrast", "UNKNOWN")
        self.assertIn("3 elements", unknown)
        self.assertEqual((report["counts"]["text_unmeasured"], ledger.tally(report)["not measured"]), (4, 3))
        # Words over words hide each other. Lines that only touch don't.
        words = "<style>html {background:white} p {margin:0;font:20px/%s Arial} p + p {margin-top:%s}</style><p>One</p><p>Two</p>"
        self.assertEqual(self.check(words % ("18px", "0"))["counts"]["text_runs"], 2)
        self.assertEqual(self.check(words % ("18px", "-16px"))["counts"]["text_runs"], 0)

    def test_a_missing_stylesheet_leaves_target_sizes_unknown(self):
        report = self.check('<link rel="stylesheet" href="gone.css"><style>html {background:white}</style>'
                            '<a href="#" style="display:block;width:10px;height:10px"></a>'
                            '<button style="height:44px;padding-bottom:16px">Next</button><a href="#" aria-label="Call"><i class="icon-phone"></i></a><p>For more than eight people,<br><a href="#">call us</a></p>')
        self.assertEqual((report["observations"]["targets"], report["counts"]["targets"], report["counts"]["targets_unmeasured"]), ([], 0, 4))
        self.assertEqual(self.rows(report, "type-optical-centre"), [])
        self.assertEqual(self.rows(report, "state-target-size"), ["stylesheet unavailable; 4 controls not sized"])

    def test_a_missing_stylesheet_leaves_the_narrow_layout_unknown(self):
        # Without its styles, a page can stick out, cut text off or push it away where the real one doesn't.
        for name in "cut-off text and a wide box", "a row pushed off the side":
            with self.subTest(name):
                self.assertTrue(all("stylesheet" not in row for row in self.rows(self.check(PAGES[name]), "type-user-scaling")))
                report = self.check(PAGES[name].replace("<body>", "<body><link rel=stylesheet href=gone.css>"))
                self.assertEqual([(row["status"], row["observed"]) for row in self.found(report, "type-user-scaling")],
                                 [("UNKNOWN", "stylesheet unavailable; narrow layout not judged")])

    def test_search_inset_is_not_a_blanket_exception_for_colliding_controls(self):
        base = PAGES["inset search submit"]
        form = re.search(r"<form.*?</form>", base)[0]
        body = "".join((form.replace("<input", '<input style="padding-right:20px"'),
                        form.replace('type="submit"', 'type="button" dv-button-type="submit"'),
                        form.replace("<button", '<button style="pointer-events:none"')))
        report = self.check(base.replace("</body>", body + "</body>"))
        rows = self.found(report, "space-no-overlap")
        self.assertEqual({r["status"] for r in rows}, {"REVIEW"})
        inset, collisions = sorted(rows, key=lambda r: r["count"])
        self.assertEqual((inset["disposition"], inset["padding_px"], inset["occupied_px"]), ("intentional", 44, 44))
        self.assertIn("activation", inset["disposition_reason"])
        self.assertEqual((collisions["disposition"], collisions["count"]), ("unresolved", 3))
        targets = report["observations"]["targets"]
        self.assertEqual(inset["places"], [t["where"] for t in targets[:2]])
        self.assertEqual(collisions["places"], [t["where"] for t in targets[2:]])
        self.assertFalse(targets[-1]["hit"])
        self.assertIn(targets[-1]["where"], [r["where"] for r in self.found(report, "state-target-size", "UNKNOWN")])

    def test_wrapped_link_whitespace_is_not_a_peer_collision(self):
        css = "p {font:16px/24px monospace} a + a {position:relative;left:%dpx}"
        body = '<p><a href="/a">Long link on two lines<br>End</a> <a href="/b">Next</a></p>'
        self.assertFalse(self.found(self.check(page(css % 0, body)), "space-no-overlap"))
        collision, = self.found(self.check(page(css % -20, body)), "space-no-overlap")
        self.assertEqual((collision["status"], collision["disposition"]), ("REVIEW", "unresolved"))

    def test_only_failed_target_probes_authorize_size_repairs(self):
        screen = dict(runs=[], unread=[], unseen=[], concealed=[], missing=[], page=dict(live=False, language=True, title=True, zoom_locked=False))
        target = dict(x=40, y=40, w=16, h=16, hit=True)
        screen["targets"] = [target | dict(where=name) | extra for name, extra in (
            ("failed", dict(square=None)), ("missing", {}), ("covered", dict(hit=False, square=None)),
            ("enlarged", dict(square=24)), ("uncertain", dict(square=None, sentence="maybe")),
            ("inline", dict(square=None, sentence="sure")))]
        samples = dict(light=[screen], reflow=dict(overflow=0, wide=[], cut=[], gone=[]))
        report = self.wait(self.tab().evaluate("([samples, limits]) => judgePage(samples, limits)", [samples, pagecheck.limits(None)]))
        self.assertEqual([t["where"] for t in report["observations"]["targets"] if t.get("square_failed")], ["failed"])

    def test_inline_size_exception_does_not_waive_a_blocked_link(self):
        report = self.check(page("a {pointer-events:none}", '<p>Read the <a href="/guide">guide</a> first.</p>'))
        target, = report["observations"]["targets"]
        self.assertEqual((target["minimum_px"], target["size_exception"], target["hit"]), (None, "inline-link", False))
        self.assertIn("shares a line", target["size_exception_reason"])
        blocked, = self.found(report, "state-target-size")
        self.assertEqual((blocked["status"], blocked["disposition"]), ("UNKNOWN", "unresolved"))
        self.assertFalse(report["counts"]["complete"])

    def test_enlarged_hit_areas_and_links_in_sentences_are_not_small_boxes(self):
        style = """<style>html {background:white;font:16px/20px Arial} a.box {position:relative;display:block;
            width:20px;height:20px;margin:40px} .wide::before {content:"";position:absolute;inset:-14px}</style>"""
        small = lambda html: self.rows(self.check(style + html, touch=True), "state-target-size")
        self.assertEqual(small('<a class="box wide" href="#">A</a>'), [])
        self.assertEqual(len(small('<a class="box" href="#">A</a>')), 1)
        # A click on its label reaches a field too.
        self.assertEqual(small('<label style="display:block;width:60px;padding:20px"><input type="checkbox"></label>'), [])
        self.assertEqual(len(small('<p style="padding:20px"><input type="checkbox"></p>')), 1)
        # The words beside a link set the height of its line, so it may be smaller. On a line of its own, only a person can tell.
        for exempt in ("Read the <a href='#'>long guide</a> before you start.", "<a href='#'>Guide</a> or prices", "Read the <b><a href='#'>long guide</a></b> first.",
                       "Before your visit, please <a href='#'>read all of the long guide for people who come by train</a>."):
            report = self.check(f'{style}<p style="width:300px">{exempt}</p>', touch=True)
            self.assertEqual((self.rows(report, "state-target-size"), report["observations"]["targets"][0]["minimum_px"]), ([], None), exempt)
        for unsure in ("Read the long guide before you start.<br><a href='#'>Guide</a>", "Read the long guide before you start.<br><a href='#'>Guide</a>.",
                       "<span style='white-space:pre-line'><a href='#'>Guide</a>.\nBefore you start</span>",
                       "<a href='#'>Guide</a><b style='float:right'>Before you start</b>", "<a href='#'>Guide</a><b style='position:absolute;clip-path:inset(50%)'>Before you start</b>"):
            self.assertEqual(small(f"<p>{unsure}</p>"), ["1 link below the minimum, perhaps in a sentence"], unsure)
        for between in "|", "————":
            self.assertEqual(len(small(f'<p><a href="#">Guide</a> {between} <a href="#">Prices</a></p>')), 2, between)
        # A link over two lines is as high as one of them.
        self.assertRegex(small('<p style="width:120px"><a href="#">All of the long guide</a></p>')[0], "^box [0-9.]+ × 1[0-9] CSS px$")
        self.assertEqual(small('<a href="#"><div style="height:90px">A card</div></a>'), [])

    def test_a_label_is_part_of_its_tick_box(self):
        small = lambda html: self.rows(self.check(page("input {margin:4px}", html)), "state-target-size")
        for kind in "checkbox", "radio":
            tick = f"<input type={kind} id=i>"
            for large in (f'<label style="display:block;padding:12px">{tick} I agree</label>', f'{tick}<label for=i style="display:block;height:48px">I agree</label>',
                          # A link inside goes its own way, but the rest of the label still works.
                          f'<label style="display:block;padding:12px 0;text-align:center">{tick} I agree to <a href="#" style="padding:12px 40px">the terms</a></label>'):
                self.assertEqual(small(large), [], large)
            # Now as high as its line of text, not as the box.
            self.assertRegex(small(f"<label>{tick} I agree</label>")[0], "^box [0-9.]+ × 1[5-9][0-9.]* CSS px$")
            self.assertRegex(small(f"<p>{tick}</p>")[0], "^box 13 × 13 CSS px$")

    def test_a_picture_is_part_of_the_control_around_it(self):
        def sizes(body):
            report = self.check(page("", body))
            return self.rows(report, "state-target-size"), report["counts"]["targets"], report["counts"]["targets_unmeasured"]

        # It takes clicks above the line of text that the link itself is as high as.
        self.assertEqual(sizes('<a href="#"><img src=a.png alt="Home" width=90 height=40></a>'), ([], 1, 0))
        self.assertEqual(sizes('<a href="#"><svg width=32 height=32><title>Home</title></svg></a>'), ([], 1, 0))
        (small,), measured, missed = sizes('<a href="#"><img src=a.png alt="Home" width=16 height=16></a>')
        self.assertRegex(small, "^box 16 × 1[0-9] CSS px$")
        self.assertEqual((measured, missed), (1, 0))
        # Pictures aren't loaded, so the size of a control that takes its size from one isn't known.
        for body in ('<a href="#"><img src=a.png></a>', '<a href="#"><img src=a.png alt="Home"></a>', "<button><img src=a.png alt=''></button>",
                     '<a href="#"><img src=a.png alt=""> Home</a>', '<div style="height:2000px"></div><a href="#"><img src=a.png></a>', "<input type=image src=a.png alt=Go>"):
            self.assertEqual(sizes(body), (["1 control around a picture that was not loaded"], 0, 1), body)
        # Without words of its own, a control goes by those of what it holds.
        for held in "<img src=a.png alt='Our home'>", "<svg width=9 height=9><title>Our home</title></svg>", "<b><i title='Our home'></i></b><img src=a.png>":
            sizes(f'<a href="#">{held}</a>')
            self.assertIn("a “Our home”", self.names.values(), held)

    def test_fade_up_finishes_before_the_first_photograph_and_contrast_in_each_scheme(self):
        from base64 import b64decode
        from pixelcheck import decode_png

        self.page.write_text(page("""
            @keyframes appear {from {opacity:0;transform:translate3d(0,20%,0)} to {opacity:1;transform:translateZ(0)}}
            header {animation:appear 400ms ease-out; padding:16px; color:#ccc; background:#eee}
            @media (prefers-color-scheme:dark) {
                header {animation-fill-mode:forwards; color:#eee; background:#111}
            }
            """, "<header><div>Current balance</div></header>"), encoding="utf-8")
        visuals = {}
        report = self.wait(pagecheck._inspect(self.browser, pagecheck._source(str(self.page)),
                                              pagecheck.limits(TARGETS), pixels=True, visuals=visuals))
        light, dark = report["observations"]["text_runs"]
        self.assertEqual((light["scheme"], light["foreground"], light["background"]), ("light", "#cccccc", ["#eeeeee"]))
        self.assertEqual((dark["scheme"], dark["foreground"], dark["background"]), ("dark", "#eeeeee", ["#111111"]))
        self.assertEqual([(r["scheme"], r["status"]) for r in self.found(report, "color-contrast")], [("light", "FAIL")])
        for scheme, shade in (("light", 238), ("dark", 17)):
            image, _ = visuals["initial"][scheme]
            width, _, rgb = decode_png(b64decode(image))
            pixel = 3 * (18 * width + 18)  # Inside the header padding only after the slide.
            self.assertEqual(rgb[pixel:pixel + 3], bytes([shade]) * 3)

    def test_an_entrance_cannot_hide_a_simultaneous_departure(self):
        report = self.check(page("""
            @keyframes enter {from {opacity:0} to {opacity:1}}
            @keyframes leave {from {opacity:1} to {opacity:0}}
            aside {animation:leave 1s step-end forwards}
            main {animation:enter 1.5s step-end both}
            """, "<aside>Temporary warning</aside><main>New message</main>"))
        effects = [r for r in self.found(report, "color-contrast", "UNKNOWN") if r.get("reason") == "effect"]
        self.assertTrue(any("Temporary warning" in self.names[p] for row in effects for p in row["places"]))
        self.assertFalse(report["observations"]["text_runs"])

    def test_only_visible_stable_final_paint_is_read_after_an_entrance(self):
        report = self.check(page("""
            @keyframes enter {from {opacity:0} to {opacity:1}}
            section {animation:enter 300ms; color:#ccc}
            .gone {opacity:0} .dim {opacity:.5} .tilted {transform:rotate(2deg)}
            """, '<section class="gone">Hidden</section><section class="dim">Dim</section>'
                 '<section class="tilted">Turned</section><section>Readable</section>'))
        self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"], report["counts"]["text_skipped"]),
                         (1, 2, 1))
        failure, = self.found(report, "color-contrast", "FAIL")
        self.assertIn("Readable", self.names[failure["where"]])

    def test_opaque_frames_of_unsettled_fades_are_not_read_as_static_text(self):
        report = self.check(page("""
            @keyframes enter {from {opacity:0} to {opacity:1}}
            p {animation:enter 1s step-start; color:#ccc}
            .hold {animation-play-state:paused} .repeat {animation-iteration-count:infinite}
            .long {animation-duration:60s}
            """, '<p class="hold">Paused</p><p class="repeat">Flashing</p><p class="long">Long</p>'))
        self.assertFalse(report["observations"]["text_runs"])
        self.assertEqual(report["counts"]["text_unmeasured"], 3)
        self.assertTrue(self.found(report, "time-pause", "REVIEW"))

    def test_private_capture_keeps_both_themes_and_only_unique_measured_ids(self):
        self.page.write_text(page(
            "button {width:80px;height:44px} @media (prefers-color-scheme:dark) {.day {display:none}}",
            '<p id="private">Instructions</p><p id="dupe" class="day">First</p><p id="dupe">Second</p>'
            '<button id="submit" aria-label="Submit"></button><div id="unmeasured"></div>',
        ), encoding="utf-8")
        evidence = {"anchors": {}}
        report = self.wait(pagecheck._inspect(self.browser, pagecheck._source(str(self.page)),
                                              pagecheck.limits(TARGETS), inject_result=evidence))
        sample = report["samples"]["initial"]
        self.assertEqual((sample["text"], sample["targets"]), ({"light": 3, "dark": 2}, 1))
        self.assertEqual(len(report["observations"]["text_runs"]), 3)
        first = report["observations"]["text_runs"][0]["where"]
        paragraph = first.partition(" [childNodes[")[0]
        button = report["observations"]["targets"][0]["where"]
        anchors = evidence["anchors"]
        self.assertEqual(set(anchors), {paragraph, button})
        self.assertNotEqual(anchors[paragraph], anchors[button])
        self.assertNotIn("private", json.dumps(anchors))
        self.assertNotIn("submit", json.dumps(anchors))
        self.assertIn(("dark", first), evidence["sampled_text"])
        self.assertNotIn("private", json.dumps(report["samples"]))

    def test_saved_anchors_exclude_passing_twins_values_and_unlabelled_slots(self):
        report = self.check(page(
            ".low {color:#bbb} button,[role=img] {width:80px;height:44px}",
            '<p class="low">Same copy</p><p>Same   copy</p><p class="low">Private amount</p>'
            '<button name="repeat"></button><button name="repeat">Ready</button>'
            '<button name="private-save"></button><button class="only-class"></button>'
            '<button aria-typo="true"><span hidden>private hidden</span></button>'
            '<input value="private input"><textarea>private draft</textarea>'
            '<div contenteditable aria-typo="true">private edit</div>'
            '<div role="img" data-testid="private-chart"></div>',
        ))
        sample = report["samples"]["initial"]
        _, amount = self.found(report, "color-contrast", "FAIL")
        buttons, = [f["places"] for f in report["findings"] if f.get("audit") == "button-name"]
        chart, = [f["where"] for f in report["findings"] if f.get("audit") == "image-alt"]
        self.assertEqual(set(sample["anchors"]), {amount["where"].partition(" [childNodes[")[0], buttons[1], chart})
        self.assertEqual(sample["target_sites"], [buttons[1]])
        for digest in sample["anchors"].values():
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertNotIn("private", json.dumps(sample).lower())

    def test_saved_witnesses_bind_text_segments_and_enclosing_actions_but_not_styling(self):
        def observe(body):
            report = self.check(page(".low {color:#aaa} a {color:inherit}", body))
            sample = report["samples"]["initial"]
            self.assertNotIn("private", json.dumps(sample))
            return set(sample["anchors"].values())

        body = ('<p id="private-total" class="low">Amount <b>in USD</b> due</p>'
                '<a href="order.html?private=1"><span id="private-action" class="low">Review</span></a>')
        before = observe(body)
        self.assertEqual(before, observe(body.replace('class="low"', 'style="color:#999"')))
        # The same aggregate own text, with the words now on different sides of the child.
        split = body.replace("Amount <b>", "Amount due<b>").replace("</b> due", "</b>")
        self.assertNotEqual(before, observe(split))
        self.assertNotEqual(before, observe(body.replace("private=1", "private=2")))

    def test_later_visits_cannot_clear_an_injection_failure_or_replace_the_movement_map(self):
        self.page.write_text(page("html {color-scheme:light dark}", "<p>Details</p>"), encoding="utf-8")
        dark = "matchMedia('(prefers-color-scheme: dark)').matches"
        steps = [(f"{dark} ? ({{{flag}:true}}) : ({{}})", None) for flag in ("protected", "collision", "lost")]
        steps.append((f"{dark} ? ({{stale:true}}) : ({{matched:['one'], moved:{{one:'two'}}}})", None))
        evidence = {}
        self.wait(pagecheck._inspect(self.browser, pagecheck._source(str(self.page)),
                                     pagecheck.limits(TARGETS), inject_steps=steps, inject_result=evidence))
        self.assertEqual(evidence["matched"], ["one"])
        self.assertEqual(evidence["moved"], {"one": "two"})
        for flag in ("protected", "collision", "lost", "stale"):
            self.assertTrue(evidence[flag])

    def test_later_themes_reuse_the_sheet_and_font_after_the_reader_expires(self):
        home, granted = "https://page.invalid/", "https://cdn.invalid/theme"
        html = page("", "<p>Text</p>", '<title>Example</title><link rel="stylesheet" href="site.css">'
                    f'<link rel="stylesheet" href="{granted}">')
        files = {
            home + "site.css": (b'@font-face{font-family:Probe;src:url(type.woff2)}p{font-family:Probe;color:#111}'
                                b'@media(prefers-color-scheme:dark){p{color:#999}}'),
            home + "type.woff2": (ROOT / "fonts" / "roboto-mono-latin-400-normal.woff2").read_bytes(),
            granted: b"p{background:white}",
        }

        def read(url, mime, limit):
            if url not in files:
                raise TimeoutError("Resource time limit reached")
            return files.pop(url)

        source = pagecheck._with_assets((home, html, read), [granted], read=read)
        report = self.wait(pagecheck._inspect(self.browser, source, pagecheck.limits(TARGETS), pixels=True))
        failed, = self.found(report, "color-contrast", "FAIL")
        self.assertEqual(failed["scheme"], "dark")
        self.assertEqual([r["foreground"] for r in report["observations"]["text_runs"]], ["#111111", "#999999"])
        self.assertFalse(files)
        self.assertFalse({"styles", "fonts"} & {r.get("reason") for r in report["findings"]})

    def test_a_missing_sheet_cannot_appear_only_on_a_later_visit(self):
        html = page("html{color-scheme:light dark}", "<p>Text</p>",
                    '<title>Example</title><link rel="stylesheet" href="site.css">')
        reads = []

        def read(url, mime, limit):
            reads.append(url)
            if len(reads) == 1:
                raise ValueError("Unavailable")
            return b"p{color:#999}"

        source = ("https://page.invalid/", html, read)
        report = self.wait(pagecheck._inspect(self.browser, source, pagecheck.limits(TARGETS)))
        self.assertIn("styles", {r.get("reason") for r in report["findings"]})
        self.assertEqual(reads, ["https://page.invalid/site.css"])
        self.assertEqual({r["foreground"] for r in report["observations"]["text_runs"]}, {"#222222"})

    def test_the_dark_scheme_is_measured_when_the_page_has_one(self):
        style = "<style>html {background:white;color:black} %s</style><p>Text</p>"
        dark = "@media (prefers-color-scheme:dark) {html {background:black;color:#222}}"
        report = self.check(style % dark)
        failed, = self.rows(report, "color-contrast", "FAIL")
        self.assertIn("dark", failed)
        self.assertEqual([run["scheme"] for run in report["observations"]["text_runs"]], ["light", "dark"])
        self.assertEqual(self.check(style % "")["findings"], [])
        # Text that looks the same in both schemes counts once.
        same = self.check(page("p {background:#fff;color:#ccc} @media (prefers-color-scheme:dark) {html {background:#000}}", "<p>Text</p>"))
        self.assertEqual(self.rows(same, "color-contrast", "FAIL"), ["1.61:1"])

    def test_same_colours_can_have_different_contrast_requirements_in_the_dark(self):
        html = page("""
            p {color:#777} .large {font-size:24px} .bold {font-size:19px; font-weight:700}
            .icon {font-family:"Material Icons"} .night {display:none}
            .ordinary {color:red; background:blue; font-size:18px}
            @media (prefers-color-scheme:dark) {
                .large {font-size:16px} .bold {font-weight:400} .icon {font-family:Arial}
                .night {display:block} .ordinary {font-size:17px}
            }""", '<p class="large">Large</p><p class="bold">Bold</p><p class="icon">Save</p>'
                  '<p class="night">Night</p><p class="ordinary">Same requirement</p>')
        for report in (self.check(html), self.wait(self.tab().evaluate(AUDIT, html))):
            rows = [r for r in self.found(report, "color-contrast") if "ratio" in r]
            self.assertEqual([(r["scheme"], r["status"]) for r in rows],
                             [("light", "REVIEW"), ("light", "FAIL")] + [("dark", "FAIL")] * 4)
            self.assertIn("possible symbol", rows[0]["observed"])
            self.assertIn("at or above 3:1", rows[0]["observed"])
            self.assertEqual([r["scheme"] for r in report["findings"] if r.get("audit") == "chromostereopsis-pair"], ["dark"])
            self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_skipped"]), (5, 0))

    def test_text_cut_off_at_the_narrow_width_is_reviewed_unless_it_scrolls(self):
        # The outer box hides whatever sticks out. A row that scrolls inside it still shows everything.
        row = page("section {overflow:hidden} div {white-space:nowrap;overflow-x:%s}", "<section><div>" + "word " * 40 + "</div></section>")
        self.assertEqual(self.rows(self.check(row % "visible"), "type-user-scaling", "REVIEW"), ["text in 1 element cut off at 320 CSS px wide"])
        self.assertEqual(self.rows(self.check(row % "auto"), "type-user-scaling"), [])

    def test_content_that_leaves_the_narrow_screen_is_reviewed_unless_it_was_away_before(self):
        row = ".row {display:grid;grid-template-columns:repeat(3,400px)}"
        body = '<div class="row"><b>Name</b><b>Dose</b><button aria-label="Approve" style="width:48px;height:48px"></button></div>'
        for name, css in {"the page hides it": "html {overflow-x:hidden}", "a box hides it": "body {overflow:hidden} html {overflow:auto}"}.items():
            with self.subTest(name):
                narrow = [f for f in self.found(self.check(page(row + css, body)), "type-user-scaling")
                          if f.get("audit") != "text-zoom-clipped"]
                self.assertEqual(len(narrow), 1, narrow)
                self.assertEqual((narrow[0]["status"], narrow[0]["observed"]), ("REVIEW", "2 elements pushed out of reach at 320 CSS px wide"))
        for name, css in {"a drawer that is closed at any width": "html {overflow-x:hidden} .row {position:absolute;left:1300px}",
                          "a row that scrolls": ".row {overflow-x:auto}"}.items():
            with self.subTest(name):
                self.assertEqual(self.rows(self.check(page(row + css, body)), "type-user-scaling"), [])

    def test_sideways_scrolling_names_what_causes_it(self):
        for name, css, body, cause in (
                ("a wide box", "div {width:600px}", "<p>Text</p><div><b>Wide</b></div>", ":nth-child(2)"),
                ("a long word", "", "<p>Text</p><p>" + "a" * 90 + "</p>", ":nth-child(2)"),
                ("a page that runs from right to left", "html {direction:rtl} div {width:600px}", "<p>Text</p><div><b>Wide</b></div>", ":nth-child(2)")):
            with self.subTest(name):
                found, = self.found(self.check(page(css, body)), "type-user-scaling")
                self.assertRegex(found["observed"], "horizontal overflow")
                self.assertEqual(found["places"], [f"html > :nth-child(2) > {cause}"])

    def test_controls_that_were_never_in_view_are_counted_and_named(self):
        report = self.check(PAGES["a panel that scrolls"])
        self.assertEqual((report["counts"]["targets"], report["counts"]["targets_unmeasured"]), (0, 1))
        found, = self.found(report, "state-target-size", "UNKNOWN")
        self.assertEqual((found["observed"], found["places"]), ("1 control outside the sampled screens", ["html > :nth-child(2) > :nth-child(1) > :nth-child(3)"]))

    def test_a_low_ratio_that_may_be_fine_is_reviewed_and_never_failed(self):
        for name, (body, doubt) in DOUBTFUL.items():
            with self.subTest(name):
                low, clear = ([row for row in self.found(self.check(page("", body.format(f"color:{colour}"))), "color-contrast") if "ratio" in row]
                              for colour in ("#bbb", "#222"))
                self.assertEqual([row["status"] for row in low], ["REVIEW"])
                self.assertRegex(low[0]["observed"], f"^1.92:1; .*{doubt}")
                self.assertEqual(low[0]["disposition"], "unresolved")
                # The same text in a colour that is dark enough raises no question.
                self.assertEqual(clear, [])

    def test_text_is_measured_only_when_nothing_can_change_its_colours(self):
        for name, (css, reason) in UNSURE.items():
            with self.subTest(name):
                report = self.check(page(css, "<p>Text</p>"))
                self.assertEqual(report["counts"]["text_runs"], 0)
                self.assertRegex(" ".join(self.rows(report, "color-contrast", "UNKNOWN")), reason)
        for name, (css, (ink, paper)) in SURE.items():
            with self.subTest(name):
                run, = self.check(page(css, "<div></div><p>Text</p>"))["observations"]["text_runs"]
                self.assertEqual((run["foreground"], run["background"][-1:]), (ink, paper))

    def test_text_that_can_lie_on_a_photo_is_not_measured_without_it(self):
        for size in "alt=''", "alt='People skiing'":
            body = f"<div><img src=a.jpg {size}><p><b>Text</b></p></div>"
            for name, css in (ON_A_PHOTO | BESIDE_A_PHOTO).items():
                with self.subTest(name, size=size):
                    report = self.check(page("body {width:600px;padding-top:60px} img {width:100%} p {margin:0} b {color:#ccc}" + css, body))
                    low = self.rows(report, "color-contrast", "FAIL")
                    if name in BESIDE_A_PHOTO:
                        self.assertEqual(low, ["1.61:1"])
                    else:
                        self.assertEqual((low, report["counts"]["text_unmeasured"]), ([], 1))
                        self.assertRegex(" ".join(self.rows(report, "color-contrast", "UNKNOWN")), "picture.* in 2 elements")

    def test_a_later_float_below_a_cleared_photo_can_outgrow_its_parent(self):
        body = '<section><article><img alt="" src="photo.png"></article></section><div><p>Text</p></div>'
        css = ("article, p {float:left;width:100%;margin:0} article {position:relative} img {display:block;width:100%}"
               "section::after {content:'';display:table;clear:both} p {color:#ccc}")
        self.assertEqual(self.rows(self.check(page(css, body)), "color-contrast", "FAIL"), ["1.61:1"])
        for escaped in ("img {position:absolute}", "article {height:0}", "p {margin-top:-6px}"):
            with self.subTest(escaped):
                report = self.check(page(css + escaped, body))
                self.assertEqual(report["counts"]["text_runs"], 0)

    def test_a_missing_fixed_picture_is_bounded_only_by_a_stable_clip(self):
        body = '<header><img alt="" src="photo.png"></header><p>Text</p>'
        css = ("header {position:fixed;top:0;left:0;right:0;height:40px;overflow:hidden;pointer-events:none}"
               "img {display:block;width:100%} p {margin:80px 0 0;color:#ccc}")
        self.assertEqual(self.rows(self.check(page(css, body)), "color-contrast", "FAIL"), ["1.61:1"])
        for unsafe in ("header {height:auto}", "header {overflow:visible}",
                       "header {overflow:clip;overflow-clip-margin:100px}", "img {position:fixed;top:0}",
                       "header {height:160px}", "header {height:auto} p {background:white}"):
            with self.subTest(unsafe):
                report = self.check(page(css + unsafe, body))
                self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"]), (0, 1))

    def test_an_unknown_width_in_fixed_rows_can_reach_across_but_not_below_the_bar(self):
        body = ('<header><div><a><img alt="" src="logo.png"></a></div><div></div></header>'
                '<p>Across</p><p>Below</p>')
        css = ("header {position:fixed;inset:0 0 auto;pointer-events:none;display:flex;flex-direction:column}"
               "div {height:40px;display:flex;align-items:center} img {height:32px;display:block}"
               "p {margin:0;color:#ccc} p+p {margin-top:120px}")
        report = self.check(page(css, body))
        self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"]), (1, 1))
        self.assertGreater(report["observations"]["text_runs"][0]["y"], 80)
        for change in ("img {height:auto}", "div {flex-wrap:wrap}", "img {height:300px}"):
            with self.subTest(change):
                self.assertEqual(self.check(page(css + change, body))["counts"]["text_runs"], 0)

    def test_an_offscreen_clip_contains_a_missing_picture_only_if_its_wrapper_cannot_grow(self):
        body = '<header><section><button><img alt="" src="icon.png"></button></section></header><p>Text</p>'
        css = ("header {position:fixed;top:-100%;left:0;right:0;pointer-events:none}"
               "section {overflow:auto} button {width:48px;height:48px;overflow:visible} p {color:#ccc}")
        self.assertEqual(self.rows(self.check(page(css, body)), "color-contrast", "FAIL"), ["1.61:1"])
        for change in ("section {overflow:visible}", "button {height:auto}"):
            with self.subTest(change):
                self.assertEqual(self.check(page(css + change, body))["counts"]["text_runs"], 0)

    def test_a_zero_width_tracking_image_cannot_expand_but_a_css_override_can(self):
        body = '<noscript><img width="0" height="0" alt="" src="tracker.png"></noscript><p>Text</p>'
        css = "img {position:absolute;top:0;left:0;height:auto;max-width:100%} p {color:#ccc}"
        self.assertEqual(self.rows(self.check(page(css, body)), "color-contrast", "FAIL"), ["1.61:1"])
        report = self.check(page(css + "img {width:100%}", body))
        self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"]), (0, 1))

    def test_only_the_shapes_of_a_drawing_lie_over_text(self):
        # A diagram's lines, drawn over the whole page. Only the first word has one across it.
        def measured(shape, more=""):
            drawing = f'<svg style="position:absolute;inset:0;width:600px;height:400px;pointer-events:none" fill=none stroke=red stroke-width=2 {more}>{shape}</svg>'
            return self.check(page("body {margin:0} p {position:absolute;margin:0;left:20px}", f'<p style="top:20px">One</p><p style="top:220px">Two</p>{drawing}'))["counts"]["text_runs"]

        self.assertEqual(measured(""), 2)
        self.assertEqual(measured('<path d="M0 0 C 40 30, 40 30, 300 60"/>'), 1)
        self.assertEqual(measured('<g transform="scale(2)"><path d="M0 15h200"/></g>'), 1)
        self.assertEqual(measured('<path d="M0 100 C 200 100, 200 300, 400 300"/><circle cx=300 cy=200 r=40 />'), 2)
        self.assertEqual(measured('<rect x=10 y=10 width=80 height=40 fill="#eee" stroke=none />'), 1)
        self.assertEqual(measured('<defs><rect width=600 height=400 fill="#eee"/></defs>'), 2)
        # Not certain: everything it could reach is left out.
        self.assertEqual(measured('<path d="M0 100h9" filter="url(#x)"/>'), 0)
        self.assertEqual(measured('<path d="M0 100h9"/>', 'class="own"'), 2)

    def test_what_scrolls_by_itself_is_gone_through_and_put_back(self):
        rows = "".join(f'<li><a href="#" style="display:block;height:30px">Row {n}</a></li>' for n in range(40))
        style = "ul {height:200px;overflow:auto;margin:0;padding:0} li {height:40px;list-style:none} p {margin:0}"
        for name, css, body, runs in (("a list", style, f"<p>Top</p><ul>{rows}</ul>", 41), ("a list in a locked page", style + " html {overflow:hidden}", f"<ul>{rows}</ul>", 40),
                                      ("one further down", style, f'<div style="height:2000px"></div><ul>{rows}</ul>', 40)):
            with self.subTest(name):
                counts = self.check(page(css, body))["counts"]
                self.assertEqual((counts["text_runs"], counts["text_unmeasured"], counts["targets"], counts["targets_unmeasured"]), (runs, 0, 40, 0))
        # Only so far, and it says what is left.
        report = self.check(page(style, f"<ul>{rows * 9}</ul>"))
        self.assertGreater(report["counts"]["targets"], 50)
        self.assertGreater(report["counts"]["targets_unmeasured"], 200)
        self.assertFalse([row for row in report["findings"] if row.get("reason") == "length"])
        tab = self.tab()
        self.assertEqual(self.wait(tab.evaluate("""html => {
            document.body.innerHTML = html;
            const list = document.querySelector('ul');
            list.scrollTop = 30;
            let steps = 0;
            while (samplePage(window, {advance: true}) && steps < 90) steps++;
            return [list.scrollTop, samplePage.panels.has(window), steps > 5];
        }""", f"<style>{style}</style><ul>{rows}</ul>")), [30, False, True])

    def test_only_what_shows_of_a_box_can_lie_over_text(self):
        dark = "section {height:20px;overflow:%s} b {display:block;height:90px;background:#222} p {margin:0}"
        body = "<section><b></b></section><p>Text</p>"
        self.assertEqual(self.check(page(dark % "hidden", body))["counts"]["text_runs"], 1)
        self.assertEqual(self.check(page(dark % "visible", body))["counts"]["text_runs"], 0)
        self.assertEqual(self.check(page(dark % "clip", body))["counts"]["text_runs"], 1)
        self.assertEqual(self.check(page(dark % "clip;overflow-clip-margin:60px", body))["counts"]["text_runs"], 0)
        # The box around a link on two lines covers text that the link itself doesn't touch.
        link = page("a {background:#ccf}", "<p>One two three <a href='#'>four<br>five six</a> seven eight</p>")
        self.assertEqual(self.check(link)["counts"]["text_runs"], 4)

    def test_page_language_and_title_are_required(self):
        style = "<style>html {background:white}</style><p>Text</p>"
        report = self.check(style, head="<html>")
        self.assertEqual({r["rule"] for r in report["findings"] if r["status"] == "FAIL"},
                         {"type-language", "state-orientation"})
        script = "<script>document.documentElement.lang='en'; document.title='Ready'</script>"
        row, = self.found(self.check(style + script, head='<html lang="en_US"><title>T</title>'), "type-language")
        self.assertEqual((row["audit"], row["status"]), ("html-lang-valid", "FAIL"))
        # These are failures of the supplied HTML, not a prediction about the live page.
        for extra, gap in ((script, "scripts"), ("<link rel=stylesheet href=gone.css>", "styles")):
            report = self.check(extra + style, head='<html lang=" "><title> </title>')
            self.assertTrue(any(row.get("reason") == gap and row["status"] == "UNKNOWN" for row in report["findings"]))
            for rule, audit in (("type-language", "html-has-lang"), ("state-orientation", "document-title")):
                row, = self.found(report, rule)
                self.assertEqual((row["status"], row["audit"]), ("FAIL", audit))
                self.assertNotIn("unless", row)
                self.assertIn("supplied HTML", row["observed"])

    def test_a_section_on_its_own_is_not_judged_as_a_whole_page(self):
        section = "<style>section {background:#fff}</style><section><p style='color:#999'>Low</p><a href=#prices>Prices</a><button></button></section>"
        found = lambda **head: {row.get("audit") or row["observed"] for row in self.check(section, **head)["findings"]}
        whole, alone = found(head="<html>"), found(head=None)
        self.assertEqual(whole - alone, {"html-has-lang", "document-title", "broken-fragment", "no viewport setting for phones"})
        # What the section itself shows still counts, and what was left out is said.
        self.assertEqual(alone - whole, {"only a section of a page"})
        self.assertLessEqual({"2.85:1", "button-name"}, alone)
        fragment = self.check('<meta name=viewport content="user-scalable=no">' + section, head=None)
        self.assertNotIn("page", fragment["observations"])
        self.assertFalse(any(row.get("audit") == "meta-viewport" for row in fragment["findings"]))

    def test_an_aria_name_without_the_visible_words_is_reviewed(self):
        style = "<style>html {background:white} button {width:200px;height:48px}</style>"
        named = lambda html: self.rows(self.check(style + html), "state-label-in-name")
        self.assertEqual(len(named('<button aria-label="private">Reset view</button>')), 1)
        self.assertEqual(named('<button aria-label="Reset view now">Reset view</button>'), [])
        self.assertEqual(named('<button aria-label="Close">X</button>'), [])
        # A one-letter word may be missing from the name, but it isn't wrong to keep it.
        self.assertEqual(named('<button aria-label="Follow all 3 steps: two patients">Follow all 3 steps</button><button aria-label="Close">X Close</button>'), [])
        # A name can come from another element.
        self.assertEqual(len(named('<b id="name">private</b><button aria-labelledby="name">Reset view</button>')), 1)
        self.assertEqual(named('<b id="name">Reset view now</b><button aria-labelledby="name">Reset view</button>'), [])

    def test_hidden_focus_stops_are_reviewed_and_inert_ones_are_not(self):
        page = """<style>html {background:white} .away {position:absolute;left:-900px}
            .clip {position:absolute;width:1px;height:1px;overflow:hidden}</style><p>Text</p>
            <div class="away" %s><a href="#">private</a></div><a class="clip" href="#" %s>private</a>"""
        report = self.check(page % ("", ""))
        row, = self.rows(report, "state-focus-order", "REVIEW")
        self.assertIn("2 focusable", row)
        self.assertEqual(report["counts"]["UNKNOWN"], 0)
        self.assertNotIn("private", json.dumps(report))
        # Nothing takes focus now, but the text nobody can see is still counted.
        finding, = self.check(page % ("inert", "inert"))["findings"]
        self.assertEqual((finding["status"], finding["rule"], finding["count"]), ("REVIEW", "color-contrast", 2))

    def test_what_shows_on_focus_or_has_a_label_is_not_out_of_sight(self):
        def hidden(css, body):
            return [row["count"] for row in self.found(self.check(page(css, "<p>Text</p>" + body)), "state-focus-order")]

        skip, sr = '<a class="skip" href="#main">Skip</a>', "position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)"
        shown = {
            "moved back": (".skip {position:absolute;left:-9999px} .skip:focus {left:8px}", skip),
            "unclipped": (f".skip {{{sr}}} .skip:focus-visible {{clip-path:none;width:auto;height:auto}}", skip),
            "hidden only without focus": (f".skip:not(:focus):not(:focus-within) {{{sr}}}", skip),
            "by an escaped utility class": (f".skip {{{sr}}} .focus\\:not-sr-only:focus {{position:static;width:auto;clip-path:none}}",
                                            skip.replace("skip", "skip focus:not-sr-only", 1)),
            "nested": (".skip {opacity:0; &:is(:hover, :focus) {opacity:1}}", skip),
            "a row's buttons": (".row button {opacity:0} .row:focus-within button {opacity:1}", '<div class="row"><button>Delete</button></div>'),
            "a switch beside it": ("input {opacity:0} input:focus-visible + i {outline:2px solid}", '<input type=checkbox role=switch aria-label=Wifi><i>On</i>'),
            "a frame around it": ("select {opacity:0} .pick:focus-within {outline:2px solid}", '<div class="pick">Size <select aria-label=Size><option>S</select></div>'),
            "a tab over its label": ("input {position:absolute;opacity:0}", "<label><input type=radio name=a>Web address</label>"),
            "a button for a file": (f"input {{{sr}}}", "<label for=f>Choose a file</label><input type=file id=f>"),
        }
        for name, (css, body) in shown.items():
            with self.subTest(name):
                self.assertEqual(hidden(css, body), [])
        lost = {
            "only an outline": (f".skip {{{sr}}} .skip:focus {{outline:2px solid;color:red}}", skip),
            "only for the mouse": (".row button {opacity:0} .row:hover button {opacity:1}", '<div class="row"><button>Delete</button></div>'),
            "another element's focus": (".skip {position:absolute;left:-9999px} .other:focus {left:8px}", skip),
            "a label that is hidden too": (f"input, label {{{sr}}}", "<label for=f>Choose a file</label><input type=file id=f>"),
        }
        for name, (css, body) in lost.items():
            with self.subTest(name):
                self.assertEqual(hidden(css, body), [1])
        # What is missing could still show it.
        for extra, unless in (("", None), ("<script>1</script>", ["scripts"]), ("<link rel=stylesheet href=gone.css>", ["styles"])):
            row, = self.found(self.check(page(f".skip {{{sr}}}", extra + skip)), "state-focus-order")
            self.assertEqual(row.get("unless"), unless)

    def test_text_in_folded_details_says_so(self):
        row, = self.found(self.check(page("", "<p>Text</p><details><summary>More</summary><p>One</p>Two</details><p hidden>Three</p>")), "color-contrast", "REVIEW")
        self.assertEqual(row["observed"], "text in 3 elements not judged: 1 out of sight, 2 in folded details")
        self.assertIn("open attribute", row["next"])
        row, = self.found(self.check(page("", "<p>Text</p><p hidden>Three</p>")), "color-contrast", "REVIEW")
        self.assertNotIn("open attribute", row["next"])

    def test_a_site_root_resolves_absolute_styles(self):
        (self.root / "app.css").write_text("html {background:white} p {color:#999}", encoding="utf-8")
        page = '<link rel="stylesheet" href="/app.css"><p>Text</p>'
        self.assertEqual(self.rows(self.check(page, root=self.root), "color-contrast"), ["2.85:1"])
        self.assertGreater(self.check(page)["counts"]["UNKNOWN"], 0)

    def test_no_browser_outlives_a_check(self):
        """However it ends: with an answer, out of time on a page that never finishes its layout, or with its caller killed."""
        temp = self.root / "temp"
        temp.mkdir()

        def running():
            command = (["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | ForEach-Object CommandLine"]
                       if os.name == "nt" else ["ps", "-eo", "args="])
            listed = subprocess.run(command, capture_output=True, text=True, errors="replace").stdout.splitlines()
            # Chrome's own command line names its throwaway profile. An ended process is still listed, and still
            # holds memory, until Windows has removed it.
            return [line for line in listed if str(temp) in line]

        def nothing_left():
            deadline = monotonic() + 60
            while (left := running() + list(temp.iterdir())) and monotonic() < deadline:
                sleep(0.5)
            self.assertEqual(left, [])

        with patch.dict(os.environ, TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp)):
            self.page.write_text(page("", "<p>Text</p>"), encoding="utf-8")
            self.assertEqual(pagecheck.inspect_page(self.page, {"targets": TARGETS})["counts"]["text_runs"], 1)
            nothing_left()
            self.page.write_text(page("div {columns:2}", "<div>a " * 24 + "</div>" * 24), encoding="utf-8")
            with patch("pagecheck._SECONDS", 10), self.assertRaisesRegex(ValueError, "after 10 seconds, so it was stopped"):
                pagecheck.inspect_page(self.page, {"targets": TARGETS})
            nothing_left()
            script = "import pagecheck, sys; pagecheck.inspect_page(sys.argv[1], {'targets': None})"
            with subprocess.Popen([sys.executable, "-B", "-c", script, str(self.page)], cwd=Path(__file__).parent) as caller:
                while caller.poll() is None and not (started := running()):
                    sleep(0.2)
                caller.kill()
            self.assertTrue(started, "The caller ended before it opened a browser")
            nothing_left()

    def test_text_a_page_only_pretends_to_hide_is_measured(self):
        for name, parts in SHOWN.items():
            with self.subTest(name):
                report = self.check(page(*parts))
                self.assertEqual(self.rows(report, "color-contrast", "FAIL"), ["1.61:1"])
                self.assertEqual(report["counts"]["text_unmeasured"] + report["counts"]["text_skipped"], 0)

    def test_words_the_sampler_cannot_read_are_unknown(self):
        for name, parts in UNREAD.items():
            with self.subTest(name):
                self.assertEqual(self.check(page(*parts))["counts"]["UNKNOWN"], 1)

    def test_text_nobody_can_see_is_counted_and_reviewed(self):
        for name, parts in UNSEEN.items():
            with self.subTest(name):
                css, body = parts
                report = self.check(page(css, "<h1>Refunds</h1>" + body))
                self.assertEqual((report["counts"]["text_skipped"], report["counts"]["UNKNOWN"]), (1, 0))
                self.assertIn(("REVIEW", "color-contrast"), [(row["status"], row["rule"]) for row in report["findings"]])
                self.assertNotIn("private", json.dumps(report))

    def test_phone_layout_reviews_are_separate_from_viewport_restrictions(self):
        shrunk = "no viewport setting for phones"
        for content, reviews, locked in (
                (None, [shrunk], False), ("", [shrunk], False), ("width=1024", ["viewport set to 1024 CSS px on phones"], False),
                ("width=device-width", [], False), ("initial-scale=1", [], False), ("WIDTH = device-width; user-scalable = NO", [], True),
                ("width=device-width, maximum-scale=1.99", [], True), ("user-scalable=0", [shrunk], True),
                ("width=device-width, maximum-scale=2, user-scalable=1", [], False), ("width=device-width,maximum-scale=5,user-scalable=yes", [], False)):
            with self.subTest(content):
                head = '<html lang="en"><title>Sample</title>' + ("" if content is None else f'<meta name="Viewport" content="{content}">')
                report = self.check("<p>Text</p>", head=head)
                self.assertEqual(self.rows(report, "type-user-scaling", "REVIEW"), reviews)
                self.assertIs(report["observations"]["page"]["zoom_locked"], locked)
                self.assertEqual([r.get("audit") for r in self.found(report, "type-user-scaling", "FAIL")], ["meta-viewport"] if locked else [])

    def test_repeated_or_malformed_viewport_zoom_settings_are_unknown(self):
        single = page("", "<p>Text</p>")
        cases = {name: PAGES[name] for name in ("two viewport tags", "missing viewport separator")}
        for content in ("user-scalable=1;USER-SCALABLE=no", "maximum-scale=2, maximum-scale=2", "maximum-scale=1.5x",
                        "maximum-scale=-1", "maximum-scale=1, user-scalable=maybe", "user-scalable=0.5"):
            cases[content] = single.replace("width=device-width", "width=device-width, " + content)
        for name, html in cases.items():
            with self.subTest(name):
                report = self.check(html)
                self.assertIsNone(report["observations"]["page"]["zoom_locked"])
                row, = self.found(report, "type-user-scaling")
                self.assertEqual((row["audit"], row["status"], row["reason"], row["count"]), ("meta-viewport", "UNKNOWN", "viewport", 0))
                self.assertFalse(report["counts"]["complete"])

    def test_each_finding_names_what_to_look_for_in_the_source(self):
        report = self.check(page("button, input, a {display:block;width:12px;height:12px;padding:0;border:0} p {color:#ccc}", '''
            <button id="add" class="x">+</button><button class="x wide">×</button><button><script>private()</script></button><button title="Close"></button>
            <input id="who" value="private" placeholder="Name"><label>Email <input value="private"></label><input type="submit" value="Send">
            <nav class="menu"><ul><li><a href="#"></a></li></ul></nav><p class=" muted ">Delivery is\n <b>worked</b> out after you have paid for all of it</p>'''))
        named = [self.names[place] for row in report["findings"] if row["rule"] in ("color-contrast", "state-target-size") and "reason" not in row
                 for place in row.get("places") or [row["where"]]]
        self.assertCountEqual(named, [
            "button#add “+”", "button.x “×”", "button", "button “Close”", "input#who “Name”", "input “Email”", "input “Send”", "a in nav.menu",
            "p.muted “Delivery is”", "b “worked”", "p.muted “out after you have paid for all of it”"])
        self.assertNotIn("private", json.dumps(self.names))

    def test_a_long_name_ends_at_a_whole_word_number_or_character(self):
        family, flag = "\U0001F469\u200D\U0001F469\u200D\U0001F467", "\U0001F1E9\U0001F1EA"
        for text, name in (("The total for this order is due on 31 December", "The total for this order is due on 31…"),
                           ("The balance on the main account is 1,234,567.89 pounds", "The balance on the main account is…"),
                           (family * 9, family * 4 + "…"), (flag * 20, flag * 9 + "…"), ("x" * 60, "x" * 39 + "…"), ("As long as it is allowed to be at most.", None)):
            self.check(page("p {color:#ccc}", f"<p>{text}</p>"))
            self.assertIn(f"p “{name or text}”", self.names.values())

    def test_each_fault_in_the_markup_has_its_code_and_a_near_miss_has_none(self):
        source = "\n".join((ROOT / "tools" / name).read_text(encoding="utf-8") for name in ("colour.js", "pagecheck.js", "findings.js"))
        tab = self.wait(self.wait(self.browser.new_context(offline=True, java_script_enabled=False)).new_page())
        for code, bodies in (FAULTS | {"": FINE}).items():
            for body in bodies:
                with self.subTest(body):
                    self.wait(tab.set_content('<!doctype html><html lang="en"><title>Sample</title><body>' + body))
                    found = self.wait(tab.evaluate("() => {" + source + """
                        return samplePage(window, {floor: 24}).markup.filter(({foreground, background}) =>
                            !foreground || contrastOf(foreground, background) < 3).map(({code}) => code);}"""))
                    self.assertEqual(set(found), {code} if code else set())

    def test_a_fault_in_the_markup_fails_only_if_nothing_could_undo_it(self):
        def statuses(body):
            return {row["audit"]: row["status"] for row in self.check(page("", body))["findings"] if "audit" in row}

        body = "<button></button><p role=buton>Text</p><button tabindex=3>Go</button><input type=search placeholder=Find>"
        doubts = {"tabindex": "REVIEW", "placeholder-only": "REVIEW"}
        self.assertEqual(statuses(body), doubts | {"button-name": "FAIL", "aria-roles": "FAIL"})
        self.assertEqual(statuses(body + "<script>1</script>"), doubts | {"button-name": "REVIEW", "aria-roles": "FAIL"})
        self.assertEqual(statuses("<link rel=stylesheet href=gone.css>" + body), doubts | {"button-name": "REVIEW", "aria-roles": "REVIEW"})
        # A redirect at once is not a time limit, and it doesn't take the page away before it is measured.
        self.assertEqual(statuses("<meta http-equiv=refresh content='0; url=/next'><p>Text</p>"), {})
        self.assertEqual(statuses("<meta http-equiv=refresh content='1; url=/next'><p>Text</p>"), {"meta-refresh": "FAIL"})
        # The same for every code.
        screen = dict(runs=[], targets=[], unread=[], unseen=[], concealed=[], page=dict(live=False, language=True, lang_given=True, title=True, zoom_locked=False),
                      markup=[dict(code=code, where="html") | (dict(foreground="#333333", background=["#000000"]) if "text-block" in code else {}) for code in FAULTS])
        for missing, failed in (([], FAULTS.keys() - DOUBTS), (["scripts"], FAULTS.keys() - DOUBTS - ABSENT), (["shadow"], FAULTS.keys() - DOUBTS - ABSENT), (["styles"], {"meta-refresh", "ambiguous-aria-ref"})):
            with self.subTest(missing):
                samples = dict(light=[screen | dict(missing=[["document", code] for code in missing])], dark=None, reflow=dict(overflow=0, wide=[], cut=[], gone=[]))
                report = self.wait(self.tab().evaluate("([samples, limits]) => judgePage(samples, limits)", [samples, pagecheck.limits(None)]))
                found = {row["audit"]: (row["status"], row.get("unless")) for row in report["findings"] if "audit" in row}
                # A finding that would have been a FAIL says what is missing that could still put it right.
                self.assertEqual(found, {code: ("FAIL" if code in failed else "REVIEW", None if code in failed | DOUBTS else missing) for code in FAULTS})

    def test_a_page_without_visible_text_is_unknown_not_fine(self):
        self.assertEqual(self.rows(self.check(page("", "<div></div>")), "color-contrast"), ["no visible text samples"])

    def test_only_a_button_that_chrome_draws_itself_has_unknown_paint(self):
        style = "button {width:90px;height:40px} "
        drawn = {"nothing": "", "a size and a font": "button {font:20px Arial;padding:9px;color:red}", "a shadow": "button {box-shadow:0 1px red}",
                 "reverted colours": "button {background:revert}", "another medium": "@media print {button {background:red}}",
                 "another state": "button:hover {background:red}"}
        own = {"a background": "button {background:#eee}", "the same background again": "button {background:ButtonFace}",
               "square corners": "button {border-radius:0}", "no border": "button {border:0}", "no image": "button {background-image:none}",
               "a nested rule": "body {& button {border-radius:0}}", "a layer": "@layer base {button {border-radius:0}}",
               "a style attribute": None}
        for name, css in (drawn | own).items():
            with self.subTest(name):
                button = '<button style="border-radius:0">Go</button>' if css is None else "<button>Go</button>"
                counts = self.check(page(style + (css or ""), button))["counts"]
                self.assertEqual((counts["text_runs"], counts["UNKNOWN"]), (0, 1) if name in drawn else (1, 0))
        # Only a button has a look of its own to lose.
        self.assertEqual(self.check(page("", '<a href="#" style="appearance:button">Go</a>'))["counts"]["text_runs"], 1)

    def test_the_background_of_the_page_reaches_past_the_box_that_declares_it(self):
        low = '<div style="height:1200px"></div><p style="color:#999">Low</p>'
        for css in ("html,body {height:100%}", "html {background:none} html,body {height:100%} body {background:#fff}"):
            with self.subTest(css):
                self.assertEqual([row["observed"] for row in self.check(page(css, low))["findings"]], ["2.85:1"])

    def test_a_symbol_is_reviewed_at_three_to_one_and_punctuation_belongs_to_its_words(self):
        rows = {row["foreground"]: row for row in self.check(page("", """
            <p><b style="color:#3a3">●</b> <b style="color:#bbb">✕</b> <b style="color:#555">→</b> Ready</p>
            <p style="color:#999">Read <a href="#">this</a>.</p>"""))["findings"] if "ratio" in row}
        self.assertEqual({colour: (row["status"], row["limit"]) for colour, row in rows.items()},
                         {"#33aa33": ("REVIEW", 3), "#bbbbbb": ("REVIEW", 3), "#999999": ("FAIL", 4.5)})

    def test_new_static_must_rules_precision_negative_cases(self):
        html = page(
            "html {background:#fff} "
            "@keyframes dvslow {from {opacity:.5} to {opacity:1}} .slow {animation:dvslow 1.2s infinite;width:40px;height:40px} "
            "button {user-select:none}",
            '<main><div class="slow">Gentle</div>'
            '<button type="button">Pause animation</button>'
            '<code>REC-1042</code>'
            '<p role="alert">Please enter a valid nine-digit routing number before saving.</p>'
            '<p dir="rtl">سجل المريض <bdi>D-1042/A</bdi> يحتاج مراجعة</p></main>',
        )
        audits = {row.get("audit") for row in self.check(html)["findings"]}
        for bad in ("rapid-flashing", "copy-blocked", "error-text-clipped", "unisolated-bidi"):
            self.assertNotIn(bad, audits)

        clean_amt_emoji = page(
            "html {background:#fff}",
            '<main><p>Administer 0.5 mg IV or 5 mg orally. Clinician: 👩‍⚕️ Region: 🇯🇵.</p></main>',
        )
        audits2 = {row.get("audit") for row in self.check(clean_amt_emoji)["findings"]}
        self.assertNotIn("unsafe-amount-format", audits2)
        self.assertNotIn("broken-grapheme", audits2)

    def tab(self, **options):
        tab = self.wait(self.wait(self.browser.new_context(offline=True, **options)).new_page())
        self.wait(tab.goto((ROOT / "audit.html").as_uri()))
        return tab

    def test_the_command_line_and_the_audit_page_give_the_same_answers(self):
        def answers(findings):
            return sorted((row["rule"], row["status"], row["disposition"], row["disposition_reason"],
                           row["where"], row["observed"], row["expected"], row.get("audit", ""),
                           *(row["places"] if "audit" in row and "places" in row else ())) for row in findings)

        tabs, named = [self.tab(**options) for options in VISITORS], set()
        faults = self.wait(tabs[0].evaluate("AuditFindings.faults"))
        for name, html in PAGES.items():
            report = self.check(html, head=None)
            findings = report["findings"]
            named |= {row["rule"] for row in findings}
            for row in findings:
                if "audit" in row:
                    self.assertEqual(faults[row["audit"]][0], row["rule"])
            for visitor, tab in enumerate(tabs):
                with self.subTest(name, visitor=visitor):
                    audited = self.wait(tab.evaluate(AUDIT, html))
                    self.assertEqual(answers(audited["findings"]), answers(findings))
                    self.assertEqual(audited.get("page"), report["observations"].get("page"))
                    shown = audited["shown"]
                    # Both headlines give the same numbers.
                    self.assertEqual(list(ledger.tally(audited).values()), [shown["counts"][key] for key in ("below", "review", "missed")])
                    self.assertEqual({row["rule"] for row in shown["below"]},
                                     {row["rule"] for row in findings if row["status"] == "FAIL"})
        # The list that `designverify rules` prints from is neither longer nor shorter than what these pages show.
        self.assertEqual(named, pagecheck.RULES)

    def test_the_audit_page_uses_the_same_limits_and_has_words_for_every_rule_and_reason(self):
        tab = self.tab()
        self.assertEqual(self.wait(tab.evaluate("AuditFrame.limits")), pagecheck.limits(None))
        rules, reasons = map(set, self.wait(tab.evaluate("[Object.keys(AuditFindings.rules), AuditFindings.reasons]")))
        # The page asks for a keyboard test instead of listing it as a finding.
        self.assertEqual(rules, pagecheck.RULES - {"state-focus-visible"})
        engine = (ROOT / "tools/findings.js").read_text(encoding="utf-8")
        codes = set(re.findall(r"^        ([a-z]+): ", re.search(r"const reasons = \{(.*?)\};", engine, re.S)[1], re.M))
        # The page says how many scripts weren't run.
        self.assertEqual(codes - reasons, {"scripts"})

    BAR = page("body {margin:0} nav {position:sticky;top:0;padding:16px;background:rgba(255,255,255,%s);backdrop-filter:blur(8px)} %s",
               "<nav>Next train 09:12</nav>" + "<p>Platform notes</p>" * 60)

    def test_an_unclaimed_look_is_named_and_a_claimed_one_is_held_to_its_rules(self):
        faint, solid = self.BAR % (".3", ""), "@media (prefers-reduced-transparency:reduce), (prefers-contrast:more) " \
            "{nav {background:#fff;backdrop-filter:none}}"
        report = self.check(faint)
        # It is flat too, but a page can be flat by accident.
        self.assertEqual([row["look"] for row in report["looks"]], ["glass", "monochrome"])
        self.assertFalse(any("look" in row for row in report["findings"]))
        self.assertEqual(report["counts"]["looks"], {})
        self.assertNotIn("depth-glass-solid", pagecheck.sampled_rules(report))
        report = self.check(faint, looks=["glass"])
        self.assertEqual([(row["rule"], row["status"]) for row in report["findings"] if "look" in row],
                         [("color-glass-backdrops", "FAIL"), ("depth-glass-solid", "FAIL"), ("depth-glass-solid", "FAIL")])
        self.assertEqual(report["counts"]["FAIL"], 3)
        # A sound bar that turns solid on both requests leaves nothing to report, but says that it was tried.
        report = self.check(self.BAR % (".8", solid), looks=["glass"])
        self.assertFalse(any("look" in row for row in report["findings"]))
        self.assertEqual(report["counts"]["looks"], {"color-glass-backdrops": 1, "depth-glass-solid": 2})
        self.assertIn("depth-glass-solid", pagecheck.sampled_rules(report))

    def test_a_dark_scheme_counts_as_dark_and_is_judged_in_that_scheme(self):
        both = page(":root {color-scheme:light dark} @media (prefers-color-scheme:dark) {html {background:#121212} body {color:#ddd}}",
                    "<p>Text</p>")
        report = self.check(both, looks=["dark"])
        self.assertIn("In its dark scheme", {row["look"]: row["says"] for row in report["looks"]}["dark"])
        self.assertFalse(any("look" in row for row in report["findings"]))
        failed, = [row for row in self.check(page("", "<p>Text</p>"), looks=["dark"])["findings"]
                   if row["rule"] == "color-dark-paint" and row["expected"].startswith("a page")]
        self.assertEqual(failed["status"], "FAIL")

    def test_a_page_without_its_styles_has_no_look(self):
        report = self.check('<link rel="stylesheet" href="gone.css"><p>Text</p>', looks=["flat"])
        self.assertEqual(report["looks"], [])
        self.assertEqual(self.rows(report, "depth-flat-claim", "UNKNOWN"), ["A stylesheet didn’t load."])

    def test_the_two_calculations_agree_on_any_colours_sizes_and_limits(self):
        draw = Random(1)

        def colour(alpha):
            return "#" + "".join(f"{draw.randrange(256):02x}" for _ in range(4 if alpha else 3))

        runs = [dict(id=f"grey {n}", foreground=f"#{n:02x}{n:02x}{n:02x}", background=["#ffffff"], text_px=16, weight=400) for n in range(256)]
        runs += [dict(id=f"run {n}", foreground=colour(draw.random() < .5),
                      background=[colour(False), *(colour(True) for _ in range(draw.randrange(4)))],
                      text_px=draw.choice((16, 18.66, 18.6667, 23.99, 24)), weight=draw.choice((400, 699, 700))) for n in range(1500)]
        px = lambda low, high: draw.randrange(low * 64, high * 64) / 64
        targets = [dict(where=f"target {n}", x=px(0, 2), y=px(0, 2), w=px(19, 30), h=px(19, 30), hit=draw.random() < .9,
                        square=draw.choice((None, 24)), sentence=draw.choice((False, "maybe", "sure")), picture=draw.random() < .1, text_px=draw.choice((8, 13.3333, 16)),
                        label_bounds=dict(x=px(0, 4), y=px(0, 4), w=12.5, h=px(14, 20))) for n in range(400)]
        screen = dict(runs=[run | dict(x=0, y=0, w=10, h=10) for run in runs], targets=targets, unread=[], unseen=[], missing=[], concealed=[],
                      page=dict(live=False, language=True, lang_given=True, title=True, zoom_locked=False))
        samples = dict(light=[screen], dark=None, reflow=dict(overflow=0, wide=[], cut=[], gone=[]))
        bounds = pagecheck.limits(TARGETS)
        report = self.wait(self.tab().evaluate("([samples, limits]) => judgePage(samples, limits)", [samples, bounds]))
        pagecheck._recheck(samples, report, bounds)
        # The lightest grey that passes on white is #767676.
        self.assertEqual([row["where"] for row in report["findings"] if row["where"].startswith("grey")],
                         [f"grey {n}" for n in range(0x77, 256)])

    def test_pessimistic_coverage_counts_track_unmeasured_and_unknown(self):
        complete = self.check(page("", '<p>Plain text</p><button style="width:48px;height:48px;background:#fff;color:#111">OK</button>'))["counts"]
        self.assertEqual((complete["text_coverage"], complete["target_coverage"], complete["complete"]), (1, 1, True))
        partial = self.check(page("", '<p style="background:linear-gradient(#fff,#ccc)">Unclear</p><button style="width:48px;height:48px;background:#fff;color:#111">OK</button>'))["counts"]
        self.assertEqual((partial["text_coverage"], partial["target_coverage"], partial["complete"]), (0.5, 1, False))
        self.assertGreater(partial["UNKNOWN"], 0)
        look_unknown = self.check('<link rel="stylesheet" href="gone.css"><p>Text</p>', looks=["flat"])["counts"]
        self.assertFalse(look_unknown["complete"])

    def test_pixels_flag_samples_composited_contrast_over_gradient(self):
        html = page(
            ".grad { background: linear-gradient(90deg, #ffffff, #dddddd); color: #bbbbbb; padding: 8px }",
            '<p class="grad">Low gradient text</p><p>Flat text</p>',
        )
        static = self.check(html, pixels=False)
        self.assertTrue(any(f["status"] == "UNKNOWN" and "background" in f["observed"] for f in static["findings"]))
        pix = self.check(html, pixels=True)
        self.assertEqual(len(pix["observations"]["pixel_runs"]), 1)
        hit = [f for f in pix["findings"] if f.get("audit") == "pixel-contrast"]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["status"], "FAIL")
        self.assertEqual(set(pix["samples"]["initial"]["anchors"]), {hit[0]["where"].partition(" [childNodes[")[0]})
        self.assertEqual(pix["counts"]["text_unmeasured"], 0)
        self.assertEqual(pix["counts"]["text_coverage"], 1.0)

    def test_pixel_witness_distinguishes_a_solid_stroke_from_a_lower_antialiased_edge(self):
        from pixelcheck import decode_png
        from policy import contrast

        tab = self.wait(self.wait(self.browser.new_context(offline=True, viewport=dict(width=240, height=96))).new_page())
        self.addCleanup(lambda: self.wait(tab.context.close()))
        self.wait(tab.set_content(page("body {margin:0; height:200px} div {color:black; font:bold 40px/64px Arial}",
                                       "<div>Observe</div>")))
        source = "\n".join((ROOT / "tools" / name).read_text(encoding="utf-8") for name in ("colour.js", "pagecheck.js"))
        self.wait(tab.evaluate("() => {" + source + "\nglobalThis.samplePage = samplePage;}"))
        session = self.wait(tab.context.new_cdp_session(tab))
        bounds = pagecheck.limits(TARGETS)

        # Use Chrome's actual glyph geometry, not font- or OS-specific coordinates.
        width, height, rgb = decode_png(self.wait(tab.screenshot()))
        pixels = [(x, y) for y in range(12, 52) for x in range(140)]
        edge = next(p for p in pixels if 32 < rgb[3 * (p[1] * width + p[0])] < 224)
        cores = [p for p in pixels if rgb.startswith(b"\0\0\0", 3 * (p[1] * width + p[0]))]

        def spot(point, colour):
            x, y = point
            return f"linear-gradient({colour},{colour}) {x}px {y}px/1px 1px no-repeat,"

        def read(spots, *, change=None):
            self.wait(tab.locator("div").evaluate("(el, bg) => {el.style.color = '#eee'; el.style.background = bg}", spots + "black"))
            screen = self.wait(tab.evaluate("samplePage(window, {floor:24, pixels:true})"))

            async def send(method, options):
                if change and await tab.evaluate("getComputedStyle(document.querySelector('div')).webkitTextFillColor === 'rgb(238, 238, 238)'"):
                    # Disturb the original exposure only, not the earlier mask measurement.
                    if change == "paint":
                        await tab.evaluate("document.body.style.opacity = '0.5'")
                        image = await session.send(method, options)
                        await tab.evaluate("document.body.style.opacity = ''")
                        return image
                    await tab.evaluate("scrollBy(0, 1)")
                return await session.send(method, options)

            row, = self.wait(pagecheck.capture_pixel_runs(send, tab.evaluate, screen, "light", bounds, False))
            self.assertEqual((row["min_ratio"], row["worst_bg"]), (1, "#eeeeee"))
            return row

        fringe = spot(edge, "#eee")
        self.assertNotIn("ink_witness", read(fringe))
        spots = fringe + spot(cores[0], "#aaa") + spot(cores[-1], "#bbb")
        row = read(spots)
        witness = row["ink_witness"]
        self.assertEqual((witness["x"], witness["y"]), cores[-1])
        self.assertEqual((witness["width"], witness["height"], witness["dpr"]), (width, height, 1))
        self.assertEqual((witness["ink"], witness["background"], witness["black"], witness["white"]),
                         ("#eeeeee", "#bbbbbb", "#000000", "#ffffff"))
        self.assertEqual(witness["ratio"], contrast("#eeeeee", "#bbbbbb"))
        self.assertGreater(witness["ratio"], row["min_ratio"])
        self.assertEqual(witness["below_pixels"], 2)
        self.assertGreater(witness["solid_pixels"], 2)
        self.assertLessEqual(witness["solid_pixels"], row["samples_n"])
        self.assertNotIn("ink_witness", read(spots, change="paint"))
        self.assertNotIn("ink_witness", read(spots, change="scroll"))

        # A missing sheet discovered later invalidates the provisional stroke.
        report = dict(observations={}, findings=[], counts={"REVIEW": 0})
        pagecheck.merge_pixel_runs(report, [dict(row, unstyled=True)], bounds)
        self.assertNotIn("ink_witness", report["observations"]["pixel_runs"][0])
        self.assertNotIn("ink_witness", report["findings"][0])
        self.assertEqual(report["findings"][0]["status"], "REVIEW")

    def test_pixel_contrast_uses_the_loaded_sibling_picture_and_scrim(self):
        black = make_png(1, 1, [(0, 0, 0)])
        html = page("""
            section {position:relative; background:white; height:64px}
            img, i {position:absolute; inset:0; width:100%; height:100%}
            i {background:linear-gradient(transparent,transparent); pointer-events:none}
            .pale i {background:linear-gradient(#fffc,#fffc)}
            p {position:relative; margin:0; color:white; transition:all 5s}
            """, """
            <section><img alt="" src="black.png"><i></i><p>Clear on black</p></section>
            <section class="pale"><img alt="" src="black.png"><i></i><p>Too pale</p></section>
            <section><img alt="" src="missing.png"><i></i><p>Unknown picture</p></section>
            """)
        (self.site / "black.png").write_bytes(black)
        omitted = self.check(html, pixels=True)
        self.assertEqual((omitted["counts"]["text_runs"], omitted["counts"]["text_unmeasured"]), (0, 3))
        url = "https://page.invalid/"
        source = pagecheck._with_assets((url, html, lambda url, mime, limit: b""), (url + "black.png",),
                                        read=lambda url, mime, limit: black)
        static = self.wait(pagecheck._inspect(self.browser, source, pagecheck.limits(TARGETS), pixels=True))
        live = self.wait(livecheck._inspect_live_async(str(self.page), pagecheck.limits(TARGETS), browser=self.browser))
        for report in (static, live):
            clear, pale = report["observations"]["pixel_runs"]
            self.assertEqual((clear["min_ratio"], clear["worst_bg"]), (21, "#000000"))
            self.assertLess(pale["min_ratio"], 2)
            self.assertEqual(pale["worst_bg"], "#cccccc")
            self.assertEqual(report["observations"]["text_runs"], [])
            self.assertEqual(report["counts"]["text_unmeasured"], 1)
            fail, = self.found(report, "color-contrast", "FAIL")
            self.assertEqual((fail["audit"], fail["where"]), ("pixel-contrast", pale["id"]))

    def test_an_omitted_image_must_be_able_to_paint_into_the_viewport(self):
        body = '<aside><nav><a><img alt="" src="icon.png"></a></nav></aside><p>Notice</p>'
        css = ("aside,nav {position:fixed;top:0;right:0;width:200px;height:100%} a {display:block} p {color:#ccc}")
        hidden = "aside,nav {width:100%;visibility:hidden} img {position:absolute}"
        drawer = "aside,nav {transform:translateX(100%)}"
        for safe in (hidden, drawer):
            with self.subTest(safe):
                self.assertEqual(self.rows(self.check(page(css + safe, body)), "color-contrast", "FAIL"), ["1.61:1"])
        for unsafe in (hidden + "img {visibility:visible}", drawer + "a {text-align:right}",
                       drawer + "img {transform:translateX(-100%)}", drawer + "img {margin-left:-1800px}"):
            with self.subTest(unsafe):
                report = self.check(page(css + unsafe, body), pixels=True)
                self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"]), (0, 1))

    def test_a_closed_viewport_panel_contains_its_pictures_but_visibility_alone_does_not(self):
        body = '<header><img alt="" src="hero.png"><i></i></header><p>Notice</p>'
        css = ("header {position:fixed;inset:0 0 auto;visibility:hidden} img {display:block;width:100%}"
               "i {position:absolute;inset:0;visibility:visible;background:black} p {margin-top:64px;color:#ccc}")
        for extra in ("", "img {filter:blur(12px)}"):
            with self.subTest(extra):
                report = self.check(page(css + "header {opacity:0}" + extra, body))
                self.assertEqual(self.rows(report, "color-contrast", "FAIL"), ["1.61:1"])
        self.assertEqual(self.check(page(css, body), pixels=True)["counts"]["text_unmeasured"], 1)

    def test_pointwise_filters_on_missing_media_cannot_reach_an_unrelated_row(self):
        body = '<header><p>Heading</p></header><div><img alt="" src="photo.jpg"><img alt="" src="icon.svg"></div>'
        css = ("header {background:white;color:#ccc} img {display:block;width:100%;filter:blur(0px)}"
               "img+img {filter:brightness(0) invert(.8) hue-rotate(-90deg) contrast(1.2)}")
        self.assertEqual(self.rows(self.check(page(css, body)), "color-contrast", "FAIL"), ["1.61:1"])

    def test_a_stretched_icon_in_a_fixed_row_has_no_intrinsic_height_to_spill(self):
        body = '<header><a><img width="120" height="32" alt="" src="icon.png"></a></header><p>Details</p>'
        css = ("header {position:fixed;inset:0 0 auto} a {display:flex;width:96px;height:32px}"
               "img {height:auto;max-width:100%} p {color:#ccc;margin-top:100px}")
        self.assertEqual(self.rows(self.check(page(css, body)), "color-contrast", "FAIL"), ["1.61:1"])
        for change in ("a {align-items:center}", "a {flex-wrap:wrap}", "img {margin-top:auto}"):
            with self.subTest(change):
                self.assertEqual(self.check(page(css + change, body))["counts"]["text_unmeasured"], 1)

        shadow = " {filter:drop-shadow(0 12px 4px black)} body {margin:0} p {position:relative;margin:0;padding-top:32px}"
        for element in ("img", "header"):
            with self.subTest(element):
                self.assertEqual(self.check(page(css + element + shadow, body), pixels=True)["counts"]["text_unmeasured"], 1)

    def test_verified_proportions_bound_a_percentage_width_logo_without_supplying_its_paint(self):
        url = "https://cdn.invalid/mark.svg"
        logo = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 40">'
                b'<rect width="80" height="40"/></svg>')
        html = page("header {position:fixed;top:0;left:0;width:20%} img {width:100%;height:auto}"
                    "p {color:#ccc} p+p {margin-left:400px}",
                    f'<header><img alt="" src="{url}"></header><p>Behind</p><p>Beside</p>')
        report, _ = self._granted(html, [url], {url: logo})
        self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"]), (1, 1))
        run, = report["observations"]["text_runs"]
        self.assertGreaterEqual(run["x"], 400)
        for target in ("img", "header"):
            with self.subTest(target):
                html = page("body {margin:0} header {position:fixed;top:0;left:0;width:120px}"
                            "img {display:block;width:100%;height:auto} p {position:relative;margin:0;padding-top:60px}"
                            + target + " {filter:drop-shadow(0 12px 4px black)}",
                            f'<header><img alt="" src="{url}"></header><p>Shadow</p>')
                report, _ = self._granted(html, [url], {url: logo})
                self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"]), (0, 1))
                self.assertFalse(report["observations"].get("pixel_runs"))

    def test_a_verified_shadow_blocks_the_shifted_area_but_not_distant_text(self):
        url = "https://cdn.invalid/shape.svg"
        logo = (b'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="60">'
                b'<rect width="120" height="60"/></svg>')
        html = page("body {margin:0} header {position:fixed;top:0;left:0;width:120px}"
                    "img {display:block;width:100%;height:auto;filter:drop-shadow(160px 0 2px black)}"
                    "p {position:relative;margin:0 0 0 170px;color:#ccc} p+p {margin-left:350px}",
                    f'<header><img alt="" src="{url}"></header><p>Shadow</p><p>Beside</p>')
        report, _ = self._granted(html, [url], {url: logo})
        self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"]), (1, 1))
        run, = report["observations"]["text_runs"]
        self.assertGreaterEqual(run["x"], 350)

    def test_a_missing_intrinsic_size_can_change_the_backing_without_covering_the_ink_now(self):
        image = '<img alt="" src="hero.png">'
        cases = (
            ("header {position:fixed;inset:0 0 auto;background:black} img {display:block;width:100%;opacity:0}"
             "p {position:relative;margin-top:64px;color:#ccc}", f"<header>{image}</header><p>Notice</p>"),
            ("section {position:relative} img {display:block;width:100%} p {position:relative;z-index:1;margin:0}"
             "i {position:absolute;inset:0 0 auto;height:80px;background:black;opacity:.65}",
             f"<section>{image}<i></i><p>Caption</p></section>"),
            ("header {height:32px} img {display:block;width:100%} section {display:flex;align-items:start}"
             "p {position:sticky;top:8px;color:#ccc;margin:0}", f"<header>{image}</header><section><p>Update</p></section>"),
            ("div {display:flex;width:240px} img {flex:none;height:32px;position:relative;top:1px}"
             "p {flex:1;min-width:0;white-space:nowrap;margin:0;position:relative;z-index:1;background:black;color:white}",
             f"<div><p>Price</p>{image}</div>"),
            ("header {position:absolute;inset:0 0 auto} img {display:block;width:100%}"
             "i {position:absolute;inset:0;background:#fffb;z-index:2} p {position:relative;z-index:1;background:white;margin-top:64px}",
             f"<header>{image}<i></i></header><p>Price</p>"),
        )
        for css, body in cases:
            with self.subTest(css):
                report = self.check(page(css, body), pixels=True)
                self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"]), (0, 1))
                self.assertFalse(report["observations"].get("pixel_runs"))

    def test_a_generated_gradient_requires_order_evidence_separate_from_the_host(self):
        html = page("""
            section {position:relative;height:64px;background:white}
            p {position:relative;z-index:1;color:white;margin:0}
            div,div::after {position:absolute;inset:0}
            div::after {content:"";background:linear-gradient(black,black)}
            .over div::after {z-index:2;pointer-events:none}
            .words div::after {content:"Words"}
            .unknown div::after {background-image:url(missing.png)}
            .flat p {z-index:auto}
            """, """
            <section><p>Label</p><div></div></section>
            <section class="over"><p>Obscured</p><div></div></section>
            <section class="words"><p>Other ink</p><div></div></section>
            <section class="unknown"><p>Missing</p><div></div></section>
            <section class="flat"><div></div><p>No independent stack</p></section>
            """)
        report = self.check(html, pixels=True)
        pixel, = report["observations"]["pixel_runs"]
        self.assertEqual((pixel["worst_bg"], pixel["min_ratio"]), ("#000000", 21))
        self.assertEqual(report["counts"]["text_unmeasured"], 4)

    def test_a_missing_sibling_can_move_ink_across_a_generated_gradient(self):
        body = '<main><article><section><div></div><p>Price</p></section></article><img alt="" src="logo.png"></main>'
        css = ("main {width:320px} article {flex:1;min-width:0} img {flex:none;height:40px} section {position:relative}"
               "p {position:relative;z-index:1;text-align:right;padding-right:8px;color:white;margin:0}"
               "div,div::after {position:absolute;inset:0}"
               "div::after {content:'';background:linear-gradient(90deg,white 150px,black 150px)}")
        for layout in ("display:flex", "display:grid;grid-template-columns:minmax(0,1fr) auto"):
            with self.subTest(layout):
                report = self.check(page(css + "main {" + layout + "}", body), pixels=True)
                self.assertEqual(report["counts"]["text_unmeasured"], 1)
                self.assertFalse(report["observations"].get("pixel_runs"))

    def test_a_later_picture_in_the_same_fixed_width_column_item_cannot_resize_the_scrim(self):
        css = ("main {display:flex;flex-direction:column;min-height:100vh} article {width:100%;max-width:320px}"
               "section {position:relative;height:48px} p {position:relative;z-index:1;color:white;margin:0}"
               "div,div::after {position:absolute;inset:0} div::after {content:'';background:linear-gradient(black,black)}"
               "img {display:block;width:100%}")
        label = "<section><div></div><p>Label</p></section>"
        image = '<img alt="" src="banner.jpg">'
        report = self.check(page(css, f"<main><article>{label}{image}</article></main>"), pixels=True)
        pixel, = report["observations"]["pixel_runs"]
        self.assertEqual((pixel["worst_bg"], pixel["min_ratio"]), ("#000000", 21))
        for extra, content in (("", image + label), ("", label + "</article><article>" + image),
                               ("img {margin-top:-24px}", label + image), ("main {max-height:48px}", label + image)):
            with self.subTest(extra=extra, content=content):
                report = self.check(page(css + extra, f"<main><article>{content}</article></main>"), pixels=True)
                self.assertEqual(report["counts"]["text_unmeasured"], 1)
                self.assertFalse(report["observations"].get("pixel_runs"))

    def test_an_earlier_clipped_picture_can_translate_but_not_resize_an_independent_card(self):
        url = "https://cdn.invalid/card.png"
        files = {url: make_png(1, 1, [(255, 255, 255)])}
        css = """
            main {display:flex; flex-direction:column; min-height:100vh}
            article {width:100%; max-width:320px}
            header {overflow:hidden}
            header div {max-height:90px}
            header img {display:block; width:100%; height:auto}
            section {display:grid; margin-top:20px}
            section div {width:100%; aspect-ratio:4/1}
            a {display:flex; position:relative; overflow:hidden; width:100%; height:100%}
            a img {position:absolute; inset:0; width:100%; height:100%; background:black; filter:brightness(.6)}
            b {position:relative; color:white; font:700 24px/48px Arial}
        """
        body = f"""
            <main><article>
            <header><div><img alt="" width="500" height="100" src="missing.jpg"></div></header>
            <section><div><a href="/offer"><img alt="" src="{url}"><b>See offer</b></a></div></section>
            </article></main>
        """
        report, _ = self._granted(page(css, body), [url], files)
        pixel, = report["observations"]["pixel_runs"]
        fault, = self.found(report, "color-contrast", "FAIL")
        self.assertEqual((fault["where"], pixel["ink_witness"]["background"]), (pixel["id"], "#999999"))
        self.assertFalse(report["counts"]["complete"])  # The earlier picture is still missing.
        for change in ("header {overflow:visible}", "header div {float:left; width:100%}",
                       "article {width:fit-content}", "section div {height:100%; min-height:80px; aspect-ratio:auto}",
                       "section div {transform:translateY(8px)}", "a img {background:linear-gradient(black,white) fixed}"):
            with self.subTest(change):
                report, _ = self._granted(page(css + change, body), [url], files)
                self.assertEqual(report["counts"]["text_unmeasured"], 1)
                self.assertFalse(report["observations"].get("pixel_runs"))

    def test_an_ancestor_decoration_needs_an_unbroken_positive_label_context(self):
        html = page("""
            section {display:flex;position:relative;height:64px;background:white}
            article {width:100%}
            p {position:relative;z-index:1;color:white;margin:0}
            section::after,aside::after {content:"";position:absolute;inset:0;background:black}
            section::after {background:linear-gradient(black,black)}
            aside::after {opacity:.15}
            .trapped article {isolation:isolate}
            .trapped::after {background:#0004;pointer-events:none}
            """, """
            <section><article><aside></aside><p>Label</p></article></section>
            <section class="trapped"><article><aside></aside><p>Overlay</p></article></section>
            """)
        report = self.check(html, pixels=True)
        pixel, = report["observations"]["pixel_runs"]
        self.assertEqual((pixel["worst_bg"], pixel["min_ratio"]), ("#000000", 21))
        self.assertEqual(report["counts"]["text_unmeasured"], 1)

    def test_pixels_include_local_colour_effects_below_the_ink_only(self):
        url = "https://cdn.invalid/tile.png"
        html = page("""
            section {position:relative;height:64px;background:white}
            img,i {position:absolute;inset:0;width:100%;height:100%}
            img {filter:brightness(0)} i {background:white;opacity:.4}
            p {position:relative;color:white;margin:0}
            .over i {z-index:1} .blur i {filter:blur(2px)}
            """, f"""
            <section><img alt="" src="{url}"><i></i><p>Label</p></section>
            <section class="over"><i></i><p>Obscured</p></section>
            <section class="blur"><i></i><p>Blurred</p></section>
            <section><img alt="" src="missing.png"><i></i><p>Missing</p></section>
            """)
        report, _ = self._granted(html, [url], {url: make_png(1, 1, [(255, 255, 255)])})
        pixel, = report["observations"]["pixel_runs"]
        self.assertEqual((pixel["worst_bg"], pixel["needs_fg_diff"]), ("#666666", False))
        self.assertEqual(report["counts"]["text_unmeasured"], 3)

    def test_pixel_contrast_does_not_look_through_overlays_or_other_ink(self):
        html = page("""
            section {position:relative; height:64px}
            p {margin:0; color:#fff; background:linear-gradient(white,white)}
            i {position:absolute; top:4px; left:4px; width:10px; height:10px; background:black}
            .clearPointer i {pointer-events:none}
            .words i {background:none}
            .second {white-space:pre-line}
            .second i {top:28px}
            """, """
            <section><p>Covered</p><i></i></section>
            <section class="clearPointer"><p>Pointer transparent</p><i></i></section>
            <section class="words"><p>Covered by letters</p><i>Ink</i></section>
            <section class="second"><p>First line
            Second line</p><i></i></section>
            <button><span style="background:linear-gradient(white,white);color:white">Native</span></button>
            """)
        report = self.check(html, pixels=True)
        self.assertFalse(report["observations"].get("pixel_runs"))
        self.assertEqual(report["counts"]["text_unmeasured"], 6)
        self.assertFalse(self.found(report, "color-contrast", "FAIL"))

    def test_pixel_contrast_proves_only_visible_ink_above_a_loaded_picture(self):
        url = "https://cdn.invalid/rule.svg"
        graphic = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 20">'
                   b'<path fill="#aaa" d="M0 0H300V20H0Z"/></svg>')
        html = page("""
            section {position:relative; background:white; height:72px}
            h3 {margin:0; font:700 48px/64px Arial; color:#bbb}
            img {position:absolute; left:0; top:40.5px; width:300px; height:20px}
            .layer h3 {background:#fff8}
            .pass h3 {color:black}
            .covered img {top:0; height:64px}
            .blank img {top:12px; height:52px}
            """, "".join(f'<section class="{name}"><h3>gypsy</h3><img alt="" src="{url}"></section>'
                         for name in ("flat", "layer", "pass", "covered", "blank")))
        report, _ = self._granted(html, [url], {url: graphic})
        flat, layered = report["observations"]["pixel_runs"]
        self.assertEqual(flat["css_background"], ["#ffffff"])
        self.assertNotIn("css_background", layered)  # Same pixels, not a single CSS layer.
        failures = self.found(report, "color-contrast", "FAIL")
        self.assertEqual([f["where"] for f in failures], [flat["id"], layered["id"]])
        for run, fault in zip((flat, layered), failures):
            self.assertTrue(run["partial"] and fault["partial"])
            self.assertEqual((run["mode"], run["worst_bg"]), ("bg_sample", "#ffffff"))
            self.assertGreater(run["samples_n"], 0)
            self.assertEqual((fault["mode"], fault["samples_n"]), (run["mode"], run["samples_n"]))
            self.assertEqual(fault["min_ratio"], run["min_ratio"])
            self.assertLess(fault["min_ratio"], fault["limit"])
            witness = run["ink_witness"]
            self.assertEqual(fault["ink_witness"], witness)
            self.assertEqual((witness["background"], witness["ratio"]), (run["worst_bg"], run["min_ratio"]))
            self.assertEqual(witness["solid_pixels"], witness["below_pixels"])
        self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_unmeasured"]), (0, 5))
        self.assertFalse(report["counts"]["complete"])
        overlap, = [f for f in self.found(report, "color-contrast", "UNKNOWN") if f.get("reason") == "overlap"]
        self.assertIn(flat["id"], overlap["places"])

    def test_pixel_contrast_rejects_uncertain_ink_above_a_picture(self):
        url = "https://cdn.invalid/rule.png"
        css = """
            section {position:relative; background:white; height:72px}
            p {margin:0; font:700 48px/64px Arial; color:#bbb}
            img {position:absolute; left:0; top:40px; width:300px; height:20px}
            .shadow img {box-shadow:0 -5px black}
            .shift img {transform:translateY(-1px)}
            .move img {animation:slide 10s infinite}
            @keyframes slide {to {left:2px}}
            .extra i {position:absolute; top:10px; left:1px; width:5px; height:5px; background:black; pointer-events:none}
            .clip p {overflow:hidden; height:44px}
        """
        parts = [f'<section class="{name}"><p>Heading</p><i></i><img alt="" src="{url}"></section>'
                 for name in ("shadow", "shift", "move", "extra", "clip")]
        parts += [f'<section><p aria-hidden="true">Heading</p><img alt="" src="{url}"></section>',
                  '<section><p>Heading</p><img alt="" src="missing.png"></section>']
        files = {url: make_png(1, 1, [(0, 0, 0)])}
        report, _ = self._granted(page(css, "".join(parts)), [url], files)
        self.assertFalse(report["observations"].get("pixel_runs"))
        self.assertEqual(report["counts"]["text_unmeasured"], len(parts))
        unstyled = page(css, f'<section><p>Heading</p><img alt="" src="{url}"></section>',
                        '<title>Sample</title><link rel="stylesheet" href="missing.css">')
        report, _ = self._granted(unstyled, [url], files)
        self.assertFalse(report["observations"].get("pixel_runs"))
        self.assertEqual(report["counts"]["text_unmeasured"], 1)

    def test_pixel_contrast_checks_every_line_and_preserves_current_color(self):
        html = page("""
            p {margin:0; white-space:pre-line; color:white; background:linear-gradient(black 24px, white 24px)}
            .first {font:bold 28px/40px Arial; background:linear-gradient(white 40px, black 40px)}
            .same {color:black; background:linear-gradient(currentColor,currentColor); transition:all 5s}
            .edge {color:#6c7b67; background:linear-gradient(white,white)}
            .tint {color:#0001; background:linear-gradient(white,white)}
            """, '<p class="first">Invisible\nReadable</p><p>Readable\nInvisible</p>'
                 '<p class="same">Black on black</p><p class="edge">Near miss</p><p class="tint">Pale</p>')
        report = self.check(html, pixels=True)
        first, lines, same, edge, tint = report["observations"]["pixel_runs"]
        self.assertEqual((lines["min_ratio"], lines["worst_bg"]), (1, "#ffffff"))
        self.assertLess(first["ink_witness"]["y"], 16 + 40)
        self.assertEqual((same["min_ratio"], same["worst_bg"]), (1, "#000000"))
        self.assertLess(edge["min_ratio"], 4.5)
        self.assertNotIn("ink_witness", tint)
        self.assertEqual({f["where"] for f in self.found(report, "color-contrast", "FAIL")},
                         {r["id"] for r in (first, lines, same, edge, tint)})

    def test_pixel_contrast_does_not_promote_fancy_ink_or_bypass_effects(self):
        html = page("""
            p {background:linear-gradient(white,white); color:black}
            .faded {opacity:.2}
            .mixed::first-letter {color:white}
            .clipped {background-clip:text; color:transparent}
            """, '<div class="faded"><p>Subtle ink</p></div><p class="mixed">Initial</p><p class="clipped">Cutout</p>')
        report = self.check(html, pixels=True)
        faded, = report["observations"]["pixel_runs"]
        self.assertTrue(faded["needs_fg_diff"])
        self.assertNotIn("ink_witness", faded)
        self.assertEqual(report["counts"]["text_unmeasured"], 2)
        self.assertEqual([f["status"] for f in report["findings"] if f.get("audit") == "pixel-contrast"], ["REVIEW"])

    def test_pixel_contrast_keeps_the_worst_screen_and_doubts(self):
        html = page("""
            body {height:1600px; background:linear-gradient(black 800px, white 800px)}
            p {position:fixed; left:40px; top:160px; margin:0; color:white; font:bold 28px/32px Arial}
            button {background:linear-gradient(white,white); color:white; border:none}
            """, '<p>Fixed label</p><button aria-disabled="true">Maybe inactive</button>'
                 '<button disabled>Inactive</button>')
        report = self.check(html, pixels=True)
        fixed, pending = report["observations"]["pixel_runs"]
        self.assertEqual((fixed["min_ratio"], pending["review"]), (1, "aria-disabled"))
        witness = fixed["ink_witness"]
        self.assertEqual((witness["scroll_x"], witness["scroll_y"]), (0, 700))
        self.assertTrue(160 <= witness["y"] < 192)
        self.assertEqual((witness["ink"], witness["background"], witness["ratio"]), ("#ffffff", "#ffffff", 1))
        self.assertNotIn("ink_witness", pending)
        fail, = self.found(report, "color-contrast", "FAIL")
        self.assertEqual((fail["ink_witness"], fail["mode"], fail["samples_n"]), (witness, fixed["mode"], fixed["samples_n"]))
        self.assertIn(f"viewport pixel ({witness['x']}, {witness['y']})", fail["observed"])
        self.assertIn("scroll (0, 700) CSS px", fail["observed"])
        self.assertEqual([(f["where"], f["status"]) for f in report["findings"] if f.get("audit") == "pixel-contrast"],
                         [(fixed["id"], "FAIL"), (pending["id"], "REVIEW")])

    def test_missing_css_import_also_limits_pixel_contrast_and_look_claims(self):
        (self.site / "local.css").write_text(
            '@import "missing.css"; p {background:linear-gradient(white,#eee);color:#bbb}', encoding="utf-8")
        report = self.check('<link rel="stylesheet" href="local.css"><p>Banner</p>', pixels=True, looks=["flat"])
        pixel, = [row for row in report["findings"] if row.get("audit") == "pixel-contrast"]
        self.assertEqual(pixel["status"], "REVIEW")
        self.assertTrue(self.found(report, "depth-flat-claim", "UNKNOWN"))
        self.assertNotIn("type-spacing-override", pagecheck.sampled_rules(report))

    def test_static_pixels_skip_omitted_pictures_but_live_pixels_use_them(self):
        (self.site / "black.png").write_bytes(make_png(1, 1, [(0, 0, 0)]))
        html = page("""
            p {color:white} .photo {background:#fff url(black.png)}
            .layers {background-image:linear-gradient(transparent,transparent), image-set("black.png" 1x)}
            .gradient {background:linear-gradient(#000,#000)}
            """, '<p class="photo">On a photo</p><div class="layers"><p>On layers</p></div><p class="gradient">On CSS</p>')
        static = self.check(html, pixels=True)
        self.assertEqual(self.found(static, "color-contrast", "FAIL"), [])
        self.assertEqual((static["counts"]["text_runs"], static["counts"]["text_unmeasured"]), (1, 2))
        self.assertEqual([r["count"] for r in static["findings"] if r.get("reason") == "background"], [2])
        self.assertEqual([r["min_ratio"] for r in static["observations"]["pixel_runs"]], [21])
        live = self.wait(livecheck._inspect_live_async(str(self.page), pagecheck.limits(TARGETS), browser=self.browser))
        self.assertEqual([r["min_ratio"] for r in live["observations"]["pixel_runs"]], [21, 21, 21])

    def test_pixel_and_flat_observations_count_the_same_text_once_across_schemes(self):
        html = page("p {background:linear-gradient(#fff,#eee)} @media (prefers-color-scheme:dark) {p:first-child {background:white}}",
                    "<p>Becomes flat</p><p>Still shaded</p>")
        report = self.check(html, pixels=True)
        self.assertEqual((report["counts"]["text_runs"], report["counts"]["text_coverage"]), (2, 1))
        self.assertEqual(report["counts"]["UNKNOWN"], 0)

    def test_chromostereopsis_trigger_is_narrow_and_spares_aaa_yellow_on_blue(self):
        html = page(
            ".bad { color: #e60000; background: #0000e6; font-size: 14px; } "
            ".aaa { color: #ffff00; background: #0000ff; font-size: 14px; } "
            ".big { color: #e60000; background: #0000e6; font-size: 24px; }",
            '<p class="bad">Small red on blue</p><p class="aaa">AAA yellow on blue</p><p class="big">Large red on blue</p>',
        )
        report = self.check(html)
        hits = [f for f in report["findings"] if f.get("audit") == "chromostereopsis-pair"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["status"], "REVIEW")
        self.assertEqual(hits[0]["count"], 1)

    def test_flash_parity_does_not_depend_on_which_frame_was_sampled(self):
        # Hold the transparent first frame through measurement. The preview strips the keyframes.
        html = page("""
            @keyframes blink {from {opacity:0} to {opacity:1}}
            .alarm {animation:blink .2s 60s infinite backwards; width:64px; height:40px}
        """, '<div class="alarm">Alert</div><div style="opacity:0"><div class="alarm">Hidden</div></div><p>Inbox</p>')
        for report in (self.check(html), self.wait(self.tab().evaluate(AUDIT, html))):
            flash, = self.found(report, "time-flashing", "REVIEW")
            self.assertEqual(len(flash["places"]), 1)
            self.assertIn("Alert", self.names[flash["where"]])
            effect, = [row for row in self.found(report, "color-contrast", "UNKNOWN") if row.get("reason") == "effect"]
            self.assertEqual(effect["count"], 1)

    def test_orientation_pause_figure_ground_and_hover_content_detectors(self):
        # space-device-orientation: hiding main in landscape + clean control
        bad_orient = page("@media (orientation: landscape) { main { display: none; } }", "<main><p>Content</p></main>")
        self.assertTrue(any(f["rule"] == "space-device-orientation" for f in self.check(bad_orient)["findings"]))
        ok_orient = page("", "<main><p>Adapts cleanly to both orientations.</p></main>")
        self.assertFalse(any(f["rule"] == "space-device-orientation" for f in self.check(ok_orient)["findings"]))

        # time-pause: infinite animation without reduced-motion or pause vs reduced-motion fallback
        bad_anim = page("@keyframes s { from { opacity: 0.5 } to { opacity: 1 } } .a { animation: s 1s infinite; }", "<div class='a'>Moving</div>")
        self.assertTrue(any(f["rule"] == "time-pause" for f in self.check(bad_anim)["findings"]))
        ok_anim = page("@keyframes s { from { opacity: 0.5 } to { opacity: 1 } } .a { animation: s 1s infinite; } @media (prefers-reduced-motion: reduce) { .a { animation: none; } }", "<div class='a'>Moving</div>")
        self.assertFalse(any(f["rule"] == "time-pause" for f in self.check(ok_anim)["findings"]))

        # depth-figure-ground: borderless shadowless faint tint vs bordered panel
        bad_fg = page("body { background: #fff; } aside { background: #f7f7f7; border: 0; box-shadow: none; padding: 12px; }", "<aside>Subtle</aside>")
        self.assertTrue(any(f["rule"] == "depth-figure-ground" for f in self.check(bad_fg)["findings"]))
        ok_fg = page("body { background: #fff; } aside { background: #f7f7f7; border: 1px solid #999; padding: 12px; }", "<aside>Bordered</aside>")
        self.assertFalse(any(f["rule"] == "depth-figure-ground" for f in self.check(ok_fg)["findings"]))

        # state-hover-content: hover popup with pointer-events: none
        bad_hover = page(".tip:hover { pointer-events: none; }", "<div class='tip'>Tooltip</div>")
        self.assertTrue(any(f["rule"] == "state-hover-content" for f in self.check(bad_hover)["findings"]))
        ok_hover = page(".tip:hover { outline: 1px solid #111; }", "<div class='tip'>Tooltip</div>")
        self.assertFalse(any(f["rule"] == "state-hover-content" for f in self.check(ok_hover)["findings"]))

    def test_static_stress_malformed_deep_large_unicode_dom_and_size_limit(self):
        nested_open = "<div>" * 40
        nested_close = "</div>" * 40
        items = "".join(f"<li>Item {i}</li>" for i in range(1200))
        hostile = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Hostile DOM</title></head>
<body>
  <main>
    <h1>Stress test 中文 🚀</h1>
    <p dir="rtl">مرحبا بالعالم — اختبار النص العربي مع English</p>
    <svg width="24" height="24" role="img" aria-label="icon"><circle cx="12" cy="12" r="10"/></svg>
    <div style="display:contents"><span>Contents child</span></div>
    <div style="visibility:hidden">Hidden</div>
    <div style="opacity:0">Transparent</div>
    <div style="width:0;height:0;overflow:hidden">Zero box</div>
    {nested_open}<p>Deeply nested text</p>{nested_close}
    <div><p><b>Unclosed tags here
    <ul>{items}</ul>
"""
        from time import monotonic

        started = monotonic()
        report = self.check(hostile, head=None)
        self.assertLess(monotonic() - started, 20.0)
        json.dumps(report, allow_nan=False)

        with TemporaryDirectory() as tmp:
            huge = Path(tmp) / "huge.html"
            huge.write_bytes(b"<!doctype html>" + (b"a" * (pagecheck.HTML_LIMIT + 1024)))
            with self.assertRaises(ValueError):
                pagecheck._source(str(huge), None)

    def test_protan_minimum_is_three_without_lowering_ordinary_text_contrast(self):
        report = self.check(page("", """<p style="color:black;background:#ff6600">News</p>
            <p style="color:#f00;background:black">Alert</p><p style="color:#888;background:white">Normal</p>"""))
        orange, red, grey = report["observations"]["text_runs"]
        self.assertGreater(orange["ratio"], 4.5)
        self.assertGreater(red["ratio"], 4.5)
        projected, = self.found(report, "color-protan-contrast")
        self.assertEqual((projected["places"], projected["limit"]), ([red["where"]], 3))
        self.assertLess(projected["protan_ratio"], 3)
        low, = self.found(report, "color-contrast", "FAIL")
        self.assertEqual((low["where"], low["limit"]), (grey["where"], 4.5))

    def test_art_history_rule_detectors_positive_and_negative(self):
        # color-protan-contrast: red text on dark background passing sRGB (>=4.5) yet failing protanopia
        bad_protan = page("body { background:#111; color:#ff3838; }", "<p>Critical alert</p>")
        rep_p = self.check(bad_protan)
        p_hits = [f for f in rep_p["findings"] if f.get("audit") == "protan-contrast-drop"]
        self.assertEqual(len(p_hits), 1)
        self.assertEqual(p_hits[0]["rule"], "color-protan-contrast")
        self.assertEqual(p_hits[0]["status"], "REVIEW")
        self.assertIn("protan_ratio", p_hits[0])
        self.assertNotIn("ratio", p_hits[0])

        ok_protan = page("body { background:#111; color:#ffe4b5; }", "<p>Clear amber alert</p>")
        self.assertFalse(any(f.get("audit") == "protan-contrast-drop" for f in self.check(ok_protan)["findings"]))

        # color-pattern-glare, type-line-breaks, space-sticky-occlusion, space-safe-area, state-disabled-reason
        bad_art = page(
            "header { position: fixed; top: 0; left: 0; right: 0; height: 56px; background: #eee; }"
            ".glare { width: 240px; height: 240px; background: repeating-linear-gradient(45deg, #fff 0 4px, #000 4px 8px); }"
            ".brk { word-break: break-all; }"
            ".clip-txt { background: linear-gradient(90deg, #000, #555); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }"
            ".blend { mix-blend-mode: difference; color: #fff; }"
            "p.just { text-align: justify; width: 320px; }",
            "<header><a href='#sec'>Jump</a></header>"
            "<main style='padding-top:70px'>"
            "<div class='glare'></div>"
            "<p class='brk'>LongLatinSentenceThatShouldNotBreakMidWordAnywhere</p>"
            "<p class='just'>" + ("Long justified sentence without hyphenation creates distractingly wide spaces between words. " * 4) + "</p>"
            "<p dir='rtl' style='letter-spacing:2px'>مرحبا بالعالم</p>"
            "<p>Fake \U0001D400\U0001D401\U0001D402</p>"
            "<p class='clip-txt'>Gradient text</p>"
            "<p class='blend'>Blend text</p>"
            "<section id='sec'><h2>Target</h2></section>"
            "<button disabled title='Explain why'>Save</button>"
            "<audio autoplay></audio>"
            "</main>",
            head="<title>Art checks</title><meta name='viewport' content='width=device-width, viewport-fit=cover'>",
        )
        audits = {f.get("audit") for f in self.check(bad_art)["findings"]}
        for expected in (
            "pattern-glare-stripes",
            "unsafe-word-break",
            "sticky-without-scroll-margin",
            "viewport-cover-no-safe-area",
            "disabled-without-reason",
            "justified-prose-rivers",
            "cursive-letter-spacing",
            "fake-unicode-styling",
            "forced-colors-text-clip",
            "blend-mode-contrast-risk",
            "unpausable-motion",
        ):
            self.assertIn(expected, audits, f"missing {expected} in {sorted(a for a in audits if a)}")

    def test_new_static_checks_overlay_heatmap_and_announcements(self):
        bad = page(
            ".clip-box { position: relative; width: 120px; height: 40px; overflow: hidden; }"
            ".pop { position: absolute; left: 0; top: 0; width: 220px; height: 80px; background: #fff; border: 1px solid #111; }"
            ".hm { display: grid; grid-template-columns: repeat(3, 24px); gap: 0; width: 72px; }"
            ".hm > div { height: 24px; }",
            "<main>"
            "<div class='clip-box'><div class='pop' role='menu'><div role='menuitem'>Action item</div></div></div>"
            "<div class='hm'>"
            "<div style='background:#fde0dd'></div><div style='background:#fa9fb5'></div><div style='background:#c51b8a'></div>"
            "<div style='background:#f7fcb9'></div><div style='background:#addd8e'></div><div style='background:#31a354'></div>"
            "<div style='background:#deebf7'></div><div style='background:#9ecae1'></div><div style='background:#3182bd'></div>"
            "</div>"
            "<form><label for='em'>Email</label><input id='em' aria-invalid='true' aria-errormessage='em-err'>"
            "<p id='em-err' class='field-error'>Enter a valid email address</p></form>"
            "</main>",
        )
        audits = {f.get("audit") for f in self.check(bad)["findings"]}
        for expected in ("clipped-anchored-overlay", "unbordered-heatmap-contrast", "unannounced-status-message"):
            self.assertIn(expected, audits, f"missing {expected} in {sorted(a for a in audits if a)}")

        good = page(
            ".pop { position: fixed; left: 20px; top: 20px; width: 180px; height: 50px; background: #fff; border: 1px solid #111; }"
            ".hm { display: grid; grid-template-columns: repeat(3, 36px); gap: 2px; width: 112px; }"
            ".hm > div { height: 28px; border: 1px solid #333; color: #111; font-size: 12px; }",
            "<main>"
            "<div class='pop' role='tooltip'>Helpful hint</div>"
            "<div class='hm'>"
            "<div style='background:#fde0dd'>1</div><div style='background:#fa9fb5'>2</div><div style='background:#c51b8a;color:#fff'>3</div>"
            "<div style='background:#f7fcb9'>4</div><div style='background:#addd8e'>5</div><div style='background:#31a354;color:#fff'>6</div>"
            "<div style='background:#deebf7'>7</div><div style='background:#9ecae1'>8</div><div style='background:#3182bd;color:#fff'>9</div>"
            "</div>"
            "<form><label for='em'>Email</label><input id='em' aria-invalid='true' aria-errormessage='em-err'>"
            "<p id='em-err' class='field-error' role='alert'>Enter a valid email address</p></form>"
            "</main>",
        )
        good_audits = {f.get("audit") for f in self.check(good)["findings"]}
        for bad_audit in ("clipped-anchored-overlay", "unbordered-heatmap-contrast", "unannounced-status-message"):
            self.assertNotIn(bad_audit, good_audits)

    def test_new_tier01_checks_pointer_drag_caption_and_redundant_entry(self):
        bad = page(
            "ul { list-style: none; padding: 0; }"
            ".player { position: relative; width: 320px; }"
            ".caption-overlay { background: rgba(0,0,0,0.2); color: #ffffff; }"
            "::cue { background-color: rgba(0,0,0,0.3); color: #ffffff; }",
            "<main>"
            "<button type='button' onmousedown='window.__do=1'>Commit</button>"
            "<ul><li draggable='true'>Item A</li></ul>"
            "<div class='player'>"
            "<video width='320' height='180' aria-label='Demo'><track kind='captions' srclang='en' label='EN'></video>"
            "<div class='caption-overlay' role='caption'>[Host] Hello world.</div>"
            "</div>"
            "<form>"
            "<label for='em1'>Email</label><input id='em1' type='email' autocomplete='email'>"
            "<label for='em2'>Confirm email</label><input id='em2' type='email' autocomplete='email'>"
            "</form>"
            "</main>",
        )
        audits = {f.get("audit") for f in self.check(bad)["findings"]}
        for expected in (
            "down-event-activation",
            "drag-without-alternative",
            "unreadable-caption-overlay",
            "redundant-form-entry",
        ):
            self.assertIn(expected, audits, f"missing {expected} in {sorted(a for a in audits if a)}")

        good = page(
            "ul { list-style: none; padding: 0; }"
            ".player { position: relative; width: 320px; }"
            ".caption-overlay { background: rgba(0,0,0,0.85); color: #ffffff; padding: 6px; }"
            "::cue { background-color: rgba(0,0,0,0.85); color: #ffffff; }",
            "<main>"
            "<button type='button' onmousedown='event.preventDefault()'>Safe focus</button>"
            "<button type='button' onpointerdown='window.__s=1' onpointerup='window.__s=2'>Hold ok</button>"
            "<ul><li draggable='true'>Item A <button type='button'>Move down</button></li></ul>"
            "<div class='player'>"
            "<video width='320' height='180' aria-label='Demo'><track kind='captions' srclang='en' label='EN'></video>"
            "<div class='caption-overlay' role='caption'>[Host] Hello world.</div>"
            "</div>"
            "<form>"
            "<label for='em1'>Email</label><input id='em1' type='email' autocomplete='email'>"
            "<label for='em2'>Confirm email</label><input id='em2' type='email' value='prefilled@example.com' autocomplete='shipping email'>"
            "<label for='pw1'>Password</label><input id='pw1' type='password'>"
            "<label for='pw2'>Confirm password</label><input id='pw2' type='password'>"
            "</form>"
            "</main>",
        )
        good_audits = {f.get("audit") for f in self.check(good)["findings"]}
        for bad_audit in (
            "down-event-activation",
            "drag-without-alternative",
            "unreadable-caption-overlay",
            "redundant-form-entry",
        ):
            self.assertNotIn(bad_audit, good_audits, f"unexpected {bad_audit} in {sorted(a for a in good_audits if a)}")

    def test_idrefs_require_one_target_even_for_collapsed_controls(self):
        refs = ("labelledby", "describedby", "errormessage", "controls", "owns", "activedescendant")
        controls = "".join(f"<button aria-{name}='dup'>Check {name}</button>" for name in refs)
        report = self.check(page("", controls + """
            <label for="dup">Name</label>
            <button aria-controls="ok dup" aria-expanded="false">Collapsed</button>
            <button aria-controls="ok lazy" aria-expanded="false">Load on demand</button>
            <button aria-controls="ok" aria-expanded="false">Valid</button>
            <button aria-describedby="ok missing dup">Mixed</button>
            <input id="dup" hidden><input id="dup" hidden><p id="ok" hidden>Help</p>
            <script>loadPanels()</script>"""))
        rows = {r["audit"]: r for r in self.found(report, "state-aria-reference-integrity")}
        duplicate = rows["ambiguous-aria-ref"]
        self.assertEqual(duplicate["status"], "FAIL")
        self.assertEqual(len(duplicate["places"]), len(refs) + 3)
        self.assertEqual(rows["unmounted-aria-panel"]["status"], "REVIEW")
        self.assertIn("Load on demand", self.names[rows["unmounted-aria-panel"]["where"]])
        self.assertEqual(rows["dangling-aria-ref"]["unless"], ["scripts"])
        self.assertIn("Mixed", self.names[rows["dangling-aria-ref"]["where"]])
        self.assertNotIn("aria-state-mismatch", rows)
        missing = self.check(page("", '<button aria-expanded="true" aria-controls="missing">Show</button>'))
        self.assertEqual([r["audit"] for r in self.found(missing, "state-aria-reference-integrity", "FAIL")], ["dangling-aria-ref"])

    def test_javascript_link_with_possible_action_is_unresolved_but_stubs_fail(self):
        report = self.check(page("", """
            <a href="javascript:void(0)" onclick="toggle_search()">Search</a>
            <input type="search" id="query" hidden>
            <script>function toggle_search() {
                const field = document.getElementById('query');
                field.hidden = !field.hidden;
                if (!field.hidden) field.focus();
            }</script>
            <a href="javascript:open_help()">Help</a>
            <a href="javascript:open_orders()" onclick="console.log('orders')">Orders</a>
            <a href="JavaScript:void(0)" dv-dead-href="javascript-action">Unavailable</a>
            <a href="javascript:void(0)" onclick="console.log('later')">Stub</a>
            <a href="javascript:open_orders()" onclick="return false">Cancelled</a>"""))
        review, = self.found(report, "state-dead-controls", "REVIEW")
        self.assertEqual((review["audit"], review["disposition"]), ("dead-control", "unresolved"))
        self.assertIn("unverified", review["observed"])
        self.assertEqual(review["places"], [t["where"] for t in report["observations"]["targets"][:3]])
        failures = self.found(report, "state-dead-controls", "FAIL")
        self.assertEqual({f["audit"]: len(f["places"]) for f in failures}, {"dead-control": 1, "stub-click-handler": 2})
        self.assertNotIn("toggle_search", json.dumps(report))

    def test_stub_handlers_distinguish_native_actions_from_cancellation(self):
        good = """
            <a href="/orders" onclick="console.log('orders')">Orders</a>
            <a href="#paid" onclick="console.log('return false')">Paid</a><p id="paid">Paid orders</p>
            <form id="order"><button onclick="console.info('order')">Submit</button>
            <input type="submit" onclick="void 0"><button type="reset" onclick="">Reset</button></form>
            <button type="submit" form="order" onclick="alert('Ordering')">Confirm</button>
            <button type="button" popovertarget="help" onclick="console.log('help')">Help</button><p id="help" popover>Details</p>
            <button type="button" commandfor="dlg" command="show-modal" onclick="void 0">Open</button><dialog id="dlg">Note</dialog>
            <button type="button" onclick="console.log(save())">Save</button>
            <button disabled onclick="void 0">Unavailable</button>"""
        self.assertFalse(self.found(self.check(page("", good)), "state-dead-controls"))
        bad = """
            <button type="button" onclick="console.log('orders')">Orders</button>
            <button onclick="void(0)">Unowned</button>
            <div onclick="void 0">Continue</div>
            <a href="#" onclick="">Empty</a>
            <a href="/orders" onclick="console.log('orders'); return false">Cancelled</a>
            <form><button onclick="event.preventDefault(); console.warn('later')">Blocked</button>
            <button type="button" onclick="/* later */">Later</button></form>"""
        row, = self.found(self.check(page("", bad)), "state-dead-controls", "FAIL")
        self.assertEqual(row["audit"], "stub-click-handler")
        self.assertEqual(len(row["places"]), 7)

    def test_template_tokens_wait_for_omitted_scripts_but_not_for_data_blocks(self):
        body = """<p id="name">{{customer.name}}</p><p>{{customer.email}}</p>
            <p>{{first}} <b>and</b> TODO: add surname</p><p>[object Object]</p>
            <p hidden>{{private}}</p><p style="font-size:0">{{zero}}</p><pre>{{example}}</pre>"""
        script = """<script type="module">document.querySelector('#name').textContent = 'Ada'</script>"""
        html = page("", body + script)
        static = self.check(html)
        pending, = self.found(static, "state-placeholder-content", "REVIEW")
        self.assertEqual((pending["unless"], len(pending["places"])), (["scripts"], 2))
        explicit, = self.found(static, "state-placeholder-content", "FAIL")
        self.assertEqual(len(explicit["places"]), 2)
        data = self.check(page("", body + '<script type="application/json">{}</script>'))
        failed, = self.found(data, "state-placeholder-content", "FAIL")
        self.assertEqual(len(failed["places"]), 4)

        # Let Chrome actually run the same module. One token resolves, the other stays visible.
        tab = self.wait(self.wait(self.browser.new_context(offline=True)).new_page())
        self.addCleanup(lambda: self.wait(tab.context.close()))
        self.wait(tab.set_content(html))
        source = "\n".join((ROOT / "tools" / name).read_text(encoding="utf-8") for name in ("colour.js", "pagecheck.js", "findings.js"))
        live = self.wait(tab.evaluate("limits => {" + source + """
            const light = [samplePage(window, {floor: 24, live: true})];
            return judgePage({light, dark: null, reflow: {overflow: 0, wide: [], cut: [], gone: []}}, limits);
        }""", pagecheck.limits(None)))
        row, = self.found(live, "state-placeholder-content")
        self.assertEqual((row["status"], len(row["places"])), ("FAIL", 3))
        self.assertEqual(self.wait(tab.locator("#name").text_content()), "Ada")

    def test_ai_slop_static_detectors_and_near_misses(self):
        bad = page(
            ".btn { display: inline-block; padding: 8px 12px; border: 1px solid #1a1f24; }",
            "<main><h1>Dashboard</h1>"
            "<div role='button' class='btn'>Save</div>"
            "<a href='#pro'><span>Pro</span> <button type='button'>Select</button></a>"
            "<button type='button' aria-expanded='false' aria-controls='exp-p'>Toggle</button>"
            "<div id='exp-p'>Visible while collapsed</div>"
            "<button type='button' onclick=\"alert('Coming soon')\">Stub action</button>"
            "<p>[object Object]</p>"
            "<div class='kpi'>NaN</div>"
            "<img src='https://via.placeholder.com/120x90' width='120' height='90' alt='Team photo'>"
            "<section id='pro'><h2>Pro</h2></section>"
            "</main>",
        )
        audits = {f.get("audit") for f in self.check(bad)["findings"]}
        for expected in (
            "unfocusable-aria-control",
            "nested-interactive",
            "aria-state-mismatch",
            "stub-click-handler",
            "placeholder-stub-text",
            "placeholder-asset-url",
        ):
            self.assertIn(expected, audits, f"missing {expected} in {sorted(a for a in audits if a)}")

        good = page(
            "",
            "<main><h1>Specification</h1>"
            "<div role='tablist' aria-label='Tabs'>"
            "<button id='t1' role='tab' type='button' aria-controls='p1' aria-selected='true' tabindex='0'>One</button>"
            "<button id='t2' role='tab' type='button' aria-controls='p2' aria-selected='false' tabindex='-1'>Two</button>"
            "</div>"
            "<div id='p1' role='tabpanel' aria-labelledby='t1'>Active panel.</div>"
            "<div id='p2' role='tabpanel' aria-labelledby='t2' hidden>Hidden panel.</div>"
            "<p>Behavior is undefined when callers pass null. See <a href='https://example.org/spec'>the spec</a>.</p>"
            "<button type='button' onclick='window.handleSave()'>Save</button>"
            "</main>",
        )
        good_audits = {f.get("audit") for f in self.check(good)["findings"]}
        for unexpected in (
            "unfocusable-aria-control",
            "nested-interactive",
            "aria-state-mismatch",
            "stub-click-handler",
            "placeholder-stub-text",
            "placeholder-asset-url",
        ):
            self.assertNotIn(unexpected, good_audits, f"unexpected {unexpected} in {sorted(a for a in good_audits if a)}")


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright 1.56.0 and Chrome for browser checks")
class AssetPlanTests(unittest.TestCase):
    def test_only_observed_eligible_omissions_and_failed_grants_leave_the_private_capture(self):
        home = "https://page.invalid/"
        blocked = "https://blocked.invalid/theme?key=private-canary&x=2"
        sheet, absent = "https://cdn.invalid/base", "https://cdn.invalid/absent.css"
        nested = "https://other.invalid/imported"
        image, corrupt = home + "loaded.png", home + "broken.png"
        png = make_png(1, 1, [(0, 0, 0)])
        files = {home + "site.css": b'@import "missing.css";',
                 home + "large.css": b" " * (pagecheck._CSS_LIMIT + 1),
                 sheet: f'@import "{nested}";p{{background-image:url(art.webp)}}'.encode(),
                 image: png, corrupt: png[:24]}
        asked = set()

        def read(url, mime, limit):
            asked.add(url)
            if url not in files:
                raise ValueError("Unavailable")
            return files[url][:limit + 1]

        html = page("", f"""<p>Contents</p><img alt="" src="{image}"><img alt="" src="{corrupt}">
            <img alt="" src="mark.svg"><img alt="" src="mark.svg">
            <img src="https://127.0.0.1/private"><img src="https://localhost./local">
            <img src="https://cdn.invalid/*">
            <img src="data:image/png;base64,AAAA"><script src="never.js"></script>""",
            f"""<title>Example</title><link rel="stylesheet" href="{blocked.replace('&', '&amp;')}">
            <link rel="stylesheet" href="site.css"><link rel="stylesheet" href="large.css">
            <link rel="stylesheet" href="{sheet}"><link rel="stylesheet" href="{absent}">
            <link rel="stylesheet" href="http://cdn.invalid/plain"><link rel="stylesheet" disabled href="disabled.css">
            <style>@font-face{{font-family:Test;src:url(https://fonts.invalid/a.woff2)}}p{{font-family:Test}}</style>""")
        grants = [sheet, absent, image, corrupt, home + "unused.png"]
        source = pagecheck._with_assets((home, html, read), grants, read=read)
        wait, browser = shared_chrome()
        plan = {}
        report = wait(pagecheck._inspect(browser, source, pagecheck.limits(TARGETS), pixels=True, asset_plan=plan))
        self.assertEqual(asked, {*files, absent, home + "missing.css"})
        self.assertCountEqual(plan["candidates"]["stylesheet"], [blocked, nested, home + "missing.css", home + "large.css"])
        self.assertCountEqual(plan["candidates"]["image"], [home + "mark.svg", "https://cdn.invalid/art.webp"])
        self.assertEqual(plan["candidates"]["font"], ["https://fonts.invalid/a.woff2"])
        self.assertEqual(plan["failed_grants"], {"stylesheet": [absent], "font": [], "image": [corrupt]})
        self.assertFalse(plan["truncated"])
        self.assertNotIn("private-canary", json.dumps(report))
        self.assertIn("styles", {row.get("reason") for row in report["findings"]})
        self.assertEqual(report["asset_counts"]["failed"], 2)

    def test_many_omitted_images_do_not_hide_an_import_or_trigger_extra_reads(self):
        home, nested = "https://page.invalid/", "https://blocked.invalid/nested.css"
        font = "https://assets.invalid/a.ttf"
        html = page(f'@font-face{{font-family:Probe;src:url("{font}")}}p{{font-family:Probe}}',
                    "".join(f'<img alt="" src="{n}.jpg">' for n in range(40)) +
                    f'<style>@import "{nested}";</style><p>Contents</p>')
        wait, browser = shared_chrome()
        plan = {}
        asked = []

        def read(url, mime, limit):
            asked.append(url)
            raise ValueError("Unavailable")

        wait(pagecheck._inspect(browser, (home, html, read), pagecheck.limits(TARGETS), pixels=True, asset_plan=plan))
        self.assertEqual(asked, [])
        self.assertTrue(plan["truncated"])
        candidates = plan["candidates"]
        self.assertEqual(candidates["stylesheet"], [nested])
        self.assertEqual(candidates["font"], [font])
        urls = candidates["stylesheet"] + candidates["font"] + candidates["image"]
        self.assertEqual(len(pagecheck._asset_urls(urls)), pagecheck._ASSET_LIMIT)
