// One chapter script, one example. The dialog discards this frame on close or restart.
(() => {
  const stage = document.querySelector('.stage');
  const loops = [];
  let item, chapter, frame, last;
  let failed = false;

  function fail() {
    if (failed) return;
    failed = true;
    cancelAnimationFrame(frame);
    parent.postMessage({ type: 'language-error' }, '*');
  }
  window.addEventListener('error', fail);

  function tick(now) {
    const dt = Math.min(64, now - (last ?? now));
    last = now;
    for (const fn of loops) fn(now, dt);
    if (ctx.visible) frame = requestAnimationFrame(tick);
  }

  function syncVisibility() {
    last = null;
    if (ctx.visible) frame = requestAnimationFrame(tick);
    else cancelAnimationFrame(frame);
  }

  const ctx = {
    reduced: document.documentElement.dataset.motion === 'reduced',
    get visible() { return !failed && !document.hidden; },
    raf(fn) {
      loops.push(fn);
      if (loops.length === 1) {
        document.addEventListener('visibilitychange', syncVisibility);
        syncVisibility();
      }
    },
  };

  window.VC = {
    total: Number(document.body.dataset.count),
    section({ index, items }) {
      chapter = index;
      const name = decodeURIComponent(document.body.dataset.term);
      item = items.find(example => example.name === name);
    },
    el(tag, cls, html) {
      const node = document.createElement(tag);
      if (cls) node.className = cls;
      if (html != null) node.innerHTML = html;
      return node;
    },
    clamp: (v, a, b) => Math.min(b, Math.max(a, v)),
    lerp: (a, b, t) => a + (b - a) * t,
  };

  // Pointerenter/leave don't bubble, and synthetic events can't set CSS :hover.
  // Mirror both on the hit path, without clicking or focusing the underlying controls.
  function pointerKeys() {
    stage.dataset.pointer = '';
    stage.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown Enter Space');
    let x = .5, y = .5, hit = null, point;

    function enter(node) {
      if (node === document.body || node.contains(hit)) return;
      enter(node.parentElement);
      node.setAttribute('data-hover', '');
      node.dispatchEvent(new PointerEvent('pointerenter', point));
    }

    function leave(next) {
      while (hit && hit !== document.body && !hit.contains(next)) {
        hit.removeAttribute('data-hover');
        hit.dispatchEvent(new PointerEvent('pointerleave', point));
        hit = hit.parentElement;
      }
    }

    function move(clientX, clientY, pointerType) {
      const next = document.elementFromPoint(clientX, clientY);
      if (!stage.contains(next)) return;
      point = { clientX, clientY, pointerType, isPrimary: true };
      leave(next);
      enter(next);
      hit = next;
      hit.dispatchEvent(new PointerEvent('pointermove', { ...point, bubbles: true }));
    }

    function reset() {
      if (!hit) return;
      leave(null);
      hit = null;
      stage.removeAttribute('data-keyboard');
      x = y = .5;
    }

    stage.addEventListener('keydown', e => {
      if (e.target !== stage || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      switch (e.key) {
        case 'ArrowLeft': x -= 1 / 16; break;
        case 'ArrowRight': x += 1 / 16; break;
        case 'ArrowUp': y -= 1 / 12; break;
        case 'ArrowDown': y += 1 / 12; break;
        case 'Enter': case ' ':
          e.preventDefault();
          if (e.repeat) return;
          if (hit) return reset();
          break;
        default: return;
      }
      e.preventDefault();
      x = VC.clamp(x, .02, .98);
      y = VC.clamp(y, .02, .98);
      stage.dataset.keyboard = '';
      stage.style.setProperty('--pointer-x', `${100 * x}%`);
      stage.style.setProperty('--pointer-y', `${100 * y}%`);
      move(stage.clientWidth * x, stage.clientHeight * y, 'keyboard');
    });
    stage.addEventListener('blur', reset);
    stage.addEventListener('pointermove', e => { if (e.isTrusted) reset(); }, true);
    stage.addEventListener('pointerdown', e => {
      reset();
      // A stationary tap has no pointermove. Cursor demos track touch directly.
      if (chapter !== 4 && e.pointerType === 'touch') {
        e.target.dispatchEvent(new PointerEvent('pointermove', e));
      }
    }, true);
    if (chapter !== 4) stage.addEventListener('pointerleave', e => {
      // Keep the tapped preview visible after lift.
      if (e.isTrusted && e.pointerType === 'touch') move(e.clientX, e.clientY, 'touch');
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    if (!item || failed) return fail();
    for (const link of document.querySelectorAll('link[rel="stylesheet"]')) {
      if (!link.sheet) return fail();
    }
    stage.tabIndex = 0;
    stage.setAttribute('role', 'group');
    stage.setAttribute('aria-label', item.name);
    if (item.tone) stage.dataset.tone = item.tone;
    item.setup(stage, ctx);
    if ([1, 2, 4].includes(chapter) && (item.hint === 'hover' || item.hint === 'move')) pointerKeys();
    window.addEventListener('keydown', e => {
      if (e.key !== 'Escape' || e.defaultPrevented || e.isComposing) return;
      e.preventDefault();
      if (!e.repeat) parent.postMessage({ type: 'language-close' }, '*');
    });
    if (!failed) parent.postMessage({ type: 'language-ready', hint: item.hint || 'auto' }, '*');
  });
})();
