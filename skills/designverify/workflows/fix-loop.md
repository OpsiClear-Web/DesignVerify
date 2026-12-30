# Fix-loop workflow

Use the [current checkout](../SKILL.md#run-from-the-current-checkout) for every command.

## Decide before editing

[Review intent and evidence](audit.md#review-intent-and-evidence) for each finding, not just each rule ID. Keep the original build, including its dependencies, and the unfiltered report. Don't apply a shared selector change to every element just because one failed.

- Preserve a genuinely disabled button's grey state. Test keyboard and pointer activation: `aria-disabled` or grey paint alone doesn't disable it. Check the enabled state and any explanation separately. For an active grey button, secondary text or a meaningful placeholder, fix insufficient contrast without flattening the hierarchy.
- Keep purposeful spacing or an overlapping badge if grouping, legibility, focus and activation survive reflow. Fix actual clipping or blocked targets. Check the hit area and neighbours: a link in a sentence can qualify for an inline exception, not a standalone action merely styled inline.
- If the evidence doesn't settle the decision, ask for the missing state, trace or human judgement. A smaller finding count is not a reason to change a design.

## Sequence work into verifiable units

Fix one root cause at a time. [Remeasure both builds](../../../docs/measurements.md#recheck-a-fix) under the same conditions. Compare affected states and neighbouring controls:

```sh
# Static comparison after a single edit:
uv run designverify verify-fix page.html --before-page old-page.html --attempt 1

# Behavior-level check for interactive flows and journeys (trusted local builds):
uv run designverify verify-fix page.html --before-page old-page.html --live --steps steps.yaml --intents intents.yaml --attempt 1
```

MCP agents: call `verify_fix` with `target`, `before_target`, optional `live` / `steps` / `intents_path`, and `attempt`. Supply exactly one before source. Saved JSON (`--before` or MCP `before_path` / `before_report`) is diagnostic only: it lacks images, cannot establish success and never authorizes live replay.

Check `visuals`, `unverified_fails`, coverage and regressions. Require comparable measurements, decoded screenshots for `initial` and every named step in each detected scheme, and no automated regression. Only the shared image region is compared. A semantic fix can leave pixels unchanged; changed pixels alone never prove a fix. Leave ambiguous matches unverified.

Follow the [live checks boundary](../SKILL.md#live-checks). Authorize the steps on both builds, including repeated execution. Use sandboxed local files for exploratory clicks. Check that the original content remains visible and actions still work. Reusing an ID or disabling a control doesn't establish that the original fault was repaired. Specify a visible `wait_for` result when testing a change of state.

## Two-strike `Attack the Premise` stop rule

Track your iteration count with `--attempt N`. When `--attempt 2` (or higher) ends `unchanged` or `regressed`, `verify-fix` triggers `premise_check`:

1. **Stop retrying tactical edits** (do not attempt patch #3 on the same hypothesis).
2. **Write down the shared assumption** across attempts one and two (for example: *“this overlap can be resolved in CSS without changing DOM nesting”*).
3. **Run abductive diagnosis** to inspect competing root-cause mechanisms and discriminating tests:

   ```sh
   uv run designverify diagnose page.html --json --summary
   ```

4. **Test the premise directly** before changing code again.

## Independent handoff

Per Constitution A1.1/A7.3, `verify-fix` confirms automated fault reduction and absence of automated regressions only — it never replaces independent verification.

Whoever makes or fixes a design can record failures, but their passes and `absent` answers don't count. Give a separate agent session or a person the page, brief and [audit workflow](audit.md), not your conclusions. Use distinct session IDs (no shared base name with bracketed roles). They start a new evidence file with `--blind`, with you in `made_by` and every old file as `--evidence`, there and for the verdict: failures stand until rechecked. Never write evidence in someone else's name.

Keep the original. Don't guess meanings: ask or use a placeholder.
