"""The docs and pages type some totals by hand. Compare each one with what it counts."""
from collections import Counter
from itertools import chain
from pathlib import Path
import re
import unittest

import build
import catalog
import views_html
import pagecheck

WORDS = {word: n for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
NUMBER = r"\d+(?:,\d{3})*|" + "|".join(sorted(WORDS, key=len, reverse=True))
STATED = re.compile(
    rf"(?:(?P<part>\d+) of (?:the )?)?(?P<limit>\bup to )?(?<![\w.,-])(?P<number>{NUMBER})"
    rf"(?:\s+(?!(?:of|{NUMBER})\b)[a-z][\w’'-]*){{0,2}}?"
    r"\s+(?P<noun>rules|examples|products|screens|screen topics|journeys|looks(?!\s+(?:like|as|the|right|wrong)\b))\b", re.I)
INLINE = re.compile(r"</?(?:a|abbr|b|code|em|output|small|span|strong)\b[^<>]*>|[*`]", re.I)


def pages():
    """Everything written by hand about DesignVerify. The practice products are fiction."""
    root = catalog.ROOT
    return sorted(chain(root.glob("*.md"), root.glob("*.html"), root.glob("docs/*.md"), root.glob("skills/**/*.md"),
                        (root / "pyproject.toml", root / "tools" / "examples.html")))


def totals():
    """The right numbers for each noun: the whole site's total or, where it is the same for each product, that one."""
    # Count the sources directly: a half-finished rule or example shouldn't hide a wrong total.
    source = Path(build.__file__).with_name("illustrations")
    folders = [source if product == "rail" else source / product for product in views_html.EXAMPLE_DOMAINS]
    records = chain.from_iterable(catalog.load(path) for folder in folders for path in folder.glob("*.yaml"))
    products, topics = len(views_html.EXAMPLE_DOMAINS), len(views_html.SCREEN_TOPICS)
    journeys = Counter(stem.partition("-")[0] for stem in chain.from_iterable(build.JOURNEY_CHALLENGES.values()))
    looks = catalog.GRAPH / "looks.yaml"
    return {
        "rules": {sum(map(catalog.adopted, catalog.load(catalog.GRAPH / "rules.yaml")))},
        "examples": {sum(1 for record in records for _ in build._cases(record))},
        "products": {products},
        "screens": {topics, topics * products},
        "screen topics": {topics},
        "journeys": {journeys.total()} | (set(journeys.values()) if len(set(journeys.values())) == 1 else set()),
        "looks": {len(catalog.load(looks))} if looks.is_file() else set(),
    }


def most_tested_at_once():
    """The most rules that one audit on the Audit page can test: with its own engine, or with Lighthouse."""
    rules = {rule["id"] for rule in catalog.load(catalog.GRAPH / "rules.yaml")}
    words = (catalog.ROOT / "examples" / "audit-findings.js").read_text(encoding="utf-8")
    tables = (re.search(table, words, re.S)[1] for table in (r"const rules = \{(.*?)\n  \};", r"const names = (.*?)const faults"))
    return max(len(rules & set(re.findall(r"'([a-z0-9-]+)'", table))) for table in tables)


def wrong(text, right, most):
    """Yield (line, statement, right numbers). Small numbers in words can name a few rules, examples or looks."""
    # Keep line breaks, so that a phrase split by markup still has its line number.
    text = INLINE.sub(lambda match: "\n" * match[0].count("\n"), text)
    for match in STATED.finditer(text):
        noun, number = match["noun"].lower(), match["number"].lower()
        value = WORDS[number] if number in WORDS else int(number.replace(",", ""))
        if number in WORDS and (noun in ("rules", "examples") or value <= 2):
            continue
        expected = {pagecheck._SCREENS} if match["limit"] and noun == "screens" else right[noun]
        line, said = text.count("\n", 0, match.start("number")) + 1, " ".join(match[0].split())
        if value not in expected:
            yield line, said, expected
        if match["part"] and noun == "rules" and int(match["part"]) != most:
            yield line, said, {most}


class DocumentedTotals(unittest.TestCase):
    def test_every_stated_total_matches_the_catalogue(self):
        right, most = totals(), most_tested_at_once()
        found = [f"{path.relative_to(catalog.ROOT).as_posix()}:{line}: “{said}” should be "
                 + (" or ".join(map(str, sorted(expected))) or "left out: nothing defines it")
                 for path in pages() for line, said, expected in wrong(path.read_text(encoding="utf-8"), right, most)]
        self.assertEqual(found, [], "Wrong totals. For a part of the whole, say which part or leave out the number:\n"
                         + "\n".join(found))

    def test_a_stale_total_is_found_in_prose_markup_and_attributes(self):
        right = {"rules": {160}, "products": {4}, "screens": {8, 32}, "screen topics": {8}, "journeys": {6, 24}}
        for text, expected in (
            ("It has 159 rules, each with a test.", ["159 rules"]),
            ('<meta content="Audit against 159 rules">\n<b>159</b> adopted\nrules', ["159 rules", "159 adopted rules"]),
            ("measures 4 of 160 rules; 3 of 159 rules", ["4 of 160 rules", "3 of 159 rules"]),
            ("one of **five** products, nine screen topics and 7 journeys",
             ["five products", "nine screen topics", "7 journeys"]),
            ("up to 8 overlapping screens", ["up to 8 overlapping screens"]),
            (f"160 rules, four products, eight screen topics, 24 journeys, up to {pagecheck._SCREENS} screens, "
             "3 of 160 rules, two range rules, three different rules, WCAG 2.2 rules", []),
        ):
            with self.subTest(text=text):
                self.assertEqual([said for _, said, _ in wrong(text, right, 3)], expected)
