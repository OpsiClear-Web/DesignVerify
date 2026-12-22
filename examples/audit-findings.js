// Put the shared engine's findings into words, one row per rule and value. tools/findings.js decides
// what is wrong; nothing here may change that.
window.AuditFindings = (() => {
  'use strict';
  // The rules this page measures. audit.html states how many.
  const rules = {
    'color-contrast': 'Keep text readable against its background',
    'state-target-size': 'Make controls big enough to tap or click',
    'type-user-scaling': 'Keep everything usable with larger text or a narrow screen',
    'type-language': 'Tell assistive technology which language text is in',
    'state-orientation': 'Show where people are and how to go back',
    'state-label-in-name': 'Include the visible label in a control’s spoken name',
    'state-focus-order': 'Move keyboard focus in an order that makes sense',
    'type-optical-centre': 'Centre labels by their visible shape, not their box'
  };
  // With the rest of the rules that a Lighthouse report bears on, the most serious first.
  const titles = {
    ...rules,
    'state-accessible-names': 'Tell screen readers each control’s name, type and state',
    'state-forms': 'Label every field and explain errors beside it',
    'shape-text-alternatives': 'Describe images, charts and recordings in text',
    'state-semantic-structure': 'Give screen readers real headings, lists and tables',
    'color-not-alone': 'Don’t rely on colour, shape, place or sound alone',
    'state-link-purpose': 'Say where each link goes',
    'state-bypass-blocks': 'Let keyboard users skip repeated navigation',
    'time-limits': 'Let people turn off, adjust or extend time limits',
    'state-permissions': 'Explain denied access and let people withdraw permission',
    'state-no-focus-stealing': 'Don’t let background updates move focus or the page',
    'state-platform-conventions': 'Don’t override the browser’s or device’s own shortcuts'
  };
  // What wasn't measured, by the engine's code for the reason.
  const reasons = {
    field: 'Form fields and input buttons',
    media: 'Images, icons and video',
    target: 'Controls that are covered, cut off or split',
    unseen: 'Controls outside the measured area',
    limit: 'Text on a screen too dense to measure in full. Paste one section at a time.',
    skipped: 'Text that is hidden or in disabled controls',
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
  const facts = {
    resources: 'Linked files not loaded, such as images',
    fonts: 'Web fonts not loaded, so text may wrap differently',
    shadow: 'Content in a shadow root left out',
    length: 'The page is too long to measure all of it. Paste one section at a time.',
    empty: 'No visible text found'
  };
  // Why text below the limit may still be fine.
  const doubts = {
    styles: 'Some CSS is missing, so the real colours may differ',
    'aria-disabled': 'Exempt only if truly disabled',
    inactive: 'The label of a disabled field',
    decoration: 'Hidden from screen readers. Fine only as decoration',
    noscript: 'Shown only without scripts'
  };
  const px = n => `${Number(n.toFixed(2))} px`;
  const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
  // Never round a value up to the limit it misses.
  function below(value, limit, shown, unit) {
    return value < limit && Number(shown) >= limit ? `<${limit}${unit}` : `${shown}${unit}`;
  }

  const unlessScript = status => status === 'REVIEW' ? ', unless a script adds it' : '';
  // The reading beside the list, and what it means. A reading that isn't a number has a need instead of a limit.
  const words = {
    'color-contrast': ({ratio, limit, text_limit, foreground, background, scheme, review}) => ({
      value: below(ratio, limit, ratio.toFixed(2), ':1'), order: ratio, limit: `${limit}:1`, colours: [foreground, ...background],
      dark: scheme === 'dark',
      detail: `${foreground} on ${background.join(' + ')}${scheme === 'dark' ? ' in the dark theme' : ''}` +
        (review === 'symbol' ? `. A symbol needs ${limit}:1, text ${text_limit}:1.` : review ? `. ${doubts[review]}.` : '')
    }),
    'state-target-size': ({w, h, limit, count}) => ({
      value: below(Math.min(w, h), limit, Number(Math.min(w, h).toFixed(2)), ' px'), order: Math.min(w, h), limit: `${limit} px`,
      detail: count ? 'In a sentence, where a link can be smaller' : ''
    }),
    'type-user-scaling': ({overflow_px, out_of_reach, phone_px, zoom_locked}) => ({
      ...phone_px ? {value: 'Shrunk', need: 'should fit', whole: true,
        detail: `Phones lay this page out about ${phone_px} px wide and shrink it, so 15 px text looks like ${Math.round(15 * 390 / phone_px)} px. ` +
          'Set the viewport to width=device-width'}
        : zoom_locked ? {value: 'Blocked', need: 'should zoom', detail: 'Zooming is switched off or limited', whole: true}
        : overflow_px ? {value: px(overflow_px), limit: '0 px', detail: 'Sideways scrolling at 320 px wide', whole: true}
        : out_of_reach ? {value: 'Off the side', need: 'should fit', detail: 'Can’t be reached at 320 px wide, unless something brings it back'}
        : {value: 'Cut off', need: 'should fit', detail: 'Text wider than its box at 320 px wide'}, narrow: true
    }),
    'type-language': ({status}) => ({value: 'Not set', need: 'required', detail: `No lang attribute names the language${unlessScript(status)}`}),
    'state-orientation': ({status}) => ({value: 'Not set', need: 'required', detail: `No title names the page${unlessScript(status)}`}),
    'state-label-in-name': () => ({value: 'Differs', need: 'should match', detail: 'The spoken name leaves out words on the control'}),
    'state-focus-order': () => ({value: 'Hidden', need: 'should show', detail: 'The keyboard reaches it, but nobody can see it. A skip link must appear on focus.'}),
    'type-optical-centre': ({offset_px, tolerance_px, contained}) => contained
      ? {value: px(Math.abs(offset_px)), order: Math.abs(offset_px), limit: px(tolerance_px), detail: `The label sits too ${offset_px > 0 ? 'high' : 'low'}`}
      : {value: 'Cut off', need: 'should fit', detail: 'The label runs outside its button'}
  };

  // The first few names. Repeated wording counts once: “Approve” × 3.
  function labels(places) {
    const counts = new Map();
    for (const {label} of places) if (label) counts.set(label, (counts.get(label) || 0) + 1);
    const shown = [...counts].slice(0, 3);
    return {shown, more: places.length - shown.reduce((sum, [, count]) => sum + count, 0)};
  }

  function add(rows, key, row, places) {
    if (!rows.has(key)) rows.set(key, {...row, places: []});
    rows.get(key).places.push(...places);
  }

  // Several text runs can share an element; count the elements.
  const size = places => new Set(places.map(({where}) => where.split(' [')[0])).size;
  const severity = Object.keys(titles);
  const finish = rows => Array.from(rows.values(), row => ({...row, count: size(row.places), labels: labels(row.places)}))
    .sort((a, b) => severity.indexOf(a.rule) - severity.indexOf(b.rule) || (a.order ?? 0) - (b.order ?? 0));
  // Something wrong with the whole page counts once.
  const total = rows => rows.reduce((sum, row) => sum + (row.whole ? 1 : row.count || 1), 0);

  function group({findings, observations, counts, left, purposes}) {
    const failed = new Map(), review = new Map(), missed = new Map(), notes = new Set();
    let overflow = 0;
    for (const finding of findings) {
      const {status, rule, reason, scheme, at} = finding, night = scheme === 'dark' ? ', in the dark theme' : '';
      if (reason in facts) notes.add(facts[reason]);
      else if (reason in reasons) add(missed, reason + night, {reason: reasons[reason] + night, code: reason, dark: Boolean(night)}, at);
      else if (rule in rules && !reason) {
        const row = {rule, ...words[rule](finding)};
        add(status === 'FAIL' ? failed : review, [rule, row.value, row.limit, row.detail].join(), row, at);
        overflow ||= finding.overflow_px || 0;
      }
    }

    // Without all of the CSS, the engine sizes no control and leaves what it says about text to a person.
    const {targets} = observations, unstyled = left.stylesheets > 0 || left.unsure, sizes = unstyled ? 0 : targets.length;
    if (left.stylesheets) notes.add(`${plural(left.stylesheets, 'linked stylesheet')} not loaded${targets.length ? `, so ${plural(targets.length, 'control')} not sized` : ''}. Paste the CSS into a <style> element, or use the command below.`);
    if (left.embeds) notes.add(`${plural(left.embeds, 'embedded item')} left out`);
    if (left.scripts) notes.add(`${plural(left.scripts, 'script')} not run`);
    if (left.markup) notes.add(`${plural(left.markup, 'unsupported element')} left out`);
    if (left.css.size) {
      const names = [...left.css];
      notes.add(`CSS left out: ${names.slice(0, 4).join(', ')}${names.length > 4 ? ` and ${names.length - 4} more` : ''}` +
        (left.unsure ? '. It can change how text looks, so check the page itself or use the command below.' : ''));
    }
    if (purposes) notes.add(`Autofill hints on ${plural(purposes, 'field')} not checked. Use the command below.`);
    if (targets.length) notes.add('Keyboard focus not tested. Tab through the page and check that you can always see where you are.');

    const rowsBelow = finish(failed), rowsReview = finish(review), rowsMissed = finish(missed);

    const missing = code => rowsMissed.reduce((sum, row) => sum + (row.code === code ? row.places.length : 0), 0);
    const fields = missing('field'), covered = unstyled ? 0 : missing('target'), unseen = missing('unseen');
    const skipped = [
      counts.text_unmeasured && plural(counts.text_unmeasured, 'piece of text', 'pieces of text'),
      fields && plural(fields, 'form field'),
      unstyled && targets.length && `the size of ${plural(targets.length, 'control')}`,
      covered && plural(covered, 'covered or split control'),
      unseen && `${plural(unseen, 'control')} out of view`,
      left.stylesheets && plural(left.stylesheets, 'linked stylesheet')
    ].filter(Boolean);
    const ratios = observations.text_runs.filter(run => run.criterion !== 'unclassified').map(run => run.ratio);
    const least = targets.map(({w, h, minimum_px}) => [Math.min(w, h), minimum_px]).sort(([a], [b]) => a - b)[0];
    return {
      below: rowsBelow, review: rowsReview, missed: rowsMissed, facts: [...notes],
      counts: {below: total(rowsBelow), review: total(rowsReview),
               missed: counts.text_unmeasured + fields + unseen + (unstyled ? targets.length : covered), text: counts.text_runs > 0, unstyled},
      measured: `Measured: ${plural(counts.text_runs, 'piece of text', 'pieces of text')}, ${plural(sizes - covered, 'control')} and the width at 320 px.`,
      unmeasured: skipped.length ? `Not measured: ${skipped.join(', ')}.` : '',
      lowest: ratios.length ? `${Math.min(...ratios).toFixed(2)}:1` : 'None measured',
      smallest: sizes ? below(least[0], least[1], Number(least[0].toFixed(2)), ' px') : 'None measured',
      overflow: px(overflow)
    };
  }

  // The same rows for a report that audit-address.js has read. Most of its findings bring their own words.
  function lighthouse({findings, untested, cut, text}) {
    const failed = new Map(), review = new Map();
    for (const {status, rule, at, value, limit, detail, ...rest} of findings) {
      const row = {rule, ...value ? {value, limit} : words[rule]({status, limit, ...rest}), ...detail && {detail}};
      add(status === 'FAIL' ? failed : review, [rule, row.value, row.limit, row.detail].join(), row, at);
    }
    const [rowsBelow, rowsReview] = [failed, review].map(finish);
    return {
      below: rowsBelow, review: rowsReview, missed: [],
      facts: ['Text that Lighthouse couldn’t judge, such as text over a picture. It doesn’t say how much.',
              ...untested.map(rule => `Lighthouse didn’t finish checking this: ${titles[rule]}`),
              ...cut ? ['Only the first 1000 elements of each check were read.'] : []],
      counts: {below: total(rowsBelow), review: total(rowsReview), missed: 0, text}
    };
  }

  // What the copy doesn't carry, as counts per finding and in plain words.
  function leftOut({findings, observations, left, omitted}) {
    const gone = findings.map(finding => ({...finding, at: finding.at.filter(({kept}) => !kept)})).filter(({at}) => at.length);
    const unread = gone.filter(({status, at}) => status === 'UNKNOWN' && at[0].where.endsWith(']'));
    const {counts} = group({findings: gone, observations: {text_runs: [], targets: []}, left, purposes: 0,
                            counts: {text_runs: 0, text_unmeasured: unread.reduce((sum, {at}) => sum + at.length, 0)}});
    const words = [
      omitted.fields && plural(omitted.fields, 'form field'),
      omitted.controls && plural(omitted.controls, 'link or button', 'links or buttons'),
      omitted.text && plural(omitted.text, 'piece of text', 'pieces of text'),
      omitted.pictures && plural(omitted.pictures, 'image or icon', 'images or icons'),
      omitted.embeds && plural(omitted.embeds, 'embedded item')
    ].filter(Boolean).join(', ');
    return {counts, words};
  }

  return {rules, titles, reasons: Object.keys({...reasons, ...facts}), group, lighthouse, leftOut, plural};
})();
