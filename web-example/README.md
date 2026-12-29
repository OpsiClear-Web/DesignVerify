# Public site reports and AI-generated example

These snapshots cover six public sites and one fictional landing page. Chromium ran pixel checks and keyboard probes with page scripts disabled. Each offline HTML report includes a before/after slider, annotated findings and the proposed patch. Screenshots stop at 4,800 px.

[Scope](../docs/constitution.md): zero failures means no measured fault was found, not that the page passed. Previews change only the isolated browser copy.

## Summary

| Site | Archetype | Verdict | Before (`F / R / U`) | After Preview (`F / R / U`) | Full-Page Size | Coverage (`text` / `targets`) | Resolved FAIL rules | Reports |
| --- | --- | --- | ---: | ---: | --- | --- | --- | --- |
| [NovaPulse AI (specimen)](ai-slop-demo/index.html) | AI-generated SaaS landing page | `failed` | 25 / 20 / 4 | **0** / **0** / 3 | `1280 × 1845` | 97.8% / 100% | `color-not-alone`, `state-aria-reference-integrity`, `state-dead-controls`, `state-forms`, `state-keyboard`, `state-placeholder-content`, `state-semantic-structure` | [Curtain HTML](ai-slop-demo/report.html) · [JSON](ai-slop-demo/report.json) |
| [PyPI](https://pypi.org/) | Package registry / developer web app | `failed` | 13 / 25 / 7 | 13 / 25 / 7 | `1280 × 1631` | 71.6% / 98.1% | — | [Curtain HTML](pypi/report.html) · [JSON](pypi/report.json) |
| [EFF](https://www.eff.org/) | Nonprofit editorial & advocacy | `failed` | 16 / 51 / 11 | 16 / 51 / 11 | `1280 × 4800` | 100% / 99.2% | — | [Curtain HTML](eff/report.html) · [JSON](eff/report.json) |
| [Git](https://git-scm.com/) | Developer product site | `failed` | 23 / 4 / 5 | 23 / 4 / 5 | `1280 × 1057` | 100% / 100% | — | [Curtain HTML](git-scm/report.html) · [JSON](git-scm/report.json) |
| [SQLite](https://sqlite.org/) | Technical documentation | `failed` | 1 / 32 / 4 | 1 / 32 / 4 | `1280 × 800` | 15.2% / 100% | — | [Curtain HTML](sqlite/report.html) · [JSON](sqlite/report.json) |
| [Hacker News](https://news.ycombinator.com/) | Dense community aggregator | `failed` | 241 / 185 / 4 | **0** / 1 / 4 | `1280 × 1249` | 100% / 100% | — | [Curtain HTML](hacker-news/report.html) · [JSON](hacker-news/report.json) |
| [GOV.UK](https://www.gov.uk/) | Public-service baseline | `unverified` | 0 / 44 / 5 | **0** / 1 / 5 | `1280 × 4652` | 99.2% / 100% | — | [Curtain HTML](gov-uk/report.html) · [JSON](gov-uk/report.json) |

F / R / U means FAIL / REVIEW / UNKNOWN. The preview keeps the original when no candidate safely improves it. A rule with remaining REVIEW or UNKNOWN findings is not counted as resolved. The JSON includes the remeasured findings under `autofix.after_report`.

## Regenerate the reports

Run from a checkout with Google Chrome installed. Public pages change, so results may differ:

```sh
uv run tools/generate_web_examples.py
```

For a single page without autofix preview:

```sh
uv run designverify check https://pypi.org/ \
  --pixels --diagnose --no-observations --include-names --json --report report.html > report.json
```

See also [AI-generated UI & anti-slop rules](../docs/ai-slop.md) and the [Public site reports section](../views/cases.html#public-reports).
