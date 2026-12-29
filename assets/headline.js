export default function ({ data, parentElement }) {
  const [root, fresh] = mount(parentElement, 'headline-part', data.id);
  if (fresh) {
    root.appendChild(el('p', 'verdict rv'));
    if (data.stats.length) root.appendChild(el('div', 'stats'));
    reveal(root);
  }
  // The sentence is built in Python from fixed wording and escaped figures.
  const verdict = root.querySelector('.verdict');
  if (verdict._html !== data.sentence) {
    const changed = verdict._html !== undefined;
    verdict._html = data.sentence;
    verdict.innerHTML = data.sentence;
    if (changed) { verdict.classList.remove('swap'); void verdict.offsetWidth; verdict.classList.add('swap'); }
  }
  const stats = root.querySelector('.stats');
  if (!stats) return;
  data.stats.forEach((item, i) => {
    let box = stats.children[i];
    const added = !box;
    if (added) {
      box = el('div', 'stat rv');
      box.style.setProperty('--i', i + 2);
      box.append(el('div', 'k'), el('div', 'v'), el('div', 's'));
      stats.appendChild(box);
    }
    box.querySelector('.k').textContent = item.label;
    box.querySelector('.s').textContent = item.note;
    roll(box.querySelector('.v'), item.value, added);
  });
}
