// The measured page with the selected elements outlined, and a close-up of the
// first one. Only the presentation scales; each frame keeps its real viewport.
// A page opened elsewhere arrives as a picture, with the elements as boxes on it.
window.AuditPreview = function (figure, title) {
  'use strict';
  const HEIGHT = 800;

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
      if (!frame) return places.slice(0, 200).map(({box}) => box);
      const doc = frame.contentDocument, range = doc.createRange();
      return places.slice(0, 200).map(({where}) => {
        const node = AuditFrame.find(doc, where);
        if (node.nodeType !== 3) return node.getBoundingClientRect();
        range.selectNodeContents(node);
        return range.getBoundingClientRect();
      });
    }
    function show(node) {
      marks.replaceChildren();
      host.replaceChildren(...node ? [node] : []);
    }
    return {
      sheet, rects,
      // A picture has its full length on the stage, so nothing in it scrolls.
      get page() { return frame ? frame.contentDocument.scrollingElement : {scrollHeight: 0, scrollTop: 0, scrollTo() {}}; },
      mount() {
        frame = document.createElement('iframe');
        frame.title = title;
        height = HEIGHT;
        show(frame);
        return frame;
      },
      paste(image, tall) {
        frame = null;
        height = tall;
        show(image);
      },
      clear() {
        frame = null;
        show();
      },
      resize(width) { if (frame) frame.style.width = `${width}px`; },
      // Scroll the page first, then slide the frame over what it can't scroll to.
      moveTo(left, top, scale, width, places) {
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
        marks.replaceChildren(...rects(places).map(rect => {
          const mark = document.createElement('span');
          mark.style.cssText = `left:${rect.x}px;top:${rect.y}px;width:${rect.width}px;height:${rect.height}px`;
          return mark;
        }));
        return {y, last};
      }
    };
  }

  const whole = view('whole'), close = view('close');
  const caption = element('figcaption', 'site-note'), status = element('span', '');
  const up = element('button', 'site-action quiet', 'Up'), down = element('button', 'site-action quiet', 'Down');
  up.type = down.type = 'button';
  status.setAttribute('role', 'status');
  caption.append(status, up, down);
  figure.replaceChildren(whole.sheet, close.sheet, caption);
  // The page's own width, and how far it can be enlarged before a picture of it blurs.
  let full = 1280, sharp = 2;
  let places = [], narrow = false, ready = false, position = 0;
  const width = () => narrow ? 320 : full;
  // A phone's page sits in the middle, large enough to read.
  const span = () => width() <= 640 ? 2 * width() : Math.max(1280, width());

  function moveTo(top) {
    const {y, last} = whole.moveTo(0, top, whole.sheet.clientWidth / span(), width(), places);
    position = y;
    up.hidden = down.hidden = last < 1;
    up.disabled = y <= 0;
    down.disabled = y >= last - 1;
  }

  function draw() {
    if (!ready || !whole.sheet.clientWidth) return;
    whole.resize(width());
    close.sheet.hidden = narrow || !places.length;
    const [first] = whole.rects(places);
    const seen = whole.sheet.clientHeight / whole.sheet.clientWidth * span();
    const top = first ? first.y + whole.page.scrollTop : 0;
    moveTo(top < seen * .8 ? 0 : top - seen / 3);
    if (close.sheet.hidden) return;
    const scale = Math.min(sharp, close.sheet.clientWidth / 240);
    const seenX = close.sheet.clientWidth / scale, seenY = close.sheet.clientHeight / scale;
    close.moveTo(first.x + Math.min(first.width, seenX - 24) / 2 - seenX / 2,
                 top + Math.min(first.height, seenY - 24) / 2 - seenY / 2, scale, full, places);
  }

  const step = direction => moveTo(position + direction * .85 * whole.sheet.clientHeight * span() / whole.sheet.clientWidth);
  up.addEventListener('click', () => step(-1));
  down.addEventListener('click', () => step(1));
  new ResizeObserver(draw).observe(figure);

  return {
    figure,
    async load(html, options) {
      ready = false;
      status.textContent = '';
      up.hidden = down.hidden = close.sheet.hidden = true;
      close.clear();
      const measured = await AuditFrame.inspect(whole.mount(), html, options);
      await AuditFrame.render(close.mount(), html, options);
      [full, sharp] = [1280, 2];
      ready = true;
      return measured;
    },
    // Show a picture of a page, given the page's size in CSS px. False if there is nothing fit to show.
    async paste(picture) {
      if (!picture) return false;
      const image = new Image();
      image.alt = title;
      await new Promise(resolve => {
        image.onload = image.onerror = resolve;
        image.src = picture.data;
      });
      // A small file can unpack into a picture that fills the memory.
      const pixels = image.naturalWidth * image.naturalHeight;
      if (!pixels || pixels > 5e7) return false;
      const copy = image.cloneNode();
      copy.alt = '';
      whole.paste(image, picture.height);
      close.paste(copy, picture.height);
      full = picture.width;
      sharp = Math.min(2, 2.5 * image.naturalWidth / full);
      return ready = true;
    },
    clear() {
      ready = false;
      whole.clear();
      close.clear();
    },
    show(selection, small = false) {
      places = selection;
      narrow = small;
      status.textContent = `At ${Math.round(width())} px wide`;
      if (places.length && !narrow) status.append(element('span', 'both', ', with a close-up'));
      draw();
    }
  };
};
