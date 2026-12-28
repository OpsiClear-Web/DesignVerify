(() => {
  'use strict';
  const art = document.getElementById('art');
  const toggle = document.getElementById('art-toggle');
  const ink = document.getElementById('ink');
  const controls = document.querySelectorAll('a, button, input');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const ENTRANCE = 4.5;
  const START = 30;
  const REST = 42;
  const WAVE = .8;
  const DOUBLE_PRESS = 500; // The usual double-click time, in ms.
  // How far each control point of a strand sways, in viewBox units. The meeting point stays put.
  const SWAY = [0, 0, 5, 9, 7, 16, 5, 20, 5, 18, 0, 13];

  // The markup holds the shape at rest: M x y C x y x y x y S x y x y.
  const strands = Array.from(art.querySelectorAll('.art-silk'), (silk, side) => {
    const paths = Array.from(silk.querySelectorAll('path'));
    const shapes = paths.map(path => path.getAttribute('d').match(/[\d.]+/g).map(Number));
    const core = shapes[shapes.length >> 1];
    return paths.map((path, i) => ({ path, side, core, rest: shapes[i], order: i / (paths.length - 1) }));
  }).flat();

  // Coming back or reloading restores the page as it was left. A link to it starts afresh.
  const arrival = performance.getEntriesByType('navigation')[0]?.type;
  const left = arrival === 'reload' || arrival === 'back_forward' ? window.practiceState?.load() : null;
  if (left) {
    ink.value = left.ink;
    ink.dispatchEvent(new Event('input'));
    if (arrival === 'back_forward') controls[left.focus]?.focus({ preventScroll: true });
  }
  addEventListener('pagehide', () => window.practiceState?.save({
    ink: ink.value, paused, focus: Array.prototype.indexOf.call(controls, document.activeElement)
  }));

  const clamp = value => Math.min(1, Math.max(0, value));
  const smooth = t => t * t * (3 - 2 * t);

  function draw(progress, wave, time) {
    for (const { path, side, core, rest, order } of strands) {
      // Strands leave the core one after another.
      const spread = smooth(clamp(progress * 1.7 - order * .7));
      const v = rest.map((end, k) => {
        const phase = time * 1.1 - k * .55 + order * 2.6 + side * 1.9;
        const sway = Math.sin(phase) + .45 * Math.sin(phase * 1.73 + order * 4);
        return (core[k] + (end - core[k]) * spread + wave * SWAY[k] * sway).toFixed(1);
      });
      path.setAttribute('d', `M${v[0]} ${v[1]}C${v[2]} ${v[3]} ${v[4]} ${v[5]} ${v[6]} ${v[7]}S${v[8]} ${v[9]} ${v[10]} ${v[11]}`);
    }
  }

  let frame = 0;
  let time = 0;
  let last;
  let visible = false;
  let paused = left?.paused ?? false;
  // A drawing that already shows moves on from there. It doesn't fold up to open again.
  const open = paused || getComputedStyle(art.querySelector('.art-silk')).visibility === 'visible';

  function tick(now) {
    // A paused or hidden drawing resumes where it stopped.
    time += Math.min(50, now - last) / 1000;
    last = now;
    const progress = clamp(time / ENTRANCE);
    draw(open ? 1 : progress, WAVE * smooth(progress), time);
    if (!open && time < ENTRANCE + .1) {
      art.style.setProperty('--point', `${(START + (REST - START) * smooth(progress)).toFixed(2)}%`);
    }
    frame = requestAnimationFrame(tick);
  }
  function update() {
    cancelAnimationFrame(frame);
    // A still drawing needs no button. If that one has the focus, the next control takes it.
    if (reduced.matches && document.activeElement === toggle) {
      document.querySelector('.landing-links a').focus({ preventScroll: true });
    }
    toggle.hidden = reduced.matches;
    toggle.title = paused ? 'Play motion' : 'Pause motion';
    toggle.setAttribute('aria-label', toggle.title);
    toggle.setAttribute('aria-pressed', String(paused));
    if (reduced.matches) {
      draw(1, 0, 0);
      art.style.removeProperty('--point');
    } else if (visible && !paused) {
      last = performance.now();
      tick(last);
    }
  }

  // The drawing is its own pause control: motion that never ends needs one.
  let pressed = -Infinity;
  toggle.addEventListener('click', event => {
    // The rest of a double press must not undo the first.
    const again = event.timeStamp - pressed < DOUBLE_PRESS;
    pressed = event.timeStamp;
    if (again) return;
    paused = !paused;
    update();
  });
  reduced.addEventListener('change', update);
  new IntersectionObserver(entries => {
    visible = entries.at(-1).isIntersecting;
    update();
    art.classList.add('ready');
  }).observe(art);
})();
