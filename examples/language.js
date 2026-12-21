(() => {
  const main = document.getElementById('main');
  const language = document.getElementById('glossary-language');
  const lookup = document.getElementById('lookup');
  const search = document.getElementById('term-search');
  const clear = document.getElementById('clear-search');
  const go = lookup.querySelector('[type="submit"]');
  const count = document.getElementById('result-count');
  const hint = document.getElementById('link-hint');
  const contents = document.getElementById('chapters');
  const lessons = document.getElementById('lessons');
  const dialog = document.getElementById('term-demo');
  const demoTitle = document.getElementById('demo-title');
  const definition = document.getElementById('demo-definition');
  const stage = document.getElementById('demo-stage');
  const status = document.getElementById('demo-hint');
  const previous = document.getElementById('prev-demo');
  const next = document.getElementById('next-demo');
  const reduce = document.getElementById('reduce-demo');
  const motion = matchMedia('(prefers-reduced-motion: reduce)');

  function normalize(text) {
    return text.normalize('NFKC').toLowerCase().trim();
  }

  function prepareTerm(article, chapter) {
    const heading = article.querySelector('h3');
    const title = heading.textContent.trim();
    const key = normalize(title);
    const definitions = Array.from(article.querySelectorAll('p'), p => p.textContent);
    const index = `${key} ${article.id} ${normalize(definitions.join(' '))}`;

    const art = article.querySelector('svg');
    const launcher = document.createElement('button');
    launcher.type = 'button';
    launcher.className = 'try-term';
    launcher.setAttribute('aria-haspopup', 'dialog');
    launcher.setAttribute('aria-controls', dialog.id);
    art.replaceWith(launcher);
    launcher.append(art);

    const permalink = document.createElement('a');
    permalink.className = 'permalink';
    permalink.href = `#${article.id}`;
    permalink.id = `term-title-${article.id}`;
    permalink.append(heading.firstChild);
    const brief = document.createElement('a');
    brief.className = 'use-term';
    brief.href = `preferences.html?term=${encodeURIComponent(title)}`;
    heading.lang = 'en';
    heading.append(permalink, brief);
    heading.setAttribute('aria-labelledby', permalink.id);
    article.setAttribute('aria-labelledby', permalink.id);
    article.tabIndex = -1;
    return { article, title, key, index, chapter, launcher, brief };
  }

  const chapters = Array.from(main.querySelectorAll('.chapter'), section => {
    const heading = section.querySelector('h2');
    heading.tabIndex = -1;
    const link = contents.querySelector(`[href="#${section.id}"]`);
    const lesson = lessons.querySelector(`[data-chapter="${section.id}"]`);
    heading.after(lesson);
    const back = document.createElement('a');
    back.className = 'back-search';
    back.href = '#term-search';
    section.append(back);
    const chapter = Number(heading.id.slice('heading-'.length));
    const terms = Array.from(section.querySelectorAll('article[id]'), article => prepareTerm(article, chapter));
    return { section, link, back, terms };
  });
  lessons.remove();
  const total = chapters.reduce((sum, chapter) => sum + chapter.terms.length, 0);
  const visible = [];
  let destination;
  let current;
  let loadTimer;

  function filter() {
    const query = normalize(search.value);
    const words = query ? query.split(/\s+/) : [];
    visible.length = 0;
    let exact;
    for (const { section, link, terms } of chapters) {
      const before = visible.length;
      for (const term of terms) {
        const { article, key, index } = term;
        const hidden = words.some(word => !index.includes(word));
        if (article.hidden !== hidden) article.hidden = hidden;
        if (hidden) continue;
        visible.push(term);
        if (key === query || article.id === query) exact = article;
      }
      section.hidden = link.hidden = visible.length === before;
    }
    const matches = visible.length;
    destination = exact || visible[0]?.article;
    go.disabled = contents.hidden = hint.hidden = !matches;
    clear.hidden = !search.value;
    if (main.lang === 'zh-Hans') {
      count.textContent = !matches ? '没有匹配的术语。请缩短关键词或清空搜索。'
        : query ? `找到 ${matches} 个术语，共 ${total} 个` : `共 ${total} 个术语`;
    } else {
      count.textContent = !matches ? 'No matching terms. Try a shorter phrase or clear the search.'
        : query ? `${matches} of ${total} terms` : `${total} terms`;
    }
  }

  function setLanguage() {
    main.lang = language.querySelector(':checked').value;
    const chinese = main.lang === 'zh-Hans';
    contents.setAttribute('aria-label', chinese ? '章节' : 'Chapters');
    for (const { terms, back } of chapters) {
      back.textContent = chinese ? '返回搜索' : 'Back to search';
      for (const { title, launcher, brief } of terms) {
        launcher.setAttribute('aria-label', chinese ? `试用 ${title}` : `Try ${title}`);
        brief.lang = main.lang;
        brief.textContent = chinese ? '用于偏好说明' : 'Use in brief';
        brief.setAttribute('aria-label', chinese ? `用于偏好说明：${title}` : `Use in brief: ${title}`);
      }
    }
    filter();
    if (dialog.open) showDemo(current);
  }

  const hints = {
    loading: ['Loading example…', '正在加载示例…'],
    error: ['Could not load the example. Try restarting, or close to see the illustration.', '示例加载失败。请重新开始，或关闭示例查看插图。'],
    auto: ['Watch the example or restart it.', '观看示例，或重新开始。'],
    reduced: ['Turn off “Reduce motion” for the full effect.', '取消勾选“减少动态效果”可查看完整效果。'],
    hover: ['Hover, touch or use the arrow keys.', '悬停、触摸或按方向键。'],
    move: ['Move the pointer, slide a finger or use arrow keys.', '移动指针、滑动手指或按方向键。'],
    split: ['Hover over or tap either half, or focus it and press Enter or Space.', '将指针悬停在任一侧或轻点该侧，也可用 Tab 聚焦后按回车键或空格键。'],
    bleed: ['Click or tap the image, or focus it and press Enter or Space to change its width.', '点击或轻点图片，或用 Tab 聚焦图片后按回车键或空格键，切换图片宽度。'],
    throttle: ['Move the pointer or slide a finger on the pad, or focus it and press Space or Enter repeatedly.', '在感应区移动指针或滑动手指，也可用 Tab 聚焦该区域后连按空格键或回车键。'],
    click: ['Click or tap inside the example.', '在示例中点击或轻点。'],
    tap: ['Tap inside the example.', '轻点示例。'],
    drag: ['Drag inside the example.', '在示例中拖动。'],
    swipe: ['Swipe across the example.', '在示例中滑动。'],
    scroll: ['Scroll inside the example.', '在示例中滚动。'],
    type: ['Focus the example and start typing.', '在示例中选定输入位置，开始输入。'],
    hold: ['Press and hold.', '按住不放。'],
    press: ['Press a control in the example.', '按下示例中的控件。'],
    key: ['Try the keys shown in the example.', '试试示例中标出的按键。'],
    'right-click': ['Right-click, tap, or press Shift+F10.', '点击鼠标右键、轻点屏幕或按 Shift+F10。'],
    tab: ['Press Tab to move between controls.', '按 Tab 键在控件间切换。']
  };

  function showHint(action) {
    if (action === 'auto' && reduce.checked) action = 'reduced';
    status.textContent = hints[action][main.lang === 'zh-Hans' ? 1 : 0];
  }

  function removeDemo() {
    clearTimeout(loadTimer);
    stage.replaceChildren();
  }

  function showError() {
    removeDemo();
    showHint('error');
  }

  function restartDemo() {
    const { chapter, title } = visible[current];
    const frame = document.createElement('iframe');
    frame.title = main.lang === 'zh-Hans' ? `交互示例：${title}` : `Interactive example: ${title}`;
    frame.setAttribute('aria-describedby', status.id);
    // Chrome blocks the bundled file: scripts and CSS from an opaque origin.
    // Offline, these are the same trusted local assets as the glossary itself.
    if (location.protocol !== 'file:') frame.setAttribute('sandbox', 'allow-scripts');
    frame.srcdoc = `<!doctype html>
<html lang="en" data-motion="${reduce.checked ? 'reduced' : 'full'}">
<head>
  <meta charset="utf-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="stylesheet" href="language/stage.css">
  <link rel="stylesheet" href="language/s${chapter}.css">
</head>
<body data-term="${encodeURIComponent(title)}" data-count="${total}">
  <div class="stage"></div>
  <script src="language/stage.js"></script>
  <script src="language/s${chapter}.js"></script>
</body>
</html>`;
    showHint('loading');
    clearTimeout(loadTimer);
    stage.replaceChildren(frame);
    // A missing local script cannot report its own failure.
    loadTimer = setTimeout(showError, 10000);
  }

  function showDemo(index) {
    current = index;
    const { article, title } = visible[current];
    demoTitle.textContent = title;
    definition.textContent = article.querySelector(`p[lang="${main.lang}"]`).textContent;
    const focused = document.activeElement;
    previous.disabled = current === 0;
    next.disabled = current === visible.length - 1;
    if (!dialog.open) dialog.showModal();
    else if (focused.disabled) demoTitle.focus();
    restartDemo();
  }

  main.addEventListener('click', event => {
    const launcher = event.target.closest('.try-term');
    if (!launcher) return;
    // Give the native dialog a return target even on browsers that don't focus tapped buttons.
    launcher.focus({ preventScroll: true });
    showDemo(visible.findIndex(term => term.launcher === launcher));
  });
  previous.addEventListener('click', () => showDemo(current - 1));
  next.addEventListener('click', () => showDemo(current + 1));
  document.getElementById('restart-demo').addEventListener('click', restartDemo);
  reduce.addEventListener('change', restartDemo);
  reduce.checked = motion.matches;
  motion.addEventListener('change', () => {
    if (reduce.checked === motion.matches) return;
    reduce.checked = motion.matches;
    if (dialog.open) restartDemo();
  });

  document.getElementById('close-demo').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const { left, top, right, bottom } = dialog.getBoundingClientRect();
    if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) dialog.close();
  });
  dialog.addEventListener('close', () => {
    if (!dialog.open) removeDemo();
  });
  window.addEventListener('message', event => {
    const frame = stage.firstElementChild;
    if (!dialog.open || !frame || event.source !== frame.contentWindow) return;
    const { type, hint } = event.data;
    if (type === 'language-close') dialog.close();
    if (type === 'language-error') showError();
    if (type === 'language-ready') {
      clearTimeout(loadTimer);
      showHint(hint);
    }
  });

  function linkedEntry() {
    return document.getElementById(location.hash.slice(1))?.closest('article[id], .chapter');
  }

  function clearSearch() {
    search.value = '';
    filter();
  }

  function followLink() {
    if (dialog.open) dialog.close();
    const entry = linkedEntry();
    if (!entry) return;
    // The browser cannot scroll to an anchor hidden by the current search.
    if (entry.hidden) clearSearch();
    const focus = entry.matches('.chapter') ? entry.querySelector('h2') : entry;
    focus.focus({ preventScroll: true });
    entry.scrollIntoView();
  }

  language.addEventListener('change', setLanguage);
  search.addEventListener('input', () => {
    // Leave the previous term reachable with Back, without putting search text in the URL.
    if (linkedEntry()) history.pushState(null, '', '#term-search');
    filter();
  });
  clear.addEventListener('click', () => {
    clearSearch();
    search.focus();
  });
  lookup.addEventListener('submit', event => {
    event.preventDefault();
    if (!destination) return;
    if (location.hash === `#${destination.id}`) followLink();
    else location.hash = destination.id;
  });
  window.addEventListener('hashchange', followLink);
  language.hidden = lookup.hidden = false;
  setLanguage();
  followLink();
})();
