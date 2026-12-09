import { useCallback, useEffect, useRef, useState } from 'react';
import { AGENT, DEMO_GOAL, startDemoRun } from '../agent';

/* ═══════════════════════════════════════════════════════════
   Sessions: what is open in tabs, what each session holds, and
   the run in progress. Saved on this PC (localStorage); a run
   cannot outlive the app, so one left running is marked stopped.

   session = {
     id, title, createdAt, status: 'new' | 'running' | 'waiting' | 'done' | 'stopped' | 'info',
     goal, mode: 'execute' | 'ask', note,
     run: { steps: [{ label, action, doneWhen, status, time }], ask, result, logs: [{ t, node, text }],
            target, files: [] } | null,
   }
   ═══════════════════════════════════════════════════════════ */

const KEY = 'nelly-sessions-v1';
const now = () => new Date();
const clock = () => now().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
const newId = () => `s-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;

const settle = (steps = []) => steps.map((x) => (x.status === 'active' ? { ...x, status: 'queued' } : x));
const blank = () => ({ id: newId(), title: 'New session', createdAt: now().toISOString(), status: 'new', goal: '', mode: 'execute', note: '', run: null });

function load() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY));
    if (!saved?.sessions?.length) return null;
    const sessions = saved.sessions.map((s) => (s.status === 'running' || s.status === 'waiting'
      ? { ...s, status: 'stopped', run: s.run && { ...s.run, steps: settle(s.run.steps), ask: null, result: 'Stopped when the app closed.' } }
      : s.status === 'stopped' && s.run ? { ...s, run: { ...s.run, steps: settle(s.run.steps) } } : s));
    const ids = new Set(sessions.map((s) => s.id));
    const open = (saved.open || []).filter((id) => ids.has(id));
    return { sessions, open: open.length ? open : [sessions[0].id], current: ids.has(saved.current) ? saved.current : (open[0] || sessions[0].id) };
  } catch { return null; }
}

const titleFrom = (text) => (text.length > 40 ? `${text.slice(0, 40).trimEnd()}…` : text);

export function useSessions() {
  const [state, setState] = useState(() => {
    const restored = load();
    if (restored) return restored;
    const first = blank();
    return { sessions: [first], open: [first.id], current: first.id };
  });
  const runs = useRef({}); // session id -> run controller

  useEffect(() => {
    try { localStorage.setItem(KEY, JSON.stringify(state)); } catch { /* storage full or unavailable */ }
  }, [state]);

  useEffect(() => () => Object.values(runs.current).forEach((r) => r.stop()), []);

  const patch = useCallback((id, fn) => {
    setState((st) => ({ ...st, sessions: st.sessions.map((s) => (s.id === id ? { ...s, ...fn(s) } : s)) }));
  }, []);

  const patchRun = useCallback((id, fn) => patch(id, (s) => ({ run: { ...s.run, ...fn(s.run) } })), [patch]);

  const newSession = useCallback(() => {
    const s = blank();
    setState((st) => ({ sessions: [s, ...st.sessions], open: [...st.open, s.id], current: s.id }));
    return s.id;
  }, []);

  const openSession = useCallback((id) => {
    setState((st) => ({ ...st, open: st.open.includes(id) ? st.open : [...st.open, id], current: id }));
  }, []);

  const closeTab = useCallback((id) => {
    setState((st) => {
      const open = st.open.filter((x) => x !== id);
      if (!open.length) {
        const s = blank();
        // drop untouched blank sessions instead of piling them up
        return { sessions: [s, ...st.sessions.filter((x) => x.status !== 'new')], open: [s.id], current: s.id };
      }
      const i = st.open.indexOf(id);
      return { ...st, open, current: st.current === id ? open[Math.max(0, i - 1)] : st.current };
    });
  }, []);

  const deleteSession = useCallback((id) => {
    runs.current[id]?.stop();
    delete runs.current[id];
    setState((st) => {
      const sessions = st.sessions.filter((s) => s.id !== id);
      const open = st.open.filter((x) => x !== id);
      if (!sessions.length || !open.length) {
        const s = blank();
        return { sessions: [s, ...sessions], open: [s.id], current: s.id };
      }
      return { sessions, open, current: st.current === id ? open[open.length - 1] : st.current };
    });
  }, []);

  /* Event handler for one session's run. */
  const handleEvent = useCallback((id) => (ev) => {
    const log = (node, text) => patchRun(id, (r) => ({ logs: [...r.logs, { t: clock(), node, text }] }));
    switch (ev.type) {
      case 'log': log(ev.node, ev.text); break;
      case 'plan': patchRun(id, () => ({ steps: ev.steps.map((s) => ({ ...s, status: 'queued', time: '' })) })); break;
      case 'step': patchRun(id, (r) => ({ steps: r.steps.map((s, i) => (i === ev.index ? { ...s, status: ev.status, time: ev.time || s.time } : s)) })); break;
      case 'screen': patchRun(id, () => ({ target: ev.target })); break;
      case 'ask': patch(id, (s) => ({ status: 'waiting', run: { ...s.run, ask: { title: ev.title, detail: ev.detail } } })); break;
      case 'done':
      case 'stopped':
        delete runs.current[id];
        patch(id, (s) => ({ status: ev.type === 'done' ? 'done' : 'stopped', run: { ...s.run, steps: ev.type === 'done' ? s.run.steps : settle(s.run.steps), ask: null, result: ev.result } }));
        break;
      default:
    }
  }, [patch, patchRun]);

  const startDemo = useCallback((id) => {
    runs.current[id]?.stop();
    patch(id, () => ({
      goal: DEMO_GOAL, title: titleFrom(DEMO_GOAL), status: 'running', mode: 'execute', note: 'demo',
      run: { steps: [], ask: null, result: '', logs: [], target: null, files: [] },
    }));
    runs.current[id] = startDemoRun(handleEvent(id));
  }, [patch, handleEvent]);

  /* A typed goal. The agent is not connected yet, so nothing runs:
     the session records the goal and says how to run it today. */
  const submit = useCallback((id, text, mode) => {
    patch(id, (s) => ({
      goal: text, mode, status: 'info',
      title: s.status === 'new' ? titleFrom(text) : s.title,
      note: AGENT.connected ? '' : 'not-connected',
      run: null,
    }));
  }, [patch]);

  const approve = useCallback((id) => {
    patch(id, (s) => ({ status: 'running', run: { ...s.run, ask: null } }));
    runs.current[id]?.approve();
  }, [patch]);
  const deny = useCallback((id) => runs.current[id]?.deny(), []);
  const stop = useCallback((id) => runs.current[id]?.stop(), []);

  const current = state.sessions.find((s) => s.id === state.current) || state.sessions[0];

  return {
    sessions: state.sessions, open: state.open, current,
    newSession, openSession, closeTab, deleteSession, startDemo, submit, approve, deny, stop,
  };
}
