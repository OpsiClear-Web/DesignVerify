"""Deductive, inductive, abductive, and analogical calculi over the DesignVerify ontology.

Pure-stdlib reasoning layer separating four complementary calculi:
- Deductive calculus: 4-valued epistemic truth lattice (CONFLICT > FAIL > UNKNOWN > PASS),
  REVIEW -> UNKNOWN (Axiom A1.1), NO_FAULT_OBSERVED != PASS, caveat masking, scope proof
  chains, and transitive prerequisite propagation.
- Inductive calculus: Wilson & exact Clopper-Pearson intervals, conjugate Beta-Binomial
  posteriors, zero-defect bounds, pessimistic semimeasure coverage closure, style-cluster
  effective counts, Sidak/Bonferroni family-wise error, sample-size planning, and Gate 4.
- Abductive calculus: subset-minimal hitting-set (HS-tree) root-cause search with
  lexicographic consistency filtering (conjunctive + disjunctive refutation), zero-magic-
  constant Kraft-valid two-part MDL bits, shared-element compression, residuals, and VoI.
- Analogical calculus: Gentner structure-mapping over typed ontology relations
  (Lean theorems, mechanisms, principles, axiom) with zero magic weights, explicit
  `breaks_where` boundaries, and strict epistemic separation (analogical probes are
  always UNKNOWN, never PASS or FAIL).
"""
from __future__ import annotations

from itertools import chain
import math
import re

import intent
from decisions import scope_label, select
from ontology import transitive_downstream
from primitives import wilson as _measure_wilson
from tbox import TIER_ORDER


TRUTHS = ("PASS", "FAIL", "UNKNOWN", "CONFLICT")
AUTO_STATUSES = ("FAIL", "REVIEW", "UNKNOWN", "NO_FAULT_OBSERVED")
_AND_RANK = {"PASS": 0, "UNKNOWN": 1, "FAIL": 2, "CONFLICT": 3}
_NODE_SUFFIX = re.compile(r"\s+\[childNodes\[\d+\]\]$")


# =====================================================================
# 1. DEDUCTIVE CALCULUS (4-valued epistemic logic & closure)
# =====================================================================

def _check_truth(value: str) -> str:
    if value not in TRUTHS:
        raise ValueError(f"Expected epistemic truth in {TRUTHS}, got {value!r}")
    return value


def truth_and(a: str, b: str) -> str:
    """Exact 4-valued epistemic conjunction: CONFLICT > FAIL > UNKNOWN > PASS."""
    _check_truth(a)
    _check_truth(b)
    return a if _AND_RANK[a] >= _AND_RANK[b] else b


def aggregate_truth(values) -> str:
    """Fold epistemic conjunction over findings. Empty evidence is UNKNOWN, never PASS."""
    items = list(values)
    if not items:
        return "UNKNOWN"
    acc = _check_truth(items[0])
    for val in items[1:]:
        acc = truth_and(acc, val)
    return acc


def truth_combine(auto_truth: str, doc_truth: str) -> str:
    """Symmetric evidence revision between two independent channels (e.g. Chrome vs ledger)."""
    _check_truth(auto_truth)
    _check_truth(doc_truth)
    if "CONFLICT" in (auto_truth, doc_truth):
        return "CONFLICT"
    if (auto_truth, doc_truth) in (("FAIL", "PASS"), ("PASS", "FAIL")):
        return "CONFLICT"
    if "FAIL" in (auto_truth, doc_truth):
        return "FAIL"
    if "PASS" in (auto_truth, doc_truth):
        return "PASS"
    return "UNKNOWN"


def truth_mask(truth: str, masked: bool) -> str:
    """An active observation caveat prevents certifying PASS, while preserving FAIL/CONFLICT."""
    _check_truth(truth)
    if masked and truth == "PASS":
        return "UNKNOWN"
    return truth


def apply_masking(rule_truths: dict[str, str], active_caveats, ontology) -> tuple[dict[str, str], list[dict]]:
    """Apply caveat masking rules from ontology.yaml to a rule-truth mapping."""
    caveat_map = ontology["caveats"]
    caveat_list = sorted(set(active_caveats or ()))
    masked_by = {}
    for cav in caveat_list:
        spec = caveat_map.get(cav)
        if not spec:
            continue
        for rid in spec.get("masks") or ():
            masked_by.setdefault(rid, []).append(cav)

    out = dict(rule_truths)
    derivations = []
    for rid, truth in sorted(out.items()):
        if rid in masked_by:
            new_truth = truth_mask(truth, True)
            if new_truth != truth:
                out[rid] = new_truth
                derivations.append({
                    "rule": rid,
                    "from": truth,
                    "to": new_truth,
                    "caveats": masked_by[rid],
                    "reason": f"Masked by active caveat(s): {', '.join(masked_by[rid])}",
                })
    return out, derivations


def deduce_scope_closure(context: dict, decisions, looks: dict, ontology=None) -> dict:
    """Compute active/conditional/outside scope closure with explicit proof chains."""
    selected = select(context, decisions)
    chains = []
    active_rules = set()
    conditional_rules = set()
    outside_rules = set()
    active_scopes = set()
    active_looks = list(context.get("look") or ())
    implied_map = {
        look_id: look["set_by"]
        for look_id, look in sorted((looks or {}).items())
        if look.get("set_by")
    }

    for dec in selected:
        when = dec.get("when")
        status = dec["status"]
        if when is None:
            premise = "universal"
        elif when.startswith("look:"):
            look_id = when[5:]
            if look_id in implied_map and status == "active":
                field, _, val = implied_map[look_id].partition(":")
                if context.get(field) == val:
                    premise = f"context.{field}={val} -> look:{look_id}"
                else:
                    premise = f"brief.look includes {look_id}"
            else:
                premise = f"brief.look {'includes' if status == 'active' else 'omits'} {look_id}"
        elif ":" in when:
            field, _, val = when.partition(":")
            actual = context.get(field)
            premise = f"context.{field}={actual!r} {'==' if status == 'active' else '!=' if status == 'outside' else '?'} {val!r}"
        elif when == "pointer":
            premise = f"context.input={context.get('input', [])}"
        elif when == "professional":
            premise = f"context.audience={context.get('audience')!r}"
        else:
            premise = dec["reason"]

        if status == "active":
            active_scopes.add(when or "universal")
            active_rules.update(dec["rules"])
        elif status == "conditional":
            conditional_rules.update(dec["rules"])
        else:
            outside_rules.update(dec["rules"])

        chains.append({
            "decision": dec["id"],
            "scope": when or "universal",
            "scope_label": scope_label(when),
            "status": status,
            "chain": f"{premise} -> decision:{dec['id']} ({len(dec['rules'])} rules)",
            "rules": list(dec["rules"]),
        })

    def matches_scope(scope):
        # Bare selectors include features implied by the product or task, not just declared ones.
        if ":" not in scope:
            return scope in active_scopes
        field, _, value = scope.partition(":")
        return value in active_looks if field == "look" else context.get(field) == value

    matched_tensions = []
    seen = set()
    tension_sources = ontology["tensions"] if ontology else [
        {
            "scope": f"look:{look_id}",
            "rules": list(look.get("watch") or ()),
            "reason": f"Declared look {look['name']} commonly risks these rules.",
            "source": f"looks:{look_id}",
        }
        for look_id, look in sorted((looks or {}).items())
    ]
    for tension in tension_sources:
        scope = tension["scope"]
        if scope not in seen and matches_scope(scope):
            seen.add(scope)
            matched_tensions.append(tension)

    # Include TBox property-chain derived tensions for active scopes without duplicating look watch lists.
    if ontology and ontology.get("closure"):
        already_rules = {
            (t["scope"], rid) for t in matched_tensions for rid in t.get("rules") or ()
        }
        look_rules_seen = {
            rid for t in matched_tensions if t["scope"].startswith("look:") for rid in t.get("rules") or ()
        }
        derived_by_scope: dict[str, dict] = {}
        for item in ontology["closure"].get("derived") or ():
            pred, scope, rid = item["fact"]
            if pred != "tensions_with" or not matches_scope(scope):
                continue
            if (scope, rid) in already_rules or rid in look_rules_seen:
                continue
            bucket = derived_by_scope.setdefault(scope, {
                "scope": scope,
                "rules": [],
                "reason": item.get("reason") or f"Derived via {item['rule']}.",
                "source": f"closure:{item['rule']}",
                "derived_by": item["rule"],
            })
            if rid not in bucket["rules"]:
                bucket["rules"].append(rid)
        for scope in sorted(derived_by_scope):
            matched_tensions.append(derived_by_scope[scope])

    return {
        "active_rules": sorted(active_rules),
        "conditional_rules": sorted(conditional_rules),
        "outside_rules": sorted(outside_rules),
        "active_looks": active_looks,
        "tensions": matched_tensions,
        "derivations": chains,
    }


def deduce_audit(
    ontology,
    findings=(),
    caveats=(),
    *,
    context=None,
    decisions=None,
    looks=None,
    evidence_status=None,
    measured_rules=None,
    exhaustive_rules=(),
) -> dict:
    """Run sound 4-valued deductive evaluation (Axiom A1.1: REVIEW and NO_FAULT_OBSERVED != PASS)."""
    if not isinstance(findings, list):
        findings = list(findings or ())
    rules_map = ontology["entities"]["rules"]
    exhaustive_set = set(exhaustive_rules or ())
    active_caveats = sorted(set(caveats or ()))
    masked_rules = {
        rid
        for cav in active_caveats
        for rid in (ontology["caveats"].get(cav, {}).get("masks") or ())
    }

    auto_findings: dict[str, list[str]] = {}
    for row in findings:
        rid = row.get("rule")
        if not rid or rid not in rules_map:
            continue
        status = row.get("status")
        if status in ("FAIL", "REVIEW", "UNKNOWN"):
            auto_findings.setdefault(rid, []).append(status)

    measured_set = {rid for rid in (measured_rules or ()) if rid in rules_map}
    auto_status: dict[str, str] = {}
    auto_truth: dict[str, str] = {}

    for rid in sorted(measured_set | set(auto_findings)):
        statuses = auto_findings.get(rid, [])
        if "FAIL" in statuses:
            auto_status[rid] = "FAIL"
            auto_truth[rid] = "FAIL"
        elif "REVIEW" in statuses:
            # Axiom A1.1: REVIEW never drops silently and never passes.
            auto_status[rid] = "REVIEW"
            auto_truth[rid] = "UNKNOWN"
        elif "UNKNOWN" in statuses or rid in masked_rules:
            auto_status[rid] = "UNKNOWN"
            auto_truth[rid] = "UNKNOWN"
        else:
            auto_status[rid] = "NO_FAULT_OBSERVED"
            # Static/partial auto checks never prove whole-rule PASS without exhaustive scope or ledger evidence.
            auto_truth[rid] = "PASS" if rid in exhaustive_set else "UNKNOWN"

    clean_unmasked_auto = sorted(
        rid for rid, st in auto_status.items()
        if st == "NO_FAULT_OBSERVED" and rid not in masked_rules
    )

    doc_truth: dict[str, str] = {}
    for rid, status in (evidence_status or {}).items():
        if rid not in rules_map:
            continue
        if status in ("verified", "pass", "PASS"):
            doc_truth[rid] = "PASS"
        elif status in ("failed", "fail", "FAIL"):
            doc_truth[rid] = "FAIL"
        else:
            doc_truth[rid] = "UNKNOWN"

    combined: dict[str, str] = {}
    conflicts = []
    all_seen = sorted(set(auto_truth) | set(doc_truth))
    for rid in all_seen:
        a = auto_truth.get(rid, "UNKNOWN")
        d = doc_truth.get(rid, "UNKNOWN")
        c = truth_combine(a, d)
        combined[rid] = c
        if c == "CONFLICT":
            conflicts.append({
                "kind": "evidence_conflict",
                "rule": rid,
                "auto": a,
                "evidence": d,
                "reason": f"Automated check reported {a} while recorded evidence reported {d}.",
            })

    masked_truths, masking_derivations = apply_masking(combined, active_caveats, ontology)

    scope_closure = None
    if context is not None and decisions is not None:
        looks_map = looks if looks is not None else ontology["entities"]["looks"]
        scope_closure = deduce_scope_closure(context, decisions, looks_map, ontology)
        for look_id in scope_closure["active_looks"]:
            look = looks_map.get(look_id)
            if not look:
                continue
            claim_rule = look["claim"]
            if masked_truths.get(claim_rule) == "FAIL":
                conflicts.append({
                    "kind": "look_claim_contradiction",
                    "look": look_id,
                    "rule": claim_rule,
                    "reason": f"Brief claims look:{look_id}, but its claim rule {claim_rule} failed.",
                })

    failed_rules = sorted(rid for rid, t in masked_truths.items() if t == "FAIL")
    conflict_rules = sorted(rid for rid, t in masked_truths.items() if t == "CONFLICT")
    unknown_rules = sorted(rid for rid, t in masked_truths.items() if t == "UNKNOWN")
    passed_rules = sorted(rid for rid, t in masked_truths.items() if t == "PASS")
    review_rules = sorted(rid for rid, st in auto_status.items() if st == "REVIEW")

    downstream = transitive_downstream(ontology, failed_rules)

    proof_traces = []
    for conflict in conflicts:
        if conflict["kind"] == "evidence_conflict":
            proof_traces.append({
                "kind": "evidence_conflict",
                "conclusion": [conflict["rule"], "CONFLICT"],
                "rule": "truth_combine",
                "premises": [
                    ["auto", conflict["rule"], conflict["auto"]],
                    ["evidence", conflict["rule"], conflict["evidence"]],
                ],
            })
        elif conflict["kind"] == "look_claim_contradiction":
            proof_traces.append({
                "kind": "look_claim_contradiction",
                "conclusion": [conflict["look"], "CONTRADICTED"],
                "rule": "look_claim_honesty",
                "premises": [
                    ["active_look", conflict["look"]],
                    ["claims", conflict["look"], conflict["rule"]],
                    ["rule_truth", conflict["rule"], "FAIL"],
                ],
            })
    for deriv in masking_derivations:
        proof_traces.append({
            "kind": "caveat_masking",
            "conclusion": [deriv["rule"], deriv["to"]],
            "rule": "truth_mask",
            "premises": [
                ["prior_truth", deriv["rule"], deriv["from"]],
                *([["masks", cav, deriv["rule"]] for cav in deriv["caveats"]]),
            ],
        })
    for tgt, chain_list in sorted(downstream.items()):
        shortest = min(chain_list, key=len)
        premises = [
            ["entails_prerequisite", shortest[i], shortest[i + 1]]
            for i in range(len(shortest) - 1)
        ]
        proof_traces.append({
            "kind": "prerequisite_compromise",
            "conclusion": [tgt, "COMPROMISED"],
            "rule": "transitive-prerequisite-compromise",
            "premises": [["rule_truth", shortest[0], "FAIL"], *premises],
        })

    verdict_pool = scope_closure["active_rules"] if scope_closure is not None else all_seen
    must_statuses = [
        masked_truths.get(rid, "UNKNOWN")
        for rid in verdict_pool
        if rules_map.get(rid, {}).get("level") == "must"
    ]
    if conflicts or "CONFLICT" in must_statuses:
        verdict = "conflict"
    elif "FAIL" in must_statuses:
        verdict = "failed"
    elif must_statuses and all(s == "PASS" for s in must_statuses):
        verdict = "verified"
    else:
        verdict = "unverified"

    return {
        "verdict": verdict,
        "findings": findings,
        "rule_truths": masked_truths,
        "auto_status": auto_status,
        "clean_unmasked_auto": clean_unmasked_auto,
        "counts": {
            "CONFLICT": len(conflict_rules),
            "FAIL": len(failed_rules),
            "UNKNOWN": len(unknown_rules),
            "PASS": len(passed_rules),
            "REVIEW": len(review_rules),
        },
        "failed_rules": failed_rules,
        "review_rules": review_rules,
        "conflict_rules": conflict_rules,
        "unknown_rules": unknown_rules,
        "passed_rules": passed_rules,
        "conflicts": conflicts,
        "active_caveats": active_caveats,
        "masking": masking_derivations,
        "compromised_downstream": downstream,
        "proof_traces": proof_traces,
        "scope_closure": scope_closure,
    }


# =====================================================================
# 2. INDUCTIVE CALCULUS (finite-sample, cluster-aware & FWER bounds)
# =====================================================================

def _betacf(x: float, a: float, b: float) -> float:
    """Modified Lentz continued fraction for the regularized incomplete beta function."""
    fpmin = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, 201):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c

        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    return h


def _regularized_incomplete_beta(x: float, a: float, b: float) -> float:
    """Exact pure-stdlib regularized incomplete beta I_x(a, b) for x in [0, 1], a,b > 0."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    front = math.exp(a * math.log(x) + b * math.log(1.0 - x) - lbeta)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(x, a, b) / a
    return 1.0 - front * _betacf(1.0 - x, b, a) / b


def _beta_quantile(p: float, a: float, b: float) -> float:
    """Bisection inverse of I_x(a, b) = p to < 1e-11 precision."""
    if p <= 0.0:
        return 0.0
    if p >= 1.0:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if _regularized_incomplete_beta(mid, a, b) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-12:
            break
    return 0.5 * (lo + hi)


def _norm_z(alpha: float) -> float:
    """Inverse standard normal z_{1 - alpha/2} via Peter Acklam's rational approximation."""
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must lie strictly in (0, 1)")
    p = 1.0 - alpha / 2.0
    if abs(alpha - 0.05) < 1e-12:
        return 1.959963984540054
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00)
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        )
    if p > phigh:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        )
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
        (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    )


def wilson_interval(successes: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Wilson score interval delegating to measure.wilson, safely returning (0, 1) at n == 0."""
    if n < 0 or successes < 0 or successes > n:
        raise ValueError(f"Expected 0 <= successes <= n, got {successes}, {n}")
    if n == 0:
        return (0.0, 1.0)
    return _measure_wilson(successes, n, z=z)


def clopper_pearson_interval(successes: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Exact conservative finite-sample Clopper-Pearson binomial confidence interval."""
    if n < 0 or successes < 0 or successes > n:
        raise ValueError(f"Expected 0 <= successes <= n, got {successes}, {n}")
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must lie strictly in (0, 1)")
    if n == 0:
        return (0.0, 1.0)
    lo = 0.0 if successes == 0 else _beta_quantile(alpha / 2.0, float(successes), float(n - successes + 1))
    hi = 1.0 if successes == n else _beta_quantile(1.0 - alpha / 2.0, float(successes + 1), float(n - successes))
    return (lo, hi)


def zero_defect_upper_bound(n: int, alpha: float = 0.05) -> float:
    """One-sided upper bound on defect rate when 0 faults are observed in n independent trials."""
    if n < 0:
        raise ValueError("n must be non-negative")
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must lie strictly in (0, 1)")
    return 1.0 if n == 0 else 1.0 - alpha ** (1.0 / n)


def family_wise_alpha(per_test_alpha: float, num_tests: int) -> dict:
    """Exact Sidak and Bonferroni family-wise error rate for K simultaneous empirical tests."""
    if not (0.0 < per_test_alpha < 1.0):
        raise ValueError("per_test_alpha must lie strictly in (0, 1)")
    if type(num_tests) is not int or num_tests < 1:
        raise ValueError("num_tests must be a positive integer")
    sidak_fwer = 1.0 - (1.0 - per_test_alpha) ** num_tests
    bonferroni = min(1.0, per_test_alpha * num_tests)
    sidak_adjusted = 1.0 - (1.0 - per_test_alpha) ** (1.0 / num_tests)
    return {
        "per_test_alpha": per_test_alpha,
        "num_tests": num_tests,
        "sidak_fwer": sidak_fwer,
        "bonferroni_upper": bonferroni,
        "sidak_adjusted_per_test": sidak_adjusted,
    }


def effective_sample_size_weights(weights) -> float:
    """Kish's effective sample size: (sum w_i)^2 / sum(w_i^2) for finite non-negative weights."""
    items = list(weights)
    if not items:
        raise ValueError("weights must be non-empty")
    total = 0.0
    total_sq = 0.0
    for w in items:
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or w < 0.0:
            raise ValueError(f"Expected finite non-negative weight, got {w!r}")
        fw = float(w)
        total += fw
        total_sq += fw * fw
    if total_sq <= 0.0:
        raise ValueError("weights must have positive sum")
    return (total * total) / total_sq


def effective_sample_size_clustered(cluster_sizes, icc: float) -> float:
    """Clustered effective sample size: sum(m_g / (1 + (m_g - 1) * icc)) for positive cluster sizes."""
    items = list(cluster_sizes)
    if not items:
        raise ValueError("cluster_sizes must be non-empty")
    if isinstance(icc, bool) or not isinstance(icc, (int, float)) or not math.isfinite(icc) or not (0.0 <= icc <= 1.0):
        raise ValueError(f"icc must lie in [0, 1], got {icc!r}")
    f_icc = float(icc)
    n_eff = 0.0
    for m in items:
        if type(m) is not int or m < 1:
            raise ValueError(f"Expected positive integer cluster size, got {m!r}")
        n_eff += m / (1.0 + (m - 1) * f_icc)
    return n_eff


def beta_posterior(
    successes: int,
    n: int,
    alpha0: float = 1.0,
    beta0: float = 1.0,
    threshold: float = 0.9,
    alpha: float = 0.05,
) -> dict:
    """Exact conjugate Beta-Binomial posterior update with tail risk below threshold."""
    if n < 0 or successes < 0 or successes > n:
        raise ValueError(f"Expected 0 <= successes <= n, got {successes}, {n}")
    if alpha0 <= 0.0 or beta0 <= 0.0:
        raise ValueError("Prior parameters alpha0 and beta0 must be positive")
    if not (0.0 <= threshold <= 1.0):
        raise ValueError("threshold must lie in [0, 1]")
    a_post = alpha0 + successes
    b_post = beta0 + (n - successes)
    total = a_post + b_post
    mean = a_post / total
    variance = (a_post * b_post) / (total * total * (total + 1.0))
    lo = _beta_quantile(alpha / 2.0, a_post, b_post)
    hi = _beta_quantile(1.0 - alpha / 2.0, a_post, b_post)
    risk = _regularized_incomplete_beta(threshold, a_post, b_post)
    return {
        "alpha": a_post,
        "beta": b_post,
        "mean": mean,
        "variance": variance,
        "credible_interval": (lo, hi),
        "threshold": threshold,
        "risk_below_threshold": risk,
    }


def min_sample_size(
    minimum: float,
    margin: float = 0.0,
    max_interval_width: float | None = None,
    alpha: float = 0.05,
    assumed_rate: float = 1.0,
) -> dict:
    """Compute exact smallest n meeting Wilson (and Clopper-Pearson) feasibility targets."""
    if not (0.0 < minimum <= 1.0):
        raise ValueError("minimum must lie in (0, 1]")
    if not (0.0 <= margin < minimum):
        raise ValueError("margin must be nonnegative and below minimum")
    if max_interval_width is not None and not (0.0 < max_interval_width <= 1.0):
        raise ValueError("max_interval_width must lie in (0, 1]")
    if not (0.0 < assumed_rate <= 1.0):
        raise ValueError("assumed_rate must lie in (0, 1]")

    z = _norm_z(alpha)
    target_lo = minimum - margin

    def ok(interval: tuple[float, float]) -> bool:
        lo, hi = interval
        width_ok = max_interval_width is None or (hi - lo) <= max_interval_width
        return lo >= target_lo and width_ok

    wilson_n = None
    wilson_ci = None
    cp_n = None
    cp_ci = None
    for n in range(1, 100001):
        k = int(math.floor(n * assumed_rate))
        if wilson_n is None:
            ci = wilson_interval(k, n, z=z)
            if ok(ci):
                wilson_n, wilson_ci = n, ci
        if cp_n is None:
            ci = clopper_pearson_interval(k, n, alpha=alpha)
            if ok(ci):
                cp_n, cp_ci = n, ci
        if wilson_n is not None and cp_n is not None:
            break

    return {
        "minimum": minimum,
        "margin": margin,
        "target_lower_bound": target_lo,
        "max_interval_width": max_interval_width,
        "alpha": alpha,
        "assumed_rate": assumed_rate,
        "wilson_n": wilson_n,
        "wilson_interval": wilson_ci,
        "clopper_pearson_n": cp_n,
        "clopper_pearson_interval": cp_ci,
    }


def pessimistic_coverage_bound(passed: int, observed: int, total: int, alpha: float = 0.05) -> dict:
    """Pessimistic semimeasure closure: unobserved mass (total - observed) scores 0."""
    if total < 0 or observed < 0 or passed < 0 or observed > total or passed > observed:
        raise ValueError(f"Expected 0 <= passed <= observed <= total, got {passed}, {observed}, {total}")
    if total == 0 or observed == 0:
        return {
            "passed": 0, "observed": 0, "total": total,
            "coverage": 0.0, "unobserved_mass": 1.0,
            "observed_rate": None, "pessimistic_point": 0.0,
            "pessimistic_lcl": 0.0, "wilson_lcl": 0.0,
            "zero_defect_upper": 1.0,
        }
    coverage = observed / total
    unobserved_mass = (total - observed) / total
    observed_rate = passed / observed
    w_lo, _ = wilson_interval(passed, observed, z=_norm_z(alpha))
    pess_point = passed / total
    pess_lcl = coverage * w_lo
    zd = zero_defect_upper_bound(observed, alpha=alpha) if passed == observed else None
    return {
        "passed": passed,
        "observed": observed,
        "total": total,
        "coverage": coverage,
        "unobserved_mass": unobserved_mass,
        "observed_rate": observed_rate,
        "pessimistic_point": pess_point,
        "pessimistic_lcl": pess_lcl,
        "wilson_lcl": w_lo,
        "zero_defect_upper": zd,
    }


def held_out_discrimination(tp: int, fn: int, fp: int, tn: int, alpha: float = 0.05) -> dict:
    """Executable Constitution Gate #4: held-out threshold discrimination check."""
    for name, val in (("tp", tp), ("fn", fn), ("fp", fp), ("tn", tn)):
        if type(val) is not int or val < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    pos = tp + fn
    neg = fp + tn
    sens = tp / pos if pos else 0.0
    spec = tn / neg if neg else 0.0
    sens_ci = clopper_pearson_interval(tp, pos, alpha=alpha)
    spec_ci = clopper_pearson_interval(tn, neg, alpha=alpha)
    fpr = 1.0 - spec
    fnr = 1.0 - sens
    lr_pos = (sens / fpr) if fpr > 0.0 else (math.inf if sens > 0.0 else 1.0)
    lr_neg = (fnr / spec) if spec > 0.0 else (math.inf if fnr > 0.0 else 1.0)
    youden_j = sens + spec - 1.0
    return {
        "tp": tp, "fn": fn, "fp": fp, "tn": tn,
        "sensitivity": sens,
        "sensitivity_ci": sens_ci,
        "specificity": spec,
        "specificity_ci": spec_ci,
        "lr_positive": lr_pos,
        "lr_negative": lr_neg,
        "youden_j": youden_j,
        "passes_gate4": (sens_ci[0] + spec_ci[0]) > 1.0,
    }


def _cluster_bound(report, bucket: str, alpha: float) -> dict | None:
    """Count only settled samples. A style cluster is clean only if every member passed."""
    text = bucket == "text_runs"
    rule, missed = ("color-contrast", "text_unmeasured") if text else ("state-target-size", "targets_unmeasured")
    obs, counts = report.get("observations") or {}, report.get("counts") or {}
    items = obs.get(bucket) or ()
    pixels = (obs.get("pixel_runs") or ()) if text else ()
    # Counts include pixels and can span live states whose measurements aren't retained.
    total = max(len(items) + len(pixels), counts.get(bucket, 0)) + counts.get(missed, 0)
    if not total:
        return None

    def site(row, where):
        return row.get("state") or "initial", row.get("scheme") or "light", where

    outcomes = {}
    for row in report.get("findings") or ():
        if row.get("rule") != rule or row.get("status") not in ("FAIL", "REVIEW", "UNKNOWN"):
            continue
        for where in row.get("places") or (row["where"],):
            key = site(row, where)
            if outcomes.get(key) != "FAIL":
                outcomes[key] = row["status"]

    passed = observed = 0
    clusters = {}
    for item in chain(items, pixels):
        # Pixel findings name the text node (id), not its containing element (where).
        key = site(item, item.get("id") or item["where"])
        if text:
            floor = item.get("minimum_ratio", item.get("limit"))
            ratio = item.get("ratio", item.get("min_ratio"))
            met = (floor is not None and ratio is not None and ratio >= floor
                   and not (item.get("review") or item.get("unstyled") or item.get("needs_fg_diff")))
            background = tuple(item.get("background") or ()) or item.get("worst_bg")
            style = key[1], item.get("foreground"), background, round(item.get("text_px", 0), 1), item.get("weight")
        else:
            floor = item.get("minimum_px")
            w, h = item["w"], item["h"]
            met = (floor is not None and item.get("hit") is True
                   and max(min(w, h), item.get("sampled_square") or 0) >= floor)
            style = round(w, 1), round(h, 1)
        status = outcomes.get(key)
        clean = met and status is None
        passed += clean
        observed += clean or status == "FAIL"
        clusters[style] = clean and clusters.get(style, True)

    bound = pessimistic_coverage_bound(passed, observed, total, alpha=alpha)
    bound["distinct_clusters"] = len(clusters)
    bound["cluster_passed"] = sum(clusters.values())
    bound["cluster_zero_defect_upper"] = (
        zero_defect_upper_bound(len(clusters), alpha=alpha) if bound["cluster_passed"] == len(clusters) else None
    )
    return bound


def induce_audit_uncertainty(
    check_result=None,
    audit_result=None,
    active_rules=None,
    *,
    deduction=None,
    alpha: float = 0.05,
) -> dict:
    """Summarize finite-sample, style-cluster-aware coverage and zero-defect bounds."""
    element_bounds = {}
    if isinstance(check_result, dict):
        for bucket in ("text_runs", "targets"):
            if bound := _cluster_bound(check_result, bucket, alpha):
                element_bounds[bucket] = bound

    rule_bounds = {}
    if audit_result and isinstance(audit_result, dict):
        counts = audit_result.get("counts") or {}
        for level in ("must", "should"):
            tally = counts.get(level) or {}
            passed = tally.get("verified", 0)
            observed = passed + tally.get("failed", 0)
            total = observed + tally.get("unverified", 0)
            rule_bounds[level] = pessimistic_coverage_bound(passed, observed, total, alpha=alpha)
    elif deduction is not None and active_rules:
        active_set = set(active_rules)
        truths = deduction.get("rule_truths") or {}
        passed = observed = 0
        for rid in active_set:
            truth = truths.get(rid)
            passed += truth == "PASS"
            observed += truth in ("PASS", "FAIL")
        rule_bounds["active"] = pessimistic_coverage_bound(passed, observed, len(active_set), alpha=alpha)

    return {
        "alpha": alpha,
        "element_bounds": element_bounds,
        "rule_bounds": rule_bounds,
        "note": (
            "Zero observed faults in a finite sample never certifies zero defects; "
            "repeated DOM elements sharing one CSS style are correlated, so distinct style clusters "
            "provide a conservative effective sample count."
        ),
    }


# =====================================================================
# 3. ABDUCTIVE CALCULUS (Kraft-valid MDL, lexicographic refutation, VoI)
# =====================================================================

def _base_selector(where: str | None) -> str:
    if not where:
        return ""
    return _NODE_SUFFIX.sub("", str(where)).strip()


def _mechanism_stats(
    mech: dict,
    fault_rules: set[str],
    rule_selectors: dict[str, set[str]],
    clean_unmasked: set[str],
) -> dict:
    primary_hits = sorted(set(mech["primary"]) & fault_rules)
    secondary_hits = sorted(set(mech["secondary"]) & fault_rules)
    covered = set(primary_hits) | set(secondary_hits)
    # Tier 0 conjunctive refutation: a necessary prediction was cleanly measured unmasked.
    refuted_necessary = sorted(set(mech["necessary"]) & clean_unmasked)
    # Tier 0 disjunctive refutation: every primary prediction was cleanly measured unmasked.
    all_primary_clean = bool(mech["primary"]) and set(mech["primary"]) <= clean_unmasked

    selector_rules: dict[str, set[str]] = {}
    for rid in covered:
        for sel in rule_selectors.get(rid, ()):
            if sel:
                selector_rules.setdefault(sel, set()).add(rid)
    shared_elements = sorted(sel for sel, rids in selector_rules.items() if len(rids) >= 2)
    extra_shared_refs = sum(len(rids) - 1 for rids in selector_rules.values() if len(rids) >= 2)

    refuted_by = list(refuted_necessary)
    if all_primary_clean:
        refuted_by.append("all-primary-clean")

    return {
        "id": mech["id"],
        "name": mech["name"],
        "summary": mech["summary"],
        "primary_hits": primary_hits,
        "secondary_hits": secondary_hits,
        "covered": covered,
        "shared_elements": shared_elements,
        "extra_shared_refs": extra_shared_refs,
        "refuted_by": sorted(set(refuted_by)),
        "all_primary_clean_refuted": all_primary_clean,
        "is_refuted": bool(refuted_by),
        "primary_size": len(mech["primary"]),
        "secondary_size": len(mech["secondary"]),
        "shared_element_signal": mech["shared_element_signal"],
        "discriminating_test": mech["discriminating_test"],
        "remedy": mech["remedy"],
    }


def abduce_causes(
    ontology,
    findings=(),
    caveats=(),
    *,
    measured_rules=None,
    clean_unmasked_rules=None,
    max_hypotheses: int = 5,
    max_cover_size: int = 4,
) -> dict:
    """Subset-minimal hitting-set abduction with zero-magic-constant Kraft-valid MDL."""
    rules_map = ontology["entities"]["rules"]
    fault_rules: set[str] = set()
    rule_selectors: dict[str, set[str]] = {}
    all_selectors: set[str] = set()
    for row in findings or ():
        if row.get("status") not in ("FAIL", "REVIEW") or intent.disposition(row) in ("exempt", "intentional"):
            continue
        rid = row.get("rule")
        if not rid or rid not in rules_map:
            continue
        fault_rules.add(rid)
        sel = _base_selector(row.get("where"))
        if sel:
            rule_selectors.setdefault(rid, set()).add(sel)
            all_selectors.add(sel)

    active_caveats = sorted(set(caveats or ()))
    masked_rules = {
        rid
        for cav in active_caveats
        for rid in (ontology["caveats"].get(cav, {}).get("masks") or ())
    }
    if clean_unmasked_rules is not None:
        clean_unmasked = set(clean_unmasked_rules) - fault_rules - masked_rules
    else:
        clean_unmasked = set(measured_rules or ()) - fault_rules - masked_rules

    mechanisms = ontology["mechanisms"]
    m_total = len(mechanisms)
    r_total = len(rules_map)
    n_selectors = max(2, len(all_selectors))

    candidates = []
    for mid in sorted(mechanisms):
        stat = _mechanism_stats(mechanisms[mid], fault_rules, rule_selectors, clean_unmasked)
        if stat["covered"]:
            candidates.append(stat)

    explainable = set().union(*(c["covered"] for c in candidates)) if candidates else set()
    unexplained = sorted(fault_rules - explainable)

    # Order candidates lexicographically: consistent first, then largest coverage, then tightest primary signature.
    candidates.sort(key=lambda c: (c["is_refuted"], -len(c["covered"]), -len(c["primary_hits"]), c["primary_size"], c["id"]))

    def is_irredundant(chosen: list[dict]) -> bool:
        for i in range(len(chosen)):
            rest = set().union(*(c["covered"] for j, c in enumerate(chosen) if j != i))
            if explainable <= rest:
                return False
        return True

    raw_covers: list[tuple[str, ...]] = []
    seen_covers: set[tuple[str, ...]] = set()

    if explainable:
        max_raw = 64

        def dfs(covered: set[str], chosen: list[dict], start_idx: int) -> None:
            if len(raw_covers) >= max_raw:
                return
            remaining = explainable - covered
            if not remaining:
                if is_irredundant(chosen):
                    key = tuple(sorted(c["id"] for c in chosen))
                    if key not in seen_covers:
                        seen_covers.add(key)
                        raw_covers.append(key)
                return
            if len(chosen) >= max_cover_size:
                return
            target = min(
                remaining,
                key=lambda r: sum(1 for c in candidates[start_idx:] if r in c["covered"]),
            )
            for idx in range(start_idx, len(candidates)):
                cand = candidates[idx]
                if target not in cand["covered"]:
                    continue
                chosen.append(cand)
                dfs(covered | cand["covered"], chosen, idx + 1)
                chosen.pop()

        dfs(set(), [], 0)

        if not raw_covers:
            uncov = set(explainable)
            chosen_greedy: list[dict] = []
            pool = list(candidates)
            while uncov and pool:
                best = max(pool, key=lambda c: (not c["is_refuted"], len(c["covered"] & uncov), len(c["primary_hits"]), -c["primary_size"]))
                if not (best["covered"] & uncov):
                    break
                chosen_greedy.append(best)
                uncov -= best["covered"]
                pool.remove(best)
            pruned = list(chosen_greedy)
            for cand in list(chosen_greedy):
                if len(pruned) <= 1:
                    break
                rest = set().union(*(c["covered"] for c in pruned if c["id"] != cand["id"]))
                if explainable <= rest:
                    pruned = [c for c in pruned if c["id"] != cand["id"]]
            raw_covers.append(tuple(sorted(c["id"] for c in pruned)))

    by_id = {c["id"]: c for c in candidates}
    hypotheses = []
    for cover_ids in raw_covers:
        members = [by_id[mid] for mid in cover_ids]
        k = len(members)
        covered_all = sorted(set().union(*(m["covered"] for m in members)))
        refuted_members = [m for m in members if m["is_refuted"]]
        refuted_count = len(refuted_members)
        primary_count = len({r for m in members for r in m["primary_hits"]})
        shared_elements = sorted({s for m in members for s in m["shared_elements"]})
        must_covered = sum(1 for r in covered_all if rules_map.get(r, {}).get("level") == "must")

        # Exact Kraft-valid two-part MDL (zero magic constants):
        # L(H) = log2(M + 1) + log2(C(M, k))
        model_bits = math.log2(m_total + 1) + math.log2(max(1, math.comb(m_total, k)))
        # L(O | H): exact uniform index inside matching primary signature (or 1 tier bit + secondary signature index).
        data_bits = 0.0
        for r in covered_all:
            p_sizes = [m["primary_size"] for m in members if r in m["primary_hits"]]
            if p_sizes:
                data_bits += math.log2(max(1, min(p_sizes)))
            else:
                s_sizes = [m["secondary_size"] for m in members if r in m["secondary_hits"]]
                data_bits += 1.0 + math.log2(max(1, min(s_sizes)))
        residual_bits = len(unexplained) * math.log2(max(2, r_total))
        # Exact pointer savings for repeated selectors under shared-element mechanisms.
        shared_refs = sum(m["extra_shared_refs"] for m in members if m["shared_element_signal"])
        savings_bits = shared_refs * math.log2(n_selectors) if all_selectors else 0.0
        mdl_bits = round(model_bits + max(0.0, data_bits - savings_bits) + residual_bits, 3)

        hypotheses.append({
            "mechanisms": list(cover_ids),
            "labels": [m["name"] for m in members],
            "covered_rules": covered_all,
            "must_covered": must_covered,
            "primary_hits": primary_count,
            "shared_elements": shared_elements,
            "refuted_count": refuted_count,
            "refuted_by": sorted({f"{m['id']}:{r}" for m in members for r in m["refuted_by"]}),
            "model_bits": round(model_bits, 3),
            "data_bits": round(data_bits, 3),
            "shared_element_savings_bits": round(savings_bits, 3),
            "residual_bits": round(residual_bits, 3),
            "mdl_bits": mdl_bits,
            "remedies": [m["remedy"] for m in members],
            # Tier 0 lexicographic filter: consistent hypotheses ALWAYS beat refuted ones.
            "_rank": (refuted_count > 0, refuted_count, mdl_bits, k, -must_covered, -primary_count, -len(shared_elements), cover_ids),
        })

    hypotheses.sort(key=lambda h: h["_rank"])
    top_hypotheses = [{k: v for k, v in h.items() if k != "_rank"} for h in hypotheses[:max_hypotheses]]

    # True VoI test ranking: (must_rules_unmasked, rival_hypotheses_separated, total_rules_unmasked)
    scored_tests = []
    seen_tests = set()
    for cav in active_caveats:
        spec = ontology["caveats"].get(cav)
        if not spec:
            continue
        masked_list = list(spec.get("masks") or ())
        must_masked = [r for r in masked_list if rules_map.get(r, {}).get("level") == "must"]
        if must_masked or masked_list:
            key = f"caveat:{cav}"
            seen_tests.add(key)
            scored_tests.append((
                len(must_masked),
                0,
                len(masked_list),
                {
                    "priority": "unmask",
                    "target": cav,
                    "action": spec["unmask_action"],
                    "must_rules_unmasked": len(must_masked),
                    "total_rules_unmasked": len(masked_list),
                    "why": f"Caveat {cav!r} masks {len(must_masked)} must / {len(masked_list)} total rule(s).",
                },
            ))

    top_rival_sets = [set(h["mechanisms"]) for h in top_hypotheses[:3]]
    for h in top_hypotheses[:3]:
        for mid in h["mechanisms"]:
            key = f"mech:{mid}"
            if key in seen_tests:
                continue
            seen_tests.add(key)
            m = mechanisms[mid]
            rival_sep = sum(1 for s in top_rival_sets if (mid in s) != (mid in top_rival_sets[0])) if top_rival_sets else 0
            covered_rules = by_id[mid]["primary_hits"] + by_id[mid]["secondary_hits"]
            must_cov = sum(1 for r in covered_rules if rules_map.get(r, {}).get("level") == "must")
            scored_tests.append((
                must_cov,
                rival_sep,
                len(covered_rules),
                {
                    "priority": "confirm",
                    "target": mid,
                    "action": m["discriminating_test"],
                    "rival_hypotheses_separated": rival_sep,
                    "why": f"Confirms or refutes {mid} ({', '.join(covered_rules[:4])}"
                           + ("..." if len(covered_rules) > 4 else "") + ").",
                },
            ))

    scored_tests.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3]["target"]))
    discriminating_tests = [item[3] for item in scored_tests]

    return {
        "fault_rules": sorted(fault_rules),
        "explainable_rules": sorted(explainable),
        "unexplained_rules": unexplained,
        "hypotheses": top_hypotheses,
        "consistent_hypothesis_count": sum(1 for h in hypotheses if h["refuted_count"] == 0),
        "refuted_hypothesis_count": sum(1 for h in hypotheses if h["refuted_count"] > 0),
        "candidate_mechanisms": [
            {k: (sorted(v) if isinstance(v, set) else v) for k, v in c.items()}
            for c in candidates[:10]
        ],
        "discriminating_tests": discriminating_tests,
        "note": (
            "Candidate root causes are abductive hypotheses ranked by Kraft-valid two-part MDL "
            "after lexicographic refutation filtering; confirm with discriminating tests and re-run check."
        ),
    }


# =====================================================================
# 4. ANALOGICAL CALCULUS (Gentner structure-mapping, zero magic weights)
# =====================================================================

def _rule_mechanisms(ontology, rid: str) -> set[str]:
    return {
        mid for mid, m in ontology["mechanisms"].items()
        if rid in m["primary"] or rid in m["secondary"]
    }


def _breaks_where(a: dict, b: dict) -> list[str]:
    breaks = []
    if set(a["elements"]) != set(b["elements"]):
        breaks.append(f"different_elements ({a['elements']} vs {b['elements']})")
    if a["scope"] != b["scope"]:
        breaks.append(f"different_scope ({a['scope']} vs {b['scope']})")
    if a["tier"] != b["tier"]:
        breaks.append(f"different_tier ({a['tier']} vs {b['tier']})")
    if a["check"] != b["check"]:
        breaks.append(f"different_check ({a['check']} vs {b['check']})")
    if a["verification_calculus"] != b["verification_calculus"]:
        breaks.append(f"different_calculus ({a['verification_calculus']} vs {b['verification_calculus']})")
    return breaks


def analogize_rule(ontology, rid: str, *, limit: int = 5) -> dict:
    """Find structurally analogous rules via Gentner structure-mapping over ontology relations."""
    rules_map = ontology["entities"]["rules"]
    if rid not in rules_map:
        raise ValueError(f"unknown adopted rule {rid!r}")
    src = rules_map[rid]
    src_thms = set(src["proofs"])
    src_mechs = _rule_mechanisms(ontology, rid)
    src_princ = set(src["principles"])
    src_tier_idx = TIER_ORDER.get(src["tier"], 99)

    ranked = []
    for other_id, dst in rules_map.items():
        if other_id == rid:
            continue
        shared_thms = sorted(src_thms & set(dst["proofs"]))
        shared_mechs = sorted(src_mechs & _rule_mechanisms(ontology, other_id))
        shared_princ = sorted(src_princ & set(dst["principles"]))
        same_axiom = bool(src["axiom"]) and dst["axiom"] == src["axiom"]
        if not (shared_thms or shared_mechs or (shared_princ and same_axiom)):
            continue
        tier_diff = abs(TIER_ORDER.get(dst["tier"], 99) - src_tier_idx)
        key = (
            -len(shared_thms),
            -len(shared_mechs),
            -len(shared_princ),
            not same_axiom,
            tier_diff,
            other_id,
        )
        ranked.append((
            key,
            {
                "rule": other_id,
                "title": dst["title"],
                "shared_theorems": shared_thms,
                "shared_mechanisms": shared_mechs,
                "shared_principles": shared_princ,
                "same_axiom": same_axiom,
                "breaks_where": _breaks_where(src, dst),
            },
        ))

    ranked.sort(key=lambda item: item[0])
    return {
        "rule": rid,
        "axiom": src["axiom"],
        "theorems": list(src["proofs"]),
        "mechanisms": sorted(src_mechs),
        "analogies": [item[1] for item in ranked[:limit]],
        "note": (
            "Analogies map formal ontology relations only (Lean theorems, mechanisms, principles, axiom), "
            "never surface text or style. Always verify transferred risks independently."
        ),
    }


def analogize_transfer(
    ontology,
    failed_rules,
    observed_rules=(),
    active_rules=None,
    *,
    limit: int = 8,
) -> dict:
    """Transfer observed FAILs to unmeasured rules sharing Lean theorems or mechanisms as advisory probes."""
    rules_map = ontology["entities"]["rules"]
    failed = sorted(set(failed_rules or ()) & set(rules_map))
    observed = set(observed_rules or ()) | set(failed)
    pool = (set(active_rules) & set(rules_map)) if active_rules is not None else set(rules_map)

    probes_by_target: dict[str, tuple[tuple, dict]] = {}
    for src_id in failed:
        src = rules_map[src_id]
        src_thms = set(src["proofs"])
        src_mechs = _rule_mechanisms(ontology, src_id)
        src_princ = set(src["principles"])
        for dst_id in pool:
            if dst_id in observed:
                continue
            dst = rules_map[dst_id]
            shared_thms = sorted(src_thms & set(dst["proofs"]))
            shared_mechs = sorted(src_mechs & _rule_mechanisms(ontology, dst_id))
            if not (shared_thms or shared_mechs):
                continue
            shared_princ = sorted(src_princ & set(dst["principles"]))
            rank = (
                dst["level"] != "must",
                -len(shared_thms),
                -len(shared_mechs),
                -len(shared_princ),
                not (bool(src["axiom"]) and dst["axiom"] == src["axiom"]),
                TIER_ORDER.get(dst["tier"], 99),
                dst_id,
            )
            entry = {
                "target_rule": dst_id,
                "title": dst["title"],
                "level": dst["level"],
                "source_failed_rule": src_id,
                "shared_theorems": shared_thms,
                "shared_mechanisms": shared_mechs,
                "shared_principles": shared_princ,
                "epistemic_status": "UNKNOWN",
                "breaks_where": _breaks_where(src, dst),
            }
            if dst_id not in probes_by_target or rank < probes_by_target[dst_id][0]:
                probes_by_target[dst_id] = (rank, entry)

    probes = [item[1] for item in sorted(probes_by_target.values(), key=lambda x: x[0])[:limit]]
    return {
        "analogical_probes": probes,
        "source_failed_rules": failed,
        "note": (
            "Analogical transfer proposes unmeasured candidate blindspots sharing Lean theorems or "
            "failure mechanisms with observed failures. It never marks any rule PASS or FAIL."
        ),
    }


def analogize_overlap_audit(ontology) -> dict:
    """Non-blocking Gate #5/#7 orthogonality audit: find near-identical relational rule pairs."""
    rules_map = ontology["entities"]["rules"]
    rule_ids = sorted(rules_map)
    mechs_by_rule = {rid: _rule_mechanisms(ontology, rid) for rid in rule_ids}
    pairs = []
    for i, a_id in enumerate(rule_ids):
        a = rules_map[a_id]
        a_thms = set(a["proofs"])
        for b_id in rule_ids[i + 1:]:
            b = rules_map[b_id]
            shared_mechs = sorted(mechs_by_rule[a_id] & mechs_by_rule[b_id])
            shared_thms = sorted(a_thms & set(b["proofs"]))
            if (
                a["elements"][0] == b["elements"][0]
                and bool(a["axiom"])
                and a["axiom"] == b["axiom"]
                and a["check"] == b["check"]
                and (shared_mechs or shared_thms)
            ):
                pairs.append({
                    "rules": [a_id, b_id],
                    "element": a["elements"][0],
                    "axiom": a["axiom"],
                    "check": a["check"],
                    "shared_mechanisms": shared_mechs,
                    "shared_theorems": shared_thms,
                    "prompt": "Confirm Gate 5 orthogonality: can one rule pass while the other fails?",
                })
    return {
        "pair_count": len(pairs),
        "pairs": pairs,
        "blocking": False,
        "note": "Non-blocking orthogonality review list; shared structure does not imply duplication.",
    }


# =====================================================================
# 5. UNIFIED DIAGNOSIS
# =====================================================================

def diagnose(
    ontology,
    findings=(),
    caveats=(),
    *,
    context=None,
    decisions=None,
    looks=None,
    evidence_status=None,
    check_result=None,
    audit_result=None,
    measured_rules=None,
    exhaustive_rules=(),
    alpha: float = 0.05,
) -> dict:
    """Run deduction, induction, abduction, and analogy in one unified report."""
    ded = deduce_audit(
        ontology,
        findings=findings,
        caveats=caveats,
        context=context,
        decisions=decisions,
        looks=looks,
        evidence_status=evidence_status,
        measured_rules=measured_rules,
        exhaustive_rules=exhaustive_rules,
    )
    # Per-rule evidence cannot discharge an open mandatory question or an outside failure.
    if audit_result is not None and ded["verdict"] == "verified" and audit_result.get("verdict") != "verified":
        ded["verdict"] = "failed" if audit_result.get("verdict") == "failed" else "unverified"
    active_rules = ded["scope_closure"]["active_rules"] if ded["scope_closure"] else None
    ind = induce_audit_uncertainty(
        check_result=check_result,
        audit_result=audit_result,
        active_rules=active_rules,
        deduction=ded,
        alpha=alpha,
    )
    abd = abduce_causes(
        ontology,
        findings=ded["findings"],
        caveats=ded["active_caveats"],
        clean_unmasked_rules=ded["clean_unmasked_auto"],
    )
    observed_for_analogy = set(ded["passed_rules"]) | set(ded["failed_rules"]) | set(ded["review_rules"])
    ana = analogize_transfer(
        ontology,
        failed_rules=ded["failed_rules"],
        observed_rules=observed_for_analogy,
        active_rules=active_rules,
    )
    return {
        "deduction": ded,
        "induction": ind,
        "abduction": abd,
        "analogy": ana,
        "summary": {
            "verdict": ded["verdict"],
            "failed_rules": len(ded["failed_rules"]),
            "review_rules": len(ded["review_rules"]),
            "conflicts": len(ded["conflicts"]),
            "compromised_downstream": len(ded["compromised_downstream"]),
            "top_hypothesis": abd["hypotheses"][0]["mechanisms"] if abd["hypotheses"] else [],
            "unexplained_rules": len(abd["unexplained_rules"]),
            "analogical_probes": len(ana["analogical_probes"]),
        },
    }
