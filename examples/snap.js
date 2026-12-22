// One wheel turn, trackpad swipe or page key glides one screen. CSS snapping alone scrolls
// first and corrects afterwards; it still handles touch, the scrollbar and pages without this script.
(() => {
  'use strict';
  const root = document.documentElement;
  const stops = document.querySelectorAll('.landing, #chart-check, .closing');
  const enabled = matchMedia('(min-width: 60rem) and (min-height: 42rem) and (prefers-reduced-motion: no-preference)');
  const GLIDE = 800; // ms
  const REPEAT = 450; // ms before another gesture can take over from the glide
  const PAUSE = 200; // ms without wheel events that ends a gesture
  const STEP = 12; // px of wheel travel that counts as intent
  const TALL = 60; // px of hidden content worth scrolling to before moving on

  let frame = 0;
  let goal;
  let began = -Infinity;
  function glide(top) {
    cancelAnimationFrame(frame);
    const from = scrollY;
    let set = from;
    goal = top;
    began = performance.now();
    root.style.scrollSnapType = 'none';
    const move = now => {
      const t = Math.min(1, Math.max(0, now - began) / GLIDE);
      // A link, key or scrollbar drag that moves the page takes over.
      const taken = Math.abs(scrollY - set) > 2;
      if (!taken) {
        scrollTo({ top: from + (top - from) * (1 - (1 - t) ** 4), behavior: 'instant' });
        set = scrollY;
      }
      if (t < 1 && !taken) {
        frame = requestAnimationFrame(move);
      } else {
        frame = 0;
        goal = undefined;
        root.style.scrollSnapType = '';
      }
    };
    frame = requestAnimationFrame(move);
  }

  // Where one step goes, or undefined when the browser should scroll: at either end, or inside a tall screen.
  function target(direction) {
    const end = root.scrollHeight - innerHeight;
    const tops = Array.from(stops, stop => Math.min(end, stop.getBoundingClientRect().top + scrollY));
    tops[0] = 0;
    const at = goal ?? scrollY;
    const i = tops.findLastIndex(top => top <= at + innerHeight / 2);
    const hidden = direction > 0 ? (tops[i + 1] ?? end + innerHeight) - at - innerHeight : at - tops[i];
    return hidden > TALL ? undefined : tops[i + direction];
  }

  let sum = 0; // -Infinity once this gesture has taken its step
  let sign = 0;
  let size = 0;
  let last = -Infinity;
  addEventListener('wheel', event => {
    if (!enabled.matches || event.defaultPrevented || event.ctrlKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return;
    const now = performance.now();
    const gap = now - last;
    // Some browsers count wheel travel in lines or pages.
    const unit = [1, 16, innerHeight][event.deltaMode];
    const travel = Math.abs(event.deltaY) * unit;
    // Mouse notches repeat at one size. Trackpad momentum shrinks, until a new swipe makes it grow.
    const notch = travel === size && event.wheelDeltaY % 120 === 0;
    const swipe = travel > Math.max(30, 2 * size);
    const direction = Math.sign(event.deltaY);
    // One step per gesture: after it, trackpad momentum adds up to nothing.
    const gliding = now - began < REPEAT;
    if (gap > PAUSE || direction !== sign || (sum === -Infinity && !gliding && (notch || swipe))) sum = 0;
    last = now;
    size = travel;
    sign = direction;
    const top = target(direction);
    if (!event.cancelable || (top === undefined && !frame)) return;
    event.preventDefault();
    if (gliding || top === undefined) return;
    sum += travel;
    if (sum < STEP) return;
    sum = -Infinity;
    glide(top);
  }, { passive: false });

  addEventListener('keydown', event => {
    if (!enabled.matches || event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
    const space = event.key === ' ';
    if (event.target.closest(space ? 'button, a, input, summary' : 'input')) return;
    const down = event.key === 'PageDown' || event.key === 'ArrowDown' || (space && !event.shiftKey);
    const up = event.key === 'PageUp' || event.key === 'ArrowUp' || (space && event.shiftKey);
    if (!down && !up) return;
    const top = target(down ? 1 : -1);
    if (top === undefined) return;
    event.preventDefault();
    if (!event.repeat) glide(top);
  });
})();
