# DesignVerify

Websites made by humans or AI can look good and still hide small flaws. These flaws are hard to see by eye. Examples include low contrast, small buttons, missing names, broken zoom layout and unclear states.

DesignVerify finds measurable flaws with 248 formal rules. Each rule has a basis and a test. DesignVerify does not choose a style or make a design look good. Use it to audit an existing page, or give the rules to a designer or coding agent first.

- **[The full audit](#run-the-full-audit) runs on your computer,** with your coding agent or by hand. It covers every rule that applies to your design, keeps your evidence and gives a verdict.
- **[The website](#use-the-website) is a quick check.** It tests part of a few rules on a web address or a page.

**[See one fault proven](https://opsiclear-web.github.io/DesignVerify/)** · [Rules as text](views/rules.md) · [Sources](views/evidence.md)

## Run the full audit

**With your coding agent.** Paste this into it:

```text
Audit this project with DesignVerify. Follow skills/designverify/SKILL.md in the DesignVerify checkout and run the CLI from that same checkout.
```

Designing something new? Ask your agent to load the required rules as constraints first, then audit the result. [The skill](skills/designverify/SKILL.md) covers both, including how to work alongside another design skill.

**By hand.** Expect to test about seventy rules for one page. You need [uv](https://docs.astral.sh/uv/), [Google Chrome](https://www.google.com/chrome/), a trusted checkout of [DesignVerify](https://github.com/OpsiClear-Web/DesignVerify) and your page's HTML file. In your project's folder, substitute the path to that checkout:

```sh
uv run --project /path/to/DesignVerify designverify audit page.html
```

This shows what is wrong with the page and writes a blank brief that asks what the page is for. It ends with the next command to run. So does each command after it, [until you have a verdict](docs/guide.md#verify-with-evidence).

If the page uses files from a folder above it, such as `../site.css`, add `--root` with the site's folder.

## Zero trust, applied to design

1. **Nothing passes by eye or on trust.** Appearance, author, AI model, design system and past results are not proof.
2. **Untested is not a pass.** Every rule that applies starts as unverified.
3. **Evidence, not opinion.** Say what was observed, where and how, so someone else can repeat it.
4. **Evidence expires.** Change the page, the brief or the rules and it has to be checked again. Naming another feature in the brief only adds rules to check.
5. **The maker doesn't sign it off.** Whoever made or fixed a design can't verify it.

The idea comes from [NIST SP 800-207](https://csrc.nist.gov/pubs/sp/800/207/final). DesignVerify isn't a security product and doesn't claim to conform to it. See [what you still have to trust](docs/guide.md#what-you-still-have-to-trust).

## Use the command line

These commands describe the current checkout, not an older release. Start each command with `uv run designverify` from its root. Elsewhere use `uv run --project /path/to/DesignVerify designverify` so relative paths still refer to your project. Use the same revision for the CLI, agent skill and MCP server. Browser measurements need Chrome.

| Command | What it does |
| --- | --- |
| `audit PAGE` | Starts the full audit of a local page: what is wrong with it, a blank brief and what to run next (also supports `--pixels`, `--live`, `--steps`) |
| `audit PAGE --for BRIEF.yaml` | [Tracks evidence](docs/guide.md#verify-with-evidence) for every rule that applies to that page: failed, unverified or verified (`--start`, `--blind`, `--compact`, `--validate-evidence`) |
| `evidence record` | Records one evidence entry cleanly into an evidence YAML file without manual editing |
| `check PAGE` | Measures a local HTML file or public HTTPS page (`--pixels`, `--live`, `--steps`, `--ax`, `--sarif`, `--baseline`, `--report`) |
| `brief` | Generates a compact design brief from a `brief.yaml` context for authoring or agent handoff |
| `rules --for BRIEF.yaml` | Lists the rules [your design needs](docs/guide.md#get-a-design-brief) and asks about what the brief leaves out |
| `look` | Lists the looks a design can claim, such as minimal or monochrome. `look minimal` shows [how to test one](docs/guide.md#check-a-claimed-look) |
| `explain RULE` | Gives one rule's requirement, test, sources and remedy (batch mode supports `--for BRIEF.yaml --compact`) |
| `decompose`, `compose` | Turn a page into a blank template, then [a corrected page](docs/measurements.md#adapt-a-reference) (`compose --preset` adds opt-in scale, composition and palette targets) |
| `compare A.html B.html` | [Compares prototypes](docs/measurements.md#compare-prototypes) under the same checks (`--for BRIEF.yaml`, `--report OUT.html`, `--json --summary`); only fully measured variants can reach the Pareto frontier |
| `diagnose PAGE` | Runs deductive, inductive, abductive and analogical diagnosis (`--intents`, `--explore`, `--no-ui`) |
| `verify-fix PAGE --before-page OLD.html` | [Rechecks a fix](docs/measurements.md#recheck-a-fix) with matched measurements, visual comparisons and regression checks. `--before PREV.json` is diagnostic only |
| `ui [PAGE]` | Audits UI logic trees, multi-page folders (`--max-pages N`), state transitions, journeys, backend route links (`--link-code REPO`), or non-web exports (`--explore`, `--from FILE --adapter`, `--export-umlxx`) |
| `ontology` | Inspects or exports the rulebook or Target-UI ontology (`--ui`, `--check`, `--closure`, `--completeness`, `--diff OLD_FILE.json`, `--format json\|jsonld\|turtle\|clif\|umlxx-ir\|umlxx-overlay\|ontopsy-ir\|ontopsy-dsl\|on2\|dot\|mermaid`) |
| `benchmark` | Runs held-out Gate #4 calibration and separate [detector regressions](docs/authoring.md#encode-recurring-audit-lessons-in-structure). Add local repros with `--corpus DIR`. Either gate can block the run |
| `self-verify` | Runs closed-loop self-verification across ontology, public surfaces, live exploration and repair convergence (`--with-benchmark`) |
| `mcp` | Starts a local Model Context Protocol server exposing DesignVerify checks and lookups to agents |
| `guide` | Opens the website locally; `guide audit` opens the audit page |

Keep the checkout at a reviewed revision for repeatable runs. Changing the rules expires evidence.

DesignVerify runs standalone. Download the [Ontopsy ON2 archive](views/ontology.on2) or save it with `uv run designverify ontology --format on2 --output ontology.on2`. It pairs the exact [Ontopsy IR JSON](views/ontology.ontopsy.json) with a native graph of rules, citations, prerequisites and failure mechanisms. [Check the root and extract both entries](docs/guide.md#use-an-on2-snapshot). Separate exports: [rulebook JSON](views/ontology.json), [unified overlay](views/ontology-ir.json) and [Ontopsy DSL](views/ontology.ontopsy).

## Use the website

- **[Audit a design](https://opsiclear-web.github.io/DesignVerify/audit.html):** a quick check of a web address or a page. An address goes to an outside checking service. Check which page it reached and which tests returned usable results. A pasted page isn't uploaded. For a verdict, [run the full audit](#run-the-full-audit).
- **[Rules](https://opsiclear-web.github.io/DesignVerify/views/rules.html):** start from a symptom, such as “People tap the wrong button.”
- **[Cases](https://opsiclear-web.github.io/DesignVerify/views/cases.html):** follow a failure in one of four products, then practise the recovery.

To use it offline, clone the repository and open `index.html`.

## Read the results

- **FAIL:** measured, and it falls short of the rule.
- **REVIEW:** a person needs to judge it.
- **UNKNOWN:** it couldn't be measured. This is never a pass.

**Intent doesn't waive accessibility.** A genuinely inactive button can keep its muted caption. An active button's text or a label shared with an enabled field still needs contrast. [Read the evidence for each choice](docs/measurements.md#decide-what-to-change).

**A page can fail and still be incompletely measured.** In `check --json`, read `measurement` for the full run, including coverage gaps. With `--baseline`, the findings, status counts and exit code show only new problems. Zero new failures doesn’t mean zero failures. Keep the original page and its files for rechecking.

By default, `check` and `audit` measure one static page without running scripts. `uv run designverify rules` shows which rules they partly measure. No result certifies a design or shows that it meets a standard. [Inputs, limits and exit codes](docs/measurements.md#inspect-one-page).

**Live checks:** `--live` runs page scripts, which can change server data. Use only trusted builds you're authorized to test. An HTTP error page isn’t a measurement of the intended page. Missing rendering inputs can leave gaps. On public HTTPS and localhost, automatic active probes are disabled; use only explicitly authorized `--steps`. Use sandboxed local HTML files for exploratory clicks. `--explore` rejects HTTP(S) targets, including localhost.

With UI extraction enabled, `compare`, `diagnose` and `verify-fix` replay `--live --steps` in separate browser passes. Use isolated, repeatable fixtures, not actions that could commit twice against a real service.

## A worked example: which chart?

Two fictional patients are called Mira Bell. You need to save a note to record **D-1042**.

1. **Measure it.** The record number is `#999999` on white, a contrast of **2.85:1**. The [contrast rule](https://opsiclear-web.github.io/DesignVerify/views/examples.html#ehr-color-contrast) needs **4.5:1**. `#555555` gives **7.46:1**.
2. **Check the task.** A readable number can still belong to the wrong person. [Compare the two charts](https://opsiclear-web.github.io/DesignVerify/views/examples.html#ehr-screen-economy).
3. **Practise the recovery.** [Save the note to the right chart](https://opsiclear-web.github.io/DesignVerify/examples/ehr.html).

This is interface practice, not clinical advice.

## Go deeper

- [Review a design](docs/guide.md): briefs, trade-offs, studies and what the Lean proofs cover
- [Measurements](docs/measurements.md): page checks, layouts and observations
- [Public site reports](web-example/README.md): isolated before/after measurements, screenshots and keyboard checks, including [what changed on Git](web-example/README.md#why-git-looks-similar)
- [100-site field benchmark](docs/authoring.md#check-the-field-benchmark): compare paired, script-free checks on frozen inputs with blind labels for text contrast, title, language and zoom. Results are per sampled observation, not whole-site verdicts.
- **Formal diagnosis & ontology:** run `uv run designverify diagnose page.html` for deductive (verdict, conflicts, caveats, prerequisite chains), inductive (cluster-aware pessimistic coverage bounds), abductive (Kraft-valid MDL root-cause hypotheses & VoI tests), and analogical (advisory structure-mapping probes) reasoning, or `uv run designverify ontology` to inspect the ontology schema, rule neighborhoods, analogies, mechanisms, and sample-size feasibility (`views/constitution.html` in the browser)
- [Constitution and first principles](docs/constitution.md): formal laws, axiom families, admission gates, empirical parameters, practical heuristics and excluded myths
- [AI-generated UI and anti-slop profile](docs/ai-slop.md): reputable 2024–2026 empirical sources, measurable user-harm checks and Tier 3 excluded aesthetic clichés
- [Research strategy and art-history atlas](docs/research_strategy.md): bottom-up primitive × failure-operator coverage methodology (13 × 8 matrix, 25 historical lineages) and pure-Python completeness verification
- [Live constitution summary](views/constitution.md) (`views/constitution.html` in the browser): generated tier, axiom, proof-depth and automation tables
- [Release verification](docs/release.md): optional approval and evidence for a specific build
- [Change DesignVerify](docs/authoring.md): sources, builds and tests

## License

[GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0-only`). The site bundles [Roboto](fonts/Roboto-OFL.txt) and [Roboto Mono](fonts/RobotoMono-OFL.txt) under the SIL Open Font License 1.1.
