# Fix-loop workflow

Use the [current checkout](../SKILL.md#run-from-the-current-checkout) for every command.

## Sequence work into verifiable units

Fix one root-cause cluster at a time instead of bundling unrelated refactors into a single pass. After each edit slice, verify observable behavior rather than relying on static markup inspection alone:

```sh
# Fast static regression check after a single edit slice:
uv run designverify verify-fix page.html --before prev-report.json --attempt 1

# Behavior-level check for interactive flows and journeys (trusted local builds):
uv run designverify verify-fix page.html --before-page old-page.html --live --steps steps.yaml --intents intents.yaml --attempt 1
```

MCP agents can call `verify_fix` with `target`, `before_path` / `before_report` / `before_target`, optional `live` / `steps` / `intents_path`, and `attempt`.

Follow the [live checks boundary](../SKILL.md#live-checks). Authorize the steps on both builds, including repeated execution. Use sandboxed local files for exploratory clicks.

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
