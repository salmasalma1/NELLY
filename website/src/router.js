import { useEffect, useState } from 'react';

/* Hash routes, so the site works from any static host with no server rules:
   #/            overview (landing)
   #/download    download page
   #/signin      sign in        (?from=app when the desktop app sent the user here)
   #/signup      create account
   #/account     account page
   #/docs/<page> documentation (#/docs alone opens the first page)             */

export const ROUTES = ['/', '/download', '/signin', '/signup', '/account', '/docs'];

function parse() {
  const raw = window.location.hash.replace(/^#/, '') || '/';
  const [full, query = ''] = raw.split('?');
  const [, first = '', sub = ''] = full.split('/');
  const path = `/${first}`;
  return {
    path: ROUTES.includes(path) ? path : '/',
    sub,
    params: new URLSearchParams(query),
  };
}

export function navigate(path, params) {
  const q = params ? `?${new URLSearchParams(params)}` : '';
  window.location.hash = `${path}${q}`;
}

export function useRoute() {
  const [route, setRoute] = useState(parse);
  useEffect(() => {
    const onHash = () => { setRoute(parse()); window.scrollTo(0, 0); };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  return route;
}
