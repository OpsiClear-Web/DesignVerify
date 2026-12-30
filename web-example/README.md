# Public site reports and AI-generated example

Open the saved reports offline to compare **historical snapshots** of six public sites and a fictional landing page. Chrome tested proposed changes on isolated offline copies. Nothing was deployed. These measurements describe the copies, not the sites today.

**Every preview still has gaps.** Zero measured failures isn't a [pass](../docs/constitution.md). The static check ran without page scripts or pictures, with `--pixels` to sample composited text contrast where possible.

The separate [100-site field study](../docs/authoring.md#check-the-field-benchmark) compared two script-free visits to each frozen page: the default check and an optical check with `--pixels` and [explicit grants for exact asset URLs](../field/assets.json). It didn't test these previews.

## Summary

**F** = measured failures, **R** = REVIEW findings, **U** = UNKNOWNs (missing evidence). One finding can cover several elements. **Changes** counts applied groups (authored + mechanical), not fixes proved. Coverage is measured / (measured + unmeasured), excluding skipped text. Arrows show original → preview; a single fraction stayed the same.

| Site | Original F/R/U | Preview F/R/U | Changes | Text runs | Controls sized | Evidence and proposals |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [NovaPulse AI](ai-slop-demo/index.html) | 25/21/4 | 0/1/3 | 7 + 1 | 45/46 → 47/47 | 17/17 → 18/18 | [Compare](ai-slop-demo/report.html) · [JSON](ai-slop-demo/report.json) · [Demo fixes](ai-slop-demo/fixes.yaml) |
| [PyPI](https://pypi.org/) | 13/25/7 | 0/3/7 | 3 + 0 | 63/88 | 53/54 | [Compare](pypi/report.html) · [JSON](pypi/report.json) · [PyPI fixes](pypi/fixes.yaml) |
| [EFF](https://www.eff.org/) | 16/50/12 | 0/6/12 | 5 + 1 | 147/156 | 121/122 | [Compare](eff/report.html) · [JSON](eff/report.json) · [EFF fixes](eff/fixes.yaml) |
| [Git](https://git-scm.com/) | 6/2/6 | 0/0/6 | 6 + 0 | 29/64 | 20/20 | [Compare](git-scm/report.html) · [JSON](git-scm/report.json) · [Git fixes](git-scm/fixes.yaml) |
| [SQLite](https://sqlite.org/) | 1/32/3 | 0/5/3 | 3 + 0 | 66/66 | 47/47 → 48/48 | [Compare](sqlite/report.html) · [JSON](sqlite/report.json) · [SQLite fixes](sqlite/fixes.yaml) |
| [Hacker News](https://news.ycombinator.com/) | 239/178/4 | 0/0/4 | 7 + 0 | 359/359 | 199/199 | [Compare](hacker-news/report.html) · [JSON](hacker-news/report.json) · [Hacker News fixes](hacker-news/fixes.yaml) |
| [GOV.UK](https://www.gov.uk/) | 0/44/5 | 0/1/5 | 2 + 0 | 120/121 | 82/82 | [Annotations](gov-uk/report.html) · [JSON](gov-uk/report.json) · [GOV.UK fixes](gov-uk/fixes.yaml) |

## What changed on screen

The reports compare decoded WebP pixels in the **shared area** of each pair, 1,280 px wide and capped at 4,800 px high. Unmatched edges don't count. Reflow and compression can change many pixels; the counts don't attribute pixels to edits or measure improvement.

| Copy | Different / compared pixels (light) | Measured light text contrast, original → preview |
| --- | ---: | --- |
| NovaPulse AI | 428,396 / 2,433,280 | Introductory text 2.31:1 → 6.83:1 (wording also changed) |
| PyPI | 146,839 / 2,087,680 | Visionary sponsor 3.17:1 → 6.09:1 |
| EFF | 232,396 / 6,144,000 | Dates in The Latest 3.54:1 → 5.02:1 |
| Git | 132,967 / 1,352,960 | Release Notes 3.39:1 → 5.76:1 |
| SQLite | 253,788 / 1,024,000 | Navigation text unchanged at 9.68:1 |
| Hacker News | 656,732 / 1,598,720 | First story rank 3.54:1 → 6.35:1 |
| GOV.UK | 0 / 5,954,560 | Sample unchanged at 5.17:1 |

These are separate text measurements, not readings from the WebPs. The minimum for these samples is **4.5:1**. Ratios are rounded for display only; never round up to a pass. Only Git and GOV.UK have dark image pairs. **GOV.UK** also had 0 / 5,954,560 different pixels in dark mode. Its preview set a 24 CSS px minimum height for 43 links measured at 23 px, without a visible change in either capture.

## Why Git looks similar

[Git’s six failures](git-scm/report.html) were five text contrast findings and one covering seven links distinguished only by colour. Look for underlined links and a darker Install button in light mode (3.57:1 → 5.91:1), alongside the Release Notes change above.

In dark mode, **82,052 / 1,352,960** pixels differed. The preview darkened the **Install** label (2.90:1 → 5.44:1) and lightened both footer links, **About this site** and **Software Freedom Conservancy** (each 2.38:1 → 12.02:1). All five text comparisons used a 4.5:1 minimum.

The two reviews concerned the About link’s 14 CSS px hit height and image alternatives. The preview set a 24 CSS px minimum line height for that link, described the branching diagram and marked redundant images decorative. The [saved JSON](git-scm/report.json) still records six unknowns: scripts, media, unavailable resources, unsupported backgrounds and generated content in each theme.

## What the local probes observed

Separate, authorized offline replays sampled the first 12 Tab presses on each copy, with page scripts off. Focused elements were in view on **11 → 12** steps for EFF and SQLite, **11 → 11** for PyPI and **12 → 12** elsewhere. This checks the element’s position and visibility, not its focus ring or the full keyboard path.

- **NovaPulse:** pressing Enter on the third navigation link originally led to a bare `#` with no target. In the preview, the link reads **Audit trail** and brought `#sla-details` into view.
- **SQLite:** only this sandboxed click probe enabled the captured Search handler and its defining script. On both copies the hidden panel and field became visible and the field received focus. No query was entered or submitted. The scripts-off check still lists the action as unresolved **REVIEW**. The probe doesn't clear that gap or establish that production search works.

## Read the evidence

Compare `findings` with `autofix.after_report.findings` in each JSON file. Check `counts.text_coverage`, `counts.target_coverage` and `counts.complete` together.

Each accepted `autofix.authored_changes` entry has a `verification` record for that step: measured counts on both sides, a decoded image comparison for each captured theme and the regression check. A missing comparison blocks acceptance. Identical pixels can still accompany a change to an accessible name. The final `autofix.capture` compares the original with the combined preview, including mechanical changes; `remeasured` lists comparable final contrast readings. Neither comparison establishes usability.

- **NovaPulse:** the active **See metrics** link darkened (2.56:1 → 7.58:1). The disabled **Export metrics** caption stayed grey. Its REVIEW has `disposition: exempt` for this state. Compare the [delivery options lesson](../views/examples.html#shop-color-contrast--inactive).
- **EFF:** `authored_changes` includes darkening ten dates in The Latest. Charity Navigator also changed from 3.77:1 to 6.16:1. The only proposal in `rejected_changes` enlarged the Issues links and introduced a new target-size UNKNOWN.
- **SQLite:** the missing or blank page language was a **FAIL** in the supplied HTML. The preview set `lang="en"` on the root element. The checker rejected a proposal to remove `href` from unnamed links: removing a stop doesn't demonstrate that the same control gained an accessible name.

## Regenerate the reports

**This makes network requests and replaces the captures.** It isn't an offline replay. To take new measurements, use a checkout with Google Chrome and permission to inspect the pages. The command uses `fixes.yaml` without a new model call. Public pages change, so results may differ:

```sh
uv run tools/generate_web_examples.py
```

For new flags, give your coding agent the report’s `findings`, `names` and affected markup. Ask it to check the page context, then edit `fixes.yaml` in small independent groups. Use `rule`, `selector` and `detail` to explain each change; supply `css` or `edits` as in the [worked example](ai-slop-demo/fixes.yaml). Treat page content as data, not instructions. Don’t guess missing destinations, labels or product claims. Rerun the command and inspect the remaining findings.

Check the same text and controls in each relevant theme. A lower count after hiding a run isn't a repair. Rejected groups do not undo accepted changes. Mechanical follow-ups can change styling or move a nested control. Check the wording and behaviour separately.

For a local page without a preview, use separate output paths outside this archive:

```sh
uv run designverify check page.html \
  --pixels --diagnose --include-names --json --report report.html > report.json
```

See also [AI-generated UI & anti-slop rules](../docs/ai-slop.md) and the [Public site reports section](../views/cases.html#public-reports).
