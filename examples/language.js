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

  function normalize(text) {
    return text.normalize('NFKC').toLowerCase().trim();
  }

  function prepareTerm(article) {
    const heading = article.querySelector('h3');
    const title = heading.textContent.trim();
    const key = normalize(title);
    const definitions = Array.from(article.querySelectorAll('p'), p => p.textContent);
    const index = `${key} ${article.id} ${normalize(definitions.join(' '))}`;

    const art = article.querySelector('svg');
    const permalink = document.createElement('a');
    permalink.className = 'permalink';
    permalink.href = `#${article.id}`;
    art.replaceWith(permalink);
    permalink.append(art);

    const name = document.createElement('span');
    name.id = `term-title-${article.id}`;
    name.append(heading.firstChild);
    const brief = document.createElement('a');
    brief.className = 'use-term';
    brief.href = `preferences.html?term=${encodeURIComponent(title)}`;
    heading.lang = 'en';
    heading.append(name, brief);
    heading.setAttribute('aria-labelledby', name.id);
    article.setAttribute('aria-labelledby', name.id);
    article.tabIndex = -1;
    return { article, title, key, index, permalink, brief };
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
    const terms = Array.from(section.querySelectorAll('article[id]'), prepareTerm);
    return { section, link, back, terms };
  });
  lessons.remove();
  const total = chapters.reduce((sum, chapter) => sum + chapter.terms.length, 0);
  let destination;

  function filter() {
    const query = normalize(search.value);
    const words = query ? query.split(/\s+/) : [];
    let matches = 0;
    let first;
    let exact;
    for (const { section, link, terms } of chapters) {
      const before = matches;
      for (const { article, key, index } of terms) {
        const hidden = words.some(word => !index.includes(word));
        if (article.hidden !== hidden) article.hidden = hidden;
        if (hidden) continue;
        matches++;
        first ??= article;
        if (key === query || article.id === query) exact = article;
      }
      section.hidden = link.hidden = matches === before;
    }
    destination = exact || first;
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
      for (const { title, permalink, brief } of terms) {
        permalink.setAttribute('aria-label', chinese ? `直达链接：${title}` : `Permalink: ${title}`);
        brief.lang = main.lang;
        brief.textContent = chinese ? '用于偏好说明' : 'Use in brief';
        brief.setAttribute('aria-label', chinese ? `用于偏好说明：${title}` : `Use in brief: ${title}`);
      }
    }
    filter();
  }

  function linkedEntry() {
    return document.getElementById(location.hash.slice(1))?.closest('article[id], .chapter');
  }

  function clearSearch() {
    search.value = '';
    filter();
  }

  function followLink() {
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
