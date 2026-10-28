import { useEffect, useState } from 'react';

export const VIEWS = ['connection', 'overview', 'diff', 'migration', 'apply', 'history', 'settings'];

export function parseLocation(loc = window.location) {
  const parts = loc.pathname.split('/').filter(Boolean).map(decodeURIComponent);
  const view = VIEWS.includes(parts[0]) ? parts[0] : 'overview';
  const params = new URLSearchParams(loc.search);
  return { view, id: parts[1] || null, mode: params.get('mode') || 'side' };
}
export function navigate(view, id = null, mode = null) {
  let path = `/${view}${id ? `/${encodeURIComponent(id)}` : ''}`;
  if (mode) path += `?mode=${encodeURIComponent(mode)}`;
  if (path !== window.location.pathname + window.location.search) {
    window.history.pushState(null, '', path);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }
}
export function useRoute() {
  const [route, setRoute] = useState(parseLocation);
  useEffect(() => {
    const onPop = () => setRoute(parseLocation());
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);
  return route;
}
