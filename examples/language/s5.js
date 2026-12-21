/* 05 · Scroll Effects — every demo is a mini page that scrolls inside its own stage.
   Effects read the mini page's scrollTop/scrollLeft, never the window's. */
(() => {
  const { el, clamp, lerp } = VC;
  const ease = u => (1 - Math.cos(Math.PI * clamp(u, 0, 1))) / 2;
  const out = u => 1 - Math.pow(1 - clamp(u, 0, 1), 3);
  const pad = n => String(n).padStart(2, '0');
  const C = ['var(--accent)', 'var(--accent-2)', 'var(--ink)', '#c9c6bc'];
  const W = [92, 100, 84, 96, 74, 90, 66];

  // wireframe text: n grey bars, the last one shorter
  const lines = (n, k = 0, cls = '') => Array.from({ length: n }, (_, i) =>
    `<i class="s5-ln ${cls}" style="width:${i === n - 1 ? 40 + (k * 17) % 34 : W[(i + k) % W.length]}%"></i>`).join('');

  // the mini page: a scroll container filling the stage
  function page(stage, cls = '', html = '') {
    const sc = el('div', 's5-page ' + cls, html);
    sc.tabIndex = 0;
    sc.setAttribute('role', 'region');
    sc.setAttribute('aria-label', sc.classList.contains('s5-x') ? 'Scroll horizontally' : 'Scroll vertically');
    stage.append(sc);
    return sc;
  }
  const onScroll = (sc, fn) => { sc.addEventListener('scroll', fn, { passive: true }); fn(); };
  const prog = sc => {
    const m = sc.scrollHeight - sc.clientHeight;
    return m > 0 ? clamp(sc.scrollTop / m, 0, 1) : 0;
  };

  // Hover pauses the tour. After actual input, the user owns the page until restart.
  function idle(host, ctx, o) {
    if (ctx.reduced) return;
    let on = true, manual = false, timer;
    const halt = () => {
      clearTimeout(timer);
      if (on) { on = false; o.halt?.(); }
    };
    const takeOver = () => { manual = true; halt(); };
    for (const type of ['focusin', 'keydown', 'pointerdown', 'wheel', 'click']) {
      host.addEventListener(type, takeOver, { passive: true, capture: true });
    }
    host.addEventListener('pointerenter', halt);
    host.addEventListener('pointerleave', () => {
      if (!manual) timer = setTimeout(() => { on = true; o.resume?.(); }, 2200);
    });
    o.resume?.();
    ctx.raf((t, dt) => { if (on) o.step(dt); });
  }

  // Either drift down a growing feed or ease down and back through a fixed page.
  function autoScroll(sc, ctx, o = {}) {
    if (ctx.reduced) return;
    const x = o.axis === 'x', K = x ? 'scrollLeft' : 'scrollTop';
    const max = () => x ? sc.scrollWidth - sc.clientWidth : sc.scrollHeight - sc.clientHeight;
    const period = o.period || 10000;
    let ph = 0, pos = 0;
    idle(sc.parentNode, ctx, {
      resume() {
        pos = sc[K];
        ph = pos > 0 ? .08 + .42 * Math.acos(1 - 2 * clamp(pos / max(), 0, 1)) / Math.PI : 0;
      },
      step(dt) {
        const m = max();
        if (m <= 0) return;
        if (o.mode === 'down') {
          if (Math.abs(sc[K] - pos) > 2) pos = sc[K];
          sc[K] = pos = Math.min(m, pos + o.speed * sc.clientHeight * dt / 1000);
        } else {
          ph = (ph + dt / period) % 1;
          sc[K] = m * (ph < .08 ? 0 : ph < .5 ? ease((ph - .08) / .42) : ph < .58 ? 1 : 1 - ease((ph - .58) / .42));
        }
      }
    });
  }

  // Touch and trackpads pan natively. Capture the mouse so a drag can end outside the frame.
  function dragHorizontal(sc, start, finish) {
    let drag = null;
    sc.addEventListener('pointerdown', e => {
      if (e.pointerType !== 'mouse' || e.button !== 0) return;
      sc.setPointerCapture(e.pointerId);
      drag = { id: e.pointerId, x: e.clientX, left: sc.scrollLeft, moved: false };
    });
    sc.addEventListener('pointermove', e => {
      if (!drag || drag.id !== e.pointerId) return;
      const dx = e.clientX - drag.x;
      if (!drag.moved) {
        if (Math.abs(dx) < 4) return;
        drag.moved = true;
        start?.();
      }
      sc.scrollLeft = drag.left - dx;
    });
    const drop = e => {
      if (!drag || drag.id !== e.pointerId) return;
      if (drag.moved) finish?.(drag.left, e.type === 'pointercancel' ? 0 : e.clientX - drag.x);
      drag = null;
    };
    sc.addEventListener('pointerup', drop);
    sc.addEventListener('pointercancel', drop);
  }

  VC.section({
    items: [
      {
        name: 'Parallax Scrolling',
        hint: 'scroll',
        setup(stage, ctx) {
          const far = el('div', 's5-px-layer', [[64, 8, 20, 's5-px-sun'], [10, 30, 9], [44, 56, 6], [82, 78, 11], [18, 100, 7], [58, 118, 8]]
            .map(([x, y, s, c = '']) => `<i class="s5-px-orb ${c}" style="left:${x}%;top:${y}cqh;width:${s}cqw"></i>`).join(''));
          const mid = el('div', 's5-px-layer', [[4, 26, 34, 9], [60, 50, 32, 11], [14, 94, 26, 8], [62, 128, 34, 10], [6, 166, 30, 9], [58, 196, 28, 11]]
            .map(([x, y, w, h]) => `<i class="s5-px-pill" style="left:${x}%;top:${y}cqh;width:${w}cqw;height:${h}cqh"></i>`).join(''));
          stage.append(far, mid);
          const sc = page(stage, 's5-nobar', '<div class="s5-px-near">' + [0, 1, 2, 3, 4].map(i =>
            `<div class="s5-px-card${i % 2 ? ' s5-r' : ''}"><i class="s5-px-thumb" style="background:${C[(i + 1) % 3]}"></i>${lines(2, i)}</div>`).join('') + '</div>');
          onScroll(sc, () => {
            const y = sc.scrollTop;
            far.style.transform = `translate3d(0,${-y * .12}px,0)`;
            mid.style.transform = `translate3d(0,${-y * .42}px,0)`;
          });
          autoScroll(sc, ctx, { period: 15000 });
        }
      },
      {
        name: 'Scroll Reveal',
        hint: 'scroll',
        setup(stage, ctx) {
          const sc = page(stage, '', `<div class="s5-rv-wrap"><div class="s5-rv-hero"><i class="s5-ln s5-ink" style="width:62%"></i><i class="s5-ln s5-ink" style="width:40%"></i></div>
            <div class="s5-rv-grid">${Array.from({ length: 10 }, (_, i) =>
              `<div class="s5-rv"><i class="s5-rv-img" style="background:${C[i % 4]}"></i>${lines(2, i)}</div>`).join('')}</div></div>`);
          const items = [...sc.querySelectorAll('.s5-rv')], seen = new Set();
          const io = new IntersectionObserver(es => es.forEach(e => {
            if (e.isIntersecting) { seen.add(e.target); e.target.classList.add('s5-shown'); }
            else seen.delete(e.target);
          }), { root: sc, threshold: .2 });
          items.forEach(i => io.observe(i));
          // back at the top: re-arm everything that's out of view so the loop keeps demonstrating
          onScroll(sc, () => { if (sc.scrollTop < 2) items.forEach(i => seen.has(i) || i.classList.remove('s5-shown')); });
          autoScroll(sc, ctx, { period: 14000 });
        }
      },
      {
        name: 'Scroll Snap',
        hint: 'scroll',
        setup(stage, ctx) {
          const N = 4, col = ['var(--accent)', 'var(--accent-2)', 'var(--ink)', 'var(--muted)'];
          const sc = page(stage, 's5-sn s5-nobar', col.map((c, i) =>
            `<section class="s5-sn-panel" style="background:${c}"><b>0${i + 1}</b><div class="s5-sn-txt">${lines(2, i, 's5-on')}</div></section>`).join(''));
          const dots = el('div', 's5-sn-dots', '<i></i>'.repeat(N));
          stage.append(dots);
          const ds = [...dots.children];
          onScroll(sc, () => {
            const a = Math.round(sc.scrollTop / (sc.clientHeight || 1));
            ds.forEach((d, i) => d.classList.toggle('s5-active', i === a));
          });
          sc.addEventListener('keydown', e => {
            const h = sc.clientHeight;
            let next = Math.round(sc.scrollTop / h);
            if (e.key === 'ArrowDown' || e.key === 'PageDown') next++;
            else if (e.key === 'ArrowUp' || e.key === 'PageUp') next--;
            else if (e.key === 'Home') next = 0;
            else if (e.key === 'End') next = N - 1;
            else return;
            if (next < 0 || next >= N) return;
            e.preventDefault();
            sc.scrollTo({ top: next * h, behavior: ctx.reduced ? 'auto' : 'smooth' });
          });
          // auto-demo: snapping is switched off (s5-free) while JS plays "drift → stop short → snap";
          // every third gesture stops short and snaps back to where it started.
          let idx = 0, dir = 1, acc = 0, n = 0;
          idle(stage, ctx, {
            resume() {
              idx = clamp(Math.round(sc.scrollTop / (sc.clientHeight || 1)), 0, N - 1);
              acc = 0;
              if (idx >= N - 1) dir = -1; else if (idx <= 0) dir = 1;
              sc.classList.add('s5-free');
            },
            halt() { sc.classList.remove('s5-free'); },
            step(dt) {
              const h = sc.clientHeight, back = n % 3 === 2, a = idx * h;
              const m = a + dir * h * (back ? .28 : .6), b = back ? a : a + dir * h;
              acc += dt;
              sc.scrollTop = acc < 1300 ? a : acc < 2000 ? lerp(a, m, out((acc - 1300) / 700))
                : acc < 2300 ? m : lerp(m, b, out((acc - 2300) / 420));
              if (acc >= 2760) {
                acc = 0; n++;
                if (!back) idx += dir;
                if (idx >= N - 1) dir = -1; else if (idx <= 0) dir = 1;
              }
            }
          });
        }
      },
      {
        name: 'Scroll-driven Animation',
        hint: 'scroll',
        setup(stage, ctx) {
          const sc = page(stage, 's5-nobar', `<div class="s5-sd-track"><div class="s5-sd-view">
            <span class="s5-sd-val"></span><i class="s5-sd-obj"></i><div class="s5-sd-rail"><i></i></div></div></div>`);
          const [val, obj, fill] = ['.s5-sd-val', '.s5-sd-obj', '.s5-sd-rail i'].map(s => sc.querySelector(s));
          onScroll(sc, () => {
            const p = prog(sc), s = Math.sin(Math.PI * p);
            obj.style.transform = `translate(${lerp(.18, .82, p) * sc.clientWidth}px,${(.46 - .16 * s) * sc.clientHeight}px)
              translate(-50%,-50%) rotate(${p * 360}deg) scale(${.6 + .6 * s})`;
            obj.style.borderRadius = lerp(12, 50, p) + '%';
            obj.style.background = `color-mix(in srgb, var(--accent-2), var(--accent) ${p * 100}%)`;
            fill.style.transform = `scaleX(${p})`;
            val.textContent = 'p=' + p.toFixed(2);
          });
          autoScroll(sc, ctx, { period: 13000 });
        }
      },
      {
        name: 'Sticky Scroll',
        hint: 'scroll',
        setup(stage, ctx) {
          const sc = page(stage, '', [0, 1, 2].map(i =>
            `<section class="s5-st-sec"><div class="s5-st-tag" style="background:${C[i]}">${i + 1}</div>
              <div>${lines(6, i)}<i class="s5-st-img"></i>${lines(7, i + 2)}<i class="s5-st-img"></i>${lines(4, i + 4)}</div></section>`).join(''));
          autoScroll(sc, ctx, { period: 18000 });
        }
      },
      {
        name: 'Horizontal Scroll',
        hint: 'scroll',
        setup(stage, ctx) {
          const sc = page(stage, 's5-x s5-nobar', `<div class="s5-hz-row">${Array.from({ length: 7 }, (_, i) =>
            `<div class="s5-hz-card"><i class="s5-hz-img" style="background:${C[i % 4]}"></i><b>0${i + 1}</b>${lines(2, i)}</div>`).join('')}</div>`);
          const head = el('div', 's5-hz-head', '<i class="s5-ln s5-ink" style="width:34%"></i><span>→</span>');
          const bar = el('div', 's5-hz-bar', '<i></i>'), thumb = bar.firstChild;
          stage.append(head, bar);
          onScroll(sc, () => {
            thumb.style.width = (sc.clientWidth / (sc.scrollWidth || 1)) * 100 + '%';
            thumb.style.transform = `translateX(${(sc.scrollLeft / (sc.clientWidth || 1)) * 100}%)`;
          });
          dragHorizontal(sc);
          // vertical wheel → sideways; at either end let it fall through to the page
          sc.addEventListener('wheel', e => {
            if (e.ctrlKey || Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
            const d = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? sc.clientWidth : 1);
            const m = sc.scrollWidth - sc.clientWidth;
            if ((d > 0 && sc.scrollLeft >= m - 1) || (d < 0 && sc.scrollLeft <= 0)) return;
            e.preventDefault();
            sc.scrollLeft += d;
          }, { passive: false });
          autoScroll(sc, ctx, { axis: 'x', period: 14000 });
        }
      },
      {
        name: 'Scroll Progress',
        hint: 'scroll',
        setup(stage, ctx) {
          const sc = page(stage, 's5-nobar', `<header class="s5-top"><i class="s5-logo"></i><i class="s5-ln" style="width:24%"></i>
              <span class="s5-top-r">0%</span><div class="s5-pg-bar"><i></i></div></header>
            <article class="s5-pg-art"><i class="s5-ln s5-acc" style="width:18%"></i><i class="s5-pg-h"></i><i class="s5-pg-h" style="width:62%"></i>
              ${lines(5, 0)}<i class="s5-pg-img"></i>${lines(6, 2)}<div class="s5-pg-q">${lines(2, 4, 's5-ink')}</div>
              ${lines(7, 1)}<i class="s5-pg-img s5-alt"></i>${lines(6, 3)}</article>`);
          const pct = sc.querySelector('.s5-top-r'), fill = sc.querySelector('.s5-pg-bar i');
          onScroll(sc, () => {
            const p = prog(sc);
            fill.style.transform = `scaleX(${p})`;
            pct.textContent = Math.round(p * 100) + '%';
          });
          autoScroll(sc, ctx, { period: 15000 });
        }
      },
      {
        name: 'Scroll Scrubbing',
        hint: 'scroll',
        setup(stage, ctx) {
          const N = 48;
          const sc = page(stage, 's5-nobar', `<div class="s5-sb-track"><div class="s5-sb-view">
            <div class="s5-sb-vid"><svg viewBox="0 0 160 90" preserveAspectRatio="xMidYMid meet">
              <line class="s5-sb-floor" x1="8" y1="78" x2="152" y2="78"/><ellipse class="s5-sb-shadow" cy="78.6" ry="1.6"/>
              <ellipse class="s5-sb-ghost" style="opacity:.25"/><ellipse class="s5-sb-ghost" style="opacity:.5"/><ellipse class="s5-sb-ball"/></svg>
              <span class="s5-sb-fps">48 fr</span></div>
            <div class="s5-sb-ctl"><i class="s5-sb-play"></i><div class="s5-sb-line"><i class="s5-sb-done"></i><i class="s5-sb-head"></i></div>
              <span class="s5-sb-tc"></span></div></div></div>`);
          const [shadow, g1, g2, ball] = sc.querySelectorAll('ellipse');
          const done = sc.querySelector('.s5-sb-done'), head = sc.querySelector('.s5-sb-head'), tc = sc.querySelector('.s5-sb-tc');
          // ball bouncing left→right: starts at the apex of the first hop, three decaying hops, squash on contact
          const pose = q => {
            const b = Math.min(.5 + q * 2.5, 2.999), k = Math.floor(b), u = b - k;
            const h = [50, 34, 22][k] * 4 * u * (1 - u), sq = Math.max(0, 1 - h / 5) * .3;
            const ry = 7 * (1 - sq), rx = 7 * (1 + sq * .8);
            return { x: 18 + q * 124, y: 78 - ry - h, rx, ry, h };
          };
          const put = (e, P) => {
            e.setAttribute('cx', P.x.toFixed(2)); e.setAttribute('cy', P.y.toFixed(2));
            e.setAttribute('rx', P.rx.toFixed(2)); e.setAttribute('ry', P.ry.toFixed(2));
          };
          let last = -1;
          onScroll(sc, () => {
            const f = Math.round(prog(sc) * (N - 1));
            if (f === last) return;
            last = f;
            const q = f / (N - 1), P = pose(q);
            put(ball, P);
            [[g1, 6], [g2, 3]].forEach(([g, d]) => {
              g.style.display = f - d < 0 ? 'none' : '';
              put(g, pose(Math.max(0, f - d) / (N - 1)));
            });
            shadow.setAttribute('cx', P.x.toFixed(2));
            shadow.setAttribute('rx', (9 - P.h * .1).toFixed(2));
            done.style.transform = `scaleX(${q})`;
            head.style.left = q * 100 + '%';
            tc.textContent = pad(f + 1) + ' / ' + N;
          });
          autoScroll(sc, ctx, { period: 15000 });
        }
      },
      {
        name: 'Scrollytelling',
        hint: 'scroll',
        setup(stage, ctx) {
          const sc = page(stage, 's5-nobar', `<div class="s5-sy"><div class="s5-sy-fig"><span class="s5-sy-n">00</span>
              <div class="s5-sy-chart">${'<i></i>'.repeat(4)}</div></div>
            <div class="s5-sy-steps">${[1, 2, 3].map(i => `<div class="s5-sy-step"><b>0${i}</b>${lines(2, i)}</div>`).join('')}</div></div>`);
          const bars = [...sc.querySelectorAll('.s5-sy-chart i')], steps = [...sc.querySelectorAll('.s5-sy-step')];
          const num = sc.querySelector('.s5-sy-n');
          const S = [
            { h: [12, 12, 12, 12], hi: -1 },                          // intro: empty chart
            { h: [38, 60, 46, 72], hi: -1 },                          // 01: data grows in
            { h: [38, 60, 46, 72], hi: 1, c: 'var(--accent-2)' },     // 02: focus one bar
            { h: [30, 52, 40, 94], hi: 3, c: 'var(--accent)' },       // 03: the punchline
          ];
          let cur = -1;
          onScroll(sc, () => {
            const line = sc.scrollTop + sc.clientHeight * .6;
            const a = steps.filter(s => s.offsetTop < line).length;
            if (a === cur) return;
            cur = a;
            const s = S[a];
            bars.forEach((b, i) => {
              b.style.height = s.h[i] + '%';
              b.style.background = i === s.hi ? s.c : '';
              b.classList.toggle('s5-dim', s.hi >= 0 && i !== s.hi);
            });
            steps.forEach((st, i) => st.classList.toggle('s5-active', i === a - 1));
            num.textContent = pad(a) + ' / 03';
          });
          autoScroll(sc, ctx, { period: 16000 });
        }
      },
      {
        name: 'Infinite Scroll',
        hint: 'scroll',
        setup(stage, ctx) {
          const skel = '<div class="s5-if-row s5-sk"><i class="s5-if-av"></i><div class="s5-col"><i class="s5-ln" style="width:70%"></i><i class="s5-ln" style="width:45%"></i></div></div>';
          const sc = page(stage, '', `<header class="s5-top"><i class="s5-logo"></i><i class="s5-ln" style="width:26%"></i>
              <span class="s5-top-r"><b>0</b> items</span></header><div class="s5-if-feed"></div>
            <div class="s5-if-more">${skel + skel}<i class="s5-if-spin"></i></div>`);
          const feed = sc.querySelector('.s5-if-feed'), more = sc.querySelector('.s5-if-more'), count = sc.querySelector('.s5-top-r b');
          const AV = ['', 'var(--accent-2)', '', '', 'var(--accent)'];
          let total = 0, pages = 0, busy = false;
          const batch = () => {
            const b = el('div', 's5-if-batch', ++pages > 1 ? `<div class="s5-if-sep">page ${pad(pages)}</div>` : '');
            for (let i = 0; i < 8; i++, total++) b.insertAdjacentHTML('beforeend',
              `<div class="s5-if-row"><i class="s5-if-av" style="background:${AV[total % 5]}"></i><div class="s5-col">${lines(2, total)}</div></div>`);
            feed.append(b);
            count.textContent = pad(total);
            // keep the DOM bounded: drop the oldest batch and compensate the scroll offset
            if (feed.children.length > 5) {
              const old = feed.firstElementChild, h = old.offsetHeight;
              old.remove();
              sc.scrollTop -= h;
            }
          };
          batch();
          const io = new IntersectionObserver(([e]) => {
            if (!e.isIntersecting || busy) return;
            busy = true;
            more.classList.add('s5-busy');
            setTimeout(() => {
              batch();
              busy = false;
              more.classList.remove('s5-busy');
              io.unobserve(more); io.observe(more); // re-check in case the loader is still in view
            }, 900);
          }, { root: sc });
          io.observe(more);
          autoScroll(sc, ctx, { mode: 'down', speed: .32 });
        }
      },
      {
        name: 'Pull to Refresh',
        hint: 'drag',
        setup(stage, ctx) {
          const AV = ['var(--accent)', '', 'var(--accent-2)', '', ''];
          const row = (k, cls = '') => `<div class="s5-if-row s5-pr-row ${cls}"><i class="s5-if-av" style="background:${AV[k % 5]}"></i>
            <div class="s5-col">${lines(2, k)}</div><span class="s5-pr-t">${pad(k)}</span></div>`;
          let n = 8;
          const sc = page(stage, 's5-pr s5-nobar', `<div class="s5-pr-ind"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" pathLength="100"/>
              <path d="M12 8.5v7M9 12.5l3 3 3-3"/></svg></div>
            <div class="s5-pr-list">${Array.from({ length: n }, (_, i) => row(n - i)).join('')}</div>`);
          const head = el('header', 's5-top s5-pr-head', '<i class="s5-logo"></i><i class="s5-ln" style="width:26%"></i><span class="s5-top-r"><b>08</b></span>');
          const touch = el('i', 's5-pr-touch');
          stage.append(head, touch);
          const list = sc.querySelector('.s5-pr-list'), ind = sc.querySelector('.s5-pr-ind');
          const ring = ind.querySelector('circle'), cnt = head.querySelector('b');
          const T = () => Math.max(40, sc.clientHeight * .26);       // pull distance that triggers a refresh
          const rub = dy => { const m = T() * 1.8; return m * (1 - Math.exp(-dy / m)); };
          let d = 0, goal = 0, mode = 'idle', wait = 0;                // mode: idle | drag | busy
          const paint = () => {
            const p = clamp(d / T(), 0, 1);
            list.style.transform = d > .3 ? `translateY(${d.toFixed(1)}px)` : '';
            ind.style.transform = `translateY(${(d / 2 - 13).toFixed(1)}px)`;
            ind.style.opacity = clamp(d / (T() * .45), 0, 1);
            if (mode !== 'busy') ring.style.strokeDasharray = `${(p * 80).toFixed(1)} 100`;
            ind.classList.toggle('s5-ready', p >= 1 && mode === 'drag');
          };
          const beginRefresh = () => {
            mode = 'busy'; wait = 0; goal = T() * .78;
            ring.style.strokeDasharray = '28 100';
            ind.classList.add('s5-busy');
          };
          const release = cancelled => {
            if (mode !== 'drag') return;
            if (!cancelled && d >= T()) beginRefresh();
            else { mode = 'idle'; goal = 0; }
          };
          sc.setAttribute('aria-label', 'Pull down or press Enter to refresh');
          sc.addEventListener('keydown', e => {
            if (e.key !== 'Enter' || e.repeat || mode !== 'idle') return;
            sc.scrollTop = 0;
            beginRefresh();
          });
          const refresh = () => {
            list.insertAdjacentHTML('afterbegin', row(++n, 's5-pr-new'));
            if (list.children.length > 9) list.lastElementChild.remove();
            cnt.textContent = pad(n);
          };
          ctx.raf((t, dt) => {
            if (mode === 'busy' && (wait += dt) > 1000) { refresh(); mode = 'idle'; goal = 0; ind.classList.remove('s5-busy'); }
            if (mode === 'drag' || d === goal) return;
            d = ctx.reduced || Math.abs(goal - d) < .3 ? goal : d + (goal - d) * (1 - Math.exp(-dt / 70));
            paint();
          });

          // mouse / pen: drag down while the list is at the top
          let y0 = null;
          sc.addEventListener('pointerdown', e => {
            if (e.pointerType === 'touch' || e.button !== 0 || mode === 'busy' || sc.scrollTop > 0) return;
            sc.setPointerCapture(e.pointerId);
            y0 = e.clientY - d;
          });
          sc.addEventListener('pointermove', e => {
            if (y0 == null || !sc.hasPointerCapture(e.pointerId)) return;
            const dy = e.clientY - y0;
            if (mode !== 'drag' && dy < 4) return;
            mode = 'drag';
            d = rub(Math.max(0, dy));
            paint();
          });
          const up = e => { if (y0 == null) return; y0 = null; release(e.type === 'pointercancel'); };
          sc.addEventListener('pointerup', up);
          sc.addEventListener('pointercancel', up);
          // touch: take over only while pulling down from the very top
          let ty = null;
          sc.addEventListener('touchstart', e => { ty = sc.scrollTop <= 0 && mode !== 'busy' ? e.touches[0].clientY : null; }, { passive: true });
          sc.addEventListener('touchmove', e => {
            if (ty == null) return;
            const dy = e.touches[0].clientY - ty;
            if (mode !== 'drag' && (dy <= 0 || sc.scrollTop > 0)) { if (dy < 0) ty = null; return; }
            e.preventDefault();
            mode = 'drag';
            d = rub(Math.max(0, dy));
            paint();
          }, { passive: false });
          const tend = e => { if (ty == null) return; ty = null; release(e.type === 'touchcancel'); };
          sc.addEventListener('touchend', tend);
          sc.addEventListener('touchcancel', tend);

          // auto-demo: a fingertip pulls, lets go, the list reloads
          let acc = 0, auto = false;
          const stopAuto = cancelled => { if (!auto) return; auto = false; touch.classList.remove('s5-on'); release(cancelled); };
          idle(stage, ctx, {
            halt: () => stopAuto(true),
            resume() { acc = 0; },
            step(dt) {
              if (sc.scrollTop > 0) { sc.scrollTop = Math.floor(sc.scrollTop * .85); acc = 0; return; }
              if (mode === 'busy') return;
              acc += dt;
              const u = (acc - 1500) / 850;
              if (u >= 0 && u < 1) {
                auto = true; mode = 'drag';
                touch.classList.add('s5-on');
                d = T() * 1.4 * ease(u);
                touch.style.transform = `translateY(${d.toFixed(1)}px)`;
                paint();
              } else if (u >= 1) stopAuto();
              if (acc > 5200) acc = 0;
            }
          });
        }
      },
      {
        name: 'Scrollspy',
        hint: 'scroll',
        setup(stage, ctx) {
          const N = 4, col = ['var(--accent)', 'var(--accent-2)', 'var(--ink)', 'var(--muted)'];
          const sc = page(stage, 's5-ss-page', col.map((c, i) =>
            `<section class="s5-ss-sec"><div class="s5-ss-h"><b style="color:${c}">0${i + 1}</b><i class="s5-ln s5-ink" style="width:${46 + i * 9}%"></i></div>
              ${lines(4, i)}<i class="s5-ss-img" style="background:color-mix(in srgb, ${c} 22%, var(--stage))"></i>${lines(3 + i % 2, i + 3)}</section>`).join(''));
          const nav = el('nav', 's5-ss-nav', `<div class="s5-ss-list"><i class="s5-ss-mark"></i>${[58, 42, 50, 36].map((w, i) =>
            `<button type="button" class="s5-ss-item" aria-label="Section ${i + 1}"><b>0${i + 1}</b><i class="s5-ln" style="width:${w}%"></i></button>`).join('')}</div>`);
          stage.append(nav);
          const secs = [...sc.querySelectorAll('.s5-ss-sec')], items = [...nav.querySelectorAll('.s5-ss-item')];
          const mark = nav.querySelector('.s5-ss-mark');
          let cur = -1;
          onScroll(sc, () => {
            const y = sc.scrollTop + sc.clientHeight * .3;
            let a = 0;
            secs.forEach((s, i) => { if (s.offsetTop <= y) a = i; });
            if (sc.scrollTop >= sc.scrollHeight - sc.clientHeight - 2) a = N - 1;
            if (a === cur) return;
            cur = a;
            items.forEach((it, i) => {
              it.classList.toggle('s5-active', i === a);
              it.setAttribute('aria-current', i === a ? 'location' : 'false');
            });
            mark.style.transform = `translateY(${a * 100}%)`;
          });
          items.forEach((it, i) => it.addEventListener('click', () =>
            sc.scrollTo({ top: secs[i].offsetTop, behavior: ctx.reduced ? 'auto' : 'smooth' })));
          autoScroll(sc, ctx, { period: 16000 });
        }
      },
      {
        name: 'Carousel',
        hint: 'click',
        setup(stage, ctx) {
          const N = 5, DUR = 3200;
          const BG = ['var(--accent)', 'var(--accent-2)', 'var(--ink)', 'var(--muted)', 'color-mix(in srgb, var(--accent) 55%, var(--ink))'];
          const sc = page(stage, 's5-x s5-nobar s5-cr', BG.map((c, i) =>
            `<div class="s5-cr-slide" style="background:${c}"><i class="s5-cr-shape s5-cr-sh${i % 3}"></i><b>0${i + 1}</b>
              <div class="s5-cr-txt">${lines(2, i, 's5-on')}</div></div>`).join(''));
          const arrow = (cls, d, label) => {
            const b = el('button', 's5-cr-btn ' + cls, `<svg viewBox="0 0 24 24"><path d="${d}"/></svg>`);
            b.type = 'button'; b.setAttribute('aria-label', label);
            return b;
          };
          const prev = arrow('s5-cr-prev', 'M14.5 6l-6 6 6 6', 'Previous slide'), next = arrow('s5-cr-next', 'M9.5 6l6 6-6 6', 'Next slide');
          const dots = el('div', 's5-cr-dots', BG.map((c, i) => `<button type="button" aria-label="Slide ${i + 1}"><i></i></button>`).join(''));
          const count = el('span', 's5-cr-n');
          stage.append(prev, next, dots, count);
          const ds = [...dots.children], W = () => sc.clientWidth || 1;
          let cur = -1, at = 0, gliding = false, t = 0, auto = !ctx.reduced;
          const fill = () => ds[cur] && ds[cur].firstChild;
          onScroll(sc, () => {
            if (Math.abs(sc.scrollLeft - at * W()) < 2) gliding = false;
            const a = clamp(Math.round(sc.scrollLeft / W()), 0, N - 1);
            if (!gliding) at = a;
            if (a === cur) return;
            cur = a; t = 0;
            ds.forEach((d, i) => {
              d.classList.toggle('s5-active', i === a);
              d.setAttribute('aria-current', String(i === a));
              d.firstChild.style.transform = i === a && !auto ? 'scaleX(1)' : 'scaleX(0)';
            });
            count.textContent = pad(a + 1) + ' / ' + pad(N);
          });
          const go = i => {
            at = (i + N) % N; t = 0; gliding = true;
            sc.scrollTo({ left: at * W(), behavior: ctx.reduced ? 'auto' : 'smooth' });
          };
          prev.addEventListener('click', () => go(at - 1));
          next.addEventListener('click', () => go(at + 1));
          ds.forEach((d, i) => d.addEventListener('click', () => go(i)));
          for (const ev of ['wheel', 'touchstart']) sc.addEventListener(ev, () => { gliding = false; }, { passive: true });

          sc.addEventListener('keydown', e => {
            if (e.key === 'ArrowRight') go(at + 1);
            else if (e.key === 'ArrowLeft') go(at - 1);
            else if (e.key === 'Home') go(0);
            else if (e.key === 'End') go(N - 1);
            else return;
            e.preventDefault();
          });

          let tm;
          const snapBack = () => { clearTimeout(tm); sc.removeEventListener('scrollend', snapBack); sc.classList.remove('s5-free'); };
          dragHorizontal(sc, () => {
            snapBack();
            gliding = false;
            sc.classList.add('s5-free');
          }, (left, dx) => {
            const base = Math.round(left / W()), k = W() * .12;
            go(clamp(base + (dx < -k ? 1 : dx > k ? -1 : 0), 0, N - 1));
            if (ctx.reduced) return snapBack();
            sc.addEventListener('scrollend', snapBack);
            tm = setTimeout(snapBack, 800);
          });

          idle(stage, ctx, {
            halt() { auto = false; const f = fill(); if (f) f.style.transform = 'scaleX(1)'; },
            resume() { auto = true; t = 0; },
            step(dt) {
              t += dt;
              const f = fill();
              if (f) f.style.transform = `scaleX(${clamp(t / DUR, 0, 1).toFixed(3)})`;
              if (t >= DUR) go(at + 1);
            }
          });
        }
      },
      {
        name: 'Lazy Loading',
        hint: 'scroll',
        setup(stage, ctx) {
          const N = 14, P = ['var(--accent)', 'var(--accent-2)', 'var(--ink)', '#c9c6bc', 'var(--muted)'];
          const sc = page(stage, '', `<header class="s5-top"><i class="s5-logo"></i><i class="s5-ln" style="width:24%"></i>
              <span class="s5-top-r"><b>00</b> / ${N}</span></header>
            <div class="s5-lz-grid">${Array.from({ length: N }, (_, i) =>
              `<div class="s5-lz"><div class="s5-lz-img"><i class="s5-lz-pic" style="--a:${P[(i * 3) % 5]}"></i></div>${lines(2, i)}</div>`).join('')}</div>`);
          const cards = [...sc.querySelectorAll('.s5-lz')], cnt = sc.querySelector('.s5-top-r b');
          const st = new Map(), near = new Set();   // st: card → pending timer, or 0 once loaded
          let loaded = 0, user = false;
          const io = new IntersectionObserver(es => es.forEach(e => {
            const c = e.target;
            if (e.isIntersecting) near.add(c); else near.delete(c);
            if (!e.isIntersecting || st.has(c)) return;
            c.classList.add('s5-lz-busy');
            st.set(c, setTimeout(() => {
              st.set(c, 0);
              c.classList.remove('s5-lz-busy');
              c.classList.add('s5-lz-done');
              cnt.textContent = pad(++loaded);
            }, 380 + Math.random() * 520));
          }), { root: sc, rootMargin: '0px 0px 10% 0px' });
          cards.forEach(c => io.observe(c));
          stage.addEventListener('pointerenter', () => { user = true; });
          stage.addEventListener('pointerleave', () => { user = false; });
          // auto-demo back at the top: unload everything out of range so the loop keeps demonstrating
          onScroll(sc, () => {
            if (sc.scrollTop > 1 || user) return;
            cards.forEach(c => {
              if (near.has(c) || !st.has(c)) return;
              const tm = st.get(c);
              if (tm) clearTimeout(tm); else loaded--;
              st.delete(c);
              c.classList.remove('s5-lz-busy', 's5-lz-done');
            });
            cnt.textContent = pad(loaded);
          });
          autoScroll(sc, ctx, { period: 16000 });
        }
      },
      {
        name: 'Virtual List',
        hint: 'scroll',
        setup(stage, ctx) {
          const N = 10000, H = 26, BUF = 2, AV = ['var(--accent)', '', 'var(--accent-2)', '', 'var(--ink)'];
          const sc = page(stage, 's5-vl', `<div class="s5-vl-space" style="height:${N * H}px"></div>`);
          const head = el('header', 's5-top s5-vl-head', '<span class="s5-vl-k"><b>10,000</b> rows</span><span class="s5-top-r">DOM <b>00</b></span>');
          stage.append(head);
          const space = sc.firstChild, dom = head.querySelector('.s5-top-r b'), pool = [], idx = [];
          const render = () => {
            const need = Math.ceil(sc.clientHeight / H) + BUF * 2 + 1;
            if (need !== pool.length) {
              while (pool.length < need) {
                const r = el('div', 's5-vl-row', `<span class="s5-vl-i"></span><i class="s5-vl-av"></i><i class="s5-ln"></i>
                  <span class="s5-vl-node">n${pad(pool.length + 1)}</span>`);
                space.append(r);
                pool.push(r);
              }
              while (pool.length > need) pool.pop().remove();
              idx.length = 0;
              dom.textContent = pad(pool.length);
            }
            // row i always lives in node i % L: scrolling recycles nodes instead of creating new ones
            const L = pool.length, s = clamp(Math.floor(sc.scrollTop / H) - BUF, 0, N - L);
            for (let i = s; i < s + L; i++) {
              const k = i % L;
              if (idx[k] === i) continue;
              idx[k] = i;
              const [num, av, ln] = pool[k].children;
              pool[k].style.transform = `translateY(${i * H}px)`;
              num.textContent = String(i + 1).padStart(5, '0');
              av.style.background = AV[i % 5];
              ln.style.width = 20 + (i * 37) % 34 + '%';
            }
          };
          onScroll(sc, render);
          new ResizeObserver(render).observe(sc);
          // auto-demo: slow drift, then a fast fling through hundreds of rows
          let ph = 0, pos = 0;
          idle(stage, ctx, {
            resume() { pos = sc.scrollTop; },
            step(dt) {
              ph = (ph + dt) % 6500;
              const u = clamp((ph - 2600) / 2400, 0, 1), v = 2.5 + 420 * Math.pow(Math.sin(Math.PI * u), 2); // rows/s
              if (Math.abs(sc.scrollTop - pos) > 2) pos = sc.scrollTop;
              pos += v * H * dt / 1000;
              if (pos > N * H - sc.clientHeight) pos = 0;
              sc.scrollTop = pos;
              render(); // don't wait for the scroll event (a frame late): at fling speed rows would lag behind

            }
          });
        }
      },
      {
        name: 'Back to Top',
        hint: 'click',
        setup(stage, ctx) {
          const sc = page(stage, 's5-nobar', `<div class="s5-bt-hero"><i class="s5-ln s5-acc" style="width:16%"></i>
              <i class="s5-ln s5-on" style="width:70%"></i><i class="s5-ln s5-on" style="width:46%"></i></div>
            <article class="s5-pg-art">${lines(5, 0)}<i class="s5-pg-img"></i>${lines(6, 2)}<div class="s5-pg-q">${lines(2, 4, 's5-ink')}</div>
              ${lines(7, 1)}<i class="s5-pg-img s5-alt"></i>${lines(6, 3)}<i class="s5-pg-img"></i>${lines(5, 5)}</article>`);
          const btn = el('button', 's5-bt', '<svg viewBox="0 0 24 24"><path d="M12 19V5M6 11l6-6 6 6"/></svg>');
          btn.type = 'button'; btn.setAttribute('aria-label', 'Back to top');
          const cur = el('i', 's5-bt-cur', '<svg viewBox="0 0 14 18"><path d="M2 1.5v14l3.6-3.4 2.4 5.4 2.6-1.2-2.4-5.2H13z"/></svg>');
          stage.append(btn, cur);
          onScroll(sc, () => {
            const show = sc.scrollTop > sc.clientHeight * .5;
            if (!show && document.activeElement === btn) sc.focus({ preventScroll: true });
            btn.toggleAttribute('disabled', !show);
            btn.classList.toggle('s5-show', show);
          });
          const toTop = () => {
            btn.classList.remove('s5-tap'); void btn.offsetWidth; btn.classList.add('s5-tap');
            sc.scrollTo({ top: 0, behavior: ctx.reduced ? 'auto' : 'smooth' });
          };
          btn.addEventListener('click', toTop);
          // auto-demo: read down the page → the button appears → a pointer clicks it
          let ph = 'down', acc = 0, pos = 0;
          idle(stage, ctx, {
            resume() { ph = 'down'; acc = 0; pos = sc.scrollTop; },
            halt() { cur.classList.remove('s5-on'); },
            step(dt) {
              acc += dt;
              if (ph === 'down') {
                if (Math.abs(sc.scrollTop - pos) > 2) pos = sc.scrollTop;
                if (acc < 1000) return;
                const m = sc.scrollHeight - sc.clientHeight;
                sc.scrollTop = pos = Math.min(m, pos + .5 * sc.clientHeight * dt / 1000);
                if (pos >= m * .7) { ph = 'aim'; acc = 0; cur.classList.add('s5-on'); }
              } else if (ph === 'aim') {
                if (acc > 1100) { ph = 'up'; acc = 0; toTop(); }
              } else {
                if (acc > 600) cur.classList.remove('s5-on');
                if ((acc > 700 && sc.scrollTop <= 1) || acc > 2600) { ph = 'down'; acc = 0; pos = sc.scrollTop; }
              }
            }
          });
        }
      },
      {
        name: 'Smooth Scroll',
        hint: 'click',
        setup(stage, ctx) {
          const N = 4, col = ['var(--accent)', 'var(--accent-2)', 'var(--ink)', 'var(--muted)'];
          const pane = label => `<div class="s5-sm-pane"><nav class="s5-sm-nav" aria-label="${label}">${col.map((c, i) =>
              `<button type="button" aria-label="Section ${i + 1}">${i + 1}</button>`).join('')}</nav>
            <div class="s5-sm-sc" tabindex="0" role="region" aria-label="${label}">${col.map((c, i) => `<section class="s5-sm-sec"><b style="color:${c}">0${i + 1}</b>${lines(2, i)}
              <i class="s5-sm-img" style="background:color-mix(in srgb, ${c} 22%, var(--stage))"></i>${lines(2, i + 2)}</section>`).join('')}</div>
            <div class="s5-sm-rail"><i></i></div></div>`;
          const wrap = el('div', 's5-sm', `<span class="s5-sm-lab">instant</span><span class="s5-sm-lab s5-acc">smooth</span>${pane('Instant')}${pane('Smooth')}`);
          stage.append(wrap);
          const panes = [...wrap.querySelectorAll('.s5-sm-pane')].map(p => ({
            sc: p.querySelector('.s5-sm-sc'), bs: [...p.querySelectorAll('button')], th: p.querySelector('.s5-sm-rail i'),
          }));
          let glide = null, at = 0;
          panes.forEach(P => {
            onScroll(P.sc, () => {
              const h = P.sc.clientHeight || 1, a = clamp(Math.round(P.sc.scrollTop / h), 0, N - 1);
              P.bs.forEach((b, i) => b.classList.toggle('s5-active', i === a));
              P.th.style.transform = `translateY(${(P.sc.scrollTop / h * 100).toFixed(1)}%)`;
            });
            P.bs.forEach((b, i) => b.addEventListener('click', () => go(i)));
          });
          const [A, B] = panes;
          for (const ev of ['wheel', 'pointerdown', 'keydown']) B.sc.addEventListener(ev, () => { glide = null; }, { passive: true });
          // the same jump, twice: left pane teleports, right pane eases over 700 ms
          function go(i) {
            at = i;
            A.sc.scrollTop = i * A.sc.clientHeight;
            glide = { from: B.sc.scrollTop, to: i * B.sc.clientHeight, t: 0 };
          }
          ctx.raf((t, dt) => {
            if (!glide) return;
            const u = clamp((glide.t += dt) / 700, 0, 1);
            B.sc.scrollTop = lerp(glide.from, glide.to, ease(u));
            if (u >= 1) glide = null;
          });
          const SEQ = [2, 1, 3, 0];
          let acc = 0, k = 0;
          idle(stage, ctx, {
            halt() { glide = null; },
            resume() { acc = 0; k = Math.max(0, SEQ.indexOf(at) + 1); },
            step(dt) { if ((acc += dt) > 2600) { acc = 0; go(SEQ[k++ % SEQ.length]); } }
          });
        }
      },
    ]
  });
})();
