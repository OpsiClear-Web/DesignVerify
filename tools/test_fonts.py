import math
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

from verification.fontcheck import verify_fonts


def _asset(path, weight, stem, *, missing_stroke=False):
    # A real, small TrueType face. Only i is narrowest; its dot must not count.
    glyphs = {".notdef": TTGlyphPen(None).glyph()}
    for letter in "Hil":
        pen = TTGlyphPen(None)
        strokes = {"H": [(0, 0, 150, 700), (400, 0, 550, 700)],
                   "i": [(0, 600, 50, 650)], "l": [(0, 0, 140, 700)]}[letter]
        if letter == "i" and not missing_stroke:
            strokes.append((0, 0, stem, 500))
        for left, bottom, right, top in strokes:
            pen.moveTo((left, bottom))
            pen.lineTo((left, top))
            pen.lineTo((right, top))
            pen.lineTo((right, bottom))
            pen.closePath()
        glyphs[letter] = pen.glyph()
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(list(glyphs))
    builder.setupCharacterMap({ord(c): c for c in "Hil"})
    builder.setupGlyf(glyphs)
    builder.setupHorizontalMetrics(dict.fromkeys(glyphs, (600, 0)))
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupOS2(usWeightClass=weight, sxHeight=500, sCapHeight=700,
                     sTypoAscender=800, sTypoDescender=-200)
    builder.setupPost()
    builder.save(path)
    return {"file": path.name, "sha256": sha256(path.read_bytes()).hexdigest()}


class FontTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        common = dict(x_height=0.5, cap_height=0.7, ascent=0.8, descent=0.2)
        self.sans = dict(common, stem={400: 0.1, 700: 0.12}, assets={
            400: _asset(self.root / "regular.ttf", 400, 100),
            700: _asset(self.root / "bold.ttf", 700, 120),
        })
        self.mono = dict(common, stem={400: 0.09}, assets={400: _asset(self.root / "mono.ttf", 400, 90)})
        self.profile = {"type_roles": {"body": {"weight": 400}, "title": {"weight": 700}},
                        "fonts": {"sans": self.sans, "mono": self.mono}}

    def test_changed_bytes_fail_even_when_metrics_are_unchanged(self):
        verify_fonts(self.profile, self.root)
        with (self.root / "bold.ttf").open("ab") as file:
            file.write(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            verify_fonts(self.profile, self.root)

    def test_repinning_cannot_hide_wrong_weight_or_outline(self):
        for weight, stem, problem in ((400, 120, "weight"), (700, 119, "stem")):
            self.sans["assets"][700] = _asset(self.root / "bold.ttf", weight, stem)
            with self.subTest(problem=problem), self.assertRaisesRegex(ValueError, problem):
                verify_fonts(self.profile, self.root)

    def test_ratios_must_match_exactly_in_both_families(self):
        for family, face in self.profile["fonts"].items():
            for key in ("x_height", "cap_height", "ascent", "descent", "stem"):
                table, field = (face["stem"], 400) if key == "stem" else (face, key)
                saved = table[field]
                table[field] = math.nextafter(saved, math.inf)
                with self.subTest(family=family, key=key), self.assertRaisesRegex(ValueError, key):
                    verify_fonts(self.profile, self.root)
                table[field] = saved

    def test_missing_sample_cannot_be_replaced_by_other_glyphs(self):
        self.mono["assets"][400] = _asset(self.root / "mono.ttf", 400, 90, missing_stroke=True)
        self.mono["stem"][400] = 0.14  # minimum of H and l alone
        with self.assertRaisesRegex(ValueError, "stroke"):
            verify_fonts(self.profile, self.root)

    def test_empty_or_uncovered_inputs_never_pass(self):
        for roles in ({}, {"body": {}}, {"body": {"weight": 600}}):
            with self.subTest(roles=roles), self.assertRaises(ValueError):
                verify_fonts(dict(self.profile, type_roles=roles), self.root)
        self.mono.update(assets={}, stem={})
        with self.assertRaises(ValueError):
            verify_fonts(self.profile, self.root)
