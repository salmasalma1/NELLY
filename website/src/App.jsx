import React, { useEffect, useState } from 'react';
import { useRoute, navigate } from './router';
import { useTheme } from './theme';
import { useLang, applyLang } from './i18n';
import { getSession } from './auth';
import LandingPage from './pages/LandingPage';
import AuthPage from './pages/AuthPage';
import DownloadPage from './pages/DownloadPage';
import AccountPage from './pages/AccountPage';
import DocsPage from './pages/DocsPage';

const TITLES = {
  '/': 'NELLY — desktop agent for Windows',
  '/download': 'Download NELLY for Windows',
  '/signin': 'Sign in · NELLY',
  '/signup': 'Create your account · NELLY',
  '/account': 'Your account · NELLY',
};

function App() {
  const { path, sub, params } = useRoute();
  const [theme, toggleTheme] = useTheme();
  const [lang, toggleLang] = useLang();
  const pageLang = applyLang(lang, path);
  const [session, setSession] = useState(getSession);
  const fromApp = params.get('from') === 'app';

  useEffect(() => { if (TITLES[path]) document.title = TITLES[path]; }, [path]);

  // The account page needs a session; send visitors without one to sign in.
  useEffect(() => {
    if (path === '/account' && !session) navigate('/signin');
  }, [path, session]);

  const shared = { theme, onToggleTheme: toggleTheme, session };

  if (path === '/signin' || path === '/signup') {
    return (
      <AuthPage
        mode={path === '/signup' ? 'signup' : 'signin'}
        fromApp={fromApp}
        onSwitchMode={(m) => navigate(m === 'signup' ? '/signup' : '/signin', fromApp ? { from: 'app' } : undefined)}
        onBack={() => navigate('/')}
        onAuthed={(s) => { setSession(s); navigate('/account', fromApp ? { from: 'app' } : undefined); }}
      />
    );
  }
  if (path === '/download') return <DownloadPage {...shared} showDemo={params.get('show') === 'demo'} />;
  if (path === '/docs') return <DocsPage {...shared} sub={sub} />;
  if (path === '/account' && session) {
    return <AccountPage {...shared} fromApp={fromApp} onSignedOut={() => { setSession(null); navigate('/'); }} />;
  }
  return <LandingPage {...shared} onNavigate={navigate} lang={pageLang} onToggleLang={toggleLang} />;
}

export default App;
