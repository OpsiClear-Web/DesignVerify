/* Chapter 09 · Components — small, real UI components; each one demos itself until you touch it. */
(() => {
  const { el } = VC;

  /* ---------- shared helpers ---------- */
  const P = {
    check: 'M3.5 8.5l3 3 6-7',
    chev: 'M4 6l4 4 4-4',
    x: 'M5 5l6 6M11 5l-6 6',
    plus: 'M8 3.5v9M3.5 8h9',
    bell: 'M4 11.5V7a4 4 0 0 1 8 0v4.5l1 1.2H3zM6.6 14.2a1.5 1.5 0 0 0 2.8 0',
    chat: 'M2.5 3.5h11v7.5H7.2L4.5 13.4V11h-2z',
    folder: 'M2 4.5C2 3.7 2.7 3 3.5 3h3L8 4.5h4.5c.8 0 1.5.7 1.5 1.5v5.5c0 .8-.7 1.5-1.5 1.5h-9c-.8 0-1.5-.7-1.5-1.5z',
    file: 'M4 2h5l3 3v9H4zM9 2v3h3',
    link: 'M7 9a2.5 2.5 0 0 0 3.5 0l2-2A2.5 2.5 0 0 0 9 3.5l-.8.8M9 7a2.5 2.5 0 0 0-3.5 0l-2 2A2.5 2.5 0 0 0 7 12.5l.8-.8',
    mail: 'M2 4h12v8H2zM2.5 4.5L8 9l5.5-4.5',
    code: 'M6 4.5L2.5 8 6 11.5M10 4.5L13.5 8 10 11.5',
    trash: 'M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 9h5.8l.6-9',
  };
  const ic = k => `<svg class="s9-ic" viewBox="0 0 16 16" aria-hidden="true"><path d="${P[k]}"/></svg>`;
  const L = (w, c = '') => `<i class="s9-ln${c && ' ' + c}" style="width:${w}%"></i>`;
  const lines = ws => ws.map(w => L(w)).join('');
  const $ = (r, s) => r.querySelector(s);
  const $$ = (r, s) => [...r.querySelectorAll(s)];
  const restart = (n, c) => { n.classList.remove(c); void n.offsetWidth; n.classList.add(c); };
  const mount = (stage, cls, html) => { const r = el('div', 's9 ' + cls, html); stage.append(r); return r; };

  function navigate(buttons, select) {
    buttons.forEach((b, i) => b.addEventListener('keydown', e => {
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      let next;
      switch (e.key) {
        case 'ArrowLeft': case 'ArrowUp': next = (i + buttons.length - 1) % buttons.length; break;
        case 'ArrowRight': case 'ArrowDown': next = (i + 1) % buttons.length; break;
        case 'Home': next = 0; break;
        case 'End': next = buttons.length - 1; break;
        default: return;
      }
      e.preventDefault();
      select?.(next);
      buttons[next].focus();
    }));
  }

  function selectOne(buttons, attr, i) {
    buttons.forEach((b, j) => {
      b.setAttribute(attr, j === i);
      b.tabIndex = j === i ? 0 : -1;
    });
  }

  // A preview can be open without focus. Consume Escape only while it is open.
  function dismissOnEscape(anchor, close) {
    window.addEventListener('keydown', e => {
      if (e.key !== 'Escape' || !anchor.classList.contains('s9-on')) return;
      e.preventDefault();
      e.stopPropagation();
      close();
    }, true);
  }

  function floating(stage, anchor, choose) {
    const [btn, panel] = anchor.children, items = $$(panel, 'button');
    const isOpen = () => anchor.classList.contains('s9-on');
    const hi = i => items.forEach((b, j) => b.classList.toggle('s9-hi', j === i));
    const set = v => {
      anchor.classList.toggle('s9-on', v);
      btn.setAttribute('aria-expanded', v);
      panel.inert = !v;
      if (!v) hi(-1);
    };
    const open = last => {
      set(true);
      ($(panel, '[aria-selected="true"]') || items[last ? items.length - 1 : 0]).focus();
    };
    const close = () => { set(false); btn.focus(); };
    btn.addEventListener('click', () => isOpen() ? close() : open());
    btn.addEventListener('keydown', e => {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      e.preventDefault();
      open(e.key === 'ArrowUp');
    });
    items.forEach((b, i) => {
      b.tabIndex = -1;
      b.addEventListener('click', () => { choose(i); close(); });
    });
    navigate(items);
    dismissOnEscape(anchor, close);
    anchor.addEventListener('keydown', e => { if (e.key === 'Tab' && isOpen()) close(); });
    stage.addEventListener('pointerdown', e => { if (isOpen() && !anchor.contains(e.target)) set(false); });
    return { btn, items, set, hi };
  }

  // Keep scripted taps on the demo clock, including their delay. Once the user
  // takes over, only Restart should resume the script or change their choices.
  function auto(stage, ctx, steps) {
    if (ctx.reduced) return;
    if (typeof steps === 'function') steps = [steps];
    let playing = true, k = 0, due = 1500, pending, delay;
    const press = (b, fn) => { restart(b, 's9-tap'); pending = fn; delay = 170; };
    const stop = () => {
      if (!playing) return;
      playing = false;
      stage.querySelectorAll('.s9-hi, .s9-tap').forEach(b => b.classList.remove('s9-hi', 's9-tap'));
    };
    for (const e of ['pointerdown', 'keydown', 'focusin', 'click']) stage.addEventListener(e, stop, { capture: true, once: true });
    ctx.raf((t, dt) => {
      if (!playing) return;
      if (pending && (delay -= dt) <= 0) { pending(); pending = null; }
      if ((due -= dt) <= 0) due = steps[k++ % steps.length](press);
    });
  }

  const ILL = `<svg class="s9-ill" viewBox="0 0 72 52" aria-hidden="true">
    <rect class="s9-ill-box" x="10" y="14" width="52" height="32" rx="6"/>
    <path class="s9-ill-ln" d="M10 31h13l3 5h20l3-5h13"/>
    <path class="s9-ill-ac" d="M57 3v8M53 7h8M15 5v5M12.5 7.5h5"/>
    <circle class="s9-ill-dot" cx="36" cy="6" r="2"/></svg>`;

  VC.section({
    items: [
      {
        name: 'Modal / Dialog',
        hint: 'click',
        setup(stage, ctx) {
          const files = ['report.pdf', 'notes.md', 'photo.jpg'];
          const r = mount(stage, 's9-modal', `<div class="s9-app">
            <div class="s9-head"><b>Demo files</b><button class="s9-btn s9-sm" aria-haspopup="dialog" aria-controls="delete-file">${ic('trash')}Delete</button></div>
            <div class="s9-body" tabindex="-1">${files.map((f, i) => `<div class="s9-row">${ic('file')}<span>${f}</span>${L(16 + i * 7)}</div>`).join('')}</div>
            <div class="s9-scrim"></div>
            <div class="s9-dlg" id="delete-file" role="dialog" aria-modal="true" aria-labelledby="delete-title" aria-describedby="delete-note">
              <span class="s9-dlg-ic">${ic('trash')}</span><b id="delete-title"></b><p id="delete-note">Only the demo list changes.</p>
              <div class="s9-acts"><button class="s9-btn">Cancel</button><button class="s9-btn s9-pri">Delete</button></div>
            </div></div>`);
          const head = $(r, '.s9-head'), body = $(r, '.s9-body'), open = $(head, 'button');
          const dlg = $(r, '.s9-dlg'), [cancel, confirm] = $$(dlg, 'button');
          const set = v => {
            r.classList.toggle('s9-on', v);
            head.inert = body.inert = v;
            dlg.inert = !v;
            if (v) $(dlg, 'b').textContent = `Delete ${$(body, 'span').textContent}?`;
          };
          const close = () => { set(false); (open.disabled ? body : open).focus(); };
          open.addEventListener('click', () => { set(true); cancel.focus(); });
          cancel.addEventListener('click', close);
          $(r, '.s9-scrim').addEventListener('click', close);
          dismissOnEscape(r, close);
          dlg.addEventListener('keydown', e => {
            if (e.key !== 'Tab') return;
            e.preventDefault();
            (e.target === cancel ? confirm : cancel).focus();
          });
          confirm.addEventListener('click', () => {
            body.firstElementChild.remove();
            if (!body.firstElementChild) {
              open.disabled = true;
              body.textContent = 'No files left.';
            }
            close();
          });
          set(ctx.reduced);
          auto(stage, ctx, [
            press => (press(open, () => set(true)), 2600),
            press => (press(cancel, () => set(false)), 1900),
          ]);
        }
      },
      {
        name: 'Popover',
        hint: 'click',
        setup(stage, ctx) {
          const opts = [['link', 'Copy link'], ['mail', 'Email'], ['code', 'Embed']];
          const r = mount(stage, 's9-popover', `<div class="s9-card">
            <div class="s9-head"><b>Q3 report</b><div class="s9-anchor">
              <button class="s9-btn s9-sm" aria-haspopup="menu" aria-controls="share-options" aria-expanded="false">${ic('link')}Share</button>
              <div class="s9-float s9-pop" role="menu" id="share-options" aria-label="Share">${opts.map(([i, t]) => `<button role="menuitem">${ic(i)}${t}</button>`).join('')}</div>
            </div></div>
            <div>${lines([94, 82, 90, 64, 78])}</div><div role="status"></div></div>`);
          const { btn, items, set, hi } = floating(stage, $(r, '.s9-anchor'), i => {
            $(r, '[role=status]').textContent = `Simulated: ${opts[i][1]}`;
          });
          set(ctx.reduced);
          let k = 0;
          auto(stage, ctx, [
            press => (press(btn, () => set(true)), 1100),
            () => (hi(k % 3), 800),
            press => (press(items[k++ % 3], () => set(false)), 2000),
          ]);
        }
      },
      {
        name: 'Toast / Snackbar',
        hint: 'click',
        setup(stage, ctx) {
          const r = mount(stage, 's9-toaster', `<div class="s9-app">
            <div class="s9-head"><b>Draft<span class="s9-mono">Unsaved</span></b><button class="s9-btn s9-sm">${ic('link')}Copy link</button><button class="s9-btn s9-sm s9-ink">Save</button></div>
            <div class="s9-body">${L(54, 's9-h')}${lines([96, 88, 92, 70])}</div>
            <div class="s9-toasts" role="status"></div></div>`);
          const box = $(r, '.s9-toasts'), btns = $$(r, '.s9-head button'), count = $(r, '.s9-head .s9-mono');
          let saves = 0;
          const changeSaves = delta => {
            saves += delta;
            count.textContent = saves ? `${saves} ${saves === 1 ? 'save' : 'saves'}` : 'Unsaved';
          };
          function toast(msg, undo) {
            while (box.children.length >= 3) box.firstElementChild.remove();
            const t = el('div', 's9-toast', `${ic('check')}<span>${msg} (demo)</span>${undo ? '<button>Undo</button>' : ''}`);
            if (undo) t.lastChild.addEventListener('click', () => {
              btns[1].focus();
              t.inert = true;
              if (ctx.reduced) t.remove();
              else t.classList.add('s9-out');
              changeSaves(-1);
              toast('Save undone');
            });
            t.addEventListener('animationend', e => { if (e.target === t) t.remove(); });
            box.append(t);
          }
          const fire = [() => toast('Link copied'), () => { changeSaves(1); toast('Draft saved', true); }];
          btns.forEach((b, i) => b.addEventListener('click', fire[i]));
          let k = 0;
          auto(stage, ctx, press => { const i = k++ % 3 ? 1 : 0; press(btns[i], fire[i]); return 1300 + (k % 3) * 550; });
        }
      },
      {
        name: 'Tabs',
        hint: 'click',
        setup(stage, ctx) {
          const spec = [['Weight', '1.2 kg'], ['Size', '24 × 16 cm'], ['Battery', '12 h']];
          const panels = [
            `<div class="s9-ov"><i class="s9-img"></i><div>${L(70, 's9-h')}${lines([100, 92, 64])}</div></div>`,
            `<dl class="s9-dl">${spec.map(([k, v]) => `<dt>${k}</dt><dd class="s9-mono">${v}</dd>`).join('')}</dl>`,
            `<div class="s9-rev"><span class="s9-stars">★★★★<i>★</i></span><b class="s9-mono">4.2</b><span class="s9-mono">· 128</span></div>${lines([96, 84, 58])}`,
          ];
          const r = mount(stage, 's9-tabs', `<div class="s9-card">
            <div class="s9-tablist" role="tablist" aria-label="Product">${['Overview', 'Specs', 'Reviews'].map((n, i) => `<button role="tab" id="tab-${i}" aria-controls="panel-${i}">${n}</button>`).join('')}<i class="s9-ind"></i></div>
            <div class="s9-panels">${panels.map((p, i) => `<div class="s9-panel" role="tabpanel" id="panel-${i}" aria-labelledby="tab-${i}" tabindex="0">${p}</div>`).join('')}</div></div>`);
          const list = $(r, '.s9-tablist'), tabs = $$(r, '[role=tab]'), pans = $$(r, '.s9-panel');
          let cur = 0;
          const set = i => {
            cur = i;
            list.style.setProperty('--i', i);
            selectOne(tabs, 'aria-selected', i);
            pans.forEach((p, j) => { p.classList.toggle('s9-on', j === i); p.inert = j !== i; p.style.setProperty('--d', j < i ? -1 : 1); });
          };
          tabs.forEach((t, i) => t.addEventListener('click', () => set(i)));
          navigate(tabs, set);
          set(ctx.reduced ? 1 : 0);
          auto(stage, ctx, press => { const n = (cur + 1) % 3; press(tabs[n], () => set(n)); return 2000; });
        }
      },
      {
        name: 'Accordion',
        hint: 'click',
        setup(stage, ctx) {
          const data = [['Shipping', '3–5 days', [94, 70]], ['Returns', '30 days', [88, 76]], ['Warranty', '2 years', [92, 58]]];
          const r = mount(stage, 's9-acc', `<div class="s9-card">${data.map(([h, v, w], i) => `<div class="s9-acc-i">
            <button class="s9-acc-h" id="header-${i}" aria-controls="section-${i}" aria-expanded="false"><span>${h}</span>${ic('chev')}</button>
            <div class="s9-acc-b" id="section-${i}" role="region" aria-labelledby="header-${i}"><div><div class="s9-acc-in"><span class="s9-tag s9-mono">${v}</span>${lines(w)}</div></div></div></div>`).join('')}</div>`);
          const items = $$(r, '.s9-acc-i'), heads = $$(r, '.s9-acc-h');
          let cur = -1;
          const set = i => {
            cur = i;
            items.forEach((it, j) => { it.classList.toggle('s9-on', j === i); heads[j].setAttribute('aria-expanded', j === i); it.lastElementChild.inert = j !== i; });
          };
          heads.forEach((h, i) => h.addEventListener('click', () => set(cur === i ? -1 : i)));
          navigate(heads);
          set(ctx.reduced ? 1 : 0);
          auto(stage, ctx, press => { const n = (cur + 1) % 3; press(heads[n], () => set(n)); return 2100; });
        }
      },
      {
        name: 'Dropdown / Select',
        hint: 'click',
        setup(stage, ctx) {
          const opts = [['Standard', 'Free'], ['Express', '$9'], ['Overnight', '$19'], ['Pickup', 'Free']];
          const r = mount(stage, 's9-dd', `<div class="s9-dd-box"><span class="s9-lbl" id="delivery">Delivery</span><div class="s9-anchor">
            <button class="s9-sel" aria-labelledby="delivery value" aria-controls="options" aria-haspopup="listbox" aria-expanded="false"><span id="value"></span>${ic('chev')}</button>
            <div class="s9-float s9-list" id="options" role="listbox" aria-labelledby="delivery">${opts.map(([t, p]) => `<button role="option">${ic('check')}<span>${t}</span><em class="s9-mono">${p}</em></button>`).join('')}</div>
            </div></div>`);
          const { btn: sel, items, set, hi } = floating(stage, $(r, '.s9-anchor'), choose);
          let val;
          function choose(i) {
            val = i;
            sel.firstElementChild.textContent = opts[i][0];
            items.forEach((b, j) => b.setAttribute('aria-selected', j === i));
          }
          choose(0);
          set(ctx.reduced);
          auto(stage, ctx, [
            press => (press(sel, () => set(true)), 1000),
            () => (hi((val + 1) % 4), 750),
            press => { const n = (val + 1) % 4; press(items[n], () => { choose(n); set(false); }); return 2000; },
          ]);
        }
      },
      {
        name: 'Breadcrumb',
        hint: 'click',
        setup(stage, ctx) {
          const CHAIN = ['Home', 'Projects', 'Website', 'Assets'];
          const TREE = { Home: ['Projects', 'Photos', 'Notes'], Projects: ['Website', 'App', 'Archive'], Website: ['Assets', 'Pages', 'Styles'], Assets: ['logo.svg', 'hero.jpg', 'icon.png'] };
          const kids = n => TREE[n] || ['notes.md', 'todo.txt'];
          const r = mount(stage, 's9-bc', `<div class="s9-app"><nav class="s9-trail" aria-label="Breadcrumb"></nav><div class="s9-body"></div></div>`);
          const trail = $(r, '.s9-trail'), page = $(r, '.s9-body');
          let path = [];
          const go = p => {
            path = p;
            const last = p.length - 1, list = kids(p[last]);
            trail.innerHTML = p.map((n, i) => (i < last
              ? `<button class="s9-crumb" data-i="${i}">${n}</button><span class="s9-sep" aria-hidden="true">›</span>`
              : `<span class="s9-cur" aria-current="page" tabindex="-1">${n}</span>`)).join('');
            page.innerHTML = `<div class="s9-pg-h"><b>${p[last]}</b><span class="s9-mono">${list.length} items</span></div>
              <div class="s9-tiles">${list.map(c => (c.includes('.')
                ? `<div class="s9-tile">${ic('file')}<span>${c}</span></div>`
                : `<button class="s9-tile" data-c="${c}">${ic('folder')}<span>${c}</span></button>`)).join('')}</div>`;
            if (!ctx.reduced) restart(page, 's9-in');
          };
          const up = b => go(path.slice(0, +b.dataset.i + 1));
          const down = b => go([...path, b.dataset.c]);
          r.addEventListener('click', e => {
            const b = e.target.closest('[data-i], [data-c]');
            if (!b) return;
            (b.dataset.c ? down : up)(b);
            $(trail, '.s9-cur').focus();
          });
          go(ctx.reduced ? CHAIN : CHAIN.slice(0, 2));
          let k = 0;
          auto(stage, ctx, press => {
            if (path.length < CHAIN.length) {
              const tile = $(page, `[data-c="${CHAIN[path.length]}"]`);
              press(tile, () => down(tile));
            } else {
              const b = $(trail, `[data-i="${k++ % 2}"]`);
              press(b, () => up(b));
            }
            return 1700;
          });
        }
      },
      {
        name: 'Stepper',
        hint: 'click',
        setup(stage, ctx) {
          const steps = ['Cart', 'Address', 'Payment', 'Review'];
          const W = [[92, 66], [96, 78], [84, 58], [90, 72], [70, 44]];
          const r = mount(stage, 's9-stepper', `<div class="s9-card">
            <ol class="s9-steps">${steps.map((s, i) => `<li><span class="s9-dot"><b class="s9-mono">${i + 1}</b>${ic('check')}</span><em>${s}</em></li>`).join('')}</ol>
            <div class="s9-st-body"><span class="s9-mono"></span><div></div></div>
            <div class="s9-acts"><button class="s9-btn">Back</button><button class="s9-btn s9-pri">Next</button></div></div>`);
          const lis = $$(r, 'li'), body = $(r, '.s9-st-body'), [back, next] = $$(r, '.s9-acts button');
          let cur = 0;
          const set = i => {
            cur = i;
            lis.forEach((li, j) => {
              li.classList.toggle('s9-done', j < i);
              li.classList.toggle('s9-now', j === i);
              if (j === i) li.setAttribute('aria-current', 'step');
              else li.removeAttribute('aria-current');
            });
            body.firstElementChild.textContent = i < 4 ? `Step ${i + 1} of 4` : 'All done ✓';
            body.lastElementChild.innerHTML = lines(W[i]);
            back.disabled = i === 0;
            next.textContent = i < 3 ? 'Next' : i === 3 ? 'Finish' : 'Restart';
            if (!ctx.reduced) restart(body, 's9-in');
          };
          const advance = () => set(cur < 4 ? cur + 1 : 0);
          back.addEventListener('click', () => { set(cur - 1); if (back.disabled) next.focus(); });
          next.addEventListener('click', advance);
          set(ctx.reduced ? 2 : 0);
          auto(stage, ctx, press => { const hold = cur === 3 ? 2800 : 1500; press(next, advance); return hold; });
        }
      },
      {
        name: 'Segmented Control',
        hint: 'click',
        setup(stage, ctx) {
          const D = [[22, 38, 30, 54, 70, 46, 62, 40], [48, 62, 55, 80, 66, 92, 74, 58], [64, 52, 72, 60, 84, 78, 96, 88]];
          const T = ['312', '2,184', '9,407'];
          const r = mount(stage, 's9-segd', `<div class="s9-card">
            <div class="s9-seg" role="radiogroup" aria-label="Range">${['Day', 'Week', 'Month'].map(o => `<button role="radio">${o}</button>`).join('')}<i class="s9-thumb"></i></div>
            <div class="s9-stat"><b class="s9-mono"></b><span>visits</span></div>
            <div class="s9-bars">${D[0].map((_, k) => `<i style="--k:${k}"></i>`).join('')}</div></div>`);
          const seg = $(r, '.s9-seg'), btns = $$(seg, 'button'), num = $(r, '.s9-stat b'), bars = $$(r, '.s9-bars i');
          let cur = 0;
          const set = i => {
            cur = i;
            seg.style.setProperty('--i', i);
            selectOne(btns, 'aria-checked', i);
            num.textContent = T[i];
            bars.forEach((b, j) => { b.style.height = D[i][j] + '%'; });
          };
          btns.forEach((b, i) => b.addEventListener('click', () => set(i)));
          navigate(btns, set);
          set(ctx.reduced ? 1 : 0);
          auto(stage, ctx, press => { const n = (cur + 1) % 3; press(btns[n], () => set(n)); return 1900; });
        }
      },
      {
        name: 'Chips / Tags',
        hint: 'click',
        setup(stage, ctx) {
          const names = ['Design', 'Motion', 'Color', 'Type', 'Layout', '3D', 'Icons'];
          const r = mount(stage, 's9-chips', `<div class="s9-card">
            <div class="s9-head"><b>Topics</b><span class="s9-mono" tabindex="-1"></span></div>
            <div class="s9-chip-row">${names.map(n => `<span class="s9-chip"><button class="s9-chip-l" aria-pressed="false">${ic('check')}${n}</button><button class="s9-chip-x" aria-label="Remove ${n}">${ic('x')}</button></span>`).join('')}</div></div>`);
          const chips = $$(r, '.s9-chip'), count = $(r, '.s9-head .s9-mono');
          const on = c => c.classList.contains('s9-on');
          const live = () => chips.filter(c => !c.inert);
          const sync = () => { count.textContent = r.querySelectorAll('.s9-chip.s9-on:not([inert])').length + ' selected'; };
          const mark = (c, v) => { c.classList.toggle('s9-on', v); c.firstElementChild.setAttribute('aria-pressed', v); };
          const toggle = c => { mark(c, !on(c)); sync(); };
          const remove = c => {
            c.inert = true;
            c.classList.remove('s9-back');
            if (ctx.reduced) c.hidden = true;
            else c.classList.add('s9-gone');
            sync();
          };
          chips.forEach(c => {
            c.firstElementChild.addEventListener('click', () => toggle(c));
            c.lastElementChild.addEventListener('click', () => {
              const vis = live(), i = vis.indexOf(c);
              remove(c);
              ((vis[i + 1] || vis[i - 1])?.firstElementChild || count).focus();
            });
            c.addEventListener('animationend', e => { if (e.animationName === 's9-chip-out') { c.hidden = true; c.classList.remove('s9-gone'); } });
          });
          const replay = () => {
            chips.forEach((c, i) => {
              const back = c.inert;
              c.inert = c.hidden = false;
              c.classList.remove('s9-gone');
              mark(c, i === 0 || i === 2);
              if (back && !ctx.reduced) restart(c, 's9-back');
            });
            sync();
          };
          replay();
          auto(stage, ctx, press => {
            const vis = live();
            if (vis.length <= 4) { replay(); return 1700; }
            const c = vis[Math.floor(Math.random() * vis.length)];
            if (Math.random() < .3) press(c.lastElementChild, () => remove(c));
            else press(c.firstElementChild, () => toggle(c));
            return 1300;
          });
        }
      },
      {
        name: 'Badge',
        hint: 'click',
        setup(stage, ctx) {
          const r = mount(stage, 's9-badges', `<div class="s9-card">
            <button class="s9-ib" aria-label="Notifications">${ic('bell')}<b class="s9-badge s9-mono"></b></button>
            <button class="s9-ib" aria-label="Messages">${ic('chat')}<i class="s9-pip"></i></button>
            <button class="s9-ib s9-av" aria-label="Profile">AK<i class="s9-pip"></i></button></div>`);
          const [bell, chat, av] = $$(r, '.s9-ib'), badge = $(bell, '.s9-badge');
          let n = 0;
          const count = v => {
            n = v;
            bell.classList.toggle('s9-zero', !v);
            bell.setAttribute('aria-label', v ? `Notifications, ${v} new` : 'Notifications');
            if (!v) return;
            badge.textContent = v > 99 ? '99+' : v;
            if (!ctx.reduced) restart(badge, 's9-bump');
          };
          const dot = (b, v) => {
            b.classList.toggle('s9-zero', !v);
            b.setAttribute('aria-label', (b === chat ? 'Messages' : 'Profile') + (v ? ', new activity' : ', no new activity'));
            if (v && !ctx.reduced) restart(b.lastElementChild, 's9-bump');
          };
          bell.addEventListener('click', () => count(n ? 0 : 3));
          [chat, av].forEach(b => b.addEventListener('click', () => dot(b, b.classList.contains('s9-zero'))));
          count(3); dot(chat, true); dot(av, false);
          auto(stage, ctx, [
            () => (count(n + 1), 1100),
            () => (dot(av, true), 1000),
            () => (count(n + 1), 1300),
            press => (press(bell, () => count(0)), 1200),
            press => (press(chat, () => dot(chat, false)), 1000),
            press => (press(av, () => dot(av, false)), 1500),
            () => (count(1), 1000),
            () => (dot(chat, true), 1100),
            () => (count(n + 1), 1000),
          ]);
        }
      },
      {
        name: 'Empty State',
        hint: 'click',
        setup(stage, ctx) {
          const r = mount(stage, 's9-empty', `<div class="s9-app">
            <div class="s9-head"><b>Projects</b><button class="s9-btn s9-sm">${ic('plus')}New</button></div>
            <div class="s9-body">
              <div class="s9-items" role="list" aria-label="Projects" tabindex="-1"></div>
              <div class="s9-es">${ILL}<b>No projects yet</b><span>Your projects will live here.</span>
                <button class="s9-btn s9-sm s9-pri">${ic('plus')}Create project</button></div>
            </div></div>`);
          const list = $(r, '.s9-items'), [addH, cta] = $$(r, '.s9-btn');
          let n = 0;
          const add = () => {
            n++;
            r.classList.add('s9-has');
            cta.parentElement.inert = true;
            addH.disabled = n === 4;
            const row = el('div', 's9-row s9-new', `${ic('folder')}<span>Untitled project${n > 1 ? ' ' + n : ''}</span><em class="s9-mono">now</em>`);
            row.setAttribute('role', 'listitem');
            list.prepend(row);
          };
          [addH, cta].forEach(b => b.addEventListener('click', () => {
            add();
            (addH.disabled ? list : addH).focus();
          }));
          const replay = () => {
            n = 0;
            list.textContent = '';
            r.classList.remove('s9-has');
            cta.parentElement.inert = false;
            addH.disabled = false;
          };
          auto(stage, ctx, [
            press => (press(cta, add), 1800),
            press => (press(addH, add), 2600),
            () => (replay(), 2600),
          ]);
        }
      },
    ]
  });
})();
