"""Verify graph/rules.yaml is the single source of truth for tiers, axioms, and views/constitution.md."""
import re
import unittest

import build
import catalog
from livecheck import LIVE_RULES, automation_sets
import views_html
from decisions import load_decisions, load_looks, owners
import ledger
from rulebook import GENERIC_TRACE_VIAS, PROOF_CEILINGS, proof_ceiling, verification_calculus
from ui_model import UI_MODEL_RULES


class ConstitutionTests(unittest.TestCase):
    def setUp(self):
        self.all_rules = {r["id"]: r for r in catalog.load(catalog.GRAPH / "rules.yaml")}
        self.rules = {rid: r for rid, r in self.all_rules.items() if catalog.adopted(r)}
        self.decisions = load_decisions(catalog.GRAPH / "decisions.yaml", self.rules)
        self.owners = owners(self.decisions)

    def test_unified_constitution_doc_replaces_axioms_md(self):
        self.assertFalse((catalog.ROOT / "docs" / "axioms.md").exists(), "docs/axioms.md should stay deleted")
        doc = (catalog.ROOT / "docs" / "constitution.md").read_text(encoding="utf-8")
        self.assertIn("../views/constitution.md", doc)
        self.assertNotIn("<details>", doc, "hand-typed rule partitions belong in views/constitution.md")

    def test_constitution_lean_theorems_exist(self):
        doc = (catalog.ROOT / "docs" / "constitution.md").read_text(encoding="utf-8")
        section = doc.split("## The seven axiom families", 1)[0].split("## Tier 0 — Formal constitution", 1)[1]
        cited = set(re.findall(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`", section))
        lean = (catalog.ROOT / "DesignVerify.lean").read_text(encoding="utf-8")
        kernel = (catalog.ROOT / "EpistemicKernel.lean").read_text(encoding="utf-8")
        defined = set(re.findall(r"^theorem\s+([a-z][a-z0-9_]*)", lean + "\n" + kernel, re.M))
        self.assertTrue(cited, "expected cited Lean theorems in Tier 0 section")
        self.assertEqual(sorted(cited - defined), [], "cited theorem missing from DesignVerify.lean/EpistemicKernel.lean")

    def test_stale_unknown_rule_in_ledger_does_not_crash(self):
        # Stale evidence files referencing a removed/unknown rule ID do not crash ledger.audit().
        stale_source = {
            "name": "stale.yaml",
            "made_by": "maker",
            "checked_by": "checker",
            "version": {"page": "a", "brief": "b", "rules": "c"},
            "absent": {},
            "records": [{
                "rule": "removed-legacy-rule",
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

    def test_validate_rejects_retired_status_and_replaced_by(self):
        (profile, elements, principles, evidence, checks, rules), proof_lines, _ = catalog._catalog("default")
        bad_retired = dict(rules)
        bad_retired["temp-retired"] = {
            "id": "temp-retired",
            "status": "retired",
            "title": "Temp retired rule",
            "rule": "Old rule.",
            "elements": ["type"],
            "principles": [next(iter(principles))],
        }
        errors = catalog.validate(bad_retired, elements, principles, evidence, checks, profile, proof_lines)
        self.assertTrue(any("status must be adopted or proposed" in e for e in errors), errors)

        bad_adopted = dict(rules)
        sample_id = next(iter(self.rules))
        bad_adopted[sample_id] = dict(rules[sample_id], replaced_by=["color-contrast"])
        errors = catalog.validate(bad_adopted, elements, principles, evidence, checks, profile, proof_lines)
        self.assertTrue(any("unknown field replaced_by" in e for e in errors), errors)

    def test_validate_rejects_missing_or_invalid_tier_and_axiom(self):
        (profile, elements, principles, evidence, checks, rules), proof_lines, _ = catalog._catalog("default")
        sample_id = next(iter(self.rules))

        bad_missing = dict(rules)
        stripped = dict(rules[sample_id])
        stripped.pop("tier", None)
        stripped.pop("axiom", None)
        bad_missing[sample_id] = stripped
        errors = catalog.validate(bad_missing, elements, principles, evidence, checks, profile, proof_lines,
                                require_constitution=True)
        self.assertTrue(any(f"{sample_id}: adopted rule needs a valid tier" in e for e in errors))
        self.assertTrue(any(f"{sample_id}: adopted rule needs a valid axiom" in e for e in errors))

        tier0_id = next(rid for rid, r in self.rules.items() if r["tier"] == "tier0")
        bad_tier0 = dict(rules)
        no_model = dict(rules[tier0_id])
        no_model.pop("model", None)
        bad_tier0[tier0_id] = no_model
        errors = catalog.validate(bad_tier0, elements, principles, evidence, checks, profile, proof_lines)
        self.assertTrue(any(f"{tier0_id}: tier0 rule must carry a Lean model" in e for e in errors))

        bad_null = dict(rules)
        bad_null[sample_id] = dict(rules[sample_id], tier="tier1", axiom=None)
        errors = catalog.validate(bad_null, elements, principles, evidence, checks, profile, proof_lines)
        self.assertTrue(any(f"{sample_id}: null axiom is permitted only in H3 or H4" in e for e in errors), errors)

        bad_review = dict(rules)
        bad_review[sample_id] = dict(rules[sample_id], tier="H3", axiom="REVIEW")
        errors = catalog.validate(bad_review, elements, principles, evidence, checks, profile, proof_lines)
        self.assertTrue(any(f"{sample_id}: axiom must be one of" in e for e in errors), errors)

    def test_abstract_models_distinguish_histories_from_direct_bounds(self):
        for rid in ("state-duplicate-submission", "state-undo-over-confirm", "state-modal-focus", "time-layout-shift"):
            with self.subTest(rule=rid):
                self.assertEqual(proof_ceiling(self.rules[rid]), "B")
                self.assertEqual(verification_calculus(self.rules[rid]), "deductive_falsifiable")
        for rid in ("space-no-overlap", "state-feedback-proximity", "state-aria-reference-integrity", "time-audio-separation"):
            with self.subTest(rule=rid):
                self.assertEqual(proof_ceiling(self.rules[rid]), "A")
                self.assertEqual(verification_calculus(self.rules[rid]), "deductive_falsifiable")

    def test_only_closed_product_checks_are_exhaustive(self):
        for rid, ceiling, calculus in (
            ("state-editing-history", "C", "deductive_falsifiable"),
            ("time-command-speed", "B", "inductive_empirical"),
            ("shape-edge-crossings", "A", "deductive_exhaustive"),
            ("state-target-size", "A", "deductive_exhaustive"),
        ):
            with self.subTest(rule=rid):
                self.assertEqual(proof_ceiling(self.rules[rid]), ceiling)
                self.assertEqual(verification_calculus(self.rules[rid]), calculus)

    def test_view_constitution_matches_proof_ceiling_and_livecheck_counts(self):
        (_, _, _, evidence, checks, rules), _, _ = catalog._catalog("default")
        decisions = load_decisions(catalog.GRAPH / "decisions.yaml", rules)
        looks = load_looks(catalog.GRAPH / "looks.yaml", decisions, evidence)
        by_rule = owners(decisions)
        md = build.view_constitution(rules, by_rule, looks, evidence, checks)
        live = [r for r in rules.values() if catalog.adopted(r)]
        for key in PROOF_CEILINGS:
            total = sum(1 for r in live if proof_ceiling(r) == key)
            self.assertIn(f"| `{key}` |", md)
            self.assertIn(f"| {total} |", md)
        live_count = len({rid for rid in LIVE_RULES if rid in by_rule})
        self.assertIn(f"| Automated by `livecheck` | {live_count} |", md)
        generic_count = sum(1 for r in live if "model" in r and r["model"]["via"] in GENERIC_TRACE_VIAS)
        self.assertIn(f"| Generic accounting wrappers | {generic_count} |", md)
        page_rules, look_rules, live_rules = automation_sets()
        page_auto = {rid for rid in page_rules if rid in by_rule}
        page_fail = len(page_auto & views_html.PAGECHECK_FAIL_RULES)
        page_review = len(page_auto - views_html.PAGECHECK_FAIL_RULES)
        ui_count = len({rid for rid in UI_MODEL_RULES if rid in by_rule})
        union_count = len((page_rules | look_rules | live_rules | UI_MODEL_RULES) & set(by_rule))
        self.assertIn(f"| Automated by `pagecheck` (FAIL-capable) | {page_fail} |", md)
        self.assertIn(f"| Automated by `pagecheck` (REVIEW-only) | {page_review} |", md)
        self.assertIn(f"| Automated by `ui_model` | {ui_count} |", md)
        self.assertIn(f"| Automated combined (unique) | {union_count} |", md)

    def test_ui_model_rules_match_emitted_literals(self):
        src = (catalog.ROOT / "tools" / "ui_model.py").read_text(encoding="utf-8")
        emitted = set(re.findall(r'rule="([a-z0-9-]+)"', src))
        self.assertEqual(UI_MODEL_RULES, emitted)
        self.assertTrue(UI_MODEL_RULES.issubset(set(self.rules)))


if __name__ == "__main__":
    unittest.main()
