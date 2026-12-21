(() => {
  const params = new URLSearchParams(location.search);
  const sources = params.getAll('from');
  if (sources.length !== 1) return;
  const from = sources[0];
  // Only guide section IDs, including the optional product and example variant.
  const section = /^(?:(?:ehr|shop|studio)-)?(?:journey(?:-[a-z0-9]+)*|(?:screen|type|color|space|shape|depth|time|state)(?:-[a-z0-9]+)+(?:--[a-z0-9]+(?:-[a-z0-9]+)*)?)$/;
  if (!section.test(from)) return;
  const products = params.getAll('product');
  const filter = products.length === 1 && ['ehr', 'rail', 'shop', 'studio'].includes(products[0])
    ? `product=${products[0]}` : '';

  function updateLinks(root) {
    for (const link of root.querySelectorAll('a[data-return]')) {
      link.setAttribute('href', `../views/examples.html${filter ? '?' + filter : ''}#${from}`);
      link.textContent = 'Back to lesson';
    }
    for (const link of root.querySelectorAll('a[data-practice]')) {
      const [page, fragment] = link.getAttribute('href').split('#');
      link.setAttribute('href', `${page}?from=${from}${filter ? '&' + filter : ''}${fragment ? '#' + fragment : ''}`);
    }
  }

  updateLinks(document);
  // Trial X can mount its practice navigation after a same-page hash change.
  const nav = document.querySelector('template[data-practice-nav]');
  if (nav) updateLinks(nav.content);
})();
