// Copies a link that reopens the page with the same settings.
export default function ({ data, parentElement }) {
  const [root, fresh] = mount(parentElement, 'copylink', data.id);
  root._query = data.query;
  if (!fresh) return;
  const button = el('button', '', 'Copy link to this view');
  button.type = 'button';
  const box = el('input');
  box.readOnly = true;
  box.hidden = true;
  box.setAttribute('aria-label', 'Link to this view');
  root.append(button, box);
  const address = () => {
    // Streamlit Cloud shows the app inside a frame at /~/+/, so that part is dropped.
    const path = window.location.pathname.replace('/~/+', '');
    return window.location.origin + path + '?' + root._query;
  };
  button.addEventListener('click', async () => {
    const link = address();
    try {
      await navigator.clipboard.writeText(link);
      button.textContent = 'Link copied';
      box.hidden = true;
      setTimeout(() => { button.textContent = 'Copy link to this view'; }, 2200);
    } catch (error) {
      box.value = link;
      box.hidden = false;
      box.focus();
      box.select();
    }
  });
}
