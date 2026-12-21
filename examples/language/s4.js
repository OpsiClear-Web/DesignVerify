/* Chapter 4 · Cursor Interaction — every class / keyframe is prefixed s4- */
(() => {
  const { el, clamp, lerp } = VC;
  const ease = t => (t < .5 ? 2 * t * t : 1 - (2 - 2 * t) ** 2 / 2);
  const follow = (k, dt) => 1 - Math.pow(1 - k, dt / 16.7);          // frame-rate independent smoothing
  const mount = (stage, cls, html) => stage.appendChild(el('div', 's4-fill ' + cls, html));
  const ARROW = '<svg viewBox="0 0 16 22" aria-hidden="true"><path d="M1.5 1.5v16l4-3.8 2.8 6.4 2.6-1.1-2.7-6.3h5.5z"/></svg>';
  const HOLD = 900, BLEND = 800;                                       // ms before / during ghost takeover

  /* ── ghost paths: (t, w, h) -> [x, y] in stage px ── */
  function wander(ax = .34, ay = .3, s = 1) {
    return (t, w, h) => [
      w * (.5 + ax * Math.sin(t * .00047 * s) + .05 * Math.sin(t * .0013 * s)),
      h * (.5 + ay * Math.sin(t * .00071 * s + 1.3) + .05 * Math.cos(t * .0017 * s))];
  }
  const sweep = (ax, cy, s = 1) => (t, w, h) =>
    [w * (.5 + ax * Math.sin(t * .0006 * s)), h * (cy + .08 * Math.sin(t * .0015 * s + .6))];
  function tour(pts, move = 900, dwell = 800) {                       // visit waypoints, pause at each
    return (t, w, h) => {
      const P = pts(w, h), k = Math.floor(t / (move + dwell));
      const a = P[k % P.length], b = P[(k + 1) % P.length];
      const e = ease(Math.min(1, (t - k * (move + dwell)) / move));
      return [lerp(a[0], b[0], e), lerp(a[1], b[1], e) - Math.sin(e * Math.PI) * h * .04];
    };
  }

  function route(pts, move = 800) {                                   // stops [x, y, dwell, move?]; f.n counts stops, f.at = arrived, f.d = ms dwelt
    const f = (t, w, h) => {
      const P = pts(w, h), m = q => q[3] || move;
      let total = 0;
      for (const q of P) total += m(q) + q[2];
      const lap = Math.floor(t / total);
      let r = t - lap * total, i = 0;
      while (i < P.length - 1 && r >= m(P[i]) + P[i][2]) { r -= m(P[i]) + P[i][2]; i++; }
      const a = P[(i + P.length - 1) % P.length], b = P[i], e = ease(Math.min(1, r / m(b)));
      f.n = lap * P.length + i; f.k = i; f.at = r >= m(b); f.d = r - m(b);
      return [lerp(a[0], b[0], e), lerp(a[1], b[1], e)];
    };
    f.n = -1; f.k = 0; f.at = false; f.d = 0;
    return f;
  }

  /* Hover pauses the tour. A press or keyboard interaction takes over until restart. */
  function pointer(stage, ctx, { path = wander(), arrow = true } = {}) {
    const p = { x: 0, y: 0, dx: 0, dy: 0, w: 1, h: 1, real: false, manual: false, on: !ctx.reduced, ghost: !ctx.reduced, gt: 0 };
    const measure = () => { p.w = stage.clientWidth || 1; p.h = stage.clientHeight || 1; };
    measure();
    new ResizeObserver(measure).observe(stage);
    let [lx, ly] = path(0, p.w, p.h), idle = HOLD + 1, mix = 1, was = false;
    p.x = lx; p.y = ly;
    const g = arrow ? stage.appendChild(el('div', 's4-ghost', ARROW)) : null;
    const set = e => { const r = stage.getBoundingClientRect(); lx = e.clientX - r.left; ly = e.clientY - r.top; p.real = true; };
    const leave = () => { if (p.real) { lx = p.x; ly = p.y; } p.real = false; idle = 0; mix = 0; };
    const takeOver = () => { p.manual = true; };
    stage.addEventListener('pointerenter', set);
    stage.addEventListener('pointermove', set);
    stage.addEventListener('pointerdown', e => { takeOver(); set(e); });
    // A tap holds its hover position so delayed tooltips and cards can open.
    stage.addEventListener('pointerleave', e => { if (e.pointerType !== 'touch') leave(); });
    stage.addEventListener('pointercancel', leave);
    stage.addEventListener('keydown', takeOver);
    stage.addEventListener('focusin', e => { if (e.target !== stage) takeOver(); });
    p.press = () => { if (!g) return; g.classList.add('s4-press'); setTimeout(() => g.classList.remove('s4-press'), 170); };
    ctx.raf((t, dt) => {
      const ox = p.x, oy = p.y, auto = !ctx.reduced && !p.manual;
      if (p.real) { p.x = lx; p.y = ly; }
      else if (auto) {
        idle += dt;
        if (idle > HOLD) { p.gt += dt; mix = Math.min(1, mix + dt / BLEND); }
        const [gx, gy] = path(p.gt, p.w, p.h), m = ease(mix);
        p.x = lerp(lx, gx, m); p.y = lerp(ly, gy, m);
      }
      p.ghost = !p.real && auto && idle > HOLD;
      p.on = p.real || auto;
      const cut = p.real !== was; was = p.real;                        // no velocity spike on hand-over
      p.dx = cut ? 0 : p.x - ox; p.dy = cut ? 0 : p.y - oy;
      if (g) {
        g.style.opacity = p.ghost ? mix : 0;
        g.style.transform = `translate(${p.x - 1.2}px, ${p.y - 1.2}px)`;
      }
    });
    return p;
  }

  /* ── small helpers ── */
  function box(e, stage) {                                             // layout box relative to stage (ignores transforms)
    let x = 0, y = 0, n = e;
    while (n && n !== stage) { x += n.offsetLeft; y += n.offsetTop; n = n.offsetParent; }
    return { x, y, w: e.offsetWidth, h: e.offsetHeight };
  }
  const hit = (b, p, pad = 0) => p.on && p.x > b.x - pad && p.x < b.x + b.w + pad && p.y > b.y - pad && p.y < b.y + b.h + pad;
  const center = (e, stage) => { const b = box(e, stage); return [b.x + b.w / 2, b.y + b.h / 2]; };
  function spring(k = .1, d = .78) {
    const s = { x: 0, y: 0, vx: 0, vy: 0, step(tx, ty, dt) {
      const n = Math.min(dt, 48) / 16.7, damp = Math.pow(d, n);
      s.vx = (s.vx + (tx - s.x) * k * n) * damp; s.vy = (s.vy + (ty - s.y) * k * n) * damp;
      s.x += s.vx * n; s.y += s.vy * n;
    } };
    return s;
  }
  function canvas(stage) {
    const c = stage.appendChild(el('canvas', 's4-cv')), g = c.getContext('2d');
    let W = 0, H = 0, D = 0;
    return { g, fit(w, h) {
      const d = Math.min(2, window.devicePixelRatio || 1);
      if (w !== W || h !== H || d !== D) { W = w; H = h; D = d; c.width = Math.round(w * d); c.height = Math.round(h * d); }
      g.setTransform(d, 0, 0, d, 0, 0);
      g.clearRect(0, 0, w, h);
    } };
  }

  /* ── a detailed little city map for the magnifier ── */
  function mapSVG() {
    let s = 11;
    const r = () => (s = s * 16807 % 2147483647) / 2147483647;
    let grid = '', blocks = '', labels = '';
    for (let x = 0; x <= 400; x += 10) grid += `M${x} 0V300`;
    for (let y = 0; y <= 300; y += 10) grid += `M0 ${y}H400`;
    for (let x = 2; x < 400; x += 20) for (let y = 2; y < 300; y += 20) {
      if (r() < .3) continue;
      blocks += `<rect x="${x + 1}" y="${y + 1}" width="${(6 + r() * 11) | 0}" height="${(6 + r() * 11) | 0}" rx=".6"/>`;
    }
    ['Mill St', 'Harbor Rd', 'Elm Ave', 'Canal Way', 'Kiln Ln', 'North Pier', 'Old Town', 'Ferry Sq', 'Rue Basse',
      'Station', 'Market', 'Orchard', 'Linden Ct', 'Quay 7', 'Atelier', 'Gallery', 'Bridge St', 'Arsenal', 'Dock 3', 'Park Gate',
      'No. 12', 'No. 48', 'Glass Wks', 'Tannery']
      .forEach(n => { labels += `<text x="${(10 + r() * 350).toFixed(1)}" y="${(22 + r() * 262).toFixed(1)}">${n}</text>`; });
    const river = 'M-10 222C70 180 130 262 210 212S330 126 410 160';
    const roads = 'M0 92Q200 58 400 112M128 0Q160 150 112 300M268 0L300 300M0 34L400 270';
    const pin = (x, y, t) => `<circle cx="${x}" cy="${y}" r="4" fill="var(--accent)"/><circle cx="${x}" cy="${y}" r="1.4" fill="#fff"/>` +
      `<text x="${x + 6}" y="${y + 1.5}" font-size="3.6" fill="var(--accent)">${t}</text>`;
    return `<svg viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
<rect width="400" height="300" fill="#f3f0e7"/>
<path d="${grid}" stroke="#e2ded1" stroke-width=".4" fill="none"/>
<g fill="#dfdacb">${blocks}</g>
<path d="${river}" stroke="var(--accent-2)" stroke-opacity=".22" stroke-width="18" fill="none"/>
<path d="${river}" stroke="var(--accent-2)" stroke-opacity=".6" stroke-width=".5" stroke-dasharray="2 2" fill="none"/>
<g fill="none" stroke-linecap="round"><path d="${roads}" stroke="#16161a" stroke-width="3.2"/><path d="${roads}" stroke="#fff" stroke-width="1.6"/></g>
<path d="M60 60L128 78 200 150 300 140 340 240" stroke="var(--accent)" stroke-width="1.3" stroke-dasharray="3 2" fill="none"/>
<g font-family="ui-monospace, Consolas, monospace" font-size="4.2" fill="#16161a">${labels}
${pin(60, 60, '48.8566 N')}${pin(200, 150, 'MEET 14:30')}${pin(340, 240, 'END')}
<rect x="10" y="8" width="88" height="17" fill="#fff" stroke="#16161a" stroke-width=".5"/>
<text x="14" y="16" font-size="5.4" font-weight="700">SHEET 04 · CENTRE</text><text x="14" y="22" font-size="3.2" fill="#7a7972">scale 1:2500 · rev. 3 · grid 10 m</text>
<g transform="translate(374 32)" stroke="#16161a" stroke-width=".5" fill="none"><circle r="12"/><circle r="9" stroke-dasharray="1 1"/><path d="M0-10L2.6 0 0 10-2.6 0Z" fill="#16161a"/></g>
<text x="372.6" y="17" font-size="4">N</text>
<g transform="translate(12 282)"><rect width="60" height="3" fill="none" stroke="#16161a" stroke-width=".4"/><rect width="15" height="3"/><rect x="30" width="15" height="3"/>
<text y="9" font-size="3">0</text><text x="28" y="9" font-size="3">50</text><text x="56" y="9" font-size="3">100 m</text></g>
</g></svg>`;
  }

  VC.section({
    index: 4,
    items: [
      {
        name: 'Magnetic Button',
        hint: 'hover',
        setup(stage, ctx) {
          const root = mount(stage, 's4-mg', '<i class="s4-mg-field"></i><div class="s4-mg-btn"><span>Hover</span></div>');
          const [field, btn] = root.children, label = btn.firstChild;
          const p = pointer(stage, ctx, { path: wander(.42, .42, .9) });
          const a = spring(), b = spring(.09, .76);
          ctx.raf((t, dt) => {
            const dx = p.x - p.w / 2, dy = p.y - p.h / 2, near = p.on && Math.hypot(dx, dy) < p.h * .4;
            a.step(near ? dx * .38 : 0, near ? dy * .38 : 0, dt);
            b.step(near ? dx * .16 : 0, near ? dy * .16 : 0, dt);
            btn.style.transform = `translate(${a.x}px, ${a.y}px)`;
            label.style.transform = `translate(${b.x}px, ${b.y}px)`;
            field.classList.toggle('s4-on', near);
          });
        }
      },
      {
        name: '3D Tilt',
        hint: 'move',
        setup(stage, ctx) {
          const root = mount(stage, 's4-tilt', '<div class="s4-tilt-card"><i class="s4-tilt-chip"></i><i class="s4-tilt-orb"></i>' +
            '<i class="s4-tilt-line"></i><i class="s4-tilt-line s4-short"></i><i class="s4-tilt-sheen"></i></div>');
          const card = root.firstChild, M = 18;
          const p = pointer(stage, ctx, { path: wander(.4, .38, 1.1) });
          let rx = 0, ry = 0;
          ctx.raf((t, dt) => {
            const nx = p.on ? clamp(p.x / p.w * 2 - 1, -1, 1) : 0, ny = p.on ? clamp(p.y / p.h * 2 - 1, -1, 1) : 0, f = follow(.12, dt);
            ry = lerp(ry, nx * M, f); rx = lerp(rx, -ny * M, f);
            card.style.transform = `rotateX(${rx}deg) rotateY(${ry}deg)`;
            card.style.boxShadow = `${(-ry * .9).toFixed(1)}px ${(16 + rx * .9).toFixed(1)}px 32px rgba(22,22,26,.28)`;
            card.style.setProperty('--s4-sx', (50 + ry / M * 55).toFixed(1) + '%');
            card.style.setProperty('--s4-sy', (50 - rx / M * 55).toFixed(1) + '%');
          });
        }
      },
      {
        name: 'Hover Reveal',
        hint: 'hover',
        setup(stage, ctx) {
          const root = mount(stage, 's4-rv', '<div class="s4-rv-tile"><div class="s4-rv-img"><i></i></div>' +
            '<div class="s4-rv-info"><b></b><b></b><span>→</span></div></div>');
          const tile = root.firstChild;
          const p = pointer(stage, ctx, { path: sweep(.42, .5) });
          ctx.raf(() => tile.classList.toggle('s4-on', hit(box(tile, stage), p)));
        }
      },
      {
        name: 'Hover Lift',
        hint: 'hover',
        setup(stage, ctx) {
          const card = '<div class="s4-lift-card"><i></i><b></b><b></b></div>';
          const cards = [...mount(stage, 's4-lift', card + card + card).children];
          const p = pointer(stage, ctx, { path: sweep(.44, .52, .9) });
          ctx.raf(() => cards.forEach(c => c.classList.toggle('s4-on', hit(box(c, stage), p))));
        }
      },
      {
        name: 'Cursor Trail',
        hint: 'move',
        tone: 'dark',
        setup(stage, ctx) {
          const cv = canvas(stage), N = 34, pts = [];
          const p = pointer(stage, ctx, { path: wander(.36, .32, 2.6) });
          const A = [132, 246, 222], B = [38, 103, 190], BG = [18, 18, 21];
          const mixc = (u, v, k) => u.map((c, i) => Math.round(lerp(c, v[i], k))).join(',');
          const colors = Array.from({ length: N }, (_, i) => {
            const k = i / N;
            return `rgb(${k < .5 ? mixc(A, B, k * 2) : mixc(B, BG, (k - .5) * 2)})`;
          });
          ctx.raf((t, dt) => {
            cv.fit(p.w, p.h);
            const g = cv.g, f = follow(.32, dt);
            if (!pts.length) for (let i = 0; i < N; i++) pts.push({ x: p.x, y: p.y });
            pts[0].x = p.x; pts[0].y = p.y;
            for (let i = 1; i < N; i++) { pts[i].x = lerp(pts[i].x, pts[i - 1].x, f); pts[i].y = lerp(pts[i].y, pts[i - 1].y, f); }
            g.lineCap = 'round';
            for (let i = N - 1; i > 0; i--) {                         // tail first so the head sits on top
              const k = i / N;
              g.strokeStyle = colors[i];
              g.lineWidth = 9 * (1 - k) + .5;
              g.beginPath(); g.moveTo(pts[i].x, pts[i].y); g.lineTo(pts[i - 1].x, pts[i - 1].y); g.stroke();
            }
            if (p.on) { g.fillStyle = '#fff'; g.beginPath(); g.arc(p.x, p.y, 3, 0, 6.2832); g.fill(); }
          });
        }
      },
      {
        name: 'Custom Cursor',
        hint: 'hover',
        setup(stage, ctx) {
          const root = mount(stage, 's4-cc', '<p class="s4-cc-text">Hello,<br>world.</p>' +
            '<div class="s4-cc-row"><div class="s4-cc-btn">Buy</div><div class="s4-cc-img"></div></div>' +
            '<div class="s4-cc-cur"><span>View</span></div><i class="s4-cc-dot"></i>');
          const [text, row, cur, dot] = root.children, [btn, img] = row.children;
          const p = pointer(stage, ctx, { arrow: false, path: tour((w, h) =>
            [center(text, stage), center(btn, stage), center(img, stage), [w * .8, h * .2]], 900, 1100) });
          let cx = p.x, cy = p.y, mode = null;
          ctx.raf((t, dt) => {
            const m = hit(box(btn, stage), p, 3) ? 'btn' : hit(box(img, stage), p) ? 'img' : hit(box(text, stage), p) ? 'text' : '';
            if (m !== mode) root.dataset.mode = mode = m;
            const f = follow(.32, dt);
            cx = lerp(cx, p.x, f); cy = lerp(cy, p.y, f);
            cur.style.transform = `translate(${cx}px, ${cy}px) translate(-50%, -50%)`;
            dot.style.transform = `translate(${p.x}px, ${p.y}px) translate(-50%, -50%)`;
            root.classList.toggle('s4-off', !p.on);
          });
        }
      },
      {
        name: 'Image Magnifier',
        hint: 'move',
        setup(stage, ctx) {
          const svg = mapSVG(), Z = 2.6;                              // Z must match .s4-zm-in size (260cq)
          const root = mount(stage, 's4-zm', svg + '<div class="s4-zm-lens"><div class="s4-zm-in">' + svg + '</div></div>');
          const lens = root.lastChild, inner = lens.firstChild;
          const p = pointer(stage, ctx, { path: wander(.36, .32, .8) });
          ctx.raf(() => {
            const R = p.w * .19;
            lens.style.transform = `translate(${p.x - R}px, ${p.y - R}px)`;
            inner.style.transform = `translate(${R - p.x * Z}px, ${R - p.y * Z}px)`;
            lens.style.opacity = p.on ? 1 : 0;
          });
        }
      },
      {
        name: 'Ripple Effect',
        hint: 'click',
        setup(stage, ctx) {
          const root = mount(stage, 's4-rp', '<button type="button" class="s4-rp-btn"><span>Click</span></button>');
          const btn = root.firstChild, MOVE = 700, DWELL = 1000;
          const press = () => { btn.classList.add('s4-down'); setTimeout(() => btn.classList.remove('s4-down'), 160); };
          const drop = (host, cls, x, y, R, delay = 0) => {
            const w = host.appendChild(el('i', cls));
            w.style.cssText = `left:${x - R}px;top:${y - R}px;width:${2 * R}px;height:${2 * R}px;animation-delay:${delay}ms`;
            const kill = () => w.remove();
            w.addEventListener('animationend', kill);
            setTimeout(kill, 1600 + delay);
          };
          const wave = (x, y) => {
            const b = box(btn, stage);
            if (x > b.x && x < b.x + b.w && y > b.y && y < b.y + b.h) {
              const lx = x - b.x, ly = y - b.y;
              drop(btn, 's4-rp-wave', lx, ly, Math.hypot(Math.max(lx, b.w - lx), Math.max(ly, b.h - ly)));
              press();
            } else {
              const R = Math.min(p.w, p.h) * .3;
              drop(root, 's4-rp-ring', x, y, R); drop(root, 's4-rp-ring', x, y, R, 180);
            }
          };
          const p = pointer(stage, ctx, { path: tour((w, h) => [[w * .32, h * .52], [w * .66, h * .45], [w * .5, h * .57], [w * .84, h * .18]], MOVE, DWELL) });
          stage.addEventListener('pointerdown', e => { const r = stage.getBoundingClientRect(); wave(e.clientX - r.left, e.clientY - r.top); });
          btn.addEventListener('click', e => { if (!e.detail) wave(...center(btn, stage)); });
          let last = -1;
          ctx.raf(() => {
            if (!p.ghost) return;
            const k = Math.floor(p.gt / (MOVE + DWELL));
            if (k !== last && p.gt - k * (MOVE + DWELL) >= MOVE) { last = k; wave(p.x, p.y); p.press(); }
          });
        }
      },
      {
        name: 'Particle Trail',
        hint: 'move',
        tone: 'dark',
        setup(stage, ctx) {
          const cv = canvas(stage), P = [], COLORS = ['#3abfa9', '#84f6de', '#2667be', '#6ec6ff', '#ffffff'];
          const p = pointer(stage, ctx, { path: wander(.38, .34, 2.2) });
          let acc = 0, active = false;
          ctx.raf((t, dt) => {
            cv.fit(p.w, p.h);
            const g = cv.g, n = dt / 16.7, drag = Math.pow(.965, n);
            if (p.on) acc += active ? Math.min(Math.hypot(p.dx, p.dy), 80) * .55 : 8;
            active = p.on;
            for (; acc >= 1; acc--) {
              if (P.length > 420) { acc = 0; break; }
              const u = Math.random(), a = Math.random() * 6.2832, sp = .3 + Math.random() * 1.4;
              P.push({ x: p.x - p.dx * u, y: p.y - p.dy * u, vx: Math.cos(a) * sp + p.dx * .12, vy: Math.sin(a) * sp + p.dy * .12 - .4,
                life: 0, max: 700 + Math.random() * 900, size: 1 + Math.random() * 2.6, c: COLORS[Math.random() * COLORS.length | 0] });
            }
            g.globalCompositeOperation = 'lighter';
            for (let i = P.length; i--;) {
              const q = P[i];
              if ((q.life += dt) > q.max) { P.splice(i, 1); continue; }
              q.vx *= drag; q.vy = q.vy * drag + .035 * n;
              q.x += q.vx * n; q.y += q.vy * n;
              const k = 1 - q.life / q.max;
              g.globalAlpha = k; g.fillStyle = q.c;
              g.beginPath(); g.arc(q.x, q.y, q.size * (.4 + .6 * k), 0, 6.2832); g.fill();
            }
            g.globalAlpha = 1; g.globalCompositeOperation = 'source-over';
          });
        }
      },
      {
        name: 'Cursor-following Gradient',
        hint: 'move',
        tone: 'dark',
        setup(stage, ctx) {
          const root = mount(stage, 's4-gl', '<i class="s4-gl-b"></i><i class="s4-gl-a"></i><i class="s4-gl-dots"></i>');
          const [b, a] = root.children;
          const p = pointer(stage, ctx, { path: wander(.38, .34, 1.3) });
          let ax = p.x, ay = p.y, bx = p.x, by = p.y;
          ctx.raf((t, dt) => {
            const fa = follow(.06, dt), fb = follow(.028, dt);
            ax = lerp(ax, p.x, fa); ay = lerp(ay, p.y, fa);
            bx = lerp(bx, p.x, fb); by = lerp(by, p.y, fb);
            a.style.transform = `translate(${ax}px, ${ay}px) translate(-50%, -50%)`;
            b.style.transform = `translate(${bx}px, ${by}px) translate(-50%, -50%)`;
          });
        }
      },
      {
        name: 'Tooltip',
        hint: 'hover',
        setup(stage, ctx) {
          const ICONS = [['Edit', '<path d="M5 19h4L19.5 8.5l-4-4L5 15z"/>'],
            ['Copy', '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M15 9V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h3"/>'],
            ['Delete', '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 12.5h9l1-12.5"/>']];
          const root = mount(stage, 's4-tt', '<div class="s4-tt-row">' +
            ICONS.map(([, d]) => `<div class="s4-tt-btn"><svg viewBox="0 0 24 24" aria-hidden="true">${d}</svg></div>`).join('') +
            '</div><div class="s4-tt-tip"><span></span></div>');
          const btns = [...root.firstChild.children], tip = root.lastChild, label = tip.firstChild;
          const p = pointer(stage, ctx, { path: route((w, h) => {
            const c = btns.map(b => center(b, stage));
            return [[c[0][0], c[0][1] + 3, 1500], [c[1][0], c[1][1] + 3, 1000], [c[2][0], c[2][1] + 3, 1400], [w * .78, h * .82, 900]];
          }, 750) });
          let cur = -1, still = 0, warm = 0, shown = -1;
          const set = k => {
            if (k === shown) return;
            shown = k;
            tip.classList.toggle('s4-on', k >= 0);
            btns.forEach((b, i) => b.classList.toggle('s4-on', i === k));
            if (k < 0) return;                                         // fade out in place
            label.textContent = ICONS[k][0];
            const b = box(btns[k], stage), tw = label.offsetWidth, cx = b.x + b.w / 2;
            const x = clamp(cx, tw / 2 + 4, p.w - tw / 2 - 4);
            tip.style.transform = `translate(${x}px, ${b.y}px)`;
            tip.style.setProperty('--s4-ax', (cx - x).toFixed(1) + 'px');
          };
          ctx.raf((t, dt) => {
            const rest = ctx.reduced && !p.real && !p.manual;
            const k = rest ? 1 : btns.findIndex(b => hit(box(b, stage), p));
            if (k !== cur) { cur = k; still = 0; } else still += dt;
            if (k < 0) { warm -= dt; set(-1); }
            else if (still > 450 || warm > 0 || rest) { set(k); warm = 400; }   // once warm, neighbours show at once
          });
        }
      },
      {
        name: 'Hover Card',
        hint: 'hover',
        setup(stage, ctx) {
          const root = mount(stage, 's4-hc',
            '<div class="s4-hc-post s4-dim"><div class="s4-hc-head"><i class="s4-hc-av"></i><i class="s4-hc-bar"></i></div>' +
              '<i class="s4-hc-line"></i><i class="s4-hc-line s4-short"></i></div>' +
            '<div class="s4-hc-post s4-main"><div class="s4-hc-head"><span class="s4-hc-who"><i class="s4-hc-av"></i><b>Mira Chen</b></span>' +
              '<i class="s4-hc-bar"></i></div><i class="s4-hc-line"></i><i class="s4-hc-line s4-short"></i></div>' +
            '<div class="s4-hc-card"><div class="s4-hc-top"><i class="s4-hc-av"></i><div><b></b><b></b></div></div>' +
              '<i class="s4-hc-line"></i><div class="s4-hc-foot"><i class="s4-hc-bar"></i><span class="s4-hc-btn">Follow</span></div></div>');
          const who = root.querySelector('.s4-hc-who'), card = root.querySelector('.s4-hc-card'), btn = root.querySelector('.s4-hc-btn');
          const p = pointer(stage, ctx, { path: route((w, h) => {
            const [wx, wy] = center(who, stage), b = box(btn, stage);
            return [[wx, wy + 2, 2000], [b.x + b.w * .45, b.y + b.h * .6, 1300], [w * .84, h * .9, 1500]];
          }, 850) });
          let over = 0, away = 0, open = false;
          ctx.raf((t, dt) => {
            const onWho = hit(box(who, stage), p, 2), onCard = open && hit(box(card, stage), p, 4);
            over = onWho ? over + dt : 0;
            away = onWho || onCard ? 0 : away + dt;
            const next = (ctx.reduced && !p.real && !p.manual) || (open ? away < 280 : over > 380);   // open after a pause, close after a grace period
            if (next !== open) { open = next; card.classList.toggle('s4-on', open); }
            who.classList.toggle('s4-on', onWho || open);
            btn.classList.toggle('s4-on', open && hit(box(btn, stage), p));
          });
        }
      },
      {
        name: 'Context Menu',
        hint: 'right-click',
        setup(stage, ctx) {
          const root = mount(stage, 's4-cm',
            '<button type="button" class="s4-cm-trigger" aria-label="Open context menu" aria-haspopup="menu" aria-expanded="false"></button>' +
            '<div class="s4-cm-menu" role="menu" aria-label="Example actions">' +
              '<button type="button" role="menuitem" tabindex="-1" class="s4-cm-item">Copy<kbd>⌘C</kbd></button>' +
              '<button type="button" role="menuitem" tabindex="-1" class="s4-cm-item">Paste<kbd>⌘V</kbd></button>' +
              '<button type="button" role="menuitem" tabindex="-1" class="s4-cm-item">Rename</button><hr>' +
              '<button type="button" role="menuitem" tabindex="-1" class="s4-cm-item s4-warn">Delete</button></div>');
          const [trigger, menu] = root.children, items = [...menu.querySelectorAll('.s4-cm-item')];
          let open = false, token = 0, aim = [0, 0], fired = -1;
          const show = (x, y) => {
            const W = menu.offsetWidth, H = menu.offsetHeight, w = stage.clientWidth, h = stage.clientHeight;
            const left = x + W > w - 4 ? Math.max(4, x - W) : x, top = y + H > h - 4 ? Math.max(4, y - H) : y;   // flip to stay inside
            menu.style.left = left + 'px'; menu.style.top = top + 'px';
            menu.style.transformOrigin = `${x - left}px ${y - top}px`;
            items.forEach(it => it.classList.remove('s4-on'));
            token++; open = true;
            trigger.setAttribute('aria-expanded', 'true');
            menu.classList.remove('s4-on'); void menu.offsetWidth; menu.classList.add('s4-on');   // restart the pop
            aim = center(items[2], stage);
          };
          const close = picked => {
            if (!open) return;
            open = false;
            trigger.setAttribute('aria-expanded', 'false');
            if (menu.contains(document.activeElement)) trigger.focus();
            const tk = token;
            setTimeout(() => { if (tk === token) menu.classList.remove('s4-on'); }, picked ? 120 : 0);
          };
          const atPointer = e => {
            const r = stage.getBoundingClientRect();
            trigger.focus();
            show(e.clientX - r.left, e.clientY - r.top);
          };
          const atCenter = () => show(stage.clientWidth / 2, stage.clientHeight / 2);
          root.addEventListener('contextmenu', e => { e.preventDefault(); atPointer(e); });
          trigger.addEventListener('click', e => {
            if (!e.detail) { atCenter(); items[0].focus(); }
            else if (open) close(false);
            else atPointer(e);
          });
          menu.addEventListener('click', e => { if (e.target.closest('button')) close(true); });
          root.addEventListener('focusout', e => { if (!root.contains(e.relatedTarget)) close(false); });
          root.addEventListener('keydown', e => {
            const i = items.indexOf(document.activeElement);
            if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
              atCenter(); items[0].focus();
            } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
              if (!open) atCenter();
              const next = e.key === 'ArrowDown' ? i + 1 : (i < 0 ? -1 : i - 1);
              items[(next + items.length) % items.length].focus();
            } else if (open && e.key === 'Escape') close(false);
            else return;
            e.preventDefault();
          });
          const f = route((w, h) => [[w * .26, h * .22, 1400], [aim[0], aim[1], 900], [w * .72, h * .4, 1500], [w * .3, h * .84, 800]], 800);
          const acts = [[0, () => show(p.x, p.y)], [350, () => close(true)], [0, () => show(p.x, p.y)], [150, () => close(false)]];
          const p = pointer(stage, ctx, { path: f });
          if (ctx.reduced) show(p.w * .3, p.h * .24);
          ctx.raf(() => {
            if (p.ghost && f.at && f.n !== fired && f.d >= acts[f.k][0]) { fired = f.n; acts[f.k][1](); p.press(); }
            if (!open) return;
            const focused = menu.querySelector(':focus-visible');
            items.forEach(it => it.classList.toggle('s4-on', focused ? it === focused : hit(box(it, stage), p)));
          });
        }
      },
      {
        name: 'Focus Ring',
        hint: 'tab',
        setup(stage, ctx) {
          const root = mount(stage, 's4-fr', '<div class="s4-fr-form">' +
            '<input class="s4-fr-in" type="text" placeholder="Email" aria-label="Email" autocomplete="off" spellcheck="false">' +
            '<button class="s4-fr-chk" type="button" role="checkbox" aria-checked="false" aria-label="Remember me"><i></i><b></b></button>' +
            '<div class="s4-fr-row"><button class="s4-fr-btn" type="button">Cancel</button><button class="s4-fr-btn s4-main" type="button">Save</button></div>' +
            '</div><i class="s4-fr-ring"></i><kbd class="s4-fr-key">Tab</kbd>');
          const ctls = [...root.querySelectorAll('input, button')], ring = root.querySelector('.s4-fr-ring'), key = root.querySelector('.s4-fr-key');
          const chk = ctls[1];
          chk.addEventListener('click', () => chk.setAttribute('aria-checked', String(chk.getAttribute('aria-checked') !== 'true')));
          let k = ctx.reduced ? 1 : 0, focused = false, real = null, hover = false, idle = HOLD + 1, acc = 0, placed, size = '';
          const tap = () => { key.classList.add('s4-on'); setTimeout(() => key.classList.remove('s4-on'), 160); };
          const place = e => {
            placed = e;
            ring.classList.toggle('s4-on', Boolean(e));
            if (!e) return;
            const b = box(e, stage), o = 4, r = parseFloat(getComputedStyle(e).borderTopLeftRadius) || 0;
            ring.style.transform = `translate(${b.x - o}px, ${b.y - o}px)`;
            ring.style.width = b.w + 2 * o + 'px'; ring.style.height = b.h + 2 * o + 'px';
            ring.style.borderRadius = Math.min(r, b.h / 2) + o + 'px';
          };
          root.addEventListener('focusin', e => {                      // follow real keyboard focus; mouse focus shows no ring
            let vis = true;
            try { vis = e.target.matches(':focus-visible'); } catch (err) { /* old browser */ }
            focused = true; real = vis ? e.target : null;
            if (vis) tap();
          });
          root.addEventListener('focusout', e => { if (!root.contains(e.relatedTarget)) { focused = false; real = null; idle = 0; } });
          stage.addEventListener('pointerenter', () => { hover = true; });
          stage.addEventListener('pointerleave', () => { hover = false; idle = 0; });
          ctx.raf((t, dt) => {
            const s = stage.clientWidth + 'x' + stage.clientHeight;
            if (s !== size) { size = s; placed = undefined; }        // re-measure after resize
            idle += dt;
            if (!focused && !hover && !ctx.reduced && idle > HOLD && (acc += dt) > 1100) {
              acc = 0; k = (k + 1) % ctls.length; tap();
            }
            const target = focused ? real : ctls[k];
            if (target !== placed) {
              place(target);
              if (!ctx.reduced && !ring.classList.contains('s4-ready')) requestAnimationFrame(() => ring.classList.add('s4-ready'));
            }
          });
        }
      },
      {
        name: 'Marquee Selection',
        hint: 'drag',
        setup(stage, ctx) {
          const root = mount(stage, 's4-mq', '<div class="s4-mq-grid" role="group" aria-label="Use the arrow keys to move and Shift plus arrows to select a rectangle.">' +
            '<button type="button" tabindex="-1" aria-pressed="false"></button>'.repeat(24) + '</div><div class="s4-mq-box"></div>');
          const tiles = [...root.firstChild.children], sel = root.lastChild;
          tiles.forEach((tile, i) => tile.setAttribute('aria-label', `Row ${1 + Math.floor(i / 6)}, column ${1 + i % 6}`));
          tiles[0].tabIndex = 0;
          const select = (tile, on) => {
            if (tile.classList.contains('s4-on') === on) return;
            tile.classList.toggle('s4-on', on);
            tile.setAttribute('aria-pressed', String(on));
          };
          let boxes = [], size = '', drag = null, fired = -1, rest = '';
          const paint = () => {
            const s = stage.clientWidth + 'x' + stage.clientHeight;
            if (s !== size) { size = s; boxes = tiles.map(e => box(e, stage)); }
            const l = Math.min(drag.x0, drag.x1), t = Math.min(drag.y0, drag.y1), r = Math.max(drag.x0, drag.x1), b = Math.max(drag.y0, drag.y1);
            sel.style.transform = `translate(${l}px, ${t}px)`;
            sel.style.width = r - l + 'px'; sel.style.height = b - t + 'px';
            boxes.forEach((q, i) => select(tiles[i], q.x < r && q.x + q.w > l && q.y < b && q.y + q.h > t));
          };
          const start = (x0, y0, who, x1 = x0, y1 = y0) => {
            drag = { x0, y0, x1, y1, who };
            sel.classList.toggle('s4-on', who !== 'keys');
            paint();
          };
          const end = () => {
            if (!drag) return;
            if (Math.hypot(drag.x1 - drag.x0, drag.y1 - drag.y0) < 3) tiles.forEach(e => select(e, false));   // a plain click clears
            drag = null; sel.classList.remove('s4-on');
          };
          let anchor = tiles[0];
          root.addEventListener('keydown', e => {
            const i = tiles.indexOf(e.target);
            if (i < 0 || !e.key.startsWith('Arrow')) return;
            e.preventDefault();
            const col = i % 6, row = Math.floor(i / 6);
            const x = clamp(col + (e.key === 'ArrowRight') - (e.key === 'ArrowLeft'), 0, 5);
            const y = clamp(row + (e.key === 'ArrowDown') - (e.key === 'ArrowUp'), 0, 3);
            const next = tiles[y * 6 + x];
            e.target.tabIndex = -1; next.tabIndex = 0; next.focus();
            if (!e.shiftKey) { anchor = next; return; }
            start(...center(anchor, stage), 'keys', ...center(next, stage));
            drag = null;
          });
          root.addEventListener('click', e => {
            if (!tiles.includes(e.target)) return;
            anchor = e.target;
            select(anchor, !anchor.classList.contains('s4-on'));
            sel.classList.remove('s4-on');
          });
          const local = e => { const r = stage.getBoundingClientRect(); return [clamp(e.clientX - r.left, 0, p.w), clamp(e.clientY - r.top, 0, p.h)]; };
          root.addEventListener('pointerdown', e => {
            if (e.button !== 0) return;
            e.preventDefault();
            try { root.setPointerCapture(e.pointerId); } catch (err) { /* synthetic pointer */ }
            start(...local(e), 'real');
          });
          root.addEventListener('pointermove', e => { if (drag && drag.who === 'real') { [drag.x1, drag.y1] = local(e); paint(); } });
          const up = () => { if (drag && drag.who === 'real') end(); };
          ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(n => root.addEventListener(n, up));
          const f = route((w, h) => [[w * .07, h * .09, 300], [w * .6, h * .6, 1400, 1300], [w * .94, h * .92, 300], [w * .42, h * .38, 1400, 1300]], 900);
          const p = pointer(stage, ctx, { path: f });
          ctx.raf(() => {
            if (ctx.reduced && !p.manual && !drag && rest !== p.w + 'x' + p.h) {    // static: one finished selection
              rest = p.w + 'x' + p.h;
              start(p.w * .07, p.h * .09, 'still', p.w * .6, p.h * .6);
              drag = null;
            }
            if (drag && drag.who === 'ghost') {
              if (p.ghost) { drag.x1 = p.x; drag.y1 = p.y; paint(); } else end();
            }
            if (p.ghost && f.at && f.n !== fired) {
              fired = f.n;
              if (f.k % 2 === 0) { if (!drag) start(p.x, p.y, 'ghost'); } else if (drag && drag.who === 'ghost') end();
              p.press();
            }
          });
        }
      }
    ]
  });
})();
