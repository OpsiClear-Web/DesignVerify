// Roboto if it's here in time. Otherwise Arial, made as wide and as high, for the whole visit: either way nothing moves.
// site.css hides the page until then, but for no more than a second if this file doesn't come.
{
  const root = document.documentElement, { mono } = document.currentScript.dataset, now = performance.now();
  const sheet = document.querySelector('link[href$="site.css"]');
  const decide = font => { root.dataset.font ??= font; };
  // On a slow line, a second after opening the page is all it gets. Elsewhere a busy computer is what takes time, so be patient.
  const slow = performance.getEntriesByType('navigation')[0]?.responseStart > 400;
  setTimeout(decide, slow ? 1000 - now : 1000, 'arial');
  // From here on the timer above ends the wait, not site.css. If that may have ended it already, the page is showing.
  const wait = document.getAnimations().find(({ animationName }) => animationName === 'site-wait');
  if (wait ? now - (wait.startTime ?? now) > 900 : sheet.sheet && document.querySelector('.site')) decide('arial');
  else root.style.setProperty('--font-wait', '3s');
  // Load it even when it's too late, for the next page. Code that can't be seen at first is worth no wait: data-mono="later".
  const get = (...fonts) => Promise.all(fonts.map(font => document.fonts.load(font)));
  const load = () => {
    get('400 1em Roboto', '700 1em Roboto', '900 1em Roboto', ...mono === '' ? ['1em "Roboto Mono"'] : []).then(() => decide('roboto'), () => decide('arial'));
    if (mono === 'later') get('1em "Roboto Mono"').catch(() => {});
  };
  if (sheet.sheet) load();
  else sheet.addEventListener('load', load);
}
