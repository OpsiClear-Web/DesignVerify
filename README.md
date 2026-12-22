# DesignVerify

DesignVerify helps you turn a concern like “that label looks faint” into a check another person can repeat. Start with what someone needs to do, find the rule that applies, then change the design and repeat the check. A result can expose an error. It can’t tell you which design is best or certify the whole interface.

**[Start with the introduction](https://opsiclear-web.github.io/DesignVerify/)** · [Read the rules as text](views/rules.md) · [Look up a source](views/evidence.md)

## A worked example: which chart?

Two fictional patients share the name Mira Bell. You left a voicemail about an appointment. Can you read the record number **D-1042** and save the note to the right chart?

```mermaid
flowchart LR
    Home --> Rules --> Examples --> Screens --> Journeys --> Demos
    Examples -->|How to verify| Source
    Source -->|Back| Examples
    Demos -->|Back to lesson| Journeys
```

1. [Darken the record number](https://opsiclear-web.github.io/DesignVerify/#sample) on opaque white. The [contrast rule](https://opsiclear-web.github.io/DesignVerify/views/examples.html#ehr-color-contrast) requires **4.5:1** for this [ordinary text](views/evidence.md#evidence-wcag-1.4.3). `#999999` gives **2.85:1**; even `#777777` at **4.48:1** falls short. Never round up. `#555555` gives **7.46:1**. [Repeat the measurement](docs/measurements.md#inspect-one-page).
2. Follow **Read the contrast rule** to its [Medical EHR example](https://opsiclear-web.github.io/DesignVerify/views/examples.html#ehr-color-contrast). Compare **Do** and **Avoid**, then open **How to verify** for the test, remedy and WCAG source. Return and [compare the two charts](https://opsiclear-web.github.io/DesignVerify/views/examples.html#ehr-screen-economy). A readable number can still belong to the wrong person.
3. [Follow the mismatch](https://opsiclear-web.github.io/DesignVerify/views/examples.html#ehr-journey), then [try the demo](https://opsiclear-web.github.io/DesignVerify/examples/ehr.html?from=ehr-journey). Check the birth date and record number. Did **D-1042** get exactly one contact note and **D-2071** none? **Back to lesson** returns to the journey.

This is [interface practice](docs/guide.md#medical-ehr-which-chart), not clinical advice or a compliance assessment.

## Explore the guide

**Have a problem in mind?** In [Rules](https://opsiclear-web.github.io/DesignVerify/views/rules.html), open a goal and pick a rule to see it done right and wrong. For example, if checkout loses a payment reply, [find the retry rule](https://opsiclear-web.github.io/DesignVerify/views/rules.html#rule-state-duplicate-submission). Can the shopper tell whether one purchase incurred one charge?

[Examples](https://opsiclear-web.github.io/DesignVerify/views/examples.html) starts with **Medical EHR**; switch product beside any example. Jump to [Screens](https://opsiclear-web.github.io/DesignVerify/views/screens.html) for a full page, [Journeys](https://opsiclear-web.github.io/DesignVerify/views/journeys.html) for decisions across steps or [Demos](https://opsiclear-web.github.io/DesignVerify/demos.html) to practise. Interactive tasks need JavaScript; the reading pages work without it.

**Try another task.** [Review two seats in Rail](docs/guide.md#rail-are-both-seats-booked), [check a missing payment reply in Online shop](https://opsiclear-web.github.io/DesignVerify/examples/shop.html), [resume a mix in Audio studio](https://opsiclear-web.github.io/DesignVerify/examples/studio.html) or [repair a field mapping](https://opsiclear-web.github.io/DesignVerify/examples/counterexample.html).

**[Rebuild a design](https://opsiclear-web.github.io/DesignVerify/examples/rebuild.html)** in your browser. Take apart a sample or your own static HTML, add new words and links, then compare the measurements before and after. No installation needed.

**Want a starting design?** In [Design style](https://opsiclear-web.github.io/DesignVerify/examples/style.html), choose a task priority for a suggestion or pick a direction yourself. [Try fresh text, export CSS or HTML and check the page](docs/guide.md#try-a-style-on-a-real-task). Explore effects in the [English–Chinese visual glossary](https://opsiclear-web.github.io/DesignVerify/examples/language.html) or [write a preference brief](https://opsiclear-web.github.io/DesignVerify/examples/preferences.html). These choices don’t change the checks. You can inspect any supported page without choosing a style.

For offline use, clone the repository and open `index.html`. No build or server is needed.

```sh
git clone https://github.com/OpsiClear-Web/DesignVerify.git
cd DesignVerify
```

## Use the command line

From the checkout, use [uv](https://docs.astral.sh/uv/) with Python 3.10 or newer. These commands **don’t require Lean, approvals or repeat runs**.

```sh
uv run designverify guide
uv run designverify explain color-contrast
uv run designverify check https://example.com/
```

- **`guide`** opens the local introduction. Use `guide rebuild`, `guide language`, `guide style` or `guide preferences` to open a tool directly. Add `--no-open` to print its file URI instead.
- **`explain RULE`** gives the requirement, rationale, applicability, verification method, evidence and remedy. No project description needed.
- **`check TARGET`** needs [Google Chrome](https://www.google.com/chrome/). It inspects a static rendering of one public HTTPS page or a local HTML file. It doesn’t run page scripts, sign in, follow links or exercise the task. [Supported inputs and limits](docs/measurements.md#inspect-one-page).
- **`decompose TARGET --out pattern.json`** checks a reference you have permission to reuse and saves a template with blank content. **`compose pattern.json --out fresh.html`** uses your new words and links to build a script-free page, then checks that file. Neither overwrites files. [Try both with D-1042](docs/measurements.md#adapt-a-reference).

To use the same commands outside the checkout, run `uv tool install .` at the repository root. Then omit `uv run`. For the local check, save the [sample `record.html`](docs/measurements.md#inspect-one-page) or substitute your own file:

```sh
designverify guide --no-open
designverify explain shape-icons --json
designverify check record.html --json
```

Compare `shape-icons` with the [compact toolbar](https://opsiclear-web.github.io/DesignVerify/views/examples.html#ehr-shape-icons--compact-toolbar). On pages with controls, `check --touch` adds the local 44 CSS px target minimum; it doesn’t test hover or keyboard help.

**Read findings, not just the exit code.** `check`, `decompose` and `compose` exit `1` for any measured **FAIL**, even alongside **UNKNOWN**. They exit `2` for incomplete observations without a failure, invalid input or an unavailable browser. Exit `0` means no failure or unknown in the limited sample; **REVIEW** can still require human judgement.

## Go further

- **Have a design, not a page?** [Generate a brief](docs/guide.md#get-a-design-brief) with `uv run tools/design.py examples/editor.yaml`. Add `--layout examples/messy.json` to [inspect supplied records](docs/measurements.md#measure-layouts), not a live screen.
- **What does a proof cover?** Try `uv run designverify explain time-limits`. [Compare the Lean conclusion with the Python calculation](docs/guide.md#what-lean-proves) and see what still needs observation.
- **Need a release decision?** The optional [release workflow](docs/release.md) requires a risk inventory with at least one high-risk case, independent approval and evidence for a specific build. A second collector repeats every high-risk case and any others named in the plan. Teams retain the receipt and account for evidence disposal. Ordinary diagnostics never approve a release.
- **Changing the guide?** See [authoring and builds](docs/authoring.md), the [rule graph](graph/) and [tools](tools/).

## License

DesignVerify is licensed under the [GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0-only`).
The demo bundles [Roboto](fonts/Roboto-OFL.txt) and [Roboto Mono](fonts/RobotoMono-OFL.txt) under the SIL Open Font License 1.1.
