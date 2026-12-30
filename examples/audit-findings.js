// Put findings into words, one row per rule and value. tools/findings.js judges a pasted page, and
// audit-address.js reads a Lighthouse report. Nothing here may change what they found.
window.AuditFindings = (() => {
  'use strict';
  // The rules that this page's own engine tests: all must rules (tier0, tier0-normative, tier1, H6) before should rules.
  const rules = {
    // must: tier0
    'state-accessible-names': 'Tell screen readers each control’s name, type and state',
    'state-forms': 'Label every field and explain errors beside it',
    'type-user-scaling': 'Keep everything usable with larger text or a narrow screen',
    'type-spacing-override': 'Keep working when people increase text spacing',
    'type-language': 'Tell assistive technology which language text is in',
    'state-semantic-structure': 'Give screen readers real headings, lists and tables',
    'color-not-alone': 'Don’t rely on colour, shape, place or sound alone',
    'state-bypass-blocks': 'Let keyboard users skip repeated navigation',
    'state-label-in-name': 'Include the visible label in a control’s spoken name',
    'state-focus-order': 'Move keyboard focus in an order that makes sense',
    'space-no-overlap': 'Don’t let cards, labels or links collide',
    'space-silent-truncation': 'Don’t clip or truncate essential text without a reveal',
    'state-dead-controls': 'Don’t ship buttons or links that do nothing',
    'state-scrollable-region-keyboard': 'Let keyboard users scroll every scrollable region',
    'space-reading-order': 'Keep visual reading order aligned with DOM order',
    'state-scroll-containment': 'Scroll or zoom only the area people are using',
    'space-device-orientation': 'Support both portrait and landscape',
    'type-box-height': 'Leave room for tall letters, tails and accents',
    'state-clipboard': 'Copy exact text and full IDs, even when shortened on screen',
    'type-bidirectional': 'Keep IDs and paths in order in right-to-left text',
    'type-grapheme-integrity': 'Never split an emoji or accented character',
    'type-line-breaks': 'Keep words, punctuation and value-unit pairs intact',
    'space-sticky-occlusion': 'Keep anchors and content clear of sticky bars',
    'space-safe-area': 'Keep mobile content clear of cutouts and gesture bars',
    'space-hit-box-congruence': 'Match each control’s hit area to its visible frame',
    'state-scroll-fidelity': 'Preserve native scroll control and avoid snap traps',
    'type-math-notation': 'Preserve exponents, fractions and compound units',
    'space-anchored-overlay': 'Keep popovers inside the viewport and tied to triggers',
    'state-announcements': 'Announce results and errors without moving focus',
    'state-drag-alternative': 'Offer a way to do every drag without dragging',
    'state-redundant-entry': 'Don’t ask for the same information twice without need',
    'state-aria-reference-integrity': 'Keep every ARIA ID reference valid',
    'shape-false-affordance': 'Don’t style decorative elements to look interactive',
    'state-keyboard': 'Make every function work with a keyboard',
    // must: tier0-normative
    'shape-text-alternatives': 'Describe images, charts and recordings in text',
    'state-placeholder-content': 'Don’t ship placeholder copy or fabricated metrics',
    // must: tier1
    'color-contrast': 'Keep text readable against its background',
    'color-protan-contrast': 'Keep red-heavy text and cues readable under protanopia',
    'color-pattern-glare': 'Avoid large stark periodic stripes and hatches',
    'type-scripts': 'Display every supported writing system without clipping',
    'state-live-region-pacing': 'Prevent live-region flooding and full re-reads',
    'state-target-size': 'Make controls big enough to tap or click',
    'time-limits': 'Let people turn off, adjust or extend time limits',
    'time-pause': 'Let people stop movement, updates and sound',
    'time-flashing': 'Keep flashing within safe limits',
    'time-caption-fidelity': 'Keep captions readable, attributed and clear of controls',
    'state-pointer-cancellation': 'Let people slide off a button to cancel a press',
    'type-critical-amounts': 'Write critical amounts as 0.5 and 5, never .5 or 5.0',
    'depth-figure-ground': 'Make panels distinct and keep backgrounds from hiding text',
    'color-forced-colors': 'Stay usable when the system replaces your colours',
    // must: H2 / H6
    'type-error-wrap': 'Wrap error text instead of cutting it off',
    'state-orientation': 'Show where people are and how to go back',
    'shape-signifiers': 'Show what can be tapped or dragged without hovering',
    'state-link-purpose': 'Say where each link goes',
    'state-hover-content': 'Let people reach and dismiss pop-ups shown on hover',
    // should
    'shape-media-proportion': 'Keep natural aspect ratios on photos, maps and codes',
    'color-value-hierarchy': 'Separate priority tiers in greyscale value, not hue alone',
    'color-gamut-fallback': 'Preserve luminance and colour separation in sRGB fallbacks',
    'color-polarity': 'Offer a light theme and limit text brightness in dark mode',
    'state-platform-conventions': 'Don’t override the browser’s or device’s own shortcuts',
    'type-optical-centre': 'Centre labels by their visible shape, not their box',
    'type-line-height': 'Match line spacing to the kind of text',
    'type-measure': 'Keep lines of prose to a moderate length',
    'type-flush-left': 'Align prose to the reading start and numbers by digit',
    'type-tabular-numerals': 'Use equal-width digits in columns and live numbers',
    'state-disabled-reason': 'Explain why a control is disabled in an accessible way',
    'color-simultaneous-contrast': 'Prevent surround shifts in unbordered heatmaps'
  };
  // With the two that only Lighthouse tests.
  const titles = {
    ...rules,
    'state-permissions': 'Explain denied access and let people withdraw permission',
    'state-no-focus-stealing': 'Don’t let background updates move focus or the page'
  };

  // Facts that need no number, by the id of the Lighthouse audit that finds them: the rule, a word or two, and a sentence.
  // The engine uses the same ids. Audits that match no rule aren't here.
  const names = 'state-accessible-names', forms = 'state-forms', alternatives = 'shape-text-alternatives',
        structure = 'state-semantic-structure', links = 'state-link-purpose', conventions = 'state-platform-conventions';
  const unnamed = [names, 'No name', 'Screen readers can’t say what it’s for'];
  const unlabelled = [forms, 'No label', 'Screen readers can’t say what it asks for'];
  const undescribed = [alternatives, 'No text', 'No text alternative. Decoration needs an empty one'];
  const unread = [alternatives, 'No name', 'Screen readers can’t say what it measures'];
  const misused = [names, 'Misused', 'One of its ARIA attributes doesn’t apply to this kind of element'];
  const unbound = [structure, 'Loose', 'The list item isn’t in a list'];
  const failures = {
    'color-contrast': ['color-contrast', 'Too faint', 'Lighthouse gave no figures that add up'],
    'target-size': ['state-target-size', 'Too small', 'Lighthouse gave no figures that add up'],
    'meta-viewport': ['type-user-scaling', 'Zoom limit', 'The viewport requests a zoom restriction. Device enforcement was not tested'],
    'link-in-text-block': ['color-not-alone', 'Colour only', 'Nothing else tells the link from the text around it'],
    'html-has-lang': ['type-language', 'Not set', 'No lang attribute names the language'],
    'html-lang-valid': ['type-language', 'Invalid', 'The page’s language code isn’t a real one'],
    'valid-lang': ['type-language', 'Invalid', 'Its language code isn’t a real one'],
    'document-title': ['state-orientation', 'Not set', 'No title names the page'],
    'button-name': unnamed,
    'input-button-name': unnamed,
    'input-image-alt': unnamed,
    'link-name': unnamed,
    'aria-command-name': unnamed,
    'aria-treeitem-name': unnamed,
    'aria-tooltip-name': unnamed,
    'aria-required-attr': [names, 'No state', 'Its role needs a state or value that isn’t set'],
    'aria-roles': [names, 'Unknown', 'Its role doesn’t exist'],
    'aria-valid-attr': [names, 'Unknown', 'One of its ARIA attributes is misspelt or doesn’t exist'],
    'aria-valid-attr-value': [names, 'Invalid', 'One of its ARIA attributes has a value that screen readers can’t use'],
    'aria-allowed-attr': misused,
    'aria-conditional-attr': misused,
    'aria-prohibited-attr': misused,
    'aria-hidden-focus': [names, 'Hidden', 'Keyboard focus lands here, but screen readers can’t name it'],
    'aria-text': [names, 'Hidden', 'It contains a control that screen readers skip'],
    'label': unlabelled,
    'select-name': unlabelled,
    'aria-input-field-name': unlabelled,
    'aria-toggle-field-name': unlabelled,
    'image-alt': undescribed,
    'svg-img-alt': undescribed,
    'object-alt': undescribed,
    'aria-meter-name': unread,
    'aria-progressbar-name': unread,
    'aria-hidden-body': [structure, 'Hidden', 'The page tells screen readers to ignore all of it'],
    'list': [structure, 'Mixed', 'The list contains more than list items'],
    'definition-list': [structure, 'Mixed', 'Its terms and definitions are out of order, or mixed with something else'],
    'listitem': unbound,
    'dlitem': unbound,
    'aria-required-children': [structure, 'Incomplete', 'Its role needs items that aren’t there'],
    'aria-required-parent': [structure, 'Loose', 'Its role needs a group around it'],
    'td-headers-attr': [structure, 'Broken', 'A cell names a header that isn’t in the table'],
    'frame-title': [structure, 'No title', 'Screen readers can’t say what the embedded page is'],
    'skip-link': ['state-bypass-blocks', 'Broken', 'The skip link leads nowhere'],
    'accesskeys': [conventions, 'Shared', 'Another control has the same access key'],
    'meta-refresh': ['time-limits', 'Timed', 'The page reloads or moves on by itself']
  };
  // The same, where a person has to say whether it is a fault.
  const reviews = {
    'html-xml-lang-mismatch': ['type-language', 'Differs', 'The page names two languages, in lang and xml:lang'],
    'aria-allowed-role': [names, 'Unusual', 'Its role isn’t meant for this kind of element'],
    'aria-deprecated-role': [names, 'Outdated', 'Its role has been withdrawn'],
    'duplicate-id-aria': [names, 'Shared ID', 'Its label or description may belong to another element'],
    'form-field-multiple-labels': [forms, 'Two labels', 'Screen readers may read only one of them'],
    'autocomplete-valid': [forms, 'Invalid', 'The autofill hint isn’t a real one, or doesn’t suit the field'],
    'image-redundant-alt': [alternatives, 'Repeated', 'The text alternative repeats the words beside it'],
    'video-caption': [alternatives, 'No captions', 'The video has no captions track'],
    'presentation-role-conflict': [alternatives, 'Exposed', 'It’s marked as decoration, but screen readers still find it'],
    'landmark-one-main': [structure, 'Not marked', 'Nothing marks the main content'],
    'heading-order': [structure, 'Skipped', 'The heading skips a level'],
    'empty-heading': [structure, 'Empty', 'The heading has no words'],
    'aria-dialog-name': [structure, 'No name', 'Screen readers can’t say what the dialog is for'],
    'td-has-header': [structure, 'No header', 'Cells in a large table have no header'],
    'th-has-data-cells': [structure, 'No cells', 'A header in the table describes no cells'],
    'table-fake-caption': [structure, 'Not marked', 'The table uses a cell as its caption'],
    'bypass': ['state-bypass-blocks', 'Not found', 'No heading, skip link or landmark to jump to'],
    'tabindex': ['state-focus-order', 'Moved up', 'It takes keyboard focus before the rest of the page'],
    'label-content-name-mismatch': ['state-label-in-name', 'Differs', 'The spoken name leaves out words on the control'],
    'identical-links-same-purpose': [links, 'Same words', 'Links with the same words go to different places'],
    'link-text': [links, 'Vague', 'The words don’t say where the link goes'],
    'crawlable-anchors': [conventions, 'No address', 'The link can’t be copied or opened in a new tab'],
    'paste-preventing-inputs': [conventions, 'No paste', 'The field blocks pasted text'],
    'geolocation-on-start': ['state-permissions', 'On opening', 'The page asks for a location as soon as it opens'],
    'notification-on-start': ['state-permissions', 'On opening', 'The page asks to send notifications as soon as it opens'],
    'layout-shifts': ['state-no-focus-stealing', 'Moved', 'It moved while the page loaded']
  };
  const faults = {
    ...failures, ...reviews,
    // What Lighthouse doesn't look for.
    'placeholder-only': [forms, 'No label', 'No label is linked to it, and its placeholder disappears once someone types'],
    'autocomplete-missing': [forms, 'No hint', 'No autocomplete attribute says what to fill in here'],
    'no-heading': [structure, 'No heading', 'Nothing on the page is marked as a heading'],
    'broken-fragment': [links, 'Broken', 'It points to a place that isn’t on the page'],
    'focus-hidden': ['state-focus-order', 'Out of sight', 'The keyboard reaches it, but it’s out of sight here. Tab to it and check that you can see where you are'],
    'focus-obscured': ['state-focus-order', 'Covered', 'A fixed or sticky overlay covers this control'],
    'text-spacing-clipped': ['type-spacing-override', 'Clipped', 'Text is cut off when line, letter and word spacing increase'],
    'text-zoom-clipped': ['type-user-scaling', 'Clipped at 200%', 'Text is cut off when font sizes double to 200%'],
    'clickable-non-control': ['shape-signifiers', 'Fake control', 'Looks or acts clickable, with no button or link role and no keyboard focus'],
    'forced-colors-boundary': ['color-forced-colors', 'No border', 'Filled control has no border or outline and can vanish in forced colours'],
    'media-aspect-distorted': ['shape-media-proportion', 'Stretched', 'Rendered aspect ratio diverges from intrinsic media proportions'],
    'peer-overlap': ['space-no-overlap', 'Overlapping', 'The controls’ boxes intersect'],
    'value-hierarchy-flat': ['color-value-hierarchy', 'Same greyscale value', 'Adjacent differently coloured controls collapse to nearly equal luminance in greyscale'],
    'dark-ink-halation': ['color-polarity', 'Bright dark-mode ink', 'Very bright body text on a deep dark surface exceeds the 0.7–0.9 luminance target'],
    'chromostereopsis-pair': ['color-contrast', 'Red/blue shimmer', 'Small saturated red text on saturated blue (or vice versa) can cause chromostereopsis focus shimmer'],
    'pixel-contrast': ['color-contrast', 'Low pixel contrast', 'Worst-case composited pixel contrast over gradient, image or effect is below minimum'],
    'scrollable-region-focusable': ['state-scrollable-region-keyboard', 'No keyboard scroll', 'Overflowing scrollable region has no focusable descendant or tabindex="0"'],
    'dead-control': ['state-dead-controls', 'Dead link', 'Link uses a javascript: placeholder instead of a real destination or action'],
    'silent-truncation': ['space-silent-truncation', 'Clipped text', 'Text is truncated with ellipsis or line-clamp and no reveal is exposed'],
    'reading-order-diverged': ['space-reading-order', 'Order flipped', 'CSS flex reversal or order changes visual sequence away from DOM order'],
    'tight-line-height': ['type-line-height', 'Tight lines', 'Multi-line prose sets line height below 1.25× font size'],
    'wide-prose-measure': ['type-measure', 'Long lines', 'Multi-line paragraph runs wider than about 95 characters'],
    'cramped-line-box': ['type-box-height', 'Cramped box', 'Clipped text box sets line height below its font size'],
    'non-tabular-table-numbers': ['type-tabular-numerals', 'Uneven digits', 'Numeric table column omits tabular-nums or monospace digits'],
    'missing-overscroll-containment': ['state-scroll-containment', 'Scroll bleed', 'Scrollable modal dialog leaves overscroll-behavior at auto'],
    'orientation-lock': ['space-device-orientation', 'Orientation locked', 'Orientation media query hides body or main content'],
    'orientation-reflow': ['space-device-orientation', 'Landscape overflow', 'Content overflows or clips in narrow landscape viewport'],
    'unpausable-motion': ['time-pause', 'No pause control', 'Continuous or auto-playing motion lacks pause control or reduced-motion fallback'],
    'weak-figure-ground': ['depth-figure-ground', 'Faint surface', 'Borderless, shadowless surface differs only faintly from its parent'],
    'hover-only-content': ['state-hover-content', 'Not hoverable', 'Hover-revealed popup or descendant disables pointer events'],
    'rapid-flashing': ['time-flashing', 'Fast flash', 'Infinite CSS animation cycles faster than 3 times per second'],
    'copy-blocked': ['state-clipboard', 'Copy blocked', 'user-select: none blocks copying data, code or error text'],
    'error-text-clipped': ['type-error-wrap', 'Clipped error', 'Error or alert text disables wrapping and clips horizontally'],
    'unisolated-bidi': ['type-bidirectional', 'Mixed direction', 'Right-to-left text embeds an unisolated Latin ID, path or URL'],
    'unsafe-amount-format': ['type-critical-amounts', 'Unsafe number', 'Amount uses a bare leading decimal, trailing .0, or no space before a unit'],
    'broken-grapheme': ['type-grapheme-integrity', 'Split character', 'Text contains a replacement character, orphaned joiner/combining mark, or split flag emoji'],
    'protan-contrast-drop': ['color-protan-contrast', 'Low protanopia contrast', 'Red-heavy pair drops below minimum contrast under protanopia luminance projection'],
    'justified-prose-rivers': ['type-flush-left', 'Justified prose', 'Long left-to-right prose uses full justification without automatic hyphenation'],
    'cursive-letter-spacing': ['type-scripts', 'Spaced joining script', 'Non-zero letter-spacing breaks joining strokes in Arabic, Syriac or Indic script'],
    'fake-unicode-styling': ['state-semantic-structure', 'Fake Unicode style', 'Mathematical alphanumeric symbols used as faux bold/italic outside <math>'],
    'forced-colors-text-clip': ['color-forced-colors', 'Clipped text fill', 'background-clip: text with transparent fill lacks a forced-colors fallback'],
    'blend-mode-contrast-risk': ['color-contrast', 'Blend-mode text', 'Text element uses mix-blend-mode: difference or exclusion'],
    'pattern-glare-stripes': ['color-pattern-glare', 'Glare stripes', 'Large area uses tight high-contrast repeating stripes'],
    'wide-gamut-no-fallback': ['color-gamut-fallback', 'No sRGB fallback', 'display-p3 colour lacks an explicit sRGB fallback declaration'],
    'unsafe-word-break': ['type-line-breaks', 'Mid-word break', 'Latin prose or labels set word-break: break-all'],
    'sticky-without-scroll-margin': ['space-sticky-occlusion', 'Sticky occlusion', 'Sticky top bar paired with anchor target lacking scroll-margin-top'],
    'viewport-cover-no-safe-area': ['space-safe-area', 'No safe-area inset', 'viewport-fit=cover set without env(safe-area-inset-*) padding'],
    'hit-box-incongruent': ['space-hit-box-congruence', 'Mismatched hit box', 'Transparent control hit rect diverges from its painted child by > 12 px'],
    'mandatory-snap-oversized': ['state-scroll-fidelity', 'Snap trap', 'Mandatory scroll-snap container holds a child taller or wider than its scrollport'],
    'assertive-or-atomic-live-region': ['state-live-region-pacing', 'Live-region flood', 'Large live region sets aria-atomic="true" or assertive announcement'],
    'ambiguous-math-markup': ['type-math-notation', 'Flattened math', 'Superscript/subscript flattened to baseline or raw ^ inside MathML'],
    'disabled-without-reason': ['state-disabled-reason', 'Silent disabled', 'Disabled button relies on title tooltip without aria-describedby'],
    'clipped-anchored-overlay': ['space-anchored-overlay', 'Clipped overlay', 'Open popover, menu, listbox or tooltip is clipped or extends off-viewport'],
    'unbordered-heatmap-contrast': ['color-simultaneous-contrast', 'No gutters', 'Adjacent unbordered colour-encoded cells lack gutters or numeric readouts'],
    'unannounced-status-message': ['state-announcements', 'Not announced', 'Visible error, toast or status message lacks a live region'],
    'down-event-activation': ['state-pointer-cancellation', 'Down-event action', 'Control binds a pointer-down handler without an up or click handler'],
    'drag-without-alternative': ['state-drag-alternative', 'Drag only', 'Draggable element has no visible single-pointer alternative control'],
    'unreadable-caption-overlay': ['time-caption-fidelity', 'Unreadable captions', 'Caption styling or overlay fails 4.5:1 over black/white or overlaps controls'],
    'redundant-form-entry': ['state-redundant-entry', 'Repeated entry', 'Form asks for the same non-secret information twice without prefill or reuse'],
    'dangling-aria-ref': ['state-aria-reference-integrity', 'Broken IDREF', 'ARIA or label attribute points to an ID that does not exist in the document'],
    'ambiguous-aria-ref': ['state-aria-reference-integrity', 'Shared ID', 'An ARIA or label attribute points to an ID shared by multiple elements'],
    'unmounted-aria-panel': ['state-aria-reference-integrity', 'Missing panel', 'Open the collapsed control and check that exactly one panel has the referenced ID'],
    'placeholder-stub-text': ['state-placeholder-content', 'Placeholder copy', 'Visible text contains template tokens, Lorem ipsum or explicit stub markers'],
    'decorative-control-mimic': ['shape-false-affordance', 'False affordance', 'Passive badge or pulsing dot mimics interactive controls or live telemetry'],
    'tautological-alt': [alternatives, 'Generic alt', 'Image alternative text is purely generic or a raw filename'],
    'generic-aria-label': [names, 'Generic label', 'Control aria-label uses a generic role word instead of naming its action'],
    'empty-hash-control': ['state-dead-controls', 'Empty # link', 'Link uses a bare # placeholder href without a handler or destination'],
    'unfocusable-aria-control': ['state-keyboard', 'Not focusable', 'Custom ARIA widget role lacks tabindex="0" or native keyboard focus'],
    'nested-interactive': [structure, 'Nested control', 'Interactive control is nested inside another interactive control'],
    'aria-state-mismatch': ['state-aria-reference-integrity', 'State mismatch', 'ARIA expanded or error state contradicts the controlled element visibility'],
    'stub-click-handler': ['state-dead-controls', 'Stub handler', 'The click handler only logs, alerts or does nothing and leaves no native action'],
    'placeholder-asset-url': ['state-placeholder-content', 'Placeholder URL', 'Image or link points to a dummy placeholder-asset host']
  };

  // What wasn't measured, by the engine's code for the reason.
  const reasons = {
    field: 'The text inside form fields and input buttons',
    media: 'Images, icons and video',
    target: 'Controls that are covered or cut off',
    unseen: 'Controls outside the measured area',
    picture: 'Controls whose picture didn’t load',
    styles: 'The size of controls, because some CSS is missing',
    limit: 'Text on a screen too dense to measure in full. Paste one section at a time.',
    skipped: 'Text out of sight or in collapsed details',
    generated: 'Text beside ::before, ::after or list marker content',
    native: 'Text on buttons drawn by the browser itself',
    style: 'Text with a shadow, an outline or an unsupported colour',
    effect: 'Text under opacity, a filter, a transform or another effect',
    lines: 'Text with its own first-line or first-letter style',
    visibility: 'Text on a partly hidden background',
    background: 'Text with an image or gradient behind it',
    box: 'Text that runs outside its background',
    surface: 'Text with no background colour set behind it',
    covered: 'Text that is covered or cut off',
    overlap: 'Text overlapped by another painted box',
    outside: 'Text outside the measured area'
  };
  // Facts about the whole page, without a number.
  const facts = {
    resources: 'Linked files not loaded, such as images',
    unsettled: 'The content or controls didn’t settle in time to measure the full view',
    fonts: 'Web fonts not loaded, so text may wrap differently',
    shadow: 'Content in a shadow root left out',
    length: 'The page is too long to measure all of it. Paste one section at a time.',
    empty: 'No visible text could be measured',
    viewport: 'Repeated or malformed viewport settings leave the requested zoom limit unclear.',
    section: 'This is a section of a page, so its title, language, phone settings and links within the page weren’t checked.'
  };

  const px = n => `${Number(n.toFixed(2))} px`;
  const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
  // Never round a value up to the limit it misses.
  function below(value, limit, shown, unit) {
    return value < limit && Number(shown) >= limit ? `<${limit}${unit}` : `${shown}${unit}`;
  }
  // The same for faults with numbers: the reading beside the list, its limit, and what it means.
  const numbers = {
    'color-contrast': ({ratio, limit, text_limit, foreground, background, scheme, review}) => ({
      value: below(ratio, limit, ratio.toFixed(2), ':1'), order: ratio, limit: `${limit}:1`, colours: [foreground, ...background],
      dark: scheme === 'dark',
      detail: `${foreground} on ${background.join(' + ')}${scheme === 'dark' ? ' in the dark theme' : ''}` +
        (review === 'symbol' ? `. An essential symbol needs ${limit}:1, text ${text_limit}:1`
          : review === 'styles' ? '. Some CSS is missing, so the real colours may differ'
          : review === 'noscript' ? '. Shown only without scripts' : '')
    }),
    'color-not-alone': ({ratio, limit, foreground, background}) => ({
      value: below(ratio, limit, ratio.toFixed(2), ':1'), order: ratio, limit: `${limit}:1`, colours: [foreground, ...background],
      detail: `${foreground} beside ${background.join(' + ')}. ${failures['link-in-text-block'][2]}`
    }),
    'state-target-size': ({w, h, limit, count, status}) => ({
      value: below(Math.min(w, h), limit, Number(Math.min(w, h).toFixed(2)), ' px'), order: Math.min(w, h), limit: `${limit} px`,
      detail: count ? 'Check whether the link is part of a sentence, where it can be smaller'
        : status === 'FAIL' ? 'Too close to another control to make up for it' : 'Check the clickable area and spacing around the control'
    }),
    'type-user-scaling': ({overflow_px, zoom_overflow, where, out_of_reach, phone_px, wide_px, screen_px}) =>
      phone_px ? {value: 'Shrunk', detail: `Phones lay this page out about ${phone_px} px wide and shrink it, so 15 px text looks like ${
        Math.round(15 * 390 / phone_px)} px. Set the viewport to width=device-width`}
        : wide_px ? {value: px(wide_px), limit: px(screen_px), detail: 'Wider than the screen, so people have to zoom or scroll sideways'}
        : overflow_px && (zoom_overflow || where === '1280 × 800 at 200% text') ? {value: px(overflow_px), limit: '0 px', detail: 'Sideways scrolling at 200% text size', whole: true, narrow: false}
        : overflow_px ? {value: px(overflow_px), limit: '0 px', detail: 'Sideways scrolling at 320 px wide', whole: true, narrow: true}
        : out_of_reach ? {value: 'Off the side', detail: 'Can’t be reached at 320 px wide, unless something brings it back', narrow: true}
        : {value: 'Cut off', detail: 'Text wider than its box at 320 px wide', narrow: true},
    'type-optical-centre': ({offset_px, tolerance_px, contained}) => contained
      ? {value: px(Math.abs(offset_px)), order: Math.abs(offset_px), limit: px(tolerance_px), detail: `The label sits too ${offset_px > 0 ? 'high' : 'low'}`}
      : {value: 'Cut off', detail: 'The label runs outside its button'}
  };

  // Several pieces of text can share an element. Count it once, by its first words.
  function elements(places) {
    const first = new Map();
    for (const place of places) {
      const [element] = place.where.split(' [');
      if (!first.has(element)) first.set(element, place);
    }
    return [...first.values()];
  }

  // At most so many letters. Never a part of an emoji or an accented letter, and never a part of a number or its unit.
  const letters = new Intl.Segmenter('en', {granularity: 'grapheme'});
  const figures = /[$€£¥]?\d(?:[ .,:/-]?\d)*(?: ?(?:[%°]|[\p{L}/]{1,5}(?!\p{L})))?/gu;
  function cut(text, most) {
    let count = 0, end = 0;
    for (const {index} of letters.segment(text)) {
      if (count === most - 1) end = index;
      if (++count > most) break;
    }
    if (count <= most) return text;
    // A number at the very start stays whole.
    for (const {index, 0: number} of text.slice(0, end + 60).matchAll(figures))
      if (index < end && index + number.length > end) end = index || number.length;
    return `${text.slice(0, end).trimEnd()}…`;
  }
  // A name for the list, inside its quotation marks if it has any.
  const shorten = name => name.startsWith('“') ? `“${cut(name.slice(1, -1), 40)}”` : cut(name, 40);

  // The first few names. Repeated wording is named once: “Approve” × 3.
  function labels(places) {
    const names = new Map();
    for (const {label, lang} of places) if (label) {
      if (!names.has(label)) names.set(label, {label, lang, count: 0});
      names.get(label).count++;
    }
    const shown = [...names.values()].slice(0, 3);
    return {shown, more: places.length - shown.reduce((sum, {count}) => sum + count, 0)};
  }

  function add(rows, key, row, places) {
    // Equal readings can have different evidence, even for the same rule and state.
    // Default reasons repeat raw measurements (e.g. both box dimensions).
    // Group on the displayed measurement and retain any independent rationale.
    key = JSON.stringify([key, row.status, row.disposition, row.translated ? null : row.disposition_reason]);
    if (!rows.has(key)) rows.set(key, {...row, places: []});
    const group = rows.get(key);
    if (group.disposition_reason !== row.disposition_reason)
      group.disposition_reason = row.detail || row.reason;
    group.places.push(...places);
  }

  const severity = Object.keys(titles);
  // A row about the whole page has no count.
  const finish = rows => Array.from(rows.values(), row => {
    const found = elements(row.places);
    return {...row, count: row.whole ? 0 : found.length, labels: labels(found)};
  }).sort((a, b) => severity.indexOf(a.rule) - severity.indexOf(b.rule) || (a.order ?? 0) - (b.order ?? 0));
  // Every total is the sum of the rows below it. A row about the whole page adds one.
  const total = rows => rows.reduce((sum, {count}) => sum + (count || 1), 0);

  // As in tools/intent.py, only a reasoned REVIEW can justify preservation.
  // Never reuse a rationale for a disposition the measurement doesn't support.
  function assessment({rule, status, observed, expected, next, unless, disposition, disposition_reason}) {
    const reason = typeof disposition_reason === 'string' && disposition_reason.trim() && disposition_reason;
    const preserve = status === 'REVIEW' && reason && (disposition === 'exempt' || disposition === 'intentional');
    const decision = status === 'FAIL' ? 'violation' : preserve ? disposition : 'unresolved';
    const measured = !preserve && observed && (status !== 'FAIL' || expected) && defaultDispositionReason(status, observed, expected);
    let explanation = disposition === decision && reason || measured;
    if (!explanation) {
      if (status === 'FAIL') explanation = observed ? `Observed ${observed}` : 'The reported failure has no recorded observation';
      else explanation = status === 'REVIEW' ? 'Needs verification' : 'Insufficient evidence';
      if (!explanation.endsWith('.')) explanation += '.';
    }
    // The page already translates default measurements. Keep independent evidence visible and separate.
    return {rule, status, next, disposition: decision, disposition_reason: explanation,
            translated: !preserve && (!!unless || explanation === measured)};
  }

  // What was missing and could still put a fault right.
  const causes = {scripts: 'script', styles: 'stylesheet', shadow: 'component', unsettled: 'pending page update'};
  function collect(findings) {
    const failed = new Map(), review = new Map();
    for (const finding of findings) {
      const {status, rule, audit, at, unless, scheme} = finding, [, value, detail] = faults[audit] || [];
      const row = {...assessment(finding), ...value && !('ratio' in finding) ? {value, detail, dark: scheme === 'dark'} : numbers[rule](finding)};
      if (audit === 'dead-control' && status === 'REVIEW') {
        row.value = 'Script link';
        row.detail = 'The link uses a javascript: URL. Test its action with the keyboard and pointer';
      }
      // Keep the engine's observation scope. Lighthouse does not supply these measurements.
      if (finding.observed && (audit === 'peer-overlap' || audit === 'meta-viewport' || audit === 'html-has-lang' || audit === 'document-title'))
        row.detail = finding.observed;
      if (unless) row.detail += `. A ${unless.map(cause => causes[cause]).join(' or ')} may change this`;
      if (row.detail.includes('. ')) row.detail += '.';
      add(status === 'FAIL' ? failed : review, [rule, row.value, row.limit, row.detail, scheme || ''].join(), row, at);
    }
    return {below: finish(failed), review: finish(review)};
  }

  // What the engine found on a pasted page.
  function group({findings, observations: {targets, text_runs}, counts, left}) {
    const missed = new Map(), notes = [], unstyled = left.stylesheets > 0 || left.unsure;
    const note = (detail, finding) => notes.push(finding ? {detail, code: finding.reason, ...assessment(finding)} : {detail});
    let narrow = true;
    for (const finding of findings) {
      const {rule, reason, scheme, at, disposition} = finding;
      const night = scheme === 'dark' ? ', in the dark theme' : '';
      if (reason in facts) note(facts[reason] + night, finding);
      else if (reason in reasons && at.length) {
        const row = assessment(finding);
        const label = reason !== 'skipped' ? reasons[reason] : row.disposition === 'exempt' ? 'Text in disabled controls'
          : disposition === 'unresolved' ? reasons.skipped : 'Text not judged in this state';
        add(missed, reason + night, {...row, reason: label + night, code: reason, dark: Boolean(night)}, at);
      } else if (reason === 'scripts') note(`${plural(left.scripts, 'script')} not run`, finding);
      else if (reason === 'styles' && rule === 'type-user-scaling') {
        narrow = false;
        note('The page at 320 px wide, because some CSS is missing', finding);
      } else if (reason === 'styles') note('Some CSS is missing, so the real colours may differ', finding);
      else if (reason in reasons) note(reasons[reason] + night, finding);
      else if (rule === 'state-focus-visible')
        note('Keyboard focus not tested. Tab through the page and check that you can always see where you are.', finding);
    }
    const {below, review} = collect(findings.filter(({rule, reason}) => rule in rules && !reason));

    if (left.stylesheets) note(`${plural(left.stylesheets, 'linked stylesheet')} not loaded. Paste the CSS into a <style> element, or run the full audit below.`);
    if (left.embeds) note(`${plural(left.embeds, 'embedded item')} left out`);
    if (left.markup) note(`${plural(left.markup, 'unsupported element')} left out`);
    if (left.css.size) {
      const properties = [...left.css];
      note(`CSS left out: ${properties.slice(0, 4).join(', ')}${properties.length > 4 ? ` and ${properties.length - 4} more` : ''}` +
        (left.unsure ? '. It can change how text looks, so check the page itself or run the full audit below.' : ''));
    }
    const rows = finish(missed), covered = total(rows.filter(({code}) => code === 'target'));
    return {
      below, review, missed: rows, facts: notes,
      counts: {below: total(below), review: total(review), missed: total(rows), text: counts.text_runs > 0, tested: Object.keys(rules).length, unstyled, unscripted: left.scripts > 0},
      measured: `Measured at 1280 px wide: ${plural(elements(text_runs).length, 'piece of text', 'pieces of text')} and ${
        plural(targets.length - covered, 'control')}.${narrow ? ' Measured at 320 px, 200% text size and increased text spacing: whether the page still fits.' : ''}`,
      unmeasured: 'Not a pass. Not tested: keyboard use, interactive states, scripts and rules outside this quick check.'
    };
  }

  // The same for a report that audit-address.js has read. Without its picture there is nowhere to show an element.
  function lighthouse({findings, tested, untested, notApplicable, cut, text, warning, httpUnknown, otherRequest}, pictured) {
    const {below, review} = collect(findings), wide = findings.some(({wide_px}) => wide_px);
    const partial = !!(untested.length || cut || warning || httpUnknown || otherRequest);
    for (const row of [...below, ...review]) row.places = pictured ? row.places.filter(({box}) => box) : [];
    return {
      below, review, missed: [],
      facts: ['Text that Lighthouse couldn’t judge, such as text over a picture. It doesn’t say how much.',
              ...untested.map(rule => `Lighthouse didn’t give a usable result for every check of this rule: ${titles[rule]}`),
              ...notApplicable?.length ? [`Lighthouse marked the checks for ${plural(notApplicable.length, 'rule')} as not applicable. They aren’t counted as tested.`] : [],
              ...cut ? ['Only the first 1000 elements of each check were read.'] : []].map(detail => ({detail})),
      counts: {below: total(below), review: total(review), missed: 0, text, tested, partial},
      unmeasured: ['Not a pass.',
                   otherRequest && 'Lighthouse listed a different starting address. Check that this is the page you meant.',
                   httpUnknown && 'The report didn’t confirm the page’s HTTP status.',
                   warning && 'Lighthouse reported a warning. The results may be incomplete.',
                   `Not tested: keyboard use, ${wide ? '' : 'sideways scrolling, '}other widths, a dark theme and anything that opens on a tap or click.`]
                  .filter(Boolean).join(' ')
    };
  }

  // Without generated metadata the reader still resolves legacy EHR fragments.
  const anchor = rule => `views/examples.html#${window.AuditMeta?.anchors[rule] || `ehr-${rule}`}`;
  function ruleMeta(rule) {
    const entry = window.AuditMeta?.meta[rule];
    if (!entry) return '';
    const [level, tier] = entry;
    return `${level} · ${window.AuditMeta.tiers[tier]}`;
  }

  return {rules, titles, failures, reviews, faults, reasons: Object.keys({...reasons, ...facts}), group, lighthouse, plural, cut, shorten, anchor, ruleMeta};
})();
