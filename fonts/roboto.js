// Show the page in Roboto if it's here within a second. Otherwise in Arial, made as wide and as high, for the whole visit:
// either way nothing moves. This stands in each page itself, after site.css, so that no other file can hold it back.
{
  const root = document.documentElement;
  const fonts = ['400 1em Roboto', '700 1em Roboto', '900 1em Roboto'];
  if ('mono' in document.currentScript.dataset) fonts.push('1em "Roboto Mono"');
  const show = font => { root.dataset.font ||= font; };
  root.dataset.font = '';
  // On a slow line, a second after opening the page is all it gets. Elsewhere a busy computer is what takes time, so be patient.
  // Judge the line by how long the server takes to answer. Looking up its address can take seconds on a fast line.
  const visit = performance.getEntriesByType('navigation')[0];
  const slow = visit?.responseStart - visit?.requestStart > 400;
  setTimeout(show, slow ? 1000 - performance.now() : 1000, 'arial');
  // When it's too late, this still puts it in the browser's cache for the next page.
  Promise.all(fonts.map(font => document.fonts.load(font))).then(() => show('roboto'), () => show('arial'));
}
