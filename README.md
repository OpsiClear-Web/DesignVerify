# DesignVerify

DesignVerify helps you review an interface one task at a time. Compare designs, trace a rule to its evidence, then generate a brief with specific changes to try and checks that could prove them wrong.

**[Try the live demos](https://opsiclear-web.github.io/DesignVerify/)** · [Browse the visual guide](https://opsiclear-web.github.io/DesignVerify/views/examples.html) · [Find a rule](https://opsiclear-web.github.io/DesignVerify/views/examples.html?find=rules)

## Run offline

```sh
git clone https://github.com/OpsiClear-Web/DesignVerify.git
cd DesignVerify
```

Open `index.html` in the cloned folder. The local pages need no build or server.

- **Demos** — recover a seat booking, check a missing payment reply, resume a mix or repair a field mapping. These are simulations. Interactive tasks need JavaScript.
- **Visual guide** — compare **Do** and **Avoid**, then use **Browse** to explore screens and journeys. You can read the guide without JavaScript.
- **Find a rule** — open the **Rule index** and search `stockroom pick list` to see how touch changes the space a control needs.

## Generate a brief

With [uv](https://docs.astral.sh/uv/) installed, run from the repository root:

```sh
uv run tools/design.py examples/editor.yaml
uv run tools/design.py examples/editor.yaml --layout examples/messy.json
```

Look for **Try** and **Check**: connect two fields, reorder them and undo without disturbing other links. The second command also flags `a3`: at 18 CSS px high, it falls short of the 24 px pointer minimum.

The CLI checks supplied records, not a live screen. [Lean proofs](docs/guide.md#what-lean-proves) establish what follows from stated assumptions. Neither establishes usability, accessibility or compliance.

## Where next?

| Task | Start here |
| --- | --- |
| Review a design | [Guide](docs/guide.md) · [Rules](views/rules.md) · [Evidence](views/evidence.md) · [Checklist](views/checklist.md) |
| Check your own data | [Context](docs/guide.md#describe-your-context) · [Profiles](profiles/) · [Measurements](docs/measurements.md#measure-layouts) |
| Make a release decision | [Plan, evidence and receipt](docs/release.md#verify-a-release) |
| Change DesignVerify | [Authoring and builds](docs/authoring.md) · [Rule graph](graph/) · [Tools](tools/) · [Lean model](DesignVerify.lean) |

## License

DesignVerify is licensed under the [GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0-only`).
