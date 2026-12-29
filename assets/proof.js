// The break-even levels, one row per assumption.
export default function ({ data, parentElement }) {
  const [root, fresh] = mount(parentElement, 'proof-part', data.id);
  if (fresh) {
    root.append(el('p', 'lead'), el('div', 'proof'));
    reveal(root);
  }
  root.querySelector('.lead').textContent = data.lead;
  const table = root.querySelector('.proof');
  if (!table.children.length) {
    const head = el('div', 'row head');
    head.append(el('div', '', 'Assumption'), el('div', '', 'You assume'), el('div', 'limit'), el('div', '', 'For reference'));
    table.appendChild(head);
    data.rows.forEach((_, i) => {
      const row = el('div', 'row rv');
      row.style.setProperty('--i', i + 1);
      row.append(el('div', 'n'), el('div', 'yours'), el('div', 'big'), el('div', 'ref'));
      table.appendChild(row);
    });
  }
  table.querySelector('.head .limit').textContent = data.heading;
  data.rows.forEach((item, i) => {
    const row = table.children[i + 1];
    row.querySelector('.n').textContent = item.name;
    row.querySelector('.ref').textContent = item.reference;
    roll(row.querySelector('.yours'), item.yours, false);
    roll(row.querySelector('.big'), item.limit, false);
  });
}
