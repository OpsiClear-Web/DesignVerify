# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright==1.56.0", "pyyaml>=6"]
# ///
"""Run uv run tools/smoke.py after building the visual guide."""
from pathlib import Path
import re

from playwright.sync_api import expect, sync_playwright

from policy import LIMITS, contrast

ROOT = Path(__file__).resolve().parents[1]
GUIDE = (ROOT / "views/examples.html").as_uri()
RULES = (ROOT / "views/rules.html").as_uri()
TRIAL = (ROOT / "examples/trial-x.html").as_uri()
REVIEW = (ROOT / "examples/review.html").as_uri()
DOMAINS = {"ehr": "Medical EHR", "rail": "Rail", "shop": "Online shop", "studio": "Audio studio"}
COMPACT_TOOLBAR = "ehr-shape-icons--compact-toolbar"
# Former cross-product bookmarks and the articles they used to point to.
BOOKMARKS = (("shop", "shop-type-scale-step"), ("rail", "type-scale-step"),
             ("rail", "type-case"), ("studio", "studio-type-case"))


def _primary_anchor(domain, rule):
    return rule if domain == "rail" else f"{domain}-{rule}"


def switch_domain(page, domain):
    page.locator(f'.domains a[data-domain="{domain}"]').click()


def section_ids(page, selector):
    return page.locator(selector).evaluate_all("sections => sections.map(section => section.id)")


def site_links(page, current, kind="page"):
    expect(page.get_by_role("link", name="DesignVerify", exact=True)).to_have_attribute("href", "../index.html")
    nav = page.get_by_role("navigation", name="Main", exact=True)
    expect(nav.get_by_role("link")).to_have_text(["Rules", "Examples", "Screens", "Journeys", "Demos"])
    active = nav.locator("[aria-current]")
    expect(active).to_have_text(current)
    expect(active).to_have_attribute("aria-current", kind)
    assert nav.locator("a").evaluate_all("links => links.map(a => a.getAttribute('href'))") == [
        "rules.html", "examples.html", "screens.html", "journeys.html", "../demos.html"]
    return nav


def controls_fit(page, selector):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), page.url
    issues = page.locator(selector).evaluate_all("""(items, size) => items.flatMap(item => {
        const box = item.getBoundingClientRect();
        if (box.width && (box.left < -.5 || box.right > innerWidth + .5 || Math.min(box.width, box.height) < size))
            return [item.outerHTML.slice(0, 120)];
        return [];
    })""", LIMITS["touch_px"])
    assert not issues, (page.url, issues)


def _reader_controls_fit(page, *others, allow_wrap=False):
    page.evaluate("document.fonts.ready")
    controls_fit(page, ", ".join((".masthead button", *others)))
    # Targets can meet the size and viewport checks while covering each other or the count.
    issue = page.locator(".masthead :is(button, #position):visible").evaluate_all("""(items, allowWrap) => {
        const boxes = items.map(item => item.getBoundingClientRect());
        if (!allowWrap && Math.max(...boxes.map(b => b.top)) >= Math.min(...boxes.map(b => b.bottom)))
            return 'Masthead wrapped';
        for (const [i, a] of boxes.entries()) {
            for (let j = 0; j < i; j++) {
                const b = boxes[j];
                if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom)
                    return [items[i].id, items[j].id];
            }
        }
    }""", allow_wrap)
    assert not issue, (page.url, page.viewport_size, issue)


def _target_lemma(model):
    for label in ("Model conclusion:", "Assumptions:", "Computed by Python:", "Still to observe:"):
        expect(model).to_contain_text(label, use_inner_text=True)
    conflict = model.locator('.theorem:has(> a[href="#lean-target_row_conflict"])')
    root = conflict.get_by_role("link", name="target_row_conflict", exact=True)
    expect(root).to_be_visible()
    expect(model.locator('.theorem > a[href="#lean-feasible_size_conflict"]')).to_have_count(0)
    if "Lean not checked in this build." in model.inner_text():
        expect(model).not_to_contain_text("Proved in Lean")
        expect(model.locator(".support")).to_have_count(0)
        return root
    expect(conflict).to_contain_text("Supporting lemmas:")
    support = conflict.locator(".support").get_by_role("link", name="feasible_size_conflict", exact=True)
    expect(support).to_be_visible()
    expect(support).to_have_attribute("href", "#lean-feasible_size_conflict")
    return support


def rules_page(page):
    # Compare every row with the published reader. Runs with and without scripting.
    viewport = page.viewport_size
    page.set_viewport_size({"width": 320, "height": 720})
    page.goto(GUIDE)
    lessons = page.locator(".lesson").evaluate_all("""lessons => lessons.map(l =>
        [l.id, l.dataset.rule, l.querySelector(':scope > h2 + .rule-title').textContent,
         l.querySelector('.basis-meta').textContent])""")
    examples = {anchor: case for anchor, *case in lessons}
    site_links(page, "Examples").get_by_role("link", name="Rules", exact=True).press("Enter")
    expect(page).to_have_url(RULES)
    expect(page.get_by_role("heading", level=1)).to_have_text("What are you trying to get right?")
    site_links(page, "Rules")
    goals, opened = page.locator("details.goal"), page.locator("details[open]")
    expect(page.locator("details")).to_have_count(goals.count())
    expect(opened).to_have_count(0)
    expect(page.locator(".goals a:visible")).to_have_count(0)
    controls_fit(page, ".site-header a, main :is(a, summary):visible")

    rows = page.locator(".goal li").evaluate_all("""rows => rows.map(row => [row.id,
        row.querySelector('a').getAttribute('href'), row.querySelector('a').textContent,
        row.querySelector('.row-meta').textContent])""")
    for row, href, title, meta in rows:
        rid = row.removeprefix("rule-")
        assert href == f"examples.html#ehr-{rid}", (row, href)
        rule, name, basis = examples[href.partition("#")[2]]
        assert (rule, name) == (rid, title), (row, rule, name, title)
        level, scope = basis.split(" · ")[:2]
        expected = {"must": "Required", "should": "Recommended"}[level.lower()]
        assert meta == (expected if scope == "Universal" else f"{expected} · {scope}"), (row, meta, basis)
    rules = {rule for rule, *_ in examples.values()}
    assert len(rows) == len(rules) and {row for row, *_ in rows} == {"rule-" + rid for rid in rules}
    assert len({title for _, _, title, _ in rows}) == len(rows)
    # No other destination, identifier or proof competes with the rule names.
    assert page.locator("main a").evaluate_all("links => links.map(a => a.getAttribute('href'))") == [
        "examples.html?find=rules", *(href for _, href, *_ in rows), "examples.html"]
    text = page.locator("main").text_content()
    leaked = [phrase for phrase in (*rules, "Model and limits", "How to verify") if phrase in text]
    assert not leaked, leaked

    goals.evaluate_all("goals => goals.forEach(goal => goal.open = true)")
    expect(page.locator(".goals a:visible")).to_have_count(len(rows))
    controls_fit(page, ".site-header a, main :is(a, summary):visible")
    page.reload()

    goal = goals.first
    goal.locator("summary").press("Enter")
    expect(opened).to_have_count(1)
    page.keyboard.press("Tab")
    link = goal.get_by_role("link").first
    expect(link).to_be_focused()
    expect(link).to_be_in_viewport()
    fragment = link.get_attribute("href").removeprefix("examples.html")
    page.keyboard.press("Enter")
    expect(page).to_have_url(GUIDE + fragment)
    expect(page.locator(fragment + " h2")).to_be_in_viewport()

    for fragment in ("#goal-deliberate-commit", "#goal-visible-contrast", "#rule-state-click-not-hover",
                     "#rule-color-contrast", "#" + rows[-1][0]):
        page.goto("about:blank")
        page.goto(RULES + fragment)
        expect(opened).to_have_count(1)
        expect(opened.locator(fragment)).to_be_in_viewport()
        expect(opened.locator(fragment).get_by_role("link").first).to_be_in_viewport()
    page.goto("about:blank")
    page.goto(RULES + "#priority-access")
    expect(page.locator("#priority-access h2")).to_be_in_viewport()
    expect(opened).to_have_count(0)
    page.set_viewport_size(viewport)


def directories(page):
    # No script: visit each real directory, compare all its destinations with
    # the published reader, then follow a deep link back to a worked example.
    viewport = page.viewport_size
    page.set_viewport_size({"width": 320, "height": 720})
    page.goto(GUIDE)
    for label, title, kind, example in (
        ("Screens", "Whole screens", "screen", "shop-screen-variation"),
        ("Journeys", "Journeys", "journey", "studio-journey-handoff"),
    ):
        targets = section_ids(page, "." + kind)
        site_links(page, "Examples").get_by_role("link", name=label).press("Enter")
        expect(page).to_have_url((ROOT / f"views/{label.lower()}.html").as_uri())
        expect(page.get_by_role("heading", level=1)).to_have_text(title)
        site_links(page, label)
        links = page.locator('main a[href^="examples.html#"]')
        destinations = links.evaluate_all("links => links.map(a => a.hash.slice(1))")
        assert destinations == targets and destinations[0].startswith("ehr-"), label
        controls_fit(page, ".site-header a, main :is(a, summary):visible")
        jump = page.locator("main .contents a").first
        fragment = jump.get_attribute("href")
        jump.press("Enter")
        expect(page.locator(fragment)).to_be_focused()
        expect(page.locator(fragment + " h2").first).to_be_in_viewport()
        page.keyboard.press("Tab")
        back = page.locator(fragment + ' a[href="#' + jump.get_attribute("id") + '"]')
        expect(back).to_be_focused()
        page.keyboard.press("Enter")
        expect(jump).to_be_focused()
        page.locator(f'main a[href="examples.html#{example}"]').press("Enter")
        expect(page).to_have_url(GUIDE + "#" + example)
        expect(page.locator(f"#{example} h2")).to_be_in_viewport()
    page.set_viewport_size(viewport)


def _reader_position(page, level, domain, number, total):
    group = "across all products" if level == "journey" else f"in {DOMAINS[domain]}"
    expect(page.locator(".steps")).to_have_accessible_name(f"Browse {level}s {group}")
    count = f"{number} of {total}"
    position = page.locator("#position")
    expect(position).to_be_visible()
    expect(position).to_have_text(count, use_inner_text=True)
    for direction in ("Previous", "Next"):
        button = page.locator("#" + direction.lower())
        expect(button).to_have_accessible_name(f"{direction} {level}")
        expect(button).to_have_attribute("aria-describedby", "position")
        expect(button).to_have_accessible_description(count)


def at_example(page, orders, domain, anchor):
    lesson = page.locator(".lesson:visible")
    expect(lesson).to_have_id(anchor)
    expect(lesson).to_have_attribute("data-domain", domain)
    expect(lesson.locator(".kicker .product")).to_have_text(DOMAINS[domain])
    expect(page.locator("#missing")).to_be_hidden()
    expect(page.locator('.domains [aria-current="true"]:not([href]):not([aria-haspopup])')).to_have_attribute(
        "data-domain", domain)
    ids = orders[domain]
    _reader_position(page, "example", domain, ids.index(anchor) + 1, len(ids))
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (anchor, page.viewport_size)


def reading_order(page):
    # The demo smoke script imports our navigation helpers without the catalogue dependencies.
    from build import GRAPH, adopted, load

    viewport = page.viewport_size
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(GUIDE)
    # Buffered entries include the first paint during parsing. Check for the
    # reader or article moving, not a load-time threshold or a field CLS score.
    jumps = page.evaluate("""async () => {
        const entries = [];
        const observer = new PerformanceObserver(list => entries.push(...list.getEntries()));
        observer.observe({type: 'layout-shift', buffered: true});
        await document.fonts.ready;
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
        entries.push(...observer.takeRecords());
        observer.disconnect();
        return entries.filter(e => !e.hadRecentInput).flatMap(e => e.sources)
            .filter(s => s.node?.matches?.('.frame.guide, #content, .lesson') &&
                s.previousRect.width && s.currentRect.width &&
                Math.abs(s.previousRect.y - s.currentRect.y) > 1)
            .map(s => [s.node.id || s.node.className, s.previousRect.y, s.currentRect.y]);
    }""")
    assert not jumps, jumps
    page.set_viewport_size(viewport)
    site_links(page, "Examples")
    expect(page.get_by_role("heading", level=1)).to_have_accessible_name("Example reader")
    _reader_controls_fit(page, ".site-header a", ".context-bar a[href]", ".applications a")
    # Check the index and each product against the source, not against one another.
    live = {rule["id"] for rule in load(GRAPH / "rules.yaml") if adopted(rule)}
    rules = page.locator("#rule-list code").all_text_contents()
    groups = {rid: [] for rid in rules}
    assert len(groups) == len(rules) and groups.keys() == live, groups.keys() ^ live
    primaries = {domain: set() for domain in DOMAINS}
    lessons = page.locator(".lesson").evaluate_all("""lessons => lessons.map(l =>
        [l.dataset.rule, l.id, l.dataset.domain, l.dataset.element, l.hasAttribute('data-variant')])""")
    for rid, anchor, domain, element, variant in lessons:
        groups[rid].append((domain, anchor, element))
        if not variant:
            assert anchor == _primary_anchor(domain, rid), (domain, rid, anchor)
            primaries[domain].add(rid)
    for domain, ids in primaries.items():
        assert ids == live, (domain, live - ids, ids - live)
    anchors = {anchor for _, anchor, *_ in lessons}
    assert len(anchors) == len(lessons) and anchors.isdisjoint(section_ids(page, ".example-origin"))

    # The index orders the rules; the document orders each rule's variants.
    orders = {domain: [] for domain in DOMAINS}
    chapters = {}
    for group in groups.values():
        for domain, anchor, element in group:
            orders[domain].append(anchor)
            chapters.setdefault((domain, element), anchor)

    expect(page).to_have_url(GUIDE)
    expect(page.locator(".lesson:visible")).to_have_id("ehr-type-qualified-names")
    expect(page.locator(".domains a")).to_have_text(list(DOMAINS.values()))
    page.locator(".skip").press("Enter")
    expect(page.locator("#ehr-type-qualified-names h2")).to_be_focused()
    previous, next_button = page.locator("#previous"), page.locator("#next")
    for domain, ids in orders.items():
        if domain != "ehr":
            page.goto(GUIDE + "#" + ids[0])
        at_example(page, orders, domain, ids[0])
        expect(previous).to_be_disabled()
        next_button.press("Enter")
        at_example(page, orders, domain, ids[1])
        expect(page).to_have_url(GUIDE + "#" + ids[1])
        expect(page.locator(".lesson:visible h2")).to_be_focused()
        previous.press("Space")
        at_example(page, orders, domain, ids[0])
        expect(page.locator(".lesson:visible h2")).to_be_focused()
        page.goto(GUIDE + "#" + ids[-1])
        at_example(page, orders, domain, ids[-1])
        expect(next_button).to_be_disabled()
        previous.press("Enter")
        at_example(page, orders, domain, ids[-2])

    for domain, element in (("rail", "type"), ("ehr", "type"), ("shop", "state")):
        page.goto(GUIDE + "#" + _primary_anchor(domain, element))
        at_example(page, orders, domain, chapters[domain, element])
        expect(page).to_have_title(re.compile(f"{element.title()} / {DOMAINS[domain]}"))
    for fragment in ("#no-such-example", "#%zz"):
        page.goto(GUIDE + fragment)
        expect(page.locator("#missing")).to_be_visible()
        expect(page.locator(".lesson:visible")).to_have_id(orders["ehr"][0])
    return orders


def complete_index(page, domain):
    cases = page.locator(f'.lesson[data-domain="{domain}"]:not([data-variant])')
    expected = dict(cases.evaluate_all("""cases =>
        cases.map(c => [c.dataset.rule, [c.querySelector('.rule-title').textContent, c.querySelector('h2').textContent]])"""))
    rows = page.locator("#rule-list li:visible").evaluate_all("""rows => rows.map(row => {
        const link = row.querySelector('a');
        return [row.querySelector('code').textContent, link.hash.slice(1), link.innerText,
                [row.querySelector('p').textContent, link.querySelector('span').textContent]];
    })""")
    assert len(rows) == len(expected) and {rid for rid, *_ in rows} == expected.keys(), domain
    for rid, anchor, label, titles in rows:
        assert (anchor, titles) == (_primary_anchor(domain, rid), expected[rid]), (domain, rid, anchor, titles)
        assert DOMAINS[domain] in label, (domain, rid, label)
    expect(page.locator("#rule-list a:visible")).to_have_count(len(expected))
    expect(page.locator("#rule-list small:visible")).to_have_count(0)
    expect(page.locator("#count")).to_have_text("All rules")


def name_basis(lesson):
    expect(lesson.locator(".rule-statement")).to_have_text(
        "Show the local name in primary ink and the namespace or path in secondary ink below or after it.")
    expect(lesson.locator(".basis-meta")).to_contain_text(re.compile("should.*Universal", re.I))
    detail = lesson.locator(".basis")
    summary = detail.locator("summary")
    expect(summary).to_have_text("How to verify")
    model = detail.locator(".model")
    expect(model).to_be_hidden()
    summary.press("Space")
    expect(model).to_be_visible()
    for phrase in ("If the projection passes, reported local-name and qualifier ink assignments match the expected set.",
                   "Stable name-part IDs", "Check rendered contrast"):
        expect(model).to_contain_text(phrase)
    proof = model.locator(".theorem > a", has_text="projection_exact")
    expect(proof).to_be_visible()
    expect(detail.locator(".source-kind")).to_contain_text("House rule")
    expect(detail.locator(".verification")).to_contain_text("Count qualified names")
    expect(detail.locator('.verification a[href="#check-review"]')).to_be_visible()
    expect(detail.get_by_text("One way to fix it:", exact=True)).to_be_visible()
    assert model.evaluate("node => node.scrollWidth <= node.clientWidth + 1")
    page = lesson.page
    proof.scroll_into_view_if_needed()
    proof.press("Enter")
    expect(page).to_have_url(GUIDE + "#lean-projection_exact")
    declaration = page.locator("#lean-projection_exact")
    expect(declaration).to_be_in_viewport()
    expect(declaration).to_have_attribute("data-location", re.compile(r"^DesignVerify\.lean:[1-9]\d*$"))
    expect(declaration).to_contain_text("theorem projection_exact")
    expect(page.locator(".lean pre")).to_contain_text("projectionOK source hidden visible = true")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.go_back()
    expect(proof).to_be_visible()
    if detail.locator(".rule").is_visible():
        expect(proof).to_be_focused()
        assert proof.evaluate("el => el.getBoundingClientRect().top > document.querySelector('.masthead').getBoundingClientRect().bottom")
    else:
        expect(lesson.locator(".rule-id")).to_be_visible()
        expect(lesson.locator(".rule-id")).to_have_text("type-qualified-names")


def guide(page):
    page.goto(GUIDE + "#time-response-tiers")
    expect(page.locator("#time-response-tiers")).to_be_visible()
    expect(page.locator("dialog")).to_have_count(1)
    expect(page.locator("select:visible")).to_have_count(0)
    expect(page.locator(".domains")).to_be_visible()
    expect(page.locator("#screen-link")).to_be_visible()
    expect(page.locator("#journey-link")).to_be_visible()
    expect(page.locator("#next")).to_be_visible()
    page.locator(".skip").press("Enter")
    expect(page.locator("#time-response-tiers h2")).to_be_focused()
    expect(page).to_have_url(GUIDE + "#time-response-tiers")
    opener = page.locator("#open-index")
    index = page.locator("#rule-index")
    query = page.locator("#query")
    goal = page.locator("#goal")
    links = page.locator("#rule-list a:visible")
    expect(opener).to_have_accessible_name("Quick find")
    expect(opener).to_have_attribute("aria-haspopup", "dialog")
    opener.click()
    expect(index).to_have_accessible_name("Quick find")
    expect(query).to_have_accessible_name("Search rules and examples")
    expect(query).to_be_focused()
    expect(goal).to_be_visible()
    expect(page.locator("#principle")).to_be_visible()
    page.keyboard.press("Shift+Tab")
    expect(page.locator("#close-index")).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(links.last).to_be_focused()
    page.keyboard.press("Tab")
    expect(page.locator("#close-index")).to_be_focused()
    goal.focus()
    goal.select_option("stable-themes")
    expect(goal).to_be_focused()
    expect(index).to_be_visible()
    expect(page).to_have_url(GUIDE + "#time-response-tiers")
    colors = page.locator('#rule-list a[href="#color-tokens"]')
    states = page.locator('#rule-list a[href="#state-component-states"]')
    expect(colors).to_be_visible()
    expect(states).to_be_visible()
    expect(page.locator('#rule-list code:text-is("time-response-tiers")')).to_be_hidden()
    query.fill("state-target-size")
    expect(query).to_be_focused()
    expect(links).to_have_count(0)
    page.reload()
    expect(index).to_be_visible()
    expect(goal).to_have_value("stable-themes")
    expect(query).to_have_value("")
    expect(colors).to_be_visible()
    expect(states).to_be_visible()
    query.fill("color-tokens")
    expect(states).to_be_hidden()
    colors.click()
    expect(page.locator("#color-tokens h2")).to_be_focused()
    page.reload()
    opener.click()
    expect(goal).to_have_value("stable-themes")
    expect(query).to_have_value("color-tokens")
    page.locator("#show-all").click()
    expect(goal).to_have_value("")
    expect(query).to_have_value("")
    query.fill("SHIN-OSAKA")
    expect(page.locator('#rule-list a[href="#state-search-semantics"]')).to_be_visible()
    query.fill("state")

    # Short screens scroll the dialog itself instead of its results region.
    scroll = ("document.querySelector('#rule-index').scrollTop + "
              "document.querySelector('#matches').scrollTop")

    def scroll_to(link):
        link.scroll_into_view_if_needed()
        offset = page.evaluate(scroll)
        assert offset > 100, "Expected a scrolled index"
        return offset

    def restored(offset):
        expect(index).to_be_visible()
        expect(query).to_have_value("state")
        page.wait_for_function(f"y => Math.abs({scroll} - y) <= 3", arg=offset)

    link = links.last
    heading = link.locator("span").inner_text()
    fragment = link.get_attribute("href")
    offset = scroll_to(link)
    link.click()
    expect(page).to_have_url(GUIDE + fragment)
    expect(page.locator(".lesson:visible h2")).to_have_text(heading)
    expect(page).to_have_title(re.compile(re.escape(heading) + r".*Example reader.*DesignVerify"))
    page.reload()
    expect(index).to_be_hidden()
    expect(page.locator(fragment + " h2")).to_be_visible()
    opener.click()
    restored(offset)
    page.keyboard.press("Escape")
    expect(opener).to_be_focused()

    rule = page.locator(".lesson:visible .rule")
    expect(rule).to_be_hidden()
    page.locator(".lesson:visible .basis summary").press("Enter")
    rule.click()
    expect(query).to_have_value(rule.get_attribute("data-rule"))
    expect(links).to_have_count(1)
    expect(links).to_have_attribute("href", fragment)
    page.locator("#close-index").click()
    expect(rule).to_be_focused()
    opener.click()
    restored(offset)
    page.set_viewport_size({"width": 360, "height": 440})
    offset = scroll_to(links.nth(links.count() // 2))
    page.reload()
    restored(offset)
    query.fill("no-such-station-xyz")
    expect(links).to_have_count(0)
    expect(page.locator("#empty")).to_be_visible()
    page.locator("#show-all").click()
    expect(query).to_have_value("")
    complete_index(page, "rail")
    page.set_viewport_size({"width": 360, "height": 200})
    goal.focus()
    goal.scroll_into_view_if_needed()
    goal.select_option("stable-themes")
    expect(goal).to_be_focused()
    expect(goal).to_be_in_viewport()
    page.keyboard.press("Escape")
    expect(index).to_be_hidden()
    expect(opener).to_be_focused()
    expect(page.locator("select:visible")).to_have_count(0)


def guide_entry(page, orders):
    page.set_viewport_size({"width": 320, "height": 720})
    anchor = "shop-state-duplicate-submission"
    url = GUIDE + "#" + anchor
    query = page.locator("#query")
    demo = page.locator(".lesson:visible .try-demo")

    # The directory is a page; only its explicit search link opens a dialog.
    page.goto(GUIDE + "#shop-state-target-size--mixed-input")
    _reader_controls_fit(page, ".site-header a", ".context-bar a[href]", ".lesson:visible :is(a, summary)")
    title = page.locator(".lesson:visible .rule-title").text_content()
    rule_link = page.get_by_role("link", name=re.compile("^Rules by goal"))
    expect(rule_link.locator("small")).to_have_text(title)
    rule_link.press("Enter")
    expect(page).to_have_url(RULES + "#rule-state-target-size")
    row = page.locator("#rule-state-target-size")
    expect(row).to_be_in_viewport()
    expect(row).to_be_focused()
    page.keyboard.press("Tab")
    expect(row.get_by_role("link")).to_be_focused()
    expect(row.get_by_role("link")).to_have_text(title)
    page.get_by_role("link", name="Search all rules", exact=True).press("Enter")
    expect(page).to_have_url(GUIDE)
    expect(query).to_be_focused()
    at_example(page, orders, "ehr", orders["ehr"][0])
    # These words are in the requirement, not the title shown in the row.
    query.fill("namespace secondary ink")
    found = page.locator("#rule-list li:visible").filter(has=page.locator('code:text-is("type-qualified-names")'))
    expect(found).to_be_visible()
    expect(found.locator("small")).to_be_hidden()
    expect(found.locator("p")).not_to_contain_text(re.compile("namespace|secondary|ink", re.I))
    query.fill("stockroom pick list")
    match = page.locator("#rule-list a:visible")
    expect(match).to_have_count(1)
    expect(match).to_have_attribute("href", "#shop-state-target-size--mixed-input")
    match.press("Enter")
    at_example(page, orders, "shop", "shop-state-target-size--mixed-input")
    lesson = page.locator(".lesson:visible")
    lesson.locator(".basis > summary").press("Enter")
    link = _target_lemma(lesson.locator(".model"))
    controls_fit(page, ".lesson:visible .model a:visible")
    fragment = link.get_attribute("href")
    link.click()
    expect(page).to_have_url(GUIDE + fragment)
    expect(page.locator(fragment)).to_be_in_viewport()
    expect(page.locator(fragment)).to_contain_text("theorem " + fragment.removeprefix("#lean-"))
    _reader_controls_fit(page)
    page.get_by_role("button", name="Back", exact=True).press("Enter")
    at_example(page, orders, "shop", "shop-state-target-size--mixed-input")
    expect(link).to_be_focused()
    expect(link).to_be_in_viewport()

    page.goto(url)
    at_example(page, orders, "shop", anchor)
    expect(demo).to_have_attribute("href", f"../examples/shop.html?from={anchor}")

    # An explicit search beats a closed, saved search without consuming unrelated parameters.
    opener = page.locator("#open-index")
    opener.click()
    query.fill("state-target-size")
    page.keyboard.press("Escape")
    page.evaluate("history.replaceState(history.state, '', '?source=demos&find=rules' + location.hash)")
    page.reload()
    expect(page).to_have_url(GUIDE + "?source=demos#" + anchor)
    expect(query).to_be_focused()
    expect(query).to_be_in_viewport()
    expect(query).to_have_value("")
    query.fill("StátE-dupl")
    expect(page.locator(f'#rule-list a[href="#{anchor}"]')).to_be_visible()
    page.keyboard.press("Escape")
    expect(opener).to_be_focused()
    page.reload()
    expect(page.locator("#rule-index")).to_be_hidden()
    at_example(page, orders, "shop", anchor)

    page.goto(GUIDE + "#state-consequences")
    expect(demo).to_have_attribute("href", "../examples/ehr.html?from=state-consequences")

    # A link from a lesson must open practice, not a blind trial.
    page.goto(GUIDE + "#shape-identity-stability")
    demo.press("Enter")
    expect(page).to_have_url(TRIAL + "?from=shape-identity-stability#practice")
    expect(page.locator("#practice-progress")).to_be_visible()


def contexts(page, orders):
    page.set_viewport_size({"width": 320, "height": 720})
    rule = "type-qualified-names"
    page.goto(GUIDE + "#" + rule)
    lesson = page.locator(".lesson:visible")
    at_example(page, orders, "rail", rule)

    def same_rule(domain):
        target = _primary_anchor(domain, rule)
        expect(page).to_have_url(GUIDE + "#" + target)
        expect(lesson).to_have_attribute("data-rule", rule)
        at_example(page, orders, domain, target)

    expect(lesson.locator(".other-products")).to_be_hidden()
    switch_domain(page, "ehr")
    same_rule("ehr")
    expect(page.locator('.domains a[data-domain="shop"]')).to_have_attribute("href", "#shop-" + rule)
    switch_domain(page, "shop")
    same_rule("shop")
    switch_domain(page, "studio")
    same_rule("studio")
    page.go_back()
    same_rule("shop")
    page.reload()
    same_rule("shop")
    page.locator("#next").press("Enter")
    at_example(page, orders, "shop", orders["shop"][1])
    page.go_back()
    same_rule("shop")
    page.go_forward()
    at_example(page, orders, "shop", orders["shop"][1])
    page.locator("#previous").press("Enter")
    same_rule("shop")

    query = page.locator("#query")
    goal = page.locator("#goal")
    links = page.locator("#rule-list a:visible")
    hint = page.locator("#rule-list li:visible small")
    # A shared query survives a switch. A product-specific term still finds the
    # original article, while a rule-only match follows the product now open.
    previous_term = previous_target = None
    for domain, term in (("shop", "Dune mug"), ("ehr", "Mira Bell"), ("rail", "Kyoto"), ("studio", "Nightfall")):
        if previous_term:
            switch_domain(page, domain)
            same_rule(domain)
        page.locator("#open-index").click()
        if previous_term:
            expect(query).to_have_value(previous_term)
            expect(goal).to_have_value("distinguish-names")
            expect(links).to_have_attribute("href", previous_target)
            page.locator("#show-all").click()
        complete_index(page, domain)
        goal.select_option("distinguish-names")
        target = "#" + _primary_anchor(domain, rule)
        query.fill(f"{rule} namespace hierarchy")
        expect(links).to_have_attribute("href", target)
        expect(hint).to_be_hidden()
        previous_term = f"{rule} {term}"
        previous_target = target
        query.fill(previous_term)
        expect(links).to_have_attribute("href", target)
        expect(hint).to_have_text("Match in example")
        heading = links.locator("span").inner_text()
        links.click()
        same_rule(domain)
        expect(lesson.locator("h2")).to_have_text(heading)

    name_basis(lesson)
    lesson.locator(".rule").click()
    expect(query).to_have_value(rule)
    expect(links).to_have_count(1)
    expect(links).to_have_attribute("href", "#studio-" + rule)
    links.click()
    same_rule("studio")


def variants(page, orders):
    # Enlarge text after the fragment has landed, not before the first layout.
    page.goto("about:blank")
    page.set_viewport_size({"width": 1280, "height": 830})
    page.goto(GUIDE + "#ehr-color-contrast")
    page.evaluate("document.fonts.ready")
    large = page.add_style_tag(content="html { font-size: 200% !important; }")
    links = page.locator("#ehr-color-contrast .variants a")
    assert links.evaluate_all("""async links => {
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
        const edge = document.querySelector('.masthead').getBoundingClientRect().bottom;
        return links.length && links.every(link => {
            const {top, bottom} = link.getBoundingClientRect();
            return top >= edge && bottom <= innerHeight;
        });
    }""")
    _reader_controls_fit(page, allow_wrap=True)
    page.locator("#ehr-color-contrast .basis summary").scroll_into_view_if_needed()
    expect(links.first).not_to_be_in_viewport()
    large.evaluate("style => style.remove()")
    expect(links.first).not_to_be_in_viewport()

    page.set_viewport_size({"width": 320, "height": 720})
    primary = "shop-state-target-size"
    mixed = primary + "--mixed-input"
    inline = primary + "--inline-link"
    page.goto(GUIDE + "#" + primary)
    at_example(page, orders, "shop", primary)
    query = page.locator("#query")
    rows = page.locator("#rule-list li:visible")
    goal, principle = page.locator("#goal"), page.locator("#principle")

    # The global index can find any single comparison, not a union of its siblings.
    page.locator("#open-index").click()
    goal.select_option("")
    principle.select_option("")
    for term in ("type-qualified-names Dune mug Nightfall", "state-target-size stockroom refund"):
        query.fill(term)
        expect(rows).to_have_count(0)
        expect(page.locator("#empty")).to_be_visible()
    for term, product, target in (("type-qualified-names Mira Bell", "ehr", "ehr-type-qualified-names"),
                                  ("shape-icons--compact-toolbar", "ehr", COMPACT_TOOLBAR),
                                  ("type-qualified-names Dune mug", "shop", "shop-type-qualified-names"),
                                  ("type-qualified-names Nightfall", "studio", "studio-type-qualified-names"),
                                  ("type-scale-step intermediate stop", "rail", "type-scale-step"),
                                  ("state-target-size refund", "shop", inline),
                                  ("state-target-size stockroom", "shop", mixed),
                                  (mixed, "shop", mixed)):
        query.fill(term)
        expect(rows).to_have_count(1)
        expect(rows.locator("a")).to_have_attribute("href", "#" + target)
        expect(rows.locator("a")).to_contain_text(DOMAINS[product])
    rows.locator("a").press("Enter")
    at_example(page, orders, "shop", mixed)
    page.locator("#previous").press("Space")
    at_example(page, orders, "shop", primary)
    page.get_by_role("button", name="Quick find", exact=True).press("Enter")
    expect(query).to_be_focused()
    expect(query).to_have_value(mixed)
    query.fill("")
    goal.select_option("pointer-targets")
    cancellation = page.locator('#rule-list a[href="#shop-state-pointer-cancellation"]')
    expect(cancellation).to_be_visible()
    principle.focus()
    principle.select_option("hierarchy")
    expect(principle).to_be_focused()
    expect(rows).to_have_count(0)
    principle.select_option("proportion")
    expect(cancellation).to_be_hidden()
    expect(page.locator('#rule-list a[href="#shop-state-target-placement"]')).to_be_visible()
    expect(page.locator(f'#rule-list a[href="#{primary}"]')).to_be_visible()

    # Two terms split across sibling examples do not describe a single match.
    query.fill("stockroom refund")
    expect(rows).to_have_count(0)
    query.fill("state-target-size stockroom pick list")
    page.reload()
    expect(query).to_have_value("state-target-size stockroom pick list")
    expect(goal).to_have_value("pointer-targets")
    expect(principle).to_have_value("proportion")
    expect(rows).to_have_count(1)
    expect(rows.locator("a")).to_have_attribute("href", "#" + mixed)
    expect(rows.locator("a span")).to_have_text("Size the stockroom pick list for mouse and touch")
    assert page.locator("#rule-index").evaluate("el => el.scrollWidth <= el.clientWidth")
    rows.locator("a").press("Enter")
    at_example(page, orders, "shop", mixed)
    lesson = page.locator(".lesson:visible")
    expect(lesson.locator(".rule-goal")).to_be_visible()
    expect(lesson.locator(".rule-goal")).to_contain_text("Hit the intended control and cancel a slip")
    expect(lesson.locator(".rule-principles a")).to_have_text("Proportion")
    expect(lesson.locator("h2")).to_be_focused()
    nav = lesson.get_by_role("navigation", name="Examples for this rule")
    expect(nav.locator('[aria-current="page"]')).to_have_attribute("href", "#" + mixed)
    sibling = nav.locator(f'a[href="#{inline}"]')
    expect(sibling).to_have_accessible_name(re.compile("Separate the inline link from refund actions"))
    sibling.press("Enter")
    at_example(page, orders, "shop", inline)
    expect(lesson.locator("h2")).to_be_focused()
    expect(nav.locator('[aria-current="page"]')).to_have_attribute("href", "#" + inline)
    lesson.locator(".basis summary").press("Space")
    expect(lesson.locator('.basis a[href="#principle-proportion"]')).to_have_text("Proportion")
    lesson.locator(".rule").press("Enter")
    expect(query).to_have_value("state-target-size")
    expect(rows).to_have_count(1)
    expect(rows.locator("a")).to_have_attribute("href", "#" + inline)
    page.keyboard.press("Escape")
    expect(lesson.locator(".rule")).to_be_focused()

    page.locator("#previous").click()
    at_example(page, orders, "shop", mixed)
    page.locator("#next").click()
    at_example(page, orders, "shop", inline)
    switch_domain(page, "rail")
    at_example(page, orders, "rail", "state-target-size")
    expect(page.locator('.domains a[data-domain="shop"]')).to_have_attribute("href", "#" + primary)
    related = lesson.get_by_role("navigation", name="See this rule in context")
    expect(related.locator(f'a[href="#{primary}"]')).to_be_hidden()
    expect(related.locator(f'a[href="#{inline}"]')).to_be_visible()
    related.locator(f'a[href="#{mixed}"]').press("Enter")
    at_example(page, orders, "shop", mixed)

    page.locator("#open-index").click()
    page.locator("#show-all").click()
    expect(query).to_be_focused()
    for field in (query, goal, principle):
        expect(field).to_have_value("")
    complete_index(page, "shop")
    query.fill("Separate the inline link from refund actions")
    expect(rows).to_have_count(1)
    expect(rows.locator("a")).to_have_attribute("href", "#" + inline)

    # Only Rail matches the stop, but the common principle prefers the current product.
    query.fill("type-scale-step intermediate stop")
    expect(rows.locator("a")).to_have_attribute("href", "#type-scale-step")
    expect(rows.locator("small")).to_have_text("Match in example")
    query.fill("type-scale-step hierarchy")
    expect(rows).to_have_count(1)
    expect(rows.locator("a")).to_have_attribute("href", "#shop-type-scale-step")
    expect(rows.locator("small")).to_be_hidden()
    rows.locator("a").press("Enter")
    at_example(page, orders, "shop", "shop-type-scale-step")
    for domain in ("ehr", "studio", "rail"):
        target = _primary_anchor(domain, "type-scale-step")
        expect(page.locator(f'.domains a[data-domain="{domain}"]')).to_have_attribute("href", "#" + target)
        switch_domain(page, domain)
        at_example(page, orders, domain, target)
        expect(lesson.locator(".rule-principles a")).to_have_text("Hierarchy")
    page.locator("#open-index").click()
    expect(query).to_have_value("type-scale-step hierarchy")
    expect(rows.locator("a")).to_have_attribute("href", "#type-scale-step")
    page.locator("#show-all").click()
    complete_index(page, "rail")
    query.fill("type-scale-step intermediate stop")
    expect(rows.locator("a")).to_have_attribute("href", "#type-scale-step")
    expect(rows.locator("small")).to_have_text("Match in example")
    query.fill("type-case")
    expect(rows).to_have_count(1)
    expect(rows.locator("a")).to_have_attribute("href", "#type-case")
    expect(rows.locator("small")).to_be_hidden()
    query.fill("Skip the spinner for a quick fare reply")
    expect(rows.locator("a")).to_have_attribute("href", "#time-indicator-delay--quick-reply")
    rows.locator("a").press("Enter")
    at_example(page, orders, "rail", "time-indicator-delay--quick-reply")

    # The rail keeps the rule, not the first item in its chapter.
    page.goto(GUIDE + "#type-body-size")
    expect(page.locator('.domains a[data-domain="ehr"]')).to_have_attribute("href", "#ehr-type-body-size")
    expect(page.locator('.domains a[data-domain="shop"]')).to_have_attribute("href", "#shop-type-body-size")
    page.locator('.domains a[data-domain="studio"]').press("Enter")
    at_example(page, orders, "studio", "studio-type-body-size")
    switch_domain(page, "shop")
    at_example(page, orders, "shop", "shop-type-body-size")

    # Both the saved fragment and its former destination now open their own comparison.
    for product, anchor in BOOKMARKS:
        page.goto(GUIDE + "#" + anchor)
        at_example(page, orders, product, anchor)
        expect(lesson.locator("h2")).to_have_id(anchor + "-title")

    # A screen switch and reload offer the saved rule in the current product.
    page.locator("#screen-link").press("Enter")
    switch_domain(page, "shop")
    expect(page.locator(".screen:visible")).to_have_id("shop-screen-economy")
    page.reload()
    back = page.locator("#example-link")
    expect(back).to_have_accessible_name(re.compile(r"^Same rule in Online shop"))
    expect(back).to_have_attribute("href", "#shop-type-case")
    back.press("Enter")
    at_example(page, orders, "shop", "shop-type-case")
    page.locator("#open-index").click()
    query.fill("Check the shared fader before Undo")
    expect(rows.locator("a")).to_have_attribute("href", "#studio-state-undo-over-confirm--shared-edit")
    rows.locator("a").press("Enter")
    at_example(page, orders, "studio", "studio-state-undo-over-confirm--shared-edit")

    # Each wider application links back to the primary comparison, even if entered via a variant.
    def follow_application(destination, target):
        related = lesson.locator(".applications")
        link = related.locator(f'a[href="#{destination}"]')
        expect(link).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        link.press("Enter")
        section = page.locator("#" + destination)
        expect(section.locator("h2")).to_be_focused()
        back = page.locator(f'.journey-rule[href="#{target}"]')
        section.locator(".journey-source, .screen-source").filter(has=back).locator("summary").press("Space")
        section.locator(back).press("Enter")
        expect(lesson).to_have_id(target)

    follow_application("studio-journey-change", "studio-state-undo-over-confirm")
    page.goto(GUIDE + "#shop-space-common-region")
    expect(page.locator("#screen-link")).to_be_hidden()
    follow_application("shop-screen-economy", "shop-space-common-region")


def compact_toolbar(page, orders, *, touch=False):
    page.set_viewport_size({"width": 320 if touch else 1280, "height": 900})
    page.goto(GUIDE + "#ehr-shape-icons")
    at_example(page, orders, "ehr", "ehr-shape-icons")
    page.locator(f'#ehr-shape-icons .variants a[href="#{COMPACT_TOOLBAR}"]').press("Enter")
    at_example(page, orders, "ehr", COMPACT_TOOLBAR)
    expect(page.locator(f"#{COMPACT_TOOLBAR} h2")).to_be_focused()
    selector = f"#{COMPACT_TOOLBAR} .do .toolbar-demo"
    demo = page.locator(selector)
    button = demo.get_by_role("button", name="Show completed", exact=True)
    tip = demo.locator('[role="tooltip"]')
    completed = demo.locator("[data-completed]")
    expect(button).to_be_visible()
    expect(button).to_have_attribute("aria-pressed", "false")
    controls_fit(page, selector + " button")
    expect(tip).to_be_hidden()
    expect(completed).to_be_hidden()
    expect(demo).to_contain_text("11:00", use_inner_text=True)
    if touch:
        expect(button).to_have_text("Show completed", use_inner_text=True)
        button.tap()
        expect(tip).to_be_hidden()
    else:
        expect(button.locator("svg")).to_be_visible()
        expect(button).to_have_text("", use_inner_text=True)
        button.hover()
        expect(button).not_to_be_focused()
        expect(tip).to_be_visible()
        expect(tip).to_have_text("Show completed")
        # Travel through the gap, not just straight to the destination in one event.
        box = tip.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=12)
        expect(tip).to_be_visible()
        assert tip.evaluate("el => el.matches(':hover')")
        page.mouse.move(1, 1)
        expect(tip).to_be_hidden()

        page.keyboard.press("Tab")
        expect(button).to_be_focused()
        expect(tip).to_be_visible()
        expect(tip).to_have_text("Show completed")
        page.keyboard.press("Escape")
        expect(tip).to_be_hidden()
        expect(button).to_be_focused()
        page.keyboard.press("Space")

    expect(button).to_have_attribute("aria-pressed", "true")
    expect(completed).to_be_visible()
    expect(completed).to_contain_text("09:00", use_inner_text=True)
    expect(completed).to_contain_text("Completed", use_inner_text=True)
    expect(demo).to_contain_text("11:00", use_inner_text=True)
    if touch:
        button.tap()
    else:
        page.keyboard.press("Enter")
    expect(button).to_have_attribute("aria-pressed", "false")
    expect(completed).to_be_hidden()
    expect(demo).to_contain_text("11:00", use_inner_text=True)


def check_bag_bounds(panel, expanded):
    result = panel.evaluate("""(panel, expanded) => {
        const stage = panel.parentElement;
        const style = getComputedStyle(stage);
        const edge = stage.getBoundingClientRect();
        const left = edge.left + stage.clientLeft, top = edge.top + stage.clientTop;
        const clip = {left, top, right: left + stage.clientWidth, bottom: top + stage.clientHeight};
        const box = panel.getBoundingClientRect();
        if (!['hidden', 'clip'].includes(style.overflowX) || !stage.clientWidth || !stage.clientHeight)
            throw Error('Bag stage must clip the drawer');
        if (!box.width || !box.height) throw Error('Missing bag drawer');
        if (!expanded) {
            if (box.left < clip.right - .5) throw Error('Closed bag protrudes into the stage');
            return;
        }
        const inside = (rect, bounds) => rect.left >= bounds.left - .5 &&
            rect.top >= bounds.top - .5 && rect.right <= bounds.right + .5 &&
            rect.bottom <= bounds.bottom + .5;
        if (!inside(box, clip)) throw Error('Open bag extends outside the stage');

        const nodes = document.createTreeWalker(panel, NodeFilter.SHOW_TEXT);
        const range = document.createRange();
        const text = [];
        while (nodes.nextNode()) {
            const node = nodes.currentNode;
            if (!node.data.trim() || !node.parentElement.checkVisibility({
                opacityProperty: true, visibilityProperty: true
            })) continue;
            range.selectNodeContents(node);
            const rect = range.getBoundingClientRect();
            if (!rect.width || !rect.height) continue;
            if (!inside(rect, box)) throw Error('Clipped bag content: ' + node.data);
            text.push(node.data);
        }
        return text.join(' ');
    }""", expanded)
    if expanded:
        result = " ".join(result.split())
        for value in ("Linen towel", "Subtotal", "$16"):
            assert value in result, result


def replay(page, clock, moving):
    # The still result must survive every fallback, including a change mid-replay.
    clock.send("Animation.setPlaybackRate", {"playbackRate": 0.1})
    page.goto(GUIDE + "#ehr-screen-restraint")
    for domain, fallback in (("ehr", {"forced_colors": "active"}),
                             ("rail", {"reduced_motion": "reduce"}),
                             ("shop", {"forced_colors": "active"}),
                             ("studio", {"media": "print"})):
        if domain != "ehr":
            switch_domain(page, domain)
        screen = page.locator(f'.screen[data-domain="{domain}"][data-screen="restraint"]')
        button = screen.locator(".replay")
        pair = screen.locator(".pair")
        updates = pair.locator(".update:visible")
        expect(button).to_be_visible()
        expect(button).to_have_accessible_name("Replay cues")
        still = updates.all_inner_texts()
        assert len(still) == 2 and still[0].strip() and still[0] == still[1], (domain, still)
        assert not pair.evaluate(moving), f"{domain} autoplayed"
        button.press("Space")
        expect(button).to_be_focused()
        assert pair.evaluate("""pair => {
            const cues = new Set(pair.querySelectorAll('.update, .avoid .distraction'));
            const animations = pair.getAnimations({subtree: true});
            return animations.length === cues.size && animations.every(a => {
                const timing = a.effect.getComputedTiming();
                return timing.duration > 0 && timing.iterations === 1 && cues.delete(a.effect.target);
            });
        }"""), f"{domain}: expected both updates and only the Avoid distractions to play once"
        page.emulate_media(**fallback)
        expect(button).to_be_hidden()
        assert not pair.evaluate(moving), (domain, fallback)
        expect(updates).to_have_text(still, use_inner_text=True)
        if fallback.get("media") == "print":
            expect(page.locator("main > section:visible")).to_have_id("studio-screen-restraint")
        page.emulate_media(media="screen", reduced_motion="no-preference", forced_colors="none")
        expect(button).to_be_visible()
        assert not pair.evaluate(moving), f"{domain} replayed on preference change"

    button.press("Enter")
    assert pair.evaluate(moving)
    clock.send("Animation.setPlaybackRate", {"playbackRate": 1})
    page.wait_for_function("() => !document.getAnimations().length")
    expect(updates).to_have_text(still, use_inner_text=True)


def motion(page):
    page.set_viewport_size({"width": 320, "height": 720})
    page.emulate_media(reduced_motion="no-preference", forced_colors="none")
    # Slow the browser's animation clock, not input or application timers.
    clock = page.context.new_cdp_session(page)
    clock.send("Animation.enable")
    moving = "el => el.getAnimations({subtree: true}).length > 0"
    replay(page, clock, moving)

    for domain in DOMAINS:
        clock.send("Animation.setPlaybackRate", {"playbackRate": 0.1})
        if domain == "ehr":
            page.goto(GUIDE + "#ehr-time-motion")
        else:
            switch_domain(page, domain)
        selector = f'.lesson[data-rule="time-motion"][data-domain="{domain}"]'
        lesson = page.locator(selector)
        demo = lesson.locator("figure.do .motion-demo")
        bag = domain == "shop"
        attribute = "aria-expanded" if bag else "aria-pressed"
        button = demo.locator(f"button[{attribute}]")
        skip = demo.locator('input[type="checkbox"]')
        state = demo.locator(".motion-cue" if bag else ".motion-state")
        avoid = lesson.locator("figure.avoid")
        expect(button).to_be_visible()
        expect(skip).to_be_visible()
        expect(skip).to_have_accessible_name("Skip animation")
        expect(skip).not_to_be_checked()
        expect(avoid.locator(".motion-demo")).to_have_count(0)
        assert not lesson.evaluate(moving), f"{domain} autoplayed on navigation"
        off = "Open bag" if bag else state.inner_text().strip()
        if not bag:
            label = button.inner_text()
        if domain == "ehr":
            expect(button).to_have_accessible_name("Details")
            assert off == "Details hidden", off

        def check(pressed, text, *, initial=False, transitioning=False):
            assert button.get_attribute(attribute) == pressed, domain
            if bag:
                expanded = pressed == "true"
                assert button.inner_text().strip() == text
                assert state.evaluate("""(panel, controls) =>
                    document.getElementById(controls) === panel""", button.get_attribute("aria-controls"))
                hidden = state.evaluate("el => el.inert || el.getAttribute('aria-hidden') === 'true'")
                assert hidden == (not expanded)
                expect(button).to_have_accessible_name(text)
                if not transitioning:
                    check_bag_bounds(state, expanded)
            else:
                assert state.inner_text().strip() == text, domain
                expect(state).to_be_visible()
                expect(button).to_have_text(label, use_inner_text=True)
            if not initial:
                expect(button).to_be_focused()
            assert not avoid.evaluate(moving), f"{domain} animated the Avoid example"
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), domain

        check("false", off, initial=True)
        button.click()
        on = "Close bag" if bag else state.inner_text().strip()
        if domain == "ehr":
            assert on == "16 June at 10:30", on
        assert off and on and off != on, domain
        check("true", on, transitioning=True)
        # Reverse partway through, then press again before waiting for settlement.
        page.wait_for_function("""selector => document.querySelector(selector)
            .getAnimations({subtree: true}).some(a => a.effect.getComputedTiming().progress >= .25)""",
            arg=selector + " .motion-demo" + (" .motion-cue" if bag else ""))
        page.keyboard.press("Space")
        assert (state if bag else demo).evaluate(moving), domain
        check("false", off, transitioning=True)
        page.keyboard.press("Enter")
        check("true", on, transitioning=True)
        clock.send("Animation.setPlaybackRate", {"playbackRate": 1})
        page.wait_for_function("""selector => !document.querySelector(selector)
            .getAnimations({subtree: true}).length""", arg=selector)
        check("true", on)

        def instant(pressed, text):
            button.press("Enter")
            assert not demo.evaluate(moving), f"{domain} animated an instant action"
            check(pressed, text)

        clock.send("Animation.setPlaybackRate", {"playbackRate": 0.1})
        skip.press("Space")
        expect(skip).to_be_checked()
        instant("false", off)
        instant("true", on)
        skip.press("Space")
        expect(skip).not_to_be_checked()
        assert not demo.evaluate(moving), domain
        button.press("Space")
        check("false", off, transitioning=True)
        assert (state if bag else demo).evaluate(moving), domain
        page.emulate_media(reduced_motion="reduce")
        assert not demo.evaluate(moving), domain
        expect(skip).to_be_hidden()
        check("false", off)
        instant("true", on)
        if bag:
            instant("false", off)
        page.emulate_media(reduced_motion="no-preference", forced_colors="active")
        expect(skip).to_be_hidden()
        if bag:
            instant("true", on)
        instant("false", off)
        page.emulate_media(forced_colors="none")
        assert not demo.evaluate(moving), domain
        expect(skip).to_be_visible()

    clock.send("Animation.setPlaybackRate", {"playbackRate": 1})
    clock.detach()
    page.emulate_media(media="print")
    expect(demo).to_be_hidden()
    expect(lesson.locator("figure.do .sample")).to_be_visible()
    page.emulate_media(media="screen")


def levels(page, orders):
    page.set_viewport_size({"width": 320, "height": 720})
    current = page.locator("main > section:visible")
    catalogue = page.locator("#journeys")
    choices = catalogue.get_by_role("link")
    journey = page.locator(".journey:visible")
    lesson = page.locator(".lesson:visible")
    previous, next_button = page.locator("#previous"), page.locator("#next")

    def at_catalogue():
        expect(page).to_have_url(GUIDE + "#journeys")
        expect(catalogue).to_be_visible()
        expect(current).to_have_count(0)
        expect(page.locator("#position")).to_be_hidden()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    def active(domain, anchor):
        screen = "screen-" in anchor
        items = screens[domain] if screen else journeys
        expect(page).to_have_url(GUIDE + "#" + anchor)
        expect(current).to_have_id(anchor)
        expect(current).to_have_attribute("data-domain", domain)
        expect(catalogue).to_be_hidden()
        _reader_position(page, "screen" if screen else "journey", domain, items.index(anchor) + 1, len(items))
        expect(page.locator("#example-link")).to_be_visible()
        if screen:
            expect(page.locator("#journey-link")).to_be_visible()
            expect(page.locator('.domains a[aria-current="true"]')).to_have_attribute("data-domain", domain)
            expect(current.locator(".topic")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{anchor} overflows at 320px"

    def follow_rule(source, domain):
        summary = source.locator("summary")
        option = source.locator(".journey-rule").first
        expect(summary).to_have_accessible_name(re.compile(r"\w.+Related rule|Related rule.+\w", re.I))
        expect(option).to_be_hidden()
        summary.press("Space")
        principle = source.locator(".principle").first
        expect(principle).to_be_visible()
        expect(principle).to_have_attribute("href", re.compile(r"^#principle-[\w-]+$"))
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.keyboard.press("Tab")
        expect(option).to_be_focused()
        expect(option).to_be_in_viewport()
        target = option.get_attribute("href")
        page.keyboard.press("Enter")
        expect(page).to_have_url(GUIDE + target)
        at_example(page, orders, domain, target[1:])
        expect(lesson.locator("h2")).to_be_focused()
        return option, target

    def print_product(domain, anchor):
        page.emulate_media(media="print")
        product = f'.lesson[data-domain="{domain}"]'
        count = page.locator(product).count()
        expect(current).to_have_count(count)
        expect(page.locator(product + ":visible")).to_have_count(count)
        rule = page.locator(f"#{anchor} .rule-id")
        expect(rule).to_be_visible()
        expect(rule).to_have_text(anchor.removeprefix(domain + "-"))
        expect(page.locator(f"#{anchor} .rule")).to_be_hidden()
        page.emulate_media(media="screen")

    # The catalogue and the step controls must agree on one order across products.
    page.goto(GUIDE + "#journeys")
    page.reload()
    at_catalogue()
    site_links(page, "Journeys", "location")
    journeys = section_ids(page, ".journey")
    screens = {domain: section_ids(page, f'.screen[data-domain="{domain}"]') for domain in DOMAINS}
    assert screens["ehr"] == ["ehr-" + anchor for anchor in screens["rail"]]
    headings = catalogue.get_by_role("heading", level=3).all_inner_texts()
    topics = page.locator(".journey .kicker .topic").all_text_contents()
    groups = {}
    for topic, anchor in zip(topics, journeys, strict=True):
        groups.setdefault(topic, []).append(anchor)
    assert headings == list(groups) and headings[0] == "Failure and recovery", headings
    for topic, anchor in (("Failure and recovery", "ehr-journey"),
                          ("Comparison and decision-making", "ehr-journey-comparison"),
                          ("Information-dense workflows", "ehr-journey-density"),
                          ("Accessible alternatives", "ehr-journey-accessibility"),
                          ("Change and undo", "ehr-journey-change"),
                          ("Handoff", "ehr-journey-handoff")):
        assert groups[topic][0] == anchor, (topic, groups[topic])
    expect(choices).to_have_count(len(journeys))

    # An address-bar fragment change lets the browser scroll as the pager reappears.
    page.goto(GUIDE + "#shop-journey")
    active("shop", "shop-journey")
    _reader_controls_fit(page)
    all_journeys = journey.get_by_role("link", name="All journeys")
    expect(all_journeys).to_be_in_viewport()
    assert all_journeys.evaluate("""link => link.getBoundingClientRect().top >=
        document.querySelector('.masthead').getBoundingClientRect().bottom""")
    all_journeys.press("Enter")
    at_catalogue()

    page.emulate_media(media="print")
    expect(choices).to_have_count(len(journeys))
    expect(current).to_have_count(0)
    page.emulate_media(media="screen")
    for i, anchor in enumerate(journeys):
        link = choices.nth(i)
        expect(link).to_have_attribute("href", "#" + anchor)
        prefix = anchor.partition("-")[0]
        domain = "rail" if prefix == "journey" else prefix
        link.press("Enter")
        active(domain, anchor)
        expect(journey.locator("h2")).to_be_focused()
        peers = [other for other in groups[topics[i]] if other != anchor]
        comparisons = page.locator(".domains a[href]:visible")
        assert comparisons.evaluate_all("links => links.map(a => a.hash.slice(1))") == peers, anchor
        if anchor in ("ehr-journey", "journey", "shop-journey", "studio-journey"):
            demo = journey.locator("a.try-demo")
            expect(demo).to_be_visible()
            expect(demo).to_have_attribute("href", f"../examples/{domain}.html?from={anchor}")
        elif anchor == "journey-density":
            expect(journey.locator("a.try-demo")).to_have_attribute("href", "../examples/ehr.html?from=journey-density")
        journey.get_by_role("link", name="All journeys").press("Enter")
        expect(catalogue.locator("h2")).to_be_focused()

    # A direct journey has no saved example. Offer a rule used here, not the first lesson in the book.
    page.goto(GUIDE + "#journey")
    active("rail", "journey")
    back = page.locator("#example-link")
    related = journey.locator(".journey-rule").first.get_attribute("href")
    expect(back).to_have_attribute("href", related)
    expect(back).not_to_have_accessible_name(re.compile(r"\bBack\b"))
    back.press("Enter")
    expect(lesson).to_have_id(related[1:])
    expect(lesson.locator("h2")).to_be_focused()
    site_links(page, "Examples")

    rule = "shop-state-target-size--inline-link"
    page.goto(GUIDE + "#" + rule)
    at_example(page, orders, "shop", rule)
    page.locator("#screen-link").press("Enter")
    active("shop", "shop-screen-economy")
    _reader_controls_fit(page)
    site_links(page, "Screens", "location")
    page.locator("#journey-link").click()
    at_catalogue()
    page.reload()
    at_catalogue()
    expect(back).to_have_attribute("href", "#" + rule)
    expect(back).to_have_accessible_name(re.compile(r"\bBack\b"))
    expect(back).to_contain_text(page.locator(f"#{rule} h2").text_content())
    expect(page.locator(".domains")).to_be_hidden()
    page.locator("#open-index").press("Enter")
    page.locator("#goal").select_option("")
    page.locator("#query").fill("color-contrast")
    expect(page.locator('#rule-list a[href="#shop-color-contrast"]')).to_be_visible()
    expect(catalogue).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#open-index")).to_be_focused()
    back.click()
    expect(lesson).to_have_id(rule)
    page.locator("#journey-link").press("Enter")
    expect(catalogue.locator("h2")).to_be_focused()
    page.keyboard.press("Tab")
    expect(choices.first).to_be_focused()
    page.keyboard.press("Enter")
    active("ehr", "ehr-journey")
    expect(previous).to_be_disabled()
    _, target = follow_rule(journey.locator(".journey-source").first, "ehr")
    print_product("ehr", target[1:])
    page.go_back()
    active("ehr", "ehr-journey")
    next_button.press("Space")
    active("rail", "journey")
    switch_domain(page, "studio")
    active("studio", "studio-journey")
    next_button.press("Space")
    active("shop", "shop-journey-discovery")
    next_button.press("Space")
    active("studio", "studio-journey-onboarding")
    follow_rule(journey.locator(".journey-source").first, "studio")
    page.go_back()
    active("studio", "studio-journey-onboarding")
    previous.press("Enter")
    active("shop", "shop-journey-discovery")
    expect(page.locator(".domains")).to_be_hidden()
    back.press("Enter")
    expect(lesson).to_have_id(rule)

    page.locator("#journey-link").press("Enter")
    catalogue.locator('a[href="#shop-journey"]').click()
    active("shop", "shop-journey")
    switch_domain(page, "studio")
    active("studio", "studio-journey")
    option, target = follow_rule(journey.locator(".journey-options .journey-source").first, "studio")
    page.locator("#journey-link").press("Enter")
    catalogue.locator('a[href="#studio-journey"]').press("Enter")
    active("studio", "studio-journey")
    expect(journey.locator("h2")).to_be_focused()

    option.click()
    expect(lesson).to_have_id(target[1:])
    page.go_back()
    active("studio", "studio-journey")

    page.locator("#open-index").click()
    links = page.locator("#rule-list a:visible")
    expect(page.locator("#query")).to_have_value("color-contrast")
    expect(page.locator('#rule-list a[href="#studio-color-contrast"]')).to_be_visible()
    page.locator("#show-all").click()
    complete_index(page, "studio")
    links.first.click()
    expect(lesson).to_have_attribute("data-domain", "studio")
    expect(journey).to_have_count(0)

    page.goto(GUIDE + "#time-response-tiers")
    at_example(page, orders, "rail", "time-response-tiers")
    page.locator("#screen-link").press("Enter")
    active("rail", "screen-economy")
    expect(current.locator("h2")).to_be_focused()
    expect(previous).to_be_disabled()
    next_button.press("Space")
    active("rail", "screen-hierarchy")
    switch_domain(page, "ehr")
    active("ehr", "ehr-screen-hierarchy")
    previous.press("Enter")
    active("ehr", "ehr-screen-economy")
    follow_rule(current.locator(".screen-source"), "ehr")
    page.go_back()
    active("ehr", "ehr-screen-economy")
    next_button.press("Space")
    switch_domain(page, "shop")
    active("shop", "shop-screen-hierarchy")
    page.locator("#open-index").press("Enter")
    expect(page.locator("#rule-index")).to_be_visible()
    page.emulate_media(media="print")
    expect(page.locator("#rule-index")).to_be_hidden()
    expect(current).to_have_id("shop-screen-hierarchy")
    page.emulate_media(media="screen")
    page.keyboard.press("Escape")
    expect(page.locator("#open-index")).to_be_focused()
    for anchor in screens["shop"][screens["shop"].index("shop-screen-hierarchy") + 1:]:
        next_button.press("Space")
        active("shop", anchor)
    expect(current).to_have_id("shop-screen-comparison")
    expect(next_button).to_be_disabled()
    previous.press("Enter")
    switch_domain(page, "studio")
    active("studio", "studio-screen-density")
    page.go_back()
    active("shop", "shop-screen-density")
    page.reload()
    active("shop", "shop-screen-density")
    expect(page).to_have_title(re.compile(re.escape(current.locator("h2").inner_text())))
    expect(back).to_have_accessible_name(re.compile(r"^Same rule in Online shop"))
    back.press("Enter")
    at_example(page, orders, "shop", "shop-time-response-tiers")
    page.go_back()
    active("shop", "shop-screen-density")
    follow_rule(current.locator(".screen-source"), "shop")
    page.go_back()
    active("shop", "shop-screen-density")

    # Changing levels and contexts must not discard the last component example.
    page.locator("#journey-link").press("Enter")
    at_catalogue()
    catalogue.locator('a[href="#shop-journey-handoff"]').press("Enter")
    active("shop", "shop-journey-handoff")
    next_button.press("Enter")
    active("studio", "studio-journey-handoff")
    expect(next_button).to_be_disabled()
    expect(journey.locator("h2")).to_be_focused()
    switch_domain(page, "rail")
    active("rail", "journey-handoff")
    previous.press("Space")
    active("ehr", "ehr-journey-handoff")
    previous.press("Space")
    active("studio", "studio-journey-change")
    switch_domain(page, "shop")
    active("shop", "shop-journey-change")
    switch_domain(page, "studio")
    active("studio", "studio-journey-change")
    page.emulate_media(media="print")
    expect(current).to_have_id("studio-journey-change")
    expect(catalogue).to_be_hidden()
    expect(page.locator(".site-header")).to_be_hidden()
    expect(page.locator(".context-bar")).to_be_hidden()
    expect(page.locator("#open-index")).to_be_hidden()
    page.emulate_media(media="screen")
    page.reload()
    active("studio", "studio-journey-change")
    page.locator("#example-link").press("Enter")
    at_example(page, orders, "studio", "studio-time-response-tiers")
    print_product("studio", "studio-time-response-tiers")

    # The same named principle is a real offline page from any journey.
    page.go_back()
    active("studio", "studio-journey-change")
    source = current.locator(".journey-source").first
    source.locator("summary").press("Space")
    principle = source.locator(".principle").first
    fragment = principle.get_attribute("href")
    title = principle.inner_text()
    principle.press("Enter")
    expect(page).to_have_url(GUIDE + fragment)
    expect(page.locator(fragment)).to_be_focused()
    expect(page.locator(fragment)).to_have_text(title)
    expect(page.locator(".reference:visible p").first).to_be_in_viewport()
    site_links(page, "Journeys", "location")
    expect(page.locator("#missing")).to_be_hidden()
    page.go_back()
    active("studio", "studio-journey-change")
    expect(principle).to_be_focused()
    page.go_forward()
    page.reload()
    expect(page.locator(fragment)).to_be_in_viewport()
    site_links(page, "Journeys", "location")
    page.locator("#reference-back").press("Enter")
    active("studio", "studio-journey-change")
    expect(principle).to_be_focused()


def comparisons(page):
    def studio(rule, selector):
        return page.locator(f"#studio-{rule} figure.do .sample {selector}:visible")

    def control(nodes):
        styles = nodes.evaluate_all("""nodes => nodes.map(node => {
            const s = getComputedStyle(node);
            return {paint: [s.color, s.backgroundColor, s.borderColor],
                    shape: [s.borderStyle, s.borderWidth, s.borderRadius, s.padding, s.fontSize, s.fontWeight],
                    ring: s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0 &&
                          s.outlineColor !== 'rgba(0, 0, 0, 0)'};
        })""")
        assert styles and all(style == styles[0] for style in styles), (nodes, styles)
        return styles[0]

    def channels(value):
        rgb = re.fullmatch(r"rgb\((\d+), (\d+), (\d+)\)", value)
        assert rgb, value
        return tuple(map(int, rgb.groups()))

    flax = page.locator('#shop-state-hover-content figure.do .sample .ui-toggle:text-is("Flax"):visible')
    expect(flax).to_have_count(2)
    swatch = control(flax)
    ink, fabric, _ = swatch["paint"]
    assert swatch["ring"] and contrast(channels(ink), channels(fabric)) >= LIMITS["text_ratio"], swatch

    def state(name):
        return studio("state-component-states", f'.ui-grid > .ui-line:has-text("{name}") > :is(.ui-toggle, .ui-bad)')

    idle, focus, on, failed = (control(state(name)) for name in ("Off", "Focus", "On", "Failed"))
    for rule, labels in (("space-alignment-axes", ("Solo", "Mute")),
                         ("state-click-not-hover", ("Solo", "Mute")),
                         ("state-target-placement", ("Mute",))):
        for label in labels:
            resting = control(studio(rule, f':text-is("{label}")'))
            assert resting == idle, (rule, label, resting, idle)

    assert focus["ring"] and not idle["ring"] and focus["paint"] == idle["paint"], (focus, idle)
    assert on["paint"] != idle["paint"] and state("On").inner_text() != state("Off").inner_text()
    assert failed["paint"] not in (idle["paint"], on["paint"]), (failed, idle, on)
    both = control(studio("state-component-states", ".ui-toggle.is-on.ui-focus"))
    assert both["ring"] and not on["ring"] and both["paint"] == on["paint"], (both, on)

    failure = studio("state-announcements", '.ui-bad:has-text("Upload failed")')
    danger = failure.evaluate("node => getComputedStyle(node).color")
    for rule in ("time-flashing", "space-responsive-priority", "type-pill-labels"):
        assert studio(rule, ".ui-rec").evaluate_all("""(labels, danger) => labels.length && labels.every(label => {
            const ink = getComputedStyle(label).color, dot = getComputedStyle(label, '::before');
            const filled = dot.backgroundColor === ink && parseFloat(dot.width) > 0 && parseFloat(dot.height) > 0;
            const stroked = dot.borderColor === ink && dot.borderStyle === 'solid' && parseFloat(dot.borderWidth) > 0;
            return label.innerText.trim() && ink !== danger && dot.content !== 'none' &&
                dot.display !== 'none' && dot.visibility === 'visible' && (filled || stroked);
        })""", danger), rule

    # The only variable in the opening pairs is which name gets the headline.
    for prefix, name in (("ehr-", "Mira Bell"), ("", "Kyoto"), ("shop-", "Dune mug"), ("studio-", "Nightfall")):
        cards = page.locator(f"#{prefix}type-qualified-names .sample")
        good, bad = cards.evaluate_all("""cards => cards.map(card => {
            const avatar = card.querySelector('svg'), title = card.querySelector('.ui-value');
            const path = card.querySelector('.ui-sub'), frame = card.getBoundingClientRect();
            const image = avatar.getBoundingClientRect(), first = title.getBoundingClientRect();
            const second = path.getBoundingClientRect(), a = getComputedStyle(title), b = getComputedStyle(path);
            return {
                first: title.innerText.trim(), second: path.innerText.trim(),
                quiet: !card.querySelector('button, a, .ui-action, .ui-secondary, .ui-toggle') &&
                    image.width > 0 && image.right <= first.left && first.bottom <= second.top + 1 &&
                    parseFloat(a.fontSize) > parseFloat(b.fontSize) && a.color !== b.color,
                offset: [image.left - frame.left, image.top - frame.top],
                style: [image.width, image.height,
                    avatar.querySelector('use')?.getAttribute('href'), a.fontSize, b.fontSize,
                    a.fontWeight, b.fontWeight, a.color, b.color]
            };
        })""")
        assert good["first"] == bad["second"] == name and good["second"] == bad["first"] != name, (good, bad)
        assert good["quiet"] and bad["quiet"] and good["style"] == bad["style"], (name, good, bad)
        # Near the end of the continuous guide, viewport coordinates lose subpixel precision.
        assert all(abs(a - b) < 0.5 for a, b in zip(good["offset"], bad["offset"])), (name, good, bad)


def screen_comparisons(page):
    # Compare the rendered cues across products in a single layout pass.
    issues = page.locator(".screen").evaluate_all(r"""screens => {
        const issues = [];
        const box = el => el.getBoundingClientRect();
        const text = el => el.innerText.replace(/\s+/g, ' ').trim();
        const paint = el => {
            const s = getComputedStyle(el);
            return s.color + '/' + s.backgroundColor;
        };
        const framed = el => {
            const s = getComputedStyle(el);
            return s.outlineStyle !== 'none' || s.boxShadow !== 'none' ||
                (s.borderTopStyle !== 'none' && s.borderLeftStyle !== 'none');
        };
        const heading = el => {
            const s = getComputedStyle(el);
            return [s.fontFamily, s.fontSize, s.fontWeight, s.letterSpacing, paint(el)].join('/');
        };
        const spread = cells => {
            const ends = cells.map(cell => box(cell).right);
            return Math.max(...ends) - Math.min(...ends);
        };
        for (const screen of screens) {
            const good = screen.querySelector('.do .sample'), bad = screen.querySelector('.avoid .sample');
            const a = box(good), b = box(bad);
            const check = (ok, reason) => { if (!ok) issues.push(`${screen.id}: ${reason}`); };
            check(text(good) === text(bad), 'different visible facts');
            check(Math.abs(a.width - b.width) <= 1 && ((Math.abs(a.top - b.top) <= 1 && a.right <= b.left) ||
                (Math.abs(a.left - b.left) <= 1 && a.bottom <= b.top)), 'unequal or overlapping frames');
            const each = (selector, compare) => {
                const before = good.querySelectorAll(selector), after = bad.querySelectorAll(selector);
                return before.length && before.length === after.length &&
                    [...before].every((el, i) => compare(el, after[i]));
            };
            switch (screen.dataset.screen) {
                case 'economy':
                    check(each('.group, .part', (x, y) => !framed(x) && framed(y)), 'missing nested frames');
                    break;
                case 'hierarchy':
                case 'semantics': {
                    const action = paint(good.querySelector('.ui-action'));
                    check(action === paint(bad.querySelector('.ui-action')) &&
                        each('.alternative, .status', (x, y) => paint(x) !== action && paint(y) === action),
                        'secondary item does not compete with the action');
                    break;
                }
                case 'unity': {
                    const peers = root => ['.editorial', '.inset'].map(s => heading(root.querySelector(s + ' .ui-title')));
                    const [x, y] = peers(good), [u, v] = peers(bad);
                    check(x === y && x !== u && y !== v && u !== v, 'peer heading treatments');
                    break;
                }
                case 'variation': {
                    const cue = (root, role) => paint(root.querySelector(role + ':not(.compact-view *)'));
                    const primary = cue(good, '.ui-action'), secondary = cue(good, '.ui-secondary');
                    check(primary !== secondary && primary === cue(bad, '.ui-action') &&
                        secondary === cue(bad, '.ui-secondary') &&
                        each('.compact-view .ui-action', (x, y) => paint(x) === primary && paint(y) === secondary) &&
                        each('.compact-view .ui-secondary', (x, y) => paint(x) === secondary && paint(y) === primary),
                        'only the narrow pair should reverse emphasis');
                    break;
                }
                case 'restraint':
                    check(each('.update', (x, y) => paint(x) === paint(y)) &&
                        each('.distraction', (x, y) => paint(x) !== paint(y)), 'competing still cues');
                    break;
                case 'density':
                    check(each('.overview', (x, y) => box(x).height < box(y).height) &&
                        each('.ui-table', (x, y) => box(x).height > box(y).height), 'space not shifted out of table');
                    break;
                case 'comparison': {
                    const lines = [...good.querySelectorAll('.ui-line')];
                    const aligned = [...good.querySelectorAll('.candidate .ui-row')];
                    const original = aligned.map(row => lines.find(line => text(line) === text(row)));
                    const values = rows => rows.map(row => row.lastElementChild);
                    check(original.every(Boolean) && spread(values(original)) > 1 && spread(values(aligned)) <= 1,
                        'A and B must show the same values with different alignment');
                    check(each('.candidate', (x, y) => paint(x) !== paint(y)) &&
                        each('.candidate .ui-row > :last-child', (x, y) =>
                            +getComputedStyle(x).fontWeight < +getComputedStyle(y).fontWeight),
                        'B did not gain competing emphasis');
                    break;
                }
            }
        }
        return issues;
    }""")
    assert not issues, (page.viewport_size, issues)


def artwork(page):
    # The continuous script-free guide lays out every drawing at once. The new
    # whole-screen Avoids are deliberately busy but must not rely on clipping.
    comparisons(page)
    screen_comparisons(page)
    issues = page.locator(".lesson figure.do .sample, .screen .sample, .journey .sample").evaluate_all(r"""samples => {
        const issues = [], range = document.createRange();
        const unit = /\p{Sc}\s?\d+(?:[.,]\d+)*|\d+(?::\d{2})+|\d+(?:[.,]\d+)?\s?(?:ms|s|min|h)\b/gu;
        const cellToken = new RegExp(unit.source + '|[A-Za-z]+|[0-9]+–[0-9]+', 'gu');
        const outside = (r, box) => r.left < box.left - 1 || r.right > box.right + 1 ||
            r.top < box.top - 1 || r.bottom > box.bottom + 1;
        for (const number of document.querySelectorAll('.journey-steps h4 span')) {
            range.selectNodeContents(number);
            if (range.getClientRects().length !== 1)
                issues.push(`${number.closest('.journey').id}: split step number ${number.innerText}`);
        }
        let compared = false;
        for (const sample of samples) {
            const section = sample.closest('.lesson, .screen, .journey');
            const id = section.id + (sample.closest('figure.avoid') ? ' Avoid' : '');
            const frame = sample.getBoundingClientRect();
            if (!frame.width || frame.left < -1 || frame.right > innerWidth + 1)
                issues.push(`${id}: sample outside viewport`);

            // Measure text, not scrollWidth: decorative drawings can bleed off an edge.
            const texts = document.createTreeWalker(sample, NodeFilter.SHOW_TEXT);
            for (let node; node = texts.nextNode();) {
                if (!node.data.trim() || node.parentElement.closest('svg')) continue;
                range.selectNodeContents(node);
                const text = range.getBoundingClientRect();
                if (text.width && outside(text, frame)) {
                    // A Range includes the invisible suffix of an ellipsis. Require a full preview too.
                    const el = node.parentElement, style = getComputedStyle(el);
                    const preview = style.textOverflow === 'ellipsis' && style.overflowX === 'hidden' &&
                        el.clientWidth && !outside(el.getBoundingClientRect(), frame) &&
                        [...sample.querySelectorAll('*')].some(other => other !== el && !other.children.length &&
                            other.textContent.includes(node.data.trim()) && other.clientWidth && other.checkVisibility() &&
                            other.scrollWidth <= other.clientWidth && !outside(other.getBoundingClientRect(), frame));
                    if (!preview) issues.push(`${id}: overflow ${node.data.trim()}`);
                }
                const tokens = node.parentElement.closest('.ui-table') ? cellToken : unit;
                for (const match of node.data.matchAll(tokens)) {
                    range.setStart(node, match.index);
                    range.setEnd(node, match.index + match[0].length);
                    const lines = range.getClientRects();
                    if (lines.length && lines[lines.length - 1].top > lines[0].top + 1)
                        issues.push(`${id}: split ${match[0]}`);
                }
            }

            for (const table of sample.querySelectorAll('table.ui-table')) {
                const edges = [];
                for (const row of table.rows) {
                    let top;
                    for (const cell of row.cells) {
                        range.selectNodeContents(cell);
                        const text = range.getBoundingClientRect();
                        const x = cell.matches('.ui-num') ? text.right : text.left;
                        const column = cell.cellIndex;
                        if (edges[column] !== undefined) compared = true;
                        edges[column] ??= x;
                        top ??= text.top;
                        if (!text.width || outside(text, cell.getBoundingClientRect()) ||
                            Math.abs(x - edges[column]) > 1 || Math.abs(text.top - top) > 6)
                            issues.push(`${id}: misaligned or clipped cell ${cell.innerText}`);
                    }
                }
            }
        }
        if (!compared) issues.push('No table columns compared');
        return issues;
    }""")
    assert not issues, (page.viewport_size, issues)


def scopes(page):
    page.set_viewport_size({"width": 320, "height": 720})
    page.goto(GUIDE + "#space-zones")
    rows = page.locator("#rule-list li:visible")
    lesson = page.locator(".lesson:visible")
    for rid, scope, domain in (("space-soft-keyboard", "Universal", "shop"),
                               ("type-families", "Style: utility", "studio"),
                               ("space-zones", "Platform: desktop", "rail")):
        page.locator("#open-index").click()
        page.locator("#goal").select_option("")
        page.locator("#query").fill(f"{rid} {scope}")
        expect(rows).to_have_count(1)
        expect(rows.locator(".obligation")).to_contain_text(scope)
        expect(rows.locator("small")).to_be_hidden()
        assert page.locator("#matches").evaluate("el => el.scrollWidth <= el.clientWidth")
        rows.locator("a").click()
        expect(lesson.locator(".basis-meta")).to_contain_text(scope)
        switch_domain(page, domain)
        expect(lesson).to_have_attribute("data-domain", domain)
        expect(lesson).to_have_attribute("data-rule", rid)
        expect(lesson.locator(".basis-meta")).to_contain_text(scope)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def basis(page):
    page.set_viewport_size({"width": 320, "height": 720})
    page.emulate_media(forced_colors="active")
    page.goto(GUIDE + "#time-response-tiers")
    query = page.locator("#query")
    rows = page.locator("#rule-list li:visible")
    lessons = page.locator(".lesson")
    expect(lessons.locator(".basis > summary", has_text=re.compile("^How to verify$"))).to_have_count(lessons.count())
    expect(lessons.locator(".basis", has_text="Release proof:")).to_have_count(0)
    # Only the measured studies link to the trial accounting theorem.
    study_links = lessons.locator('.basis .theorem > a[href="#lean-trial_accounting_exact"]')
    study_rules = study_links.evaluate_all("links => links.map(a => a.closest('.lesson').dataset.rule)")
    assert set(study_rules) == {"type-glyph-distinct", "state-action-labels"}
    page.locator("#open-index").click()
    page.locator("#goal").select_option("")
    query.fill("house rule")
    house = rows.filter(has=page.locator(".source-kind", has_text="House rule")).first
    expect(house).to_be_visible()
    expect(house.locator("small")).to_be_hidden()
    query.fill("time-response-tiers heuristic")
    expect(rows.locator(".source-kind")).to_contain_text("Heuristic")
    rows.locator("a").click()
    page.locator("#time-response-tiers .basis summary").press("Enter")
    expect(page.locator("#time-response-tiers .basis .source-kind")).to_contain_text("Heuristic")
    switch_domain(page, "ehr")
    page.locator("#ehr-time-response-tiers .basis summary").press("Enter")
    expect(page.locator("#ehr-time-response-tiers .basis .source-kind")).to_contain_text("Heuristic")

    switch_domain(page, "shop")
    expect(page.locator(".lesson:visible")).to_have_id("shop-time-response-tiers")
    page.locator("#open-index").click()
    page.locator("#goal").select_option("")
    for term, rid in (("Nielsen", "time-response-tiers"), ("Norman", "shape-signifiers"),
                      ("Fitts", "state-target-placement"), ("steering law", "state-target-placement"),
                      ("Gestalt", "space-common-region"), ("Jobs to Be Done", "state-task-model"),
                      ("HEART", "state-persistence"), ("satisfaction", "time-response-tiers"),
                      ("Kubovy", "space-proximity-ratio")):
        query.fill(term)
        row = rows.filter(has=page.locator(f'a[href="#shop-{rid}"]'))
        expect(row.locator("small")).to_contain_text("Rule source:")
    query.fill("pubmed.ncbi.nlm.nih.gov")
    expect(rows).to_have_count(0)
    query.fill("state-target-placement Kubovy")
    expect(rows.locator("small")).to_contain_text("Proximity diagnostic source: gestalt-proximity")
    page.locator("#goal").select_option("stable-themes")
    expect(rows).to_have_count(0)
    page.locator("#goal").select_option("")
    query.fill("space-proximity-ratio Kubovy")
    expect(rows.locator("small")).to_have_text("Rule source: gestalt-proximity")
    query.fill("space-proximity-ratio Study + Local choice")
    expect(rows.locator(".source-kind")).to_have_text("Study + Local choice")
    expect(rows.locator("small")).to_be_hidden()
    assert page.locator("#matches").evaluate("el => el.scrollWidth <= el.clientWidth")
    rows.locator("a").click()
    expect(page).to_have_url(GUIDE + "#shop-space-proximity-ratio")
    detail = page.locator("#shop-space-proximity-ratio .basis")
    summary = detail.locator("summary")
    citation = detail.get_by_role("link", name="gestalt-proximity")
    expect(citation).to_be_hidden()
    summary.press("Enter")
    expect(detail.locator(".source-kind")).to_contain_text("Study + Local choice")
    expect(detail.locator(".model .theorem > a", has_text="proximity_robust")).to_be_visible()
    expect(detail.locator(".model")).not_to_contain_text("Computed by Python:")
    expect(citation).to_be_visible()
    expect(detail.locator(".verification")).to_contain_text("Record smallest outer gap")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    citation.press("Enter")
    expect(page).to_have_url(GUIDE + "#evidence-gestalt-proximity")
    reference = page.locator(".reference:visible")
    expect(reference.get_by_role("link", name=re.compile("Kubovy"))).to_have_attribute(
        "href", "https://pubmed.ncbi.nlm.nih.gov/9520318/")
    expect(reference).to_contain_text("Limits:")
    page.go_back()
    expect(citation).to_be_focused()
    detail.get_by_role("link", name="Proximity", exact=True).press("Enter")
    expect(page).to_have_url(GUIDE + "#principle-proximity")
    expect(reference).to_contain_text("nearer peer share")
    expect(reference).to_contain_text("Diagnostic sources:")
    reference.get_by_role("link", name="gestalt-proximity").click()
    expect(page.locator("#evidence-gestalt-proximity")).to_be_in_viewport()
    page.go_back()
    expect(reference.get_by_role("link", name="gestalt-proximity")).to_be_focused()

    page.locator("#open-index").click()
    query.fill("state-action-labels HEART")
    expect(rows.locator("small")).to_contain_text("User test check source: heart-goals")
    rows.locator("a").press("Enter")
    expect(page).to_have_url(GUIDE + "#shop-state-action-labels")
    detail = page.locator("#shop-state-action-labels .basis")
    detail.locator("summary").press("Enter")
    expect(detail.locator(".model")).to_contain_text("Measured study:")
    expect(detail.locator('.theorem > a[href="#lean-trial_accounting_exact"]')).to_be_visible()
    detail.get_by_role("link", name="User test", exact=True).press("Enter")
    expect(page).to_have_url(GUIDE + "#check-user-test")
    expect(reference).to_contain_text("Specify users")
    expect(reference).to_contain_text("Check sources:")
    reference.get_by_role("link", name="heart-goals").press("Enter")
    expect(page).to_have_url(GUIDE + "#evidence-heart-goals")
    expect(reference).to_contain_text("HEART")
    expect(reference).to_contain_text("Limits:")
    page.reload()
    expect(page.locator("#evidence-heart-goals")).to_be_in_viewport()
    page.locator("#open-index").click()
    expect(query).to_have_value("state-action-labels HEART")
    expect(rows.locator("a")).to_have_attribute("href", "#shop-state-action-labels")
    page.keyboard.press("Escape")
    page.go_back()
    expect(reference.get_by_role("link", name="heart-goals")).to_be_focused()
    page.emulate_media(forced_colors="none")

    # A shared URL must not depend on the lesson or product that opened it.
    for fragment, content in (("#lean-trial_accounting_exact", "theorem trial_accounting_exact"),
                              ("#check-user-test", "User test"),
                              ("#principle-predictability", "Predictability"),
                              ("#evidence-heart-goals", "heart-goals")):
        page.goto(GUIDE + fragment)
        page.reload()
        target = page.locator(fragment)
        expect(target).to_be_in_viewport()
        expect(target).to_contain_text(content)
        expect(page.locator("#missing")).to_be_hidden()
        assert target.evaluate("""el => el.getBoundingClientRect().top >
            document.querySelector('.masthead').getBoundingClientRect().bottom""")
    page.goto(GUIDE + "#shape-edge-direction")
    detail = page.locator("#shape-edge-direction .basis")
    detail.locator("summary").press("Enter")
    expect(detail.locator(".model .theorem > a")).to_have_text(["directed_route_sound", "directed_route_reversal"])
    expect(detail).to_contain_text("tally conflations, reversals, misses and endpoint errors")
    page.goto(GUIDE + "#space-common-region")
    detail = page.locator("#space-common-region .basis")
    detail.locator("summary").press("Enter")
    expect(detail.locator('.model, a[href^="#lean-"]')).to_have_count(0)
    expect(detail.locator('a[href="#check-visual"]')).to_be_visible()
    expect(detail.locator('a[href="#evidence-common-region"]')).to_be_visible()
    expect(detail).to_contain_text("which control each label describes")
    expect(detail.get_by_text("One way to fix it:", exact=True)).to_be_visible()


def review(page):
    page.goto(REVIEW)
    cases = page.locator('section[id^="case-"]:visible')
    prompts = page.locator("#brief ol li:visible")
    expect(cases).to_have_count(3)
    expect(prompts).to_have_count(4)
    questions = prompts.all_inner_texts()
    for case in "abc":
        page.goto(REVIEW + "#only-" + case)
        for media in ("screen", "print"):
            page.emulate_media(media=media)
            expect(cases).to_have_id("case-" + case)
            expect(cases.locator(".views")).to_be_visible()
            expect(prompts).to_have_text(questions)
            expect(page.locator("a:visible")).to_have_count(0)


def practice(page):
    page.goto(TRIAL)
    swap = page.locator("#reorder")
    expect(swap).to_be_hidden()
    page.goto("about:blank")  # Load practice as a new document, not a hash change.
    page.goto(TRIAL + "#practice")
    fixed = ["Orders / ID", "Ledger / Reference"]
    total, sales, returns = "Orders / Total", "Ledger / Sales / Amount", "Ledger / Returns / Amount"
    paths = page.locator("#inputs .path:visible")
    connections = page.locator("#connections dd:visible")
    page.get_by_role("button", name="Connect from " + total).click()
    page.get_by_role("button", name="Connect to " + sales).click()
    expect(paths).to_have_text([fixed[1], returns, sales])
    expect(connections).to_have_text(fixed + [total, sales])
    swap.click()
    for view in ("#text", "#canvas"):
        page.locator(view).click()
        expect(page.locator(view)).to_have_attribute("aria-pressed", "true")
        expect(paths).to_have_text([fixed[1], sales, returns])
        expect(page.locator("#inputs .state:visible")).to_have_text(["Fixed", "Connected", "Available"])
        expect(connections).to_have_text(fixed + [total, sales])
    page.locator("#undo").click()
    expect(connections).to_have_text(fixed)
    expect(page.locator("#undo")).to_be_disabled()

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def inspect(source, target, flag):
        row = button(f"{source} {target} {flag} Inspect")
        expect(row).to_have_accessible_description(f"From {source} to {target}")
        expect(row).to_have_attribute("aria-pressed", "false")
        for pressed in ("true", "false"):
            row.click()
            expect(row).to_have_attribute("aria-pressed", pressed)
            expect(row.locator(".inspect")).to_have_text("Inspect", use_inner_text=True)
        return row

    page.goto((ROOT / "examples/trial-y.html").as_uri())
    expect(button(fixed[0] + " text output")).to_be_disabled()
    expect(button(fixed[1] + " text input")).to_be_disabled()
    inspect(*fixed, "Fixed")
    button(total + " money output").click()
    button(sales + " money input").click()
    first = inspect(total, sales, "Latest")
    tax = "Orders / Tax"
    button(tax + " money output").click()
    button(returns + " money input").click()
    expect(button(f"{total} {sales} Inspect")).to_have_accessible_description(f"From {total} to {sales}")
    inspect(tax, returns, "Latest")
    page.locator("#undo").click()
    expect(first).to_be_visible()
    expect(page.get_by_role("status")).to_contain_text(f"Latest connection: {total} to {sales}")

    viewport = page.viewport_size
    page.set_viewport_size({"width": 320, "height": 720})
    page.goto((ROOT / "examples/counterexample.html").as_uri())
    routes = page.get_by_role("navigation", name="Working examples")
    for route in ("A", "B"):
        link = routes.get_by_role("link", name=f"Working route {route}", exact=True)
        box = link.bounding_box()
        assert box and min(box["width"], box["height"]) >= LIMITS["touch_px"], (route, box)
    page.set_viewport_size(viewport)


def route_motion(page):
    clock = page.context.new_cdp_session(page)
    clock.send("Animation.enable")
    clock.send("Animation.setPlaybackRate", {"playbackRate": 0.1})
    fixed = re.compile(r"ID[\s\S]*Reference")
    added = re.compile(r"Total[\s\S]*Amount")
    for route, source, target, selector in (
        ("a", "#total", "#amount", "#links li"),
        ("b", "#o2", "#o2-i2", '[aria-labelledby="saved"] ul li'),
    ):
        page.emulate_media(reduced_motion="no-preference", forced_colors="none")
        page.goto((ROOT / f"examples/route-{route}.html").as_uri())
        rows = page.locator(selector)
        expect(rows).to_have_text([fixed])
        if route == "a":
            saved = page.locator("#order-id .verb, #reference .verb")
            # A different output's compatibility must not relabel the saved link.
            page.locator(source).click()
            expect(saved).to_have_text(["Fixed", "Fixed"])
            page.locator("#cancel").click()
            expect(saved).to_have_text(["Fixed", "Fixed"])
        for control in (source, target, "#connect"):
            page.locator(control).click()
            if route == "a":
                expect(saved).to_have_text(["Fixed", "Fixed"])
        page.wait_for_function("""selector => document.querySelector(selector).getAnimations()
            .some(a => a.effect.getComputedTiming().progress >= .25)""",
            arg=selector + ":last-child .arrow")
        assert rows.last.locator(".arrow").evaluate("""arrow => {
            const animations = document.getAnimations();
            return animations.length === 1 && animations[0].effect.target === arrow;
        }"""), route
        page.emulate_media(reduced_motion="reduce")
        assert page.evaluate("document.getAnimations().length === 0"), route
        expect(rows).to_have_text([fixed, added])
        page.locator("#undo").click()
        expect(rows).to_have_text([fixed])
        if route == "a":
            expect(saved).to_have_text(["Fixed", "Fixed"])

    clock.send("Animation.setPlaybackRate", {"playbackRate": 1})
    clock.detach()
    page.emulate_media(reduced_motion="null", forced_colors="null")


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        errors = []
        page = browser.new_page(offline=True)
        page.on("pageerror", lambda error: errors.append(error))
        page.set_default_timeout(3000)
        practice(page)
        route_motion(page)
        orders = reading_order(page)
        rules_page(page)
        guide(page)
        guide_entry(page, orders)
        contexts(page, orders)
        levels(page, orders)
        scopes(page)
        basis(page)
        variants(page, orders)
        compact_toolbar(page, orders)
        touch = browser.new_page(offline=True, has_touch=True)
        touch.on("pageerror", lambda error: errors.append(error))
        touch.set_default_timeout(3000)
        compact_toolbar(touch, orders, touch=True)
        touch.close()
        motion(page)
        plain = browser.new_page(offline=True, java_script_enabled=False)
        rules_page(plain)
        directories(plain)
        plain.goto(GUIDE + "?find=rules#state-search-semantics")
        expect(plain).to_have_title(re.compile("Example reader.*DesignVerify"))
        expect(plain.locator("#state-search-semantics h2")).to_be_in_viewport()
        expect(plain.locator("#time-response-tiers")).to_be_visible()
        expect(plain.locator("#open-index")).to_be_hidden()
        expect(plain.locator(".steps")).to_be_hidden()
        expect(plain.locator("dialog:visible, select:visible")).to_have_count(0)
        expect(plain.get_by_role("link", name="Demos", exact=True)).to_be_visible()
        # Practice follows the check in the article's native keyboard order, even without the reader.
        plain.locator("#state-consequences .basis summary").focus()
        plain.keyboard.press("Tab")
        expect(plain.locator("#state-consequences .try-demo")).to_be_focused()
        plain.keyboard.press("Enter")
        expect(plain).to_have_url((ROOT / "examples/ehr.html").as_uri() + "?from=state-consequences")
        plain.go_back()
        expect(plain.locator("#screen-link")).to_have_attribute("href", "#ehr-screen-economy")
        opening = plain.locator(".domains a").first
        expect(opening).to_have_attribute("href", "#ehr-type-qualified-names")
        opening.press("Enter")
        expect(plain.locator("#ehr-type-qualified-names h2")).to_be_in_viewport()
        plain.locator('.domains a[data-domain="shop"]').click()
        expect(plain.locator("#shop-type-qualified-names h2")).to_be_in_viewport()
        expect(plain.locator('#shop-type-qualified-names .other-products a[href="#type-qualified-names"]')).to_be_visible()
        plain.goto(GUIDE + "#studio-type-qualified-names")
        expect(plain.locator("#studio-type-qualified-names h2")).to_be_in_viewport()
        expect(plain.locator("#studio-type-qualified-names .product")).to_be_visible()
        name_basis(plain.locator("#studio-type-qualified-names"))
        detail = plain.locator("#studio-type-qualified-names .basis")
        for kind in ("check", "principle"):
            link = detail.locator(f'a[href^="#{kind}-"]').first
            fragment = link.get_attribute("href")
            title = link.inner_text()
            link.press("Enter")
            expect(plain).to_have_url(GUIDE + fragment)
            expect(plain.locator(fragment)).to_be_in_viewport()
            expect(plain.locator(fragment)).to_have_text(title)
            expect(plain.locator(".reference:visible p").first).to_be_in_viewport()
            plain.go_back()
            expect(link).to_be_visible()
        expect(plain.locator(".reference:visible")).to_have_count(0)
        journeys = plain.locator(".journey").count()
        expect(plain.locator(".screen .sample:visible")).to_have_count(plain.locator(".screen").count() * 2)
        expect(plain.locator(".journey .sample:visible")).to_have_count(journeys * 5)
        expect(plain.locator(".replay:visible")).to_have_count(0)
        plain.goto(GUIDE + "#journeys")
        expect(plain.locator("#journeys h2")).to_be_in_viewport()
        expect(plain.locator("#journeys a:visible")).to_have_count(journeys)
        plain.locator('#journeys a[href="#studio-journey-motion"]').click()
        expect(plain.locator("#studio-journey-motion h2")).to_be_in_viewport()
        plain.locator('#studio-journey-motion a[href="#journeys"]').press("Enter")
        expect(plain.locator("#journeys h2")).to_be_in_viewport()
        for anchor in ("ehr-journey", "journey", "shop-journey", "studio-journey", "journey-change", "shop-journey-handoff"):
            plain.goto(GUIDE + "#" + anchor)
            expect(plain.locator(f"#{anchor} h2")).to_be_in_viewport()
        source = plain.locator("#studio-journey .journey-source").first
        source.locator("summary").click()
        link = source.locator(".journey-rule")
        target = link.get_attribute("href")
        link.click()
        expect(plain.locator(target + " h2")).to_be_in_viewport()
        plain.goto(GUIDE + "#shop-screen-restraint")
        expect(plain.locator("#shop-screen-restraint h2")).to_be_in_viewport()
        source = plain.locator("#shop-screen-restraint .screen-source")
        source.locator("summary").press("Space")
        expect(source.locator(".principle").first).to_be_visible()
        link = source.locator(".journey-rule").first
        target = link.get_attribute("href")
        link.click()
        expect(plain.locator(target + " h2")).to_be_in_viewport()
        viewport = plain.viewport_size
        artwork(plain)
        plain.set_viewport_size({"width": 320, "height": 720})
        artwork(plain)
        for domain, anchor in BOOKMARKS:
            plain.goto(GUIDE + "#" + anchor)
            expect(plain.locator(f"#{anchor} .kicker .product")).to_have_text(DOMAINS[domain])
            expect(plain.locator(f"#{anchor} h2")).to_be_in_viewport()
        plain.goto(GUIDE + "#shop-state-target-size--mixed-input")
        expect(plain.locator("#shop-state-target-size--mixed-input h2")).to_be_in_viewport()
        plain.locator('#shop-state-target-size--mixed-input .variants a[href="#shop-state-target-size--inline-link"]').press("Enter")
        expect(plain.locator("#shop-state-target-size--inline-link h2")).to_be_in_viewport()
        expect(plain.locator("#shop-state-target-size--inline-link .rule-id")).to_have_text("state-target-size")
        plain.locator("#shop-state-target-size--inline-link .rule-id").press("Enter")
        expect(plain.locator("#rule-state-target-size")).to_be_focused()
        plain.goto(GUIDE + "#ehr-shape-icons")
        plain.locator(f'#ehr-shape-icons .variants a[href="#{COMPACT_TOOLBAR}"]').press("Enter")
        compact = plain.locator("#" + COMPACT_TOOLBAR)
        expect(compact.locator("h2")).to_be_in_viewport()
        expect(compact.locator(".do .sample")).to_contain_text("Show completed", use_inner_text=True)
        expect(compact.locator(".toolbar-demo button")).to_be_hidden()
        for anchor in ("ehr-time-motion", "time-motion", "shop-time-motion", "studio-time-motion"):
            plain.goto(GUIDE + "#" + anchor)
            lesson = plain.locator("#" + anchor)
            expect(lesson.locator("figure.do .sample")).to_be_visible()
            expect(lesson.locator("figure.avoid .sample")).to_be_visible()
            expect(lesson.locator(".motion-demo button")).to_be_hidden()
        plain.set_viewport_size(viewport)
        review(plain)
        browser.close()
        assert not errors, errors


if __name__ == "__main__":
    main()
