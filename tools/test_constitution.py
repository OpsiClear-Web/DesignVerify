"""Verify graph/rules.yaml is the single source of truth for tiers, axioms, retired rules, and views/constitution.md."""
from pathlib import Path
import re
import subprocess
import sys
import unittest

import build
import cli
from decisions import load_decisions, load_looks, owners
import ledger
from rulebook import AXIOMS, TIERS


class ConstitutionTests(unittest.TestCase):
    def setUp(self):
        self.all_rules = {r["id"]: r for r in build.load(build.GRAPH / "rules.yaml")}
        self.rules = {rid: r for rid, r in self.all_rules.items() if build.adopted(r)}
        self.retired = {rid: r for rid, r in self.all_rules.items() if build.retired(r)}
        self.decisions = load_decisions(build.GRAPH / "decisions.yaml", self.rules)
        self.owners = owners(self.decisions)

    def test_every_adopted_rule_has_valid_tier_axiom_and_invariants(self):
        bad_tier = sorted(rid for rid, r in self.rules.items() if r.get("tier") not in TIERS)
        self.assertEqual(bad_tier, [], f"missing or invalid tier in graph/rules.yaml: {bad_tier}")

        bad_axiom = sorted(rid for rid, r in self.rules.items() if r.get("axiom") not in AXIOMS)
        self.assertEqual(bad_axiom, [], f"missing or invalid axiom in graph/rules.yaml: {bad_axiom}")

        tier0_unmodelled = sorted(
            rid for rid, r in self.rules.items() if r["tier"] == "tier0" and "model" not in r
        )
        self.assertEqual(tier0_unmodelled, [], f"tier0 rules missing Lean model: {tier0_unmodelled}")

        look_mismatch = sorted(
            rid for rid, r in self.rules.items()
            if self.owners[rid].get("when", "").startswith("look:") != (r["tier"] == "H5")
        )
        self.assertEqual(look_mismatch, [], f"look:* scope vs H5 tier mismatch: {look_mismatch}")

        bad_review = sorted(
            rid for rid, r in self.rules.items()
            if r["axiom"] == "REVIEW" and r["tier"] in ("tier0", "tier0-normative", "tier1")
        )
        self.assertEqual(bad_review, [], f"REVIEW rules placed in Tier 0/1: {bad_review}")

    def test_unified_constitution_doc_replaces_axioms_md(self):
        self.assertFalse((build.ROOT / "docs" / "axioms.md").exists(), "docs/axioms.md should stay deleted")
        doc = (build.ROOT / "docs" / "constitution.md").read_text(encoding="utf-8")
        self.assertIn("../views/constitution.md", doc)
        self.assertNotIn("<details>", doc, "hand-typed rule partitions belong in views/constitution.md")

    def test_constitution_lean_theorems_exist(self):
        doc = (build.ROOT / "docs" / "constitution.md").read_text(encoding="utf-8")
        section = doc.split("## The seven axiom families", 1)[0].split("## Tier 0 — Formal constitution", 1)[1]
        cited = set(re.findall(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`", section))
        lean = (build.ROOT / "DesignVerify.lean").read_text(encoding="utf-8")
        defined = set(re.findall(r"^theorem\s+([a-z][a-z0-9_]*)", lean, re.M))
        self.assertTrue(cited, "expected cited Lean theorems in Tier 0 section")
        self.assertEqual(sorted(cited - defined), [], "cited theorem missing from DesignVerify.lean")

    def test_views_constitution_matches_fresh_generation(self):
        (profile, elements, principles, evidence, checks, rules), _, _ = build._catalog("default")
        decisions = load_decisions(build.GRAPH / "decisions.yaml", rules)
        looks = load_looks(build.GRAPH / "looks.yaml", decisions, evidence)
        expected = build.view_constitution(rules, owners(decisions), looks, evidence, checks)
        actual = (build.VIEWS / "constitution.md").read_text(encoding="utf-8")
        self.assertEqual(actual, expected)

    def test_retired_rules_lifecycle_explain_and_stale_ledger(self):
        self.assertEqual(set(self.retired), {"type-glyph-conventions", "type-weight-before-size"})
        for rid, rule in self.retired.items():
            self.assertNotIn(rid, self.rules)
            self.assertNotIn(rid, self.owners)
            self.assertTrue(rule.get("why"))
            self.assertTrue(rule.get("replaced_by"))
            for target in rule["replaced_by"]:
                self.assertIn(target, self.rules)

        # CLI explain works for retired rules (both structured dict and formatted text).
        args = cli._arguments(["explain", "type-glyph-conventions"])
        report, code = cli._report(args)
        self.assertEqual(code, 0)
        self.assertEqual(report["status"], "retired")
        self.assertEqual(report["replaced_by"], ["type-glyph-distinct", "type-local-formats"])
        text = "\n".join(cli._explanation(report))
        self.assertIn("type-glyph-conventions [RETIRED]", text)
        self.assertIn("Replaced by: type-glyph-distinct, type-local-formats", text)

        # Stale evidence files referencing a retired rule ID do not crash ledger.audit().
        stale_source = {
            "name": "stale.yaml",
            "made_by": "maker",
            "checked_by": "checker",
            "version": {"page": "a", "brief": "b", "rules": "c"},
            "absent": {},
            "records": [{
                "rule": "type-glyph-conventions",
                "result": "pass",
                "where": "body",
                "observed": "old check passed",
                "method": "visual",
                "people": 0,
            }],
        }
        result = ledger.audit(
            active=[],
            questions=[],
            looks=[],
            book=[],
            wording=[],
            current={"page": "a", "brief": "b", "rules": "c"},
            measured={"findings": [], "scope": "test"},
            sources=[stale_source],
            methods={},
        )
        self.assertIsInstance(result, dict)

    def test_validate_rejects_invalid_retired_and_replaced_by_fields(self):
        (profile, elements, principles, evidence, checks, rules), proof_lines, _ = build._catalog("default")
        # 1. Retired rule missing why & having forbidden tier
        bad_retired = dict(rules)
        bad_retired["temp-retired"] = {
            "id": "temp-retired",
            "status": "retired",
            "title": "Temp retired rule",
            "rule": "Old rule.",
            "tier": "H3",
        }
        errors = build.validate(bad_retired, elements, principles, evidence, checks, profile, proof_lines)
        self.assertTrue(any("temp-retired: retired rule needs a nonempty why" in e for e in errors))
        self.assertTrue(any("temp-retired: retired rule cannot have tier" in e for e in errors))

        # 2. Adopted rule cannot carry replaced_by
        bad_adopted = dict(rules)
        sample_id = next(iter(self.rules))
        bad_adopted[sample_id] = dict(rules[sample_id], replaced_by=["color-contrast"])
        errors = build.validate(bad_adopted, elements, principles, evidence, checks, profile, proof_lines)
        self.assertTrue(any(f"{sample_id}: replaced_by is only valid on retired rules" in e for e in errors))

        # 3. Retired rule replaced_by targeting another retired rule is rejected
        bad_target = dict(rules)
        bad_target["type-glyph-conventions"] = dict(
            rules["type-glyph-conventions"], replaced_by=["type-weight-before-size"]
        )
        errors = build.validate(bad_target, elements, principles, evidence, checks, profile, proof_lines)
        self.assertTrue(any("must be an adopted rule" in e for e in errors))

    def test_build_check_mode_exits_zero_without_writing_views(self):
        target = build.VIEWS / "constitution.md"
        before_mtime = target.stat().st_mtime_ns
        for cmd in (
            [sys.executable, "-B", str(build.ROOT / "tools" / "build.py"), "--check"],
            [sys.executable, "-B", str(build.ROOT / "tools" / "build.py"), "--check", "color-value-hierarchy"],
            [sys.executable, "-B", str(build.ROOT / "tools" / "build.py"), "--check", "type-glyph-conventions"],
        ):
            proc = subprocess.run(cmd, cwd=build.ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertEqual(target.stat().st_mtime_ns, before_mtime)

    def test_ledger_rejects_polish_only_observations_as_non_evidence(self):
        self.assertTrue(ledger._polish_only("looks clean and modern"))
        self.assertTrue(ledger._polish_only("All good, no issues found"))
        self.assertFalse(ledger._polish_only("checked #header contrast 7.4:1"))
        self.assertFalse(ledger._polish_only("tabbed through 12 controls with visible ring"))


if __name__ == "__main__":
    unittest.main()
