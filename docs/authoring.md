# Author and check DesignVerify

[Home](../README.md) · [Design guide](guide.md) · [Measurements](measurements.md) · [Advanced release verification](release.md#verify-a-release) · [Constitution](constitution.md)

[Source map](#source-map) · [Build and check](#build-and-check) · [Site design system](#site-design-system) · [Rules](#change-a-rule) · [Examples](#illustrate-a-decision) · [UI review](#audit-the-interface-against-its-rules)

## Source map

Edit the source, not [generated views](../views/). The published pages also open as local files. Keep navigation as ordinary relative links so each page can be opened directly, offline or under the GitHub Pages project path.

| To change | Edit |
| --- | --- |
| Requirements and scope | [Rules](../graph/rules.yaml), [decisions](../graph/decisions.yaml), [elements](../graph/elements.yaml), [principles](../graph/principles.yaml), [checks](../graph/checks.yaml), [evidence](../graph/evidence.yaml), [ontology](../graph/ontology.yaml) (single source of truth for classes, relations, property chains, controlled vocabularies, caveats, prerequisites, tensions and failure mechanisms), [art-history reference atlas](../graph/art_reference.yaml) (13 × 8 primitive × failure-operator matrix and 25 historical lineages), [Target-UI ontology](../graph/ui_ontology.yaml) (framework-agnostic UI tree, state/transition, and journey TBox) and [self-intents](../graph/self_intents.yaml) |
| Looks a design can claim | [Looks](../graph/looks.yaml); see [Add a look](#add-a-look) |
| Shared limits or product assumptions | [Policy](../tools/policy.py) or [profiles](../profiles/). Keep product values out of shared limits. |
| Introduction and shared navigation | [Introduction](../index.html), its [layout](../examples/landing.css) and the [site design system](#site-design-system). Keep the same destinations and order on every page with a header; mark the current page. |
| Audit page | [Audit a design](../audit.html), with its styles and scripts in [examples](../examples/). It finds faults; keep style advice out of it. |
| Rules, examples and cases | [Rule descriptions](../tools/rulebook.py), [profile checks](../tools/profile_checks.py), [generator](../tools/build.py), [directory styles](../directories.css), [reader template](../tools/examples.html) and [illustrations](../tools/illustrations/) |
| Practice, studies and sample inputs | [Examples](../examples/). These are source files, not build outputs. Study pages are linked only from the [guide](guide.md#run-a-blind-study), never from the site. |
| Public commands | [Project dependencies and entry point](../pyproject.toml), [primitives](../tools/primitives.py), [Lean term emitters](../tools/lean_emit.py), [TBox engine](../tools/tbox.py), [catalogue loader](../tools/catalog.py), [HTML views](../tools/views_html.py), [CLI operations](../tools/cli_ops.py), [CLI formatters](../tools/cli_format.py), [CLI analysis](../tools/cli_analysis.py), [command line](../tools/cli.py), [decisions & brief questions](../tools/decisions.py), [ontology engine](../tools/ontology.py), [ontology IR & completeness](../tools/ontology_ir.py), [Target-UI model](../tools/ui_model.py), [UI bridge](../tools/ui_bridge.py), [UI adapters](../tools/ui_adapters.py), [UI tree extractor](../tools/ui_extract.py), [live probes](../tools/live_probes.py), [reasoning calculi](../tools/calculus.py), [calibration benchmark](../tools/benchmark.py), [variant comparison](../tools/compare.py), [closed-loop self-verification](../tools/self_verify.py), [MCP server](../tools/mcp_server.py), [page checker](../tools/pagecheck.py), [Chrome launcher](../tools/chrome.py), [pixel contrast](../tools/pixelcheck.py), [accessibility tree](../tools/axcheck.py), [CI & visual reports](../tools/ci_report.py), [live & keyboard checks](../tools/livecheck.py), [layout blueprint](../tools/blueprint.py), [utility presets](../tools/presets.py), [search core](../tools/search-core.js), [rules search UI](../tools/rules-search-ui.js) and [examples reader](../tools/examples-reader.js). |
| What the command line and the Audit page measure | [Sampler](../tools/pagecheck.js) and [engine](../tools/findings.js), shared by both. List each rule the engine reports in `RULES` in [pagecheck.py](../tools/pagecheck.py): `designverify rules` reads it to mark what `check` measures. [Looks](../tools/lookcheck.js) have their own engine. Its Python half, [lookcheck.py](../tools/lookcheck.py), lists the rules it tests and repeats its arithmetic. The [Audit page's wording](../examples/audit-findings.js) needs an entry for each rule and reason, and the generated `examples/audit-meta.js` supplies rule metadata. |
| Evidence ledger | [Ledger](../tools/ledger.py): what counts as evidence, what expires it and the verdict. Its gate follows `missing_blocks`, `must_pass` and `mandatory_pass` in [DesignVerify.lean](../DesignVerify.lean); keep them in step. |
| Snapshot and repair evidence | [Asserted graph](../tools/ontology_graph.py) and [ON2 exporter](../tools/ontology_on2.py) for the two-entry [snapshot](#refresh-the-on2-snapshot); [visual repair comparison](../tools/repair_visual.py) for frame sizes, hashes and changed pixel counts. |
| Field evidence | [Capture](../tools/field_capture.py), [scoring and replay](../tools/field_benchmark.py) and [reviewed inputs and baseline](../field/). See [Check the field benchmark](#check-the-field-benchmark). |
| Instructions for agents | [The skill](../skills/designverify/SKILL.md) for auditing or constraining another design, and [AGENTS.md](../AGENTS.md) for this repository. Link to rules; don't copy them. |
| Constitution and first principles | [Constitution](constitution.md) and generated [summary](../views/constitution.md) / `views/constitution.html`: axiom families, admission gates, epistemic tiers, practical heuristics and excluded myths. |
| Source tools (optional & legacy release verifier) | [Brief](../tools/design.py), [guidance](../tools/guidance.py), [measurement](../tools/measure.py), [composition](../tools/composition.py), [layout metrics](../tools/layout_metrics.py), [canvas metrics](../tools/canvas_metrics.py), [shared browser fixture](../tools/test_browser.py), [capture](../tools/capture.py), [designer study](../tools/review.py), [release](../tools/release.py) and [verification](../tools/verification/) |
| Proofs and their links to observations | [Model bindings](../tools/model_checks.py), [EpistemicKernel.lean](../EpistemicKernel.lean) (reusable D–R–I epistemic laws), [DesignVerify.lean](../DesignVerify.lean), [Lake configuration](../lakefile.toml), [formal checks](../tools/formal.py) and domain checkers (`tools/formal_browser.py`, `tools/formal_cases.py`, `tools/formal_graph.py`, `tools/formal_profile.py`, `tools/formal_release.py`, `tools/formal_target.py`) |

## Build and check

Run from the repository root with [uv](https://docs.astral.sh/uv/). Run only trusted sources: the build consumes authored HTML and the proof checks run Lean code.

When regenerating `views/` to commit, run `uv run tools/build.py --strict` (see [Check the model and catalogue](#check-the-model-and-catalogue) below). A non-strict build omits Lean proof dependency blocks and will fail CI.

```sh
lake build
uv run tools/build.py --strict
```

The build validates the graph and regenerates:

- **HTML:** [Rules](../views/rules.html), the [example reader](../views/examples.html), [Cases](../views/cases.html), and generated pages `views/references.html`, `views/lean.html` and `views/constitution.html` (which includes the formal ontology and inference calculi).
- **Markdown:** [rules and verification methods](../views/rules.md), [principles](../views/principles.md), [evidence](../views/evidence.md), the [profile report](../views/profile-report.md) and the [constitution summary](../views/constitution.md). Link a rule with `rules.md#rule-ID` and a method with `rules.md#check-ID`, e.g. [visual inspection](../views/rules.md#check-visual).
- **Data:** generated search index `views/rules-index.json`, ontology graph `views/ontology.json`, unified interchange IR overlay `views/ontology-ir.json`, Ontopsy IR/DSL exports `views/ontology.ontopsy.json` and `views/ontology.ontopsy`, [ON2 snapshot](../views/ontology.on2) and Audit page metadata `examples/audit-meta.js`.

For fast validation without regenerating `views/`, run `uv run tools/build.py --check` or `uv run tools/build.py --check RULE_ID` to inspect one rule's metadata and illustrations.

For local drafting without Lean installed, `uv run tools/build.py` still validates the graph and writes `views/`, but drops Lean proof dependency blocks. Read the [profile report](../views/profile-report.md) even on success. It explains each status.

### Refresh the ON2 snapshot

The [snapshot](../views/ontology.on2) has two entries: `ontology` (the exact `views/ontology.ontopsy.json` bytes) and `graph` (the [asserted rulebook graph](../tools/ontology_graph.py)). The graph declares a dependency on `ontology` and records that exact ontology's semantic digest in `ontology_sha256`. This is a dependency declaration, not proof that the assertions follow from the ontology.

The [ON2 lock](../graph/ontology.on2.json) pins the ontology and graph semantic digests (`semantic_sha256` and `graph_semantic_sha256`). Its `sha256` is the logical archive root, not a file hash. It binds both digests, both entries' exact bytes and the graph index. Ordinary builds use the lock without Ontopsy. **If either entry changes**, review the change and regenerate with a trusted `ontopsy-on2` executable:

```sh
uv run tools/build.py --strict --ontopsy-on2 PATH_TO_EXECUTABLE
```

The [exporter](../tools/ontology_on2.py) checks the archive against Ontopsy's raw output. The strict build replaces the lock only after writing the views successfully. Commit the lock, source and views together. [Check and compare snapshots](guide.md#use-an-on2-snapshot).

### Check the browser pages

Install [Google Chrome](https://www.google.com/chrome/). After building, run the offline Playwright scripts:

```sh
uv run tools/smoke.py
uv run tools/smoke_demos.py
```

The [guide checks](../tools/smoke.py) exercise navigation, search, examples and study views. The [demo checks](../tools/smoke_demos.py) exercise the audit page, local tasks, recovery, lesson links and separation of guided practice from blind trials. No web server is needed. Follow with the [UI review](#audit-the-interface-against-its-rules). The public [page diagnostic](measurements.md#inspect-one-page) doesn't run site scripts or exercise these interactions.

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

Install Playwright's WebKit binary once so `test_first_visit.py` runs instead of skipping:

```sh
uv run playwright install webkit
uv run --with fonttools==4.61.1 python -B -m unittest discover -s tools
```

For fast offline iteration (zero Chrome/Playwright launch) or parallel local full runs:

```sh
uv run --with fonttools==4.61.1 tools/run_tests.py --fast
uv run --with fonttools==4.61.1 tools/run_tests.py --workers 4
```

To run the full closed-loop self-verification gate (formal ontology, public surfaces, live exploration, deterministic repair convergence and the held-out Gate #4 benchmark):

```sh
uv run designverify self-verify --with-benchmark
```

### Check the field benchmark

In a checkout with Chrome, run `uv run --locked tools/field_benchmark.py` offline. It scores [saved observations](../field/observations.json) against [blind labels](../field/review.json), then renders isolated specimens and checks each replay outcome against the [reviewed baseline](../field/baseline.json). A gain elsewhere cannot offset a regression. **Replay tests the detectors, not field recall.**

**Field captures, 2026-12-30 and 2026-12-31.** The [roster](../field/sites.json) covers 100 unique host–document pairs across 27 categories, with 171 documented exclusions. This convenience sample is not the held-out Gate #4 corpus or a test of scripted behaviour. Each pair of visits uses the same frozen HTML, same-origin CSS and locations in script-free Chrome. The assisted visit adds `--pixels` and, on 44 sites, 138 [exact resource grants](../field/assets.json): 69 stylesheets, one explicitly approved redirect destination, two font loads and 66 images. Of the images, 54 painted, ten supplied only dimensions and two requests failed or were cancelled.

Both visits were repeated for all ten sites with stored assisted pixel readings (118 samples, including 22 pixel readings). Compared with the [previous capture](https://github.com/OpsiClear-Web/DesignVerify/tree/a599dbd66f0c4942a54020729f288dde009f07c2/field), five had identical HTML and CSS hashes. That includes only the verified archived version of Adafruit, as the live page had rotated its product images. The other five had new HTML but unchanged CSS hashes, document facts, text paths and sampled styles. Approved asset hashes and availability matched on all ten. Scores, case decisions and coverage were unchanged.

Across all 100 sites, including cases not selected for scoring, the assisted visit measured 13,955 of 20,363 text runs and 7,918 of 10,584 controls. That left 6,408 runs and 2,666 controls unmeasured. No site was measured completely.

**Scored cases.** Two new AI reviewers independently matched the previous labels on all 1,290 pseudonymous cases without seeing detector results. No humans reviewed them. The cases covered 990 of 1,515 eligible text styles and contexts plus 300 document probes. The labels were:

- 1,209 clear and 73 faults: 69 low-contrast flat colour pairs, three missing root `lang` attributes and one zoom restriction. There were no title faults, so title recall is unknown.
- Four unknown viewport settings, two low-contrast samples with unresolved decorative status and two native disabled exemptions. Both exemptions were retained.

| Observation | Faults detected | Contrast detected | Missed (REVIEW / UNKNOWN) | False alarms | Confirmed clear |
| --- | ---: | ---: | ---: | ---: | ---: |
| Field, default | 19 / 73 | 15 / 69 | 30 / 24 | 0 | 660 / 1,209 |
| Field, pixels and approved resources | 38 / 73 | 34 / 69 | 3 / 32 | 0 | 906 / 1,209 |
| Isolated offline replay | 73 / 73 | 69 / 69 | 0 / 0 | 0 | 1,207 / 1,209 |

**Rendered failures and reference matches.** The 38 assisted detections are 34 contrast matches plus all four document faults. In `--json`, `rendered_failures` indexes all 40 direct text contrast failures among the selected assisted samples, not every failure on the pages. Its `exact` and `not_comparable` groups each give a `count` and `ids`:

- **`exact` (34).** The measured colours matched the labelled pair. For `ruby/t01`, only unobstructed ink measured 2.04:1 against 3:1. Independent checks confirmed the background, glyph masks, typography and colours. The overlapping area remains UNKNOWN.
- **`not_comparable` (6).** The rendered text failed against a different background. These are not extra reference detections. The plain-text report lists them too. Separate captures isolating one text node at a time confirmed at least one fully painted stroke pixel below the limit in each case.

Locate the text with `rendered_failures.references[case_id].where` and compare the original typography with `cases[case_id].assisted_reading`. Its [`ink_witness`](measurements.md#inspect-one-page), when present, shows one failing stroke pixel, not necessarily the minimum across antialiased edges.

For example, `material/t01` was labelled white on white. The rendered minimum was about 3.05:1 against 4.5:1. In the fragment with that minimum, 23 of 74 solid stroke pixels fell below the limit, including white on `#899194` at about 3.21:1. The rendering fails, but the original flat pair remains UNKNOWN in the field score.

**Unmatched references.** In `--json`, `assisted_misses` groups the 35 unmatched fault labels. Neither REVIEW nor UNKNOWN means confirmed clear.

- **Different rendering (31).** These include the six failures above, 14 pixel readings that met the limit and 11 changed CSS pairs that met it. None measures the labelled flat pair.
- **Non-rendered text (2, `nonrendered`).** `harvard/t01` had a 0 px font size and no positive area. An ancestor of `brooklyn/t02` had `display: none`.
- **Custom symbols (2, `custom_glyph`).** The `go/t06` arrow measured 4.48:1 and the `nsw-design/t01` check mark 2.74:1. The 3:1 limit applies only if the symbol is essential. Separate visual inspection found that each repeated adjacent words describing the action or guidance in this state. That observation does not grant an automatic exemption or change the REVIEW / UNKNOWN scores.

**Refresh the evidence.** Work in a separate checkout, retaining the approved baseline for comparison.

1. **Only with permission for public HTTPS requests**, run `uv run --locked tools/field_capture.py --collect fresh-observations.json` with a new output path. To allow extra resources on the assisted visit, review the site-specific grants and add `--assets field/assets.json`. Unused or unsuccessful grants earn no coverage. The offline benchmark fetches nothing.
2. Check URLs, dates, exclusions and missing inputs before placing the new observations in `field/observations.json`. Give independent reviewers only the output of `uv run --locked tools/field_benchmark.py --blind`, without findings or proposed changes. It uses `case-…` pseudonyms. After review, join decisions to true site IDs by the full `evidence_sha256` for each roster entry and observation, never by alias or position. Resolve disagreements and record the labels and fingerprints in `field/review.json`.
3. With `field/baseline.json` absent **only in the candidate checkout**, run `uv run --locked tools/field_benchmark.py --write-baseline --json`. The command never overwrites an existing baseline. Compare case IDs, evidence, outcomes and denominators with the approved version. Investigate discrepancies before committing the evidence, labels, baseline and updated table together.

### Encode recurring audit lessons in structure

When an audit misses a real fault or triggers a false positive twice, turn the minimized HTML into a permanent structural check rather than relying on prose reminders:

1. Minimize the failing or false-positive page to the smallest standalone HTML repro.
2. Promote it into a local regression corpus with `designverify benchmark --corpus DIR --add-repro repro.html --id SLUG` (repeat `--expect RULE_ID` for a flawed repro, or omit `--expect` for a clean false-positive regression), then verify with `uv run designverify benchmark --corpus DIR`.
3. For built-in detector fixes inside this repository, add the minimized page to `CORPUS` in [benchmark.py](../tools/benchmark.py) with `slice_name="regression"` (and add a check in [self_verify.py](../tools/self_verify.py) or unit tests if it affects DesignVerify's own pages).

Every flawed repro must trigger **all** its expected rule IDs; a clean repro must trigger **no** unexpected `FAIL` or `REVIEW`. Notices about unexercised keyboard focus and skipped hidden text are not detections. Incomplete measurements fail a submitted repro. Use a standalone page with visible text, not a fragment that depends on scripts or external files.

An incomplete calibration page blocks Gate #4 and contributes no true or false outcomes. The `regression` slice never contributes to calibration. Some built-in probes test detectors on native fields or media whose paint the static checker cannot read. They must meet every detector assertion; only the declared contrast gap (`paint_gap`) is allowed. Their `complete` flag still describes the whole capture. This exception is not available to `--corpus` entries.

The command exits `1` if either Gate #4 or any regression fails. Invalid inputs such as a flawed entry with no expected rules exit `2`. With `--json`, inspect `gate4.incomplete_ids`, `regressions.failed_ids` and the matching pages' `complete`, `missed_rules` and `false_positive_rules`.

On every push and pull request to `main`, [a workflow](../.github/workflows/check.yml) runs the proofs, strict build, split fast/browser Python test jobs, closed-loop self-verification and both browser scripts on Ubuntu. It also fails if a test is skipped, except those only for Windows, if any test module is missing from the split partition, or if the committed `views/` or `examples/audit-meta.js` differ from what the strict build writes.
See the results under [Actions](https://github.com/OpsiClear-Web/DesignVerify/actions/workflows/check.yml), where proofs, Python tests and browser pages pass or fail separately. The workflow doesn't publish the site.

## Site design system

[site.css](../site.css) holds every colour, type style, button and link style for pages with `<body class="site">`. Page styles only add layout. Use the tokens and classes below; don't write a colour, font size, weight, gap, corner or line width in a page.

| Colour | Use |
| --- | --- |
| `--site-ink` | Headings, body text, links, icons, controls and focus rings |
| `--site-muted` | Supporting text: leads, captions, notes and row details |
| `--site-paper` | The page, and text on ink |
| `--site-tint`, `--site-hairline` | Panels, hairlines |
| `--site-press` | A black button on hover, never text |
| `--site-good`, `--site-bad` | A result, always with a word or symbol |

| Type | Weight | Use |
| --- | --- | --- |
| `--size-hero` | 900 | “DesignVerify” on Home, once |
| `--size-title` | 900 | Every other h1 |
| `--size-section` | 900 | Every h2 |
| `--size-large` | 900, or 400 for a lead | h3, leads and the brand |
| 1rem | 400, or 700 for strong text and links | Everything else |
| `--size-small` | 400 | Captions, notes and code. Use `--site-mono` for code and values to copy. |
| `--size-label` | 700, capitals | Navigation, buttons and kickers |

| Space and shape | Value |
| --- | --- |
| `--site-space-N` | N × 4 px, for N = 1–8, 10, 12, 14, 16 and 20 |
| `--site-radius` | 2 px, for every corner |
| `--site-line`, `--site-line-hover`, `--site-line-strong` | 1 px for borders, 2 px under the pointer, 3 px for the focus ring and a selection |

Text has a line height of 1.5, headings 1.1, one-line controls and capitals 1.25. Capitals are spaced .08em, headings -.025em and 20 px headings -.015em, so that no letters touch. `site.css` sets all of this, and it also gives links, rows and buttons their look on hover and press.

Every page links [icon.svg](../icon.svg). Study pages use an empty icon (`data:,`), so that they don't hint at the site.

Copy [fonts/roboto.js](../fonts/roboto.js) into each page as it is, in a `<script>` after `site.css`, and add `data-mono` to that tag if the page shows code. The build does this for the pages it makes. `audit.html` allows it by its hash, and the browser checks say which hash to use after a change. There it comes after both stylesheets, because that page's policy stops Chrome from fetching the second one ahead of the script. It shows the page in Roboto if the font arrives in time, about a second. Otherwise the whole visit stays in `Roboto Fallback`: Arial with Roboto's widths and heights. Either way nothing moves, and no file that comes late can hold the page back for longer. Without scripts, a page always uses `Roboto Fallback`. If you replace a font file, measure `size-adjust` and the overrides in `site.css` again.

If a script changes the first screen, put `site-wait` on the part it changes. That hides it, and everything after it, until the script has run and removed the class, for a second at most. In the practice pages it takes five seconds, and then the page says that the exercise hasn’t loaded.

| Component | Class |
| --- | --- |
| Button | `site-action`, or `site-action quiet` for a secondary one |
| Kicker, lead, note | `site-kicker`, `site-lead`, `site-note` |
| Navigation button without a box | `site-label` |
| Panel, list of row links | `site-panel`, `site-rows` |

A lower heading never looks larger than a higher one before it. Illustrations, simulated product screens, the Home drawing and audited pages show other products, so they keep their own looks.

`design_system` in the [demo checks](../tools/smoke_demos.py) enforces this. It opens every public page at 1366 and 390 px and lists any visible text or heading outside these tables. If it fails, use an existing token before adding one.

## Change a rule

Start with a concrete failure and check it against the [admission gates](constitution.md#rule-admission-gates). If an existing rule already covers it, improve the example, measurement or exceptions. Merge duplicates only when the failure and conditions match. Keep separate rules if one can pass while the other fails. Remove unsupported rules directly; Git history preserves their rationale. `status: proposed` records a gap, not a pass.

1. **State the requirement once** in [rules.yaml](../graph/rules.yaml). Use a stable `id`, a plain `title` of up to 60 characters that names the rule without adding to it, observable `rule`, `level` (`must` or `should`), `elements` (first determines placement), `principles`, `tier` (`tier0`, `tier0-normative`, `tier1`, or `H1`–`H6` per [Constitution](constitution.md#epistemic-tiers)), `axiom` (`A1`–`A7`, or explicit `null` for ungrounded `H3`/`H4` rules per [Constitution](constitution.md#the-seven-axiom-families)) and `check`. Link applicable `params` and evidence. For every adopted rule specify a `metric` with the task, observations and units or denominator. Prefer wrong selections per attempt to a score for matching a convention.
2. **Record the basis.** In [evidence.yaml](../graph/evidence.yaml), give each source one record with claim, citation and limits. `scope` is required for empirical and heuristic sources. Put open citation questions in `verify`. A flagged source doesn't count toward the basis; no flag doesn't mean independent verification. Sources for a diagnostic or check aren't automatically sources for the rule.
3. **Separate policy from findings.** Mark local extensions and numbers `chosen: true` and state where they apply. Give inputs and formulas for derived values. Reference [shared limits](../tools/policy.py) as `{key}` in rules and `measure.formula`. For each diagnostic state `assumes` and `limits`. Use `threshold: null` when there's no standalone target; otherwise justify it in `threshold_basis`.
4. **Assign scope once.** Each adopted rule belongs to one [decision](../graph/decisions.yaml) with `id`, `priority`, `intent`, `symptom`, actionable `remedy` and `rules`. The `symptom` is what someone would say or see when the goal fails: one unique, plain sentence of up to 70 characters. It heads the goal on Rules and helps **Search all rules** and `explain` match everyday words. Omit `when` for universal guidance or use one selector, e.g. `when: graph`, `when: platform:mobile` or `when: style:utility`. Split decisions when scopes differ. Never infer input from platform. For a feature that no other decision uses, also add its question to `QUESTIONS` in [decisions.py](../tools/decisions.py), so `rules --for` can ask about it.
5. **Link only relevant mathematics.** Omit `model` if there's no specific property to establish. Otherwise state the conditional conclusion in `claim`, its premises in `assumes`, the check route in `via` and what remains to observe in `open`. Use `{key}` for shared limits. Add `computed` when Python does more than the route description explains, as in [time limits](guide.md#what-lean-proves). `via: model` has no product calculation.
6. **Illustrate and inspect.** When adopting a rule, add a [primary comparison](#example-pairs-and-variants) for each product, or for a scoped rule wherever its condition holds. When changing one, review those comparisons and their variants together. Changing a rule's level, requirement or test [expires all evidence](guide.md#verify-with-evidence) for every design it applies to, so don't reword one without a reason. Rebuild and follow the rule to its examples, sources and any model. Run `uv run designverify explain space-proximity-ratio` with the relevant ID. Check the requirement, rationale, applicability, verification, evidence and remedy against the source records. For task-specific advice also try `uv run tools/design.py examples/editor.yaml --explain space-proximity-ratio`.

### Bind a model

Register each modelled rule ID in [model checks](../tools/model_checks.py) with its route and principal theorem names. [Typed observations](measurements.md#row-formats) include the [route's theorem](../tools/verification/traces.py) automatically: use `("range",)` for a range check alone. Name only additional conclusions, never supporting lemmas.

The build derives `proofs` for the catalogue. It rejects `proofs` in rule YAML, an unregistered pairing or a missing or unrelated conclusion. Keeping bindings in [model_checks.py](../tools/model_checks.py) rather than inside `rules.yaml` preserves an audited trust boundary between prose claims and formal Lean conclusions. Review the statement against the claim: a valid binding can't tell you whether the prose overstates the theorem.

For consequential guarantees, include checked counterexamples alongside the passing case. Test the boundary, a nearby failure and a broken premise. For example, keep the reported displacements correct but omit a required box. Check the generated case as well as the general predicate; a missing observation mustn't disappear from both sides of the comparison.

### Add a look

A look, such as minimal or glass, is a claim that a design makes. Add one only if a test can settle the claim, or if it has a failure that general rules miss or misjudge. Otherwise [say why not in the guide](guide.md#check-a-claimed-look).

1. **Find who defines it.** Cite a source that describes the look or its weak points in [evidence.yaml](../graph/evidence.yaml), with its limits.
2. **Write the test of the claim** and the look's other rules, as for [any rule](#change-a-rule). Put them in decisions with `when: look:ID`. Use `should` if failing only means the name is wrong, and `must` if it hurts people whatever the name.
3. **Try the test on pages you didn't use to set its limits,** both with the look and without. Record how many of each pass, and say who chose the pages. Mark your own limits `chosen: true`.
4. **If it can't tell them apart, don't publish the number.** The best count for minimal passed 9 of 39 new ordinary pages and missed 8 of 22 called minimal, so the rule asks for a list of needs instead.
5. **Add the record** to [looks.yaml](../graph/looks.yaml). `claim` names the test, `watch` lists general rules that often fail there and `beware` says what the tests can miss. Put prose in quotes: a bare ` #` cuts it short. Use `set_by` only if a required brief value already makes the claim, as `theme:dark` does.
6. **Measure what a browser can settle** in [lookcheck.js](../tools/lookcheck.js), with a page that has the look and one that just misses it in [its tests](../tools/test_lookcheck.py). Mark the look `clear` only if a wrong guess is rare enough to put to every page's author.

Few looks have passed step 3. Read the other limits as [starting points](measurements.md#how-the-look-limits-were-set).

Rebuild, then read `uv run designverify look ID` and list the rules for a brief that claims it.

## Illustrate a decision

Choose the smallest example that shows the failure. Use a pair for one decision, a screen for interacting rules and a journey when the consequence appears later. Screens and journeys combine adopted rules; they don't add index entries.

### Example pairs and variants

A rule for every design has a primary **Do / Avoid** pair in Medical EHR, Rail, Online shop and Audio studio. A scoped rule needs one only where its condition really holds, in at least one product: a look where it occurs, a price where something is sold. Leave a product out rather than stretch a task to fit. This is a standard for the published guide, not a claim that every rule applies to every design. For example, illustrate a desktop layout in the product’s desktop workflow, not as a requirement for its mobile screens.

Keep the same product order in the reader and Cases. In [illustrations](../tools/illustrations/), use [ehr](../tools/illustrations/ehr/) for Medical EHR, the root for Rail, [shop](../tools/illustrations/shop/) for Online shop and [studio](../tools/illustrations/studio/) for Audio studio. Prefix lesson fragments with `ehr-`, nothing for Rail, `shop-` or `studio-` respectively. Keep existing links stable.

A primary record has the rule `id`, `title`, `lead`, `do`, `avoid`, `why` and `risk`. The two HTML snippets are trusted authored content, never user data. Keep task, facts and unrelated styling alike. Use fictional records for Medical EHR and illustrate interface decisions, not clinical guidance or compliance claims.

Give each product a real decision, not a noun swap. For example, [finding a station](../views/examples.html#type-qualified-names) starts with its name, while [choosing between namesakes](../views/examples.html#ehr-type-qualified-names) also requires checking the record number. Ask what the person knows at the start, which cue changes the choice and what a mistake would cost.

Within a product, keep only the clearest pair if the others just change nouns. For another exception, failure or trade-off, append to `variants`. Use a stable lowercase hyphenated `key` instead of `id` and the same six content fields. The `--key` suffix keeps links independent of reading order. Compare the [source](../tools/illustrations/shop/interaction.yaml) and [inline-link example](../views/examples.html#shop-state-target-size--inline-link).

After rebuilding, run the [guide checks](#check-the-browser-pages). They check that every product has a primary for each rule that covers every design, and that each scoped rule has one somewhere. They don’t compare a fixed total. A variant or a link to another product cannot fill a gap. Switch products on the same rule, try a product-specific phrase and a shared rule ID in **Search all rules**, and reopen saved links with and without JavaScript.

Read the pair **without captions** first. What happened, to which item, and what can the person do now? In the [delivery quote](../views/examples.html#shop-time-indicator-delay), track one fee over time and reconcile it with the order total. Don't present a later observation as a second charge. If several cues change together, explain the combined effect.

Use a diagram when the relationship is the lesson: show which request matches which chart, or where a failed check stops a save. Label each path, give the diagram a text equivalent and check it at narrow widths and in forced colours. A still doesn't prove timing, keyboard behaviour or comprehension.

### Screens and journeys

- **[Screens](../tools/illustrations/screens/):** give each topic one `sample` per context. Both sides use the same content. Change the cues under discussion; explain the effects in `why` and `risk`. Give a concrete `check` that could reverse the recommendation. A polished **Avoid** should still reveal a task failure.
- **[Journeys](../tools/illustrations/journeys/):** register the journey in the [generator](../tools/build.py) and add its file, following [Rail comparison](../tools/illustrations/journeys/rail-comparison.yaml). Supply `title`, task `lead`, three `steps`, a shared `risk`, a `question`, two viable `options`, a conditional `choice` and a `check` that could reverse it. Each step and option has a `title`, distinct HTML `sample`, one-sentence `why` and adopted `rule` ID. Use three different rules for steps (including a `must`) and two different `should` rules for options. Add another product only when it teaches a different trade-off.

Review neighbouring **Do** examples together. Compare [Solo in the mixer](../views/examples.html#studio-space-alignment-axes), [at larger text sizes](../views/examples.html#studio-type-user-scaling) and [when selected](../views/examples.html#studio-state-component-states). Size may adapt; the selected cue should still mean selected.

## Audit the interface against its rules

Start at [D-1042](../index.html#sample). On **Darken the record number**, press Home, use the arrow keys and try End. Check the original `#999999`, the threshold and the darker `#555555` on opaque white: `#777777` is still below 4.5:1, while `#767676` meets it. Without JavaScript, compare the static measurements.

Follow [Read the contrast rule](../views/examples.html#ehr-color-contrast) → **Fix, reasons and sources** → **WCAG 2.2 SC 1.4.3 (AA)**. Return and check focus returns to that source link. Continue to [two charts](../views/examples.html#ehr-screen-economy), [the mismatch](../views/examples.html#ehr-journey) and [the practice page](../examples/ehr.html?from=ehr-journey). Check that the mismatch saves nothing and that recovery adds one note to D-1042 only. Use **Back to the example**. Check that the same example returns. Try a different path from the [duplicate-submission rule](../views/rules.html#rule-state-duplicate-submission) through the shop example to the missing payment reply.

Open **Audit**, **Rules** and **Cases** directly and through the site links. Each should have its own address and useful content without opening a dialog or changing settings. On **Audit**, try the page with faults: findings should come first, link to their rules and count what wasn't measured. Check the [example reader](../views/examples.html) opens [Medical EHR](../views/examples.html#ehr-type-qualified-names) on a first visit. Use **Search all rules** to find `stockroom pick list`. Switch product beside the example: the rule should stay the same, and **Next** should continue in the new product. Follow the visible product, screen and journey links and return to the saved example.

Repeat with keyboard and pointer, at a wide viewport and at 320 CSS px, with enlarged text, forced colours and reduced motion. The slowest connection the site supports is Chrome's Slow 4G preset. Nobody has decided a viewing distance. Record the page, state, input, expected outcome, observation and any remaining uncertainty.

| Rule | What to check |
| --- | --- |
| [Orientation](../views/rules.md#rule-state-orientation) | Check the tab title, current location, shared navigation order and return path after navigation and Back. Reload a direct lesson link. From a practice page launched with `?from=`, return to that lesson. |
| [Action labels](../views/rules.md#rule-state-action-labels) | Before activation, ask fresh users what will change and on which item. Compare predictions with actual outcomes. A successful click alone doesn't test wording. |
| [Primary actions](../views/rules.md#rule-state-primary-actions) (review) | Ask someone to [compare the same rule in Rail](guide.md#find-and-compare-examples), then browse the next example. Count competing main choices in each visible state (reader, search), not DOM nodes or all menus combined. Instead of two **Next** links, name the products in tabs under the rule’s title and reserve **Previous** and **Next** for the sequence. Keep repeats that help people reach a destination or recover. |
| [Icon buttons](../views/rules.md#rule-shape-icons) | Compare the [compact toolbar](../views/examples.html#ehr-shape-icons--compact-toolbar) with [the input tests](guide.md#when-two-goals-compete). Check the accessible name before, during and after hover and keyboard focus. Test the actual control, not the still. |
| [Focus order](../views/rules.md#rule-state-focus-order), [visibility](../views/rules.md#rule-state-focus-visible) and [recovery](../views/rules.md#rule-state-focus-recovery) | Move forward and back, open and dismiss the search, filter results and return. Check meaningful order, visible focus clear of overlays and onward navigation from the correct item or fallback. |
| [Target size](../views/rules.md#rule-state-target-size) | Measure both sides of actual hit areas, including edge taps and neighbours. Apply the [input and profile floors](guide.md#can-a-compact-row-still-work), including 44 CSS px for touch and mixed input. |
| [Responsive priority](../views/rules.md#rule-space-responsive-priority) | Interrupt the task, resize and resume. Check the primary action and necessary cues remain usable and collapsed content stays reachable. |
| [Contrast](../views/rules.md#rule-color-contrast) | Measure actual composited pairs in each state, including focused labels and indicators. Don't round up. Check ordinary text at 4.5:1 and large text and essential non-text cues at 3:1, applying the rule's classifications. |

With JavaScript off, check that direct links and stills remain readable. Keep [blind study](guide.md#run-a-blind-study) pages separate: `#only-a`, `#only-b`, `#only-c`, plain Trial X and Trial Y must not expose practice hints or guide links. Keep the guided controls for X in `#practice` only.

These checks guide revisions. They don't replace [release approval](release.md#2-approve-the-plan), [workflow evidence](release.md#workflow-evidence) or [runtime evidence](release.md#runtime-evidence).
