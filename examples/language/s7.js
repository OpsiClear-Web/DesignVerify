/* Chapter 07 · Page Layout — every demo is a tiny wireframe; the named element wears the accent. */
(() => {
  const { el, clamp, lerp } = VC;

  /* ---------- shared helpers ---------- */
  const L = (w, c = '') => `<i class="s7-ln${c ? ' ' + c : ''}" style="width:${w}%"></i>`;
  const lines = (ws, c) => ws.map(w => L(w, c)).join('');
  const ease = t => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  const BAR = '<div class="s7-bar"><i></i><i></i><i></i><b></b></div>';
  const NAV = n => '<b></b>' + '<i></i>'.repeat(n);

  function win(stage) {                       // mini browser window -> returns its viewport
    const w = el('div', 's7-win', BAR), view = el('div', 's7-view');
    w.append(view); stage.append(w);
    return view;
  }
  function phone(stage) {                     // mini phone -> returns its screen
    const p = el('div', 's7-phone'), s = el('div', 's7-screen');
    p.append(s); stage.append(p);
    return s;
  }
  function restart(node, cls) { node.classList.remove(cls); void node.offsetWidth; node.classList.add(cls); }

  // Only a hover pause is temporary. Manual control lasts until the frame is restarted.
  function auto(stage, ctx, tick, delay = 3000) {
    if (ctx.reduced) return;
    let manual = false, now = 0, resumeAt = 0;
    const takeOver = () => { manual = true; };
    for (const type of ['focusin', 'keydown', 'pointerdown', 'wheel', 'click']) {
      stage.addEventListener(type, takeOver, { passive: true, capture: true });
    }
    stage.addEventListener('pointerenter', () => { resumeAt = Infinity; });
    stage.addEventListener('pointerleave', () => { resumeAt = now + delay; });
    ctx.raf((t, dt) => { now = t; if (!manual && t >= resumeAt) tick(t, dt); });
  }
  // Calls step() repeatedly; wait() returns ms until the next step.
  function every(stage, ctx, step, wait) {
    let acc = 0, due = wait();
    auto(stage, ctx, (t, dt) => { if ((acc += dt) >= due) { acc = 0; step(); due = wait(); } });
  }

  // Let Escape reach the outer dialog unless this mini site has an overlay to dismiss.
  function dismissOnEscape(isOpen, dismiss) {
    document.body.addEventListener('keydown', e => {
      if (e.key !== 'Escape' || !isOpen()) return;
      e.preventDefault();
      e.stopPropagation();
      dismiss();
    });
  }

  function phonePanel(stage, ctx, scr, trigger) {
    const close = scr.querySelector('.s7-scrim');
    const isOpen = () => scr.classList.contains('s7-open');
    const set = (open, manual = false) => {
      scr.classList.toggle('s7-open', open);
      trigger.setAttribute('aria-expanded', open);
      trigger.disabled = open;
      close.disabled = !open;
      if (manual) (open ? close : trigger).focus({ preventScroll: true });
    };
    const dismiss = () => set(false, true);
    trigger.addEventListener('click', () => set(true, true));
    close.addEventListener('click', dismiss);
    dismissOnEscape(isOpen, dismiss);
    set(ctx.reduced);
    every(stage, ctx, () => set(!isOpen()), () => (isOpen() ? 2600 : 1500));
    return dismiss;
  }

  VC.section({
    items: [
      {
        name: 'Masonry Layout',
        setup(stage, ctx) {
          const view = win(stage);
          const pal = { g: '#e6e3db', G: '#d3cfc4', a: 'color-mix(in srgb, var(--accent) 26%, #fff)', b: 'color-mix(in srgb, var(--accent-2) 20%, #fff)', A: 'var(--accent)' };
          const cols = ['a22 g14 G19 b12 g16', 'g13 A21 g11 a18 G15', 'G17 b12 g23 g14 a13'];
          const mas = el('div', 's7-mas');
          mas.tabIndex = 0;
          mas.setAttribute('role', 'region');
          mas.setAttribute('aria-label', 'Masonry tiles');
          cols.forEach((col, c) => {
            const cd = el('div', 's7-mas-col');
            col.split(' ').forEach((s, r) => {
              const featured = s[0] === 'A';
              const b = el(featured ? 'button' : 'i');
              b.style.cssText = `--h:${s.slice(1)}cqw;--c:${pal[s[0]]};--d:${(r * 3 + c) * 55}ms`;
              if (featured) {
                b.setAttribute('aria-label', 'Expand featured tile');
                b.setAttribute('aria-pressed', 'false');
                b.addEventListener('click', () => b.setAttribute('aria-pressed', b.getAttribute('aria-pressed') !== 'true'));
              }
              cd.append(b);
            });
            mas.append(cd);
          });
          view.append(mas);
          const play = () => { if (!ctx.reduced) restart(mas, 's7-play'); };
          play();
          return play;
        }
      },
      {
        name: 'Split Screen',
        hint: 'hover',
        setup(stage) {
          const view = win(stage);
          view.innerHTML = `<div class="s7-split">
            <button class="s7-half s7-half-a" aria-label="Expand picture" aria-pressed="false"><i class="s7-sun"></i><i class="s7-hill"></i></button>
            <button class="s7-half s7-half-b" aria-label="Expand text" aria-pressed="false">${L(26, 's7-k')}${lines([86, 62], 's7-h')}${lines([92, 84, 66])}<i class="s7-pill"></i></button>
          </div>`;
          const halves = view.querySelectorAll('.s7-half');
          const expand = half => halves.forEach(b => b.setAttribute('aria-pressed', b === half));
          halves.forEach(b => {
            b.addEventListener('pointerenter', e => { if (e.pointerType !== 'touch') expand(b); });
            b.addEventListener('click', () => expand(b));
          });
          view.addEventListener('pointerleave', e => { if (e.pointerType !== 'touch') expand(null); });
        }
      },
      {
        name: 'Asymmetric Layout',
        hint: 'hover',
        setup(stage) {
          const view = win(stage);
          view.classList.add('s7-asym');
          view.innerHTML = `<i class="s7-as-big"></i><span class="s7-as-num">01</span>
            <div class="s7-as-head">${lines([100, 68], 's7-h')}</div>
            <div class="s7-as-txt">${lines([100, 88, 56])}</div><i class="s7-as-dot"></i>`;
          view.tabIndex = 0;
          view.setAttribute('role', 'group');
          view.setAttribute('aria-label', 'Move the layers with the arrow keys');
          let x = 0, y = 0;
          const set = (a, b) => {
            x = clamp(a, -.5, .5); y = clamp(b, -.5, .5);
            view.style.setProperty('--px', x.toFixed(3));
            view.style.setProperty('--py', y.toFixed(3));
          };
          const point = e => {
            const r = view.getBoundingClientRect();
            set((e.clientX - r.left) / r.width - .5, (e.clientY - r.top) / r.height - .5);
          };
          view.addEventListener('pointerdown', point);
          view.addEventListener('pointermove', point);
          view.addEventListener('pointerleave', e => { if (e.pointerType !== 'touch') set(0, 0); });
          view.addEventListener('keydown', e => {
            if (e.key === 'ArrowLeft') set(x - .1, y);
            else if (e.key === 'ArrowRight') set(x + .1, y);
            else if (e.key === 'ArrowUp') set(x, y - .1);
            else if (e.key === 'ArrowDown') set(x, y + .1);
            else return;
            e.preventDefault();
          });
        }
      },
      {
        name: 'Hero Section',
        setup(stage, ctx) {
          const view = win(stage);
          const card = `<div><i class="s7-img"></i>${lines([86, 60])}</div>`;
          view.innerHTML = `<div class="s7-hero">
              <div class="s7-nav s7-hero-nav">${NAV(3)}</div>
              <div class="s7-hero-copy">${lines([96, 72], 's7-h')}${L(84)}<button class="s7-cta" aria-label="Swap headline and illustration" aria-pressed="false"></button></div>
              <i class="s7-hero-vis"></i>
            </div><div class="s7-fold">${card.repeat(3)}</div>`;
          const hero = view.firstElementChild;
          const play = () => { if (!ctx.reduced) restart(hero, 's7-play'); };
          const cta = hero.querySelector('.s7-cta');
          cta.addEventListener('click', () => {
            cta.setAttribute('aria-pressed', hero.classList.toggle('s7-mirror'));
            play();
          });
          play();
          return play;
        }
      },
      {
        name: 'Sticky Navigation',
        hint: 'scroll',
        setup(stage, ctx) {
          const view = win(stage);
          const sc = el('div', 's7-scroll');
          sc.tabIndex = 0;
          sc.setAttribute('role', 'region');
          sc.setAttribute('aria-label', 'Page with sticky navigation');
          const card = `<div><i class="s7-img"></i>${lines([90, 64])}</div>`;
          const block = (w, i) => `<div class="s7-st-sec">${L(w, 's7-k')}${lines([96, 88, 92, 58 + i * 7])}</div><div class="s7-st-row">${card.repeat(2)}</div>`;
          sc.innerHTML = `<div class="s7-st-banner"><i class="s7-img"></i></div>
            <nav class="s7-nav s7-st-nav">${NAV(3)}</nav>
            <div class="s7-st-body">${[38, 30, 44, 34].map(block).join('')}</div>`;
          view.append(sc);
          const banner = sc.firstElementChild, nav = sc.querySelector('.s7-st-nav');
          const onScroll = () => nav.classList.toggle('s7-stuck', sc.scrollTop >= banner.offsetHeight - 1);
          sc.addEventListener('scroll', onScroll, { passive: true });
          if (ctx.reduced) { sc.scrollTop = banner.offsetHeight + 24; onScroll(); }

          let pos = 0, dir = 1, dwell = 700;
          auto(stage, ctx, (t, dt) => {
            const max = sc.scrollHeight - sc.clientHeight;
            if (max <= 0) return;
            if (Math.abs(sc.scrollTop - pos) > 2) pos = sc.scrollTop;      // user scrolled meanwhile
            if (dwell > 0) { dwell -= dt; return; }
            const v = (.2 + .8 * Math.sin(Math.PI * clamp(pos / max, 0, 1))) * max / 2600;
            pos += dir * v * dt;
            if (pos >= max || pos <= 0) { pos = clamp(pos, 0, max); dir = -dir; dwell = 1000; }
            sc.scrollTop = pos;
          }, 2000);
        }
      },
      {
        name: 'Responsive Grid',
        hint: 'drag',
        setup(stage, ctx) {
          const root = el('div', 's7-rg', `<div class="s7-rg-handle" role="slider" tabindex="0" aria-label="Resize viewport" aria-valuemin="375" aria-valuemax="1440"></div>
            <div class="s7-rg-frame">${BAR}<div class="s7-rg-grid" tabindex="0" role="region" aria-label="Grid items">${'<i></i>'.repeat(8)}</div></div>
            <span class="s7-rg-read"></span>`);
          stage.append(root);
          const grid = root.querySelector('.s7-rg-grid'), read = root.querySelector('.s7-rg-read'), handle = root.querySelector('.s7-rg-handle');
          const F = [.3, .58, .92], W = [375, 768, 1440];                  // frame fraction / fake px at phone, tablet, desktop
          const at = (arr, s) => { const i = Math.min(1, Math.floor(s)); return lerp(arr[i], arr[i + 1], s - i); };
          let s = ctx.reduced ? 1 : 0, cols = 0, txt = '';
          const render = () => {
            s = clamp(s, 0, 2);
            root.style.setProperty('--w', (at(F, s) * 100).toFixed(2) + '%');
            const px = Math.round(at(W, s)), n = px < 600 ? 1 : px < 1024 ? 2 : 4;
            if (n !== cols) {
              grid.style.gridTemplateColumns = `repeat(${n}, 1fr)`;
              if (cols && !ctx.reduced) restart(grid, 's7-reflow');
              cols = n;
            }
            const t = `${px}px · ${n} col`;
            if (t !== txt) {
              read.textContent = txt = t;
              handle.setAttribute('aria-valuenow', px);
              handle.setAttribute('aria-valuetext', t);
            }
          };
          render();

          const stops = [0, 1, 2, 1], HOLD = 1500, MOVE = 1100;
          let seq = 0, l = 0, s0 = s;
          auto(stage, ctx, (t, dt) => {
            if ((l += dt) <= HOLD) return;
            const p = Math.min(1, (l - HOLD) / MOVE);
            s = lerp(s0, stops[(seq + 1) % 4], ease(p));
            render();
            if (p === 1) { seq = (seq + 1) % 4; s0 = s; l = 0; }
          });

          handle.addEventListener('pointerdown', e => {
            if (e.button === 0 && e.isPrimary) handle.setPointerCapture(e.pointerId);
          });
          handle.addEventListener('pointermove', e => {
            if (!handle.hasPointerCapture(e.pointerId)) return;
            const r = root.getBoundingClientRect();
            const f = clamp(2 * (e.clientX - r.left - r.width / 2) / r.width, F[0], F[2]);
            s = f <= F[1] ? (f - F[0]) / (F[1] - F[0]) : 1 + (f - F[1]) / (F[2] - F[1]);
            render();
          });
          handle.addEventListener('keydown', e => {
            if (e.key === 'ArrowRight' || e.key === 'ArrowUp') s += .1;
            else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') s -= .1;
            else if (e.key === 'Home') s = 0;
            else if (e.key === 'End') s = 2;
            else return;
            e.preventDefault();
            render();
          });
        }
      },
      {
        name: 'Floating Action Button',
        hint: 'click',
        setup(stage, ctx) {
          const scr = phone(stage);
          const rows = [78, 60, 88, 70, 54, 82, 68].map(w => `<div class="s7-row"><i class="s7-av"></i><span>${L(w)}${L(w - 30)}</span></div>`).join('');
          scr.innerHTML = `<div class="s7-appbar">${L(42, 's7-k')}</div>
            <div class="s7-list" tabindex="0" role="region" aria-label="Items"><div class="s7-track">${rows + rows}</div></div>
            <div class="s7-wash"></div>
            <div class="s7-dial">
              ${[2, 1, 0].map(i => `<button class="s7-mini" style="--i:${i}" aria-label="Action ${3 - i}" tabindex="-1"><i></i></button>`).join('')}
              <button class="s7-fab" aria-label="Create" aria-expanded="false"><span class="s7-plus"></span></button>
            </div>`;
          const dial = scr.querySelector('.s7-dial'), fab = scr.querySelector('.s7-fab'), track = scr.querySelector('.s7-track');
          const minis = dial.querySelectorAll('.s7-mini'), list = track.parentElement;
          const isOpen = () => dial.classList.contains('s7-open');
          const set = (v, manual = false) => {
            dial.classList.toggle('s7-open', v);
            scr.classList.toggle('s7-dim', v);
            fab.setAttribute('aria-expanded', v);
            list.inert = v;
            minis.forEach(b => (b.tabIndex = v ? 0 : -1));
            if (manual) (v ? minis[0] : fab).focus({ preventScroll: true });
          };
          const dismiss = () => set(false, true);
          fab.addEventListener('click', () => set(!isOpen(), true));
          minis.forEach(b => b.addEventListener('click', dismiss));
          scr.querySelector('.s7-wash').addEventListener('click', dismiss);
          dismissOnEscape(isOpen, dismiss);
          if (ctx.reduced) set(true);

          let off = 0, elapsed = 0;
          auto(stage, ctx, (t, dt) => {
            if ((elapsed += dt) >= (isOpen() ? 2400 : 1700)) { set(!isOpen()); elapsed = 0; }
            const half = track.children[track.childElementCount / 2].offsetTop - track.firstElementChild.offsetTop;
            if (!half) return;
            off = (off + dt * half / 11000) % half;
            list.scrollTop = off;
          });
        }
      },
      {
        name: 'Bottom Sheet',
        hint: 'click',
        setup(stage, ctx) {
          const scr = phone(stage);
          const row = w => `<div class="s7-srow"><i></i>${L(w, 's7-w')}</div>`;
          scr.innerHTML = `<div class="s7-appbar">${L(40, 's7-k')}</div>
            <div class="s7-pad"><i class="s7-img s7-pic"></i>${lines([92, 74, 84])}<button class="s7-trig" aria-label="Open sheet">···</button></div>
            <button class="s7-scrim" aria-label="Close sheet"></button>
            <div class="s7-sheet"><i class="s7-grab"></i>${[64, 48, 58].map(row).join('')}</div>`;
          const sheet = scr.querySelector('.s7-sheet');
          const dismiss = phonePanel(stage, ctx, scr, scr.querySelector('.s7-trig'));

          let y0 = null, dy = 0;                                   // drag down to dismiss
          sheet.addEventListener('pointerdown', e => {
            if (!scr.classList.contains('s7-open') || !e.isPrimary || e.button !== 0) return;
            y0 = e.clientY; dy = 0;
            sheet.setPointerCapture(e.pointerId);
            sheet.classList.add('s7-drag');
          });
          sheet.addEventListener('pointermove', e => {
            if (y0 == null) return;
            dy = Math.max(0, e.clientY - y0);
            sheet.style.transform = `translateY(${dy}px)`;
          });
          const end = e => {
            if (y0 == null) return;
            y0 = null;
            sheet.classList.remove('s7-drag');
            sheet.style.transform = '';
            if (e.type === 'pointerup' && dy > sheet.offsetHeight * .25) dismiss();
          };
          sheet.addEventListener('pointerup', end);
          sheet.addEventListener('pointercancel', end);
        }
      },
      {
        name: 'Drawer',
        hint: 'click',
        setup(stage, ctx) {
          const scr = phone(stage);
          const items = [70, 52, 62, 46].map((w, i) => `<div class="s7-dr-item${i ? '' : ' s7-on'}">${L(w, 's7-w')}</div>`).join('');
          scr.innerHTML = `<div class="s7-appbar"><button class="s7-burger" aria-label="Open menu">≡</button>${L(36, 's7-k')}</div>
            <div class="s7-pad"><i class="s7-img s7-pic"></i>${lines([90, 76, 84, 58])}<div class="s7-dr-grid"><i class="s7-img"></i><i class="s7-img"></i></div></div>
            <button class="s7-scrim" aria-label="Close menu"></button>
            <nav class="s7-drawer"><i class="s7-dr-av"></i>${lines([58, 40], 's7-w')}<div class="s7-dr-menu">${items}</div></nav>`;
          phonePanel(stage, ctx, scr, scr.querySelector('.s7-burger'));
        }
      },
      {
        name: 'Lightbox',
        hint: 'click',
        setup(stage, ctx) {
          const view = win(stage);
          const G = ['linear-gradient(135deg,#ffc6b0,#ff4f1f)', 'linear-gradient(140deg,#d3dbff,#2b50ff)', 'linear-gradient(160deg,#ece9e0,#b8b3a5)',
            'linear-gradient(150deg,#45454f,#16161a)', 'linear-gradient(135deg,#ffe2ad,#ff8a4c)', 'linear-gradient(150deg,#e6e9ff,#8d9fff)'];
          view.innerHTML = `<div class="s7-lb">${L(24, 's7-k')}<div class="s7-lb-grid">${G.map((g, i) =>
            `<button class="s7-thumb" style="--g:${g}" aria-label="Open image ${i + 1}"></button>`).join('')}</div></div>
            <div class="s7-lb-scrim"></div><div class="s7-lb-big"></div>
            <button class="s7-lb-x" aria-label="Close image" disabled><span class="s7-plus"></span></button>`;
          const thumbs = [...view.querySelectorAll('.s7-thumb')], big = view.querySelector('.s7-lb-big');
          const grid = view.querySelector('.s7-lb-grid'), closeButton = view.querySelector('.s7-lb-x');
          let cur = null, next = 0;
          // transform that maps the enlarged box back onto a thumbnail's rect
          const flip = th => {
            const v = view.getBoundingClientRect(), r = th.getBoundingClientRect(), w = big.offsetWidth || 1;
            return `translate(${r.left - v.left - big.offsetLeft}px, ${r.top - v.top - big.offsetTop}px) scale(${r.width / w})`;
          };
          function open(th, manual = false) {
            cur = th;
            next = thumbs.indexOf(th) + 1;
            big.style.setProperty('--g', th.style.getPropertyValue('--g'));
            view.classList.add('s7-open');
            grid.inert = true;
            closeButton.disabled = false;
            if (manual) closeButton.focus({ preventScroll: true });
            if (ctx.reduced) return;
            big.style.transition = 'none';
            big.style.transform = flip(th);
            void big.offsetWidth;
            big.style.transition = '';
            big.style.transform = '';
            thumbs.forEach(t => t.classList.toggle('s7-ghost', t === th));
          }
          function close(manual = false) {
            if (!cur) return;
            const th = cur;
            cur = null;
            view.classList.remove('s7-open');
            grid.inert = false;
            closeButton.disabled = true;
            if (manual) th.focus({ preventScroll: true });
            if (!ctx.reduced) big.style.transform = flip(th);
          }
          big.addEventListener('transitionend', e => {
            if (e.propertyName === 'transform' && !cur) thumbs.forEach(t => t.classList.remove('s7-ghost'));
          });
          const dismiss = () => close(true);
          thumbs.forEach(th => th.addEventListener('click', () => open(th, true)));
          for (const target of [view.querySelector('.s7-lb-scrim'), big, closeButton]) target.addEventListener('click', dismiss);
          dismissOnEscape(() => !!cur, dismiss);
          if (ctx.reduced) open(thumbs[1]);
          every(stage, ctx, () => (cur ? close() : open(thumbs[next % thumbs.length])), () => (cur ? 2200 : 1300));
        }
      },
      {
        name: 'Full-bleed',
        hint: 'hover',
        setup(stage, ctx) {
          const view = win(stage);
          view.innerHTML = `<div class="s7-fb">
              <div class="s7-fb-col">${L(30, 's7-k')}${lines([100, 70], 's7-h')}${lines([100, 94, 82])}</div>
              <button class="s7-fb-band" aria-label="Full width image" aria-pressed="false"><i class="s7-fb-hill"></i><i class="s7-fb-sun"></i></button>
              <div class="s7-fb-col">${lines([100, 90, 96, 62])}</div>
            </div>`;
          const fb = view.firstElementChild, band = fb.querySelector('.s7-fb-band');
          const isOn = () => fb.classList.contains('s7-on');
          const set = v => {
            fb.classList.toggle('s7-on', v);
            band.setAttribute('aria-pressed', v);
          };
          stage.addEventListener('pointerenter', e => { if (e.pointerType !== 'touch') set(true); });
          stage.addEventListener('pointerleave', e => { if (e.pointerType !== 'touch') set(false); });
          band.addEventListener('click', () => set(!isOn()));
          if (ctx.reduced) set(true);
          every(stage, ctx, () => set(!isOn()), () => (isOn() ? 2400 : 1800));
        }
      },
      {
        name: 'Above the Fold',
        hint: 'scroll',
        setup(stage, ctx) {
          const card = `<div><i class="s7-img"></i>${lines([88, 58])}</div>`;
          const root = el('div', 's7-af', `
            <div class="s7-af-clip" tabindex="0" role="region" aria-label="Page above and below the fold"><div class="s7-af-page">
              <div class="s7-nav">${NAV(3)}</div>
              <div class="s7-af-hero"><div class="s7-af-copy">${lines([96, 64], 's7-h')}${L(80)}<i class="s7-af-cta"></i></div><i class="s7-img s7-af-pic"></i></div>
              <div class="s7-af-row">${card.repeat(3)}</div>
              <div class="s7-af-txt">${lines([96, 88, 92, 66])}</div>
              <div class="s7-af-row">${card.repeat(3)}</div>
              <div class="s7-af-txt">${lines([90, 84, 58])}</div>
            </div></div>
            <div class="s7-af-dim"></div>
            <div class="s7-af-frame">${BAR}<i class="s7-af-vp"></i></div>
            <i class="s7-af-fold"></i>`);
          stage.append(root);
          const clip = root.querySelector('.s7-af-clip'), vp = root.querySelector('.s7-af-vp');
          const HOLD = 1700, MOVE = 1500;
          let down = true, l = 0, from = 0;
          auto(stage, ctx, (t, dt) => {
            if ((l += dt) < HOLD) { from = clip.scrollTop; return; }
            const max = clip.scrollHeight - clip.clientHeight;
            if (max <= 0) return;
            const to = down ? Math.min(max, vp.offsetHeight * .45) : 0;
            const p = Math.min(1, (l - HOLD) / MOVE);
            clip.scrollTop = lerp(from, to, ease(p));
            if (p === 1) { down = !down; l = 0; }
          }, 2000);
        }
      },
      {
        name: 'Sidebar',
        hint: 'click',
        setup(stage, ctx) {
          const view = win(stage);
          const item = (w, i) => `<div class="s7-sb-item${i ? '' : ' s7-on'}"><i></i><b style="width:${w}cqw"></b></div>`;
          view.innerHTML = `<div class="s7-sb">
              <nav class="s7-sb-side">
                <button class="s7-sb-tog" aria-label="Collapse sidebar" aria-expanded="true"><i></i></button>
                ${[11, 8, 12, 9].map(item).join('')}
                <i class="s7-sb-av"></i>
              </nav>
              <div class="s7-sb-main">${L(28, 's7-k')}${lines([64], 's7-h')}<div class="s7-sb-grid">${'<i class="s7-img"></i>'.repeat(6)}</div>${lines([96, 78])}</div>
            </div>`;
          const sb = view.firstElementChild, tog = sb.querySelector('.s7-sb-tog');
          const isMini = () => sb.classList.contains('s7-mini');
          const set = v => {
            sb.classList.toggle('s7-mini', v);
            tog.setAttribute('aria-expanded', String(!v));
            tog.setAttribute('aria-label', v ? 'Expand sidebar' : 'Collapse sidebar');
          };
          tog.addEventListener('click', () => set(!isMini()));
          every(stage, ctx, () => set(!isMini()), () => (isMini() ? 2000 : 2800));
        }
      },
      {
        name: 'Dashboard',
        setup(stage, ctx) {
          const view = win(stage);
          const P = [30, 27, 29, 21, 24, 16, 19, 12, 14, 6];
          const d = 'M' + P.map((y, i) => `${(i * 100 / (P.length - 1)).toFixed(1)} ${y}`).join(' L');
          const B = [42, 64, 50, 78, 58, 92, 70];
          const kpi = (w, i) => `<div class="s7-db-tile" style="--d:${i * 70}ms">${L(w)}<b class="s7-db-num">0</b></div>`;
          view.innerHTML = `<div class="s7-db">
              <div class="s7-db-head">${L(22, 's7-k')}<i class="s7-db-pill"></i></div>
              <div class="s7-db-grid">
                ${[52, 40, 60].map(kpi).join('')}
                <button class="s7-db-tile s7-db-wide" aria-label="Wide line chart" aria-pressed="true" style="--d:210ms">${L(26)}<span class="s7-db-chart">
                  <svg class="s7-db-spark" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true">
                    <path class="s7-db-area" d="${d} L100 40 L0 40Z"/><path class="s7-db-line" d="${d}"/>
                  </svg><i class="s7-db-dot"></i></span></button>
                <button class="s7-db-tile" aria-label="Wide bar chart" aria-pressed="false" style="--d:280ms">${L(44)}<span class="s7-db-bars">${B.map((h, i) =>
                  `<i class="${h === 92 ? 's7-max' : ''}" style="height:${h}%;--d:${400 + i * 60}ms"></i>`).join('')}</span></button>
              </div>
            </div>`;
          const db = view.firstElementChild, nums = [...db.querySelectorAll('.s7-db-num')];
          const T = [1284, 92, 36];
          const F = [n => Math.round(n).toLocaleString('en-US'), n => Math.round(n) + '%', n => (n / 10).toFixed(1) + 'k'];
          const paint = p => { const k = 1 - Math.pow(1 - p, 3); nums.forEach((e, i) => { e.textContent = F[i](T[i] * k); }); };
          let t0 = null;                                            // null = idle, -1 = start on next frame
          if (!ctx.reduced) ctx.raf(t => {
            if (t0 === null) return;
            if (t0 < 0) t0 = t;
            const p = Math.min(1, (t - t0) / 1200);
            paint(p);
            if (p === 1) t0 = null;
          });
          const play = () => {
            if (ctx.reduced) { paint(1); return; }
            paint(0); t0 = -1;
            restart(db, 's7-play');
          };
          const charts = db.querySelectorAll('button.s7-db-tile');
          const swap = () => {
            charts.forEach(b => b.setAttribute('aria-pressed', b.classList.toggle('s7-db-wide')));
            play();
          };
          charts.forEach(b => b.addEventListener('click', swap));
          play();
          return play;
        }
      },
      {
        name: 'Timeline',
        hint: 'click',
        setup(stage, ctx) {
          const view = win(stage);
          const yrs = ['2019', '2020', '2022', '2023', '2025'];
          const ev = (y, i) => `<div class="s7-tl-ev ${i % 2 ? 's7-r' : 's7-l'}" style="--y:${i}">
              <div class="s7-tl-card">${L(i % 2 ? 52 : 66, 's7-k')}${L(i % 2 ? 86 : 74)}</div>
              <button class="s7-tl-node" aria-label="Event ${i + 1}, ${y}"></button>
              <span class="s7-tl-date">${y}</span></div>`;
          view.innerHTML = `<div class="s7-tl"><i class="s7-tl-line"><b></b></i>${yrs.map(ev).join('')}</div>`;
          const tl = view.firstElementChild, evs = [...tl.querySelectorAll('.s7-tl-ev')];
          let cur = 0;
          const go = i => {
            cur = i;
            tl.style.setProperty('--p', (i / (evs.length - 1)).toFixed(3));
            evs.forEach((e, k) => {
              e.classList.toggle('s7-past', k <= i);
              e.classList.toggle('s7-cur', k === i);
              e.querySelector('button').setAttribute('aria-current', k === i ? 'step' : 'false');
            });
          };
          evs.forEach((e, i) => e.querySelector('button').addEventListener('click', () => go(i)));
          go(ctx.reduced ? 2 : 0);
          every(stage, ctx, () => go((cur + 1) % evs.length), () => (cur === evs.length - 1 ? 2400 : 1200));
        }
      },
      {
        name: 'Kanban Board',
        hint: 'drag',
        setup(stage, ctx) {
          const view = win(stage);
          const card = (w, hot) => `<button class="s7-kb-card${hot ? ' s7-hot' : ''}" aria-label="Task card, arrow keys move it">${L(w, hot ? 's7-w' : '')}${L(w - 30, hot ? 's7-w' : '')}</button>`;
          const COLS = [['To do', [[80, 1], [64], [88]]], ['Doing', [[72], [84]]], ['Done', [[62], [76]]]];
          view.innerHTML = `<div class="s7-kb">${COLS.map(([h, cs]) =>
            `<div class="s7-kb-col" role="group" aria-label="${h}"><span class="s7-kb-h">${h}</span><div class="s7-kb-list">${cs.map(c => card(c[0], c[1])).join('')}</div></div>`).join('')}</div>`;
          const board = view.firstElementChild;
          const cols = [...board.querySelectorAll('.s7-kb-col')], lists = [...board.querySelectorAll('.s7-kb-list')];
          const hot = board.querySelector('.s7-hot');
          const colOf = c => lists.indexOf(c.parentElement);

          function flip(mutate) {                                   // move in the DOM, then glide from the old spots
            if (ctx.reduced) return mutate();
            const cards = [...board.querySelectorAll('.s7-kb-card')];
            const first = cards.map(c => c.getBoundingClientRect());
            mutate();
            cards.forEach(c => { c.style.transition = 'none'; c.style.transform = ''; });
            cards.forEach((c, i) => {
              const r = c.getBoundingClientRect(), dx = first[i].left - r.left, dy = first[i].top - r.top;
              if (dx || dy) c.style.transform = `translate(${dx}px, ${dy}px)`;
            });
            void board.offsetWidth;
            cards.forEach(c => { c.style.transition = ''; c.style.transform = ''; });
          }
          const moveTo = (c, li) => flip(() => lists[li].insertBefore(c, lists[li].firstElementChild));
          const pick = x => {
            let best = 0, bd = Infinity;
            cols.forEach((col, i) => { const r = col.getBoundingClientRect(), dd = Math.abs(x - r.left - r.width / 2); if (dd < bd) { bd = dd; best = i; } });
            return best;
          };

          let drag = null;
          board.addEventListener('pointerdown', e => {
            const c = e.target.closest('.s7-kb-card');
            if (drag || !c || e.button !== 0) return;
            c.setPointerCapture(e.pointerId);
            drag = { c, id: e.pointerId, x: e.clientX, y: e.clientY };
            c.classList.add('s7-drag');
          });
          board.addEventListener('pointermove', e => {
            if (!drag || e.pointerId !== drag.id) return;
            drag.c.style.transform = `translate(${e.clientX - drag.x}px, ${e.clientY - drag.y}px) rotate(2deg)`;
            const i = pick(e.clientX);
            cols.forEach((col, k) => col.classList.toggle('s7-over', k === i));
          });
          const drop = (e, cancel) => {
            if (!drag || e.pointerId !== drag.id) return;
            const { c } = drag;
            drag = null;
            c.classList.remove('s7-drag');
            cols.forEach(col => col.classList.remove('s7-over'));
            if (cancel || ctx.reduced) c.style.transform = '';
            if (cancel) return;
            const list = lists[pick(e.clientX)];
            const before = [...list.children].find(k => {
              if (k === c) return false;
              const r = k.getBoundingClientRect();
              return r.top + r.height / 2 > e.clientY;
            }) || null;
            flip(() => list.insertBefore(c, before));
          };
          board.addEventListener('pointerup', e => drop(e, false));
          board.addEventListener('pointercancel', e => drop(e, true));
          board.addEventListener('keydown', e => {
            const c = e.target.closest('.s7-kb-card');
            if (!c || drag) return;
            if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
              const li = colOf(c) + (e.key === 'ArrowRight' ? 1 : -1);
              if (lists[li]) moveTo(c, li);
            } else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
              const adjacent = e.key === 'ArrowUp' ? c.previousElementSibling : c.nextElementSibling;
              if (adjacent) flip(() => e.key === 'ArrowUp' ? adjacent.before(c) : adjacent.after(c));
            } else return;
            e.preventDefault();
            c.focus({ preventScroll: true });
          });

          if (ctx.reduced) lists[1].prepend(hot);
          every(stage, ctx, () => { if (!drag) moveTo(hot, (colOf(hot) + 1) % lists.length); }, () => 1700);
        }
      }
    ]
  });
})();
