/* ═══════════════════════════════════════════════════════════
   Auth — PLACEHOLDER

   Nothing here talks to a server. Sign-in "succeeds" for any
   email and the session lives in this browser only. The pages
   call only these functions, so swapping in the real provider
   (Supabase, Firebase, Clerk or the agent backend) means
   rewriting this file and nothing else.

   Desktop sign-in: the app opens #/signin?from=app in the
   browser. After sign-in the account page offers "Open NELLY",
   a nelly:// link that hands the session back to the app.
   ═══════════════════════════════════════════════════════════ */

const KEY = 'nelly-web-session';

export function getSession() {
  try { return JSON.parse(localStorage.getItem(KEY)) || null; } catch { return null; }
}

function save(session) {
  try { localStorage.setItem(KEY, JSON.stringify(session)); } catch { /* ignore */ }
  return session;
}

function fakeSession(email) {
  const name = email.split('@')[0];
  return {
    email,
    name,
    token: `dev-${crypto.randomUUID()}`,
    createdAt: new Date().toISOString(),
  };
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

export async function signIn(email) {
  await wait(500);
  return save(fakeSession(email));
}

export async function signUp(email) {
  await wait(500);
  return save(fakeSession(email));
}

export function signOut() {
  try { localStorage.removeItem(KEY); } catch { /* ignore */ }
}

/* The link the desktop app listens for (registered with
   app.setAsDefaultProtocolClient('nelly') in its main process). */
export function appCallbackUrl(session) {
  // PLACEHOLDER: the real version passes a short-lived one-time code,
  // not the session token, and the app exchanges it with the backend.
  const q = new URLSearchParams({ token: session.token, email: session.email });
  return `nelly://auth/callback?${q}`;
}
