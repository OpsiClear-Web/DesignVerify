# Review a design with DesignVerify

[Home](../README.md) · [Measurements](measurements.md#measure-layouts) · [Release verification](release.md#verify-a-release) · [Authoring](authoring.md)

- **Explore:** [Visual guide](#use-the-visual-guide) · [Design brief](#get-a-design-brief)
- **Adapt:** [Context](#describe-your-context) · [Profile](#choose-a-profile) · [Trade-offs](#decide-what-to-change)
- **Evaluate:** [Layout diagnostics](#read-layout-diagnostics) · [Composition](#test-a-composition-not-a-doctrine) · [Lean proofs](#what-lean-proves) · [Blind studies](#run-a-blind-study)

## Use the visual guide

Open `index.html` from your local copy. HTML links below identify local pages and specific examples; GitHub displays their source. Start with a task in **Demos**: [recover two seats](../examples/rail.html), [check a payment](../examples/shop.html), [resume a mix](../examples/studio.html) or [fix a mapping](../examples/counterexample.html). Follow the lesson links to compare choices. No money or bookings change hands.

| In the [Visual guide](../views/examples.html) | Try this |
| --- | --- |
| **Rule index** | **Find a rule** on the home page opens the index with focus in search. Try `stockroom pick list`, or filter by **Proportion** and **Hit the intended control and cancel a slip**. Each rule appears once. **Show all** resets search and filters. |
| **Examples** | Start with **All products**. The arrows move through examples of one rule across products, then to the next rule. Compare [mixed input](../views/examples.html#shop-state-target-size--mixed-input) and [an inline link](../views/examples.html#shop-state-target-size--inline-link). Each **Do** and **Avoid** pair is one comparison. |
| **Screens** | Check whether the [compact checkout](../views/examples.html#shop-screen-variation) preserves the primary action. Screens are grouped by product. |
| **Journeys** | [Change the runner length](../views/examples.html#shop-journey-disclosure) and check the new total before paying. Journeys span products. Both options are viable: use the final check to decide when to switch. |

To narrow the examples, select **Product filter** (shows **All products** or the active product). This opens **Browse** at **Filter examples by product**. Choose the product, element and example, then **Open example**. For a whole screen, choose **Open screen**. Escape cancels unconfirmed changes. From a practice task, **Back to lesson** restores the lesson and product filter.

Product links in **Browse** switch immediately, keeping the same rule or topic where available. Compare names in [Rail](../views/examples.html#type-qualified-names), [Online shop](../views/examples.html#shop-type-qualified-names) and [Audio studio](../views/examples.html#studio-type-qualified-names).

The index also searches across chapters for terms such as `Gestalt`, `Fitts`, `Nielsen` or `HEART`. [Principles](../views/principles.md) are questions; [goals](../views/decisions.md) are decisions grouped by priority. With tab storage available, a same-tab reload restores filters, a matching query and scroll position, reopening the index only if it was open. Searches with no matches aren't restored.

**Try motion.** With JavaScript on, choose **Open bag** in the [shopping bag](../views/examples.html#shop-time-motion) **Do** example. Reverse it mid-slide with **Close bag**. Try Space or Enter on the [ticket](../views/examples.html#time-motion) and [pitch guide](../views/examples.html#studio-time-motion). Does the latest action take effect immediately? Compare **Skip animation**. Reduced motion and forced colours also skip transitions. On [screens](../views/examples.html#studio-screen-restraint), **Replay cues** shows competing motion when settings allow. Direct links and stills work without JavaScript.

### Read a rule critically

Open an example and expand **Formal model and evidence**. Follow a [theorem](../views/examples.html#lean-trial_accounting_exact), [check](../views/examples.html#check-user-test), [principle](../views/examples.html#principle-predictability) or [source record](../views/examples.html#evidence-heart-goals). Examples use the default desktop profile, not your product settings.

- **Scope** says when to consider a rule. **Level** says whether it's required (`must`) or recommended (`should`) within scope. Neither rates the evidence.
- **Basis** explains why. A study reports observations, a derivation follows from assumptions, a standard specifies requirements in scope and a heuristic suggests what to try. A source cited only by a check or diagnostic doesn't establish the rule.
- **Local choice** marks an extension beyond that support. A **House rule** is local policy: the [sans and monospace pairing](../views/rules.md#rule-type-families) is a `must` for utility styling, not a scientific finding or external mandate.
- **Measure** describes a local protocol, not a result. Keep the units, eligible population and denominator.

For example, [Kubovy et al.](https://pubmed.ncbi.nlm.nih.gov/9520318/) studied relative distances in dot patterns. [Palmer](https://pubmed.ncbi.nlm.nih.gov/1516361/) showed how a shared region can change grouping. Neither establishes the [1.5× minimum outer gap to maximum inner padding ratio](../views/rules.md#rule-space-proximity-ratio). That's a local choice about spacing tokens. The **nearer peer share** is a separate geometric heuristic. Try the [grouping example](../views/examples.html#space-common-region), then count wrong label-to-control matches after reflow.

## Get a design brief

Run commands from the repository root with [uv](https://docs.astral.sh/uv/). No build or Lean installation is needed for an ordinary brief.

```sh
uv run tools/design.py examples/editor.yaml
uv run tools/design.py examples/editor.yaml --explain space-proximity-ratio
uv run tools/design.py examples/form.yaml --all
```

In the [editor](../examples/editor.yaml), bind **Orders — Total → Ledger — Amount** to stable port IDs, not labels or positions. Reorder the rows, verify both endpoints and direction, then undo just that link. Keep commands visible. Restrict printable shortcuts to a focused, non-editing surface; respect text entry, input method composition and browser shortcuts. The [mobile form](../examples/form.yaml) instead asks you to correct a postcode without retyping the address.

Use **at most one** output option:

| Option | Result |
| --- | --- |
| None | Short brief: what to try, how it might fail, starting values and open reviews. |
| `--explain RULE` | One adopted rule's scope, basis, measurement plan, check, diagnostic formulas, assumptions and limits. |
| `--all` | Full review protocol and adopted rules with measurement plans, grouped by applicability and decision. |
| `--json` | Indexed report. `rules` maps IDs to `design_scope`, `applicability`, `level`, `basis`, `metric` and other rule data. See `evidence` for sources and `profile.checks` for `status`, `level` and `blocking`. |

In this report `basis` means rationale. In the [release catalogue](release.md#1-inventory-the-build), that's `rule_basis`; release `basis` distinguishes measured from attested evidence.

Combine a mode with `--profile NAME`, `--layout FILE.json` or `--verify` as needed. `--verify` requires [Lean](#what-lean-proves) and checks target minima, an optional row cap and selected [layout calculations](#read-layout-diagnostics).

| `design.py` exit | Next step |
| --- | --- |
| `0` guidance | Review the advice. Address layout findings, pending REVIEW and any active `should` warnings. |
| `1` blocked | Change the arrangement: it cannot meet a constraint. |
| `2` unusable or input error | Correct invalid input, an active `must` with FAIL or UNKNOWN, or missing or invalid data needed for recommendations (such as body size or weight) at **any** level. A missing compiler or failed verification with `--verify` also exits 2. |

## Describe your context

Save these six required fields under the sole top-level key `context` in `brief.yaml`. Run `uv run tools/design.py brief.yaml`.

```yaml
context:
  platform: desktop         # desktop or mobile
  product: node-editor      # node-editor, form, reader or dashboard
  density: high             # high or regular
  input: [mouse, keyboard]  # list supported inputs once: mouse, keyboard, touch, pen
  audience: professional    # professional, general or beginner
  theme: dark               # dark or light
```

`input` must be nonempty. Don't infer it from platform or viewport size. Add optional fields **inside** `context`:

- `task`: choose from the table. The first task in each row is the default. `find` also implies `search`.
- `goal`: nonblank text for people. Prose doesn't activate rules.
- `features`: list confirmed features once, e.g. `[editing, offline]`. Use feature names from the [decision table](../views/decisions.md), not platform, style or the derived scopes `pointer` and `professional`.
- `style`: `utility` for house conventions (including type pairing and restrained accents), `editorial` for a reading-led treatment, or omit if undecided. Compare `--explain type-families` across these choices. [Contrast](../views/examples.html#color-contrast) still applies; [release font checks](release.md#rule-and-scenario-evidence) still require both shipped families, even for `editorial`.
- `row_limit_px`: a positive finite maximum height in CSS px for a **single interactive row that cannot grow**, not a density preference.

| Product | Tasks, default first | Implied features |
| --- | --- | --- |
| `node-editor` | `connect`, `trace`, `find` | `graph`, `editing` (not `drag`) |
| `form` | `submit` | `forms`, `editing` |
| `reader` | `read`, `find` | `reading` |
| `dashboard` | `compare`, `find` | `data` |

Declare capabilities independently. The [read-only dashboard](../examples/dashboard.yaml) adds `features: [graph]` without enabling editing or dragging. Follow the supplier IDs through the collapsed groups: Cedar reaches Mill, but the two disconnected West warehouses don't create a route to Depot. Check the same relationships in a keyboard-accessible text view.

**Universal** means shared across briefs, not a law of perception. **Active** rules still have their own conditions. **Conditional** means a feature or style is unconfirmed; **outside** means a known mismatch. None is a waiver. Touch-only briefs still need keyboard access; keyboard-only briefs have no pointer-size recommendation. Selection doesn't replace [release workflow evidence](release.md#workflow-evidence).

For instance, compare `--explain space-soft-keyboard` on the form and editor. Where text entry supports an on-screen keyboard, including on a [convertible](https://learn.microsoft.com/en-us/windows/apps/develop/input/respond-to-the-presence-of-the-touch-keyboard), edit the last field with the real keyboard open. Can you see the caret, scroll to its message and use the correction without dismissing the keyboard? Check the edit survives opening, supported rotation and closing. This is distinct from [WCAG 2.2 AA 2.4.11](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html), which addresses author-created content entirely hiding a component as it receives keyboard focus.

## Choose a profile

Context describes the task. A profile supplies the design values and physical assumptions. The [default](../profiles/default.yaml) is a **desktop reference**, not mobile validation. It assumes 55 cm viewing distance and 96 CSS px per inch. For the dense editor it suggests 14 CSS px body text, 12 px inner padding and 24 px between groups. High density takes the lower spacing bounds; regular takes the upper. CSS px aren't native pt or dp. Check actual displays, fonts, distance and user scaling.

Copy `profiles/default.yaml` to `profiles/product.yaml`, set `name: product` and replace the assumptions. Keep `depth.z_order` names back to front. Use `--profile product` with `design.py` and `measure.py`. For a [strict profile build](authoring.md#build-and-check), run `uv run tools/build.py product --strict`.

Keep these map names and at least one nonblank token name per map. Values below are examples, not required thresholds. Use finite numbers, not booleans.

```yaml
shape:
  radius: {sm: 4, md: 10, lg: 12}
  stroke: {line: 1, thin: 2}
motion:
  duration_ms: {instant: 0, quick: 180}
  easing: {enter: ease-out, exit: ease-in}
```

- **Shape** (`should`): nonnegative radii and positive stroke widths in CSS px. Invalid or missing data warns and omits `shape` from JSON `guidance.tokens` without blocking other advice.
- **Motion** (`must` when `motion` is confirmed): nonnegative milliseconds; `ease`, `ease-in`, `ease-out`, `ease-in-out`, `linear`, `step-start` or `step-end`. Only then does the brief require and return `motion`. [Check states and reversals](measurements.md#check-typed-observations) and try reduced motion on and off; tokens don't prove playback.
- **Utility type** (`should` with `style: utility`): 5–7 named `type_roles` is a local range, not a finding from [Carbon](https://www.carbondesignsystem.com/building-blocks/foundations/typography/overview). Outside is FAIL; inside is REVIEW. Compare peer controls across screens. Does each role have a distinct purpose?
- **Graph text** (`must` with `graph`): each positive `type_roles.<role>.size` is also its canvas minimum in CSS px. Supply at least two positive, strictly increasing `zoom.slots`. `guidance.tokens.zoom_min_px` returns the first slot at or above each size (default `body` 14 → 14, `cardTitle` 16 → 18). Show detail at and above that slot; below it show a summary with detail available by selection or zoom. Check both sides visually (REVIEW). No eligible slot is FAIL; a malformed scale is UNKNOWN. Step ratios are a separate `should`.

A brief checks active settings. A strict build rejects FAIL and UNKNOWN across scopes, even for advisory settings. Neither clears REVIEW.

## Decide what to change

First rule out infeasible designs. Then use the local priority order: safety and correctness → accessibility and legibility → task effectiveness → comprehension and hierarchy → consistency and efficiency → aesthetic expression. This is policy, not a solver. A remedy is one possible tactic. At release both levels require evidence wherever applicable; only a demonstrated `should` failure can receive an [approved exception](release.md#2-approve-the-plan).

In JSON `guidance`, `preferences` are starting choices, `undetermined` lists unranked options to try and `conflicts` explains blocked arrangements. Counterexamples illustrate mistakes, not competing rules. In [Rail](../views/examples.html#journey), editing two seats together may save time; editing individually may make it clearer which seat stays put. Compare unintended changes and time to a correct booking. Neither design may report a failed booking as confirmed.

### Can a compact row still work?

Guidance and browser checks use the same minimum on **both** hit-area axes. For any pointer, take the maximum of 24 CSS px and `targets.pointer_min`. With touch, even touch alone, include 44 CSS px and `targets.touch_min` in that maximum. A 52 px pointer minimum still wins over 44 px touch. Measure hit areas, not icons.

Copy [the form](../examples/form.yaml) to `brief.yaml` and add `row_limit_px: 44` under `context`. With Lean installed, run:

```sh
uv run tools/design.py brief.yaml --verify --json
```

Read `verification.row` with the default profile:

- `witness`: the minimum `witness_px` fits, here 44. This doesn't establish space for labels, neighbours or the rendered hit area.
- Change the cap to 32 and rerun. `blocked` means no height can be at least 44 and at most 32. Let the row grow or move the control. Reduce padding or move details before shrinking labels.
- `no-pointer` (keyboard only) and `no-cap` mean the capped-row check doesn't apply.

Test actual interaction. The touch floor is local policy. [WCAG 2.2 AA 2.5.8](https://www.w3.org/TR/WCAG22/#target-size-minimum) allows exceptions such as spacing; [AAA 2.5.5](https://www.w3.org/TR/WCAG22/#target-size-enhanced) covers pointers generally. For nonessential dragging, provide a [non-drag pointer path](https://www.w3.org/TR/WCAG22/#dragging-movements) as well as keyboard access.

### When two goals compete

- **Type matching versus legibility.** At 14 px sans with 0.5 em x-height, matching a 0.625 em mono face gives [11.2 px](https://www.w3.org/TR/css-fonts-3/#font-size-adjust-prop), below a 14 px role minimum. Keep eligible slots and stroke minima. At a shared 14 px slot mono minus sans is +1.75 CSS px of x-height. The utility graph brief reports that difference at each distinct first detail slot, not a new token. Compare real identifiers, fallbacks and reading errors.
- **Privacy versus repeated entry.** Disconnect after delivery in [checkout](../views/examples.html#shop-state-redundant-entry). Resume with autofill off. Offer the authorised user “Same as delivery” without storing the address in an offline draft. Check caches, queues and account switching. [WCAG 2.2 A 3.3.7](https://www.w3.org/WAI/WCAG22/Understanding/redundant-entry.html) calls for prefill or selection in the same process, not storage across sessions. Require re-entry only when essential, necessary for content security or the information is no longer valid. Privacy or reconnection alone isn't an exception.
- **Motion versus attention.** Compare the [staggered update](../views/examples.html#time-choreography) with an instant change. Count wrong selections and time to a correct answer. Try [layered effects](../views/examples.html#depth-effects) together and off; check the least readable frame, keyboard focus and pointer access.

## Read layout diagnostics

```sh
uv run tools/design.py examples/editor.yaml --layout examples/messy.json --json
uv run tools/measure.py examples/tidy.json examples/messy.json
```

Both read supplied records, not screenshots or live controls. [Tidy](../examples/tidy.json) and [messy](../examples/messy.json) are synthetic. Missing observations aren't passes. See [Measure layouts](measurements.md#measure-layouts) for the data format.

**Start with `design.py`** for context-specific findings. In `layout.metrics`:

- `state-target-size` reports **below / interactive_count**. Count each `interactive: true` box once if either side falls short. In messy, `a3` is only 18 CSS px high. The fraction is **1/6**, not the 5/6 that meet both mouse minima. It doesn't establish hit testing or exceptions.
- `column-a` compares the left edges of `a1`, `a2` and `a3`: 37 − 19 = **18 CSS px** of spread. There's no pass threshold or normalised score. Do people miss a row? The separate `cards` entry checks collisions across both columns.

Declare same-layer `peers` explicitly; `group` doesn't imply them. Each peer set needs an `id` and at least two distinct existing item IDs in `items`. Omit `align` for collisions alone or choose `left`, `right`, `top`, `bottom`, `center-x` or `center-y`. For example:

```json
{"id":"column-a","items":["a1","a2","a3"],"align":"left"}
```

Use anonymous IDs and synthetic actions. `layout.action_count` counts supplied operations (zero means none checked). Read `layout.action_findings` separately from item `findings`. Both commands describe failed safeguards by ID with expected and actual behaviour, remedy and retry. Retry destructive operations only on disposable data. Capture fresh records and rerun.

**Use `measure.py`** to compare six [principle diagnostics](../views/principles.md), not target size. Grades describe the measure, not the screen. Each share uses its own eligible count; don't average them. Match tasks, conditions and denominators. `n/a` means insufficient observations, not zero; a dash means no standalone target.

| Grade | What counts |
| --- | --- |
| Heuristic | **Proximity:** grouped items nearer a peer than an outsider (ties miss). **Feedback:** events within local budgets; only completed commands count as hits, even if a failure was fast. **Forgiveness:** actions with recorded safeguards. |
| Grounded | **Contrast:** supplied pairs meeting applicable WCAG minima. Missing colour data leaves the share unknown. This isn't conformance. |
| Formal | **Legibility** and **predictability:** exact transcriptions and predictions over all planned trials. Null responses count as misses. Separately report people correct on every trial over everyone assigned. |

Both commands also summarise optional task outcomes (`layout.experience` in `design.py --json`). Count unaided, assisted and delegated success separately against **everyone assigned**. [Include disabled participants](https://www.w3.org/WAI/test-evaluate/involving-users/); usual assistive technology without human help counts as independent use. Compare times, ratings and response counts by outcome. Only two people in messy supplied ratings, both 5/5; neither failed nor abandoned the task. These descriptive results are outside Lean and release checks.

Add `--verify` to `design.py` to check selected geometry, sets and arithmetic for [composition and removal comparisons](measurements.md#test-a-composition). It doesn't verify the observations or decide which design people understand.

## Test a composition, not a doctrine

In the [pickup checkout](../views/examples.html#shop-journey), can a shopper verify two mugs, the $48 total and the branch, correct the branch and pay once? Keep that task fixed. Change one factor at a time, then test the combined design through a lost payment reply and retry.

| Question | Comparison that could change the design |
| --- | --- |
| [Gestalt grouping](../views/examples.html#space-common-region) | Hold positions fixed. Break an enclosure or repeat a shape on both panels. Does the change control appear to belong to the wrong address? |
| [Affordance or signifier?](../views/examples.html#shape-signifiers) | Ask what looks operable **before** interaction. Then try touch and keyboard. An inert label that looks active and an undiscoverable working control fail differently. |
| [Memory and attention](../views/examples.html#space-responsive-priority) | Interrupt checkout. Compare branch recall and lookups with the summary visible or collapsed. Separately repeat the accent nearby. Measure search time and misses; neither directly measures cognitive load. |
| [Colour interaction](../views/examples.html#shop-color-palette) | Change only the surround, then only the preceding view. Separate simultaneous contrast from afterimages and the mathematical contrast threshold. |
| [Proportion and grids](../views/examples.html#space-grid) | Compare a modular grid, content-led spacing, thirds and a golden-section split. Reject any split that crowds a translated branch name or hides the total. |
| [Hierarchy and reading](../views/examples.html#time-first-glance) | Vary scale, weight, alignment or contrast. Record fresh viewers' first unprompted choices in each language. An F or Z gaze path isn't a required focus order. |
| [Formalism](../views/examples.html#shape-single-divider) | Mask the words briefly. Trace boundaries, shapes, values and texture. Restore the words. Do the apparent groups contain the right facts? |
| [Form and function](../views/examples.html#state-task-model) | Can shoppers choose and correct the branch, including without sight? A polished checkout that sends the order to the wrong store fails. |

Apply [Occam's razor](https://plato.stanford.edu/entries/simplicity/) **after** checking what each option preserves. Try removing a frame, not the branch name. Include navigation and artwork in the first look. Compare mistakes and time; verify people can still find details, navigate and recover by keyboard at narrow widths. Repeated navigation should keep its [relative order](https://www.w3.org/TR/WCAG22/#consistent-navigation) unless users initiate a change. A local submenu or reflow needn't preserve pixel positions.

A historical precedent suggests a test, not a formula. In [Ma Yuan's moonlit garden](https://www.metmuseum.org/art/collection/search/44638), a figure in a dark frame balances a moon in open space. Try [moving a gap](../views/examples.html#studio-space-balance) without adding space. Put four equal-weight 8 px squares in groups A, A, B, B on one row. Centres `10, 30, 70, 90` and `10, 45, 55, 90` both average 50. The nearer-peer count falls from 4/4 to 2/4. Neither number tells you what people group together. Ask them.

### Did the service solve the problem?

Start with a recent attempt, including people who gave up or chose another route. In [the dish-drying example](../views/examples.html#shop-journey-discovery), the [job](../views/evidence.md#evidence-jobs-to-be-done) is to dry dishes with no spare counter, not to buy a rack. Watch the workaround, agree on success and [test revisions with affected people](../views/evidence.md#evidence-iso-9241-210).

Use [Nielsen's heuristics](../views/evidence.md#evidence-nielsen-heuristics) to inspect checkout. Then [watch someone try it](../views/evidence.md#evidence-norman-action-cycle):

| Inspect | Try to disprove it |
| --- | --- |
| Status and familiar language | Lose the reply. Can the shopper distinguish “payment pending” from “ready for pickup” in their own words? |
| Control and consistency | Change the branch from the bag and from review. Can they reverse either change without losing the mugs? |
| Prevention and recognition | Interrupt checkout. Can they spot and correct a wrong branch without remembering the previous screen? |
| Efficiency and minimalism | Add a shortcut for regulars. Can newcomers still find the full route and notice the total? |
| Recovery and help | If pickup becomes unavailable, can they find another branch or leave without being charged? |

Follow the result beyond the screen. For a [return](../views/examples.html#shop-journey-handoff), lose the confirmation after acceptance. Find who owns the case and verify one refund, not just a scanned pass. For a [delivery pass](../views/examples.html#shop-state-consequences), cancel on 20 May; on 2 June check access ended and no renewal charge posted. For [recommendations](../views/examples.html#shop-state-permissions), withdraw consent without closing the account; verify that tracking stops and distinguish tax invoices kept on separate grounds. Compare [later recollections](../views/evidence.md#evidence-peak-end-recall) with the actual outcome.

## What Lean proves

[DesignVerify.lean](../DesignVerify.lean) uses Lean's standard library only. A theorem says what follows **if its assumptions hold**. It doesn't say a screen meets them. Universal design scope isn't an axiom.

1. Find the [rule](../graph/rules.yaml), `level` and `metric`. Check its scope in [decisions](../graph/decisions.yaml), not a release exclusion. Trace the [source claim and limits](../graph/evidence.yaml), [shared limits](../tools/policy.py) and [profile inputs](../profiles/). Flagged sources don't support the rule.
2. Open the [coverage matrix](../views/matrix.md) or [release catalogue](release.md#1-inventory-the-build). In `model`, `claim` is the property, `assumes` the inputs and assumptions, `via` the check route and `open` what remains to observe. Follow `proofs` to the theorem statements. `via: model` checks no product input.
3. For [typed observations](measurements.md#check-typed-observations), agree on samples **before** collection. `uv run tools/formal.py PLAN.json OBSERVED.json` compares records with the plan, not the whole rule. Correct trial accounting doesn't show that anyone understood a design.
4. For a release, inspect the [approved plan, observations and receipt](release.md#verify-a-release). Covering each applicable obligation with a sufficient finding doesn't prove **one design can satisfy all rules together**. A theorem link supplies no observation.

**Example: ordinary text.** The `visible-contrast` decision gives [`color-contrast`](../views/rules.md#rule-color-contrast) universal scope. [WCAG 1.4.3](https://www.w3.org/TR/WCAG22/#contrast-minimum) defines the AA minimum and exceptions; `{text_ratio}` supplies 4.5. For **each** normalised background luminance, opaque black or white meets 4.5:1. The choice can change. For **fixed** black across `[0.2, 1]`, the worst ratio is `(0.2 + 0.05) / 0.05 = 5`. Neither the interval proof nor bounds on alpha blending establish sRGB conversion, sampling or readability. Measure actual composited pairs and report the worst unrounded ratio by class and state.

Other limits matter in practice:

- **Constraints and coverage.** Compatible bounds yield a feasible value. Meeting stronger bounds implies meeting weaker ones. Exact case coverage pairs applicable obligations with sufficient findings. Every applicable `must` needs a pass; missing evidence can't be waived.
- **Layout and type.** Box containment, overlap, grid relations, reflow order and line capacity depend on supplied geometry and font metrics. A centroid with nonnegative weights and positive total lies within the coordinate range; zero total gives no centre. This says nothing about perceived balance.
- **Interaction.** Focus recovery needs stable IDs and an available fallback. Atomic handling of an effect and saved result for a durable intent key can establish at most one commit, not delivery. Fieldwise undo can't detect a change later reversed or a restored start date that invalidates an end date. [Concurrent undo](measurements.md#concurrent-undo) needs approved conflict units and write histories, not snapshots alone.
- **Information.** Filtering preserves retained IDs and order. A directed path proves reachability; a set containing the source, excluding the target and closed under outgoing edges proves the opposite.

Install [Lean](https://lean-lang.org/install/) with the [pinned toolchain](../lean-toolchain) on `PATH`. [Build commands](authoring.md#build-and-check) distinguish the standalone model from the linked checks. Strict builds, `design.py --verify`, `formal.py` and release verification check the model, linked theorems, catalogue and finite Python agreement cases for the selected profile. These cases neither prove Python correct on all inputs nor exercise the application.

The [axiom audit](https://lean-lang.org/doc/reference/4.32.0/Axioms/) permits only `propext`, `Classical.choice` and `Quot.sound`, not `sorry` or design postulates. Generated checks are named for dependency auditing; they aren't new design theorems. Independently review the compiler, verifier and statements. Challenge a guarantee by changing a fact that should reverse it: a reduced-motion update must preserve focus as well as content. Omitting focus from the plan isn't a successful observation.

## Run a blind study

These are two different studies, not reports of human results. Keep private records outside the repository. Get consent for anonymous responses and timing, allow withdrawal and agree on stopping and missing-data rules in advance. Show participants only their assigned materials, **not this guide or the answer keys**.

### Try the guide on unfamiliar design problems

This pilot tests designers' decisions, not whether users can operate an interface. The [case sheet](../examples/review.html) collects nothing.

1. Agree on the rubric below, group size, time limit and completion criteria before recruiting. Run `uv run tools/review.py plan STUDY --per-group 6`, replacing `STUDY` with a new private directory under an existing parent. Use a positive multiple of six per group for balanced case orders.
2. Recruit designers unfamiliar with the cases. Enrol them in shuffled row order from private `key.csv` (`code,group,order`), one code each. Keep assignments fixed: `guide` receives the [Visual guide](../views/examples.html); `no-guide` does not. Don't reassign withdrawals.
3. Show or print one local case at a time in assigned order: [A](../examples/review.html#only-a), [B](../examples/review.html#only-b), [C](../examples/review.html#only-c). No hints, feedback or group labels. Match setup and time allowance including lookup. Record responses by code and case; time from presentation to submission or stopping.
4. Give an independent human reviewer the blank, shuffled `scores.csv`, rubric, cases and responses in score-sheet order. Remove identifying details, credentials, resource references and other assignment cues. Keep the reviewer blind to group, order and timing. They score the seven fields after `failure` for completed answers. The facilitator adds attempt details separately by code and case. Keep every assigned row.

```csv
code,case,seconds,finished,failure,diagnosis,priority,decision,two_feasible_options,rationale,regression_check,unsupported_intervention
```

| Attempt | Record |
| --- | --- |
| Started | Finite nonnegative `seconds`. `failure=yes` or `no` for an observed setup or process failure or interruption, **not** an incorrect decision. |
| Finished | `finished=yes`; score all seven criteria `yes` or `no`. An omitted required element earns `no`. Only `two_feasible_options` on C may be `n/a` when retention is warranted. |
| Stopped early | `finished=no`; all seven criteria `unobserved`. |
| Not observed | Leave `seconds` empty. Enter `unobserved` for `finished`, `failure` and all seven criteria. Other blanks are unscored, not zero. |

Lock scores and key separately **before** decoding. Run `uv run tools/review.py report STUDY`. By group and case, compare assigned, finished, unfinished and missing counts, process failures per observed attempt and median seconds with counts separately for finished and unfinished work. Read each criterion as yes / (yes + no) alongside unobserved and n/a counts. No observations means no estimate.

Don't pool cases, treat repeated answers as independent or offset false positives against detections. The report describes entries; it cannot verify consent, blinding or evidence, or establish significance, causal benefit or compliance. If an error recurs with the guide, revise the advice and retry with fresh cases.

<details>
<summary>Facilitator and reviewer only: agree on scoring before sessions</summary>

Credit a diagnosis grounded in the views, the most important consequence to address or protect, a justified change or retention, and a repeatable check with an expected result. When change is warranted, look for two distinct feasible options and a reason to prefer one. Accept other solutions that protect the outcome. Lack of a defect doesn't automatically earn credit. Score `unsupported_intervention=yes` for a fix without evidence of a problem, even alongside a justified change. Asking to test uncertainty isn't a defect claim.

Compare `diagnosis` on A and B (detections) separately from `unsupported_intervention` on C (false positives). Use only observed answers for each denominator.

- **A — tool library.** Two holds say “Cordless drill”. Details lose the ID; D-271 was released instead of D-184. Carry the ID through details and release, or release from an identified row with target-specific confirmation. Weigh extra steps against risk. Reorder, release D-184 and verify D-271 remains held.
- **B — volunteer roster.** SH-302 was saved as a draft but returns as “Published”. Activity shows a draft and no notification. Prevent reliance on false coverage: derive status from the saved record, or show pending until refreshed and confirm only successful publication. Weigh immediacy against certainty. Save and return: SH-302 must show 09:30 as a draft with no notification. Stacked phone fields and equivalent 12/24-hour times aren't defects.
- **C — print queue (control).** Retain the behaviour. Both jobs say “Annual report”, but the ID stays visible and the user confirms a reversible pause of P-184, not cancellation. On return only P-184 is **Paused** with **Resume**; P-271 remains **Queued**. Check both IDs and next actions after reordering. User-initiated status change and reflow preserving shared navigation order aren't defects.

</details>

### Run a blind practice comparison offline

Compare two ways of connecting fields, not guided versus unguided development. Open [Trial X](../examples/trial-x.html) and [Trial Y](../examples/trial-y.html) locally **without `#practice`**. Keep the [shared brief](../examples/compare.yaml), design conditions and key away from participants.

1. Recruit [likely users](https://www.gov.uk/service-manual/user-research/using-moderated-usability-testing). Within each input group (keyboard only or mouse only), randomly assign equal numbers to X and Y. Prefer one fresh attempt each. If testing both, balance X→Y and Y→X and analyse first attempts separately. Match device, viewport, zoom and access setup; allow usual assistive technology.
2. Reload each time. Confirm only Orders ID → Ledger Reference exists and nothing is selected. Give only this prompt, without hints or demonstrations. Stop at completion or abandonment.

   > Make the **Sales** amount in Ledger come from the **Total** in Orders. Show how you know which way the data goes. Then undo just your change, leaving the existing connection intact.

3. Give each attempt a random code. Keep file, input and order in a separate lookup. Record endpoints at commit, direction shown, undo, final links, corrected mistakes, recovery and help requested versus given. Exclude personal data and clues to the UI.

```csv
code,committed_links,direction_shown,undo_used,final_links,original_kept,mistakes,help_requested,help_given,recovery,finished,exact,direction,restored,unassisted
```

Shuffle rows. A human reviewer independent of the designers and moderator scores the last four fields `yes`, `no` or `unobserved` **without the lookup or key**:

- **Exact:** only Orders Total → Ledger Sales / Amount was added at claimed success, not Tax or Returns.
- **Direction:** the person correctly identified source and destination before undo.
- **Restored:** undo removed that addition; ID → Reference stayed intact throughout.
- **Unassisted:** finished with all three yes and no help given. Self-correction counts.

Lock scores before decoding. Compare counts with denominators by input and order, including mistakes, recovery, help and unfinished attempts. Two implementations cannot isolate one cue. [Automated checks cannot determine accessibility](https://www.w3.org/WAI/test-evaluate/tools/selecting/).

<details>
<summary>Reveal design conditions only after scoring</summary>

Both designers originally received `examples/compare.yaml`. X also received the brief from `uv run tools/design.py examples/compare.yaml`; Y received requirements alone. Both have since been revised against the rules. Earlier simulations followed a narrow-layout repair to Y and preceded X's stable endpoint IDs. They establish neither first-draft parity nor human performance on the current pages.

For separate practice only, open [X in practice mode](../examples/trial-x.html#practice) and use **Swap amount rows** to check that the connection follows the endpoints. [Route A](../examples/route-a.html) and [Route B](../examples/route-b.html) are guided illustrations, not comparison arms. Connect two fields and undo while the new link is highlighted. Repeat with reduced motion: only the original link should remain. Trace the cue with `uv run tools/design.py examples/editor.yaml --explain time-choreography`.

</details>
