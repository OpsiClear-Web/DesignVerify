"""Verify graph/rules.yaml is the single source of truth for tiers, docs counts, and Lean links."""
from collections import Counter
from pathlib import Path
import re
import unittest

import build
from decisions import load_decisions, owners
import lookcheck
import pagecheck
from rulebook import TIERS

_CONSTITUTION_KEY = {
    "Tier 0": "tier0",
    "Tier 0-N": "tier0-normative",
    "Tier 1": "tier1",
    "H1": "H1",
    "H2": "H2",
    "H3": "H3",
    "H4": "H4",
    "H5": "H5",
    "H6": "H6",
}
_ACCOUNTING_ROUTES = {"projection", "range", "transition", "preserve", "order"}


def _details_block(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(r"<details>.*?</details>", text, re.S)
    if not match:
        raise AssertionError(f"missing <details> block in {path}")
    return match.group(0)


def _constitution_buckets(path: Path) -> dict[str, set[str]]:
    buckets: dict[str, set[str]] = {}
    for line in _details_block(path).splitlines():
        match = re.match(r"^- \*\*([^*]+)\*\*[^:]*:\s*(.*)$", line)
        if not match:
            continue
        label = match.group(1).strip()
        if label not in _CONSTITUTION_KEY:
            raise AssertionError(f"unknown constitution bucket label: {label!r}")
        key = _CONSTITUTION_KEY[label]
        ids = re.findall(r"`([a-z][a-z0-9]*(?:-[a-z0-9]+)+)`", match.group(2))
        if len(ids) != len(set(ids)):
            dupes = sorted({x for x in ids if ids.count(x) > 1})
            raise AssertionError(f"duplicate IDs in constitution bucket {label}: {dupes}")
        buckets[key] = set(ids)
    return buckets


def _axioms_buckets(path: Path) -> tuple[dict[str, set[str]], dict[str, int]]:
    buckets: dict[str, set[str]] = {}
    stated: dict[str, int] = {}
    for line in _details_block(path).splitlines():
        match = re.match(r"^- \*\*([^*]+)\*\* \((\d+) entries\):\s*(.*)$", line)
        if not match:
            continue
        fam, count, rest = match.group(1).strip(), int(match.group(2)), match.group(3)
        ids = re.findall(r"`([a-z][a-z0-9]*(?:-[a-z0-9]+)+)`", rest)
        if len(ids) != len(set(ids)):
            dupes = sorted({x for x in ids if ids.count(x) > 1})
            raise AssertionError(f"duplicate IDs in axioms bucket {fam}: {dupes}")
        buckets[fam] = set(ids)
        stated[fam] = count
    return buckets, stated


class ConstitutionTests(unittest.TestCase):
    def setUp(self):
        self.rules = {
            r["id"]: r for r in build.load(build.GRAPH / "rules.yaml") if build.adopted(r)
        }
        self.decisions = load_decisions(build.GRAPH / "decisions.yaml", self.rules)
        self.owners = owners(self.decisions)

    def test_every_adopted_rule_has_valid_tier_and_structural_invariants(self):
        missing = sorted(rid for rid, r in self.rules.items() if r.get("tier") not in TIERS)
        self.assertEqual(missing, [], f"missing or invalid tier in graph/rules.yaml: {missing}")

        tier0_unmodelled = sorted(
            rid for rid, r in self.rules.items() if r["tier"] == "tier0" and "model" not in r
        )
        self.assertEqual(tier0_unmodelled, [], f"tier0 rules missing Lean model: {tier0_unmodelled}")

        look_mismatch = sorted(
            rid for rid, r in self.rules.items()
            if self.owners[rid].get("when", "").startswith("look:") != (r["tier"] == "H5")
        )
        self.assertEqual(look_mismatch, [], f"look:* scope vs H5 tier mismatch: {look_mismatch}")

    def test_constitution_matches_rules_yaml_tiers_exactly(self):
        doc_buckets = _constitution_buckets(build.ROOT / "docs" / "constitution.md")
        expected_buckets: dict[str, set[str]] = {key: set() for key in TIERS}
        for rid, r in self.rules.items():
            expected_buckets[r["tier"]].add(rid)
        self.assertEqual(set(doc_buckets), set(expected_buckets))
        for key in TIERS:
            with self.subTest(tier=key):
                self.assertEqual(doc_buckets[key], expected_buckets[key])

    def test_axioms_mapping_review_tier_and_all_table_counts_match_graph(self):
        path = build.ROOT / "docs" / "axioms.md"
        text = path.read_text(encoding="utf-8")
        buckets, stated = _axioms_buckets(path)
        all_ids = [rid for ids in buckets.values() for rid in ids]
        self.assertEqual(len(all_ids), len(set(all_ids)), "rule appears in multiple axioms.md families")
        self.assertEqual(set(all_ids), set(self.rules))
        for fam, ids in buckets.items():
            self.assertEqual(stated[fam], len(ids), f"axioms.md header count mismatch for {fam}")

        # Zero REVIEW entries may claim Tier 0, Tier 0-N, or Tier 1.
        bad_review = sorted(
            rid for rid in buckets["REVIEW"] if self.rules[rid]["tier"] in ("tier0", "tier0-normative", "tier1")
        )
        self.assertEqual(bad_review, [], f"REVIEW rules placed in Tier 0/1: {bad_review}")

        # Primary family distribution table must match <details> counts and total.
        for fam, ids in buckets.items():
            label = "`REVIEW`" if fam == "REVIEW" else fam
            match = re.search(rf"^\| {re.escape(label)} \| [^|]+ \| (\d+) \|$", text, re.M)
            self.assertIsNotNone(match, f"missing family table row for {fam}")
            self.assertEqual(int(match.group(1)), len(ids), f"family table count mismatch for {fam}")
        total_match = re.search(r"^\| \*\*Total\*\* \| \| \*\*(\d+)\*\* \|$", text, re.M)
        self.assertIsNotNone(total_match, "missing Total row in axioms.md")
        self.assertEqual(int(total_match.group(1)), len(self.rules))

        # Universal scope count matches decisions.yaml.
        universal = sum(len(d["rules"]) for d in self.decisions if "when" not in d)
        univ_match = re.search(r"`universal` holds \*\*(\d+)\*\* entries", text)
        self.assertIsNotNone(univ_match, "missing universal count in axioms.md")
        self.assertEqual(int(univ_match.group(1)), universal)

        # Proof-depth and automation table counts match live graph + checkers.
        routes = Counter(r.get("model", {}).get("via", "NONE") for r in self.rules.values())
        domain_models = sum(v for k, v in routes.items() if k not in _ACCOUNTING_ROUTES and k != "NONE")
        accounting = sum(v for k, v in routes.items() if k in _ACCOUNTING_ROUTES)
        expected_stats = {
            r"\| Domain-specific Lean models \| (\d+) \|": domain_models,
            r"\| Generic accounting wrappers \| (\d+) \|": accounting,
            r"\| No Lean model \| (\d+) \|": routes["NONE"],
            r"\| External citations in \[evidence\.yaml\]\([^)]+\) \| (\d+) \|": sum(
                bool(r.get("evidence")) for r in self.rules.values()
            ),
            r"\| House entries \(no external source\) \| (\d+) \|": sum(
                not r.get("evidence") for r in self.rules.values()
            ),
            r"\| Carry `chosen: true` \| (\d+) \|": sum(
                r.get("chosen") is True for r in self.rules.values()
            ),
            r"\| Automated by `pagecheck` \| (\d+) \|": len(pagecheck.RULES),
            r"\| Automated by `lookcheck` \| (\d+) \|": len(lookcheck.RULES),
            r"Note on `check: auto`: \*\*(\d+)\*\* entries carry `check: auto`": sum(
                r.get("check") == "auto" for r in self.rules.values()
            ),
        }
        for pattern, expected in expected_stats.items():
            match = re.search(pattern, text)
            self.assertIsNotNone(match, f"missing stat pattern in axioms.md: {pattern}")
            self.assertEqual(int(match.group(1)), expected, f"stale stat for {pattern}")

    def test_constitution_lean_theorems_exist(self):
        doc = (build.ROOT / "docs" / "constitution.md").read_text(encoding="utf-8")
        section = doc.split("## Tier 1", 1)[0].split("## Tier 0", 1)[1]
        cited = set(re.findall(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`", section))
        lean = (build.ROOT / "DesignVerify.lean").read_text(encoding="utf-8")
        defined = set(re.findall(r"^theorem\s+([a-z][a-z0-9_]*)", lean, re.M))
        self.assertTrue(cited, "expected cited Lean theorems in Tier 0 section")
        self.assertEqual(sorted(cited - defined), [], "cited theorem missing from DesignVerify.lean")


if __name__ == "__main__":
    unittest.main()
