# Verify a release

[DesignVerify](../README.md) · [Design guide](guide.md) · [Measurements](measurements.md) · [First principles](axioms.md) · [Constitution](constitution.md)

This is the **optional advanced workflow** for teams making a documented decision about a specific build. Start with an [audit](guide.md#verify-with-evidence): it needs no approval, repeat run or retention plan. A release adds what an audit can't do: approved plans, pinned captures, separate roles and an independent repeat.

The two keep separate records. An audit's **verified** isn't release evidence, and its evidence files can't exclude rules, grant exceptions or replace observations of the shipped build. A release uses its own words:

| Release status | Closest audit status |
| --- | --- |
| `PASS` | verified |
| `FAIL` | failed |
| `EXCEPTION`: an approved, unexpired waiver of a failed `should` | failed; an audit grants no exceptions |
| `EXCLUDED`: an approved, unexpired exclusion | not applicable |
| `MISSING` or `INVALID` evidence | unverified |

The decision is `ACCEPTED` or `BLOCKED`. Anything failed, missing or invalid blocks it.

**A release decision always requires two independent runs.** Inventory at least one high-risk case. One collector covers every case; a second covers every high-risk case plus any other scopes explicitly selected in the approved plan. Keep the accepted receipt and account for evidence disposal. Acceptance records a decision under this policy, not certification.

| Step | What to produce |
| --- | --- |
| [1. Inventory the build](#1-inventory-the-build) | `inventory.json` from trusted CI and `catalog.json` from the verifier |
| [2. Approve the plan](#2-approve-the-plan) | `plan.json` and a separate, independently pinned `approved/approval.json` |
| [3. Collect and review evidence](#3-collect-and-review-evidence) | `run/run.json` for all cases and `repeat/run.json` for the approved repeat cases, with their artifacts |
| [4. Decide and retain the receipt](#4-decide-and-retain-the-receipt) | `candidate.json`; keep the exact bytes of an accepted receipt as `approved/previous.json` |

**Already have a baseline?** [Review the previous release](#5-review-the-previous-release) before approving the next plan.

## Before you start

Run commands from the **repository root** with [uv](https://docs.astral.sh/uv/). Install the [pinned Lean toolchain](../lean-toolchain) via [elan](https://github.com/leanprover/elan) or put its `lean` on `PATH`. Use a trusted compiler and checkout in CI. Adapt the [reference profile](../profiles/default.yaml) to `profiles/product.yaml` with `name: product`.

```sh
lean --short-version
uv run tools/build.py product --strict
```

Inspect the [profile report](../views/profile-report.md), [rules and check methods](../views/rules.md) and [source limitations](../views/evidence.md). Use `--profile product` with `measure.py` and [release.py](../tools/release.py). Strict builds and both release modes check the catalog, [linked theorems](guide.md#what-lean-proves) and finite agreement cases for this profile. Both release modes additionally check agreement on evidence sufficiency and exception policy. A missing or mismatched compiler, failed proof or disagreement stops verification.

**Who can approve?** CI must protect the verifier, graph, profile, inventory, plan, approval record and previous receipt from submitters. Authenticate the `implementer`, two independent `collector`s and all `reviewer`s. Neither collector nor the implementer may review either run or approve the plan or disposals. Reviewers may repeat. The gate normalises identities (NFKC, whitespace removal, case folding) but cannot detect aliases.

**What needs independent verification?** Check the build, clock, recruitment, captures and deletion records. File pins bind exact bytes, not authorship, completeness or whether a test ran.

**File conventions:** use UTF-8 JSON with exactly the fields below. IDs are nonblank strings. SHA-256 digests use lowercase hex. Approval dates are inclusive UTC `YYYY-MM-DD`; timestamps are UTC `YYYY-MM-DDTHH:MM:SSZ` with optional 1–6 fractional digits before `Z`. Use finite numbers in JSON and YAML. Decimals, including exponent notation, must retain their value through conversion to a Python float and back to its shortest decimal spelling. `1.2500` and `1.25` are equivalent; `0.33333333333333334` and `1.0000000000000001` are rejected rather than rounded into a different threshold or snapshot.

## 1. Inventory the build

Have product CI produce `inventory.json` independently of test results:

- Set `product` (stable ID), `build`, `built_at`, `implementer`. List all `screens`, `components` and `workflows` as nonempty arrays of unique IDs.
- In `support`, map each of the seven `conditions` below to a nonempty array of distinct supported values. In `cases`, map stable scope names (`@build` is reserved) to cases. Cover every ID and supported value. Give each case one or more distinct `tags`; cover `representative`, `boundary` and `high-risk` across the inventory.
- In `risks`, list at least one interaction, e.g. `{"workflow":"save-draft","conditions":{"data":"dense","lifecycle":"resume"}}`. Each needs **one high-risk case** exercising that workflow and all specified values together (at least two dimensions). No full Cartesian product is required.
- For cases subject to graph identity, grouping or aggregation checks, approve `graph_operations` independently of the trace. List the supported [workflow operations](#workflow-evidence) for that case once each; use `[]` for a static view. Ordinary non-graph cases may omit it.

Example `cases` entry, not a whole inventory:

```json
{
  "editor/actions": {
    "screen": "editor", "component": "actions", "workflow": "save-draft",
    "conditions": {
      "display": "desktop-120Hz", "input": "keyboard", "accessibility": "default",
      "language": "en-US", "data": "dense", "environment": "online", "lifecycle": "resume"
    },
    "tags": ["boundary", "high-risk"],
    "flow": [
      {"id": "save", "kind": "state", "before": {"dirty": true}, "after": {"dirty": false}}
    ],
    "device": {
      "refresh_hz": 120, "dpr": 1, "scale": 1, "viewport": {"w": 800, "h": 600},
      "forced_colors": false, "reduced_motion": false
    },
    "expected": {
      "items": {"save": "text"},
      "actions": {"save-edit": "undo"}, "events": {"command": ["save"]}
    },
    "browser": {
      "elements": {
        "save": {
          "selector": "#save", "role": "button", "name": "Save", "font": "Arial",
          "description": "Local copy only", "labels": [], "labelledby": [],
          "describedby": ["save-hint"], "controls": []
        }
      },
      "focus": ["save"], "peers": []
    }
  }
}
```

### Case profile and expected observations

Each `display` label fixes positive `refresh_hz` and `dpr`, visual viewport `scale` ≥ 1 and layout `viewport` in positive integer CSS pixels. Any Hz in the label must agree. Each `accessibility` label fixes both boolean flags. Release checks the whole profile and rechecks each display.

- Use `dpr` for stems and `refresh_hz` for frames: 12 ms meets `1000 / refresh_hz` at 60 Hz, not at 120 Hz.
- [DPR excludes visual viewport zoom](https://drafts.csswg.org/cssom-view/#determine-the-device-pixel-ratio). Require `grid.unit × dpr × scale` to be a whole number of device pixels without rounding. A 4 CSS px unit gives 6.25 device pixels at 1.25 × 1.25 (fails), but 9 at 2 × 1.125 (passes). The profile’s `display.scale_factors` already represent total scales.

Give every case an ordered, nonempty [workflow](#workflow-evidence) in `flow`. In `expected`, map each contrast item ID to `text` or `ui`, each action ID to its [approved safeguard](measurements.md#actions) and each applicable event kind to a nonempty ID list. Use `{}` for inapplicable maps. Set `browser` to `null` for native cases or a [capture recipe](#runtime-evidence) otherwise.

### Browser delivery

Add `inventory.delivery` keyed by exactly the browser scopes (`{}` for native-only). Each entry requires `{url, resources, browser_version, playwright_version}`. Use absolute HTTP(S) or local `file:` URLs without credentials, whitespace, query, fragment or redirects. Map the exact document URL and **every** other response URL to the SHA-256 of its decoded body bytes, before text conversion. Derive these from the trusted build, never the submitted capture.

For example, if CI serves a self-contained `dist/editor.html` unchanged, generate `delivery` with the trusted installed Chrome used for capture (POSIX shell):

```sh
export URL=http://127.0.0.1:8100/editor.html
uv run --with playwright==1.56.0 python - <<'PY'
import json, os
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from playwright.sync_api import sync_playwright

url = os.environ["URL"]
resources = {url: sha256(Path("dist/editor.html").read_bytes()).hexdigest()}
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome")
    print(json.dumps({"editor/actions": dict(url=url, resources=resources,
          browser_version=browser.version, playwright_version=version("playwright"))}))
    browser.close()
PY
```

Include every iframe document, script, style, font and data response. Approve the exact browser version (four numbers) and Playwright pin.

### Generate the catalog

After assembling the inventory, run:

```sh
uv run tools/release.py --digests --profile product --inventory inventory.json > catalog.json
```

**Use the catalog only if `--digests` exits zero.** Copy the pins from `catalog.json` as follows:

| Pin | What it covers | Where it goes |
| --- | --- | --- |
| `inventory_sha256` | Whole inventory file including delivery | Plan |
| `cases[scope]` | Case definition only | Artifacts as `case_sha256` |
| `policy_sha256` | Verifier including capture, [Lean model](../DesignVerify.lean), toolchain pin, Python bindings, graph, limits and profile | Both runs |

Read `catalog.json` → `rules` before approving the plan:

- **Evidence to collect:** read `required_evidence` for each rule. Choose the [artifact format](#rule-and-scenario-evidence) by `basis` (`measured` or `attested`) and `method`, never by theorem list or `via`. `metric` describes what to observe, not a measurement or a pass threshold.
- **Rationale:** `rule_basis` is the support labelled `basis` in ordinary guidance, e.g. a heuristic, study or local choice. `direct_sources` lists only the rule’s own citations (`[]` if none). Review the full `sources` list, which also includes citations from checks and principle diagnostics.
- **Limits:** where a [rule](../views/rules.md) has a `model`, distinguish the conditional `claim` and `assumes` from the check route (`via`), any rule-specific calculation (`computed`) and what remains to observe (`open`). `model_theorems` lists the principal conclusions, not their [supporting lemmas](guide.md#what-lean-proves). Without a model, `model` is omitted and `model_theorems` is `[]`. Evidence is still required: for example, `time-command-speed` needs [raw command events and outcomes](measurements.md#timing).
- **Scope:** `design_scope` comes from the [design decision](../graph/decisions.yaml). It is `universal` or names a platform (`platform:mobile`), style (`style:utility`), feature (`graph`), input (`pointer`) or audience (`professional`). This guides approval only. A mismatch never implies an exclusion. Consider each rule’s preconditions per case, even for universal rules.

**Policy changes:** changes to the resolved graph (including `model` and `proofs`), profile, limits, Lean model or pinned verifier can change `policy_sha256` even with unchanged product behaviour. Regenerate the catalog and compare the actual pins. Recheck source approvals. If the policy changed and there is an existing baseline, obtain an approved [policy migration](#5-review-the-previous-release). Reapprove the plan before collection and use the current pin in both fresh runs. Never edit old pins or restart history.

## 2. Approve the plan

Independently approve `plan.json` before testing: `{product, profile, inventory_sha256, privacy, scopes, shared_exclusions, sources, repeat, scenarios, baseline, migration, feedback}`. Use the profile name (`"product"` here). Only for the first release, set `baseline`, `migration` and `feedback` to `null`; otherwise [review the previous release](#5-review-the-previous-release).

- `privacy`: `{reviewer, purpose, retain_until}`. Set the shortest justified retention period covering both captures and the decision. Use synthetic data or redact **before capture**, including URLs, pixels, free text and attachments. Keep personal identifiers out of evidence and receipts.
- `sources`: required evidence IDs → `{sha256, reviewer, reviewed, expires}`. Check the claim and scope before using the digest from `catalog.json` → `sources`. Recheck on change or expiry.
- `repeat`: nonempty array of distinct scope names including **every high-risk case** and any additional cases chosen for independent repetition. The second collector covers exactly this set.
- `shared_exclusions`: adopted rule ID → `{scopes, reason, reviewer, expires}`. Use `{}` if none. Each `scopes` array needs at least two distinct names, no wildcards or overlap with local exclusions or exceptions.

### Rules per scope

`scopes` must match the inventory cases exactly. All adopted rules apply by default. Only an explicit, approved, unexpired exclusion removes a rule from a case. Every applicable `must` and `should` needs a valid observation. Only a proven `should` failure can receive a current, approved exception. Supply five maps per scope (`{}` if empty):

- `exclude`: inapplicable rule IDs → `{reason, reviewer, expires}`.
- `exceptions`: failing `should` IDs → `{reason, reviewer, expires}`. Never waive `must`, missing or invalid proof, insufficient samples, strict profile failures or regressions.
- `assertions`: each applicable `attested` `auto` rule ID → nonempty map of expected observations (nonblank strings, booleans or finite numbers). Example: `{"time-response-tiers":{"twoSecondWait":"labelled-progress"}}`.
- `studies`: each applicable measured series (`legibility`, `predictability`) → the common fields below **plus** `study` (protocol ID) and `truth` (trial ID → approved nonblank literal, e.g. `{"t1":"Il1"}`).
- `outcomes`: each applicable attested `user-test` rule ID → the common fields **plus** `min_attempts` (integer ≥ `min_participants`).

**Optional traces:** in `plan.scopes[scope].traces`, put a [typed plan](measurements.md#check-typed-observations) in the same shape as `PLAN.json`: applicable rule ID → sample ID → plan row. Only `attested` rules with method `auto`, `visual` or `review` and a model registered for a matching [row format](measurements.md#row-formats) qualify. Keep ordinary `assertions` for applicable `attested` `auto` rules, including `time-motion` and `time-interruption`. Omit `traces` if unused. Once approved, each check is required in [every run covering that case](#rule-and-scenario-evidence).

### User tests

Every applicable `user-test` needs a preapproved protocol, a capture and review in each required run. Collect repeated scopes independently. Use `studies` for [literal answers](measurements.md#trials) (`type-glyph-distinct`, `state-action-labels`) and `outcomes` for attested completion, including `shape-edge-direction` even when collecting graph routes. Neither a theorem nor a standalone measurement replaces a capture.

**Common user-test fields:** `{cohort, task, data, minimum, min_participant_success, min_participants, max_interval_width, margin, assignments}`.

- Identify the population, task and fixture in stable strings. Copy exactly to `proof.context`, e.g. `{"cohort":"new-editors","task":"recover-unaided","data":"draft-conflict-v2"}`. Keep instructions, success criteria, timing and task order fixed; version the identifiers if they change. The gate compares identifiers, not what people actually did.
- Set two independent floors: `minimum` for the share of correct trials or completed attempts and `min_participant_success` for the share of people who succeed on **all** their rows. For example, one person with 90 successes and nine others with one failure each score 90/99 by attempt but only 1/10 by person.
- Both floors and `max_interval_width` are in `(0, 1]`; `min_participants` is a positive integer. Justify `0 ≤ margin < minimum` for comparisons of **each** score. `0.02` allows two percentage points, not a relative 2%; it never lowers a floor.
- `assignments` maps every stable trial or attempt ID to its participant per run, e.g. `{"t1":{"primary":"p-34ca8f31073def80","repeat":"p-b570afc94d328ea6"}}`. Omit `repeat` outside repeated scopes. Cover exactly the `truth` IDs for studies and at least `min_attempts` for outcomes. Meet the distinct-person minimum in each run. For each study or outcome, give the repeat participants the **same groups of IDs** as in primary. If one person had `a,b` and another had `c,d`, repeating with `a,c` and `b,d` is not equivalent.
- Trusted recruitment must verify eligibility and issue one random code per person (`p-` plus 16 lowercase hex digits). Reuse it for that person’s rows; keep any identity key separate. No person or code may cross from primary to repeat **anywhere**. The gate checks assignments and codes, not real identities.

### Scenarios

In `scenarios`, map every catalog scenario ID to `{scope}` for a high-risk case where both listed rules apply. For genuine inapplicability use `{reason, reviewer, expires}` instead. Match the exact whitespace-separated condition tokens or device flags below. Test the combined outcome, not just each rule separately.

| Scenario ID | Required case | What to verify together |
| --- | --- | --- |
| `text-scaling-fixed-cards` | `accessibility`: `text-200%` | Enlarge text, not just the viewport; keep content and controls usable. |
| `focus-virtualized-list` | `input`: `keyboard`; `data`: `virtualized` | Keep focus visible and meaningful as rows are recycled. |
| `reduced-motion-progress` | `reduced_motion: true` | Progress remains clear without motion. |
| `restored-selection-revoked-permissions` | `lifecycle`: `revoked-restore` | Restoring selection respects revoked access. |
| `undo-concurrent-edit` | `environment`: `concurrent`; an approved [concurrent or resolve action](measurements.md#concurrent-undo) | Check both writers’ histories. Undo only independent local changes; compare and explicitly resolve conflicts without overwriting first. Verify the committed state after reload. |
| `aggregation-search` | `data`: `aggregated` | Matches inside collapsed groups remain discoverable. |
| `semantic-forced-colors` | `forced_colors: true` | Status distinctions survive system colours. |
| `offline-retry-duplicate` | `environment`: `offline` | Reconnect and retry without duplicating the operation. |

### Record approval before collection

Have trusted CI record `{plan_sha256, approved_at, reviewer, disposals}` in a separate `approved/approval.json`. Hash the approved **file bytes** of `plan.json` (e.g. `sha256sum plan.json`) and give that digest to both collectors. Require `built_at <= approved_at < captured_at <= now` for **each** run. Changing the plan requires new approval and collection.

Use `disposals: {}` on the first release; thereafter [account for prior evidence](#4-decide-and-retain-the-receipt). CI must independently pin the approval file, not accept a digest from the submitter.

## 3. Collect and review evidence

Every case needs [workflow](#workflow-evidence), [runtime](#runtime-evidence) and [applicable rule and scenario evidence](#rule-and-scenario-evidence). Browser collection is only for browser cases. Graph operations depend on applicable rules.

Save `run/run.json` and `repeat/run.json` with `{product, profile, build, policy_sha256, plan_sha256, collector, capture_id, captured_at, privacy, runtime, flows, observations, scenarios}`. Only primary with [corrective retests](#5-review-the-previous-release) adds `retests`. Primary covers **all** scopes; repeat covers **exactly** `plan.repeat`, using the same plan and inventory, another collector and fresh evidence. Both include every applicable scenario.

Use a fresh `capture_id` per run; neither capture may predate the latest baseline capture. Each run needs a reviewer’s `privacy: {"reviewer":"review-team","synthetic_or_redacted":true}` after inspection. The gate cannot spot personal data in a screenshot.

Pin each nonempty artifact and attachment inside its run directory. Use paths relative to that directory with `/` and no `.` or `..` segments. Screenshot paths in `capture.json` are relative to that report.

### Workflow evidence

Approve distinct step IDs in execution order in `case.flow`. For `kind: "state"`, approve nonempty `before` and `after` JSON objects. They must differ unless the step explicitly approves `invariant: "ignored-callback"` or `invariant: "duplicate-submission"`; then they must be identical. For example, after a payment completes, deliver a duplicate submission and verify that the receipt count stays at one. Include at least one changing step in every flow. In **each run**, map every active scope in `flows` to `{artifact, sha256}`. Example artifact for the save case:

```json
{
  "scope": "editor/actions", "case_sha256": "<catalog cases[editor/actions]>",
  "build": "<build ID>", "capture_id": "<run capture ID>",
  "steps": [
    {"id": "save", "ms": 182, "before": {"dirty": true}, "after": {"dirty": false}}
  ]
}
```

Record actual snapshots, not a verdict. Match every ID once in order, with strictly increasing nonnegative `ms`. Each `before` must equal the preceding `after`, including types, even when mixing state and graph operations. A `state` step must reproduce both approved snapshots exactly.

**Diagrams.** Approve `case.graph_operations` as a list of distinct capabilities: `collapse`, `copy`, `port-reorder`, `port-delete`, `port-incompatible`, `route`, `move`. Exercise exactly the listed capabilities in that case, under applicable rules. For example, a read-only supply-chain view with folding can use `["collapse"]`. A static view need not demonstrate editing or rerouting after a move. Neither list waives evidence about stable identities, group bounds, counts, membership, omissions or collisions.

Each graph step adds `id` and `kind` to the approval fields below. Approve the full `before` graph on step one; optional on later graph steps. Record `{id, ms, before, after}` plus only the named results. Each graph is `{nodes, edges}` with globally unique IDs:

- `nodes`: node ID → `{parent, box, collapsed, ports}`. Use a parent node ID or `null`, `[x,y,w,h]` with positive dimensions, a boolean and an ordered list of `{id, side, type}` ports (`in` or `out`).
- `edges`: edge ID → `{source, target, invalid}` with output and input **port IDs**. Set `invalid` to `true` exactly when the port types differ. Keep the underlying graph, including hidden descendants, in both snapshots.

If `shape-aggregation` applies anywhere, include collapse evidence in at least one applicable case. In the same capture, demonstrate **both** a real directed path through a group member and a false shortcut through disconnected members. The groups and cases can differ: Cedar → East warehouse → Mill is a path, while Cedar → West warehouse 1 and West warehouse 2 → Depot need not connect. A partial repeat must reproduce the same kind of answer for each repeated query, not supply evidence for unrelated cases.

| Rule / `kind` | Approve in `flow` | Record and verify |
| --- | --- | --- |
| `shape-aggregation` / `collapse` | `group`, one or more unique ordered `queries`: `[sourceNode,targetNode]` pairs of distinct nodes outside the group | `paths`: corresponding node-ID paths or `null`. Each path must use valid source links; each `null` must be unreachable in the source graph. |
| `shape-identity-stability` / `copy` | `selection` (node IDs), `external` (`keep` links to unchanged peers or `drop` them), `delta` (`[dx,dy]`). Copy the same selection and policy at least twice consecutively. | `mapping`: old ID → fresh ID for every selected node, descendant, port, internal edge and retained external edge. Never reuse an ID from an earlier graph snapshot in this flow, even after deletion. Exercise connected nodes and a boundary link; preserve originals and remap references. |
| `shape-identity-stability` / `ports` | Exercise each supported edit on a connected port: `edit: "reorder"` with `node, order` (port IDs); `"delete"` with `port, resolution: "disconnect"`; `"incompatible"` with `port, type, resolution` (`disconnect` or `flag`). | No extra result. Preserve endpoint IDs on reorder; disconnect or mark invalid as approved, never silently retarget. |
| `space-no-overlap` / `route` | Visible `node`, new `box`; move or resize with an unrelated visible obstacle present | `routes`: each valid visible link’s original edge ID → at least two `[x,y]` points with no consecutive duplicates. Attach at the visible endpoint boundaries; avoid unrelated visible interiors. Ancestors and boundary contact are not obstructions. |
| `shape-groups` / `move` | `selection`, `delta`; select both an ancestor and a descendant. The move must include a collapsed group and its parent. | No extra result. Include every node in both snapshots, even unchanged boxes. Move the union of selected subtrees exactly once, including hidden members. Only expanded ancestors outside that union up to the first collapsed parent may refit; each must contain all children. Preserve unrelated nodes. |

For routing, replace each hidden endpoint with its outermost collapsed ancestor. Omit links internal to the same folded subtree, not genuine visible self-loops. If several links share a rendered route, report that polyline for each source edge ID. Keep the underlying port references unchanged. Hidden boxes neither block routes nor supply attachment points.

Count strict interior crossings between segments of **different source edges**, not distinct locations on screen. A line crossing two coincident routes counts twice at one point. Endpoints and collinear contacts do not count. Inspect shared strokes and bends separately when judging whether people can follow a path.

Example approved `move` step. In the recorded `after`, only the three box x-coordinates change, to 20, 21 and 22 respectively. See [graph cases](../tools/test_graphcheck.py) for other operations.

```json
{
  "id": "drag", "kind": "move", "selection": ["g","h"], "delta": [20,0],
  "before": {
    "nodes": {
      "g": {"parent":null, "box":[0,0,9,9], "collapsed":false, "ports":[]},
      "h": {"parent":"g", "box":[1,1,7,7], "collapsed":true, "ports":[]},
      "x": {"parent":"h", "box":[2,2,1,1], "collapsed":false, "ports":[]}
    },
    "edges": {}
  }
}
```

### Runtime evidence

`runtime` maps each scope in **this run** to `{device}` for native cases or `{device, artifact, sha256}` for browser cases. Record the actual device using the inventory schema; it must match. Verify hardware refresh externally. Never substitute native declarations for browser evidence.

For browser cases, `browser.elements` maps exactly the expected contrast IDs to `{selector, role, name, font, description, labels, labelledby, describedby, controls}` plus optional `samples`.

- Select each element once. Use `>>>` to enter open shadow roots or static same-origin HTTP(S) iframes, e.g. `#host >>> button` or `#frame >>> #name`. Each CSS segment must match once in its root. Pin the frame’s `src` in `delivery.resources`.
- Include **all** visible native and ARIA controls and Tab targets on the active surface (whole page or approved open modal), with approved accessible role and name. Use `null` where inapplicable, including missing descriptions and UI fonts; text needs the rendered font family. Use nonempty, single-line values in `<input type="text">`, textareas and single-selects. Markup inside a button must resolve to one text leaf, e.g. `<button><span>Save</span></button>`, not mixed text styles.
- Supply ordered arrays of distinct, resolving **HTML IDs** for associated `<label>`s and `aria-labelledby`, `aria-describedby`, `aria-controls`, respectively. Use `[]` for none. In the example, `#save` has `aria-describedby="save-hint"` and the resolved description “Local copy only”.
- Use **recipe IDs** in `focus` (destinations of successive Tab presses, no duplicates) and `peers` (distinct pairs that must not overlap). On ordinary pages list every stop; another Tab must leave page focus. A wrapping page is not a modal.

**Already-open modal.** Add e.g. `"modal":{"id":"edit-note","name":"Edit note","opener":"edit","initial":"cancel"}` to `browser`. Use unique top-document HTML IDs for the dialog and surviving outside opener, including hidden matches. Approve the accessible dialog name. Use a native [modal dialog](https://developer.mozilla.org/en-US/docs/Web/API/HTMLDialogElement/showModal) or a `dialog`/`alertdialog` with `aria-modal="true"` and **inert** background controls. Inventory only elements inside the one active modal. Check the underlying page separately.

`initial` is the **recipe ID** already focused inside. If Cancel has focus and Save is next, set `"focus":["save","cancel"]`. If initial focus is on a static heading with `tabindex="-1"`, include it in `elements`, not in the Tab cycle. Capture follows the [APG modal pattern](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/): Tab through the full cycle and wrap, Shift+Tab through the reverse cycle, then Escape. The dialog must disappear (removed or `display:none`) and focus must return to the same visible opener. The report records initial focus, forward screenshots, wrap and reverse destinations, remaining open dialogs and returned focus. An already-highlighted stop needs a different stop for an unfocused comparison. Check actual opening, background interaction and any alternate return workflow separately.

**Touch capability.** A standalone `touch` token in `conditions.input` (case insensitive, separated by whitespace, `+`, `,` or `/`) selects both touch target limits and [Playwright touch emulation](https://playwright.dev/python/docs/api/class-browser#browser-new-context-option-has-touch). `pen+touch` qualifies; `touchpad` and `non-touch` don’t. Browser reports must include the observed [`navigator.maxTouchPoints`](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/maxTouchPoints) as `max_touch_points`: positive for touch, zero otherwise. This checks the rendered input environment, not taps, gestures or physical hardware.

#### Capture a browser case

Use a stable page at the exact URL. Closed author roots, cross-origin, `srcdoc` or transformed frames, `contenteditable`, popups, workers, WebSockets, further navigation or unfinished requests are unsupported.

For each case and run, give [capture.py](../tools/capture.py) a fresh empty directory. This is an approved browser capture, not `designverify check`: it requires the inventory, delivery pins and plan digest. Set `URL` to the approved document URL, `CAPTURE_ID` to the ID of this run and `PLAN_SHA256` to the approved plan digest. For the primary example:

```sh
uv run tools/capture.py inventory.json editor/actions "$URL" run/captures/actions \
  --capture-id "$CAPTURE_ID" --plan-sha256 "$PLAN_SHA256" --channel chrome
```

Capture uses Playwright and the installed browser (default channel `chrome`) in a clean context with the approved viewport, DPR, scale, locale and media preferences. Missing, unexpected or changed resources, URLs or versions block collection. Merge the printed `runtime` entry into the run, making `artifact` relative to the run directory (`captures/actions/capture.json`). Keep `screenshot.png` and every `focus-N.png` beside the report. Release checks the plan pin and replays the evidence without launching a browser.

- **Simple paint:** use flat sRGB, `appearance: none` and an opaque base. Text needs solid ink and background pixels in its rendered range. Use a single text style: different `::first-line` or `::first-letter` paint or fonts, adjusted font size and variable-weight overrides are unsupported. Unlabelled UI fills need a solid rectangle against the parent without content or border.
- **Sampled paint:** for canvas, root SVG geometry, gradients, compositing and transformed surfaces, approve meaningful ink/base pairs in advance. Use only axis-aligned positive scaling and translation. Give each pair a unique `id` and a `kind` (`ui` or `text`). Text also needs effective `text_px` in CSS pixels and `weight` (1–1000). DOM text needs only text pairs matching the observed size and weight. A canvas stays one `ui` element with `font: null`, even with labels. Approve its **text and UI separately**, for example:

```json
[
  {"id":"edge-a", "kind":"ui", "ink":{"x":60,"y":32,"rgb":"#888888"}, "base":{"x":60,"y":31,"rgb":"#ffffff"}},
  {"id":"label-a", "kind":"text", "text_px":14, "weight":400,
   "ink":{"x":80,"y":40,"rgb":"#767676"}, "base":{"x":81,"y":40,"rgb":"#ffffff"}}
]
```

Use top-level viewport CSS coordinates. Each point selects `floor(coordinate × scale × dpr)` in the PNG; choose distinct physical pairs, even in reverse. Both pixel centres must hit the element, the entire ink pixel inside its paint and the base pixel inside its box. Match the **final** opaque sRGB colours exactly (lowercase `#rrggbb`). Every pair must pass its own floor **without rounding**: [text](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) 4.5:1, [UI](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html) and large text 3:1. Large means at least 24 CSS px, or 14 pt (56/3 CSS px) at weight ≥ 700. The lowest ratio supplies the item colours. Independently verify coverage, meaning and canvas typography: pixels alone cannot identify text, a font or a graph relationship.

**Focus:** keep controls untransformed, visible and stable. Meet pointer or touch size limits and avoid clipping, occlusion, overflow and font substitution. Use an opaque solid `:focus-visible` outline with positive width and nonnegative offset. At all four side midpoints replay requires 3:1 against the adjacent focused background (outside the outline, or just inside it at the viewport edge) **and** 3:1 against the same pixel while unfocused. These [different checks](https://www.w3.org/WAI/WCAG22/Understanding/focus-appearance.html#relationship-with-non-text-contrast) do not establish the full indicator area. Replay also checks the target’s focused text or UI against the focused screenshot. Simple paint may change; approved samples must still match at the same positions. Tab traversal is not a latency test: collect the approved `events` separately. Test actual workflows and assistive-technology outcomes independently.

### Rule and scenario evidence

Follow the [verification method](../graph/checks.yaml) even for profile **PASS**. Supply one `observations` row per applicable scope and rule **except browser `color-contrast`**: the gate scores `capture.json` directly. Do not submit a second artifact or row. Native contrast still needs both. Record actual `effort_minutes` (finite, nonnegative) and the reviewer’s `PASS` or `FAIL`. Example row:

```json
{
  "scope": "editor/actions", "rule": "time-response-tiers", "method": "auto",
  "build": "<build ID>", "reviewer": "<reviewer ID>", "result": "<PASS or FAIL>",
  "artifact": "captures/waits.json", "sha256": "<artifact SHA-256>", "effort_minutes": 2.5
}
```

Corresponding artifact `run/captures/waits.json`:

```json
{
  "build": "<build ID>", "capture_id": "<run capture ID>", "scope": "editor/actions",
  "rule": "time-response-tiers", "method": "auto", "case_sha256": "<catalog cases[editor/actions]>",
  "proof": {"actual": {"twoSecondWait": "labelled-progress"}}
}
```

Only for a rule with an approved `traces` entry, add `trace` **beside `proof` in its artifact**, not inside `proof` or on the run row. Supply that rule’s sample map, not the outer rule ID. For the [sort example](measurements.md#check-typed-observations), the extra field in each independently collected artifact would have this form:

```json
"trace": {"refresh-open":{"after":["O-12","O-55","O-42"]}}
```

Match the approved samples exactly. The artifact digest binds the whole file. Missing, malformed or unapproved traces invalidate evidence. A successful trace cannot override a failed check or review, replace required proof or turn missing evidence into a pass.

Choose `proof` by **basis first**, then method. A reviewer’s **FAIL** cannot be overridden by a passing score.

| Basis and method | Required proof |
| --- | --- |
| `measured` | [Raw layout data](measurements.md#measure-layouts). For `PASS`, every non-trial observation must meet its threshold. A valid measurement that fails a `should` can still allow release under an approved `EXCEPTION`. Trials also need the approved `study`, IDs and `context`. |
| `attested`, `auto` | `actual` with exactly the planned assertions, matching by type and value. Review the external test; the gate does not rerun it. |
| `attested`, `visual` or `review` | `{procedure, observed, attachment, sha256}` with a pinned capture. Review it directly; the gate cannot judge its meaning. |
| `attested`, `user-test` | `{procedure, observed, attachment, sha256, context, attempts}`. `attempts` is an array with one row per assigned ID, e.g. `{"id":"a1","participant":"p-34ca8f31073def80","completed":false}`. Include failures; the gate computes totals, not the truth of the observations. |

**Reuse only build-wide checks.** If all applicable scopes have identical `color-tokens` assertions, one whole-build observation may replace their rows per run. Use `scope: "@build"` in row and artifact and the catalog’s `build_rules["color-tokens"]` as `case_sha256`. Never share UI captures across cases or runs.

Point `--fonts` at the shipped files, not substitutes. **Both sans and monospace families are required at release, even for an editorial design.** In `fonts.sans.assets` and `fonts.mono.assets`, map each numeric weight to `{file, sha256}` using a basename. The default uses static Latin WOFFs from `package/files/` in `@fontsource/inter@5.3.2` and `@fontsource/jetbrains-mono@5.3.1`. Release verifies bytes, metrics and sampled stems once per release, not per screen. Still inspect rendering and fallback.

`run.scenarios` maps exactly the applicable scenario IDs to `{artifact, sha256, reviewer}`. Each artifact contains `{build, capture_id, scope, case_sha256, scenario, procedure, observed, attachment, sha256, result}`. Bind it to the assigned case, use the scenario ID, pin the supporting attachment and record the combined result. Only `PASS` clears the scenario.

## 4. Decide and retain the receipt

Both runs must clear the gate on the same build, plan and policy. Repeated checks must agree on status, deterministic scores and command miss counts by outcome, not raw timings. Each approved trace must also have the same pass/fail verdict in both runs, even when both findings are `EXCEPTION`. The receipt does not store trace verdicts separately. Repeated user tests must **PASS independently** (no exceptions); neither the attempt nor the participant score may differ by more than `margin`.

Have trusted CI supply the build ID and independently reviewed approval and run file digests. First release (POSIX shell):

```sh
uv run tools/release.py plan.json run/run.json --profile product --fonts dist/fonts \
  --inventory inventory.json --build "$BUILD_ID" --run-sha256 "$REVIEWED_RUN_SHA256" \
  --approval approved/approval.json --approval-sha256 "$APPROVAL_SHA256" \
  --repeat repeat/run.json --repeat-sha256 "$REVIEWED_REPEAT_SHA256" \
  > candidate.json
```

For later releases add `--baseline approved/previous.json` before the redirect. Only exit zero with `ACCEPTED` clears the gate.

Before acceptance, `release.py` checks typed Lean certificates for the candidate’s primary and repeat findings. Each run must cover exactly the applicable obligations in each of its cases, with sufficient evidence for each. For each graph collapse query, Lean checks a path in the recorded graph or a closed cut ruling out a path. Record a path or `null` for each entry in [`paths`](#workflow-evidence); the verifier derives the cut. A certificate can block acceptance, never supply a `PASS` or establish that measurements are truthful.

For each required user test, the kernel checks the run’s assigned rows, success counts by attempt and by person, and score thresholds. Keep missed responses as misses. Python computes the Wilson interval and checks its width separately. Neither check proves that a person took part or that the observations were scored impartially.

- **Coverage:** `coverage` counts valid primary findings, including failures, not exclusions or missing or invalid proof. Check `approval_sha256`, `capture_id`, `captured_at`, `repeat` (`{capture_id, captured_at, run_sha256, scopes}`) and `scenarios` (scenario ID → scope or `null`).
- **Uncertainty:** user-test `score` is per trial or attempt; `participant_score` and its 95% Wilson `interval` are per person, counting only all-correct participants as successes. Too few people or attempts, or excessive interval width, blocks release. Pooled timing intervals in receipts are descriptive, not evidence of perceived responsiveness. They assume independent events with a common on-time rate. Mixing frames and inputs or autocorrelation between successive events can invalidate those assumptions. Inspect counts by event kind in [standalone diagnostics](measurements.md#measure-layouts).
- **Cost:** `effectiveness` maps each rule to `{observations, effort_minutes, failed_checks, exceptions, feedback, fixes}`. Primary effort counts shared rows once, automatic browser contrast at zero minutes and no repeats. Failures include waived checks; exceptions count affected scopes.

### Retention and disposal

Restrict access to evidence. Keep the nonpersonal accepted receipt’s **exact bytes** as `approved/previous.json` even after evidence expiry. Never replace it with a blocked candidate. Its `pending_disposals` maps both run file digests and all outstanding prior pins to their `retain_until` dates.

- Delete evidence and copies by the end of each deadline, even if no new release is planned. CI must verify and retain independent deletion records; the gate cannot perform or witness deletion.
- In the next `approval.disposals`, map each cleared prior run pin to `{disposed_at, reviewer, record_sha256}`. Supply a distinct audited record digest per pin. The UTC disposal time must be no earlier than the baseline receipt date and latest baseline capture, and no later than now. It may postdate plan approval.
- **Every expired pin blocks release until documented deletion.** Late disposal clears the obligation but does not establish timely compliance. Only outstanding pins may be cleared; unexpired ones without records carry forward. Pin the final approval record independently without changing the original plan approval time.

## 5. Review the previous release

Use [HEART](../views/evidence.md#evidence-heart-goals) to choose a signal for the goal, not a score for the product. In [the studio](../views/examples.html#studio-journey-onboarding), for example, first use means making the requested beat, not dismissing a tutorial. Count adoption over everyone new, eligible and offered the tool, and retention over adopters who had another real opportunity. Report unknown opportunities and missing follow-ups separately.

Keep this research separate from receipt fields. Rule out changes in access, task mix, reminders or compulsory use before crediting the design. Link concrete failures to the affected rule and case below; don't collect personal histories.

- **Baseline:** pin the accepted receipt’s file SHA-256 in the next plan’s `baseline`. If an older receipt lacks the required evidence, requalify the previous build under the current workflow. Don’t fill in missing fields or reset history to bypass comparison.
- **Feedback:** review actual outcomes for the previous build. Set `feedback` to `{build, reviewer, items}`; use `items: []` only after review. Each item names a prior `scope` and `rule`, a `kind` (`error`, `abandonment`, `accessibility`, `recovery`, `false-pass`, `cost`), `action`, `reason` and `owner`. Omit personal data. `reassess` blocks until resolved; `retain` needs justification. Use `retire` only for a rule removed everywhere.
- **Fix:** only `fix` items add `retest: {prior_artifact_sha256, procedure}` in the plan. Pin the prior finding’s `artifact_sha256` and specify how to reproduce the problem. In the primary run add `retests`: one `{scope, rule, kind, observed, proof_sha256, reviewer, reviewed_at}` per planned fix. `reviewer` must match `plan.feedback.reviewer` exactly; require `primary.captured_at <= reviewed_at <= now` in UTC. Omit the array on repeat and when there are no fixes. A mismatched retest pin blocks release; inspect `findings` for the computed `proof_sha256` and verify it against the evidence before authorising the final primary run digest.
- **Freshness:** require a pass and changed proof. Reordering items, actions, events, trials or attempts, or replacing participant codes, cannot establish a fix. Item IDs, event kind and ID, and meaningful order such as paint layers matter. User-test proof binds trial responses or the verified attachment and attempt outcomes. For deterministic assertions, add a regression case and approve the changed protocol.
- **Environment:** `environments` maps scopes to `{device_sha256, browser_version, playwright_version, resources_sha256}` (last three `null` for native). `environment_changes` lists changed fields per scope as `device`, `browser`, `playwright` or `resources`. The first three require migration and mark comparisons `environment_changed`; don’t attribute differences to the product alone. Resource changes track delivered content, not the server port, and alone do not require migration.
- **Migration:** use `null` unless the measurement environment, policy, case, method, basis or protocol changes, a covered scenario moves scopes or a study shrinks. For a change, approve `{from_policy, to_policy, reason, reviewer, expires, retired}` with the previous and current policy hashes. List exactly the removed rule IDs in `retired` (`[]` if none), each with a `retire` decision in feedback.

### Compare findings

Even with migration, don’t drop covered scopes or scenarios or lose a pass. Inspect `comparable` and `changes`. Comparison requires the same case, method and basis; changing policy alone doesn’t prevent comparison. Comparability does not establish causation.

- **Deterministic checks:** preserve sample counts. With the same protocol, a lower score or Wilson lower bound blocks release.
- **User tests:** `context_sha256` binds cohort, task, data and any study ID. `schedule_sha256` binds the exact primary trial or attempt IDs grouped by participant and the approved answers for measured trials. `protocol_sha256` also covers targets and arms. Fresh codes and row order alone change none of these. Changing targets requires migration but still compares both scores using the smaller approved `margin`. A drop beyond it blocks release; a drop exactly at the margin or a lower Wilson bound alone does not.
- **Changed experiment:** [keep tasks and questions consistent](https://www.gov.uk/service-manual/measuring-success/usability-benchmarking-a-website-or-whole-service#running-future-rounds-of-benchmarking). At 90% success per independent attempt, expected all-correct success is 90% for one attempt but 81% for two. A changed context or schedule requires approved migration and is marked `comparable: false`, not a measured improvement or regression. Review `changes`, the `before_` counts and digests, both scores and the current finding. Never restart history. A lost pass still blocks release. Fewer trials, attempts or participants require **PASS** (no waiver), justified migration and no wider participant interval.

These are decision rules, not significance tests.
