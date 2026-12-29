// Valuation ranges as glowing bars against today's price.
export default function ({ data, parentElement }) {
  const [root, fresh] = mount(parentElement, 'field', data.id);
  if (fresh) {
    const layer = el('div', 'pricelayer');
    const inner = el('div', 'inner');
    const line = el('div', 'priceline');
    line.appendChild(el('span'));
    inner.appendChild(line);
    layer.appendChild(inner);
    const plot = el('div', 'plot');
    plot.append(el('div', 'lanes'), el('div', 'axis'), layer);
    root.append(plot, el('p', 'hint', 'A bar to the right of the line means that method puts the share above today\'s price. Tap a bar for detail.'), el('div', 'tip'));
    reveal(root);
  }
  const at = (value) => Math.max(0, Math.min(100, (value - data.from) / (data.to - data.from) * 100)) + '%';
  const lanes = root.querySelector('.lanes');
  const tip = root.querySelector('.tip');

  const wanted = new Set(data.bars.map((bar) => bar.label));
  [...lanes.children].forEach((lane) => { if (!wanted.has(lane.dataset.label)) lane.remove(); });

  data.bars.forEach((item, i) => {
    let lane = [...lanes.children].find((node) => node.dataset.label === item.label);
    if (!lane) {
      lane = el('div', 'lane');
      lane.dataset.label = item.label;
      const name = el('div', 'name', item.label);
      name.appendChild(el('small', '', item.note));
      const track = el('div', 'track');
      const bar = el('div', 'bar ' + item.kind);
      bar.tabIndex = 0;
      const ends = ['end lo', 'end hi'].map((side) => { const box = el('div', side); box.appendChild(el('b')); return box; });
      track.append(bar, el('div', 'mid'), ...ends);
      lane.append(name, track);
      lanes.insertBefore(lane, lanes.children[i] || null);
      const show = () => {
        const d = lane._item;
        tip.textContent = d.hover;
        const box = bar.getBoundingClientRect();
        const home = root.getBoundingClientRect();
        tip.style.maxWidth = '250px';
        const middle = box.left - home.left + box.width / 2;
        tip.style.left = Math.max(125, Math.min(home.width - 125, middle)) + 'px';
        tip.style.top = (box.bottom - home.top + 8) + 'px';
        tip.classList.add('on');
      };
      const hide = () => tip.classList.remove('on');
      bar.addEventListener('pointerenter', show);
      bar.addEventListener('focus', show);
      bar.addEventListener('pointerleave', hide);
      bar.addEventListener('blur', hide);
    }
    lane._item = item;
    lane.querySelector('.name small').textContent = item.note;
    const bar = lane.querySelector('.bar');
    const low = at(item.low);
    const high = at(item.high);
    bar.style.setProperty('--i', i);
    bar.style.left = low;
    bar.style.width = `max(4px, calc(${high} - ${low}))`;
    bar.setAttribute('aria-label', item.label + ': ' + item.hover);
    const mid = lane.querySelector('.mid');
    mid.hidden = item.mid === null;
    if (item.mid !== null) mid.style.left = at(item.mid);
    const lo = lane.querySelector('.end.lo');
    const hi = lane.querySelector('.end.hi');
    lo.style.left = low;
    hi.style.left = high;
    roll(lo.firstChild, item.low_text, false);
    roll(hi.firstChild, item.high_text, false);

    const track = lane.querySelector('.track');
    track.querySelectorAll('.grid').forEach((node) => node.remove());
    data.ticks.forEach((tick) => {
      const line = el('div', 'grid');
      line.style.left = at(tick.value);
      track.prepend(line);
    });
  });

  const line = root.querySelector('.priceline');
  line.style.left = at(data.price);
  line.firstChild.textContent = 'Today ' + data.price_text;

  const axis = root.querySelector('.axis');
  axis.replaceChildren(...data.ticks.map((tick) => {
    const mark = el('span', '', tick.text);
    mark.style.left = at(tick.value);
    return mark;
  }));
}
