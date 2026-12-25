"""Comprehensive robustness, fuzz, invariant, adversarial, precision, and stress tests."""
from __future__ import annotations

import asyncio
from contextlib import redirect_stdout
from copy import deepcopy
import importlib.util
from io import StringIO
import json
import math
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

import yaml

import axcheck
import catalog
import calculus
import ci_report
import cli
import cli_ops
import ledger
import livecheck
import mcp_server
import ontology
import pagecheck
import profile_checks
import test_browser


VALID_STATUSES = frozenset(("PASS", "FAIL", "REVIEW", "UNKNOWN"))
NEW_STATIC_AUDITS = frozenset((
    "scrollable-region-focusable",
    "dead-control",
    "silent-truncation",
    "reading-order-diverged",
    "tight-line-height",
    "wide-prose-measure",
    "cramped-line-box",
    "non-tabular-table-numbers",
    "missing-overscroll-containment",
))
ADVERSARIAL_VALUES = (
    None,
    0,
    -1,
    True,
    False,
    float("nan"),
    float("inf"),
    float("-inf"),
    1e308,
    "bad",
    [],
    {},
)


def _leaf_paths(obj, prefix=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _leaf_paths(v, (*prefix, k))
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            yield from _leaf_paths(v, (*prefix, idx))
    else:
        yield prefix


def _set_at(obj, path, value):
    cur = obj
    for key in path[:-1]:
        cur = cur[key]
    cur[path[-1]] = value


class ProfileChecksFuzzTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = yaml.safe_load((catalog.ROOT / "profiles" / "default.yaml").read_text(encoding="utf-8"))
        cls.rules = catalog.catalog("default")[-1]

    def test_empty_and_non_dict_profiles_never_crash(self):
        for bad_profile in ({}, {"type_roles": None}, {"viewing": "bad"}, {"colors": []}):
            for name, fn in profile_checks.PROFILE_CHECKS.items():
                try:
                    status, detail = fn(bad_profile)
                except profile_checks.UnknownInput:
                    continue
                self.assertIn(status, VALID_STATUSES, f"{name} returned {status!r}")
                self.assertIsInstance(detail, str, f"{name} detail not str")
            results = profile_checks.check_profile(bad_profile, self.rules)
            self.assertTrue(results)
            for status, rid, detail in results:
                self.assertIn(status, VALID_STATUSES, f"check_profile {rid}: {status!r}")
                self.assertIsInstance(detail, str)

    def test_single_key_adversarial_mutations(self):
        paths = list(_leaf_paths(self.profile))
        self.assertGreater(len(paths), 20)
        for path in paths:
            for bad_val in ADVERSARIAL_VALUES:
                mutated = deepcopy(self.profile)
                _set_at(mutated, path, bad_val)
                for name, fn in profile_checks.PROFILE_CHECKS.items():
                    try:
                        status, detail = fn(mutated)
                    except profile_checks.UnknownInput:
                        continue
                    self.assertIn(status, VALID_STATUSES, f"{name} at {path}={bad_val!r}: {status!r}")
                    self.assertIsInstance(detail, str, f"{name} at {path}={bad_val!r}: non-str detail")


class CalculiPropertyInvariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = catalog.load_bundle("default")
        cls.rules = cls.bundle["catalog"][-1]
        cls.rule_ids = sorted(rid for rid, r in cls.rules.items() if r.get("status", "adopted") == "adopted")
        cls.ont = ontology.load_ontology(cls.bundle["catalog"], cls.bundle["decisions"], cls.bundle["looks"])
        cls.caveat_ids = sorted(cls.ont["caveats"])

    def test_axiom_a11_fuzz_no_pass_without_evidence(self):
        rng = random.Random(2026)
        for trial in range(50):
            chosen = rng.sample(self.rule_ids, k=rng.randint(1, 12))
            measured = rng.sample(self.rule_ids, k=rng.randint(1, 20))
            caveats = rng.sample(self.caveat_ids, k=rng.randint(0, len(self.caveat_ids)))
            findings = [
                {"status": rng.choice(("REVIEW", "UNKNOWN")), "rule": rid, "where": f"div.el-{i}"}
                for i, rid in enumerate(chosen)
            ]
            ded = calculus.deduce_audit(
                self.ont,
                findings=findings,
                caveats=caveats,
                measured_rules=measured,
            )
            self.assertNotEqual(ded["verdict"], "verified", f"trial {trial} falsely verified")
            for rid, truth in ded["rule_truths"].items():
                self.assertNotEqual(truth, "PASS", f"trial {trial}: {rid} became PASS without evidence")

            ana = calculus.analogize_transfer(self.ont, failed_rules=chosen[:3], observed_rules=measured)
            for probe in ana["analogical_probes"]:
                self.assertEqual(probe["epistemic_status"], "UNKNOWN", f"trial {trial}: probe leaked status")

    def test_monotonicity_conflict_and_caveat_masking_invariants(self):
        rng = random.Random(202602)
        for trial in range(30):
            target = rng.choice(self.rule_ids)
            other = rng.sample(self.rule_ids, k=5)
            base_findings = [{"status": rng.choice(("REVIEW", "UNKNOWN")), "rule": r} for r in other]
            ded_fail = calculus.deduce_audit(
                self.ont,
                findings=[*base_findings, {"status": "FAIL", "rule": target}],
                measured_rules=[target, *other],
            )
            self.assertIn(ded_fail["rule_truths"][target], ("FAIL", "CONFLICT"))

            # Chrome FAIL + ledger pass must always yield CONFLICT.
            ded_conflict = calculus.deduce_audit(
                self.ont,
                findings=[{"status": "FAIL", "rule": target}],
                evidence_status={target: "pass"},
                measured_rules=[target],
            )
            self.assertEqual(ded_conflict["rule_truths"][target], "CONFLICT", f"trial {trial}")
            self.assertEqual(ded_conflict["verdict"], "conflict", f"trial {trial}")

            # Caveat masking downgrades PASS -> UNKNOWN and never upgrades UNKNOWN/FAIL -> PASS.
            cav = rng.choice(self.caveat_ids)
            masked_rules = self.ont["caveats"][cav].get("masks") or ()
            if masked_rules:
                mr = masked_rules[0]
                ded_masked = calculus.deduce_audit(
                    self.ont,
                    findings=[],
                    caveats=[cav],
                    evidence_status={mr: "pass"},
                    measured_rules=[mr],
                )
                self.assertEqual(ded_masked["rule_truths"][mr], "UNKNOWN", f"trial {trial}: {cav} failed to mask {mr}")
                ded_masked_fail = calculus.deduce_audit(
                    self.ont,
                    findings=[{"status": "FAIL", "rule": mr}],
                    caveats=[cav],
                    measured_rules=[mr],
                )
                self.assertEqual(ded_masked_fail["rule_truths"][mr], "FAIL", f"trial {trial}: {cav} hid FAIL on {mr}")

    def test_inductive_math_boundary_and_monotonicity_grid(self):
        for n in (0, 1, 2, 5, 10, 50, 500, 10000):
            ks = sorted({0, min(1, n), n // 2, max(0, n - 1), n})
            for k in ks:
                for alpha in (0.001, 0.01, 0.05, 0.2):
                    w_lo, w_hi = calculus.wilson_interval(k, n, z=calculus._norm_z(alpha))
                    cp_lo, cp_hi = calculus.clopper_pearson_interval(k, n, alpha=alpha)
                    for v in (w_lo, w_hi, cp_lo, cp_hi):
                        self.assertTrue(math.isfinite(v), f"non-finite for n={n}, k={k}, a={alpha}")
                        self.assertGreaterEqual(v, 0.0)
                        self.assertLessEqual(v, 1.0)
                    self.assertLessEqual(w_lo, w_hi)
                    self.assertLessEqual(cp_lo, cp_hi)
                    if n > 0:
                        p = k / n
                        self.assertLessEqual(cp_lo, p + 1e-12)
                        self.assertLessEqual(p, cp_hi + 1e-12)
                        self.assertLessEqual(w_lo, p + 1e-12)
                        self.assertLessEqual(p, w_hi + 1e-12)
                        # Mirror symmetry: CI(k, n) reflects CI(n - k, n) around 0.5.
                        w_mlo, w_mhi = calculus.wilson_interval(n - k, n, z=calculus._norm_z(alpha))
                        cp_mlo, cp_mhi = calculus.clopper_pearson_interval(n - k, n, alpha=alpha)
                        self.assertAlmostEqual(w_lo, 1.0 - w_mhi, places=9)
                        self.assertAlmostEqual(w_hi, 1.0 - w_mlo, places=9)
                        self.assertAlmostEqual(cp_lo, 1.0 - cp_mhi, places=9)
                        self.assertAlmostEqual(cp_hi, 1.0 - cp_mlo, places=9)

        prev = math.inf
        for n in (0, 1, 5, 20, 100, 1000):
            cur = calculus.zero_defect_upper_bound(n, alpha=0.05)
            self.assertLess(cur, prev)
            prev = cur

        for k_tests in (1, 2, 10, 100):
            for alpha in (0.001, 0.01, 0.05, 0.2):
                fw = calculus.family_wise_alpha(alpha, k_tests)
                self.assertGreater(fw["sidak_fwer"], 0.0)
                self.assertLessEqual(fw["sidak_fwer"], fw["bonferroni_upper"] + 1e-12)
                self.assertLessEqual(fw["sidak_adjusted_per_test"], alpha + 1e-12)

        for bad_call in (
            lambda: calculus.wilson_interval(5, 4),
            lambda: calculus.wilson_interval(-1, 4),
            lambda: calculus.wilson_interval(0, -1),
            lambda: calculus.clopper_pearson_interval(5, 4),
            lambda: calculus.clopper_pearson_interval(-1, 4),
            lambda: calculus.clopper_pearson_interval(1, 4, alpha=0.0),
            lambda: calculus.clopper_pearson_interval(1, 4, alpha=1.0),
            lambda: calculus.clopper_pearson_interval(1, 4, alpha=float("nan")),
            lambda: calculus.zero_defect_upper_bound(-1),
            lambda: calculus.zero_defect_upper_bound(5, alpha=0.0),
            lambda: calculus.zero_defect_upper_bound(5, alpha=1.0),
        ):
            with self.assertRaises(ValueError):
                bad_call()

    def test_abduction_empty_unknown_and_stress(self):
        empty = calculus.abduce_causes(self.ont, findings=[], clean_unmasked_rules=[])
        self.assertEqual(empty["hypotheses"], [])
        self.assertEqual(empty["unexplained_rules"], [])

        unknown = calculus.abduce_causes(
            self.ont,
            findings=[{"status": "FAIL", "rule": "fake-nonexistent-rule", "where": "div.x"}],
            clean_unmasked_rules=[],
        )
        # Non-catalogue rule IDs are ignored safely without crashing.
        self.assertEqual(unknown["hypotheses"], [])
        self.assertEqual(unknown["unexplained_rules"], [])

        many = self.rule_ids[:25]
        started = monotonic()
        stress = calculus.abduce_causes(
            self.ont,
            findings=[{"status": "FAIL", "rule": rid, "where": f"section.s-{i}"} for i, rid in enumerate(many)],
            clean_unmasked_rules=[],
        )
        elapsed = monotonic() - started
        self.assertLess(elapsed, 2.0)
        self.assertTrue(stress["hypotheses"])
        for hyp in stress["hypotheses"]:
            self.assertTrue(math.isfinite(hyp["model_bits"]))
            self.assertGreater(hyp["model_bits"], 0.0)
        json.dumps(stress, allow_nan=False)


class LedgerAdversarialIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bundle = catalog.load_bundle("default")
        cls.rules = bundle["catalog"][-1]
        cls.checks = bundle["catalog"][4]
        cls.decisions = bundle["decisions"]
        cls.methods = {rid: r["check"] for rid, r in cls.rules.items() if "check" in r}
        cls.book = cli_ops._selection(None, None, cls.rules, cls.checks, cls.decisions)["rules"]
        cls.active = [r for r in cls.book if r["id"] in ("color-contrast", "color-not-alone", "state-wrong-advice")]
        cls.current = {"page": "a" * 64, "brief": "b" * 64, "rules": "c" * 64, "mode": None, "steps": None}
        cls.wording = [r["title"] for r in cls.book]

    def _run_audit(self, source_dict, measured_findings=()):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "evidence.yaml"
            p.write_text(yaml.safe_dump(source_dict, sort_keys=False), encoding="utf-8")
            src = ledger.read(p, 1, self.rules, ())
        measured = {"findings": list(measured_findings), "counts": {"FAIL": 0, "REVIEW": 0, "UNKNOWN": 0}, "names": {}, "scope": "test"}
        return ledger.audit(self.active, [], [], self.book, self.wording, self.current, measured, [src], self.methods)

    def _status_of(self, report, rid):
        return next(r["status"] for r in report["rules"] if r["id"] == rid)

    def test_polish_only_evidence_rejected_and_not_counted(self):
        with TemporaryDirectory() as tmp:
            ev = Path(tmp) / "ev.yaml"
            ev.write_text("made_by: dev\nchecked_by: reviewer\nrecords: []\n", encoding="utf-8")
            for phrase in ("looks clean and modern", "polished layout, looks good and intuitive"):
                with self.assertRaises(ValueError):
                    ledger.record_entry(
                        ev, rule="color-not-alone", result="pass", where="main",
                        observed=phrase, method="manual inspection",
                        known_rules=self.rules, methods=self.methods,
                    )
            with self.assertRaises(ValueError):
                ledger.record_entry(
                    ev, rule="does-not-exist", result="pass", where="main",
                    observed="Measured element #x at 4.9:1", method="inspector",
                    known_rules=self.rules, methods=self.methods,
                )

        report = self._run_audit({
            "version": dict(self.current),
            "made_by": "Alice",
            "checked_by": "Bob",
            "records": [{
                "rule": "color-not-alone",
                "result": "pass",
                "where": "main",
                "observed": "looks clean and modern",
                "method": "visual check",
            }],
        })
        self.assertEqual(self._status_of(report, "color-not-alone"), "unverified")

    def test_self_signed_and_stale_hashes_never_verify(self):
        base_record = {
            "rule": "color-not-alone",
            "result": "pass",
            "where": ".status-badge",
            "observed": "Confirmed text label 'Paid' accompanies green dot on row #inv-42.",
            "method": "greyscale filter and DOM inspection",
        }
        self_signed = self._run_audit({
            "version": dict(self.current),
            "made_by": "Alice",
            "checked_by": "  alice  ",
            "records": [base_record],
        })
        self.assertEqual(self._status_of(self_signed, "color-not-alone"), "unverified")

        for key in ("page", "brief", "rules"):
            bad_ver = dict(self.current)
            bad_ver[key] = "0" * 64
            stale = self._run_audit({
                "version": bad_ver,
                "made_by": "Alice",
                "checked_by": "Bob",
                "records": [base_record],
            })
            self.assertEqual(self._status_of(stale, "color-not-alone"), "unverified", f"stale {key} accepted")

    def test_chrome_fail_overrules_pass_and_user_test_requires_people(self):
        overruled = self._run_audit(
            {
                "version": dict(self.current),
                "made_by": "Alice",
                "checked_by": "Bob",
                "records": [{
                    "rule": "color-contrast",
                    "result": "pass",
                    "where": "p.hero",
                    "observed": "Sampled hero paragraph text #222222 on #ffffff at 15.9:1 ratio.",
                    "method": "contrast meter",
                }],
            },
            measured_findings=[{"status": "FAIL", "rule": "color-contrast", "where": "p.hero", "observed": "2.0:1"}],
        )
        self.assertEqual(self._status_of(overruled, "color-contrast"), "failed")

        user_test_rule = next(r for r in self.book if self.methods.get(r["id"]) == "user-test" and r["level"] == "must")
        report = ledger.audit(
            [user_test_rule], [], [], self.book, self.wording, self.current,
            {"findings": [], "counts": {"FAIL": 0, "REVIEW": 0, "UNKNOWN": 0}, "names": {}, "scope": "test"},
            [ledger.read(self._write_temp_ev({
                "version": dict(self.current),
                "made_by": "Alice",
                "checked_by": "Bob",
                "records": [{
                    "rule": user_test_rule["id"],
                    "result": "pass",
                    "where": "form.checkout",
                    "observed": "All participants completed the checkout task without assistance on desktop.",
                    "method": "moderated session",
                    "people": 0,
                }],
            }), 1, self.rules, ())],
            self.methods,
        )
        self.assertEqual(self._status_of(report, user_test_rule["id"]), "unverified")

    def _write_temp_ev(self, data):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = Path(tmp.name) / "ev.yaml"
        p.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return p


class CIReportAndAXCheckRobustnessTests(unittest.TestCase):
    def test_xss_svg_unicode_and_nonfinite_coords_hardened(self):
        payload = '</script><img src=x onerror=alert(1)> " onmouseover="x <svg onload=alert(1)> \u202e中文🚀'
        report = {
            "scope": payload,
            "counts": {"FAIL": 1, "REVIEW": 1, "UNKNOWN": 0},
            "rules": {
                "color-contrast": {"title": payload, "level": "must", "tier": "tier1", "axiom": "A3", "url": "https://example.invalid"},
            },
            "observations": {
                "text_runs": [
                    {"where": "p.nan", "x": float("nan"), "y": 10, "w": 50, "h": 20},
                    {"where": "p.inf", "x": float("inf"), "y": 10, "w": 50, "h": 20},
                    {"where": "p.ninf", "x": float("-inf"), "y": 10, "w": 50, "h": 20},
                    {"where": "p.bool", "x": True, "y": False, "w": 50, "h": 20},
                    {"where": "p.neg", "x": -10, "y": -5, "w": 50, "h": 20},
                    {"where": "p.oob", "x": 5000, "y": 9000, "w": 50, "h": 20},
                ],
            },
            "findings": [
                {"status": "FAIL", "rule": "color-contrast", "where": payload, "observed": payload, "next": payload},
                "not-a-dict",
                {"status": "REVIEW", "rule": "color-contrast", "where": "p.nan", "observed": "NaN box"},
            ],
        }
        html_out = ci_report.render_html_report(report, payload, screenshot_b64='AAAA" onerror="alert(1)')
        lowered = html_out.lower()
        self.assertNotIn("<script", lowered)
        self.assertNotIn("<img src=x", lowered)
        self.assertNotIn('onmouseover="', lowered)
        self.assertNotIn("<svg onload", lowered)
        self.assertNotIn('" onerror="', lowered)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html_out)
        self.assertIn('data:image/png;base64,AAAA&quot; onerror=&quot;alert(1)', html_out)
        self.assertNotIn("NaN", html_out.split("<svg ")[1].split("</svg>")[0])
        self.assertNotIn("Infinity", html_out.split("<svg ")[1].split("</svg>")[0])
        self.assertIn("中文🚀", html_out)

        sarif = ci_report.to_sarif(report, payload, version="1.3.0")
        json.dumps(sarif, allow_nan=False)

    def test_cli_bad_baseline_and_existing_report_exit_2(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            page = root / "index.html"
            page.write_text("<!doctype html><html lang='en'><title>T</title><p>Hi</p></html>", encoding="utf-8")
            fake = {
                "scope": "s", "counts": {"FAIL": 0, "REVIEW": 0, "UNKNOWN": 0},
                "looks": [], "names": {}, "observations": {}, "findings": [],
            }
            for idx, body in enumerate(("{bad", "[1, 2]", "null")):
                bad_base = root / f"bad-{idx}.json"
                bad_base.write_text(body, encoding="utf-8")
                with patch.object(pagecheck, "inspect_page", return_value=dict(fake)):
                    buf = StringIO()
                    with redirect_stdout(buf):
                        code = cli.main(["check", str(page), "--baseline", str(bad_base), "--json"])
                    self.assertEqual(code, 2, f"baseline body {body!r} returned {code}")

            existing = root / "exists.html"
            existing.write_text("old", encoding="utf-8")
            with patch.object(pagecheck, "inspect_page", return_value=dict(fake)):
                buf = StringIO()
                with redirect_stdout(buf):
                    code = cli.main(["check", str(page), "--report", str(existing), "--json"])
                self.assertEqual(code, 2)
            self.assertEqual(existing.read_text(encoding="utf-8"), "old")

    def test_malformed_ax_tree_degrades_gracefully(self):
        for bad_nodes in (None, "bad", 123, [None, "x", {"role": 42, "name": [], "properties": ["bad", {"name": "focusable", "value": "no"}]}]):
            summary = axcheck.summarize_ax_nodes(bad_nodes)
            self.assertTrue(summary["available"])
            self.assertEqual(summary["unnamed_interactive"], [])

        async def _check_all():
            async def send_none(_method, _params=None):
                return None

            async def send_str(_method, _params=None):
                return "not-a-dict"

            async def send_boom(_method, _params=None):
                raise RuntimeError("CDP disconnected")

            async def send_odd_attrs(method, _params=None):
                if method == "Accessibility.getFullAXTree":
                    return {"nodes": [{"ignored": False, "role": {"value": "button"}, "name": {"value": ""}, "backendDOMNodeId": 7, "properties": [{"name": "focusable", "value": {"value": True}}]}]}
                return {"node": {"localName": "button", "attributes": ["id"]}}

            for fn in (send_none, send_str, send_boom):
                res = await axcheck.inspect_ax_tree(fn)
                self.assertFalse(res["available"])

            res_odd = await axcheck.inspect_ax_tree(send_odd_attrs)
            self.assertTrue(res_odd["available"])
            self.assertEqual(len(res_odd["unnamed_interactive"]), 1)
            self.assertIn("button [ax:button:7]", res_odd["unnamed_interactive"][0]["where"])

        asyncio.run(_check_all())


class MCPServerFuzzTests(unittest.TestCase):
    def test_adversarial_jsonrpc_stream_recovers_cleanly(self):
        lines = [
            "{bad json",
            "123",
            '"hi"',
            "[]",
            "null",
            json.dumps({"jsonrpc": "1.0", "id": 1, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "nonexistent/method"}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": [1, 2]}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": "bad"}),
            json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "no_such_tool"}}),
            json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "rules_for_brief", "arguments": [1]}}),
            json.dumps({"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "explain_rules", "arguments": {"rules": 123}}}),
            json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "query_ontology", "arguments": {"sample_size": "bad"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "query_ontology", "arguments": {"family_wise_alpha": {"per_test_alpha": "nan", "num_tests": -5}}}}),
            json.dumps({"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "check_page", "arguments": {"target": "x.html", "steps": "s.yaml", "live": False}}}),
            json.dumps({"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "audit_status", "arguments": {"target": "x.html", "validate_only": True}}}),
            json.dumps({"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "rules_for_brief", "arguments": {"brief_path": "definitely-missing-brief.yaml"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 99, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 100, "method": "tools/call", "params": {"name": "query_ontology", "arguments": {"validate": True}}}),
        ]
        out = StringIO()
        code = mcp_server.main(StringIO("\n".join(lines) + "\n"), out)
        self.assertEqual(code, 0)
        responses = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        # 21 lines - 1 notification = 20 responses.
        self.assertEqual(len(responses), 20)
        by_id = {r["id"]: r for r in responses if r.get("id") is not None}
        for bad_id in (1, 2, 3, 4, 5):
            self.assertIn("error", by_id[bad_id], f"id {bad_id}: {by_id[bad_id]}")
        for bad_tool_id in (6, 7, 8, 9, 10, 11, 12, 13):
            self.assertTrue(by_id[bad_tool_id]["result"]["isError"], f"id {bad_tool_id}: {by_id[bad_tool_id]}")
        self.assertEqual(by_id[99]["result"], {})
        val_payload = json.loads(by_id[100]["result"]["content"][0]["text"])
        self.assertTrue(val_payload["ok"])


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Install Playwright and Chrome for browser robustness tests")
class BrowserPrecisionAndStressTests(unittest.TestCase):
    PROFILE = {"targets": {"pointer_min": 24, "touch_min": 44}}

    @classmethod
    def setUpClass(cls):
        cls.wait, cls.browser = test_browser.shared_chrome()
        cls.bounds = pagecheck.limits(cls.PROFILE["targets"])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site = Path(tmp.name).resolve()

    def _write(self, name: str, content: str | bytes) -> Path:
        p = self.site / name
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
        return p

    def test_static_precision_zero_false_positives_on_valid_modern_page(self):
        page = self._write("clean.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Clean Modern Page</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
  html, body { margin: 0; padding: 16px; background: #fff; color: #111827; font: 16px/1.5 Arial, sans-serif; }
  main { max-width: 60ch; }
  .ellip { width: 140px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .clamp { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .scroll-a { max-height: 80px; width: 240px; overflow: auto; border: 1px solid #475569; padding: 8px; }
  .scroll-b { max-height: 80px; width: 240px; overflow: auto; border: 1px solid #475569; padding: 8px; }
  table { border-collapse: collapse; margin: 12px 0; }
  td, th { padding: 4px 10px; border: 1px solid #cbd5e1; font-variant-numeric: tabular-nums; }
  .row { display: flex; gap: 12px; margin: 12px 0; }
  button { padding: 8px 14px; background: #fff; color: #111827; border: 1px solid #334155; }
  dialog { position: static; max-height: 120px; width: 260px; overflow: auto; overscroll-behavior: contain; border: 1px solid #334155; padding: 8px; }
</style>
</head>
<body>
  <main>
    <h1>Clean Page</h1>
    <p>This paragraph is well-spaced, uses comfortable line height, and stays comfortably within sixty characters per line for easy reading across viewports.</p>
    <div class="ellip" title="Full sentence revealed on hover for users">Full sentence revealed on hover for users</div>
    <button type="button" aria-expanded="false">Expand summary</button>
    <div aria-expanded="false">
      <div class="clamp">Line one of an expandable card summary. Line two continues the description cleanly. Line three is hidden until expanded by the user.</div>
    </div>
    <div class="scroll-a" tabindex="0">
      <p>Scrollable line 1</p><p>Scrollable line 2</p><p>Scrollable line 3</p><p>Scrollable line 4</p>
    </div>
    <div class="scroll-b">
      <p>Line 1</p><p>Line 2</p><button type="button">Action inside scroll region</button><p>Line 3</p><p>Line 4</p>
    </div>
    <div class="row">
      <a href="#section-1">Jump to section 1</a>
      <button type="button">Save changes</button>
    </div>
    <table>
      <thead><tr><th>Item</th><th>Amount</th></tr></thead>
      <tbody>
        <tr><td>Alpha</td><td>10.00</td></tr>
        <tr><td>Beta</td><td>25.50</td></tr>
        <tr><td>Gamma</td><td>100.25</td></tr>
        <tr><td>Delta</td><td>4.75</td></tr>
      </tbody>
    </table>
    <dialog open tabindex="0">
      <h2>Dialog heading</h2>
      <p>Dialog row 1</p><p>Dialog row 2</p><p>Dialog row 3</p><p>Dialog row 4</p><p>Dialog row 5</p>
    </dialog>
    <section id="section-1"><h2>Section 1</h2><p>Target anchor exists.</p></section>
  </main>
</body></html>""")
        report = self.wait(pagecheck._inspect(self.browser, pagecheck._source(str(page), None), self.bounds))
        fails = [f for f in report["findings"] if f["status"] == "FAIL"]
        self.assertEqual(fails, [], f"unexpected FAIL findings: {fails}")
        new_hits = [f for f in report["findings"] if f.get("audit") in NEW_STATIC_AUDITS]
        self.assertEqual(new_hits, [], f"unexpected false positives in new static checks: {new_hits}")

    def test_static_stress_malformed_deep_large_unicode_dom_and_size_limit(self):
        nested_open = "<div>" * 40
        nested_close = "</div>" * 40
        items = "".join(f"<li>Item {i}</li>" for i in range(1200))
        page = self._write("hostile.html", f"""<!doctype html>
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
""")
        started = monotonic()
        report = self.wait(pagecheck._inspect(self.browser, pagecheck._source(str(page), None), self.bounds))
        elapsed = monotonic() - started
        self.assertLess(elapsed, 20.0)
        json.dumps(report, allow_nan=False)

        huge = self._write("huge.html", b"<!doctype html>" + (b"a" * (pagecheck.HTML_LIMIT + 1024)))
        with self.assertRaises(ValueError):
            pagecheck._source(str(huge), None)

    def test_live_hostile_spa_uncaught_js_error_and_cls_detection(self):
        page = self._write("hostile_spa.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Hostile SPA</title>
<meta name="viewport" content="width=device-width">
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; }
  main { padding: 16px; }
</style>
</head>
<body>
  <main id="app">
    <h1>Main content</h1>
    <div style="height:500px;background:#e2e8f0;padding:16px">Important tall content block that will shift sharply downward without user input.</div>
  </main>
  <script>
    setTimeout(() => { throw new Error("hostile boom"); }, 10);
    requestAnimationFrame(() => {
      setTimeout(() => {
        const banner = document.createElement('div');
        banner.style.cssText = 'height:350px;background:#fef3c7;border:1px solid #d97706;';
        banner.textContent = 'Late injected banner';
        const app = document.getElementById('app');
        app.insertBefore(banner, app.firstChild);
      }, 40);
    });
  </script>
</body></html>""")
        report = self.wait(livecheck._inspect_live_async(str(page), self.bounds, browser=self.browser))
        self.assertTrue(report["live"])
        audits = {(f["rule"], f.get("audit"), f["status"]) for f in report["findings"]}
        self.assertIn(("time-layout-shift", "layout-shift-live", "FAIL"), audits)

    def test_live_precision_respecting_reduced_motion_and_reduced_transparency(self):
        page = self._write("respectful.html", """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Respectful Media Queries</title>
<meta name="viewport" content="width=device-width">
<style>
  html, body { margin: 0; background: #fff; color: #111; font: 16px/1.5 Arial; }
  @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
  .spin { animation: spin 2s linear infinite; display: inline-block; padding: 8px; }
  .glass { backdrop-filter: blur(8px); background: rgba(255,255,255,0.6); padding: 8px; }
  @media (prefers-reduced-motion: reduce) {
    .spin { animation: none !important; }
  }
  @media (prefers-reduced-transparency: reduce) {
    .glass { backdrop-filter: none !important; background: #ffffff !important; }
  }
</style>
</head>
<body>
  <main>
    <div class="spin">Spinner</div>
    <div class="glass">Card</div>
  </main>
</body></html>""")
        report = self.wait(livecheck._inspect_live_async(str(page), self.bounds, browser=self.browser))
        audit_ids = {f.get("audit") for f in report["findings"]}
        self.assertNotIn("motion-not-reduced", audit_ids)
        self.assertNotIn("unbacked-transparency", audit_ids)

    def test_live_invalid_steps_yaml_rejected(self):
        bad_cases = (
            "not a list",
            "- just a string",
            "- name: ok\n  bogus: 1\n  wait_ms: 10",
            "- name: '   '\n  wait_ms: 10",
            "- name: no-action",
            "- name: bad-fill\n  fill: '#x'",
            "- name: neg-wait\n  wait_ms: -1",
            "- name: huge-wait\n  wait_ms: 10001",
        )
        for idx, body in enumerate(bad_cases):
            p = self._write(f"bad-steps-{idx}.yaml", body)
            with self.assertRaises(ValueError, msg=f"case {idx} accepted: {body!r}"):
                livecheck.load_steps(str(p))


if __name__ == "__main__":
    unittest.main()
