// Each company starts where its price said it was going, then flies to where it really went.
const LOW = -50; const HIGH = 70;
const SHADE = { hopeful: '#e0703a', right: '#c3cee0', gloomy: '#4d9bf3' };

export default function ({ data, parentElement }) {
  const [root, fresh] = mount(parentElement, 'study-part', 'study');
  const s = root._s || (root._s = { shown: false, width: 0, at: {}, pick: null });
  s.data = data;
  if (fresh) build(root, s);
  s.words(); s.draw();
}

function build(root, s) {
  const answer = el('p', 'answer'); answer.setAttribute('aria-live', 'polite');
  const stage = el('div', 'plot'); const canvas = el('canvas');
  canvas.setAttribute('role', 'img'); canvas.setAttribute('aria-label', 'Growth each share price bet on, against the growth that followed');
  const go = el('button', 'go', 'Show what happened'); go.type = 'button';
  const tip = el('div', 'tip');
  stage.append(canvas, go, tip);
  const keys = el('div', 'keys');
  [['gloomy', 'Beat the bet'], ['right', 'About right'], ['hopeful', 'Fell short']].forEach(([k, text]) => {
    const key = el('span'); const dot = el('i'); dot.style.background = SHADE[k]; key.append(dot, document.createTextNode(text)); keys.append(key);
  });
  keys.append(el('span', '', 'Dots on the top or bottom edge went further than the chart shows'));
  const stats = el('div', 'stats');
  root.append(answer, stage, keys, stats);
  const pen = canvas.getContext('2d');
  const small = () => s.width < 560;
  const H = () => (small() ? 360 : 520);
  const pad = () => ({ l: small() ? 34 : 56, r: 14, t: 16, b: 46 });
  const clamp = (v) => Math.max(LOW, Math.min(HIGH, v));
  const X = (v) => pad().l + (clamp(v) + 30) / (HIGH + 30) * (s.width - pad().l - pad().r);
  const Y = (v) => H() - pad().b - (clamp(v) - LOW) / (HIGH - LOW) * (H() - pad().b - pad().t);
  const goal = (r) => (s.shown ? (r.a === null ? LOW : r.a) : r.b);

  s.words = () => {
    if (s.shown) answer.replaceChildren(el('b', 'down', s.data.after[0]), document.createTextNode(s.data.after[1]));
    else answer.textContent = s.data.before;
    root.classList.toggle('done', s.shown); root.classList.toggle('ran', s.shown);
    s.data.stats.forEach(([name, value, note], i) => {
      let cell = stats.children[i];
      if (!cell) { cell = el('div', 'stat'); cell.append(el('div', 'k'), el('div', 'v'), el('div', 's')); stats.append(cell); }
      cell.children[0].textContent = name; roll(cell.children[1], value, false); cell.children[2].textContent = note;
    });
  };
  const paint = (mix) => {
    const p = pad(); const h = H();
    pen.clearRect(0, 0, s.width, h);
    pen.font = `${small() ? 11 : 13}px 'DM Sans', sans-serif`; pen.lineWidth = 1;
    for (let v = -40; v <= 60; v += 20) {
      pen.strokeStyle = v === 0 ? 'rgba(190,212,245,.34)' : 'rgba(190,212,245,.11)'; pen.fillStyle = '#93a5c4';
      pen.beginPath(); pen.moveTo(p.l, Y(v)); pen.lineTo(s.width - p.r, Y(v)); pen.stroke();
      pen.textAlign = 'right'; pen.fillText((v < 0 ? '−' : '') + Math.abs(v) + '%', p.l - 7, Y(v) + 4);
      if (v >= -20) {
        pen.strokeStyle = v === 0 ? 'rgba(190,212,245,.34)' : 'rgba(190,212,245,.11)';
        pen.beginPath(); pen.moveTo(X(v), p.t); pen.lineTo(X(v), h - p.b); pen.stroke();
        pen.textAlign = 'center'; pen.fillText((v < 0 ? '−' : '') + Math.abs(v) + '%', X(v), h - p.b + 18);
      }
    }
    pen.textAlign = 'center'; pen.fillStyle = '#b9cadf';
    pen.fillText(small() ? 'Yearly growth the price bet on' : 'Yearly cash flow growth the share price was betting on', (p.l + s.width) / 2, h - 8);
    pen.textAlign = 'left'; pen.fillText(small() ? 'What happened' : 'Yearly cash flow growth that followed', p.l + 6, p.t + 4);
    // the line of perfect bets
    pen.strokeStyle = '#e3fdfd'; pen.lineWidth = 2; pen.setLineDash([7, 7]);
    pen.beginPath(); pen.moveTo(X(-30), Y(-30)); pen.lineTo(X(HIGH), Y(HIGH)); pen.stroke(); pen.setLineDash([]);
    s.data.rows.forEach((r) => {
      const at = s.at[r.t]; const chosen = s.pick === r.t;
      pen.globalAlpha = s.pick && !chosen ? 0.35 : 0.88;
      pen.fillStyle = mix > 0 ? SHADE[r.v] : '#e3fdfd';
      if (chosen && s.shown) { pen.strokeStyle = SHADE[r.v]; pen.lineWidth = 2; pen.beginPath(); pen.moveTo(X(r.b), Y(r.b)); pen.lineTo(X(r.b), Y(at)); pen.stroke(); }
      pen.beginPath(); pen.arc(X(r.b), Y(at), (chosen ? 1.6 : 1) * (small() ? 4 : 6), 0, 7); pen.fill();
    });
    pen.globalAlpha = 1;
  };
  s.draw = () => {
    if (!s.width) return;
    cancelAnimationFrame(s.frame);
    const from = {}; s.data.rows.forEach((r) => { from[r.t] = s.at[r.t] ?? r.b; });
    const begin = performance.now(); const wait = (i) => (s.slow ? i * 11 : 0); const length = s.slow ? 1300 : 450;
    const total = wait(s.data.rows.length) + length; s.slow = false;
    const end = () => { s.data.rows.forEach((r) => { s.at[r.t] = goal(r); }); paint(s.shown ? 1 : 0); };
    if (reduced) { end(); return; }
    const order = s.data.rows.map((r, i) => [r.b, i]).sort((a, b) => a[0] - b[0]); const turn = []; order.forEach(([, i], k) => { turn[i] = k; });
    const step = (now) => {
      const t = now - begin;
      s.data.rows.forEach((r, i) => {
        const f = Math.max(0, Math.min((t - (total - length ? wait(turn[i]) : 0)) / length, 1));
        const e = f < 1 ? 1 - Math.pow(1 - f, 3) * Math.cos(f * 7) : 1;      // overshoots a little, then settles
        s.at[r.t] = from[r.t] + (goal(r) - from[r.t]) * e;
      });
      paint(s.shown ? 1 : 0);
      if (t < total) s.frame = requestAnimationFrame(step); else end();
    };
    s.frame = requestAnimationFrame(step);
  };
  go.addEventListener('click', () => { s.shown = true; s.slow = true; s.words(); s.draw(); });

  const say = (v) => (v < 0 ? 'shrink ' : 'grow ') + Math.abs(v).toFixed(0) + '% a year';
  const near = (event) => {
    const box = canvas.getBoundingClientRect(); const mx = event.clientX - box.left; const my = event.clientY - box.top;
    let best = null; let far = event.pointerType === 'mouse' ? 16 : 26;
    s.data.rows.forEach((r) => { const d = Math.hypot(X(r.b) - mx, Y(s.at[r.t] ?? r.b) - my); if (d < far) { far = d; best = r; } });
    return best;
  };
  const show = (r) => {
    if ((r ? r.t : null) === s.pick) return;
    s.pick = r ? r.t : null; tip.classList.toggle('on', !!r); canvas.style.cursor = r ? 'pointer' : '';
    if (r) {
      const link = el('a', '', `Open ${r.n}`); link.target = '_self';
      const q = new URLSearchParams(window.location.search); const w = q.get('w'); link.href = './?' + (w ? 'w=' + encodeURIComponent(w) + '&' : '') + 't=' + encodeURIComponent(r.t);
      const lines = [el('b', '', r.n), el('div', '', `The price bet it would ${say(r.b)}`)];
      if (s.shown) lines.push(el('div', '', r.a === null ? 'Its cash flow ended up negative' : `It did ${say(r.a)}`.replace('did grow', 'grew').replace('did shrink', 'shrank')),
        el('div', '', `Shares ${r.c < 0 ? 'down' : 'up'} ${Math.abs(r.c)}% since`));
      tip.replaceChildren(...lines, link);
      const x = X(r.b); const y = Y(s.at[r.t] ?? r.b);
      tip.style.left = Math.max(6, Math.min(x + (x > s.width * 0.6 ? -236 : 16), s.width - 226)) + 'px';
      tip.style.top = Math.max(4, Math.min(y - 40, H() - 150)) + 'px';
    }
    paint(s.shown ? 1 : 0);
  };
  canvas.addEventListener('pointermove', (event) => { if (event.pointerType === 'mouse') { const r = near(event); if (r) show(r); } });
  canvas.addEventListener('pointerdown', (event) => show(near(event)));
  stage.addEventListener('pointerleave', (event) => { if (event.pointerType === 'mouse') show(null); });
  const measure = () => {
    const width = stage.clientWidth; if (!width || width === s.width) return;
    s.width = width; const sharp = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = width * sharp; canvas.height = H() * sharp; canvas.style.height = H() + 'px'; pen.setTransform(sharp, 0, 0, sharp, 0, 0);
    s.draw();
  };
  measure();
  if ('ResizeObserver' in window) new ResizeObserver(measure).observe(stage);
}
