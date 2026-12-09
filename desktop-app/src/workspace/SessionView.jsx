import React from 'react';
import { Check, ShieldAlert, Loader2, Play, Square, Terminal, CircleSlash, RotateCcw } from 'lucide-react';
import Wordmark from './Wordmark';
import Composer from './Composer';
import { AGENT } from '../agent';

const SUGGESTIONS = ['Open Notepad and draft a to-do list', 'Mute notifications in Discord', 'Save this week’s screenshots to a folder'];

function Mark({ status }) {
  if (status === 'done') return <Check size={13} className="ws-mk done" strokeWidth={2.6} />;
  if (status === 'gate') return <ShieldAlert size={13} className="ws-mk gate" />;
  if (status === 'active') return <Loader2 size={13} className="ws-mk active ws-spin" />;
  return <span className="ws-mk idle" />;
}

function statusLine(s) {
  const r = s.run;
  if (!r) return s.status === 'info' ? 'Not run' : '';
  const n = r.steps.length;
  const done = r.steps.filter((x) => x.status === 'done').length;
  if (s.status === 'running') return n ? `Working · ${Math.min(done + 1, n)}/${n}` : 'Planning';
  if (s.status === 'waiting') return `Needs you · ${done + 1}/${n}`;
  if (s.status === 'done') return `Done · ${n}/${n}`;
  return 'Stopped';
}

export default function SessionView({ session: s, draft, onDraft, onSubmit, mode, onMode, model, onModel,
  onStartDemo, onApprove, onDeny, onStop }) {
  const busy = s.status === 'running' || s.status === 'waiting';
  const composer = (
    <Composer value={draft} onChange={onDraft} onSubmit={onSubmit} mode={mode} onMode={onMode}
      model={model} onModel={onModel} disabled={busy} autoFocus={s.status === 'new'}
      placeholder={s.status === 'new' ? 'What should we take off your hands?' : undefined} />
  );

  if (s.status === 'new') {
    return (
      <main className="ws-main" id="main-content">
        <div className="ws-scroll">
          <div className="ws-empty">
            <Wordmark className="ws-word" height={72} />
            <p>Describe a task in your own words. NELLY reads your screen, plans the steps, and checks in before anything risky.</p>
            <div className="ws-chips">
              {SUGGESTIONS.map((c) => <button key={c} type="button" className="ws-chip" onClick={() => onDraft(c)}>{c}</button>)}
              {!AGENT.connected && <button type="button" className="ws-chip demo" onClick={onStartDemo}><Play size={11} /> Watch a demo run</button>}
            </div>
          </div>
        </div>
        {composer}
      </main>
    );
  }

  const r = s.run;
  return (
    <main className="ws-main" id="main-content">
      <div className="ws-scroll">
        <div className="ws-col ws-thread">
          <div className="ws-you">
            <p>{s.goal}</p>
            <div className="ws-you-meta">
              <span>{s.mode === 'ask' ? 'Ask' : 'Execute'}</span>
              {statusLine(s) && <span>{statusLine(s)}</span>}
              {s.note === 'demo' && <span>Demo run</span>}
              <span className="ws-you-actions">
                {busy && <button type="button" className="ws-mini danger" onClick={onStop}><Square size={10} /> Stop</button>}
                {s.note === 'demo' && !busy && <button type="button" className="ws-mini" onClick={onStartDemo}><RotateCcw size={11} /> Replay</button>}
              </span>
            </div>
          </div>

          {s.status === 'info' && (
            <div className="ws-agent">
              <p>This app isn't connected to NELLY's agent yet, so nothing ran on your desktop. Until it is, run it from a terminal in the NELLY folder:</p>
              <div className="ws-term"><Terminal size={13} /><code>{AGENT.terminalHint(s.goal)}</code></div>
              <button type="button" className="ws-mini" onClick={onStartDemo}><Play size={11} /> Watch a demo run instead</button>
            </div>
          )}

          {r && (
            <div className="ws-agent">
              {!r.steps.length && s.status === 'running' && <p className="ws-thinking"><Loader2 size={13} className="ws-spin" /> Reading the screen and planning…</p>}
              {r.steps.length > 0 && <p>I'll open Chat, go to #team and post the message. Sending waits for your OK.</p>}
              {r.steps.length > 0 && (
                <ol className="ws-steps">
                  {r.steps.map((st, i) => {
                    const gate = r.ask && st.status === 'active';
                    return (
                      <li key={i} className={`ws-step ${gate ? 'gate' : st.status}`}>
                        <Mark status={gate ? 'gate' : st.status} />
                        <span className="ws-step-l">{st.label}</span>
                        <code className="ws-act">{st.action}</code>
                        <span className="ws-t">{st.status === 'done' ? st.time : ''}</span>
                      </li>
                    );
                  })}
                </ol>
              )}

              {r.ask && (
                <section className="ws-ask" aria-label="Needs your OK">
                  <div className="ws-ask-h"><ShieldAlert size={14} /><strong>{r.ask.title}</strong><span className="ws-tier">Always asks</span></div>
                  <div className="ws-preview">{r.ask.detail}</div>
                  <div className="ws-ask-a">
                    <button type="button" className="ws-yes" onClick={onApprove} autoFocus>Send <kbd>Enter</kbd></button>
                    <button type="button" className="ws-no" onClick={onDeny}>Don't send <kbd>Esc</kbd></button>
                    <small>Sending, deleting and buying always ask.</small>
                  </div>
                </section>
              )}

              {r.result && (
                <div className={`ws-res${s.status === 'done' ? ' ok' : ''}`} role="status">
                  {s.status === 'done' ? <Check size={14} strokeWidth={2.6} /> : <CircleSlash size={14} />}<span>{r.result}</span>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      {composer}
    </main>
  );
}
