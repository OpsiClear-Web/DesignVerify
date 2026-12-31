"""Read one static HTML rendering. Never give Chrome a file URL or network access."""
from __future__ import annotations

import asyncio
import base64
from collections import Counter, defaultdict
from concurrent.futures import Future, TimeoutError as FutureTimeout
from contextlib import ExitStack
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from importlib.metadata import PackageNotFoundError, version
from ipaddress import ip_address
import json
from math import isclose
import os
from pathlib import Path, PureWindowsPath
import re
from shutil import rmtree
import socket
import ssl
import stat
import subprocess
import sys
from tempfile import mkdtemp
from threading import Thread, main_thread
from time import monotonic
from urllib.parse import quote, unquote, urljoin, urlsplit

import axcheck
import chrome
import intent
import live_probes
import lookcheck
import measure
import pixelcheck
import policy


HTML_LIMIT = 4 * 1024 * 1024
_CSS_LIMIT = 512 * 1024
_GRANTED_CSS_LIMIT = 4 * 1024 * 1024
_GRANTED_CSS_TOTAL = 8 * 1024 * 1024
_FONT_LIMIT = 2 * 1024 * 1024
_GRANTED_FONT_TOTAL = 8 * 1024 * 1024
_GRANTED_FONTS = {"font/ttf": b"\x00\x01\x00\x00", "font/woff2": b"wOF2"}
# A fulfilled request keeps its original URL in Chrome. Don't rebase a sheet's dependencies.
_REDIRECT_REFS = re.compile(rb"\\|\x00|@import|url|image-set|(?:src|image)\s*\(", re.I)
_IMAGE_LIMIT = 2 * 1024 * 1024
_IMAGE_AREA = 16_000_000
_SVG_LIMIT = 512 * 1024
_IMAGE_TYPES = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff", "image/webp": b"RIFF"}
_ASSET_LIMIT = 32
_REMOTE_SECONDS = 15
_LIMITS = {"stylesheet": (32, "text/css", _CSS_LIMIT), "font": (32, "font/", _FONT_LIMIT)}
_FONT_TYPES = ("application/octet-stream", "application/font-woff", "application/font-woff2",
               "application/x-font-ttf", "application/x-font-woff")
_SUFFIXES = {"text/css": (".css",), "font/": (".woff2", ".woff", ".ttf", ".otf")}
# Stands in for omitted pictures. Its box keeps the size that the page gives it; otherwise Chrome would show alt text.
_NO_PICTURE = '<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0"/>'
_HOST = "https://designverify.invalid/"
_LOCAL = _HOST + "files/"
_SCREENS = 40
_SECONDS = 120
_READ_ERRORS = (OSError, HTTPException, ValueError, FutureTimeout)
# A section on its own has none of these. examples/audit-frame.js looks for the same.
_WHOLE = re.compile(r"<(?:!doctype|html|head|title|body)\b", re.I)
_DARK = re.compile(r"color-scheme|light-dark\(", re.I)
# What findings.js can report on, mapped to the ledger's broad coverage buckets.
# These are not denominators for individual probes (see sampled_rules).
RULE_SAMPLES = {
    "color-contrast": "text_runs",
    "color-polarity": "text_runs",
    "type-user-scaling": "text_runs",
    "type-spacing-override": "text_runs",
    "type-language": "text_runs",
    "state-orientation": "text_runs",
    "shape-text-alternatives": "text_runs",
    "shape-media-proportion": "text_runs",
    "shape-signifiers": "text_runs",
    "space-no-overlap": "text_runs",
    "state-semantic-structure": "text_runs",
    "state-bypass-blocks": "text_runs",
    "time-limits": "text_runs",
    "color-not-alone": "text_runs",
    "state-platform-conventions": "text_runs",
    "state-target-size": "targets",
    "state-label-in-name": "targets",
    "state-focus-order": "targets",
    "state-accessible-names": "targets",
    "state-link-purpose": "targets",
    "state-forms": "targets",
    "color-forced-colors": "targets",
    "color-value-hierarchy": "targets",
    "state-scrollable-region-keyboard": "targets",
    "state-dead-controls": "targets",
    "space-silent-truncation": "text_runs",
    "space-reading-order": "text_runs",
    "type-line-height": "text_runs",
    "type-measure": "text_runs",
    "type-box-height": "text_runs",
    "type-tabular-numerals": "text_runs",
    "state-scroll-containment": "targets",
    "space-device-orientation": "text_runs",
    "time-pause": "text_runs",
    "depth-figure-ground": "text_runs",
    "state-hover-content": "targets",
    "time-flashing": "text_runs",
    "state-clipboard": "text_runs",
    "type-error-wrap": "text_runs",
    "type-bidirectional": "text_runs",
    "type-critical-amounts": "text_runs",
    "type-grapheme-integrity": "text_runs",
    "type-optical-centre": None,
    "state-focus-visible": None,
    "color-protan-contrast": "text_runs",
    "color-pattern-glare": "text_runs",
    "color-gamut-fallback": "text_runs",
    "type-flush-left": "text_runs",
    "type-scripts": "text_runs",
    "type-line-breaks": "text_runs",
    "space-sticky-occlusion": "text_runs",
    "space-safe-area": "text_runs",
    "space-hit-box-congruence": "targets",
    "state-scroll-fidelity": "text_runs",
    "state-live-region-pacing": "text_runs",
    "type-math-notation": "text_runs",
    "state-disabled-reason": "targets",
    "space-anchored-overlay": "text_runs",
    "color-simultaneous-contrast": "text_runs",
    "state-announcements": "text_runs",
    "state-pointer-cancellation": "targets",
    "state-drag-alternative": "targets",
    "time-caption-fidelity": "text_runs",
    "state-redundant-entry": "targets",
    "state-aria-reference-integrity": "targets",
    "state-placeholder-content": "text_runs",
    "shape-false-affordance": "text_runs",
    "state-keyboard": "targets",
}
RULES = frozenset(RULE_SAMPLES)
# Each file only defines functions. blueprint.js, pagecheck.js and lookcheck.js read the page; the page can't reach them.
_SCRIPTS = ("colour.js", "pagecheck.js", "findings.js", "lookcheck.js", "blueprint.js")
# What a browser can ask a page for. Glass has to turn solid for either.
_REQUESTS = (("less transparency", "prefers-reduced-transparency", "reduce"), ("more contrast", "prefers-contrast", "more"))
_DISAGREE = ("Two calculations of this page's findings disagree, so none are reported. "
             "The fault is in DesignVerify, not in the page.")


def _direct_pixel(run):
    return run.get("review") is None and run.get("needs_fg_diff") is False and run.get("unstyled") is False


def sampled_rules(report: dict) -> set[str]:
    """Return rules with actual samples, not every probe the runner supports."""
    sampled = set(report.get("live_rules", ()))
    sampled.update(rule for rule, trials in report.get("counts", {}).get("looks", {}).items() if trials > 0)
    # A reported markup defect identifies a trial. Silence about markup doesn't
    # tell us whether the page had a form, a caption, a live region, etc.
    for row in report.get("findings", ()):
        if row.get("rule") not in RULES:
            continue
        if row["status"] == "FAIL" or (row["status"] == "REVIEW" and row.get("audit") and not row.get("unless")):
            sampled.add(row["rule"])
    obs = report.get("observations", {})
    if (any(run.get("minimum_ratio") is not None and "ratio" in run for run in obs.get("text_runs", ()))
            or any("min_ratio" in run and "limit" in run and _direct_pixel(run) for run in obs.get("pixel_runs", ()))):
        sampled.add("color-contrast")
    targets = obs.get("targets", ())
    if any(t.get("minimum_px") is not None and t.get("hit") for t in targets):
        sampled.add("state-target-size")
    if any(t.get("label_alignment") for t in targets):
        sampled.add("type-optical-centre")
    page = obs.get("page", {})
    if "title" in page:
        sampled.add("state-orientation")
    if "language" in page:
        sampled.add("type-language")
    layout = obs.get("layout", {})
    if "reflow" in layout and "zoom" in layout:
        sampled.add("type-user-scaling")
    if "spacing" in layout:
        sampled.add("type-spacing-override")
    if "orientation" in layout:
        sampled.add("space-device-orientation")
    return sampled


class Refused(ValueError):
    """Why a page can't be opened, in words for the person who named it. They never repeat the name."""


def _https(url):
    if not url.isascii() or not url.isprintable() or " " in url or "\\" in url:
        raise ValueError("Invalid HTTPS URL")
    parts = urlsplit(url)
    host = parts.hostname or ""
    authority = f"[{host}]" if ":" in host else host
    if (parts.scheme != "https" or parts.netloc.lower() not in (authority, authority + ":443")
            or not re.fullmatch(r"[a-z0-9.:-]+", host) or not ("." in host or ":" in host)
            or host.rstrip(".").endswith((".localhost", ".local", ".internal", ".onion"))):
        raise ValueError("Expected a public HTTPS URL on port 443 without credentials")
    return parts._replace(netloc=authority, path=parts.path or "/", fragment="")


def _require_public(ip):
    if (not ip.is_global or ip.is_multicast or ip.is_reserved
            or ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip.is_site_local)):
        raise Refused("That address isn't public, so this doesn't open it.")


def _endpoint(host):
    # Reject mixed answers too. The socket below connects to this numeric address,
    # not to a second resolution of the hostname. TLS still verifies the name.
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    for _, _, _, _, address in answers:
        _require_public(ip_address(address[0]))
    family, _, _, _, address = min(answers, key=lambda row: row[0] != socket.AF_INET)
    return family, address


class _StyleRedirect(Refused):
    """An observed location, not permission to open it."""

    def __init__(self, target):
        super().__init__("That stylesheet leads to another address.")
        self.target = target


def _style_target(url, location):
    # urljoin strips control characters and can reinterpret a malformed authority as a path.
    if (not location or not location.isascii() or not location.isprintable() or " " in location
            or "\\" in location or "#" in location or location.endswith("?")):
        raise Refused("Invalid stylesheet redirect.")
    ref = urlsplit(location)
    if "//" in ref.path or (ref.scheme or location.startswith("//")) and not ref.netloc:
        raise Refused("Ambiguous stylesheet redirect.")
    target, = _asset_urls((urljoin(url, location),))
    if target == url or urlsplit(target).netloc != urlsplit(url).netloc:
        raise Refused("That stylesheet doesn't lead to another file on the same site.")
    return target


def _response_type(url, mime, status, headers):
    identity = headers.get_all("Content-Encoding", ["identity"]) == ["identity"]
    if 300 <= status < 400:
        locations = headers.get_all("Location", [])
        if mime == "text/css" and status in (301, 302, 303, 307, 308) and identity and len(locations) == 1:
            raise _StyleRedirect(_style_target(url, locations[0]))
        raise Refused("That address leads on to another one. Open it in a browser and give the address that shows there.")
    if status != 200:
        raise Refused(f"The site answered with error {status} instead of a page.")
    kind = headers.get_content_type()
    known = (kind in _IMAGE_TYPES if mime == "image/" else
             kind == mime or mime == "font/" and (kind.startswith(mime) or kind in _FONT_TYPES))
    if not known or len(headers.get_all("Content-Type", [])) != 1:
        raise Refused("That address gives a file of another kind, not an HTML page.")
    if not identity:
        raise Refused("The site insists on compressing the page, which this can't read. Save the page and give its path.")
    if mime in _GRANTED_FONTS and headers.get_all("Access-Control-Allow-Origin") != ["*"]:
        raise Refused("That font is not publicly available across sites.")
    return kind


def _remote(home, *, deadline=None):
    endpoint = None
    tls = ssl.create_default_context()
    if deadline is None:
        deadline = monotonic() + _REMOTE_SECONDS

    def read(url, mime, limit):
        dest = _https(url)
        if dest.netloc != home.netloc:
            raise ValueError("Stylesheets and fonts must be same-origin")

        def fetch():
            nonlocal endpoint
            if endpoint is None:
                endpoint = _endpoint(home.hostname)
            family, address = endpoint
            with socket.socket(family, socket.SOCK_STREAM) as raw:
                raw.settimeout(min(5, deadline - monotonic()))
                raw.connect(address)
                with tls.wrap_socket(raw, server_hostname=home.hostname) as secure:
                    client = HTTPSConnection(home.hostname, context=tls)
                    client.sock = secure
                    path = dest.path + ("?" + dest.query if dest.query else "")
                    client.request("GET", path, headers={"Connection": "close"})
                    with client.getresponse() as response:
                        kind = _response_type(url, mime, response.status, response.headers)
                        data = response.read(limit + 1)
                        if mime == "image/" and (not data.startswith(_IMAGE_TYPES[kind])
                                                 or kind == "image/webp" and not data.startswith(b"WEBP", 8)):
                            raise Refused("The image does not match its media type.")
                        return data

        # Socket timeouts alone do not bound DNS or a response trickled a byte at a time.
        result = Future()

        def run():
            try:
                result.set_result(fetch())
            except _READ_ERRORS as error:
                result.set_exception(error)

        if monotonic() >= deadline:
            raise ValueError("Resource time limit reached")
        Thread(target=run, daemon=True).start()
        return result.result(timeout=deadline - monotonic())

    return read


def _asset_urls(urls):
    """Validate explicit grants without resolving any host. Never quote a rejected input."""
    if not isinstance(urls, (list, tuple)) or len(urls) > _ASSET_LIMIT:
        raise Refused(f"Supply at most {_ASSET_LIMIT} exact --asset URLs.")
    allowed = set()
    for url in urls:
        try:
            if not isinstance(url, str) or len(url) > 8192 or "*" in url or "#" in url:
                raise ValueError
            dest = _https(url)
            if dest.geturl() != url or dest.path.startswith("//") or url.startswith(_HOST):
                raise ValueError
            try:
                ip = ip_address(dest.hostname)
            except ValueError:
                pass  # DNS names are checked at the pinned connection, never at validation time.
            else:
                _require_public(ip)
        except ValueError:
            raise Refused("Use an exact public HTTPS --asset URL without a port, credentials, wildcard or fragment.") from None
        allowed.add(url)
    return tuple(sorted(allowed))


def _asset_reader(deadline, source=None):
    """Share one deadline across hosts, and one pinned connection address per host."""
    readers = {urlsplit(source[0]).netloc: source[2]} if source else {}

    def read(url, mime, limit):
        if monotonic() >= deadline:
            raise ValueError("Resource time limit reached")
        dest = _https(url)
        if dest.netloc not in readers:
            readers[dest.netloc] = _remote(dest, deadline=deadline)
        return readers[dest.netloc](url, mime, limit)

    return read


def _webp_size(data):
    """Walk the ordered chunks of a single still. Never trust a VP8X canvas alone."""
    def uint(pos, size):
        return int.from_bytes(data[pos:pos + size], "little")

    if data[8:12] != b"WEBP" or uint(4, 4) != len(data) - 8:
        raise ValueError("Invalid WebP container")
    pos = 12

    def chunk(tag):
        nonlocal pos
        start, size = pos + 8, uint(pos + 4, 4)
        end = start + size + (size & 1)
        if (not data.startswith(tag, pos) or not size or end > len(data)
                or size & 1 and data[end - 1]):
            raise ValueError("Missing or malformed WebP chunk")
        pos = end
        return start, size

    flags, canvas = 0, None
    if data.startswith(b"VP8X", pos):
        start, size = chunk(b"VP8X")
        if size != 10 or uint(start, 4) & ~0x3c:  # Only ICC, alpha, EXIF and XMP; no animation.
            raise ValueError("Unsupported WebP features")
        flags = data[start]
        canvas = uint(start + 4, 3) + 1, uint(start + 7, 3) + 1
        if flags & 0x20:
            chunk(b"ICCP")

    if data.startswith(b"VP8L", pos):
        start, size = chunk(b"VP8L")
        if size <= 5 or data[start] != 0x2f or data[start + 4] & 0xe0:
            raise ValueError("Invalid VP8L header")
        bits = uint(start + 1, 4)
        width, height = (bits & 0x3fff) + 1, ((bits >> 14) & 0x3fff) + 1
    else:
        if flags & 0x10:
            start, size = chunk(b"ALPH")
            if (size <= 1 or data[start] & 0xe2
                    or not data[start] & 1 and size != 1 + canvas[0] * canvas[1]):
                raise ValueError("Invalid WebP alpha plane")
        start, size = chunk(b"VP8 ")
        # A visible keyframe, valid version, sync code and bounded first partition.
        tag = uint(start, 3)
        if (tag & 0x19 != 0x10 or data[start + 3:start + 6] != b"\x9d\x01\x2a"
                or not 0 < tag >> 5 < size - 10):
            raise ValueError("Invalid VP8 keyframe")
        width, height = uint(start + 6, 2), uint(start + 8, 2)
        if width > 0x3fff or height > 0x3fff:
            raise ValueError("Unsupported VP8 scaling")
    if flags & 0x08:
        chunk(b"EXIF")
    if flags & 0x04:
        chunk(b"XMP ")
    if pos != len(data) or canvas and canvas != (width, height):
        raise ValueError("Unexpected WebP data or inconsistent dimensions")
    return width, height


def _raster(data):
    """Bound decoded dimensions before handing compressed bytes to Chrome's decoder."""
    if data.startswith(_IMAGE_TYPES["image/png"] + b"\0\0\0\rIHDR"):
        if b"acTL" in data:  # APNG animation control
            raise ValueError("Animated PNG")
        width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        mime = "image/png"
    elif data.startswith(_IMAGE_TYPES["image/jpeg"]) and data.endswith(b"\xff\xd9"):
        # Follow segment lengths, not byte patterns inside EXIF or thumbnail data.
        pos = 2
        while pos + 9 <= len(data) and data[pos] == 0xff:
            marker = data[pos + 1]
            if marker in (0xc0, 0xc1, 0xc2):
                height = int.from_bytes(data[pos + 5:pos + 7], "big")
                width = int.from_bytes(data[pos + 7:pos + 9], "big")
                break
            size = int.from_bytes(data[pos + 2:pos + 4], "big")
            if size < 2 or marker == 0xda:
                raise ValueError("Invalid JPEG segment")
            pos += 2 + size
        else:
            raise ValueError("Missing JPEG dimensions")
        mime = "image/jpeg"
    elif data.startswith(_IMAGE_TYPES["image/webp"]):
        width, height = _webp_size(data)
        mime = "image/webp"
    else:
        raise ValueError("Expected a PNG, JPEG or WebP")
    if not 0 < width * height <= _IMAGE_AREA:
        raise ValueError("Invalid or oversized raster")
    return mime, width * height


_PATH_ARITY = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "Z": 0}
_PATH_TOKEN = re.compile(r"([MmLlHhVvCcSsQqTtZz])|[+-]?(?:[0-9]{1,6}(?:\.[0-9]{1,6})?|\.[0-9]{1,6})(?![0-9])")


def _svg_path(d):
    """Require complete command groups; browsers also paint partially parsed paths."""
    if not d.isascii() or not d.startswith(("M", "m")):
        return False
    pos = arity = count = 0
    for token in _PATH_TOKEN.finditer(d):
        separator = d[pos:token.start()].strip()
        if token[1]:
            if separator or arity and (not count or count % arity):
                return False
            arity, count = _PATH_ARITY[token[1].upper()], 0
        else:
            if not arity or separator and (not count or separator != ","):
                return False
            count += 1
        pos = token.end()
    return pos == len(d) and (not arity or count > 0 and count % arity == 0)


# These class rules cannot resize the root. Discard the entire drawing, CSS included.
_SVG_NUMBER = r"(?:[0-9]{1,6}(?:\.[0-9]{1,6})?|\.[0-9]{1,6})"
_SVG_CLASS_STYLE = re.compile(
    r"\s*(?:\.[\w-]+(?:\s*,\s*\.[\w-]+)*\s*\{\s*"
    r"(?:(?:(?:fill|stroke)\s*:\s*(?:none|#(?:[a-fA-F0-9]{3,4}|[a-fA-F0-9]{6}|[a-fA-F0-9]{8}))"
    rf"|stroke-width\s*:\s*{_SVG_NUMBER}(?:px)?|stroke-miterlimit\s*:\s*{_SVG_NUMBER})"
    r"\s*(?:;\s*|(?=\})))+\}\s*)*"
)


_SVG_HREF = ("href", "{http://www.w3.org/1999/xlink}href")
_SVG_FRAGMENT = r"#[A-Za-z_][\w.-]*"


def _svg_references(node, tag, fixed):
    """Only fixed-size placeholders may discard linked gradients and embedded PNGs."""
    if tag == "image" and not any(name in node.attrib for name in _SVG_HREF):
        raise ValueError("Unsupported SVG image")
    for name, value in node.attrib.items():
        if fixed and name in _SVG_HREF:
            if tag in ("linearGradient", "radialGradient") and re.fullmatch(_SVG_FRAGMENT, value):
                continue
            # Inspect the URI spelling only. Never unpack or serve embedded bytes.
            if tag == "image" and re.fullmatch(r"data:image/png;base64,iVBORw0KGgo[A-Za-z0-9+/ \t\r\n]+={0,2}", value):
                continue
        if fixed and name in ("fill", "stroke", "filter") and re.fullmatch(rf"url\({_SVG_FRAGMENT}\)", value):
            continue
        if (name.startswith(("on", "{")) or name.endswith("href") or "\\" in value
                or "(" in value and re.search(r"url\s*\(", value, re.I)):
            raise ValueError("Unsupported SVG attribute")


def _svg_size(data, remaining=_IMAGE_AREA):
    """Rebuild intrinsic geometry and, only for bounded literal paths, paint. Never serve source XML."""
    from decimal import Decimal
    from math import ceil
    import xml.etree.ElementTree as ET

    text = data.decode("utf-8")
    if any(token in text for token in ("<!", "<?", "&", "\0")):
        raise ValueError("Unsupported SVG declarations")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise ValueError("Invalid SVG") from None
    ns = "{http://www.w3.org/2000/svg}"
    box = root.get("viewBox")
    # SVG is XML. Lowercase viewbox supplies no ratio; two explicit lengths still do.
    fixed = box is None or "width" in root.attrib or "height" in root.attrib
    allowed = ("id", "class", "role", "version", "viewBox" if box is not None else "viewbox")
    if fixed:
        allowed += ("width", "height", "fill", "enable-background")
        if root.get("enable-background", "new") != "new":
            raise ValueError("Unsupported SVG background")
    if root.tag != ns + "svg" or any(
        name not in allowed and not name.startswith(("data-", "aria-"))
        for name in root.attrib
    ):
        raise ValueError("Unsupported SVG sizing")
    fields = box.split() if box is not None else []
    lengths = [root.get("width", ""), root.get("height", "")] if fixed else []
    if ((box is not None and (not box.isascii() or len(fields) != 4))
            or not all(re.fullmatch(r"-?[0-9]{1,6}(?:\.[0-9]{1,6})?", f) for f in fields + lengths)):
        raise ValueError("Expected numeric SVG dimensions")
    width, height = map(Decimal, lengths or fields[2:])
    if width <= 0 or height <= 0:
        raise ValueError("Invalid SVG dimensions")
    if lengths:
        if not re.fullmatch(r"none|#[a-fA-F0-9]{3}(?:[a-fA-F0-9]{3})?", root.get("fill", "none")):
            raise ValueError("Unsupported SVG fill")
        if fields:
            # Keep only the intrinsic lengths when both sources specify the same ratio.
            vw, vh = map(Decimal, fields[2:])
            if vw <= 0 or width * vh != height * vw:
                raise ValueError("Inconsistent SVG dimensions")
        size = f'width="{lengths[0]}" height="{lengths[1]}"'
    else:
        size = f'viewBox="{" ".join(fields)}"'
    start = f'<svg xmlns="http://www.w3.org/2000/svg" {size}'
    pixels = ceil(width) * ceil(height)
    # Keep complex drawings geometry-only. Never paint selected parts of one.
    paths = [] if (not fixed and pixels <= min(remaining, _IMAGE_AREA)
                   and len(data) <= 16 * 1024 and len(root) <= 64 and not (root.text or "").strip()) else None
    shapes = ("g", "defs", "title", "desc", "path", "rect", "circle", "ellipse", "polygon", "polyline", "line", "style")
    if fixed:
        shapes += ("linearGradient", "radialGradient", "stop", "image", "filter", "feColorMatrix",
                   "feComposite", "feGaussianBlur", "feBlend", "feConvolveMatrix")
    for node in root.iter():
        tag = node.tag[len(ns):]
        if node is not root and (not node.tag.startswith(ns) or tag not in shapes):
            raise ValueError("Unsupported SVG content")
        _svg_references(node, tag, fixed)
        if node is root:
            continue
        fill = node.get("fill", "")
        if "style" in node.attrib:
            literal = re.fullmatch(r"\s*fill\s*:\s*(#[a-fA-F0-9]{3}(?:[a-fA-F0-9]{3})?)\s*(?:;\s*)?",
                                   node.get("style"), re.ASCII)
            if node.tag != ns + "path" or not literal or "fill" in node.attrib:
                raise ValueError("Unsupported SVG style")
            fill = literal[1]
        if node.tag == ns + "style" and (len(node) or not _SVG_CLASS_STYLE.fullmatch(node.text or "")):
            raise ValueError("Unsupported SVG style")
        if paths is not None:
            d = node.get("d", "").strip(" \t\r\n")
            if (node.tag != ns + "path" or len(node) or (node.text or "").strip() or (node.tail or "").strip()
                    or any(name not in ("d", "fill", "style", "data-name") for name in node.attrib)
                    or not re.fullmatch(r"#[a-fA-F0-9]{3}(?:[a-fA-F0-9]{3})?", fill) or not _svg_path(d)):
                paths = None
            else:
                paths.append(f'<path d="{d}" fill="{fill}"/>')
    if paths:
        return f'{start}>{"".join(paths)}</svg>', pixels
    return start + "/>", 0


def _grant_font(dest, host):
    if dest.netloc != host and dest.path.lower().endswith((".ttf", ".woff2")):
        return "font/" + dest.path.rsplit(".", 1)[1].lower()


class _AssetReader:
    """Freeze each requested grant, including failures, for every static visit of this source."""
    def __init__(self, source, urls, read):
        page, _, self.base = source
        self.host = _https(page).netloc
        self.kinds = dict.fromkeys(urls)
        self.svgs = {url for url in urls if urlsplit(url).path.lower().endswith(".svg")}
        self.fonts = {url: mime for url in urls if (mime := _grant_font(urlsplit(url), self.host))}
        self.font_origins = sorted({"https://" + urlsplit(url).netloc for url in self.fonts})
        # An @import can first appear inside a linked sheet. CSP lets those requests
        # reach the offline route; only the exact grant and matching MIME can supply one.
        hosts = {urlsplit(url).netloc for url in urls if url not in self.svgs and url not in self.fonts}
        self.origins = sorted("https://" + host for host in hosts if host != self.host)
        self.read = read
        self.cache, self.digests, self.images, self.redirects = {}, {}, {}, {}
        self.decoded = set()
        self.remaining = 64_000_000
        self.css_left = _GRANTED_CSS_TOTAL
        self.font_left = _GRANTED_FONT_TOTAL

    def accepts(self, url, kind):
        if url in self.fonts:
            return kind == "font"
        return (url in self.kinds and self.kinds[url] in (None, kind)
                and (kind == "image" or kind == "stylesheet" and url not in self.svgs))

    def __call__(self, url, mime, limit):
        if mime == "font/" or mime == "text/css" and url not in self.kinds:
            if _https(url).netloc != self.host:
                raise ValueError("Unapproved resource")
            return self.base(url, mime, limit)
        kind = "stylesheet" if mime == "text/css" else "font" if mime in _GRANTED_FONTS else "image"
        if (not self.accepts(url, kind) or kind == "font" and mime != self.fonts[url]
                or kind == "image" and mime != ("image/svg+xml" if url in self.svgs else "image/")):
            raise ValueError("Unapproved resource")
        if url in self.redirects:
            raise _StyleRedirect(self.redirects[url])
        if url not in self.cache:
            self.kinds[url] = kind
            self.cache[url] = None
            if kind == "stylesheet":
                limit = min(limit, self.css_left)
                if not limit:
                    raise ValueError("Stylesheet budget exhausted")
            elif kind == "font":
                limit = min(limit, _FONT_LIMIT, self.font_left)
                if not limit:
                    raise ValueError("Font budget exhausted")
            try:
                data = self.read(url, mime, limit)
            except _StyleRedirect as redirect:
                if kind != "stylesheet":
                    raise ValueError("Only stylesheets may redirect") from None
                self.redirects[url] = redirect.target
                raise
            if kind == "stylesheet":
                self.css_left -= min(limit, len(data))
            elif kind == "font":
                self.font_left -= min(limit, len(data))
            if len(data) <= limit:
                body = data
                if kind == "font":
                    if not data.startswith(_GRANTED_FONTS[mime]):
                        raise ValueError("Font does not match its media type")
                    if mime == "font/woff2" and (int.from_bytes(data[8:12], "big") != len(data)
                                                or not 0 < int.from_bytes(data[16:20], "big") <= _FONT_LIMIT):
                        raise ValueError("Invalid or oversized WOFF2 font")
                elif kind == "image":
                    if mime == "image/svg+xml":
                        body, pixels = _svg_size(data, self.remaining)
                    else:
                        mime, pixels = _raster(data)
                    if pixels > self.remaining:
                        raise ValueError("Image area budget exceeded")
                    if pixels:
                        self.remaining -= pixels
                        self.images[url] = mime
                self.digests[url] = sha256(data).hexdigest()
                self.cache[url] = body
        if self.cache[url] is None:
            raise ValueError("Asset unavailable")
        return self.cache[url]


def _with_assets(source, urls, *, read=None):
    """Bind exact approvals to a public source; a supplied frozen reader never falls back to the network."""
    urls = _asset_urls(urls)
    if not urls:
        return source
    if source[0].startswith(_HOST):
        raise Refused("--asset requires a public HTTPS page.")
    if read is None:
        read = _asset_reader(monotonic() + _REMOTE_SECONDS)
    return source[0], source[1], _AssetReader(source, urls, read)


def local_path(path: Path, suffixes: tuple[str, ...], *, new=False) -> Path:
    """Validate a local input or unused output name. Writers must still open exclusively."""
    if (path.suffix.lower() not in suffixes or str(path).startswith(("//", "\\\\"))
            or ":" in str(path)[len(path.drive):] or path.drive.startswith("\\\\")):
        raise ValueError("Expected a local path with an allowed file extension")
    try:
        file = Path(os.path.abspath(path))
        chain = (*reversed(file.parents), file)
        if file.drive.startswith("\\\\") or os.name == "nt" and any(
                os.path.isreserved(entry) if hasattr(os.path, "isreserved") else PureWindowsPath(entry).is_reserved()
                for entry in chain):
            raise ValueError("Share or device path")
        # Walk top-down without resolving links: even a metadata lookup must
        # not follow a symlink or junction into a different directory.
        for entry in chain:
            try:
                info = entry.lstat()
            except FileNotFoundError:
                if new and entry == file:
                    return file
                raise
            if stat.S_ISLNK(info.st_mode) or (os.name == "nt" and
                                              info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("Linked path")
            if entry != file and not stat.S_ISDIR(info.st_mode):
                raise ValueError("Expected a directory")
    except OSError:
        raise ValueError("Expected an accessible local file or output directory") from None
    if new:
        raise ValueError("Output already exists")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Expected a regular file")
    return file


def _local(path, root=None):
    page = local_path(path, (".htm", ".html"))
    folder, url, base = page.parent, _LOCAL + "index.html", _LOCAL
    if root is not None:
        # The page's own chain has no links, so a parent of it is a plain directory.
        folder, base = Path(os.path.abspath(root)), _HOST
        if folder not in page.parents:
            raise Refused("The page isn't in the --root folder, or in a folder below it."
                          if folder.drive.startswith("\\\\") or folder.is_dir() else
                          "There is no folder with the name that --root gives.")
        url = _HOST + quote(page.relative_to(folder).as_posix())

    def read(url, mime, limit):
        file = page
        if mime != "text/html":
            if not url.startswith(base):
                raise ValueError("Resource outside the HTML directory")
            relative = unquote(urlsplit(url).path[len(urlsplit(base).path):], errors="strict")
            if ("\\" in relative or ":" in relative
                    or any(not part or part.endswith((".", " ")) for part in relative.split("/"))):
                raise ValueError("Expected a contained file")
            file = local_path(folder / relative, _SUFFIXES[mime])
        with file.open("rb") as stream:
            return stream.read(limit + 1)

    return url, read


def too_large(size=0):
    """Say how large a page is, if that is known, and what to do about it."""
    limit, shown = HTML_LIMIT // 1024 ** 2, f"{size / 1024 ** 2:.1f}"
    size = f"{shown} MiB" if float(shown) > limit else f"over {limit} MiB"
    return ValueError(f"The page is {size}; the limit is {limit} MiB. To check one part, copy its element in the browser's inspector "
                      "(Copy > Copy element). Save it as an .html file in the page's folder, after a copy of the page's <head>.")


def _open(target, root):
    """Return the page's address and a reader for it and its files, or say the one thing that is wrong with it."""
    if target.lower().startswith("https:"):
        if root is not None:
            raise Refused("--root is for a page on this computer, not for an address.")
        try:
            home = _https(target)
        except ValueError:
            raise Refused("That address can't be opened. It has to be a public one, without a port, a user name or a password.") from None
        return home.geturl(), _remote(home)
    # A single letter before the colon is a drive.
    if re.match(r"[a-z][a-z0-9+.-]+:", target, re.I):
        raise Refused("An address has to start with https://. For a page on this computer, give the path of its file.")
    if Path(target).suffix.lower() not in (".htm", ".html"):
        raise Refused("Give the path of an .html or .htm file, or an address that starts with https://.")
    try:
        return _local(Path(target), root)
    except Refused:
        raise
    except (OSError, ValueError) as error:
        if isinstance(error.__context__, FileNotFoundError):
            raise Refused("There is no such file. Check its name and the folder you are in.") from None
        raise Refused("That path can't be opened, or it goes through a link, a share or a device. Copy the page to an ordinary "
                      "folder and give that path.") from None


def _source(target, root=None):
    url, read = _open(target, root)
    remote = url.startswith("https:") and not url.startswith(_HOST)
    try:
        body = read(url, "text/html", HTML_LIMIT)
        if len(body) <= HTML_LIMIT:
            return url, body.decode("utf-8"), read
    except Refused:
        raise
    except UnicodeDecodeError:
        raise Refused("The page isn't in UTF-8. Save it as UTF-8 and try again.") from None
    except socket.gaierror:
        raise Refused("There is no site at that address, or this computer is offline.") from None
    except ssl.SSLError:
        raise Refused("That site has no valid certificate, so this doesn't open it.") from None
    except (TimeoutError, FutureTimeout):
        raise Refused("The site didn't answer in time. Try again.") from None
    except _READ_ERRORS:
        raise Refused("The site can't be reached." if remote else "That file can't be read.") from None
    raise too_large(0 if remote else os.path.getsize(target))


def limits(targets, *, touch=False):
    """What findings.js judges against. examples/audit-frame.js repeats these values, and a test compares them."""
    shared = {key: policy.LIMITS[key] for key in ("text_ratio", "ui_ratio", "large_pt", "bold_pt", "bold_weight", "ink_max")}
    return shared | dict(target_px=policy.target_minimum(targets, touch=touch), screens=_SCREENS)


def _inside_pixels(rect, dpr):
    """Only device pixels wholly inside the unobstructed strip."""
    from math import ceil, floor

    x, y = ceil(rect["x"] * dpr), ceil(rect["y"] * dpr)
    return dict(x=x, y=y, w=floor((rect["x"] + rect["w"]) * dpr) - x,
                h=floor((rect["y"] + rect["h"]) * dpr) - y)


def _direct_failure(row):
    return (_direct_pixel(row) and row["mode"] == "bg_sample" and row["samples_n"] > 0
            and row["min_ratio"] < row["limit"])


def _visible_ink(row, rect, cand, original, hidden, masks, frame):
    """Locate the lowest solid stroke, which need not be the antialiased minimum."""
    if original[:2] != hidden[:2]:
        return
    partial = cand.get("partial")
    width, height, bg = hidden
    x0, y0, x1, y1 = pixelcheck._box_coords(width, height, rect, 1 if partial else frame["dpr"], inset=False)
    stride = 3 * width
    rows = range(y0 * stride + 3 * x0, y1 * stride + 3 * x0, stride)
    ink, backing = bytes.fromhex(row["foreground"][1:]), bytes.fromhex(row["worst_bg"][1:])
    black, white = masks[0][2], masks[1][2]
    luminance = policy.luminance(row["foreground"])
    best, index = row["limit"], None
    solid = below = 0
    last = None
    for offset in rows:
        i, end = offset, offset + 3 * (x1 - x0)
        while (i := black.find(b"\0\0\0", i, end)) >= 0:
            if i % 3 == 0 and white.startswith(b"\xff\xff\xff", i) and original[2].startswith(ink, i):
                solid += 1
                if last is None or not bg.startswith(last, i):
                    last = bg[i:i + 3]
                    ratio = policy.luminance_ratio(luminance, policy.luminance(tuple(last)))
                if ratio < row["limit"]:
                    below += 1
                    # A cropped strip must still anchor the exact measured minimum.
                    if ratio < best and (not partial or last == backing):
                        best, index = ratio, i
            i += 3 - i % 3  # A run of zero bytes can start between pixels.
    if index is None:
        return
    y, x = divmod(index // 3, width)
    row["ink_witness"] = dict(
        x=x, y=y, width=width, height=height, dpr=frame["dpr"], scroll_x=frame["scroll_x"], scroll_y=frame["scroll_y"],
        ink="#" + original[2][index:index + 3].hex(), background="#" + bg[index:index + 3].hex(),
        black="#" + black[index:index + 3].hex(), white="#" + white[index:index + 3].hex(),
        ratio=best, solid_pixels=solid, below_pixels=below,
    )
    if partial:
        row["partial"] = True
        # A matching worst pixel alone cannot establish the original CSS layer.
        css = cand.get("css_background")
        if css == [row["worst_bg"]]:
            scan = backing * rect["w"]
            if all(bg.startswith(scan, offset) for offset in rows):
                row["css_background"] = css


async def capture_pixel_runs(send, evaluate, screen, scheme, bounds, unstyled):
    """Sample rendered pixels behind text boxes whose backgrounds couldn't be resolved statically."""
    cands = screen.pop("pixel_candidates", None) or []
    if not cands:
        return []

    async def screenshot():
        shot = await send("Page.captureScreenshot", {"format": "png", "fromSurface": True, "optimizeForSpeed": True})
        return base64.b64decode(shot["data"])

    # Clips used for live state comparisons are not viewport coordinates.
    witness = not unstyled and not screen.get("clip") and any(
        not c["needs_fg_diff"] and c.get("review") is None and policy.colour(c["foreground"]) for c in cands)
    # Real foreground differences are review-only. For known ink, two contrasting
    # fills locate the actual glyphs even where the original ink was invisible.
    masks = None
    try:
        fg = await screenshot() if any(c["needs_fg_diff"] or c.get("partial") for c in cands) else None
        hidden = await evaluate("samplePage.ink('#00000000', true)" if fg and witness else "samplePage.ink('#00000000')")
        if not hidden["active"]:
            return []
        bg = await screenshot()
        if hidden["direct"] and (await evaluate("samplePage.ink('#000000')"))["direct"]:
            black = await screenshot()
            if (await evaluate("samplePage.ink('#ffffff')"))["direct"]:
                masks = black, await screenshot()
    finally:
        deferred = masks is not None and witness and fg is None
        frame = await evaluate("samplePage.ink(null, true)" if deferred else "samplePage.ink(null)")
    if not any(frame["valid"]):
        return []
    resolved = []
    try:
        dpr = frame["dpr"]
        bg_img = pixelcheck.decode_png(bg)
        if bg_img[:2] != (round(frame["width"] * dpr), round(frame["height"] * dpr)):
            return []
        fg_img = pixelcheck.decode_png(fg) if fg is not None else None
        ink_imgs = tuple(map(pixelcheck.decode_png, masks)) if masks else None
        for i, (cand, stable) in enumerate(zip(cands, frame["valid"])):
            if not stable or (ink_imgs is None and not cand["needs_fg_diff"]):
                continue
            partial = cand.get("partial")
            if partial and (unstyled or cand["needs_fg_diff"] or cand.get("review") is not None):
                continue
            worst = None
            for rect in cand["fragments"]:
                if partial:
                    rect = _inside_pixels(rect, dpr)
                res = pixelcheck.sample_box_contrast(
                    bg_img, cand["foreground"], rect, dpr=1 if partial else dpr,
                    fg_img=fg_img if cand["needs_fg_diff"] else None,
                    ink_imgs=None if cand["needs_fg_diff"] else ink_imgs,
                )
                if res is None:
                    worst = None
                    break
                if worst is None or res["min_ratio"] < worst["min_ratio"]:
                    worst, fragment = res, rect
            if worst is None:
                continue
            row = {
                "id": cand["id"],
                "where": cand["where"],
                "scheme": scheme,
                "foreground": cand["foreground"],
                "text_px": cand["text_px"],
                "weight": cand["weight"],
                "limit": pixelcheck.contrast_floor(cand["text_px"], cand["weight"], bounds),
                "review": cand.get("review"),
                "needs_fg_diff": cand["needs_fg_diff"],
                "unstyled": unstyled,
                **worst,
            }
            if witness and _direct_failure(row) and policy.colour(row["foreground"]):
                if deferred:
                    # Only a direct low reading needs the restored viewport. Reuse it for this screen.
                    fg = await screenshot()
                    frame["original"] = await evaluate("samplePage.ink()")
                    deferred = False
                    fg_img = pixelcheck.decode_png(fg)
                if frame["original"][i]:
                    _visible_ink(row, fragment, cand, fg_img, bg_img, ink_imgs, frame)
            if not partial or row.get("partial"):
                resolved.append(row)
    finally:
        if deferred:
            await evaluate("delete samplePage.ink")
    # A demonstrated fault in part of the ink never settles the covered part.
    if ids := [row["id"] for row in resolved if not row.get("partial")]:
        screen["pixel_ids"] = ids
    return resolved


_PIXEL_NEXT = {
    None: "Adjust the text or backing colour over the worst-case region of the gradient, image or effect.",
    "aria-disabled": "Test keyboard and pointer activation. Check contrast over the worst background in every operable state.",
    "inactive": "Check whether the label is needed independently. Test the field and remeasure when enabled.",
    "decoration": "Check whether anyone needs to read it. If so, raise its contrast and provide an accessible equivalent.",
    "symbol": "Determine whether the glyph is language, an essential symbol or decoration. Check essential symbols against adjacent colours.",
    "styles": "Load the missing stylesheets and repeat the pixel measurement.",
    "noscript": "Check the rendered contrast in a browser with scripts turned off.",
    "effect": "Verify the actual composited ink and its worst background before changing colours.",
}


def merge_pixel_runs(report, pixel_runs, bounds):
    """Attach resolved pixel-contrast observations and findings after _recheck() has verified flat runs."""
    if not pixel_runs:
        return
    # A later screen can reveal a worse background. Keep a demonstrated
    # violation ahead of an estimate, and never let a clear reading erase doubt.
    def priority(row):
        relative = row["min_ratio"] / row["limit"]
        if not _direct_pixel(row):
            return 1, relative
        return (0 if row["min_ratio"] < row["limit"] else 2), relative

    dedup = {}
    for row in pixel_runs:
        # A stylesheet can be reported missing after the screenshots.
        if (row.get("partial") or "ink_witness" in row) and not _direct_failure(row):
            row.pop("ink_witness", None)
            if row.get("partial"):
                continue
        key = row["scheme"], row["id"]
        if key not in dedup or priority(row) < priority(dedup[key]):
            dedup[key] = row
    if not dedup:
        return
    report["observations"]["pixel_runs"] = list(dedup.values())
    for row in dedup.values():
        if row["min_ratio"] >= row["limit"]:
            continue
        status = "FAIL" if _direct_pixel(row) else "REVIEW"
        review = "styles" if row["unstyled"] else row["review"] or ("effect" if row["needs_fg_diff"] else None)
        shown = pixelcheck.shown_ratio(row["min_ratio"], bounds)
        med = pixelcheck.shown_ratio(row["median_ratio"], bounds)
        prefix = "dark scheme: " if row["scheme"] == "dark" else ""
        scope = "minimum on the visible portion only" if row.get("partial") else "worst-case pixel"
        observed = f"{prefix}{scope} {shown} (median {med} over {row['samples_n']} px)"
        witness = row.get("ink_witness")
        if witness:
            stroke = pixelcheck.shown_ratio(witness["ratio"], bounds)
            observed += (f"; solid ink {stroke} at viewport pixel ({witness['x']}, {witness['y']}), "
                         f"scroll ({witness['scroll_x']}, {witness['scroll_y']}) CSS px; "
                         f"{witness['below_pixels']} of {witness['solid_pixels']} solid pixels below the limit")
        report["findings"].append({
            "status": status,
            "rule": "color-contrast",
            "audit": "pixel-contrast",
            **({"review": review} if review else {}),
            **({"partial": True} if row.get("partial") else {}),
            **({"mode": row["mode"], "samples_n": row["samples_n"]} if witness or row.get("partial") else {}),
            **({"ink_witness": witness} if witness else {}),
            **({"css_background": row["css_background"]} if "css_background" in row else {}),
            "where": row["id"],
            "scheme": row["scheme"],
            "observed": observed,
            "expected": f"at least {row['limit']:g}:1",
            "next": _PIXEL_NEXT[review],
            "min_ratio": row["min_ratio"],
            "median_ratio": row["median_ratio"],
            "worst_bg": row["worst_bg"],
            "bg_spread": row["bg_spread"],
            "foreground": row["foreground"],
            "limit": row["limit"],
        })
        report["counts"][status] += 1


async def _decodes(frame, data, mime):
    """Ask Chrome to decode the bytes without opening a URL or installing a face."""
    from playwright.async_api import Error

    try:
        return await frame.evaluate("""async ([encoded, type]) => {
            const binary = atob(encoded), bytes = new Uint8Array(binary.length);
            for (let n = 0; n < binary.length; ++n) bytes[n] = binary.charCodeAt(n);
            if (type.startsWith('font/')) {
                await new FontFace('probe', bytes).load();
                return true;
            }
            const image = await createImageBitmap(new Blob([bytes], {type}));
            image.close();
            return true;
        }""", [base64.b64encode(data).decode("ascii"), mime])
    except Error:
        return False


class _AssetPlan:
    """Private, bounded observations only. Never resolve a name or turn a candidate into a grant."""

    def __init__(self, page):
        self.host = urlsplit(page).netloc
        self.candidates = {"stylesheet": {}, "font": {}, "image": {}}
        self.failed_grants = {kind: {} for kind in self.candidates}

    def missing(self, kind, url, *, granted, redirect=False):
        if kind not in self.candidates:
            return
        group = (self.failed_grants if granted else self.candidates)[kind]
        # One extra per kind detects truncation without retaining the whole request log.
        if url in group and not redirect or len(group) > _ASSET_LIMIT:
            return
        try:
            _asset_urls((url,))
        except Refused:
            return
        dest = urlsplit(url)
        host = dest.hostname.rstrip(".")
        if ("." not in host and ":" not in host) or (kind == "stylesheet" and dest.path.lower().endswith(".svg")):
            return
        if (kind == "font") != bool(_grant_font(dest, self.host)):
            return
        group[url] = redirect

    def result(self, resources):
        # A cancelled request can also have a successful copy. A new sheet can
        # reveal more dependencies, so reserve room for styles before pictures.
        styles = [url for url, redirect in self.candidates["stylesheet"].items()
                  if redirect or resources.get(("text/css", url)) is None]
        fonts = list(self.candidates["font"])
        images = list(self.candidates["image"])
        truncated = len(styles) + len(fonts) + len(images) > _ASSET_LIMIT
        if truncated:
            del styles[_ASSET_LIMIT:]
            del fonts[_ASSET_LIMIT - len(styles):]
            del images[_ASSET_LIMIT - len(styles) - len(fonts):]
        return dict(schema_version="asset-plan/1", candidates=dict(stylesheet=styles, font=fonts, image=images),
                    failed_grants={kind: list(urls) for kind, urls in self.failed_grants.items()}, truncated=truncated)


class _StaticCapture:
    """Serve one bounded, script-free source to either static inspector."""

    _GAPS = {"stylesheet": "styles", "font": "fonts", "image": "media", "media": "media"}

    def __init__(self, source, *, plan=False):
        _, self.body, self.read = source
        self.plan = _AssetPlan(source[0]) if plan else None
        self.redirects = {}
        self.sources = [self.body]
        self.resources = {}
        self.gaps = set()
        self.sent = False
        self.used = {}
        self.assets = self.read if isinstance(self.read, _AssetReader) else None
        self.pending = set()
        self.available_images, self.sized_images = set(), set()
        self.loaded, self.lost = set(), set()

    def _style_or_font(self, url, mime, limit):
        # Later themes and preference probes can start after the shared fetch deadline.
        # Reuse exactly this capture's inputs, including refusals. Never reuse across kinds.
        key = mime, url
        if key not in self.resources:
            self.resources[key] = None
            try:
                data = self.read(url, mime, limit)
            except _StyleRedirect as redirect:
                target = _style_target(url, redirect.target)
                if self.plan and (not self.assets or target not in self.assets.kinds):
                    self.plan.missing("stylesheet", target, granted=False, redirect=True)
                if (not self.assets or not self.assets.accepts(url, "stylesheet")
                        or not self.assets.accepts(target, "stylesheet")):
                    raise
                # Read one physical response, never an already followed alias or a second hop.
                if target not in self.assets.cache:
                    used = self.used.get("stylesheet", 0)
                    if used >= _LIMITS["stylesheet"][0]:
                        raise ValueError("Stylesheet request limit reached")
                    self.used["stylesheet"] = used + 1
                self.redirects[url] = target
                data = self.read(target, mime, limit)
                if _REDIRECT_REFS.search(data):
                    raise ValueError("Cannot rebase stylesheet dependencies")
            if len(data) <= limit:
                if mime == "text/css":
                    data = data.decode("utf-8")
                    self.sources.append(data)
                self.resources[key] = data
        return self.resources[key]

    def begin_visit(self):
        self.sent = False
        self.used.clear()
        self.available_images.clear()
        self.sized_images.clear()
        self.finish_visit()

    def finish_visit(self):
        while self.pending:
            self.failed(self.pending.pop())

    def finished(self, request):
        if request in self.pending:
            self.pending.remove(request)
            self.loaded.add(request.url)
            if target := self.redirects.get(request.url):
                self.loaded.add(target)
            if request.resource_type == "image" and request.url not in self.lost:
                if request.url in self.assets.images:
                    self.available_images.add(request.url)
                else:
                    self.sized_images.add(request.url)

    def asset_counts(self):
        if not self.assets:
            return None
        loaded = self.loaded - self.lost
        images = sum(self.assets.kinds[url] == "image" for url in loaded)
        painted = sum(url in self.assets.images for url in loaded)
        fonts = sum(self.assets.kinds[url] == "font" for url in loaded)
        redirects = len({target for url, target in self.redirects.items() if url in loaded and target in loaded})
        counts = dict(granted=len(self.assets.kinds), stylesheets=len(loaded) - images - fonts - redirects,
                      images=painted, sized=images - painted, failed=len(self.lost),
                      unused=len(self.assets.kinds) - len(loaded) - len(self.lost))
        if fonts:
            counts["fonts"] = fonts
        if redirects:
            counts["redirects"] = redirects
        return counts

    def asset_digest(self):
        if not self.assets:
            return None
        # Bind exact permissions, returned bytes and availability, without publishing any URL.
        rows = [(url, kind, self.assets.digests.get(url), url in self.loaded, url in self.lost)
                for url, kind in self.assets.kinds.items()]
        rows.extend((url, "redirect", target) for url, target in sorted(self.assets.redirects.items()))
        return sha256(json.dumps(rows, separators=(",", ":")).encode("ascii")).hexdigest()

    def lost_asset(self, kind, url):
        self.available_images.discard(url)
        self.sized_images.discard(url)
        for grant in (url, self.redirects[url]) if url in self.redirects else (url,):
            self.lost.add(grant)
            if self.plan:
                self.plan.missing(kind, grant, granted=True)

    # The page's own policy can stop requests before serve sees them.
    def failed(self, request):
        # A failed main navigation stops the visit. Each sampler records
        # visible subframes as missing media, not hidden frame navigations.
        if request.resource_type != "document":
            self.gaps.add(self._GAPS.get(request.resource_type, "resources"))
        if self.assets and self.assets.accepts(request.url, request.resource_type):
            self.pending.discard(request)
            self.lost_asset(request.resource_type, request.url)
        elif self.plan and request.method == "GET" and not (self.assets and request.url in self.assets.kinds):
            self.plan.missing(request.resource_type, request.url, granted=False)

    async def serve(self, route):
        request = route.request
        if not self.sent and request.resource_type == "document":
            self.sent = True
            extra = "".join(" " + origin for origin in self.assets.origins) if self.assets else ""
            fonts = "".join(" " + origin for origin in self.assets.font_origins) if self.assets else ""
            csp = ("sandbox allow-same-origin; default-src 'none'; base-uri 'none'; "
                   f"form-action 'none'; style-src 'self' 'unsafe-inline'{extra}; font-src 'self' data:{fonts}; img-src http: https:")
            await route.fulfill(body=self.body, content_type="text/html; charset=utf-8",
                                headers={"Content-Security-Policy": csp, "X-DNS-Prefetch-Control": "off"})
            return
        kind = request.resource_type
        approved = self.assets and self.assets.accepts(request.url, kind)
        if approved and kind == "image":
            count = _ASSET_LIMIT
            mime, limit = ("image/svg+xml", _SVG_LIMIT) if request.url in self.assets.svgs else ("image/", _IMAGE_LIMIT)
        else:
            count, mime, limit = _LIMITS.get(kind, (0, "", 0))
            if approved and kind == "font":
                mime = self.assets.fonts[request.url]
            elif approved:
                limit = _GRANTED_CSS_LIMIT
        if request.method == "GET" and self.used.get(kind, 0) < count:
            self.used[kind] = self.used.get(kind, 0) + 1
            if approved:
                self.pending.add(request)
            try:
                if kind != "image":
                    data = self._style_or_font(request.url, mime, limit)
                    content_type = "text/css; charset=utf-8" if kind == "stylesheet" else mime if approved else "font/woff2"
                elif mime == "image/svg+xml":
                    data = self.read(request.url, mime, limit)
                    if request.url not in self.assets.images:
                        self.gaps.add("media")  # Geometry only, not the missing paint.
                    content_type = mime
                else:
                    data = self.read(request.url, mime, limit)
                    content_type = self.assets.images[request.url]
                if (approved and data is not None and (kind == "font" or mime == "image/")
                        and request.url not in self.assets.decoded):
                    if await _decodes(request.frame, data, content_type):
                        self.assets.decoded.add(request.url)
                    else:
                        self.assets.cache[request.url] = data = None
                        if kind == "font":
                            self.resources[mime, request.url] = None
            except _READ_ERRORS:
                data = None
            if data is not None:
                # Only replay the wildcard that was required on the approved response.
                headers = {"Access-Control-Allow-Origin": "*"} if approved and kind == "font" else None
                await route.fulfill(body=data, content_type=content_type, headers=headers)
                return
        self.failed(request)
        if kind == "image":
            await route.fulfill(body=_NO_PICTURE, content_type="image/svg+xml", headers={"Access-Control-Allow-Origin": "*"})
        else:
            await route.abort()


def _text_paths(screens):
    for screen in screens:
        for run in screen["runs"]:
            yield run["id"]
        yield from screen.get("pixel_ids", ())


def _sampled_text(samples):
    """Keep each measured theme and full text-node path, before display deduplication."""
    return {(scheme, path) for scheme in ("light", "dark") for path in _text_paths(samples.get(scheme) or ())}


def _sample_counts(samples, targets, *, sampled_text=None):
    """Distinguish an unvisited theme from one that yielded no text."""
    text = {scheme: 0 for scheme in ("light", "dark") if samples.get(scheme) is not None}
    if sampled_text is None:
        for scheme in text:
            text[scheme] = len(set(_text_paths(samples[scheme])))
    else:
        for scheme, _ in sampled_text:
            text[scheme] += 1
    return {"text": text, "targets": targets}


# The static and UI-tree captures must ask the same identity question. A locator
# disambiguates peers; the witness also binds the content and intended action.
# Only digests leave the browser. Never use an editor's value as either signal.
_REPAIR_WITNESS_JS = r"""() => {
    function own(type, name) {
        const {get, value} = Object.getOwnPropertyDescriptor(type.prototype, name);
        return Function.prototype.call.bind(get || value);
    }
    const nodes = own(Node, 'childNodes'), parent = own(Node, 'parentElement'), root = own(Node, 'getRootNode');
    const tag = own(Element, 'localName'), attr = own(Element, 'getAttribute'), matches = own(Element, 'matches');
    const closest = own(Element, 'closest'), visible = own(Element, 'checkVisibility'), query = own(Element, 'querySelector');
    const visibility = {checkVisibilityCSS: true, checkOpacity: true};
    const clean = value => (value || '').replace(/\s+/g, ' ').trim();
    const editing = own(Document, 'designMode')(document) === 'on';
    const variable = 'input,textarea,select,option,output,script,style,template,noscript,[contenteditable],' +
        '[role~=textbox i],[role~=searchbox i],[role~=combobox i],[role~=spinbutton i],[role~=slider i]';
    const actions = 'a[href],area[href],button,input,select,textarea,summary,[role~=button i],[role~=link i],' +
        '[role~=tab i],[role~=menuitem i],[role~=checkbox i],[role~=switch i],[role~=radio i],[role~=slider i],' +
        '[role~=textbox i],[role~=searchbox i],[role~=combobox i],[role~=spinbutton i],[role~=treeitem i],' +
        '[role~=menuitemcheckbox i],[role~=menuitemradio i],[role~=listbox i]';
    const containers = 'main,nav,header,footer,aside,section,article,li,tr,fieldset,dialog,form,[role],[id],' +
        '[data-testid],[data-test-id],[data-id],[data-record-id],[data-action],[aria-label],[aria-labelledby],[onclick]';
    const attributes = own(Element, 'getAttributeNames');
    const action = /^(?:href|xlink:href|target|download|for|action|method|form(?:action|method|target)?|command(?:for)?|popovertarget(?:action)?|aria-(?:controls|owns|readonly)|readonly|on(?:click|submit|key\w+|pointer\w+|mouse\w+|change|input)|hx-\w+|data-(?:action|id|record-id|href|url|api|endpoint|method))$/;
    const contexts = new WeakMap(), encoder = new TextEncoder();
    async function digest(key) {
        const data = await crypto.subtle.digest('SHA-256', encoder.encode(key));
        return Array.from(new Uint8Array(data), b => b.toString(16).padStart(2, '0')).join('');
    }
    function words(el, deep) {
        if (editing || closest(el, variable)) return '';
        let text = '';
        for (const node of nodes(el)) {
            if (node.nodeType === Node.TEXT_NODE) text += node.data;
            else if (deep && node.nodeType === Node.ELEMENT_NODE && visible(node, visibility)) text += words(node, true);
        }
        return clean(text);
    }
    function labels(el) {
        const result = [attr(el, 'aria-label'), attr(el, 'alt'), attr(el, 'title')].map(clean);
        const refs = clean(attr(el, 'aria-labelledby'));
        if (refs) for (const id of refs.split(' ')) {
            const scope = root(el);
            const ref = scope instanceof Document ? Document.prototype.getElementById.call(scope, id) : scope.getElementById(id);
            if (ref) result.push(words(ref, true));
        }
        if (matches(el, 'input,select,textarea,button') && el.labels) {
            for (const label of el.labels) result.push(words(label, true));
        }
        return result.some(Boolean) ? result : null;
    }
    function semantics(el) {
        const attrs = attributes(el).filter(k => action.test(k)).sort().map(k => [k, attr(el, k)]);
        const type = matches(el, 'input,button') ? el.type : '';
        if (matches(el, 'button,input:is([type=button i],[type=submit i],[type=reset i])')) {
            // The declared command payload, not an editable field's value.
            attrs.push(['command-value', attr(el, 'value')]);
        }
        const form = matches(el, 'button,input,textarea,select') && el.form;
        if (form) attrs.push(['owner', ...['id','action','method','target','onsubmit'].map(k => attr(form, k))]);
        if (matches(el, 'a[href],area[href],form,[formaction]')) {
            const base = Document.prototype.querySelector.call(document, 'base[href],base[target]');
            if (base) attrs.push(['base', attr(base, 'href'), attr(base, 'target')]);
        }
        return [tag(el), clean(attr(el, 'role')).toLowerCase(), type, attr(el, 'id'),
                attr(el, 'name'), attr(el, 'data-testid'), attr(el, 'data-test-id'), attrs];
    }
    function context(el) {
        if (contexts.has(el)) return contexts.get(el);
        const heading = matches(el, 'section,article,li,tr,fieldset,dialog,form') &&
            query(el, ':scope > :is(h1,h2,h3,h4,h5,h6,legend,th,[role=heading])');
        const value = [semantics(el), labels(el), heading && words(heading, true),
                       matches(el, actions) ? words(el, true) : matches(el, 'li,tr,article') && words(el, false)];
        contexts.set(el, value);
        return value;
    }
    function identify(el, control) {
        if (closest(el, '[inert],[aria-hidden=true i],[aria-disabled=true i],button:disabled,select:disabled,' +
                        'input:disabled,textarea:disabled,noscript')) return;
        const owner = closest(el, actions);
        if (owner && getComputedStyle(owner).pointerEvents === 'none') return;
        const mutable = editing || !!closest(el, variable);
        if (mutable && !control) return;
        const head = semantics(el), name = labels(el);
        const text = mutable ? '' : words(el, control);
        const id = clean(head[3]), test = clean(head[5]) || clean(head[6]), field = clean(head[4]);
        const stable = id || test || field;
        const signal = id ? ['id', id] : test ? ['test', test] : field ? ['name', field] :
                       text ? ['text', text] : name && ['label', name];
        if (!signal && !control) return;
        const key = signal && JSON.stringify([...head.slice(0, 3), signal]);
        const ancestors = [];
        for (let up = parent(el); up; up = parent(up)) {
            if (matches(up, containers) || matches(up, actions)) ancestors.push(context(up));
        }
        // A single aggregate string cannot distinguish two different runs
        // split around a child. Bind each run to its own childNodes index.
        const parts = [];
        if (text) {
            const list = nodes(el);
            for (let i = 0; i < list.length; i++) {
                const n = list[i];
                if (n.nodeType === Node.TEXT_NODE && clean(n.data)) parts.push([i, clean(n.data)]);
            }
        }
        const caption = text || name ? [text, parts, name] : null;
        const core = ['DesignVerify/site/v2', head, ancestors, control, mutable, control && el.tabIndex < 0];
        const identity = JSON.stringify([core, caption]);
        // A newly labelled control may also identify its formerly unnamed
        // self, but only with an independent locator and unchanged action.
        const unnamed = control && stable && caption ? JSON.stringify([core, null]) : null;
        return {key, identity, unnamed, mutable};
    }
    return {identify, digest, visible: el => visible(el, visibility), control: el => matches(el, actions)};
}"""


async def _anchors(evaluate, sampled_text, targets, wanted):
    """Disambiguate against the whole state, even when saving only failed sites."""
    places = {path.partition(" [childNodes[")[0] for _, path in sampled_text}
    places.update(targets)
    args = json.dumps([list(places), None if wanted is None else list(wanted)])
    return await evaluate(r"""(async ([places, wanted], witness) => {
        const {identify, digest, visible, control} = witness();
        const children = Object.getOwnPropertyDescriptor(Element.prototype, 'children').get;
        const measured = new Set(places), keep = wanted && new Set(wanted);
        const counts = samplePage.countIds(Document.prototype.querySelectorAll.call(document, '[id]'));
        const unique = new Map(), anchors = {}, unnamed = {}, controls = [], mutable = [], pending = [];
        function record(el, path) {
            const active = control(el), save = !keep || keep.has(path);
            const id = Element.prototype.getAttribute.call(el, 'id');
            if (!active && !save && (!keep.size || id?.trim())) return;
            if (!measured.has(path)) {
                if (!visible(el)) return;
                const rect = Element.prototype.getBoundingClientRect.call(el);
                if (!rect.width || !rect.height) return;
            }
            const site = identify(el, active);
            if (!site) return;
            if (active) {
                site.hash = digest(site.identity);
                site.blank = !keep && site.unnamed ? digest(site.unnamed) : null;
                pending.push(Promise.all([site.hash, site.blank]).then(pair => controls.push(pair)));
            }
            if (!site.key || id?.trim() && counts.get(id) !== 1) return;
            unique.set(site.key, save && !unique.has(site.key) ? [path, site] : null);
        }
        function visit(parent, path) {
            const list = children.call(parent);
            for (let i = 0; i < list.length; i++) {
                const el = list[i], site = `${path} > :nth-child(${i + 1})`;
                record(el, site);
                visit(el, site);
            }
        }
        visit(Object.getOwnPropertyDescriptor(Document.prototype, 'documentElement').get.call(document), 'html');
        for (const pair of unique.values()) if (pair) {
            const [path, site] = pair;
            pending.push((site.hash || digest(site.identity)).then(value => anchors[path] = value));
            if (site.blank) pending.push(site.blank.then(value => unnamed[path] = value));
            if (site.mutable) mutable.push(path);
        }
        await Promise.all(pending);
        return [anchors, unnamed, controls, mutable];
    })(""" + args + ", " + _REPAIR_WITNESS_JS + ")")


def _control_digest(controls, previous=()):
    """One order-independent digest, preserving repeats without publishing passing controls.

    On replay only, project a new label back to its previously witnessed unnamed
    control. A control with an existing name has a different, nonempty witness.
    """
    tokens = sorted(blank if blank and blank in previous else token for token, blank in controls)
    return sha256("".join(tokens).encode("ascii")).hexdigest()


def _failed_places(findings, state):
    for row in findings:
        if row["status"] == "FAIL" and row.get("state", state) == state:
            for path in row.get("places") or (row["where"],):
                yield row.get("scheme", "light"), path


async def _sample_sites(evaluate, samples, report, state, *, private=None, pending_probes=False):
    """Capture identity while the measured DOM is still available, before live probes can change it."""
    full = private is not None and "anchors" in private
    wanted = None if full or pending_probes else {
        path.partition(" [childNodes[")[0] for _, path in _failed_places(report["findings"], state)
        if path.startswith("html > ")
    }
    text = _sampled_text(samples) if private is not None or pending_probes or wanted else None
    report["samples"] = {state: _sample_counts(samples, report["counts"]["targets"], sampled_text=text)}
    if private is not None:
        private["sampled_text"] = text
    if wanted is not None and not wanted and not report["counts"]["targets"]:
        return (), (), {}
    targets = {row["where"] for row in report["observations"]["targets"]}
    anchors, unnamed, controls, mutable = await _anchors(evaluate, text or (), targets, wanted)
    if controls or targets:
        report["samples"][state]["controls"] = _control_digest(controls)
    if full:
        # A measured but unclassified run (e.g. newly marked decorative)
        # cannot clear the previous direct contrast measurement.
        indirect = {
            (scheme, run["id"]) for scheme in ("light", "dark")
            for screen in samples.get(scheme) or () for run in screen["runs"] if run.get("review")
        }
        indirect.update((run["scheme"], run["id"]) for run in report["observations"].get("pixel_runs", ())
                        if not _direct_pixel(run))
        private.update(anchors=anchors, unnamed=unnamed, targets=targets, mutable=set(mutable),
                       indirect=indirect, controls=controls)
    return text, targets, anchors


def _save_anchors(report, state, sites, findings):
    """Keep only reported failures, not successful measurements or repeated live rows."""
    text, targets, anchors = sites
    if not anchors:
        return
    saved, controls = {}, set()
    for scheme, path in _failed_places(findings, state):
        base = path.partition(" [childNodes[")[0]
        if base not in anchors:
            continue
        if path in targets:
            controls.add(path)
        elif path != base and (scheme, path) not in text:
            continue
        saved[base] = anchors[base]
    sample = report["samples"][state]
    if saved:
        sample["anchors"] = saved
    if controls:
        sample["target_sites"] = sorted(controls)


# Only installed in the isolated world of a script-free preview. A guarded
# edit needs its final paint before comparing protected controls, not just
# before the screenshot. Leave keyframe animations and authored CSS alone.
_PREVIEW_TRANSITIONS = """const finishPreviewTransitions = () => {
    void document.documentElement.offsetWidth;
    for (const animation of Document.prototype.getAnimations.call(document)) {
        if (animation instanceof CSSTransition) animation.finish();
    }
};"""


async def _screenshot(send, evaluate, shots, scheme, *, full_page=False, max_shot_height=4800, shot_format="png"):
    """Keep the current paint privately, including a failed attempt at a requested theme."""
    from playwright.async_api import Error

    fmt = "webp" if shot_format == "webp" else "png"
    params = {"format": fmt, "fromSurface": True}
    if fmt == "webp":
        params["quality"] = 82
    height = 800
    if full_page:
        await evaluate("scrollTo({top: 0, behavior: 'instant'})")
        doc_h = await evaluate(
            "Math.max(document.documentElement ? document.documentElement.scrollHeight : 0, "
            "document.body ? document.body.scrollHeight : 0, 800)"
        )
        height = max(800, min(int(doc_h + 0.9999), int(max_shot_height)))
        params["captureBeyondViewport"] = True
        params["clip"] = {"x": 0, "y": 0, "width": 1280, "height": height, "scale": 1}
    try:
        data = (await send("Page.captureScreenshot", params)).get("data")
    except (Error, asyncio.TimeoutError):
        if shots is None:
            raise
        data = None
    shot = (data, [1280, height]) if data else (None, None)
    if shots is not None:
        shots[scheme] = shot
    return shot


# Exclude ordinary two- and three-letter typographic ligatures. Longer strings
# outside this narrow token grammar remain possible symbols, not proven icons.
ICON_TOKEN_LENGTH = range(4, 65)


async def _icon_ligatures(send, evaluate, world, runs, candidates, seen):
    """Ask about the sampled Text objects, not their parents or a fresh selector match."""
    from playwright.async_api import Error

    indices = [i for i in candidates if runs[i]["id"] not in seen]
    if not indices:
        return
    drawn = {}
    try:
        if not seen:
            await send("DOM.enable")
            await send("CSS.enable")
            await send("DOM.getDocument", {"depth": 0})
        seen.update(runs[i]["id"] for i in indices)
        # Keep node handles in one short-lived group. No DOM tree, text or
        # declared family needs to be serialized to identify these nodes.
        nodes = await send("Runtime.evaluate", dict(
            contextId=world, objectGroup="icons",
            expression=f"{json.dumps(indices)}.map(i => samplePage.ligatures.probes.get(i).node)"))
        try:
            props = await send("Runtime.getProperties", dict(objectId=nodes["result"]["objectId"], ownProperties=True))
            for prop in props["result"]:
                value = prop["value"]
                if value.get("subtype") != "node":
                    continue
                node = await send("DOM.requestNode", {"objectId": value["objectId"]})
                if not node["nodeId"]:
                    continue
                faces = (await send("CSS.getPlatformFontsForNode", node))["fonts"]
                if len(faces) == 1 and faces[0]["isCustomFont"] and faces[0]["glyphCount"] == 1:
                    drawn[indices[int(prop["name"])]] = faces[0]["familyName"]
        finally:
            await send("Runtime.releaseObjectGroup", {"objectGroup": "icons"})
    except Error:
        # A detached node or unavailable protocol method cannot settle a symbol.
        return
    if drawn:
        facts = await evaluate(f"Object.entries({json.dumps(drawn)}).map(([i, family]) => "
                               "[+i, samplePage.ligatures.probes.get(+i).read(family)])")
        for i, fact in facts:
            if fact:
                runs[i]["icon_beside_text"] = fact.pop("beside")
                runs[i]["icon_ligature"] = dict(glyphs=1, custom=True, **fact)


async def _observe(
    context,
    source,
    bounds,
    *,
    decompose,
    looks,
    pixels=False,
    ax=False,
    screenshot=False,
    visuals=None,
    force_dark=False,
    full_page=False,
    max_shot_height=4800,
    shot_format="png",
    inject_css=None,
    inject_js_patch=None,
    inject_steps=None,
    keyboard=False,
    inject_result=None,
    asset_plan=None,
):
    """Observe and judge a static page, including any looks the design claims."""
    url, body, _ = source
    steps = tuple(inject_steps) if inject_steps else ((inject_js_patch, inject_css),)
    world = None
    capture = _StaticCapture(source, plan=asset_plan is not None)
    await context.route("**/*", capture.serve)
    page = await context.new_page()
    page.on("requestfailed", capture.failed)
    if capture.assets:
        page.on("requestfinished", capture.finished)
    send = (await context.new_cdp_session(page)).send

    # No step has a time limit of its own. inspect_page stops the whole check.
    async def evaluate(expression):
        result = await send("Runtime.evaluate", dict(expression=expression, contextId=world, returnByValue=True))
        if "exceptionDetails" in result:
            raise ValueError("DesignVerify could not read this page, so nothing was measured. "
                             "The fault is in DesignVerify, not in the page.")
        return result["result"].get("value")

    async def evaluate_await(expression):
        result = await send("Runtime.evaluate", dict(expression=expression, contextId=world, returnByValue=True, awaitPromise=True))
        if "exceptionDetails" in result:
            raise ValueError("DesignVerify could not read this page, so nothing was measured. "
                             "The fault is in DesignVerify, not in the page.")
        return result["result"].get("value")

    async def sample(**options):
        if options.get("pixels"):
            if capture.available_images:
                options["availableImages"] = sorted(capture.available_images)
            if capture.sized_images:
                options["sizedImages"] = sorted(capture.sized_images)
        return await evaluate(f"samplePage(globalThis, {json.dumps(options)})")

    # Only wait for an opening fade, never past a concurrent exit. The browser
    # must finish it itself; retain the actual animation, not a guessed final style.
    entrances = r"""(async () => {
        delete samplePage.entrances;
        const active = Document.prototype.getAnimations.call(document);
        if (!active.length) return;
        const budget = 2000;
        const fields = new Set(['offset', 'computedOffset', 'easing', 'composite', 'opacity', 'translate', 'transform']);
        for (const a of active) {
            if (!(a instanceof CSSAnimation) || !(a.timeline instanceof DocumentTimeline) ||
                a.playState !== 'running' || a.playbackRate !== 1 || a.effect.pseudoElement || a.effect.composite !== 'replace') return;
            const t = a.effect.getComputedTiming();
            if (t.iterations !== 1 || t.direction !== 'normal' || t.delay < 0 || !t.duration || t.endTime >= budget) return;
            const frames = a.effect.getKeyframes();
            if (frames.length !== 2 || frames[0].computedOffset !== 0 || frames[0].opacity !== '0' ||
                frames[1].computedOffset !== 1 || frames[1].opacity !== '1') return;
            for (const frame of frames) {
                if (Object.keys(frame).some(key => !fields.has(key)) || !['auto', 'replace'].includes(frame.composite) ||
                    frame.transform && !/^(?:none|translate(?:[XYZ]|3d)?\([^()]+\))$/.test(frame.transform)) return;
            }
            const el = a.effect.target;
            if (getComputedStyle(el).animationName !== a.animationName ||
                !Element.prototype.checkVisibility.call(el, {checkVisibilityCSS:true, contentVisibilityAuto:true})) return;
        }
        const finished = async () => {
            const results = await Promise.allSettled(active.map(a => a.finished));
            if (results.some(result => result.status !== 'fulfilled')) return false;
            await new Promise(requestAnimationFrame);
            return true;
        };
        let timer;
        const painted = await Promise.race([finished(), new Promise(done => { timer = setTimeout(done, budget); })]);
        clearTimeout(timer);
        if (painted) {
            samplePage.entrances = new WeakMap();
            for (const a of active) samplePage.entrances.set(a.effect.target, a);
        }
    })()"""

    # Fonts start loading only once layout needs them.
    async def settle(*, opening=False):
        # On a busy computer a font can take a while. One that can't be had fails at once.
        deadline = monotonic() + 20
        if capture.assets and any(kind != "stylesheet" for kind in capture.assets.kinds.values()):
            # Crossing a lazy-load threshold can schedule a request only on the next layout.
            layout = "new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
        else:
            layout = "scrollY"
        await evaluate_await(f"{entrances}.then(() => {layout})" if opening else layout)
        fonts = "Object.getOwnPropertyDescriptor(Document.prototype, 'fonts').get.call(document).status"
        while (capture.pending or await evaluate(fonts) != "loaded") and monotonic() < deadline:
            await asyncio.sleep(0.05)
        if capture.available_images:
            # Wait for the selected visible IMG, not just the network event. Never assign a URL.
            urls = sorted(capture.available_images)
            failed = await evaluate_await("""(async urls => {
                const current = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'currentSrc').get;
                const images = Document.prototype.querySelectorAll.call(document, 'img');
                const waiting = [], failed = new Set();
                for (const image of images) {
                    const index = urls.indexOf(current.call(image));
                    if (index < 0) continue;
                    const box = Element.prototype.getBoundingClientRect.call(image);
                    if (box.bottom >= 0 && box.top < innerHeight)
                        waiting.push(HTMLImageElement.prototype.decode.call(image).catch(() => failed.add(index)));
                }
                await Promise.all(waiting);
                return [...failed];
            })(""" + json.dumps(urls) + ")")
            for index in failed:
                capture.gaps.add("media")
                capture.lost_asset("image", urls[index])

    async def look():
        """Read the whole page as it opens. Call it before anything scrolls."""
        facts = await evaluate("sampleLook(globalThis)")
        return facts | dict(unstyled="styles" in capture.gaps, unscripted=facts["scripts"] > 0)

    async def judge(facts, **options):
        options = json.dumps(options | dict(limits=policy.LIMITS))
        return await evaluate(f"judgeLook({json.dumps(facts)}, {options})")

    # The paths refer to the DOM immediately before the last reviewed step.
    # Keep the nodes in the isolated world; return only verified paths.
    pictures = inject_result.get("review_pictures") if inject_result is not None else None

    async def apply_patches():
        if not (inject_steps or inject_js_patch or inject_css):
            return
        await evaluate(_PREVIEW_TRANSITIONS)
        for index, (js_step, css_step) in enumerate(steps):
            if js_step:
                if pictures and index == len(steps) - 1:
                    await evaluate(f"const reviewedPictures = {json.dumps(pictures)}.map(p => document.querySelector(p))")
                result = await evaluate(js_step)
                if inject_result is not None:
                    # Every visit must replay every accepted step successfully.
                    for flag in ("protected", "stale", "lost", "collision"):
                        if result.get(flag):
                            inject_result[flag] = True
                    # Compare only the last step with its immediately preceding DOM.
                    if index == len(steps) - 1:
                        for key in ("moved", "matched", "unchanged"):
                            if key in result and inject_result.setdefault(key, result[key]) != result[key]:
                                # No single mapping can identify this edit across visits.
                                inject_result["lost"] = True
            if css_step:
                css_literal = json.dumps(css_step)
                await evaluate(
                    "(() => { const s = document.createElement('style');"
                    " s.setAttribute('data-dv-autofix', '1');"
                    f" s.textContent = {css_literal};"
                    " (document.head || document.documentElement).appendChild(s); })()"
                )
            # Guarded steps settle inside the guard; direct patches have no guard.
            if css_step or not inject_steps:
                await evaluate("finishPreviewTransitions()")

    async def visit():
        nonlocal world
        capture.begin_visit()
        await page.goto(url, timeout=0)
        frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
        world = (await send("Page.createIsolatedWorld", {"frameId": frame}))["executionContextId"]
        await evaluate("\n".join(Path(__file__).with_name(name).read_text(encoding="utf-8") for name in _SCRIPTS) +
                       f"\nsamplePage.ligatures = {{min:{ICON_TOKEN_LENGTH.start}, max:{ICON_TOKEN_LENGTH.stop - 1}, probes:new Map()}};")
        await apply_patches()
        await settle(opening=True)
        if pictures:
            moved = inject_result.get("moved", {})
            paths = [moved.get(p, p) for p in pictures] if moved else pictures
            # An empty alt marks decoration but cannot name a link. A hidden
            # image or an overridden name isn't evidence of a child alternative.
            observed = await evaluate(r"""(paths => {
                const shown = el => el.checkVisibility({checkVisibilityCSS:true, checkOpacity:true}) &&
                    !el.closest('[aria-hidden=true i],[inert],noscript');
                return paths.filter((path, i) => {
                    const el = reviewedPictures[i];
                    if (!el || el !== document.querySelector(path) || !shown(el)) return false;
                    if (el.matches('img')) return el.hasAttribute('alt');
                    if (!el.matches('a[href]:not([aria-labelledby],[aria-labeledby])')) return false;
                    for (const img of el.querySelectorAll('img[alt]')) {
                        if (img.getAttribute('alt').trim() && shown(img) &&
                            img.closest('a[href],button,[aria-labelledby],[aria-labeledby],[aria-label],[role]') === el)
                            return true;
                    }
                    return false;
                });
            })(""" + json.dumps(paths) + ")")
            if "alternatives" in inject_result:
                inject_result["alternatives"].intersection_update(observed)
            else:
                inject_result["alternatives"] = set(observed)

    async def screens(scheme="light", **options):
        found, late, pixel_runs = [], ["document", "fonts"], []
        seen_icons = set()
        while True:
            shot = await sample(floor=bounds["target_px"], pixels=pixels, **options)
            # Measuring can lay out more text, whose font only starts to load then. Look again, unless one can't be had at all.
            if late in shot["missing"] and not any(late in screen["missing"] for screen in found):
                await settle()
                shot = await sample(floor=bounds["target_px"], pixels=pixels, **options)
            candidates = shot.pop("icon_candidates", None)
            if candidates and "styles" not in capture.gaps and ["document", "styles"] not in shot["missing"]:
                await _icon_ligatures(send, evaluate, world, shot["runs"], candidates, seen_icons)
            if pixels:
                pixel_runs.extend(await capture_pixel_runs(send, evaluate_await, shot, scheme, bounds, "styles" in capture.gaps))
            found.append(shot)
            if not await sample(advance=True):
                break
            if len(found) == _SCREENS:
                found[-1]["missing"].append(["document", "length"])
                break
            await settle()
        return found, pixel_runs

    shots = None
    if visuals is not None:
        visuals["initial"] = shots = {}

    async def photograph(scheme):
        return await _screenshot(send, evaluate, shots, scheme, full_page=full_page,
                                 max_shot_height=max_shot_height, shot_format=shot_format)

    await visit()
    day, night, asked = await look(), None, {}
    screenshot_b64 = screenshot_size = None
    screenshot_mime = "image/webp" if shot_format == "webp" else "image/png"
    if screenshot or shots is not None:
        screenshot_b64, screenshot_size = await photograph("light")
    ax_data = await axcheck.inspect_ax_tree(send) if ax else None
    blueprint = await evaluate("extractBlueprint(globalThis)") if decompose else None
    light, pixel_runs = await screens("light")
    dark = None
    await evaluate("scrollTo({top: 0, behavior: 'instant'})")
    spacing = await sample(spacing=True)
    zoom = await sample(zoom=True)
    await page.set_viewport_size({"width": 320, "height": 800})
    await settle(opening=True)
    reflow = await sample(reflow=True)
    await page.set_viewport_size({"width": 568, "height": 320})
    await settle(opening=True)
    orientation = await sample(reflow=True)
    # Reload rather than switch in place: a colour transition would be sampled midway.
    await page.set_viewport_size({"width": 1280, "height": 800})
    keyboard_findings = []
    if keyboard:
        await evaluate("scrollTo({top: 0, behavior: 'instant'})")
        await settle(opening=True)
        keyboard_findings = await live_probes._probe_keyboard(page, send, evaluate_await)
        await evaluate("document.activeElement && document.activeElement !== document.body && document.activeElement.blur()")
    for name, feature, value in _REQUESTS if "glass" in looks and day["layers"] else ():
        solid = day
        if any(feature in text for text in capture.sources):
            await send("Emulation.setEmulatedMedia", dict(features=[dict(name=feature, value=value)]))
            await visit()
            solid = await look()
            await send("Emulation.setEmulatedMedia", dict(features=[]))
        asked[name] = dict(layers=solid["layers"])
    # A proposal can introduce dark CSS. Compare it with a measured dark baseline.
    has_dark = force_dark or any(_DARK.search(text) for text in capture.sources)
    if not has_dark and (inject_steps or inject_js_patch or inject_css):
        # Guarded proposals install CSS inside a script. Check the parsed styles,
        # not the script's other data, on both the first attempt and replay.
        has_dark = await evaluate(f"""(() => {{
            for (const style of document.querySelectorAll('style[data-dv-autofix]'))
                for (const rule of style.sheet?.cssRules || [])
                    if (/{_DARK.pattern}/i.test(rule.cssText)) return true;
            return false;
        }})()""")
    if has_dark:
        await page.emulate_media(color_scheme="dark")
        await visit()
        night = await look()
        if shots is not None:
            await photograph("dark")
        dark, dark_pixels = await screens("dark", captions=False)
        pixel_runs.extend(dark_pixels)
    capture.finish_visit()
    # judgePage and _recheck use the light screens for shared caveats. A
    # missing import or late stylesheet also affects pixel and look claims.
    unstyled = "styles" in capture.gaps or any(
        code == "styles" for screens in (light, dark or ()) for shot in screens for _, code in shot["missing"]
    )
    if unstyled:
        day["unstyled"] = True
        if night:
            night["unstyled"] = True
        for run in pixel_runs:
            run["unstyled"] = True
    incomplete = not capture.gaps.isdisjoint(("resources", "media", "fonts"))
    # The sampler can't see into a closed shadow root, or even tell that there is one.
    shadow = re.search(r"\bshadowrootmode\b", body, re.I)
    light[0]["missing"] += [["document", code] for code, lost in (
        ("styles", unstyled), ("resources", incomplete), ("shadow", shadow)) if lost]
    # A page that can turn dark is judged as dark only then.
    faces = [(day, await judge(day, claims=[name for name in looks if name != "dark" or not night], asked=asked))]
    if night:
        faces.append((night, await judge(night, claims=looks)))
    has = await evaluate(f"pageLooks({', '.join(json.dumps(judged) for _, judged in faces)})")
    samples = dict(light=light, dark=dark, reflow=reflow, orientation=orientation, spacing=spacing, zoom=zoom, whole=bool(_WHOLE.search(body)))
    report = await evaluate(f"judgePage({json.dumps(samples)}, {json.dumps(bounds)})")
    places = sorted({place for found in (report, *(judged for _, judged in faces)) for row in found["findings"]
                     for place in row.get("places") or [row["where"]]}
                    | {place for row in keyboard_findings for place in row.get("places") or [row["where"]]}
                    | {row["id"] for row in pixel_runs})
    report["names"] = dict(zip(places, await sample(names=places)))
    symbols = inject_result.get("symbol_ink") if inject_result is not None else None
    _recheck(samples, report, bounds, symbol_ink=symbols,
             identical_dark=inject_result.get("identical_dark") if inject_result is not None else None)
    if symbols:
        # A flat pair alone cannot settle another reading over a different backing.
        symbols.difference_update((r["scheme"], r["id"]) for r in pixel_runs)
    if inject_result is not None:
        # The report groups overlaps by involved controls. Preserve the actual
        # pairs privately for preview comparisons, even if the totals tie.
        inject_result["overlap_pairs"] = {
            tuple(sorted(pair)) for shot in samples["light"] for pair in shot.get("overlaps", ())
        }
    merge_pixel_runs(report, pixel_runs, bounds)
    if keyboard:
        report["findings"] = [
            f for f in report["findings"]
            if not (f.get("rule") == "state-focus-visible" and f.get("observed") == "keyboard interaction not exercised")
        ]
        report["findings"].extend(keyboard_findings)
        tally = Counter(f.get("status") for f in report["findings"])
        report["counts"]["FAIL"] = tally["FAIL"]
        report["counts"]["REVIEW"] = tally["REVIEW"]
        report["counts"]["UNKNOWN"] = tally["UNKNOWN"]
        report["counts"]["complete"] = (
            report["counts"]["text_unmeasured"] == 0
            and report["counts"]["targets_unmeasured"] == 0
            and report["counts"]["UNKNOWN"] == 0
        )
    if ax_data is not None:
        axcheck.merge_ax_findings(report, ax_data)
    if not all(lookcheck.agrees(*face) for face in faces):
        raise ValueError(_DISAGREE)
    _hold_to_claims(report, faces, looks)
    sites = await _sample_sites(evaluate_await, samples, report, "initial", private=inject_result)
    _save_anchors(report, "initial", sites, report["findings"])
    if capture.assets:
        report.update(asset_counts=capture.asset_counts(), asset_digest=capture.asset_digest())
    if asset_plan is not None:
        asset_plan.update(capture.plan.result(capture.resources))
    return report, blueprint, has, dark is not None, ax_data, screenshot_b64, screenshot_size, screenshot_mime


def _recheck(samples, report, bounds, *, identical_dark=None, symbol_ink=None):
    """Judge the recorded samples again with exact arithmetic. Stop if findings.js gave any other answer."""
    ratios, expected, measured = {}, set(), {}
    gaps = {code for screen in samples["light"] for _, code in screen["missing"]}

    def text(_, run, floor, ratio):
        ratios[scheme, run["id"]] = ratio
        if (symbol_ink is not None and run.get("review") == "symbol" and "styles" not in gaps
                and ratio >= max(bounds["text_ratio"], bounds["ui_ratio"])):
            symbol_ink.add((scheme, run["id"]))
        if ratio < floor:
            expected.add(("color-contrast", run["id"], scheme, "REVIEW" if run.get("review") or "styles" in gaps else "FAIL"))

    def criteria(run):
        floor = pixelcheck.contrast_floor(run["text_px"], run["weight"], bounds)
        role = None if "styles" in gaps else (run.get("review"), run.get("icon_ligature"), run.get("icon_beside_text"))
        return run["foreground"], run["background"], floor, role

    for scheme in ("light", "dark"):
        runs = {}
        for screen in samples[scheme] or ():
            for run in screen["runs"]:
                runs.setdefault(run["id"], run)
        measure.validate_layout({"items": [run for where, run in runs.items()
                                           if where not in measured or criteria(run) != criteria(measured[where])]},
                                inspect_item=text)
        measured = runs
    targets = {}
    for screen in samples["light"]:
        for target in screen["targets"]:
            if not targets.get(target["where"], {}).get("hit"):
                targets[target["where"]] = target
    for where, target in targets.items():
        if target.get("picture") or "w" not in target:
            continue
        excused = target.get("sentence") or target.get("square") or "styles" in gaps
        if min(target["w"], target["h"]) < bounds["target_px"] and not excused:
            expected.add(("state-target-size", where, None, "REVIEW"))
        if "label_bounds" in target and not gaps & {"styles", "fonts"} and measure.label_alignment(target)["status"] == "review":
            expected.add(("type-optical-centre", where, None, "REVIEW"))
    whole, document = samples.get("whole", True), {}
    if whole:
        page = samples["light"][0]["page"]
        published = report["observations"].get("page", {})
        if any(key not in published or published[key] is not page[key] for key in ("language", "title", "zoom_locked")):
            raise ValueError(_DISAGREE)
        # Absence in static HTML is observed even when the scripted result is unknown.
        pending = [code for code in ("scripts", "unsettled") if code in gaps]
        status = "REVIEW" if page["live"] and pending else "FAIL"
        if not page["language"]:
            if page["lang_given"]:
                document["html-lang-valid"] = ("type-language", "html", "FAIL")
            else:
                document["html-has-lang"] = ("type-language", "html", status)
        if not page["title"]:
            document["document-title"] = ("state-orientation", "document", status)
        if page["zoom_locked"] is not False:
            document["meta-viewport"] = ("type-user-scaling", "document", "UNKNOWN" if page["zoom_locked"] is None else "FAIL")
    elif "page" in report["observations"]:
        raise ValueError(_DISAGREE)
    # Of what the markup shows, only this is a sum.
    links = defaultdict(list)
    for fault in samples["light"][0].get("markup", ()):
        if fault["code"] == "link-in-text-block" and policy.contrast(fault["foreground"], *fault["background"]) < bounds["ui_ratio"]:
            links[(fault["foreground"], *fault["background"])].append(fault["where"])
    expected.update(("color-not-alone", places[0], None, "REVIEW" if "styles" in gaps else "FAIL") for places in links.values())

    given = set()
    for row in report["findings"]:
        audit = row.get("audit")
        if audit in ("html-has-lang", "html-lang-valid", "document-title", "meta-viewport"):
            status = row["status"]
            if (document.pop(audit, None) != (row["rule"], row["where"], status)
                    or row.get("unless") != (pending if status == "REVIEW" else None)
                    or row.get("reason") != ("viewport" if status == "UNKNOWN" else None)):
                raise ValueError(_DISAGREE)
        elif (row["status"] == "FAIL" and "audit" not in row or "ratio" in row
              or "offset_px" in row or "w" in row and "count" not in row):
            given.add((row["rule"], row["where"], row.get("scheme"), row["status"]))
    shown = {(row["scheme"], row["where"]): row["ratio"] for row in report["observations"]["text_runs"]}
    named = {row["rule"] for row in report["findings"]}
    if document or given != expected or not named <= RULES or shown.keys() != ratios.keys() or not all(
            isclose(ratio, ratios[key], rel_tol=1e-9) for key, ratio in shown.items()):
        raise ValueError(_DISAGREE)

    if identical_dark is not None:
        # measured still holds the raw *dark* flat runs. Only identical
        # criteria let judgeText and the independent check share a ratio.
        identical_dark.update(where for where in measured if ("dark", where) not in ratios)
        if symbol_ink:
            symbol_ink.update(("dark", where) for where in identical_dark if ("light", where) in symbol_ink)
    if whole:
        obs = report["observations"]
        if not gaps & {"styles", "fonts"} and any(screen["runs"] or screen.get("pixel_ids") for screen in samples["light"]):
            obs["layout"] = {
                mode: {"clipped": len(trial["cut"]), **({"overflow_px": trial["overflow"]} if "overflow" in trial else {})}
                for mode in ("reflow", "zoom", "spacing", "orientation") if (trial := samples.get(mode))
            }


def _hold_to_claims(report, faces, claimed):
    """Add what breaks the rules of the looks that the design claims. In a dark scheme, add only what is new."""
    def key(row):
        return row["rule"], row["where"], row["status"], row.get("ratio")

    known, tried = set(), Counter()
    for scheme, (_, judged) in zip(("light", "dark"), faces):
        new = [row for row in judged["findings"] if row["look"] in claimed and key(row) not in known]
        known.update(map(key, new))
        for row in new:
            if scheme == "dark":
                row |= dict(scheme=scheme, observed=f"dark scheme: {row['observed']}")
            report["findings"].append(row)
            report["counts"][row["status"]] += 1
            if row["status"] == "UNKNOWN":
                report["counts"]["complete"] = False
        for row in judged["looks"]:
            if row["claimed"]:
                tried.update(row["tried"])
    # Silence about a rule says something only if there was anything to try it on.
    report["counts"]["looks"] = {rid: count for rid, count in tried.items() if count}


async def _inspect(
    browser,
    source,
    bounds,
    *,
    touch=False,
    decompose=False,
    looks=(),
    pixels=False,
    ax=False,
    screenshot=False,
    visuals=None,
    force_dark=False,
    full_page=False,
    max_shot_height=4800,
    shot_format="png",
    inject_css=None,
    inject_js_patch=None,
    inject_steps=None,
    keyboard=False,
    inject_result=None,
    asset_plan=None,
):
    context = await browser.new_context(offline=True, java_script_enabled=False, service_workers="block",
                                        accept_downloads=False, has_touch=touch, color_scheme="light",
                                        viewport={"width": 1280, "height": 800})
    try:
        observed = await _observe(
            context, source, bounds, decompose=decompose, looks=looks, pixels=pixels, ax=ax, screenshot=screenshot,
            visuals=visuals, force_dark=force_dark, full_page=full_page, max_shot_height=max_shot_height,
            shot_format=shot_format,
            inject_css=inject_css, inject_js_patch=inject_js_patch,
            inject_steps=inject_steps, keyboard=keyboard, inject_result=inject_result, asset_plan=asset_plan,
        )
    finally:
        await context.close()
    report, blueprint, has, had_dark, ax_data, screenshot_b64, screenshot_size, screenshot_mime = observed
    intent.annotate(report["findings"])
    omitted = " or pictures"
    pixel_note = ""
    if pixels:
        pixel_note = " Composited pixel contrast was sampled where possible over gradients and effects."
        if assets := report.get("asset_counts"):
            omitted = ""
            pixel_note += (f" Of {assets['granted']} explicitly allowed assets, {assets['stylesheets']} stylesheets and "
                           f"{assets['images']} pictures loaded; ")
            if "redirects" in assets:
                pixel_note += f"{assets['redirects']} stylesheet redirect destinations supplied CSS; "
            if "fonts" in assets:
                pixel_note += f"{assets['fonts']} font files decoded; "
            pixel_note += (f"{assets['sized']} SVGs supplied size only, {assets['failed']} failed and "
                           f"{assets['unused']} were unused. Other pictures were omitted.")
        else:
            pixel_note += " Images were not loaded."
    ax_note = ""
    if ax:
        ax_note = (" CDP accessibility tree was inspected." if axcheck.tree_available(ax_data)
                   else " CDP accessibility tree was unavailable or incomplete.")
    action_note = (
        "Keyboard Tab/Shift+Tab focus visibility and order were exercised."
        if keyboard
        else "Nothing was clicked or typed."
    )
    scope = (f"The page without its scripts{omitted}, in Chrome at 1280 × 800 ({'light and dark' if had_dark else 'light'}, up to "
             f"{_SCREENS} screens), at increased text spacing, at 200% font size and at 320 × 800. Text on flat colours, "
             f"control boxes ({'touch' if touch else 'pointer'}, {bounds['target_px']} CSS px), button captions, ARIA names, "
             "autofill hints, clickable non-controls, fixed or sticky overlay occlusion, forced-colours control boundaries, "
             "media aspect ratios, overlapping controls, greyscale value hierarchy, dark-theme halation, "
             "keyboard scrollability, dead javascript: links, silent truncation, reading order, line height, measure, "
             "numeric table alignment, modal overscroll containment, "
             f"faults in the markup, language, title, phone viewport, overflow and looks.{pixel_note}{ax_note} "
             f"{action_note} Not compliance or release approval.")
    out = dict(scope=scope, looks=has, **report) | (dict(blueprint=blueprint) if decompose else {})
    if screenshot and screenshot_b64:
        out["_screenshot"] = screenshot_b64
        out["_screenshot_size"] = screenshot_size
        out["_screenshot_mime"] = screenshot_mime
    return out


async def _visit(target, root, bounds, touch, decompose, looks, pixels=False, ax=False, screenshot=False,
                 full_page=False, max_shot_height=4800, shot_format="png", assets=(), asset_plan=None):
    from playwright.async_api import Error, async_playwright

    deadline = monotonic() + _REMOTE_SECONDS
    source = _source(target, root)
    if assets:
        source = _with_assets(source, assets, read=_asset_reader(deadline, source))
    playwright = await async_playwright().start()
    try:
        try:
            browser = await chrome.launch(playwright)
        except Error:
            raise ValueError("Google Chrome didn't start, so nothing was measured. Check that it is installed and opens.") from None
        return await _inspect(browser, source, bounds, touch=touch, decompose=decompose, looks=looks,
                              pixels=pixels, ax=ax, screenshot=screenshot, asset_plan=asset_plan,
                              full_page=full_page, max_shot_height=max_shot_height, shot_format=shot_format)
    finally:
        # This closes Chrome and waits until it has ended. On Windows that can take minutes, and `end` is quicker.
        if os.name != "nt":
            await playwright.stop()


def _answer(run, stack):
    from playwright.async_api import Error

    try:
        stack.enter_context(chrome.wait_for_turn())
        return dict(report=run())
    except ValueError as error:
        return dict(error=str(error))
    except (Error, OSError):
        return dict(error="Chrome stopped before it had finished, so nothing was measured. Try again. If it stops every time, "
                          "update Chrome or check a smaller part of the page.")


def _work():
    """Check one page for inspect_page, in a process that takes Chrome with it when it ends."""
    end = chrome.tie_children()
    # Chrome keeps its throwaway profile here.
    folder = mkdtemp(prefix="designverify-")
    os.environ.update(TEMP=folder, TMP=folder, TMPDIR=folder)
    loop = asyncio.new_event_loop()
    request = json.loads(sys.stdin.readline())
    visit = loop.create_task(_visit(**request))

    def leave():
        # The caller closes this once it has its answer or has waited long enough. If it is killed, the system does.
        sys.stdin.read()
        if os.name == "nt":
            end()
        else:
            # Stopped early, the visit still closes Chrome, which would otherwise go on writing to its profile.
            # Playwright kills a Chrome that hasn't closed after 30 seconds.
            loop.call_soon_threadsafe(visit.cancel)
            main_thread().join(40)
        rmtree(folder, ignore_errors=True)
        os._exit(0)

    cleanup = Thread(target=leave)
    cleanup.start()
    with ExitStack() as stack:
        try:
            reply = _answer(lambda: loop.run_until_complete(visit), stack)
            if "asset_plan" in request and "report" in reply:
                reply["asset_plan"] = request["asset_plan"]
            print(json.dumps(reply), flush=True)
        finally:
            # Something unexpected leaves no answer. Don't let the caller wait for one.
            os.close(1)
            if os.name == "nt":
                # Keep the owning thread and its place until leave() has ended Chrome.
                cleanup.join()


def inspect_page(target, profile, *, touch=False, decompose=False, root=None, looks=(), pixels=False, ax=False,
                 screenshot=False, full_page=False, max_shot_height=4800, shot_format="png", assets=(), _asset_plan=None):
    request = dict(target=os.fspath(target), root=root and os.fspath(root), touch=touch, decompose=decompose,
                   looks=list(looks), pixels=bool(pixels), ax=bool(ax), screenshot=bool(screenshot),
                   full_page=bool(full_page), max_shot_height=int(max_shot_height), shot_format=str(shot_format),
                   bounds=limits(profile["targets"], touch=touch))
    if assets or _asset_plan is not None:
        if not pixels or decompose or root is not None or not request["target"].lower().startswith("https://"):
            option = "--asset-plan" if _asset_plan is not None else "--asset"
            raise Refused(f"{option} requires a static check of a public HTTPS page with --pixels and without --root.")
        if assets:
            request["assets"] = _asset_urls(assets)
        if _asset_plan is not None:
            request["asset_plan"] = {}
    try:
        if version("playwright") != "1.56.0":
            raise ValueError("Page checks require Playwright 1.56.0.")
    except PackageNotFoundError:
        raise ValueError("Page checks require Playwright 1.56.0 and Google Chrome.") from None
    worker = subprocess.Popen([sys.executable, *(["-B"] if sys.dont_write_bytecode else []), __file__],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    answer = Future()

    def listen():
        with worker.stdout as lines:
            answer.set_result(lines.readline())
        worker.wait()

    listener = Thread(target=listen, daemon=True)
    listener.start()
    try:
        worker.stdin.write(json.dumps(request).encode() + b"\n")
        worker.stdin.flush()
        reply = json.loads(answer.result(timeout=_SECONDS) or '{"error": "The page check stopped without an answer."}')
    except FutureTimeout:
        raise ValueError(f"Chrome was still working on this page after {_SECONDS} seconds, so it was stopped and nothing was "
                         "measured. If the computer is busy, close other programs and try again. If not, the page is too "
                         "heavy: check a part of it.") from None
    finally:
        # This tells the worker to end Chrome. It finishes by itself, so don't hold up the answer for long.
        worker.stdin.close()
        listener.join(10)
    if "error" in reply:
        raise ValueError(reply["error"])
    if _asset_plan is not None:
        _asset_plan.update(reply["asset_plan"])
    return reply["report"]


if __name__ == "__main__":
    _work()
