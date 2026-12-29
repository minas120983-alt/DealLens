// Helpers shared by every animated part. All numbers arrive already formatted from Python.
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const NUMBER = /^(.*?)([−-]?\d[\d,]*(?:\.\d+)?)(.*)$/s;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// One persistent root per part, so that changes can glide instead of being redrawn.
function mount(parent, name, id) {
  let root = parent.querySelector('.' + name);
  if (root && root.dataset.id !== id) { root.remove(); root = null; }
  const fresh = !root;
  if (fresh) {
    root = el('div', 'dl ' + name);
    root.dataset.id = id;
    parent.appendChild(root);
  }
  return [root, fresh];
}

// Adds "in" the first time the part is on screen.
function reveal(node) {
  if (reduced || !('IntersectionObserver' in window)) { node.classList.add('in'); return; }
  const watch = new IntersectionObserver((seen) => {
    if (seen.some((entry) => entry.isIntersecting)) {
      requestAnimationFrame(() => node.classList.add('in'));
      watch.disconnect();
    }
  }, { threshold: 0.08 });
  watch.observe(node);
}

// Rolls a figure such as "£7.12" or "1.3%" from the old value to the new one.
function roll(node, text, fromZero) {
  cancelAnimationFrame(node._frame);
  const next = NUMBER.exec(text);
  const last = NUMBER.exec(node._value ?? '');
  node._value = text;
  const plain = () => { node.textContent = text; };
  if (reduced || !next || (!last && !fromZero) || (last && last[1] !== next[1])) { plain(); return; }
  const value = (match) => Number(match[2].replace('−', '-').replace(/,/g, ''));
  const from = last ? value(last) : 0;
  const to = value(next);
  if (from === to) { plain(); return; }
  const places = (next[2].split('.')[1] || '').length;
  const format = (n) => {
    const body = Math.abs(n).toLocaleString('en-GB', { minimumFractionDigits: places, maximumFractionDigits: places });
    return next[1] + (n < 0 ? '−' : '') + body + next[3];
  };
  const started = performance.now();
  const length = last ? 600 : 1100;
  const step = (now) => {
    const t = Math.min((now - started) / length, 1);
    node.textContent = format(from + (to - from) * (1 - Math.pow(1 - t, 3)));
    if (t < 1) node._frame = requestAnimationFrame(step); else plain();
  };
  node._frame = requestAnimationFrame(step);
  setTimeout(() => { if (node._value === text) plain(); }, length + 200);  // hidden tabs pause frames
}
