"""Judge the facts from lookcheck.js again with Python's own arithmetic."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from itertools import accumulate
from math import atan2, degrees, hypot, inf, isclose

from measure import contrast_floor
import policy


# The rules of looks that lookcheck.js tests in part. It counts what it tried each of them on.
RULES = frozenset({"color-glass-backdrops", "depth-glass-solid", "color-one-hue", "state-quiet-disabled", "color-tone-series",
                   "color-dark-paint", "depth-dark-edges", "color-barcode-polarity", "shape-soft-edges", "depth-flat-claim",
                   "space-dense-claim"})
# From linear sRGB to the eye's three cones, then to OKLab.
_CONES = ((0.4122214708, 0.5363325363, 0.0514459929), (0.2119034982, 0.6806995451, 0.1073969566),
          (0.0883024619, 0.2817188376, 0.6299787005))
_LAB = ((0.2104542553, 0.793617785, -0.0040720468), (1.9779984951, -2.428592205, 0.4505937099),
        (0.0259040371, 0.7827717662, -0.808675766))
_ENDS = [(0, 0, 0), (1, 1, 1)]
# See-through text changes with what is behind it, so try strong colours and mid greys too.
_SPREAD = [(n & 1, n >> 1 & 1, n >> 2 & 1) for n in range(8)] + [(t, t, t) for t in (0.25, 0.5, 0.75)]


def _now(colour):
    """A colour as it was rendered, or None over a picture."""
    return colour["now"] if isinstance(colour, dict) else colour


def _over(back):
    """Say what a colour becomes when `back` shows through it."""
    def blend(colour):
        if isinstance(colour, list):
            return colour
        *part, alpha = colour["part"]
        return [min(255, c + (1 - alpha) * b) for c, b in zip(part, back)]
    return blend


def _worst(ink, on):
    """The lowest contrast over anything that can pass behind, or 1 if some background hides the text."""
    steady = isinstance(ink, list) or ink["part"][3] > 1 - 1e-4
    backs = on.get("among") or [[lo + (hi - lo) * t for lo, hi, t in zip(on["lo"], on["hi"], step)]
                                for step in (_ENDS if steady else _SPREAD)]
    pairs = [[policy.luminance(_over(back)(colour)) for colour in (ink, on)] for back in backs]
    tone, grounds = policy.luminance(_over(on["lo"])(ink)), [ground for _, ground in pairs]
    if steady and min(grounds) < tone < max(grounds):
        return 1
    return min(policy.luminance_ratio(*pair) for pair in pairs)


def _floor(cue):
    icon = cue.get("kind") == "icon" or not cue["px"]
    return policy.LIMITS["ui_ratio"] if icon else contrast_floor(dict(text_px=cue["px"], weight=cue["weight"]), "look")


def _readable(box, at):
    cues = box["texts"] + [icon | dict(kind="icon") for icon in box["icons"]]
    return any(policy.contrast(at(cue["ink"]), at(cue["on"])) >= _floor(cue) for cue in cues
               if cue["ink"] and cue["on"] and at(cue["ink"]) and at(cue["on"]))


def _edge(box, lines, at):
    fill, under = at(box["fill"]), at(box["under"])
    return max(policy.contrast(fill, under), *(policy.contrast(at(line), side) for line in lines for side in (fill, under)), 0)


def _dark(rgb):
    """Dark enough that white text has more contrast on it than black text."""
    return (policy.luminance(rgb) + 0.05) ** 2 < 1.05 * 0.05


def _faults(facts, looks, limits):
    """Every contrast that misses its limit on a look in force, as (rule, place, status, ratio)."""
    ui = policy.LIMITS["ui_ratio"]
    bare = [box for box in facts["boxes"] if box["kind"] in ("field", "switch", "slider", "button")
            and not box["native"] and not box["off"] and box["fill"] and box["under"]]
    if "glass" in looks:
        for read in facts["reads"]:
            if read["ink"] and read["on"] and (ratio := _worst(read["ink"], read["on"])) < _floor(read):
                yield "color-glass-backdrops", read["where"], "REVIEW" if read.get("review") else "FAIL", ratio
        for box in bare:
            if isinstance(under := box["under"], dict) and not box["unread"]:
                ratio = min(inf if _readable(box, at) else _edge(box, box["lines"] + box["rings"], at)
                            for at in map(_over, under.get("among") or (under["lo"], under["hi"])))
                if ratio < ui:
                    yield "color-glass-backdrops", box["where"], "REVIEW" if box.get("review") else "FAIL", ratio
    if "dark" in looks:
        for box in facts["boxes"]:
            fill, under = _now(box["fill"]), _now(box["under"])
            if box["kind"] in ("overlay", "panel") and fill and under and _dark(under):
                inks = [fill, *filter(None, map(_now, box["lines"] + box["rings"]))]
                if (ratio := max(policy.contrast(ink, under) for ink in inks)) <= limits["dark_step"]:
                    yield "depth-dark-edges", box["where"], "FAIL" if box["kind"] == "overlay" else "REVIEW", ratio
    if "soft" in looks:
        for box in bare:
            if all(map(_now, (box["fill"], box["under"], *box["lines"]))) and (ratio := _edge(box, box["lines"], _now)) < ui:
                named = _readable(box, _now)
                if not named or box["hint"]:
                    yield "shape-soft-edges", box["where"], "REVIEW" if named or box["unread"] or box.get("review") else "FAIL", ratio


def _oklab(rgb):
    def times(rows, column):
        return [x * column[0] + y * column[1] + z * column[2] for x, y, z in rows]

    # math.cbrt needs Python 3.11. No channel is below 0, where a power would turn complex.
    return times(_LAB, [cone ** (1 / 3) for cone in times(_CONES, list(map(policy._linear, rgb)))])


def _strays(facts, limits):
    """The share of the painted area outside the arc of hue that holds the most colour."""
    total = facts["area"]["seen"] + facts["drawings"]

    def tint(rgb):
        _, a, b = _oklab(rgb)
        return hypot(a, b), degrees(atan2(b, a)) % 360

    painted = [(row["rgb"], row["px"] - row["status"]) for row in facts["colours"]]
    # Smoothed letters fade into what is under them. Each shade on the way has a hue of its own, until it looks grey.
    painted += [([b + (a - b) * t / 100 for a, b in zip(row["ink"], row["on"])], row["px"] / 10)
                for row in facts["pairs"] if not row["status"] for t in range(5, 100, 10)]
    coloured = [(hue, px) for rgb, px in painted for chroma, hue in [tint(rgb)] if chroma > limits["grey_chroma"]]
    # A large pale fill counts too, if there is another of a different tint.
    pale = [(_oklab(row["rgb"])[1:], row) for row in facts["colours"] if row["fill"] >= limits["fill_share"] * total
            and row["fill"] and limits["fill_chroma"] < tint(row["rgb"])[0] <= limits["grey_chroma"]]
    coloured += [(tint(row["rgb"])[1], row["px"] - row["status"]) for (a, b), row in pale
                 if any(hypot(a - c, b - d) >= limits["same_oklab"] for (c, d), _ in pale)]
    coloured.sort()
    hues, upto = [hue for hue, _ in coloured], [0, *accumulate(px for _, px in coloured)]
    best = max((upto[bisect_right(hues, hue + limits["hue_arc"])] - upto[bisect_left(hues, hue)]
                + upto[bisect_right(hues, hue + limits["hue_arc"] - 360)] for hue in hues), default=0)
    return (upto[-1] - best) / total if total else 0


def _soft(facts, limits):
    """The share of cards and buttons that match their parent and are drawn by one light and one dark shadow."""
    def alike(a, b):
        return hypot(*(x - y for x, y in zip(_oklab(a), _oklab(b)))) < limits["same_oklab"]

    soft = count = 0
    for box in facts["boxes"]:
        if box["kind"] not in ("card", "button") or box.get("native"):
            continue
        fill, under, lines = _now(box["fill"]), _now(box["under"]), list(map(_now, box["lines"] + box["rings"]))
        plain = bool(fill and under) and alike(fill, under) and all(line and alike(line, fill) for line in lines)
        if plain and box["kind"] == "card" and not box["shadows"]:
            continue
        # One entry stands for every box that differs only in place.
        count += box["n"]
        glows = [(policy.luminance(_now(glow["rgb"]) or fill) - policy.luminance(fill), glow)
                 for glow in box["shadows"] if plain]
        if any(a > 0 > b and p["inset"] == q["inset"] and p["x"] * q["x"] + p["y"] * q["y"] < 0 for a, p in glows for b, q in glows):
            soft += box["n"]
    return soft / count if count else 0


def _numbers(facts, limits):
    """Every number that decides a look, except the declared columns of a grid."""
    pairs, letters, area, things = facts["pairs"], facts["letters"], facts["area"], facts["things"]
    lighter = sum(row["chars"] for row in pairs if policy.luminance(row["ink"]) > policy.luminance(row["on"]))
    darker = sum(row["surface"] for row in facts["colours"] if _dark(row["rgb"]))
    read = [_worst(row["ink"], row["on"]) for row in facts["reads"] if row["ink"] and row["on"]]
    return {"see-through layers": len(facts["layers"]),
            "lowest contrast": min(read, default=0),
            "stray share": _strays(facts, limits),
            "dark share of the area": darker / (area["seen"] + area["unsure"] or 1),
            "light share of the characters": lighter / (sum(row["chars"] for row in pairs) + sum(letters.values()) or 1),
            "soft share of cards and buttons": _soft(facts, limits),
            "things in the first view": things["texts"] + things["pictures"] + things["fields"],
            "effects of drawn depth": facts["deep"]}


def agrees(facts, judged):
    """Whether these facts give the numbers, the answers and the contrast failures in `judged`."""
    limits, rows = judged["limits"], {row["look"]: row for row in judged["looks"]}
    given, expected = defaultdict(list), defaultdict(list)
    for row in judged["findings"]:
        if "ratio" in row:
            given[row["rule"], row["where"], row["status"]].append(row["ratio"])
    for *key, ratio in _faults(facts, [name for name, row in rows.items() if row["claimed"] or row["fits"] == "yes"], limits):
        expected[tuple(key)].append(ratio)

    def same(a, b):
        return isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)

    if given.keys() != expected.keys() or not all(
            len(given[key]) == len(expected[key]) and all(map(same, sorted(given[key]), sorted(expected[key]))) for key in given):
        return False
    if facts["empty"] or facts["unstyled"]:
        return not any(row["fits"] == "yes" for row in rows.values())
    numbers, area = _numbers(facts, limits), facts["area"]
    partial = facts["cut"] or facts["beyond"] or facts["guessed"] or area["seen"] < limits["read_share"] * (sum(area.values()) or 1)
    for name, row in rows.items():
        # One see-through layer, or enough things in the first view, settles the matter. The others speak for the whole page.
        if partial and row["fits"] == "yes" and name not in ("glass", "dense"):
            return False
        # Nothing here can settle whether a page is minimal, and a grid counts only against declared columns.
        if name in ("minimal", "grid"):
            continue
        if not all(same(number["value"], numbers[number["name"]]) for number in row["numbers"] if number["name"] in numbers):
            return False
        held = all(numbers[number["name"]] >= number.get("min", -inf) and numbers[number["name"]] <= number.get("max", inf)
                   for number in row["numbers"] if "min" in number or "max" in number)
        if name == "glass":
            held = numbers["see-through layers"] > 0
        if row["fits"] == ("no" if held else "yes"):
            return False
    return True
