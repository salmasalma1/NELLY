import React, { useState, useEffect, useCallback } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Maximize2, X } from 'lucide-react';

import SignInScreen from './components/SignInScreen';
import Setup from './components/Setup';
import PixelMark from './components/PixelMark';
import Workspace from './workspace/Workspace';
import { WindowBar } from './workspace/WindowControls';
import { ACCENTS, hexToRgb } from './appearance';
import { getSession, saveSession, clearSession, isSetupDone, markSetupDone, onAuthCallback } from './session';

/* ═══════════════════════════════════════════════════════════════
   NELLY — root
   signin (in the browser) → setup (first run) → workspace
   The workspace can shrink to a compact bar (Electron widget mode).
   ═══════════════════════════════════════════════════════════════ */

const pageTransition = {
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -12 },
  transition: { duration: 0.35, ease: [0.16, 1, 0.3, 1] },
};

const read = (key, fallback) => {
  try { return localStorage.getItem(key) || fallback; } catch { return fallback; }
};

function App() {
  const [session, setSession] = useState(getSession);
  const [authState, setAuthState] = useState(() => {
    if (!getSession()) return 'signin';
    return isSetupDone() ? 'app' : 'setup';
  });
  const [userName, setUserName] = useState(() => read('userName', getSession()?.name || ''));
  const [compact, setCompact] = useState(false);

  const [accent, setAccent] = useState(() => read('nelly-accent-v3', 'maroon'));
  const [theme, setTheme] = useState(() => {
    const saved = read('nelly-theme', '');
    return saved === 'light' ? 'light' : 'dark'; // dark by default
  });

  useEffect(() => {
    if (userName) { try { localStorage.setItem('userName', userName); } catch { /* ignore */ } }
  }, [userName]);

  // The website hands the session back (nelly://auth/callback, or a pasted link).
  const handleSignedIn = useCallback((auth) => {
    const next = saveSession(auth);
    setSession(next);
    setUserName((n) => n || next.name);
    setAuthState(isSetupDone() ? 'app' : 'setup');
  }, []);

  useEffect(() => onAuthCallback((auth) => { if (auth) handleSignedIn(auth); }), [handleSignedIn]);

  const handleSignOut = useCallback(() => {
    clearSession();
    setSession(null);
    setAuthState('signin');
  }, []);

  const handleOnboardingComplete = useCallback((data) => {
    markSetupDone();
    if (data?.userName) setUserName(data.userName);
    setAuthState('app');
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    try { localStorage.setItem('nelly-theme', theme); } catch { /* ignore */ }
  }, [theme]);

  // Paint the chosen accent over the token defaults
  useEffect(() => {
    const preset = ACCENTS[accent] || ACCENTS.maroon;
    const hex = theme === 'dark' ? preset.dark : preset.light;
    const root = document.documentElement.style;
    root.setProperty('--lp-accent', hex);
    root.setProperty('--lp-accent-soft', `rgba(${hexToRgb(hex)}, ${theme === 'dark' ? 0.16 : 0.11})`);
    try { localStorage.setItem('nelly-accent-v3', accent); } catch { /* ignore */ }
  }, [accent, theme]);

  const enterCompact = useCallback(() => { setCompact(true); window.electronAPI?.enterWidgetMode?.(); }, []);
  const exitCompact = useCallback(() => { setCompact(false); window.electronAPI?.exitWidgetMode?.(); }, []);

  if (compact) {
    return (
      <div className="ws-compactbar">
        <PixelMark size={16} />
        <span>NELLY</span>
        <button type="button" className="ws-ib" onClick={exitCompact} aria-label="Back to the full window" title="Back to the full window"><Maximize2 size={14} /></button>
        <button type="button" className="ws-ib" onClick={() => window.electronAPI?.closeWindow?.()} aria-label="Close" title="Close"><X size={14} /></button>
      </div>
    );
  }

  return (
    <>
      {authState !== 'app' && <WindowBar />}
      <AnimatePresence mode="wait">
        {authState === 'signin' && (
          <motion.div key="signin" {...pageTransition} className="si-layer">
            <SignInScreen onSignedIn={handleSignedIn} />
          </motion.div>
        )}

        {authState === 'setup' && (
          <motion.div key="setup" {...pageTransition} className="setup-layer">
            <Setup userName={userName} onComplete={handleOnboardingComplete}
              theme={theme} onTheme={setTheme} accent={accent} onAccent={setAccent} />
          </motion.div>
        )}

        {authState === 'app' && (
          <motion.div key="app" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.25 }}>
            <Workspace
              email={session?.email || ''}
              theme={theme}
              onTheme={setTheme}
              accent={accent}
              onAccent={setAccent}
              onSignOut={handleSignOut}
              onCompact={enterCompact}
            />
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}

export default App;
