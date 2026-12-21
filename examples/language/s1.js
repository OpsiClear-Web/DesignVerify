/* Chapter 01 · Visual Style */
(() => {
  const { el, clamp, lerp } = VC;

  // Pointer position as 0..1 fractions of the stage box.
  const rel = (stage, e) => {
    const r = stage.getBoundingClientRect();
    return { x: clamp((e.clientX - r.left) / (r.width || 1), 0, 1), y: clamp((e.clientY - r.top) / (r.height || 1), 0, 1) };
  };

  // A simple "photo": sky, sun, two mountain layers. Optional SVG filter id wraps the scene.
  const scene = (id, c, filter) => `<svg class="s1-fill" viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${c[0]}"/><stop offset="1" stop-color="${c[1]}"/></linearGradient>${filter || ''}</defs>
    <g${filter ? ` filter="url(#${id}-f)"` : ''}>
      <rect width="400" height="300" fill="url(#${id})"/>
      <circle cx="268" cy="146" r="40" fill="${c[2]}"/>
      <path d="M0 205 L70 140 L118 176 L190 104 L262 182 L312 150 L400 198 V300 H0Z" fill="${c[3]}"/>
      <path d="M0 244 Q100 206 200 238 T400 230 V300 H0Z" fill="${c[4]}"/>
    </g></svg>`;

  // A small control panel (knob, switch, indicator light); skeuomorphic and flat versions share the markup.
  const panel = (stage, p, extra) => {
    const w = el('div', `s1-fill s1-${p}`, `<button class="s1-${p}-plate" aria-label="Panel power" aria-pressed="false">${extra}
      <span class="s1-${p}-knob"><i></i></span><span class="s1-${p}-switch"><i></i></span><span class="s1-${p}-led"></span></button>`);
    stage.append(w);
    const b = w.firstElementChild;
    b.addEventListener('click', () => b.setAttribute('aria-pressed', String(w.classList.toggle('is-on'))));
    return w;
  };

  VC.section({
    index: 1,
    items: [
      {
        name: 'Bento Grid',
        hint: 'hover',
        setup(stage, ctx) {
          const g = el('div', 's1-fill s1-bento', `
            <div class="s1-tile s1-t-a" style="--i:0"><i class="s1-bar" style="width:40%"></i><i class="s1-bar" style="width:26%;opacity:.4"></i><i class="s1-t-orb"></i></div>
            <div class="s1-tile s1-t-b" style="--i:1"><i class="s1-dot"></i><i class="s1-bar" style="width:46%"></i></div>
            <div class="s1-tile s1-t-c" style="--i:2"><i class="s1-ring"></i></div>
            <div class="s1-tile s1-t-d" style="--i:3"><i class="s1-dot"></i><i class="s1-dot"></i><i class="s1-dot"></i></div>
            <div class="s1-tile s1-t-e" style="--i:4">${[40, 70, 52, 88, 64, 30].map(h => `<i style="height:${h}%"></i>`).join('')}</div>`);
          if (!ctx.reduced) g.classList.add('is-in');
          stage.append(g);
        },
      },
      {
        name: 'Glassmorphism',
        hint: 'hover',
        setup(stage) {
          const w = el('div', 's1-fill s1-glass', `
            <i class="s1-blob s1-blob-1"></i><i class="s1-blob s1-blob-2"></i><i class="s1-blob s1-blob-3"></i>
            <div class="s1-glass-card"><i class="s1-dot"></i><i class="s1-bar" style="width:55%"></i><i class="s1-bar" style="width:35%"></i></div>`);
          stage.append(w);
          const card = w.querySelector('.s1-glass-card');
          stage.addEventListener('pointermove', e => {
            const p = rel(stage, e);
            card.style.setProperty('--px', ((p.x - .5) * 16).toFixed(2) + 'cqw');
            card.style.setProperty('--py', ((p.y - .5) * 12).toFixed(2) + 'cqh');
          });
          stage.addEventListener('pointerleave', () => { card.style.setProperty('--px', '0cqw'); card.style.setProperty('--py', '0cqh'); });
        },
      },
      {
        name: 'Neumorphism',
        hint: 'click',
        setup(stage) {
          const w = el('div', 's1-fill s1-neu', `
            <button class="s1-neu-btn" aria-label="Power button" aria-pressed="false"><i></i></button>
            <button class="s1-neu-track" aria-label="Power switch" aria-pressed="false"><i></i></button>`);
          stage.append(w);
          w.addEventListener('click', e => {
            if (!e.target.closest('button')) return;
            const on = w.classList.toggle('is-on');
            for (const button of w.children) button.setAttribute('aria-pressed', on);
          });
        },
      },
      {
        name: 'Claymorphism',
        hint: 'hover',
        setup(stage) {
          stage.append(el('div', 's1-fill s1-clay', `
            <div class="s1-clay-o s1-clay-card"><i class="s1-clay-o s1-clay-avatar"></i><i class="s1-clay-o s1-clay-pill"></i></div>
            <i class="s1-clay-o s1-clay-ball"></i>
            <i class="s1-clay-o s1-clay-cube"></i>`));
        },
      },
      {
        name: 'Neobrutalism',
        hint: 'click',
        setup(stage) {
          const w = el('div', 's1-fill s1-nb', `
            <div class="s1-nb-card">
              <div class="s1-nb-row"><i class="s1-nb-avatar"></i><span><i class="s1-nb-bar" style="width:80%"></i><i class="s1-nb-bar" style="width:50%"></i></span></div>
              <button class="s1-nb-btn" aria-label="Press into shadow" aria-pressed="false"></button>
              <i class="s1-nb-sticker"></i>
            </div>`);
          stage.append(w);
          const button = w.querySelector('button');
          button.addEventListener('click', () => {
            button.setAttribute('aria-pressed', button.getAttribute('aria-pressed') !== 'true');
          });
        },
      },
      {
        name: 'Mesh Gradient',
        hint: 'hover',
        setup(stage, ctx) {
          const m = el('div', 's1-fill');
          stage.append(m);
          const P = [['#ff4f1f', .22, .28], ['#2b50ff', .82, .24], ['#ffb84d', .78, .86], ['#ff7eb6', .2, .84], ['#8a5cff', .52, .5]];
          const pos = P.map(p => ({ x: p[1], y: p[2] }));
          let ptr = null;
          const paint = () => {
            m.style.background = P.map((p, i) =>
              `radial-gradient(ellipse 62% 72% at ${(pos[i].x * 100).toFixed(1)}% ${(pos[i].y * 100).toFixed(1)}%, ${p[0]} 0%, ${p[0]}00 100%)`
            ).join(',') + ', #f6dfe0';
          };
          stage.addEventListener('pointermove', e => { ptr = rel(stage, e); if (ctx.reduced) { pos[4] = ptr; paint(); } });
          stage.addEventListener('pointerleave', () => { ptr = null; });
          paint();
          if (ctx.reduced) return;
          ctx.raf(t => {
            P.forEach((p, i) => {
              let x = p[1] + .12 * Math.sin(t / (2300 + i * 410) + i * 1.7);
              let y = p[2] + .12 * Math.cos(t / (2700 + i * 370) + i * 2.3);
              if (i === 4 && ptr) { x = ptr.x; y = ptr.y; }
              pos[i].x = lerp(pos[i].x, x, .08);
              pos[i].y = lerp(pos[i].y, y, .08);
            });
            paint();
          });
        },
      },
      {
        name: 'Aurora Gradient',
        tone: 'dark',
        setup(stage) {
          stage.append(el('div', 's1-fill s1-aurora', '<i class="s1-aurora-a"></i><i class="s1-aurora-b"></i>'));
        },
      },
      {
        name: 'Film Grain',
        hint: 'click',
        tone: 'dark',
        setup(stage) {
          const noise = `<svg xmlns='http://www.w3.org/2000/svg' width='180' height='180'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='3' stitchTiles='stitch'/><feColorMatrix type='saturate' values='0'/></filter><rect width='100%' height='100%' filter='url(#n)'/></svg>`;
          const w = el('button', 's1-fill s1-film', scene('s1-sky-film', ['#2a2145', '#f0955a', '#ffe1b0', '#5a3a5f', '#22172b']) + '<i class="s1-film-grain"></i><i class="s1-film-vig"></i>');
          w.setAttribute('aria-label', 'Film grain');
          w.setAttribute('aria-pressed', 'true');
          w.addEventListener('click', () => {
            w.setAttribute('aria-pressed', w.getAttribute('aria-pressed') !== 'true');
          });
          stage.append(w);
          w.querySelector('.s1-film-grain').style.backgroundImage = `url("data:image/svg+xml,${encodeURIComponent(noise)}")`;
        },
      },
      {
        name: 'Halftone',
        hint: 'hover',
        setup(stage, ctx) {
          const cv = el('canvas', 's1-fill s1-canvas');
          stage.append(cv);
          const g = cv.getContext('2d');
          let W = 1, H = 1, hover = false;
          const L = { x: .3, y: .22 }, T = { x: .3, y: .22 };

          function draw() {
            g.clearRect(0, 0, W, H);
            g.fillStyle = '#16161a';
            g.beginPath();
            const s = W / 42, cx = W * .54, cy = H * .44, R = Math.min(W, H) * .3;
            let lx = L.x * W - cx, ly = L.y * H - cy, lz = R * 1.3;
            const ln = Math.hypot(lx, ly, lz); lx /= ln; ly /= ln; lz /= ln;
            const ca = Math.SQRT1_2, n = Math.ceil(Math.hypot(W, H) / s / 2) + 1;
            for (let i = -n; i <= n; i++) for (let j = -n; j <= n; j++) {
              const x = W / 2 + (i - j) * ca * s, y = H / 2 + (i + j) * ca * s;
              if (x < -s || y < -s || x > W + s || y > H + s) continue;
              const dx = (x - cx) / R, dy = (y - cy) / R, r2 = dx * dx + dy * dy;
              let d;
              if (r2 < 1) {
                d = 1 - .8 * Math.max(0, dx * lx + dy * ly + Math.sqrt(1 - r2) * lz);
              } else {
                d = .015 + .06 * (y / H);
                const sx = (x - (cx - lx * R * .9)) / (R * 1.15), sy = (y - (cy + R * .98)) / (R * .26), sr = sx * sx + sy * sy;
                if (sr < 1) d = Math.max(d, .6 * (1 - sr));
              }
              const rad = s * .6 * Math.sqrt(d);
              if (rad > .4) { g.moveTo(x + rad, y); g.arc(x, y, rad, 0, Math.PI * 2); }
            }
            g.fill();
          }
          function resize() {
            const r = stage.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
            W = cv.width = Math.max(1, Math.round(r.width * dpr));
            H = cv.height = Math.max(1, Math.round(r.height * dpr));
            draw();
          }
          new ResizeObserver(resize).observe(stage);
          resize();

          stage.addEventListener('pointermove', e => {
            hover = true; Object.assign(T, rel(stage, e));
            if (ctx.reduced) { Object.assign(L, T); draw(); }
          });
          stage.addEventListener('pointerleave', () => { hover = false; });
          if (ctx.reduced) return;
          ctx.raf(t => {
            if (!hover) { T.x = .54 + .34 * Math.cos(t / 1500); T.y = .3 + .2 * Math.sin(t / 1500); }
            L.x = lerp(L.x, T.x, .1); L.y = lerp(L.y, T.y, .1);
            draw();
          });
        },
      },
      {
        name: 'Duotone',
        hint: 'hover',
        setup(stage) {
          const day = ['#2f7fd8', '#d8eeff', '#fff4b8', '#3f8f6b', '#123528'];
          // luminance (with a contrast boost) mapped from deep blue shadows to orange highlights
          const lum = '.28 .86 .09 0 -.12';
          const filter = `<filter id="s1-sky-duo-f" color-interpolation-filters="sRGB">
            <feColorMatrix type="matrix" values="${lum} ${lum} ${lum} 0 0 0 1 0"/>
            <feComponentTransfer><feFuncR type="table" tableValues=".10 1"/><feFuncG type="table" tableValues=".12 .52"/><feFuncB type="table" tableValues=".55 .30"/></feComponentTransfer></filter>`;
          const w = el('div', 's1-fill s1-duo', scene('s1-sky-orig', day) +
            `<div class="s1-fill s1-duo-top">${scene('s1-sky-duo', day, filter)}</div><i class="s1-duo-line"></i>`);
          stage.append(w);
          stage.addEventListener('pointermove', e => {
            w.classList.add('is-hover');
            w.style.setProperty('--x', (rel(stage, e).x * 100).toFixed(1) + '%');
          });
          stage.addEventListener('pointerleave', () => { w.classList.remove('is-hover'); w.style.setProperty('--x', '0%'); });
        },
      },
      {
        name: 'Skeuomorphism',
        hint: 'click',
        setup(stage) {
          const grain = `<svg xmlns='http://www.w3.org/2000/svg' width='140' height='140'><filter id='s1-n'><feTurbulence type='fractalNoise' baseFrequency='.8' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 1.3 0 0 0 -.45'/></filter><rect width='100%' height='100%' filter='url(#s1-n)'/></svg>`;
          const screws = [['left', 'top', 20], ['right', 'top', 75], ['left', 'bottom', 110], ['right', 'bottom', 160]]
            .map(([h, v, a]) => `<i class="s1-sk-screw" style="${h}:2.2cqw;${v}:2.2cqw;--a:${a}deg"></i>`).join('');
          const w = panel(stage, 'sk', screws);
          w.style.setProperty('--s1-grain', `url("data:image/svg+xml,${encodeURIComponent(grain)}")`);
        },
      },
      {
        name: 'Flat Design',
        hint: 'click',
        setup(stage) { panel(stage, 'ft', ''); },
      },
      {
        name: 'Dark Mode',
        hint: 'click',
        setup(stage, ctx) {
          const w = el('div', 's1-fill s1-dm', `
            <div class="s1-dm-app">
              <div class="s1-dm-top"><i class="s1-dm-logo"></i><button class="s1-dm-tog" aria-label="Dark mode" aria-pressed="false"><i></i></button></div>
              <div class="s1-dm-card"><i class="s1-dm-av"></i><span><i class="s1-bar" style="width:72%"></i><i class="s1-bar" style="width:44%;opacity:.35"></i></span></div>
              <div class="s1-dm-card s1-dm-chart">${[46, 70, 38, 92, 60, 78].map(h => `<i style="height:${h}%"></i>`).join('')}</div>
            </div>`);
          stage.append(w);
          const btn = w.querySelector('.s1-dm-tog');
          let acc = 0, hover = false, manual = false;
          const flip = () => { btn.setAttribute('aria-pressed', w.classList.toggle('is-dark')); acc = 0; };
          stage.addEventListener('click', () => { manual = true; flip(); });
          stage.addEventListener('pointerenter', () => { hover = true; });
          stage.addEventListener('pointerleave', () => { hover = false; });
          if (ctx.reduced) return;
          ctx.raf((t, dt) => { if (!manual && !hover && (acc += dt) > 3200) flip(); });
        },
      },
      {
        name: 'Isometric',
        setup(stage, ctx) {
          const S = 26, CX = S * Math.cos(Math.PI / 6);
          const P = (x, y, z) => `${((x - y) * CX).toFixed(1)},${((x + y) * S / 2 - z * S).toFixed(1)}`;
          const poly = (pts, fill) => `<polygon points="${pts.map(p => P(...p)).join(' ')}" style="fill:${fill};stroke:${fill}"/>`;
          const T = { n: ['#fbfaf7', '#dcd9d0', '#bab5a9'], a: ['#ff9370', '#ff4f1f', '#c4380f'], b: ['#8a9cff', '#2b50ff', '#1b33b0'] };
          const cube = (x, y, z, c) => {
            const [t, l, r] = T[c];
            return poly([[x, y, z + 1], [x + 1, y, z + 1], [x + 1, y + 1, z + 1], [x, y + 1, z + 1]], t) +
              poly([[x, y + 1, z], [x + 1, y + 1, z], [x + 1, y + 1, z + 1], [x, y + 1, z + 1]], l) +
              poly([[x + 1, y, z], [x + 1, y + 1, z], [x + 1, y + 1, z + 1], [x + 1, y, z + 1]], r);
          };
          let tiles = '';
          for (let i = 0; i < 5; i++) for (let j = 0; j < 5; j++) {
            tiles += `<polygon class="s1-iso-tile" points="${[[i, j, 0], [i + 1, j, 0], [i + 1, j + 1, 0], [i, j + 1, 0]].map(p => P(...p)).join(' ')}"/>`;
          }
          const stack = [[0, 0, 0, 'n'], [0, 0, 1, 'n'], [0, 0, 2, 'a'], [1, 0, 0, 'n'], [1, 0, 1, 'n'], [2, 0, 0, 'n'],
            [0, 1, 0, 'n'], [0, 1, 1, 'n'], [0, 2, 0, 'n'], [1, 1, 0, 'n']].sort((p, q) => (p[0] + p[1] + p[2]) - (q[0] + q[1] + q[2]));
          const blocks = stack.map((c, i) => `<g class="s1-iso-c" style="--i:${i}">${cube(...c)}</g>`).join('');
          const shadow = `<polygon class="s1-iso-shadow" points="${[[4.12, 1.12, 0], [4.88, 1.12, 0], [4.88, 1.88, 0], [4.12, 1.88, 0]].map(p => P(...p)).join(' ')}"/>`;
          const float = `<g class="s1-iso-c" style="--i:${stack.length}"><g class="s1-iso-float">${cube(4, 1, 1.4, 'b')}</g></g>`;
          const w = el('div', 's1-fill s1-iso', `<svg class="s1-fill" viewBox="-160 -100 320 240" aria-hidden="true">${tiles}${shadow}${blocks}${float}</svg>`);
          if (!ctx.reduced) w.classList.add('is-in');
          stage.append(w);
        },
      },
      {
        name: 'Pixel Art',
        tone: 'dark',
        setup(stage) {
          const W = 32, H = 24, X = 8, Y = 8;
          const C = { k: '#16161a', g: '#4cc96a', d: '#2f9e50', h: '#d4f7d9', p: '#ff8fa3', w: '#f3f2ee', y: '#ffd23f',
            s: '#1e1b3a', G: '#3d8a5a', D: '#5a3e30', E: '#46302a' };
          const A = ['......kkkk......', '....kkggggkk....', '...kggggggggk...', '..kggggggggggk..', '.kggggggggggggk.', '.kggggggggggggk.',
            'kggggggggggggggk', 'kggggggggggggggk', 'kggggggggggggggk', 'kggggggggggggggk', '.kddddddddddddk.', '..kkkkkkkkkkkk..'];
          const B = ['................', '.....kkkkkk.....', '...kkggggggkk...', '..kggggggggggk..', '.kggggggggggggk.', 'kggggggggggggggk',
            'kggggggggggggggk', 'kggggggggggggggk', 'kggggggggggggggk', 'kggggggggggggggk', 'kddddddddddddddk', '.kkkkkkkkkkkkkk.'];
          const feats = dy => [['h', 4, 3], ['h', 5, 3], ['h', 3, 4], ['h', 3, 5], ['k', 5, 6], ['k', 5, 7], ['k', 10, 6], ['k', 10, 7],
            ['p', 3, 8], ['p', 12, 8], ['k', 7, 8], ['k', 8, 8]].map(([c, x, y]) => [c, x, y + dy]);
          const bg = [['w', 2, 3], ['w', 7, 6], ['w', 13, 2], ['w', 20, 4], ['w', 27, 2], ['w', 29, 10], ['w', 3, 14], ['y', 25, 7],
            ['G', 2, 19], ['G', 5, 19], ['G', 26, 19], ['G', 30, 19], ['E', 3, 22], ['E', 11, 21], ['E', 17, 23], ['E', 24, 22], ['E', 29, 21], ['E', 7, 23]];
          const frame = (rows, dy, cls) => {
            const cv = el('canvas', 's1-px-cv ' + cls);
            cv.width = W; cv.height = H;
            const g = cv.getContext('2d');
            g.fillStyle = C.s; g.fillRect(0, 0, W, H);
            g.fillStyle = C.G; g.fillRect(0, 20, W, 1);
            g.fillStyle = C.D; g.fillRect(0, 21, W, 3);
            const put = (c, x, y) => { g.fillStyle = C[c]; g.fillRect(x, y, 1, 1); };
            bg.forEach(([c, x, y]) => put(c, x, y));
            rows.forEach((r, y) => [...r].forEach((c, x) => { if (c !== '.') put(c, X + x, Y + y); }));
            feats(dy).forEach(([c, x, y]) => put(c, X + x, Y + y));
            return cv;
          };
          const w = el('div', 's1-fill s1-px');
          w.append(frame(A, 0, 's1-px-a'), frame(B, 1, 's1-px-b'));
          stage.append(w);
        },
      },
      {
        name: 'Monochrome',
        hint: 'hover',
        setup(stage) {
          const w = el('div', 's1-fill s1-mono', `<svg class="s1-fill" viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
            <rect class="s1-mono-0" width="400" height="300"/>
            <circle class="s1-mono-sun" cx="282" cy="96" r="44"/>
            <path class="s1-mono-1" d="M0 178 L48 150 L96 166 L150 120 L206 160 L250 138 L300 168 L352 128 L400 150 V300 H0Z"/>
            <path class="s1-mono-2" d="M0 210 Q60 172 120 196 T240 190 T400 186 V300 H0Z"/>
            <path class="s1-mono-3" d="M0 240 Q90 206 180 232 T400 222 V300 H0Z"/>
            <path class="s1-mono-4" d="M0 272 Q120 250 230 268 T400 262 V300 H0Z"/>
            <path class="s1-mono-bird" d="M112 84 q7 -7 14 0 q7 -7 14 0 M150 66 q5 -5 10 0 q5 -5 10 0"/>
          </svg>`);
          stage.append(w);
          stage.addEventListener('pointermove', e => w.style.setProperty('--s1-h', (228 + (rel(stage, e).x - .5) * 300).toFixed(1)));
          stage.addEventListener('pointerleave', () => w.style.setProperty('--s1-h', '228'));
        },
      },
      {
        name: 'Y2K / Retro-futurism',
        setup(stage, ctx) {
          const HZ = 172, VP = 200, N = 12;
          let v = '', h = '';
          for (let k = -12; k <= 12; k++) v += `<line x1="${VP}" y1="${HZ}" x2="${VP + k * 44}" y2="300"/>`;
          for (let i = 0; i < N; i++) h += '<line class="s1-y2k-h" x1="0" x2="400"/>';
          const w = el('div', 's1-fill s1-y2k', `<svg class="s1-fill s1-y2k-grid" viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
              <defs>
                <linearGradient id="s1-y2k-sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7f9dff"/><stop offset=".6" stop-color="#cbc3ff"/><stop offset="1" stop-color="#ffdcf4"/></linearGradient>
                <linearGradient id="s1-y2k-floor" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f7cbff"/><stop offset="1" stop-color="#8b7dff"/></linearGradient>
                <linearGradient id="s1-y2k-fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f7cbff"/><stop offset="1" stop-color="#f7cbff" stop-opacity="0"/></linearGradient>
              </defs>
              <rect width="400" height="${HZ}" fill="url(#s1-y2k-sky)"/>
              <rect y="${HZ}" width="400" height="${300 - HZ}" fill="url(#s1-y2k-floor)"/>
              <g>${v}${h}</g>
              <rect y="${HZ}" width="400" height="30" fill="url(#s1-y2k-fade)"/>
              <line class="s1-y2k-hz" x1="0" y1="${HZ}" x2="400" y2="${HZ}"/>
            </svg>
            <i class="s1-y2k-shadow"></i><i class="s1-y2k-orb"></i>
            <i class="s1-y2k-bub" style="left:9cqw;top:16cqh;width:12cqw;animation-duration:5.2s"></i>
            <i class="s1-y2k-bub" style="left:76cqw;top:8cqh;width:9cqw;animation-duration:4.4s;animation-delay:-2s"></i>
            <i class="s1-y2k-bub" style="left:79cqw;top:50cqh;width:14cqw;animation-duration:6s;animation-delay:-1s"></i>
            <i class="s1-y2k-spark" style="left:24cqw;top:44cqh;width:5cqw"></i>
            <i class="s1-y2k-spark" style="left:66cqw;top:20cqh;width:7cqw;animation-delay:-.9s"></i>
            <i class="s1-y2k-spark" style="left:88cqw;top:34cqh;width:4cqw;animation-delay:-1.7s"></i>
            <i class="s1-y2k-spark" style="left:38cqw;top:6cqh;width:4cqw;animation-delay:-2.2s"></i>`);
          stage.append(w);
          const hl = [...w.querySelectorAll('.s1-y2k-h')];
          // floor lines at depth z project to y = HZ + 128 / z; shifting the phase moves them toward the viewer
          const place = phase => hl.forEach((l, i) => {
            const y = (HZ + 128 / (1 + (i - phase) * .55)).toFixed(1);
            l.setAttribute('y1', y); l.setAttribute('y2', y);
          });
          place(.5);
          if (ctx.reduced) return;
          ctx.raf(t => place((t / 1500) % 1));
        },
      },
      {
        name: 'Dot Grid Background',
        hint: 'hover',
        setup(stage) {
          const w = el('div', 's1-fill s1-dots', `<i class="s1-dots-hi"></i>
            <div class="s1-dots-card"><i class="s1-dot"></i><i class="s1-bar" style="width:72%"></i><i class="s1-bar" style="width:46%;opacity:.35"></i></div>`);
          stage.append(w);
          stage.addEventListener('pointermove', e => {
            const p = rel(stage, e);
            w.classList.add('is-hover');
            w.style.setProperty('--x', (p.x * 100).toFixed(1) + '%');
            w.style.setProperty('--y', (p.y * 100).toFixed(1) + '%');
          });
          stage.addEventListener('pointerleave', () => w.classList.remove('is-hover'));
        },
      },
    ],
  });
})();
