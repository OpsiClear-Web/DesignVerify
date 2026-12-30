"""Run uv run tools/smoke_demos.py after building the guide pages."""
import base64
import hashlib
import re
import wave
from collections import Counter
from itertools import groupby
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
    const label = value('font-size', 'var(--size-label)'), large = value('font-size', 'var(--size-large)');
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
        // Only capitals and headings are spaced.
        const spacing = Math.round((parseFloat(style.letterSpacing) || 0) / parseFloat(fontSize) * 1000);
        const height = parseFloat(style.lineHeight) / parseFloat(fontSize);
        const font = [fontSize, fontWeight, fontFamily].join(' '), key = `${color} ${font}`;
        styles[key] = (styles[key] || 0) + 1;
        const wrong = [ink[color] ? '' : color, allowed.has(font) ? '' : font,
            fontSize === label && style.textTransform !== 'uppercase' ? 'label without capitals' : '',
            (fontSize === label ? spacing < 40 || spacing > 80 : spacing !== (!el.closest('h1, h2, h3') ? 0 : el.closest('h3') || fontSize === large ? -15 : -25)) ? `letters ${spacing / 1000}em apart` : '',
            fontSize === label ? (height > 1.3 && `label ${height} high`) : (height > 1.6 && `line ${height} high`),
        ].filter(Boolean);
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
        control = page.locator(selector + ":visible")
        if control.evaluate("el => el === document.activeElement"):
            page.wait_for_timeout(500)  # The page moved the focus here. A faster press counts as a double press.
        control.press("Enter")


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
    url = link.get_attribute('href')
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
               CASES: ('Cases', 'page'), GUIDE: ('Rules', 'location'),
               (ROOT / 'views/references.html').as_uri(): ('Reference', 'location'),
               (ROOT / 'views/lean.html').as_uri(): ('Reference', 'location'),
               (ROOT / 'views/constitution.html').as_uri(): ('Reference', 'page')}
    for url in public_pages():
        page.goto('about:blank')  # Opening the same address again counts as a reload, which keeps the place.
        page.goto(url)
        site_links(page, *current.get(url, ('Cases', 'location')))
        expect(page.locator('.site-header').get_by_role('link', name='GitHub', exact=True)).to_be_in_viewport()


def style_sources():
    """Colours, gaps and corners have names, and every page has the right fonts and icon."""
    sheets = [ROOT / name for name in ('site.css', 'directories.css')] + sorted((ROOT / 'examples').glob('*.css'))
    texts = {path.name: path.read_text(encoding='utf-8') for path in sheets}
    pages = [ROOT / 'examples' / f'{name}.html' for name in ('counterexample', 'ehr', 'rail', 'shop', 'studio')]
    texts |= {path.name: '\n'.join(re.findall(r'<style>(.*?)</style>', path.read_text(encoding='utf-8'), re.S)) for path in pages}
    typed = []
    for name, text in texts.items():
        rules = re.sub(r'/\*.*?\*/|url\("data:.*?"\)', '', text, flags=re.S)
        for prop, value in re.findall(r'([\w-]+)\s*:\s*([^;{}]+)(?=[;}])', rules):
            if not prop.startswith('--') and (re.search(r'#[\da-f]{3,8}\b|\b(?:rgb|hsl)a?\(', value, re.I)
                    or re.search(r'gap|padding|(?<!scroll-)margin|radius', prop) and re.search(r'\dpx', value)):
                typed.append(f'{name}: {prop}: {value.strip()}')
    assert not typed, 'Use a token from site.css:\n' + '\n'.join(typed)
    fonts = '>\n' + (ROOT / 'fonts/roboto.js').read_text(encoding='utf-8') + '</script>'
    allowed = base64.b64encode(hashlib.sha256(fonts[1:-len('</script>')].encode()).digest()).decode()
    assert f"script-src 'self' 'sha256-{allowed}';" in (ROOT / 'audit.html').read_text(encoding='utf-8'), f'audit.html must allow sha256-{allowed}'
    assert fonts in (ROOT / 'examples/trial-x.html').read_text(encoding='utf-8'), 'trial-x.html must have fonts/roboto.js as it is'
    for path in pages + [ROOT / name for name in ('index.html', 'audit.html', 'views/rules.html', 'views/cases.html', 'views/examples.html')]:
        text = path.read_text(encoding='utf-8')
        before, found, _ = text.partition(fonts)
        assert found and 'site.css">' in before, f'{path.name} must have fonts/roboto.js as it is, after site.css'
        icon = re.search(r'<link rel="icon" href="([^"]+)">', text)
        assert icon and (path.parent / icon[1]).is_file(), f'{path.name} must link icon.svg'
    # Study pages don't hint at the site.
    for name in ('trial-x', 'trial-y', 'review'):
        assert '<link rel="icon" href="data:,">' in (ROOT / 'examples' / f'{name}.html').read_text(encoding='utf-8'), name


def control_states(page):
    """Every control looks different at rest, under the pointer and pressed, and a moved focus stays visible."""
    page.goto(DEMOS + '/ehr.html')
    page.evaluate("""() => { document.querySelector('main').innerHTML = `<button class="site-action">Go</button>
        <button class="site-action quiet">Go</button><button>Go</button><a href="#main">Go</a>
        <details><summary>Go</summary></details><h2 tabindex="-1">Moved</h2>`;
        document.querySelector('main button').onclick = () => document.querySelector('main h2').focus(); }""")
    look = """el => { const s = getComputedStyle(el);
        return [s.backgroundColor, s.color, s.borderColor, s.boxShadow, s.textDecorationLine, s.textDecorationThickness].join(' '); }"""
    page.mouse.move(0, 0)
    menu = page.locator('.site-links')
    menu.locator('a').first.hover()
    assert menu.locator('a').first.evaluate(look) != menu.locator('[aria-current]').evaluate(look), 'pointing at a menu link must not look like being there'
    for colours in ('none', 'active'):
        page.emulate_media(forced_colors=colours)
        for control in page.locator('main').locator('button, a, summary').all():
            page.mouse.move(0, 0)
            looks = [control.evaluate(look)]
            control.hover()
            looks.append(control.evaluate(look))
            page.mouse.down()
            looks.append(control.evaluate(look))
            page.mouse.move(0, 0)
            page.mouse.up()
            assert len(set(looks)) == 3, (control.evaluate('el => el.outerHTML'), colours, looks)
    page.emulate_media(forced_colors='none')
    first, moved = page.locator('main button').first, page.locator('main h2')
    ring = "el => getComputedStyle(el).outlineStyle"
    first.click()
    expect(moved).to_be_focused()
    assert moved.evaluate(ring) == 'none'
    first.press('Enter')
    expect(moved).to_be_focused()
    assert moved.evaluate(ring) == 'solid'


def jumps(page):
    """What moved after the first paint, though nobody touched the page."""
    return page.evaluate("""async () => {
        const seen = [], keep = entries => { for (const entry of entries) if (!entry.hadRecentInput) seen.push(entry); };
        const observer = new PerformanceObserver(list => keep(list.getEntries()));
        observer.observe({type: 'layout-shift', buffered: true});
        await new Promise(done => setTimeout(done, 200));
        keep(observer.takeRecords());
        return seen.flatMap(entry => entry.sources.map(({node}) => `${node?.id || node?.className || node?.nodeName} moved after the first paint`));
    }""")


def drawn_fonts(page):
    """Ask Chrome which font drew the title, a paragraph and a button. document.fonts.check() is true even when Arial did."""
    wanted = page.evaluate("""others => {
        const weights = {400: 'Roboto-Regular', 700: 'Roboto-Bold', 900: 'Roboto-Black'}, wanted = {};
        for (const [name, selector] of Object.entries({title: 'h1, h2', paragraph: 'p, p *', button: '.site-action, main button, .site-links a'})) {
            const el = [...document.querySelectorAll(selector)].find(el => !el.closest(others) && el.checkVisibility() &&
                [...el.childNodes].some(node => node.nodeType === Node.TEXT_NODE && node.data.trim()) &&
                getComputedStyle(el).clipPath === 'none');
            if (!el) continue;
            el.dataset.drawn = name;
            wanted[name] = weights[getComputedStyle(el).fontWeight];
        }
        return wanted;
    }""", OTHER_PRODUCTS)
    # On a phone Trial X puts the exercise's text inside the editor, which has its own font.
    assert {'title', 'button'} <= set(wanted), (page.url, wanted)
    chrome = page.context.new_cdp_session(page)
    chrome.send('DOM.enable')
    chrome.send('CSS.enable')
    root, wrong = chrome.send('DOM.getDocument', {'depth': 0})['root']['nodeId'], []
    for name, font in wanted.items():
        node = chrome.send('DOM.querySelector', {'nodeId': root, 'selector': f'[data-drawn="{name}"]'})['nodeId']
        # Roboto has no arrow, so a few glyphs may come from another font.
        drawn = max(chrome.send('CSS.getPlatformFontsForNode', {'nodeId': node})['fonts'], key=lambda found: found['glyphCount'])
        if not drawn['isCustomFont'] or drawn['postScriptName'] != font:
            wrong.append(f"the {name} is drawn in {drawn['postScriptName']}, not {font}")
    chrome.detach()
    return wrong


def unseen_press(page):
    """A press before the page can be seen does nothing."""
    fresh, held = page.context.browser.new_page(viewport={'width': 1366, 'height': 768}), []
    fresh.route('**/*.woff2', lambda route: held.append(route))
    fresh.goto(DEMOS + '/shop.html', wait_until='commit')
    fresh.wait_for_function("document.querySelector('#pay')?.getClientRects().length")
    pay = fresh.evaluate("(({x, y, width, height}) => [x + width / 2, y + height / 2])(document.querySelector('#pay').getBoundingClientRect())")
    for step in ('Review order', 'Payment pending'):
        assert (fresh.evaluate('document.documentElement.dataset.font') == '') == (step == 'Review order')
        fresh.mouse.click(*pay)
        expect(fresh.locator('#stage')).to_have_text(step)
        fresh.wait_for_timeout(1500)
    for route in held:
        route.abort()
    fresh.close()


def missing_files(page):
    """A file that never comes holds the page back for about a second. The page then keeps Arial, even if Roboto arrives later."""
    held = []
    for url, pattern, font in ((HOME, '**/*.woff2', 'arial'), (GUIDE + '#ehr-color-contrast', '**/*.woff2', 'arial'), (HOME, '**/*.js', 'roboto'),
                               (DEMOS + '/ehr.html', '**/demos.js', 'roboto'), (TRIAL + '#practice', '**/demos.js', 'roboto')):
        fresh = page.context.browser.new_page(viewport={'width': 1366, 'height': 768})
        fresh.route(pattern, lambda route: held.append(route))
        fresh.goto(url, wait_until='commit')
        fresh.wait_for_function("[...document.querySelectorAll('h1, h2')].some(el => el.getClientRects().length)")
        practice = url.endswith('/ehr.html')
        fresh.wait_for_timeout(5500 if practice else 1500)
        state = fresh.evaluate("""() => ({font: document.documentElement.dataset.font ?? null, hidden: [...document.querySelectorAll('.site > *, .site-wait')]
            .filter(el => getComputedStyle(el).opacity !== '1').map(el => el.className)})""")
        assert state == {'font': font, 'hidden': []}, (url, pattern, state)
        assert not practice or 'hasn’t loaded' in fresh.locator('.brief').evaluate("el => getComputedStyle(el, '::after').content"), url
        late = len(drawn_fonts(fresh))
        for route in held:
            route.continue_()
        held.clear()
        fresh.wait_for_timeout(700)
        assert late == len(drawn_fonts(fresh)) == (0 if font == 'roboto' else 3), (url, pattern)
        if pattern != '**/demos.js':
            assert not jumps(fresh), (url, pattern)
        fresh.close()


def design_system(page):
    """Every page takes its colours and type from site.css, and no heading outgrows the one above it."""
    style_sources()
    control_states(page)
    missing_files(page)
    unseen_press(page)
    views = [(url, None) for url in public_pages() if url != GUIDE]
    views += [(AUDIT, audited), (RULES + '?find=rules', None)] + [(GUIDE + anchor, None) for anchor in (
        '#ehr-color-contrast', '#ehr-screen-economy', '#ehr-journey', '?find=rules')] + [
        ((ROOT / 'views/references.html').as_uri() + '#evidence-wcag-1.4.3', None),
        ((ROOT / 'views/lean.html').as_uri(), None),
        ((ROOT / 'views/constitution.html').as_uri(), None)]
    viewport, offenders, styles = page.viewport_size, {}, Counter()
    for width, height in ((1366, 768), (390, 844)):
        page.set_viewport_size({'width': width, 'height': height})
        for url, prepare in views:
            page.goto('about:blank')
            page.goto(url)
            faults = jumps(page)
            if prepare:
                prepare(page)
            place = f'{url.removeprefix(ROOT.as_uri())} at {width} px'
            offenders.update((f'{fault} ({url.rsplit("/", 1)[-1]}, {width} px)', place) for fault in faults + drawn_fonts(page))
            # Show every later state of a task at once.
            page.evaluate("""all => {
                for (const details of document.querySelectorAll('details')) details.open = true;
                if (all) for (const item of document.querySelectorAll('main [hidden]')) item.hidden = false;
            }""", url.startswith((DEMOS, AUDIT)))
            found = page.evaluate(STYLES, [OTHER_PRODUCTS, TEXT_COLOURS, TYPE])
            assert found['styles'], url
            styles.update(found['styles'])
            for offender in found['offenders']:
                offenders.setdefault(offender, place)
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
    expect(toggle).to_have_accessible_name('Pause motion')
    assert moves()
    toggle.press('Enter')
    expect(toggle).to_have_accessible_name('Play motion')
    assert not moves(), 'The drawing kept moving after Pause'
    page.wait_for_timeout(500)  # A faster press would count as a double press.
    toggle.dblclick()
    expect(toggle).to_have_accessible_name('Pause motion')
    assert moves()
    toggle.focus()
    page.emulate_media(reduced_motion='reduce')
    expect(toggle).to_be_hidden()
    expect(page.locator('.manifesto').get_by_role('link', name='Audit a design', exact=True)).to_be_focused()
    assert not moves()


def full_screens(page):
    """Home reads as three screens, and one gesture or page key moves one screen."""
    viewport = page.viewport_size
    page.set_viewport_size({'width': 1366, 'height': 768})
    page.emulate_media(reduced_motion='no-preference')
    page.goto(HOME)
    stops = page.locator('.landing, #chart-check, .closing')
    expect(stops).to_have_count(3)
    heights = stops.evaluate_all('stops => stops.map(stop => stop.getBoundingClientRect().height)')
    assert max(heights) <= 768.5, heights
    snapping = "getComputedStyle(document.documentElement).scrollSnapType"

    def rests(i):
        page.wait_for_timeout(500)  # Longer than a glide and the pause between two wheel gestures.
        page.wait_for_function("""i => {
            const {top} = document.querySelectorAll('.landing, #chart-check, .closing')[i].getBoundingClientRect();
            const end = document.documentElement.scrollHeight - innerHeight;
            return document.documentElement.style.scrollSnapType === '' &&
                (i ? Math.abs(top) <= 2 || (top > 0 && scrollY >= end - 2) : scrollY <= 2);
        }""", arg=i)

    for keys, i in (('PageDown', 1), ('PageDown', 2), ('PageUp', 1), ('PageUp', 0),
                    # Tab during a glide goes back to the focus, and a key too many at the end changes nothing.
                    ('PageDown Tab', 0), ('PageDown PageDown PageDown', 2), ('Home', 0), ('End', 2)):
        for key in keys.split():
            page.keyboard.press(key)
        rests(i)
    # A page key isn't lost while the browser still scrolls to the focus.
    page.keyboard.press('Tab')
    page.wait_for_timeout(150)
    page.keyboard.press('End')
    rests(2)
    page.keyboard.press('PageUp')
    rests(1)
    page.locator('#task').dblclick(position={'x': 40, 'y': 12})
    selection = "getSelection().toString().length"
    selected = page.evaluate(selection)
    page.keyboard.press('Shift+ArrowDown')
    assert page.evaluate(selection) > selected
    rests(1)
    # An arrow key scrolls by line, and the stops don't pull the page back.
    top = page.evaluate('scrollY')
    page.keyboard.press('ArrowDown')
    page.wait_for_timeout(500)
    assert 0 < page.evaluate('scrollY') - top < 100
    # Reloading keeps the place: the stops don't come on between two screens.
    place = page.evaluate('scrollY')
    page.reload()
    page.wait_for_timeout(500)
    assert abs(page.evaluate('scrollY') - place) < 2 and page.evaluate(snapping) == 'none'
    page.keyboard.press('PageUp')
    rests(1)
    page.mouse.move(683, 60)
    for turns, i in (([100], 2), ([-100], 1), ([100, -100], 1)):
        for turn in turns:
            page.mouse.wheel(0, turn)
        rests(i)
    zoom = page.context.new_cdp_session(page)
    zoom.send('Emulation.setPageScaleFactor', {'pageScaleFactor': 2})
    page.wait_for_function(f"{snapping} === 'none'")
    zoom.send('Emulation.setPageScaleFactor', {'pageScaleFactor': 1})
    page.wait_for_function(f"{snapping} === 'y mandatory'")
    # A screen taller than the window has no stops, so every key reaches the end.
    page.set_viewport_size({'width': 965, 'height': 672})
    page.wait_for_function(f"{snapping} === 'none'")
    page.keyboard.press('End')
    page.wait_for_timeout(500)
    assert page.evaluate('scrollY >= document.documentElement.scrollHeight - innerHeight - 1')
    # Enlarging the window brings the stops back, but not between two screens.
    place = page.evaluate('scrollY')
    page.set_viewport_size({'width': 1366, 'height': 768})
    page.wait_for_timeout(500)
    assert abs(page.evaluate('scrollY') - place) < 2 and page.evaluate(snapping) == 'none'
    page.keyboard.press('Home')
    rests(0)
    assert page.evaluate(snapping) == 'y mandatory'
    # Without snap.js, the stylesheet must leave the wheel alone.
    page.evaluate("document.documentElement.classList.remove('stops')")
    assert page.evaluate(snapping) == 'none'
    page.emulate_media(reduced_motion='reduce')
    page.set_viewport_size(viewport)


def introduction(page, *, interactive):
    failed = []

    def record(request):
        failed.append((request.url, request.failure))

    page.on('requestfailed', record)
    page.goto(HOME)
    page.remove_listener('requestfailed', record)
    assert not failed, failed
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
    reading(page, 153, 2.85, 'Below minimum')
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
        # Back rebuilds the page: the figure has to match the slider that comes back.
        slider.press('Home')
        page.goto(RULES)
        page.go_back()
        expect(slider).to_have_value('0')
        expect(slider).to_be_focused()
        reading(page, 153, 2.85, 'Below minimum')
    else:
        expect(page.locator('input:visible')).to_have_count(0)
    fallback, destination = (('Search all rules', 'views/rules.html?find=rules') if interactive
                             else ('Browse all topics', 'views/rules.html'))
    for name, href in [('Why do I tap the wrong button?', 'views/examples.html#ehr-state-target-size'),
                       ('Why can’t I see keyboard focus?', 'views/examples.html#ehr-state-focus-visible'),
                       ('Could a retry charge me twice?', 'views/examples.html#shop-state-duplicate-submission'),
                       (fallback, destination),
                       ('Explore cases', 'views/cases.html'),
                       ('Reference & proofs', 'views/constitution.html')]:
        expect(page.get_by_role('link', name=name, exact=True)).to_have_attribute('href', href)
    chart_review(page, interactive=interactive)
    if not interactive:
        page.get_by_role('link', name='DesignVerify', exact=True).press('Enter')
        page.get_by_role('link', name='Could a retry charge me twice?', exact=True).press('Enter')
        expect(page).to_have_url(GUIDE + '#shop-state-duplicate-submission')
        expect(page.locator('#shop-state-duplicate-submission h2')).to_be_in_viewport()
        enter(page, '#shop-state-duplicate-submission .basis-link')
        expect(page.locator('#basis-state-duplicate-submission .verification')).to_be_in_viewport()


def open_cases(page):
    page.locator('.site-header').get_by_role('link', name='Cases', exact=True).press('Enter')
    expect(page).to_have_url(CASES)
    site_links(page, 'Cases', 'page')


def open_task(page, product):
    enter(page, f'main a[href^="../examples/{product}.html"]')
    expect(page).to_have_url(re.compile('^' + re.escape(f'{DEMOS}/{product}.html') + r'(\?|$)'))
    site_links(page, 'Cases', 'location')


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


def audit_result(page, back=None):
    """The findings on show. On the way `back`, the link that was followed has the focus again."""
    title = page.locator('#findings-title')
    expect(title).to_have_text(re.compile('failed|could be measured'))
    start = page.locator('#findings').get_by_role('link', name=back, exact=True).first if back else title
    expect(start).to_be_focused()
    expect(start).to_be_in_viewport()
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
    """The reason sits right under the field it is about, on screen, with nothing else shown."""
    page.locator(field).fill(source)
    enter(page, '#audit')
    error = page.locator('#audit-error')
    expect(error).to_contain_text(message)
    expect(error).to_be_in_viewport(ratio=1)
    expect(page.locator('#audit')).to_be_in_viewport()
    box, text = page.locator(field).bounding_box(), error.bounding_box()
    assert 0 <= text['y'] - box['y'] - box['height'] <= 16, (box, text)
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
    below, review = (sum(int(row['count'] or 1) for row in ruled if row['section'] == section) for section in ('Failed', 'To review'))
    expect(page.locator('#findings-title')).to_have_text(re.compile(f'^{below} failed, {review} to review, 1 not measured, [0-9]+ rules not tested$'))
    shows(page, '#findings', 'The text inside form fields')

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
    titles = dict(guide.locator('.lesson').evaluate_all("""lessons => lessons.flatMap(lesson => {
        const title = lesson.querySelector('.rule-title').textContent;
        return [lesson.id, ...Array.from(lesson.querySelectorAll(':scope > .example-origin'), el => el.id)]
            .map(id => ['views/examples.html#' + id, title]);
    })"""))
    guide.goto(RULES)
    total = guide.locator('main .goal li[id^="rule-"]').count()
    assert guide.locator('#look-monochrome').count() == 1
    guide.close()
    assert all(titles.get(href) == name for href, name in rules), rules
    # Lighthouse covers more rules than this page's own engine, and more than one never run together.
    tested = page.evaluate("""Math.max(Object.keys(AuditFindings.rules).length, new Set(Object.values(
        {...AuditFindings.failures, ...AuditFindings.reviews}).map(([rule]) => rule)).size)""")
    shows(page, '#full-audit', f'part of at most {tested} of {total} rules')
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
    assert page.frame_locator('#page-preview .whole iframe').locator('html').evaluate('html => html.ownerDocument.defaultView.innerWidth') == 320
    assert marks.count()


def untrusted(page):
    rows = audited(page, UNTRUSTED)
    faint = found(rows, 'Failed', ratio_text('#aaaaaa', '#eeeeee'))
    assert '“Go”' in faint['where'], faint
    assert '“Go”' in found(rows, 'To review', '16 px')['where'], rows
    shows(page, '#findings', 'The text inside form fields')
    shows(page, '#findings', '1 script not run')

    # The caller's request listener also catches fetches that fail.
    expect(page).to_have_url(AUDIT)
    for document in (page, page.frame_locator('#page-preview .whole iframe'), page.frame_locator('#page-preview .close iframe')):
        expect(document.locator('html')).not_to_have_attribute('data-executed', 'yes')
    assert not page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--origin-signal')")

    # Without its stylesheet a control has no known size. Say so instead of passing it.
    rows = audited(page, '<link rel="stylesheet" href="https://origin-signal.invalid/sheet.css">' + UNTRUSTED)
    assert not [row for row in rows if row['rule'] and 'state-target-size' in row['rule'][0]], rows
    shows(page, '#findings', 'The size of controls, because some CSS is missing')
    shows(page, '#findings', '1 linked stylesheet not loaded')
    expect(page.locator('html')).not_to_have_attribute('data-executed', 'yes')


def audit(page):
    page.goto(AUDIT)
    site_links(page, 'Audit', 'page')
    expect(page.get_by_role('heading', level=1)).to_have_text('Audit a design')
    # One form with one choice. The caller's request listener catches an address that leaves early.
    expect(page.get_by_role('textbox', name='Web address', exact=True)).to_be_visible()
    shows(page, '#address-note', 'The address goes to an outside service', 'Public pages only')
    refused(page, 'http://example.com/', 'Use its https address', '#source-address')
    page.locator('#source-address').fill(FAULTY)
    shows(page, '#address-note', FAULTY + ' goes to an outside service')
    page.get_by_role('radio', name='Page HTML', exact=True).check()
    expect(page.locator('#source-address')).to_be_hidden()
    expect(page.get_by_role('textbox', name='Page HTML', exact=True)).to_be_visible()
    shows(page, '#source-note', 'Put your CSS in a <style> element', 'Nothing is uploaded or saved')
    refused(page, '', 'Paste a page first')
    refused(page, FAULTY, 'choose Web address')
    page.locator('#source-file').set_input_files({'name': 'notes.txt', 'mimeType': 'text/plain', 'buffer': b'Notes'})
    shows(page, '#file-error', 'notes.txt isn’t a web page')
    refused(page, '<p hidden>Nothing to see</p>', 'No visible text or controls')
    # Text that can't be read is counted, never passed over.
    audited(page, '<body style="background: #fff"><p style="background: linear-gradient(#fff, #ccc)">Due <b>today</b></p><p>Ward 4</p>')
    shows(page, '#findings-title', '2 not measured')
    shows(page, '#findings', 'an image or gradient behind it')

    # The same grey is a failure on an enabled button, not on a disabled one.
    # Neither ARIA alone nor hidden text establishes a native exception.
    audited(page, """<style>button { appearance:none; color:#999; background:white; border:1px solid; padding:12px }</style>
        <button>Publish</button><button disabled>Archive</button>
        <button aria-disabled="true">Schedule</button><p hidden>Draft</p>""")
    for label, disposition in [('Publish', 'Violation (FAIL)'), ('Archive', 'Exempt (REVIEW)'),
                               ('Schedule', 'Unresolved (REVIEW)'), ('Draft', 'Unresolved (REVIEW)')]:
        row = page.locator('#findings li', has_text=f'“{label}”').filter(has_text=disposition)
        if label in ('Publish', 'Schedule'):
            row = row.filter(has_text=ratio_text('#999999', '#ffffff'))
        expect(row).to_have_count(1)
    expect(page.locator('#findings li', has_text='Exempt (REVIEW)')).not_to_contain_text('Draft')

    # A stale claim must not survive grouping or label unmeasured text as disabled.
    # Two equal overlap readings can warrant different advice.
    grouped = page.evaluate("""() => {
        const claim = {disposition: 'exempt', disposition_reason: 'Author preference'};
        const inset = {status: 'REVIEW', rule: 'space-no-overlap', audit: 'peer-overlap',
                       observed: 'Button overlaps field', disposition: 'intentional'};
        const {below, missed, review} = AuditFindings.group({
            findings: [
                {...claim, status: 'FAIL', rule: 'type-language', audit: 'html-has-lang', observed: 'Language missing', at: []},
                {...claim, status: 'UNKNOWN', rule: 'color-contrast', reason: 'skipped', observed: 'Text not judged', at: [{where: 'p'}]},
                {...inset, disposition_reason: 'Fits the reserved padding.', at: [{where: 'search'}]},
                {...inset, disposition_reason: '  ', at: [{where: 'address'}]},
                {...inset, disposition_reason: true, at: [{where: 'coupon'}]}
            ],
            observations: {targets: [], text_runs: []}, counts: {text_runs: 0}, left: {css: new Set()}
        });
        return {below, missed, review};
    }""")
    failed, = grouped['below']
    missed, = grouped['missed']
    assert failed['disposition'] == 'violation' and 'Language missing' in failed['disposition_reason'], failed
    assert missed['disposition'] == 'unresolved' and 'disabled' not in missed['reason'], missed
    assert 'Text not judged' in missed['disposition_reason'], missed
    assert {place['where']: row['disposition'] for row in grouped['review'] for place in row['places']} == {
        'search': 'intentional', 'address': 'unresolved', 'coupon': 'unresolved'}, grouped

    audited(page, '<button disabled>Archive</button>')
    shows(page, '#findings', 'Exempt (REVIEW)', 'Text in disabled controls')
    expect(page.locator('#abductive-summary')).to_be_hidden()

    # Preserve evidence of a possible action without copying an executable URL into the preview.
    audited(page, '<a href="javascript:openSearch()">Search</a> <a href="javascript:void(0)">Empty</a>')
    expect(page.locator('#findings li', has_text='Script link')).to_contain_text('“Search”')
    expect(page.locator('#findings li', has_text='Dead link')).to_contain_text('“Empty”')
    expect(page.frame_locator('#page-preview .whole iframe').locator('a[href^="javascript:"]')).to_have_count(0)

    wide = sample_findings(page)
    marked(page, wide)
    stale, source = page.locator('#stale'), page.locator('#source-html')
    audited(page, '<p style="color: #999; background: #fff">Due today</p>')
    expect(stale).to_be_empty()
    source.press('End')
    page.keyboard.type(' ')
    shows(page, '#stale', 'You changed the HTML', 'Check it again')
    expect(page.locator('#findings')).to_be_visible()
    enter(page, '#audit')
    audit_result(page)
    expect(stale).to_be_empty()
    untrusted(page)


def tab_to(page, selector, key='Tab'):
    for _ in range(60):
        page.keyboard.press(key)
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
    page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    enter(page, '[data-copy="agent-command"]')
    shows(page, '#command-status', 'Copied')
    assert page.evaluate('navigator.clipboard.readText()') == f'uv run designverify check {FAULTY}'

    # Valid URL characters can also start a second shell command. Never copy them or a redirect from the report.
    page.locator('#source-address').fill(FAULTY + ';echo')
    enter(page, '#audit')
    audit_result(page)
    expect(page.locator('#command-status')).to_be_empty()
    expect(page.locator('#agent-command')).to_have_text('uv run designverify audit page.html')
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
    tab_to(page, '#results a[href="#full-audit"]', 'Shift+Tab')
    page.keyboard.press('Enter')
    expect(page.locator('#full-audit')).to_be_focused()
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
    skill = 'skills/designverify/SKILL.md'
    shows(page, '#agent-prompt', 'Audit this project with DesignVerify.', f'Follow {skill} in the DesignVerify checkout')
    assert (ROOT / skill).is_file()
    expect(page.locator('#agent-command')).to_have_text('uv run designverify audit page.html')
    shows(page, '#full-audit', 'covers every rule that applies to your design', 'You need Git, Google Chrome and uv',
          'root of your DesignVerify checkout', 'Replace page.html with the path to your HTML file')
    fits(page)


def contrast_review(page, product, *, interactive):
    prefix = '' if product == 'rail' else product + '-'
    lesson = prefix + 'color-contrast'
    expect(page).to_have_url(GUIDE + '#' + lesson)
    site_links(page, 'Rules', 'location')
    expect(page.locator(f'#{lesson} h2')).to_be_in_viewport()
    basis = page.locator('#basis-color-contrast')
    # The page holds each rule once. Without a script, its other examples link to it.
    link = page.locator(f'#{lesson} .basis-link')
    if link.count():
        link.press('Enter')
    expect(basis.locator('.verification')).to_be_visible()
    summary = basis.locator('summary')
    expect(summary).to_have_text('Fix, reasons and sources')
    summary.press('Enter')
    citation = basis.locator('a[href="references.html#evidence-wcag-1.4.3"]')
    citation.press('Enter')
    expect(page).to_have_url((ROOT / 'views/references.html').as_uri() + '#evidence-wcag-1.4.3')
    expect(page.locator('[id="evidence-wcag-1.4.3"]')).to_be_in_viewport()
    page.go_back()
    if interactive:
        expect(citation).to_be_focused()
    else:
        expect(summary).to_be_visible()
    expect(page).to_have_url(GUIDE + '#' + lesson)

    screen, journey = prefix + 'screen-economy', prefix + 'journey'
    for source, target in [(lesson, screen), (screen, journey)]:
        enter(page, f'#{source} a[href="#{target}"]')
        expect(page).to_have_url(GUIDE + '#' + target)
        heading = page.locator('.subject h1' if interactive else f'#{target} h2')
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


def forget(page):
    """The practice pages remember this tab's step. Drop what an earlier check left."""
    page.evaluate('sessionStorage.clear()')


def chart_review(page, *, interactive):
    if interactive:
        forget(page)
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
        page.get_by_role('link', name='Back to journey', exact=True).press('Enter')
    else:
        shows(page, '.work', 'Nothing saved', 'D-2071 stays unchanged')
        enter(page, '[data-return]')
    expect(page).to_have_url(GUIDE + '#ehr-journey')
    expect(page.locator('.subject h1' if interactive else '#ehr-journey h2')).to_be_in_viewport()
    if interactive:
        enter(page, '#example-link')
        expect(page.locator('.lesson:visible')).to_have_attribute('data-domain', 'ehr')
        expect(page.locator('.steps')).to_have_accessible_name('Browse examples in Medical EHR')


def ticket_review(page):
    forget(page)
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
    open_cases(page)


def press_twice(page, selector, under):
    """A double press where the control `under` lies in the same place once the first press is handled. Only that one counts."""
    # Put it there. By itself, that depends on the width and the font.
    style = page.add_style_tag(content=under + ' { position: fixed; inset: 0; z-index: 9; width: 100%; height: 100% }')
    button = page.locator(selector)
    button.scroll_into_view_if_needed()
    box = button.bounding_box()
    spot = [box['x'] + box['width'] / 2, box['y'] + box['height'] / 2]
    page.mouse.dblclick(*spot)
    assert page.evaluate("([spot, under]) => !!document.elementFromPoint(...spot).closest(under)", [spot, under]), (selector, under)
    style.evaluate('el => el.remove()')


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
        shows(page, '#status', 'date of birth', 'MRN', 'Nothing saved')
        expect(page.locator('#save-note')).to_be_hidden()
        expect(page.locator('#receipt')).to_be_hidden()
        activate('#choose-chart')
        fits(page)
        activate(*choice)

    shows(page, '#open-chart', *requested)
    activate('#check-chart')
    shows(page, '#open-chart', *requested)
    shows(page, '#review', 'D-1042', 'voicemail reminder', '15 June at 16:20', '16 June at 10:30')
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
    page.reload()
    shows(page, '#receipt', 'D-1042', 'voicemail reminder', '16 June at 10:30', '15 June at 16:24')
    expect(page.locator('#save-note')).to_be_hidden()
    shows(page, '#undo-save', *requested)
    fits(page)
    page.locator('#undo-save').press('Enter')
    shows(page, '#status', 'Save undone', 'D-1042 has no note')
    shows(page, '#save-note', *requested)
    expect(page.locator('#receipt')).to_be_hidden()
    activate('#cancel-note', '#save-note')
    activate('#undo-save', '#restart')
    shows(page, '#open-chart', *other)
    expect(page.locator('#receipt')).to_be_hidden()
    activate('#check-chart')
    shows(page, '#status', 'Nothing saved')
    press_twice(page, '#choose-chart', '#chart-wrong')
    expect(page.locator('#stage')).to_have_text('Choose a chart')


def rail(page):
    def check(problem, focused):
        enter(page, '#check-seats')
        shows(page, '#problem', *problem)
        expect(page.locator('#pay')).to_be_hidden()
        expect(page.locator(focused)).to_be_focused()
        expect(page.locator(focused)).to_have_accessible_description(page.locator('#problem').inner_text())

    def lost_seat():
        expect(page.locator('#seat-9C')).to_be_disabled()
        expect(page.locator('#seat-9C')).to_have_accessible_name('9C, aisle, taken')
        expect(page.locator('#conflict-hint')).to_be_hidden()

    for seat in ('8A', '8B'):
        expect(page.locator('#seat-' + seat)).to_have_attribute('aria-pressed', 'true')
    shows(page, '#updated', 'before the connection dropped')
    enter(page, '#reconnect')
    shows(page, '#updated', re.compile(r'updated at \d\d:\d\d'), 'can go at any moment', 'No seat is held')
    enter(page, '#check-seats')
    shows(page, '#pair', '8A', '8B')
    shows(page, '#status', 'free at', 'Not held until you pay')
    enter(page, '#edit')
    shows(page, '#selection', '8A, 8B')
    expect(page.locator('#pay')).to_be_hidden()

    # Both seats of a pair can be checked. One is gone, and the other is kept, also after a reload.
    shows(page, '#conflict-hint', '9B', '9C')
    enter(page, '#seat-8A', '#seat-8B', '#seat-9B', '#seat-9C')
    check(('9C is taken', '9B', 'Choose 9A'), '#seat-9A')
    lost_seat()
    fits(page)
    page.reload()
    lost_seat()
    shows(page, '#selection', '9B')
    enter(page, '#seat-9A', '#check-seats')
    shows(page, '#pay', '¥6,200', 'Car 4 · 9A, 9B', 'No refunds')
    enter(page, '#edit')
    lost_seat()
    enter(page, '#check-seats')
    shows(page, '.work', '¥3,100', '¥6,200', re.compile('refund', re.I))
    press_twice(page, '#pay', '#restart')
    for _ in range(2):  # A paid booking must survive a reload, or someone pays again.
        shows(page, '#stage', '#41')
        shows(page, '#status', '1 practice booking', re.compile(r'paid on \d+ \w+ at \d\d:\d\d'))
        shows(page, '#total', 'Paid ¥6,200')
        shows(page, '#confirmation', 'Booking confirmed', 'Open both tickets')
        expect(page.locator('#first-seat')).to_be_hidden()
        expect(page.locator('#second-seat')).to_be_hidden()
        page.reload()
    enter(page, '#tickets')
    for _ in range(2):  # Open tickets stay open.
        shows(page, '#first-seat', 'Car 4', '9A')
        shows(page, '#second-seat', 'Car 4', '9B')
        shows(page, '#issued', 'You paid for seat 9A', 'You paid for seat 9B')
        fits(page)
        page.reload()
    enter(page, '#restart')
    page.reload()
    shows(page, '#selection', '8A, 8B')
    enter(page, '#reconnect')

    # A lone seat that is gone says so at once.
    enter(page, '#seat-8A', '#seat-8B')
    check(('No seats selected',), '#seat-7A')
    enter(page, '#seat-9C')
    check(('9C is taken', 'Choose two seats'), '#seat-9B')
    lost_seat()
    # Holding Enter presses once, also when the focus moves to a seat.
    page.locator('#check-seats').focus()
    for _ in range(3):
        page.keyboard.down('Enter')
    page.keyboard.up('Enter')
    shows(page, '#problem', 'No seats selected')
    expect(page.locator('#seat-7A')).to_be_focused()
    expect(page.locator('#seat-7A')).to_have_attribute('aria-pressed', 'false')
    expect(page.locator('#seat-9B')).to_have_attribute('aria-pressed', 'false')

    # The second tap lands on Check seats again and must not replace the news.
    forget(page)
    page.reload()
    enter(page, '#reconnect', '#seat-8A', '#seat-8B', '#seat-9B', '#seat-9C')
    press_twice(page, '#check-seats', '#check-seats')
    shows(page, '#problem', '9C is taken')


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
        # A payment that hangs makes people reload. The first charge and its store must still be there.
        page.reload()
        shows(page, '#stage', 'Payment pending')
        shows(page, '.status', re.compile(r'no reply since \d\d:\d\d on \d', re.I), '$48')
        shows(page, '#store', store)
        expect(page.locator('#pay')).to_be_hidden()
        expect(page.locator('#orders')).to_be_hidden()
        page.locator('#stage').focus()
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
        shows(page, '#outcome', 'Order 482 removed')
        enter(page, '#undo-restart')
        shows(page, '#stage', '482')
        shows(page, '#store', store)
        enter(page, '#restart')
    enter(page, '#change-store', '#use-east', '#cancel')
    shows(page, '.status', 'No order', 'No payment')
    expect(page.locator('#orders')).to_be_hidden()
    enter(page, '#reopen')
    shows(page, '#store', 'East Market')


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
    # The page scrolls to the message. The button that follows it must be in view too.
    expect(page.locator('#reload-hall')).to_be_in_viewport(ratio=1)
    # A second Enter must not skip the failure, and a reload must not lose the finished file.
    page.keyboard.press('Enter')
    page.reload()
    shows(page, '.status', '1 of 2', 'Full mix failed')
    shows(page, '#fault', 'The Hall reverb', re.compile(r'at \d\d:\d\d on \d'))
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
    enter(page, '#restart', '#undo-restart')
    expect(downloads).to_have_count(2)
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
    # On wide screens, the exercise heading and prompt stay top-aligned without shifting the toolbar.
    orig_vp = page.viewport_size
    page.set_viewport_size({'width': 1366, 'height': 768})
    page.evaluate('() => window.scrollTo(0, 0)')
    expect(page.locator('.exercise #practice-progress')).to_be_visible()
    def _exercise_tops():
        return page.evaluate("""() => {
            const h1 = document.querySelector('.exercise h1').getBoundingClientRect();
            const p = document.querySelector('#practice-progress').getBoundingClientRect();
            const tb = document.querySelector('#toolbar').getBoundingClientRect();
            return {h1: h1.top, p: p.top, tb: tb.top};
        }""")
    tops_start = _exercise_tops()
    assert abs(tops_start['h1'] - tops_start['p']) <= 4, tops_start
    page.locator('#order-total button').click()
    page.locator('#ledger-returns button').click()
    tops_wrong = _exercise_tops()
    assert abs(tops_wrong['h1'] - tops_wrong['p']) <= 4, tops_wrong
    assert abs(tops_wrong['tb'] - tops_start['tb']) <= 1, (tops_start, tops_wrong)
    page.locator('#undo').click()
    page.set_viewport_size(orig_vp)
    total, sales, returns = 'Total in Orders', 'Sales / Amount in Ledger', 'Returns / Amount in Ledger'
    original = ['ID in Orders', 'Reference in Ledger']
    links = page.locator('#connections dd:visible')
    inputs = page.locator('#inputs .path:visible')
    enter(page, '#order-total button', '#ledger-returns button', '#reorder')
    expect(links).to_have_text(original + [total, returns])
    enter(page, '#undo')
    unfinished(page)
    enter(page, '#restart', '#order-total button', '#ledger-sales button', '#undo')
    unfinished(page)
    enter(page, '#order-total button', '#ledger-sales button', '#reorder')
    expect(inputs).to_have_text(['Reference', 'Sales / Amount', 'Returns / Amount'])
    expect(links).to_have_text(original + [total, sales])
    unfinished(page)
    enter(page, '#undo')
    expect(links).to_have_text(original)
    shows(page, '#practice-progress', 'Complete.', 'ID', 'Reference')
    # A key held too long must not press Restart before anyone has read this.
    expect(page.locator('#practice-progress')).to_be_focused()
    page.reload()
    shows(page, '#practice-progress', 'Complete.')
    fits(page)

    # Same-document exit with a draft must not leave hints or edits in the blind study.
    enter(page, '#restart', '#order-tax button', '#ledger-returns button', '#reorder', '#order-total button')
    page.goto(trial + '#practice-other')
    expect(page).not_to_have_title(re.compile('practice|swap|DesignVerify', re.I))
    expect(page.locator('a:visible, #reorder:visible, #practice-progress:visible, #restart:visible')).to_have_count(0)
    expect(page.locator('#cancel')).to_be_hidden()
    expect(inputs).to_have_text(['Reference', 'Returns / Amount', 'Sales / Amount'])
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
    expect(lesson.locator('.verification')).to_be_visible()
    lesson.get_by_text('Fix, reasons and sources', exact=True).press('Enter')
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
    follow(page, 'Audit', AUDIT, 'Audit', 'page')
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
    follow(page, 'WCAG 2.2 SC 1.4.3 (AA)', (ROOT / 'views/references.html').as_uri() + '#evidence-wcag-1.4.3', 'Reference', 'location', within=lesson)
    shows(page, '.reference:has(:target)', 'Limits:')


def story_existing_page(page):
    """S3: check a page that exists, by its HTML or its address, learn why a finding matters, then see how to audit all of it."""
    title = 'Keep text readable against its background'
    page.goto(HOME)
    follow(page, 'Audit a design', AUDIT, 'Audit', 'page', within=page.locator('.manifesto'))
    audited(page)
    follow(page, title, GUIDE + '#ehr-color-contrast', 'Rules', 'location')
    lesson_shown(page, title)
    page.go_back()
    audit_result(page, back=title)
    follow(page, 'Run the full audit', AUDIT + '#full-audit', 'Audit', 'page')
    expect(page.get_by_role('heading', name='Run the full audit on your computer', exact=True)).to_be_in_viewport()

    # A public page needs only its address. The lesson and the way back don't cost another audit.
    public, asked = answering(page.context.browser, viewport=page.viewport_size)
    public.goto(HOME)
    follow(public, 'Audit a design', AUDIT, 'Audit', 'page', within=public.locator('.manifesto'))
    public.get_by_role('textbox', name='Web address', exact=True).fill(FAULTY)
    shows(public, '#address-note', FAULTY + ' goes to an outside service')
    assert not asked, asked
    public.get_by_role('button', name='Check this address', exact=True).press('Enter')
    rows = audit_result(public)
    assert '“Free Penguins”' in found(rows, 'Failed', '3.88:1')['where'], rows
    shows(public, '#measured', 'Lighthouse', FAULTY)
    shows(public, '#unmeasured', 'Not a pass')
    follow(public, title, GUIDE + '#ehr-color-contrast', 'Rules', 'location')
    lesson_shown(public, title)
    public.go_back()
    assert audit_result(public, back=title) == rows
    assert len(asked) == 1, asked
    public.close()


def story_practice(page):
    """S5: follow a worked case, practise it, and come back."""
    page.goto(HOME)
    follow(page, 'Cases', CASES, 'Cases', 'page')
    follow(page, 'All 3 steps: Find the right chart', GUIDE + '#ehr-journey', 'Cases', 'location')
    follow(page, 'Chart review: match D-1042 and save one note in the Medical EHR simulation',
           f'{DEMOS}/ehr.html?from=ehr-journey', 'Cases', 'location')
    enter(page, '#check-chart', '#choose-chart', '#chart-match', '#check-chart', '#save-note')
    shows(page, '#status', 'Saved to D-1042 only')
    follow(page, 'Back to journey', GUIDE + '#ehr-journey', 'Cases', 'location')
    follow(page, 'Cases', CASES, 'Cases', 'page')


def story_shared_link(page):
    """S7: open a colleague's link cold. See what it is, then reach the rule, Home and the repository."""
    title = 'Make controls big enough to tap or click'
    page.goto('about:blank')
    page.goto(GUIDE + '#shop-state-target-size--mixed-input')
    site_links(page, 'Rules', 'location')
    expect(lesson_shown(page, title).locator('.kicker .product')).to_have_text('Online shop')
    follow(page, 'Rules by symptom', RULES + '#rule-state-target-size', 'Rules', 'page')
    expect(page.locator('#rule-state-target-size')).to_be_in_viewport()
    follow(page, 'DesignVerify', HOME, 'DesignVerify', 'page')
    expect(page.locator('.manifesto')).to_be_in_viewport()
    shows(page, '.manifesto', 'AUDIT A DESIGN')


def dogfood_self_intents():
    """Verify graph/self_intents.yaml journeys resolve against all 8 public DesignVerify pages."""
    import asyncio
    from playwright.async_api import async_playwright
    import chrome
    import self_verify
    import ui_extract
    import ui_model

    async def _extract_all():
        playwright = browser = None
        snapshots = []
        try:
            playwright = await async_playwright().start()
            browser = await chrome.launch(playwright, offline=True)
            for state_id, rel in self_verify.SELF_PAGES:
                snaps, _ = await ui_extract._extract_async(str(ROOT / rel), root=str(ROOT), browser=browser)
                snap = snaps[0]
                snap['state_id'] = state_id
                snapshots.append(snap)
        finally:
            await chrome.close_async(browser, playwright)
        return snapshots

    intents = ui_model.load_json_or_yaml(ROOT / 'graph' / 'self_intents.yaml')
    with chrome.wait_for_turn():
        snapshots = asyncio.run(_extract_all())
    report = ui_model.audit_ui_model(snapshots, intents=intents)
    assert report['ontology_validation']['ok'], report['ontology_validation']['errors']
    unresolved = [f for f in report['findings'] if f['audit'] == 'unresolved-touchpoint']
    assert not unresolved, f'Unresolved self_intents touchpoints: {unresolved}'
    fails = [f for f in report['findings'] if f['status'] == 'FAIL']
    assert not fails, f'Unexpected UI logic-tree FAILs on DesignVerify pages: {fails}'


def main():
    with sync_playwright() as playwright:
        # No test may reach Microlink, whatever it forgets to answer.
        browser = playwright.chromium.launch(channel='chrome', headless=True, args=[
            '--host-resolver-rules=MAP microlink.io ~NOTFOUND, MAP *.microlink.io ~NOTFOUND, MAP pagespeedonline.googleapis.com ~NOTFOUND'])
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

        def visitor():
            page = browser.new_page(offline=True, reduced_motion='reduce')
            page.set_default_timeout(3000)
            # The reader is large and loads slowly without a GPU. Actions stay at 3 s.
            page.set_default_navigation_timeout(30000)
            page.on('pageerror', lambda error: errors.append(error))
            page.on('request', lambda r: errors.append(r.url) if not r.url.startswith(('file:', 'blob:', 'data:')) else None)
            return page

        page = visitor()
        introduction(page, interactive=True)
        full_screens(page)
        for visit in (design_system, story_symptom, story_trust, story_existing_page, story_practice, story_shared_link):
            newcomer = visitor()  # The practice pages remember a tab's step.
            visit(newcomer)
            newcomer.close()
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
            forget(page)
            open_task(page, product)
            page.set_viewport_size(desktop)
            fits(page)
            page.set_viewport_size(PHONE)
            fits(page)
            run(page)
            open_cases(page)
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
    dogfood_self_intents()


if __name__ == '__main__':
    main()
