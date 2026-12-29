// Front page art: a glass lens drifting over floating valuation bars, magnifying what is under it.
const NS = 'http://www.w3.org/2000/svg';

// x, y, width, height, colour, phase
const BARS = [
  [150, 86, 250, 34, 'blue', 0.0],
  [262, 146, 190, 34, 'teal', 1.7],
  [196, 206, 150, 34, 'teal', 3.1],
  [118, 266, 300, 34, 'grey', 4.4],
];

const SVG = `
<svg viewBox="0 0 640 372" role="img" aria-label="A glass lens magnifying a set of valuation ranges">
  <defs>
    <linearGradient id="blue" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#d9efff" stop-opacity=".95"/><stop offset=".35" stop-color="#6fb0f5" stop-opacity=".82"/>
      <stop offset="1" stop-color="#1d55a8" stop-opacity=".7"/></linearGradient>
    <linearGradient id="teal" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#e2fff7" stop-opacity=".92"/><stop offset=".35" stop-color="#55cdb0" stop-opacity=".72"/>
      <stop offset="1" stop-color="#0f6a57" stop-opacity=".62"/></linearGradient>
    <linearGradient id="grey" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#ffffff" stop-opacity=".8"/><stop offset=".4" stop-color="#a8b8d6" stop-opacity=".42"/>
      <stop offset="1" stop-color="#4a5878" stop-opacity=".4"/></linearGradient>
    <linearGradient id="rim" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#ffffff"/><stop offset=".3" stop-color="#bcd8f0" stop-opacity=".55"/>
      <stop offset=".65" stop-color="#5c86bd" stop-opacity=".45"/><stop offset="1" stop-color="#eefaff"/></linearGradient>
    <radialGradient id="glass" cx=".4" cy=".35" r=".75">
      <stop offset="0" stop-color="#ffffff" stop-opacity=".02"/><stop offset=".75" stop-color="#9cc7dd" stop-opacity=".12"/>
      <stop offset="1" stop-color="#e3fdfd" stop-opacity=".4"/></radialGradient>
    <clipPath id="hole"><circle id="hole-c" r="84"/></clipPath>
    <filter id="soft" x="-40%" y="-80%" width="180%" height="260%"><feGaussianBlur stdDeviation="11"/></filter>
  </defs>
  <g id="shadows"></g>
  <g id="under"></g>
  <line id="price" x1="300" x2="300" y1="56" y2="330" stroke="#e3fdfd" stroke-width="2" opacity=".75"/>
  <g clip-path="url(#hole)">
    <circle id="back" r="84" fill="#0b1a3d" opacity=".88"/>
    <g id="zoom"><g id="over"></g><line x1="300" x2="300" y1="56" y2="330" stroke="#e3fdfd" stroke-width="2"/></g>
  </g>
  <g id="lens">
    <rect x="-13" y="88" width="26" height="92" rx="13" transform="rotate(-45)" fill="url(#rim)" opacity=".9"/>
    <circle r="84" fill="url(#glass)"/>
    <circle r="90" fill="none" stroke="url(#rim)" stroke-width="14"/>
    <circle r="83" fill="none" stroke="#ffffff" stroke-opacity=".5"/>
    <path d="M -60 -34 A 70 70 0 0 1 -8 -69" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" opacity=".75"/>
  </g>
</svg>`;

export default function ({ parentElement }) {
  const [root, fresh] = mount(parentElement, 'art', 'lens');
  if (!fresh) return;
  root.innerHTML = SVG;
  const svg = root.querySelector('svg');
  const get = (id) => svg.querySelector('#' + id);
  const shape = (x, y, w, h, fill, round = h / 2) => {
    const rect = document.createElementNS(NS, 'rect');
    Object.entries({ x, y, width: w, height: h, rx: round, fill }).forEach(([k, v]) => rect.setAttribute(k, v));
    return rect;
  };
  const bars = BARS.map(([x, y, w, h, colour, phase]) => {
    const shadow = shape(x, y + 12, w, h, colour === 'blue' ? '#2f74cc' : colour === 'teal' ? '#158a6d' : '#66738f');
    shadow.setAttribute('filter', 'url(#soft)');
    shadow.setAttribute('opacity', '.5');
    get('shadows').appendChild(shadow);
    const copies = [get('under'), get('over')].map((layer) => {
      const group = document.createElementNS(NS, 'g');
      const body = shape(x, y, w, h, `url(#${colour})`);
      body.setAttribute('stroke', 'rgba(255,255,255,.65)');
      const shine = shape(x + 12, y + 5, w - 24, 5, 'rgba(255,255,255,.55)');
      const tick = shape(x + w * 0.52, y + 5, 4, h - 10, '#ffffff', 2);
      group.append(body, shine, tick);
      layer.appendChild(group);
      return group;
    });
    return { shadow, copies, phase };
  });

  let px = 0, py = 0, tx = 0, ty = 0;
  const host = parentElement.host || parentElement;
  const stage = host.closest('.st-key-hero') || host;
  stage.addEventListener('pointermove', (event) => {
    const box = svg.getBoundingClientRect();
    tx = Math.max(-1, Math.min(1, (event.clientX - box.left - box.width / 2) / (box.width / 2)));
    ty = Math.max(-1, Math.min(1, (event.clientY - box.top - box.height / 2) / (box.height / 2)));
  });
  stage.addEventListener('pointerleave', () => { tx = 0; ty = 0; });

  const place = (seconds) => {
    px += (tx - px) * 0.05;
    py += (ty - py) * 0.05;
    const cx = 342 + Math.sin(seconds * 0.45) * 62 + px * 95;
    const cy = 170 + Math.sin(seconds * 0.9) * 30 + py * 55;
    get('lens').setAttribute('transform', `translate(${cx} ${cy})`);
    for (const id of ['hole-c', 'back']) { get(id).setAttribute('cx', cx); get(id).setAttribute('cy', cy); }
    get('zoom').setAttribute('transform', `translate(${cx} ${cy}) scale(1.45) translate(${-cx} ${-cy})`);
    bars.forEach((bar) => {
      const lift = Math.sin(seconds * 1.1 + bar.phase) * 6;
      const slide = px * (6 + bar.phase * 2);
      bar.copies.forEach((group) => group.setAttribute('transform', `translate(${slide} ${lift})`));
      bar.shadow.setAttribute('transform', `translate(${slide} ${lift * 0.4})`);
    });
  };
  place(0);
  if (reduced) return;
  let visible = true;
  new IntersectionObserver((seen) => { visible = seen[0].isIntersecting; }).observe(host);
  const loop = (now) => {
    if (!svg.isConnected) return;
    if (visible) place(now / 1000);
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
}
