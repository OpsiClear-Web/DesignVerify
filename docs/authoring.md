# Author and check DesignVerify

[Home](../README.md) · [Design guide](guide.md) · [Measurements](measurements.md) · [Advanced release verification](release.md#verify-a-release)

[Source map](#source-map) · [Build and check](#build-and-check) · [Rules](#change-a-rule) · [Examples](#illustrate-a-decision) · [UI review](#audit-the-interface-against-its-rules)

## Source map

Edit the source, not [generated views](../views/). The published pages also open as local files. Keep navigation as ordinary relative links so each page can be opened directly, offline or under the GitHub Pages project path.

| To change | Edit |
| --- | --- |
| Requirements and scope | [Rules](../graph/rules.yaml), [decisions](../graph/decisions.yaml), [elements](../graph/elements.yaml), [principles](../graph/principles.yaml), [checks](../graph/checks.yaml) and [evidence](../graph/evidence.yaml) |
| Shared limits or product assumptions | [Policy](../tools/policy.py) or [profiles](../profiles/). Keep product values out of shared limits. |
| Introduction and shared navigation | [Introduction](../index.html) and [site styles](../site.css). Keep the same destinations and order on every public page; mark the current page. |
| Rules, examples, screens and journeys | [Rule descriptions](../tools/rulebook.py), [generator](../tools/build.py), [directory styles](../directories.css), [reader template](../tools/examples.html) and [illustrations](../tools/illustrations/) |
| Demos, studies and sample inputs | [Practice directory](../demos.html) and [examples](../examples/). These are source files, not build outputs. |
| Optional design tools | [Rebuild a design](../examples/rebuild.html), [visual glossary](../examples/language.html), [style preview](../examples/style.html) and [preference brief](../examples/preferences.html). Keep appearance choices out of the verification policy. |
| Public commands | [Project dependencies and entry point](../pyproject.toml), [command line](../tools/cli.py) and [page diagnostic](../tools/pagecheck.py) |
| Source tools | [Brief](../tools/design.py), [guidance](../tools/guidance.py), [measurement](../tools/measure.py), [designer study](../tools/review.py), [release](../tools/release.py) and [verification](../tools/verification/) |
| Proofs and their links to observations | [Model bindings](../tools/model_checks.py), [DesignVerify.lean](../DesignVerify.lean), [Lake configuration](../lakefile.toml) and [formal checks](../tools/formal.py) |

## Build and check

Run from the repository root with [uv](https://docs.astral.sh/uv/). The scripts declare their Python dependencies. Run only trusted sources: the build consumes authored HTML and the proof checks run Lean code.

```sh
uv run tools/build.py
```

The default build validates the graph and regenerates:

- **HTML:** [Rules](../views/rules.html), [Examples](../views/examples.html), [Screens](../views/screens.html) and [Journeys](../views/journeys.html).
- **Markdown:** [rules and verification methods](../views/rules.md), [principles](../views/principles.md), [evidence](../views/evidence.md) and the [profile report](../views/profile-report.md). Link a rule with `rules.md#rule-ID` and a method with `rules.md#check-ID`, e.g. [visual inspection](../views/rules.md#check-visual).

The default build doesn't require the Lean compiler. Read the profile report even on success:

- **PASS / FAIL** compare the named settings with their criterion, not a rendered screen.
- **UNKNOWN** means missing or invalid input or an unavailable check.
- **REVIEW** requires observation. It isn't a pass, even after a successful strict build.

### Check the browser pages

Install [Google Chrome](https://www.google.com/chrome/). After building, run the offline Playwright scripts:

```sh
uv run tools/smoke.py
uv run tools/smoke_demos.py
```

The [guide checks](../tools/smoke.py) exercise navigation, search, examples and study views. The [demo checks](../tools/smoke_demos.py) exercise local tasks, recovery, lesson links and separation of guided practice from blind trials. No web server is needed. Follow with the [UI review](#audit-the-interface-against-its-rules). The public [page diagnostic](measurements.md#inspect-one-page) doesn't run site scripts or exercise these interactions.

### Check the model and catalogue

Install [Lean](https://lean-lang.org/install/) with the [pinned toolchain](../lean-toolchain) on `PATH`.

```sh
lake build
uv run tools/build.py --strict
```

`lake build` checks the standalone `DesignVerify` library in the `design_verify` package. Both catalogue builds validate rule bindings. Only `--strict` runs Lean to audit axioms, check finite agreement cases and derive [supporting lemmas](guide.md#what-lean-proves) from the checked proofs before writing views. Rebuilding without `--strict` replaces those views without the dependency information.

The strict build rejects FAIL, UNKNOWN and unresolved evidence `verify` flags, including settings outside a particular brief. A profile or evidence failure can leave newly written reports; use the exit status, not the presence of files.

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
4. **Assign scope once.** Each adopted rule belongs to one [decision](../graph/decisions.yaml) with `id`, `priority`, `intent`, actionable `remedy` and `rules`. Omit `when` for universal guidance or use one selector, e.g. `when: graph`, `when: platform:mobile` or `when: style:utility`. Split decisions when scopes differ. Never infer input from platform.
5. **Link only relevant mathematics.** Omit `model` if there's no specific property to establish. Otherwise state the conditional conclusion in `claim`, its premises in `assumes`, the check route in `via` and what remains to observe in `open`. Use `{key}` for shared limits. Add `computed` when Python does more than the route description explains, as in [time limits](guide.md#what-lean-proves). `via: model` has no product calculation.
6. **Illustrate and inspect.** Add a [primary comparison](#example-pairs-and-variants) for each current product when adopting a rule. When changing one, review those comparisons and their variants together. Rebuild and follow the rule to its examples, sources and any model. Run `uv run designverify explain space-proximity-ratio` with the relevant ID. Check the requirement, rationale, applicability, verification, evidence and remedy against the source records. For task-specific advice also try `uv run tools/design.py examples/editor.yaml --explain space-proximity-ratio`.

### Bind a model

Register each modelled rule ID in [model checks](../tools/model_checks.py) with its route and principal theorem names. [Typed observations](measurements.md#row-formats) include the [route's theorem](../tools/verification/traces.py) automatically: use `("range",)` for a range check alone. Name only additional conclusions, never supporting lemmas.

The build derives `proofs` for the catalogue. It rejects `proofs` in rule YAML, an unregistered pairing or a missing or unrelated conclusion. Review the statement against the claim: a valid binding can't tell you whether the prose overstates the theorem.

For consequential guarantees, include checked counterexamples alongside the passing case. Test the boundary, a nearby failure and a broken premise. For example, keep the reported displacements correct but omit a required box. Check the generated case as well as the general predicate; a missing observation mustn't disappear from both sides of the comparison.

## Illustrate a decision

Choose the smallest example that shows the failure. Use a pair for one decision, a screen for interacting rules and a journey when the consequence appears later. Screens and journeys combine adopted rules; they don't add index entries.

### Example pairs and variants

Each adopted rule has a primary **Do / Avoid** pair in Medical EHR, Rail, Online shop and Audio studio. This is a standard for the published guide, not a claim that every rule applies to every design. For a scoped rule, show a task where the condition holds. For example, illustrate a desktop layout in the product’s desktop workflow, not as a requirement for its mobile screens.

Keep the same product order in the reader, directories and demos. In [illustrations](../tools/illustrations/), use [ehr](../tools/illustrations/ehr/) for Medical EHR, the root for Rail, [shop](../tools/illustrations/shop/) for Online shop and [studio](../tools/illustrations/studio/) for Audio studio. Prefix lesson fragments with `ehr-`, nothing for Rail, `shop-` or `studio-` respectively. Keep existing links stable.

A primary record has the rule `id`, `title`, `lead`, `do`, `avoid`, `why` and `risk`. The two HTML snippets are trusted authored content, never user data. Keep task, facts and unrelated styling alike. Use fictional records for Medical EHR and illustrate interface decisions, not clinical guidance or compliance claims.

Give each product a real decision, not a noun swap. For example, [finding a station](../views/examples.html#type-qualified-names) starts with its name, while [choosing between namesakes](../views/examples.html#ehr-type-qualified-names) also requires checking the record number. Ask what the person knows at the start, which cue changes the choice and what a mistake would cost.

Within a product, keep only the clearest pair if the others just change nouns. For another exception, failure or trade-off, append to `variants`. Use a stable lowercase hyphenated `key` instead of `id` and the same six content fields. The `--key` suffix keeps links independent of reading order. Compare the [source](../tools/illustrations/shop/interaction.yaml) and [inline-link example](../views/examples.html#shop-state-target-size--inline-link).

After rebuilding, run the [guide checks](#check-the-browser-pages). They compare each product’s primary IDs with the adopted rules, not a fixed total. A variant or a link to another product cannot fill a gap. Switch products on the same rule, try a product-specific phrase and a shared rule ID in **Quick find**, and reopen saved links with and without JavaScript.

Read the pair **without captions** first. What happened, to which item, and what can the person do now? In the [delivery quote](../views/examples.html#shop-time-indicator-delay), track one fee over time and reconcile it with the order total. Don't present a later observation as a second charge. If several cues change together, explain the combined effect.

Use a diagram when the relationship is the lesson: show which request matches which chart, or where a failed check stops a save. Label each path, give the diagram a text equivalent and check it at narrow widths and in forced colours. A still doesn't prove timing, keyboard behaviour or comprehension.

### Screens and journeys

- **[Screens](../tools/illustrations/screens/):** give each topic one `sample` per context. Both sides use the same content. Change the cues under discussion; explain the effects in `why` and `risk`. Give a concrete `check` that could reverse the recommendation. A polished **Avoid** should still reveal a task failure.
- **[Journeys](../tools/illustrations/journeys/):** register the journey in the [generator](../tools/build.py) and add its file, following [Rail comparison](../tools/illustrations/journeys/rail-comparison.yaml). Supply `title`, task `lead`, three `steps`, a shared `risk`, a `question`, two viable `options`, a conditional `choice` and a `check` that could reverse it. Each step and option has a `title`, distinct HTML `sample`, one-sentence `why` and adopted `rule` ID. Use three different rules for steps (including a `must`) and two different `should` rules for options. Add another product only when it teaches a different trade-off.

Review neighbouring **Do** examples together. Compare [Solo in the mixer](../views/examples.html#studio-space-alignment-axes), [at larger text sizes](../views/examples.html#studio-type-user-scaling) and [when selected](../views/examples.html#studio-state-component-states). Size may adapt; the selected cue should still mean selected.

## Audit the interface against its rules

Start at [D-1042](../index.html#sample). On **Darken the record number**, press Home, use the arrow keys and try End. Check the original `#999999`, the threshold and the darker `#555555` on opaque white: `#777777` is still below 4.5:1, while `#767676` meets it. Without JavaScript, compare the static measurements.

Follow [Read the contrast rule](../views/rules.html#rule-color-contrast) → [Chart review · Medical EHR](../views/examples.html#ehr-color-contrast) → **How to verify** → **wcag-1.4.3**. Return and check focus returns to that source link. Continue to [two charts](../views/examples.html#ehr-screen-economy), [the mismatch](../views/examples.html#ehr-journey) and [the demo](../examples/ehr.html?from=ehr-journey). Check that the mismatch saves nothing and that recovery adds one note to D-1042 only. Use **Back to lesson**. Repeat with a product filter and check that both lesson and filter return. Try a different path from the [duplicate-submission rule](../views/rules.html#rule-state-duplicate-submission) through the shop example to the missing payment reply.

Open **Screens**, **Journeys** and **Demos** directly and through the site links. Each should have its own address and useful content without opening a dialog or changing settings. Check **Examples** opens [Medical EHR](../views/examples.html#ehr-type-qualified-names) in **All products** on a first visit. Use **Quick find** to search `stockroom pick list`. In **Choose example**, change the product and press Escape: the lesson and filter should stay put. Repeat and confirm with **Open example**. Follow the visible product, screen and journey links, use **Choose screen** and return to the saved example.

Repeat with keyboard and pointer, at a wide viewport and at 320 CSS px, with enlarged text, forced colours and reduced motion. Record the page, state, input, expected outcome, observation and any remaining uncertainty.

| Rule | What to check |
| --- | --- |
| [Orientation](../views/rules.md#rule-state-orientation) | Check the tab title, current location, shared navigation order and return path after navigation and Back. Reload a direct lesson link. From a demo launched with `?from=`, return to that lesson. |
| [Action labels](../views/rules.md#rule-state-action-labels) | Before activation, ask fresh users what will change and on which item. Compare predictions with actual outcomes. A successful click alone doesn't test wording. |
| [Primary actions](../views/rules.md#rule-state-primary-actions) (review) | Ask someone to [compare the same rule in Rail](guide.md#find-and-compare-examples), then browse the next example. Count competing main choices in each visible state (reader, search, chooser), not DOM nodes or all menus combined. Instead of two **Next** links, name the product beside or after the article and reserve **Previous** and **Next** for the sequence. Keep repeats that help people reach a destination or recover. |
| [Icon buttons](../views/rules.md#rule-shape-icons) | Compare the [compact toolbar](../views/examples.html#ehr-shape-icons--compact-toolbar) with [the input tests](guide.md#when-two-goals-compete). Check the accessible name before, during and after hover and keyboard focus. Test the actual control, not the still. |
| [Focus order](../views/rules.md#rule-state-focus-order), [visibility](../views/rules.md#rule-state-focus-visible) and [recovery](../views/rules.md#rule-state-focus-recovery) | Move forward and back, open and dismiss Quick find, filter results and return. Check meaningful order, visible focus clear of overlays and onward navigation from the correct item or fallback. |
| [Target size](../views/rules.md#rule-state-target-size) | Measure both sides of actual hit areas, including edge taps and neighbours. Apply the [input and profile floors](guide.md#can-a-compact-row-still-work), including 44 CSS px for touch and mixed input. |
| [Responsive priority](../views/rules.md#rule-space-responsive-priority) | Interrupt the task, resize and resume. Check the primary action and necessary cues remain usable and collapsed content stays reachable. |
| [Contrast](../views/rules.md#rule-color-contrast) | Measure actual composited pairs in each state, including focused labels and indicators. Don't round up. Check ordinary text at 4.5:1 and large text and essential non-text cues at 3:1, applying the rule's classifications. |

With JavaScript off, check that direct links and stills remain readable. Keep [blind study](guide.md#run-a-blind-study) pages separate: `#only-a`, `#only-b`, `#only-c`, plain Trial X and Trial Y must not expose practice hints or guide links. Keep the guided controls for X in `#practice` only.

These checks guide revisions. They don't replace [release approval](release.md#2-approve-the-plan), [workflow evidence](release.md#workflow-evidence) or [runtime evidence](release.md#runtime-evidence).
