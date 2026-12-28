// One wheel turn, trackpad swipe or page key glides one screen. CSS snapping alone scrolls
// first and corrects afterwards; it still handles touch and the scrollbar.
(() => {
  'use strict';
  const root = document.documentElement;
  const style = getComputedStyle(root);
  const stops = document.querySelectorAll('.landing, #chart-check, .closing');
  const REPEAT = 450; // ms before one long gesture can take another step
  const PAUSE = 200; // ms between two turns of a mouse wheel
  const REST = 600; // ms without events that ends a trackpad gesture. A busy browser can hold them back for less.
  const SETTLE = 100; // ms in which steps of an earlier scroll can still arrive
  const STEP = 12; // px of wheel travel that counts as intent

  let fits = false;
  let free = false; // after an arrow key, until the next glide
  let frame = 0;
  let goal;
  let began = -Infinity;

  // The page's top, not the shared bar's lower edge, starts the first screen.
  const screens = () => Array.from(stops, (stop, i) => i && stop.getBoundingClientRect().top + scrollY);

  // Without stops, the page scrolls as usual: in a small window, with reduced motion, zoomed in,
  // or with a screen too tall to show at once.
  function update(keep = false) {
    const edges = [...screens(), root.scrollHeight];
    fits = visualViewport.scale < 1.01 && style.getPropertyValue('--glide') !== ''
      && edges.every((edge, i) => !i || edge - edges[i - 1] < innerHeight + 1);
    // Switching the stops on between two screens would throw the page to one of them. Until the page
    // has loaded, the browser may still bring back an earlier place.
    const rests = document.readyState === 'complete' && edges.some(edge => Math.abs(edge - scrollY) < 2);
    root.classList.toggle('stops', fits && !free && (rests || keep && root.classList.contains('stops')));
  }
  // While the window changes, stops that are on hold their screen.
  visualViewport.addEventListener('resize', () => update(true));
  new ResizeObserver(() => update(true)).observe(document.body);
  addEventListener('load', () => update());
  if ('onscrollend' in window) {
    addEventListener('scrollend', () => { if (!frame) update(); });
  } else {
    let scrollTimer = 0;
    addEventListener('scroll', () => {
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(() => { if (!frame) update(); }, 150);
    }, { passive: true });
  }

  // The stylesheet gives the glide no time in a small window or with reduced motion.
  const duration = () => fits ? parseFloat(style.getPropertyValue('--glide')) : NaN;

  function finish() {
    cancelAnimationFrame(frame);
    frame = 0;
    goal = undefined;
    free = false;
    update();
    root.style.scrollSnapType = '';
  }

  function glide(top) {
    cancelAnimationFrame(frame);
    // Tab may have started a scroll of the browser's own. This ends it, but its last steps can still arrive.
    scrollTo({ top: scrollY, behavior: 'instant' });
    let from;
    const length = duration();
    const curve = new KeyframeEffect(null, null, {
      duration: length, easing: style.getPropertyValue('--site-ease') || 'ease', fill: 'both'
    });
    const clock = new Animation(curve);
    let set;
    goal = top;
    began = performance.now();
    root.style.scrollSnapType = 'none';
    const move = now => {
      from ??= scrollY;
      // A link or scrollbar drag that moves the page takes over.
      if (now - began > SETTLE && Math.abs(scrollY - set) > 2) return finish();
      // Turning on reduced motion, or zooming in, ends the glide at once.
      const time = duration() ? Math.max(0, now - began) : length;
      clock.currentTime = time;
      scrollTo({ top: from + (top - from) * curve.getComputedTiming().progress, behavior: 'instant' });
      set = scrollY;
      if (time < length) frame = requestAnimationFrame(move);
      else finish();
    };
    frame = requestAnimationFrame(move);
  }

  // Where one step goes, or undefined at either end.
  function target(direction) {
    const at = goal ?? scrollY;
    return direction > 0 ? screens().find(top => top > at + 1) : screens().findLast(top => top < at - 1);
  }

  let sum = 0; // -Infinity once this gesture has taken its step
  let sign = 0;
  let size = 0;
  let low = 0; // least travel since the step
  let last = -Infinity;
  addEventListener('wheel', event => {
    if (!duration() || event.defaultPrevented || event.ctrlKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return;
    const now = event.timeStamp;
    const gap = now - last;
    // Some browsers count wheel travel in lines or pages.
    const unit = [1, 16, innerHeight][event.deltaMode];
    const travel = Math.abs(event.deltaY) * unit;
    const settled = now - began > REPEAT;
    low = settled ? Math.min(low, travel) : travel;
    // Mouse notches repeat at one size. Trackpad momentum slows down, until a new swipe speeds it up.
    // A busy browser merges events, so compare the travel in one frame.
    const repeats = travel === size;
    const notch = repeats && (event.deltaMode === 1 || (event.deltaMode === 0 && (typeof event.wheelDeltaY === 'number' ? event.wheelDeltaY % 120 === 0 : Math.abs(event.deltaY) >= 100 && Math.abs(event.deltaY) % 10 === 0)));
    const swipe = travel * 16 / Math.max(16, gap) > Math.max(20, 3 * low);
    const direction = Math.sign(event.deltaY);
    // One step per gesture: after it, trackpad momentum adds up to nothing. Turning back is a new gesture.
    if (gap > (repeats ? PAUSE : REST) || direction !== sign || (sum === -Infinity && settled && (notch || swipe))) sum = 0;
    last = now;
    size = travel;
    sign = direction;
    const top = target(direction);
    if (!event.cancelable || (top === undefined && !frame)) return;
    event.preventDefault();
    if (top === undefined) return;
    sum += travel;
    if (sum < STEP) return;
    sum = -Infinity;
    glide(top);
  }, { passive: false });

  addEventListener('keydown', event => {
    if (!duration() || event.defaultPrevented) return;
    const { key } = event;
    const space = key === ' ';
    if (event.target.closest(space ? 'button, a, input, summary' : 'input')) return;
    // Arrow keys scroll by line and extend a selection, so the stops let go of the page.
    if (key === 'ArrowDown' || key === 'ArrowUp') {
      if (frame) {
        const top = goal;
        finish();
        scrollTo({ top, behavior: 'instant' });
      }
      free = true;
      update();
      return;
    }
    if (event.altKey || event.ctrlKey || event.metaKey || (event.shiftKey && !space)) return;
    const down = key === 'PageDown' || (space && !event.shiftKey);
    const up = key === 'PageUp' || (space && event.shiftKey);
    if (!down && !up && key !== 'Home' && key !== 'End') return;
    const top = key === 'Home' ? 0 : key === 'End' ? root.scrollHeight - innerHeight : target(down ? 1 : -1);
    if (top === undefined && !frame) return;
    event.preventDefault();
    // A held key goes on once it has arrived.
    if (top !== undefined && !(event.repeat && frame)) glide(top);
  });

  // Tab during a glide goes to the screen that holds the focus.
  addEventListener('focusin', event => {
    if (!frame || !event.target.matches(':focus-visible')) return;
    const top = event.target.getBoundingClientRect().top + scrollY;
    glide(screens().findLast(edge => edge <= top));
  });
})();
