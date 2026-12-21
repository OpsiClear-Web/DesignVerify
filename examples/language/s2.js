/* Chapter 2 — Light & Texture */
(() => {
  const { el, lerp, clamp } = VC;

  // Leave the original animation running until the viewer switches off the effect.
  function compare(stage, effect, scene) {
    const button = el('button', 's2-compare', `<span>Hide ${effect}</span>`);
    button.addEventListener('click', () => {
      const off = scene.classList.toggle('is-off');
      button.firstElementChild.textContent = `${off ? 'Show' : 'Hide'} ${effect}`;
    });
    stage.append(scene, button);
  }

  // With motion reduced, only redraw in response to input.
  function follow(stage, ctx, draw) {
    const p = { x: .5, y: .5, over: false };
    const upd = e => {
      const r = stage.getBoundingClientRect();
      p.x = (e.clientX - r.left) / r.width;
      p.y = (e.clientY - r.top) / r.height;
      p.over = true;
      if (ctx.reduced) draw(p);
    };
    stage.addEventListener('pointermove', upd);
    stage.addEventListener('pointerdown', upd);
    stage.addEventListener('pointerleave', () => { p.over = false; });
    if (!ctx.reduced) ctx.raf(t => draw(p, t));
  }

  // Displacement map for a round convex lens: pixels sample toward the centre,
  // gently inside (slight magnification), strongly near the rim (edge refraction).
  function lensMap(d) {
    const c = document.createElement('canvas');
    c.width = c.height = d;
    const g = c.getContext('2d');
    const img = g.createImageData(d, d), px = img.data, R = d / 2;
    for (let y = 0; y < d; y++) for (let x = 0; x < d; x++) {
      const dx = (x + .5 - R) / R, dy = (y + .5 - R) / R, r = Math.hypot(dx, dy);
      let m = 0;
      if (r < 1) { const e = Math.max(0, (r - .6) / .4); m = .1 * r + .9 * e * e; }
      const ux = r ? dx / r : 0, uy = r ? dy / r : 0, i = (y * d + x) * 4;
      px[i] = 128 - ux * m * 127; px[i + 1] = 128 - uy * m * 127; px[i + 2] = 128; px[i + 3] = 255;
    }
    g.putImageData(img, 0, 0);
    return c.toDataURL();
  }

  // SVG path for an n-pointed star centred on (cx, cy).
  function starPath(cx, cy, R, r, n) {
    let d = '';
    for (let i = 0; i < n * 2; i++) {
      const a = -Math.PI / 2 + i * Math.PI / n, k = i % 2 ? r : R;
      d += (i ? 'L' : 'M') + (cx + k * Math.cos(a)).toFixed(2) + ' ' + (cy + k * Math.sin(a)).toFixed(2);
    }
    return d + 'Z';
  }

  const rings ='<svg viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice" aria-hidden="true">' +
    [22, 58, 98, 142, 190, 242].map(r => `<circle cx="200" cy="150" r="${r}"/>`).join('') +
    '<circle class="s2-ca-dot" cx="200" cy="150" r="5"/></svg>';

  VC.section({
    index: 2,
    items: [
      {
        name: 'Glow Effect',
        tone: 'dark',
        hint: 'hover',
        setup(stage) {
          stage.append(el('div', 's2-glow', '<div class="s2-glow-pill"></div>'));
        }
      },
      {
        name: 'Inner Shadow',
        hint: 'click',
        setup(stage) {
          compare(stage, 'shadow', el('div', 's2-in', '<div class="s2-in-well"><div class="s2-in-ball"></div></div>'));
        }
      },
      {
        name: 'Layered Shadows',
        hint: 'click',
        setup(stage) {
          const layers = [1, 2, 4, 8, 16].map((o, i) => `<i style="--i:${i + 1};--o:${o}"></i>`).join('');
          compare(stage, 'shadows', el('div', 's2-ls', `<div class="s2-ls-box">${layers}<div class="s2-ls-card"></div></div>`));
        }
      },
      {
        name: 'Ambient Shadow',
        hint: 'click',
        setup(stage) {
          compare(stage, 'shadow', el('div', 's2-am', '<div class="s2-am-card"></div>'));
        }
      },
      {
        name: 'Backdrop Blur',
        hint: 'click',
        setup(stage) {
          compare(stage, 'blur', el('div', 's2-bb', '<i></i><i></i><i></i><div class="s2-bb-panel"></div>'));
        }
      },
      {
        name: 'Spotlight Effect',
        tone: 'dark',
        hint: 'move',
        setup(stage, ctx) {
          const root = el('div', 's2-spot', '<div class="s2-spot-dim"></div><div class="s2-spot-lit"></div>');
          stage.append(root);
          let x = .5, y = .5;
          follow(stage, ctx, (p, t) => {
            const tx = p.over ? p.x : .5 + .32 * Math.sin(t / 2300);
            const ty = p.over ? p.y : .5 + .26 * Math.sin(t / 1700 + 1);
            const k = ctx.reduced ? 1 : p.over ? .2 : .04;
            x = lerp(x, tx, k); y = lerp(y, ty, k);
            root.style.setProperty('--x', (x * 100).toFixed(2) + '%');
            root.style.setProperty('--y', (y * 100).toFixed(2) + '%');
          });
        }
      },
      {
        name: 'Gradient Border',
        hint: 'click',
        setup(stage) {
          compare(stage, 'gradient', el('div', 's2-gb', '<div class="s2-gb-frame"><div class="s2-gb-spin"></div><div class="s2-gb-inner"><b></b><b></b><b></b></div></div>'));
        }
      },
      {
        name: 'Specular Highlight',
        hint: 'move',
        setup(stage, ctx) {
          const root = el('div', 's2-sp', '<div class="s2-sp-shadow"></div><div class="s2-sp-ball"></div>');
          stage.append(root);
          let lx = -.4, ly = -.5;
          follow(stage, ctx, (p, t) => {
            const tx = p.over ? (p.x - .5) * 2.2 : -.25 + .5 * Math.sin(t / 2100);
            const ty = p.over ? (p.y - .45) * 2.2 : -.35 + .3 * Math.cos(t / 2700);
            const k = ctx.reduced ? 1 : p.over ? .18 : .05;
            lx = lerp(lx, clamp(tx, -1, 1), k);
            ly = lerp(ly, clamp(ty, -1, 1), k);
            root.style.setProperty('--lx', lx.toFixed(3));
            root.style.setProperty('--ly', ly.toFixed(3));
          });
        }
      },
      {
        name: 'Chromatic Aberration',
        hint: 'click',
        tone: 'dark',
        setup(stage) {
          compare(stage, 'color split', el('div', 's2-ca',
            `<div class="s2-ca-l s2-ca-r">${rings}</div><div class="s2-ca-l s2-ca-g">${rings}</div><div class="s2-ca-l s2-ca-b">${rings}</div>`));
        }
      },
      {
        name: 'Liquid Glass',
        hint: 'drag',
        setup(stage, ctx) {
          // Refract a stage-aligned copy, so no browser-specific backdrop-filter support is needed.
          const grid = '<div class="s2-lg-bg"><i></i><i></i><i></i></div>';
          const root = el('div', 's2-lg', grid +
            '<div class="s2-lg-lens" tabindex="0" role="group" aria-label="Move lens by dragging or using arrow keys">' +
            `<div class="s2-lg-view" style="filter:url(#s2-lg-f)">${grid}</div></div>` +
            '<svg class="s2-lg-svg" width="0" height="0" aria-hidden="true">' +
            '<filter id="s2-lg-f" color-interpolation-filters="sRGB" primitiveUnits="userSpaceOnUse">' +
            '<feImage x="0" y="0" preserveAspectRatio="none" result="map"/>' +
            '<feDisplacementMap in="SourceGraphic" in2="map" xChannelSelector="R" yChannelSelector="G"/>' +
            '</filter></svg>');
          stage.append(root);
          const lens = root.querySelector('.s2-lg-lens');
          const feImg = root.querySelector('feImage');
          const feDisp = root.querySelector('feDisplacementMap');
          let W = 0, H = 0, D = 0, x = 0, y = 0, drag = null, lastUser = -1e9;
          function place(px, py) {
            x = clamp(px, D * .3, W - D * .3);
            y = clamp(py, D * .3, H - D * .3);
            lens.style.setProperty('--x', `${(x - D / 2).toFixed(1)}px`);
            lens.style.setProperty('--y', `${(y - D / 2).toFixed(1)}px`);
          }
          function size() {
            const u = W ? x / W : .5, v = H ? y / H : .5;
            W = stage.clientWidth; H = stage.clientHeight;
            const d = Math.max(40, Math.round(Math.min(W, H) * .46));
            if (d !== D) {
              D = d;
              lens.style.width = lens.style.height = d + 'px';
              feImg.setAttribute('width', d); feImg.setAttribute('height', d);
              feImg.setAttribute('href', lensMap(d));
              feDisp.setAttribute('scale', Math.round(d * .24));
            }
            place(u * W, v * H);
          }
          size();
          new ResizeObserver(size).observe(stage);

          const local = e => { const r = stage.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
          lens.addEventListener('pointerdown', e => {
            const [px, py] = local(e);
            drag = [px - x, py - y];
            lens.setPointerCapture(e.pointerId);
            lens.classList.add('is-drag');
          });
          lens.addEventListener('pointermove', e => {
            if (!drag) return;
            const [px, py] = local(e);
            place(px - drag[0], py - drag[1]);
          });
          const end = () => { drag = null; lastUser = performance.now(); lens.classList.remove('is-drag'); };
          lens.addEventListener('pointerup', end);
          lens.addEventListener('pointercancel', end);

          lens.addEventListener('keydown', e => {
            const dx = (e.key === 'ArrowRight') - (e.key === 'ArrowLeft');
            const dy = (e.key === 'ArrowDown') - (e.key === 'ArrowUp');
            if (!dx && !dy) return;
            e.preventDefault();
            lastUser = performance.now();
            place(x + dx * D / 5, y + dy * D / 5);
          });

          if (ctx.reduced) return;
          ctx.raf(t => {
            if (drag || t - lastUser < 2500 || lens.matches(':focus-visible')) return;
            const tx = W / 2 + W * .27 * Math.sin(t / 2600), ty = H / 2 + H * .17 * Math.sin(t / 1900 + .6);
            place(lerp(x, tx, .03), lerp(y, ty, .03));
          });
        }
      },
      {
        name: 'Drop Shadow',
        hint: 'click',
        setup(stage) {
          const d = starPath(50, 54, 44, 19, 5);
          compare(stage, 'shadow', el('div', 's2-ds',
            '<i class="s2-ds-sun"></i>' +
            `<svg class="s2-ds-shadow" viewBox="0 0 100 100" aria-hidden="true"><filter id="s2-ds-b"><feGaussianBlur stdDeviation="1.4"/></filter><path d="${d}" filter="url(#s2-ds-b)"/></svg>` +
            `<svg class="s2-ds-obj" viewBox="0 0 100 100" aria-hidden="true"><path d="${d}"/></svg>`));
        }
      },
      {
        name: 'Vignette',
        hint: 'click',
        setup(stage) {
          compare(stage, 'vignette', el('div', 's2-vg',
            '<svg viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice" aria-hidden="true">' +
            '<linearGradient id="s2-vg-sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffc9a0"/><stop offset=".7" stop-color="#ffeedd"/></linearGradient>' +
            '<rect width="400" height="300" fill="url(#s2-vg-sky)"/>' +
            '<circle cx="246" cy="132" r="30" fill="#ff8a4c"/>' +
            '<path d="M0 186 L74 128 L124 166 L192 100 L262 164 L314 136 L400 182 V300 H0Z" fill="#97a2dc"/>' +
            '<path d="M0 214 L92 174 L172 206 L252 168 L332 204 L400 188 V300 H0Z" fill="#5262c4"/>' +
            '<rect y="238" width="400" height="62" fill="#2d3b98"/>' +
            '<path d="M226 250 H266 M234 262 H258 M240 274 H252" stroke="#ffb07a" stroke-width="3" stroke-linecap="round"/>' +
            '</svg><div class="s2-vg-shade"></div>'));
        }
      },
      {
        name: 'Bloom',
        tone: 'dark',
        hint: 'click',
        setup(stage) {
          const lights = '<i class="s2-bl-a"></i><i class="s2-bl-b"></i><i class="s2-bl-c"></i>';
          compare(stage, 'bloom', el('div', 's2-bl', `<div class="s2-bl-glow">${lights}</div><div class="s2-bl-core">${lights}</div>`));
        }
      },
      {
        name: 'Bokeh / Depth of Field',
        hint: 'click',
        tone: 'dark',
        setup(stage) {
          // x%, y%, size (cqw), rgb, duration (s)
          const discs = [
            [12, 22, 15, '255,178,102', 7], [30, 70, 11, '255,214,130', 9], [46, 18, 9, '125,147,255', 8],
            [70, 26, 19, '255,120,72', 10], [88, 62, 13, '255,214,130', 7.5], [62, 78, 8, '255,178,102', 8.5],
            [8, 66, 9, '125,147,255', 9.5], [84, 14, 8, '255,214,130', 6.5], [40, 46, 7, '255,178,102', 11],
          ];
          const html = discs.map(([x, y, s, c, d], i) =>
            `<i style="left:${x}%;top:${y}%;--s:${s}cqw;--c:${c};--d:${d}s;--dl:${-i * 1.3}s"></i>`).join('');
          const leaf = 'M0 0C14-12 40-12 54 0C40 12 14 12 0 0Z';
          const leaves = [[212, 238, -28, 1], [209, 198, -152, .92], [214, 160, -34, .84], [219, 124, -146, .74], [222, 92, -58, .6]]
            .map(([x, y, r, k]) => `<path d="${leaf}" transform="translate(${x} ${y}) rotate(${r}) scale(${k})"/>`).join('');
          compare(stage, 'bokeh', el('div', 's2-bk',
            `<div class="s2-bk-bg">${html}</div>` +
            '<svg class="s2-bk-sub" viewBox="0 0 400 300" aria-hidden="true">' +
            `<path class="s2-bk-stem" d="M216 300C212 250 204 200 213 152C219 122 225 102 222 74"/>${leaves}</svg>`));
        }
      },
      {
        name: 'Shimmer',
        hint: 'click',
        setup(stage) {
          compare(stage, 'shimmer', el('div', 's2-sh', '<div class="s2-sh-card"><i class="s2-sh-chip"></i><b></b><b></b><i class="s2-sh-band"></i></div>'));
        }
      },
      {
        name: 'Emboss / Deboss',
        hint: 'click',
        setup(stage) {
          const heart = 'M50 86C20 64 8 48 8 32C8 18 19 9 31 9C40 9 46 14 50 21C54 14 60 9 69 9C81 9 92 18 92 32C92 48 80 64 50 86Z';
          // strip(name, dx, dy): the inner edge band of the shape on the side facing away from (dx, dy)
          const strip = (n, dx, dy, b) =>
            `<feOffset in="SourceAlpha" dx="${dx}" dy="${dy}" result="${n}o"/>` +
            `<feComposite in="SourceAlpha" in2="${n}o" operator="out" result="${n}s"/>` +
            `<feGaussianBlur in="${n}s" stdDeviation="${b}" result="${n}b"/>` +
            `<feComposite in="${n}b" in2="SourceAlpha" operator="in" result="${n}"/>`;
          const paint = (n, src, color, a) =>
            `<feFlood flood-color="${color}" flood-opacity="${a}" result="${n}f"/><feComposite in="${n}f" in2="${src}" operator="in" result="${n}"/>`;
          const up = '<filter id="s2-em-up" x="-15%" y="-15%" width="135%" height="140%" color-interpolation-filters="sRGB">' +
            strip('tl', 2.2, 2.2, .7) + paint('hi', 'tl', '#fff', .95) +
            strip('br', -2.2, -2.2, .7) + paint('lo', 'br', '#16161a', .2) +
            '<feGaussianBlur in="SourceAlpha" stdDeviation="2.2" result="sb"/><feOffset in="sb" dx="1.8" dy="2.6" result="so"/>' +
            paint('drop', 'so', '#16161a', .18) +
            '<feMerge><feMergeNode in="drop"/><feMergeNode in="SourceGraphic"/><feMergeNode in="hi"/><feMergeNode in="lo"/></feMerge></filter>';
          const dn = '<filter id="s2-em-dn" x="-15%" y="-15%" width="135%" height="140%" color-interpolation-filters="sRGB">' +
            strip('tl', 3, 3, 1.4) + paint('sh', 'tl', '#16161a', .38) +
            strip('br', -1.6, -1.6, .6) + paint('li', 'br', '#fff', .7) +
            '<feOffset in="SourceAlpha" dx="1.2" dy="1.2" result="lo"/><feComposite in="lo" in2="SourceAlpha" operator="out" result="ls"/>' +
            paint('lip', 'ls', '#fff', .95) +
            '<feMerge><feMergeNode in="SourceGraphic"/><feMergeNode in="sh"/><feMergeNode in="li"/><feMergeNode in="lip"/></feMerge></filter>';
          const pair = el('button', 's2-em',
            `<svg viewBox="0 0 220 100" aria-hidden="true">${up}${dn}` +
            `<path d="${heart}" transform="translate(4 0)" filter="url(#s2-em-up)"/>` +
            `<path d="${heart}" transform="translate(116 0)" filter="url(#s2-em-dn)"/></svg>` +
            '<span>Emboss</span><span>Deboss</span>');
          pair.setAttribute('aria-label', 'Swap embossed and debossed hearts');
          pair.setAttribute('aria-pressed', 'false');
          pair.addEventListener('click', () => {
            pair.setAttribute('aria-pressed', pair.getAttribute('aria-pressed') !== 'true');
          });
          stage.append(pair);
        }
      },
      {
        name: 'Reflection',
        tone: 'dark',
        hint: 'click',
        setup(stage) {
          const set = '<i class="s2-rf-box"></i><i class="s2-rf-ball"></i>';
          compare(stage, 'reflection', el('div', 's2-rf',
            `<div class="s2-rf-floor"></div><div class="s2-rf-set s2-rf-mirror">${set}</div><div class="s2-rf-fade"></div><div class="s2-rf-set">${set}</div>`));
        }
      }
    ]
  });
})();
