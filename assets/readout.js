// The live value next to the sliders, plus a small dock on phones so it stays in sight.
export default function ({ data, parentElement }) {
  const [root, fresh] = mount(parentElement, 'readout-part', data.id);
  if (fresh) {
    const box = el('div', 'readout');
    box.append(el('div', 'k', 'Value on your assumptions'), el('div', 'v'), el('span', 'badge'));
    const dock = el('div', 'dock');
    dock.append(el('div', 'v'), el('span', 'badge'));
    root.append(box, dock);
    // Show the dock while the sliders are on screen.
    if ('IntersectionObserver' in window) {
      const host = parentElement.host || parentElement;
      const panel = host.closest('.st-key-controls') || host;
      new IntersectionObserver((seen) => dock.classList.toggle('on', seen.some((e) => e.isIntersecting)),
        { threshold: 0.05 }).observe(panel);
    }
  }
  root.querySelectorAll('.v').forEach((node) => roll(node, data.value, fresh));
  root.querySelectorAll('.badge').forEach((node) => {
    node.className = 'badge ' + data.tone;
    node.textContent = data.gap;
  });
}
