"""Run uv run tools/smoke_demos.py after building the guide pages."""
import json
import re
import wave
from collections import Counter
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from playwright.sync_api import expect, sync_playwright

from policy import LIMITS, contrast
from smoke import AUDIT, CASES, GUIDE, HOME, REPO, REVIEW, ROOT, RULES, TRIAL, site_links, switch_domain

DEMOS = (ROOT / "examples").as_uri()
STUDIES = (TRIAL, DEMOS + '/trial-y.html', REVIEW)
PHONE = {'width': 320, 'height': 720}
# W3C's page with faults, and a report on it saved from the service that audits addresses.
FAULTY = 'https://www.w3.org/WAI/demos/bad/before/home.html'
REPORT = ROOT / 'tools/test_audit_address.json'
# A form with a faint, flat button, wrapped in everything the audit must not run or fetch.
UNTRUSTED = """<!doctype html>
<title>origin-signal title</title>
<meta http-equiv="refresh" content="0;url=https://origin-signal.invalid/redirect">
<style>:root { --origin-signal: escaped }
body { background: #ffffff; color: #222222; font: 16px Arial }
form button { background: #eeeeee; border: 1px solid #cccccc; color: #aaaaaa;
  width: 40px; height: 16px; padding: 0; font-size: 12px }</style>
<form action="https://origin-signal.invalid/post"><label for="q">Name</label>
<input id="q" value="origin-signal answer" autofocus><button>Go</button></form>
<script>document.documentElement.dataset.executed = parent.document.documentElement.dataset.executed = 'yes';
  fetch('https://origin-signal.invalid/script')</script>
<img src="https://origin-signal.invalid/image" alt="origin-signal photo" width="40" height="40"
  onerror="parent.document.documentElement.dataset.executed = 'yes'">"""


# These show other products, so they keep their own looks. The last one is Trial X, inside its #practice page.
OTHER_PRODUCTS = '.sample, .motion-demo, .toolbar-demo, .field-map, #contrast #sample, body:not(.site) > :not(.site)'
TEXT_COLOURS = ('ink', 'muted', 'paper', 'good', 'bad')
# Size token, weight and face. Everything else is plain text at 1rem.
TYPE = (('hero', 900, 'font'), ('title', 900, 'font'), ('section', 900, 'font'), ('large', 900, 'font'),
        ('large', 400, 'font'), (None, 400, 'font'), (None, 700, 'font'), ('small', 400, 'font'),
        ('small', 400, 'mono'), ('label', 700, 'font'))
# Read the system from site.css, then every piece of visible text and the heading order from the page.
STYLES = r"""([others, colours, type]) => {
    const probe = document.body.appendChild(document.createElement('i'));
    const value = (property, text) => {
        probe.style.cssText = `${property}: ${text}`;
        return getComputedStyle(probe).getPropertyValue(property);
    };
    const ink = Object.fromEntries(colours.map(name => [value('color', `var(--site-${name})`), name]));
    const allowed = new Set(type.map(([size, weight, face]) => [value('font-size', size ? `var(--size-${size})` : '1rem'),
        weight, value('font-family', `var(--site-${face})`)].join(' ')));
    const label = value('font-size', 'var(--size-label)');
    probe.remove();

    const styles = {}, offenders = [], headings = [];
    const place = el => el.tagName.toLowerCase() + (el.id && '#' + el.id) + [...el.classList].map(name => '.' + name).join('');
    function shown(el) {
        if (el.closest(others) || !el.checkVisibility({opacityProperty: true, visibilityProperty: true})) return false;
        for (let node = el; node; node = node.parentElement)
            if (getComputedStyle(node).clipPath === 'inset(50%)') return false;
        return true;
    }
    function check(el, text, pseudo) {
        const style = getComputedStyle(el, pseudo), {color, fontSize, fontWeight, fontFamily} = style;
        const font = [fontSize, fontWeight, fontFamily].join(' '), key = `${color} ${font}`;
        styles[key] = (styles[key] || 0) + 1;
        const wrong = [ink[color] ? '' : color, allowed.has(font) ? '' : font,
            fontSize === label && style.textTransform !== 'uppercase' ? 'label without capitals' : ''].filter(Boolean);
        if (wrong.length) offenders.push(`${place(el)}${pseudo || ''} “${text.trim().slice(0, 40)}”: ${wrong.join(', ')}`);
    }
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    for (let node; node = walk.nextNode();) {
        range.selectNodeContents(node);
        if (node.data.trim() && range.getClientRects().length && shown(node.parentElement)) check(node.parentElement, node.data);
    }
    for (const el of document.body.querySelectorAll('*')) {
        if (!shown(el)) continue;
        if (el.matches('input:not([type="range"], [type="checkbox"]), textarea')) {
            check(el, el.value);
            if (el.placeholder) check(el, el.placeholder, '::placeholder');
            if (el.type === 'file') check(el, 'Choose File', '::file-selector-button');
        }
        for (const pseudo of ['::before', '::after'])
            if (/[^\s"]/.test(getComputedStyle(el, pseudo).content.replace(/^(none|normal)$/, ''))) check(el, 'generated', pseudo);
        if (/^H[1-6]$/.test(el.tagName) && el.getClientRects().length) {
            const size = parseFloat(getComputedStyle(el).fontSize);
            for (const higher of headings)
                if (higher.tagName < el.tagName && size > parseFloat(getComputedStyle(higher).fontSize))
                    offenders.push(`${place(el)} “${el.textContent.trim().slice(0, 40)}” is larger than ${place(higher)} “${higher.textContent.trim().slice(0, 40)}”`);
            headings.push(el);
        }
    }
    return {styles, offenders};
}"""


def enter(page, *selectors):
    for selector in selectors:
        page.locator(selector + ":visible").press("Enter")


def shows(page, selector, *parts):
    item = page.locator(selector)
    expect(item).to_be_visible()
    for part in parts:
        expect(item).to_contain_text(part, use_inner_text=True)


def fits(page):
    assert page.evaluate("""minimum => document.documentElement.scrollWidth <= innerWidth &&
        [...document.querySelectorAll('a, button, input, select, textarea, audio, summary')].every(item => {
            const box = item.getBoundingClientRect();
            return !box.width || (box.left >= -0.5 && box.right <= innerWidth + 0.5 &&
                Math.min(box.width, box.height) >= minimum);
        })""", LIMITS['touch_px']), (page.url, page.viewport_size)


def in_repo(link):
    """The offline checks can't open GitHub. Check that the file it names exists here."""
    url = link.get_attribute('href') or link.inner_text().split()[-1]
    path = url.removeprefix(f'{REPO}/blob/main/')
    assert path != url and (ROOT / path).is_file(), url


def public_pages():
    """Every page of the site. Study material isn't linked from it and keeps its own look."""
    urls = [path.as_uri() for folder in ('.', 'views', 'examples') for path in sorted((ROOT / folder).glob('*.html'))]
    assert {HOME, AUDIT, RULES, CASES, GUIDE, *STUDIES} < set(urls)
    return [url for url in urls if url not in STUDIES] + [TRIAL + '#practice']


def headers(page):
    """Every page of the site carries the same header. Study material carries none."""
    current = {HOME: ('DesignVerify', 'page'), AUDIT: ('Audit', 'page'), RULES: ('Rules', 'page'),
               CASES: ('Cases', 'page'), GUIDE: ('Rules', 'location')}
    for url in public_pages():
        page.goto(url)
        site_links(page, *current.get(url, ('Cases', 'location')))
        expect(page.locator('.site-header').get_by_role('link', name='GitHub', exact=True)).to_be_in_viewport()


def design_system(page):
    """Every page takes its colours and type from site.css, and no heading outgrows the one above it."""
    def copied():
        audited(page)
        enter(page, '#make-copy')
        expect(page.locator('#copy-verdict')).to_be_focused()

    views = [(url, None) for url in public_pages() if url != GUIDE]
    views += [(AUDIT, copied)] + [(GUIDE + anchor, None) for anchor in (
        '#ehr-color-contrast', '#ehr-screen-economy', '#ehr-journey', '#evidence-wcag-1.4.3', '?find=rules')]
    viewport, offenders, styles = page.viewport_size, {}, Counter()
    for width, height in ((1366, 768), (390, 844)):
        page.set_viewport_size({'width': width, 'height': height})
        for url, prepare in views:
            page.goto('about:blank')
            page.goto(url)
            if prepare:
                prepare()
            # Show every later state of a task at once.
            page.evaluate("""all => {
                for (const details of document.querySelectorAll('details')) details.open = true;
                if (all) for (const item of document.querySelectorAll('main [hidden]')) item.hidden = false;
            }""", url.startswith((DEMOS, AUDIT)))
            found = page.evaluate(STYLES, [OTHER_PRODUCTS, TEXT_COLOURS, TYPE])
            assert found['styles'], url
            styles.update(found['styles'])
            for offender in found['offenders']:
                offenders.setdefault(offender, f'{url.removeprefix(ROOT.as_uri())} at {width} px')
    page.set_viewport_size(viewport)
    assert not offenders, 'Not in the design system:\n' + '\n'.join(
        f'{where}: {offender}' for offender, where in offenders.items())
    return styles


def layout(page, selector, *, stacked):
    fits(page)
    boxes = page.locator(selector).evaluate_all('items => items.map(item => item.getBoundingClientRect().toJSON())')
    assert len(boxes) >= 2
    for first, second in zip(boxes, boxes[1:]):
        if stacked:
            assert first['bottom'] <= second['top'], boxes
        else:
            assert first['right'] <= second['left'], boxes


def reading(page, grey, ratio, verdict):
    expect(page.locator('#sample')).to_have_css('color', f'rgb({grey}, {grey}, {grey})')
    expect(page.locator('#hex')).to_have_text('#' + f'{grey:02x}' * 3)
    expect(page.locator('#ratio')).to_have_text(f'{ratio:.2f}:1')
    shows(page, '.observation', 'D-1042 on white', verdict)


def artwork(page):
    """The page starts with reduced motion: the drawing is still and needs no control."""
    art, toggle = page.locator('#art'), page.locator('#art-toggle')
    strands = """() => [...document.querySelectorAll('#art path')].map(path => path.getAttribute('d')).join()"""
    page.evaluate('scrollTo(0, 0)')
    fits(page)
    expect(art).to_have_class(re.compile(r'\bready\b'))  # The still drawing has been painted.
    expect(art.locator(':is(button, input, a):visible')).to_have_count(0)

    def moves():
        before = page.evaluate(strands)
        page.wait_for_timeout(250)
        return page.evaluate(strands) != before

    assert not moves(), 'The drawing moved with reduced motion'
    page.emulate_media(reduced_motion='no-preference')
    expect(toggle).to_have_accessible_name('Pause animation')
    assert moves()
    toggle.press('Enter')
    expect(toggle).to_have_accessible_name('Play animation')
    assert not moves(), 'The drawing kept moving after Pause'
    toggle.click()
    expect(toggle).to_have_accessible_name('Pause animation')
    assert moves()
    page.emulate_media(reduced_motion='reduce')
    expect(toggle).to_be_hidden()
    assert not moves()


def full_screens(page):
    """Home reads as three screens, and one page key moves one screen."""
    viewport = page.viewport_size
    page.set_viewport_size({'width': 1366, 'height': 768})
    page.emulate_media(reduced_motion='no-preference')
    page.goto(HOME)
    stops = page.locator('.landing, #chart-check, .closing')
    expect(stops).to_have_count(3)
    heights = stops.evaluate_all('stops => stops.map(stop => stop.getBoundingClientRect().height)')
    assert max(heights) <= 768.5, heights
    for key, i in (('PageDown', 1), ('PageDown', 2), ('PageUp', 1)):
        page.keyboard.press(key)
        page.wait_for_function("""i => {
            const {top} = document.querySelectorAll('.landing, #chart-check, .closing')[i].getBoundingClientRect();
            const end = document.documentElement.scrollHeight - innerHeight;
            return document.documentElement.style.scrollSnapType === '' &&
                (Math.abs(top) <= 2 || (top > 0 && scrollY >= end - 2));
        }""", arg=i)
    page.emulate_media(reduced_motion='reduce')
    page.set_viewport_size(viewport)


def introduction(page, *, interactive):
    page.goto(RULES)
    rules = page.locator('main li[id^="rule-"]').count()
    page.goto(HOME)
    expect(page.locator('.manifesto')).to_contain_text(re.compile(rf'\b{rules} rules\b'))
    site_links(page, 'DesignVerify', 'page')
    expect(page.get_by_role('heading', name='DesignVerify', exact=True, level=1)).to_be_visible()
    closing = page.locator('.closing')
    for region, name, href in [(page.locator('.manifesto'), 'Audit a design', 'audit.html'),
                               (page.locator('.manifesto'), 'Find a rule', 'views/rules.html'),
                               (closing, 'Audit a design', 'audit.html'), (closing, 'View on GitHub', REPO)]:
        expect(region.get_by_role('link', name=name, exact=True)).to_have_attribute('href', href)
    in_repo(closing.get_by_role('link', name='Read the agent skill', exact=True))
    art = page.locator('#art')
    expect(art).to_be_visible()
    expect(art).to_have_accessible_name(re.compile(r'\S'))
    if interactive:
        artwork(page)
    else:
        desktop = page.viewport_size
        for viewport in (PHONE, desktop):
            page.set_viewport_size(viewport)
            fits(page)
            expect(art.locator('svg:visible').first).to_be_in_viewport()
    page.goto(HOME + '#chart-check')
    expect(page.locator('#chart-check h2')).to_be_in_viewport()
    layout(page, '#chart-check h2, #contrast', stacked=False)
    expect(page.locator('#minimum')).to_have_text(str(LIMITS['text_ratio']))
    expect(page.locator('#sample')).to_have_text('D-1042')
    expect(page.locator('#sample')).to_have_css('background-color', 'rgb(255, 255, 255)')
    shows(page, '#contrast', 'Original', '2.85:1', 'Ordinary text')
    reading(page, 85, 7.46, 'Meets minimum')
    if interactive:
        slider = page.get_by_role('slider', name='Darken the record number')
        slider.press('Home')
        reading(page, 153, 2.85, 'Below minimum')
        # Adjacent grey shades straddle the ordinary-text minimum.
        slider.fill('34')
        reading(page, 119, 4.48, 'Below minimum')
        slider.press('ArrowRight')
        reading(page, 118, 4.54, 'Meets minimum')
        slider.press('End')
        reading(page, 0, 21, 'Meets minimum')
    else:
        expect(page.locator('input:visible')).to_have_count(0)
    fallback, destination = (('Search all rules', 'views/examples.html?find=rules') if interactive
                             else ('Browse all topics', 'views/rules.html'))
    for name, href in [('Why do I tap the wrong button?', 'views/examples.html#ehr-state-target-size'),
                       ('Why can’t I see keyboard focus?', 'views/examples.html#ehr-state-focus-visible'),
                       ('Could a retry charge me twice?', 'views/examples.html#shop-state-duplicate-submission'),
                       (fallback, destination)]:
        expect(page.get_by_role('link', name=name, exact=True)).to_have_attribute('href', href)
    chart_review(page, interactive=interactive)
    if not interactive:
        page.get_by_role('link', name='DesignVerify', exact=True).press('Enter')
        page.get_by_role('link', name='Could a retry charge me twice?', exact=True).press('Enter')
        expect(page).to_have_url(GUIDE + '#shop-state-duplicate-submission')
        expect(page.locator('#shop-state-duplicate-submission h2')).to_be_in_viewport()
        enter(page, '#shop-state-duplicate-submission .basis summary')
        expect(page.locator('#shop-state-duplicate-submission .verification')).to_be_visible()


def open_cases(page):
    page.get_by_role('link', name='Cases', exact=True).press('Enter')
    expect(page).to_have_url(CASES)
    site_links(page, 'Cases', 'page')


def open_task(page, product):
    enter(page, f'main a[href^="../examples/{product}.html"]')
    expect(page).to_have_url(re.compile('^' + re.escape(f'{DEMOS}/{product}.html') + r'(\?|$)'))
    site_links(page, 'Cases', 'location')


def rendered_ratio(text):
    # Read the actual flat paint, independently of the in-page report.
    expect(text).to_be_visible()
    ink, paper = text.evaluate(r"""el => {
        const rgb = color => color.match(/\d+/g).map(Number);
        const ink = getComputedStyle(el).color;
        for (; el; el = el.parentElement) {
            const paper = getComputedStyle(el).backgroundColor;
            if (paper !== 'rgba(0, 0, 0, 0)') return [rgb(ink), rgb(paper)];
        }
        throw Error('Missing opaque background');
    }""")
    return contrast(ink, paper)


def ratio_text(foreground, background):
    return f'{contrast(foreground, background):.2f}:1'


def audited(page, html=None):
    """Audit pasted HTML, or the sample, and return its findings one row at a time."""
    if html is None:
        enter(page, '#sample')
    else:
        page.get_by_role('radio', name='Page HTML', exact=True).check()
        page.locator('#source-html').fill(html)
        enter(page, '#audit')
    return audit_result(page)


def audit_result(page):
    title = page.locator('#findings-title')
    expect(title).to_have_text(re.compile('failed|could be measured'))
    expect(title).to_be_focused()
    expect(title).to_be_in_viewport()
    expect(page.locator('#audit-error')).to_be_empty()
    fits(page)
    return page.locator('#findings').evaluate("""host => {
        const rows = [];
        let section, rule;
        for (const node of host.querySelectorAll('h3, h4, li')) {
            if (node.matches('h3')) {
                section = node.textContent;
                rule = null;
            } else if (node.matches('h4')) {
                const link = node.querySelector('a');
                rule = [link.getAttribute('href'), link.textContent];
            } else {
                const reading = node.querySelector('.reading');
                const [where, detail] = reading ? [...node.lastElementChild.children].map(p => p.textContent) : [];
                rows.push({section, rule, where, detail, value: reading?.querySelector('strong').textContent,
                    limit: rule && reading.querySelector('span:not(.unseen)')?.textContent.trim().replace('limit ', ''),
                    count: /^\\d+(?= element)/.exec(where)?.[0]});
            }
        }
        return rows;
    }""")


def found(rows, section, value):
    row, = [row for row in rows if row['section'] == section and row['value'] == value]
    return row


def answering(browser, **options):
    """A page that gets the saved report in place of a real one, and a list of what it asked for."""
    page, asked = browser.new_page(reduced_motion='reduce', **options), []
    page.set_default_timeout(3000)

    def answer(route):
        asked.append(route.request.url)
        route.fulfill(path=REPORT, headers={'Access-Control-Allow-Origin': '*', 'Content-Type': 'application/json'})
    page.route(re.compile('^https?:'), answer)
    return page, asked


def refused(page, source, message, field='#source-html'):
    """The reason sits beside the button that was pressed, on screen, with nothing else shown."""
    page.locator(field).fill(source)
    enter(page, '#audit')
    error = page.locator('#audit-error')
    expect(error).to_contain_text(message)
    expect(error).to_be_in_viewport(ratio=1)
    expect(page.locator('#audit')).to_be_in_viewport()
    button, text = page.locator('.actions').bounding_box(), error.bounding_box()
    assert 0 <= text['y'] - button['y'] - button['height'] <= 48, (button, text)
    expect(page.locator(field)).to_have_attribute('aria-invalid', 'true')
    expect(page.locator('#results')).to_be_hidden()
    fits(page)


def sample_findings(page):
    rows = audited(page)
    assert [section for section, _ in groupby(rows, lambda row: row['section'])] == [
        'Failed', 'To review', 'Not measured'], rows
    ruled = [row for row in rows if row['rule']]
    assert all(row['rule'] for row in rows if row['section'] != 'Not measured'), rows
    blocks = [key for key, _ in groupby(ruled, lambda row: (row['section'], *row['rule']))]
    assert len(set(blocks)) == len(blocks), blocks
    assert len({(row['section'], *row['rule'], row['value'], row['limit'], row['detail']) for row in ruled}) == len(ruled), ruled
    for _, block in groupby(ruled, lambda row: (row['section'], *row['rule'])):
        values = [float(number[1]) for row in block if (number := re.match(r'<?([\d.]+)', row['value']))]
        assert values == sorted(values), values

    # The headline is the sum of the rows below it. A fault of the whole page counts once.
    below, review = (sum(int(row['count'] or 1) if row['limit'] != '0 px' else 1
                         for row in ruled if row['section'] == section) for section in ('Failed', 'To review'))
    expect(page.locator('#findings-title')).to_have_text(f'{below} failed, {review} to review, 1 not measured')
    shows(page, '#unmeasured', 'Not measured', '1 form field')

    # Expected values come from the sample's CSS, not from the page's own report.
    faint = found(rows, 'Failed', ratio_text('#999999', '#ffffff'))
    assert faint['limit'] == f'{LIMITS["text_ratio"]}:1' and faint['count'] == '4', faint
    assert re.search(r'“Approve”\s×\s3, “OK”$', faint['where']), faint
    small = found(rows, 'To review', '18 px')
    assert small['limit'] == f'{LIMITS["pointer_px"]} px' and re.search(r'“✕”\s×\s3', small['where']), small
    wide = found(rows, 'To review', f'{900 + 2 * 12 - 320} px')
    assert wide['limit'] == '0 px' and '320 px' in wide['detail'], wide
    dot = found(rows, 'To review', ratio_text('#33aa33', '#ffffff'))
    assert dot['limit'] == f'{LIMITS["ui_ratio"]}:1' and '“●”' in dot['where'], dot
    assert found(rows, 'Failed', 'Not set')['rule'][0].endswith('type-language'), rows

    # Each rule a finding can name has a link to an existing lesson under the same name.
    names = page.evaluate('Object.entries(AuditFindings.titles)')
    rules = {(f'views/examples.html#ehr-{rule}', name) for rule, name in names}
    assert {tuple(row['rule']) for row in ruled} <= rules, rows
    guide = page.context.browser.new_page(offline=True)
    guide.goto(GUIDE)
    titles = dict(guide.locator('.lesson').evaluate_all("""lessons => lessons.map(lesson =>
        ['views/examples.html#' + lesson.id, lesson.querySelector('.rule-title').textContent])"""))
    guide.goto(RULES)
    total = guide.locator('main li[id^="rule-"]').count()
    assert guide.locator('#look-monochrome').count() == 1
    guide.close()
    assert all(titles.get(href) == name for href, name in rules), rules
    # Lighthouse covers more rules than this page's own engine, and more than one never run together.
    tested = page.evaluate("""Math.max(Object.keys(AuditFindings.rules).length, new Set(Object.values(
        {...AuditAddress.failures, ...AuditAddress.reviews}).map(([rule]) => rule)).size)""")
    shows(page, '#agents', f'at most {tested} of {total} rules')
    return wide['value']


def marked(page, wide):
    """Choosing a finding outlines its elements where they really are."""
    preview, marks = page.locator('#page-preview'), page.locator('#page-preview .whole .marks span')
    pressed = page.locator('#findings [aria-pressed="true"]')
    value = ratio_text('#8b8f94', '#e9f3ff')
    page.locator('#findings button', has_text=value).press('Enter')
    expect(pressed).to_have_count(1)
    expect(pressed).to_contain_text(value)
    expect(preview).to_be_in_viewport()
    expect(marks).to_have_count(2)
    row = page.frame_locator('#page-preview .whole iframe').locator('.row.sel')
    for mark, text in zip(marks.all(), ('J. Alvarez', 'Lisinopril 20 mg')):
        outline, target = mark.bounding_box(), row.get_by_text(text, exact=True).bounding_box()
        for start, size in (('x', 'width'), ('y', 'height')):
            offset = outline[start] + outline[size] / 2 - target[start] - target[size] / 2
            assert abs(offset) <= 3, (text, outline, target)
    page.locator('#findings button', has_text=wide).press('Enter')
    expect(pressed).to_have_count(1)
    expect(pressed).to_contain_text(wide)
    shows(page, '#page-preview figcaption', '320 px')
    assert marks.count()


def corrected(page, folder, wide):
    before = page.locator('#findings-title').inner_text()
    enter(page, '#make-copy')
    verdict = page.locator('#copy-verdict')
    expect(verdict).to_have_text(re.compile('^Nothing failed'))
    expect(verdict).to_be_focused()
    fits(page)
    compared = dict(page.locator('#compare tbody tr').evaluate_all(
        "rows => rows.map(({cells: [label, ...values]}) => [label.textContent, values.map(cell => cell.textContent)])"))
    assert compared['Failed'] == [before.split()[0], '0'], compared
    assert compared['Overflow at 320 px'] == [wide, '0 px'], compared
    lowest = [float(value.removesuffix(':1')) for value in compared['Lowest text contrast']]
    assert lowest[0] < LIMITS['ui_ratio'] and lowest[1] >= LIMITS['text_ratio'], compared

    path = download(page, '#download-html', folder)
    assert path.name == 'corrected.html'
    saved = page.context.browser.new_page(offline=True, java_script_enabled=False, viewport=PHONE)
    saved.goto(path.as_uri())
    expect(saved).to_have_title('Refill desk')
    expect(saved.locator('script')).to_have_count(0)
    expect(saved.get_by_text('Approvals are sent to the pharmacy immediately.', exact=True)).to_be_visible()
    expect(saved.get_by_role('textbox', name='Reason', exact=True)).to_be_visible()
    fits(saved)
    for text in ('Refill desk', 'Queue', 'Lisinopril 20 mg', 'Approve', 'OK'):
        assert rendered_ratio(saved.get_by_text(text, exact=True).first) >= LIMITS['text_ratio'], text
    assert saved.evaluate('document.documentElement.scrollWidth <= innerWidth')
    saved.close()

    # Editing retires the checked copy until it has been checked again.
    enter(page, '#words summary')
    fresh = 'Matinee <b>West</b> & "East"'
    field = page.locator('#copy-fields textarea').first
    field.fill('')
    expect(page.locator('#download-html')).to_be_disabled()
    enter(page, '#recheck')
    expect(page.locator('#edit-error')).not_to_be_empty()
    expect(field).to_be_focused()
    field.fill(fresh)
    fits(page)
    enter(page, '#recheck')
    expect(verdict).to_have_text(re.compile('^Nothing failed'))
    expect(page.frame_locator('#copy-preview .whole iframe').get_by_text(fresh, exact=True)).to_have_count(1)
    path = download(page, '#download-html', folder)

    # The copy passes the same audit as any other page.
    page.locator('#source-file').set_input_files(path)
    expect(page.locator('#source-html')).to_have_value(re.compile('Matinee'))
    assert all(row['section'] != 'Failed' for row in audit_result(page))


def download(page, selector, folder):
    with page.expect_download() as saved:
        enter(page, selector)
    path = Path(folder) / saved.value.suggested_filename
    saved.value.save_as(path)
    return path


def untrusted(page, folder):
    rows = audited(page, UNTRUSTED)
    faint = found(rows, 'Failed', ratio_text('#aaaaaa', '#eeeeee'))
    assert '“Go”' in faint['where'], faint
    assert '“Go”' in found(rows, 'To review', '16 px')['where'], rows
    shows(page, '#unmeasured', '1 form field')
    shows(page, '#findings', '1 script not run')

    # The caller's request listener also catches fetches that fail.
    expect(page).to_have_url(AUDIT)
    for document in (page, page.frame_locator('#page-preview .whole iframe'), page.frame_locator('#page-preview .close iframe')):
        expect(document.locator('html')).not_to_have_attribute('data-executed', 'yes')
    assert not page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--origin-signal')")

    # What the copy can't carry is named, and an answer someone typed stays out of it.
    enter(page, '#make-copy')
    shows(page, '#caveats', 'Left out', '1 image')
    copy = download(page, '#download-html', folder).read_text(encoding='utf-8')
    assert 'origin-signal title' in copy and 'answer' not in copy and '.invalid' not in copy, copy

    # A blueprint carries the layout, never the words, links or form answers.
    enter(page, '#details > summary')
    fits(page)
    path = download(page, '#download-blueprint', folder)
    blank = path.read_text(encoding='utf-8')
    assert 'origin-signal' not in blank and '#aaaaaa' in blank
    assert all(item['text'] == '' for item in json.loads(blank)['content']['items']), blank
    page.locator('#blueprint-file').set_input_files(path)
    expect(page.locator('#results')).to_be_hidden()
    fields = page.locator('#copy-fields textarea')
    assert fields.count()
    page.locator('#page-title').fill('Names')
    for field in fields.all():
        expect(field).to_have_value('')
        field.fill('Continue')
    enter(page, '#recheck')
    expect(page.locator('#copy-verdict')).to_have_text(re.compile('^Nothing failed'))
    path.write_text('{}', encoding='utf-8')
    page.locator('#blueprint-file').set_input_files(path)
    expect(page.locator('#blueprint-error')).not_to_be_empty()
    expect(page.locator('#blueprint-error')).to_be_in_viewport()

    # Without its stylesheet a control has no known size. Say so instead of passing it.
    rows = audited(page, '<link rel="stylesheet" href="https://origin-signal.invalid/sheet.css">' + UNTRUSTED)
    assert not [row for row in rows if row['rule'] and 'state-target-size' in row['rule'][0]], rows
    shows(page, '#unmeasured', 'the size of', '1 linked stylesheet')
    expect(page.locator('html')).not_to_have_attribute('data-executed', 'yes')


def audit(page):
    page.goto(AUDIT)
    site_links(page, 'Audit', 'page')
    expect(page.get_by_role('heading', level=1)).to_have_text('Audit a design')
    # One form with one choice. The caller's request listener catches an address that leaves early.
    expect(page.get_by_role('textbox', name='Web address', exact=True)).to_be_visible()
    shows(page, '#address-note', 'The address goes to Microlink', 'Public pages only')
    refused(page, 'http://example.com/', 'Use its https address', '#source-address')
    page.locator('#source-address').fill(FAULTY)
    shows(page, '#address-note', FAULTY + ' goes to Microlink')
    page.get_by_role('radio', name='Page HTML', exact=True).check()
    expect(page.locator('#source-address')).to_be_hidden()
    expect(page.get_by_role('textbox', name='Page HTML', exact=True)).to_be_visible()
    shows(page, '#source-note', 'Inline your CSS', 'Nothing is uploaded')
    refused(page, '', 'Paste a page first')
    refused(page, FAULTY, 'choose Web address')
    page.locator('#source-file').set_input_files({'name': 'notes.txt', 'mimeType': 'text/plain', 'buffer': b'Notes'})
    shows(page, '#audit-error', 'Choose a .html or .htm file')
    refused(page, '<p hidden>Nothing to see</p>', 'No visible text or controls')
    # Text that can't be read is counted, never passed over.
    audited(page, '<body style="background: #fff"><p style="background: linear-gradient(#fff, #ccc)">Due <b>today</b></p><p>Ward 4</p>')
    shows(page, '#unmeasured', '2 pieces of text')
    shows(page, '#findings', 'an image or gradient behind it')
    # A look that it plainly has comes last and links to that look's own audit.
    expect(page.locator('#findings h3').last).to_have_text('Looks like')
    look = page.locator('#findings .rule a').last
    expect(look).to_have_text('Monochrome')
    expect(look).to_have_attribute('href', 'views/rules.html#look-monochrome')

    wide = sample_findings(page)
    marked(page, wide)
    stale, source = page.locator('#stale'), page.locator('#source-html')
    expect(stale).to_be_empty()
    source.press('End')
    page.keyboard.type(' ')
    shows(page, '#stale', 'You changed the HTML', 'Audit it again')
    expect(page.locator('#findings')).to_be_visible()
    enter(page, '#audit')
    audit_result(page)
    expect(stale).to_be_empty()
    with TemporaryDirectory() as folder:
        corrected(page, folder, wide)
        untrusted(page, folder)


def tab_to(page, selector):
    for _ in range(60):
        page.keyboard.press('Tab')
        if page.evaluate('selector => document.activeElement.matches(selector)', selector):
            expect(page.locator(':focus')).to_be_in_viewport()
            return
    raise AssertionError(f'Tab never reached {selector}')


def address_by_keyboard(browser):
    """An address on a phone in forced colours, from the choice to the findings, without a pointer."""
    page, asked = answering(browser, viewport=PHONE, forced_colors='active')
    page.goto(f'{AUDIT}?address={quote(FAULTY, safe="")}')
    fits(page)
    tab_to(page, '[name="source"]')
    for key, field in (('ArrowRight', '#source-html'), ('ArrowLeft', '#source-address')):
        page.keyboard.press(key)
        expect(page.locator(field)).to_be_visible()
        fits(page)
    tab_to(page, '#audit')
    assert not asked, asked
    page.keyboard.press('Enter')
    audit_result(page)
    tab_to(page, '#findings button[aria-pressed="false"]')
    page.keyboard.press('Space')
    expect(page.locator(':focus')).to_have_attribute('aria-pressed', 'true')
    page.close()


def audit_by_keyboard(page):
    page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    page.goto(AUDIT)
    tab_to(page, '#sample')
    page.keyboard.press('Enter')
    audit_result(page)
    tab_to(page, '#findings button[aria-pressed="false"]')
    page.keyboard.press('Space')
    expect(page.locator(':focus')).to_have_attribute('aria-pressed', 'true')
    tab_to(page, '#make-copy')
    page.keyboard.press('Enter')
    expect(page.locator('#copy-verdict')).to_be_focused()
    tab_to(page, '#download-html')
    with page.expect_download():
        page.keyboard.press('Enter')
    for block in ('agent-prompt', 'agent-command'):
        tab_to(page, f'[data-copy="{block}"]')
        page.keyboard.press('Enter')
        expect(page.locator(f'[data-copy="{block}"] + [role="status"]')).to_have_text('Copied')
        assert page.evaluate('navigator.clipboard.readText()') == page.locator('#' + block).inner_text()


def audit_without_script(page):
    page.goto(AUDIT)
    site_links(page, 'Audit', 'page')
    shows(page, 'main', 'needs JavaScript')
    expect(page.locator('main :is(button, input, textarea, select, details):visible')).to_have_count(0)
    prompt = page.locator('#agent-prompt')
    expect(prompt).to_be_visible()
    expect(prompt).to_contain_text('Audit this project with DesignVerify. Follow ')
    in_repo(prompt)
    expect(page.locator('#agent-command')).to_have_text(f'uvx --from git+{REPO}@v1.0.0 designverify check page.html')
    shows(page, '#agents', 'Designing something new?', 'required rules')
    fits(page)


def contrast_review(page, product, *, interactive):
    prefix = '' if product == 'rail' else product + '-'
    lesson = prefix + 'color-contrast'
    expect(page).to_have_url(GUIDE + '#' + lesson)
    site_links(page, 'Rules', 'location')
    expect(page.locator(f'#{lesson} h2')).to_be_in_viewport()
    basis = page.locator(f'#{lesson} .basis')
    summary = basis.locator('summary')
    expect(summary).to_have_text('Test and sources')
    summary.press('Enter')
    expect(basis.locator('.verification')).to_be_visible()
    citation = basis.locator('a[href="#evidence-wcag-1.4.3"]')
    citation.press('Enter')
    expect(page.locator('[id="evidence-wcag-1.4.3"]')).to_be_in_viewport()
    if interactive:
        enter(page, '#reference-back')
        expect(citation).to_be_focused()
    else:
        page.go_back()
        expect(citation).to_be_visible()
    expect(page).to_have_url(GUIDE + '#' + lesson)

    screen, journey = prefix + 'screen-economy', prefix + 'journey'
    for source, target in [(lesson, screen), (screen, journey)]:
        enter(page, f'#{source} a[href="#{target}"]')
        expect(page).to_have_url(GUIDE + '#' + target)
        heading = page.locator(f'#{target} h2')
        if interactive:
            site_links(page, 'Cases', 'location')
            expect(page.locator('.subject h1')).to_be_focused()
        expect(heading).to_be_in_viewport()

    demo = f'{product}.html?from={journey}'
    expect(page.locator(f'#{journey} .try-demo')).to_have_attribute('href', '../examples/' + demo)
    enter(page, f'#{journey} .try-demo')
    expect(page).to_have_url(f'{DEMOS}/{demo}')
    expect(page.locator('[data-return]')).to_have_attribute('href', '../views/examples.html#' + journey)
    site_links(page, 'Cases', 'location')


def chart_review(page, *, interactive):
    page.get_by_role('link', name='Read the contrast rule', exact=True).press('Enter')
    contrast_review(page, 'ehr', interactive=interactive)
    shows(page, '#request', 'Mira Bell', '12 Feb 1988', 'D-1042')
    shows(page, '#open-chart', 'Mira Bell', '3 Nov 1970', 'D-2071')
    if interactive:
        enter(page, '#check-chart')
        shows(page, '#status', 'Nothing saved')
        enter(page, '#choose-chart', '#chart-match', '#check-chart')
        shows(page, '#review', 'D-1042', 'voicemail reminder', '16 June at 10:30', 'won’t send a message')
        enter(page, '#save-note')
        shows(page, '#status', 'Saved to D-1042 only', 'other chart is unchanged')
        page.get_by_role('link', name='Back to the example', exact=True).press('Enter')
    else:
        shows(page, '.work', 'Nothing saved', 'D-2071 stays unchanged')
        enter(page, '[data-return]')
    expect(page).to_have_url(GUIDE + '#ehr-journey')
    expect(page.locator('#ehr-journey h2')).to_be_in_viewport()
    if interactive:
        enter(page, '#example-link')
        expect(page.locator('.lesson:visible')).to_have_attribute('data-domain', 'ehr')
        expect(page.locator('.steps')).to_have_accessible_name('Browse examples in Medical EHR')


def ticket_review(page):
    page.goto(RULES + '#rule-color-contrast')
    site_links(page, 'Rules', 'page')
    rule = page.locator('#rule-color-contrast')
    expect(rule).to_be_in_viewport()
    rule.get_by_role('link').press('Enter')
    expect(page).to_have_url(GUIDE + '#ehr-color-contrast')
    switch_domain(page, 'rail')
    contrast_review(page, 'rail', interactive=True)
    enter(page, '#reconnect', '#check-seats')
    shows(page, '#pair', 'Car 4', '8A', '8B')
    enter(page, '#pay', '#tickets')
    shows(page, '#first-seat', 'Car 4', '8A')
    shows(page, '#second-seat', 'Car 4', '8B')
    shows(page, '#issued', 'Tokyo', 'Kyoto', '14 May', '09:12')
    enter(page, '#end a[href="../views/cases.html"]')
    expect(page).to_have_url(CASES)


def ehr(page):
    def activate(*order):
        for selector in order:
            page.keyboard.press('Tab')
            expect(page.locator(selector)).to_be_focused()
        page.keyboard.press('Enter')
        expect(page.locator('#stage')).to_be_focused()

    requested = ('Mira Bell', '12 Feb 1988', 'D-1042')
    other = ('Mira Bell', '3 Nov 1970', 'D-2071')
    shows(page, '#request', *requested, '16 June', '10:30')
    expect(page.locator('#status')).to_have_attribute('role', 'status')
    page.keyboard.press('Tab')
    expect(page.locator('.site-skip')).to_be_focused()
    page.keyboard.press('Enter')
    expect(page.locator('main')).to_be_focused()
    # Choosing by name alone can repeat the same mistake.
    for choice in [('#chart-wrong',), ('#chart-wrong', '#chart-match')]:
        shows(page, '#open-chart', *other)
        activate('#check-chart')
        shows(page, '#status', 'date of birth', 'demo MRN', 'Nothing saved')
        expect(page.locator('#save-note')).to_be_hidden()
        expect(page.locator('#receipt')).to_be_hidden()
        activate('#choose-chart')
        fits(page)
        activate(*choice)

    shows(page, '#open-chart', *requested)
    activate('#check-chart')
    shows(page, '#open-chart', *requested)
    shows(page, '#review', 'D-1042', 'voicemail reminder', '16 June at 10:30')
    fits(page)
    activate('#cancel-note')
    shows(page, '#status', 'Cancelled', 'Nothing saved')
    shows(page, '#open-chart', *requested)
    expect(page.locator('#save-note')).to_be_hidden()
    expect(page.locator('#receipt')).to_be_hidden()
    activate('#check-chart')
    shows(page, '#open-chart', *requested)
    shows(page, '#review', 'D-1042', 'voicemail reminder', '16 June at 10:30')
    activate('#cancel-note', '#save-note')
    page.keyboard.press('Enter')
    shows(page, '#status', 'Saved to D-1042 only', 'other chart is unchanged')
    shows(page, '#receipt', 'D-1042', 'voicemail reminder', '16 June at 10:30')
    expect(page.locator('#save-note')).to_be_hidden()
    fits(page)
    activate('#restart')
    shows(page, '#open-chart', *other)
    expect(page.locator('#receipt')).to_be_hidden()
    activate('#check-chart')
    shows(page, '#status', 'Nothing saved')


def rail(page):
    def try_conflict():
        shows(page, '#conflict-hint', '9B', '9C')
        enter(page, '#seat-8A', '#seat-8B', '#seat-9B', '#seat-9C', '#check-seats')
        shows(page, '#status', '9C', '9B', '9A')
        expect(page.locator('#seat-9C')).to_be_disabled()
        expect(page.locator('#conflict-hint')).to_be_hidden()
        expect(page.locator('#seat-9B')).to_have_attribute('aria-pressed', 'true')
        expect(page.locator('#pay')).to_be_hidden()
        fits(page)
        expect(page.locator('#seat-9A')).to_be_focused()
        page.keyboard.press('Enter')
        enter(page, '#check-seats')
        shows(page, '#pair', 'Car 4', '9A', '9B')

    for seat in ('8A', '8B'):
        expect(page.locator('#seat-' + seat)).to_have_attribute('aria-pressed', 'true')
    enter(page, '#reconnect', '#check-seats')
    shows(page, '#pair', '8A', '8B')
    enter(page, '#edit')
    expect(page.locator('#pay')).to_be_hidden()
    try_conflict()
    enter(page, '#edit')
    expect(page.locator('#seat-9C')).to_be_disabled()
    expect(page.locator('#conflict-hint')).to_be_hidden()
    enter(page, '#check-seats')
    shows(page, '.work', '¥3,100', '¥6,200', re.compile('refund', re.I))
    enter(page, '#pay')
    page.keyboard.press('Enter')
    shows(page, '#stage', '#41')
    shows(page, '#status', '1 practice booking')
    shows(page, '#total', 'Paid ¥6,200')
    shows(page, '#confirmation', 'Booking confirmed', 'Open both tickets')
    expect(page.locator('#first-seat')).to_be_hidden()
    expect(page.locator('#second-seat')).to_be_hidden()
    enter(page, '#tickets')
    shows(page, '#first-seat', 'Car 4', '9A')
    shows(page, '#second-seat', 'Car 4', '9B')
    fits(page)
    enter(page, '#restart', '#reconnect', '#check-seats')
    shows(page, '#pair', '8A', '8B')
    enter(page, '#edit')
    try_conflict()
    enter(page, '#cancel')
    shows(page, '#status', 'No booking', 'Nothing charged')
    expect(page.locator('#tickets')).to_be_hidden()


def shop(page):
    enter(page, '#change-store')
    short = page.locator('.branch').filter(has_text='North Square')
    expect(short).to_contain_text('1 in stock', use_inner_text=True)
    expect(short.get_by_role('button', disabled=False)).to_have_count(0)
    fits(page)
    enter(page, '#use-east', '#change-store', '#cancel-change')
    # The receipt must come from the reviewed selection, not the exercise brief.
    for store, address in [('East Market', '20 Oak Street'), ('West End', '7 River Road')]:
        shows(page, '.work', store, address, '$48')
        enter(page, '#pay')
        page.keyboard.press('Enter')
        shows(page, '#stage', 'Payment pending')
        shows(page, '.status', 'no reply', '$48')
        expect(page.locator('#orders')).to_be_hidden()
        for action in ('#retry', '#orders'):
            page.keyboard.press('Tab')
            expect(page.locator(action)).to_be_focused()
            page.keyboard.press('Enter')
        shows(page, '#stage', '482')
        shows(page, '#store', store)
        shows(page, '#address', address)
        shows(page, '.work', '2 Dune mugs', 'Preparing pickup')
        if store == 'West End':
            shows(page, '#outcome', 'East Market', 'Restart practice')
        else:
            shows(page, '#outcome', 'ready notice')
        shows(page, '#charges', '1 charge', '$48')
        fits(page)
        enter(page, '#restart')
    enter(page, '#cancel')
    shows(page, '.status', 'No order', 'No payment')
    expect(page.locator('#orders')).to_be_hidden()


def recording(page, name):
    link = page.locator(f'a[download="{name}.wav"]:visible')
    url = link.get_attribute('href')
    expect(page.locator(f'audio[controls][src="{url}"]')).to_be_visible()
    page.wait_for_function("""url => [...document.querySelectorAll('audio')].some(player =>
        player.currentSrc === url && player.duration === 4 && !player.error)""", arg=url)
    with page.expect_download() as download:
        link.press('Enter')
    with wave.open(str(download.value.path())) as wav:
        assert wav.getsampwidth() == 2 and wav.getnchannels() == 1
        frames = wav.getnframes()
        assert frames == 4 * wav.getframerate()
        samples = memoryview(wav.readframes(frames)).cast('h')
        assert len(samples) == frames and min(samples) < 0 < max(samples)
    return url, samples


def studio(page):
    downloads = page.locator('a[download]:visible')
    enter(page, '#export')
    shows(page, '.status', '1 of 2', 'Full mix paused')
    shows(page, '#fault', 'Hall')
    expect(downloads).to_have_count(1)
    dry_url, dry = recording(page, 'Dry vocal')
    fits(page)
    enter(page, '#reload-hall')
    shows(page, '.status', '2 of 2')
    shows(page, '.work', 'Mix 12', '−12 dB')
    expect(downloads).to_have_count(2)
    assert recording(page, 'Dry vocal') == (dry_url, dry)
    _, mix = recording(page, 'Full mix')
    # The last second should contain Hall's decay, not merely a louder copy of the vocal.
    assert len(dry) == len(mix)
    tail = len(dry) // 4
    assert not any(dry[-tail:]) and max(map(abs, mix[-tail:])) > 32
    assert page.locator('audio').evaluate_all('players => players.every(p => p.paused)')
    fits(page)
    enter(page, '#restart')
    expect(downloads).to_have_count(0)
    expect(page.locator('audio[src]')).to_have_count(0)
    expect(page.locator('#export')).to_be_visible()


def unfinished(page):
    progress = page.locator('#practice-progress')
    expect(progress).to_be_visible()
    expect(progress).not_to_contain_text('Complete.', use_inner_text=True)


def mapping(page):
    enter(page, 'a[href*="trial-x.html"]')
    trial = TRIAL + '?from=shape-edge-direction'
    expect(page).to_have_url(trial + '#practice')
    expect(page).to_have_title(re.compile('DesignVerify'))
    site_links(page, 'Cases', 'location')
    expect(page.get_by_role('link', name='See the four faults', exact=True)).to_have_attribute(
        'href', 'counterexample.html?from=shape-edge-direction')
    page.keyboard.press('Tab')
    page.keyboard.press('Enter')
    expect(page.locator('main')).to_be_focused()
    expect(page).to_have_url(trial + '#practice')
    page.keyboard.press('Tab')
    expect(page.locator('#order-tax button')).to_be_focused()
    unfinished(page)
    total, sales, returns = 'Orders / Total', 'Ledger / Sales / Amount', 'Ledger / Returns / Amount'
    original = ['Orders / ID', 'Ledger / Reference']
    links = page.locator('#connections dd:visible')
    inputs = page.locator('#inputs .path:visible')
    enter(page, '#order-total button', '#ledger-returns button', '#reorder')
    expect(links).to_have_text(original + [total, returns])
    enter(page, '#undo')
    unfinished(page)
    enter(page, '#restart', '#order-total button', '#ledger-sales button', '#undo')
    unfinished(page)
    enter(page, '#order-total button', '#ledger-sales button', '#reorder')
    expect(inputs).to_have_text([original[1], sales, returns])
    expect(links).to_have_text(original + [total, sales])
    unfinished(page)
    enter(page, '#undo')
    expect(links).to_have_text(original)
    shows(page, '#practice-progress', 'Complete.', 'ID', 'Reference')
    fits(page)

    # Same-document exit with a draft must not leave hints or edits in the blind study.
    enter(page, '#restart', '#order-tax button', '#ledger-returns button', '#reorder', '#order-total button')
    page.goto(trial + '#practice-other')
    expect(page).not_to_have_title(re.compile('practice|swap|DesignVerify', re.I))
    expect(page.locator('a:visible, #reorder:visible, #practice-progress:visible, #restart:visible')).to_have_count(0)
    expect(page.locator('#cancel')).to_be_hidden()
    expect(inputs).to_have_text([original[1], returns, sales])
    expect(links).to_have_text(original)
    page.goto(trial + '#practice')
    expect(page).to_have_title(re.compile('DesignVerify'))
    unfinished(page)


def follow(page, name, url, *current, within=None):
    """Use a visible link by its name, then check the page's header and its way to the repository."""
    links = (within or page).get_by_role('link', name=name, exact=True)
    expect(links.first).to_be_visible()
    # A name may repeat, but only for one destination.
    destinations = set(links.evaluate_all('links => links.map(a => a.href)'))
    assert len(destinations) == 1, (name, destinations)
    links.first.press('Enter')
    expect(page).to_have_url(url)
    site_links(page, *current)


def lesson_shown(page, title):
    lesson = page.locator('.lesson:visible')
    expect(lesson.locator('.rule-title')).to_have_text(title)
    for side in ('do', 'avoid'):
        expect(lesson.locator(f'figure.{side}')).to_be_visible()
    lesson.get_by_text('Test and sources', exact=True).press('Enter')
    expect(lesson.locator('.verification')).to_be_visible()
    return lesson


def story_symptom(page):
    """S1: people tap the wrong button. Find the rule, see it broken and fixed, then apply it."""
    title = 'Make controls big enough to tap or click'
    page.goto(HOME)
    follow(page, 'Find a rule', RULES, 'Rules', 'page')
    page.get_by_text('People tap the wrong button.', exact=True).press('Enter')
    follow(page, title, GUIDE + '#ehr-state-target-size', 'Rules', 'location')
    # The symptom is still open on the way back.
    page.go_back()
    follow(page, title, GUIDE + '#ehr-state-target-size', 'Rules', 'location')
    lesson_shown(page, title)
    follow(page, 'Audit a design', AUDIT, 'Audit', 'page')
    audited(page)
    expect(page.locator('#findings').get_by_role('link', name=title, exact=True)).to_be_visible()


def story_trust(page):
    """S2: decide whether to trust it. Try one real check, read its source and limits, then find the code."""
    page.goto(HOME)
    page.get_by_role('slider', name='Darken the record number').press('Home')
    reading(page, 153, 2.85, 'Below minimum')
    expect(page.get_by_role('link', name='View on GitHub', exact=True)).to_have_attribute('href', REPO)
    follow(page, 'Read the contrast rule', GUIDE + '#ehr-color-contrast', 'Rules', 'location')
    lesson = lesson_shown(page, 'Keep text readable against its background')
    follow(page, 'WCAG 2.2 SC 1.4.3 (AA)', GUIDE + '#evidence-wcag-1.4.3', 'Rules', 'location', within=lesson)
    shows(page, '.reference:visible', 'Limits:')


def story_existing_page(page):
    """S3: check a page that exists, by its HTML or its address, learn why a finding matters, then recheck a corrected copy."""
    title = 'Keep text readable against its background'
    page.goto(HOME)
    follow(page, 'Audit a design', AUDIT, 'Audit', 'page', within=page.locator('.manifesto'))
    audited(page)
    follow(page, title, GUIDE + '#ehr-color-contrast', 'Rules', 'location')
    lesson_shown(page, title)
    page.go_back()
    audit_result(page)
    page.get_by_role('button', name='Make a corrected copy', exact=True).press('Enter')
    expect(page.locator('#copy-verdict')).to_have_text(re.compile('^Nothing failed'))
    expect(page.get_by_role('button', name='Download HTML', exact=True)).to_be_enabled()

    # A public page needs only its address. The lesson and the way back don't cost another audit.
    public, asked = answering(page.context.browser, viewport=page.viewport_size)
    public.goto(HOME)
    follow(public, 'Audit a design', AUDIT, 'Audit', 'page', within=public.locator('.manifesto'))
    public.get_by_role('textbox', name='Web address', exact=True).fill(FAULTY)
    shows(public, '#address-note', FAULTY + ' goes to Microlink')
    assert not asked, asked
    public.get_by_role('button', name='Audit with Microlink', exact=True).press('Enter')
    rows = audit_result(public)
    assert '“Free Penguins”' in found(rows, 'Failed', '3.88:1')['where'], rows
    shows(public, '#measured', 'Microlink’s Lighthouse', FAULTY)
    shows(public, '#unmeasured', 'Not a pass')
    follow(public, title, GUIDE + '#ehr-color-contrast', 'Rules', 'location')
    lesson_shown(public, title)
    public.go_back()
    assert audit_result(public) == rows
    assert len(asked) == 1, asked
    public.close()


def story_practice(page):
    """S5: follow a worked case, practise it, and come back."""
    page.goto(HOME)
    follow(page, 'Cases', CASES, 'Cases', 'page')
    follow(page, 'Follow all 3 steps: Find the right chart', GUIDE + '#ehr-journey', 'Cases', 'location')
    follow(page, 'Chart review: match D-1042 and save one note in the Medical EHR simulation',
           f'{DEMOS}/ehr.html?from=ehr-journey', 'Cases', 'location')
    enter(page, '#check-chart', '#choose-chart', '#chart-match', '#check-chart', '#save-note')
    shows(page, '#status', 'Saved to D-1042 only')
    follow(page, 'Back to the example', GUIDE + '#ehr-journey', 'Cases', 'location')
    follow(page, 'Browse all cases', CASES, 'Cases', 'page')


def story_shared_link(page):
    """S7: open a colleague's link cold. See what it is, then reach the rule, Home and the repository."""
    title = 'Make controls big enough to tap or click'
    page.goto('about:blank')
    page.goto(GUIDE + '#shop-state-target-size--mixed-input')
    site_links(page, 'Rules', 'location')
    expect(lesson_shown(page, title).locator('.kicker .product')).to_have_text('Online shop')
    follow(page, 'Rules by symptom ' + title, RULES + '#rule-state-target-size', 'Rules', 'page')
    expect(page.locator('#rule-state-target-size')).to_be_in_viewport()
    follow(page, 'DesignVerify', HOME, 'DesignVerify', 'page')
    expect(page.locator('.manifesto')).to_be_in_viewport()
    shows(page, '.manifesto', 'Audit a design')


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        plain = browser.new_page(offline=True, java_script_enabled=False)
        introduction(plain, interactive=False)
        open_cases(plain)
        for product, anchor in [('ehr', 'ehr-journey'), ('rail', 'journey'), ('shop', 'shop-journey'),
                                ('studio', 'studio-journey')]:
            open_task(plain, product)
            fits(plain)
            if product == 'ehr':
                shows(plain, '.work', 'Mira Bell', '12 Feb 1988', 'D-1042', '3 Nov 1970', 'D-2071', 'Nothing saved')
            expect(plain.locator('button:visible, input:visible')).to_have_count(0)
            expect(plain.locator('[data-return]:visible')).to_have_attribute('href', '../views/examples.html#' + anchor)
            open_cases(plain)
        audit_without_script(plain)
        plain.set_viewport_size(PHONE)
        audit_without_script(plain)
        plain.close()

        errors = []
        page = browser.new_page(offline=True, reduced_motion='reduce')
        page.set_default_timeout(3000)
        # The reader is large and loads slowly without a GPU. Actions stay at 3 s.
        page.set_default_navigation_timeout(30000)
        page.on('pageerror', lambda error: errors.append(error))
        page.on('request', lambda r: errors.append(r.url) if not r.url.startswith(('file:', 'blob:', 'data:')) else None)
        introduction(page, interactive=True)
        full_screens(page)
        design_system(page)
        for story in (story_symptom, story_trust, story_existing_page, story_practice, story_shared_link):
            story(page)
        page.goto(AUDIT)
        audited(page)
        layout(page, '#findings, #page-preview', stacked=False)
        desktop = page.viewport_size
        page.set_viewport_size(PHONE)
        headers(page)
        audit(page)
        audit_by_keyboard(page)
        address_by_keyboard(browser)
        page.get_by_role('link', name='DesignVerify', exact=True).press('Enter')
        expect(page).to_have_url(HOME)
        artwork(page)
        layout(page, '#chart-check h2, #contrast', stacked=True)
        page.get_by_role('slider', name='Darken the record number').press('Home')
        reading(page, 153, 2.85, 'Below minimum')
        fits(page)
        chart_review(page, interactive=True)
        ticket_review(page)
        for product, run in [('ehr', ehr), ('rail', rail), ('shop', shop), ('studio', studio)]:
            open_task(page, product)
            page.set_viewport_size(desktop)
            fits(page)
            page.set_viewport_size(PHONE)
            fits(page)
            run(page)
            open_cases(page)
        fits(page)
        open_task(page, 'counterexample')
        fits(page)
        page.emulate_media(forced_colors='active')
        for anchor, demo, product in [('shop-state-duplicate-submission', 'shop', 'Online shop'),
                                      ('shape-edge-direction', 'counterexample', 'Rail'),
                                      ('state-direct-links', 'ehr', 'Rail')]:
            page.goto(GUIDE + '#' + anchor)
            destination = f'{demo}.html?from={anchor}'
            link = page.locator(f'#{anchor} .try-demo')
            expect(link).to_have_attribute('href', '../examples/' + destination)
            link.press('Enter')
            expect(page).to_have_url(f'{DEMOS}/{destination}')
            if demo == 'counterexample':
                mapping(page)
            back = page.get_by_role('link', name='Back to the example', exact=True)
            expect(back).to_have_attribute('href', '../views/examples.html#' + anchor)
            back.press('Enter')
            expect(page).to_have_url(GUIDE + '#' + anchor)
            expect(page.locator('#' + anchor + ' h2')).to_be_in_viewport()
            expect(page.locator('.steps')).to_have_accessible_name(f'Browse examples in {product}')

        for source in ('https%3A%2F%2Fexample.invalid', 'state-offline%23extra', 'state-offline&from=shop-journey'):
            page.goto(DEMOS + '/rail.html?from=' + source)
            expect(page.locator('[data-return]:visible')).to_have_attribute('href', '../views/examples.html#journey')
        # The full review sheet navigates between cases. Isolated sessions must
        # not link to other cases, the guide, or guided practice.
        page.goto(REVIEW)
        expect(page.locator('a:visible:not([href^="#"])')).to_have_count(0)
        for study in (*STUDIES[:2], *(REVIEW + '#only-' + key for key in 'abc')):
            page.goto(study)
            expect(page.locator('a:visible, #reorder:visible, #practice-progress:visible')).to_have_count(0)
        browser.close()
        assert not errors, errors


if __name__ == '__main__':
    main()
