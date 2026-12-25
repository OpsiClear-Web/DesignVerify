// The measured page with the selected elements outlined, and a close-up of one of them. Only the
// presentation scales; each frame keeps its real viewport. Where there is no room for both, the
// stylesheet hides the whole page, and Up and Down go from one element to the next.
// A page opened elsewhere arrives as a picture, with the elements as boxes on it.
window.AuditPreview = function (figure, title) {
  'use strict';
  const HEIGHT = 800, MOST = 1000;

  function element(tag, className, text = '') {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    return node;
  }

  function view(className) {
    const sheet = element('div', `sheet ${className}`), stage = element('div', 'stage');
    const host = element('div', 'page'), marks = element('div', 'marks');
    marks.setAttribute('aria-hidden', 'true');
    stage.append(host, marks);
    sheet.append(stage);
    let frame = null, height = HEIGHT;

    function rects(places) {
      if (!frame) return places.map(({box}) => box);
      const doc = frame.contentDocument, range = doc.createRange();
      return places.map(({where}) => {
        range.selectNode(AuditFrame.find(doc, where));
        return range.getBoundingClientRect();
      });
    }
    return {
      sheet, rects,
      // A picture has its full length on the stage, so nothing in it scrolls.
      get page() { return frame ? frame.contentDocument.scrollingElement : {scrollHeight: 0, scrollTop: 0, scrollTo() {}}; },
      // A new frame beside what is shown now, out of sight until `take` puts it in its place.
      mount() {
        const next = element('iframe', 'pending');
        next.title = title;
        host.append(next);
        return next;
      },
      // Moving a frame would empty it, so remove everything else.
      take(next) {
        frame = next;
        height = HEIGHT;
        next.className = '';
        marks.replaceChildren();
        for (const node of [...host.children]) if (node !== next) node.remove();
      },
      paste(image, tall) {
        frame = null;
        height = tall;
        marks.replaceChildren();
        host.replaceChildren(image);
      },
      resize(width) { if (frame) frame.style.width = `${width}px`; },
      // Scroll the page first, then slide the frame over what it can't scroll to.
      moveTo(left, top, scale, width, places, onSelect) {
        const {page} = this, seenX = sheet.clientWidth / scale, seenY = sheet.clientHeight / scale;
        const last = Math.max(height, page.scrollHeight) - seenY;
        const y = Math.max(0, Math.min(top, last)), x = Math.max(0, Math.min(left, width - seenX));
        page.scrollTo({top: y, behavior: 'instant'});
        const slide = Math.max(0, Math.min(y - page.scrollTop, height - seenY));
        const inset = Math.max(0, (sheet.clientWidth - width * scale) / 2);
        stage.style.width = `${width}px`;
        stage.style.height = `${height}px`;
        stage.style.transform = `translate(${inset - x * scale}px, ${-slide * scale}px) scale(${scale})`;
        stage.style.setProperty('--px', `${1 / scale}px`);
        marks.replaceChildren(...rects(places).map((rect, index) => {
          const mark = document.createElement('span');
          mark.style.cssText = `left:${rect.x}px;top:${rect.y}px;width:${rect.width}px;height:${rect.height}px`;
          if (onSelect && places.length > 1) mark.addEventListener('click', () => onSelect(index));
          return mark;
        }));
        return {y, last};
      }
    };
  }

  const DESTYLE_CSS = '*,*::before,*::after{background:transparent!important;background-image:none!important;color:#111!important;box-shadow:none!important;text-shadow:none!important;border-radius:0!important;filter:none!important;backdrop-filter:none!important;}body,html{background:#fff!important;}div,section,article,main,header,footer,nav,aside,form,button,input,select,textarea,table,th,td,a,dialog{outline:1px solid #888!important;outline-offset:-1px!important;}';
  const whole = view('whole'), close = view('close');
  const caption = element('figcaption', 'site-note'), status = element('span', '');
  const grey = element('button', 'site-action quiet', 'Greyscale');
  const destyle = element('button', 'site-action quiet', 'De-style');
  const up = element('button', 'site-action quiet', 'Up'), down = element('button', 'site-action quiet', 'Down');
  grey.type = destyle.type = up.type = down.type = 'button';
  grey.setAttribute('aria-pressed', 'false');
  destyle.setAttribute('aria-pressed', 'false');
  status.setAttribute('role', 'status');
  caption.append(status, grey, destyle, up, down);
  figure.replaceChildren(whole.sheet, close.sheet, caption);
  // The page's own width, and how far it can be enlarged before a picture of it blurs.
  let full = 1280, sharp = 2, destyled = false;
  function applyDestyle(sheet) {
    const doc = sheet.sheet.querySelector('iframe:not(.pending)')?.contentDocument;
    if (!doc?.head) return;
    let tag = doc.head.querySelector('style[data-dv-destyle]');
    if (destyled && !tag) {
      tag = doc.createElement('style');
      tag.setAttribute('data-dv-destyle', '1');
      tag.textContent = DESTYLE_CSS;
      doc.head.append(tag);
    } else if (!destyled && tag) {
      tag.remove();
    }
  }
  // What is outlined, how many there are, which one the close-up shows if it is alone, and how far down the whole page is.
  // `held` is where the reader has moved it, if they have.
  let places = [], count = 0, chosen = 0, narrow = false, ready = false, position = 0, held = null;
  const width = () => narrow ? 320 : full;
  // A phone's page sits in the middle, large enough to read.
  const span = () => width() <= 640 ? 2 * width() : Math.max(1280, width());
  const alone = () => !close.sheet.hidden && getComputedStyle(whole.sheet).visibility === 'hidden';

  // They keep their focus at either end, so they can't be disabled.
  function steps(needed, atTop, atEnd) {
    up.hidden = down.hidden = !needed;
    up.ariaDisabled = atTop ? 'true' : null;
    down.ariaDisabled = atEnd ? 'true' : null;
  }

  function choosePlace(index) {
    chosen = Math.max(0, Math.min(index, places.length - 1));
    held = null;
    draw();
  }

  function moveTo(top) {
    const {y, last} = whole.moveTo(0, top, whole.sheet.clientWidth / span(), width(), places, choosePlace);
    position = y;
    if (!alone()) {
      if (places.length > 1) steps(true, !chosen, chosen === places.length - 1);
      else steps(last >= 1, y <= 0, y >= last - 1);
    }
  }

  function describe(single) {
    const words = [];
    if ((single || !close.sheet.hidden) && places.length > 1) words.push(`Place ${chosen + 1} of ${count}.`);
    if (count > places.length) words.push(`Only the first ${places.length} of ${count} are outlined.`);
    // It is read out when it changes.
    if (status.textContent !== words.join(' ')) status.textContent = words.join(' ');
    caption.hidden = false;
  }

  function draw() {
    if (!ready || !whole.sheet.clientWidth) return;
    whole.resize(width());
    close.sheet.hidden = narrow || !places.length;
    const single = alone(), place = places[chosen], [first] = whole.rects(place ? [place] : []);
    const seen = whole.sheet.clientHeight / whole.sheet.clientWidth * span();
    const top = first ? first.y + whole.page.scrollTop : 0;
    moveTo(held ?? (top < seen * .8 ? 0 : top - seen / 3));
    if (single) steps(places.length > 1, !chosen, chosen === places.length - 1);
    describe(single);
    if (close.sheet.hidden) return;
    const scale = Math.min(sharp, close.sheet.clientWidth / 240);
    const seenX = close.sheet.clientWidth / scale, seenY = close.sheet.clientHeight / scale;
    close.moveTo(first.x + Math.min(first.width, seenX - 24) / 2 - seenX / 2,
                 top + Math.min(first.height, seenY - 24) / 2 - seenY / 2, scale, full, places, choosePlace);
  }

  function step(direction) {
    if (alone() || places.length > 1) {
      choosePlace(chosen + direction);
    } else {
      moveTo(position + direction * .85 * whole.sheet.clientHeight * span() / whole.sheet.clientWidth);
      held = position;
    }
  }
  grey.addEventListener('click', () => {
    const on = grey.getAttribute('aria-pressed') !== 'true';
    grey.setAttribute('aria-pressed', String(on));
    whole.sheet.classList.toggle('greyscale', on);
    close.sheet.classList.toggle('greyscale', on);
  });
  destyle.addEventListener('click', () => {
    destyled = destyle.getAttribute('aria-pressed') !== 'true';
    destyle.setAttribute('aria-pressed', String(destyled));
    applyDestyle(whole);
    applyDestyle(close);
  });
  up.addEventListener('click', () => step(-1));
  down.addEventListener('click', () => step(1));
  new ResizeObserver(draw).observe(figure);

  return {
    figure,
    // Measure a page and give the report to `read`. The page now shown stays until all of that has worked.
    async load(html, options, read) {
      const frames = [whole.mount(), close.mount()];
      try {
        const report = await AuditFrame.inspect(frames[0], html, options);
        await AuditFrame.render(frames[1], html, options);
        const result = read(report);
        options.signal.throwIfAborted();
        whole.take(frames[0]);
        close.take(frames[1]);
        destyle.hidden = false;
        applyDestyle(whole);
        applyDestyle(close);
        [full, sharp, ready] = [1280, 2, true];
        return result;
      } catch (error) {
        for (const frame of frames) frame.remove();
        throw error;
      }
    },
    // Show a picture of a page, given the page's size in CSS px. False if there is nothing fit to show.
    async paste(picture, signal) {
      const image = new Image();
      image.alt = title;
      if (picture) await new Promise(resolve => {
        image.onload = image.onerror = resolve;
        image.src = picture.data;
      });
      signal.throwIfAborted();
      // A small file can unpack into a picture that fills the memory.
      const pixels = image.naturalWidth * image.naturalHeight;
      ready = pixels > 0 && pixels <= 5e7;
      if (!ready) return false;
      const copy = image.cloneNode();
      copy.alt = '';
      whole.paste(image, picture.height);
      close.paste(copy, picture.height);
      destyle.hidden = true;
      full = picture.width;
      sharp = Math.min(2, 2.5 * image.naturalWidth / full);
      return true;
    },
    // How the reader has moved the picture. `show` can put it back like that.
    get moved() { return {chosen, held}; },
    show(selection, small = false, moved = {}) {
      places = selection.slice(0, MOST);
      count = selection.length;
      chosen = Math.min(moved.chosen || 0, Math.max(0, places.length - 1));
      held = moved.held ?? null;
      narrow = small;
      draw();
    }
  };
};
