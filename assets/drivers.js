// Which assumption moves the value most, and how much of it lies far in the future.
export default function ({ data, parentElement }) {
  const [root, fresh] = mount(parentElement, 'drivers-part', data.id);
  if (fresh) {
    const keys = el('div', 'keys');
    keys.innerHTML = '<span><i style="background:#3f8ce8"></i>Raises the value</span>'
      + '<span><i style="background:#dc6b35"></i>Lowers the value</span>';
    root.append(el('p', 'lead'), el('div', 'bars'), keys, el('p', 'share'), el('div', 'split'), el('div', 'keys parts'));
    reveal(root);
  }
  const lead = root.querySelector('.lead');
  lead.replaceChildren(el('b', '', data.lead_strong), document.createTextNode(' ' + data.lead));

  const bars = root.querySelector('.bars');
  const wanted = new Set(data.items.map((item) => item.key));
  [...bars.children].forEach((row) => { if (!wanted.has(row.dataset.key)) row.remove(); });
  const reach = Math.max(...data.items.flatMap((i) => [Math.abs(i.low - data.base), Math.abs(i.high - data.base)])) || 1;

  data.items.forEach((item, i) => {
    let row = [...bars.children].find((node) => node.dataset.key === item.key);
    if (!row) {
      row = el('div', 'tor');
      row.dataset.key = item.key;
      const track = el('div', 't');
      const a = el('div', 'b'); const b = el('div', 'b');
      a.style.left = b.style.left = '50%';
      track.append(el('div', 'zero'), a, b, el('div', 'val'), el('div', 'val'));
      row.append(el('div', 'name'), track);
    }
    if (bars.children[i] !== row) bars.insertBefore(row, bars.children[i] || null);
    row.querySelector('.name').textContent = item.label;
    const track = row.querySelector('.t');
    const [a, b] = track.querySelectorAll('.b');
    const [va, vb] = track.querySelectorAll('.val');
    [[a, va, item.low, item.low_text, item.low_note], [b, vb, item.high, item.high_text, item.high_note]]
      .forEach(([bar, label, value, text, note]) => {
        const change = (value - data.base) / reach * 50;
        const up = change >= 0;
        const end = 50 + change;
        const place = () => {
          bar.style.left = Math.min(50, end) + '%';
          bar.style.width = Math.abs(change) + '%';
        };
        bar.style.setProperty('--i', i);
        bar.className = 'b ' + (up ? 'up' : 'dn');
        bar.title = note;
        label.className = 'val ' + (up ? 'hi' : 'lo');
        label.style.left = end + '%';
        roll(label, text, false);
        if (root.classList.contains('in')) place(); else bar._place = place;
      });
  });
  // Grow the bars out from the middle the first time they are seen.
  if (!root.classList.contains('in')) {
    const grow = () => root.querySelectorAll('.b').forEach((bar) => bar._place && bar._place());
    const watch = new MutationObserver(() => {
      if (root.classList.contains('in')) { grow(); watch.disconnect(); }
    });
    watch.observe(root, { attributes: true, attributeFilter: ['class'] });
  }

  root.querySelector('.share').textContent = data.share_text;
  const split = root.querySelector('.split');
  const parts = root.querySelector('.parts');
  while (split.children.length > data.parts.length) { split.lastChild.remove(); }
  data.parts.forEach((part, i) => {
    let piece = split.children[i];
    if (!piece) { piece = el('span'); split.appendChild(piece); }
    piece.style.setProperty('--f', Math.max(part.share, 0));
    piece.style.background = part.colour;
  });
  parts.replaceChildren(...data.parts.map((part) => {
    const key = el('span');
    const swatch = el('i');
    swatch.style.background = part.colour;
    key.append(swatch, document.createTextNode(part.label));
    return key;
  }));
}
