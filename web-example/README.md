# Real-World Public Site Reports

Point-in-time static automated checks generated with DesignVerify `v0.1.0` (`--pixels --diagnose`, JavaScript disabled) across well-known public websites.

> **Scope & limits.** Per the [Constitution](../docs/constitution.md) (A1.1 / A7.3), static automated checks inspect only a subset of DesignVerify's catalogue rules in a rendered Chromium snapshot with scripts and interactive flows disabled. A `0` `FAIL` count is **never** a pass, compliance claim, or aesthetic score — every report remains `unverified` or `failed` because `UNKNOWN` items and manual checks remain open. Abductive root-cause groupings are **advisory hypotheses only**, not proved causes or verdicts.

Wikipedia (`https://en.wikipedia.org/wiki/Main_Page`) was initially tried and returned HTTP `403` to automated static fetching; it was not bypassed or spoofed and was replaced by W3C.

## Summary

| Site | Verdict | FAIL | REVIEW | UNKNOWN | Measured (`text` / `targets`) | Key flagged rules | Top advisory hypothesis *(not a verdict)* | Reports |
| --- | --- | ---: | ---: | ---: | --- | --- | --- | --- |
| [W3C](https://www.w3.org/) | `unverified` | 0 | 12 | 6 | 94 / 47 *(cov. 77% / 98%)* | `state-target-size` (4), `type-user-scaling` (2), `color-polarity`, `space-no-overlap` | `crowded-pointer-targets`, `dark-surface-collapse`, `missing-focus-model`, `rigid-box-geometry` *(39.20 bits)* | [HTML](w3c/report.html) · [JSON](w3c/report.json) |
| [GOV.UK](https://www.gov.uk/) | `unverified` | 0 | 45 | 5 | 120 / 82 *(cov. 99% / 100%)* | `state-target-size` (43), `color-contrast` (1), `state-focus-visible` (1) | `crowded-pointer-targets`, `glass-and-effect-bleed`, `missing-focus-model` *(23.26 bits)* | [HTML](gov-uk/report.html) · [JSON](gov-uk/report.json) |
| [MDN Web Docs](https://developer.mozilla.org/en-US/) | `unverified` | 0 | 54 | 7 | 71 / 75 *(cov. 69% / 100%)* | `state-target-size` (43), `color-polarity` (2), `type-user-scaling` (2), `state-focus-order` | `crowded-pointer-targets`, `dark-surface-collapse`, `misaligned-spatial-hierarchy`, `missing-focus-model`, `rigid-box-geometry`, `under-scaled-or-clipped-type` *(45.71 bits)* | [HTML](mdn/report.html) · [JSON](mdn/report.json) |
| [Python.org](https://www.python.org/) | `unverified` | 0 | 79 | 10 | 273 / 0 *(cov. 74% / 0%)* | `color-contrast` (72 review), `state-focus-order` (2), `state-accessible-names`, `state-link-purpose` | `crowded-pointer-targets`, `glass-and-effect-bleed`, `missing-focus-model`, `unlabelled-icon-controls` *(35.12 bits)* | [HTML](python-org/report.html) · [JSON](python-org/report.json) |
| [Hacker News](https://news.ycombinator.com/) | `failed` | 241 | 186 | 4 | 365 / 201 *(cov. 100% / 100%)* | `color-contrast` (241 fail, 67 review), `state-target-size` (111), `state-semantic-structure`, `state-forms` | `crowded-pointer-targets`, `div-soup-semantics`, `inconsistent-type-and-scale-system`, `low-contrast-palette`, `missing-focus-model`, `unlabelled-icon-controls` *(42.81 bits)* | [HTML](hacker-news/report.html) · [JSON](hacker-news/report.json) |

*(Coverage percentages are `text_coverage` / `target_coverage` reported in each `report.json`.)*

## Highlights & Observed Caveats

- **W3C (`w3c/`):** Lowest automated review count (`0` `FAIL`, `12` `REVIEW`, `6` `UNKNOWN`). Review items cover `state-target-size` (4), `type-user-scaling` (2), `color-polarity`, `space-no-overlap`, `space-hit-box-congruence`, `type-spacing-override`, `state-focus-visible`, and skipped contrast (1). Unmeasured limits (`UNKNOWN`): unexecuted scripts, media, generated content, external resources, outside origins, and 1 control wrapping an unloaded picture.
- **GOV.UK (`gov-uk/`):** High static measurement coverage (`99.2%` text, `100%` targets) with `0` `FAIL`, `45` `REVIEW` (43 `state-target-size` review items, 1 skipped contrast, 1 `state-focus-visible`), and `5` `UNKNOWN` (`color-contrast` caveats for media, scripts, form fields, resources, and generated content).
- **MDN Web Docs (`mdn/`):** `0` `FAIL`, `54` `REVIEW` (43 `state-target-size`, 2 dark-mode `color-polarity` halation notices, 2 `type-user-scaling`, 1 `state-focus-order` obscured-focus notice, 1 `space-hit-box-congruence`, 1 `type-line-height`, 1 skipped contrast, 1 `type-spacing-override`), and `7` `UNKNOWN` (including 2 clipped/covered target-size items and shadow/generated/script/resource/media contrast caveats).
- **Python.org (`python-org/`):** Demonstrates zero-trust handling of missing stylesheets. Because an external stylesheet was unavailable during static capture, `targets` measured `0` of `141` (`UNKNOWN: stylesheet unavailable; 141 controls not sized`), and contrast checks stayed in `REVIEW` (42 flat + 29 pixel-contrast) rather than issuing false passes or ungrounded fails.
- **Hacker News (`hacker-news/`):** `100%` text and target coverage in the static snapshot, exiting `1` (`failed`) with `241` `color-contrast` `FAIL` findings (e.g., muted metadata at `3.54:1`), `186` `REVIEW` findings (led by `111` `state-target-size` and `67` `color-contrast`, plus `color-protan-contrast`, `state-accessible-names`, `state-forms`, `shape-text-alternatives`, `state-semantic-structure`, `state-link-purpose`, `type-tabular-numerals`, and `state-focus-visible`), and `4` `UNKNOWN` contrast caveats (media, scripts, resources, field).

## Reproduce Locally

Static mode (`--pixels --diagnose`) does not execute third-party JavaScript. Exit code `0` means no `FAIL` and no `UNKNOWN`, `1` means one or more `FAIL` findings, and `2` means `0` `FAIL` with remaining `UNKNOWN` caveats (or a fetch/input error if `"error"` is present in JSON).

```sh
uvx --from git+https://github.com/OpsiClear-Web/DesignVerify@v0.1.0 designverify check https://www.w3.org/ \
  --pixels --diagnose --no-observations --include-names --json --report report.html > report.json
```

Each `report.html` is a self-contained offline snapshot with annotated viewport overlays; each `report.json` contains the compact findings list, counts, rule metadata, and deductive/inductive/abductive/analogical diagnosis without raw DOM observation dumps.
