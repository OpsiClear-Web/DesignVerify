// Join the screens that pagecheck.js measured, judge them and return the findings. The command line and the
// web page both run this file, so a page gets the same answer from either. It only compares numbers: no DOM
// and no page text. Limits come from policy.py, and pagecheck.py repeats every comparison with exact
// arithmetic before it reports anything.

// The contrast of text with the layers behind it, the bottom one first. Source-over in sRGB, keeping fractions
// through every layer, then WCAG relative luminance.
function contrastOf(foreground, layers) {
    function over(hex, back) {
        const [r, g, b, alpha = 255] = hex.slice(1).match(/../g).map(pair => parseInt(pair, 16));
        return alpha === 255 ? [r, g, b] : [r, g, b].map((c, i) => back[i] + (c - back[i]) * alpha / 255);
    }
    function luminance(rgb) {
        const [r, g, b] = rgb.map(channel => {
            const c = channel / 255;
            return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
        });
        return .2126 * r + .7152 * g + .0722 * b;
    }
    const back = layers.reduce((under, layer) => over(layer, under), null);
    const a = luminance(over(foreground, back)), b = luminance(back);
    return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
}

// The lowest contrast allowed for text of this size and weight.
function contrastFloor({text_px, weight}, limits) {
    const large = text_px >= limits.large_pt * 4 / 3 ||
        text_px >= limits.bold_pt * 4 / 3 && weight >= limits.bold_weight;
    return large ? limits.ui_ratio : limits.text_ratio;
}

//   light, dark  the screens in each colour scheme; `dark` is null when the page has no dark scheme
//   reflow       what a narrow viewport cuts off
function judgePage({light, dark, reflow}, limits) {
    const findings = [], observations = {text_runs: [], targets: []};
    // `numbers` are the measurements behind a finding, for a page to put in its own words.
    const add = (status, rule, where, observed, expected, next, numbers) =>
        findings.push({status, rule, where, observed, expected, next, ...numbers});
    const some = (n, noun) => `${n} ${noun}${n === 1 ? '' : 's'}`;

    // Why something wasn't measured, by the code its sampler gave.
    const reasons = {
        scripts: 'page scripts were not run',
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
        const unseen = new Set(), concealed = new Set();
        for (const screen of screens) {
            for (const run of screen.runs) if (!runs.has(run.id)) runs.set(run.id, run);
            for (const target of screen.targets) if (!targets.get(target.where)?.hit) targets.set(target.where, target);
            for (const [id, code] of screen.unread) if (code !== 'outside' || !unread.has(id)) unread.set(id, code);
            for (const [where, code] of screen.missing) {
                if (!missing.has(code)) missing.set(code, new Set());
                missing.get(code).add(where);
            }
            for (const where of screen.unseen) unseen.add(where);
            for (const where of screen.concealed) concealed.add(where);
        }
        for (const id of runs.keys()) unread.delete(id);
        for (const where of targets.keys()) {
            unseen.delete(where);
            concealed.delete(where);
        }
        return {runs, targets, unread, unseen, missing, concealed, page: screens[0].page};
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
            'Test keyboard and pointer operation. If active, check its text and essential non-text cues.'],
        inactive: ['label of a disabled field', floor => `at least ${floor}:1 whenever the field can be used`,
            'Confirm that the field is meant to be disabled. Check the label again once it can be used.'],
        decoration: ['hidden from assistive technology', floor => `at least ${floor}:1, unless it is pure decoration`,
            'Decide whether anyone needs to read it. If so, raise its contrast and stop hiding it from assistive technology.'],
        noscript: ['shown only without scripts', floor => `at least ${floor}:1 for people without scripts`,
            'Check it in a browser with scripts turned off.']
    };
    function judgeText({id: where, x, y, w, h, foreground, background, text_px, weight, review: doubt}, scheme) {
        const floor = contrastFloor({text_px, weight}, limits), ratio = contrastOf(foreground, background);
        const review = unstyled ? 'styles' : doubt;
        observations.text_runs.push({where, x, y, w, h, scheme, foreground, background, text_px, weight, ratio,
            criterion: review ? 'unclassified' : floor === limits.ui_ratio ? 'large_text' : 'text', minimum_ratio: review ? null : floor});
        if (ratio >= floor) return;
        const observed = (scheme === 'dark' ? 'dark scheme: ' : '') + shown(ratio);
        const numbers = {scheme, ratio, limit: floor, foreground, background};
        if (!review)
            return add('FAIL', 'color-contrast', where, observed, `at least ${floor}:1`,
                'Adjust the text or backing colour and remeasure this run in each state.', numbers);
        const [seen, needed, next] = doubts[review];
        add('REVIEW', 'color-contrast', where, `${observed}; ${seen}`, needed(floor), next,
            {...numbers, review, ...review === 'symbol' && {limit: limits.ui_ratio, text_limit: floor}});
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
    const size = `hit area at least ${target_px} × ${target_px} CSS px`, inline = [];

    function judgeTarget(target) {
        const {where, x, y, w, h, hit, square = null, label_bounds, text_px} = target;
        const seen = {where, x, y, w, h, minimum_px: target_px, hit, sampled_square: square};
        observations.targets.push(seen);
        if (label_bounds && !unstyled && !day.missing.has('fonts')) {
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
        if (Math.min(w, h) < target_px) {
            if (target.sentence) inline.push(target);
            else if (!square && !unstyled)
                add('REVIEW', 'state-target-size', where, `box ${w} × ${h} CSS px`, size,
                    'Check the actual hit region, neighbours and applicable exceptions; enlarge it if needed.',
                    {w, h, limit: target_px});
        }
        if (target.nameIssue)
            add('REVIEW', 'state-label-in-name', where, 'visible wording missing from the ARIA name',
                'an accessible name containing the visible label',
                'Compare the computed name with the visible wording; prefer naming the control by its own text.');
        if (!hit)
            add('UNKNOWN', 'state-target-size', where, 'clipped, covered or fragmented target', size,
                'Inspect the usable hit region on the actual device, including overlays.', {reason: 'target'});
        if (target.purposeIssue)
            add('REVIEW', 'state-forms', where,
                target.purposeIssue === 'missing' ? 'no specific autocomplete purpose exposed'
                    : 'autocomplete purpose may not match the input type',
                'a machine-readable purpose for listed fields about the person filling in the form',
                'Check whose data the label requests and whether it has a single purpose. ' +
                'If applicable, expose that purpose, for example with a matching autocomplete token.');
    }

    // Say once per reason what wasn't measured, and where. In the dark scheme, say only what is new.
    function judgeGaps(shot, known) {
        const rows = new Map(), prefix = known ? 'dark scheme: ' : '', scheme = known ? 'dark' : 'light';
        function record(code, where, runs) {
            if (!rows.has(code)) rows.set(code, {places: [], count: 0});
            rows.get(code).places.push(where);
            rows.get(code).count += runs;
        }
        for (const [code, places] of shot.missing)
            for (const where of places) if (!known?.missing.get(code)?.has(where)) record(code, where, 0);
        for (const [id, code] of shot.unread) if (!known?.unread.has(id)) record(code, id, 1);
        const skipped = ['hidden', 'disabled'].filter(code => rows.has(code)).map(code => [code, rows.get(code)]);
        for (const [code] of skipped) rows.delete(code);
        if (!known && !shot.runs.size && !rows.size) record('empty', 'document', 0);

        for (const [reason, {places, count}] of rows) {
            const elements = places[0] === 'document' ? 0 : places.length - count;
            add('UNKNOWN', 'color-contrast', places[0], prefix + (reason === 'outside'
                ? `${some(count, 'text run')} outside the sampled screens`
                : reasons[reason] + (elements ? ` in ${some(elements, 'element')}` : '') +
                  (count ? `; ${some(count, 'text run')} not measured` : '')),
                'stable visible text on a known background',
                'Inspect the live rendering with its resources loaded; verify actual ink and background samples.',
                {scheme, reason, count, places});
        }
        if (skipped.length) {
            const places = skipped.flatMap(([, row]) => row.places);
            const words = {hidden: 'out of sight', disabled: 'in disabled controls'};
            add('REVIEW', 'color-contrast', places[0], `${prefix}${some(places.length, 'text run')} not judged: ` +
                skipped.map(([code, {count}]) => `${count} ${words[code]}`).join(', '),
                'everything people need to read is in sight and measured',
                'Show each one, such as a menu, a dialog or an error message, and check it there.',
                {scheme, reason: 'skipped', count: places.length, places});
        }
    }

    for (const run of day.runs.values()) judgeText(run, 'light');
    if (night) for (const run of night.runs.values()) {
        // Repeat only the pairs that the dark scheme changes.
        const same = day.runs.get(run.id);
        if (same?.foreground !== run.foreground || same.background.join() !== run.background.join()) judgeText(run, 'dark');
    }
    for (const target of day.targets.values()) judgeTarget(target);
    if (inline.length) {
        const least = inline.reduce((a, b) => Math.min(b.w, b.h) < Math.min(a.w, a.h) ? b : a);
        add('REVIEW', 'state-target-size', inline[0].where, `${some(inline.length, 'link')} in sentences below the minimum`, size,
            'Confirm that each sits in a sentence, where the inline exception applies.',
            {w: least.w, h: least.h, limit: target_px, count: inline.length, places: inline.map(({where}) => where)});
    }
    if (day.unseen.size)
        add('UNKNOWN', 'state-target-size', [...day.unseen][0], `${some(day.unseen.size, 'control')} outside the sampled screens`, size,
            'Bring each one into view, for example by scrolling its panel, and measure it there.',
            {reason: 'unseen', count: day.unseen.size, places: [...day.unseen]});
    if (unstyled && day.targets.size)
        add('UNKNOWN', 'state-target-size', 'document', `stylesheet unavailable; ${some(day.targets.size, 'target')} not sized`, size,
            'Supply the stylesheet, or --root for a built site with root-relative links, and repeat.',
            {reason: 'styles', count: day.targets.size});
    judgeGaps(day);
    if (night) judgeGaps(night, day);

    // Phones shrink a page that is laid out wider than they are.
    const {phone_px, zoom_locked} = day.page, laid_px = phone_px === 'unset' ? 980 : phone_px;
    if (laid_px > 480)
        add('REVIEW', 'type-user-scaling', 'document', phone_px === 'unset' ? 'no viewport setting for phones'
                : `viewport set to ${laid_px} CSS px on phones`, "a page as wide as the phone's screen, with text at its own size",
            'Set <meta name="viewport" content="width=device-width, initial-scale=1"> and check the page on a phone. As it is, a phone lays it out ' +
            `about ${laid_px} px wide and shrinks it: on a 390 px screen, 15 px text looks like ${Math.round(15 * 390 / laid_px)} px.`,
            {phone_px: laid_px});
    if (zoom_locked)
        add('REVIEW', 'type-user-scaling', 'document', 'the viewport setting switches off or limits zooming', 'zoom to at least 200% on every phone',
            'Remove user-scalable=no and any maximum-scale below 2 from the viewport meta element.', {zoom_locked});

    const {overflow, wide, cut, gone} = reflow, whole = 'no loss or two-axis scrolling for ordinary content';
    if (overflow > 0)
        add('REVIEW', 'type-user-scaling', '320 × 800 viewport', `${overflow} CSS px horizontal overflow`, whole,
            'Find the overflowing item; check whether two dimensions are essential and reflow surrounding content.',
            {overflow_px: overflow, places: wide});
    if (cut.length)
        add('REVIEW', 'type-user-scaling', cut[0], `${some(cut.length, 'text run')} cut off at 320 CSS px wide`, whole,
            'Wrap the text or let its box grow; check that a shortened label has another route to its full wording.',
            {count: cut.length, places: cut});
    // Only what was in view on the wide screen. A drawer or a slide that is out of the way there, too, isn't lost here.
    const lost = gone.filter(id => day.runs.has(id) || day.targets.get(id)?.hit ||
        day.unread.has(id) && !['outside', 'hidden', 'disabled', 'covered', 'limit'].includes(day.unread.get(id)));
    if (lost.length)
        add('REVIEW', 'type-user-scaling', lost[0], `${some(lost.length, 'item')} pushed out of reach at 320 CSS px wide`, whole,
            'Wrap or stack the row, or let its box scroll. If this is a drawer or a carousel, check that a control brings it back.',
            {count: lost.length, places: lost, out_of_reach: true});
    // A script could still set either one, so an unrun script leaves the question open.
    const status = day.missing.has('scripts') ? 'REVIEW' : 'FAIL';
    if (!day.page.language)
        add(status, 'type-language', 'html', 'no valid default language', "a lang attribute naming the page's language",
            'Set lang on the html element and mark passages in other languages.');
    if (!day.page.title)
        add(status, 'state-orientation', 'document', 'no page title', 'a title describing the topic or purpose',
            'Add a title element that names this page.');
    if (day.concealed.size) {
        const places = [...day.concealed];
        add('REVIEW', 'state-focus-order', places[0], `${some(places.length, 'focusable control')} hidden or off the page`,
            'every focus stop is visible; hidden and departed views take no focus',
            'Tab to each. A skip link must appear on focus; make any other hidden view inert.', {count: places.length, places});
    }
    if (day.targets.size)
        add('REVIEW', 'state-focus-visible', 'document', 'keyboard interaction not exercised', 'visible focus clear of overlays',
            'Tab and Shift+Tab through the live page; check each stop and its contrast.');

    const skipped = [...day.unread.values()].filter(code => code === 'hidden' || code === 'disabled').length;
    const counts = {text_runs: day.runs.size, text_unmeasured: day.unread.size - skipped, text_skipped: skipped,
                    targets: day.targets.size, targets_unmeasured: day.unseen.size, FAIL: 0, REVIEW: 0, UNKNOWN: 0};
    for (const finding of findings) counts[finding.status]++;
    return {counts, observations, findings};
}
