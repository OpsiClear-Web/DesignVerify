# Measurements

[DesignVerify](../README.md) · [Design guide](guide.md) · [Advanced release verification](release.md#verify-a-release) · [Constitution](constitution.md)

Measuring is one step of an audit. A measured failure can make a rule **failed**, but no measurement here makes a rule **verified**: that takes [recorded evidence](guide.md#verify-with-evidence).

| You have | Use |
| --- | --- |
| A page | [Inspect one page](#inspect-one-page), or [adapt a reference](#adapt-a-reference) and check the result |
| Competing designs | [Compare prototypes](#compare-prototypes) |
| A running interface | [Test moving targets](#test-moving-targets) |
| Coordinates, colours, timings or task results | [Measure layouts](#measure-layouts) or [test a composition](#test-a-composition) |
| A plan and matching records | [Check typed observations](#check-typed-observations) |

`audit` runs only the page check itself. To count any other result, record what you saw in the evidence file. A [release](release.md#verify-a-release) needs its own approved evidence.

## Inspect one page

You need [Google Chrome](https://www.google.com/chrome/) and [uv](https://docs.astral.sh/uv/), which supplies Playwright. Run these commands from the [current DesignVerify checkout](../README.md#use-the-command-line). From your own project, replace `uv run designverify` with `uv run --project /path/to/DesignVerify designverify`.

```sh
uv run designverify check https://example.com/
uv run designverify check record.html --json
uv run designverify explain color-contrast
```

The input is **one static HTML document**, not a crawl or a tour of a running application. Use UTF-8 and up to 4 MiB of HTML. By default, the checker accepts up to 32 stylesheets of up to 512 KiB and 32 fonts of up to 2 MiB each. If a page is larger, save the part you want to check as its own page.

- **Remote:** use a direct public HTTPS URL on port 443. The server must return uncompressed `200` responses: `text/html` for the page, `text/css` for same-origin stylesheets and a font type for same-origin fonts. The page and its files get 15 seconds in total. No credentials, cookies, private addresses or local servers. Redirects are blocked by default. Don't put private information in URLs.
- **Local:** pass a path to a regular `.html` or `.htm` file, not a URL. Its stylesheets and fonts have to be in the same directory or its subdirectories. If they are in a folder above, or the links start with `/`, name the site's folder with `--root`, for `audit` as well as `check`. Symbolic links, junctions and network shares aren't supported.
- **Both:** page scripts don't run. By default images aren't loaded; stylesheets and fonts load only from the page's own site or folder. The checker doesn't sign in, activate controls or submit forms. For a script-rendered view, inspect a representative static export and test the running interface separately. A blocked dependency can change what renders.

A static capture can wait up to two seconds for a simple CSS fade-in or slide-in to finish. It waits for the browser to complete the entrance; it doesn't force the last frame. An exit or an unrelated animation can prevent that wait. The reading describes the sampled state, not every frame of the transition.

Opt-in flags extend `check` beyond static flat-colour checks:

- `--pixels` samples rendered backgrounds such as gradients, CSS effects and the browser canvas (`color-contrast`, `audit: pixel-contrast`). When a page supplies no opaque backing, this measures the pixels behind the text in that rendering; it doesn't assume a white background. Text that depends on an omitted image stays unmeasured. If a loaded image covers the bottom of the letters, unobstructed ink above it can establish a contrast **FAIL**, never a pass. With `partial: true`, the rest still counts as unmeasured.

  **Find a failing stroke.** Only a direct **FAIL** can include `ink_witness` in JSON. The reported worst contrast can be lower than the witness `ratio` because the checker also samples backgrounds under partially painted letter edges. The witness marks a solid stroke pixel below the limit. It shows the original opaque `ink` unchanged and responds to black and white test fills. Hiding the ink reveals the `background` at that exact spot.

  In the `width` × `height` viewport screenshot at `dpr`, count `x` device pixels right and `y` down from the top left (0, 0). The scroll offsets `scroll_x`, `scroll_y` are in CSS pixels. For the fragment with the worst reading, `solid_pixels` counts solid stroke pixels and `below_pixels` counts those below the limit. One confirms a fault. Neither count measures coverage of the whole label or page. A missing witness isn't a pass.

- For a **public HTTPS page**, use `check URL --pixels --asset-plan FILE.json` to find missing stylesheets, fonts and images. The plan makes no extra requests, grants no permissions and doesn't change how the page renders. It goes in a **new local file**, not the normal report. Existing files won't be overwritten. Keep it private: exact URLs can include sensitive query strings.

  ```sh
  uv run designverify check https://example.org/ --pixels --asset-plan assets.json
  # After reviewing and approving the exact URL:
  uv run designverify check https://example.org/ --pixels --asset https://example.org/hero.webp
  ```

  In `asset-plan/1`, `candidates.stylesheet`, `candidates.font` and `candidates.image` list up to 32 eligible URLs in total, in that order. `truncated` indicates omitted candidates. `failed_grants` lists approved requests that failed, by the same groups. Add `--asset-plan next.json` on retry to review newly discovered URLs.
- With `check URL --pixels`, repeat `--asset URL` for up to 32 explicitly approved public, non-sensitive URLs (8,192 characters each, including the exact query string). Approval covers only that URL, not a host or dependencies. Neither asset option works with `--root` or `--live`. The same time limit applies.
  - Approved CSS: up to 4 MiB per file instead of 512 KiB, 8 MiB combined. Only a stylesheet can redirect, once, within **the stylesheet's origin**. Approve **both exact URLs** separately. An eligible unapproved destination appears in `candidates.stylesheet` in the next private plan without being fetched. Redirected CSS must be free of resource references and escapes.
  - Approved cross-origin fonts: `.ttf` (`font/ttf`) or `.woff2` (`font/woff2`) only. The server must return an uncompressed `200` with the matching MIME type and `Access-Control-Allow-Origin: *`. The file must match that format and decode in Chrome. The limit is 2 MiB per file and 8 MiB combined. The declared decoded size of a WOFF2 file must also fit the per-file limit.
  - Static PNG, JPEG or WebP: up to 2 MiB and 16 megapixels each, 64 megapixels total across painted images.
  - For `.svg` files (up to 512 KiB), the checker never renders the source markup, active content or external references. It can rebuild a drawing up to 16 KiB with only a `viewBox` for sizing and up to 64 direct paths with literal numeric path data and hexadecimal fills. Other supported SVGs, including those sized by plain numeric `width` and `height`, supply geometry only. Text that depends on missing paint stays unmeasured.
  - Check resource counts and missing-input notes. Approval doesn't guarantee a successful load. For successful grants, `asset_counts` counts the original stylesheet under `stylesheets`, distinct destinations under `redirects` and decoded files under `fonts`. Decoding doesn't prove which font drew the text. `verify-fix` won't silently reuse permissions or compare an asset-assisted report against an ordinary capture.
- `--live` runs page scripts, loads available local or same-origin images and includes pixel and accessibility-tree checks. It accepts local `.html`/`.htm` files, `http://localhost`, `http://127.0.0.1`, or public `https://` URLs.
- `--steps STEPS.yaml` (requires `--live`) replays uniquely named steps. Within a step the order is `click`, `fill` + `value`, `press`, `wait_ms`, then `wait_for`. The opening state, `initial`, is reserved and measured separately. Each step rechecks the rendered text, including any detected dark theme, the accessibility tree and visible images. Some checks, such as forced colours, run only on the opening view.

For a dynamic page, wait for a **visible element specific to the expected state** rather than guessing a delay. For example, save this as `steps.yaml` and use `check page.html --live --steps steps.yaml` on a trusted fixture. The first step waits without clicking:

```yaml
- name: catalog-ready
  wait_for: "#catalog .product"
- name: details-open
  click: "#show-details"
  wait_for: "#details .price"
```

After navigation and each step, live checks and UI extraction wait a bounded time for rendering to settle. `unsettled` marks a gap in that state. Even a stable view can change later: keep `wait_for` specific to the result, not a loading shell. Passive observation can catch short-lived notices and overlays that intercept hits during the observation window. An open dialog or a large layer alone doesn't prove obstruction.

An unsuccessful main-document response, including after an interaction, stops the live check. A successful response alone doesn't identify the right screen: check for sign-in prompts or fallback content. Blocked, failed or still-loading styles, scripts, fonts or media can leave **UNKNOWN** even if some text renders. Don't use fallback colours as evidence for an unavailable background. UI extraction also reports missing evidence such as a truncated tree or a visible frame it didn't inspect.

**Live checks can change server data.** Use only trusted builds you're authorized to test. The page's own scripts still run even without interaction steps.

- **Public HTTPS and localhost:** DesignVerify keeps passive checks but skips automatic keyboard, focus, pointer, form, tab and button probes. Unexercised keyboard interaction needs `REVIEW`. Use only explicitly authorized `--steps`.
- **Sandboxed local HTML files:** without `--steps`, automatic hover and focus probes sample control text, including nested labels over gradients, in states they can reach. A gradient change can also distinguish pressed feedback. This isn't coverage of every control or state. `--explore` on `ui`, `diagnose` or `verify-fix` is for exploratory clicks, not pixel measurements of each discovered state. It rejects HTTP(S) targets, including localhost. Even `ui --allow-destructive` doesn't override that restriction.

**Steps can run more than once.** With UI extraction enabled, `compare`, `diagnose` and `verify-fix` replay `--live --steps` in separate browser passes. Use isolated, repeatable fixtures. Never replay actions such as charging a card or sending an order against real services.

To isolate the text in the [chart review](../README.md#a-worked-example-which-chart), save this fictional record number on opaque white as `record.html`:

```html
<!doctype html>
<html lang="en">
<title>Demo record number</title>
<body style="background:#fff; color:#999999; font:400 16px Roboto, sans-serif">
<p>D-1042</p>
</body>
</html>
```

Run `uv run designverify check record.html`. Change only the ink and rerun for each row. The [home example](../index.html#sample) uses ordinary text, so compare the **unrounded** ratio with **4.5:1**, not the 3:1 large-text minimum.

| Ink on `#ffffff` | Ratio for display | Meets 4.5:1? |
| --- | --- | --- |
| `#999999` | 2.85:1 | No |
| `#777777` | 4.48:1 | No |
| `#767676` | 4.54:1 | Yes |
| `#555555` | 7.46:1 | Yes |

This isolates one colour pair. It doesn't test the slider, focus states or whether someone can [choose the right chart](guide.md#medical-ehr-which-chart).

### Interpret the findings

The [page checker](../tools/pagecheck.py) uses a fresh, headless Chrome session. It scrolls a 1280 × 800 CSS px window through the page, up to 40 overlapping screens, and [samples](../tools/pagecheck.js) the first visible fragment of each eligible text run and the boxes of native controls and common ARIA controls. [One engine](../tools/findings.js) judges the samples here and for HTML pasted into the [Audit page](guide.md#audit-a-page-in-your-browser). Results can differ because pasted HTML runs without linked files. Python repeats the flat-colour comparisons and stops if the two disagree.

By default, contrast requires flat colours and an explicit opaque backing. Colours in any CSS notation are read as Chrome paints them in sRGB. If the page's HTML or CSS mentions a colour scheme, the checker repeats the measurement with a dark preference. A theme switched by a class, an attribute or a script isn't found automatically: check a saved copy with that theme set.

A page gets two minutes. After that the check stops Chrome and reports an error. If the page itself is locked with `overflow: hidden`, only its first screen is measured.

At 320 × 800 it checks document overflow, text cut off by a box that hides its overflow, and text or controls pushed out of reach past the side. It also checks that the page has a language, a title and a viewport setting. Without `width=device-width`, phones lay the page out about 980 px wide and shrink it. One that switches off or limits zooming is reported too. While a stylesheet is missing, the narrow layout isn't judged. A file without `<!doctype>`, `<html>`, `<head>`, `<body>` or `<title>` counts as a section of a page, so its language, title, headings, phone setting and links within the page aren't judged either.

**It also reads the markup once,** for faults that need no judgement and some that do:

- controls, fields, images and frames without a name, and videos without captions
- ARIA roles and attributes that don't exist, roles without their state, and keyboard focus inside `aria-hidden`
- lists, table headers and heading levels that don't fit together
- links that lead nowhere, say only “here” or “more”, or differ from the words around them only by a faint colour
- a page that reloads or moves on by itself, a shared access key, blocked pasting and `tabindex` above 0
- controls that the keyboard reaches out of sight, unless a style shows them on focus, as with a skip link, or a visible label stands in for them, as with a tick box
- clickable non-controls without a button or link role or keyboard focus, controls covered by a fixed or sticky overlay, text clipped under WCAG 1.4.12 text-spacing overrides, and text clipped or overflowing at 200% font size
- borderless solid controls without a `@media (forced-colors: active)` fallback, stretched `img`/`svg` media diverging from intrinsic proportions, overlapping interactive controls, adjacent differently hued controls with nearly equal greyscale luminance, very bright body text on deep dark surfaces, and narrow `< 18 px` optical `chromostereopsis-pair` review on saturated red/blue text pairs (never a general chroma ban; spares AAA yellow/blue and large text)

These findings carry [Lighthouse's](https://developer.chrome.com/docs/lighthouse/accessibility/scoring) id in `audit`, or one of ours: `placeholder-only`, `broken-fragment`, `no-heading`, `focus-hidden`, `focus-obscured`, `text-spacing-clipped`, `text-zoom-clipped`, `clickable-non-control`, `forced-colors-boundary`, `media-aspect-distorted`, `peer-overlap`, `value-hierarchy-flat`, `dark-ink-halation`, `chromostereopsis-pair`, `pixel-contrast` and `autocomplete-missing`. The checker stays silent where it can't be sure, so another tool can report more: inside a shadow root, for a name that only a style hides or draws, for a list with a role of its own, and for an image 1 px wide.

Each screen measures up to 4,096 text runs and targets together and counts the rest. After the page, the checker goes through what scrolls by itself, such as a list in a dialog, in up to 12 steps. Text and controls that never come into view are counted too. These, and a page script that wasn't run, leave an UNKNOWN. `--touch` enables touch emulation and adds the [local target minimum](guide.md#can-a-compact-row-still-work) of 44 CSS px to the default pointer minimum of 24 CSS px. It doesn't select a phone, test gestures or tap the targets. Check computed accessible names, screen-reader behaviour and keyboard interaction separately.

**A control's size** is its box, or that of a picture inside it if that is larger. For a tick box or a radio button, its label counts too. The checker uses surrounding words on the line to identify a possible [inline exception](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html). Check the [actual context](#decide-what-to-change) before resizing. No control is sized while a stylesheet is missing, nor one that takes its size from a picture. To have that one measured, give the picture a width and a height.

By default the checker loads same-origin stylesheets and fonts, but no pictures or video. Text on a picture is UNKNOWN, as is text across a line or shape of an inline drawing, and so is text that could lie on one once the picture has its real size, such as a title placed over a photo. For a local page, stylesheets and fonts must sit in the page's own folder. If a built site links to them from its root, such as `/assets/site.css`, name that folder: `uv run designverify check dist/docs/index.html --root dist`. The text output of `check` also names files that a local page needs and that aren't there, such as a missing picture. The JSON doesn't.

| Status | What it tells you | Next step |
| --- | --- | --- |
| **FAIL** | A supported observation falls below its criterion, such as flat sRGB text below the applicable contrast minimum, or the markup has a fault, such as a button without a name. | Check the classification and scope, fix the applicable fault and repeat the measurement. |
| **REVIEW** | A possible symbol, a small target, a small link that may be in a sentence, horizontal overflow, cut or lost content, a page that phones shrink, an ARIA name without the visible words, text or a focus stop that nobody can see, field purpose or a keyboard question needs judgement. | Test actual hit areas, exceptions, reflow, form semantics, keyboard order and visible focus on the product. |
| **UNKNOWN** | The checker lacks a reliable observation, e.g. unsupported paint, missing resources, no samples or truncated coverage. | Resolve missing inputs or measure the affected state another way. Never substitute a pass. |

**A FAIL is scoped to the observation.** A missing language or title in a whole static document is a fault in the supplied HTML. A clear viewport instruction disabling zoom or limiting it below 200% is a fault in the declaration. Neither tells you what scripts will add or which limits a particular phone will enforce. Conflicting or unreadable zoom declarations leave UNKNOWN. Where a script could supply a control's name, a missing name remains REVIEW. Low contrast is REVIEW when the text may be exempt or its real colours aren't known:

- A run without a letter or digit, a control's only letter or a possible icon. In a static `check`, `observations.text_runs[].icon_ligature` means Chrome's DevTools Protocol (CDP) confirmed that a custom font rendered a multi-letter token as one glyph. Its purpose remains unresolved (**REVIEW**). Compare the ratio with **3:1** only if the symbol is essential to using the interface. A font declaration, name or `aria-hidden` establishes neither rendering nor purpose.
- A label used only by a disabled field, or text in a control with `aria-disabled="true"`, which alone doesn’t stop activation.
- Text of uncertain purpose hidden from assistive technology, and text shown only without scripts.
- Any text while a stylesheet is missing, including one on another host. The same goes for faults in the markup that a style could hide, but not for a missing language or title.

**Visible, meaningful text still counts.** `aria-hidden` doesn't exempt an active button's caption. A disabled field referencing the same label as an enabled one doesn't exempt that label. Check the accessible name and keyboard reachability separately, even when a control declares `aria-disabled`.

**Skipped text has no measured ratio.** A REVIEW for text out of sight is separate from skipped text in natively disabled controls. `observations.nonrendered_text` can show why particular text didn't render in the sampled light scheme: `display: none` on the element or an ancestor, or zero font size with no positive text area. This says nothing about whether the link works or passes contrast. Check the revealed state separately, for example with `open` on folded details.

**A button's paint is UNKNOWN only if Chrome draws the button.** Once the page sets a background, a border or a corner radius, its text is measured like any other.

**[Field purpose](../views/rules.md#rule-state-forms) is REVIEW only.** For each visible, editable, single-value `email`, `tel` or `password` input that passes the target hit check, `check` flags a missing, generic, invalid or implausible browser-readable `autocomplete` purpose. `webauthn` alone names no purpose. A field in a disabled `fieldset`’s first `legend` can still be enabled. The checker doesn’t examine labels or entered values for this finding. A plausible hint isn't a pass; native field paint remains independently UNKNOWN.

Check the label and whose data it requests: `type="email"` fits both your address and an invitee’s. [WCAG 1.3.5](https://www.w3.org/WAI/WCAG22/Understanding/identify-input-purpose.html) covers listed purposes **about the user** where the technology supports identification. For “Your email”, keeping the associated label and adding [`autocomplete="email"`](https://www.w3.org/WAI/WCAG22/Techniques/html/H98) is one option. This isn't a requirement on every field or a test of autofill or [combobox suggestions](https://www.w3.org/WAI/ARIA/apg/patterns/combobox/).

**The first line counts elements,** in the words of the Audit page: how many failed, need review or weren't measured. Then it gives the number of rules that weren't tested at all. If nothing failed but the page has scripts, it says “without the page's scripts”, because they may build most of the page. An element with two pieces of text counts once under each finding, and so does a fault of the whole page. Each element is named by its tag, its ID or first class and how its text begins, such as `button.x “×” × 3` for three alike. A control without text goes by the `alt` or label of what it holds. A long name ends at a whole word.

With `check --json`, read `scope`, `measurement` and `verdict`. The verdict is `failed` or `unverified`, never `verified`. The automated **measurement** describes the full run, including in `--summary`:

- `status` gives priority to `failed`, then `incomplete`, then `review`, otherwise `no_fault_observed`. Read `complete` separately: a measured failure and missing evidence can coexist. Complete means coverage of the selected checks, not that every rule or interaction was tested.
- `counts` counts findings, not unique elements. `gaps` describes missing evidence; `reviews` distinguishes unresolved questions from exempt or intentional cases. In `diagnose`, the combined counts include UI findings when enabled; `page_counts` keeps the page-only counts.
- For text and controls, divide the measured count by **measured + unmeasured**. Skipped text is separate. Full fractions don't rule out other gaps, such as missing scripts. With steps, each sampled state contributes to the totals even when repeated findings appear only once.

In the full report, `observations` includes measurements even without a failure. Locations use `where` and boxes (`x`, `y`, `w`, `h` in CSS px). Treat reports with names, live data or screenshots as potentially sensitive.

- `text_runs`: compare the unrounded `ratio` with `minimum_ratio` for the reported `criterion` (`text` or `large_text`). For `unclassified`, the minimum is `null`: resolve the run's role, state or missing styles first. Check `foreground`, `background`, `text_px` and `weight` to understand the measurement.
- `scheme` is `light` or `dark`. Dark runs include text that appears only in dark mode, or whose colours, contrast threshold or eligibility for review change.
- `targets`: compare both dimensions with `minimum_px`, which is `null` for a small link in a sentence. For a smaller box, `sampled_square` gives the side of a centred square whose sampled points, at most 4 CSS px apart, all hit the control, or `null`. This credits a hit area enlarged by a pseudo-element or a label. `hit: true` means one fully onscreen box with a hit at its centre. It doesn’t establish the clickable area.
- Some `targets` also have `label_bounds`, `text_px` and `label_alignment`. In the light rendering, the checker samples fully onscreen buttons (including `role="button"`) hit at the centre with one simple horizontal text run. A browser `Range` measures a text fragment, **not painted ink**. The [vertical offset](#check-a-button-label) is a REVIEW prompt, not a failure. No measurement means no conclusion, for example for icons, multiple runs, transformations or unavailable resources.

`counts` summarises text runs, targets and findings by status. `text_unmeasured` counts visible text runs that were found but not measured, `text_skipped` hidden and disabled ones, and `targets_unmeasured` the controls that weren't sized. Each entry in `findings` identifies `status`, `rule`, `where`, `observed`, `expected` and `next`, and `audit` where it isn't a measurement. One that covers several elements lists them in `places`, where text has a place of its own, and `count` is the number of elements. `unless` names what is missing and could still put a fault right: `scripts`, `styles` or `shadow` (a component's hidden contents). Look up the rule ID in `rules` for sources and a remedy. `looks` lists the [looks](#read-the-looks) that the page plainly has.

`check`, `decompose` and `compose` exit **1** for any measured FAIL, including alongside UNKNOWN; **2** for UNKNOWN without FAIL or an input, file or browser error; **0** otherwise. REVIEW may remain at exit zero. A written file isn’t a verdict.

**Regression filtering:** with `check --baseline previous.json`, `findings`, the top-level `counts` for FAIL / REVIEW / UNKNOWN and the check exit code refer to new findings only. `measurement` and `verdict` still describe the full run. Exit zero can hide old failures or gaps. Filtering an `audit` doesn't change the evidence ledger's verdict.

### Decide what to change

In `check --json`, each entry in `findings` keeps its measured `status`. Read `disposition` with `disposition_reason` to see how the checker interpreted **that observation**, not the whole rule or the designer's motives.

| `disposition` | `status` | What to do |
| --- | --- | --- |
| `violation` | `FAIL` | Locate the fault and fix its cause. If you dispute the classification, show the counterevidence and repeat the check. |
| `exempt` | `REVIEW` | Preserve the case covered by a specific exception. Check other states and requirements separately. |
| `intentional` | `REVIEW` | Evidence supports a deliberate arrangement. Preserve it while testing what the measurement cannot settle. |
| `unresolved` | `REVIEW` or `UNKNOWN` | Name the missing observation or judgement and get it before changing the design. |

For **every rule and example**, use `uv run designverify explain RULE_ID` to check when it applies, its [tier](constitution.md#epistemic-tiers), level, exceptions and test. Read Do/Avoid pairs, variants, screens and journeys for the task and consequence, not as templates. A local `should` may yield to a documented trade-off. Intent alone never overrides an applicable `must`.

- **Grey button:** [inactive controls](../views/examples.html#shop-state-disabled-reason) are excepted from [text](https://www.w3.org/TR/WCAG22/#contrast-minimum) and [non-text](https://www.w3.org/TR/WCAG22/#non-text-contrast) contrast minima only while inactive. Check native state and actual keyboard and pointer behaviour. Grey paint or `aria-disabled="true"` alone proves nothing. Check the enabled button and the explanation of what unlocks it separately.
- **Muted text:** keep the hierarchy, but meet the applicable contrast minimum for secondary text, instructions and placeholders. A watermark is decorative only if it conveys nothing needed.
- **Spacing and overlap:** a generous gap may separate groups; a badge may belong on an icon. Check ownership, clipping, focus and hit areas after reflow and text enlargement before closing the gap or moving the badge.
- **[Inline targets](../views/examples.html#shop-state-target-size--inline-link):** a link in a sentence can stay small. An independent refund action doesn't inherit that exception from `display: inline`. Test actual hit areas, neighbours and supported inputs against the [applicable floors](guide.md#can-a-compact-row-still-work).

Record your decision and evidence **alongside** the raw report. Neither an exception nor a justified choice erases a finding, changes counts or verifies a rule. A screenshot cannot establish behaviour; a successful action cannot establish comprehension. Get a trace or human trials as the [proof ceiling](constitution.md#three-layer-architecture) requires. After a change, remeasure the same states and check that the intended distinction still works.

### Recheck a fix

Keep the original page **and its dependencies** separate from the edited build. For a proposed fix, whether human- or AI-written, measure both under the same conditions:

```sh
uv run designverify verify-fix new/page.html --before-page old/page.html --pixels --json
```

Visual comparison is required by default. `--pixels` adds contrast sampling; it doesn't turn on the comparison. Read `visuals` for the initial view and every named step, in light and any detected dark scheme. Each pair of screenshots must decode. The comparison counts changed pixels in the shared top-left region, not unmatched edges or content outside the captures. A zero difference can accompany a repaired accessible name; a large difference doesn't prove improvement.

A lower count alone doesn't prove a repair. A successful check needs comparable measurements, no remaining automated failures and no automated regression. Check new failures, unresolved reviews and coverage gaps even if other findings disappeared. `verify-fix` matches the affected element in the same state and scheme. A unique HTML `id` can help across a reorder, but reusing the ID on different content isn't enough. Without an ID, the checker looks for a unique fingerprint from evidence such as text or a control name.

For example, repainting “Amount due” can resolve a contrast fault. Hiding or removing it, substituting a different paragraph or disabling the action doesn't show that the original text became readable. If a working link changes destination or a scripted click stops producing its observed effect, recheck the task before taking credit for a visual fix. Include a specific `wait_for` when a step should reveal a particular result.

**Saved JSON is diagnostic only.** `--before before.json` can reveal regressions, but even a full, unfiltered report lacks the paired images and cannot establish a fix. MCP `verify_fix` takes exactly one source: use `before_target` to remeasure, or `before_path` or `before_report` for diagnostics. A saved `measurement.settings` or steps fingerprint never authorizes replay. Supply `--live` and authorized `--steps` explicitly for live comparisons on both builds.

An ambiguous match stays **unverified**. Fingerprints compare observable features, not the underlying code or intent. An indistinguishable replacement can still match; a legitimate rewrite may require a new baseline. Only `clean` and `converged` exit zero. Neither replaces an independent [audit](guide.md#verify-with-evidence).

### Read the looks

After its findings, `check` names any [look](guide.md#check-a-claimed-look) that the page plainly has, with what shows it: glass, monochrome, dark or soft. It doesn't guess at the other looks, because a page can be flat or dense by accident. [`audit`](guide.md#verify-with-evidence) holds any look that the brief claims to its rules: a failure counts, and anything it couldn't tell is UNKNOWN.

**When does a colour count?** From an OKLCH chroma of 0.02. Below that, the text and lines that Tailwind, Open Color, Material, Carbon and Radix call grey still have some. A plain fill from 0.01 counts only if it covers at least 1% of the page and another such fill differs from it by 0.02 or more in OKLab. So two pale halves are two colours, and a page that is pale blue all over is one. It is never called grey. A page in a strong colour isn't named dark, nor is a layer named glass that hides more than 90% of what is behind it.

The [look engine](../tools/lookcheck.js) reads the page as it opens at 1280 × 800, without scrolling. It works from styles and boxes, not pixels, and repaints the page in 4 px squares. That tells it what can pass behind a see-through layer, which no screenshot shows. The areas of text, icons and shadows are estimates.

**How well does it tell monochrome?** On 340 rulebook samples drawn at random, it agreed with a pixel count on 94%. Most misses sat close to the limit of 0.1%, where smoothed text can tip a page either way. So `audit` asks about an unclaimed monochrome look only below half that limit.

**It can't see everything.** It doesn't read inside pictures, canvases or embedded pages, and says so. It reads the colours of inline drawings and estimates their areas. If the page has scripts, which `check` doesn't run by default, the sentence starts with “Without its scripts”. Blending, unusual filters and emoji leave their area unknown. Menus and dialogs count only if they are open. It stops after 10,000 elements or 19,200 px. If it read less than half of the page's area, or a stylesheet didn't load, it says nothing about the look of the whole.

### Compare prototypes

Use the same [brief](guide.md#get-a-design-brief), inputs and measurement settings for two to six HTML variants:

```sh
uv run designverify compare a.html b.html --for brief.yaml --report compare.html
uv run designverify compare a.html b.html --for brief.yaml --json --summary
```

The report keeps incomplete variants visible. Only variants with **complete coverage of the selected checks**, including any UI extraction, compete for the Pareto frontier. UNKNOWN, unmeasured text or controls, or an incomplete capture exclude a variant. A variant drops out if another complete one has no more `FAIL`, adverse AI-slop or unresolved `REVIEW` findings in any category and fewer in at least one. The frontier can be empty or include failures. This is not a quality score or an audit verdict.

AI-slop counts against a variant only for `FAIL` or unresolved `REVIEW`. The totals still include reviews with evidence of an intentional design or exemption. The rule matrix highlights differences in review breakdown even when both cells say `REVIEW`. An exemption is not a pass.

| Exit | Meaning |
| --- | --- |
| 0 | At least one complete variant has no automated `FAIL`. |
| 1 | Every variant has at least one automated `FAIL`. |
| 2 | The only variants without `FAIL` are incomplete, or the input or run failed. |

Resolve missing observations and repeat the comparison before choosing a direction. Have an independent checker [audit the finished design](guide.md#verify-with-evidence).

### Adapt a reference

**In the browser**, [Audit a design](guide.md#audit-a-page-in-your-browser) accepts static HTML in UTF-8, up to 4 MiB. It refuses a page with more than 20,000 elements and pieces of text. It measures a filtered preview without scripts, images, web fonts or linked stylesheets.

**On the command line**, use `decompose` for a public HTTPS page or a file with [supported stylesheets](#inspect-one-page). To try it locally, return `record.html` to `#999999`. Keep the same layout, but this time help someone find a library hold:

```sh
uv run designverify decompose record.html --out pattern.json
```

Expect **FAIL** on the **source** (2.85:1 against 4.5:1, exit `1`). A usable template is still saved. Open `pattern.json` and fill the two blanks in `content`, leaving `lang`, the item’s `node` number and the rest of the file intact:

| Field | New value |
| --- | --- |
| `content.title` | `Library pickup` |
| `content.items[0].text` | `Find your hold on shelf B-17.` |

```sh
uv run designverify compose pattern.json --out pickup.html --json
```

`compose` adapts the layout for reflow and replaces the faint ink. Compare the reported adjustments with `observations`: Chrome measures **`pickup.html`**, not a prediction from the template. Does the new ratio reach 4.5:1? Open the page at a narrow width. Can you still find B-17? After hand edits, rerun `uv run designverify check pickup.html`.

Both commands accept `--touch` and `--json`; the report is separate from `--out`. Use new local output names each time: existing files aren’t overwritten.

`compose` also accepts optional utility presets from [presets.py](../tools/presets.py). These are **composition choices, never audit rules**, and every preset preserves AA contrast, safe dark-mode ink luminance, and zero small red/blue chromostereopsis pairs while printing ungraded descriptive telemetry (`scale_ratio_achieved`, `min_contrast_ratio`, `horizontal_centroid_offset`):

- `--preset`: `editorial-golden`, `swiss-symmetric`, `high-contrast-dark`, or `balanced-complementary`
- `--scale`: `preserve`, `minor-third`, `major-third`, `perfect-fourth`, `augmented-fourth`, or `golden`
- `--composition`: `flow`, `thirds`, `golden`, or `symmetric`
- `--harmony`: `preserve`, `monochrome`, `complementary`, `analogous`, `triadic`, or `dark-safe`

- **Permission and privacy.** Use only pages you may inspect and adapt. `decompose` has the same [input limits](#inspect-one-page) as `check`. It saves measured boxes, style values and inferred groups, not the original text, destinations, markup or CSS. Blank content doesn’t anonymise a distinctive layout or brand. Review before sharing.
- **Coverage.** The template samples at most 128 nodes in the 1280 × 800 viewport. Check `omissions` for fields, media, offscreen content, unsupported paint or structure and limits. With no usable content, there’s no template. Rebuild missing parts separately.
- **Fresh content.** Use UTF-8 JSON (up to 1 MiB). Set `lang` for your text, fill the title and every `text` with plain words, and supply each `href` with a public HTTPS destination or `#block-N` for another existing node number. Captured actions become links. The standalone HTML has no scripts and can’t reproduce a purchase, save or other application behaviour.

## Test moving targets

Use a running test build with scripts, real assets and disposable data. Neither `check` nor the [stable keyboard traversal](release.md#capture-a-browser-case) shows what happens between aiming and activating. Record a DevTools Performance trace with screenshots, starting before navigation.

1. **Cold load.** At narrow and wide widths, [disable cache and throttle the network](https://github.com/emilkowalski/skills/blob/main/skills/fix-layout-shift/SKILL.md). Watch without input through late arrivals. Delay one resource at a time: compare fallback and final fonts, empty and loaded media slots. Trace a displaced control to what changed above or beside it. Try [reserving the image’s aspect ratio](https://github.com/vercel-labs/agent-skills/blob/main/skills/web-design-guidelines/references/command.md#images) and repeat under identical conditions.
2. **After settling.** Delay a validation response. At aim, log the intended control ID, its viewport rectangle and the pointer point in CSS px. Let the response arrive, then click at that point without re-aiming. Record times, the rectangle at activation, the [actual recipient and effect](../views/rules.md#rule-state-target-placement) (including misses), not just a box hit. Track [peak edge movement](../views/rules.md#rule-state-component-states) between frames and [focus or scroll changes](../views/rules.md#rule-state-no-focus-stealing) during the update.
3. **Interrupt.** [Repeat, reverse or cancel](https://github.com/emilkowalski/skills/blob/main/skills/interrupt-ui/SKILL.md) a transition early and late. Inspect slow playback for jumps, then retry at normal speed. Deliver stale replies last. Check the [latest action](../views/rules.md#rule-time-interruption) takes effect without waiting for animation. Replay with [reduced motion](https://github.com/emilkowalski/skills/blob/main/skills/emil-design-eng/SKILL.md#prefers-reduced-motion) on and switch it on mid-transition. Compare focus, accessible state, available actions and result with the [instant update](#motion-and-reversal).

Keep misses even when [Cumulative Layout Shift](https://web.dev/articles/cls) is zero. CLS excludes shifts within 500 ms of discrete input such as a tap or keypress, not continuous scrolling. A transform can move a target without a layout shift. A load-only lab run can miss later changes that field data covers across a visit.

## Measure layouts

The remaining commands are **source scripts**. Run them from the repository root. They read supplied records, not pages. Use `--profile NAME` to select a profile instead of [default](../profiles/default.yaml). Only `--verify` and `formal.py` here require the [pinned Lean toolchain](../lean-toolchain) via [elan](https://github.com/leanprover/elan) or `lean` on `PATH`. See [what Lean proves](guide.md#what-lean-proves).

Start with the [worked example](guide.md#read-layout-diagnostics). Use distinct file stems. Set `direction` to `rtl` for right-to-left layouts (default `ltr`). Duplicate keys and non-finite numbers are errors.

### Check a button label

A large enough target can still have a caption pinned to its top edge. For a **single-line action intended to be vertically centred**, add `label_bounds` to its item. Supply exactly `x`, `y`, `w`, `h` for the uncut label rectangle. Use the same viewport origin and CSS px as the button, with `y` increasing downwards. Convert native device pixels to logical units first. Use finite numbers and positive dimensions. Omit the field for an unmeasured or inapplicable label; `interactive` alone does not declare one.

Save this example as `toolbar.json` and run `uv run tools/design.py examples/editor.yaml --layout toolbar.json --json`:

```json
{
  "viewport": {"w":800,"h":600},
  "items": [{
    "id":"compare", "interactive":true, "x":50,"y":100,"w":120,"h":40,
    "text_px":16, "weight":400, "foreground":"#000000", "background":["#ffffff"],
    "label_bounds":{"x":80,"y":103,"w":60,"h":14}
  }]
}
```

Read [`type-optical-centre`](../views/rules.md#rule-type-optical-centre) in `layout.metrics`. The top gap is 3 CSS px, the bottom gap 23. `offset_px = (bottom_gap_px − top_gap_px) / 2` is **+10**: positive above the centre, negative below. Change the label’s `y` to `113` and both gaps become 13.

- `tolerance_px` is the larger of **1 CSS px** (a pixel of rounding allowance) and **one eighth of `text_px`** (use label height if the font size is unavailable). This local heuristic scales with the type, not empty space in a tall button. Here it is 2 CSS px, inclusive. It only prompts you to look: the rule allows the ink itself 1 CSS px, or a twentieth of its height if that is larger.
- An offset beyond that band or a label extending past **any** edge gives `review` in `layout.findings`. Check for clipping even when the centres coincide. Touching an edge is allowed. Horizontal centring is not required.
- `within` describes only the supplied geometry. Use measured ink bounds where possible, including marks and descenders. A native line box or browser text fragment is a proxy: inspect the actual rendering at each scale. A centred wrapper or a rectangle already cropped to the button can hide the problem.

`--verify` replays containment, the signed midpoint difference and the range comparison on the supplied numbers. It doesn’t prove the tolerance, label ownership, absence of clipping or perceived centring. These diagnostics aren’t release evidence.

### Check a canvas capture

Add `canvas` to a layout to find a graph that opens without names, a lost label or a covered card. Save this example as `frame.json` and run `uv run tools/design.py examples/editor.yaml --layout frame.json --json`:

```json
{
  "viewport": {"w":1360,"h":860},
  "canvas": {
    "bounds": {"x":300,"y":80,"w":767,"h":700},
    "initial_fit": true,
    "nodes": [{"id":"encode","x":820,"y":600,"w":160,"h":60,"rendered":"encode_png"}],
    "minimap": {"x":900,"y":640,"w":150,"h":120},
    "roles": [{"id":"left","expected":"A · Baseline","rendered":""}],
    "details": [{"id":"find","expected":"Ctrl+P","rendered":"Ctrl…","required_px":45,"available_px":50}],
    "quantities": [{"id":"calls","expected":"36","rendered":"×36"}]
  }
}
```

Expect three `review` entries in `layout.findings`, with `check` set to `minimap`, `roles` and `details`. Findings don’t change the exit code: read them.

- **`rendered` is what the capture shows**, including any ellipsis, never the label the program meant to draw. Use `""` only for text observed to be absent. Omit the field if you didn’t measure it: the ID goes to `unknown`, not to a pass.
- `expected` must appear whole. `×36` keeps `36`; `136`, `36k` and `36…` don’t.
- Every series is optional. All boxes share the viewport origin. `bounds` is the visible canvas and defaults to the viewport; nodes outside it are only counted in `offscreen`.
- `initial_fit` marks the opening view of a **nonempty** graph. `blank` is true when that view is fully measured and shows no names.
- In a node, `summary` holds an observed replacement for the name, such as a count. Record it whenever one is drawn: it keeps a node with no name out of `missing`. Set `kind` to `group` for an expanded container, which the minimap may cover. Use `"minimap": null` if it was observed hidden.
- To check the [zoom floor](../views/rules.md#rule-type-zoom-floor), add the profile type `role` and `slot_px`, the size the renderer would use before falling back. Expect detail from the first adequate slot and a summary below it.
- A shortened detail is a finding if it would have fitted or the free width is unknown. If it didn’t fit, it appears only in `missing`.

`--verify` doesn’t cover these comparisons.

### Raw observations

Record the **raw values** behind each claim. Use stable IDs for controls, samples and events. For text, supply size and weight even when you expect the higher contrast minimum. Omitting `text_px` classifies a cue as non-text, not unknown text. If a colour is missing, the contrast share is unknown, even if some pairs can be measured.

| Measured rule | What to capture |
| --- | --- |
| `color-contrast` | `items` with `id`, `x,y,w,h` inside the viewport, `foreground` and a `background` array of colours (`#RRGGBB` or `#RRGGBBAA`) from opaque base to top layer. Include `text_px` and numeric CSS `weight` (1–1000 inclusive) for text; omit `text_px` for UI. Contrast uses composited colours. |
| `time-command-speed` | `events` such as `{"id":"save","kind":"command","outcome":"completed","ms":182}`. |
| `time-direct-manipulation` | `events` of **both** kinds, `frame` and `input`, with `ms` but no `outcome`. |
| `state-undo-over-confirm` | `actions` with unique `id`, distinct `before` and `after` state objects and the [approved safeguard](#actions). |
| `type-glyph-distinct`, `state-action-labels` | [Trials](#trials) for `legibility` and `predictability`, respectively. |

**For an approved release only:** put the applicable raw values, not scores or the whole example layout, in the [artifact's `proof`](release.md#rule-and-scenario-evidence). Use each approved ID exactly once per series, nonnegative milliseconds and, if supplied, a `viewport` matching the case. Browser contrast comes directly from [approved runtime evidence](release.md#runtime-evidence), not a separate proof or `designverify check`.

### Timing

Define the intended effect and cutoff first. Give events unique IDs per kind; only standalone diagnostics allow missing event IDs. Record **every invocation**, including errors and timeouts. Omitting a planned row invalidates release proof.

- `command`: measure from invocation until the effect (`completed`), terminal error (`failed`) or cutoff without a result (`unfinished`). For Save, verify the saved data, not a spinner, [next paint](https://web.dev/articles/inp) or acknowledgement. A log cannot authenticate that effect. Only successful completion in **400 ms or less** counts. A 50 ms error, late completion or unfinished command stays in the denominator. `command_misses` separates `failed`, `late` and `unfinished`.
- `frame`: at most `1000 / refresh_hz` ms.
- `input`: input-to-display lag **below** 50 ms.

The command and input budgets are [local policy](../tools/policy.py), not universal thresholds.

### Actions

Compare snapshots exactly, including types. For a release, approve each ID in `case.expected.actions` before collection.

- **Undo:** use `"undo"`. `restored` must equal `before`.
- **Two editors:** approve a [write plan](#concurrent-undo) instead of a mode string. Standalone diagnostics reject concurrent actions: snapshots alone cannot show independence.
- **Irreversible action:** approve an object, e.g. `"remove": {"mode":"confirm","target":"Atlas","loss":"all files","control":"delete-project"}`. Capture the rendered text, explicit activation of that affirmative control and subsequent commit to the same target.

Example `actions` row:

```json
{
  "id": "remove", "before": {"projects":["Atlas"]}, "after": {"projects":[]},
  "target": "Atlas", "loss": "all files", "control": "delete-project",
  "confirmation": "Delete Atlas and all files?", "intent": "activate",
  "confirmed_ms": 40, "committed_target": "Atlas", "committed_ms": 80
}
```

Match `target`, `loss` and `control` exactly. The text must name target and loss as distinct, non-overlapping whole terms, including case. Require `confirmed_ms < committed_ms`. Showing the dialog, dismissing it or taking a default is not consent. Verify the safeguard and actual control independently; standalone diagnostics do not authenticate the inventory.

### Concurrent undo

This check requires an [approved release case](release.md#case-profile-and-expected-observations), not a standalone layout. Approve **every write in order**, first `local`, then `remote`. A `path` is a nonempty list of nonblank object keys. Treat arrays and replaced or removed records as whole values; don’t mix parent and child paths. Assign one stable `unit` ID per path.

Group dependent fields in the **same conflict unit**, even under different parents. Starting with dates `(10,20)`, changing the start to `1` and then the end to `5` must not produce `(10,5)` on undo. Approve both dates as one unit. Review the grouping and outcome against product constraints; the checker cannot infer either from field names.

**Disjoint units:** undo only the local edit. Keep all other state, including remote additions and deletions. Example action plan:

```json
{
  "mode":"concurrent",
  "local":[{"path":["node","x"],"unit":"position"}],
  "remote":[{"path":["node","title"],"unit":"caption"}]
}
```

**Any shared unit:** use `resolve`. Approve a resolution control and an exact, domain-valid `resolved` state. No automatic overwrite. Independent edits still follow the disjoint rule. Example `expected.actions` entry:

```json
{
  "rename": {
    "mode":"resolve", "control":"merge", "resolved":{"note":"AB"},
    "local":[{"path":["note"],"unit":"text"}],
    "remote":[{"path":["note"],"unit":"text"}]
  }
}
```

In both modes record:

1. `before`, `after` (local save), `concurrent` (second editor’s last save), `restored` (committed undo or resolution) and `reloaded` (fresh read, equal to `restored`).
2. Each writer’s ordered changes with `path`, `before` and `after`. Omit `before` on creation or `after` on deletion **only**; `null` is a value. Plan and capture both writes if the second editor changes `x` from `1` to `2` and back to `1`. Each change must join its neighbours and agree with the snapshots. Check completeness independently against the real write history.

For `resolve`, also record the saved state when undo stops (`blocked`, unchanged from `concurrent`), both versions shown for comparison and explicit activation of the approved control. Require `conflict_ms < activated_ms < committed_ms < reloaded_ms`. Example `actions` row:

```json
{
  "id":"rename", "before":{"note":""}, "after":{"note":"A"}, "concurrent":{"note":"B"},
  "local":[{"path":["note"],"before":"","after":"A"}],
  "remote":[{"path":["note"],"before":"A","after":"B"}],
  "blocked":{"note":"B"}, "shown_local":{"note":"A"}, "shown_remote":{"note":"B"},
  "control":"merge", "intent":"activate", "conflict_ms":200, "activated_ms":1270,
  "committed_ms":1340, "reloaded_ms":1920, "restored":{"note":"AB"}, "reloaded":{"note":"AB"}
}
```

### Trials

These are literal-answer measurements for [`type-glyph-distinct`](../views/rules.md#rule-type-glyph-distinct) and [`state-action-labels`](../views/rules.md#rule-state-action-labels). Use `measure.py` with layout records, not `formal.py` with a trace. Correct accounting can't establish recruitment quality or what people understood.

Supply `study` (protocol ID), `trial_plan` (series → list of unique trial IDs) and `trials` (series → array of rows, one per planned ID). Each row has `id`, `participant`, `expected` and `observed`. Compare strings exactly, including case and spaces. Keep misses and failures.

| Series | `expected` | `observed` |
| --- | --- | --- |
| `legibility` | Approved displayed string | Unassisted transcription or `null` for no response |
| `predictability` | Prediction or `null` for no prediction | Actual outcome, which must match the approved answer |

For predictability, record `predicted_ms < acted_ms <= outcome_ms`. With no prediction, use the cutoff as `predicted_ms`.

For release, include only the rule’s series, the approved `context` and the [planned answers and assignments](release.md#2-approve-the-plan). Omit trial fields from other proofs.

## Test a composition

Predict a failure for **one task, state, viewport and input method**. Then inspect `layout.metrics` and compare [messy](../examples/messy.json) with [tidy](../examples/tidy.json):

```sh
uv run tools/design.py examples/editor.yaml --layout examples/messy.json --verify --json
```

Supply `viewport` and at least two distinct IDs from `items` in `composition.items`. Select only items competing in this view. These [checks](../tools/composition.py) ask different questions; don’t combine them into a score.

| Given | Check | What to challenge |
| --- | --- | --- |
| Equal weights, box centres `xᵢ` and viewport width `W > 0` | Horizontal displacement `(mean(xᵢ) − W/2) / W`; likewise for height. | Centred groups can have ambiguous gaps. The calculation cannot assign visual weight to a face, a warning or a blank region. |
| The same opaque ink on two composite grounds | Flag identical ink with different surrounds. Compare simultaneous and successive presentations separately. | Equal tokens need not look alike; different grounds need not cause a noticeable difference. |
| Lower `rank` means higher intended priority | Flag a rival matching or exceeding the higher priority item’s text size, weight and foreground contrast on **all three**. | Isolation, alignment or meaning may still guide people. Compare target search with and without similar distractors. This is not a salience or eye-tracking model. |
| One comparable role and visual form per item | Look for one form used for different roles and one role split across forms. | A deliberate exception may help recognition. Recheck with labels and interaction restored. |
| `O` = actions offered, `S` = actions suggested before use | `O ∖ S` are unadvertised; `S ∖ O` are false promises. Agreement requires both differences empty. | A control may look draggable but only support a tap. Check execution separately from prediction. |

For the last two checks, key `composition.cues` by **every selected ID**. Supply `form`, `role` and the lists `offers` and `signals`, each containing distinct action names or empty. Set `interactive` on each item to `true` exactly when `offers` is nonempty. Observe the two lists independently; don’t copy the implementation. Changing the input method can change both.

`--verify` replays finite geometry, centroid, set and numeric comparisons using [Lean predicates](../DesignVerify.lean). Certifying that a predicate is **false** validates a calculation, not the design. Check coverage, role judgements and experimental controls separately. Try to disprove your prediction with the people and access methods that matter. See the [whole-task example](guide.md#test-a-composition-not-a-doctrine).

### Can you remove a feature?

Name one feature in `ablation.removed`. Before comparing, map each case ID in `ablation.tasks` to a nonempty list of required facts, actions and recovery cues. Keep tasks, content and conditions matched. In **both** `ablation.with` and `ablation.without`, record each planned case once with `available` (distinct IDs), `completed` (boolean), `errors` (count) and `ms` (elapsed time). Include interrupted, failed and narrow-screen attempts.

For every case, require completion and `required ⊆ available` in both arms. Test the simpler option further only if neither errors nor time increases in **any** case. In the messy example, `reset` takes 550 ms instead of 940 ms but loses `clear-filters` and fails. A faster average cannot compensate for a missing recovery path.

Missing or incomparable observations do not support a choice. Single timings cannot establish equivalent performance. Repeat with representative users, counterbalance order and report uncertainty. Reopen the decision if a new task, medium or user need reveals a loss. The preference itself is not a theorem.

### Task experience

The optional `experience` record describes one goal in context ([ISO 9241-11](../views/evidence.md#evidence-iso-9241-11), [HEART](../views/evidence.md#evidence-heart-goals)). Read the summary in `measure.py` or `design.py --layout` (`layout.experience` in JSON). It is not release `proof`.

Reuse the top-level `study` ID. Define success, start and cutoff first. In `experience` supply only `goal`, `cohort`, `window` (nonblank strings), `planned` (nonempty list of unique opaque assignment IDs) and `attempts`. Preassign one opportunity per person, without names; IDs cannot verify this. Supply exactly one attempt per assigned ID, with only:

- `id` and `outcome`: `unaided`, `assisted`, `delegated` (an approved proxy achieved the goal), `failed`, `abandoned` or `unobserved`.
- `ms`: whole nonnegative milliseconds to outcome or cutoff.
- `satisfaction`: optional local question “How satisfied were you with this attempt?”, integer 1 (very dissatisfied) to 5 (very satisfied). Use `null` for missing values, for **both** `ms` and `satisfaction` when `unobserved`.

Time totals cover only timed attempts within each outcome. Read rating frequencies and answer counts against assignments in that outcome. In the synthetic messy example, 2 of 8 answered: one unaided and one assisted completion, both rated 5. No failure or abandonment supplied a rating. Track eligibility and invitations separately: missing answers cannot establish who was invited, a response rate or [nonresponse bias](../views/evidence.md#evidence-survey-nonresponse).

## Check typed observations

Use [formal.py](../tools/formal.py) to compare planned and observed records. Agree on the task, units, eligible records and expected behaviour **before** collection. Choose an adopted [rule](../views/rules.md) whose `model.via` in [rules.yaml](../graph/rules.yaml) matches a [row format](#row-formats) below. The catalogue selects the check; submit no type, theorem or verdict. Rules without a model and models for other inputs don't accept standalone traces.

For example, track orders **tied on unchanged sort keys** across a refresh. Save the reference order as `PLAN.json`:

```json
{"state-sort-stability":{"refresh-open":{"before":["O-12","O-31","O-42"]}}}
```

Save the observed order as `OBSERVED.json`:

```json
{"state-sort-stability":{"refresh-open":{"after":["O-12","O-55","O-42"]}}}
```

```sh
uv run tools/formal.py PLAN.json OBSERVED.json
```

| Exit | Meaning |
| --- | --- |
| `0` | Every supplied sample satisfied its check. Here O-12 still precedes O-42. |
| `1` | A valid observation fell short. Reversing those two orders gives this result. |
| `2` | Unusable input or verification failure, including compiler or audit failure. |

On `0` or `1`, inspect `rules` by ID in the JSON result for `samples`, `satisfied`, the claim, assumptions and open questions. The example says nothing about why O-31 disappeared, whether keys stayed tied or whether the UI shows sort direction.

### Row formats

Both files are nonempty UTF-8 JSON objects: **rule ID → sample ID → row**. Match both sets of keys exactly, including case. Use nonblank string IDs, no duplicate keys or extra fields and finite numbers, not booleans, for quantities. Use synthetic or redacted data. Below, brackets denote arrays and `ID` is a stable identifier, not a display label.

| `model.via` | Plan row | Observed row | Prerequisite and limit |
| --- | --- | --- | --- |
| `projection` | `{source:[ID], hidden:[ID]}` | `{visible:[ID]}` | Nonempty source, hidden subset, distinct IDs per list. Visible membership must equal source minus hidden. [Required inventories](#required-inventories) allow no hiding. Ignores order and actual visibility. |
| `order` | `{before:[ID]}`; for `state-consistent-help` add `help:[ID]` | `{after:[ID]}` | Distinct IDs per list, at least two survivors. Compare shared IDs only; for [consistent help](#consistent-help) compare only pairs involving a planned help mechanism. |
| `partition` | `{affected:[ID]}` | `{success:[ID], skipped:[ID], failed:[ID], retry:[ID]}` | Account for every affected ID once in exactly one outcome; start with a nonempty set. Retry only failed IDs. Does not establish actual effects. |
| `preserve` | `{before:{key:value}, keep:[key], omit:[key]}` | `{after:{key:value}}` | Nonempty reference; keys and opaque values are nonblank strings, never secrets. Divide all keys once between keep and omit. Retain exactly the kept pairs. `time-motion`, `space-soft-keyboard` and `state-no-focus-stealing` require every key kept and `omit:[]`. |
| `transition` | `{start:ID, end:ID, edges:[[from,event,to]], events:[ID]}` | `{steps:[[from,event,to]]}` | Supply allowed edges and a nonempty event sequence. Steps must follow it exactly, including repeats, join continuously and use only allowed edges from start to end. Encode relevant state explicitly; order isn’t duration. |
| `edit` | `{text, boundaries:[offset], start, stop}` | `{result}` | Strings with zero-based Unicode code-point offsets. Supply independently determined, strictly increasing boundaries from 0 through text length. Delete exactly one cluster between adjacent offsets `[start,stop)` and preserve the rest. No segmentation inference. |
| `range` | `{min, max}` except [two fixed limits](#fixed-limits) | `{values:[number]}` except those two checks | Ordered, inclusive bounds in one unit. Every sample in a nonempty series must fit; no guarantee between samples. Digit spreads and absolute deviations are nonnegative. Count samples and bounds must be whole and nonnegative. Respect the [card-tier and accent ceilings and the dense-view floor](../tools/policy.py), at most one border stroke, exactly one default pill line and no drawn depth in a flat design. |
| `scale` | `{source:[number], factor}` | `{marks:[number]}` | Nonempty source and positive factor. Match length and multiply each point exactly, including zeros. Does not measure rendered marks. |

The diagnostic cannot authenticate either file. To require a typed check in a release, [approve a trace](release.md#rules-per-scope) for an eligible attested rule before collection. It supplements, never replaces, [ordinary evidence](release.md#rule-and-scenario-evidence). User-test assignments and outcome accounting belong to the [approved user-test protocol](release.md#user-tests).

### Fixed limits

Two `range` rules replace `min` and `max` with fixed limits. For each example, replace `PLAN.json` and `OBSERVED.json` respectively and rerun `formal.py`. Neither diagnostic establishes WCAG conformance.

**Flashing:**

```json
{"time-flashing":{"intro":{"start_s":12.5}}}
```

```json
{"time-flashing":{"intro":{"start_s":12.5,"end_s":13.5,"general":4,"red":3,"peak_union_sr":0.006}}}
```

For each approved rolling second from a nonnegative start, record separate nonnegative integer counts. Both must be ≤3 **or** the combined peak must be ≤0.006 steradians. Measure the maximum simultaneous union across types in any 10° field at typical viewing distance; count overlapping area once, without rounding. This example passes; `0.006001` fails. Independently verify [flash detection, viewing conditions and pattern exceptions](https://www.w3.org/WAI/WCAG22/Understanding/three-flashes-or-below-threshold.html#dfn-general-flash-and-red-flash-thresholds) and cover the entire sequence, including loops.

**Time limits:** for [Extend](https://www.w3.org/WAI/WCAG22/Understanding/timing-adjustable.html) only, approve one simple action per limit.

```json
{"time-limits":{"idle":{"simple_action":"stay"}}}
```

```json
{"time-limits":{"idle":{"simple_action":"stay","extensions":[[25,5,25,true]]}}}
```

Record successive opportunities as `[expiry, usable from, usable until, extended]` in seconds from each warning (0), with a boolean for whether the action actually extended the limit. One is too few. In this example, repeat that row ten times in the array to pass. Each of the first ten must succeed with ≥20 continuously usable seconds before expiry. Changing one to `[25,10,25,true]` leaves only 15; exclude disabled time and allow for processing delays. Independently verify simplicity, availability and effects. Turning off or adjusting a limit and the defined exceptions are separate paths.

### Required inventories

Put eligible IDs in `source` and use `hidden:[]` for these `projection` rules:

- `type-spacing-override`, `type-qualified-names`, `type-error-wrap`, `type-scripts`
- `color-not-alone`, `color-forced-colors`, `space-device-orientation`, `shape-identity-cue`, `depth-effects`
- `state-consistency`, `state-label-in-name`, `state-accelerators`, `state-contextual-help`, `state-input-normalization`

Classify inapplicable items separately before collection. A missing focus cue with effects off is a shortfall, not an exclusion. In contrast, a filtered selection or fully masked channel can legitimately have `visible:[]`. A post-expiry map may be empty if no field is safe to restore to that user.

### Consistent help

Compare [serialized page order](https://www.w3.org/WAI/WCAG22/Understanding/consistent-help.html) within one layout variant, excluding user-requested changes. For `state-consistent-help`, plan `{"before":["orders","cart","chat"],"help":["chat"]}`. `{"after":["cart","orders","chat"]}` passes; `{"after":["cart","chat","orders"]}` reverses chat and orders.

Name every repeated mechanism once. Each must appear on both pages with at least one other shared non-help item. Compare each mechanism with every other shared item, including other repeated help. Missing coverage is unusable evidence, not a requirement to offer help on every page.

### Motion and reversal

In this synthetic `time-motion` example, `before` is the approved **instant end state**, not the state before expanding [appointment details](../views/examples.html#ehr-time-motion). Compare the same checkpoint after the same actions with reduced motion. Keep every functional key and omit none.

`PLAN.json`:

```json
{
  "time-motion": {"open-reduced": {
    "before": {"appointment":"A-16","view":"open","focus":"details"},
    "keep": ["appointment","view","focus"], "omit": []
  }},
  "time-interruption": {"reverse": {
    "start": "closed", "end": "closed",
    "events": ["open","close","late-open-callback"],
    "edges": [["closed","open","open"],["open","close","closed"],["closed","late-open-callback","closed"]]
  }}
}
```

`OBSERVED.json`:

```json
{
  "time-motion": {"open-reduced": {
    "after": {"appointment":"A-16","view":"open","focus":"details"}
  }},
  "time-interruption": {"reverse": {
    "steps": [["closed","open","open"],["open","close","closed"],["closed","late-open-callback","closed"]]
  }}
}
```

In the separate reversal trial, press **Details** again mid-transition and deliver the stale callback. The last step is a self-loop: the summary stays closed. Change only its observed destination to `open` and rerun `uv run tools/formal.py PLAN.json OBSERVED.json` to see a failure. Also test without a completion event. Matching records don’t show whether motion played, a stale frame appeared or the control remained usable.

## How the look limits were set

The limits for dense, flat and grid are our own. We measured 140 pages at 1280 × 800 px in Chrome on 22 December 2026, chose the limits, then counted 61 new pages: 22 called minimal by a design gallery and 39 ordinary sites drawn at random from the 3,500 most-linked. A **thing** is a text block, image or form field in the first view.

The table shows how many pages pass each test. **Only minimal was tried on new pages with that look.** For the others, the new pages show false alarms only.

| Look | Test | Pages with the look | Ordinary pages | New ordinary pages |
| --- | --- | --- | --- | --- |
| Dense | At least 80 things | 5 of 6, picked by us | 1 of 31 | 1 of 39 |
| Flat | No shadow, gradient, bevel or text shadow | No page was labelled flat | 2 of 31 | 11 of 39 |
| Grid | At least 90% of side-by-side blocks on the declared columns, under 50% on two other counts | One example, Bootstrap's: 90% on 12 columns, 3% on 10, 8% on 8 | None declared a grid | Not tried |
| Minimal | At most 20 things and two groups of hues | 23 of 29, then 14 of 22 new ones | 4 of 31 | 9 of 39 |

- **Minimal has no limit.** The best count, in the table, missed 8 of 22 new pages called minimal and passed 9 of 39 ordinary ones. Empty space pointed the wrong way: text, images and fields covered 94% of a typical new minimal page and 53% of an ordinary one. So the audit asks for a list of needs instead.
- **Dense is a starting point.** Any limit from 60 to 100 gave nearly the same split.
- **Flat needs no tuning.** Zero follows from what the word means.
- **These were mostly home pages,** not working tools. If your screens differ, set your own limit and say why.
