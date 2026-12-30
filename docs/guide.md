# Review a design with DesignVerify

[Home](../README.md) · [Measurements](measurements.md) · [Advanced release verification](release.md#verify-a-release) · [Authoring](authoring.md) · [Constitution](constitution.md)

Interfaces made by humans or AI can look good and still hide small flaws. DesignVerify does not choose a style or make a design look good. It finds measurable flaws with formal rules, sources and tests.

- **Audit:** [In full, by hand](#verify-with-evidence) · [In full, with an agent](../skills/designverify/SKILL.md) · [A quick check in your browser](#audit-a-page-in-your-browser) · [One page from the command line](measurements.md#inspect-one-page) · [A claimed look](#check-a-claimed-look)
- **Explore:** [Visual guide](#use-the-visual-guide) · [Read one rule](#read-a-rule-critically)
- **Constrain:** [Design brief](#get-a-design-brief) · [Context](#describe-your-context) · [Profile](#choose-a-profile) · [Trade-offs](#decide-what-to-change)
- **Evaluate:** [Layout diagnostics](#read-layout-diagnostics) · [Composition](#test-a-composition-not-a-doctrine) · [Lean proofs](#what-lean-proves) · [Blind studies](#run-a-blind-study)

## Use the visual guide

Start at the [published introduction](https://opsiclear-web.github.io/DesignVerify/) or open `index.html` in a local copy. From the repository root, `uv run designverify guide` opens that page; `--no-open` prints its file URI. Relative HTML links in this manual identify local pages; GitHub displays their source.

### Medical EHR: which chart?

You left a voicemail reminder for Mira Bell’s appointment on **16 June at 10:30**. The request says **12 Feb 1988 · D-1042**. Another Mira Bell’s chart is open. How would you catch the mistake?

1. **Read the number.** In the [home example](../index.html#sample), compare `#999999` and `#555555` on opaque white. With JavaScript, move **Darken the record number** across the minimum. `#777777` still falls short of **4.5:1** for ordinary text; `#767676` meets it. Compare before rounding. [Reproduce the check](measurements.md#inspect-one-page) and retest if the background changes.
2. **Find the reason.** Choose [Read the contrast rule](../views/examples.html#ehr-color-contrast). Compare **Do** and **Avoid**. Under **Fix, reasons and sources**, follow **WCAG 2.2 SC 1.4.3 (AA)** in **Rule sources** for size conditions and exceptions. Use **Back** to return to the comparison.
3. **Check the whole task.** Follow **Chart review**, not **Previous** or **Next**, which browse neighbouring examples. On the [screen with two charts](../views/examples.html#ehr-screen-economy), can you match both date of birth and medical record number (MRN) to the request? In the [journey](../views/examples.html#ehr-journey), look for what happens when they differ.
4. **Practise the recovery.** In [Cases](../views/cases.html#ehr-journey), choose the [Medical EHR task](../examples/ehr.html). **Check chart** should stop at **3 Nov 1970 · D-2071** with nothing saved. **Choose another chart** → **Open chart D-1042**, then [check the match](../views/rules.md#rule-state-direct-links). Review the note, cancel and check again. [Save the contact note](../views/rules.md#rule-state-consequences). Expect one note on D-1042, none on D-2071 and no outgoing message. **See how the chart check prevents a mix-up** returns to the journey.

The records are fictional and the note disappears on restart or reload. This is interface practice, not clinical advice, a prescribed workflow or proof of safety or compliance. For identification principles, see ONC’s [2025 SAFER Guide: Patient Identification](https://healthit.gov/resources/2025-safer-guide-patient-identification/).

### Rail: are both seats booked?

Compare [Tokyo departures](../views/examples.html#color-contrast) with the chart. Why can **09:12** pass at 3.54:1? The large time needs **3:1**, but the smaller route label still needs **4.5:1**. Check the [focus outline](../views/evidence.md#evidence-wcag-1.4.11) separately.

Follow **Ticket review** to [My trips](../views/examples.html#screen-economy). Match the Tokyo → Kyoto departure on **14 May at 09:12** to Car 4, seats **8A and 8B**, not the return pair. Follow [the disconnect](../views/examples.html#journey): both seats are in the draft, but did the request leave the device? [Retry in Rail](../examples/rail.html?from=journey), reconnect, check both seats and complete the simulated payment. Do both tickets match the draft?

### Online shop: did the payment go through?

A shopper tried to pay for two mugs but got no reply. Can they check what happened without paying twice? The practitioner advice linked here suggests things to try, not standards.

**Match the decision.** As in [ThinkUI’s examples](https://thinkui.xyz/examples), reject weak matches: a receipt alone can’t show how retries work. For a real product, note the maker, source link, platform, state and what you actually tried. Link to study-only captures; check [permission and credit](https://thinkui.xyz/sources) per asset before reuse. DesignVerify’s comparisons are authored illustrations, not customer reports.

| View | Try it |
| --- | --- |
| [Rules](../views/rules.html) | Open [I pressed once and was charged twice](../views/rules.html#goal-deliberate-commit) and pick a rule to see its example. For [retries](../views/rules.html#rule-state-duplicate-submission), what distinguishes a retry from a new purchase? |
| Examples | At [first glance](../views/examples.html#shop-time-first-glance), ask a fresh viewer what the whole screen is for and where to start, without hints. Then compare the [two payment responses](../views/examples.html#shop-state-duplicate-submission) at reading size. What does each label promise? |
| Screens | Do Pay and Cancel keep their roles in the [compact checkout](../views/examples.html#shop-screen-variation)? On your page, try long labels just either side of each breakpoint. [Delay images](https://www.ui-skills.com/playbook/reserve-space-with-aspect-ratio), fonts and data. Does a target move under a finger as they arrive? |
| [Cases](../views/cases.html#shop-journey) | Apply [Taste Skill’s approach](https://github.com/Leonxlnx/taste-skill/blob/main/skills/taste-skill/SKILL.md) to [pickup checkout](../views/examples.html#shop-journey): keep the familiar order summary but emphasise payment status over the photo. Can shoppers recognise the order and explain what’s still uncertain? |
| Practice | In the [shop simulation](../examples/shop.html), cancel a store change. Can you see where keyboard focus lands and reopen the picker? Choose East Market. Press Enter twice on **Pay $48**, then **Retry same payment** → **Open Orders**. Check the branch and charge. Does paid mean ready? |

**Report the consequence.** Give a precise location ([Vercel’s `file:line`](https://github.com/vercel-labs/agent-skills/blob/main/skills/web-design-guidelines/references/command.md) when available). Following [UI Skills’ Improve UI](https://github.com/ibelick/skills/blob/main/skills/improve-ui/SKILL.md), trace symptoms to their source before grouping them by cause. Rank by [what’s at risk](#decide-what-to-change), then by how many tasks are affected. If no task or requirement warrants a change, stop. Say what you couldn’t check.

> **[Shop → Retry payment without buying twice → Avoid](../views/examples.html#shop-state-duplicate-submission)** (illustration). Two Enter presses, no reply, then retry: orders 482–484 cost $144 instead of $48. **Retest in a sandbox:** lose the reply after payment, restart and retry the same purchase. Expect the original receipt and one $48 charge in the payment records. **Buy again** can still start a new order.

### Find and compare examples

Every adopted rule has a primary example in at least one product, and most have one in each. These illustrate how to use the rules, not a requirement to apply every rule to your task. Check [when the rule applies](#read-a-rule-critically).

- **Search all rules** opens the reader's search, from Rules or from any example. Try a symptom such as `wrong button`, or `stockroom pick list`, or narrow by **Proportion** and **Hit the intended control and cancel a slip**. Each rule appears once, the best match first. British and American spellings both work. A rule ID button limits the search to that rule. **Show all** resets the search and filters.
- **Previous** and **Next** step through the examples, screens or journeys of the product you're reading, starting with [Medical EHR](../views/examples.html#ehr-type-qualified-names). One product can have several examples of a rule, like [mixed input](../views/examples.html#shop-state-target-size--mixed-input) and [an inline link](../views/examples.html#shop-state-target-size--inline-link).
- **Compare the same topic** using the product tabs under the rule’s name. Switching tab keeps the rule and moves **Previous** and **Next** to that product. From the keyboard, move between the tabs with the arrow keys and press Enter to open one. A product with no example of the rule has no tab. Compare how names work in [Rail](../views/examples.html#type-qualified-names), [Online shop](../views/examples.html#shop-type-qualified-names) and [Audio studio](../views/examples.html#studio-type-qualified-names).
- **Share the relevant example directly.** Send the appointments team to [the list filter](../views/examples.html#ehr-shape-icons--compact-toolbar) or the records team to [the chart comparison](../views/examples.html#ehr-screen-economy). Each product has eight screen topics and six journeys; [browse them by product](../views/cases.html).

Try a source or concept such as `Gestalt`, `Fitts`, `Nielsen` or `HEART`. [Principles](../views/principles.md) describe questions and diagnostics, not more requirements. With tab storage available, going back or reloading restores your place on the page, the open details, the filters and a matching query. The search reopens only if it was open. Searches with no matches aren't restored.

**Try motion.** With JavaScript on, expand the [appointment summary](../views/examples.html#ehr-time-motion) with **Details** and activate it again mid-transition. Does the latest action take effect immediately? Compare focus and state with **Skip animation**. Try Space or Enter on the [ticket](../views/examples.html#time-motion), [shopping bag](../views/examples.html#shop-time-motion) and [pitch guide](../views/examples.html#studio-time-motion). Consider [purpose and frequency](https://github.com/emilkowalski/skills/blob/main/skills/emil-design-eng/SKILL.md) as Emil Kowalski suggests: does the movement still help on repeated use? Reduced motion and forced colours also skip transitions. On [screens](../views/examples.html#studio-screen-restraint), **Replay cues** shows competing motion when settings allow. Direct links and stills work without JavaScript.

**More practice.** [Resume a mix](../examples/studio.html) or [see four faults marked in a field mapping](../examples/counterexample.html), then [connect the right amount](../examples/trial-x.html#practice). These JavaScript simulations make no real bookings or charges. Launch a task from an example to use **Back to the example**.

### Audit a page in your browser

[Audit a design](../audit.html) is a quick check of a web address or a page. It tests part of a few rules and gives no verdict. [The full audit](#verify-with-evidence) runs on your computer.

1. Choose what to check:
   - **Web address**, for a public page. The address goes to an outside checking service, which opens it in Chrome and returns a [Lighthouse](https://developer.chrome.com/docs/lighthouse/overview) report. Never send a private or one-time link.
   - **Page HTML**, for a page that is private, local or behind a sign-in. Paste it with its CSS inline, open a file or try the page with faults. Linked files aren't fetched. Nothing is uploaded or saved, so a reload loses your page. The browser asks first if you typed or pasted it.
2. Press the check button. Equal problems share one row, with what was found, any limit and a link to the rule. Select a row to highlight the element. Use **De-style** to strip visual polish while inspecting structure, review any advisory root-cause hypotheses, and use **Download JSON** or **Download SARIF** to export the report.
3. Read what wasn't measured as well as what failed. It doesn't check [claimed looks](#check-a-claimed-look). The full audit does.

Lighthouse opens the page on a phone-sized screen and tests part of some rules. A check it passes isn't shown, because passing it doesn't verify the rule. Its report isn't evidence for [`designverify audit`](#verify-with-evidence) either. The report stays in its tab, so that a reload doesn't cost another check. The part of the address after the `?` isn't shown with it or kept.

To share an address, link to `audit.html?address=https://example.com/`. That fills in the box. Nothing is sent until someone presses the button.

To make a corrected copy of a page, use [`decompose` and `compose`](measurements.md#adapt-a-reference) on your computer.

### Read a rule critically

Expand **Fix, reasons and sources** in an example or read the [rule book](../views/rules.md). To look up one adopted rule without describing a product, run `uv run designverify explain color-contrast`. Add `--json` to get the same record with its ID, level, direct sources and any linked model and theorem names. If you don't know the ID, try a word such as `contrast` for close matches or run `uv run designverify rules` for the full list.

| Question | How to read the answer |
| --- | --- |
| **Requirement** — what should hold? | `must` is required, `should` recommended within scope. Neither rates the evidence. |
| **Rationale** — what could go wrong? | Identify the decision or failure the rule addresses. A good reason to investigate isn't a measurement. |
| **Applicability** — when does it matter? | Check the design scope, then the rule's own conditions and exceptions. Examples use the default desktop profile, not your product settings. |
| **Verification** — how could we tell? | Follow the [check method](../views/rules.md#check-user-test) and measurement plan. Keep units, eligible population and denominator. A plan isn't a result. |
| **Evidence** — what supports it? | A study reports observations, a derivation follows from assumptions, a standard specifies requirements in scope and a heuristic suggests what to try. Inspect [source limits](../views/evidence.md). A source cited only by a check or [diagnostic](../views/examples.html#principle-predictability) doesn't establish the rule. |
| **Remedy** — what change could we test? | Try the suggested tactic or an alternative. Recheck the original failure and nearby tasks under the same conditions. |

**Local choice** marks an extension beyond the support. A **House rule** is local policy: the [sans and monospace pairing](../views/rules.md#rule-type-families) is a `should` for utility styling, not a scientific finding or external mandate. **Unverified** flags an unresolved source; absence of a flag isn't independent verification.

For example, [Kubovy et al.](https://pubmed.ncbi.nlm.nih.gov/9520318/) studied relative distances in dot patterns. [Palmer](https://pubmed.ncbi.nlm.nih.gov/1516361/) showed how a shared region can change grouping. Neither establishes the [1.5× minimum outer gap to maximum inner padding ratio](../views/rules.md#rule-space-proximity-ratio). That's a local choice about spacing tokens. The **nearer peer share** is a separate geometric heuristic. Try the [grouping example](../views/examples.html#space-common-region), then count wrong label-to-control matches after reflow.

## Verify with evidence

`check` measures one page. `audit` goes further: it lists every rule that applies to your [brief](#describe-your-context) and gives each one a status. A rule stays **unverified** until someone other than the maker records what they saw.

By hand, expect to test about seventy rules for one page. It takes three commands, and each one ends with the next. Run these from the [current DesignVerify checkout](../README.md#use-the-command-line). From your own project, replace `uv run designverify` with `uv run --project /path/to/DesignVerify designverify`.

```sh
uv run designverify audit refill.html
uv run designverify audit refill.html --for brief.yaml --start evidence.yaml
uv run designverify audit refill.html --for brief.yaml --evidence evidence.yaml
```

1. **Measure the page.** This shows what is wrong and writes a blank `brief.yaml`, with the choices or the question beside each field. Fix what you can now, because evidence counts only for the exact page it was recorded on. Then fill in the brief. A later yes to a feature, `style` or `look` keeps your evidence and adds rules: start a second file and fill in only those.
2. **Start the evidence.** This writes a blank record for each required rule, with what it takes to pass and how to test it. Someone who didn't make the design fills it in, or their coding agent. Records are ordered by kind of harm, so begin with what could do most harm on your page. Recommended rules don't change the verdict, so they are left out. Add `--recommended` for a record of each. Add `--blind` when starting an independent recheck so prior answers are hidden from the verifier, and `--compact` for a leaner template. Give it your earlier files with `--evidence` to put failures first; without `--blind`, it shows each old answer above its record. An old pass doesn't count until someone checks it again. Use `--validate-evidence` to check evidence structure and validity without a full verdict, or `uv run designverify evidence record` to record an observation.
3. **Get the verdict.** This measures the page and reads the evidence. Repeat `--evidence` for every file, old ones included. Use `--pixels` to sample gradients, `--live` to load images and run scripts on a trusted build, and `--steps STEPS.yaml` with `--live` for authorized interactions. Keep the same settings when repeating the audit. A change to the measurement profile requires fresh evidence.

**Does the page use files from above its own folder,** such as `../site.css`, or links that start with `/`? Add the site's folder: `audit views/cases.html --root .`. That covers what the page uses in there, and names files from there. The first command suggests the folder, and each command after it keeps it. Evidence recorded with `--root` can cover other files than evidence without it, so one never counts for the other.

**Do scripts build or change the page?** Audit the HTML file that the browser gets, such as `dist/index.html`, not a saved copy. The evidence then covers that file, its styles and its scripts, and expires when one of them changes. By default `audit` and `check` don't run scripts. Test the running page separately. For [live checks](measurements.md#inspect-one-page) on public HTTPS or localhost, automatic active probes are disabled; authorize each scripted step explicitly. Use sandboxed local HTML files for exploratory clicks. Alternatively, save each rendered state beside the original and run `check` on each copy. Record what you find in the evidence for the original.

Audit a saved copy only if there is no such file, for example because a server builds the page. That evidence doesn't expire when the app changes, so save the page again and start new evidence for each release.

Leave `result` blank for an unfinished test or behaviour that isn't connected yet.

| Verdict | Exit | Meaning |
| --- | --- | --- |
| `failed` | 1 | `check` measured a failure for a `must`, or someone recorded one that still stands. |
| `unverified` | 2 | A `must` has no evidence that counts, a question about the brief is still open, or a `must` outside the brief has a failure. Bad input and `--start` also exit 2. |
| `verified` | 0 | Every `must` has evidence that counts, and every question is answered. |

Rules marked `should` are counted but don't change the verdict.

The report also names who made and checked the page, what `check` measured, what the brief switched on without asking, how many rules it switched off in each scope, each accepted `absent` answer and each observation left without a result. “Not measured” means `check` had nothing to go on for that rule.

### Try it on a refill desk

A clinic page lists refill requests. Two rows read “J. Alvarez”, and every row has buttons marked **Approve** and **✕**. The team made it, so another person checks it:

```yaml
made_by: refill team
checked_by: ana
absent:
  graph: "The page is one list and one note field; no items are joined by lines."
records:
  - rule: state-stable-nouns
    result: fail
    where: ".row span:first-child"
    observed: "Two rows read “J. Alvarez” with no birth date or record number."
    method: "Compared the names in all three rows"
  - rule: time-flashing
    result: not-applicable
    where: "page"
    observed: "The file has no script, video, animated image or CSS animation, so nothing can flash."
    method: "Read the whole source"
```

Keep the `version` and the quotes that `--start` wrote. The start of the result, shortened:

```text
Verdict: failed
...
Failed
  color-contrast [MUST]: Keep text readable against its background
    Measured 3.25:1; expected at least 4.5:1. At b “Refill desk”, a “Queue”, a “Patients” and 12 more
  ...
  state-stable-nouns [MUST]: Keep names consistent, and tell same-named items apart
    Recorded by ana in evidence.yaml, at .row span:first-child: Two rows read “J. Alvarez” with no birth date or record number.
```

Whoever fixes these becomes a maker. Add their name to `made_by`, and have someone else start a new file for the fixed page.

**A pass or `not-applicable` doesn't count when:**

- the page or a covered file, the brief (apart from `features`, `style` and `look`) or the rulebook has changed since `--start`
- `made_by` or `checked_by` is blank or “unknown”, or the checker is named as a maker in any of the files
- `where`, `observed` or `method` is blank
- `observed` has nothing beyond numbers, the rule's own words and text copied from the rulebook, contains only polish/aesthetic adjectives (`_polish_only` — such as “clean”, “modern”, “simple”, “minimal”, “professional”, “checked”, “verified”, “passed”, or “safe”), or what is left is the same as for another rule. Add what you saw, such as the element or its text.
- it is a pass on a rule whose method is a user test, and `people` is missing
- it says `not-applicable`, but `check` found something to review or couldn't measure it

The same goes for `absent` answers (including the `_polish_only` rejection). A finding from `check`, or a recorded pass or failure, for one of that feature's rules reopens the question.

**A failure stands**, whoever records it. On the current version, no pass overrides it. After the page or the rulebook changes, it stands until someone who isn't a maker records a pass or `not-applicable` that counts. The report then lists it under “Fixed since”, so keep giving it your old files.

### Check a claimed look

**“Minimal” is a claim, not a label.** Test it like any other. If the design fails, change it or drop the word: the page may still be good. No look excuses a failure of a general rule.

`uv run designverify look` lists the looks. `uv run designverify look minimal` prints one audit: the test of the claim, any rules only that look needs and the general rules to check first. Claim it in your brief, under `context`:

```yaml
  look: [minimal]
```

`theme: dark` and `density: high` claim dark and dense by themselves, so don't list those. `rules --for` then starts with the look's audit. Leave out `--level must`: most claims are tested by a `should`. `audit --start` writes a blank record for the claim's test and for each rule only that look needs, whatever their level, in a group headed by the look's name. The report then says whether each claim is verified, failed or unverified. A failed `should` is listed but doesn't change the verdict. Glass and soft are different: their test is a `must`, because it finds text or controls that people can't see.

`audit` measures part of each claim and lists what breaks it. If your page measures as glass, monochrome, dark or soft and the brief doesn't say so, it asks. Claim the look, or say why not under `absent`. Two claims stay open: only people can say whether a page is minimal, and a grid can't be tested without its declared columns. [How looks are measured](measurements.md#read-the-looks).

**Example: is this page minimal?** A clinic's appointment page has a date, a photo and **Confirm**. Someone who hasn't seen it lists what patients need there: the date, what to bring, how to change the time and whom to call.

```yaml
  - rule: space-minimal-account
    result: fail
    where: "main"
    observed: "Nothing says what to bring, how to change the time or whom to call. The photo meets no listed need."
    method: "Two people matched each element to a list written before seeing the page"
```

It looks sparse, but three needs are missing and the photo is spare. Add the facts. Then hide each element in turn and leave out any that no need misses.

**Styles without an audit of their own.** General rules cover their usual faults.

- **Brutalist, editorial:** their traits are common on other pages, so no test we tried tells them apart.
- **Skeuomorphic:** a browser sees shadows and pictures, not what they imitate.
- **Maximalist:** we found no agreed definition to test.
- **High contrast, gradient-heavy, duotone:** a property of text, a check that one gradient needs too, and an effect on one image.

### Run it in CI

Pin the DesignVerify checkout used for the audit, for example as a Git submodule at `tools/DesignVerify` in your project. Then use that same revision in CI:

```yaml
- uses: actions/checkout@v4
  with:
    submodules: true
- uses: astral-sh/setup-uv@v6
- run: uv run --project tools/DesignVerify designverify audit page.html --for brief.yaml --evidence evidence.yaml
```

The runner needs Google Chrome. The version covers exact bytes, so check out the same line endings that you audited.

### What you still have to trust

- **The tools:** Chrome's rendering, the checker's code and Lean's.
- **The rules:** the cited sources and the limits we chose ourselves.
- **The brief:** that it describes the real product.
- **The people and agents:** that they recorded what they really saw, for the version they name, and that you were given every evidence file. Names are declared, not authenticated.
- **What isn't covered:** the audit reads only files in the page's own folder and below, or in the folder that `--root` names, up to 16 MiB each and 64 MiB together. It never opens or follows links, junctions, shares or paths outside that folder. It lists these, and remote and missing files, when the page loads them. With `--root`, it also lists other pages that are only named in a script or in text, because those are usually links. To suggest a `--root`, the first command looks for those names in the folders above the page, but opens nothing there. It can't see addresses that a script hides or builds as it runs, so changing such a file doesn't expire your evidence.
- **What `check` saw:** by default it measures a static page, without its scripts, at the sizes and themes in its `Scope:` line, not those in your brief. It stops partway down a very long page, and stays on the first screen of a page that can't scroll as a whole. Media queries and closed shadow roots can show Chrome something visitors don't see. The audit names scripts, `noscript`, `<base>`, redirects and similar features that can do the same, but can't tell whether they matter.
- **The wording:** the audit catches blank and copied observations, not invented ones. Other rules may need people too, even where it doesn't ask for `people`.

DesignVerify checks that evidence is complete, current and not from the maker. It can't check that it is true. For authenticated roles, pinned captures and an independent repeat, use the [release workflow](release.md#verify-a-release).

## Get a design brief

**For the rules alone**, save [your context](#describe-your-context) as `brief.yaml` and list what it requires:

```sh
uv run designverify rules --for brief.yaml
uv run designverify rules --for brief.yaml --level must --json
```

The list gives each active rule's ID, level, scope and title, and says whether `check` measures any of it. It then asks about every feature the brief leaves undecided. Add each yes to `features`. Record each no under `absent` in the [evidence file](#verify-with-evidence), with how you know. JSON includes each requirement and test in full, ready to give a designer or [another design skill](../skills/designverify/workflows/constrain-and-compare.md#constrain-a-new-design) before work starts. A `must` beats a style preference; report any conflict. Use the same brief to [compare prototypes](measurements.md#compare-prototypes).

**For starting values and trade-offs**, use `uv run designverify brief brief.yaml` or the [brief script](../tools/design.py) with the same file. The script's `--explain` option shows whether the rule is active **for this context**. Unlike `check`, it doesn't open a page. Run these source scripts from the repository root with [uv](https://docs.astral.sh/uv/); ordinary briefs don't require a build, Chrome or Lean.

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

Here `basis` describes support for a rule, not the outcome of a test. A brief can be usable even when individual layout measurements fall short. Read the findings as well as the exit status.

Combine a mode with `--profile NAME`, `--layout FILE.json` or `--verify` as needed. `--verify` requires [Lean](#what-lean-proves) and checks target minima, an optional row cap and selected [layout calculations](#read-layout-diagnostics).

| `design.py` exit | Next step |
| --- | --- |
| `0` guidance | Review the advice. Address layout findings, pending REVIEW and any active `should` warnings. |
| `1` blocked | Change the arrangement: it cannot meet a constraint. |
| `2` unusable or input error | Correct invalid input, an active `must` with FAIL or UNKNOWN, or missing or invalid data needed for recommendations (such as body size or weight) at **any** level. A missing compiler or failed verification with `--verify` also exits 2. |

## Describe your context

`uv run designverify audit page.html` writes a blank `brief.yaml` that asks for all of this. To write one yourself, save these six required fields under the sole top-level key `context`. Run `uv run tools/design.py brief.yaml`.

```yaml
context:
  platform: desktop         # desktop or mobile: the main one; test other widths too
  product: node-editor      # node-editor, form, reader or dashboard
  density: high             # high or regular
  input: [mouse, keyboard]  # list supported inputs once: mouse, keyboard, touch, pen
  audience: professional    # professional, general or beginner
  theme: dark               # dark or light
  # style: utility          # for a dense working tool, otherwise editorial
  # look: [minimal]         # only the looks it claims
```

`input` must be nonempty. Don't infer it from platform or viewport size. Add optional fields **inside** `context`. One that is left blank counts as left out:

- `task`: choose from the table. The first task in each row is the default. `find` also implies `search`.
- `goal`: nonblank text for people. Prose doesn't activate rules.
- `features`: list confirmed features once, e.g. `[editing, offline]`. `designverify rules --for brief.yaml` names and explains the ones still undecided. Among them: amounts where a slip could do serious harm, alerts, selling, advice or replies made by a machine, and more than one language.
- `style`: `utility` for a dense working tool, otherwise `editorial`. Omit it if undecided. Only `utility` switches rules on: house conventions such as type pairing and restrained accents. Compare `--explain type-families` across these choices. [Contrast](../views/examples.html#ehr-color-contrast) still applies.
- `look`: the looks this design [claims](#check-a-claimed-look), e.g. `[minimal]`. Omit it if you claim none.
- `row_limit_px`: a positive finite maximum height in CSS px for a **single interactive row that cannot grow**, not a density preference.

| Product | Tasks, default first | Implied features |
| --- | --- | --- |
| `node-editor` | `connect`, `trace`, `find` | `graph`, `editing` (not `drag`) |
| `form` | `submit` | `forms`, `editing` |
| `reader` | `read`, `find` | `reading` |
| `dashboard` | `compare`, `find` | `data` |

Declare capabilities independently. The [read-only dashboard](../examples/dashboard.yaml) adds `features: [graph]` without enabling editing or dragging. Follow the supplier IDs through the collapsed groups: Cedar reaches Mill, but the two disconnected West warehouses don't create a route to Depot. Check the same relationships in a keyboard-accessible text view.

**Universal** means shared across briefs, not a law of perception. **Active** rules still have their own conditions. **Conditional** means a feature or style is unconfirmed; **outside** means a known mismatch. None is a waiver. Touch-only briefs still need keyboard access; keyboard-only briefs have no pointer-size recommendation.

For instance, compare `--explain space-soft-keyboard` on the form and editor. Where text entry supports an on-screen keyboard, including on a [convertible](https://learn.microsoft.com/en-us/windows/apps/develop/input/respond-to-the-presence-of-the-touch-keyboard), edit the last field with the real keyboard open. Can you see the caret, scroll to its message and use the correction without dismissing the keyboard? Check the edit survives opening, supported rotation and closing. This is distinct from [WCAG 2.2 AA 2.4.11](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html), which addresses author-created content entirely hiding a component as it receives keyboard focus.

## Choose a profile

Context describes the task. A profile supplies the design values and physical assumptions. When a requirement mentions “the profile”, read it as your project's own type, spacing and colour scales. The [default](../profiles/default.yaml) is a **desktop reference**, not mobile validation. Its desk has a 55 cm viewing distance and 96 CSS px per inch. If nobody knows yours, the [text size rules](../views/rules.md#rule-type-body-size) work out a desktop page at both 60 and 71 cm. Where the two disagree, or for any other device, text size stays unverified. For the dense editor it suggests 14 CSS px body text, 12 px inner padding and 24 px between groups. High density takes the lower spacing bounds; regular takes the upper. CSS px aren't native pt or dp. Check actual displays, fonts, distance and user scaling.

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

First rule out infeasible designs. Then use the local priority order: safety and correctness → accessibility and legibility → task effectiveness → comprehension and hierarchy → consistency and efficiency → aesthetic expression. This is policy, not a solver. A remedy is one possible tactic.

In JSON `guidance`, `preferences` are starting choices, `undetermined` lists unranked options to try and `conflicts` explains blocked arrangements. Counterexamples illustrate mistakes, not competing rules. In [Rail](../views/examples.html#journey), editing two seats together may save time; editing individually may make it clearer which seat stays put. Compare unintended changes and time to a correct booking. Neither design may report a failed booking as confirmed.

### Can a compact row still work?

For either hit-area axis, take the maximum of 24 CSS px and `targets.pointer_min`. With touch, even touch alone, include 44 CSS px and `targets.touch_min` in that maximum. A 52 px pointer minimum still wins over 44 px touch. The [page diagnostic](measurements.md#inspect-one-page) uses the default profile and flags small boxes for review. Measure actual hit areas, not icons.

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

- **Space versus discoverability.** Start with [visible button text](../views/examples.html#ehr-shape-icons). For a low-risk appointment filter on a [compact desktop toolbar](../views/examples.html#ehr-shape-icons--compact-toolbar), try an icon with a help panel instead. In a working interface, check that the accessible name **Show completed** is present even with the panel closed. Hover, then separately Tab to the button: the same words should appear without activation. Move the pointer into the panel; it should stay open. Escape should dismiss it without changing focus or the filter. Keep visible text for touch, mixed input, devices without hover and high-stakes actions such as saving the note.

- **Type matching versus legibility.** At 14 px sans with 0.5 em x-height, matching a 0.625 em mono face gives [11.2 px](https://www.w3.org/TR/css-fonts-3/#font-size-adjust-prop), below a 14 px role minimum. Keep eligible slots and stroke minima. At a shared 14 px slot mono minus sans is +1.75 CSS px of x-height. The utility graph brief reports that difference at each distinct first detail slot, not a new token. Compare representative fictional identifiers, fallbacks and reading errors.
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

**Use `measure.py`** to compare [principle diagnostics](../views/principles.md), not target size. Grades describe the measure, not the screen. Each share uses its own eligible count; don't average them. Match tasks, conditions and denominators. `n/a` means insufficient observations, not zero; a dash means no standalone target.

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
| [Competing routes](../views/examples.html#ehr-state-primary-actions--competing-routes) | If more than five main choices compete on one screen, [review them](../views/rules.md#rule-state-primary-actions). [WAI’s supplemental guidance](../views/evidence.md#evidence-w3c-content-load) suggests five or fewer, not a WCAG requirement or a limit on visual elements. Flag even two routes if people can't tell what each changes. |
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

[DesignVerify.lean](../DesignVerify.lean) uses only the libraries that come with Lean. A theorem says what follows **if its assumptions hold**. It doesn't say a screen meets them. Universal design scope isn't an axiom.

1. Find the [rule](../views/rules.md), level and measurement plan. Check its scope in [decisions](../graph/decisions.yaml). Trace the [source claim and limits](../graph/evidence.yaml), [shared limits](../tools/policy.py) and [profile inputs](../profiles/). Flagged sources don't support the rule.
2. **Look for a specific claim, not a proof badge.** Some rules have no mathematical model. For example, [choosing a face](../views/rules.md#rule-type-face) calls for comparing readers' errors on real labels. Counting the responses correctly wouldn't tell you which face is easier to read.
3. Follow **Model conclusion** to the principal theorem or theorems. In [strict builds](authoring.md#check-the-model-and-catalogue), **Supporting lemmas** shows which other public results each proof uses, directly or indirectly. An ordinary build links the conclusions without running Lean. Missing dependency information there doesn't mean a proof uses no other results.
4. For [supported typed observations](measurements.md#check-typed-observations), agree on samples **before** collection. `uv run tools/formal.py PLAN.json OBSERVED.json` compares those records with the plan, not the whole rule. Measured studies of transcription or action predictions use a separate [trial protocol](measurements.md#trials).

**Example: [time limits](../views/rules.md#rule-time-limits), Extend option only.** Compare `uv run designverify explain time-limits` with the [recorded intervals](measurements.md#fixed-limits).

| What to read | What it means here |
| --- | --- |
| Model conclusion | `sample_range_exact` says the range check passes exactly when the sample is nonempty, the bounds are ordered and every value lies between them, endpoints included. It doesn't choose 20 seconds or ten attempts. |
| Assumptions | The rows describe successive opportunities for the same action. Each interval records continuous availability after the warning. |
| Computed | Python checks the intervals and requires each of the first ten opportunities to succeed with at least 20 usable seconds. Ten successes at 20 seconds pass; one at 19 seconds fails even if an eleventh succeeds. Lean can check the resulting concrete case, not the Python code in general. |
| Still to observe | Can people perceive the warning and use a simple action? Does the server actually extend the limit near the cutoff? Check advance controls and exemptions separately. |

**Example: ordinary text.** The `visible-contrast` decision gives [`color-contrast`](../views/rules.md#rule-color-contrast) universal scope. [WCAG 1.4.3](https://www.w3.org/TR/WCAG22/#contrast-minimum) defines the AA minimum and exceptions; `{text_ratio}` supplies 4.5. For **each** normalised background luminance, opaque black or white meets 4.5:1. The choice can change. For **fixed** black across `[0.2, 1]`, the worst ratio is `(0.2 + 0.05) / 0.05 = 5`. Neither the interval proof nor bounds on alpha blending establish sRGB conversion, sampling or readability. Measure actual composited pairs and report the worst unrounded ratio by class and state.

Other limits matter in practice:

- **Constraints.** Compatible bounds yield a feasible value. Meeting stronger bounds implies meeting weaker ones. Neither establishes that the [whole layout fits](#can-a-compact-row-still-work) or that one design satisfies all rules at once.
- **Layout and type.** Box containment, overlap, grid relations, reflow order and line capacity depend on supplied geometry and font metrics. A centroid with nonnegative weights and positive total lies within the coordinate range; zero total gives no centre. This says nothing about perceived balance.
- **Interaction.** Focus recovery needs stable IDs and an available fallback. Atomic handling of an effect and saved result for a durable intent key can establish at most one commit, not delivery. Fieldwise undo can't detect a change later reversed or a restored start date that invalidates an end date. [Concurrent undo](measurements.md#concurrent-undo) needs approved conflict units and write histories, not snapshots alone.
- **Information.** Filtering preserves retained IDs and order. A directed path proves reachability; a set containing the source, excluding the target and closed under outgoing edges proves the opposite.
- **Completeness.** For a [group move](release.md#workflow-evidence), correct displacements aren't enough. Lean checks a nonempty selection and exactly one row per expected ID, including every moved member. Python supplies the pre-move inventory minus ancestors allowed to refit and checks containment separately. If the original snapshot omits an unrelated node, matching the inventory can't reveal it.

Install [Lean](https://lean-lang.org/install/) with the [pinned toolchain](../lean-toolchain) on `PATH`. [Build commands](authoring.md#build-and-check) distinguish the standalone model from the linked checks. Strict builds, `design.py --verify` and `formal.py` check the model, linked theorems, catalogue and finite Python agreement cases for the selected profile. These cases neither prove Python correct on all inputs nor exercise the application.

**Optional release verification** adds [approval, coverage and evidence checks](release.md#verify-a-release). The risk inventory must include a high-risk case. Unlike routine diagnostics, this workflow requires independent repeats for all high-risk cases and any additional cases selected in the plan. Every applicable `must` needs a pass; only a demonstrated `should` failure can receive an approved exception. A coverage proof can't supply a missing observation.

The [axiom audit](https://lean-lang.org/doc/reference/4.32.0/Axioms/) permits only `propext`, `Classical.choice` and `Quot.sound`, not `sorry` or design postulates. Generated checks are named for dependency auditing; they aren't new design theorems. Independently review the compiler, verifier and statements. Challenge a guarantee by changing a fact that should reverse it: a reduced-motion update must preserve focus as well as content. Omitting focus from the plan isn't a successful observation.

## Run a blind study

These are two different studies, not reports of human results. Keep private records outside the repository. Get consent for anonymous responses and timing, allow withdrawal and agree on stopping and missing-data rules in advance. Show participants only their assigned materials, **not this guide or the answer keys**.

### Try the guide on unfamiliar design problems

This pilot tests designers' decisions, not whether users can operate an interface. The [case sheet](../examples/review.html) collects nothing.

1. Agree on the rubric below, group size, time limit and completion criteria before recruiting. Run `uv run tools/review.py plan STUDY --per-group 6`, replacing `STUDY` with a new private directory under an existing parent. Use a positive multiple of six per group for balanced case orders.
2. Recruit designers unfamiliar with the cases. Enrol them in shuffled row order from private `key.csv` (`code,group,order`), one code each. Keep assignments fixed: `guide` receives the [example reader](../views/examples.html); `no-guide` does not. Don't reassign withdrawals.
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

For separate practice only, open [X in practice mode](../examples/trial-x.html#practice) and use **Swap amount rows** to check that the connection follows the endpoints. Connect two fields and undo while the new link is highlighted. Repeat with reduced motion: only the original link should remain. Trace the cue with `uv run tools/design.py examples/editor.yaml --explain time-choreography`.

</details>

## Diagnose, UI logic trees, and self-verification

Beyond static checks and manual evidence ledgers, the CLI and MCP server support these workflows:

- **Formal diagnosis (`diagnose`):** combines deductive verdict/conflict/caveat/prerequisite checks, inductive cluster-aware pessimistic bounds, abductive Kraft-valid MDL root-cause hypotheses with VoI tests, and advisory analogical probes. Add `--intents FILE` to evaluate declared user journeys, or `--live --explore --max-states N` for bounded exploration on sandboxed local HTML files.
- **Explored states:** changing or clearing a nonempty URL fragment counts as a route change. A bare `#` and click focus alone don't create a state. If replay doesn't return to the recorded starting state, that branch stays unexpanded. Use [named steps](measurements.md#inspect-one-page) for visual measurements.
- **[Recheck a fix](measurements.md#recheck-a-fix) (`verify-fix PAGE --before-page OLD.html`):** compare measurements and screenshots across the same states and colour schemes. Automated success requires no regression and doesn't replace independent verification. A saved report (`--before PREV.json`) lacks the images and is diagnostic only.
- **Framework-agnostic UI models (`ui`) and ontology exports (`ontology`):** inspect extracted DOM/AX trees and dynamic `aria-live` announcements, ingest non-web trees (`--from FILE --adapter auto|flutter|android-xml|swiftui|figma`), or export the rulebook and Target-UI ontologies via `--format json|umlxx-ir|umlxx-overlay|jsonld|turtle|clif|ontopsy-ir|ontopsy-dsl|on2|dot|mermaid`. See the [standalone exports](research_strategy.md#stage-4--machine-checked-verification--open-ir-exports).
- **Calibration and self-verification (`benchmark`, `self-verify`):** `benchmark` scores sensitivity, specificity, and Youden's J across synthetic and realistic clean/flawed slices (Gate #4). `self-verify --with-benchmark` runs all five closed-loop checks on DesignVerify itself (formal ontology, public surfaces, live exploration, deterministic repair convergence, and the calibration benchmark) while preserving the A1.1/A7.3 boundary that human comprehension and `REVIEW` items remain human-gated.

### Use an ON2 snapshot

Download [ontology.on2](../views/ontology.on2) or run `uv run designverify ontology --format on2 --output ontology.on2`. The native ON2 v1 archive has two typed entries:

- `ontology` preserves the exact [Ontopsy IR JSON](../views/ontology.ontopsy.json), including the final newline.
- `graph` depends on `ontology` and binds to its semantic digest. Its `graph_id` is `designverify.rulebook`. It contains the rulebook's assertions, not inferred closure or measured product outcomes.

Rule nodes keep their IDs, such as `color-contrast`. Other nodes use `<Kind>:<raw ID>`, such as `EvidenceSource:wcag-1.4.3`. Follow `cited_by` to the source; the edge and source link to the same native evidence record for the citation. `entails_prerequisite` points **from prerequisite to dependent**, e.g. `state-keyboard` → `state-focus-visible`, with the reason in `attrs.reason`. A mechanism's `manifests_as` edge gives its `attrs.role`: `primary`, `necessary` (a required primary) or `secondary`.

Binary stdout requires redirection. In a terminal, use `--output` or `--json`. Both `--json` and MCP `query_ontology` with `format: "on2"` return `format: "on2"`, `encoding: "base64"`, archive `data`, logical root `sha256` and `certified: false`. MCP writes no file.

To inspect a snapshot, install `ontopsy-on2` separately. Set `OLD_ROOT` to the **logical** SHA-256 from an independently trusted source, such as `sha256` in the [lock](../graph/ontology.on2.json) at the reviewed revision. Don't take it from the download or use the file hash. Give each `get` a new output path. Inspect the graph separately: `--diff` compares the ontology IR, not the graph or archive.

```sh
ontopsy-on2 check old.on2 --expect "$OLD_ROOT" &&
ontopsy-on2 get --expect "$OLD_ROOT" old.on2 graph old-graph.json &&
ontopsy-on2 get --expect "$OLD_ROOT" old.on2 ontology old.json &&
uv run designverify ontology --diff old.json
```

`check` verifies archive integrity, including both semantic digests. It doesn't certify a design or establish that the recorded facts are complete.
