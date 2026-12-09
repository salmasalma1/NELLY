/* ═══════════════════════════════════════════════════════════
   App session — PLACEHOLDER, like the website's auth.

   Two ways in, same account:
   - the form in the app (signInWithEmail / signUpWithEmail below);
   - the website in the browser, which hands the session back
     through a nelly://auth/callback link (see main.js).
   Nothing here talks to a server yet: any email "works" and the
   session lives on this PC. Swapping in the real provider means
   changing this file and the website's auth.js, nothing else.
   ═══════════════════════════════════════════════════════════ */

const KEY = 'nelly-app-session';
// 'sara.k@x.com' -> 'Sara'
const nameFrom = (email) => {
  const w = email.split('@')[0].split(/[._\-+\d]+/).find(Boolean) || email.split('@')[0];
  return w.charAt(0).toUpperCase() + w.slice(1);
};

const SETUP_KEY = 'nelly-setup-done';

export function getSession() {
  try { return JSON.parse(localStorage.getItem(KEY)) || null; } catch { return null; }
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const devToken = () => `dev-${(crypto.randomUUID?.() || Math.random().toString(36).slice(2) + Date.now().toString(36))}`;

// PLACEHOLDER: the real version calls the auth backend and stores what it returns.
export async function signInWithEmail(email) {
  await wait(450);
  return saveSession({ token: devToken(), email });
}
export async function signUpWithEmail(email) {
  await wait(450);
  return saveSession({ token: devToken(), email });
}

export function saveSession({ token, email }) {
  const session = {
    token,
    email: email || '',
    name: email ? nameFrom(email) : 'there',
    signedInAt: new Date().toISOString(),
  };
  try { localStorage.setItem(KEY, JSON.stringify(session)); } catch { /* ignore */ }
  return session;
}

/* Signing out forgets the session only; theme, accent and the
   finished setup stay with this PC. */
export function clearSession() {
  try { localStorage.removeItem(KEY); } catch { /* ignore */ }
}

export const isSetupDone = () => {
  try { return localStorage.getItem(SETUP_KEY) === 'true'; } catch { return false; }
};
export const markSetupDone = () => {
  try { localStorage.setItem(SETUP_KEY, 'true'); } catch { /* ignore */ }
};

/* Open a website page in the browser. Outside Electron (plain
   `npm run dev` in a browser) it opens a new tab instead. */
const DEV_SITE = 'http://localhost:5174';
const PAGES = { signin: '/#/signin?from=app', signup: '/#/signup?from=app', account: '/#/account' };
export function openWebsite(page) {
  if (window.electronAPI?.openWebsite) return window.electronAPI.openWebsite(page);
  window.open(`${DEV_SITE}${PAGES[page] || '/'}`, '_blank', 'noopener');
  return Promise.resolve(true);
}

/* The pasted-link fallback. In Electron the main process checks the
   link; in a plain browser the same checks run here. */
export async function readAuthLink(link) {
  if (window.electronAPI?.submitAuthLink) return window.electronAPI.submitAuthLink(link);
  try {
    const url = new URL(String(link).trim());
    if (url.protocol !== 'nelly:' || url.hostname !== 'auth' || url.pathname !== '/callback') return null;
    const token = url.searchParams.get('token') || '';
    if (!/^[\w.-]{8,200}$/.test(token)) return null;
    return { token, email: url.searchParams.get('email') || '' };
  } catch { return null; }
}

export function onAuthCallback(callback) {
  return window.electronAPI?.onAuthCallback?.(callback) || (() => {});
}
