import React, { useEffect, useRef, useState } from 'react';
import { ArrowUpRight, Loader2, Link2 } from 'lucide-react';
import PixelMark from './PixelMark';
import { openWebsite, readAuthLink, signInWithEmail, signUpWithEmail } from '../session';

/* ═══════════════════════════════════════════════════════════
   SignInScreen — sign in or sign up right in the app.
   Form on the left, artwork on the right (as on the website).
   The browser route stays as a fallback: it opens the website
   and comes back through nelly://auth/callback.
   ═══════════════════════════════════════════════════════════ */

const COPY = {
  signin: {
    title: 'Welcome back!',
    sub: 'Your desktop agent: it reads your screen, plans the steps, and asks before anything risky.',
    submit: 'Sign in with email',
    switchText: "Don't have an account?",
    switchCta: 'Sign up',
    art: './images/auth/signin.png',
  },
  signup: {
    title: 'Create your account',
    sub: 'Hand off desktop work in a few words. Setup takes a minute.',
    submit: 'Continue with email',
    switchText: 'Already have an account?',
    switchCta: 'Sign in',
    art: './images/auth/signup.png',
  },
};

function GoogleIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9 3.6l6.7-6.7C35.6 2.6 30.2 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.8 6.1C12.3 13.2 17.6 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.1 24.6c0-1.6-.1-3.1-.4-4.6H24v9.1h12.4c-.5 2.9-2.2 5.3-4.7 6.9l7.3 5.7c4.3-3.9 6.8-9.8 6.8-17.1z" />
      <path fill="#FBBC05" d="M10.4 28.7c-.5-1.4-.8-2.9-.8-4.7s.3-3.2.8-4.7l-7.8-6.1C.9 16.3 0 20 0 24s.9 7.7 2.6 10.8l7.8-6.1z" />
      <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.3-5.7c-2 1.4-4.7 2.3-8.6 2.3-6.4 0-11.7-3.7-13.6-9.1l-7.8 6.1C6.5 42.6 14.6 48 24 48z" />
    </svg>
  );
}
function AppleIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M16.36 12.78c.02-2.2 1.8-3.26 1.88-3.31-1.02-1.5-2.62-1.7-3.18-1.73-1.35-.14-2.64.8-3.33.8-.69 0-1.75-.78-2.87-.76-1.48.02-2.84.86-3.6 2.18-1.53 2.66-.39 6.6 1.1 8.76.73 1.06 1.6 2.25 2.74 2.2 1.1-.04 1.52-.71 2.85-.71 1.33 0 1.7.71 2.87.69 1.18-.02 1.93-1.08 2.65-2.14.84-1.23 1.18-2.42 1.2-2.48-.03-.01-2.3-.88-2.31-3.5zM14.2 5.98c.6-.74 1.02-1.75.9-2.78-.87.04-1.94.59-2.57 1.32-.56.65-1.06 1.7-.93 2.7.98.08 1.98-.5 2.6-1.24z" />
    </svg>
  );
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function SignInScreen({ onSignedIn }) {
  const [mode, setMode] = useState('signin');
  const [email, setEmail] = useState('');
  const [error, setErrorText] = useState('');
  const [emailBad, setEmailBad] = useState(false);
  const setError = (text, kind = 'email') => { setErrorText(text); setEmailBad(!!text && kind === 'email'); };
  const [loading, setLoading] = useState(false);
  const [browser, setBrowser] = useState(null); // null | 'waiting' | 'paste'
  const [link, setLink] = useState('');
  const emailRef = useRef(null);
  const copy = COPY[mode];

  useEffect(() => { setError(''); emailRef.current?.focus(); }, [mode]);
  useEffect(() => {
    if (browser !== 'waiting') return undefined;
    const t = setTimeout(() => setBrowser('paste'), 8000);
    return () => clearTimeout(t);
  }, [browser]);

  const submit = async (e) => {
    e.preventDefault();
    const value = email.trim();
    if (!value) { setError('Enter your email to continue.'); return; }
    if (!EMAIL_RE.test(value)) { setError("That doesn't look like an email address."); return; }
    setLoading(true);
    try {
      const session = await (mode === 'signup' ? signUpWithEmail(value) : signInWithEmail(value));
      onSignedIn(session);
    } catch {
      setError('Something went wrong. Try again.');
      setLoading(false);
    }
  };

  // When social sign-in is connected it must run in the system browser
  // (Google does not allow it inside an embedded window), then come back
  // through nelly://auth/callback like the website route.
  const social = () => setError("Google and Apple sign-in aren't connected yet. Use your email.", 'info');

  const viaBrowser = async () => {
    setError('');
    await openWebsite(mode);
    setBrowser('waiting');
  };

  const submitLink = async (e) => {
    e.preventDefault();
    const auth = await readAuthLink(link);
    if (!auth) { setError('That is not a NELLY sign-in link. Copy it from the account page and try again.'); return; }
    onSignedIn(auth);
  };

  return (
    <div className="auth-app">
      <div className="auth-app-form">
        <div className="auth-app-panel">
          <PixelMark size={26} className="auth-app-logo" />
          <h1 className="auth-app-title">{copy.title}</h1>
          <p className="auth-app-sub">{copy.sub}</p>

          <div className="auth-app-oauth">
            <button type="button" className="auth-app-oauth-btn" onClick={social}><GoogleIcon /> <span>{mode === 'signup' ? 'Sign up' : 'Sign in'} with Google</span></button>
            <button type="button" className="auth-app-oauth-btn" onClick={social}><AppleIcon /> <span>{mode === 'signup' ? 'Sign up' : 'Sign in'} with Apple</span></button>
          </div>

          <div className="auth-app-divider"><span>Or</span></div>

          <form onSubmit={submit} noValidate>
            <input
              ref={emailRef}
              type="email"
              className="auth-app-input"
              placeholder="Enter your email"
              value={email}
              onChange={(e) => { setEmail(e.target.value); setError(''); }}
              autoComplete="email"
              autoFocus
              disabled={loading}
              aria-label="Email address"
              aria-invalid={emailBad}
            />
            {error && <p className="auth-app-error" role="alert">{error}</p>}
            <button type="submit" className="auth-app-submit" disabled={loading}>
              {loading ? <Loader2 size={15} className="gate-spin" /> : copy.submit}
            </button>
          </form>

          <p className="auth-app-switch">
            {copy.switchText}{' '}
            <button type="button" onClick={() => setMode(mode === 'signup' ? 'signin' : 'signup')}>{copy.switchCta}</button>
          </p>

          <div className="auth-app-browser">
            {browser === null && (
              <button type="button" className="auth-app-quiet" onClick={viaBrowser}>
                {mode === 'signup' ? 'Sign up' : 'Sign in'} on the website instead <ArrowUpRight size={12} />
              </button>
            )}
            {browser === 'waiting' && (
              <p className="auth-app-wait" role="status"><Loader2 size={12} className="gate-spin" /> Waiting for the browser…{' '}
                <button type="button" className="auth-app-quiet" onClick={() => setBrowser('paste')}>Paste a link</button></p>
            )}
            {browser === 'paste' && (
              <form onSubmit={submitLink} className="auth-app-paste">
                <label htmlFor="si-link-input"><Link2 size={12} /> Paste the link from the account page ("Open NELLY")</label>
                <div>
                  <input id="si-link-input" value={link} onChange={(e) => { setLink(e.target.value); setError(''); }}
                    placeholder="nelly://auth/callback?…" spellCheck={false} autoComplete="off" />
                  <button type="submit" disabled={!link.trim()}>Sign in</button>
                </div>
              </form>
            )}
          </div>
        </div>
        <p className="auth-app-foot">Placeholder sign-in: no server yet, any email works and stays on this PC.</p>
      </div>

      <figure className="auth-app-art" aria-hidden="true">
        <img key={mode} src={copy.art} alt="" />
        <img className="auth-app-seal" src="./images/prints/seal.svg" alt="" />
      </figure>
    </div>
  );
}

export default SignInScreen;
