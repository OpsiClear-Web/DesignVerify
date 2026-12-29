# AI-Generated UI & Anti-Slop Rule Set

[Home](../README.md) · [Constitution](constitution.md) · [Rules](../views/rules.md) · [Evidence](../views/evidence.md) · [Web examples](../web-example/README.md)

DesignVerify separates **measurable user-harm flaws disproportionately produced by LLMs** from **aesthetic distributional convergence clichés**. Per the [Constitution](constitution.md#tier-3--excluded-biases-myths-and-hazards), DesignVerify never bans purple gradients, *Inter*, rounded cards, or sparkle icons as universal rules; those are taste convergence, not verifiable defects.

## Reputable Sources

| Source ID | Reference | Venue / Year | Empirical Scope |
| --- | --- | --- | --- |
| `calo-2026-semantic-gap` | Calò, Guriță & De Russis — [Measuring the Semantic Accessibility Gap in LLM-Generated Web UIs](https://doi.org/10.1145/3772363.3799364) | ACM CHI EA '26 | 541 semantic accessibility violations across 300 LLM-generated UIs (div-soup controls, broken ARIA semantics, tautological `alt="image"`). |
| `ma-2026-pace` | Ma, Wobbrock, Devon, Gustafson, Fairchild, Mankoff & Potluri — [Prompt and Circumstance (PACE)](https://doi.org/10.1145/3797867.3828975) | ACM ASSETS '26 | Prompt-sensitive fragility in LLM-generated HTML forms: missing labels, broken ARIA associations, accessibility false affordances. |
| `yoon-2025-a11yn` | Yoon et al. — [A11yn: Aligning LLMs for Web Accessibility-Aware UI Generation](https://arxiv.org/abs/2510.13914) | arXiv (2025) | RealUIReq-300: base LLMs reproduce WCAG contrast/naming/landmark flaws; verifiable reward alignment reduces violations by 58.1%–87.5%. |
| `sawicki-2026-llm-gui` | Sawicki et al. — [Qualitative Evaluation of LLM-Designed GUI](https://arxiv.org/abs/2601.22759) | arXiv (2026) | Expert evaluation of Claude/GPT/DeepSeek mockups: polished visuals paired with dead/mock controls, placeholder text, and false affordances. |
| `leviathan-2026-genui` | Leviathan et al. — [Generative UI: LLMs are Effective UI Generators](https://arxiv.org/abs/2604.09577) | Google Research / arXiv (2026) | PAGEN benchmark documenting dummy/placeholder text and stubbed interactive components without strict grounding tools. |
| `webaim-million-aria` | [WebAIM Million (2026)](https://webaim.org/projects/million/) & [W3C First Rule of ARIA](https://www.w3.org/TR/using-aria/#firstrule) | Industry survey / W3C | ARIA-using home pages averaged 59.1 vs. 42.0 detected WCAG errors in 2026; 22% of ARIA menus introduced structural/interaction barriers. |
| `nng-generative-ui` | NN/g — [Generative UI](https://www.nngroup.com/articles/generative-ui/), [GenUI vs. Vibe Coding](https://www.nngroup.com/articles/genui-vs-vibe-coding/), [Custodial Era of UX](https://www.nngroup.com/articles/custodial-era-ux/) | NN/g (2024–2026) | UX debt, inconsistent regenerated layouts breaking mental models, and superficial decoration lacking task intent. |
| `anthropic-distributional-convergence` | Anthropic — [Improving frontend design through Skills](https://claude.com/blog/improving-frontend-design-through-skills) | Anthropic (2025) | Explains distributional convergence toward high-frequency training templates (taste clichés excluded as universal bans). |

## Measurable 16-Rule AI-Generated UI Tension Profile

Add `ai-generated` to `context.features` in the [design brief](#usage--verification-limits) to highlight this profile. Its entries identify risks to inspect, not failures or new obligations. Each rule keeps its own scope. A product that offers automated advice (`automation`) does not necessarily have an AI-generated interface.

### Four new AI-slop rules

- [`state-aria-reference-integrity`](../views/rules.md#rule-state-aria-reference-integrity) (`must`, `tier0`, `A2`, `auto`) — Each ID referenced by `aria-labelledby`, `aria-describedby`, `aria-errormessage`, `aria-controls`, `aria-owns`, `aria-activedescendant`, or `label[for]` must occur exactly once. Lean proves that the model accepts a unique target and rejects missing and duplicate targets (`idref_resolution_exact`, `dangling_idref_drops_target`, `duplicate_idref_drops_target`). It does not prove how a browser or screen reader handles malformed markup.
- [`state-placeholder-content`](../views/rules.md#rule-state-placeholder-content) (`must`, `tier0-normative`, `A7`, `review`) — No unrendered template tokens (`{{...}}`), `Lorem ipsum`, `TODO:`, bracket prompts, or fabricated metrics/testimonials presented as live data. Lean proof: `placeholder_channel_collides_with_live`.
- [`shape-false-affordance`](../views/rules.md#rule-shape-false-affordance) (`must`, `tier0`, `A2`, `visual`) — Passive eyebrow pills, category tags, decorative cards, and pulsing dots must not mimic interactive controls or live telemetry. Lean proofs: `false_affordance_misleads_decoder`, `looks_tell_role_exact`.
- [`state-generative-consistency`](../views/rules.md#rule-state-generative-consistency) (`should`, `H6`, `A6`, `review`, `when: ai-generated`) — AI-generated or AI-updated views stay bound to declared tokens and stable component primitives with consistent navigation and labels across screens.

### Twelve existing rules already covering AI-slop failures

`state-dead-controls`, `state-semantic-structure`, `state-accessible-names`, `state-forms`, `shape-text-alternatives`, `color-contrast`, `depth-effects`, `state-empty`, `state-operational-states`, `state-focus-visible`, `state-keyboard`, and `space-silent-truncation`.

## Tier 3 Excluded Aesthetic Clichés

The following patterns appear frequently in unguided AI output but are **explicitly excluded** as universal `must`/`should` fault rules because they reflect stylistic convergence rather than measurable user harm:

- Purple-to-indigo gradient meshes and dark neon-accent defaults
- Ubiquitous sans-serif defaults (*Inter*, *Geist*, *Roboto*, `system-ui`)
- Three-column feature card grids and uniform large rounded corners
- Sparkle/star decorative iconography (`✨`)

A design fails DesignVerify only when those choices trigger a measurable fault (for example, low `color-contrast`, `depth-effects` washout, `shape-false-affordance` button mimicry, or `state-dead-controls`).

## Usage & Verification Limits

Save this example as `brief.yaml`, adapting the context to the page. `--for` takes the file path, not a feature name.

```yaml
context:
  platform: desktop
  product: reader
  density: regular
  input: [mouse, keyboard]
  audience: general
  theme: light
  features: [ai-generated]
```

```sh
designverify ontology --for brief.yaml
designverify diagnose page.html --for brief.yaml --pixels --json
designverify check page.html --live --report report.html
```

- **Static checks** flag signals such as `dangling-aria-ref`, `aria-state-mismatch`, `placeholder-stub-text`, `placeholder-asset-url`, `decorative-control-mimic`, `tautological-alt`, `generic-aria-label`, `empty-hash-control`, `stub-click-handler`, `unfocusable-aria-control`, and `nested-interactive`, alongside contrast, target size, and markup checks.
- **Live checks** (`--live`) run page scripts. They can flag broken same-origin or inline images (`broken-image-live`), uncaught JavaScript exceptions (`runtime-page-error`), and broken local scripts or stylesheets (`broken-local-resource`). Only **sandboxed local files** receive automatic keyboard, focus, pointer, form, tab, and button interactions. These probes can reveal stale ARIA toggles (`stale-aria-state`), stub alerts (`stub-alert-control`), and unresponsive buttons (`dead-button-live`). Server URLs, including localhost, receive passive checks and only the interactions you explicitly request with `--steps`. Unexercised keyboard behavior remains `REVIEW`.
- **Multi-page UI audits** (`designverify ui DIR`) flag cross-view primary navigation drift (`cross-view-nav-drift` for `state-generative-consistency`).

Static and live detectors **never** prove factual accuracy of business metrics, live telemetry status, or human comprehension — those remain `REVIEW` / `UNKNOWN` pending human verification.

See the worked specimen in [`web-example/ai-slop-demo/`](../web-example/ai-slop-demo/report.html).
