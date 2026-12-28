"""Turn constrained observations and new copy into a static design proposal."""
from collections import Counter, defaultdict
from html import escape
from ipaddress import ip_address
from math import ceil, sqrt
from pathlib import Path
import re
from statistics import median
from unicodedata import category
from urllib.parse import unquote, urlsplit

import primitives
import policy
import presets


_FILE_LIMIT = 1024 * 1024
_OMISSIONS = ("media", "fields", "unsupported paint", "limit", "offscreen", "unsupported structure")
_HEADINGS = ("h1", "h2", "h3")
_LINKS = ("link", "action")
_FONTS = {"sans": "system-ui, sans-serif", "serif": "ui-serif, serif", "mono": "ui-monospace, monospace"}
_STYLE = {"paper", "ink", "font", "size", "weight", "leading", "align", "padding", "gap", "radius"}


def load(path: Path) -> dict:
    """Read bounded UTF-8 JSON. The CLI checks local paths; render checks the editable data."""
    try:
        with path.open("rb") as stream:
            data = stream.read(_FILE_LIMIT + 1)
    except (OSError, ValueError):
        raise ValueError("Could not read the local blueprint.") from None
    if len(data) > _FILE_LIMIT:
        raise ValueError("Blueprint exceeds 1 MiB.")
    try:
        pattern = primitives.parse_json(data)
    except ValueError:
        # JSON diagnostics can quote private field names or values.
        raise ValueError("Expected UTF-8 JSON with unique keys and finite, representable numbers.") from None
    if type(pattern) is not dict:
        raise ValueError("Expected a blueprint object.")
    return pattern


def _record(obj, fields, where):
    if type(obj) is not dict or obj.keys() != fields:
        raise ValueError(f"Missing or unexpected fields in {where}.")


def _number(value, low=0, high=10_000_000):
    return type(value) in (float, int) and low <= value <= high


def _styles(styles):
    if type(styles) is not list or not 1 <= len(styles) <= 128:
        raise ValueError("Expected 1 to 128 distinct styles.")
    seen = set()
    for i, s in enumerate(styles):
        _record(s, _STYLE, f"style {i}")
        if not (all(c is None or policy.colour(c) for c in (s["paper"], s["ink"]))
                and type(s["font"]) is str and s["font"] in _FONTS
                and _number(s["size"], 0, 4096) and s["size"] > 0 and _number(s["weight"], 1, 1000)
                and (s["leading"] is None or _number(s["leading"], 0, 256))
                and s["align"] in ("start", "center", "end")
                and type(s["padding"]) is list and len(s["padding"]) == 4 and all(map(_number, s["padding"]))
                and _number(s["gap"]) and _number(s["radius"])):
            raise ValueError(f"Invalid colour, typography or spacing in style {i}.")
        key = ((s["paper"] or "").lower(), (s["ink"] or "").lower(), s["font"], s["size"], s["weight"],
               s["leading"], s["align"], tuple(s["padding"]), s["gap"], s["radius"])
        if key in seen:
            raise ValueError(f"Duplicate style {i}; reference the existing style instead.")
        seen.add(key)


def _plain(value, limit):
    return (type(value) is str and 0 < len(value) <= limit
            and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\ud800-\udfff]", value)
            and any(category(c)[0] in "LNPS" for c in value))


def _public_https(value):
    # Check destination syntax only. Never look up a host or fetch anything.
    if (not re.fullmatch(r"[a-zA-Z0-9._~:/?#\[\]@!$&'()*+,;=%-]+", value)
            or re.search(r"%(?![0-9a-fA-F]{2})", value)):
        return False
    try:
        url = urlsplit(value)
        host, port = url.hostname or "", url.port
        decoded = unquote(value, errors="strict")
    except ValueError:
        return False
    authority = f"[{host}]" if ":" in host else host
    if port:
        authority += f":{port}"
    if (url.scheme != "https" or url.netloc.lower() != authority or "%" in host
            or re.search(r"[\x00-\x1f\x7f-\x9f\\]", decoded)):
        return False
    try:
        ip = ip_address(host)
    except ValueError:
        # A DNS name must not be a browser's alternate numeric IPv4 spelling.
        labels = host.split(".")
        return (len(host) <= 253 and len(labels) >= 2
                and host != "home.arpa"
                and not host.endswith((".localhost", ".local", ".localdomain", ".internal", ".lan", ".home.arpa", ".onion"))
                and (labels[-1].isalpha() and len(labels[-1]) >= 2 or labels[-1].startswith("xn--"))
                and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels))
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved
            and not (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo)))


def _content(content, nodes, leaves):
    _record(content, {"title", "lang", "items"}, "content")
    if not _plain(content["title"], 256):
        raise ValueError("Fill content.title with plain text (up to 256 characters).")
    if not (type(content["lang"]) is str and re.fullmatch(
            r"[A-Za-z]{2,3}(?:-[A-Za-z]{4})?(?:-(?:[A-Za-z]{2}|[0-9]{3}))?", content["lang"])):
        raise ValueError("Use a language code with optional script and region, such as en or zh-Hant-TW.")
    items = content["items"]
    if type(items) is not list or len(items) != len(leaves):
        raise ValueError("Fill exactly one content item per non-group node, in node order.")
    targets = set()
    total = 0
    for i, item in zip(leaves, items):
        link = nodes[i]["kind"] in _LINKS
        _record(item, {"node", "text", "href"} if link else {"node", "text"}, f"content for node {i}")
        if type(item["node"]) is not int or item["node"] != i:
            raise ValueError(f"Expected content for node {i} in node order.")
        if not _plain(item["text"], 4096):
            raise ValueError(f"Fill node {i} with plain text (up to 4096 characters).")
        total += len(item["text"])
        if total > 262144:
            raise ValueError("Combined item text exceeds 262144 characters.")
        if link:
            href = item["href"]
            if type(href) is str and 0 < len(href) <= 2048:
                fragment = re.fullmatch(r"#block-(0|[1-9][0-9]{0,2})", href)
                if fragment and (other := int(fragment[1])) < len(nodes) and other != i:
                    targets.add(other)
                    continue
                if _public_https(href):
                    continue
            raise ValueError(f"Give node {i} a public HTTPS link or #block-N for another node (up to 2048 characters).")
    return targets


def _tree(pattern):
    _record(pattern, {"version", "viewport", "omissions", "nodes", "styles", "content"}, "blueprint")
    if type(pattern["version"]) is not int or pattern["version"] != 1 or pattern["viewport"] != [1280, 800]:
        raise ValueError("Expected blueprint version 1 and a 1280 × 800 viewport.")
    reasons = pattern["omissions"]
    if not (type(reasons) is list and len(reasons) <= len(_OMISSIONS)
            and all(r in _OMISSIONS for r in reasons) and len(set(reasons)) == len(reasons)):
        raise ValueError("Expected unique, supported omission codes.")
    _styles(pattern["styles"])
    nodes = pattern["nodes"]
    if type(nodes) is not list or not 2 <= len(nodes) <= 128:
        raise ValueError("Expected a root with usable content and at most 128 nodes in total.")
    children = [[] for _ in nodes]
    ancestors, leaves = [], []
    for i, node in enumerate(nodes):
        _record(node, {"parent", "kind", "layout", "style", "box"}, f"node {i}")
        parent, kind, style, box = node["parent"], node["kind"], node["style"], node["box"]
        if not (kind in ("group", "p", *_HEADINGS, *_LINKS)
                and (node["layout"] == "stack" or kind == "group" and node["layout"] in ("row", "grid"))
                and type(style) is int and 0 <= style < len(pattern["styles"])
                and type(box) is list and len(box) == 4
                and _number(box[0], -10_000_000) and _number(box[1], -10_000_000)
                and _number(box[2]) and box[2] > 0 and _number(box[3]) and box[3] > 0):
            raise ValueError(f"Invalid kind, layout, style index or box for node {i}.")
        if not i:
            if parent is not None or kind != "group":
                raise ValueError("Node 0 must be the root group.")
        else:
            # A closed subtree cannot be re-entered by a later sibling.
            while ancestors and ancestors[-1] != parent:
                ancestors.pop()
            if type(parent) is not int or not ancestors or len(ancestors) >= 12:
                raise ValueError(f"Node {i} must belong to an open group within 12 levels.")
            children[parent].append(i)
        if kind == "group":
            ancestors.append(i)
        else:
            leaves.append(i)
    if any(not children[i] and node["kind"] == "group" for i, node in enumerate(nodes)):
        raise ValueError("Each group needs content.")
    return children, _content(pattern["content"], nodes, leaves)


# The bounds below are composition choices, not additional checks on the reference.
def _type_plan(nodes, styles, profile, changes, *, scale_step=None):
    body = primitives.profile_number(profile, "type_roles.body.size") or 16
    card = primitives.profile_number(profile, "type_roles.cardTitle.size") or body
    pane = primitives.profile_number(profile, "type_roles.paneHeading.size") or body
    if body > 48 or max(card, pane) > 64:
        raise ValueError("Profile type minima exceed the supported composition range.")
    kinds, outline = [], []
    sizes = [styles[node["style"]]["size"] for node in nodes]
    for i, node in enumerate(nodes):
        kind = node["kind"]
        if kind in _HEADINGS:
            while outline and outline[-1] >= kind:
                outline.pop()
            outline.append(kind)
            kind = f"h{len(outline)}"
            if kind != node["kind"]:
                changes["Closed gaps in heading levels"].append(i)
        else:
            sizes[i] = min(48, max(body, sizes[i]))
        kinds.append(kind)
    # Size headings relative to the actual reading text, not an isolated display sample.
    prose = [sizes[i] for i, k in enumerate(kinds) if k == "p"]
    reference = median(prose) if prose else body
    step = scale_step if scale_step is not None else policy.LIMITS["step"]
    for level, role, ceiling in (("h3", card, 64), ("h2", pane, 80), ("h1", pane, 96)):
        floor = max(role, reference * step)
        for i, kind in enumerate(kinds):
            if kind == level:
                sizes[i] = min(ceiling, max(floor, sizes[i]))
                reference = max(reference, sizes[i])
    return kinds, sizes, max(32, body, card, pane)


def _rem(px):
    return f"{px / 16:g}rem"


def _group_hints(i, nodes, children, gap, changes):
    node = nodes[i]
    parent = nodes[node["parent"]] if i else None
    if parent is None or parent["layout"] == "stack":
        origin, _, span, _ = parent["box"] if parent else (0, 0, 1280, 800)
        x, _, width, _ = node["box"]
        left = x - origin
        right = span - width - left
        if min(left, right) >= 8 and abs(left - right) <= 2 and 160 <= width < 1280:
            changes["Used centred group widths as responsive caps"].append(i)
            yield f"inline-size: min(100%, max(var(--target), {_rem(width)}))"
            yield "margin-inline: auto"

    if node["layout"] == "grid":
        # A partial final row should not reduce the apparent column count.
        boxes = [nodes[j]["box"] for j in children[i]]
        columns = max(Counter(round(box[1]) for box in boxes).values())
        if columns > 1:
            # Leave some room for changed gutters before dropping a column.
            floor = min(256, max(128, .9 * median(box[2] for box in boxes)))
            gutters = (columns - 1) * gap
            changes["Estimated grid column limits from aligned items; narrower grids can reflow"].append(i)
            yield f"--track: max({_rem(floor)}, (100% - {_rem(gutters)}) / {columns})"


def _spans_grid(i, nodes, children):
    parent = nodes[i]["parent"]
    siblings = children[parent]
    if nodes[parent]["layout"] != "grid" or len(siblings) < 3 or siblings[0] != i:
        return False
    # Only span a leading heading that sat above and covered the item columns.
    x, y, width, height = nodes[i]["box"]
    for j in siblings:
        if j == i:
            continue
        left, top, w, _ = nodes[j]["box"]
        if top < y + height - 1 or left < x - 1 or left + w > x + width + 1:
            return False
    return True


def _rule(i, style, kind, size, fluid, parent, changes, nodes, children, *, palette=None, font_override=None):
    border_decl = None
    if palette is not None:
        if i == 0:
            paper, ink = palette["canvas"], palette["ink"]
        elif kind == "action":
            paper, ink = palette["action_bg"], palette["action_ink"]
            border_decl = f"border: 1px solid {palette['border']}"
        elif kind == "group":
            paper, ink = palette["surface"], palette["ink"]
            border_decl = f"border: 1px solid {palette['border']}"
        else:
            paper, ink = parent[0], palette["ink"]
    else:
        paper, ink = style["paper"] or parent[0], style["ink"] or parent[1]
        if style["paper"] is None or style["ink"] is None:
            changes["Used inherited colours or a white canvas and black default ink for missing paint"].append(i)
    ratio = policy.LIMITS["text_ratio"]
    if policy.contrast(ink, paper) < ratio:
        light_ink = "#e6e6e6" if policy.luminance(paper) <= 0.03 else "#ffffff"
        ink = max(("#000000", light_ink), key=lambda c: policy.contrast(c, paper))
        changes[f"Replaced low-contrast ink with {ink} for the {ratio:g}:1 text floor"].append(i)

    weight = max(300, style["weight"])
    leading = style["leading"]
    if leading is None:
        leading = 1.25 if kind in _HEADINGS else 1.5
    leading = min(2, max(1.2 if kind in _HEADINGS else 1.25, leading))
    if weight != style["weight"] or leading != style["leading"]:
        changes["Set explicit line spacing between 1.2 and 2 and a minimum weight of 300"].append(i)
    if size > style["size"]:
        changes["Raised small type to the body, role or heading hierarchy minimum"].append(i)
    elif size < style["size"]:
        changes["Capped oversized text at 3rem for body roles and 4–6rem for headings"].append(i)
    font_size = _rem(size)
    if size > fluid:
        font_size = f"clamp({_rem(min(size, fluid))}, {_rem(fluid)} + {(size - fluid) / 12.8:g}vw, {_rem(size)})"

    pad = [min(64, max(4 if kind in _LINKS else 0, p)) for p in style["padding"]]
    gap, radius = min(64, style["gap"]), min(64, style["radius"])
    if pad != style["padding"] or gap != style["gap"] or radius != style["radius"]:
        changes["Limited padding, gap and radius to 4rem and reserved space for link focus"].append(i)
    padding = " ".join(f"min({_rem(p)}, var(--room))" if n % 2 else _rem(p) for n, p in enumerate(pad))
    corner = _rem(radius)
    x, y = min(pad[1], pad[3]), min(pad[0], pad[2])
    if i and paper != parent[0] and radius > y:
        # Keep the text rectangle on its own paper, even at a rounded corner:
        # (r-x)^2 + (r-y)^2 <= r^2. Side padding can also shrink on reflow.
        safe = x + y + sqrt(2 * x * y)
        if radius > safe:
            changes["Reduced rounded corners to keep content on its backing colour"].append(i)
        corner = f"min({_rem(min(radius, safe))}, {_rem(y)} + var(--room))"
    font_name = font_override if font_override is not None else style["font"]
    declarations = [f"color: {ink}", f"font: {weight:g} {font_size}/{leading:g} {_FONTS[font_name]}",
                    f"text-align: {style['align']}", f"padding: {padding}", f"border-radius: {corner}"]
    if palette is not None or style["paper"] or not i:
        declarations.append(f"background-color: {paper}")
    if border_decl:
        declarations.append(border_decl)
    if kind == "group":
        declarations.append(f"gap: {_rem(gap)}")
        declarations.extend(_group_hints(i, nodes, children, gap, changes))
    elif kind in _HEADINGS and _spans_grid(i, nodes, children):
        changes["Kept full-width headings above grid items"].append(i)
        declarations.append("grid-column: 1 / -1")
    if kind == "action":
        changes["Converted actions to navigation links, not application commands"].append(i)
    return (paper, ink), ";\n  ".join(declarations)


_LAYOUT = """.page { margin: 0; overflow-wrap: anywhere; }
.page * { box-sizing: border-box; margin: 0; min-inline-size: 0; max-inline-size: 100%; }
.page main { margin-inline: auto; max-inline-size: 80rem; }
.page .stack { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; }
.page .row { display: flex; align-items: center; flex-wrap: wrap; }
.page .row > :not(a) { flex: 1 1 max(14rem, var(--target) + 8rem); }
.page .grid {
  --track: 16rem;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, max(var(--track), var(--target))), 1fr));
}
.page p { max-inline-size: min(100%, 72ch); }
.page a {
  display: flex; align-items: center; justify-content: center; inline-size: fit-content;
  min-inline-size: var(--target); min-block-size: var(--target);
  text-decoration: underline; text-underline-offset: .15em;
}
.page a:hover, .page a:focus-visible { text-decoration-thickness: .15em; }
.page :target { outline: 2px solid currentColor; outline-offset: 2px; }
.page a:focus-visible { outline: 3px solid currentColor; outline-offset: -3px; }"""


def render_with_utility(
    pattern: dict,
    profile: dict,
    *,
    touch=False,
    preset=None,
    scale=None,
    composition=None,
    harmony=None,
) -> tuple[str, list[str], dict | None]:
    """Compose standalone HTML, adjustment notes, and optional descriptive preset utility telemetry."""
    children, targets = _tree(pattern)
    if type(profile) is not dict:
        raise ValueError("Expected a composition profile.")
    spec = presets.resolve(preset=preset, scale=scale, composition=composition, harmony=harmony)
    palette = presets.HARMONIES[spec["harmony"]] if spec else None
    scale_step = presets.SCALES[spec["scale"]] if spec else None
    minimum = ceil(policy.target_minimum(profile.get("targets"), touch=touch))
    if minimum > 320:
        raise ValueError("The profile target minimum exceeds the narrow composition viewport.")
    nodes, styles, content = pattern["nodes"], pattern["styles"], pattern["content"]
    items = iter(content["items"])
    changes, rules = defaultdict(list), defaultdict(list)
    kinds, sizes, fluid = _type_plan(nodes, styles, profile, changes, scale_step=scale_step)
    lines = []
    rendered_pairs: list[tuple[str, str, float]] = []

    def visit(i, parent, indent):
        node, kind = nodes[i], kinds[i]
        font_override = None
        if spec:
            font_override = spec["heading_font"] if kind in _HEADINGS else spec["body_font"]
        paint, rule = _rule(
            i, styles[node["style"]], kind, sizes[i], fluid, parent, changes, nodes, children,
            palette=palette, font_override=font_override,
        )
        if kind != "group":
            rendered_pairs.append((paint[1], paint[0], sizes[i]))
        rules[rule].append(f"#block-{i}")
        attrs = f'id="block-{i}"'
        if i in targets and kind not in _LINKS:
            attrs += ' tabindex="-1"'
        if kind == "group":
            heading = next((j for j in children[i] if kinds[j] in _HEADINGS), None)
            tag = "main" if i == 0 else "section" if heading is not None else "div"
            if heading is not None:
                attrs += f' aria-labelledby="block-{heading}"'
            lines.append(f'{indent}<{tag} {attrs} class="{node["layout"]}">')
            for child in children[i]:
                visit(child, paint, indent + "  ")
            lines.append(f"{indent}</{tag}>")
        else:
            item = next(items)
            tag = kind
            if kind in _LINKS:
                tag = "a"
                attrs += f' href="{escape(item["href"])}"'
            lines.append(f'{indent}<{tag} {attrs}>{escape(item["text"])}</{tag}>')
        return paint

    canvas, _ = visit(0, ("#ffffff", "#000000"), "  ")
    css = [f"html {{ background-color: {canvas}; }}",
           f".page {{ --target: {minimum}px; --room: max(0px, 50% - max(5rem, {minimum / 2:g}px)); }}", _LAYOUT]
    if spec and (comp_css := presets.composition_css(spec["composition"])):
        css.append(comp_css)
    if not any(styles[nodes[0]["style"]]["padding"]):
        css.append(".page { padding: min(.5rem, var(--room)); }")
        changes["Added a shrinkable outer inset around an unpadded page"].append(0)
    css.extend(f"{', '.join(selectors)} {{\n  {rule};\n}}" for rule, selectors in rules.items())
    html = "\n".join(("<!DOCTYPE html>", f'<html lang="{content["lang"]}" dir="auto">', "<head>",
                       '<meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1">',
                       '<meta name="referrer" content="no-referrer">', '<meta http-equiv="x-dns-prefetch-control" content="off">',
                       f'<title>{escape(content["title"])}</title>', "<style>", *css, "</style>", "</head>",
                       '<body class="page">', *lines, "</body>", "</html>", ""))
    notes = ["Replaced fixed boxes with flowing stacks, wrapping rows and auto-fitting grids; side padding can shrink.",
             "Used generic font families and relative type sizes; display text scales down on narrow screens."]
    if any(kind in _LINKS for kind in kinds):
        notes.append(f"Underlined links, added a focus outline and set a {minimum} × {minimum} CSS px target minimum.")
    utility = None
    if spec is not None:
        utility = presets.measure_utility(nodes, kinds, sizes, rendered_pairs, spec)
        notes.append(
            f"Applied optional utility preset '{spec['name']}' "
            f"(scale: {spec['scale']}, composition: {spec['composition']}, harmony: {spec['harmony']}). "
            "Presets are composition choices, not audit requirements."
        )
    for change, indices in changes.items():
        blocks = ", ".join(map(str, indices[:6]))
        extra = f" and {len(indices) - 6} more" if len(indices) > 6 else ""
        notes.append(f"{change} (blocks {blocks}{extra}).")
    return html, notes, utility


def render(
    pattern: dict,
    profile: dict,
    *,
    touch=False,
    preset=None,
    scale=None,
    composition=None,
    harmony=None,
) -> tuple[str, list[str]]:
    """Compose standalone HTML and describe proposals, without writing or measuring a page."""
    html, notes, _ = render_with_utility(
        pattern, profile, touch=touch, preset=preset, scale=scale, composition=composition, harmony=harmony
    )
    return html, notes
