import React, { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { ArrowLeft, Loader2 } from "lucide-react";
import PixelMark from "../../../brand/PixelMark";
import { signIn, signUp } from "../auth";

/* ═══════════════════════════════════════════════════════════
   AuthPage — split sign-in / sign-up

   A quiet form panel on the left, full-bleed artwork on the
   right. Sign-up is the first step only: an email gets you in,
   the rest is collected during onboarding.
   ═══════════════════════════════════════════════════════════ */

const ART = {
  signin: { src: "./images/auth/signin.png" },
  signup: { src: "./images/auth/signup.png" },
};

const COPY = {
  signin: {
    title: "Welcome back!",
    sub: "Your desktop agent: it reads your screen, plans the steps, and asks before anything risky.",
    submit: "Sign in with email",
    switchText: "Don't have an account?",
    switchCta: "Sign up",
  },
  signup: {
    title: "Create your account",
    sub: "Hand off desktop work in a few words. Setup takes a minute.",
    submit: "Continue with email",
    switchText: "Already have an account?",
    switchCta: "Sign in",
  },
};

function GoogleIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9 3.6l6.7-6.7C35.6 2.6 30.2 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.8 6.1C12.3 13.2 17.6 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.1 24.6c0-1.6-.1-3.1-.4-4.6H24v9.1h12.4c-.5 2.9-2.2 5.3-4.7 6.9l7.3 5.7c4.3-3.9 6.8-9.8 6.8-17.1z" />
      <path fill="#FBBC05" d="M10.4 28.7c-.5-1.4-.8-2.9-.8-4.7s.3-3.2.8-4.7l-7.8-6.1C.9 16.3 0 20 0 24s.9 7.7 2.6 10.8l7.8-6.1z" />
      <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.3-5.7c-2 1.4-4.7 2.3-8.6 2.3-6.4 0-11.7-3.7-13.6-9.1l-7.8 6.1C6.5 42.6 14.6 48 24 48z" />
    </svg>
  );
}

function AppleIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M16.36 12.78c.02-2.2 1.8-3.26 1.88-3.31-1.02-1.5-2.62-1.7-3.18-1.73-1.35-.14-2.64.8-3.33.8-.69 0-1.75-.78-2.87-.76-1.48.02-2.84.86-3.6 2.18-1.53 2.66-.39 6.6 1.1 8.76.73 1.06 1.6 2.25 2.74 2.2 1.1-.04 1.52-.71 2.85-.71 1.33 0 1.7.71 2.87.69 1.18-.02 1.93-1.08 2.65-2.14.84-1.23 1.18-2.42 1.2-2.48-.03-.01-2.3-.88-2.31-3.5zM14.2 5.98c.6-.74 1.02-1.75.9-2.78-.87.04-1.94.59-2.57 1.32-.56.65-1.06 1.7-.93 2.7.98.08 1.98-.5 2.6-1.24z" />
    </svg>
  );
}

function AuthPage({ mode = "signin", fromApp = false, onAuthed, onSwitchMode, onBack }) {
  const isSignUp = mode === "signup";
  const copy = COPY[isSignUp ? "signup" : "signin"];
  const art = ART[isSignUp ? "signup" : "signin"];

  const [email, setEmail] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const h = (e) => { if (e.key === "Escape") onBack?.(); };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onBack]);

  useEffect(() => { setError(""); }, [mode]);

  const submit = (e) => {
    e.preventDefault();
    const value = email.trim();
    if (!value) { setError("Enter your email to continue"); return; }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) { setError("That doesn't look like an email address"); return; }

    setLoading(true);
    (isSignUp ? signUp(value) : signIn(value))
      .then((session) => onAuthed?.(session))
      .catch(() => { setError("Something went wrong. Try again."); setLoading(false); });
  };

  return (
    <div className="auth">
      <motion.div
        className="auth-form-side"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ duration: 0.3 }}
      >
        {onBack && (
          <button className="auth-back" onClick={onBack} aria-label="Back">
            <ArrowLeft size={14} /> Back
          </button>
        )}

        <div className="auth-panel">
          <PixelMark size={26} className="auth-logo" />

          {fromApp && (
            <p className="auth-from-app">Signing in to the NELLY desktop app</p>
          )}
          <h1 className="auth-title">{copy.title}</h1>
          <p className="auth-sub">{copy.sub}</p>

          <div className="auth-oauth">
            <button type="button" className="auth-oauth-btn" onClick={() => setError("Social sign-in is not connected yet — use your email below.")}>
              <GoogleIcon /> <span>{isSignUp ? "Sign up" : "Sign in"} with Google</span>
            </button>
            <button type="button" className="auth-oauth-btn" onClick={() => setError("Social sign-in is not connected yet — use your email below.")}>
              <AppleIcon /> <span>{isSignUp ? "Sign up" : "Sign in"} with Apple</span>
            </button>
          </div>

          <div className="auth-divider"><span>Or</span></div>

          <form onSubmit={submit} noValidate>
            <input
              type="email"
              className="auth-input"
              placeholder="Enter your email"
              value={email}
              onChange={(e) => { setEmail(e.target.value); setError(""); }}
              autoComplete="email"
              autoFocus
              disabled={loading}
              aria-label="Email address"
              aria-invalid={!!error}
            />

            {error && <p className="auth-error" role="alert">{error}</p>}

            <button type="submit" className="auth-submit" disabled={loading}>
              {loading ? <Loader2 size={15} className="auth-spin" /> : copy.submit}
            </button>
          </form>

          <p className="auth-switch">
            {copy.switchText}{" "}
            <button type="button" onClick={() => onSwitchMode?.(isSignUp ? "signin" : "signup")}>
              {copy.switchCta}
            </button>
          </p>
        </div>

        <nav className="auth-foot" aria-label="Legal">
          <a href="#/">Overview</a>
          <span aria-hidden="true">/</span>
          <a href="#/download">Download</a>
        </nav>
      </motion.div>

      <figure className="auth-art" aria-hidden="true">
        <img key={mode} src={art.src} alt="" />
        <img className="auth-art-seal" src="./images/prints/seal.svg" alt="" />
      </figure>
    </div>
  );
}

export default AuthPage;
