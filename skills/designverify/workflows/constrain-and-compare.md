# Constrain and compare workflow

Use the [current checkout](../SKILL.md#run-from-the-current-checkout) for every command.

## Constrain a new design

1. **Before** design starts, write `brief.yaml` (see template in [SKILL.md](../SKILL.md#brief)) and run `uv run designverify rules --for brief.yaml --level must` (or `uv run designverify brief brief.yaml` for compact starting values and trade-offs). Answer its open questions and rerun.
2. Fetch relevant requirements in batch with `uv run designverify explain --for brief.yaml --compact`. For full details, run `uv run designverify explain RULE` or read `views/rules.md` in the same checkout.
3. To generate a replacement page from a blueprint, optionally use `compose --preset` (`editorial-golden`, `swiss-symmetric`, `high-contrast-dark`, `balanced-complementary`). Presets are opt-in composition choices, never audit requirements.
4. For each rule and example, identify the task, scope, tier, exceptions and evidence needed. Do/Avoid pairs illustrate consequences, not mandatory layouts. A `must` beats style. If one can't be met, report the constraint and ask for a design decision. A `should` can give way for a documented trade-off.

## Exhaust the design space (compare competing prototypes)

When a layout, navigation shape, or interaction has no established precedent in the project, build **two or three genuinely competing HTML prototypes** (different structure or interaction model, not minor color tweaks) and compare them side by side against the same brief before committing to production code:

```sh
uv run designverify compare variant-a.html variant-b.html variant-c.html --for brief.yaml --report compare.html
# Compact JSON for the same variants:
uv run designverify compare variant-a.html variant-b.html variant-c.html --for brief.yaml --json --summary
```

MCP agents can call `compare_variants` (`summary` defaults to `true`). Keep inputs and measurement settings identical. For [live checks](../SKILL.md#live-checks), authorize each step for every variant and allow for repeated runs.

- Inspect `FAIL`, `REVIEW`, `UNKNOWN`, AI-slop findings and rule differences. A variant is `complete` only with **zero UNKNOWN findings and no unmeasured text runs or targets**. Incomplete variants remain visible but neither join nor influence the Pareto frontier. If none are complete, the frontier is empty.
- Exit **0** means at least one complete variant has zero `FAIL`s. Exit **1** means every variant has a `FAIL`. Exit **2** means only incomplete variants have zero `FAIL`s, or the input or run failed. Resolve missing measurements rather than treating them as a win.
- The frontier minimizes `(FAIL, AI-slop, REVIEW)` among complete variants. It can include failures. There is **no composite score** and no pass: use task goals and human review to choose a direction.
- [Review intent and evidence](audit.md#review-intent-and-evidence) for each variant. Keep raw counts, including justified choices. Don't remove a useful distinction to win the comparison. Remeasure changed variants under the same conditions.
- After choosing a direction, have someone else run the full [audit workflow](audit.md) on the finished build.
