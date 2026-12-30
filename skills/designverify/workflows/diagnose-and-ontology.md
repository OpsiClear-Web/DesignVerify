# Diagnose, ontology, and regression-encoding workflow

Use the [current checkout](../SKILL.md#run-from-the-current-checkout) for every command.

## Diagnose and UI model checks

- `uv run designverify diagnose page.html --json --summary` (or `--diagnose` on `check`/`audit`, or MCP `diagnose_page` with `summary: true`) runs deductive, inductive, abductive, and analogical diagnosis. Add `--intents FILE` for journey checks.
- `uv run designverify ui` (or MCP `audit_ui_model`) audits framework-agnostic UI logic trees, multi-page directories (`--max-pages N`), live `aria-live` announcements, state transitions, backend route traceability (`--link-code REPO` / MCP `link_code`), and non-web exports (`--from FILE --adapter auto|flutter|android-xml|swiftui|figma`, `--export-umlxx OUT.json`).
- Use `--live --explore --max-states N` only for exploratory clicks on sandboxed local HTML files. [Live checks](../SKILL.md#live-checks) on public HTTPS or localhost skip automatic active probes; replay only explicitly authorized `--steps`.
- Treat unexpanded branches as gaps. If replay no longer reaches the expected state, don't assume the next action was tested. An explored route isn't a pixel measurement; use named steps for visual checks.
- Abductive hypotheses and analogical probes are never proved causes or verdicts. [Review intent and evidence](audit.md#review-intent-and-evidence) at each affected element and state. Test the competing explanations independently; neither a similar example nor an exception on another control settles this one. Re-run `check` after fixing.

## Ontology and calibration

- `uv run designverify ontology` (or MCP `query_ontology`) inspects or exports the formal ontology (`--ui`, `--check`, `--diff OLD_FILE.json`, `--completeness`, `--closure`, `--format json|umlxx-ir|umlxx-overlay|jsonld|turtle|clif|ontopsy-ir|ontopsy-dsl|on2|dot|mermaid`, `--rule RULE`, `--analogies RULE`, `--overlap-audit`, `--mechanism MECH`, `--for brief.yaml`, or `--sample-size MIN --max-width W`).
- `uv run designverify ontology --format on2` requires redirected binary stdout. In a terminal, use `--output ontology.on2` or `--json`. JSON and MCP `query_ontology` (`format: "on2"`) return the same base64 `data` and logical root `sha256`, not a certificate.
- [Check against an independent root and extract both ON2 entries](../../../docs/guide.md#use-an-on2-snapshot). Use the `ontology` IR JSON for `--diff`. The dependent `graph` records rulebook assertions, not product outcomes. Follow bare rule IDs to typed nodes (`<Kind>:<raw ID>`) and native citation records. Read prerequisites from prerequisite to dependent and check each mechanism's role.
- `uv run designverify benchmark` runs held-out Gate #4 calibration and separate detector regressions. Incomplete calibration pages block Gate #4 rather than counting as clean. Look for `gate4.incomplete_ids` in JSON.
- `uv run designverify self-verify --with-benchmark` checks DesignVerify itself (formal ontology, surface audit with AI-slop gate, live exploration, deterministic repair convergence, and Gate #4).

## Encode lessons in structure

When an audit misses a real fault or triggers a false positive more than once, promote a minimized HTML repro into a permanent benchmark corpus instead of leaving a prompt note:

```sh
# Flawed repro (must detect the expected rule ID):
uv run designverify benchmark --corpus ./regressions --add-repro bad.html --id missing-hint --expect state-aria-reference-integrity

# Clean repro (must stay free of false positives):
uv run designverify benchmark --corpus ./regressions --add-repro good.html --id clean-dialog

# Re-run with the regression corpus included:
uv run designverify benchmark --corpus ./regressions
```

`--add-repro` records a case; it does not run it. The corpus run checks regressions separately from Gate #4 calibration. A missed `--expect` rule (repeat for each required detection) or a false positive on a clean repro blocks the run with exit **1**, even when calibration passes. Inspect `regressions.failed_ids` in `--json` output.
