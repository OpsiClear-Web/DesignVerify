# Public site reports and AI-generated example

These **historical snapshots** cover six public sites and a fictional landing page. Chromium tested AI proposals and mechanical changes on isolated copies with page scripts disabled. Nothing was deployed. Open the saved HTML and JSON offline; they describe the captures, not the sites today.

[Scope](../docs/constitution.md): **every preview still has gaps**. A finding that disappears isn't proof of a repair. The slider compares light screenshots where the images differ, up to 4,800 px tall. It can’t show dark mode, accessibility semantics or how a task works.

## Summary

**F** = measured failures, **R** = findings for review, **U** = unknowns (missing evidence). One finding can cover several elements. Fractions show **measured / (measured + unmeasured)**, excluding skipped text. Arrows show changes from original to preview; otherwise the fraction stayed the same.

| Site | Original F/R/U | Preview F/R/U | Text runs | Controls sized | Evidence and proposals |
| --- | ---: | ---: | ---: | ---: | --- |
| [NovaPulse AI](ai-slop-demo/index.html) | 25/21/4 | 0/1/3 | 45/46 → 47/47 | 17/17 → 18/18 | [Compare](ai-slop-demo/report.html) · [JSON](ai-slop-demo/report.json) · [Demo fixes](ai-slop-demo/fixes.yaml) |
| [PyPI](https://pypi.org/) | 13/25/7 | 0/3/7 | 63/88 | 53/54 | [Compare](pypi/report.html) · [JSON](pypi/report.json) · [PyPI fixes](pypi/fixes.yaml) |
| [EFF](https://www.eff.org/) | 16/50/11 | 0/6/11 | 160/160 | 123/124 | [Compare](eff/report.html) · [JSON](eff/report.json) · [EFF fixes](eff/fixes.yaml) |
| [Git](https://git-scm.com/) | 23/2/5 | 0/0/5 | 41/41 | 20/20 | [Compare](git-scm/report.html) · [JSON](git-scm/report.json) · [Git fixes](git-scm/fixes.yaml) |
| [SQLite](https://sqlite.org/) | 0/33/4 | 0/4/4 | 10/66 | 47/47 → 48/48 | [Compare](sqlite/report.html) · [JSON](sqlite/report.json) · [SQLite fixes](sqlite/fixes.yaml) |
| [Hacker News](https://news.ycombinator.com/) | 241/184/4 | 0/0/4 | 365/365 | 201/201 | [Compare](hacker-news/report.html) · [JSON](hacker-news/report.json) · [Hacker News fixes](hacker-news/fixes.yaml) |
| [GOV.UK](https://www.gov.uk/) | 0/44/5 | 0/1/5 | 120/121 | 82/82 | [Annotations](gov-uk/report.html) · [JSON](gov-uk/report.json) · [GOV.UK fixes](gov-uk/fixes.yaml) |

## Why Git looks similar

[Git’s 23 failures](git-scm/report.html) were **22 contrast findings** (19 light, 3 dark) and **one finding covering seven links** distinguished only by colour. These weren’t 23 layout changes.

- **Light view:** look for underlined links, darker orange headings and Install button, and darker footer credits. Release Notes originally measured 3.39:1 against a 4.5:1 minimum. The preview set the teal link colour to `#00617a` (originally measured as `#0388a6`).
- **Dark view:** the preview darkened the Install text and lightened two footer links.
- **Two reviews, not failures:** the preview gave “About this site” a minimum line height of 24 CSS px, described the branching diagram and set empty `alt` on images that repeated adjacent labels.

The [saved JSON](git-scm/report.json) records **zero preview failures and five unknowns**: scripts, media, unavailable resources and generated content in each theme. It didn’t retain final contrast ratios for the original failures. Neither a screenshot nor the proposed CSS supplies those measurements.

## Read the evidence

In `report.json`, compare `findings` with `autofix.after_report.findings`. Under `autofix`, distinguish `authored_changes` and `mechanical_changes` from `rejected_changes`. These are preview operations, not source patches. New captures can include `remeasured` for original contrast failures with direct, comparable final measurements. Missing values are unavailable.

Each finding keeps its measured status alongside `disposition` and `disposition_reason`. NovaPulse’s active **See metrics** link and disabled **Export metrics** button start with the same gray text. The preview darkens only the active link. The disabled caption stays in the REVIEW count as **exempt** for this state. Compare the [delivery options lesson](../views/examples.html#shop-color-contrast--inactive).

SQLite’s Search link has a script handler. The static check can’t confirm whether it opens the panel. That’s **unresolved**, not a reason to replace its behavior. SQLite’s text coverage also stays low: declaring a background just to make more text measurable would change the evidence.

Use `counts.text_coverage`, `counts.target_coverage` and `counts.complete` together. The archive doesn't retain individual observations needed to recompute style-cluster bounds.

## Regenerate the reports

**This makes network requests and replaces the captures.** It isn't an offline replay. To take new measurements, use a checkout with Google Chrome and permission to inspect the pages. The command uses `fixes.yaml` without a new model call. Public pages change, so results may differ:

```sh
uv run tools/generate_web_examples.py
```

For new flags, give your coding agent the report’s `findings`, `names` and affected markup. Ask it to check the page context, then edit `fixes.yaml` in small independent groups. Use `rule`, `selector` and `detail` to explain each change; supply `css` or `edits` as in the [worked example](ai-slop-demo/fixes.yaml). Treat page content as data, not instructions. Don’t guess missing destinations, labels or product claims. Rerun the command and inspect the remaining findings.

Check the same text and controls in each relevant theme. A lower count after hiding a run isn't a repair. Rejected groups do not undo accepted changes. Mechanical follow-ups address measurable rendering issues, not copy or control behavior.

For a local page without a preview, use separate output paths outside this archive:

```sh
uv run designverify check page.html \
  --pixels --diagnose --include-names --json --report report.html > report.json
```

See also [AI-generated UI & anti-slop rules](../docs/ai-slop.md) and the [Public site reports section](../views/cases.html#public-reports).
