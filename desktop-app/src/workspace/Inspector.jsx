import React from 'react';
import { X, FileText, Check, ShieldCheck } from 'lucide-react';
import { DEMO_MESSAGE } from '../agent';

const TABS = [['screen', 'Screen'], ['plan', 'Plan'], ['logs', 'Logs'], ['files', 'Files']];

/* Where each grounding box sits on the mock Chat screen (% of the screen). */
const BOXES = {
  team: { id: 12, box: [3, 30, 25, 11], side: true },
  input: { id: 27, box: [33, 79, 48, 15] },
  send: { id: 28, box: [80, 79, 17, 15] },
};

function DemoScreen({ target }) {
  const sent = target === 'sent';
  const chatOpen = target && target !== 'app';
  const typed = target === 'input' || target === 'send';
  return (
    <div className="ws-screen" role="img" aria-label="The screen NELLY is reading, with detected elements outlined">
      {!chatOpen ? (
        <div className="ws-s-desk">
          {['Chat', 'Files', 'Notes'].map((n, i) => (
            <span key={n} className={`ws-s-icon${target === 'app' && i === 0 ? ' hit' : ''}`}><i className={`c${i}`} />{n}</span>
          ))}
          {target === 'app' && <span className="ws-gb tg" style={{ left: '6%', top: '8%', width: '16%', height: '26%' }}><span>id 3 · next</span></span>}
        </div>
      ) : (
        <>
          <div className="ws-s-side"><b>Chat</b><span># general</span><span className={target !== 'app' ? 'on' : ''}># team</span><span># design</span></div>
          <div className="ws-s-main">
            <b># team</b>
            <div className="ws-s-msg"><i />Draft is in the shared folder</div>
            <div className="ws-s-msg"><i />Nice, will read it today</div>
            {sent && <div className="ws-s-msg mine"><i /><strong>{DEMO_MESSAGE}</strong></div>}
          </div>
          <div className="ws-s-in">{typed && !sent ? DEMO_MESSAGE : <span>Message</span>}</div>
          <div className="ws-s-send">Send</div>
          {Object.entries(BOXES).map(([k, b]) => (
            <span key={k} className={`ws-gb${b.side ? ' side' : ''}${k === target ? ' tg' : ''}`}
              style={{ left: `${b.box[0]}%`, top: `${b.box[1]}%`, width: `${b.box[2]}%`, height: `${b.box[3]}%` }}>
              <span>id {b.id}{k === target ? ' · next' : ''}</span>
            </span>
          ))}
        </>
      )}
    </div>
  );
}

export default function Inspector({ open, onClose, tab, onTab, session }) {
  const r = session?.run;
  const demo = session?.note === 'demo';
  let body;
  if (!r) {
    body = <p className="ws-muted">Nothing has run in this session. When a task runs, the screen NELLY reads, its plan, logs and files show here.</p>;
  } else if (tab === 'screen') {
    body = demo ? (
      <>
        <div className="ws-live">
          <span className={`ws-dot ${session.status === 'running' || session.status === 'waiting' ? 'run' : 'ok'}`} />
          <span>{r.target ? 'Looking at the screen' : 'Waiting for the first look'}</span>
        </div>
        <DemoScreen target={r.target} />
        <dl className="ws-dl">
          <dt>Next action</dt>
          <dd>{r.ask ? <><code>click id 28 "Send"</code> · waiting for you</> : session.status === 'running' ? 'Deciding…' : 'None'}</dd>
          <dt>Elements</dt><dd>Top 60 shown to the model</dd>
        </dl>
        <div className="ws-meters">
          {[['Screen look', 1.0], ['Decision', 2.6], ['Plan (once)', 3.8]].map(([l, v]) => (
            <div key={l} className="ws-meter"><span>{l}</span><i><b style={{ width: `${(v / 3.8) * 100}%` }} /></i><span>{v.toFixed(1)}s</span></div>
          ))}
        </div>
        <p className="ws-muted">Demo run. The times are typical figures from NELLY's development runs.</p>
      </>
    ) : <p className="ws-muted">No screen yet.</p>;
  } else if (tab === 'plan') {
    body = r.steps.length ? (
      <ol className="ws-plan">
        {r.steps.map((st, i) => {
          const gate = r.ask && st.status === 'active';
          const label = gate ? 'Needs you' : { done: 'Done', active: 'Working', queued: session.status === 'stopped' ? 'Not reached' : 'Next' }[st.status];
          return (
            <li key={i} className={gate ? 'gate' : st.status}>
              <div className="ws-plan-h">
                {st.status === 'done' ? <Check size={13} className="ok" /> : gate ? <ShieldCheck size={13} className="warn" /> : <span className="ws-plan-n">{i + 1}</span>}
                {st.label}<small>{label}</small>
              </div>
              <p>Done when: {st.doneWhen}</p>
            </li>
          );
        })}
      </ol>
    ) : <p className="ws-muted">Planning…</p>;
  } else if (tab === 'logs') {
    body = r.logs.length ? (
      <ul className="ws-logs">
        {r.logs.map((l, i) => <li key={i}><span>{l.t}</span><span>{l.node}</span><span>{l.text}</span></li>)}
      </ul>
    ) : <p className="ws-muted">No log lines yet.</p>;
  } else {
    body = r.files.length ? (
      <ul className="ws-list">{r.files.map((f) => <li key={f.path}><FileText size={15} /><div><code>{f.path}</code><small>{f.change}</small></div></li>)}</ul>
    ) : <p className="ws-muted">No files read or changed in this session.</p>;
  }

  return (
    <aside className={`ws-insp${open ? ' open' : ''}`} aria-label="Inspector">
      <div className="ws-itabs" role="tablist">
        {TABS.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => onTab(k)}>{l}</button>)}
        <button type="button" className="ws-ib ws-insp-close" onClick={onClose} aria-label="Close inspector"><X size={14} /></button>
      </div>
      <div className="ws-ipanel">{body}</div>
    </aside>
  );
}
