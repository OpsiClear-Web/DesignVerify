# Author and check DesignVerify

[Home](../README.md) · [Design guide](guide.md) · [Measurements](measurements.md#measure-layouts) · [Release verification](release.md#verify-a-release)

[Source map](#source-map) · [Build and check](#build-and-check) · [Rules](#change-a-rule) · [Examples](#illustrate-a-decision) · [UI review](#audit-the-interface-against-its-rules)

## Source map

Edit the source, not [generated views](../views/). The demos and visual guide already work from a local clone; build after changing their inputs.

| To change | Edit |
| --- | --- |
| Requirements and scope | [Rules](../graph/rules.yaml), [decisions](../graph/decisions.yaml), [elements](../graph/elements.yaml), [principles](../graph/principles.yaml), [checks](../graph/checks.yaml) and [evidence](../graph/evidence.yaml) |
| Shared limits or product assumptions | [Policy](../tools/policy.py) or [profiles](../profiles/). Keep product values out of shared limits. |
| Guide layout and content | [HTML template](../tools/examples.html), [illustrations](../tools/illustrations/) and [generator](../tools/build.py) |
| Demos, studies and sample inputs | [Home page](../index.html) and [examples](../examples/). These are source files, not build outputs. |
| CLI behaviour | [Brief](../tools/design.py), [guidance](../tools/guidance.py), [measurement](../tools/measure.py), [designer study](../tools/review.py), [release](../tools/release.py) and [verification](../tools/verification/) |
| Proofs and their links to observations | [DesignVerify.lean](../DesignVerify.lean), [Lake configuration](../lakefile.toml) and [formal checks](../tools/formal.py) |

## Build and check

Run from the repository root with [uv](https://docs.astral.sh/uv/). The scripts declare their Python dependencies. Run only trusted sources: the build consumes authored HTML and the proof checks run Lean code.

```sh
uv run tools/build.py
```

The default build validates the graph and regenerates the [visual guide](../views/examples.html), [rules](../views/rules.md), [decisions](../views/decisions.md), [principles](../views/principles.md), [checklist](../views/checklist.md), [coverage matrix](../views/matrix.md), [evidence](../views/evidence.md) and [profile report](../views/profile-report.md). It doesn't need Lean. Read the report even on success:

- **PASS / FAIL** compare the named settings with their criterion, not a rendered screen.
- **UNKNOWN** means missing or invalid input or an unavailable check.
- **REVIEW** requires observation. It isn't a pass, even after a successful strict build.

### Check the browser pages

Install Google Chrome. After building, run the offline Playwright scripts:

```sh
uv run tools/smoke.py
uv run tools/smoke_demos.py
```

The [guide checks](../tools/smoke.py) exercise navigation, search, examples and study views. The [demo checks](../tools/smoke_demos.py) exercise local tasks, recovery, lesson links and separation of guided practice from blind trials. No web server is needed. Follow with the [UI review](#audit-the-interface-against-its-rules).

### Check the model and catalogue

Install [Lean](https://lean-lang.org/install/) with the [pinned toolchain](../lean-toolchain) on `PATH`.

```sh
lake build
uv run tools/build.py --strict
```

`lake build` checks the standalone `DesignVerify` library in the `design_verify` package. The strict build checks linked theorems, audits axioms and checks finite agreement cases before writing views. It rejects FAIL, UNKNOWN and unresolved evidence `verify` flags, including settings outside a particular brief. A profile or evidence failure can leave newly written reports; use the exit status, not the presence of files. See [What Lean proves](guide.md#what-lean-proves).

To check a [custom profile](guide.md#choose-a-profile), use `uv run tools/build.py product --strict` for `profiles/product.yaml`. This writes to the same `views/` directory. The illustration reference remains the default profile. Rebuild with the default before publishing the shared views.

### Run the Python tests

```sh
uv run --with "pyyaml>=6" --with fonttools==4.61.1 python -B -m unittest discover -s tools
```

## Change a rule

Start with a concrete failure. If an existing rule already covers it, improve the example, measurement or exceptions. Merge duplicates only when the failure and conditions match. Keep separate rules if one can pass while the other fails. Correct or remove unsupported claims; `status: proposed` records a gap, not a pass.

1. **State the requirement once** in [rules.yaml](../graph/rules.yaml). Use a stable `id`, observable `rule`, `level` (`must` or `should`), `elements` (first determines placement), `principles` and `check`. Link applicable `params` and evidence. For every adopted rule specify a `metric` with the task, observations and units or denominator. Prefer wrong selections per attempt to a score for matching a convention.
2. **Record the basis.** In [evidence.yaml](../graph/evidence.yaml), give each source one record with claim, citation and limits. `scope` is required for empirical and heuristic sources. Put open citation questions in `verify`. A flagged source doesn't count toward the basis; no flag doesn't mean independent verification. Sources for a diagnostic or check aren't automatically sources for the rule.
3. **Separate policy from findings.** Mark local extensions and numbers `chosen: true` and state where they apply. Give inputs and formulas for derived values. Reference [shared limits](../tools/policy.py) as `{key}` in rules and `measure.formula`. For each diagnostic state `assumes` and `limits`. Use `threshold: null` when there's no standalone target; otherwise justify it in `threshold_basis`.
4. **Link the model.** For each adopted rule put relevant public theorem names in `proofs`. In `model`, state `claim`, `assumes`, `via` and `open`. Separate calculations on declared inputs from observations of the interface. Don't change a rule's basis or verification method to fit a theorem.
5. **Assign scope once.** Each adopted rule belongs to one [decision](../graph/decisions.yaml) with `id`, `priority`, `intent`, actionable `remedy` and `rules`. Omit `when` for universal guidance or use one selector, e.g. `when: graph`, `when: platform:mobile` or `when: style:utility`. Split decisions when scopes differ. Never infer input from platform.
6. **Illustrate and inspect.** Give each adopted rule a comparison somewhere, not a quota per product. Rebuild and follow it from the index to the example, evidence and model. Run `uv run tools/design.py examples/editor.yaml --explain space-proximity-ratio` with the relevant context and rule ID to check the advice and its limits.

## Illustrate a decision

Choose the smallest example that shows the failure. Use a pair for one decision, a screen for interacting rules and a journey when the consequence appears later. Screens and journeys combine adopted rules; they don't add index entries.

### Example pairs and variants

In [illustrations](../tools/illustrations/), use the root for Rail, [shop](../tools/illustrations/shop/) for Online shop and [studio](../tools/illustrations/studio/) for Audio studio. A primary record has the rule `id`, `title`, `lead`, `do`, `avoid`, `why` and `risk`. The two HTML snippets are trusted authored content, never user data. Keep task, facts and unrelated styling alike.

If only the nouns change, keep the clearest pair. For another exception, failure or trade-off in the same product, append to `variants`. Use a stable lowercase hyphenated `key` instead of `id` and the same six content fields. The `--key` suffix keeps links independent of reading order. Compare the [source](../tools/illustrations/shop/interaction.yaml) and [inline-link example](../views/examples.html#shop-state-target-size--inline-link).

Read the pair **without captions** first. What happened, to which item, and what can the person do now? In the [delivery quote](../views/examples.html#shop-time-indicator-delay), track one fee over time and reconcile it with the order total. Don't present a later observation as a second charge. If several cues change together, explain the combined effect. A still doesn't prove timing, keyboard behaviour or comprehension.

### Screens and journeys

- **[Screens](../tools/illustrations/screens/):** give each topic one `sample` per context. Both sides use the same content. Change the cues under discussion; explain the effects in `why` and `risk`. Give a concrete `check` that could reverse the recommendation. A polished **Avoid** should still reveal a task failure.
- **[Journeys](../tools/illustrations/journeys/):** register the journey in the [generator](../tools/build.py) and add its file, following [Rail comparison](../tools/illustrations/journeys/rail-comparison.yaml). Supply `title`, task `lead`, three `steps`, a shared `risk`, a `question`, two viable `options`, a conditional `choice` and a `check` that could reverse it. Each step and option has a `title`, distinct HTML `sample`, one-sentence `why` and adopted `rule` ID. Use three different rules for steps (including a `must`) and two different `should` rules for options. Add another product only when it teaches a different trade-off.

Review neighbouring **Do** examples together. Compare [Solo in the mixer](../views/examples.html#studio-space-alignment-axes), [at larger text sizes](../views/examples.html#studio-type-user-scaling) and [when selected](../views/examples.html#studio-state-component-states). Size may adapt; the selected cue should still mean selected.

## Audit the interface against its rules

Test a real path: open `index.html` → **Find a rule** → search `stockroom pick list` → open the example. Use **Product filter** to open **Browse**. Change the selection and press Escape; the original lesson and filter should remain. Repeat and confirm with **Open example**. Follow a lesson into practice and use **Back to lesson**. Check that both the lesson and filter return.

Repeat with keyboard and pointer, at a wide viewport and at 320 CSS px, with enlarged text, forced colours and reduced motion. Record the page, state, input, expected outcome, observation and any remaining uncertainty.

| Rule | What to check |
| --- | --- |
| [Orientation](../views/rules.md#rule-state-orientation) | Check the tab title, current location, shared navigation order and return path after navigation and Back. Reload a direct lesson link. From a demo launched with `?from=`, return to that lesson. |
| [Action labels](../views/rules.md#rule-state-action-labels) | Before activation, ask fresh users what will change and on which item. Compare predictions with actual outcomes. A successful click alone doesn't test wording. |
| [Focus order](../views/rules.md#rule-state-focus-order), [visibility](../views/rules.md#rule-state-focus-visible) and [recovery](../views/rules.md#rule-state-focus-recovery) | Move forward and back, open and dismiss the index, filter results and return. Check meaningful order, visible focus clear of overlays and onward navigation from the correct item or fallback. |
| [Target size](../views/rules.md#rule-state-target-size) | Measure both sides of actual hit areas, including edge taps and neighbours. Apply the [input and profile floors](guide.md#can-a-compact-row-still-work), including 44 CSS px for touch and mixed input. |
| [Responsive priority](../views/rules.md#rule-space-responsive-priority) | Interrupt the task, resize and resume. Check the primary action and necessary cues remain usable and collapsed content stays reachable. |
| [Contrast](../views/rules.md#rule-color-contrast) | Measure actual composited pairs in each state, including focused labels and indicators. Don't round up. Check ordinary text at 4.5:1 and large text and essential non-text cues at 3:1, applying the rule's classifications. |

With JavaScript off, check that direct links and stills remain readable. Keep [blind study](guide.md#run-a-blind-study) pages separate: `#only-a`, `#only-b`, `#only-c`, plain Trial X and Trial Y must not expose practice hints or guide links. Keep the guided controls for X in `#practice` only.

These checks guide revisions. They don't replace [release approval](release.md#2-approve-the-plan), [workflow evidence](release.md#workflow-evidence) or [runtime evidence](release.md#runtime-evidence).
