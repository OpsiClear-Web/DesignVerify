/* Chapter 06 · Text Effects */
(() => {
  const { el } = VC;
  const easeOut = t => 1 - Math.pow(1 - t, 4);
  // fill the stage with a centred flex box
  const center = (stage, cls) => { const b = el('div', 's6-center ' + cls); stage.append(b); return b; };
  const letters = (parent, text, cls) => [...text].forEach((c, i) => {
    const s = el('span', cls); s.textContent = c; s.style.setProperty('--i', i); parent.append(s);
  });

  VC.section({
    items: [
      {
        name: 'Kinetic Typography',
        setup(stage) {
          const box = center(stage, 's6-kin');
          for (const w of ['drop', 'stretch', 'shake', 'grow']) box.append(el('span', 's6-kin-w s6-kin-' + w, w));
        }
      },
      {
        name: 'Typewriter Effect',
        setup(stage, ctx) {
          const line = center(stage, 's6-tw');
          const txt = el('span', 's6-tw-text');
          line.append(txt, el('span', 's6-tw-caret'));
          const phrases = ['hello, world', '你好，世界', 'ship it.'].map(p => [...p]);
          let p = 0, n = 0, mode = 'type', wait = 500;
          const render = () => {
            txt.textContent = phrases[p].slice(0, n).join('');
            line.classList.toggle('s6-busy', mode === 'del' || (mode === 'type' && n > 0));
          };
          if (ctx.reduced) { n = phrases[0].length; render(); return; }
          ctx.raf((t, dt) => {
            if ((wait -= dt) > 0) return;
            const chars = phrases[p];
            if (mode === 'type') {
              if (n < chars.length) { n++; wait = 55 + Math.random() * 90 + (/[ ,，]/.test(chars[n - 1]) ? 140 : 0); }
              else { mode = 'hold'; wait = 1700; }
            } else if (mode === 'hold') { mode = 'del'; wait = 0; }
            else if (n > 0) { n--; wait = 38; }
            else { mode = 'type'; p = (p + 1) % phrases.length; wait = 500; }
            render();
          });
        }
      },
      {
        name: 'Text Scramble',
        setup(stage, ctx) {
          const box = center(stage, 's6-scr');
          const targets = ['SIGNAL', 'CIPHER', 'ACCESS'];
          const G = 'ABCDEFGHJKLMNPQRSTUVWXYZ0123456789#%&*+=/<>?';
          const rnd = () => G[Math.random() * G.length | 0];
          const cells = targets[0].split('').map(() => box.appendChild(el('span', 's6-scr-c')));
          let k = 0, T = 0, ends = [], swaps = [];
          const start = () => {
            T = 0;
            ends = cells.map((_, i) => 570 + i * 170 + Math.random() * 180);
            swaps = cells.map(() => 0);
          };
          const set = (c, ch, on) => { if (c.textContent !== ch) c.textContent = ch; c.classList.toggle('s6-on', on); };
          if (ctx.reduced) { cells.forEach((c, i) => set(c, 'SIGN#?'[i], i >= 4)); return; }
          start();
          ctx.raf((t, dt) => {
            T += dt;
            const word = targets[k];
            cells.forEach((c, i) => {
              if (T < swaps[i]) return;
              if (T >= ends[i]) { set(c, word[i], false); swaps[i] = Infinity; }
              else { set(c, rnd(), true); swaps[i] = Math.min(ends[i], T + 210 + Math.random() * 110); }
            });
            if (T > Math.max(...ends) + 2000) { k = (k + 1) % targets.length; start(); }
          });
        }
      },
      {
        name: 'Gradient Text',
        tone: 'dark',
        setup(stage) {
          center(stage, 's6-grad-box').append(el('span', 's6-grad', 'Prism'));
        }
      },
      {
        name: 'Text Reveal',
        setup(stage) {
          const box = center(stage, 's6-rev');
          ['Less,', 'but', 'better.'].forEach((w, i) => {
            const line = el('span', 's6-rev-l');
            const inner = el('span', 's6-rev-i', w);
            inner.style.setProperty('--i', i);
            line.append(inner);
            box.append(line);
          });
        }
      },
      {
        name: 'Text Marquee',
        setup(stage) {
          const box = center(stage, 's6-mq');
          const copy = 'SHIP DAILY <i>✦</i> STAY CURIOUS <i>✦</i>&nbsp;';
          ['', ' s6-mq-out'].forEach(mod => {
            const row = el('div', 's6-mq-row' + mod);
            const track = el('div', 's6-mq-track');
            track.append(el('span', 's6-mq-copy', copy), el('span', 's6-mq-copy', copy));
            track.lastChild.setAttribute('aria-hidden', 'true');
            row.append(track);
            box.append(row);
          });
        }
      },
      {
        name: 'Count-up Animation',
        setup(stage, ctx) {
          const box = center(stage, 's6-cnt');
          const num = el('span', 's6-cnt-n');
          const line = el('div', 's6-cnt-in');
          line.append(num, el('span', 's6-cnt-u', 'words'));
          box.append(line);
          if (ctx.reduced) { num.textContent = VC.total; return; }
          const DUR = 2000, HOLD = 2600;
          let T = 0, shown = 0;
          num.textContent = shown;
          ctx.raf((t, dt) => {
            T = (T + dt) % (DUR + HOLD);
            const value = Math.round(VC.total * easeOut(Math.min(1, T / DUR)));
            if (shown !== value) num.textContent = shown = value;
          });
        }
      },
      {
        name: 'Variable Font Animation',
        setup(stage) {
          letters(center(stage, 's6-vf'), 'Breathe', 's6-vf-c');
        }
      },
      {
        name: 'Text Stroke',
        setup(stage) {
          const box = center(stage, 's6-stk');
          for (let i = 0; i < 5; i++) {
            const r = el('span', 's6-stk-r' + (i === 2 ? ' s6-stk-fill' : ''), 'HOLLOW');
            r.style.setProperty('--i', i);
            box.append(r);
          }
        }
      },
      {
        name: 'Glitch Effect',
        tone: 'dark',
        setup(stage) {
          const g = el('span', 's6-gl', 'ERROR');
          g.dataset.text = 'ERROR';
          center(stage, 's6-gl-box').append(g);
        }
      },
      {
        name: 'Split Text',
        setup(stage) {
          const box = center(stage, 's6-split');
          const word = el('span', 's6-split-w');
          letters(word, 'Letters', 's6-split-c');
          const dot = el('span', 's6-split-c s6-split-dot', '.');
          dot.style.setProperty('--i', 7);
          word.append(dot);
          box.append(word);
        }
      },
      {
        name: 'Rotating Words',
        setup(stage) {
          const box = center(stage, 's6-rot');
          const inner = el('div', 's6-rot-in');
          const slot = el('span', 's6-rot-slot');
          const track = el('span', 's6-rot-track');
          // last word repeats the first so the loop wraps seamlessly
          for (const w of ['speed', 'clarity', 'people', 'speed']) track.append(el('span', 's6-rot-w', w));
          track.lastChild.setAttribute('aria-hidden', 'true');
          slot.append(track);
          inner.append(el('span', 's6-rot-fix', 'Design for'), slot);
          box.append(inner);
        }
      },
      {
        name: 'Highlight Marker',
        setup(stage) {
          const box = center(stage, 's6-hl');
          const inner = el('div', 's6-hl-in');
          const l2 = el('span', 's6-hl-l');
          l2.append(el('span', 's6-hl-m', 'this part'), '.');
          inner.append(el('span', 's6-hl-l', 'Remember'), l2);
          box.append(inner);
        }
      },
      {
        name: 'Text on a Path',
        setup(stage, ctx) {
          const NS = 'http://www.w3.org/2000/svg';
          const svg = document.createElementNS(NS, 'svg');
          svg.setAttribute('class', 's6-tp');
          svg.setAttribute('viewBox', '0 0 400 300');
          svg.setAttribute('aria-hidden', 'true');
          const path = document.createElementNS(NS, 'path');
          path.setAttribute('id', 's6-tp-path');
          path.setAttribute('class', 's6-tp-line');
          path.setAttribute('d', 'M -40 175 C 30 70, 110 70, 165 150 S 295 235, 355 150 S 440 70, 480 120');
          svg.append(path);
          stage.append(svg);

          const PHRASE = 'text that follows a path';
          const STAR = '  ✦  ';
          // measure one repetition with an off-path copy (same class = same metrics)
          const probe = document.createElementNS(NS, 'text');
          probe.setAttribute('class', 's6-tp-text');
          probe.setAttribute('visibility', 'hidden');
          probe.textContent = PHRASE + STAR;
          svg.append(probe);
          const rep = probe.getComputedTextLength(), len = path.getTotalLength();
          probe.remove();

          const text = document.createElementNS(NS, 'text');
          text.setAttribute('class', 's6-tp-text');
          const tp = document.createElementNS(NS, 'textPath');
          tp.setAttribute('href', '#s6-tp-path');
          const reps = Math.ceil(len / rep) + 2;
          for (let i = 0; i < reps; i++) {
            tp.append(document.createTextNode(PHRASE));
            const s = document.createElementNS(NS, 'tspan');
            s.setAttribute('class', 's6-tp-star');
            s.textContent = STAR;
            tp.append(s);
          }
          text.append(tp);
          svg.append(text);

          let off = rep * 0.35;
          const draw = () => tp.setAttribute('startOffset', (-off).toFixed(1));
          draw();
          if (ctx.reduced) return;
          ctx.raf((t, dt) => { off = (off + dt * 0.03) % rep; draw(); });
        }
      },
      {
        name: 'Drop Cap',
        hint: 'click',
        setup(stage) {
          const box = el('button', 's6-dc');
          box.setAttribute('aria-label', 'Use drop cap');
          box.setAttribute('aria-pressed', 'true');
          box.addEventListener('click', () => {
            box.setAttribute('aria-pressed', String(box.getAttribute('aria-pressed') !== 'true'));
          });
          box.append(el('span', 's6-dc-p',
            'Once every page was set by hand, the first letter of a chapter was cut large and sunk into the opening lines. ' +
            'The paragraph simply flows around it, and the eye knows at once where the story begins, even from across the room.'));
          stage.append(box);
        }
      },
      {
        name: 'Truncation / Line Clamp',
        hint: 'click',
        setup(stage, ctx) {
          const LH = 6.4, CLAMP = 2; // line height in cqw, lines shown when clamped
          const box = el('button', 's6-lc');
          const p = el('span', 's6-lc-p s6-lc-clamp',
            'Long text gets cut off after two lines and ends with an ellipsis, so every card in a list keeps the same height. ' +
            'Open it to read the rest, then fold it back up again.');
          const more = el('span', 's6-lc-more');
          box.append(p, more);
          stage.append(box);
          const h = n => 'calc(' + n + ' * ' + LH + 'cqw)';
          let open = false, manual = false, T = 0, reclamp = 0;
          const sync = () => {
            more.textContent = open ? 'Show less' : 'Read more';
            box.setAttribute('aria-expanded', String(open));
          };
          const toggle = () => {
            open = !open;
            if (open) {
              p.classList.remove('s6-lc-clamp');
              reclamp = 0;
              const lh = parseFloat(getComputedStyle(p).lineHeight) || 1;
              p.style.height = h(Math.max(CLAMP, Math.round(p.scrollHeight / lh)));
            } else {
              p.style.height = h(CLAMP);
              if (ctx.reduced) p.classList.add('s6-lc-clamp'); else reclamp = 620;
            }
            sync();
          };
          p.style.height = h(CLAMP);
          sync();
          box.addEventListener('click', () => { manual = true; toggle(); });
          if (ctx.reduced) return;
          ctx.raf((t, dt) => {
            if (reclamp > 0 && (reclamp -= dt) <= 0 && !open) p.classList.add('s6-lc-clamp');
            if (!manual && document.activeElement !== box && (T += dt) > (open ? 3600 : 2600)) { T = 0; toggle(); }
          });
        }
      }
    ]
  });
})();
