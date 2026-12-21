# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright==1.56.0"]
# ///
"""Run uv run tools/smoke_demos.py after building the guide pages."""
import re
import wave

from playwright.sync_api import expect, sync_playwright

from policy import LIMITS
from smoke import GUIDE, REVIEW, ROOT, TRIAL

HOME = (ROOT / "index.html").as_uri()
DIRECTORY = (ROOT / "demos.html").as_uri()
DEMOS = (ROOT / "examples").as_uri()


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
        [...document.querySelectorAll('a, button, input, audio, summary')].every(item => {
            const box = item.getBoundingClientRect();
            return !box.width || (box.left >= -0.5 && box.right <= innerWidth + 0.5 &&
                Math.min(box.width, box.height) >= minimum);
        })""", LIMITS['touch_px']), (page.url, page.viewport_size)


def navigation(page):
    links = page.locator('.site-header a:visible')
    expect(links).to_have_text(['DesignVerify', 'Rules', 'Examples', 'Screens', 'Journeys', 'Demos'])
    assert links.evaluate_all('links => links.map(a => a.href)') == [
        HOME, (ROOT / 'views/rules.html').as_uri(), GUIDE, (ROOT / 'views/screens.html').as_uri(),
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
    shows(page, '.observation', '09:12 on white', verdict)


def introduction(page, *, interactive):
    page.goto(HOME)
    navigation(page)
    layout(page, 'h1, #contrast', stacked=False)
    expect(page.locator('.site-header [aria-current="page"]')).to_have_text('DesignVerify')
    expect(page.get_by_role('link', name='Find a rule', exact=True)).to_have_attribute('href', 'views/rules.html')
    expect(page.get_by_role('link', name='Compare examples')).to_have_attribute('href', 'views/examples.html#color-contrast')
    expect(page.locator('#minimum')).to_have_text(str(LIMITS['text_ratio']))
    expect(page.locator('#sample')).to_have_css('background-color', 'rgb(255, 255, 255)')
    shows(page, '#contrast', 'Original', '2.85:1', 'Ordinary text')
    reading(page, 85, 7.46, 'Meets minimum')
    if interactive:
        slider = page.get_by_role('slider', name='Darken the time')
        slider.press('Home')
        reading(page, 153, 2.85, 'Below minimum')
        # Adjacent grey shades straddle the ordinary-text minimum.
        slider.fill('34')
        reading(page, 119, 4.48, 'Below minimum')
        slider.press('ArrowRight')
        reading(page, 118, 4.54, 'Meets minimum')
        slider.press('End')
        reading(page, 0, 21, 'Meets minimum')
        enter(page, 'main a[href="demos.html"]')
        expect(page).to_have_url(DIRECTORY)
    else:
        expect(page.locator('input:visible')).to_have_count(0)
        page.get_by_role('link', name='Glossary, style and preferences').press('Enter')
        expect(page).to_have_url(DIRECTORY + '#tools')
        expect(page.get_by_role('heading', name='Design tools')).to_be_in_viewport()
    navigation(page)
    expect(page.locator('.site-header [aria-current="page"]')).to_have_text('Demos')
    expect(page.get_by_role('navigation', name='Practice tasks').get_by_role('link')).to_have_count(4)
    tools = page.get_by_role('navigation', name='Design tools')
    for tool in ('language', 'style', 'preferences'):
        expect(tools.get_by_role('link', name=f'Design {tool}')).to_have_attribute('href', f'examples/{tool}.html')
    layout(page, '.destinations a', stacked=False)


def tool_resets(page):
    enter(page, 'a[href="examples/style.html"]')
    tokens = page.locator('#tokens')
    initial = tokens.inner_text()
    enter(page, '#compare')
    page.locator('#palette').select_option('night')
    pinned = page.locator('#reference .ticket')
    expect(pinned).to_be_visible()
    expect(tokens).not_to_have_text(initial)
    enter(page, '#reset-style')
    expect(pinned).to_have_count(0)
    expect(tokens).to_have_text(initial)

    enter(page, '#preferences')
    task, brief = page.locator('#task'), page.locator('#brief')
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


def rail(page):
    for seat in ('8A', '8B'):
        expect(page.locator('#seat-' + seat)).to_have_attribute('aria-pressed', 'true')
    enter(page, '#reconnect', '#check-seats')
    shows(page, '#pair', '8A', '8B')
    enter(page, '#edit')
    expect(page.locator('#pay')).to_be_hidden()
    enter(page, '#seat-8A', '#seat-8B', '#seat-9B', '#seat-9C', '#check-seats')
    shows(page, '#status', '9C', '9B')
    expect(page.locator('#seat-9C')).to_be_disabled()
    expect(page.locator('#seat-9B')).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('#pay')).to_be_hidden()
    fits(page)
    expect(page.locator('#seat-9A')).to_be_focused()
    page.keyboard.press('Enter')
    enter(page, '#check-seats')
    shows(page, '#pair', 'Car 4', '9A', '9B')
    shows(page, '.work', '¥3,100', '¥6,200', re.compile('refund', re.I))
    enter(page, '#pay')
    page.keyboard.press('Enter')
    shows(page, '#stage', '#41')
    shows(page, '#status', '1 practice booking')
    shows(page, '#total', 'Paid ¥6,200')
    enter(page, '#tickets')
    shows(page, '#first-seat', 'Car 4', '9A')
    shows(page, '#second-seat', 'Car 4', '9B')
    fits(page)
    enter(page, '#restart', '#reconnect', '#check-seats')
    shows(page, '#pair', '8A', '8B')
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
        for product, anchor in [('rail', 'journey'), ('shop', 'shop-journey'), ('studio', 'studio-journey')]:
            enter(plain, f'a[href="examples/{product}.html"]')
            fits(plain)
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
        tool_resets(page)
        desktop = page.viewport_size
        phone = {'width': 320, 'height': 720}
        page.set_viewport_size(phone)
        layout(page, '.destinations a', stacked=True)
        page.get_by_role('link', name='DesignVerify', exact=True).press('Enter')
        expect(page).to_have_url(HOME)
        layout(page, 'h1, #contrast', stacked=True)
        page.get_by_role('slider', name='Darken the time').press('Home')
        reading(page, 153, 2.85, 'Below minimum')
        fits(page)
        page.get_by_role('link', name='Demos', exact=True).press('Enter')
        expect(page).to_have_url(DIRECTORY)
        for product, run in [('rail', rail), ('shop', shop), ('studio', studio)]:
            enter(page, f'a[href="examples/{product}.html"]')
            navigation(page)
            page.set_viewport_size(desktop)
            fits(page)
            page.set_viewport_size(phone)
            fits(page)
            run(page)
            page.get_by_role('link', name='Demos', exact=True).press('Enter')
            expect(page).to_have_url(DIRECTORY)
        enter(page, 'a[href="examples/counterexample.html"]')
        navigation(page)
        fits(page)
        page.get_by_role('link', name='Examples', exact=True).press('Enter')
        expect(page).to_have_url(re.compile('^' + re.escape(GUIDE) + '(#|$)'))
        page.emulate_media(forced_colors='active')
        for anchor, demo in [('shop-state-duplicate-submission', 'shop'), ('shape-edge-direction', 'counterexample')]:
            page.goto(GUIDE + '#' + anchor)
            enter(page, f'#{anchor} .try-demo')
            expect(page).to_have_url(f'{DEMOS}/{demo}.html?from={anchor}')
            if demo == 'counterexample':
                editors(page)
            page.get_by_role('link', name='Back to lesson', exact=True).press('Enter')
            expect(page).to_have_url(GUIDE + '#' + anchor)
            expect(page.locator('#' + anchor + ' h2')).to_be_in_viewport()

        origin = '?from=shape-edge-direction&product=rail'
        page.goto(DEMOS + '/counterexample.html' + origin)
        enter(page, 'a[href*="route-a.html"]', 'a[href*="trial-x.html"]')
        expect(page).to_have_url(TRIAL + origin + '#practice')
        expect(page.locator('[data-return]')).to_have_attribute(
            'href', '../views/examples.html?product=rail#shape-edge-direction')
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
