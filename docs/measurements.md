# Measurements

[DesignVerify](../README.md) · [Design guide](guide.md) · [Advanced release verification](release.md#verify-a-release)

Choose by the evidence you have. [Inspect one page](#inspect-one-page) for static observations from Chrome or [adapt a reference](#adapt-a-reference) and check the result. [Test moving targets](#test-moving-targets) in a running interface, [measure layouts](#measure-layouts) to compare supplied values, [test a composition](#test-a-composition) to investigate a design choice or [check typed observations](#check-typed-observations) against a plan. None clears a release obligation.

## Inspect one page

Install [Google Chrome](https://www.google.com/chrome/). From the checkout use [uv](https://docs.astral.sh/uv/); it supplies Playwright. With the [installed command](../README.md#use-the-command-line), omit `uv run`. No plan, approval, repeat run, custom profile or Lean installation is needed.

```sh
uv run designverify check https://example.com/
uv run designverify check record.html --json
uv run designverify explain color-contrast
```

The input is **one static HTML document**, not a crawl or a tour of a running application. Use UTF-8, up to 4 MiB of HTML and at most eight stylesheets of up to 512 KiB each.

- **Remote:** use a direct public HTTPS URL on port 443. The server must return uncompressed `200` responses: `text/html` for the page and `text/css` for same-origin stylesheets. No credentials, cookies, redirects, private addresses or local servers. Don't put private information in URLs.
- **Local:** pass a path to a regular `.html` or `.htm` file, not a URL. Use relative `.css` links in the same directory or its subdirectories, not absolute paths or parent directories. Symbolic links, junctions and network shares aren't supported.
- **Both:** page scripts don't run. Images and web fonts aren't loaded. The checker doesn't sign in, activate controls or submit forms. For a script-rendered view, inspect a representative static export and test the running interface separately. A blocked dependency can change what renders.

To isolate the text in the [chart review](../README.md#a-worked-example-which-chart), save this fictional record number on opaque white as `record.html`:

```html
<!doctype html>
<html lang="en">
<title>Demo record number</title>
<body style="background:#fff; color:#999999; font:400 16px Roboto, sans-serif">
<p>D-1042</p>
</body>
</html>
```

Run `uv run designverify check record.html`. Change only the ink and rerun for each row. The [home example](../index.html#sample) uses ordinary text, so compare the **unrounded** ratio with **4.5:1**, not the 3:1 large-text minimum.

| Ink on `#ffffff` | Ratio for display | Meets 4.5:1? |
| --- | --- | --- |
| `#999999` | 2.85:1 | No |
| `#777777` | 4.48:1 | No |
| `#767676` | 4.54:1 | Yes |
| `#555555` | 7.46:1 | Yes |

This isolates one colour pair. It doesn't test the slider, focus states or whether someone can [choose the right chart](guide.md#medical-ehr-which-chart).

### Interpret the findings

The [page checker](../tools/pagecheck.py) uses a fresh, headless Chrome session in light mode. At 1280 × 800 CSS px, it [samples](../tools/pagecheck.js) the first visible fragment of each eligible text run and the boxes of native controls and common ARIA controls. Contrast requires flat colours and an explicit opaque backing. At 320 × 800 it checks document overflow only.

Sampling stops at 5,000 DOM nodes or 256 candidate text runs and targets combined. A truncated sample or a detected page script that wasn't run leaves an UNKNOWN. `--touch` enables touch emulation and adds the [local target minimum](guide.md#can-a-compact-row-still-work) of 44 CSS px to the default pointer minimum of 24 CSS px. It doesn't select a phone, test gestures or tap the targets. Check accessible names, screen-reader behaviour and keyboard interaction separately.

| Status | What it tells you | Next step |
| --- | --- | --- |
| **FAIL** | A supported observation falls below its criterion, such as flat sRGB text below the applicable contrast minimum. | Inspect that pair and its classification, change the design and repeat the measurement. |
| **REVIEW** | A small target box, horizontal overflow, field purpose or a keyboard question needs judgement. | Test actual hit areas, exceptions, reflow, form semantics, keyboard order and visible focus on the product. |
| **UNKNOWN** | The checker lacks a reliable observation, e.g. unsupported paint, missing resources, no samples or truncated coverage. | Resolve missing inputs or measure the affected state another way. Never substitute a pass. |

**Check what the control means.** An “X” might be a close icon rather than ordinary text. `aria-disabled="true"` alone doesn’t stop activation. Review ambiguous symbols and claimed inactive states before choosing a contrast criterion or exemption.

**[Field purpose](../views/rules.md#rule-state-forms) is REVIEW only.** For each visible, editable, single-value `email`, `tel` or `password` input that passes the target hit check, `check` flags a missing, generic, invalid or implausible browser-readable `autocomplete` purpose. `webauthn` alone names no purpose. A field in a disabled `fieldset`’s first `legend` can still be enabled. The checker doesn’t examine labels or entered values for this finding. A plausible hint isn't a pass; native field paint remains independently UNKNOWN.

Check the label and whose data it requests: `type="email"` fits both your address and an invitee’s. [WCAG 1.3.5](https://www.w3.org/WAI/WCAG22/Understanding/identify-input-purpose.html) covers listed purposes **about the user** where the technology supports identification. For “Your email”, keeping the associated label and adding [`autocomplete="email"`](https://www.w3.org/WAI/WCAG22/Techniques/html/H98) is one option. This isn't a requirement on every field or a test of autofill or [combobox suggestions](https://www.w3.org/WAI/ARIA/apg/patterns/combobox/).

With `--json`, read `scope` first. `observations` gives anonymised measurements even without a failure. Both lists include `where` and a box (`x`, `y`, `w`, `h` in CSS px), not page text, URLs or element IDs.

- `text_runs`: compare the unrounded `ratio` with `minimum_ratio` for the reported `criterion` (`text` or `large_text`). For `unclassified`, the minimum is `null`: review the sample, don’t infer a pass. Check `foreground`, `background`, `text_px` and `weight` to understand the measurement.
- `targets`: compare both dimensions with `minimum_px`. `hit: true` means one fully onscreen box with a hit at its centre. It doesn’t establish the clickable area.

`counts` summarises text runs, targets and findings by status. Each entry in `findings` identifies `status`, `rule`, `where`, `observed`, `expected` and `next`. Look up the rule ID in `rules` for sources and a remedy.

`check`, `decompose` and `compose` exit **1** for any measured FAIL, including alongside UNKNOWN; **2** for UNKNOWN without FAIL or an input, file or browser error; **0** otherwise. REVIEW may remain at zero. A written file isn’t a verdict.

### Adapt a reference

**In the browser**, [Rebuild a design](guide.md#rebuild-a-design) accepts static HTML or a version 1 blueprint in JSON (UTF-8, up to 1 MiB each). It measures a filtered preview, not a live site. It doesn't run page scripts or fetch URLs, linked stylesheets, images or fonts. A blueprint alone has no source preview to measure. The browser can reject links the CLI accepts, and the rebuilt layouts can differ.

**On the command line**, use `decompose` for a public HTTPS page or a file with [supported stylesheets](#inspect-one-page). To try it locally, return `record.html` to `#999999`. Keep the same layout, but this time help someone find a library hold:

```sh
uv run designverify decompose record.html --out pattern.json
```

Expect **FAIL** on the **source** (2.85:1 against 4.5:1, exit `1`). A usable template is still saved. Open `pattern.json` and fill the two blanks in `content`, leaving `lang`, the item’s `node` number and the rest of the file intact:

| Field | New value |
| --- | --- |
| `content.title` | `Library pickup` |
| `content.items[0].text` | `Find your hold on shelf B-17.` |

```sh
uv run designverify compose pattern.json --out pickup.html --json
```

`compose` adapts the layout for reflow and replaces the faint ink. Compare the reported adjustments with `observations`: Chrome measures **`pickup.html`**, not a prediction from the template. Does the new ratio reach 4.5:1? Open the page at a narrow width. Can you still find B-17? After hand edits, rerun `uv run designverify check pickup.html`.

For a richer local reference, use the [Design style workshop’s standalone HTML download](guide.md#try-a-style-on-a-real-task) in place of `record.html`. Both commands accept `--touch` and `--json`; the report is separate from `--out`. Use new local output names each time: existing files aren’t overwritten.

- **Permission and privacy.** Use only pages you may inspect and adapt. `decompose` has the same [input limits](#inspect-one-page) as `check`. It saves measured boxes, style values and inferred groups, not the original text, destinations, markup or CSS. Blank content doesn’t anonymise a distinctive layout or brand. Review before sharing.
- **Coverage.** The template samples at most 128 nodes in the 1280 × 800 viewport. Check `omissions` for fields, media, offscreen content, unsupported paint or structure and limits. With no usable content, there’s no template. Rebuild missing parts separately.
- **Fresh content.** Use UTF-8 JSON (up to 1 MiB). Set `lang` for your text, fill the title and every `text` with plain words, and supply each `href` with a public HTTPS destination or `#block-N` for another existing node number. Captured actions become links. The standalone HTML has no scripts and can’t reproduce a purchase, save or other application behaviour.

## Test moving targets

Use a running test build with scripts, real assets and disposable data. Neither `check` nor the [stable keyboard traversal](release.md#capture-a-browser-case) shows what happens between aiming and activating. Record a DevTools Performance trace with screenshots, starting before navigation.

1. **Cold load.** At narrow and wide widths, [disable cache and throttle the network](https://github.com/emilkowalski/skills/blob/main/skills/fix-layout-shift/SKILL.md). Watch without input through late arrivals. Delay one resource at a time: compare fallback and final fonts, empty and loaded media slots. Trace a displaced control to what changed above or beside it. Try [reserving the image’s aspect ratio](https://github.com/vercel-labs/agent-skills/blob/main/skills/web-design-guidelines/references/command.md#images) and repeat under identical conditions.
2. **After settling.** Delay a validation response. At aim, log the intended control ID, its viewport rectangle and the pointer point in CSS px. Let the response arrive, then click at that point without re-aiming. Record times, the rectangle at activation, the [actual recipient and effect](../views/rules.md#rule-state-target-placement) (including misses), not just a box hit. Track [peak edge movement](../views/rules.md#rule-state-component-states) between frames and [focus or scroll changes](../views/rules.md#rule-state-no-focus-stealing) during the update.
3. **Interrupt.** [Repeat, reverse or cancel](https://github.com/emilkowalski/skills/blob/main/skills/interrupt-ui/SKILL.md) a transition early and late. Inspect slow playback for jumps, then retry at normal speed. Deliver stale replies last. Check the [latest action](../views/rules.md#rule-time-interruption) takes effect without waiting for animation. Replay with [reduced motion](https://github.com/emilkowalski/skills/blob/main/skills/emil-design-eng/SKILL.md#prefers-reduced-motion) on and switch it on mid-transition. Compare focus, accessible state, available actions and result with the [instant update](#motion-and-reversal).

Keep misses even when [Cumulative Layout Shift](https://web.dev/articles/cls) is zero. CLS excludes shifts within 500 ms of discrete input such as a tap or keypress, not continuous scrolling. A transform can move a target without a layout shift. A load-only lab run can miss later changes that field data covers across a visit.

## Measure layouts

The remaining commands are **source scripts**. Run them from the repository root. They read supplied records, not pages. Use `--profile NAME` to select a profile instead of [default](../profiles/default.yaml). Only `--verify` and `formal.py` here require the [pinned Lean toolchain](../lean-toolchain) via [elan](https://github.com/leanprover/elan) or `lean` on `PATH`. See [what Lean proves](guide.md#what-lean-proves).

```sh
uv run tools/design.py examples/editor.yaml --layout examples/messy.json
uv run tools/measure.py examples/tidy.json examples/messy.json
```

Start with [tidy](../examples/tidy.json) and [messy](../examples/messy.json). Use distinct file stems. Set `direction` to `rtl` for right-to-left layouts (default `ltr`). Duplicate keys and non-finite numbers are errors.

[design.py](../tools/design.py) identifies individual items, including contrast and target-size findings for the supplied context. [measure.py](../tools/measure.py) compares shares, not target sizes or an overall grade. `-` means no standalone target; `n/a` means insufficient data, **not a pass**. See the [worked example](guide.md#read-layout-diagnostics) and [principles and limits](../views/principles.md) before interpreting a difference.

### Raw observations

Record the **raw values** behind each claim. Use stable IDs for controls, samples and events. For text, supply size and weight even when you expect the higher contrast minimum. Omitting `text_px` classifies a cue as non-text, not unknown text. If a colour is missing, the contrast share is unknown, even if some pairs can be measured.

| Measured rule | What to capture |
| --- | --- |
| `color-contrast` | `items` with `id`, `x,y,w,h` inside the viewport, `foreground` and a `background` array of colours (`#RRGGBB` or `#RRGGBBAA`) from opaque base to top layer. Include `text_px` and numeric CSS `weight` (1–1000 inclusive) for text; omit `text_px` for UI. Contrast uses composited colours. |
| `time-command-speed` | `events` such as `{"id":"save","kind":"command","outcome":"completed","ms":182}`. |
| `time-direct-manipulation` | `events` of **both** kinds, `frame` and `input`, with `ms` but no `outcome`. |
| `state-undo-over-confirm` | `actions` with unique `id`, distinct `before` and `after` state objects and the [approved safeguard](#actions). |
| `type-glyph-distinct`, `state-action-labels` | [Trials](#trials) for `legibility` and `predictability`, respectively. |

**For an approved release only:** put the applicable raw values, not scores or the whole example layout, in the [artifact's `proof`](release.md#rule-and-scenario-evidence). Use each approved ID exactly once per series, nonnegative milliseconds and, if supplied, a `viewport` matching the case. Browser contrast comes directly from [approved runtime evidence](release.md#runtime-evidence), not a separate proof or `designverify check`.

### Timing

Define the intended effect and cutoff first. Give events unique IDs per kind; only standalone diagnostics allow missing event IDs. Record **every invocation**, including errors and timeouts. Omitting a planned row invalidates release proof.

- `command`: measure from invocation until the effect (`completed`), terminal error (`failed`) or cutoff without a result (`unfinished`). For Save, verify the saved data, not a spinner, [next paint](https://web.dev/articles/inp) or acknowledgement. A log cannot authenticate that effect. Only successful completion in **400 ms or less** counts. A 50 ms error, late completion or unfinished command stays in the denominator. `command_misses` separates `failed`, `late` and `unfinished`.
- `frame`: at most `1000 / refresh_hz` ms.
- `input`: input-to-display lag **below** 50 ms.

The command and input budgets are [local policy](../tools/policy.py), not universal thresholds.

### Actions

Compare snapshots exactly, including types. For a release, approve each ID in `case.expected.actions` before collection.

- **Undo:** use `"undo"`. `restored` must equal `before`.
- **Two editors:** approve a [write plan](#concurrent-undo) instead of a mode string. Standalone diagnostics reject concurrent actions: snapshots alone cannot show independence.
- **Irreversible action:** approve an object, e.g. `"remove": {"mode":"confirm","target":"Atlas","loss":"all files","control":"delete-project"}`. Capture the rendered text, explicit activation of that affirmative control and subsequent commit to the same target.

Example `actions` row:

```json
{
  "id": "remove", "before": {"projects":["Atlas"]}, "after": {"projects":[]},
  "target": "Atlas", "loss": "all files", "control": "delete-project",
  "confirmation": "Delete Atlas and all files?", "intent": "activate",
  "confirmed_ms": 40, "committed_target": "Atlas", "committed_ms": 80
}
```

Match `target`, `loss` and `control` exactly. The text must name target and loss as distinct, non-overlapping whole terms, including case. Require `confirmed_ms < committed_ms`. Showing the dialog, dismissing it or taking a default is not consent. Verify the safeguard and actual control independently; standalone diagnostics do not authenticate the inventory.

### Concurrent undo

This check requires an [approved release case](release.md#case-profile-and-expected-observations), not a standalone layout. Approve **every write in order**, first `local`, then `remote`. A `path` is a nonempty list of nonblank object keys. Treat arrays and replaced or removed records as whole values; don’t mix parent and child paths. Assign one stable `unit` ID per path.

Group dependent fields in the **same conflict unit**, even under different parents. Starting with dates `(10,20)`, changing the start to `1` and then the end to `5` must not produce `(10,5)` on undo. Approve both dates as one unit. Review the grouping and outcome against product constraints; the checker cannot infer either from field names.

**Disjoint units:** undo only the local edit. Keep all other state, including remote additions and deletions. Example action plan:

```json
{
  "mode":"concurrent",
  "local":[{"path":["node","x"],"unit":"position"}],
  "remote":[{"path":["node","title"],"unit":"caption"}]
}
```

**Any shared unit:** use `resolve`. Approve a resolution control and an exact, domain-valid `resolved` state. No automatic overwrite. Independent edits still follow the disjoint rule. Example `expected.actions` entry:

```json
{
  "rename": {
    "mode":"resolve", "control":"merge", "resolved":{"note":"AB"},
    "local":[{"path":["note"],"unit":"text"}],
    "remote":[{"path":["note"],"unit":"text"}]
  }
}
```

In both modes record:

1. `before`, `after` (local save), `concurrent` (second editor’s last save), `restored` (committed undo or resolution) and `reloaded` (fresh read, equal to `restored`).
2. Each writer’s ordered changes with `path`, `before` and `after`. Omit `before` on creation or `after` on deletion **only**; `null` is a value. Plan and capture both writes if the second editor changes `x` from `1` to `2` and back to `1`. Each change must join its neighbours and agree with the snapshots. Check completeness independently against the real write history.

For `resolve`, also record the saved state when undo stops (`blocked`, unchanged from `concurrent`), both versions shown for comparison and explicit activation of the approved control. Require `conflict_ms < activated_ms < committed_ms < reloaded_ms`. Example `actions` row:

```json
{
  "id":"rename", "before":{"note":""}, "after":{"note":"A"}, "concurrent":{"note":"B"},
  "local":[{"path":["note"],"before":"","after":"A"}],
  "remote":[{"path":["note"],"before":"A","after":"B"}],
  "blocked":{"note":"B"}, "shown_local":{"note":"A"}, "shown_remote":{"note":"B"},
  "control":"merge", "intent":"activate", "conflict_ms":200, "activated_ms":1270,
  "committed_ms":1340, "reloaded_ms":1920, "restored":{"note":"AB"}, "reloaded":{"note":"AB"}
}
```

### Trials

These are literal-answer measurements for [`type-glyph-distinct`](../views/rules.md#rule-type-glyph-distinct) and [`state-action-labels`](../views/rules.md#rule-state-action-labels). Use `measure.py` with layout records, not `formal.py` with a trace. Correct accounting can't establish recruitment quality or what people understood.

Supply `study` (protocol ID), `trial_plan` (series → list of unique trial IDs) and `trials` (series → array of rows, one per planned ID). Each row has `id`, `participant`, `expected` and `observed`. Compare strings exactly, including case and spaces. Keep misses and failures.

| Series | `expected` | `observed` |
| --- | --- | --- |
| `legibility` | Approved displayed string | Unassisted transcription or `null` for no response |
| `predictability` | Prediction or `null` for no prediction | Actual outcome, which must match the approved answer |

For predictability, record `predicted_ms < acted_ms <= outcome_ms`. With no prediction, use the cutoff as `predicted_ms`.

For release, include only the rule’s series, the approved `context` and the [planned answers and assignments](release.md#2-approve-the-plan). Omit trial fields from other proofs.

## Test a composition

Predict a failure for **one task, state, viewport and input method**. Then inspect `layout.metrics` and compare [messy](../examples/messy.json) with [tidy](../examples/tidy.json):

```sh
uv run tools/design.py examples/editor.yaml --layout examples/messy.json --verify --json
```

Supply `viewport` and at least two distinct IDs from `items` in `composition.items`. Select only items competing in this view. These [checks](../tools/composition.py) ask different questions; don’t combine them into a score.

| Given | Check | What to challenge |
| --- | --- | --- |
| Equal weights, box centres `xᵢ` and viewport width `W > 0` | Horizontal displacement `(mean(xᵢ) − W/2) / W`; likewise for height. | Centred groups can have ambiguous gaps. The calculation cannot assign visual weight to a face, a warning or a blank region. |
| The same opaque ink on two composite grounds | Flag identical ink with different surrounds. Compare simultaneous and successive presentations separately. | Equal tokens need not look alike; different grounds need not cause a noticeable difference. |
| Lower `rank` means higher intended priority | Flag a rival matching or exceeding the higher priority item’s text size, weight and foreground contrast on **all three**. | Isolation, alignment or meaning may still guide people. Compare target search with and without similar distractors. This is not a salience or eye-tracking model. |
| One comparable role and visual form per item | Look for one form used for different roles and one role split across forms. | A deliberate exception may help recognition. Recheck with labels and interaction restored. |
| `O` = actions offered, `S` = actions suggested before use | `O ∖ S` are unadvertised; `S ∖ O` are false promises. Agreement requires both differences empty. | A control may look draggable but only support a tap. Check execution separately from prediction. |

For the last two checks, key `composition.cues` by **every selected ID**. Supply `form`, `role` and the lists `offers` and `signals`, each containing distinct action names or empty. Set `interactive` on each item to `true` exactly when `offers` is nonempty. Observe the two lists independently; don’t copy the implementation. Changing the input method can change both.

`--verify` replays finite geometry, centroid, set and numeric comparisons using [Lean predicates](../DesignVerify.lean). Certifying that a predicate is **false** validates a calculation, not the design. Check coverage, role judgements and experimental controls separately. Try to disprove your prediction with the people and access methods that matter. See the [whole-task example](guide.md#test-a-composition-not-a-doctrine).

### Can you remove a feature?

Name one feature in `ablation.removed`. Before comparing, map each case ID in `ablation.tasks` to a nonempty list of required facts, actions and recovery cues. Keep tasks, content and conditions matched. In **both** `ablation.with` and `ablation.without`, record each planned case once with `available` (distinct IDs), `completed` (boolean), `errors` (count) and `ms` (elapsed time). Include interrupted, failed and narrow-screen attempts.

For every case, require completion and `required ⊆ available` in both arms. Test the simpler option further only if neither errors nor time increases in **any** case. In the messy example, `reset` takes 550 ms instead of 940 ms but loses `clear-filters` and fails. A faster average cannot compensate for a missing recovery path.

Missing or incomparable observations do not support a choice. Single timings cannot establish equivalent performance. Repeat with representative users, counterbalance order and report uncertainty. Reopen the decision if a new task, medium or user need reveals a loss. The preference itself is not a theorem.

### Task experience

The optional `experience` record describes one goal in context ([ISO 9241-11](../views/evidence.md#evidence-iso-9241-11), [HEART](../views/evidence.md#evidence-heart-goals)). Read the summary in `measure.py` or `design.py --layout` (`layout.experience` in JSON). It is not release `proof`.

Reuse the top-level `study` ID. Define success, start and cutoff first. In `experience` supply only `goal`, `cohort`, `window` (nonblank strings), `planned` (nonempty list of unique opaque assignment IDs) and `attempts`. Preassign one opportunity per person, without names; IDs cannot verify this. Supply exactly one attempt per assigned ID, with only:

- `id` and `outcome`: `unaided`, `assisted`, `delegated` (an approved proxy achieved the goal), `failed`, `abandoned` or `unobserved`.
- `ms`: whole nonnegative milliseconds to outcome or cutoff.
- `satisfaction`: optional local question “How satisfied were you with this attempt?”, integer 1 (very dissatisfied) to 5 (very satisfied). Use `null` for missing values, for **both** `ms` and `satisfaction` when `unobserved`.

Time totals cover only timed attempts within each outcome. Read rating frequencies and answer counts against assignments in that outcome. In the synthetic messy example, 2 of 8 answered: one unaided and one assisted completion, both rated 5. No failure or abandonment supplied a rating. Track eligibility and invitations separately: missing answers cannot establish who was invited, a response rate or [nonresponse bias](../views/evidence.md#evidence-survey-nonresponse).

## Check typed observations

Use [formal.py](../tools/formal.py) to compare planned and observed records. Agree on the task, units, eligible records and expected behaviour **before** collection. Choose an adopted [rule](../views/rules.md) whose `model.via` in [rules.yaml](../graph/rules.yaml) matches a [row format](#row-formats) below. The catalogue selects the check; submit no type, theorem or verdict. Rules without a model and models for other inputs don't accept standalone traces.

For example, track orders **tied on unchanged sort keys** across a refresh. Save the reference order as `PLAN.json`:

```json
{"state-sort-stability":{"refresh-open":{"before":["O-12","O-31","O-42"]}}}
```

Save the observed order as `OBSERVED.json`:

```json
{"state-sort-stability":{"refresh-open":{"after":["O-12","O-55","O-42"]}}}
```

```sh
uv run tools/formal.py PLAN.json OBSERVED.json
```

| Exit | Meaning |
| --- | --- |
| `0` | Every supplied sample satisfied its check. Here O-12 still precedes O-42. |
| `1` | A valid observation fell short. Reversing those two orders gives this result. |
| `2` | Unusable input or verification failure, including compiler or audit failure. |

On `0` or `1`, inspect `rules` by ID in the JSON result for `samples`, `satisfied`, the claim, assumptions and open questions. The example says nothing about why O-31 disappeared, whether keys stayed tied or whether the UI shows sort direction.

### Row formats

Both files are nonempty UTF-8 JSON objects: **rule ID → sample ID → row**. Match both sets of keys exactly, including case. Use nonblank string IDs, no duplicate keys or extra fields and finite numbers, not booleans, for quantities. Use synthetic or redacted data. Below, brackets denote arrays and `ID` is a stable identifier, not a display label.

| `model.via` | Plan row | Observed row | Prerequisite and limit |
| --- | --- | --- | --- |
| `projection` | `{source:[ID], hidden:[ID]}` | `{visible:[ID]}` | Nonempty source, hidden subset, distinct IDs per list. Visible membership must equal source minus hidden. [Required inventories](#required-inventories) allow no hiding. Ignores order and actual visibility. |
| `order` | `{before:[ID]}`; for `state-consistent-help` add `help:[ID]` | `{after:[ID]}` | Distinct IDs per list, at least two survivors. Compare shared IDs only; for [consistent help](#consistent-help) compare only pairs involving a planned help mechanism. |
| `partition` | `{affected:[ID]}` | `{success:[ID], skipped:[ID], failed:[ID], retry:[ID]}` | Account for every affected ID once in exactly one outcome; start with a nonempty set. Retry only failed IDs. Does not establish actual effects. |
| `preserve` | `{before:{key:value}, keep:[key], omit:[key]}` | `{after:{key:value}}` | Nonempty reference; keys and opaque values are nonblank strings, never secrets. Divide all keys once between keep and omit. Retain exactly the kept pairs. `time-motion`, `space-soft-keyboard` and `state-no-focus-stealing` require every key kept and `omit:[]`. |
| `transition` | `{start:ID, end:ID, edges:[[from,event,to]], events:[ID]}` | `{steps:[[from,event,to]]}` | Supply allowed edges and a nonempty event sequence. Steps must follow it exactly, including repeats, join continuously and use only allowed edges from start to end. Encode relevant state explicitly; order isn’t duration. |
| `edit` | `{text, boundaries:[offset], start, stop}` | `{result}` | Strings with zero-based Unicode code-point offsets. Supply independently determined, strictly increasing boundaries from 0 through text length. Delete exactly one cluster between adjacent offsets `[start,stop)` and preserve the rest. No segmentation inference. |
| `range` | `{min, max}` except [two fixed limits](#fixed-limits) | `{values:[number]}` except those two checks | Ordered, inclusive bounds in one unit. Every sample in a nonempty series must fit; no guarantee between samples. Digit spreads and absolute deviations are nonnegative. Count samples and bounds must be whole and nonnegative. Respect the [card-tier and accent ceilings](../tools/policy.py), at most one border stroke and exactly one default pill line. |
| `scale` | `{source:[number], factor}` | `{marks:[number]}` | Nonempty source and positive factor. Match length and multiply each point exactly, including zeros. Does not measure rendered marks. |

The diagnostic cannot authenticate either file. To require a typed check in a release, [approve a trace](release.md#rules-per-scope) for an eligible attested rule before collection. It supplements, never replaces, [ordinary evidence](release.md#rule-and-scenario-evidence). User-test assignments and outcome accounting belong to the [approved user-test protocol](release.md#user-tests).

### Fixed limits

Two `range` rules replace `min` and `max` with fixed limits. For each example, replace `PLAN.json` and `OBSERVED.json` respectively and rerun `formal.py`. Neither diagnostic establishes WCAG conformance.

**Flashing:**

```json
{"time-flashing":{"intro":{"start_s":12.5}}}
```

```json
{"time-flashing":{"intro":{"start_s":12.5,"end_s":13.5,"general":4,"red":3,"peak_union_sr":0.006}}}
```

For each approved rolling second from a nonnegative start, record separate nonnegative integer counts. Both must be ≤3 **or** the combined peak must be ≤0.006 steradians. Measure the maximum simultaneous union across types in any 10° field at typical viewing distance; count overlapping area once, without rounding. This example passes; `0.006001` fails. Independently verify [flash detection, viewing conditions and pattern exceptions](https://www.w3.org/WAI/WCAG22/Understanding/three-flashes-or-below-threshold.html#dfn-general-flash-and-red-flash-thresholds) and cover the entire sequence, including loops.

**Time limits:** for [Extend](https://www.w3.org/WAI/WCAG22/Understanding/timing-adjustable.html) only, approve one simple action per limit.

```json
{"time-limits":{"idle":{"simple_action":"stay"}}}
```

```json
{"time-limits":{"idle":{"simple_action":"stay","extensions":[[25,5,25,true]]}}}
```

Record successive opportunities as `[expiry, usable from, usable until, extended]` in seconds from each warning (0), with a boolean for whether the action actually extended the limit. One is too few. In this example, repeat that row ten times in the array to pass. Each of the first ten must succeed with ≥20 continuously usable seconds before expiry. Changing one to `[25,10,25,true]` leaves only 15; exclude disabled time and allow for processing delays. Independently verify simplicity, availability and effects. Turning off or adjusting a limit and the defined exceptions are separate paths.

### Required inventories

Put eligible IDs in `source` and use `hidden:[]` for these `projection` rules:

- `type-spacing-override`, `type-qualified-names`, `type-error-wrap`, `type-scripts`
- `color-not-alone`, `color-forced-colors`, `space-device-orientation`, `shape-identity-cue`, `depth-effects`
- `state-consistency`, `state-label-in-name`, `state-accelerators`, `state-contextual-help`, `state-input-normalization`

Classify inapplicable items separately before collection. A missing focus cue with effects off is a shortfall, not an exclusion. In contrast, a filtered selection or fully masked channel can legitimately have `visible:[]`. A post-expiry map may be empty if no field is safe to restore to that user.

### Consistent help

Compare [serialized page order](https://www.w3.org/WAI/WCAG22/Understanding/consistent-help.html) within one layout variant, excluding user-requested changes. For `state-consistent-help`, plan `{"before":["orders","cart","chat"],"help":["chat"]}`. `{"after":["cart","orders","chat"]}` passes; `{"after":["cart","chat","orders"]}` reverses chat and orders.

Name every repeated mechanism once. Each must appear on both pages with at least one other shared non-help item. Compare each mechanism with every other shared item, including other repeated help. Missing coverage is unusable evidence, not a requirement to offer help on every page.

### Motion and reversal

In this synthetic `time-motion` example, `before` is the approved **instant end state**, not the state before expanding [appointment details](../views/examples.html#ehr-time-motion). Compare the same checkpoint after the same actions with reduced motion. Keep every functional key and omit none.

`PLAN.json`:

```json
{
  "time-motion": {"open-reduced": {
    "before": {"appointment":"A-16","view":"open","focus":"details"},
    "keep": ["appointment","view","focus"], "omit": []
  }},
  "time-interruption": {"reverse": {
    "start": "closed", "end": "closed",
    "events": ["open","close","late-open-callback"],
    "edges": [["closed","open","open"],["open","close","closed"],["closed","late-open-callback","closed"]]
  }}
}
```

`OBSERVED.json`:

```json
{
  "time-motion": {"open-reduced": {
    "after": {"appointment":"A-16","view":"open","focus":"details"}
  }},
  "time-interruption": {"reverse": {
    "steps": [["closed","open","open"],["open","close","closed"],["closed","late-open-callback","closed"]]
  }}
}
```

In the separate reversal trial, press **Details** again mid-transition and deliver the stale callback. The last step is a self-loop: the summary stays closed. Change only its observed destination to `open` and rerun `uv run tools/formal.py PLAN.json OBSERVED.json` to see a failure. Also test without a completion event. Matching records don’t show whether motion played, a stale frame appeared or the control remained usable.
