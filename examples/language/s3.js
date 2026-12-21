/* Chapter 03 · Animation / 动画效果 */
(() => {
  const { el, clamp, lerp } = VC;
  const NS = 'http://www.w3.org/2000/svg';
  const TAU = Math.PI * 2;

  /* ---------- helpers ---------- */
  const S = (tag, attrs, parent) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.append(e);
    return e;
  };
  const svgRoot = (stage, cls, vb = '0 0 400 300') => {
    const s = S('svg', { viewBox: vb, class: 's3-svg ' + cls, 'aria-hidden': 'true' });
    stage.append(s);
    return s;
  };
  const box = (stage, cls, html) => { const e = el('div', cls, html); stage.append(e); return e; };
  const button = (parent, cls, label, html) => {
    const b = el('button', 's3-action ' + cls, html);
    b.setAttribute('aria-label', label);
    parent.append(b);
    return b;
  };
  const seg = (t, a, b) => clamp((t - a) / (b - a), 0, 1);
  const E = {
    lin: t => t,
    in: t => t * t * t,
    out: t => 1 - Math.pow(1 - t, 3),
    inOut: t => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
    back: (t, s = 2) => 1 + (s + 1) * Math.pow(t - 1, 3) + s * Math.pow(t - 1, 2),
  };
  const EASE = 'cubic-bezier(.2,.7,.2,1)';

  // Seeking takes over from autoplay until Restart. Reduced motion starts on a useful frame.
  function timeline(stage, ctx, duration, still, seek, advance) {
    const bar = el('input', 's3-time');
    bar.type = 'range';
    bar.setAttribute('aria-label', 'Animation progress in percent');
    bar.valueAsNumber = ctx.reduced ? Math.round(100 * still / duration) : 0;
    stage.append(bar);
    let playing = !ctx.reduced;
    const scrub = () => {
      playing = false;
      seek(duration * bar.valueAsNumber / 100);
    };
    bar.addEventListener('pointerdown', scrub);
    bar.addEventListener('input', scrub);
    if (ctx.reduced) return seek(still);
    ctx.raf((now, dt) => {
      if (!playing) return;
      const time = advance(dt);
      const progress = Math.round(100 * time / duration);
      if (bar.valueAsNumber !== progress) bar.valueAsNumber = progress;
      if (time >= duration) playing = false;
    });
  }

  function loop(stage, ctx, period, render, still, cycles = 1) {
    const duration = period * cycles;
    const seek = t => render(t % period, Math.floor(t / period));
    let time = 0;
    if (!ctx.reduced) seek(0);
    timeline(stage, ctx, duration, still, seek, dt => {
      time = (time + dt) % duration;
      seek(time);
      return time;
    });
  }

  function cssTimeline(stage, ctx, still) {
    const animations = stage.getAnimations({ subtree: true });
    const clock = animations[0];
    const { duration, iterations } = clock.effect.getTiming();
    timeline(stage, ctx, duration, still, time => {
      for (const a of animations) { a.pause(); a.currentTime = time; }
    }, () => iterations === 1 ? clock.currentTime : clock.currentTime % duration);
  }

  // Radial rays / wedges as a single path string
  const rays = (cx, cy, n, r1, r2, a0 = 0) => {
    let d = '';
    for (let i = 0; i < n; i++) {
      const a = a0 + i / n * TAU, c = Math.cos(a), s = Math.sin(a);
      d += `M${(cx + c * r1).toFixed(1)} ${(cy + s * r1).toFixed(1)}L${(cx + c * r2).toFixed(1)} ${(cy + s * r2).toFixed(1)}`;
    }
    return d;
  };

  VC.section({
    items: [

      /* 1 ─ Staggered: list rows enter one after another */
      {
        name: 'Staggered Animation',
        hint: 'drag',
        setup(stage, ctx) {
          const w = box(stage, 's3-stag');
          const rows = [72, 48, 64, 38, 56].map(p => {
            const r = el('div', 's3-stag-row', `<i class="s3-stag-dot"></i><i class="s3-stag-bar" style="width:${p}%"></i>`);
            w.append(r);
            return r;
          });
          return loop(stage, ctx, 4200, t => rows.forEach((r, i) => {
            const a = E.out(seg(t, 250 + i * 110, 800 + i * 110));
            const b = E.in(seg(t, 3000 + i * 60, 3350 + i * 60));
            r.style.opacity = a * (1 - b);
            r.style.transform = `translateY(${((1 - a) * 6 - b * 2).toFixed(2)}cqh)`;
          }), 850);
        },
      },

      /* 2 ─ Spring: damped spring physics, dot chases the clicked point */
      {
        name: 'Spring Animation',
        hint: 'click',
        setup(stage, ctx) {
          const field = button(stage, 's3-field', 'Move spring target');
          const s = svgRoot(field, 's3-spring');
          const tether = S('line', { class: 's3-spring-tether' }, s);
          const ring = S('circle', { class: 's3-spring-target', r: 24 }, s);
          const dot = S('circle', { class: 's3-spring-dot', r: 16 }, s);
          const P = [[278, 102], [124, 198], [276, 200], [122, 100], [200, 150]];
          const K = 160, C = 6; // stiffness, damping (underdamped: several oscillations)
          let x = 200, y = 150, vx = 0, vy = 0, tx = 200, ty = 150, k = 0, acc = 0, hold = 0;

          const draw = () => {
            tether.setAttribute('x1', tx); tether.setAttribute('y1', ty);
            tether.setAttribute('x2', x.toFixed(2)); tether.setAttribute('y2', y.toFixed(2));
            dot.setAttribute('cx', x.toFixed(2)); dot.setAttribute('cy', y.toFixed(2));
          };
          const aim = (nx, ny) => {
            tx = nx; ty = ny;
            ring.setAttribute('cx', tx); ring.setAttribute('cy', ty);
            if (ctx.reduced) { x = tx; y = ty; vx = vy = 0; }
            else ring.animate([{ transform: 'scale(2.6)', opacity: 0 }, { transform: 'scale(1)', opacity: 1 }], { duration: 380, easing: 'ease-out' });
            draw();
          };
          const next = () => aim(...P[k++ % P.length]);

          const move = (x, y) => {
            aim(clamp(x, 24, 376), clamp(y, 24, 276));
            hold = 7000;
          };
          field.addEventListener('click', e => {
            if (!e.detail) { next(); hold = 7000; return; }
            const r = stage.getBoundingClientRect();
            move((e.clientX - r.left) / r.width * 400, (e.clientY - r.top) / r.height * 300);
          });
          field.addEventListener('keydown', e => {
            switch (e.key) {
              case 'ArrowLeft': move(tx - 24, ty); break;
              case 'ArrowRight': move(tx + 24, ty); break;
              case 'ArrowUp': move(tx, ty - 24); break;
              case 'ArrowDown': move(tx, ty + 24); break;
              default: return;
            }
            e.preventDefault();
          });

          next();
          if (!ctx.reduced) ctx.raf((now, dt) => {
            if (hold > 0) hold -= dt;
            else if ((acc += dt) > 2100) { acc = 0; next(); }
            const h = dt / 1000 / 4;
            for (let i = 0; i < 4; i++) {
              vx += (-K * (x - tx) - C * vx) * h;
              vy += (-K * (y - ty) - C * vy) * h;
              x += vx * h; y += vy * h;
            }
            draw();
          });
        },
      },

      /* 3 ─ Easing: same distance & duration, three curves; ticks = equal time steps */
      {
        name: 'Easing',
        hint: 'drag',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-ease');
          const L = 44, R = 356;
          const rows = [['linear', E.lin, 'var(--ink)'], ['ease-in-out', E.inOut, 'var(--accent)'], ['ease-out', E.out, 'var(--accent-2)']]
            .map(([name, f, c], i) => {
              const y = 92 + i * 66;
              S('text', { x: L - 4, y: y - 17, class: 's3-ease-label' }, s).textContent = name;
              S('line', { x1: L, x2: R, y1: y, y2: y, class: 's3-ease-track' }, s);
              for (let j = 0; j <= 10; j++) {
                const xx = lerp(L, R, f(j / 10)).toFixed(1);
                S('line', { x1: xx, x2: xx, y1: y - 6, y2: y + 6, class: 's3-ease-tick' }, s).style.stroke = c;
              }
              const d = S('circle', { cy: y, cx: L, r: 10 }, s);
              d.style.fill = c;
              return { f, d };
            });
          return loop(stage, ctx, 4700, t => {
            const p = seg(t, 300, 1900), q = seg(t, 2600, 4200);
            for (const { f, d } of rows) d.setAttribute('cx', lerp(L, R, f(p) - f(q)).toFixed(2));
          }, 780);
        },
      },

      /* 4 ─ Fade In: pure opacity, no movement */
      {
        name: 'Fade In',
        hint: 'drag',
        setup(stage, ctx) {
          const w = box(stage, 's3-fade',
            '<div class="s3-fade-ghost"></div><div class="s3-fade-card"><div class="s3-fade-img"><i class="s3-fade-sun"></i></div><i class="s3-fade-l"></i><i class="s3-fade-l s3-fade-l2"></i></div>');
          const card = w.querySelector('.s3-fade-card');
          return loop(stage, ctx, 4400, t => {
            card.style.opacity = (E.inOut(seg(t, 300, 1800)) * (1 - E.inOut(seg(t, 3300, 3900)))).toFixed(3);
          }, 1200);
        },
      },

      /* 5 ─ Slide In: panel enters from off-stage; alternates right / bottom */
      {
        name: 'Slide In',
        hint: 'drag',
        setup(stage, ctx) {
          const w = box(stage, 's3-slide',
            '<div class="s3-slide-page"><i class="s3-slide-h"></i><i></i><i></i><i></i><i></i></div>' +
            '<div class="s3-slide-panel"><i></i><i></i><i class="s3-slide-short"></i><i class="s3-slide-btn"></i></div>');
          const p = w.querySelector('.s3-slide-panel');
          return loop(stage, ctx, 3800, (t, n) => {
            const b = n % 2 === 1;
            p.classList.toggle('s3-slide-panel--b', b);
            const v = E.out(seg(t, 300, 1000)) * (1 - E.in(seg(t, 2500, 2950)));
            const o = ((1 - v) * 112).toFixed(2);
            p.style.transform = b ? `translateY(${o}%)` : `translateX(${o}%)`;
          }, 600, 2);
        },
      },

      /* 6 ─ Scale: grow then shrink around a dashed reference size */
      {
        name: 'Scale Animation',
        hint: 'drag',
        setup(stage, ctx) {
          const w = box(stage, 's3-scale', '<div class="s3-scale-box"></div><div class="s3-scale-ghost"></div>');
          const b = w.querySelector('.s3-scale-box');
          return loop(stage, ctx, 3900, t => {
            const s = 1 + .42 * (E.inOut(seg(t, 300, 850)) - E.inOut(seg(t, 1300, 1850)))
                        - .38 * (E.inOut(seg(t, 2200, 2700)) - E.inOut(seg(t, 3000, 3500)));
            b.style.transform = `scale(${s.toFixed(4)})`;
          }, 1000);
        },
      },

      /* 7 ─ Morphing: polar-sampled paths with identical point counts */
      {
        name: 'Morphing',
        hint: 'drag',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-morph', '-2 -1.5 4 3');
          const path = S('path', {}, s);
          const N = 72; // 5° steps: hits square corners (45°) and triangle vertices (-90°, 30°, 150°)
          const shape = (fn, oy = 0) => Array.from({ length: N }, (_, i) => {
            const a = i / N * TAU - Math.PI / 2, r = fn(a);
            return [Math.cos(a) * r, Math.sin(a) * r + oy];
          });
          const tri = a => {
            let best = 9;
            for (const n of [Math.PI / 2, -Math.PI / 6, Math.PI * 7 / 6]) {
              const d = Math.atan2(Math.sin(a - n), Math.cos(a - n));
              if (Math.abs(d) < Math.abs(best)) best = d;
            }
            return .62 / Math.cos(best);
          };
          const shapes = [
            shape(() => .92),
            shape(a => .8 / Math.max(Math.abs(Math.cos(a)), Math.abs(Math.sin(a)))),
            shape(tri, .28),
            shape(a => .9 + .13 * Math.sin(3 * a + .6) + .07 * Math.cos(5 * a - .3)),
          ];
          const STEP = 1400;
          return loop(stage, ctx, STEP * 4, t => {
            const i = Math.floor(t / STEP) % 4, j = (i + 1) % 4;
            const p = E.inOut(seg(t - i * STEP, 550, 1350));
            const A = shapes[i], B = shapes[j];
            let d = '';
            for (let k = 0; k < N; k++) {
              d += (k ? 'L' : 'M') + lerp(A[k][0], B[k][0], p).toFixed(3) + ' ' + lerp(A[k][1], B[k][1], p).toFixed(3);
            }
            path.setAttribute('d', d + 'Z');
            const mix = (i % 2 ? p : 1 - p) * 100;
            path.style.fill = `color-mix(in srgb, var(--accent) ${mix.toFixed(1)}%, var(--accent-2))`;
          }, STEP * 3);
        },
      },

      /* 8 ─ Shared Element Transition: card + thumb become detail panel + hero */
      {
        name: 'Shared Element Transition',
        hint: 'click',
        setup(stage, ctx) {
          const w = box(stage, 's3-se');
          const cards = ['var(--accent)', 'var(--accent-2)', 'var(--ink)'].map((c, i) => {
            const k = button(w, 's3-se-card', `Open card ${i + 1}`,
              `<i class="s3-se-thumb" style="background:${c}"></i><i class="s3-se-line"></i><i class="s3-se-line s3-se-short"></i>`);
            k.style.left = (10 + i * 28) + '%';
            return k;
          });
          const det = button(w, 's3-field s3-se-detail', 'Back to cards',
            '<span class="s3-se-bg"></span><span class="s3-se-hero"></span>' +
            '<span class="s3-se-body"><i class="s3-se-line"></i><i class="s3-se-line"></i><i class="s3-se-line s3-se-short"></i></span>');
          const [bg, hero, body] = det.children;
          const dur = 560;
          let open = -1, busy = false, acc = 0, hold = 0, n = 0;

          const rel = e => {
            const s = stage.getBoundingClientRect(), r = e.getBoundingClientRect();
            return { left: r.left - s.left, top: r.top - s.top, width: r.width, height: r.height };
          };
          const kf = (r, rad) => ({ left: r.left + 'px', top: r.top + 'px', width: r.width + 'px', height: r.height + 'px', borderRadius: rad });

          function showGrid(k) {
            k.style.visibility = '';
            cards.forEach(c => { c.disabled = false; });
            if (document.activeElement === det) k.focus();
            det.classList.remove('s3-on');
          }

          function go(i) {
            if (busy) return;
            const opening = i >= 0, k = cards[opening ? i : open], thumb = k.firstChild;
            open = i;
            if (opening) {
              hero.style.background = thumb.style.background;
              det.classList.add('s3-on');
              if (document.activeElement === k) det.focus();
              k.style.visibility = 'hidden';
              cards.forEach(c => { c.disabled = true; });
            }
            if (ctx.reduced) {
              if (!opening) showGrid(k);
              return;
            }
            const R = stage.clientWidth * .025;
            const kA = kf(rel(k), R + 'px'), kT = kf(rel(thumb), R * .6 + 'px');
            const dB = kf(rel(bg), R + 'px'), dH = kf(rel(hero), `${R}px ${R}px 0 0`);
            busy = true;
            const o = { duration: dur, easing: EASE, fill: 'forwards' };
            const aBg = bg.animate(opening ? [kA, dB] : [dB, kA], o);
            const aHero = hero.animate(opening ? [kT, dH] : [dH, kT], o);
            body.animate(opening
              ? [{ opacity: 0, transform: 'translateY(14px)' }, { opacity: 1, transform: 'none' }]
              : [{ opacity: 1 }, { opacity: 0 }],
              { duration: dur * (opening ? .6 : .3), delay: opening ? dur * .45 : 0, easing: EASE, fill: 'both' });
            aHero.onfinish = () => {
              busy = false;
              if (opening) { aBg.cancel(); aHero.cancel(); }
              else {
                showGrid(k);
                det.getAnimations({ subtree: true }).forEach(a => a.cancel());
              }
            };
          }

          w.addEventListener('click', e => {
            hold = 9000;
            if (open >= 0) go(-1);
            else {
              const k = e.target.closest('.s3-se-card');
              if (k) go(cards.indexOf(k));
            }
          });
          if (!ctx.reduced) ctx.raf((t, dt) => {
            if (hold > 0) { hold -= dt; return; }
            if (busy || w.contains(document.activeElement)) return;
            if ((acc += dt) > (open < 0 ? 1300 : 2000)) { acc = 0; open < 0 ? go(n++ % 3) : go(-1); }
          });
        },
      },

      /* 9 ─ FLIP: First, Last, Invert, Play on a reflowing grid */
      {
        name: 'FLIP Animation',
        hint: 'click',
        setup(stage, ctx) {
          const w = button(stage, 's3-flip', 'Shuffle tiles');
          const tiles = ['var(--accent)', 'var(--ink)', 'var(--accent-2)', '#cfcbc0', '#fff', '#b3aea1', '#e2dfd6'].map(c => {
            const t = el('i', 's3-flip-tile');
            t.style.background = c;
            w.append(t);
            return t;
          });
          tiles[0].classList.add('s3-wide');
          let acc = 0, hold = 0;

          function shuffle() {
            const first = !ctx.reduced && tiles.map(t => t.getBoundingClientRect()); // First (incl. in-flight transforms)
            if (first) tiles.forEach(t => t.getAnimations().forEach(a => a.cancel()));
            const order = tiles.slice();
            for (let i = order.length - 1; i > 0; i--) {
              const j = Math.floor(Math.random() * (i + 1));
              [order[i], order[j]] = [order[j], order[i]];
            }
            const wide = w.querySelector('.s3-wide');
            let nw;
            do nw = tiles[Math.floor(Math.random() * tiles.length)]; while (nw === wide);
            wide.classList.remove('s3-wide');
            nw.classList.add('s3-wide');
            w.append(...order);                                                 // DOM change
            if (ctx.reduced) return;
            tiles.forEach((t, i) => {
              const f = first[i], l = t.getBoundingClientRect();                // Last
              if (!l.width || !l.height || !f.width) return;
              t.animate([                                                       // Invert -> Play
                { transform: `translate(${f.left - l.left}px,${f.top - l.top}px) scale(${f.width / l.width},${f.height / l.height})` },
                { transform: 'none' },
              ], { duration: 650, easing: EASE });
            });
          }

          w.addEventListener('click', () => { hold = 8000; shuffle(); });
          if (!ctx.reduced) ctx.raf((t, dt) => {
            if (hold > 0) { hold -= dt; return; }
            if ((acc += dt) > 2600) { acc = 0; shuffle(); }
          });
        },
      },

      /* 10 ─ Overshoot: toggle knob passes its rest point once, then settles */
      {
        name: 'Overshoot',
        hint: 'drag',
        setup(stage, ctx) {
          const w = box(stage, 's3-ov',
            '<i class="s3-ov-guide"></i><i class="s3-ov-guide s3-ov-guide2"></i>' +
            '<div class="s3-ov-track"><i class="s3-ov-fill"></i><i class="s3-ov-knob"></i></div>');
          const knob = w.querySelector('.s3-ov-knob'), fill = w.querySelector('.s3-ov-fill');
          const TRAVEL = 36; // cqw
          return loop(stage, ctx, 3800, t => {
            const a = seg(t, 300, 1000), b = seg(t, 2000, 2700);
            const x = TRAVEL * (E.back(a) - E.back(b));
            knob.style.transform = `translateX(${x.toFixed(3)}cqw)`;
            fill.style.opacity = clamp(x / TRAVEL, 0, 1).toFixed(3);
          }, 690);
        },
      },

      /* 11 ─ Hitstop: a single strike pauses at contact before the target moves. */
      {
        name: 'Hitstop',
        hint: 'drag',
        tone: 'dark',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-hs');
          S('line', { x1: 24, x2: 376, y1: 221, y2: 221, class: 's3-hs-ground' }, s);
          S('rect', { x: 250, y: 140, width: 56, height: 80, rx: 8, class: 's3-hs-target' }, s);
          const shot = S('g', { class: 's3-hs-shot' }, s);
          S('line', { x1: 132, x2: 228, y1: 180, y2: 180, class: 's3-hs-trail' }, shot);
          S('circle', { cx: 236, cy: 180, r: 14, class: 's3-hs-ball' }, shot);
          S('path', { d: rays(250, 180, 8, 20, 32, .2), class: 's3-hs-spark' }, s);
          cssTimeline(stage, ctx, 2400);
        },
      },

      /* 12 ─ Impact Frame: a contained, illustrated contact beat, without inverting the screen. */
      {
        name: 'Impact Frame',
        hint: 'drag',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-if');
          const impact = S('g', { class: 's3-if-contact' }, s);
          S('path', { d: rays(200, 150, 12, 75, 123), class: 's3-if-lines' }, impact);
          S('path', { d: rays(200, 150, 12, 70, 96, TAU / 24), class: 's3-if-lines' }, impact);
          S('circle', { cx: 200, cy: 150, r: 61, class: 's3-if-ring' }, impact);
          S('circle', { cx: 172, cy: 150, r: 28, class: 's3-if-orb s3-if-a' }, s);
          S('circle', { cx: 228, cy: 150, r: 28, class: 's3-if-orb s3-if-b' }, s);
          cssTimeline(stage, ctx, 2400);
        },
      },

      /* 13 ─ Squash and Stretch: deformation follows speed (stretch) and contact (squash), volume roughly kept */
      {
        name: 'Squash and Stretch',
        hint: 'drag',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-ss');
          const G = 248, H = 170, R = 24, C = 140, P = 1500; // ground, bounce height, radius, contact ms, period
          S('line', { x1: 80, x2: 320, y1: G, y2: G, class: 's3-ss-ground' }, s);
          const shadow = S('ellipse', { cx: 200, cy: G, rx: 30, ry: 5, class: 's3-ss-shadow' }, s);
          const g = S('g', {}, s);
          S('ellipse', { cx: 0, cy: -R, rx: R, ry: R, class: 's3-ss-ball' }, g);
          return loop(stage, ctx, P, t => {
            let h = 0, sy;
            if (t < C) sy = 1.28 - .68 * Math.sin(Math.PI * t / C);   // touch down stretched -> flat -> push off
            else {
              const u = (t - C) / (P - C), v = 1 - 2 * u;               // v: vertical speed, max at the ground
              h = 4 * u * (1 - u);
              sy = 1 + .28 * v * v;
            }
            const sx = Math.pow(sy, -.75);
            g.setAttribute('transform', `translate(200 ${(G - h * H).toFixed(2)}) scale(${sx.toFixed(4)} ${sy.toFixed(4)})`);
            shadow.setAttribute('rx', (30 * sx * (1 - .45 * h)).toFixed(2));
            shadow.style.opacity = (1 - .65 * h).toFixed(3);
          }, C / 2);
        },
      },

      /* 14 ─ Anticipation: crouch + lean back, then launch with stretch, brake wobble */
      {
        name: 'Anticipation',
        hint: 'drag',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-ant');
          const G = 214, X0 = 118, X1 = 288, B = 30; // ground, start, end, pull-back distance
          S('line', { x1: 40, x2: 360, y1: G, y2: G, class: 's3-ant-ground' }, s);
          S('rect', { x: X0 - 28, y: G - 56, width: 56, height: 56, rx: 12, class: 's3-ant-ghost' }, s);
          const lines = S('path', { class: 's3-ant-lines' }, s);
          const g = S('g', {}, s);
          S('rect', { x: -28, y: -56, width: 56, height: 56, rx: 12, class: 's3-ant-body' }, g);
          return loop(stage, ctx, 3400, t => {
            const a = E.inOut(seg(t, 450, 1050));                       // wind-up
            const b = seg(t, 1150, 1450), k = Math.sin(Math.PI * b);    // launch
            const c = seg(t, 1450, 1900), wob = Math.sin(TAU * c) * (1 - c);
            let x = X0 - B * a, sx = 1 + .14 * a, sy = 1 - .18 * a, sk = 12 * a, o = 1;
            if (t >= 1150) {
              x = lerp(X0 - B, X1, E.back(b, 1.2));
              sx = lerp(1.14, 1, b) + .42 * k;
              sy = lerp(.82, 1, b) - .2 * k;
              sk = 12 * (1 - b) * (1 - b);
            }
            if (t >= 1450) { sx = 1 - .08 * wob; sy = 1 + .08 * wob; sk = -10 * wob; }
            if (t >= 2500) {
              o = t < 2750 ? 1 - seg(t, 2500, 2750) : seg(t, 2950, 3250);
              if (t >= 2750) { x = X0; sx = sy = 1; sk = 0; }
            }
            g.setAttribute('transform', `translate(${x.toFixed(2)} ${G}) skewX(${sk.toFixed(2)}) scale(${sx.toFixed(4)} ${sy.toFixed(4)})`);
            g.style.opacity = o.toFixed(3);
            let d = '';
            if (k > .04) {
              const e = x - 28 * sx - 10;
              [[-44, 1], [-28, .7], [-12, .9]].forEach(([dy, f]) => { d += `M${(e - 80 * k * f).toFixed(1)} ${G + dy}H${e.toFixed(1)}`; });
            }
            lines.setAttribute('d', d);
            lines.style.opacity = k.toFixed(3);
          }, 1000);
        },
      },

      /* 15 ─ Motion Blur: smear length follows speed, so the slow pass stays crisp and the fast return smears */
      {
        name: 'Motion Blur',
        hint: 'drag',
        tone: 'dark',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-mb');
          const Y = 140, R = 20, L = 72, RT = 328;
          const grad = S('linearGradient', { id: 's3-mb-grad', gradientUnits: 'userSpaceOnUse', y1: 0, y2: 0 }, S('defs', {}, s));
          S('stop', { offset: 0, style: 'stop-color:var(--accent);stop-opacity:.75' }, grad);
          S('stop', { offset: 1, style: 'stop-color:var(--accent);stop-opacity:0' }, grad);
          S('line', { x1: 40, x2: 360, y1: Y + 46, y2: Y + 46, class: 's3-mb-track' }, s);
          const smear = S('path', { fill: 'url(#s3-mb-grad)' }, s);
          const ghosts = [[.3, .34], [.6, .2], [.9, .1]].map(([f, o]) => ({ c: S('circle', { cy: Y, r: R, class: 's3-mb-ghost' }, s), f, o }));
          const ball = S('ellipse', { cy: Y, rx: R, ry: R, class: 's3-mb-ball' }, s);
          const pos = t => (t < 2500 ? lerp(L, RT, E.inOut(seg(t, 300, 1900))) : lerp(RT, L, E.inOut(seg(t, 2500, 2780))));
          return loop(stage, ctx, 3800, t => {
            const x = pos(t), v = (x - pos(Math.max(0, t - 16))) / 16;   // px per ms
            const len = clamp((Math.abs(v) - .6) * 60, 0, 150), dir = v < 0 ? -1 : 1, tx = x - dir * len;
            const on = clamp(len / 60, 0, 1);
            ball.setAttribute('cx', x.toFixed(2));
            ball.setAttribute('rx', (R + len * .12).toFixed(2));
            ball.setAttribute('ry', (R * (1 - len * .0015)).toFixed(2));
            grad.setAttribute('x1', x.toFixed(1));
            grad.setAttribute('x2', (tx - dir * .5).toFixed(1));
            smear.setAttribute('d', `M${x.toFixed(1)} ${Y - R}L${tx.toFixed(1)} ${Y - R * .45}L${tx.toFixed(1)} ${Y + R * .45}L${x.toFixed(1)} ${Y + R}Z`);
            smear.style.opacity = len > 0 ? 1 : 0;
            for (const gh of ghosts) {
              gh.c.setAttribute('cx', (x - dir * len * gh.f).toFixed(2));
              gh.c.style.opacity = (gh.o * on).toFixed(3);
            }
          }, 2650);
        },
      },

      /* 16 ─ Page Transition: the old page is pushed out (parallax + dim) while the new one slides over it */
      {
        name: 'Page Transition',
        hint: 'drag',
        setup(stage, ctx) {
          const w = box(stage, 's3-pt',
            '<div class="s3-pt-bar"><i></i><i></i><i></i></div><div class="s3-pt-view">' +
            '<div class="s3-pt-page"><i class="s3-pt-hero"></i><i class="s3-pt-l"></i><i class="s3-pt-l s3-pt-short"></i><i class="s3-pt-btn"></i></div>' +
            '<div class="s3-pt-page s3-pt-grid"><i></i><i></i><i></i><i></i></div>' +
            '<div class="s3-pt-page"><i class="s3-pt-ava"></i><i class="s3-pt-h"></i><i class="s3-pt-l"></i><i class="s3-pt-l"></i><i class="s3-pt-l s3-pt-short"></i></div>' +
            '</div>');
          const pages = [...w.querySelectorAll('.s3-pt-page')];
          return loop(stage, ctx, 2800, (t, n) => {
            const cur = n % 3, nxt = (n + 1) % 3, p = E.inOut(seg(t, 1700, 2450));
            pages.forEach((pg, i) => {
              const st = pg.style;
              if (i === cur) {
                st.visibility = 'visible'; st.zIndex = 1;
                st.transform = `translateX(${(-32 * p).toFixed(2)}%)`;
                st.opacity = (1 - .55 * p).toFixed(3);
              } else if (i === nxt) {
                st.visibility = p > 0 ? 'visible' : 'hidden'; st.zIndex = 2;
                st.transform = `translateX(${(100 * (1 - p)).toFixed(2)}%)`;
                st.opacity = 1;
              } else st.visibility = 'hidden';
            });
          }, 2075, 3);
        },
      },

      /* 17 ─ Crossfade: two scenes stacked in one frame, the top one's opacity goes 0 -> 1 -> 0 */
      {
        name: 'Crossfade',
        hint: 'drag',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-xf');
          const F = { x: 80, y: 40, width: 240, height: 210 };
          const clip = S('clipPath', { id: 's3-xf-clip' }, S('defs', {}, s));
          S('rect', { ...F, rx: 14 }, clip);
          const scene = (cls, parts) => {
            const g = S('g', { class: cls, 'clip-path': 'url(#s3-xf-clip)' }, s);
            for (const [tag, a] of parts) S(tag, a, g);
            return g;
          };
          scene('s3-xf-day', [
            ['rect', { ...F, class: 's3-xf-sky' }],
            ['circle', { cx: 262, cy: 96, r: 24, class: 's3-xf-sun' }],
            ['path', { d: 'M80 210 Q150 145 220 195 T320 180 V250 H80Z', class: 's3-xf-far' }],
            ['path', { d: 'M80 236 Q170 186 250 226 T320 220 V250 H80Z', class: 's3-xf-near' }],
          ]);
          const night = scene('s3-xf-night', [
            ['rect', { ...F, class: 's3-xf-sky' }],
            ['circle', { cx: 140, cy: 94, r: 22, class: 's3-xf-moon' }],
            ['circle', { cx: 151, cy: 86, r: 19, class: 's3-xf-sky' }],
            ['circle', { cx: 222, cy: 76, r: 2, class: 's3-xf-star' }],
            ['circle', { cx: 268, cy: 112, r: 1.6, class: 's3-xf-star' }],
            ['circle', { cx: 296, cy: 64, r: 2.2, class: 's3-xf-star' }],
            ['circle', { cx: 104, cy: 140, r: 1.6, class: 's3-xf-star' }],
            ['circle', { cx: 190, cy: 130, r: 1.4, class: 's3-xf-star' }],
            ['path', { d: 'M80 196 Q140 166 200 192 T320 166 V250 H80Z', class: 's3-xf-far' }],
            ['path', { d: 'M80 230 Q130 210 190 233 T320 226 V250 H80Z', class: 's3-xf-near' }],
          ]);
          S('rect', { ...F, rx: 14, class: 's3-xf-frame' }, s);
          const dA = S('circle', { cx: 192, cy: 264, r: 4, class: 's3-xf-pip' }, s);
          const dB = S('circle', { cx: 208, cy: 264, r: 4, class: 's3-xf-pip' }, s);
          return loop(stage, ctx, 5000, t => {
            const p = E.inOut(seg(t, 1500, 2600)) - E.inOut(seg(t, 4000, 5000));
            night.style.opacity = p.toFixed(3);
            dA.style.opacity = (1 - .7 * p).toFixed(3);
            dB.style.opacity = (.3 + .7 * p).toFixed(3);
          }, 2050);
        },
      },

      /* 18 ─ Line Drawing: stroke-dasharray = length, dashoffset length -> 0, one path after another */
      {
        name: 'Line Drawing',
        hint: 'drag',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-ld');
          const g = S('g', {}, s);
          const sunFill = S('circle', { cx: 240, cy: 106, r: 18, class: 's3-ld-sunfill' }, g);
          const strokes = [
            ['M128 62H272Q290 62 290 80V220Q290 238 272 238H128Q110 238 110 220V80Q110 62 128 62Z', 's3-ld-ink', 300, 1300],
            ['M126 214L176 150L208 190L234 162L274 214', 's3-ld-blue', 1350, 2050],
            ['M258 106A18 18 0 1 0 222 106A18 18 0 1 0 258 106', 's3-ld-orange', 2100, 2650],
          ].map(([d, cls, a, b]) => {
            const p = S('path', { d, class: 's3-ld-stroke ' + cls }, g);
            const len = p.getTotalLength();
            p.style.strokeDasharray = `${len} ${len}`;
            return { p, len, a, b };
          });
          const pen = S('circle', { r: 6, class: 's3-ld-pen' }, g);
          return loop(stage, ctx, 4700, t => {
            let tip = null;
            for (const k of strokes) {
              const q = E.inOut(seg(t, k.a, k.b));
              k.p.style.strokeDashoffset = (k.len * (1 - q)).toFixed(2);
              k.p.style.opacity = q > 0 ? 1 : 0;   // hide the round cap dot before the stroke starts
              if (q > 0 && q < 1) tip = [k, q];
            }
            if (tip) {
              const pt = tip[0].p.getPointAtLength(tip[0].len * tip[1]);
              pen.setAttribute('cx', pt.x.toFixed(1));
              pen.setAttribute('cy', pt.y.toFixed(1));
            }
            pen.style.opacity = tip ? 1 : 0;
            sunFill.style.opacity = (.3 * E.out(seg(t, 2650, 3050))).toFixed(3);
            g.style.opacity = (1 - E.inOut(seg(t, 3900, 4400))).toFixed(3);
          }, 2420);
        },
      },

      /* 19 ─ Screen Shake: one heavy landing, the whole scene group jolts with a decaying offset + tilt */
      {
        name: 'Screen Shake',
        hint: 'drag',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-sk');
          const g = S('g', {}, s);
          const G = 232, LAND = 1100;
          S('rect', { x: -30, y: G, width: 460, height: 90, class: 's3-sk-floor' }, g);
          S('line', { x1: -30, x2: 430, y1: G, y2: G, class: 's3-sk-ground' }, g);
          S('rect', { x: 50, y: G - 72, width: 40, height: 72, rx: 6, class: 's3-sk-prop' }, g);
          S('rect', { x: 298, y: G - 44, width: 58, height: 44, rx: 6, class: 's3-sk-prop' }, g);
          const ball = S('circle', { cx: 327, cy: G - 58, r: 14, class: 's3-sk-ball' }, g);
          const dust = [-1, 1].map(d => ({ d, c: S('circle', { r: 8, class: 's3-sk-dust' }, g) }));
          const block = S('rect', { x: 160, width: 80, height: 64, rx: 8, class: 's3-sk-block' }, g);
          return loop(stage, ctx, 3000, t => {
            const a = seg(t, 500, LAND);
            block.setAttribute('y', lerp(-90, G - 64, a * a).toFixed(2));
            block.style.opacity = (1 - seg(t, 2400, 2700)).toFixed(3);
            ball.setAttribute('cy', (G - 58 - 14 * Math.sin(Math.PI * seg(t, LAND, LAND + 320))).toFixed(2));
            const q = E.out(seg(t, LAND, LAND + 520));
            for (const { d, c } of dust) {
              c.setAttribute('cx', (200 + d * (40 + 34 * q)).toFixed(1));
              c.setAttribute('cy', (G - 6 - 6 * q).toFixed(1));
              c.setAttribute('r', (5 + 10 * q).toFixed(1));
              c.style.opacity = t < LAND ? 0 : ((1 - q) * .8).toFixed(3);
            }
            const tau = t - LAND;
            if (tau >= 0 && tau < 680) {
              const amp = Math.pow(1 - tau / 680, 2);
              const dx = 5 * amp * Math.sin(tau * .032), dy = 3.5 * amp * Math.sin(tau * .04), rot = .7 * amp * Math.sin(tau * .029);
              g.setAttribute('transform', `translate(${dx.toFixed(2)} ${dy.toFixed(2)}) rotate(${rot.toFixed(2)} 200 150)`);
            } else g.removeAttribute('transform');
          }, LAND + 60);
        },
      },

      /* 20 ─ Confetti: canvas particles with gravity, drag, spin and a flutter; click to fire */
      {
        name: 'Confetti',
        hint: 'click',
        tone: 'dark',
        setup(stage, ctx) {
          const field = button(stage, 's3-field', 'Release confetti');
          const cv = el('canvas', 's3-cft');
          field.append(cv);
          const g2 = cv.getContext('2d');
          if (!g2) return;
          const css = getComputedStyle(stage);
          const COLS = [css.getPropertyValue('--accent'), css.getPropertyValue('--accent-2'), '#f3f2ee', '#ffb199'];
          const MAX = 120, N = 40, rnd = Math.random;
          let W = 1, H = 1, dpr = 1, ps = [], acc = 2700;

          const fit = () => {
            W = stage.clientWidth || 1; H = stage.clientHeight || 1;
            dpr = Math.min(2, window.devicePixelRatio || 1);
            cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
          };
          const piece = (x, y, vx, vy, i) => {
            const sz = W * (.016 + rnd() * .012);
            return { x, y, vx, vy, r: rnd() * TAU, vr: (rnd() - .5) * 12, w: sz, h: sz * (.5 + rnd() * .9), ph: rnd() * TAU, f: 4 + rnd() * 6, c: COLS[i % COLS.length] };
          };
          const burst = (x, y, up) => {
            const n = Math.min(N, MAX - ps.length);
            for (let i = 0; i < n; i++) {
              const a = up ? -Math.PI / 2 + (rnd() - .5) * 1.1 : rnd() * TAU;
              const sp = H * (up ? 1.6 + rnd() * 1.0 : .5 + rnd() * .9);
              ps.push(piece(x, y, Math.cos(a) * sp, Math.sin(a) * sp - (up ? 0 : H * .45), i));
            }
          };
          const draw = () => {
            g2.setTransform(1, 0, 0, 1, 0, 0);
            g2.clearRect(0, 0, cv.width, cv.height);
            for (const p of ps) {
              const c = Math.cos(p.r) * dpr, s = Math.sin(p.r) * dpr, k = Math.cos(p.ph);  // k: tumble
              g2.setTransform(c, s, -s, c, p.x * dpr, p.y * dpr);
              g2.fillStyle = p.c;
              g2.fillRect(-p.w / 2, -p.h * Math.abs(k) / 2, p.w, Math.max(.6, p.h * Math.abs(k)));
            }
          };
          const scatter = () => {   // static frame for reduced motion
            ps = [];
            for (let i = 0; i < 46; i++) ps.push(piece(W * (.06 + rnd() * .88), H * (.08 + rnd() * .84), 0, 0, i));
            draw();
          };
          const step = dt => {
            const s = dt / 1000, grav = H * 1.5, drag = Math.exp(-2.6 * s);
            for (const p of ps) {
              p.vx *= drag; p.vy = p.vy * drag + grav * s;
              p.ph += p.f * s; p.r += p.vr * s;
              p.x += (p.vx + Math.sin(p.ph * .7) * H * .1) * s;
              p.y += p.vy * s;
            }
            ps = ps.filter(p => p.y < H + 20 && p.x > -30 && p.x < W + 30);
          };

          fit();
          new ResizeObserver(() => {
            if (W === stage.clientWidth && H === stage.clientHeight) return;
            fit();
            ctx.reduced ? scatter() : draw();
          }).observe(stage);
          if (ctx.reduced) {
            scatter();
            field.addEventListener('click', scatter);
            return;
          }
          field.addEventListener('click', e => {
            if (e.detail) {
              const r = stage.getBoundingClientRect();
              burst((e.clientX - r.left) / r.width * W, (e.clientY - r.top) / r.height * H, false);
            } else burst(W / 2, H / 2, false);
            acc = 0;
          });
          ctx.raf((now, dt) => {
            if ((acc += dt) > 3400) { acc = 0; burst(W / 2, H * 1.02, true); }
            if (ps.length) { step(dt); draw(); }
          });
        },
      },

      /* 21 ─ Card Flip: preserve-3d card, two faces with backface-visibility hidden */
      {
        name: 'Card Flip',
        hint: 'click',
        setup(stage, ctx) {
          const w = button(stage, 's3-field s3-cflip', 'Flip card',
            '<span class="s3-cflip-card"><span class="s3-cflip-face s3-cflip-front"><i></i></span>' +
            '<span class="s3-cflip-face s3-cflip-back"><i class="s3-cflip-pip"></i><i class="s3-cflip-l"></i><i class="s3-cflip-l s3-cflip-l2"></i></span></span>');
          w.setAttribute('aria-pressed', 'false');
          const card = w.firstChild;
          let side = 0, acc = 0, hold = 0;
          const rot = (deg, sc = 1) => `rotateY(${deg}deg) scale(${sc})`;
          const flip = () => {
            const from = (side % 2) * 180, to = from + 180;
            side++;
            w.setAttribute('aria-pressed', String(side % 2 === 1));
            if (!ctx.reduced) card.getAnimations().forEach(a => a.cancel());
            card.style.transform = rot(to);
            if (!ctx.reduced) card.animate([{ transform: rot(from) }, { transform: rot(from + 90, 1.08) }, { transform: rot(to) }],
              { duration: 850, easing: 'cubic-bezier(.45,0,.2,1)' });
          };
          card.style.transform = rot(0);
          w.addEventListener('click', () => { hold = 6000; acc = 0; flip(); });
          if (!ctx.reduced) ctx.raf((t, dt) => {
            if (hold > 0) { hold -= dt; return; }
            if ((acc += dt) > 2600) { acc = 0; flip(); }
          });
        },
      },

      /* 22 ─ Pulse: CSS-only; a soft disc and a ring expand and fade from a beating dot */
      {
        name: 'Pulse',
        hint: 'drag',
        tone: 'dark',
        setup(stage, ctx) {
          box(stage, 's3-pulse',
            '<i class="s3-pulse-ring s3-pulse-soft"></i><i class="s3-pulse-ring"></i><i class="s3-pulse-dot"></i>');
          cssTimeline(stage, ctx, 600);
        },
      },

      /* 23 ─ Knockback: no freeze; the target slides back with friction, leaves skid marks, then walks home */
      {
        name: 'Knockback',
        hint: 'drag',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-kb');
          const G = 222, A0 = 54, X0 = 196, D = 112; // ground, hitter rest x, target rest x (left edge), knockback distance
          S('line', { x1: 24, x2: 376, y1: G, y2: G, class: 's3-kb-ground' }, s);
          const skid = S('line', { x1: X0 + 26, y1: G + 10, y2: G + 10, class: 's3-kb-skid' }, s);
          S('rect', { x: X0, y: G - 64, width: 52, height: 64, rx: 8, class: 's3-kb-ghost' }, s);
          const tg = S('g', {}, s);
          S('rect', { x: 0, y: -64, width: 52, height: 64, rx: 8, class: 's3-kb-target' }, tg);
          const hg = S('g', {}, s);
          S('rect', { x: 0, y: -44, width: 44, height: 44, rx: 8, class: 's3-kb-hitter' }, hg);
          const spark = S('path', { d: rays(0, 0, 7, 12, 22, .3), class: 's3-kb-spark' }, s);
          return loop(stage, ctx, 3200, t => {
            const a = seg(t, 500, 700);                                  // hitter lunge
            const kb = seg(t, 700, 1300), k = E.out(kb);                 // knockback, decelerating
            const r = E.inOut(seg(t, 1900, 2700));                       // walk back
            const dx = D * k * (1 - r);
            const hop = r > 0 && r < 1 ? -5 * Math.abs(Math.sin(r * Math.PI * 4)) : 0;
            const lean = 8 * Math.sin(Math.PI * kb);
            const sq = t >= 700 ? .16 * (1 - E.out(seg(t, 700, 880))) : 0;
            tg.setAttribute('transform',
              `translate(${(X0 + dx).toFixed(2)} ${(G + hop).toFixed(2)}) rotate(${lean.toFixed(2)} 26 0) translate(26 0) scale(${(1 - sq).toFixed(4)} ${(1 + sq * .6).toFixed(4)}) translate(-26 0)`);
            const ax = t < 700 ? lerp(A0, X0 - 44, a * a)
              : lerp(X0 - 44 - 18 * E.out(seg(t, 700, 900)), A0, E.inOut(seg(t, 1000, 1700)));
            hg.setAttribute('transform', `translate(${ax.toFixed(2)} ${G})`);
            skid.setAttribute('x2', (X0 + 26 + D * k).toFixed(2));
            skid.style.opacity = t < 700 ? 0 : (.8 * (1 - seg(t, 1900, 2300))).toFixed(3);
            const sp = seg(t, 700, 900);
            spark.style.opacity = t < 700 ? 0 : (1 - sp).toFixed(3);
            spark.setAttribute('transform', `translate(${X0} ${G - 32}) scale(${(1 + sp * .7).toFixed(3)})`);
          }, 1350);
        },
      },

      /* 24 ─ Invincibility Frames: the second hazard passes through a temporarily translucent hero. */
      {
        name: 'Invincibility Frames',
        hint: 'drag',
        tone: 'dark',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-iv');
          const G = 222, CX = 130, R = 13, V = .26, IF = 1500; // ground, hero x, hazard radius, hazard px/ms, i-frame ms
          const hitX = CX + 23 + R, tHit = 300 + (440 - hitX) / V;
          S('line', { x1: 24, x2: 376, y1: G, y2: G, class: 's3-iv-ground' }, s);
          const hearts = [0, 1, 2].map(i => S('circle', { cx: 38 + i * 22, cy: 38, r: 6.5, class: 's3-iv-heart' }, s));
          const hz = [300, 900].map(t0 => {
            const g = S('g', {}, s);
            S('path', { d: rays(0, 0, 8, 9, 18), class: 's3-iv-spike' }, g);
            S('circle', { r: R, class: 's3-iv-ball' }, g);
            return { g, t0 };
          });
          const pop = S('circle', { cx: hitX, cy: G - R, r: 14, class: 's3-iv-pop' }, s);
          const hero = S('g', {}, s);
          const body = S('rect', { x: -23, y: -46, width: 46, height: 46, rx: 9, class: 's3-iv-hero' }, hero);
          S('rect', { x: 2, y: -36, width: 5, height: 10, rx: 2, class: 's3-iv-eye' }, hero);
          S('rect', { x: 12, y: -36, width: 5, height: 10, rx: 2, class: 's3-iv-eye' }, hero);
          const bar = S('rect', { x: CX - 23, y: G + 12, height: 4, rx: 2, class: 's3-iv-bar' }, s);
          return loop(stage, ctx, 4000, t => {
            const hit = t >= tHit, inv = hit && t < tHit + IF;
            hz.forEach(({ g, t0 }, i) => {
              const x = 440 - V * (t - t0);
              g.style.opacity = t < t0 || (i === 0 && hit) || x < -30 ? 0 : 1;
              g.setAttribute('transform', `translate(${x.toFixed(1)} ${G - R}) rotate(${(-(440 - x) / R * 57.3).toFixed(1)})`);
            });
            const q = seg(t, tHit, tHit + 320);
            pop.setAttribute('r', (14 + 22 * E.out(q)).toFixed(1));
            pop.style.opacity = hit ? (1 - q).toFixed(3) : 0;
            const kx = -12 * E.out(seg(t, tHit, tHit + 150)) * (1 - E.inOut(seg(t, tHit + 150, tHit + 600)));
            hero.setAttribute('transform', `translate(${(CX + kx).toFixed(2)} ${G})`);
            body.classList.toggle('s3-iv-hurt', hit && t < tHit + 250);
            hero.style.opacity = inv ? 1 - .6 * Math.sin(Math.PI * (t - tHit) / IF) : 1;
            hearts[2].classList.toggle('s3-iv-lost', hit && t < 3700);
            bar.setAttribute('width', (inv ? 46 * (1 - (t - tHit) / IF) : 0).toFixed(2));
          }, 2050);
        },
      },

      /* 25 ─ Juice: identical drop, right with stretch, squash-pop, particles, shock ring and shake. */
      {
        name: 'Juice',
        hint: 'drag',
        setup(stage, ctx) {
          const s = svgRoot(stage, 's3-ju');
          const G = 228, B = 52, Y0 = -70, LAND = 900;
          S('line', { x1: 200, x2: 200, y1: 22, y2: 260, class: 's3-ju-div' }, s);
          ['plain', 'juicy'].forEach((l, i) => { S('text', { x: 100 + i * 200, y: 42, class: 's3-ju-label' }, s).textContent = l; });
          const half = cx => { const g = S('g', {}, s); S('line', { x1: cx - 70, x2: cx + 70, y1: G, y2: G, class: 's3-ju-ground' }, g); return g; };
          const gp = half(100), gj = half(300);
          const plain = S('rect', { x: 100 - B / 2, width: B, height: B, rx: 10, class: 's3-ju-block' }, gp);
          const ring = S('ellipse', { cx: 300, cy: G, class: 's3-ju-ring' }, gj);
          const cols = ['var(--accent)', 'var(--accent-2)', 'var(--ink)'];
          const bits = Array.from({ length: 8 }, (_, i) => {
            const side = i % 2 ? 1 : -1, k = i >> 1;
            const b = S('rect', { width: 7, height: 7, rx: 1.5, class: 's3-ju-bit' }, gj);
            b.style.fill = cols[i % 3];
            return { b, side, vx: side * (.04 + k * .02), vy: -(.3 + (k % 2) * .08 + k * .025) };
          });
          const jb = S('g', {}, gj);
          const jr = S('rect', { x: -B / 2, y: -B, width: B, height: B, rx: 10, class: 's3-ju-block' }, jb);
          return loop(stage, ctx, 3000, t => {
            const f = seg(t, 400, LAND), fade = (1 - seg(t, 2300, 2600)).toFixed(3), tau = t - LAND;
            plain.setAttribute('y', lerp(Y0, G - B, f).toFixed(2));
            plain.style.opacity = fade;
            let sx, sy;
            if (tau < 0) { sy = 1 + .16 * f * f; sx = 1 / sy; }                     // stretch while accelerating
            else { const d = Math.exp(-tau / 150), c = Math.cos(tau * .024); sy = 1 - .34 * d * c; sx = 1 + .3 * d * c; }
            const jy = tau < 0 ? lerp(Y0 + B, G, f * f) : G;
            jb.setAttribute('transform', `translate(300 ${jy.toFixed(2)}) scale(${sx.toFixed(4)} ${sy.toFixed(4)})`);
            jb.style.opacity = fade;
            jr.classList.toggle('s3-ju-pop', tau >= 0 && tau < 240);
            const sh = tau >= 0 && tau < 300 ? 3 * (1 - tau / 300) * Math.sin(tau * .04) : 0;
            if (sh) gj.setAttribute('transform', `translate(0 ${sh.toFixed(2)})`); else gj.removeAttribute('transform');
            const q = seg(tau, 0, 450);
            ring.setAttribute('rx', (30 + 60 * E.out(q)).toFixed(1));
            ring.setAttribute('ry', (5 + 8 * E.out(q)).toFixed(1));
            ring.style.opacity = tau >= 0 ? ((1 - q) * .6).toFixed(3) : 0;
            for (const p of bits) {
              const x = 300 + p.side * B / 2 + p.vx * tau, y = G - 6 + p.vy * tau + .0008 * tau * tau;
              p.b.setAttribute('x', (x - 3.5).toFixed(1));
              p.b.setAttribute('y', (y - 3.5).toFixed(1));
              p.b.style.opacity = tau >= 0 && tau < 620 && y < G ? (1 - tau / 620).toFixed(3) : 0;
            }
          }, 1000);
        },
      },
    ],
  });
})();
