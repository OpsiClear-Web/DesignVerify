# Measurements

[DesignVerify](../README.md) · [Design guide](guide.md) · [Verify a release](release.md#verify-a-release)

[Measure layouts](#measure-layouts) to compare supplied values, [test a composition](#test-a-composition) to investigate a design choice, or [check typed observations](#check-typed-observations) against a plan. None of these diagnostics inspects the live interface or clears a release obligation.

Run commands from the repository root with [uv](https://docs.astral.sh/uv/). Use `--profile NAME` to select a profile instead of [default](../profiles/default.yaml). For `--verify` and `formal.py`, install the [pinned Lean toolchain](../lean-toolchain) via [elan](https://github.com/leanprover/elan) or put its `lean` on `PATH`. See [what Lean proves](guide.md#what-lean-proves).

## Measure layouts

```sh
uv run tools/measure.py examples/tidy.json examples/messy.json
```

Start with [tidy](../examples/tidy.json) and [messy](../examples/messy.json). Use distinct file stems. Set `direction` to `rtl` for right-to-left layouts (default `ltr`). Duplicate keys and non-finite numbers are errors.

[measure.py](../tools/measure.py) reports shares, not an overall grade. `-` means no standalone target; `n/a` means insufficient data, **not a pass**. See the [worked example](guide.md#read-layout-diagnostics) and [principles and limits](../views/principles.md) before interpreting a difference.

### Raw observations

For a [release artifact](release.md#rule-and-scenario-evidence), put **raw values**, not scores or the whole example layout, in `proof`. Use each approved ID exactly once per series, nonnegative milliseconds and, if supplied, a `viewport` matching the case. Browser contrast comes directly from [runtime evidence](release.md#runtime-evidence), not a separate proof.

| Measured rule | What to capture |
| --- | --- |
| `color-contrast` | `items` with `id`, `x,y,w,h` inside the viewport, `foreground` and a `background` array of colours (`#RRGGBB` or `#RRGGBBAA`) from opaque base to top layer. Include `text_px` and numeric CSS `weight` (1–1000 inclusive) for text; omit `text_px` for UI. Contrast uses composited colours. |
| `time-command-speed` | `events` such as `{"id":"save","kind":"command","outcome":"completed","ms":182}`. |
| `time-direct-manipulation` | `events` of **both** kinds, `frame` and `input`, with `ms` but no `outcome`. |
| `state-undo-over-confirm` | `actions` with unique `id`, distinct `before` and `after` state objects and the [approved safeguard](#actions). |
| `type-glyph-distinct`, `state-action-labels` | [Trials](#trials) for `legibility` and `predictability`, respectively. |

### Timing

Define the intended effect and cutoff first. Give events unique IDs per kind; only standalone diagnostics allow missing event IDs. Record **every invocation**, including errors and timeouts. Omitting a planned row invalidates release proof.

- `command`: measure from invocation until the effect (`completed`), terminal error (`failed`) or cutoff without a result (`unfinished`). For Save, verify the saved data, not a spinner, [next paint](https://web.dev/articles/inp) or acknowledgement. A log cannot authenticate that effect. Only successful completion in **400 ms or less** counts. A 50 ms error, late completion or unfinished command stays in the denominator. `command_misses` separates `failed`, `late` and `unfinished`.
- `frame`: at most `1000 / refresh_hz` ms.
- `input`: input-to-display lag **below** 50 ms.

The command and input budgets are [local policy](../tools/policy.py), not universal thresholds.

### Actions

Approve each ID in `case.expected.actions`. Compare snapshots exactly, including types.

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

Approve **every write in order**, first `local`, then `remote`. A `path` is a nonempty list of nonblank object keys. Treat arrays and replaced or removed records as whole values; don’t mix parent and child paths. Assign one stable `unit` ID per path.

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

Use [formal.py](../tools/formal.py) to compare planned and observed records. Agree on the task, units, eligible records and expected behaviour **before** collection. Choose an adopted rule with a supported `model.via` in [rules.yaml](../graph/rules.yaml) or the [coverage matrix](../views/matrix.md). The catalog selects the check; submit no type, theorem or verdict.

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
| `trials` | `{cohort, task, data, minimum, min_participant_success, min_participants, min_attempts, max_interval_width, margin, assignments}` | `{context:{cohort,task,data}, attempts:[{id,participant,completed}]}` | Standalone only, on rules marked `trials`. Use [primary-only assignments](#primary-only-assignments). Checks accounting, not recruitment, scoring judgements or comprehension. |

The diagnostic cannot authenticate either file. To require one of the first eight checks in a release, [approve a trace](release.md#2-approve-the-plan) for an eligible attested rule before collection. It supplements, never replaces, [ordinary proof](release.md#rule-and-scenario-evidence).

### Primary-only assignments

For `trials`, follow the [outcome protocol](release.md#2-approve-the-plan), copying the three context strings exactly. Set `min_attempts ≥ min_participants ≥ 1` and assign enough distinct people and attempts. For example, `"assignments":{"a1":{"primary":"p-34ca8f31073def80"}}` assigns one attempt to a pseudonym (`p-` plus 16 lowercase hex digits). Omit `repeat`. Record **every** assigned attempt once, including failures, e.g. `{"id":"a1","participant":"p-34ca8f31073def80","completed":false}`.

Compare the completion share with `minimum` and the share of people completing **all** their attempts with `min_participant_success`. `margin` doesn’t relax either floor. Python checks the maximum width of the participant 95% Wilson interval. The Lean kernel checks assignment and score accounting, **not Wilson arithmetic**.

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

In this synthetic `time-motion` example, `before` is the approved **instant end state**, not the state before opening the ticket. Compare the same checkpoint after the same actions with reduced motion. Keep every functional key and omit none.

`PLAN.json`:

```json
{
  "time-motion": {"open-reduced": {
    "before": {"ticket":"Hikari-7A","view":"open","focus":"toggle"},
    "keep": ["ticket","view","focus"], "omit": []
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
    "after": {"ticket":"Hikari-7A","view":"open","focus":"toggle"}
  }},
  "time-interruption": {"reverse": {
    "steps": [["closed","open","open"],["open","close","closed"],["closed","late-open-callback","closed"]]
  }}
}
```

In the separate reversal trial, close mid-transition and deliver the stale callback. The last step is a self-loop: the ticket stays closed. Change only its observed destination to `open` and rerun `uv run tools/formal.py PLAN.json OBSERVED.json` to see a failure. Also test without a completion event. Matching records don’t show whether motion played, a stale frame appeared or the control remained usable.
