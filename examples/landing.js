(() => {
  'use strict';

  const art = document.getElementById('art');
  const reveal = document.getElementById('art-reveal');
  const motion = document.getElementById('art-motion');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const { sin, cos, PI } = Math;
  const green = '#006955';

  // Pair the two Bézier edges of the stroke, including the tight turn at the heel.
  // Each column is one section of cloth, shared by the two renderings.
  const sections = [];
  function sweep(steps, top, bottom) {
    for (let i = sections.length ? 1 : 0; i <= steps; i++) {
      const t = i / steps;
      const s = 1 - t;
      const cubic = (p, j) => s ** 3 * p[j] + 3 * s * s * t * p[j + 2] +
        3 * s * t * t * p[j + 4] + t ** 3 * p[j + 6];
      const x = cubic(top, 0);
      const y = cubic(top, 1);
      sections.push({ x, y, dx: cubic(bottom, 0) - x, dy: cubic(bottom, 1) - y });
    }
  }
  sweep(225, [38, 131, 117, 48, 219, 157, 296, 247], [38, 131, 121, 161, 182, 304, 265, 372]);
  sweep(50, [296, 247, 308, 260, 313, 260, 326, 246], [265, 372, 293, 397, 317, 411, 349, 388]);
  sweep(410, [326, 246, 484, 91, 639, 44, 804, 20], [349, 388, 504, 270, 616, 113, 804, 20]);

  // Local eddies, stretched along the brush: centre, radii, shear and twist.
  const eddies = [
    [94, 128, 55, 41, .17, 5.9], [169, 187, 76, 57, .8, -4.8],
    [209, 297, 47, 31, 1.1, 4], [247, 239, 54, 48, .97, 2.9],
    [309, 345, 66, 55, .23, 6.2], [317, 269, 38, 28, -.09, -3.1],
    [414, 230, 94, 59, -.79, -4.3], [422, 317, 63, 35, -.68, 4.8],
    [529, 164, 90, 57, -.61, 6.3], [565, 106, 45, 26, -.51, -3.6],
    [640, 105, 67, 40, -.58, -4.2], [734, 54, 53, 22, -.45, 3.6]
  ];

  function point(ctx, column, v, wet) {
    if (wet) {
      v += sin(PI * v) * (.074 * sin(v * 9 + column.x * .023) + .009 * sin(v * 31 - column.x * .046));
    }
    const arch = sin(PI * v) * column.dy;
    let x = column.x + v * column.dx - arch * .15;
    let y = column.y + v * column.dy - arch * .075;
    if (wet) {
      x += 3 * sin(y * .088 + sin(x * .04));
      y += 4 * sin(x * .064 + sin(y * .05));
      for (const e of eddies) {
        const u = (x - e[0]) / e[2];
        if (Math.abs(u) >= 1) continue;
        const w = (y - e[1] - e[4] * (x - e[0])) / e[3];
        const weight = 1 - u * u - w * w;
        if (weight <= 0) continue;
        const angle = e[5] * weight * weight;
        const dx = e[2] * (u * cos(angle) - w * sin(angle));
        x = e[0] + dx;
        y = e[1] + e[3] * (u * sin(angle) + w * cos(angle)) + e[4] * dx;
      }
      x += .62 * sin(y * .37 + sin(x * .55));
      y += .78 * sin(x * .32 + sin(y * .37));
    }
    ctx.lineTo(x, y);
  }

  function thread(ctx, v, wet, reverse = false) {
    for (let i = 0; i < sections.length; i += wet ? 1 : 5) {
      point(ctx, sections[reverse ? sections.length - 1 - i : i], v, wet);
    }
  }

  function wash(ctx, ...colours) {
    const gradient = ctx.createLinearGradient(38, 0, 804, 0);
    colours.forEach((colour, i) => gradient.addColorStop(i / (colours.length - 1), colour));
    return gradient;
  }

  // Keep the fine speckle fixed to its plate when the page is resized.
  function noise() {
    let state = 536;
    return () => (state = state * 16807 % 2147483647) / 2147483647;
  }

  function paint(ctx, width, height) {
    ctx.scale(width / 840, height / 420);
    const jade = wash(ctx, '#136355', '#079887', '#74e6ce', '#088f8d', '#26c295', '#136355');
    const pool = wash(ctx, '#99fae4', '#23bcb6', '#b3f8ff', '#50d9db', '#a8f9dc', '#17afa6');
    const lime = wash(ctx, '#67d793', '#ccff52', '#89ea9e', '#deff70', '#baff47', '#28ae98');
    const snow = '#fafffd';
    ctx.lineJoin = 'round';
    ctx.strokeStyle = '#006352cc';
    ctx.lineWidth = .8;
    for (const [a, b, colour] of [
      [0, 1, pool], [.008, .061, jade], [.024, .043, snow], [.071, .112, snow],
      [.123, .212, lime], [.205, .239, jade], [.25, .307, snow], [.278, .284, jade],
      [.335, .396, jade], [.362, .374, snow], [.406, .438, lime], [.469, .49, snow],
      [.504, .632, jade], [.535, .558, pool], [.582, .615, snow], [.652, .748, snow],
      [.699, .719, pool], [.76, .87, lime], [.839, .883, jade], [.89, .921, snow], [.973, 1, jade]
    ]) {
      ctx.beginPath();
      thread(ctx, a, true);
      thread(ctx, b, true, true);
      ctx.closePath();
      ctx.fillStyle = colour;
      ctx.fill();
      ctx.stroke();
    }
    const random = noise();
    for (let i = 0; i < 55; i++) {
      ctx.beginPath();
      thread(ctx, random(), true);
      ctx.strokeStyle = i % 3 ? '#006e6266' : '#f8ffffaa';
      ctx.lineWidth = .38 + random() * .4;
      ctx.stroke();
    }
    // Detached filaments follow the same currents outside the main stroke.
    ctx.strokeStyle = '#006352ad';
    for (let j = 0; j < 80; j++) {
      const start = Math.floor(random() * (sections.length - 64));
      const length = 5 + Math.floor(random() ** 3 * 58);
      const side = random() < .5 ? -1 : 1;
      const edge = (side + 1) / 2 + side * (.035 + random() ** 2 * .22);
      ctx.beginPath();
      for (let i = 0; i <= length; i++) point(ctx, sections[start + i], edge, true);
      for (let i = length; i >= 0; i--) {
        point(ctx, sections[start + i], edge + side * .03 * sin(PI * i / length), true);
      }
      ctx.fillStyle = j % 4 ? pool : lime;
      ctx.fill();
      ctx.stroke();
    }
  }

  function wire(ctx, width, height) {
    ctx.scale(width / 840, height / 420);
    ctx.strokeStyle = '#178e79';
    ctx.setLineDash([5, 5]);
    ctx.strokeRect(38, 20, 766, 378);
    ctx.beginPath();
    ctx.moveTo(38, 131);
    ctx.lineTo(310, 398);
    ctx.lineTo(804, 20);
    ctx.lineTo(804, 398);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.lineWidth = .7;
    for (const radius of [168, 210, 378]) {
      ctx.beginPath();
      ctx.arc(804, 20, radius, PI / 2, PI);
      ctx.stroke();
    }
    ctx.beginPath();
    thread(ctx, 0, false);
    thread(ctx, 1, false, true);
    ctx.fillStyle = wash(ctx, '#87e9d4', '#f4fff8', '#90f2f0', '#edffce');
    ctx.fill();
    ctx.strokeStyle = green;
    ctx.lineWidth = .95;
    for (let i = 0; i <= 16; i++) {
      ctx.beginPath();
      thread(ctx, .5 - .5 * cos(PI * i / 16), false);
      ctx.stroke();
    }
    ctx.beginPath();
    for (let i = 10; i < sections.length; i += 11) {
      const c = sections[i];
      ctx.moveTo(c.x, c.y);
      for (let j = 1; j <= 18; j++) point(ctx, c, j / 18, false);
    }
    ctx.stroke();
    for (const [x, y, a, b] of [[38, 131, 117, 48], [296, 247, 219, 157], [326, 246, 484, 91],
      [349, 388, 504, 270], [804, 20, 639, 44], [804, 20, 616, 113]]) {
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(a, b);
      ctx.stroke();
      ctx.fillStyle = green;
      ctx.fillRect(x - 5, y - 5, 10, 10);
      ctx.fillStyle = 'white';
      ctx.fillRect(a - 4, b - 4, 8, 8);
      ctx.strokeRect(a - 4, b - 4, 8, 8);
    }
  }

  function lattice(ctx, width, height) {
    ctx.translate(width * .42, height * .17);
    ctx.fillStyle = green;
    ctx.strokeStyle = green;
    for (let r = 12; r < width; r += 4 + r * .01) {
      ctx.globalAlpha = .85 * (1 - r / width);
      for (let j = 0; j < 112; j++) {
        const angle = j * PI / 56 + 35 / (r + 30);
        const x = r * cos(angle) * 1.3;
        const y = r * sin(angle) * .87 - x * .13;
        ctx.fillRect(x, y, 1.35, 1.35);
      }
    }
    ctx.globalAlpha = 1;
    ctx.fillRect(-5, -5, 10, 10);
    ctx.rotate(-.63);
    for (const r of [width * .12, width * .25]) ctx.strokeRect(-r, -5, 9, 9);
  }

  function dots(ctx, width, height) {
    const random = noise();
    ctx.fillStyle = green;
    ctx.strokeStyle = green;
    for (let x = 0; x < width; x += 6) {
      const a = x / width * 5;
      for (let j = -1; j <= 1; j += 12 / height) {
        const y = height * (.5 + .23 * sin(a + j) + j * .35 * cos(a + .8));
        const d = 1.3 + j * .7;
        ctx.fillRect(x, y, d, d);
      }
    }
    ctx.lineWidth = .8;
    for (let i = 0; i < width * height / 520; i++) {
      const size = 2 + random() ** 3 * 4;
      ctx.strokeRect(random() * width, random() * height, size, size);
    }
  }

  function grain(ctx, width, height) {
    const random = noise();
    ctx.fillStyle = green;
    for (let y = -12; y < height + 12; y += 4) {
      for (let x = -12; x < width + 12; x += 4) {
        const u = x + 6 * sin(y * .14 + sin(x * .09)) + random() * 2;
        const v = y + 7 * sin(x * .11 + cos(y * .16)) + random() * 2;
        ctx.beginPath();
        ctx.arc(u, v, .65 + random() * .75, 0, PI * 2);
        ctx.fill();
      }
    }
  }

  function compare() {
    const value = reveal.valueAsNumber;
    art.style.setProperty('--reveal', value + '%');
    reveal.setAttribute('aria-valuetext', `${value}% ink, ${100 - value}% wireframe`);
  }
  reveal.addEventListener('input', compare);
  compare();

  let playing = !reduced.matches;
  let visible = false;
  function play() {
    art.classList.toggle('playing', playing);
    art.classList.toggle('running', playing && visible && !document.hidden);
    motion.title = playing ? 'Pause animation' : 'Play animation';
    motion.setAttribute('aria-label', motion.title);
  }
  motion.addEventListener('click', () => { playing = !playing; play(); });
  reduced.addEventListener('change', () => { playing = !reduced.matches; play(); });
  document.addEventListener('visibilitychange', play);
  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; play(); }).observe(art);
  play();

  // Plot only when the paper changes size. The wipe and motion use cached layers.
  const drawings = { 'art-paint': paint, 'art-wire': wire, 'art-dots': dots, 'art-lattice': lattice, 'art-grain': grain };
  const resize = new ResizeObserver(entries => {
    const scale = Math.min(2, Math.max(1.5, devicePixelRatio));
    for (const { target, contentRect: { width, height } } of entries) {
      if (!width || !height) continue;
      target.width = Math.round(width * scale);
      target.height = Math.round(height * scale);
      const ctx = target.getContext('2d');
      if (!ctx) return;
      ctx.scale(target.width / width, target.height / height);
      drawings[target.id](ctx, width, height);
    }
    art.classList.add('drawn');
    reveal.hidden = false;
    motion.hidden = false;
  });
  for (const id of Object.keys(drawings)) resize.observe(document.getElementById(id));
})();
