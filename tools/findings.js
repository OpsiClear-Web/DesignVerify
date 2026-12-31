// Join the screens that pagecheck.js measured, judge them and return the findings. The command line and the
// web page both run this file, so a page gets the same answer from either. It only compares numbers: no DOM
// and no page text. Limits come from policy.py, and pagecheck.py repeats every comparison with exact
// arithmetic before it reports anything.

// The contrast of text with the layers behind it, the bottom one first. Source-over in sRGB, keeping fractions
// through every layer, then WCAG relative luminance.
function overLayers(foreground, layers) {
    function over(hex, back) {
        const [r, g, b, alpha = 255] = hex.slice(1).match(/../g).map(pair => parseInt(pair, 16));
        return alpha === 255 ? [r, g, b] : [r, g, b].map((c, i) => back[i] + (c - back[i]) * alpha / 255);
    }
    const back = layers.reduce((under, layer) => over(layer, under), null);
    return {fg: over(foreground, back), back};
}
function luminanceOf(rgb) {
    const [r, g, b] = rgb.map(channel => {
        const c = channel / 255;
        return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
    });
    return .2126 * r + .7152 * g + .0722 * b;
}
function protanLuminanceOf(rgb) {
    // Vienot et al. (1999) protanopia projection luminance in linear sRGB.
    const [r, g, b] = rgb.map(channel => {
        const c = channel / 255;
        return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
    });
    return .0561 * r + .8717 * g + .0722 * b;
}
function contrastOf(foreground, layers) {
    const {fg, back} = overLayers(foreground, layers);
    const a = luminanceOf(fg), b = luminanceOf(back);
    return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
}

// The lowest contrast allowed for text of this size and weight.
function contrastFloor({text_px, weight}, limits) {
    const large = text_px >= limits.large_pt * 4 / 3 ||
        text_px >= limits.bold_pt * 4 / 3 && weight >= limits.bold_weight;
    return large ? limits.ui_ratio : limits.text_ratio;
}

// This is evidence for the disposition, not another verdict or an author override.
function defaultDispositionReason(status, observed, expected) {
    const evidence = status === 'FAIL' ? `Observed ${observed}; required: ${expected}` :
        status === 'UNKNOWN' ? `Insufficient evidence: ${observed}` : `Needs verification: ${observed}`;
    return /[.!?]$/.test(evidence) ? evidence : `${evidence}.`;
}

//   light, dark  the screens in each colour scheme; `dark` is null when the page has no dark scheme
//   reflow       what a narrow viewport cuts off
//   whole        false for a section on its own, which can't show what only a whole page has
function judgePage({light, dark, reflow, orientation = {cut: [], overflow: 0}, spacing = {cut: []}, zoom = {cut: [], overflow: 0}, whole = true}, limits) {
    const findings = [], observations = {text_runs: [], targets: [], element_boxes: {}}, halation = {light: [], dark: []}, chromo = {light: [], dark: []}, protan = {light: [], dark: []};
    // `numbers` are the measurements behind a finding, for a page to put in its own words.
    function add(status, rule, where, observed, expected, next, numbers, reason, intent) {
        const disposition = status === 'FAIL' ? 'violation' : status === 'REVIEW' && intent || 'unresolved';
        const disposition_reason = reason || (numbers?.unless ?
            `The result may change: ${numbers.unless.map(code => reasons[code]).join('; ')}.` :
            defaultDispositionReason(status, observed, expected));
        findings.push({status, rule, where, observed, expected, next, ...numbers, disposition, disposition_reason});
    }
    const some = (n, noun) => `${n} ${noun}${n === 1 ? '' : 's'}`;
    // Two pieces of text in one element count once.
    const elements = places => new Set(places.map(where => where.split(' [childNodes[')[0])).size;

    // Why something wasn't measured, by the code its sampler gave.
    const reasons = {
        scripts: 'page scripts were not run',
        unsettled: 'rendered content or controls did not settle within the observation window',
        styles: 'stylesheet unavailable',
        fonts: 'fonts not settled or unavailable',
        resources: 'resource blocked or unavailable',
        limit: 'too much on one screen',
        length: `page longer than ${limits.screens} sampled screens`,
        empty: 'no visible text samples',
        field: 'form field paint',
        media: 'picture, video or embedded content',
        shadow: 'content in a shadow root',
        generated: 'generated text or paint',
        native: 'button drawn by the browser',
        style: 'unsupported text style or colour',
        effect: 'clipped, transformed or composited paint',
        lines: 'mixed first-line or first-letter paint',
        visibility: 'unresolved background visibility',
        background: 'non-flat or unsupported background',
        box: 'background outside its box',
        surface: 'no explicit opaque background',
        covered: 'covered or clipped text',
        overlap: 'text overlaps another painted box'
    };

    // Screens overlap. A measurement on any of them settles that sample.
    function merge(screens) {
        const runs = new Map(), targets = new Map(), unread = new Map(), missing = new Map();
        const unseen = new Set(), concealed = new Set(), overlaps = new Map();
        let nonrendered;
        for (const screen of screens) {
            // A pixel measurement settles the same text ID, but Python judges its contrast.
            for (const run of screen.runs) if (!runs.get(run.id)) runs.set(run.id, run);
            if (screen.pixel_ids) for (const id of screen.pixel_ids) if (!runs.has(id)) runs.set(id, null);
            for (const target of screen.targets) if (!targets.get(target.where)?.hit) targets.set(target.where, target);
            for (const [id, code, proof] of screen.unread) {
                // Only the first screen inspects every hidden node. Any later encounter
                // invalidates that witness, even if the aggregate reason stays 'hidden'.
                if (proof && screen === screens[0]) (nonrendered ??= new Map()).set(id, proof);
                else nonrendered?.delete(id);
                if (code !== 'outside' || !unread.has(id)) unread.set(id, code);
            }
            for (const [where, code] of screen.missing) {
                if (!missing.has(code)) missing.set(code, new Set());
                missing.get(code).add(where);
            }
            for (const where of screen.unseen) unseen.add(where);
            for (const where of screen.concealed) concealed.add(where);
            for (const [i, pair] of (screen.overlaps || []).entries()) {
                const key = pair.slice().sort().join('||'), inset = screen.searchInsets?.[i];
                // Never generalize an inset to a screen where the controls collided without this evidence.
                if (!inset || !overlaps.has(key)) overlaps.set(key, {pair, inset});
            }
        }
        for (const id of runs.keys()) unread.delete(id);
        for (const where of targets.keys()) {
            unseen.delete(where);
            concealed.delete(where);
        }
        return {runs, targets, unread, nonrendered, unseen, missing, concealed, overlaps, page: screens[0].page, markup: screens[0].markup || []};
    }

    // Never round a ratio up to a limit that it misses.
    function shown(ratio) {
        const value = Number(ratio.toFixed(2));
        const missed = [limits.ui_ratio, limits.text_ratio].find(limit => ratio < limit && value >= limit);
        return missed ? `<${missed}:1` : `${value}:1`;
    }

    // A FAIL has to be a fact. In these cases the text may be exempt, or its real colours aren't known. What was seen,
    // what would settle it, and how.
    const doubts = {
        styles: ['a stylesheet is missing, so the real colours may differ', floor => `at least ${floor}:1 with every stylesheet loaded`,
            'Supply the stylesheet, or --root for a built site with root-relative links, and repeat.'],
        symbol: ['possible symbol', floor => `at least ${limits.ui_ratio}:1 for an essential symbol, or ${floor}:1 if it is text`,
            'Determine whether the glyph is language, an essential symbol or decoration. ' +
            'Check essential symbols against adjacent colours.'],
        'aria-disabled': ['aria-disabled, operability untested', () => 'the inactive-component exception requires actual inactivity',
            'Test keyboard and pointer activation. Check text and essential non-text cues in every operable state.',
            'aria-disabled alone does not show that keyboard and pointer activation are blocked.'],
        inactive: ['label of a disabled field or one marked unavailable', floor => `at least ${floor}:1 if needed independently or when enabled`,
            'Check whether anyone needs the label now. Test the field with keyboard and pointer and remeasure when enabled.',
            'The linked field may be inactive, but its label may still convey necessary information.'],
        decoration: ['hidden from assistive technology', floor => `at least ${floor}:1, unless it is pure decoration`,
            'Check whether anyone needs to read it. If so, raise its contrast and provide an accessible equivalent.',
            'aria-hidden does not establish that visible text is purely decorative.'],
        noscript: ['shown only without scripts', floor => `at least ${floor}:1 for people without scripts`,
            'Check it in a browser with scripts turned off.']
    };
    function judgeText(run, scheme, previous) {
        const {id: where, x, y, w, h, foreground, background, text_px, weight} = run;
        const floor = contrastFloor(run, limits), review = unstyled ? 'styles' : run.review;
        const icon = review === 'symbol' && run.icon_ligature;
        const same = previous && previous.foreground === foreground && (unstyled || previous.review === review &&
            previous.icon_ligature?.token_length === run.icon_ligature?.token_length &&
            previous.icon_ligature?.aria_hidden === run.icon_ligature?.aria_hidden && previous.icon_beside_text === run.icon_beside_text) &&
            contrastFloor(previous, limits) === floor && previous.background.length === background.length &&
            background.every((layer, i) => previous.background[i] === layer);
        // A change of size can also trigger an optical review without changing the contrast floor.
        const body = !review && text_px < 24 && (!same || previous.text_px >= 24);
        const small = !review && text_px < 18 && (!same || previous.text_px >= 18);
        if (same && !body && !small) return;
        const {fg, back} = overLayers(foreground, background), fgL = luminanceOf(fg), bgL = luminanceOf(back);
        if (body && bgL <= 0.03 && fgL > (limits.ink_max ?? 0.9))
            halation[scheme].push({where, fgL, bgL});
        const isSatRed = ([r, g, b]) => r >= 200 && g <= 60 && b <= 60;
        const isSatBlue = ([r, g, b]) => b >= 200 && r <= 60 && g <= 60;
        if (small && ((isSatRed(fg) && isSatBlue(back)) || (isSatBlue(fg) && isSatRed(back))))
            chromo[scheme].push(where);
        if (same) return;
        const ratio = (Math.max(fgL, bgL) + .05) / (Math.min(fgL, bgL) + .05);
        observations.text_runs.push({where, x, y, w, h, scheme, foreground, background, text_px, weight, ratio,
            ...icon && {icon_ligature: icon},
            criterion: review ? 'unclassified' : floor === limits.ui_ratio ? 'large_text' : 'text', minimum_ratio: review ? null : floor});
        const isRedDominant = ([r, g, b]) => r > g * 1.4 && r > b * 1.4 && r >= 100;
        if (!review && ratio >= floor && (isRedDominant(fg) || isRedDominant(back))) {
            const pFgL = protanLuminanceOf(fg), pBgL = protanLuminanceOf(back);
            const protanRatio = (Math.max(pFgL, pBgL) + .05) / (Math.min(pFgL, pBgL) + .05);
            // The projected minimum is 3:1 even for ordinary text. The sRGB floor above is unchanged.
            if (protanRatio < limits.ui_ratio) protan[scheme].push({where, protanRatio, limit: limits.ui_ratio});
        }
        if (ratio >= floor) return;
        const observed = (scheme === 'dark' ? 'dark scheme: ' : '') + shown(ratio);
        const numbers = {scheme, ratio, limit: floor, foreground, background};
        if (!review)
            return add('FAIL', 'color-contrast', where, observed, `at least ${floor}:1`,
                'Adjust the text or backing colour and remeasure this run in each state.', numbers);
        let [seen, needed, next, reason] = doubts[review];
        if (review === 'symbol') {
            if (icon) {
                seen = `one custom icon-font glyph for ${icon.token_length} characters` +
                    (icon.aria_hidden ? '; marked aria-hidden' : '') + (run.icon_beside_text ? '; text alongside' : '');
                next = 'Verify whether the mark adds information or is decoration. Check any essential mark against adjacent colours in each state.';
                reason = 'One rendered glyph does not establish whether people need the mark to understand or operate the interface.';
            }
            seen += `; ${ratio < limits.ui_ratio ? 'below' : 'at or above'} ${limits.ui_ratio}:1 for an essential symbol`;
        }
        add('REVIEW', 'color-contrast', where, `${observed}; ${seen}`, needed(floor), next,
            {...numbers, review, ...review === 'symbol' && {limit: limits.ui_ratio, text_limit: floor}}, reason);
    }

    // The offset is positive when the label sits too high.
    function align({x, y, w, h, label_bounds: label, text_px}) {
        const above = label.y - y, below = y + h - label.y - label.h;
        const offset_px = (below - above) / 2, tolerance_px = Math.max(1, text_px / 8);
        const contained = x <= label.x && y <= label.y && x + w >= label.x + label.w && y + h >= label.y + label.h;
        const displaced = Math.abs(offset_px) > tolerance_px;
        return {status: displaced || !contained ? 'review' : 'within', offset_px, tolerance_px, contained, displaced};
    }

    const day = merge(light), night = dark && merge(dark);
    const unstyled = day.missing.has('styles'), {target_px} = limits;
    const size = `hit area at least ${target_px} × ${target_px} CSS px`, unloaded = [], unstyledBoxes = [], inline = [], obscured = [];

    function judgeSize(target) {
        const {where, x, y, w, h, hit, square = null, sentence, label_bounds, text_px} = target;
        const seen = {where, x, y, w, h, minimum_px: sentence === 'sure' ? null : target_px, hit, sampled_square: square};
        // A missing square, an unhit centre and a failed square probe are different evidence.
        if (hit && target.square === null && !sentence && Math.min(w, h) < target_px) seen.square_failed = true;
        observations.targets.push(seen);
        if (label_bounds && !day.missing.has('fonts')) {
            const {displaced, ...alignment} = align(target), {offset_px, tolerance_px, contained} = alignment;
            Object.assign(seen, {label_bounds, text_px, label_alignment: alignment});
            if (alignment.status === 'review')
                add('REVIEW', 'type-optical-centre', where,
                    `label centre offset ${offset_px < 0 ? '' : '+'}${offset_px} CSS px (positive above)` +
                    (displaced ? offset_px > 0 ? ', too high' : ', too low' : '') +
                    (contained ? '' : '; label extends outside control (check clipping)'),
                    `label inside control and vertical centre offset within ±${tolerance_px} CSS px`,
                    'Inspect the rendered ink for clipping or uneven space above and below the caption. ' +
                    'Centre the line in the button and check its line height and vertical padding.',
                    {offset_px, tolerance_px, contained});
        }
        if (sentence === 'sure') {
            seen.size_exception = 'inline-link';
            seen.size_exception_reason = 'Visible text outside controls shares a line with this inline link. Only the size minimum is excepted.';
        } else if (Math.min(w, h) < target_px && !square) {
            if (sentence) inline.push(target);
            else add('REVIEW', 'state-target-size', where, `box ${w} × ${h} CSS px`, size,
                'Check the actual hit region, neighbours and applicable exceptions; enlarge it if needed.',
                {w, h, limit: target_px});
        }
        if (!hit)
            add('UNKNOWN', 'state-target-size', where, 'clipped or covered target',
                sentence === 'sure' ? 'a reachable hit region for this inline link' : size,
                'Inspect the usable hit region on the actual device, including overlays.', {reason: 'target'});
    }

    function judgeTarget(target) {
        const {where} = target;
        // Without its picture or the page's styles, a control could have any size.
        if (target.picture) unloaded.push(where);
        else if (unstyled) unstyledBoxes.push(where);
        else if (target.w) {
            judgeSize(target);
            if (!target.hit && target.obscured) obscured.push(where);
        }
        if (target.nameIssue)
            add('REVIEW', 'state-label-in-name', where, 'visible wording missing from the ARIA name',
                'an accessible name containing the visible label',
                'Compare the computed name with the visible wording; prefer naming the control by its own text.',
                {audit: 'label-content-name-mismatch'});
        if (target.purposeIssue)
            add('REVIEW', 'state-forms', where,
                target.purposeIssue === 'missing' ? 'no autocomplete value that names its purpose'
                    : 'autocomplete purpose may not match the input type',
                'a machine-readable purpose for listed fields about the person filling in the form',
                'Check whose data the label requests and whether it has a single purpose. ' +
                'If applicable, expose that purpose, for example with a matching autocomplete token.',
                {audit: target.purposeIssue === 'missing' ? 'autocomplete-missing' : 'autocomplete-valid'});
    }

    // Faults in the markup, by Lighthouse's name for each: the rule, what is there, what is needed and what to do.
    // A script could still add what is `absent`, and a stylesheet could hide it or what is `wrong`. Nothing undoes what is
    // `fixed`, and a person has to settle a `doubt`.
    const undoes = {absent: ['scripts', 'unsettled', 'styles', 'shadow'], template: ['scripts', 'unsettled', 'styles'],
                    wrong: ['styles'], fixed: [], doubt: []};
    const missing = codes => codes.filter(code => day.missing.has(code));
    const [names, forms, pictures, structure] = ['state-accessible-names', 'state-forms', 'shape-text-alternatives', 'state-semantic-structure'];
    const does = 'a name that says what it does', label = 'a visible label, linked to the field', text = 'a text alternative, or a mark that it is decoration';
    const faults = {
        'button-name': [names, 'absent', 'button without a name', does, 'Give it text or an aria-label.'],
        'input-button-name': [names, 'absent', 'button without a name', does, 'Put the words in its value.'],
        'input-image-alt': [names, 'absent', 'image button without a name', does, 'Put the words in its alt.'],
        'aria-command-name': [names, 'absent', 'control without a name', does, 'Give it text or an aria-label.'],
        'link-name': [names, 'absent', 'link without a name', 'a name that says where it goes', 'Give it text, or give its image an alt.'],
        'aria-required-attr': [names, 'absent', 'role without its state', 'every state that the role requires', 'Set the state, such as aria-checked, and keep it up to date.'],
        'aria-hidden-focus': [names, 'absent', 'keyboard focus inside aria-hidden', 'nothing hidden from screen readers takes focus', 'Make it inert, or stop hiding it.'],
        'aria-roles': [names, 'wrong', 'role that does not exist', 'a role from the ARIA standard', 'Correct the role or use a native element.'],
        'aria-valid-attr': [names, 'wrong', 'aria attribute that does not exist', 'attributes from the ARIA standard', 'Correct its spelling or remove it.'],
        label: [forms, 'absent', 'field without a label', label, 'Add a label element for it.'],
        'select-name': [forms, 'absent', 'field without a label', label, 'Add a label element for it.'],
        'aria-input-field-name': [forms, 'absent', 'field without a label', label, 'Name it with aria-labelledby.'],
        'aria-toggle-field-name': [forms, 'absent', 'choice without a label', label, 'Name it with its text or aria-labelledby.'],
        'placeholder-only': [forms, 'absent', 'a placeholder but no label linked to it', label,
            'Link the label beside it with for and id, or add one. The placeholder goes when someone types.'],
        'image-alt': [pictures, 'absent', 'image without a text alternative', text, 'Say in alt what it tells people, or set alt="" for decoration.'],
        'svg-img-alt': [pictures, 'absent', 'image without a text alternative', text, 'Add a title element or an aria-label, or hide decoration with aria-hidden.'],
        'object-alt': [pictures, 'absent', 'object without a text alternative', text, 'Add an aria-label.'],
        'video-caption': [pictures, 'doubt', 'video without a captions track', 'captions for everything that is said', 'Add a track, unless the video is silent or shows its own captions.'],
        'frame-title': [structure, 'absent', 'frame without a title', 'a title that says what is in the frame', 'Set its title.'],
        list: [structure, 'wrong', 'list that holds more than list items', 'only list items directly inside a list', 'Move the rest into a list item or out of the list.'],
        listitem: [structure, 'wrong', 'list item outside a list', 'every list item in a list', 'Put it in a ul or ol element.'],
        'definition-list': [structure, 'wrong', 'description list that holds more than terms and descriptions', 'only terms and descriptions directly inside it', 'Move the rest out of the list.'],
        dlitem: [structure, 'wrong', 'term or description outside a description list', 'every term and description in a list', 'Put it in a dl element.'],
        'td-headers-attr': [structure, 'wrong', 'cell that names a header its table does not have', 'the ids of header cells in the same table', 'Correct the ids, or use th elements with scope.'],
        'heading-order': [structure, 'doubt', 'heading that skips a level', 'levels that go down one at a time', 'Check that its level fits its place in the page.'],
        'no-heading': [structure, 'doubt', 'no headings', 'headings that show how the page is organised', 'Mark up the titles of its parts as headings.'],
        'link-text': ['state-link-purpose', 'doubt', 'link text that does not say where it goes', 'a purpose that is clear from the text, or from its sentence, list item or table headers', 'Check the words around it, or reword it.'],
        'broken-fragment': ['state-link-purpose', 'doubt', 'link to a part of the page that does not exist', 'a target that exists', 'Correct the link or the id, unless a script handles it.'],
        'skip-link': ['state-bypass-blocks', 'absent', 'skip link that leads nowhere', 'a target at the start of the main content', 'Give the main content the id that the link names.'],
        'meta-refresh': ['time-limits', 'fixed', 'page that reloads or moves on by itself', 'people can switch off, adjust or extend the time', 'Remove the refresh and let people choose when.'],
        'link-in-text-block': ['color-not-alone', 'wrong', 'told apart only by its colour', 'an underline or another cue besides colour', 'Underline the link.'],
        accesskeys: ['state-platform-conventions', 'wrong', 'access key that another control has too', 'a key for one control only', 'Give it another key or none.'],
        'paste-preventing-inputs': ['state-platform-conventions', 'wrong', 'field that refuses pasted text', 'pasting works', 'Remove the onpaste handler.'],
        tabindex: ['state-focus-order', 'doubt', 'tabindex above 0', 'keyboard focus in the order of the page', 'Use 0, and put the element where it belongs in the source.'],
        'clickable-non-control': ['shape-signifiers', 'doubt', 'element looks or acts clickable without a button or link role or keyboard focus', 'a native button or link, or an interactive role with keyboard support', 'Use a native <button> or <a href>, or add a role, tabindex="0" and keyboard activation.'],
        'forced-colors-boundary': ['color-forced-colors', 'doubt', 'filled control without border or outline in forced colours', 'a visible border, outline or @media (forced-colors: active) rule', 'Add a transparent border or an explicit forced-colors outline so the control keeps its edge.'],
        'media-aspect-distorted': ['shape-media-proportion', 'doubt', 'media element stretched beyond its natural aspect ratio', 'aspect ratio matching intrinsic media proportions', 'Remove fixed stretching or use object-fit: cover / preserveAspectRatio="xMidYMid meet".'],
        'value-hierarchy-flat': ['color-value-hierarchy', 'doubt', 'adjacent differently coloured controls collapse to nearly equal luminance in greyscale', 'distinct luminance tiers or an outline, size or weight cue', 'Separate priority tiers by lightness or another cue besides hue alone.'],
        'scrollable-region-focusable': ['state-scrollable-region-keyboard', 'absent', 'overflowing scrollable region cannot be reached by keyboard', 'a keyboard-focusable descendant or tabindex="0" with a label', 'Add tabindex="0" and an accessible label to the overflowing scroll container so keyboard users can scroll it.'],
        'dead-control': ['state-dead-controls', 'wrong', 'link uses a dead javascript: URL that performs no real navigation', 'a real route, button handler or disabled state', 'Replace javascript: links with a real href or a <button> wired to an actual state change.'],
        'silent-truncation': ['space-silent-truncation', 'doubt', 'text truncated or clamped with overflow hidden and no visible reveal', 'wrapping, an expanded container, or a keyboard-accessible full-text reveal', 'Let the text wrap or expand, or provide a keyboard-accessible reveal such as a disclosure or dialog.'],
        'reading-order-diverged': ['space-reading-order', 'doubt', 'container reverses or reorders visual items away from DOM order', 'visual reading sequence matching DOM order', 'Put elements in reading order in the DOM instead of reversing with flex-direction or CSS order.'],
        'tight-line-height': ['type-line-height', 'doubt', 'multi-line prose uses line height below 1.25× its font size', 'line height at least 1.25×–1.5× for readable multi-line prose', 'Increase line-height so adjacent lines do not crowd or collide.'],
        'wide-prose-measure': ['type-measure', 'doubt', 'multi-line paragraph spans wider than roughly 95 characters', 'moderate prose measure (around 45–85 characters per line)', 'Constrain long-form paragraphs with max-width so lines remain easy to track.'],
        'cramped-line-box': ['type-box-height', 'doubt', 'clipped text box sets line height below its font size', 'line height and box padding that leave ascenders and descenders unclipped', 'Increase line-height or remove vertical overflow clipping on text containers.'],
        'non-tabular-table-numbers': ['type-tabular-numerals', 'doubt', 'numeric table column omits tabular numerals or monospace alignment', 'tabular-nums or a monospace font on aligned numeric columns', 'Set font-variant-numeric: tabular-nums on numeric table columns so digits align.'],
        'missing-overscroll-containment': ['state-scroll-containment', 'doubt', 'scrollable modal dialog leaves overscroll-behavior at auto', 'overscroll-behavior: contain on scrollable modal dialogs', 'Set overscroll-behavior: contain so scrolling inside the modal does not scroll the page behind it.'],
        'orientation-lock': ['space-device-orientation', 'doubt', 'orientation media query hides body or main content', 'content remains available in both portrait and landscape orientations', 'Remove orientation-based hiding rules and adapt layout to both orientations instead.'],
        'unpausable-motion': ['time-pause', 'doubt', 'continuous or auto-playing motion lacks pause control or reduced-motion fallback', 'a visible pause/stop control or prefers-reduced-motion fallback for moving content', 'Add a pause/stop control or respect @media (prefers-reduced-motion: reduce).'],
        'weak-figure-ground': ['depth-figure-ground', 'doubt', 'borderless, shadowless surface differs only faintly in luminance from its parent', 'clear luminance separation, a hairline border, or distinct elevation between adjacent surfaces', 'Increase surface contrast or add a subtle hairline border/outline so boundaries remain distinguishable.'],
        'hover-only-content': ['state-hover-content', 'doubt', 'hover-styled popup or descendant disables pointer events', 'hover-triggered content remains hoverable, dismissible, and persistent', 'Remove pointer-events: none on hover-revealed content so users can move the pointer onto it.'],
        'rapid-flashing': ['time-flashing', 'doubt', 'infinite CSS animation cycles faster than 3 times per second', 'at most 3 flashes per second, or safe flashing area limits', 'Slow the animation cycle above 334 ms or remove rapid flashing entirely.'],
        'copy-blocked': ['state-clipboard', 'doubt', 'user-select: none blocks copying data, code or error text', 'copyable identifiers, values, code and error text remain selectable', 'Remove user-select: none from data, code, table cells and error messages.'],
        'error-text-clipped': ['type-error-wrap', 'doubt', 'error or alert text disables wrapping and clips horizontally', 'error messages and recovery instructions wrap without truncation', 'Remove white-space: nowrap and overflow clipping on error and alert messages.'],
        'unisolated-bidi': ['type-bidirectional', 'doubt', 'right-to-left text embeds an unisolated Latin identifier, path or URL', 'embedded IDs, paths and URLs isolated with <bdi> or unicode-bidi: isolate', 'Wrap embedded LTR identifiers, paths and URLs in <bdi> or set unicode-bidi: isolate.'],
        'unsafe-amount-format': ['type-critical-amounts', 'doubt', 'amount uses a bare leading decimal, trailing .0, or no space before a unit', 'leading zero before decimals (0.5), no trailing .0 on whole doses (5), and a space before letter units', 'Write 0.5 instead of .5, 5 instead of 5.0, and insert a space before letter units.'],
        'broken-grapheme': ['type-grapheme-integrity', 'doubt', 'text contains a replacement character, orphaned joiner/combining mark, or split flag emoji', 'text is edited and truncated only at extended grapheme cluster boundaries', 'Use Intl.Segmenter or grapheme-aware slicing so emojis and accented characters are never split.'],
        'justified-prose-rivers': ['type-flush-left', 'doubt', 'long left-to-right prose uses full justification without automatic hyphenation', 'flush-left (or hyphenated) prose without distracting word-space rivers', 'Use text-align: start/left for long Latin prose, or enable hyphens: auto.'],
        'cursive-letter-spacing': ['type-scripts', 'doubt', 'non-zero letter-spacing breaks joining strokes in Arabic, Syriac or Indic script', 'zero letter-spacing on cursive joining scripts', 'Reset letter-spacing: 0 on elements containing joining scripts.'],
        'fake-unicode-styling': ['state-semantic-structure', 'doubt', 'Unicode mathematical alphanumeric symbols used as faux bold/italic outside <math>', 'real HTML/CSS typography (<strong>, <em>) so screen readers read plain words', 'Replace fake Unicode styled letters with semantic markup and CSS font styles.'],
        'forced-colors-text-clip': ['color-forced-colors', 'doubt', 'background-clip: text with transparent fill lacks a forced-colors fallback', 'visible text ink restored under @media (forced-colors: active)', 'Restore color: CanvasText and background-clip: border-box inside @media (forced-colors: active).'],
        'blend-mode-contrast-risk': ['color-contrast', 'doubt', 'text element uses mix-blend-mode: difference or exclusion', 'verifiable foreground/background contrast in every resting and scrolled position', 'Avoid difference/exclusion blend modes on body or label text, or verify worst-case composited pixels.'],
        'pattern-glare-stripes': ['color-pattern-glare', 'doubt', 'large area uses tight high-contrast repeating stripes (period <= 24 px)', 'wide or low-contrast background textures that avoid grating glare', 'Increase stripe spacing above 24 px or reduce contrast between pattern stops below 3:1.'],
        'wide-gamut-no-fallback': ['color-gamut-fallback', 'doubt', 'display-p3 colour lacks an explicit sRGB fallback declaration', 'an explicit sRGB value before wide-gamut display-p3 rules or @supports guard', 'Declare an sRGB fallback colour first and gate display-p3 inside @supports (color: color(display-p3 1 0 0)).'],
        'unsafe-word-break': ['type-line-breaks', 'doubt', 'Latin prose or labels set word-break: break-all', 'normal word boundaries or overflow-wrap: anywhere only on long tokens', 'Remove word-break: break-all from prose and labels so words and value-unit pairs stay intact.'],
        'sticky-without-scroll-margin': ['space-sticky-occlusion', 'doubt', 'top fixed/sticky bar paired with anchor target lacking scroll-margin-top', 'scroll-margin-top or html scroll-padding-top at least as tall as the sticky bar', 'Set scroll-margin-top on anchored sections or scroll-padding-top on html.'],
        'viewport-cover-no-safe-area': ['space-safe-area', 'doubt', 'viewport-fit=cover set without safe-area-inset padding in CSS', 'content padded past cutouts and gesture bars using env(safe-area-inset-*)', 'Apply env(safe-area-inset-*) padding to top, side and bottom chrome when using viewport-fit=cover.'],
        'hit-box-incongruent': ['space-hit-box-congruence', 'doubt', 'transparent control hit rect diverges by more than 12 px from its single painted child', 'visible control frame matching its active hit region', 'Align the visible box/padding with the interactive element hit area.'],
        'mandatory-snap-oversized': ['state-scroll-fidelity', 'doubt', 'mandatory scroll-snap container holds a child larger than its scrollport', 'proximity snap or items sized within the scrollport so lower content remains reachable', 'Switch scroll-snap-type to proximity or shrink snap items to fit the viewport.'],
        'assertive-or-atomic-live-region': ['state-live-region-pacing', 'doubt', 'large live region sets aria-atomic="true" or assertive announcement', 'polite, delta-only live announcements (aria-atomic="false")', 'Remove aria-atomic="true" on multi-item regions and announce only the changed status text.'],
        'ambiguous-math-markup': ['type-math-notation', 'doubt', 'superscript/subscript flattened to baseline or raw ^ inside MathML', 'true vertical displacement for exponents/subscripts or structured <msup>/<msub>', 'Keep sup/sub styled vertically and use proper MathML elements instead of raw ^ characters.'],
        'disabled-without-reason': ['state-disabled-reason', 'doubt', 'disabled button relies on title tooltip without aria-describedby', 'a visible, programmatically associated reason (aria-describedby) explaining why it is disabled', 'Put the prerequisite text beside the control and link it via aria-describedby.'],
        'clipped-anchored-overlay': ['space-anchored-overlay', 'doubt', 'open non-modal popover, menu, listbox or tooltip is clipped by an overflow ancestor or extends off-viewport', 'anchored overlays rendered in the top layer or clamped inside the viewport and tied to their trigger', 'Use the Popover API top layer or flip/shift clamping so anchored overlays stay fully visible.'],
        'unbordered-heatmap-contrast': ['color-simultaneous-contrast', 'doubt', 'adjacent unbordered colour-encoded grid or table cells (9+ cells, 3+ fills) lack gutters or numeric readouts', 'neutral hairline gutters, stepped legend bins or numeric readouts so surround contrast cannot shift perceived values', 'Separate adjacent heatmap cells with neutral hairline gutters and provide visible or hover/focus numeric readouts.'],
        'unannounced-status-message': ['state-announcements', 'doubt', 'visible error, toast or status message lacks a live region (role="alert"|"status"|"log", aria-live or <output>)', 'asynchronous results, errors and status messages exposed via live-region semantics without moving focus', 'Add role="status" or aria-live="polite" (or role="alert" for urgent errors) on the status/error container.'],
        'down-event-activation': ['state-pointer-cancellation', 'doubt', 'control binds a pointer-down handler (onmousedown/onpointerdown/ontouchstart) without an up/click handler', 'activation on pointerup/click so users can slide off to cancel, or an explicit abort/undo/essential reason', 'Move activation from mousedown/pointerdown/touchstart to click or pointerup, or provide abort/undo.'],
        'drag-without-alternative': ['state-drag-alternative', 'doubt', 'draggable element has no visible single-pointer alternative control in its row or list', 'a single-pointer alternative (button, menu, select or input) achieving the same result without dragging', 'Add a visible move/reorder/connect control (such as Move up/down buttons or a selector) operable with single clicks.'],
        'unreadable-caption-overlay': ['time-caption-fidelity', 'doubt', 'caption styling or overlay fails >=4.5:1 contrast over #000/#FFF or overlaps player controls', 'timed captions with >=4.5:1 contrast over both black and white frames (or an opaque scrim) and clear of controls', 'Add a dark opaque caption backdrop (>=70% opacity, >=4.5:1 contrast) and position captions clear of player controls.'],
        'redundant-form-entry': ['state-redundant-entry', 'doubt', 'form requests the same non-secret information twice without prefill or reuse option', 'prefilled values, selectable reuse or single-entry non-secret fields (exempting essential/security re-entry)', 'Remove duplicate confirm fields or prefill/offer a "same as" option for repeated non-secret data.'],
        'dangling-aria-ref': ['state-aria-reference-integrity', 'absent', 'ARIA or label attribute points to an ID that does not exist in the document', 'every IDREF token resolves to a unique live element ID in the document', 'Fix the ID spelling, mount the referenced element, or switch to native HTML semantics.'],
        'ambiguous-aria-ref': ['state-aria-reference-integrity', 'fixed', 'ARIA or label attribute points to an ID shared by multiple elements', 'exactly one element per referenced ID', 'Give each target a unique ID and point the reference to the intended one.'],
        'unmounted-aria-panel': ['state-aria-reference-integrity', 'doubt', 'collapsed control refers to a panel not in the document', 'exactly one matching panel when expanded', 'Open the disclosure and check that the panel mounts with the referenced ID.'],
        'placeholder-stub-text': ['state-placeholder-content', 'wrong', 'visible text contains unrendered template tokens, Lorem ipsum or explicit placeholder markers', 'verified product copy, an explicit demo label, or an honest empty state', 'Replace placeholder/stub copy with real data or an explicit empty/demo notice.'],
        'decorative-control-mimic': ['shape-false-affordance', 'doubt', 'non-interactive badge or dot mimics button styling, hover lift or live pulsing telemetry', 'passive decoration visually distinct from active controls and live status indicators', 'Remove button fill/hover styling or pulsing animation from passive elements, or make them real controls/live indicators.'],
        'tautological-alt': ['shape-text-alternatives', 'doubt', 'image alternative text is purely generic or a raw filename', 'a meaningful description of what the image conveys, or alt="" for decoration', 'Describe the image content/purpose concisely, or mark pure decoration with alt="".'],
        'generic-aria-label': ['state-accessible-names', 'doubt', 'control aria-label uses a generic role word instead of describing its action', 'an accessible name describing what the control does or opens', 'Replace generic labels like "button" or "link" with the specific action or destination.'],
        'empty-hash-control': ['state-dead-controls', 'doubt', 'link uses a bare # placeholder href without a handler or destination', 'a real route, fragment target, working button or disabled state', 'Replace bare href="#" with a real destination, fragment ID, or a <button> wired to an action.'],
        'unfocusable-aria-control': ['state-keyboard', 'absent', 'custom ARIA widget role cannot receive keyboard focus', 'a native <button>/<a href> or tabindex="0" with keyboard activation', 'Use a native HTML control, or add tabindex="0" and Enter/Space keyboard handlers.'],
        'nested-interactive': [structure, 'wrong', 'interactive control nested inside another interactive control', 'flat, non-nested interactive controls', 'Separate the nested button or link from its interactive ancestor so each control has one clear activation target.'],
        'aria-state-mismatch': ['state-aria-reference-integrity', 'doubt', 'ARIA expanded or error state contradicts the controlled element visibility', 'aria-expanded and aria-errormessage state matching the rendered DOM', 'Sync aria-expanded with panel visibility and keep referenced error text visible when aria-invalid="true".'],
        'stub-click-handler': ['state-dead-controls', 'wrong', 'click handler only logs, alerts or does nothing, with no uncancelled native action', 'a real working action handler, navigation destination, or disabled state', 'Restore the native action, implement the handler or remove the placeholder control.'],
        'placeholder-asset-url': ['state-placeholder-content', 'doubt', 'image or link points to a dummy placeholder-asset host', 'real hosted product media or an explicit empty/demo state', 'Replace placeholder image or link URLs with real product assets before publishing.']
    };
    function judgeMarkup() {
        const alike = new Map(), outside = whole ? [] : ['broken-fragment', 'skip-link', 'no-heading'];
        for (const {code, where, box, unsure, templateOnly, foreground, background} of day.markup) {
            if (box && where && where !== 'document' && !(where in observations.element_boxes)) {
                observations.element_boxes[where] = box;
            }
            if (outside.includes(code)) continue;
            const ratio = foreground && contrastOf(foreground, background);
            if (ratio >= limits.ui_ratio) continue;
            const pending = templateOnly && (day.missing.has('scripts') || day.missing.has('unsettled'));
            const key = [code, unsure, pending || '', foreground, background].join();
            if (!alike.has(key)) alike.set(key, {code, unsure, pending, places: [], ...ratio && {ratio, limit: limits.ui_ratio, foreground, background}});
            alike.get(key).places.push(where);
        }
        for (const {code, unsure, pending, places, ...numbers} of alike.values()) {
            const [rule, kind, seen, needed, next] = faults[code], unless = missing(undoes[pending ? 'template' : kind]);
            if (code === 'dead-control' && unsure) {
                add('REVIEW', rule, places[0], 'JavaScript link with an unverified action', 'a real navigation or state change',
                    'Activate the link by keyboard and pointer and verify the expected change on the live page.',
                    {audit: code, places},
                    'The URL or click handler may run an action. The markup does not establish its effect.');
                continue;
            }
            add(unsure || unless.length || kind === 'doubt' ? 'REVIEW' : 'FAIL', rule, places[0],
                numbers.ratio ? `${seen}, ${shown(numbers.ratio)} against the words around it` : seen,
                needed, next, {audit: code, ...unless.length && {unless}, ...places[0] !== 'document' && {places}, ...numbers});
        }
    }

    // Text outside the current contrast sample. Only native inactivity supports the exception.
    const unshown = {hidden: 'out of sight', folded: 'in folded details', disabled: 'in disabled controls'};
    let text_runs = day.runs.size, text_unmeasured = 0, text_skipped = 0;
    // Say once per reason what wasn't measured, and where. In the dark scheme, say only what is new.
    function judgeGaps(shot, known) {
        const rows = new Map(), prefix = known ? 'dark scheme: ' : '', scheme = known ? 'dark' : 'light';
        const record = (code, where) => rows.has(code) ? rows.get(code).push(where) : rows.set(code, [where]);
        for (const [code, places] of shot.missing)
            for (const where of places) if (!known?.missing.get(code)?.has(where)) record(code, where);
        const other = known || night;
        for (const [id, code] of shot.unread) {
            const also = other?.unread.get(id);
            if (known && also === code) continue;
            if (code in unshown) {
                // Hidden in one theme is not an extra skipped run if visible in the other.
                if (other?.runs.has(id) || also && !(also in unshown)) continue;
                const proof = !known && !unstyled && !shot.missing.has('unsettled') && shot.nonrendered?.get(id);
                if (proof && (!other || other.nonrendered?.get(id)?.reason === proof.reason))
                    (observations.nonrendered_text ??= []).push({where: id, scheme, ...proof});
                if (!known || !also) text_skipped++;
            } else if (!known || !also || also in unshown) text_unmeasured++;
            record(code, id);
        }
        const disabled = rows.get('disabled');
        rows.delete('disabled');
        const obscured = Object.keys(unshown).filter(code => rows.has(code)).map(code => [code, rows.get(code)]);
        for (const [code] of obscured) rows.delete(code);
        if ((!night || known) && !text_runs && !text_unmeasured && !day.missing.size && !night?.missing.size) record('empty', 'document');

        for (const [reason, places] of rows) {
            const count = places[0] === 'document' ? 0 : elements(places);
            add('UNKNOWN', 'color-contrast', places[0], prefix + (reason === 'outside' ? `${some(count, 'element')} outside the sampled screens`
                : reasons[reason] + (count ? ` in ${some(count, 'element')}` : '')),
                'stable visible text on a known background',
                'Inspect the live rendering with its resources loaded; verify actual ink and background samples.',
                {scheme, reason, count, places});
        }
        if (obscured.length) {
            const places = obscured.flatMap(([, places]) => places), count = elements(places);
            const folded = obscured.some(([code]) => code === 'folded');
            add('REVIEW', 'color-contrast', places[0], `${prefix}text in ${some(count, 'element')} not judged: ` +
                obscured.map(([code, places]) => `${elements(places)} ${unshown[code]}`).join(', '),
                'everything people need to read is in sight and measured',
                'Show each one, such as a menu, a dialog or an error message, and check it there.' +
                (folded ? ' For folded details, check a copy of the page with an open attribute on each.' : ''),
                {scheme, reason: 'skipped', count, places},
                'Hidden or folded text may be needed when shown. Its visible contrast was not measured.');
        }
        if (disabled) {
            const count = elements(disabled);
            add('REVIEW', 'color-contrast', disabled[0], `${prefix}text in ${some(count, 'element')} not judged: ${count} ${unshown.disabled}`,
                'readable text whenever the control is active',
                'Preserve the inactive styling. Check the enabled state and any separate instructions.',
                {scheme, reason: 'skipped', count, places: disabled},
                'Native :disabled applies. WCAG 1.4.3 exempts text inside inactive controls only while disabled.', 'exempt');
        }
    }

    for (const run of day.runs.values()) if (run) judgeText(run, 'light');
    if (night) for (const [id, run] of night.runs) {
        const previous = day.runs.get(id);
        if (previous === undefined) text_runs++;
        if (run) judgeText(run, 'dark', previous);
    }
    for (const scheme of ['light', 'dark']) {
        const hits = halation[scheme];
        if (!hits.length) continue;
        const places = hits.map(({where}) => where);
        const maxFgL = Math.max(...hits.map(({fgL}) => fgL)), minBgL = Math.min(...hits.map(({bgL}) => bgL));
        const inkTarget = limits.ink_max ?? 0.9;
        add('REVIEW', 'color-polarity', places[0],
            `${scheme === 'dark' ? 'dark scheme: ' : ''}body text luminance ${Number(maxFgL.toFixed(3))} on dark ground (${Number(minBgL.toFixed(3))}) in ${some(elements(places), 'element')}`,
            `primary dark-mode ink luminance at or below ${inkTarget}`,
            'Consider softening pure-white body text slightly (for example #E6EAF0) on near-black grounds to limit halation.',
            {audit: 'dark-ink-halation', scheme, ink_luminance: Number(maxFgL.toFixed(3)), bg_luminance: Number(minBgL.toFixed(3)), count: elements(places), places});
    }
    for (const scheme of ['light', 'dark']) {
        const places = chromo[scheme];
        if (!places.length) continue;
        add('REVIEW', 'color-contrast', places[0],
            `${scheme === 'dark' ? 'dark scheme: ' : ''}text below 18 px pairs saturated red and blue in ${some(elements(places), 'element')} (narrow optical shimmer review, not a general chroma ban)`,
            'no unintended optical shimmer on small text pairing saturated red and saturated blue',
            'Check whether the pair shimmers visually at reading size (< 18 px); adjust one colour only if shimmer is present, unless the pairing is intentional.',
            {audit: 'chromostereopsis-pair', scheme, count: elements(places), places});
    }
    for (const scheme of ['light', 'dark']) {
        const hits = protan[scheme];
        if (!hits.length) continue;
        const places = hits.map(({where}) => where);
        const worst = hits.reduce((a, b) => b.protanRatio < a.protanRatio ? b : a);
        add('REVIEW', 'color-protan-contrast', places[0],
            `${scheme === 'dark' ? 'dark scheme: ' : ''}red-dominant pair drops to ${shown(worst.protanRatio)} under protanopia in ${some(elements(places), 'element')}`,
            `at least ${worst.limit}:1 under protanopia luminance projection, in addition to the applicable sRGB text minimum`,
            'Raise luminance separation on red text or dark red badges so protanopic readers retain readable contrast.',
            {audit: 'protan-contrast-drop', scheme, protan_ratio: Number(worst.protanRatio.toFixed(4)), limit: worst.limit, count: elements(places), places});
    }
    if (day.overlaps.size) {
        const collisions = [];
        for (const {pair, inset} of day.overlaps.values()) {
            if (!inset || unstyled) {
                collisions.push(pair);
                continue;
            }
            add('REVIEW', 'space-no-overlap', pair[0],
                `Search submit occupies ${inset.occupied_px} CSS px of ${inset.padding_px} CSS px reserved at the field edge`,
                'the button leaves the editable area clear',
                'Preserve the inset. Test long queries, keyboard focus, activation and reflow on the live form.',
                {audit: 'peer-overlap', count: 1, places: pair, ...inset},
                'The same form’s submit button fits inside the search field’s end padding. Both centres take hits; focus and activation are unverified.',
                'intentional');
        }
        if (collisions.length) {
            const places = [...new Set(collisions.flat())];
            add('REVIEW', 'space-no-overlap', places[0],
                `${some(collisions.length, 'overlapping control pair')}`,
                'no accidental overlap between unrelated interactive controls',
                'Test both controls. If either is obstructed, increase spacing, wrap the row or adjust positioning.',
                {audit: 'peer-overlap', count: collisions.length, places},
                'Control fragments overlap. The geometry does not establish a deliberate arrangement with usable hit areas.');
        }
    }
    for (const target of day.targets.values()) judgeTarget(target);
    if (obscured.length)
        add('REVIEW', 'state-focus-order', obscured[0], `${some(obscured.length, 'control')} covered by a fixed or sticky overlay`,
            'every focusable control stays visible and uncovered',
            'Add scroll-margin or adjust sticky/fixed bars so focused controls are not hidden behind them.',
            {audit: 'focus-obscured', count: obscured.length, places: obscured});
    if (inline.length) {
        const least = inline.reduce((a, b) => Math.min(b.w, b.h) < Math.min(a.w, a.h) ? b : a);
        add('REVIEW', 'state-target-size', inline[0].where, `${some(inline.length, 'link')} below the minimum, perhaps in a sentence`, size,
            'Check that each sits in a sentence, where a link can be smaller.',
            {w: least.w, h: least.h, limit: target_px, count: inline.length, places: inline.map(({where}) => where)});
    }
    if (day.unseen.size)
        add('UNKNOWN', 'state-target-size', [...day.unseen][0], `${some(day.unseen.size, 'control')} outside the sampled screens`, size,
            'Bring each one into view, for example by scrolling its panel, and measure it there.',
            {reason: 'unseen', count: day.unseen.size, places: [...day.unseen]});
    if (unloaded.length)
        add('UNKNOWN', 'state-target-size', unloaded[0], `${some(unloaded.length, 'control')} around a picture that was not loaded`, size,
            'Open the page with its pictures and measure each one there.',
            {reason: 'picture', count: unloaded.length, places: unloaded});
    if (unstyledBoxes.length)
        add('UNKNOWN', 'state-target-size', unstyledBoxes[0], `stylesheet unavailable; ${some(unstyledBoxes.length, 'control')} not sized`, size,
            'Supply the stylesheet, or --root for a built site with root-relative links, and repeat.',
            {reason: 'styles', count: unstyledBoxes.length, places: unstyledBoxes});
    judgeMarkup();
    judgeGaps(day);
    if (night) judgeGaps(night, day);

    // Phones shrink a page that is laid out wider than they are.
    const {phone_px, zoom_locked} = day.page, laid_px = phone_px === 'unset' ? 980 : phone_px;
    if (whole && laid_px > 480)
        add('REVIEW', 'type-user-scaling', 'document', phone_px === 'unset' ? 'no viewport setting for phones'
                : `viewport set to ${laid_px} CSS px on phones`, "a page as wide as the phone's screen, with text at its own size",
            'Set <meta name="viewport" content="width=device-width, initial-scale=1"> and check the page on a phone. As it is, a phone lays it out ' +
            `about ${laid_px} px wide and shrinks it: on a 390 px screen, 15 px text looks like ${Math.round(15 * 390 / laid_px)} px.`,
            {phone_px: laid_px});
    if (whole && zoom_locked === true)
        add('FAIL', 'type-user-scaling', 'document', 'The viewport requests a zoom limit below 200%. Device enforcement was not tested',
            'a viewport declaration allowing at least 200% zoom',
            'Remove user-scalable=no or user-scalable=0 and any maximum-scale below 2 from the viewport meta element.', {audit: 'meta-viewport'});
    if (whole && zoom_locked === null)
        add('UNKNOWN', 'type-user-scaling', 'document', 'repeated or malformed viewport settings leave the requested zoom limit unclear',
            'one unambiguous viewport declaration',
            'Check the viewport elements and separate each setting with a comma. Then check zoom on a phone.',
            {audit: 'meta-viewport', reason: 'viewport', count: 0});

    const kept = 'no loss or two-axis scrolling for ordinary content';
    // Without the page's styles, nothing says how it fits a narrow screen.
    const {overflow, wide, cut, gone} = unstyled ? {overflow: 0, wide: [], cut: [], gone: []} : reflow;
    if (unstyled)
        add('UNKNOWN', 'type-user-scaling', 'document', 'stylesheet unavailable; narrow layout not judged', kept,
            'Supply the stylesheet, or --root for a built site with root-relative links, and repeat.', {reason: 'styles', count: 0});
    if (overflow > 0)
        add('REVIEW', 'type-user-scaling', '320 × 800 viewport', `${overflow} CSS px horizontal overflow`, kept,
            'Find the overflowing item; check whether two dimensions are essential and reflow surrounding content.',
            {overflow_px: overflow, places: wide});
    if (cut.length)
        add('REVIEW', 'type-user-scaling', cut[0], `text in ${some(elements(cut), 'element')} cut off at 320 CSS px wide`, kept,
            'Wrap the text or let its box grow; check that a shortened label has another route to its full wording.',
            {count: elements(cut), places: cut});
    // Only what was in view on the wide screen. A drawer or a slide that is out of the way there, too, isn't lost here.
    const lost = gone.filter(id => day.runs.has(id) || day.targets.get(id)?.hit ||
        day.unread.has(id) && !['outside', 'covered', 'limit', ...Object.keys(unshown)].includes(day.unread.get(id)));
    if (lost.length)
        add('REVIEW', 'type-user-scaling', lost[0], `${some(elements(lost), 'element')} pushed out of reach at 320 CSS px wide`, kept,
            'Wrap or stack the row, or let its box scroll. If this is a drawer or a carousel, check that a control brings it back.',
            {count: elements(lost), places: lost, out_of_reach: true});
    if (!unstyled && spacing?.cut?.length) {
        const cutIds = spacing.cut;
        add('REVIEW', 'type-spacing-override', cutIds[0], `text in ${some(elements(cutIds), 'element')} cut off when text spacing increases`,
            'text remains unclipped at 1.5 line height, 0.12 em letter spacing, 0.16 em word spacing and 2 em paragraph spacing',
            'Avoid fixed heights with overflow: hidden on text containers so spacing overrides do not clip content.',
            {audit: 'text-spacing-clipped', count: elements(cutIds), places: cutIds});
    }
    if (!unstyled && zoom?.cut?.length) {
        const cutIds = zoom.cut;
        add('REVIEW', 'type-user-scaling', cutIds[0], `text in ${some(elements(cutIds), 'element')} cut off at 200% font size`,
            'text remains unclipped when font sizes double to 200%',
            'Allow text containers to grow vertically and wrap instead of using fixed heights with overflow: hidden.',
            {audit: 'text-zoom-clipped', count: elements(cutIds), places: cutIds});
    }
    if (!unstyled && zoom?.overflow > 0 && !overflow)
        add('REVIEW', 'type-user-scaling', '1280 × 800 at 200% text', `${zoom.overflow} CSS px horizontal overflow at 200% font size`, kept,
            'Let fixed-width boxes wrap or expand so doubling text size does not cause sideways scrolling.',
            {overflow_px: zoom.overflow, zoom_overflow: true, places: []});
    if (!unstyled && (orientation?.overflow > 0 || orientation?.cut?.length))
        add('REVIEW', 'space-device-orientation', orientation?.cut?.[0] || '568 × 320 viewport',
            orientation?.overflow > 0
                ? `${orientation.overflow} CSS px horizontal overflow in landscape viewport (568 × 320)`
                : `text in ${some(elements(orientation.cut), 'element')} cut off in landscape viewport (568 × 320)`,
            'content adapts cleanly across portrait and landscape viewports without overflow or clipping',
            'Ensure responsive layouts reflow cleanly in narrow landscape as well as portrait viewports.',
            {audit: 'orientation-reflow', overflow_px: orientation?.overflow || 0, places: orientation?.wide || orientation?.cut || []});
    if (whole) {
        const {language, lang_given, title, live} = day.page;
        observations.page = {language, title, zoom_locked};
        // An omitted script cannot change the supplied markup. A failed dependency can leave the live DOM incomplete.
        const pending = missing(['scripts', 'unsettled']);
        const status = live && pending.length ? 'REVIEW' : 'FAIL';
        const open = live && pending.length && {unless: pending};
        const scope = live ? 'the sampled live DOM' : 'the supplied HTML' + (pending.length ? '. The live page may differ' : '');
        if (!language)
            add(lang_given ? 'FAIL' : status, 'type-language', 'html',
                lang_given ? 'a lang attribute that names no language' : `The root lang attribute is missing or blank in ${scope}`,
                "a lang attribute naming the page's language",
                lang_given ? 'Correct its value. A tag looks like en or en-GB, with a hyphen.' : 'Set lang on the html element and mark passages in other languages.',
                {audit: lang_given ? 'html-lang-valid' : 'html-has-lang', ...!lang_given && open});
        if (!title)
            add(status, 'state-orientation', 'document', `The page title is missing or blank in ${scope}`, 'a title describing the topic or purpose',
                'Add a title element that names this page.', {audit: 'document-title', ...open});
    }
    if (day.concealed.size) {
        const places = [...day.concealed], unless = missing(['scripts', 'unsettled', 'styles']);
        add('REVIEW', 'state-focus-order', places[0], `${some(places.length, 'focusable control')} out of sight, without a style that shows ` +
            `${places.length === 1 ? 'it' : 'them'} on focus`,
            'every focus stop is visible; hidden and departed views take no focus',
            'Tab to each. Show it on focus, as a skip link should be, or make the hidden view inert.',
            {audit: 'focus-hidden', ...unless.length && {unless}, count: places.length, places});
    }
    if (day.targets.size)
        add('REVIEW', 'state-focus-visible', 'document', 'keyboard interaction not exercised', 'visible focus clear of overlays',
            'Tab and Shift+Tab through the live page; check each stop and its contrast.');

    if (!whole)
        add('UNKNOWN', 'state-orientation', 'document', 'only a section of a page', 'a whole page',
            'Check the whole page for its title, language, phone setting, headings and links within the page.', {reason: 'section', count: 0});

    const counts = {text_runs, text_unmeasured, text_skipped,
                    targets: observations.targets.length,
                    targets_unmeasured: day.unseen.size + unloaded.length + unstyledBoxes.length, FAIL: 0, REVIEW: 0, UNKNOWN: 0};
    for (const finding of findings) counts[finding.status]++;
    const textTotal = counts.text_runs + counts.text_unmeasured;
    const targetTotal = counts.targets + counts.targets_unmeasured;
    counts.text_coverage = textTotal ? counts.text_runs / textTotal : null;
    counts.target_coverage = targetTotal ? counts.targets / targetTotal : null;
    counts.complete = counts.text_unmeasured === 0 && counts.targets_unmeasured === 0 && counts.UNKNOWN === 0;
    return {counts, observations, findings};
}
