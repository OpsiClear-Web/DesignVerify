# DesignVerify

DesignVerify is a zero-trust audit for interface design. It has 189 rules, each with its basis and a way to test it. Audit a design you already have, or give the rules to whoever designs the next one. It finds what is wrong. It doesn't choose the style.

It is for designers, developers and coding agents working on screens where a mistake is costly: the wrong patient's chart, a second charge, a lost booking.

**[See one fault proven](https://opsiclear-web.github.io/DesignVerify/)** · [Rules as text](views/rules.md) · [Sources](views/evidence.md)

## Use your agent

Paste this into your coding agent:

```text
Audit this project with DesignVerify. Follow https://github.com/OpsiClear-Web/DesignVerify/blob/main/skills/designverify/SKILL.md
```

Designing something new? Ask your agent to load the required rules as constraints first, then audit the result. [The skill](skills/designverify/SKILL.md) covers both, including how to work alongside another design skill.

## Zero trust, applied to design

1. **Nothing passes on trust.** Not because of who made it, which design system it uses or that it passed before.
2. **Untested is not a pass.** Every rule that applies starts as unverified.
3. **Evidence, not opinion.** Say what was observed, where and how, so someone else can repeat it.
4. **Evidence expires.** Change the page, the brief or the rules and it has to be checked again. Naming another feature in the brief only adds rules to check.
5. **The maker doesn't sign it off.** Whoever made or fixed a design can't verify it.

The idea comes from [NIST SP 800-207](https://csrc.nist.gov/pubs/sp/800/207/final). DesignVerify isn't a security product and doesn't claim to conform to it. See [what you still have to trust](docs/guide.md#what-you-still-have-to-trust).

## Use the command line

You need [uv](https://docs.astral.sh/uv/). `check`, `audit`, `decompose` and `compose` also need [Google Chrome](https://www.google.com/chrome/).

```sh
uvx --from git+https://github.com/OpsiClear-Web/DesignVerify@v1.0.0 designverify check page.html
```

| Command | What it does |
| --- | --- |
| `check PAGE` | Measures a local HTML file or public HTTPS page |
| `audit PAGE --for BRIEF.yaml` | [Tracks evidence](docs/guide.md#verify-with-evidence) for every rule that applies to a local page: failed, unverified or verified |
| `rules --for BRIEF.yaml` | Lists the rules [your design needs](docs/guide.md#get-a-design-brief) and asks about what the brief leaves out |
| `look` | Lists the looks a design can claim, such as minimal or monochrome. `look minimal` shows [how to test one](docs/guide.md#check-a-claimed-look) |
| `explain RULE` | Gives one rule's requirement, test, sources and remedy |
| `decompose`, `compose` | Turn a page into a blank template, then [a corrected page](docs/measurements.md#adapt-a-reference) |
| `guide` | Opens the website locally; `guide audit` opens the audit page |

In a checkout, run `uv run designverify` instead. `@v1.0.0` names a release, so you choose when to take changes to the code and the rules. Moving to a release with changed rules expires your evidence.

## Use the website

- **[Audit a design](https://opsiclear-web.github.io/DesignVerify/audit.html):** enter a web address or paste a page and see what is wrong. An address goes to [Microlink](https://microlink.io/). A pasted page isn't uploaded.
- **[Rules](https://opsiclear-web.github.io/DesignVerify/views/rules.html):** start from a symptom, such as “People tap the wrong button.”
- **[Cases](https://opsiclear-web.github.io/DesignVerify/views/cases.html):** follow a failure in one of four products, then practise the recovery.

To use it offline, clone the repository and open `index.html`.

## Read the results

- **FAIL:** measured, and it falls short of the rule.
- **REVIEW:** a person needs to judge it.
- **UNKNOWN:** it couldn't be measured. This is never a pass.

`check` looks at one static page. It measures part of a few rules; `designverify rules` shows which. It doesn't run scripts, sign in or try the task. The other rules need an agent or a person. No result certifies a design or shows that it meets a standard. [Inputs, limits and exit codes](docs/measurements.md#inspect-one-page).

## A worked example: which chart?

Two fictional patients are called Mira Bell. You need to save a note to record **D-1042**.

1. **Measure it.** The record number is `#999999` on white, a contrast of **2.85:1**. The [contrast rule](https://opsiclear-web.github.io/DesignVerify/views/examples.html#ehr-color-contrast) needs **4.5:1**. `#555555` gives **7.46:1**.
2. **Check the task.** A readable number can still belong to the wrong person. [Compare the two charts](https://opsiclear-web.github.io/DesignVerify/views/examples.html#ehr-screen-economy).
3. **Practise the recovery.** [Save the note to the right chart](https://opsiclear-web.github.io/DesignVerify/examples/ehr.html).

This is interface practice, not clinical advice.

## Go deeper

- [Review a design](docs/guide.md): briefs, trade-offs, studies and what the Lean proofs cover
- [Measurements](docs/measurements.md): page checks, layouts and observations
- [Release verification](docs/release.md): optional approval and evidence for a specific build
- [Change DesignVerify](docs/authoring.md): sources, builds and tests

## License

[GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0-only`). The site bundles [Roboto](fonts/Roboto-OFL.txt) and [Roboto Mono](fonts/RobotoMono-OFL.txt) under the SIL Open Font License 1.1.
