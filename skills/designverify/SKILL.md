---
name: designverify
description: Find hidden, measurable flaws in human or AI-made interfaces with formal rules, compare competing prototypes, or set required limits before design starts. Does not choose a style or make a design look good.
---

# DesignVerify

Interfaces made by humans or AI can look polished and still hide measurable faults. DesignVerify finds faults with formal rules and evidence.

## Run from the current checkout

Use [uv](https://docs.astral.sh/uv/), Google Chrome and the trusted DesignVerify checkout containing this skill. If installing the skill separately, copy the whole `skills/designverify/` folder, including `workflows/`. That does not install the CLI. Keep the skill, CLI and rules on the same revision; if the checkout is missing, obtain that revision before proceeding. Don't substitute a released package or a moving remote branch.

The workflows use `uv run designverify` from the checkout root. To keep paths and evidence relative to the project being audited, run from that project and replace the prefix with `uv run --project /path/to/DesignVerify designverify`, using the actual checkout path:

```sh
uv run --project /path/to/DesignVerify designverify audit page.html
```

For MCP, launch `uv run designverify mcp` from the same checkout or use the same `--project` prefix.

## Live checks

`--live` executes page scripts, which can change server data. Use only trusted builds you are authorized to test. On public HTTPS and localhost (including `127.0.0.1`), DesignVerify keeps passive checks but skips automatic active probes. Replay only explicitly authorized `--steps`; unexercised keyboard interaction needs `REVIEW`. Use sandboxed local HTML files for exploratory clicks. `--explore` rejects HTTP(S) targets, even with `--allow-destructive`. The same limits apply to MCP.

With UI extraction enabled, `compare`, `diagnose` and `verify-fix` replay `--live --steps` in separate browser passes. Use isolated, repeatable fixtures. Never run a step that could charge, publish or otherwise commit a change twice against a real service.

For dynamic content, use a uniquely named step with `wait_for: "#results .item"` to wait for a visible element specific to the expected state, with or without an authorized action. `initial` is reserved and measured separately. Settling is bounded: even a quiet page can change later. Report `unsettled` states, missing inputs, truncated UI trees and uninspected frames as gaps, not passes.

## Read the evidence

Read `measurement.status`, `complete`, counts and gaps together. A run can fail and be incomplete. Distinguish measured faults from unresolved questions and supported exceptions or intentional choices. `check --baseline` filters findings, status counts and exit code to new problems; `measurement` still covers the full run.

Keep the original build for `verify-fix PAGE --before-page OLD.html`. Require comparable measurements, decoded screenshot pairs for each state and scheme, and no automated regression. Lost samples, even in one theme, aren't proof of repair. Saved JSON (`--before`) is diagnostic only and never authorizes `--live` or replaying steps.

## Context-window and delegation guard

- Default to compact outputs when reading JSON as an agent: pass `--summary` on `check`, `diagnose` and `compare`, `--no-observations` on `check`, and `--compact` on `explain` and `audit --start`. (MCP `compare_variants` defaults to `summary: true`.)
- Delegate broad multi-page or directory sweeps to isolated subagents that return only fault summaries, unresolved items and locations — never paste raw coordinate arrays or full DOM dumps into the main thread.

## Route by task

Load only the workflow file you need:

| Task | Load |
| --- | --- |
| Audit a page with evidence, maker/checker separation, `--live`/`--steps`, and report format | [workflows/audit.md](workflows/audit.md) |
| Fix faults in verifiable slices, run `verify-fix`, apply the 2-strike premise check, and hand off for blind re-audit | [workflows/fix-loop.md](workflows/fix-loop.md) |
| Constrain a new design from a brief and compare competing prototypes with `compare` | [workflows/constrain-and-compare.md](workflows/constrain-and-compare.md) |
| Run `diagnose`, `ui` adapters/exploration, `ontology`, `benchmark`, `self-verify`, and promote recurring regressions | [workflows/diagnose-and-ontology.md](workflows/diagnose-and-ontology.md) |

## Brief

```yaml
# Assumptions go in comments.
context:
  platform: desktop         # or mobile
  product: form             # nearest of node-editor, form, reader, dashboard
  density: regular          # or high
  input: [mouse, keyboard]  # any of mouse, keyboard, touch, pen
  audience: professional    # or general, beginner
  theme: light              # or dark
  features: [sensitive]     # from the open questions
  # style: utility          # for a dense working tool, otherwise editorial
  # look: [minimal]         # only if claimed; `uv run designverify look` names them
```

If you claim a look, list requirements without `--level`. In a requirement, “the profile” means the project's own type, spacing and colour scales.

## Never claim

- The design passes, complies or is safe.
- Anything is verified that `audit` didn't call verified.
- People were tested, if you only read the page.
