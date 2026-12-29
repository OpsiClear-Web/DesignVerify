"""Fast local test runner partitioning offline and parallel Chrome/CLI unittest modules."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import subprocess
import sys
import time


TOOLS_DIR = Path(__file__).resolve().parent

FAST_MODULES: tuple[str, ...] = (
    "test_architecture",
    "test_canvas_metrics",
    "test_composition",
    "test_constitution",
    "test_decisions",
    "test_design",
    "test_docs",
    "test_edges",
    "test_fonts",
    "test_formal",
    "test_graphcheck",
    "test_guidance",
    "test_layout_metrics",
    "test_measure_cli",
    "test_observations",
    "test_ontology",
    "test_ontology_ir",
    "test_pixelcheck",
    "test_review",
    "test_reviewed_changes",
    "test_scenarios",
    "test_timing",
    "test_trace_sets",
    "test_trace_steps",
    "test_trial",
    "test_ui_adapters",
    "test_workflow",
)

HELPER_MODULES: tuple[str, ...] = (
    "test_browser",
)

BROWSER_MODULES: tuple[str, ...] = (
    "test_audit_address",
    "test_audit_page",
    "test_autofix",
    "test_benchmark",
    "test_blueprint",
    "test_calculus",
    "test_ci_report",
    "test_cli",
    "test_compare",
    "test_continuity",
    "test_first_visit",
    "test_ledger",
    "test_livecheck",
    "test_lookcheck",
    "test_pagecheck",
    "test_presets",
    "test_release",
    "test_runtime",
    "test_scopecheck",
    "test_self_verify",
    "test_ui_model",
)


def _verify_partition() -> None:
    fast_set = set(FAST_MODULES)
    browser_set = set(BROWSER_MODULES)
    helper_set = set(HELPER_MODULES)
    if overlap := ((fast_set & browser_set) | (fast_set & helper_set) | (browser_set & helper_set)):
        raise SystemExit(f"Partition overlap: {sorted(overlap)}")
    on_disk = {p.stem for p in TOOLS_DIR.glob("test_*.py")}
    covered = fast_set | browser_set | helper_set
    missing = sorted(on_disk - covered)
    extra = sorted(covered - on_disk)
    if missing or extra:
        raise SystemExit(f"Partition mismatch: missing={missing} extra={extra}")


def _base_env() -> dict[str, str]:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{TOOLS_DIR}{os.pathsep}{existing}" if existing else str(TOOLS_DIR)
    return env


def _run_modules(label: str, modules: tuple[str, ...]) -> tuple[str, int, float, str, str]:
    t0 = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", *modules],
        env=_base_env(),
        capture_output=True,
        text=True,
    )
    elapsed = time.monotonic() - t0
    return label, proc.returncode, elapsed, proc.stdout, proc.stderr


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true", help=f"run only the {len(FAST_MODULES)} offline modules")
    parser.add_argument("--browser", action="store_true", help=f"run only the {len(BROWSER_MODULES)} browser/CLI modules in parallel")
    parser.add_argument("--workers", type=int, default=4, help="parallel workers for browser modules (1-8)")
    parser.add_argument("--verify-partition", action="store_true", help="verify fast/browser/helper partition covers every test module")
    parser.add_argument("--list", choices=("fast", "browser"), help="print space-separated module names for a partition and exit")
    args = parser.parse_args(argv)
    if not (1 <= args.workers <= 8):
        parser.error("--workers must be between 1 and 8")

    _verify_partition()
    if args.verify_partition:
        print(f"OK: {len(FAST_MODULES)} fast, {len(BROWSER_MODULES)} browser, {len(HELPER_MODULES)} helper modules")
        return 0
    if args.list:
        mods = FAST_MODULES if args.list == "fast" else BROWSER_MODULES
        print(" ".join(mods))
        return 0
    run_fast = args.fast or not args.browser
    run_browser = args.browser or not args.fast

    t_start = time.monotonic()
    results: list[tuple[str, int, float]] = []
    failed = 0

    if run_fast:
        label, rc, elapsed, out, err = _run_modules(f"fast-offline ({len(FAST_MODULES)})", FAST_MODULES)
        results.append((label, rc, elapsed))
        status = "PASS" if rc == 0 else "FAIL"
        print(f"[{status}] {label} ({elapsed:.1f}s)", flush=True)
        if rc != 0:
            failed += 1
            if out:
                print(out, file=sys.stderr)
            if err:
                print(err, file=sys.stderr)

    if run_browser:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = {
                pool.submit(_run_modules, mod, (mod,)): mod
                for mod in BROWSER_MODULES
            }
            for fut in as_completed(futs):
                label, rc, elapsed, out, err = fut.result()
                results.append((label, rc, elapsed))
                status = "PASS" if rc == 0 else "FAIL"
                print(f"[{status}] {label} ({elapsed:.1f}s)", flush=True)
                if rc != 0:
                    failed += 1
                    if out:
                        print(out, file=sys.stderr)
                    if err:
                        print(err, file=sys.stderr)

    total = time.monotonic() - t_start
    slowest = sorted(results, key=lambda r: r[2], reverse=True)[:5]
    print(f"\nSummary: {len(results) - failed}/{len(results)} groups passed in {total:.1f}s")
    print("Slowest: " + ", ".join(f"{name} ({sec:.1f}s)" for name, _, sec in slowest))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
