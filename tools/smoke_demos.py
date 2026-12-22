# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright==1.56.0"]
# ///
"""Run uv run tools/smoke_demos.py after building the guide pages."""
import json
import re
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qsl, urlsplit

from playwright.sync_api import expect, sync_playwright

from policy import LIMITS, contrast
from smoke import GUIDE, REVIEW, ROOT, RULES, TRIAL, switch_domain

HOME = (ROOT / "index.html").as_uri()
DIRECTORY = (ROOT / "demos.html").as_uri()
DEMOS = (ROOT / "examples").as_uri()
PHONE = {'width': 320, 'height': 720}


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


def navigation(page, current='Demos', state='location'):
    links = page.locator('.site-header a:visible')
    active = page.locator('.site-header a[aria-current]:visible')
    expect(active).to_have_text(current)
    expect(active).to_have_attribute('aria-current', state)
    expect(links).to_have_text(['DesignVerify', 'Rules', 'Examples', 'Screens', 'Journeys', 'Demos'])
    assert links.evaluate_all('links => links.map(a => a.href)') == [
        HOME, RULES, GUIDE, (ROOT / 'views/screens.html').as_uri(),
        (ROOT / 'views/journeys.html').as_uri(), DIRECTORY,
    ], page.url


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
    point = page.locator('input[type="range"]#art-reveal')
    motion = page.locator('#art-motion')
    expect(point).to_have_role('slider')
    expect(point).to_have_accessible_name('Move the meeting point')
    expect(motion).to_have_role('button')
    expect(motion).to_have_accessible_name('Play animation')
    fits(page)
    a, b = point.bounding_box(), motion.bounding_box()
    assert (a['x'] + a['width'] <= b['x'] or b['x'] + b['width'] <= a['x'] or
            a['y'] + a['height'] <= b['y'] or b['y'] + b['height'] <= a['y']), (a, b)

    # Reduced motion keeps the drawing still. Sample between the two handle
    # positions and mask the controls so moving the slider alone cannot pass.
    centre = page.locator('#art').evaluate("""art => {
        const {x, y, width, height} = art.getBoundingClientRect();
        return {x: x + width * .35, y, width: width * .2, height};
    }""")

    def drawing(key, value):
        point.press(key)
        expect(point).to_have_value(value)
        expect(point).to_have_attribute('aria-valuetext', f'{value}% from the left')
        return page.screenshot(clip=centre, mask=[point, motion])

    left = drawing('Home', '25')
    right = drawing('End', '65')
    assert left != right, 'Moving the meeting point did not reshape the drawing'

    page.emulate_media(reduced_motion='no-preference')
    expect(motion).to_have_accessible_name('Pause animation')
    page.emulate_media(reduced_motion='reduce')
    expect(motion).to_have_accessible_name('Play animation')
    motion.press('Enter')
    expect(motion).to_have_accessible_name('Pause animation')
    motion.press('Space')
    expect(motion).to_have_accessible_name('Play animation')


def introduction(page, *, interactive):
    page.goto(HOME)
    navigation(page, 'DesignVerify', 'page')
    expect(page.get_by_role('heading', name='DesignVerify', exact=True, level=1)).to_be_visible()
    rebuild_link = page.get_by_role('link', name='Rebuild a design', exact=True)
    expect(rebuild_link).to_have_attribute('href', 'examples/rebuild.html')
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
            expect(art.locator('input:visible, button:visible')).to_have_count(0)
    page.get_by_role('link', name='Check a chart', exact=True).press('Enter')
    expect(page).to_have_url(HOME + '#chart-check')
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
    page.get_by_role('link', name='Demos', exact=True).press('Enter')
    expect(page).to_have_url(DIRECTORY)
    navigation(page, 'Demos', 'page')
    tasks = page.get_by_role('navigation', name='Practice tasks')
    for title, demo in [('Medical EHR', 'ehr'), ('Rail', 'rail'), ('Online shop', 'shop'),
                        ('Audio studio', 'studio'), ('Field mapping', 'counterexample')]:
        task = tasks.get_by_role('link', name=re.compile(rf'^{title}\b'))
        expect(task).to_have_attribute('href', f'examples/{demo}.html')
    tools = page.get_by_role('navigation', name='Design tools')
    for tool in ('language', 'style', 'preferences'):
        expect(tools.get_by_role('link', name=f'Design {tool}')).to_have_attribute('href', f'examples/{tool}.html')
    layout(page, '.destinations a', stacked=False)


def open_task(page, product):
    tasks = page.get_by_role('navigation', name='Practice tasks')
    if product == 'ehr':
        tasks.get_by_role('link').first.click()
    else:
        tasks.locator(f'a[href="examples/{product}.html"]').press('Enter')
    expect(page).to_have_url(f'{DEMOS}/{product}.html')
    navigation(page)


def ticket_style(ticket):
    return ticket.evaluate("""ticket => {
        const card = getComputedStyle(ticket);
        const title = getComputedStyle(ticket.querySelector('h1, h3'));
        return [card.backgroundColor, card.color, card.borderRadius, card.paddingTop,
            title.fontFamily, title.fontWeight, title.textAlign];
    }""")


def visit_ticket(page, film, screening, arrival):
    ticket = page.locator('.ticket:has(a[href="#visit"])')
    expect(ticket).to_contain_text(film)
    expect(ticket).to_contain_text(screening)
    ticket.locator('a[href="#visit"]').press('Enter')
    expect(page).to_have_url(re.compile(r'#visit$'))
    expect(page.locator('#visit')).to_be_in_viewport()
    expect(page.locator('#visit')).to_contain_text(arrival)
    assert page.evaluate("""() => document.documentElement.scrollWidth <= innerWidth &&
        [...document.querySelectorAll('.ticket')].every(t => t.scrollWidth <= t.clientWidth)"""), page.url
    return ticket_style(ticket)


def style_downloads(page, css, copy):
    preview = visit_ticket(page, **copy)
    with page.expect_download() as download:
        enter(page, '#download')
    assert download.value.path().read_text(encoding='utf-8').strip() == css.strip()

    with TemporaryDirectory() as folder:
        with page.expect_download() as download:
            enter(page, '#download-html')
        assert download.value.suggested_filename == 'design-style.html'
        path = Path(folder) / download.value.suggested_filename
        download.value.save_as(path)
        saved = page.context.browser.new_page(offline=True, java_script_enabled=False, viewport=page.viewport_size)
        saved.goto(path.as_uri())
        expect(saved.locator('script')).to_have_count(0)
        assert saved.evaluate("""() => [...document.querySelectorAll('*')].every(el =>
            el.getAttributeNames().every(name => !name.startsWith('on')))""")
        assert visit_ticket(saved, **copy) == preview
        saved.close()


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


def checked_preview(page, stage, text, *, below):
    report = f'#{stage}-report'
    shows(page, report + ' .contrast-count', f'{int(below)} below floor', f'{int(not below)} meet floor')
    preview = page.frame_locator(f'#{stage}-preview iframe')
    ratio = rendered_ratio(preview.get_by_text(text, exact=True))
    assert (ratio < LIMITS['text_ratio']) == below, ratio
    shows(page, report, f'{ratio:.2f}:1')
    return ratio


def rebuild(page):
    enter(page, 'a[href="examples/rebuild.html"]')
    navigation(page)
    expect(page.locator('#decompose')).to_be_enabled()
    programme = page.frame_locator('#source-preview iframe')
    faint = rendered_ratio(programme.get_by_text('Doors open at 18:30', exact=True))
    enter(page, '#decompose', '#edit-copy', '#compose')

    # Rebuild the untouched example. Only the downloaded page has live destinations.
    with page.expect_download() as download:
        enter(page, '#download-html')
    with TemporaryDirectory() as folder:
        path = Path(folder) / download.value.suggested_filename
        download.value.save_as(path)
        saved = page.context.browser.new_page(offline=True, java_script_enabled=False, viewport=page.viewport_size)
        saved.goto(path.as_uri())
        expect(saved.get_by_role('heading', level=1)).to_have_text('Open Rooms')
        expect(saved.get_by_text('A weekend of installations', exact=True)).to_be_visible()
        saved.get_by_role('link', name='Visitor details', exact=True).press('Enter')
        expect(saved.locator(':target')).to_have_text('16 May · 11:00')
        corrected = rendered_ratio(saved.get_by_text('Free entry via the garden', exact=True))
        assert faint < LIMITS['text_ratio'] <= corrected, (faint, corrected)
        saved.close()

    enter(page, '#step-source')
    page.locator('#source-choice').select_option('custom')
    source = page.locator('#source-html')
    source.fill('<p hidden>Not an observable text sample</p>')
    enter(page, '#decompose')
    expect(page.locator('#rebuild-error')).to_be_visible()
    expect(page.locator('#step-inspect')).to_be_disabled()

    # The offline request listener also catches attempted fetches, even if they fail.
    source.fill("""<!doctype html>
        <title>origin-signal title</title>
        <meta http-equiv="refresh" content="0;url=https://origin-signal.invalid/redirect">
        <link rel="stylesheet" href="https://origin-signal.invalid/sheet">
        <style>:root { --origin-signal: escaped }</style>
        <script>document.documentElement.dataset.executed = 'yes';
            fetch('https://origin-signal.invalid/script')</script>
        <p style="color:#999999;background:white;font-size:16px;width:480px">origin-signal copy</p>
        <img src="https://origin-signal.invalid/image" alt="origin-signal photo">""")
    fits(page)
    enter(page, '#decompose')
    original = checked_preview(page, 'source', 'origin-signal copy', below=True)
    assert original == contrast('#999999', '#ffffff')
    expect(page.locator('html')).not_to_have_attribute('data-executed', 'yes')
    expect(page.frame_locator('#source-preview iframe').locator('html')).not_to_have_attribute('data-executed', 'yes')
    assert not page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--origin-signal')")
    shows(page, '#source-report .overflow', re.compile(r'[1-9]\d* px'))
    blocks = page.locator('#block-select')
    blocks.press('Home')
    caption = page.locator('#block-caption')
    group = caption.inner_text()
    blocks.press('End')
    expect(caption).not_to_have_text(group)
    fits(page)

    with page.expect_download() as download:
        enter(page, '#download-blueprint')
    blank = download.value.path().read_text(encoding='utf-8')
    assert 'origin-signal' not in blank
    pattern = json.loads(blank)
    assert not pattern['content']['title']
    item, = pattern['content']['items']
    assert item['text'] == ''
    paragraph = pattern['nodes'][item['node']]
    assert pattern['styles'][paragraph['style']]['ink'] == '#999999'

    enter(page, '#edit-copy')
    field = page.locator(f'[data-node="{item["node"]}"][data-field="text"]')
    expect(field).to_have_value('')
    fresh = 'Matinee <b>West</b> & "East"'
    page.locator('#page-title').fill('Today at the theatre')
    field.fill(fresh)
    fits(page)
    enter(page, '#compose')
    ratio = checked_preview(page, 'result', fresh, below=False)
    shows(page, '#result-report .overflow', re.compile(r'\b0 px'))
    fits(page)
    with page.expect_download() as download:
        enter(page, '#download-html')
    with TemporaryDirectory() as folder:
        path = Path(folder) / download.value.suggested_filename
        assert path.suffix == '.html'
        download.value.save_as(path)
        assert 'origin-signal' not in path.read_text(encoding='utf-8')

        enter(page, '#step-edit')
        field.fill('A different performance')
        expect(page.locator('#step-result')).to_be_disabled()
        expect(page.locator('#download-html')).to_be_disabled()
        expect(page.locator('#result-preview iframe')).to_have_count(0)

        # Open the saved file at phone width under the same offline request guard.
        page.goto(path.as_uri())
        expect(page).to_have_title('Today at the theatre')
        expect(page.locator('script')).to_have_count(0)
        assert rendered_ratio(page.get_by_text(fresh, exact=True)) == ratio
        fits(page)
        page.goto(DIRECTORY)


def tool_resets(page):
    enter(page, 'a[href="examples/style.html"]')
    tokens = page.locator('#tokens')
    initial = tokens.inner_text()
    priority = page.locator('#priority')
    pinned = page.locator('#reference .ticket')
    enter(page, '#compare', '#edit-copy summary')
    film = page.locator('#film')
    original = film.input_value()
    film.fill('Morning show')
    priority.select_option('entry')
    shows(page, '#recommendation', 'Precision')
    expect(page.get_by_role('radio', name='Editorial')).to_be_checked()
    expect(tokens).to_have_text(initial)
    enter(page, '#apply-suggestion')
    expect(page.get_by_role('radio', name='Precision')).to_be_checked()
    expect(page.locator('#current .ticket')).to_contain_text('Morning show')
    expect(tokens).not_to_have_text(initial)
    enter(page, '#reset-style')
    expect(pinned).to_have_count(0)
    expect(tokens).to_have_text(initial)
    expect(priority).to_have_value('')
    expect(film).to_have_value(original)

    # Pin the default, then mix a different direction with manual overrides.
    if not film.is_visible():
        enter(page, '#edit-copy summary')
    enter(page, '#compare')
    baseline = ticket_style(pinned)
    priority.select_option('festival')
    shows(page, '#recommendation', 'Expressive')
    enter(page, '#apply-suggestion')
    expect(page.get_by_role('radio', name='Expressive')).to_be_checked()
    choices = dict(type='technical', palette='pine', corners='square', spacing='compact', align='left')
    labels = []
    for name, value in choices.items():
        control = page.locator('#' + name)
        control.select_option(value)
        labels.append(control.locator('option:checked').inner_text())
    css = tokens.inner_text()
    copy = dict(film='East <b>Wing</b> & "West"', screening='16 mm · 76 min', arrival='Use the <south> gate.')
    for name, value in copy.items():
        page.locator('#' + name).fill(value)
    priority.select_option('story')
    shows(page, '#recommendation', 'Editorial')
    expect(tokens).to_have_text(css)
    expect(pinned).to_be_visible()
    expect(pinned).to_contain_text(original)
    assert ticket_style(pinned) == baseline
    assert ticket_style(page.locator('#current .ticket')) != baseline
    style_downloads(page, css, copy)

    enter(page, '#preferences')
    destination = urlsplit(page.url)
    assert not destination.fragment
    assert sorted(parse_qsl(destination.query, keep_blank_values=True)) == sorted(
        dict(style='Expressive', **choices).items())
    task, brief = page.locator('#task'), page.locator('#brief')
    imported = brief.input_value()
    for label in ['Expressive', *labels]:
        assert label in imported, imported
    task.fill('Compare fares')
    expect(brief).to_have_value(re.compile('Compare fares'))
    brief.fill('Show totals including fees.')
    task.fill('Compare return fares')
    expect(brief).to_have_value('Show totals including fees.')
    page.once('dialog', lambda dialog: dialog.accept())
    enter(page, '#reset-brief')
    expect(task).to_have_value('')
    expect(brief).to_have_value('')
    enter(page, 'a[href="../demos.html"]')


def glossary(page, *, interactive):
    enter(page, 'a[href="examples/language.html"]')
    search = page.locator('#term-search')
    if not interactive:
        shows(page, '#tabs', 'Tabs', 'Choosing a tab', '标签页')
        expect(page.locator('#tabs svg')).to_be_visible()
        expect(search).to_be_hidden()
        expect(page.locator('#tabs button:visible')).to_have_count(0)
    else:
        page.get_by_role('radio', name='简体中文').check()
        search.fill('标签页')
        shows(page, '#tabs', '标签页')
        expect(page.locator('#accordion')).to_be_hidden()
        launcher = page.locator('#tabs .try-term')
        launcher.press('Enter')
        dialog = page.locator('dialog#term-demo:modal')
        expect(dialog).to_be_visible()
        expect(page.locator('iframe')).to_have_count(1)
        stage = page.frame_locator('#term-demo iframe')
        selected = stage.get_by_role('tab', selected=True)
        initial = selected.inner_text()
        target, detail = ('Specs', '1.2 kg') if initial == 'Reviews' else ('Reviews', '4.2')
        stage.get_by_role('tab', name=target).press('Enter')
        expect(selected).to_have_text(target)
        expect(stage.get_by_role('tabpanel')).to_contain_text(detail, use_inner_text=True)
        enter(page, '#restart-demo')
        expect(selected).to_have_text(initial)
        expect(page.locator('iframe')).to_have_count(1)
        selected.press('Escape')
        expect(dialog).to_be_hidden()
        expect(page.locator('iframe')).to_have_count(0)
        expect(launcher).to_be_focused()
        expect(search).to_have_value('标签页')
        expect(page.locator('#accordion')).to_be_hidden()
        expect(page.locator('#tabs .permalink')).to_have_text('Tabs')
        enter(page, '#tabs .permalink')
        expect(page).to_have_url(DEMOS + '/language.html#tabs')
        enter(page, '#tabs .use-term')
        shows(page, '#term', 'Tabs')
        enter(page, '#prefer-term')
        expect(page.locator('#prefer')).to_have_value(re.compile(r'\bTabs\b'))
    enter(page, 'a[href="../demos.html"]')


def contrast_review(page, product, *, interactive):
    prefix = '' if product == 'rail' else product + '-'
    lesson = prefix + 'color-contrast'
    expect(page).to_have_url(GUIDE + '#' + lesson)
    navigation(page, 'Examples', 'page')
    expect(page.locator(f'#{lesson} h2')).to_be_in_viewport()
    basis = page.locator(f'#{lesson} .basis')
    summary = basis.locator('summary')
    expect(summary).to_have_text('How to verify')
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
    for source, target, level in [(lesson, screen, 'Screens'), (screen, journey, 'Journeys')]:
        enter(page, f'#{source} a[href="#{target}"]')
        expect(page).to_have_url(GUIDE + '#' + target)
        heading = page.locator(f'#{target} h2')
        if interactive:
            navigation(page, level)
            expect(heading).to_be_focused()
        expect(heading).to_be_in_viewport()

    demo = f'{product}.html?from={journey}'
    expect(page.locator(f'#{journey} .try-demo')).to_have_attribute('href', '../examples/' + demo)
    enter(page, f'#{journey} .try-demo')
    expect(page).to_have_url(f'{DEMOS}/{demo}')
    expect(page.locator('[data-return]')).to_have_attribute('href', '../views/examples.html#' + journey)
    navigation(page)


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
        shows(page, '#status', '1 contact note', 'D-1042', 'D-2071 unchanged')
        page.get_by_role('link', name='Back to lesson', exact=True).press('Enter')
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
    navigation(page, 'Rules', 'page')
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
    enter(page, '#end a[href="../demos.html"]')
    expect(page).to_have_url(DIRECTORY)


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
    shows(page, '#status', '1 contact note', 'D-1042', 'D-2071 unchanged')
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


def editors(page):
    fixed = re.compile(r'ID[\s\S]*Reference')
    for route, source, wrong, target, rows in (
        ('a', '#total', '#fee', '#amount', '#links li'),
        ('b', '#o2', '#o2-i3', '#o2-i2', 'aside ul li'),
    ):
        enter(page, f'a[href*="route-{route}.html"]')
        expect(page).to_have_url(f'{DEMOS}/route-{route}.html?from=shape-edge-direction')
        expect(page.locator('[data-return]')).to_have_attribute('href', '../views/examples.html#shape-edge-direction')
        navigation(page)
        unfinished(page)
        saved = page.locator(rows + ':visible')
        enter(page, source, wrong, '#connect')
        expect(saved).to_have_text([fixed, re.compile(r'Total[\s\S]*Fee')])
        unfinished(page)
        page.keyboard.press('Control+z')
        expect(saved).to_have_text([fixed])
        unfinished(page)
        enter(page, source, target, '#connect')
        page.keyboard.press('Enter')  # Confirming twice must not immediately undo the link.
        expect(saved).to_have_text([fixed, re.compile(r'Total[\s\S]*Amount')])
        unfinished(page)
        page.keyboard.press('Tab')
        expect(page.locator('#undo')).to_be_focused()
        page.keyboard.press('Enter')
        expect(saved).to_have_text([fixed])
        shows(page, '#practice-progress', 'Complete.', 'ID', 'Reference')
        fits(page)
        enter(page, '#restart')
        unfinished(page)

    enter(page, 'a[href*="trial-x.html"]')
    trial = TRIAL + '?from=shape-edge-direction'
    expect(page).to_have_url(trial + '#practice')
    expect(page).to_have_title(re.compile('DesignVerify'))
    navigation(page)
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


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        plain = browser.new_page(offline=True, java_script_enabled=False)
        introduction(plain, interactive=False)
        glossary(plain, interactive=False)
        for product, anchor in [('ehr', 'ehr-journey'), ('rail', 'journey'), ('shop', 'shop-journey'),
                                ('studio', 'studio-journey')]:
            open_task(plain, product)
            fits(plain)
            if product == 'ehr':
                shows(plain, '.work', 'Mira Bell', '12 Feb 1988', 'D-1042', '3 Nov 1970', 'D-2071', 'Nothing saved')
            expect(plain.locator('button:visible, input:visible')).to_have_count(0)
            expect(plain.locator('[data-return]:visible')).to_have_attribute('href', '../views/examples.html#' + anchor)
            plain.get_by_role('link', name='Demos', exact=True).press('Enter')
            expect(plain).to_have_url(DIRECTORY)
        plain.close()

        errors = []
        page = browser.new_page(offline=True, reduced_motion='reduce')
        page.set_default_timeout(3000)
        page.on('pageerror', lambda error: errors.append(error))
        page.on('request', lambda r: errors.append(r.url) if not r.url.startswith(('file:', 'blob:', 'data:')) else None)
        introduction(page, interactive=True)
        desktop = page.viewport_size
        page.set_viewport_size(PHONE)
        rebuild(page)
        tool_resets(page)
        layout(page, '.destinations a', stacked=True)
        glossary(page, interactive=True)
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
            page.get_by_role('link', name='Demos', exact=True).press('Enter')
            expect(page).to_have_url(DIRECTORY)
        open_task(page, 'counterexample')
        fits(page)
        page.get_by_role('link', name='Examples', exact=True).press('Enter')
        expect(page).to_have_url(re.compile('^' + re.escape(GUIDE) + '(#|$)'))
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
                editors(page)
            back = page.get_by_role('link', name='Back to lesson', exact=True)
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
        for study in (TRIAL, DEMOS + '/trial-y.html', *(REVIEW + '#only-' + key for key in 'abc')):
            page.goto(study)
            expect(page.locator('a:visible, #reorder:visible, #practice-progress:visible')).to_have_count(0)
        browser.close()
        assert not errors, errors


if __name__ == '__main__':
    main()
