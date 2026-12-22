(() => {
  'use strict';
  const art = document.getElementById('art');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  // Motion that starts by itself must end within five seconds, or it needs a pause control.
  const ENTRANCE = 4.5;
  const START = 30;
  const REST = 42;
  // How far each control point of a strand sways, in viewBox units. The meeting point stays put.
  const SWAY = [0, 0, 5, 9, 7, 16, 5, 20, 5, 18, 0, 13];

  // The markup holds the shape at rest: M x y C x y x y x y S x y x y.
  const strands = Array.from(art.querySelectorAll('.art-silk'), (silk, side) => {
    const paths = Array.from(silk.querySelectorAll('path'));
    const shapes = paths.map(path => path.getAttribute('d').match(/[\d.]+/g).map(Number));
    const core = shapes[shapes.length >> 1];
    return paths.map((path, i) => ({ path, side, core, rest: shapes[i], order: i / (paths.length - 1) }));
  }).flat();

  const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
  const smooth = t => t * t * (3 - 2 * t);

  function draw(progress, wave, time) {
    for (const { path, side, core, rest, order } of strands) {
      // Strands leave the core one after another.
      const spread = smooth(clamp(progress * 1.7 - order * .7, 0, 1));
      const v = rest.map((end, k) => {
        const phase = time * 1.7 - k * .55 + order * 2.6 + side * 1.9;
        const sway = Math.sin(phase) + .45 * Math.sin(phase * 1.73 + order * 4);
        return (core[k] + (end - core[k]) * spread + wave * SWAY[k] * sway).toFixed(1);
      });
      path.setAttribute('d', `M${v[0]} ${v[1]}C${v[2]} ${v[3]} ${v[4]} ${v[5]} ${v[6]} ${v[7]}S${v[8]} ${v[9]} ${v[10]} ${v[11]}`);
    }
  }

  let frame = 0;
  let began, last;
  let point = REST;
  let target = REST;
  let energy = 0;
  let pointerX;

  function tick(now) {
    const dt = Math.min(.05, (now - last) / 1000);
    last = now;
    const time = (now - began) / 1000;
    const progress = clamp(time / ENTRANCE, 0, 1);
    energy *= Math.exp(-1.6 * dt);
    if (energy < .004) energy = 0;
    point += (target - point) * (1 - Math.exp(-2.6 * dt));
    if (Math.abs(target - point) < .02) point = target;
    draw(progress, Math.sin(Math.PI * progress) + energy, time);
    art.style.setProperty('--point', `${point.toFixed(2)}%`);
    frame = progress < 1 || energy || point !== target ? requestAnimationFrame(tick) : 0;
  }
  function run() {
    if (frame) return;
    last = performance.now();
    frame = requestAnimationFrame(tick);
  }
  function enter() {
    began = performance.now();
    point = START;
    target = REST;
    energy = 0;
    draw(0, 0, 0);
    run();
  }
  function stop() {
    cancelAnimationFrame(frame);
    frame = 0;
    point = target = REST;
    draw(1, 0, 0);
    art.style.removeProperty('--point');
  }

  // After the entrance the lines move only when the pointer does.
  art.addEventListener('pointermove', event => {
    if (reduced.matches) return;
    const { left, width } = art.getBoundingClientRect();
    target = clamp((event.clientX - left) / width * 100, 28, 60);
    energy = Math.min(.8, energy + Math.abs(event.clientX - (pointerX ?? event.clientX)) / 500);
    pointerX = event.clientX;
    run();
  });
  function release() {
    pointerX = undefined;
    if (reduced.matches) return;
    target = REST;
    run();
  }
  art.addEventListener('pointerleave', release);
  art.addEventListener('pointercancel', release);

  let visible = false;
  new IntersectionObserver(entries => {
    const shown = entries.at(-1).isIntersecting;
    if (shown === visible) return;
    visible = shown;
    if (visible && !reduced.matches) enter();
    else stop();
    art.classList.add('ready');
  }).observe(art);
  reduced.addEventListener('change', () => {
    if (visible && !reduced.matches) enter();
    else stop();
  });
})();
