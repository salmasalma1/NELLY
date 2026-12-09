import React, { useCallback, useEffect, useRef, useState } from 'react';
import TabStrip from './TabStrip';
import Sidebar from './Sidebar';
import SessionView from './SessionView';
import Inspector from './Inspector';
import StatusBar from './StatusBar';
import { SkillsPage, ScheduledPage, FilesPage, SettingsModal } from './Pages';
import { loadPrefs, savePrefs } from '../prefs';
import { useSessions } from './useSessions';
import { useBackground, BackgroundLayer } from './Background';

const narrow = () => window.innerWidth <= 860;

/* The signed-in app: tabs, sidebar, session, inspector, status bar. */
export default function Workspace({ email, theme, onTheme, accent, onAccent, onSignOut, onCompact }) {
  const S = useSessions();
  const [view, setView] = useState('session');
  const [sideOpen, setSideOpen] = useState(false);          // drawer, narrow windows
  const [sideCollapsed, setSideCollapsed] = useState(false); // wide windows
  const [inspOpen, setInspOpen] = useState(false);
  const [itab, setItab] = useState('screen');
  const [mode, setMode] = useState('execute');
  const [drafts, setDrafts] = useState({});
  const [prefs, setPrefs] = useState(loadPrefs);
  const [settings, setSettings] = useState(null);           // null | section id
  const background = useBackground();

  useEffect(() => savePrefs(prefs), [prefs]);

  const cur = S.current;

  // open the inspector when a run starts in the session on screen
  const lastRun = useRef(null);
  useEffect(() => {
    if (cur.status === 'running' && lastRun.current !== cur.id && !narrow()) { setInspOpen(true); lastRun.current = cur.id; }
    if (cur.status !== 'running' && cur.status !== 'waiting') lastRun.current = null;
  }, [cur.status, cur.id]);

  const goSession = useCallback((id) => { S.openSession(id); setView('session'); setSideOpen(false); }, [S]);
  const newSession = useCallback(() => { S.newSession(); setView('session'); setSideOpen(false); }, [S]);
  const toggleSide = () => (narrow() ? setSideOpen((o) => !o) : setSideCollapsed((c) => !c));

  const submit = (text) => {
    S.submit(cur.id, text, mode);
    setDrafts((d) => ({ ...d, [cur.id]: '' }));
  };

  useEffect(() => {
    const onKey = (e) => {
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === 'n') { e.preventDefault(); newSession(); return; }
      if (mod && e.key === ',') { e.preventDefault(); setSettings('agent'); return; }
      if (mod && e.key.toLowerCase() === 'i') { e.preventDefault(); setInspOpen((o) => !o); return; }
      if (mod && e.key.toLowerCase() === 'b') { e.preventDefault(); toggleSide(); return; }
      if (settings) { if (e.key === 'Escape') setSettings(null); return; }
      if (e.key === 'Escape' && sideOpen) { setSideOpen(false); return; }
      if (view !== 'session' || cur.status !== 'waiting') return;
      if (e.target.closest?.('textarea,input,select')) return;
      if (e.key === 'Enter' && !e.target.closest?.('button')) { e.preventDefault(); S.approve(cur.id); }
      if (e.key === 'Escape') { e.preventDefault(); S.deny(cur.id); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  let page;
  if (view === 'skills') page = <SkillsPage />;
  else if (view === 'scheduled') page = <ScheduledPage />;
  else if (view === 'files') page = <FilesPage sessions={S.sessions} onOpen={goSession} />;

  return (
    <div className={`ws${background.bg.kind !== 'none' ? ' has-bg' : ''}`}>
      <BackgroundLayer bg={background.bg} image={background.image} />
      <a className="skip-link" href="#main-content">Skip to content</a>
      <TabStrip sessions={S.sessions} open={S.open} currentId={cur.id} viewIsSession={view === 'session'}
        onSelect={goSession} onClose={S.closeTab} onNew={newSession} onToggleSide={toggleSide}
        onToggleInspector={() => setInspOpen((o) => !o)} inspectorOpen={inspOpen}
        onCompact={onCompact} onSettings={() => setSettings('agent')} />
      <div className="ws-body">
        {(sideOpen || (inspOpen && narrow())) && (
          <button type="button" className="ws-scrim" aria-label="Close panel" onClick={() => { setSideOpen(false); setInspOpen(false); }} />
        )}
        <Sidebar open={sideOpen} collapsed={sideCollapsed} view={view} onView={(v) => { setView(v); setSideOpen(false); }}
          sessions={S.sessions} currentId={cur.id} onOpen={goSession} onDelete={S.deleteSession} onNew={newSession}
          email={email} theme={theme} onTheme={onTheme} onSettings={setSettings} />

        {view === 'session' ? (
          <SessionView session={cur}
            draft={drafts[cur.id] || ''} onDraft={(v) => setDrafts((d) => ({ ...d, [cur.id]: v }))}
            onSubmit={submit} mode={mode} onMode={setMode}
            model={prefs.model} onModel={(m) => setPrefs((p) => ({ ...p, model: m }))}
            onStartDemo={() => S.startDemo(cur.id)} onApprove={() => S.approve(cur.id)} onDeny={() => S.deny(cur.id)}
            onStop={() => S.stop(cur.id)} />
        ) : (
          <main className="ws-main" id="main-content"><div className="ws-scroll">{page}</div></main>
        )}

        {view === 'session' && (
          <Inspector open={inspOpen} onClose={() => setInspOpen(false)} tab={itab} onTab={setItab} session={cur} />
        )}
      </div>
      <StatusBar dryRun={prefs.dryRun} policy={prefs.policy} onSettings={setSettings} />

      {settings && (
        <SettingsModal section={settings} onSection={setSettings} onClose={() => setSettings(null)}
          prefs={prefs} onPrefs={setPrefs} theme={theme} onTheme={onTheme} accent={accent} onAccent={onAccent}
          email={email} onSignOut={onSignOut} background={background} />
      )}
    </div>
  );
}
