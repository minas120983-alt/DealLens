// Streamlit's hosting shows the app in a frame, and both the frame and the page around it add a step to the
// browser's history. This keeps one step per page, so Back goes back once and the page matches the address.
export default function () {
  const frame = window;
  if (frame.__dealLensBack) return;
  frame.__dealLensBack = true;
  let outer = null;
  try { if (frame.parent !== frame && frame.parent.location.search !== undefined) outer = frame.parent; } catch (error) { return; }
  if (!outer) return;                                   // not in a frame: the browser already does the right thing
  const replace = frame.history.replaceState.bind(frame.history);
  frame.history.pushState = (...step) => replace(...step);
  const push = outer.history.pushState.bind(outer.history);
  const keep = outer.history.replaceState.bind(outer.history);
  outer.history.pushState = (state, title, url) => {
    const same = url == null || new URL(url, outer.location.href).search === outer.location.search;
    return same ? keep(state, title, url) : push(state, title, url);
  };
  outer.addEventListener('popstate', () => {
    if (frame.location.search === outer.location.search) return;
    replace(null, '', frame.location.pathname + outer.location.search);
    frame.dispatchEvent(new PopStateEvent('popstate', { state: null }));
  });
}
