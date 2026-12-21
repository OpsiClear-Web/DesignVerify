/* 08 · Interaction Patterns
   Autoplay demonstrates the pattern until the first interaction. Only restarting
   the example gives control back to the demonstration. */
(() => {
  'use strict';
  const { el, clamp, lerp } = VC;
  const now = () => performance.now();
  const easeIO = p => (p < .5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2);
  const easeOut = p => 1 - Math.pow(1 - p, 3);
  const linear = p => p;
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const focus = n => { if (n) n.focus({ preventScroll: true }); };
  const $ = (r, s) => r.querySelector(s);
  const $$ = (r, s) => Array.from(r.querySelectorAll(s));

  const ICON = {
    search: '<svg class="s8-i" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5 14 14"/></svg>',
    grip: '<svg viewBox="0 0 10 16" width="8" height="13" fill="currentColor"><circle cx="3" cy="3" r="1.3"/><circle cx="7" cy="3" r="1.3"/><circle cx="3" cy="8" r="1.3"/><circle cx="7" cy="8" r="1.3"/><circle cx="3" cy="13" r="1.3"/><circle cx="7" cy="13" r="1.3"/></svg>',
    trash: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5"/></svg>',
    heart: '<svg viewBox="0 0 24 24"><path d="M12 20.5s-7.5-4.6-9.3-9.4C1.6 8 3.6 4.5 7.1 4.5c2 0 3.5 1.1 4.9 2.9 1.4-1.8 2.9-2.9 4.9-2.9 3.5 0 5.5 3.5 4.4 6.6-1.8 4.8-9.3 9.4-9.3 9.4z"/></svg>',
    place: '<svg class="s8-i" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M8 14s4.5-4.2 4.5-7.5a4.5 4.5 0 0 0-9 0C3.5 9.8 8 14 8 14z"/><circle cx="8" cy="6.5" r="1.6"/></svg>',
    pin: '<svg class="s8-i" viewBox="0 0 16 16" fill="currentColor"><path d="M10.5 1.5 14.5 5.5 12.6 6.2 9.8 9 9.6 12.4 8.6 13.4 6 10.8 2.6 14.2 1.8 13.4 5.2 10 2.6 7.4 3.6 6.4 7 6.2 9.8 3.4z"/></svg>',
    art: '<svg viewBox="0 0 160 120" preserveAspectRatio="xMidYMid slice"><rect width="160" height="120" fill="#2b50ff"/><circle cx="112" cy="38" r="14" fill="#ffd2c2"/><path d="M0 92 46 52l34 30 26-20 54 40v38H0z" fill="#16161a"/><path d="M0 120v-14l70-26 90 36v4z" fill="#ff4f1f"/></svg>',
  };
  const CURSOR = '<svg viewBox="0 0 16 20" width="16" height="20"><path d="M1 1v15l4-3.6 2.6 6 2.4-1-2.6-5.9H13z" fill="#16161a" stroke="#fff" stroke-width="1.2" stroke-linejoin="round"/></svg>';

  /* ---------- shared helpers ---------- */
  function mount(stage, cls, html) {
    const r = el('div', 's8-root ' + cls, html);
    stage.append(r);
    return r;
  }
  function retrigger(node, cls) { node.classList.remove(cls); void node.offsetWidth; node.classList.add(cls); }
  // A preview may already be open before anything inside it has focus.
  function onEscape(isOpen, close) {
    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape' || e.isComposing || !isOpen()) return;
      e.preventDefault();
      e.stopPropagation();
      close();
    }, true);
  }
  function selectOption(input, list, active) {
    for (const option of list.children) {
      if (option.role !== 'option') continue;
      const selected = option === list.children[active];
      option.classList.toggle('s8-act', selected);
      option.setAttribute('aria-selected', selected);
    }
    const id = list.children[active]?.id;
    if (id) input.setAttribute('aria-activedescendant', id);
    else input.removeAttribute('aria-activedescendant');
  }
  function tokens(stage) {
    const cs = getComputedStyle(stage), v = (n, d) => cs.getPropertyValue(n).trim() || d;
    return { ink: v('--ink', '#16161a'), muted: v('--muted', '#7a7972'), line: v('--line', '#e2e0d8'),
      accent: v('--accent', '#ff4f1f'), accent2: v('--accent-2', '#2b50ff'), mono: v('--mono', 'monospace') };
  }
  function fit(cv) {
    const d = Math.min(2, window.devicePixelRatio || 1), w = cv.clientWidth, h = cv.clientHeight;
    const W = Math.max(1, Math.round(w * d)), H = Math.max(1, Math.round(h * d));
    if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
    const g = cv._g || (cv._g = cv.getContext('2d'));
    g.setTransform(d, 0, 0, d, 0, 0);
    return [g, w, h];
  }
  // point inside `node`, in stage coordinates
  function at(node, stage, fx = .5, fy = .5) {
    const r = node.getBoundingClientRect(), s = stage.getBoundingClientRect();
    return [r.left - s.left + r.width * fx, r.top - s.top + r.height * fy];
  }

  function control(stage, onTake) {
    const C = { user: false };
    C.take = e => {
      if (C.user) return;
      C.user = true;
      onTake?.(e);
    };
    stage.addEventListener('pointerdown', C.take, true);
    stage.addEventListener('click', C.take, true);
    document.addEventListener('keydown', C.take, true);
    stage.addEventListener('focusin', C.take);
    // Include autofill and dictation, but not typeInto's simulated keystrokes.
    stage.addEventListener('input', e => { if (e.isTrusted) C.take(e); }, true);
    return C;
  }

  // `yield ms` waits, `yield 0` waits one frame.
  function autopilot(stage, ctx, { script, still, onTake }) {
    let gen, wake = 0;
    const A = control(stage, e => { gen = null; onTake?.(e); });
    if (ctx.reduced) { still?.(); return A; }
    ctx.raf(t => {
      if (A.user || t < wake) return;
      A.t = t;
      if (!gen) gen = script(A);
      const r = gen.next();
      if (r.done) gen = null; else wake = t + (r.value || 0);
    });
    return A;
  }
  function* tween(A, ms, fn, ease = easeIO) {
    const t0 = A.t;
    for (;;) {
      const p = clamp((A.t - t0) / ms, 0, 1);
      fn(ease(p));
      if (p >= 1) return;
      yield 0;
    }
  }
  // simulated typing: sets the value programmatically (never focuses) and fires `input`
  const fireInput = inp => inp.dispatchEvent(new Event('input', { bubbles: true }));
  function* typeInto(inp, text, ms = 130) {
    for (const ch of text) { inp.value += ch; fireInput(inp); yield ms * (.6 + Math.random() * .8); }
  }
  function* retype(inp, target, ms = 130) {
    while (inp.value && !target.startsWith(inp.value)) { inp.value = inp.value.slice(0, -1); fireInput(inp); yield ms * .5; }
    yield 220;
    yield* typeInto(inp, target.slice(inp.value.length), ms);
  }

  // ghost pointer
  function ghost(stage) {
    const g = el('div', 's8-ghost', CURSOR);
    stage.append(g);
    const G = {
      x: 0, y: 0,
      set(x, y) { G.x = x; G.y = y; g.style.transform = `translate(${x - 1}px,${y - 1}px)`; },
      show(v) { g.classList.toggle('s8-on', !!v); },
      press(v) { g.classList.toggle('s8-down', !!v); },
      home() { G.set(stage.clientWidth * .86, stage.clientHeight * .92); },
    };
    G.home();
    return G;
  }
  function* glide(A, G, [x, y], ms = 700) {
    const x0 = G.x, y0 = G.y;
    yield* tween(A, ms, p => G.set(lerp(x0, x, p), lerp(y0, y, p)));
  }
  function* stick(A, G, node, stage, ms, fx = .5, fy = .5) {
    yield* tween(A, ms, () => G.set(...at(node, stage, fx, fy)));
  }
  function* tap(G, ms = 150) { G.press(true); yield ms; G.press(false); }

  // screencast-style key echo for simulated keystrokes
  function keyEcho(stage) {
    const e = el('div', 's8-echo');
    stage.append(e);
    return (...keys) => { e.innerHTML = keys.map(k => `<kbd>${esc(k)}</kbd>`).join(''); retrigger(e, 's8-show'); };
  }

  /* ---------- 1 · Command Palette ---------- */
  function commandPalette(stage, ctx) {
    const CMDS = [['+', 'New file', '⌘N'], ['≡', 'Open settings', '⌘,'], ['◐', 'Toggle dark mode', '⇧⌘L'], ['#', 'Go to line', '⌃G'], ['↗', 'Share link', '⇧⌘S']];
    const R = mount(stage, 's8-cp', `
      <div class="s8-cp-app">
        <div class="s8-cp-bar"><span class="s8-cp-dots"><i></i><i></i><i></i></span>
          <button type="button" class="s8-cp-trigger" aria-label="Open command palette" aria-haspopup="dialog" aria-keyshortcuts="Control+K Meta+K">${ICON.search}<span>Search</span><kbd class="s8-kbd">Ctrl/⌘ K</kbd></button></div>
        <div class="s8-cp-doc"><i></i><i></i><i></i><i></i><i></i></div>
      </div>
      <div class="s8-cp-scrim"></div>
      <div class="s8-cp-pal" role="dialog" aria-label="Command palette">
        <div class="s8-cp-field">${ICON.search}<input class="s8-cp-input" type="text" placeholder="Type a command…" autocomplete="off" spellcheck="false" aria-label="Command" role="combobox" aria-autocomplete="list" aria-expanded="true" aria-controls="commands"><kbd class="s8-kbd">esc</kbd></div>
        <ul class="s8-cp-list" id="commands" role="listbox" aria-label="Commands"></ul>
      </div>
      <div class="s8-toast" role="status"></div>`);
    const pal = $(R, '.s8-cp-pal'), input = $(R, '.s8-cp-input'), list = $(R, '.s8-cp-list'),
      trigger = $(R, '.s8-cp-trigger'), toastEl = $(R, '.s8-toast');
    const echo = keyEcho(stage);
    let open = false, active = 0, results = [];
    pal.inert = true;

    function match(q, s) {
      q = q.toLowerCase(); const l = s.toLowerCase();
      if (!q) return { score: 0, idx: [] };
      const i = l.indexOf(q);
      if (i >= 0) return { score: 100 - i, idx: Array.from(q, (_, k) => i + k) };
      const idx = [];
      for (let j = 0, k = 0; j < l.length && k < q.length; j++) if (l[j] === q[k]) { idx.push(j); k++; }
      return idx.length === q.length ? { score: 50 - (idx[idx.length - 1] - idx[0]), idx } : null;
    }
    function render() {
      const q = input.value.trim();
      results = CMDS.map((c, i) => ({ c, i, m: match(q, c[1]) })).filter(r => r.m)
        .sort((a, b) => b.m.score - a.m.score || a.i - b.i);
      active = clamp(active, 0, Math.max(0, results.length - 1));
      list.innerHTML = results.length ? results.map((r, k) => {
        const label = Array.from(r.c[1], (ch, j) => r.m.idx.includes(j) ? `<b>${esc(ch)}</b>` : esc(ch)).join('');
        return `<li class="s8-cp-item" id="command-${k}" data-k="${k}" role="option"><span class="s8-cp-ic">${r.c[0]}</span><span class="s8-cp-lb">${label}</span><kbd class="s8-kbd">${r.c[2]}</kbd></li>`;
      }).join('') : '<li class="s8-cp-empty" role="status">No results</li>';
      selectOption(input, list, active);
    }
    function setActive(k) { active = k; selectOption(input, list, k); }
    function setOpen(v, withFocus) {
      const had = pal.contains(document.activeElement);
      open = v; R.classList.toggle('s8-open', v); pal.inert = !v; trigger.inert = v;
      if (v) { input.value = ''; active = 0; render(); if (withFocus) focus(input); }
      else if (had) focus(trigger);
    }
    function run() {
      const r = results[active];
      if (!r) return;
      setOpen(false);
      if (r.c[1] === 'Toggle dark mode') R.classList.toggle('s8-dark');
      toastEl.textContent = '✓ ' + r.c[1];
      retrigger(toastEl, 's8-show');
    }

    trigger.addEventListener('click', () => setOpen(true, true));
    $(R, '.s8-cp-scrim').addEventListener('pointerdown', () => setOpen(false));
    onEscape(() => open, () => setOpen(false));
    document.addEventListener('keydown', e => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setOpen(!open, true); }
    });
    input.addEventListener('keydown', e => {
      if (e.isComposing) return;
      const n = results.length;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (n) setActive((active + (e.key === 'ArrowDown' ? 1 : n - 1)) % n); }
      else if (e.key === 'Enter') { e.preventDefault(); run(); }
    });
    input.addEventListener('input', () => { active = 0; render(); });
    list.addEventListener('pointerdown', e => e.preventDefault());
    list.addEventListener('pointermove', e => { const li = e.target.closest('.s8-cp-item'); if (li && +li.dataset.k !== active) setActive(+li.dataset.k); });
    list.addEventListener('click', e => { const li = e.target.closest('.s8-cp-item'); if (li) { setActive(+li.dataset.k); run(); } });

    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      still() { setOpen(true); input.value = 'set'; render(); },
      *script(A) {
        setOpen(false); R.classList.remove('s8-dark');
        G.home(); G.show(true);
        yield 700;
        yield* glide(A, G, at(trigger, stage, .78, .6), 900);
        yield* tap(G);
        setOpen(true);
        yield 300;
        yield* glide(A, G, [stage.clientWidth * .9, stage.clientHeight * .95], 600);
        G.show(false);
        yield 300;
        yield* typeInto(input, 'dark', 190);
        yield 800; echo('↵'); yield 180; run();
        yield 2100;
        echo('⌘', 'K'); yield 260; setOpen(true); yield 700;
        yield* typeInto(input, 'tdm', 280);
        yield 900; echo('↵'); yield 180; run();
        yield 2300;
      },
    });
  }

  /* ---------- 2 · Drag and Drop ---------- */
  function dragDrop(stage, ctx) {
    const TASKS = [['Design review', 'var(--accent-2)'], ['Write release notes', 'var(--muted)'], ['Fix login bug', 'var(--accent)'], ['Ship v2.0', 'var(--ink)']];
    const R = mount(stage, 's8-dd', '<div class="s8-dd-list" role="list" aria-label="Drag or use the up and down arrows to reorder tasks"></div>');
    const list = $(R, '.s8-dd-list');
    const order = TASKS.map(([t, c]) => {
      const row = el('div', 's8-dd-row', `<span class="s8-dd-grip">${ICON.grip}</span><span class="s8-dd-dot" style="background:${c}"></span><span class="s8-dd-t">${t}</span><span class="s8-dd-n"></span>`);
      row.tabIndex = 0;
      row.setAttribute('role', 'listitem');
      row.setAttribute('aria-keyshortcuts', 'ArrowUp ArrowDown Alt+ArrowUp Alt+ArrowDown');
      list.append(row);
      return row;
    });
    let drag = null;
    function layout() {
      order.forEach((r, i) => { r.style.setProperty('--i', i); $(r, '.s8-dd-n').textContent = '0' + (i + 1); });
    }
    function commitOrder(row) {
      const next = order[order.indexOf(row) + 1] || null;
      if (row.nextElementSibling === next) return;
      const had = document.activeElement === row;
      list.insertBefore(row, next);
      if (had) focus(row);
    }
    function begin(row, y, pointerId) {
      const p = (list.clientHeight - row.offsetHeight) / (order.length - 1);
      drag = { row, y0: y, base: order.indexOf(row) * p, p, pointerId };
      row.classList.add('s8-drag');
      move(y);
    }
    function move(y) {
      if (!drag) return;
      const { row, p } = drag;
      const yy = clamp(drag.base + y - drag.y0, -p * .35, (order.length - .65) * p);
      row.style.transform = `translateY(${yy}px) scale(1.035)`;
      const idx = clamp(Math.round(yy / p), 0, order.length - 1), cur = order.indexOf(row);
      if (idx !== cur) { order.splice(cur, 1); order.splice(idx, 0, row); layout(); }
    }
    function end() {
      if (!drag) return;
      drag.row.classList.remove('s8-drag');
      drag.row.style.transform = '';
      commitOrder(drag.row);
      drag = null;
    }
    layout();

    list.addEventListener('pointerdown', e => {
      const row = e.target.closest('.s8-dd-row');
      if (!row || drag || e.button) return;
      e.preventDefault();
      focus(row);
      row.setPointerCapture(e.pointerId);
      begin(row, e.clientY, e.pointerId);
    });
    list.addEventListener('pointermove', e => { if (drag?.pointerId === e.pointerId) move(e.clientY); });
    const release = e => { if (drag?.pointerId === e.pointerId) end(); };
    list.addEventListener('pointerup', release);
    list.addEventListener('lostpointercapture', release);
    list.addEventListener('keydown', e => {
      const row = e.target.closest('.s8-dd-row');
      if (!row || drag || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown')) return;
      e.preventDefault();
      const i = order.indexOf(row), j = clamp(i + (e.key === 'ArrowDown' ? 1 : -1), 0, order.length - 1);
      order.splice(i, 1); order.splice(j, 0, row); layout(); commitOrder(row);
    });

    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { end(); G.show(false); G.press(false); },
      *script(A) {
        G.home(); G.show(true);
        yield 600;
        for (const [from, to] of [[3, 0], [0, 3]]) {
          const row = order[from];
          const [gx, gy] = at($(row, '.s8-dd-grip'), stage);
          yield* glide(A, G, [gx, gy], 850);
          G.press(true); begin(row, gy);
          yield 280;
          const dy = (to - from) * drag.p;
          yield* tween(A, 1500, k => { G.set(gx, gy + dy * k); move(gy + dy * k); });
          yield 220;
          end(); G.press(false);
          yield 1100;
        }
        yield* glide(A, G, [stage.clientWidth * .86, stage.clientHeight * .92], 600);
        G.show(false);
        yield 900;
      },
    });
  }

  /* ---------- 3 · Autocomplete ---------- */
  const CITIES = ['Amsterdam', 'Athens', 'Auckland', 'Austin', 'Bangkok', 'Barcelona', 'Basel', 'Beijing', 'Berlin', 'Bern', 'Bogotá', 'Boston', 'Brisbane', 'Brussels', 'Budapest', 'Buenos Aires', 'Cairo', 'Cape Town', 'Chicago', 'Copenhagen', 'Dubai', 'Dublin', 'Edinburgh', 'Florence', 'Helsinki', 'Hong Kong', 'Istanbul', 'Kyoto', 'Lagos', 'Lisbon', 'London', 'Los Angeles', 'Madrid', 'Melbourne', 'Mexico City', 'Milan', 'Montreal', 'Mumbai', 'Munich', 'Nairobi', 'New York', 'Oslo', 'Paris', 'Prague', 'Reykjavík', 'Rome', 'San Francisco', 'Santiago', 'Seoul', 'Shanghai', 'Singapore', 'Stockholm', 'Sydney', 'Taipei', 'Tokyo', 'Toronto', 'Vancouver', 'Vienna', 'Warsaw', 'Zurich'];
  function autocomplete(stage, ctx) {
    const R = mount(stage, 's8-ac', `
      <div class="s8-ac-box">
        <div class="s8-ac-field">${ICON.place}
          <div class="s8-ac-wrap"><div class="s8-ac-hint" aria-hidden="true"><span class="s8-ac-typed"></span><span class="s8-ac-rest"></span></div>
            <input class="s8-ac-input" type="text" placeholder="Where to?" autocomplete="off" spellcheck="false" aria-label="City" role="combobox" aria-autocomplete="both" aria-expanded="false" aria-controls="cities"></div>
          <kbd class="s8-kbd s8-ac-tab">tab</kbd></div>
        <ul class="s8-ac-list" role="listbox" id="cities" aria-label="Cities" inert></ul>
      </div>`);
    const input = $(R, '.s8-ac-input'), list = $(R, '.s8-ac-list'), field = $(R, '.s8-ac-field'),
      typed = $(R, '.s8-ac-typed'), rest = $(R, '.s8-ac-rest'), tabK = $(R, '.s8-ac-tab');
    const echo = keyEcho(stage);
    let res = [], active = 0, open = false;

    function find(q) {
      q = q.trim().toLowerCase();
      if (!q) return [];
      const score = c => {
        const l = c.toLowerCase();
        if (l.startsWith(q)) return 0;
        const i = l.indexOf(q);
        return i < 0 ? -1 : l[i - 1] === ' ' ? 1 : 2;
      };
      return CITIES.map(c => [c, score(c)]).filter(x => x[1] >= 0)
        .sort((a, b) => a[1] - b[1] || a[0].localeCompare(b[0])).slice(0, 4).map(x => x[0]);
    }
    function hl(c, q) {
      const i = c.toLowerCase().indexOf(q.toLowerCase());
      if (i < 0 || !q) return esc(c);
      return esc(c.slice(0, i)) + '<b>' + esc(c.slice(i, i + q.length)) + '</b>' + esc(c.slice(i + q.length));
    }
    function hint() {
      const q = input.value, c = open && res[active];
      const ok = !!(c && q && c.toLowerCase().startsWith(q.toLowerCase()) && c.length > q.length);
      typed.textContent = ok ? q : '';
      rest.textContent = ok ? c.slice(q.length) : '';
      R.classList.toggle('s8-hasghost', ok);
    }
    function setOpen(v) {
      open = v; list.inert = !v; R.classList.toggle('s8-open', v); input.setAttribute('aria-expanded', v);
      if (!v) input.removeAttribute('aria-activedescendant');
    }
    function render() {
      res = find(input.value);
      active = clamp(active, 0, Math.max(0, res.length - 1));
      const q = input.value.trim();
      list.innerHTML = res.map((c, i) => `<li class="s8-ac-opt" id="city-${i}" data-i="${i}" role="option">${hl(c, q)}</li>`).join('');
      setOpen(res.length > 0);
      setActive(active);
    }
    function setActive(i) { active = i; selectOption(input, list, i); hint(); }
    function close() { setOpen(false); hint(); }
    function accept(i = active) {
      const c = res[i];
      if (!open || !c) return false;
      input.value = c; res = []; list.innerHTML = '';
      close();
      retrigger(field, 's8-ok');
      return true;
    }
    function clear() { input.value = ''; active = 0; render(); }

    input.addEventListener('input', () => { active = 0; render(); });
    input.addEventListener('blur', close);
    onEscape(() => open, close);
    input.addEventListener('keydown', e => {
      if (e.isComposing) return;
      if (!open && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
        render();
        if (open) e.preventDefault();
        return;
      }
      if (!open) return;
      const n = res.length;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); setActive((active + (e.key === 'ArrowDown' ? 1 : n - 1)) % n); }
      else if ((e.key === 'Tab' && !e.shiftKey) || e.key === 'Enter') { if (accept()) e.preventDefault(); }
    });
    list.addEventListener('pointerdown', e => e.preventDefault());
    list.addEventListener('pointermove', e => { const li = e.target.closest('.s8-ac-opt'); if (li && +li.dataset.i !== active) setActive(+li.dataset.i); });
    list.addEventListener('click', e => { const li = e.target.closest('.s8-ac-opt'); if (li) accept(+li.dataset.i); });

    autopilot(stage, ctx, {
      still() { input.value = 'Ba'; render(); },
      *script() {
        clear();
        yield 900;
        yield* typeInto(input, 'Ba', 260);
        yield 600;
        yield* typeInto(input, 'r', 260);
        yield 1000;
        retrigger(tabK, 's8-press'); accept();
        yield 1900;
        clear();
        yield 700;
        yield* typeInto(input, 'to', 280);
        yield 800;
        echo('↓'); setActive(1);
        yield 900;
        echo('↵'); accept();
        yield 2000;
      },
    });
  }

  /* ---------- 4 · Debounce ---------- */
  function debounce(stage, ctx) {
    const WAIT = 500, SPAN = 4000;
    const R = mount(stage, 's8-db', `
      <div class="s8-db-box">
        <div class="s8-db-field">${ICON.search}<input class="s8-db-input" type="text" placeholder="Search docs…" autocomplete="off" spellcheck="false" aria-label="Search">
          <svg class="s8-db-ring" viewBox="0 0 20 20" aria-hidden="true"><circle class="s8-db-trk" cx="10" cy="10" r="7"/><circle class="s8-db-arc" cx="10" cy="10" r="7" pathLength="1"/></svg></div>
        <div class="s8-db-tl"><canvas class="s8-db-cv"></canvas></div>
        <div class="s8-db-foot"><span class="s8-db-res" role="status">&nbsp;</span><span class="s8-db-cnt">keys <b class="s8-db-k">0</b> · fired <b class="s8-db-f">0</b></span></div>
      </div>`);
    const input = $(R, '.s8-db-input'), ring = $(R, '.s8-db-ring'), arc = $(R, '.s8-db-arc'), cv = $(R, '.s8-db-cv'),
      resEl = $(R, '.s8-db-res'), kEl = $(R, '.s8-db-k'), fEl = $(R, '.s8-db-f');
    const col = tokens(stage);
    let keys = [], fires = [], deadline = 0, lastKey = 0, nK = 0, nF = 0, frozen = 0;

    const count = q => (Array.from(q).reduce((a, c) => (a * 31 + c.charCodeAt(0)) | 0, 7) >>> 0) % 40 + 2;
    function counters() { kEl.textContent = nK; fEl.textContent = nF; }
    function key(t) {
      keys.push(t); nK++; lastKey = t; deadline = t + WAIT;
      R.classList.add('s8-wait'); counters();
    }
    function fire(t) {
      deadline = 0; nF++;
      fires.push({ t, from: lastKey });
      const q = input.value.trim();
      resEl.innerHTML = q ? `<b>${count(q)}</b> results for “${esc(q)}”` : 'Empty query';
      retrigger(resEl, 's8-new'); retrigger(ring, 's8-fire');
      R.classList.remove('s8-wait'); counters();
    }
    input.addEventListener('input', () => { frozen = 0; key(now()); });

    function draw(T) {
      const [g, w, h] = fit(cv);
      g.clearRect(0, 0, w, h);
      g.font = `10px ${col.mono}`; g.textBaseline = 'middle';
      const x0 = Math.ceil(g.measureText('search').width) + 16, x1 = w - 8;
      const y1 = h * .32, y2 = h * .7;
      const X = t => x1 - (T - t) / SPAN * (x1 - x0);
      g.fillStyle = col.muted;
      g.fillText('keys', 8, y1); g.fillText('search', 8, y2);
      g.strokeStyle = col.line; g.lineWidth = 1;
      g.beginPath(); g.moveTo(x0, y1); g.lineTo(x1, y1); g.moveTo(x0, y2); g.lineTo(x1, y2); g.stroke();
      g.save();
      g.beginPath(); g.rect(x0 - 5, 0, x1 - x0 + 10, h); g.clip();
      g.strokeStyle = col.ink; g.lineWidth = 1.5;
      g.beginPath();
      for (const k of keys) { const x = X(k); g.moveTo(x, y1 - 6); g.lineTo(x, y1 + 6); }
      g.stroke();
      // the wait in progress
      if (deadline) {
        const a = X(lastKey), b = X(Math.min(T, deadline));
        g.strokeStyle = col.accent; g.globalAlpha = .55; g.setLineDash([2, 2]);
        g.beginPath(); g.moveTo(a, y2); g.lineTo(b, y2); g.stroke();
        g.setLineDash([]); g.globalAlpha = 1;
        g.beginPath(); g.arc(b, y2, 3, 0, 7); g.stroke();
      }
      fires.forEach((f, i) => {
        const a = X(f.from), b = X(f.t);
        g.strokeStyle = col.accent; g.globalAlpha = .35; g.lineWidth = 1.5;
        g.beginPath(); g.moveTo(a, y2); g.lineTo(b, y2); g.moveTo(a, y2 - 3); g.lineTo(a, y2 + 3); g.stroke();
        g.globalAlpha = 1;
        g.fillStyle = col.accent;
        g.beginPath(); g.arc(b, y2, 4, 0, 7); g.fill();
        if (i === fires.length - 1 && b - a > 26) {
          g.font = `9px ${col.mono}`; g.textAlign = 'center';
          g.fillText(WAIT + 'ms', (a + b) / 2, y2 - 9);
          g.textAlign = 'start';
        }
      });
      g.restore();
      g.strokeStyle = col.line; g.setLineDash([2, 3]);
      g.beginPath(); g.moveTo(x1, 4); g.lineTo(x1, h - 4); g.stroke(); g.setLineDash([]);
    }

    let stillSize = '';
    ctx.raf(t => {
      if (deadline && t >= deadline) fire(deadline);
      const size = frozen || (!keys.length && !fires.length) ? sizeKey(cv) : '';
      if (size && size === stillSize) return;
      stillSize = size;
      const T = frozen || t;
      if (keys.length && T - keys[0] > SPAN + 300) keys = keys.filter(k => T - k < SPAN + 300);
      if (fires.length && T - fires[0].t > SPAN + 300) fires = fires.filter(f => T - f.t < SPAN + 300);
      arc.style.strokeDashoffset = 1 - (deadline ? clamp((deadline - T) / WAIT, 0, 1) : 0);
      draw(T);
    });

    autopilot(stage, ctx, {
      onTake() { deadline = 0; R.classList.remove('s8-wait'); },
      still() {
        frozen = now() - 400;
        input.value = 'design';
        const t0 = frozen - 2600;
        keys = [0, 150, 270, 430, 560, 700].map(d => t0 + d);
        nK = 6; nF = 1; lastKey = keys[5];
        fires = [{ t: lastKey + WAIT, from: lastKey }];
        resEl.innerHTML = `<b>${count('design')}</b> results for “design”`;
        counters();
      },
      *script() {
        input.value = ''; nK = nF = 0; counters();
        yield 800;
        yield* typeInto(input, 'design', 150);
        yield 1800;
        input.value = '';
        yield 700;
        yield* typeInto(input, 'deb', 160);
        yield 340;
        yield* typeInto(input, 'ounce', 150);
        yield 1800;
        input.value = '';
        yield 500;
      },
    });
  }

  /* ---------- 5 · Inline Editing ---------- */
  function inlineEdit(stage, ctx) {
    const v = t => `<span class="s8-ie-val" tabindex="0" role="button">${t}</span>`;
    const R = mount(stage, 's8-ie', `
      <div class="s8-ie-card s8-panel">
        <div class="s8-ie-kicker">Project</div>
        <div class="s8-ie-title">${v('Q3 Launch Plan')}</div>
        <dl class="s8-ie-grid">
          <dt>Owner</dt><dd>${v('Mia Chen')}</dd>
          <dt>Status</dt><dd>${v('In review')}</dd>
          <dt>Due</dt><dd>${v('Oct 14')}</dd>
        </dl>
      </div>`);
    const echo = keyEcho(stage);
    let cur = null;

    function edit(span, auto) {
      if (cur) finish(true);
      const inp = el('input', 's8-ie-input');
      inp.type = 'text'; inp.value = span.textContent; inp.spellcheck = false;
      inp.setAttribute('aria-label', 'Edit ' + span.parentElement.previousElementSibling.textContent);
      $(span.parentElement, '.s8-ie-ok')?.remove();
      span.hidden = true; span.after(inp);
      cur = { span, inp };
      inp.addEventListener('keydown', e => {
        if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); finish(true); }
      });
      inp.addEventListener('blur', () => { if (cur && cur.inp === inp) finish(true); });
      if (!auto) { focus(inp); inp.select(); }
      return inp;
    }
    function finish(save) {
      const c = cur;
      if (!c) return;
      cur = null;
      const had = document.activeElement === c.inp, val = c.inp.value.trim();
      if (save && val) c.span.textContent = val;
      c.inp.remove(); c.span.hidden = false;
      if (had) focus(c.span);
      if (save && val) {
        const ok = el('span', 's8-ie-ok', '✓');
        c.span.after(ok);
        ok.addEventListener('animationend', () => ok.remove());
      }
    }
    onEscape(() => !!cur, () => finish(false));
    R.addEventListener('click', e => { const s = e.target.closest('.s8-ie-val'); if (s) edit(s, false); });
    R.addEventListener('keydown', e => {
      const s = e.target.closest('.s8-ie-val');
      if (s && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); edit(s, false); }
    });

    const SETS = [['Q3 Launch Recap', 'Approved'], ['Q3 Launch Plan', 'In review']];
    let flip = 0;
    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake(e) { if (cur && e.target !== cur.inp) finish(false); G.show(false); G.press(false); },
      still() { edit($$(R, '.s8-ie-val')[0], true); },
      *script(A) {
        const [title, status] = SETS[flip]; flip ^= 1;
        const vals = $$(R, '.s8-ie-val');
        G.home(); G.show(true);
        yield 600;
        for (const [span, target] of [[vals[0], title], [vals[2], status]]) {
          yield* glide(A, G, at(span, stage, .75, .65), 850);
          yield* tap(G);
          const inp = edit(span, true);
          yield 450;
          yield* retype(inp, target, 140);
          yield 500;
          echo('↵'); finish(true);
          yield 1300;
        }
        yield* glide(A, G, [stage.clientWidth * .86, stage.clientHeight * .92], 600);
        G.show(false);
        yield 1200;
      },
    });
  }

  /* ---------- 6 · Progressive Disclosure ---------- */
  function disclosure(stage, ctx) {
    const seg = (opts, on) => `<div class="s8-seg">${opts.map(o => `<button type="button" aria-pressed="${o === on}">${o}</button>`).join('')}</div>`;
    const R = mount(stage, 's8-pd', `
      <div class="s8-pd-card s8-panel">
        <div class="s8-pd-head"><span class="s8-pd-file">poster.fig</span><button type="button" class="s8-pd-go">Export</button></div>
        <div class="s8-pd-row"><span>Format</span>${seg(['PNG', 'SVG', 'PDF'], 'PNG')}</div>
        <div class="s8-pd-row"><span>Scale</span>${seg(['1×', '2×', '3×'], '2×')}</div>
        <button type="button" class="s8-pd-tog" aria-expanded="false">Advanced <span class="s8-pd-car">▸</span></button>
        <div class="s8-pd-adv"><div class="s8-pd-advin">
          <div class="s8-pd-row"><span>Color profile</span><button type="button" class="s8-pd-sel">sRGB</button></div>
          <div class="s8-pd-row"><span>Quality</span><span class="s8-pd-rng"><input type="range" min="10" max="100" value="85" aria-label="Quality"><b>85</b></span></div>
          <div class="s8-pd-row"><span>Metadata</span><button type="button" class="s8-switch" role="switch" aria-checked="false" aria-label="Include metadata"></button></div>
        </div></div>
      </div>`);
    const tog = $(R, '.s8-pd-tog'), advin = $(R, '.s8-pd-advin'), sel = $(R, '.s8-pd-sel'), sw = $(R, '.s8-switch'),
      range = $(R, '.s8-pd-rng input'), rangeV = $(R, '.s8-pd-rng b'), go = $(R, '.s8-pd-go'), segs = $$(R, '.s8-seg');
    const PROFILES = ['sRGB', 'Display P3', 'Adobe RGB'];
    let expanded = false, goT = 0;
    advin.inert = true;

    function setAdv(v) {
      expanded = v; R.classList.toggle('s8-expanded', v);
      tog.setAttribute('aria-expanded', v); advin.inert = !v;
    }
    function pick(btn) { for (const b of btn.parentElement.children) b.setAttribute('aria-pressed', b === btn); }
    function toggleSwitch() { sw.setAttribute('aria-checked', sw.getAttribute('aria-checked') !== 'true'); }
    function cycle() { sel.textContent = PROFILES[(PROFILES.indexOf(sel.textContent) + 1) % PROFILES.length]; }

    tog.addEventListener('click', () => setAdv(!expanded));
    segs.forEach(s => s.addEventListener('click', e => { const b = e.target.closest('button'); if (b) pick(b); }));
    sel.addEventListener('click', cycle);
    sw.addEventListener('click', toggleSwitch);
    range.addEventListener('input', () => { rangeV.textContent = range.value; });
    go.addEventListener('click', () => {
      go.textContent = 'Done ✓'; go.classList.add('s8-done');
      clearTimeout(goT);
      goT = setTimeout(() => { go.textContent = 'Export'; go.classList.remove('s8-done'); }, 1400);
    });

    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      still() { setAdv(true); },
      *script(A) {
        setAdv(false);
        G.home(); G.show(true);
        yield 700;
        const svg = segs[0].children[1], png = segs[0].children[0];
        yield* glide(A, G, at(svg, stage), 800); yield* tap(G); pick(svg);
        yield 500;
        yield* glide(A, G, at(tog, stage, .4, .55), 700); yield* tap(G); setAdv(true);
        yield* stick(A, G, tog, stage, 500, .4, .55);
        yield 400;
        yield* glide(A, G, at(sw, stage, .7, .6), 700); yield* tap(G); toggleSwitch();
        yield 600;
        yield* glide(A, G, at(sel, stage, .6, .6), 600); yield* tap(G); cycle();
        yield 1100;
        yield* glide(A, G, at(tog, stage, .4, .55), 700); yield* tap(G); setAdv(false);
        yield* stick(A, G, tog, stage, 500, .4, .55);
        yield 500;
        yield* glide(A, G, at(png, stage), 700); yield* tap(G); pick(png);
        toggleSwitch(); cycle(); cycle(); // quietly restore advanced defaults for the next loop
        yield 400;
        yield* glide(A, G, [stage.clientWidth * .86, stage.clientHeight * .92], 600);
        G.show(false);
        yield 1000;
      },
    });
  }

  /* ---------- 7 · Undo Pattern ---------- */
  function undo(stage, ctx) {
    const FILES = [['PDF', 'Invoice_0412.pdf'], ['IMG', 'Offsite photos'], ['DOC', 'Q3 memo draft'], ['ZIP', 'old-backup.zip']];
    const LIFE = 4000;
    const R = mount(stage, 's8-un', `<div class="s8-un-list s8-panel"></div>
      <div class="s8-un-toast" role="status"><span class="s8-un-msg">Deleted <em></em></span><button type="button" class="s8-un-undo">Undo</button><i class="s8-un-bar"></i></div>`);
    const list = $(R, '.s8-un-list'), toast = $(R, '.s8-un-toast'), undoBtn = $(R, '.s8-un-undo'), bar = $(R, '.s8-un-bar');
    let pending = null, refillAt = 0;
    toast.inert = true;

    function fill() {
      list.innerHTML = '';
      FILES.forEach(([k, n], i) => {
        const row = el('div', 's8-un-row s8-in', `<div class="s8-un-in"><div class="s8-un-line"><span class="s8-un-ic" data-k="${k}">${k}</span><span class="s8-un-name">${n}</span><button type="button" class="s8-un-del" aria-label="Delete ${n}">${ICON.trash}</button></div></div>`);
        row.style.animationDelay = i * 70 + 'ms';
        list.append(row);
      });
    }
    function showToast(name) {
      $(toast, 'em').textContent = name;
      toast.classList.add('s8-show'); toast.inert = false;
    }
    function hideToast(focusTo) {
      const had = toast.contains(document.activeElement);
      toast.classList.remove('s8-show'); toast.inert = true;
      if (had) focus(focusTo || $(list, '.s8-un-row:not(.s8-gone) .s8-un-del'));
    }
    function del(row) {
      if (pending) finalize();
      const had = row.contains(document.activeElement);
      row.classList.add('s8-gone'); row.inert = true;
      pending = { row, left: LIFE };
      showToast($(row, '.s8-un-name').textContent);
      if (had) focus(undoBtn);
    }
    function finalize() {
      const p = pending;
      if (!p) return;
      pending = null;
      p.row.remove();
      hideToast();
      if (!list.children.length) refillAt = now() + 900;
    }
    function restore() {
      const p = pending;
      if (!p) return;
      pending = null;
      p.row.classList.remove('s8-gone', 's8-in'); p.row.inert = false;
      retrigger(p.row, 's8-back');
      hideToast($(p.row, '.s8-un-del'));
    }
    list.addEventListener('click', e => { const b = e.target.closest('.s8-un-del'); if (b) del(b.closest('.s8-un-row')); });
    undoBtn.addEventListener('click', restore);
    document.addEventListener('keydown', e => {
      if (!pending || !(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 'z' || e.shiftKey) return;
      e.preventDefault();
      restore();
    });
    ctx.raf((t, dt) => {
      if (pending && !pending.frozen) { pending.left -= dt; if (pending.left <= 0) finalize(); }
      bar.style.transform = `scaleX(${pending ? clamp(pending.left / LIFE, 0, 1) : 0})`;
      if (refillAt && t >= refillAt) { refillAt = 0; fill(); }
    });
    fill();

    const live = () => $$(list, '.s8-un-row:not(.s8-gone)');
    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { if (pending) pending.frozen = false; G.show(false); G.press(false); },
      still() { del(live()[1]); pending.frozen = true; pending.left = LIFE * .6; },
      *script(A) {
        G.home(); G.show(true);
        yield 700;
        let rows = live();
        if (!rows.length) { G.show(false); yield 1500; return; }
        if (rows.length >= 2) {
          const r = rows[1];
          yield* glide(A, G, at($(r, '.s8-un-del'), stage), 900); yield* tap(G); del(r);
          yield 1200;
          yield* glide(A, G, at(undoBtn, stage), 800); yield* tap(G); restore();
          yield 1400;
          rows = live();
        }
        const last = rows[rows.length - 1];
        yield* glide(A, G, at($(last, '.s8-un-del'), stage), 800); yield* tap(G); del(last);
        yield 300;
        yield* glide(A, G, [stage.clientWidth * .9, stage.clientHeight * .55], 700);
        G.show(false);
        while (pending) yield 100;
        yield 900;
      },
    });
  }

  /* ---------- 8 · Long Press ---------- */
  function longPress(stage, ctx) {
    const HOLD = 550;
    const R = mount(stage, 's8-lp', `
      <div class="s8-lp-tile" tabindex="0" role="button" aria-haspopup="menu" aria-expanded="false" aria-label="Photo — hold Space or Enter for options">
        <div class="s8-lp-art">${ICON.art}</div>
        <svg class="s8-lp-ring" viewBox="0 0 100 100" aria-hidden="true"><rect x="3" y="3" width="94" height="94" rx="22" pathLength="1"/></svg>
        <span class="s8-lp-fav" aria-hidden="true">★</span>
      </div>
      <div class="s8-lp-menu" role="menu" aria-label="Photo options">
        <button type="button" role="menuitem" data-a="Copied">Copy</button>
        <button type="button" role="menuitem" data-a="Shared">Share</button>
        <button type="button" role="menuitem" data-a="fav">Favorite</button>
        <button type="button" role="menuitem" data-a="del" class="s8-lp-danger">Delete</button>
      </div>
      <div class="s8-toast" role="status"></div>`);
    const tile = $(R, '.s8-lp-tile'), ring = $(R, '.s8-lp-ring rect'), menu = $(R, '.s8-lp-menu'), toastEl = $(R, '.s8-toast');
    let press = null, prog = 0, menuOpen = false, sx = 0, sy = 0, restoreTimer;
    menu.inert = true;

    function setMenu(v) {
      const had = menu.contains(document.activeElement);
      menuOpen = v; R.classList.toggle('s8-menu', v); menu.inert = !v;
      tile.setAttribute('aria-expanded', v);
      if (!v) { prog = 0; if (had) focus(tile); }
    }
    function start(auto) { if (menuOpen) setMenu(false); press = { t0: now(), auto }; tile.classList.add('s8-pressing'); }
    function stop() { if (!press) return; press = null; tile.classList.remove('s8-pressing'); }
    function fire() {
      const kb = document.activeElement === tile;
      stop(); retrigger(tile, 's8-pop'); setMenu(true);
      if (kb) focus(menu.firstElementChild);
    }
    function act(a) {
      setMenu(false);
      if (a === 'fav') {
        const favorite = tile.classList.toggle('s8-faved');
        $(menu, '[data-a=fav]').textContent = favorite ? 'Unfavorite' : 'Favorite';
      } else if (a === 'del') {
        tile.classList.add('s8-gone');
        clearTimeout(restoreTimer);
        restoreTimer = setTimeout(() => tile.classList.remove('s8-gone'), 1300);
      } else { toastEl.textContent = 'Demo · ' + a; retrigger(toastEl, 's8-show'); }
    }

    tile.addEventListener('pointerdown', e => {
      if (e.button || !e.isPrimary) return;
      tile.setPointerCapture(e.pointerId);
      sx = e.clientX; sy = e.clientY;
      start(false);
    });
    tile.addEventListener('pointermove', e => { if (press && !press.auto && Math.hypot(e.clientX - sx, e.clientY - sy) > 12) stop(); });
    tile.addEventListener('pointerup', stop);
    tile.addEventListener('pointercancel', stop);
    tile.addEventListener('contextmenu', e => e.preventDefault());
    tile.addEventListener('dragstart', e => e.preventDefault());
    tile.addEventListener('keydown', e => {
      if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) { e.preventDefault(); fire(); }
      else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (!e.repeat) start(false); }
    });
    tile.addEventListener('keyup', e => { if (e.key === 'Enter' || e.key === ' ') stop(); });
    tile.addEventListener('blur', stop);
    menu.addEventListener('click', e => { const b = e.target.closest('button'); if (b) act(b.dataset.a); });
    menu.addEventListener('keydown', e => {
      if (e.repeat && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); return; }
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      e.preventDefault();
      focus(e.key === 'ArrowDown' ? e.target.nextElementSibling || menu.firstElementChild : e.target.previousElementSibling || menu.lastElementChild);
    });
    onEscape(() => menuOpen || !!press, () => { stop(); setMenu(false); });
    R.addEventListener('pointerdown', e => { if (menuOpen && !menu.contains(e.target) && !tile.contains(e.target)) setMenu(false); });

    ctx.raf((t, dt) => {
      if (press) { prog = clamp((t - press.t0) / HOLD, 0, 1); if (prog >= 1) fire(); }
      else if (menuOpen) prog = 1;
      else prog = Math.max(0, prog - dt / 160);
      ring.style.strokeDashoffset = 1 - prog;
    });

    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { if (press && press.auto) stop(); G.show(false); G.press(false); },
      still() { setMenu(true); },
      *script(A) {
        G.home(); G.show(true);
        yield 600;
        yield* glide(A, G, at(tile, stage, .55, .55), 900);
        G.press(true); start(true);
        yield HOLD + 250;
        G.press(false);
        yield 500;
        yield* glide(A, G, at($(menu, '[data-a=fav]'), stage, .35, .55), 700);
        yield* tap(G); act('fav');
        yield 1300;
        yield* glide(A, G, at(tile, stage, .45, .6), 650);
        G.press(true); start(true);
        yield 230;
        G.press(false); stop();
        yield 1300;
        yield* glide(A, G, [stage.clientWidth * .86, stage.clientHeight * .92], 600);
        G.show(false);
        yield 800;
      },
    });
  }

  /* ---------- 9 · Swipe Actions ---------- */
  function swipe(stage, ctx) {
    const MSGS = [['M', 'Maya', 'Lunch tomorrow?', '9:41'], ['J', 'Jonas', 'Sent you the deck', '9:12'], ['A', 'Ana', 'Can you review PR #48', '8:30'], ['K', 'Kai', 'See you at 6', 'Tue']];
    const R = mount(stage, 's8-sw', '<div class="s8-sw-list s8-panel"></div>');
    const list = $(R, '.s8-sw-list');
    const rows = MSGS.map(([i, n, m, t]) => {
      const r = el('div', 's8-sw-row', `
        <div class="s8-sw-fg" role="button" tabindex="0" aria-expanded="false" aria-label="${n}: ${m}. Arrow left for archive and delete, right to pin."><span class="s8-sw-av">${i}</span><span class="s8-sw-tx"><b>${n}<span class="s8-sw-pinned">${ICON.pin}</span></b><span>${m}</span></span><time>${t}</time></div>
        <div class="s8-sw-under s8-sw-l" inert><button type="button" class="s8-sw-act s8-sw-pin">${ICON.pin}<span>Pin</span></button></div>
        <div class="s8-sw-under s8-sw-r" inert><button type="button" class="s8-sw-act s8-sw-arc">Archive</button><button type="button" class="s8-sw-act s8-sw-del">Delete</button></div>`);
      list.append(r);
      return { el: r, fg: $(r, '.s8-sw-fg'), left: $(r, '.s8-sw-l'), right: $(r, '.s8-sw-r'), x: 0 };
    });
    let sw = null;

    function setX(r, x, anim) {
      if (Math.sign(x) !== Math.sign(r.x)) {
        if (x) r.el.dataset.side = x > 0 ? 'l' : 'r';
        r.left.inert = x <= 0;
        r.right.inert = x >= 0;
        r.fg.setAttribute('aria-expanded', !!x);
      }
      r.x = x;
      r.fg.style.transition = anim ? '' : 'none';
      r.fg.style.transform = `translateX(${x}px)`;
    }
    const limits = r => [$(r.el, '.s8-sw-pin').offsetWidth, $(r.el, '.s8-sw-arc').offsetWidth + $(r.el, '.s8-sw-del').offsetWidth];
    function closeAll(except) { for (const r of rows) if (r !== except && r.x) setX(r, 0, true); }
    function down(r, x, auto) { closeAll(r); const [L, M] = limits(r); sw = { r, x0: x, base: r.x, L, M, moved: false, auto }; }
    function drag(x) {
      if (!sw) return;
      const d = x - sw.x0;
      if (!sw.moved && Math.abs(d) < 5) return;
      sw.moved = true;
      let v = sw.base + d;
      if (v > sw.L) v = sw.L + (v - sw.L) * .3;
      if (v < -sw.M) v = -sw.M + (v + sw.M) * .3;
      setX(sw.r, v, false);
    }
    function up() {
      if (!sw) return;
      const { r, L, M, moved } = sw;
      sw = null;
      if (!moved) { if (r.x) setX(r, 0, true); return; }
      setX(r, r.x < -M * .45 ? -M : r.x > L * .45 ? L : 0, true);
    }
    function act(r, b) {
      const had = r.el.contains(document.activeElement);
      if (b.classList.contains('s8-sw-pin')) {
        $(b, 'span').textContent = r.el.classList.toggle('s8-pinned') ? 'Unpin' : 'Pin';
        setX(r, 0, true);
        if (had) focus(r.fg);
        return;
      }
      r.el.inert = true;
      setX(r, -r.el.clientWidth, true);
      r.el.classList.add('s8-out');
      if (had) focus(rows.find(row => !row.el.inert)?.fg);
      setTimeout(() => { setX(r, 0, false); r.el.classList.remove('s8-out'); r.el.inert = false; }, 1700);
    }

    list.addEventListener('pointerdown', e => {
      if (e.button || !e.isPrimary || e.target.closest('.s8-sw-act')) return;
      const fg = e.target.closest('.s8-sw-fg');
      if (!fg) { closeAll(); return; }
      fg.setPointerCapture(e.pointerId);
      down(rows.find(r => r.fg === fg), e.clientX, false);
    });
    list.addEventListener('pointermove', e => { if (e.isPrimary && sw && !sw.auto) drag(e.clientX); });
    list.addEventListener('pointerup', e => {
      if (!e.isPrimary || !sw || sw.auto) return;
      if (!sw.moved && !sw.base) { setX(sw.r, -sw.M, true); sw = null; }
      else up();
    });
    list.addEventListener('pointercancel', () => { if (sw && !sw.auto) up(); });
    list.addEventListener('click', e => {
      const b = e.target.closest('.s8-sw-act');
      if (b) act(rows.find(r => r.el.contains(b)), b);
    });
    list.addEventListener('keydown', e => {
      const r = rows.find(row => row.el.contains(e.target));
      if (!r || sw) return;
      const toggle = e.target === r.fg && (e.key === 'Enter' || e.key === ' ');
      if (!toggle && e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      e.preventDefault();
      closeAll(r);
      const [L, M] = limits(r);
      setX(r, toggle && r.x ? 0 : e.key === 'ArrowRight' ? L : -M, true);
      if (r.x) focus((r.x > 0 ? r.left : r.right).firstElementChild);
    });
    const opened = () => rows.find(r => r.x && !r.el.inert);
    onEscape(opened, () => {
      const r = opened();
      sw = null;
      closeAll();
      focus(r.fg);
    });

    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { if (sw && sw.auto) up(); G.show(false); G.press(false); },
      still() { const [, M] = limits(rows[0]); setX(rows[0], -M, false); },
      *script(A) {
        G.home(); G.show(true);
        yield 600;
        const r0 = rows[0], r1 = rows[1];
        let [x, y] = at(r0.fg, stage, .78, .5);
        yield* glide(A, G, [x, y], 850);
        G.press(true); down(r0, x, true);
        const M = sw.M;
        yield* tween(A, 750, k => { G.set(x - M * 1.15 * k, y); drag(x - M * 1.15 * k); });
        up(); G.press(false);
        yield 1500;
        yield* glide(A, G, at(r0.fg, stage, .4, .5), 600);
        yield* tap(G); down(r0, 0, true); up();
        yield 900;
        [x, y] = at(r1.fg, stage, .2, .5);
        yield* glide(A, G, [x, y], 700);
        G.press(true); down(r1, x, true);
        const L = sw.L;
        yield* tween(A, 650, k => { G.set(x + L * 1.2 * k, y); drag(x + L * 1.2 * k); });
        up(); G.press(false);
        yield 700;
        const pinBtn = $(r1.el, '.s8-sw-pin');
        yield* glide(A, G, at(pinBtn, stage), 600);
        yield* tap(G); act(r1, pinBtn);
        yield 1200;
        yield* glide(A, G, [stage.clientWidth * .86, stage.clientHeight * .92], 600);
        G.show(false);
        yield 900;
      },
    });
  }

  /* ---------- 10 · Rubber Banding ---------- */
  function rubberBand(stage, ctx) {
    const ITEMS = [['Airplane Mode', 'accent'], ['Wi-Fi', 'accent-2'], ['Bluetooth', 'accent-2'], ['Cellular', 'ink'], ['Hotspot', 'ink'], ['Notifications', 'accent'], ['Sounds', 'accent'], ['Focus', 'accent-2'], ['Screen Time', 'accent-2'], ['General', 'muted'], ['Display', 'accent-2'], ['Wallpaper', 'ink'], ['Privacy', 'accent-2'], ['Battery', 'ink']];
    const R = mount(stage, 's8-rb', `<div class="s8-rb-phone s8-panel"><div class="s8-rb-view" role="region" tabindex="0" aria-label="Settings — drag, scroll or use arrow keys"><div class="s8-rb-content"><div class="s8-rb-head">Settings</div>${ITEMS.map(([n, c]) => `<div class="s8-rb-row"><i class="s8-rb-ic" style="background:var(--${c})"></i><span>${n}</span></div>`).join('')}</div><i class="s8-rb-thumb"></i></div></div>`);
    const view = $(R, '.s8-rb-view'), content = $(R, '.s8-rb-content'), thumb = $(R, '.s8-rb-thumb');
    const K = .55, W = .014;
    let pos = 0, vel = 0, drag = null, wheelT = -1e9, seenT = -1e9;
    const dims = () => { const h = view.clientHeight; return [h, Math.max(0, content.offsetHeight - h)]; };
    const band = (x, d) => (1 - 1 / (x * K / d + 1)) * d;
    const unband = (y, d) => (1 / (1 - Math.min(y / d, .9)) - 1) * d / K;
    const vis = (r, d, m) => (r < 0 ? -band(-r, d) : r > m ? m + band(r - m, d) : r);
    const raw = (v, d, m) => (v < 0 ? -unband(-v, d) : v > m ? m + unband(v - m, d) : v);

    function down(y, t) { const [d, m] = dims(); drag = { y0: y, r0: raw(pos, d, m), ly: y, lt: t, v: 0 }; vel = 0; seenT = t; }
    function move(y, t) {
      if (!drag) return;
      const [d, m] = dims();
      pos = vis(drag.r0 - (y - drag.y0), d, m);
      const dt = t - drag.lt;
      if (dt > 0) { drag.v = drag.v * .25 + (-(y - drag.ly) / dt) * .75; drag.ly = y; drag.lt = t; }
      seenT = t;
    }
    function up(t) { if (!drag) return; vel = t - drag.lt > 90 ? 0 : clamp(drag.v, -3.5, 3.5); drag = null; }

    view.addEventListener('pointerdown', e => {
      if (e.button || !e.isPrimary) return;
      view.setPointerCapture(e.pointerId);
      down(e.clientY, now());
    });
    view.addEventListener('pointermove', e => { if (e.isPrimary && drag && !drag.auto) move(e.clientY, now()); });
    view.addEventListener('lostpointercapture', e => { if (e.isPrimary) up(now()); });
    function scrollBy(delta) {
      const [d, m] = dims();
      pos = vis(raw(pos, d, m) + delta, d, m);
      vel = 0; wheelT = seenT = now();
    }
    view.addEventListener('wheel', e => {
      if (e.ctrlKey || !e.deltaY) return;
      e.preventDefault();
      A.take();
      scrollBy(e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? view.clientHeight : 1));
    }, { passive: false });
    view.addEventListener('keydown', e => {
      const h = view.clientHeight;
      const delta = { ArrowUp: -h / 8, ArrowDown: h / 8, PageUp: -h, PageDown: h }[e.key];
      if (delta == null) return;
      e.preventDefault();
      scrollBy(delta);
    });

    ctx.raf((t, dt) => {
      const [d, m] = dims();
      if (!drag && t - wheelT > 140) {
        for (let rem = dt; rem > 0;) {
          const h = Math.min(rem, 8);
          rem -= h;
          const out = pos < 0 ? pos : pos > m ? pos - m : 0;
          if (out) vel += (-W * W * out - 2 * W * vel) * h;
          else vel *= Math.pow(.997, h);
          pos += vel * h;
        }
        const out = pos < 0 ? pos : pos > m ? pos - m : 0;
        if (Math.abs(vel) < .003 && Math.abs(out) < .5) { vel = 0; pos = clamp(pos, 0, m); }
        if (vel) seenT = t;
      }
      pos = clamp(pos, -d * .45, m + d * .45);
      content.style.transform = `translateY(${-pos}px)`;
      const th = m ? d * d / (m + d) : d, over = pos < 0 ? -pos : pos > m ? pos - m : 0;
      const hh = Math.max(10, th - over);
      thumb.style.height = hh + 'px';
      thumb.style.transform = `translateY(${m ? clamp(pos / m * (d - th), 0, d - hh) : 0}px)`;
      view.classList.toggle('s8-moving', !!drag || t - seenT < 700);
    });

    const G = ghost(stage);
    function* gesture(A, x, y, dy, ms, ease, hold) {
      yield* glide(A, G, [x, y], 600);
      G.press(true); down(y, A.t); drag.auto = true;
      yield* tween(A, ms, k => { G.set(x, y + dy * k); move(y + dy * k, A.t); }, ease);
      if (hold) yield hold;
      up(A.t); G.press(false);
    }
    const A = autopilot(stage, ctx, {
      onTake() { if (drag && drag.auto) up(now()); G.show(false); G.press(false); },
      still() { const [, m] = dims(); pos = m * .4; },
      *script(A) {
        G.home(); G.show(true);
        yield 500;
        const [vx, vy] = at(view, stage, 0, 0), vw = view.clientWidth, vh = view.clientHeight, x = vx + vw * .62;
        yield* gesture(A, x, vy + vh * .25, vh * .65, 1000, easeIO, 250);   // pull past the top
        yield 1100;
        yield* gesture(A, x, vy + vh * .8, -vh * .7, 130, linear);           // flick → bounce at bottom
        yield 1500;
        yield* gesture(A, x, vy + vh * .75, -vh * .65, 1000, easeIO, 250);  // pull past the bottom
        yield 1100;
        yield* gesture(A, x, vy + vh * .2, vh * .7, 130, linear);            // flick → bounce at top
        yield 1300;
        yield* glide(A, G, [stage.clientWidth * .86, stage.clientHeight * .92], 600);
        G.show(false);
        yield 900;
      },
    });
  }

  /* ---------- 11 · Coyote Time ---------- */
  function coyote(stage, ctx) {
    const LEDGE = 46, FAR = 64, GY = 52, S = 5, SPEED = 26, GRAV = 340, JV = 98, GRACE = 120, LATE = 75;
    const R = mount(stage, 's8-ct', `<canvas class="s8-ct-cv"></canvas>
      <div class="s8-ct-hud"><button type="button" class="s8-ct-badge"></button><span class="s8-ct-note"></span></div>
      <kbd class="s8-kbd s8-ct-key">space</kbd>`);
    R.tabIndex = 0;
    R.setAttribute('role', 'group');
    R.setAttribute('aria-label', 'Coyote time platformer — click or press Space to jump');
    const cv = $(R, 'canvas'), badge = $(R, '.s8-ct-badge'), note = $(R, '.s8-ct-note'), keyEl = $(R, '.s8-ct-key');
    const col = tokens(stage);
    const C = control(stage);
    let on = true, s = null, scale = 1, endAt = 0, live = !ctx.reduced, lastSz = '';

    function setOn(v) { on = v; badge.textContent = 'coyote: ' + (v ? 'on' : 'off'); badge.setAttribute('aria-pressed', v); badge.classList.toggle('s8-off', !v); }
    function reset() {
      s = { x: 3, y: GY - S, vy: 0, ground: true, t: 0, tLeave: null, jumped: false, ok: null, jx: 0, jy: 0, trail: [], tt: 0, dead: false, fin: false };
      if (ctx.reduced) {
        live = false; lastSz = '';
        for (let x = 3; x < LEDGE; x += 1.2) s.trail.push([x + S / 2, GY - S / 2]);
        Object.assign(s, { x: LEDGE + 1.3, y: GY - S + .2, ground: false, tLeave: 0, t: 55 });
      }
      scale = 1; endAt = 0;
      note.textContent = ''; note.className = 's8-ct-note';
    }
    const onPlat = x => x < LEDGE || x + S > FAR;
    function jump() {
      retrigger(keyEl, 's8-press');
      if (s.fin || s.dead) return;
      if (s.ground) { s.vy = -JV; s.ground = false; s.jumped = true; return; }
      if (s.jumped || s.tLeave == null || s.ok != null) return;
      const late = s.t - s.tLeave;
      s.jx = s.x; s.jy = s.y;
      s.ok = on && late <= GRACE;
      if (s.ok) { s.vy = -JV; s.jumped = true; }
      note.textContent = `jump +${Math.round(late)}ms ${s.ok ? '✓' : '✕'}`;
      note.className = 's8-ct-note s8-show' + (s.ok ? '' : ' s8-bad');
    }
    function step(dt) {
      const h = dt / 1000;
      s.t += dt;
      if (!s.dead) s.x += SPEED * h;
      if (s.ground) {
        if (!onPlat(s.x)) { s.ground = false; s.tLeave = s.t; s.vy = 0; }
      } else {
        const prev = s.y + S;
        s.vy += GRAV * h; s.y += s.vy * h;
        const bottom = s.y + S;
        if (s.vy > 0 && prev <= GY + .01 && bottom >= GY && onPlat(s.x)) { s.y = GY - S; s.vy = 0; s.ground = true; s.jumped = false; }
        else if (bottom > GY + .01 && s.x + S > FAR && s.x < FAR) { s.x = FAR - S; s.dead = true; }
      }
      s.tt += dt;
      if (s.tt > 45) { s.tt = 0; s.trail.push([s.x + S / 2, s.y + S / 2]); }
      if (s.y > 95 || s.x > 101) s.fin = true;
    }
    function draw() {
      const [g, w, h] = fit(cv);
      g.clearRect(0, 0, w, h);
      const k = Math.min(w / 100, h / 75), ox = (w - 100 * k) / 2, oy = (h - 75 * k) / 2;
      g.save(); g.translate(ox, oy); g.scale(k, k);
      const L = -ox / k - 1, Rt = 101 + ox / k, B = 76 + oy / k;
      g.fillStyle = col.ink;
      g.fillRect(L, GY, LEDGE - L, B - GY);
      g.fillRect(FAR, GY, Rt - FAR, B - GY);
      g.fillStyle = col.muted; g.globalAlpha = .45;
      for (const [x, y] of s.trail) { g.beginPath(); g.arc(x, y, .55, 0, 7); g.fill(); }
      g.globalAlpha = 1;
      const since = s.tLeave == null ? -1 : s.t - s.tLeave;
      if (on && !s.ground && !s.jumped && s.ok == null && since >= 0 && since <= GRACE) {
        const f = since / GRACE;
        g.fillStyle = col.accent; g.globalAlpha = .16 * (1 - f * .5);
        g.fillRect(LEDGE, GY, s.x + S - LEDGE, 2.4);
        g.globalAlpha = 1 - f * .5;
        g.strokeStyle = col.accent; g.lineWidth = .7; g.setLineDash([1.6, 1.2]);
        g.beginPath(); g.moveTo(LEDGE, GY + .35); g.lineTo(s.x + S, GY + .35); g.stroke();
        g.setLineDash([]); g.globalAlpha = 1;
        const cx = s.x + S / 2, cy = s.y - 4.4;
        g.lineWidth = .9;
        g.strokeStyle = col.line; g.beginPath(); g.arc(cx, cy, 2.4, 0, 7); g.stroke();
        g.strokeStyle = col.accent; g.beginPath(); g.arc(cx, cy, 2.4, -Math.PI / 2, -Math.PI / 2 + (1 - f) * Math.PI * 2); g.stroke();
      }
      if (s.ok != null) {
        g.strokeStyle = s.ok ? col.accent : col.muted; g.lineWidth = .6;
        g.beginPath(); g.arc(s.jx + S / 2, s.jy + S / 2, 1.8, 0, 7); g.stroke();
      }
      g.fillStyle = s.dead ? col.muted : col.accent;
      g.beginPath();
      if (g.roundRect) g.roundRect(s.x, s.y, S, S, 1.1); else g.rect(s.x, s.y, S, S);
      g.fill();
      g.fillStyle = '#fff';
      g.fillRect(s.x + S - 1.9, s.y + 1.2, .9, 1.4);
      g.restore();
    }

    R.addEventListener('pointerdown', e => {
      if (e.button || e.target === badge) return;
      live = true; jump();
    });
    R.addEventListener('keydown', e => {
      if (e.target !== R || (e.key !== ' ' && e.key !== 'ArrowUp' && e.key !== 'Enter')) return;
      e.preventDefault();
      if (!e.repeat) { live = true; jump(); }
    });
    badge.addEventListener('click', () => setOn(!on));

    setOn(true); reset();
    ctx.raf((t, dt) => {
      const auto = !C.user && !ctx.reduced;
      if (!live) {
        const sz = sizeKey(cv) + on;
        if (sz !== lastSz) { lastSz = sz; draw(); }
        return;
      }
      const near = !s.fin && !s.dead && s.x > LEDGE - 4 && s.x < LEDGE + 6;
      scale = lerp(scale, near ? .25 : 1, 1 - Math.exp(-dt / 90));
      for (let rem = dt * scale; rem > 0;) {
        const h = Math.min(rem, 8);
        rem -= h;
        step(h);
        if (auto && !s.ground && !s.jumped && s.ok == null && s.tLeave != null && s.t - s.tLeave >= LATE) jump();
      }
      if (s.fin) {
        if (!endAt) endAt = t + 700;
        else if (t >= endAt) { if (auto) setOn(!on); reset(); }
      }
      draw();
    });
  }

  /* ---------- 12 · Optimistic UI ---------- */
  function optimistic(stage, ctx) {
    const R = mount(stage, 's8-op', `
      <div class="s8-op-card s8-panel">
        <div class="s8-op-head"><span class="s8-op-av">L</span><b>lin.mo</b><span class="s8-op-when">2h</span></div>
        <div class="s8-op-img">${ICON.art}</div>
        <div class="s8-op-bar"><button type="button" class="s8-op-like" aria-pressed="false" aria-label="Like">${ICON.heart}</button><span class="s8-op-n">128</span><span class="s8-op-st" aria-live="polite"></span></div>
      </div>`);
    const btn = $(R, '.s8-op-like'), num = $(R, '.s8-op-n'), st = $(R, '.s8-op-st'), bar = $(R, '.s8-op-bar');
    let server = { liked: false, n: 128 }, ui = server, syncT, stT, autoK = 0;

    function render() { btn.classList.toggle('s8-on', ui.liked); btn.setAttribute('aria-pressed', ui.liked); num.textContent = ui.n; }
    function status(kind, text) {
      st.className = 's8-op-st s8-vis s8-' + kind; st.textContent = text;
      clearTimeout(stT);
      if (kind !== 'sync') stT = setTimeout(() => st.classList.remove('s8-vis'), kind === 'fail' ? 2200 : 1400);
    }
    function click(ok) {
      ui = { liked: !ui.liked, n: ui.n + (ui.liked ? -1 : 1) };
      render();
      if (ui.liked) retrigger(btn, 's8-pop');
      retrigger(num, 's8-bump');
      clearTimeout(syncT);
      if (ok == null) ok = Math.random() > .25;
      status('sync', 'syncing…');
      syncT = setTimeout(() => {
        if (ok) { server = ui; status('ok', 'saved ✓'); return; }
        ui = server; render();
        retrigger(bar, 's8-shake');
        status('fail', 'failed — reverted');
      }, 800);
    }
    btn.addEventListener('click', () => click());

    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      *script(A) {
        G.home(); G.show(true);
        yield 600;
        yield* glide(A, G, at(btn, stage, .6, .65), 900);
        for (let i = 0; i < 4; i++) {
          yield 500;
          yield* tap(G);
          click(autoK++ % 4 !== 2);
          yield 2300;
        }
        yield* glide(A, G, [stage.clientWidth * .86, stage.clientHeight * .92], 600);
        G.show(false);
        yield 700;
      },
    });
  }

  // Repeat unattended loads; a manual replay runs once and leaves the result up.
  function loadingCycle(stage, ctx, trigger, duration, cycle, render, preview) {
    const C = control(stage);
    let start = ctx.reduced ? null : now();
    render(ctx.reduced ? preview : 0);
    trigger.addEventListener('click', () => { start = now(); render(0); });
    ctx.raf(t => {
      if (start === null) return;
      let elapsed = Math.max(0, t - start);
      if (C.user && elapsed >= duration) { start = null; render(duration); return; }
      if (elapsed >= cycle) { start = t; elapsed = 0; }
      render(elapsed);
    });
  }

  /* ---------- 13 · Perceived Latency ---------- */
  function perceived(stage, ctx) {
    const LOAD = 2400, CYCLE = 5200;
    const card = `<div class="s8-pl-c">
        <div class="s8-pl-p s8-pl-img" data-at="1500"></div>
        <div class="s8-pl-p s8-pl-who" data-at="400"><span class="s8-pl-av"></span><span>Lin Mo · 4 min</span></div>
        <div class="s8-pl-p s8-pl-h" data-at="900"><span>Weekend in Lisbon</span></div>
        <div class="s8-pl-p s8-pl-body" data-at="2400"><span>Tiled streets, late light and custard tarts.</span></div>
      </div>`;
    const R = mount(stage, 's8-pl', `
      <div class="s8-pl-pane s8-pl-slow"><div class="s8-pl-top"><span class="s8-pl-t">0.0s</span></div><div class="s8-pl-spin"></div>${card}</div>
      <div class="s8-pl-pane s8-pl-fast"><i class="s8-pl-bar"></i><div class="s8-pl-top"><span class="s8-pl-t">0.0s</span></div>${card}</div>`);
    const slow = $(R, '.s8-pl-slow'), fast = $(R, '.s8-pl-fast'), bar = $(R, '.s8-pl-bar');
    const timers = $$(R, '.s8-pl-t'), parts = $$(fast, '.s8-pl-p');
    R.tabIndex = 0;
    R.setAttribute('role', 'button');
    R.setAttribute('aria-label', 'Replay loading comparison');
    R.addEventListener('keydown', e => {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      e.preventDefault();
      if (!e.repeat) R.click();
    });

    function render(e) {
      const done = e >= LOAD, txt = (Math.min(e, LOAD) / 1000).toFixed(1) + 's';
      timers.forEach(n => { if (n.textContent !== txt) n.textContent = txt; });
      slow.classList.toggle('s8-done', done);
      fast.classList.toggle('s8-done', done);
      parts.forEach(p => p.classList.toggle('s8-pl-sk', e < +p.dataset.at));
      bar.style.transform = `scaleX(${done ? 1 : .92 * easeOut(e / LOAD)})`;
      bar.style.opacity = e >= LOAD + 350 ? 0 : 1;
      R.classList.toggle('s8-reset', e > CYCLE - 350);
    }
    loadingCycle(stage, ctx, R, LOAD + 350, CYCLE, render, 1300);
  }

  const HOME = stage => [stage.clientWidth * .86, stage.clientHeight * .92];
  const sizeKey = cv => cv.clientWidth + 'x' + cv.clientHeight;

  /* ---------- 14 · Skeleton Screen ---------- */
  function skeleton(stage, ctx) {
    const LOAD = 1900, CYCLE = 5800;
    const ROWS = [['Lin Mo', '4m', 'Tiled streets and late light', '#ff8a5c'], ['Ava Ruiz', '12m', 'New type specimen is live', 'var(--accent-2)'], ['Sam Okoye', '1h', 'Notes from the design review', 'var(--ink)']];
    const R = mount(stage, 's8-sk s8-load', `
      <div class="s8-sk-card s8-panel">
        <div class="s8-sk-bar"><b>Feed</b><button type="button" class="s8-sk-re" aria-label="Reload feed">↻</button></div>
        <div class="s8-sk-list">${ROWS.map(([n, t, x, c], i) => `
          <div class="s8-sk-row" style="--c:${c}">
            <span class="s8-sk-b s8-sk-av" style="--d:${i * 2}"></span>
            <span class="s8-sk-tx"><span class="s8-sk-b s8-sk-nm" style="--d:${i * 2}"><b>${n}</b> · ${t}</span><span class="s8-sk-b s8-sk-ln" style="--d:${i * 2 + 1}">${x}</span></span>
            <span class="s8-sk-b s8-sk-th" style="--d:${i * 2 + 1}"></span>
          </div>`).join('')}<i class="s8-sk-sheen"></i></div>
      </div>`);
    const list = $(R, '.s8-sk-list');
    let loading;
    loadingCycle(stage, ctx, $(R, '.s8-sk-re'), LOAD, CYCLE, elapsed => {
      const busy = elapsed < LOAD;
      if (loading === busy) return;
      loading = busy;
      R.classList.toggle('s8-load', busy);
      list.setAttribute('aria-busy', busy);
    }, 0);
  }

  /* ---------- 15 · Inline Validation ---------- */
  function validation(stage, ctx) {
    const R = mount(stage, 's8-iv', `
      <div class="s8-iv-card s8-panel">
        <div class="s8-iv-lr"><label for="mail">Email</label><span class="s8-iv-msg" id="mail-msg" aria-live="polite"></span></div>
        <div class="s8-iv-field"><input class="s8-iv-in" id="mail" type="text" inputmode="email" placeholder="you@example.com" autocomplete="off" spellcheck="false" aria-describedby="mail-msg"><i class="s8-iv-ic" aria-hidden="true"></i></div>
        <div class="s8-iv-lr"><label for="sample">Sample password</label><span class="s8-iv-msg" id="sample-msg" aria-live="polite"></span></div>
        <div class="s8-iv-field"><input class="s8-iv-in s8-iv-pw" id="sample" type="text" placeholder="Try Sunset42" autocomplete="off" spellcheck="false" aria-describedby="sample-msg rules"><i class="s8-iv-ic" aria-hidden="true"></i></div>
        <ul class="s8-iv-rules" id="rules"><li data-r="len">8+ characters</li><li data-r="num">1 number</li><li data-r="up">1 capital</li></ul>
      </div>`);
    const [mail, pw] = $$(R, '.s8-iv-in'), [fm, fp] = $$(R, '.s8-iv-field'), [mm, pm] = $$(R, '.s8-iv-msg'), rules = $$(R, '.s8-iv-rules li');
    const TESTS = { len: v => v.length >= 8, num: v => /\d/.test(v), up: v => /[A-Z]/.test(v) };
    function state(field, msg, st, text) {
      field.firstElementChild.setAttribute('aria-invalid', st === 'err');
      field.classList.toggle('s8-err', st === 'err');
      field.classList.toggle('s8-ok', st === 'ok');
      const cls = 's8-iv-msg' + (st ? ' s8-' + st : '');
      if (msg.className !== cls || msg.textContent !== text) { msg.className = cls; msg.textContent = text; }
    }
    function checkMail(final) {
      const v = mail.value.trim();
      if (!v) return state(fm, mm, '', '');
      if (/^[^\s@]+@[^\s@.]+(\.[^\s@.]+)*\.[a-z]{2,}$/i.test(v)) return state(fm, mm, 'ok', 'Looks good');
      if (/\s/.test(v)) return state(fm, mm, 'err', 'No spaces');
      const n = v.split('@').length - 1;
      if (!n) return final ? state(fm, mm, 'err', 'Missing @') : state(fm, mm, '', '');
      if (n > 1) return state(fm, mm, 'err', 'Only one @');
      if (v.startsWith('@')) return state(fm, mm, 'err', 'Add a name');
      if (v.endsWith('@')) return state(fm, mm, 'err', 'Add a domain');
      return state(fm, mm, 'err', 'Add .com or .io');
    }
    function checkPw(final) {
      const v = pw.value;
      let n = 0;
      rules.forEach(li => {
        const ok = TESTS[li.dataset.r](v);
        n += ok;
        if (li.classList.contains('s8-ok') !== ok) { li.classList.toggle('s8-ok', ok); if (ok) retrigger(li, 's8-iv-hit'); }
      });
      if (!v) state(fp, pm, '', '');
      else if (n === 3) state(fp, pm, 'ok', '3/3 met');
      else state(fp, pm, final ? 'err' : '', n + '/3');
    }
    mail.addEventListener('input', () => checkMail(false));
    mail.addEventListener('blur', () => checkMail(true));
    pw.addEventListener('input', () => checkPw(false));
    pw.addEventListener('blur', () => checkPw(true));
    const unfake = () => { fm.classList.remove('s8-fake'); fp.classList.remove('s8-fake'); };
    function clear() { mail.value = pw.value = ''; checkMail(false); checkPw(false); unfake(); }

    autopilot(stage, ctx, {
      onTake: unfake,
      still() { mail.value = 'mia@studio'; pw.value = 'Sunset4'; checkMail(false); checkPw(false); },
      *script() {
        clear();
        yield 900;
        fm.classList.add('s8-fake');
        yield* typeInto(mail, 'mia', 170); yield 300;
        yield* typeInto(mail, '@', 170); yield 1000;
        yield* typeInto(mail, 'studio', 150); yield 900;
        yield* typeInto(mail, '.io', 190); yield 1000;
        fm.classList.remove('s8-fake'); fp.classList.add('s8-fake');
        yield 400;
        yield* typeInto(pw, 'Sun', 220); yield 600;
        yield* typeInto(pw, 'set', 170); yield 500;
        yield* typeInto(pw, '4', 200); yield 800;
        yield* typeInto(pw, '2', 200); yield 700;
        fp.classList.remove('s8-fake');
        yield 2200;
      },
    });
  }

  /* ---------- 16 · Auto-save ---------- */
  function autosave(stage, ctx) {
    const IDLE = 900, SAVE = 700, BASE = 'Pack: passport, charger';
    const R = mount(stage, 's8-as', `
      <div class="s8-as-card s8-panel">
        <div class="s8-as-bar"><b>Trip notes</b><span class="s8-as-st s8-saved" aria-live="polite"><i class="s8-as-dot"></i><span class="s8-as-tx">Saved in demo</span></span></div>
        <textarea class="s8-as-ta" autocomplete="off" spellcheck="false" aria-label="Trip notes"></textarea>
      </div>`);
    const ta = $(R, '.s8-as-ta'), st = $(R, '.s8-as-st'), tx = $(R, '.s8-as-tx'), card = $(R, '.s8-as-card');
    let mode = 'saved', due = 0, saved = BASE;
    ta.value = saved;
    function set(m) {
      if (m === mode) return;
      mode = m;
      st.className = 's8-as-st s8-' + m;
      tx.textContent = m === 'saved' ? 'Saved in demo' : m === 'saving' ? 'Saving…' : 'Edited';
      retrigger(tx, 's8-as-new');
    }
    ta.addEventListener('input', () => {
      due = now() + IDLE;
      set(ta.value === saved ? 'saved' : 'edited');
    });
    ctx.raf(t => {
      if (mode === 'saved' || t < due) return;
      if (mode === 'edited') { due = t + SAVE; set('saving'); }
      else { saved = ta.value; set('saved'); }
    });
    function reset() { saved = ta.value = BASE; ta.scrollTop = 0; set('saved'); card.classList.remove('s8-fake'); }

    autopilot(stage, ctx, {
      onTake() { card.classList.remove('s8-fake'); },
      *script() {
        reset();
        yield 1100;
        card.classList.add('s8-fake');
        yield* typeInto(ta, ', sunscreen', 120);
        yield 2400;
        yield* typeInto(ta, '\nTaxi at 6:00', 130);
        card.classList.remove('s8-fake');
        yield 2900;
      },
    });
  }

  /* ---------- 17 · Throttle (pairs with Debounce) ---------- */
  function throttle(stage, ctx) {
    const GAP = 400, SPAN = 4000;
    const R = mount(stage, 's8-th', `
      <div class="s8-db-box">
        <div class="s8-th-pad" tabindex="0" role="button" aria-label="Move the pointer here, or hold Space"><canvas class="s8-th-pc"></canvas><span class="s8-th-ph">move here</span></div>
        <div class="s8-db-tl"><canvas class="s8-db-cv"></canvas></div>
        <div class="s8-db-foot"><span class="s8-th-every">once per <b>${GAP}ms</b></span><span class="s8-db-cnt">events <b class="s8-th-e">0</b> · fired <b class="s8-db-f">0</b></span></div>
      </div>`);
    const pad = $(R, '.s8-th-pad'), pc = $(R, '.s8-th-pc'), cv = $(R, '.s8-db-cv'), eEl = $(R, '.s8-th-e'), fEl = $(R, '.s8-db-f');
    const col = tokens(stage);
    let evs = [], fires = [], pts = [], lastFire = -1e9, nE = 0, nF = 0, frozen = 0, calm = 0, lastSz = '';

    function ev(t, x, y) {
      const f = t - lastFire >= GAP;
      evs.push({ t, f }); pts.push({ t, f, x, y }); nE++;
      if (f) { lastFire = t; fires.push(t); nF++; }
      eEl.textContent = nE; fEl.textContent = nF;
      R.classList.add('s8-used');
      calm = 0;
    }
    const padPoint = p => [pad.clientWidth * (.5 - .38 * Math.cos(p * Math.PI * 2)), pad.clientHeight * (.5 + .3 * Math.sin(p * Math.PI * 4))];
    const padXY = e => { const r = pad.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    // ignore the synthetic moves browsers send when the page scrolls under a resting cursor
    let sx = null, sy = null;
    pad.addEventListener('pointermove', e => {
      const moved = sx !== null && (e.screenX !== sx || e.screenY !== sy);
      sx = e.screenX; sy = e.screenY;
      if (!moved || (e.pointerType !== 'mouse' && !e.buttons)) return;
      A.take(); frozen = 0; ev(now(), ...padXY(e));
    });
    pad.addEventListener('pointerleave', () => { sx = sy = null; });
    pad.addEventListener('pointerdown', e => { frozen = 0; ev(now(), ...padXY(e)); });
    pad.addEventListener('keydown', e => {
      if (e.key !== ' ' && e.key !== 'Enter') return;
      e.preventDefault();
      frozen = 0;
      ev(now(), ...padPoint(Math.random()));
    });

    function drawTL(T) {
      const [g, w, h] = fit(cv);
      g.clearRect(0, 0, w, h);
      g.font = `10px ${col.mono}`; g.textBaseline = 'middle';
      const x0 = Math.ceil(g.measureText('events').width) + 16, x1 = w - 8, y1 = h * .32, y2 = h * .7;
      const X = t => x1 - (T - t) / SPAN * (x1 - x0);
      g.fillStyle = col.muted;
      g.fillText('events', 8, y1); g.fillText('fired', 8, y2);
      g.strokeStyle = col.line; g.lineWidth = 1;
      g.beginPath(); g.moveTo(x0, y1); g.lineTo(x1, y1); g.moveTo(x0, y2); g.lineTo(x1, y2); g.stroke();
      g.save();
      g.beginPath(); g.rect(x0 - 5, 0, x1 - x0 + 10, h); g.clip();
      // the locked window after each call
      g.fillStyle = col.accent; g.globalAlpha = .13;
      for (const f of fires) { const a = X(f), b = X(Math.min(f + GAP, T)); g.fillRect(a, y2 - 6, b - a, 12); }
      // dropped events: short and faint; the ones that got through: tall, linked to their call
      g.globalAlpha = .5; g.strokeStyle = col.muted; g.lineWidth = 1;
      g.beginPath();
      for (const e of evs) if (!e.f) { const x = X(e.t); g.moveTo(x, y1 - 4); g.lineTo(x, y1 + 4); }
      g.stroke();
      g.globalAlpha = .45; g.strokeStyle = col.accent; g.setLineDash([2, 2]);
      g.beginPath();
      for (const f of fires) { const x = X(f); g.moveTo(x, y1 + 7); g.lineTo(x, y2 - 4); }
      g.stroke(); g.setLineDash([]);
      g.globalAlpha = 1; g.strokeStyle = col.ink; g.lineWidth = 1.5;
      g.beginPath();
      for (const e of evs) if (e.f) { const x = X(e.t); g.moveTo(x, y1 - 7); g.lineTo(x, y1 + 7); }
      g.stroke();
      g.fillStyle = col.accent;
      for (const f of fires) { g.beginPath(); g.arc(X(f), y2, 4, 0, 7); g.fill(); }
      const done = fires.filter(f => f + GAP <= T), lf = done[done.length - 1];
      if (lf != null && X(lf + GAP) - X(lf) > 28) {
        g.font = `9px ${col.mono}`; g.textAlign = 'center';
        g.fillText(GAP + 'ms', (X(lf) + X(lf + GAP)) / 2, y2 - 11);
        g.textAlign = 'start';
      }
      g.restore();
      g.strokeStyle = col.line; g.setLineDash([2, 3]);
      g.beginPath(); g.moveTo(x1, 4); g.lineTo(x1, h - 4); g.stroke(); g.setLineDash([]);
    }
    function drawPad(T) {
      const [g, w, h] = fit(pc);
      g.clearRect(0, 0, w, h);
      g.fillStyle = col.muted;
      for (const p of pts) if (!p.f) { const a = 1 - (T - p.t) / 800; if (a > 0) { g.globalAlpha = a * .7; g.fillRect(p.x - 1, p.y - 1, 2, 2); } }
      const fp = pts.filter(p => p.f && T - p.t < 1800);
      g.strokeStyle = col.accent; g.lineWidth = 1.2;
      for (let i = 1; i < fp.length; i++) {
        g.globalAlpha = .5 * (1 - (T - fp[i].t) / 1800);
        g.beginPath(); g.moveTo(fp[i - 1].x, fp[i - 1].y); g.lineTo(fp[i].x, fp[i].y); g.stroke();
      }
      g.fillStyle = col.accent;
      for (const p of fp) { g.globalAlpha = Math.max(0, 1 - (T - p.t) / 1800); g.beginPath(); g.arc(p.x, p.y, 3.5, 0, 7); g.fill(); }
      g.globalAlpha = 1;
      const lp = fp[fp.length - 1];
      if (lp && T - lp.t < GAP) {   // cooldown ring around the latest call
        g.lineWidth = 1.5;
        g.beginPath(); g.arc(lp.x, lp.y, 8, -Math.PI / 2, -Math.PI / 2 + (1 - (T - lp.t) / GAP) * Math.PI * 2); g.stroke();
      }
    }
    ctx.raf(t => {
      const T = frozen || t;
      if (evs.length && T - evs[0].t > SPAN + 300) evs = evs.filter(e => T - e.t < SPAN + 300);
      if (fires.length && T - fires[0] > SPAN + 300) fires = fires.filter(f => T - f < SPAN + 300);
      if (pts.length && T - pts[0].t > 1900) pts = pts.filter(p => T - p.t < 1900);
      const sz = sizeKey(cv) + sizeKey(pc);
      const still = frozen || (!evs.length && !fires.length && !pts.length);
      if (still && calm > 1 && sz === lastSz) return;
      calm = still ? calm + 1 : 0; lastSz = sz;
      drawTL(T); drawPad(T);
    });

    const G = ghost(stage);
    const A = autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      still() {
        const T = frozen = now();
        for (let t = T - 3300; t < T - 500; t += 16) ev(t, ...padPoint((t - T + 3300) / 2800));
      },
      *script(A) {
        G.home(); G.show(true);
        yield 500;
        for (let k = 0; k < 2; k++) {
          yield* glide(A, G, at(pad, stage, .12, .5), 700);
          yield* tween(A, 2600, p => {
            const [x, y] = padPoint(p), [px, py] = at(pad, stage, 0, 0);
            G.set(px + x, py + y);
            ev(A.t, x, y);
          }, linear);
          yield 1300;
        }
        yield* glide(A, G, HOME(stage), 600);
        G.show(false);
        yield 1500;
      },
    });
  }

  /* ---------- 18 · Onboarding / Coach Marks ---------- */
  function coach(stage, ctx) {
    const STEPS = [['Search', 'Find any file or command.'], ['Projects', 'Everything you make lives here.'], ['Create', 'Start something new.']];
    const R = mount(stage, 's8-cm', `
      <div class="s8-cm-app">
        <div class="s8-cm-top"><span class="s8-cm-logo"></span><span class="s8-cm-search" data-s="0">${ICON.search}<span>Search</span></span><button type="button" class="s8-cm-new" data-s="2">+ New</button></div>
        <div class="s8-cm-body"><div class="s8-cm-side" data-s="1"><i></i><i></i><i></i><i></i></div><div class="s8-cm-main"><i></i><i></i><i></i><i></i></div></div>
        <button type="button" class="s8-cm-help" aria-label="Start tour">?</button>
      </div>
      <div class="s8-cm-spot"></div>
      <div class="s8-cm-tip" role="dialog" aria-label="Product tour">
        <b class="s8-cm-h"></b><p class="s8-cm-p"></p>
        <div class="s8-cm-ft"><span class="s8-cm-n"></span><button type="button" class="s8-cm-skip">Skip</button><button type="button" class="s8-cm-next">Next</button></div>
      </div>`);
    const spot = $(R, '.s8-cm-spot'), tip = $(R, '.s8-cm-tip'), hEl = $(R, '.s8-cm-h'), pEl = $(R, '.s8-cm-p'), nEl = $(R, '.s8-cm-n'),
      next = $(R, '.s8-cm-next'), help = $(R, '.s8-cm-help');
    const app = $(R, '.s8-cm-app');
    const targets = STEPS.map((_, i) => $(R, `[data-s="${i}"]`));
    let step = -1;
    tip.inert = true;

    function place() {
      if (step < 0) return;
      const s = R.getBoundingClientRect(), r = targets[step].getBoundingClientRect(), p = 4, gap = 9, m = 6;
      const x = r.left - s.left - p, y = r.top - s.top - p, w = r.width + p * 2, h = r.height + p * 2;
      spot.style.transform = `translate(${x}px,${y}px)`;
      spot.style.width = w + 'px'; spot.style.height = h + 'px';
      const SW = R.clientWidth, SH = R.clientHeight, tw = tip.offsetWidth, th = tip.offsetHeight;
      let tx, ty, side;
      if (y + h + gap + th <= SH - m) { side = 'b'; ty = y + h + gap; }
      else if (y - gap - th >= m) { side = 't'; ty = y - gap - th; }
      else side = 'r';
      if (side === 'r') {
        tx = Math.min(x + w + gap, SW - tw - m);
        ty = clamp(y + h / 2 - th / 2, m, SH - th - m);
        tip.style.setProperty('--ay', clamp(y + h / 2 - ty, 12, th - 12) + 'px');
      } else {
        tx = clamp(x + w / 2 - tw / 2, m, SW - tw - m);
        tip.style.setProperty('--ax', clamp(x + w / 2 - tx, 12, tw - 12) + 'px');
      }
      tip.dataset.side = side;
      tip.style.transform = `translate(${tx}px,${ty}px)`;
    }
    function show(i, jump) {
      step = i;
      const had = tip.contains(document.activeElement);
      R.classList.toggle('s8-tour', i >= 0);
      app.inert = i >= 0;
      tip.inert = i < 0;
      if (i < 0) { if (had) focus(help); return; }
      hEl.textContent = STEPS[i][0]; pEl.textContent = STEPS[i][1]; nEl.textContent = `${i + 1}/${STEPS.length}`;
      next.textContent = i === STEPS.length - 1 ? 'Done' : 'Next';
      if (jump) R.classList.add('s8-cm-jump');
      place();
      if (jump) { void R.offsetWidth; R.classList.remove('s8-cm-jump'); }
      else retrigger(tip, 's8-cm-swap');
    }
    const advance = () => show(step + 1 < STEPS.length ? step + 1 : -1);
    next.addEventListener('click', advance);
    $(R, '.s8-cm-skip').addEventListener('click', () => show(-1));
    help.addEventListener('click', () => { show(0, true); focus(next); });
    targets[2].addEventListener('click', () => { show(2, true); focus(next); });
    onEscape(() => step >= 0, () => show(-1));
    if (window.ResizeObserver) new ResizeObserver(() => place()).observe(stage);

    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      still() { show(1, true); },
      *script(A) {
        show(-1);
        G.home(); G.show(true);
        yield 700;
        yield* glide(A, G, at(help, stage, .55, .6), 800);
        yield* tap(G);
        show(0, true);
        yield 1500;
        for (let i = 0; i < STEPS.length; i++) {
          yield* glide(A, G, at(next, stage, .6, .65), 650);
          yield 250;
          yield* tap(G);
          advance();
          yield i < STEPS.length - 1 ? 1700 : 500;
        }
        yield* glide(A, G, HOME(stage), 600);
        G.show(false);
        yield 1300;
      },
    });
  }

  /* ---------- 19 · Confirmation Dialog ---------- */
  function confirmDialog(stage, ctx) {
    const R = mount(stage, 's8-cf', `
      <div class="s8-cf-card s8-panel">
        <div class="s8-cf-item">
          <span class="s8-cf-ic"></span>
          <span class="s8-cf-tx"><b>Q3 Launch Plan</b><span>12 files · edited 2h ago</span></span>
          <button type="button" class="s8-cf-del">${ICON.trash}<span>Delete</span></button>
        </div>
        <div class="s8-cf-empty">No projects</div>
      </div>
      <div class="s8-cf-scrim"></div>
      <div class="s8-cf-dlg" role="alertdialog" aria-modal="true" aria-label="Delete project?">
        <b class="s8-cf-h">Delete project?</b>
        <p class="s8-cf-p">“Q3 Launch Plan” and its 12 files will be permanently deleted.</p>
        <div class="s8-cf-btns"><button type="button" class="s8-cf-no">Cancel</button><button type="button" class="s8-cf-yes">Delete</button></div>
      </div>
      <div class="s8-toast" role="status"></div>`);
    const del = $(R, '.s8-cf-del'), dlg = $(R, '.s8-cf-dlg'), no = $(R, '.s8-cf-no'), yes = $(R, '.s8-cf-yes'), toastEl = $(R, '.s8-toast');
    let open = false, tm = 0;
    dlg.inert = true;
    function setOpen(v, user) {
      const had = dlg.contains(document.activeElement);
      open = v;
      R.classList.toggle('s8-open', v);
      del.inert = v;
      dlg.inert = !v;
      if (v && user) focus(no);
      else if (!v && had) focus(del);
    }
    function restore() { clearTimeout(tm); R.classList.remove('s8-gone'); }
    function remove() {
      if (dlg.contains(document.activeElement)) document.activeElement.blur();
      setOpen(false);
      R.classList.add('s8-gone');
      toastEl.textContent = 'Project deleted';
      retrigger(toastEl, 's8-show');
      clearTimeout(tm);
      tm = setTimeout(restore, 2300);
    }
    del.addEventListener('click', () => setOpen(true, true));
    no.addEventListener('click', () => setOpen(false));
    yes.addEventListener('click', remove);
    $(R, '.s8-cf-scrim').addEventListener('pointerdown', () => setOpen(false));
    onEscape(() => open, () => setOpen(false));
    R.addEventListener('keydown', e => {
      if (open && e.key === 'Tab') {   // keep focus inside the dialog
        e.preventDefault();
        focus(document.activeElement === no ? yes : no);
      }
    });

    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      still() { setOpen(true); },
      *script(A) {
        setOpen(false); restore();
        G.home(); G.show(true);
        yield 600;
        yield* glide(A, G, at(del, stage, .5, .6), 850); yield* tap(G); setOpen(true);
        yield 1100;
        yield* glide(A, G, at(no, stage, .5, .6), 600); yield* tap(G); setOpen(false);
        yield 1000;
        yield* glide(A, G, at(del, stage, .5, .6), 600); yield* tap(G); setOpen(true);
        yield 1000;
        yield* glide(A, G, at(yes, stage, .5, .6), 600); yield* tap(G); remove();
        yield 900;
        yield* glide(A, G, HOME(stage), 600);
        G.show(false);
        yield 1600;
      },
    });
  }

  /* ---------- 20 · Copy to Clipboard ---------- */
  function copyClip(stage, ctx) {
    const SNIPS = [['Text color', 'color: #21675d;'], ['Spacing', 'gap: 12px;']];
    const COPY = '<svg class="s8-cc-i s8-cc-a" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="5.5" y="5.5" width="8" height="8" rx="1.6"/><path d="M10.5 3.5v-.4A1.6 1.6 0 0 0 8.9 1.5H4.1A1.6 1.6 0 0 0 2.5 3.1v4.8a1.6 1.6 0 0 0 1.6 1.6h.4"/></svg>';
    const CHECK = '<svg class="s8-cc-i s8-cc-b" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8.5 6.5 12 13 4.5"/></svg>';
    const R = mount(stage, 's8-cc', `<div class="s8-cc-box">${SNIPS.map(([l, v]) => `
        <div class="s8-cc-lb">${l}</div>
        <div class="s8-cc-row"><code class="s8-cc-code">${esc(v)}</code><button type="button" class="s8-cc-btn" aria-label="Copy ${l} to demo clipboard">${COPY}${CHECK}<span class="s8-cc-t">Copy</span></button></div>`).join('')}
        <output class="s8-cc-preview">Demo clipboard: <code>Empty</code></output></div>`);
    const rows = $$(R, '.s8-cc-row'), preview = $(R, '.s8-cc-preview code');
    let active, timer;
    function reset() {
      active.classList.remove('s8-done');
      $(active, '.s8-cc-t').textContent = 'Copy';
      active = null;
    }
    function flash(row) {
      clearTimeout(timer);
      if (active) reset();
      active = row;
      const snippet = $(row, '.s8-cc-code');
      preview.textContent = snippet.textContent;
      row.classList.add('s8-done');
      $(row, '.s8-cc-t').textContent = 'Copied';
      retrigger(snippet, 's8-cc-hl');
      timer = setTimeout(reset, 1600);
    }
    rows.forEach(row => $(row, '.s8-cc-btn').addEventListener('click', () => flash(row)));

    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      *script(A) {
        G.home(); G.show(true);
        yield 600;
        for (const row of rows) {
          yield* glide(A, G, at($(row, '.s8-cc-btn'), stage, .45, .6), 850);
          yield 200;
          yield* tap(G);
          flash(row);
          yield 1900;
        }
        yield* glide(A, G, HOME(stage), 600);
        G.show(false);
        yield 900;
      },
    });
  }

  /* ---------- 21 · Keyboard Shortcuts ---------- */
  function shortcuts(stage, ctx) {
    const MOD = 'Ctrl/⌘';
    const WORDS = ['Ship', 'the', 'release', 'on', 'Friday'];
    const KEYS = [['b', 'Bold'], ['i', 'Italic'], ['z', 'Undo']];
    const R = mount(stage, 's8-ks', `
      <div class="s8-ks-card s8-panel">
        <div class="s8-ks-doc"></div>
        <div class="s8-ks-keys">${KEYS.map(([k, l]) => `<button type="button" class="s8-ks-sc" data-k="${k}" aria-label="${l} (${MOD}+${k.toUpperCase()})"><span class="s8-ks-combo"><kbd class="s8-kbd s8-ks-mod">${MOD}</kbd><kbd class="s8-kbd">${k.toUpperCase()}</kbd></span><span class="s8-ks-l">${l}</span></button>`).join('')}</div>
      </div>`);
    R.tabIndex = 0;
    R.setAttribute('role', 'group');
    R.setAttribute('aria-label', `Text editor: ${MOD}+B bold, ${MOD}+I italic, ${MOD}+Z undo, arrow keys pick a word`);
    const doc = $(R, '.s8-ks-doc'), btns = $$(R, '.s8-ks-sc');
    let words, sel, hist;
    function render(fresh) {
      doc.innerHTML = words.map((w, k) => `<span class="s8-ks-w${w.b ? ' s8-ks-bold' : ''}${w.i ? ' s8-ks-ital' : ''}${k === sel ? ' s8-ks-sel' : ''}${k === fresh ? ' s8-ks-new' : ''}" data-k="${k}">${w.t}</span>`).join(' ');
      btns[0].setAttribute('aria-pressed', words[sel].b);
      btns[1].setAttribute('aria-pressed', words[sel].i);
      R.setAttribute('aria-description', 'Selected word: ' + words[sel].t);
    }
    function reset() { words = WORDS.map(t => ({ t, b: false, i: false })); sel = 2; hist = []; render(); }
    function act(k) {
      const btn = btns.find(b => b.dataset.k === k);
      $$(btn, '.s8-kbd').forEach(n => retrigger(n, 's8-press'));
      if (k === 'z') {
        const prev = hist.pop();
        if (!prev) { retrigger(doc, 's8-ks-no'); return; }
        words = prev.words; sel = prev.sel; render(sel);
        return;
      }
      hist.push({ words: words.map(w => ({ ...w })), sel });
      const w = words[sel];
      if (k === 'b') w.b = !w.b; else w.i = !w.i;
      render(sel);
    }
    function pick(k) { sel = clamp(k, 0, words.length - 1); render(); }
    doc.addEventListener('click', e => { const w = e.target.closest('.s8-ks-w'); if (w) pick(+w.dataset.k); });
    btns.forEach(b => b.addEventListener('click', () => act(b.dataset.k)));
    R.addEventListener('keydown', e => {
      if (e.key === 'Meta' || e.key === 'Control') { R.classList.add('s8-ks-held'); return; }
      if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault(); pick(sel + (e.key === 'ArrowRight' ? 1 : -1)); return;
      }
      if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey) return;
      const k = e.key.toLowerCase();
      if (k !== 'b' && k !== 'i' && k !== 'z') return;
      e.preventDefault();
      act(k);
    });
    R.addEventListener('keyup', e => { if (e.key === 'Meta' || e.key === 'Control') R.classList.remove('s8-ks-held'); });
    R.addEventListener('focusout', () => R.classList.remove('s8-ks-held'));
    reset();

    const G = ghost(stage);
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      still() { words[2].b = true; words[4].i = true; render(); },
      *script(A) {
        reset();
        yield 1000;
        act('b'); yield 1200;
        act('i'); yield 1300;
        G.home(); G.show(true);
        yield* glide(A, G, at($(doc, '[data-k="4"]'), stage, .5, .7), 800);
        yield* tap(G); pick(4);
        yield 300;
        yield* glide(A, G, HOME(stage), 600);
        G.show(false);
        act('b'); yield 1300;
        act('z'); yield 900;
        act('z'); yield 900;
        act('z'); yield 1700;
      },
    });
  }

  /* ---------- 22 · Pinch to Zoom ---------- */
  const MAP = `<svg viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <rect width="400" height="300" fill="#ebe8df"/>
    <rect x="232" y="20" width="134" height="88" rx="12" fill="#dddacd"/>
    <g fill="#dcd9ce"><rect x="12" y="10" width="76" height="40" rx="3"/><rect x="12" y="72" width="76" height="18" rx="3"/><rect x="164" y="10" width="50" height="40" rx="3"/><rect x="164" y="72" width="40" height="44" rx="3"/><rect x="12" y="140" width="60" height="34" rx="3"/><rect x="164" y="140" width="60" height="30" rx="3"/><rect x="236" y="140" width="56" height="44" rx="3"/><rect x="312" y="132" width="40" height="40" rx="3"/></g>
    <path d="M-10 236C70 206 140 262 230 230S350 182 410 204V320H-10Z" fill="#cdd6fb"/>
    <g fill="none" stroke="#fff" stroke-linecap="round">
      <path stroke-width="10" d="M-10 128H410M150-10V310"/>
      <path stroke-width="6" d="M-10 60H410M60-10 330 310M300-10V200M-10 186H262"/>
      <path stroke-width="3" d="M100-10V200M226-10V190M-10 96H410M360 120V210"/>
    </g>
    <g font-family="ui-monospace,monospace" font-size="6" fill="#7a7972">
      <text x="8" y="124">Av. da Liberdade</text><text x="154" y="22" transform="rotate(90 154 22)">Rua Augusta</text>
      <text x="282" y="68">Jardim</text><text x="24" y="270" fill="#2b50ff">Rio Tejo</text><text x="236" y="182">Baixa</text>
    </g>
    <path d="M196 122c-7-9-11-14-11-19a11 11 0 0 1 22 0c0 5-4 10-11 19z" fill="#ff4f1f"/><circle cx="196" cy="103" r="4" fill="#fff"/>
  </svg>`;
  function pinch(stage, ctx) {
    const MAX = 4;
    const R = mount(stage, 's8-pz', `
      <div class="s8-pz-view" tabindex="0" role="group" aria-label="Map — use plus and minus to zoom, arrow keys to pan">
        <div class="s8-pz-map">${MAP}</div>
        <i class="s8-pz-t"></i><i class="s8-pz-t"></i>
        <div class="s8-pz-ui"><button type="button" data-d="1" aria-label="Zoom in">+</button><button type="button" data-d="-1" aria-label="Zoom out">−</button></div>
        <span class="s8-pz-z">1.0×</span>
      </div>`);
    const view = $(R, '.s8-pz-view'), map = $(R, '.s8-pz-map'), dotsEl = $$(R, '.s8-pz-t'), zEl = $(R, '.s8-pz-z');
    let s = 1, tx = 0, ty = 0;
    function apply() {
      const w = view.clientWidth, h = view.clientHeight;
      s = clamp(s, 1, MAX);
      tx = clamp(tx, w - w * s, 0); ty = clamp(ty, h - h * s, 0);
      map.style.transform = `translate(${tx}px,${ty}px) scale(${s})`;
      zEl.textContent = s.toFixed(1) + '×';
    }
    function zoomAt(cx, cy, ns) {
      ns = clamp(ns, 1, MAX);
      tx = cx - (cx - tx) * ns / s; ty = cy - (cy - ty) * ns / s; s = ns;
      apply();
    }
    function dots(p) {
      dotsEl.forEach((d, i) => {
        const q = p && p[i];
        d.classList.toggle('s8-on', !!q);
        if (q) d.style.transform = `translate(${q[0]}px,${q[1]}px)`;
      });
    }
    const pts = new Map();
    let base = null;
    const loc = e => { const r = view.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    function rebase() {
      const p = [...pts.values()];
      if (p.length >= 2) {
        const [a, b] = p;
        base = { two: true, d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, m: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], s, tx, ty };
      } else base = p.length ? { two: false, p: p[0], tx, ty } : null;
      dots(p.length >= 2 ? p : null);
    }
    view.addEventListener('pointerdown', e => {
      if (e.button || e.target.closest('.s8-pz-ui')) return;
      view.setPointerCapture(e.pointerId);
      map.classList.remove('s8-anim');
      pts.set(e.pointerId, loc(e)); rebase();
    });
    view.addEventListener('pointermove', e => {
      if (!pts.has(e.pointerId) || !base) return;
      pts.set(e.pointerId, loc(e));
      const p = [...pts.values()];
      if (base.two && p.length >= 2) {
        const [a, b] = p, d = Math.hypot(a[0] - b[0], a[1] - b[1]), m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        s = clamp(base.s * d / base.d, 1, MAX);
        tx = m[0] - (base.m[0] - base.tx) * s / base.s; ty = m[1] - (base.m[1] - base.ty) * s / base.s;
        dots(p);
      } else if (!base.two) { tx = base.tx + p[0][0] - base.p[0]; ty = base.ty + p[0][1] - base.p[1]; }
      apply();
    });
    const up = e => { if (pts.delete(e.pointerId)) rebase(); };
    view.addEventListener('pointerup', up);
    view.addEventListener('pointercancel', up);
    view.addEventListener('lostpointercapture', up);
    // trackpad pinch arrives as ctrl+wheel; a plain wheel is left to the page
    view.addEventListener('wheel', e => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      A.take();
      map.classList.remove('s8-anim');
      const [x, y] = loc(e);
      zoomAt(x, y, s * Math.exp(-clamp(e.deltaY * (e.deltaMode ? 16 : 1), -50, 50) * .01));
    }, { passive: false });
    view.addEventListener('dblclick', e => {
      if (e.target.closest('.s8-pz-ui')) return;
      map.classList.add('s8-anim');
      const [x, y] = loc(e);
      zoomAt(x, y, s > 1.5 ? 1 : 2.5);
    });
    function zoomIn(inward) {
      map.classList.add('s8-anim');
      zoomAt(view.clientWidth / 2, view.clientHeight / 2, s * (inward ? 1.6 : 1 / 1.6));
    }
    $$(R, '.s8-pz-ui button').forEach(b => b.addEventListener('click', () => zoomIn(b.dataset.d > 0)));
    view.addEventListener('keydown', e => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === '+' || e.key === '=' || e.key === '-') {
        e.preventDefault();
        zoomIn(e.key !== '-');
        return;
      }
      if (!e.key.startsWith('Arrow')) return;
      e.preventDefault();
      map.classList.remove('s8-anim');
      if (e.key === 'ArrowLeft') tx += 24;
      if (e.key === 'ArrowRight') tx -= 24;
      if (e.key === 'ArrowUp') ty += 24;
      if (e.key === 'ArrowDown') ty -= 24;
      apply();
    });
    apply();

    const A = autopilot(stage, ctx, {
      onTake() { dots(null); },
      still() { zoomAt(view.clientWidth * .49, view.clientHeight * .4, 2.4); },
      *script(A) {
        map.classList.add('s8-anim'); s = 1; tx = ty = 0; apply();
        yield 900;
        map.classList.remove('s8-anim');
        const c = [view.clientWidth * .49, view.clientHeight * .4];
        const put = k => { const dx = 11 * k, dy = 7 * k; dots([[c[0] - dx, c[1] + dy], [c[0] + dx, c[1] - dy]]); };
        put(1); yield 350;
        yield* tween(A, 1200, p => { const k = 1 + p * 2.6; put(k); zoomAt(c[0], c[1], k); });
        yield 250; dots(null);
        yield 1600;
        put(3.6); yield 350;
        yield* tween(A, 1000, p => { const k = 3.6 - p * 2.6; put(k); zoomAt(c[0], c[1], k); });
        yield 250; dots(null);
        yield 1300;
      },
    });
  }

  /* ---------- 23 · Pagination ---------- */
  function pagination(stage, ctx) {
    const PER = 4, N = 22, PAGES = Math.ceil(N / PER);
    const NAMES = ['Mia Chen', 'Leo Park', 'Ava Ruiz', 'Sam Okoye', 'Noor Haddad', 'Kai Berg', 'Iris Vale', 'Theo Marsh', 'Lena Kovač', 'Omar Said', 'Yuki Mori'];
    const ITEMS = Array.from({ length: N }, (_, i) => ['#' + (1040 + i), NAMES[(i * 7) % NAMES.length], '€' + ((i * 137) % 380 + 24)]);
    const R = mount(stage, 's8-pg', `
      <div class="s8-pg-card s8-panel">
        <div class="s8-pg-head"><b>Orders</b><span class="s8-pg-cnt"></span></div>
        <div class="s8-pg-list"></div>
        <nav class="s8-pg-nav" aria-label="Pagination"></nav>
      </div>`);
    const list = $(R, '.s8-pg-list'), nav = $(R, '.s8-pg-nav'), cnt = $(R, '.s8-pg-cnt');
    let page = 0;
    function nums() {
      const want = [...new Set([1, PAGES, page - 1, page, page + 1])].filter(p => p >= 1 && p <= PAGES).sort((a, b) => a - b);
      const out = [];
      let prev = 0;
      for (const p of want) {
        if (p - prev === 2) out.push(prev + 1); else if (p - prev > 2) out.push('…');
        out.push(p); prev = p;
      }
      return out;
    }
    function go(p, kind) {
      p = clamp(p, 1, PAGES);
      const dir = p >= page ? 1 : -1, changed = p !== page, had = nav.contains(document.activeElement);
      page = p;
      list.innerHTML = ITEMS.slice((p - 1) * PER, p * PER).map((it, k) =>
        `<div class="s8-pg-row" style="--k:${k}"><span class="s8-pg-id">${it[0]}</span><span class="s8-pg-nm">${it[1]}</span><span class="s8-pg-amt">${it[2]}</span></div>`).join('');
      list.style.setProperty('--dx', dir * 14 + 'px');
      if (changed) retrigger(list, 's8-pg-in');
      cnt.textContent = `${(p - 1) * PER + 1}–${Math.min(p * PER, N)} of ${N}`;
      nav.innerHTML = `<button type="button" class="s8-pg-b s8-pg-arr s8-pg-prev" data-p="${p - 1}" aria-label="Previous page"${p === 1 ? ' disabled' : ''}>‹</button>` +
        nums().map(x => x === '…' ? '<span class="s8-pg-gap">…</span>'
          : `<button type="button" class="s8-pg-b${x === p ? ' s8-cur' : ''}" data-p="${x}"${x === p ? ' aria-current="page"' : ''}>${x}</button>`).join('') +
        `<button type="button" class="s8-pg-b s8-pg-arr s8-pg-next" data-p="${p + 1}" aria-label="Next page"${p === PAGES ? ' disabled' : ''}>›</button>`;
      if (had) {   // keep keyboard focus on the equivalent control after re-render
        const arrow = kind && $(nav, '.s8-pg-' + kind);
        focus(arrow && !arrow.disabled ? arrow : $(nav, '.s8-cur'));
      }
    }
    nav.addEventListener('click', e => {
      const b = e.target.closest('.s8-pg-b');
      if (!b || b.disabled) return;
      go(+b.dataset.p, b.classList.contains('s8-pg-prev') ? 'prev' : b.classList.contains('s8-pg-next') ? 'next' : '');
    });
    nav.addEventListener('keydown', e => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      e.preventDefault();
      go(page + (e.key === 'ArrowRight' ? 1 : -1));
    });
    go(1);

    const G = ghost(stage);
    const num = n => $(nav, `.s8-pg-b:not(.s8-pg-arr)[data-p="${n}"]`);
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      still() { go(3); },
      *script(A) {
        go(1);
        G.home(); G.show(true);
        yield 600;
        for (const pick of [() => $(nav, '.s8-pg-next'), () => $(nav, '.s8-pg-next'), () => num(PAGES), () => num(1)]) {
          const b = pick();
          if (!b) break;
          yield* glide(A, G, at(b, stage, .5, .62), 700);
          yield* tap(G);
          go(+b.dataset.p);
          yield 1200;
        }
        yield* glide(A, G, HOME(stage), 600);
        G.show(false);
        yield 800;
      },
    });
  }

  /* ---------- 24 · Filter and Sort ---------- */
  function filterSort(stage, ctx) {
    const TAGS = ['All', 'Design', 'Code', 'Docs'], COL = { Design: 'var(--accent-2)', Code: 'var(--accent)', Docs: 'var(--ink)' };
    const DATA = [['Onboarding flow', 'Design', 14], ['Auth service', 'Code', 3], ['API reference', 'Docs', 9], ['Icon set', 'Design', 1], ['Search index', 'Code', 11]];
    const R = mount(stage, 's8-fs', `
      <div class="s8-fs-box">
        <div class="s8-fs-chips" role="group" aria-label="Filter">${TAGS.map(t => `<button type="button" class="s8-fs-chip" data-t="${t}">${t}</button>`).join('')}</div>
        <div class="s8-fs-bar"><span class="s8-fs-n"></span><div class="s8-seg s8-fs-sort" role="group" aria-label="Sort"><button type="button" data-s="new">Newest</button><button type="button" data-s="az">A–Z</button></div></div>
        <div class="s8-fs-list">${DATA.map(([n, t, d]) => `<div class="s8-fs-row"><span class="s8-fs-dot" style="background:${COL[t]}"></span><span class="s8-fs-t">${n}</span><span class="s8-fs-d">Mar ${d}</span></div>`).join('')}</div>
      </div>`);
    const rows = $$(R, '.s8-fs-row'), chips = $$(R, '.s8-fs-chip'), sorts = $$(R, '.s8-fs-sort button'), nEl = $(R, '.s8-fs-n');
    let tag = 'All', sort = 'new';
    function layout() {
      const order = DATA.map((_, i) => i).sort((a, b) => (sort === 'az' ? DATA[a][0].localeCompare(DATA[b][0]) : DATA[b][2] - DATA[a][2]));
      let k = 0;
      order.forEach(i => {
        const on = tag === 'All' || DATA[i][1] === tag;
        rows[i].classList.toggle('s8-out', !on);
        rows[i].inert = !on;
        if (on) rows[i].style.setProperty('--i', k++);
      });
      nEl.textContent = k + (k === 1 ? ' item' : ' items');
      chips.forEach(c => c.setAttribute('aria-pressed', c.dataset.t === tag));
      sorts.forEach(b => b.setAttribute('aria-pressed', b.dataset.s === sort));
    }
    chips.forEach(c => c.addEventListener('click', () => { tag = c.dataset.t; layout(); }));
    sorts.forEach(b => b.addEventListener('click', () => { sort = b.dataset.s; layout(); }));
    layout();

    const G = ghost(stage);
    const chip = t => chips.find(c => c.dataset.t === t), srt = s => sorts.find(b => b.dataset.s === s);
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      still() { tag = 'Design'; sort = 'az'; layout(); },
      *script(A) {
        tag = 'All'; sort = 'new'; layout();
        G.home(); G.show(true);
        yield 600;
        for (const [b, fn] of [[chip('Design'), () => { tag = 'Design'; }], [srt('az'), () => { sort = 'az'; }], [chip('Code'), () => { tag = 'Code'; }],
          [chip('All'), () => { tag = 'All'; }], [srt('new'), () => { sort = 'new'; }]]) {
          yield* glide(A, G, at(b, stage, .5, .62), 700);
          yield* tap(G);
          fn(); layout();
          yield 1300;
        }
        yield* glide(A, G, HOME(stage), 600);
        G.show(false);
        yield 900;
      },
    });
  }

  /* ---------- 25 · Micro-interaction ---------- */
  function micro(stage, ctx) {
    const STAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.2l2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 17l-5.4 2.9 1.1-6.1-4.5-4.2 6.1-.8z"/></svg>';
    const R = mount(stage, 's8-mi', `
      <div class="s8-mi-card s8-panel">
        <div class="s8-mi-row"><span class="s8-mi-tx"><b>Lisbon guide</b><span>24 places</span></span>
          <button type="button" class="s8-mi-star" aria-pressed="false" aria-label="Star">${STAR}<span class="s8-mi-burst">${Array.from({ length: 6 }, (_, k) => `<i style="--a:${k * 60 + 30}deg"></i>`).join('')}</span></button></div>
        <div class="s8-mi-row"><span>Notify me</span><button type="button" class="s8-switch s8-mi-sw" role="switch" aria-checked="false" aria-label="Notify me"></button></div>
        <div class="s8-mi-row"><span class="s8-mi-msg">Looks great!</span><button type="button" class="s8-mi-send" aria-label="Send"><span class="s8-mi-lbl">Send</span><svg class="s8-mi-ok" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5 6.6 11.5 12.5 4.8" pathLength="1"/></svg></button></div>
      </div>`);
    const star = $(R, '.s8-mi-star'), sw = $(R, '.s8-mi-sw'), send = $(R, '.s8-mi-send'), msg = $(R, '.s8-mi-msg');
    let timers = [];
    function setStar(on, anim) {
      star.setAttribute('aria-pressed', on);
      star.classList.toggle('s8-on', on);
      if (on && anim) retrigger(star, 's8-pop'); else star.classList.remove('s8-pop');
    }
    function setSw(on, anim) { sw.setAttribute('aria-checked', on); if (anim) retrigger(sw, 's8-mi-jelly'); }
    function resetSend() {
      timers.forEach(clearTimeout); timers = [];
      send.classList.remove('s8-busy', 's8-sent'); msg.classList.remove('s8-gone');
      send.setAttribute('aria-label', 'Send');
    }
    function doSend() {
      if (send.classList.contains('s8-busy') || send.classList.contains('s8-sent')) return;
      send.classList.add('s8-busy'); msg.classList.add('s8-gone');
      send.setAttribute('aria-label', 'Sending');
      timers.push(setTimeout(() => {
        send.classList.remove('s8-busy'); send.classList.add('s8-sent');
        send.setAttribute('aria-label', 'Sent');
      }, 650));
      timers.push(setTimeout(resetSend, 2300));
    }
    star.addEventListener('click', () => setStar(star.getAttribute('aria-pressed') !== 'true', true));
    sw.addEventListener('click', () => setSw(sw.getAttribute('aria-checked') !== 'true', true));
    send.addEventListener('click', doSend);

    const G = ghost(stage);
    function* press(A, node, fn, wait) {
      yield* glide(A, G, at(node, stage, .5, .6), 700);
      yield* tap(G);
      fn();
      yield wait;
    }
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); },
      still() { setStar(true); setSw(true); },
      *script(A) {
        setStar(false); setSw(false); resetSend();
        G.home(); G.show(true);
        yield 600;
        yield* press(A, star, () => setStar(true, true), 1100);
        yield* press(A, sw, () => setSw(true, true), 1000);
        yield* press(A, send, doSend, 2700);
        yield* press(A, star, () => setStar(false), 700);
        yield* press(A, sw, () => setSw(false, true), 900);
        yield* glide(A, G, HOME(stage), 600);
        G.show(false);
        yield 900;
      },
    });
  }

  /* ---------- 26 · Haptic Feedback ---------- */
  function haptic(stage, ctx) {
    const wave = (cls, d) => `<svg class="s8-hp-w ${cls}" viewBox="0 0 14 44" aria-hidden="true"><path d="${d[0]}"/><path d="${d[1]}"/></svg>`;
    const R = mount(stage, 's8-hp', `
      <div class="s8-hp-wrap">${wave('s8-hp-wl', ['M10 10c-3 7-3 17 0 24', 'M5 5c-5 10-5 24 0 34'])}
        <div class="s8-hp-phone"><i class="s8-hp-notch"></i>
          <div class="s8-hp-scr">
            <div class="s8-hp-row"><span>Silent</span><button type="button" class="s8-switch s8-hp-sw" role="switch" aria-checked="false" aria-label="Silent mode"></button></div>
            <button type="button" class="s8-hp-btn">Tap</button>
          </div>
        </div>${wave('s8-hp-wr', ['M4 10c3 7 3 17 0 24', 'M9 5c5 10 5 24 0 34'])}
      </div>
      <output class="s8-hp-log">Simulated haptics</output>`);
    const phone = $(R, '.s8-hp-phone'), waves = $$(R, '.s8-hp-w'), log = $(R, '.s8-hp-log'), btn = $(R, '.s8-hp-btn'), sw = $(R, '.s8-hp-sw');
    function buzz(two) {
      const c = two ? 's8-buzz2' : 's8-buzz';
      log.textContent = two ? 'Simulated · 10 ms / 60 ms / 10 ms' : 'Simulated · 10 ms tap';
      retrigger(log, 's8-show');
      for (const n of [phone, ...waves]) { n.classList.remove('s8-buzz', 's8-buzz2'); void n.offsetWidth; n.classList.add(c); }
    }
    function toggle() { sw.setAttribute('aria-checked', sw.getAttribute('aria-checked') !== 'true'); buzz(true); }
    btn.addEventListener('click', () => buzz(false));
    sw.addEventListener('click', toggle);

    const G = ghost(stage);
    function* press(A, node, fn) {
      G.press(true); node.classList.add('s8-down'); fn();
      yield 140;
      G.press(false); node.classList.remove('s8-down');
    }
    autopilot(stage, ctx, {
      onTake() { G.show(false); G.press(false); btn.classList.remove('s8-down'); sw.classList.remove('s8-down'); },
      *script(A) {
        G.home(); G.show(true);
        yield 600;
        yield* glide(A, G, at(btn, stage, .55, .6), 850);
        yield 200;
        yield* press(A, btn, () => buzz(false)); yield 1100;
        yield* press(A, btn, () => buzz(false)); yield 1200;
        yield* glide(A, G, at(sw, stage, .5, .6), 600);
        yield* press(A, sw, toggle); yield 1300;
        yield* press(A, sw, toggle); yield 1100;
        yield* glide(A, G, HOME(stage), 600);
        G.show(false);
        yield 900;
      },
    });
  }

  /* ---------- 27 · Input Buffering ---------- */
  function buffering(stage, ctx) {
    const GY = 52, TOP = 38, LEDGE = 24, PIT0 = 36, PIT1 = 48, S = 5, SPEED = 26, GRAV = 340, JV = 98, BUF = 150, EARLY = 90;
    const SURF = [{ x0: -999, x1: LEDGE, y: TOP }, { x0: LEDGE, x1: PIT0, y: GY }, { x0: PIT1, x1: 999, y: GY }];
    const R = mount(stage, 's8-ct s8-ib', `<canvas class="s8-ct-cv"></canvas>
      <div class="s8-ct-hud"><button type="button" class="s8-ct-badge"></button><span class="s8-ct-note"></span></div>
      <kbd class="s8-kbd s8-ct-key">space</kbd>`);
    R.tabIndex = 0;
    R.setAttribute('role', 'group');
    R.setAttribute('aria-label', 'Input buffering platformer — click or press Space to jump');
    const cv = $(R, 'canvas'), badge = $(R, '.s8-ct-badge'), note = $(R, '.s8-ct-note'), keyEl = $(R, '.s8-ct-key');
    const col = tokens(stage);
    const C = control(stage);
    let on = true, s = null, scale = 1, endAt = 0, live = !ctx.reduced, lastSz = '';

    function setOn(v) { on = v; badge.textContent = 'buffer: ' + (v ? 'on' : 'off'); badge.setAttribute('aria-pressed', v); badge.classList.toggle('s8-off', !v); }
    function reset() {
      s = { x: 3, y: TOP - S, vy: 0, ground: true, t: 0, press: null, px: 0, py: 0, ok: null, jx: 0, jy: 0, landT: null, autoed: false, trail: [], tt: 0, dead: false, fin: false };
      if (ctx.reduced) {
        live = false; lastSz = '';
        for (let x = 3; x < LEDGE + 5; x += 1.2) s.trail.push([x + S / 2, (x < LEDGE ? TOP : TOP + (x - LEDGE) * 1.5) - S / 2]);
        Object.assign(s, { x: LEDGE + 6.4, y: GY - S - 2.2, ground: false, vy: 80, t: 300, press: 250, px: LEDGE + 5.3, py: GY - S - 4.6 });
      }
      scale = 1; endAt = 0;
      note.textContent = ''; note.className = 's8-ct-note';
    }
    const over = q => s.x < q.x1 && s.x + S > q.x0;
    function say(text, ok) { note.textContent = text; note.className = 's8-ct-note s8-show' + (ok ? '' : ' s8-bad'); }
    function onLand() {
      s.landT = s.t;
      if (s.press == null) return;
      const early = Math.round(s.t - s.press);
      s.press = null; s.jx = s.x; s.jy = s.y;
      s.ok = on && early <= BUF;
      if (s.ok) { s.vy = -JV; s.ground = false; s.jumped = true; say(`buffered ${early}ms ✓`, true); }
      else say(on ? `too early · ${early}ms ✕` : `lost · ${early}ms early ✕`, false);
    }
    function press() {
      retrigger(keyEl, 's8-press');
      if (s.fin || s.dead) return;
      if (s.ground) { s.vy = -JV; s.ground = false; return; }
      s.press = s.t; s.px = s.x; s.py = s.y; s.ok = null;
    }
    function step(dt) {
      const h = dt / 1000;
      s.t += dt;
      if (!s.dead) s.x += SPEED * h;
      if (s.ground) {
        if (!SURF.some(q => over(q) && Math.abs(s.y + S - q.y) < .02)) { s.ground = false; s.vy = 0; }
      } else {
        const prev = s.y + S;
        s.vy += GRAV * h; s.y += s.vy * h;
        const bottom = s.y + S;
        const land = s.vy > 0 && SURF.find(q => over(q) && prev <= q.y + .01 && bottom >= q.y);
        if (land) { s.y = land.y - S; s.vy = 0; s.ground = true; onLand(); }
        else if (!s.dead) {
          const wall = SURF.find(q => over(q) && bottom > q.y + .01);
          if (wall) { s.x = wall.x0 - S; s.dead = true; }
        }
      }
      s.tt += dt;
      if (s.tt > 45) { s.tt = 0; s.trail.push([s.x + S / 2, s.y + S / 2]); }
      if (s.y > 95 || s.x > 101) s.fin = true;
    }
    // the autopilot presses a few frames before touching down
    function autoPress() {
      if (s.autoed || s.ground || s.vy <= 0 || s.x < LEDGE || s.x > PIT0) return;
      const d = GY - (s.y + S);
      if (d <= 0) return;
      const ms = (-s.vy + Math.sqrt(s.vy * s.vy + 2 * GRAV * d)) / GRAV * 1000;
      if (ms <= EARLY) { s.autoed = true; press(); }
    }
    function draw() {
      const [g, w, h] = fit(cv);
      g.clearRect(0, 0, w, h);
      const k = Math.min(w / 100, h / 75), ox = (w - 100 * k) / 2, oy = (h - 75 * k) / 2;
      g.save(); g.translate(ox, oy); g.scale(k, k);
      const L = -ox / k - 1, Rt = 101 + ox / k, B = 76 + oy / k;
      g.fillStyle = col.ink;
      for (const q of SURF) { const a = Math.max(q.x0, L), b = Math.min(q.x1, Rt); g.fillRect(a, q.y, b - a, B - q.y); }
      g.fillStyle = col.muted; g.globalAlpha = .45;
      for (const [x, y] of s.trail) { g.beginPath(); g.arc(x, y, .55, 0, 7); g.fill(); }
      g.globalAlpha = 1;
      const cx = s.x + S / 2;
      if (s.press != null) {
        const since = s.t - s.press;
        g.lineWidth = .7;
        g.strokeStyle = on ? col.accent : col.muted;
        g.beginPath(); g.arc(s.px + S / 2, s.py + S / 2, 1.6, 0, 7); g.stroke();   // where the key went down
        if (on && since <= BUF) {   // the buffer window, draining
          const f = since / BUF, cy = s.y - 4.4;
          g.lineWidth = .9;
          g.strokeStyle = col.line; g.beginPath(); g.arc(cx, cy, 2.4, 0, 7); g.stroke();
          g.strokeStyle = col.accent; g.beginPath(); g.arc(cx, cy, 2.4, -Math.PI / 2, -Math.PI / 2 + (1 - f) * Math.PI * 2); g.stroke();
          g.globalAlpha = .5; g.setLineDash([1.6, 1.2]);
          g.beginPath(); g.moveTo(cx, s.y - 1.4); g.lineTo(cx, GY - .3); g.stroke();
          g.setLineDash([]); g.globalAlpha = 1;
        } else if (!on) {
          g.lineWidth = .7; g.strokeStyle = col.muted;
          g.beginPath(); g.moveTo(cx - 1.6, s.y - 6); g.lineTo(cx + 1.6, s.y - 2.8); g.moveTo(cx + 1.6, s.y - 6); g.lineTo(cx - 1.6, s.y - 2.8); g.stroke();
        }
      }
      if (s.ok != null) {
        g.strokeStyle = s.ok ? col.accent : col.muted; g.lineWidth = .6;
        g.beginPath(); g.arc(s.jx + S / 2, s.jy + S / 2, 1.8, 0, 7); g.stroke();
      }
      g.fillStyle = s.dead ? col.muted : col.accent;
      g.beginPath();
      if (g.roundRect) g.roundRect(s.x, s.y, S, S, 1.1); else g.rect(s.x, s.y, S, S);
      g.fill();
      g.fillStyle = '#fff';
      g.fillRect(s.x + S - 1.9, s.y + 1.2, .9, 1.4);
      g.restore();
    }

    R.addEventListener('pointerdown', e => {
      if (e.button || e.target === badge) return;
      live = true; press();
    });
    R.addEventListener('keydown', e => {
      if (e.target !== R || (e.key !== ' ' && e.key !== 'ArrowUp' && e.key !== 'Enter')) return;
      e.preventDefault();
      if (!e.repeat) { live = true; press(); }
    });
    badge.addEventListener('click', () => { setOn(!on); lastSz = ''; });

    setOn(true); reset();
    ctx.raf((t, dt) => {
      const auto = !C.user && !ctx.reduced;
      if (!live) {
        const sz = sizeKey(cv) + on;
        if (sz !== lastSz) { lastSz = sz; draw(); }
        return;
      }
      const near = !s.fin && !s.dead && s.x < PIT1 && (
        (!s.ground && s.vy > 0 && s.x > LEDGE && s.y + S > GY - 10) || (s.landT != null && s.t - s.landT < 160));
      scale = lerp(scale, near ? .25 : 1, 1 - Math.exp(-dt / 90));
      for (let rem = dt * scale; rem > 0;) {
        const h = Math.min(rem, 8);
        rem -= h;
        step(h);
        if (auto) autoPress();
      }
      if (s.fin) {
        if (!endAt) endAt = t + 700;
        else if (t >= endAt) { if (auto) setOn(!on); reset(); }
      }
      draw();
    });
  }

  /* ---------- register ---------- */
  VC.section({
    index: 8,
    items: [
      { name: 'Command Palette', hint: 'click', setup: commandPalette },
      { name: 'Drag and Drop', hint: 'drag', setup: dragDrop },
      { name: 'Autocomplete', hint: 'type', setup: autocomplete },
      { name: 'Debounce', hint: 'type', setup: debounce },
      { name: 'Inline Editing', hint: 'click', setup: inlineEdit },
      { name: 'Progressive Disclosure', hint: 'click', setup: disclosure },
      { name: 'Undo Pattern', hint: 'click', setup: undo },
      { name: 'Long Press', hint: 'hold', setup: longPress },
      { name: 'Swipe Actions', hint: 'drag', setup: swipe },
      { name: 'Rubber Banding', hint: 'drag', setup: rubberBand },
      { name: 'Coyote Time', hint: 'click', setup: coyote },
      { name: 'Optimistic UI', hint: 'click', setup: optimistic },
      { name: 'Perceived Latency', hint: 'auto', setup: perceived },
      { name: 'Skeleton Screen', hint: 'auto', setup: skeleton },
      { name: 'Inline Validation', hint: 'type', setup: validation },
      { name: 'Auto-save', hint: 'type', setup: autosave },
      { name: 'Throttle', hint: 'throttle', setup: throttle },
      { name: 'Onboarding / Coach Marks', hint: 'click', setup: coach },
      { name: 'Confirmation Dialog', hint: 'click', setup: confirmDialog },
      { name: 'Copy to Clipboard', hint: 'click', setup: copyClip },
      { name: 'Keyboard Shortcuts', hint: 'type', setup: shortcuts },
      { name: 'Pinch to Zoom', hint: 'drag', setup: pinch },
      { name: 'Pagination', hint: 'click', setup: pagination },
      { name: 'Filter and Sort', hint: 'click', setup: filterSort },
      { name: 'Micro-interaction', hint: 'click', setup: micro },
      { name: 'Haptic Feedback', hint: 'click', setup: haptic },
      { name: 'Input Buffering', hint: 'click', setup: buffering },
    ],
  });
})();
