# DesignVerify for agents

**Applying DesignVerify to another design?** Follow [the skill](skills/designverify/SKILL.md). It covers auditing an existing page with evidence and constraining a new one. Don't edit this repository.

**Changing this repository?** Before editing, read and follow the [constitution](docs/constitution.md). Respect its evidence tiers and proof ceilings. Never substitute optional passes for mandatory evidence. Stop and resolve any violation before proceeding. Before finishing, verify the affected behavior and report what you checked and what remains unverified.

Follow [authoring](docs/authoring.md):

- Edit the sources in the [source map](docs/authoring.md#source-map). Never edit `views/`: it is generated.
- Rebuild with `uv run tools/build.py --strict` when rebuilding `views/` (non-strict builds omit Lean proof dependency blocks and fail CI).
- Run the [browser](docs/authoring.md#check-the-browser-pages) and [Python](docs/authoring.md#run-the-python-tests) checks for what you changed. If you changed a model or proof, also run the [Lean checks](docs/authoring.md#check-the-model-and-catalogue).
- If you add or remove a rule, example or product, `uv run python -B -m unittest discover -s tools -p test_docs.py` lists every total in the docs and pages that is now wrong.
- DesignVerify finds faults. Don't add style advice or claims of certification.
