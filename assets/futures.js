// Ten thousand valuations fall as dots and pile up into the spread of possible share values.
const UP = '#4d9bf3'; const DOWN = '#e0703a';

// Two letters a dot: a place from 0 to SCALE, or off the left or right edge.
const SCALE = 4093;
const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
const WORTH = new Uint8Array(128);
[...LETTERS].forEach((letter, i) => { WORTH[letter.charCodeAt(0)] = i; });
function unpack(text) {
  const dots = new Int16Array(text.length / 2);
  for (let i = 0; i < dots.length; i += 1) {
    const v = WORTH[text.charCodeAt(2 * i)] * 64 + WORTH[text.charCodeAt(2 * i + 1)];
    dots[i] = v <= SCALE ? v : v === SCALE + 1 ? -1 : SCALE + 1;
  }
  return dots;
}

export default function ({ data, parentElement }) {
  const [root, fresh] = mount(parentElement, 'futures-part', data.id);
  const s = root._s || (root._s = { ran: false, width: 0 });
  s.data = { ...data, dots: unpack(data.dots) };
  if (fresh) build(root, s);
  s.words();
  if (!s.width) return;
  if (s.ran) s.move(); else s.idle();
}

function build(root, s) {
  const answer = el('p', 'answer');
  answer.setAttribute('aria-live', 'polite');
  const stage = el('div', 'rain');
  const canvas = el('canvas');
  const line = el('div', 'today');
  line.append(el('span'));
  const go = el('button', 'go', 'Run 10,000 futures');
  go.type = 'button';
  stage.append(canvas, line, go);
  const ticks = el('div', 'ticks');
  const stats = el('div', 'stats');
  const foot = el('div', 'after');
  const again = el('button', 'again', 'Run again');
  again.type = 'button';
  foot.append(el('span'), again);
  root.append(answer, stage, ticks, stats, foot);
  const pen = canvas.getContext('2d');
  const H = () => (s.width < 560 ? 300 : 380);

  // Where each dot comes to rest: its column is its value, its height is how many landed there before it.
  const places = () => {
    const pitch = s.width < 560 ? 3 : 4;
    const columns = Math.floor(s.width / pitch);
    const count = new Int32Array(columns);
    const n = s.data.dots.length;
    const x = new Float32Array(n); const level = new Int32Array(n);
    for (let i = 0; i < n; i += 1) {
      const dot = s.data.dots[i];
      if (dot < 0 || dot > SCALE) { x[i] = dot < 0 ? -20 : s.width + 20; continue; }   // too far off to show
      const c = Math.min(Math.floor(dot / (SCALE + 1) * columns), columns - 1);
      x[i] = c * pitch; level[i] = count[c]; count[c] += 1;
    }
    const tallest = Math.max(...count);
    const rise = Math.min(pitch, (H() - 58) / tallest);
    const y = new Float32Array(n);
    for (let i = 0; i < n; i += 1) y[i] = H() - (level[i] + 1) * rise;
    return { x, y, w: pitch - 1, h: Math.max(rise - (rise > 2.5 ? 1 : 0.25), 0.7) };
  };
  const paint = (x, y, size, upTo) => {
    pen.clearRect(0, 0, s.width, H());
    [[UP, true], [DOWN, false]].forEach(([colour, above]) => {
      pen.fillStyle = colour;
      for (let i = 0; i < upTo; i += 1) {
        if ((s.data.dots[i] > s.data.price) === above && y[i] > -8) pen.fillRect(x[i], y[i], size.w, size.h);
      }
    });
  };
  const percent = (share) => (share < 1 && share > 0.995 ? 'over 99%' : share > 0 && share < 0.005 ? 'under 1%' : Math.round(share * 100) + '%');
  const say = (share, done) => {
    answer.replaceChildren(document.createTextNode('In '), el('b', share >= 0.5 ? 'up' : 'down', percent(share)),
      document.createTextNode(` of these futures, a share is worth more than today’s ${s.data.price_text}.`));
    answer.classList.toggle('counting', !done);
  };
  const rest = () => {
    const p = places();
    s.at = p;
    paint(p.x, p.y, p, p.x.length);
    say(s.data.above, true);
    root.classList.remove('running'); root.classList.add('done');
  };

  s.words = () => {
    line.style.left = Math.min(Math.max(s.data.price / SCALE * 100, 0), 100) + '%';
    line.classList.toggle('left', s.data.price > SCALE * 0.75);
    line.firstChild.textContent = `Today’s price ${s.data.price_text}`;
    ticks.replaceChildren(...s.data.ticks.map((t) => {
      const tick = el('span', '', t.text); tick.style.left = t.at * 100 + '%'; return tick;
    }));
    s.data.stats.forEach(([name, value, note], i) => {
      let cell = stats.children[i];
      if (!cell) { cell = el('div', 'stat'); cell.append(el('div', 'k', name), el('div', 'v'), el('div', 's', note)); stats.append(cell); }
      roll(cell.querySelector('.v'), value, false);
    });
    foot.firstChild.textContent = s.data.biggest;
  };
  s.idle = () => {
    pen.clearRect(0, 0, s.width, H());
    answer.textContent = `Your assumptions could be off. What if we tried 10,000 versions of them?`;
  };

  // The rain. Each dot starts a little after the one before and falls faster as it goes.
  s.run = () => {
    cancelAnimationFrame(s.frame);
    s.ran = true;
    root.classList.add('ran', 'running'); root.classList.remove('done');
    const p = places(); s.at = p;
    if (reduced) { rest(); return; }
    const n = p.x.length; const y = new Float32Array(n);
    const spread = 3200; const fall = 620;
    const begin = performance.now();
    const step = (now) => {
      const t = now - begin;
      let landed = 0; let above = 0; let live = 0;
      for (let i = 0; i < n; i += 1) {
        const since = t - spread * Math.pow(i / n, 0.75);
        if (since < 0) { live = i; break; }
        live = i + 1;
        const f = Math.min(since / fall, 1);
        y[i] = -6 + (p.y[i] + 6) * f * f;
        if (f === 1) { landed += 1; if (s.data.dots[i] > s.data.price) above += 1; }
      }
      paint(p.x, y, p, live);
      if (landed) say(above / landed, false);
      if (t < spread + fall) s.frame = requestAnimationFrame(step); else rest();
    };
    s.frame = requestAnimationFrame(step);
  };
  // A changed assumption: the same 10,000 futures slide to their new values.
  s.move = () => {
    cancelAnimationFrame(s.frame);
    const from = s.at; const to = places();
    if (reduced || !from) { rest(); return; }
    const n = to.x.length; const x = new Float32Array(n); const y = new Float32Array(n);
    const begin = performance.now(); root.classList.remove('running');
    const step = (now) => {
      const t = Math.min((now - begin) / 750, 1);
      const e = 1 - Math.pow(1 - t, 3);
      for (let i = 0; i < n; i += 1) { x[i] = from.x[i] + (to.x[i] - from.x[i]) * e; y[i] = from.y[i] + (to.y[i] - from.y[i]) * e; }
      s.at = { x, y, w: to.w, h: to.h };
      paint(x, y, to, n);
      if (t < 1) s.frame = requestAnimationFrame(step); else rest();
    };
    s.frame = requestAnimationFrame(step);
    say(s.data.above, true);
  };
  go.addEventListener('click', () => s.run());
  again.addEventListener('click', () => s.run());

  const measure = () => {
    const width = stage.clientWidth;
    if (!width || width === s.width) return;
    s.width = width;
    const sharp = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = width * sharp; canvas.height = H() * sharp; canvas.style.height = H() + 'px';
    pen.setTransform(sharp, 0, 0, sharp, 0, 0);
    if (s.ran) { cancelAnimationFrame(s.frame); rest(); } else s.idle();
  };
  measure();
  if ('ResizeObserver' in window) new ResizeObserver(measure).observe(stage);
}
