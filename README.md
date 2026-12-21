# DesignVerify

DesignVerify is a field guide and a set of tools for reviewing interfaces **one task at a time**. Compare two designs, find the requirement behind the difference, then decide what to measure or ask someone to try. There’s no overall score or certification of usability, accessibility or compliance.

**[Start with the introduction](https://opsiclear-web.github.io/DesignVerify/)** · [Read the rules as text](views/rules.md) · [Look up a source](views/evidence.md)

## A worked example: can you read 09:12?

On the [Tokyo → Kyoto ticket](https://opsiclear-web.github.io/DesignVerify/#sample), the traveller needs to read the **09:12** departure. Can we make the time clearer without making the ticket larger?

1. **Find the requirement.** [`color-contrast`](views/rules.md#rule-color-contrast) is a `must`. Check the colours people actually see together, in each state, including focus.
2. **Decide what applies.** At the default 16 CSS px and weight 400, the time is [ordinary text](views/evidence.md#evidence-wcag-1.4.3). It needs **4.5:1**, not the 3:1 minimum for large text.
3. **Inspect the original.** Focus **Darken the time** and press Home. The original `#999999` on white gives about **2.85:1**: below the minimum. If the background were unknown, the result would be **unknown**, not a pass.
4. **Change and recheck.** Press Right Arrow to darken only the text. `#777777` is still short at **4.48:1**; never round up to pass. The default `#555555` gives about **7.46:1**. [Reproduce the comparison locally](docs/measurements.md#inspect-one-page) and repeat it on the actual backgrounds.
5. **Test the task.** Can a traveller find the departure without mistaking it for the arrival time? Try enlarged text and forced colours. The ratio alone can’t tell you.

These are calculations from the example’s colours, not a test of a booking service. In the [Kyoto departures comparison](https://opsiclear-web.github.io/DesignVerify/views/examples.html#color-contrast), look for a second trap: translucent black can look grey after blending. Check the route label and the [focus outline](views/evidence.md#evidence-wcag-1.4.11) separately.

## Explore the guide

| Public page | What to do there | Local file |
| --- | --- | --- |
| [Introduction](https://opsiclear-web.github.io/DesignVerify/) | Learn how to review a task and interpret the evidence. | `index.html` |
| [Rules](https://opsiclear-web.github.io/DesignVerify/views/rules.html) | Find a requirement by the goal it protects. | `views/rules.html` |
| [Examples](https://opsiclear-web.github.io/DesignVerify/views/examples.html) | Compare **Do** and **Avoid**, then open **How to verify**. | `views/examples.html` |
| [Screens](https://opsiclear-web.github.io/DesignVerify/views/screens.html) | See what competes for attention on a whole page. | `views/screens.html` |
| [Journeys](https://opsiclear-web.github.io/DesignVerify/views/journeys.html) | Follow a choice through later steps and recovery. | `views/journeys.html` |
| [Demos](https://opsiclear-web.github.io/DesignVerify/demos.html) | Try the task yourself. | `demos.html` |

Practise [recovering a seat booking](https://opsiclear-web.github.io/DesignVerify/examples/rail.html), [checking a missing payment reply](https://opsiclear-web.github.io/DesignVerify/examples/shop.html), [resuming a mix](https://opsiclear-web.github.io/DesignVerify/examples/studio.html) or [repairing a field mapping](https://opsiclear-web.github.io/DesignVerify/examples/counterexample.html). These are simulations. Interactive tasks need JavaScript; the reading pages work without it.

**Optional design tools.** Look up an effect in the [English–Chinese visual glossary](https://opsiclear-web.github.io/DesignVerify/examples/language.html), [preview a style and export CSS](https://opsiclear-web.github.io/DesignVerify/examples/style.html), or [write a preference brief](https://opsiclear-web.github.io/DesignVerify/examples/preferences.html). A style describes how something could look; a preference records what you want and why. Neither changes a rule, a check or a release decision.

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

- **`guide`** opens the local introduction. Use `guide language`, `guide style` or `guide preferences` to open a tool directly. Add `--no-open` to print its file URI instead.
- **`explain RULE`** gives the requirement, rationale, applicability, verification method, evidence and remedy. No project description needed.
- **`check URL`** needs [Google Chrome](https://www.google.com/chrome/). It inspects a static rendering of one public HTTPS page or a local HTML file. It doesn’t run page scripts, sign in, follow links or exercise the task. [Supported inputs and limits](docs/measurements.md#inspect-one-page).

To use the same commands outside the checkout, run `uv tool install .` at the repository root. Then omit `uv run`. For the local check, save the [sample `departure.html`](docs/measurements.md#inspect-one-page) or substitute your own file:

```sh
designverify guide --no-open
designverify explain color-contrast --json
designverify check departure.html --touch --json
```

`--touch` adds the local 44 CSS px target minimum; it doesn’t simulate a whole phone.

**Read findings, not just the exit code.** `check` exits `1` for any measured **FAIL**, even alongside **UNKNOWN**. It exits `2` for incomplete observations without a failure, invalid input or an unavailable browser. Exit `0` means no failure or unknown in the limited sample; **REVIEW** can still require human judgement.

## Go further

- **Have a design, not a page?** [Generate a brief](docs/guide.md#get-a-design-brief) with `uv run tools/design.py examples/editor.yaml`. Add `--layout examples/messy.json` to [inspect supplied records](docs/measurements.md#measure-layouts), not a live screen.
- **Need a guarantee about a calculation?** [Lean proofs](docs/guide.md#what-lean-proves) establish specific consequences of stated assumptions. They don’t establish that the observations are true.
- **Need a release decision?** The optional [release workflow](docs/release.md) requires a risk inventory with at least one high-risk case, independent approval and evidence for a specific build. A second collector repeats every high-risk case and any others named in the plan. Teams retain the receipt and account for evidence disposal. Ordinary diagnostics never approve a release.
- **Changing the guide?** See [authoring and builds](docs/authoring.md), the [rule graph](graph/) and [tools](tools/).

## License

DesignVerify is licensed under the [GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0-only`).
The demo bundles [Roboto](fonts/Roboto-OFL.txt) and [Roboto Mono](fonts/RobotoMono-OFL.txt) under the SIL Open Font License 1.1.
