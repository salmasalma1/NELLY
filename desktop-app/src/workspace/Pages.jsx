import React, { useRef, useState } from 'react';
import { FileText, ExternalLink, LogOut, X, ChevronRight, Cpu, Palette, UserRound, ImagePlus, Trash2 } from 'lucide-react';
import { ACCENTS, BACKGROUNDS, downscaleImage } from '../appearance';
import { openWebsite } from '../session';

function Seg({ value, options, onChange, label }) {
  return (
    <div className="ws-seg" role="group" aria-label={label}>
      {options.map(([v, l]) => <button key={v} type="button" aria-pressed={value === v} onClick={() => onChange(v)}>{l}</button>)}
    </div>
  );
}

export function SkillsPage() {
  return (
    <div className="ws-page">
      <h2>Skills</h2>
      <p>Ways of doing things NELLY has learned and can replay without deciding every step again.</p>
      <div className="ws-list ws-list-empty">
        <div><strong>No skills yet</strong><small>Task memory is on NELLY's roadmap. When it lands, a task that worked can be saved here and replayed.</small></div>
      </div>
    </div>
  );
}

export function ScheduledPage() {
  return (
    <div className="ws-page">
      <h2>Scheduled tasks</h2>
      <p>Run a task at a set time, such as every weekday at 9:00.</p>
      <div className="ws-list ws-list-empty">
        <div><strong>No scheduled tasks</strong><small>Planned for a later release. A scheduled task will still ask before sending, deleting or buying.</small></div>
      </div>
    </div>
  );
}

export function FilesPage({ sessions, onOpen }) {
  const rows = sessions.flatMap((s) => (s.run?.files || []).map((f) => ({ ...f, session: s })));
  return (
    <div className="ws-page">
      <h2>Files</h2>
      <p>Files that NELLY created or changed, by session.</p>
      {rows.length ? (
        <ul className="ws-list">
          {rows.map((f) => (
            <li key={f.session.id + f.path}><FileText size={15} />
              <div><code>{f.path}</code><small>{f.change} · <button type="button" className="ws-link" onClick={() => onOpen(f.session.id)}>{f.session.title}</button></small></div>
            </li>
          ))}
        </ul>
      ) : (
        <div className="ws-list ws-list-empty"><div><strong>No files yet</strong><small>When a task creates or changes a file, it is listed here.</small></div></div>
      )}
    </div>
  );
}

const SECTIONS = [
  { id: 'agent', label: 'Agent', icon: Cpu },
  { id: 'appearance', label: 'Appearance', icon: Palette },
  { id: 'account', label: 'Account', icon: UserRound },
];

function BackgroundPicker({ background, theme }) {
  const { bg, setBg, image, setImage } = background;
  const file = useRef(null);
  const [msg, setMsg] = useState('');
  const pick = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (!f) return;
    try {
      const url = await downscaleImage(f);
      const kept = setImage(url);
      setMsg(kept ? '' : 'The picture is on, but it is too big to keep after a restart. Try a smaller one.');
    } catch (err) { setMsg(err.message); }
  };
  return (
    <>
      <li className="ws-li-col">
        <div>Background<small>The al-Andalus prints, or your own picture. It stays on this PC.</small></div>
        <div className="ws-bgtiles" role="radiogroup" aria-label="Background">
          {Object.entries(BACKGROUNDS).map(([k, b]) => {
            if (k === 'custom' && !image) return null;
            return (
              <button key={k} type="button" role="radio" aria-checked={bg.kind === k}
                className={`ws-bgtile${bg.kind === k ? ' on' : ''}`} onClick={() => setBg((x) => ({ ...x, kind: k }))}>
                <span className={`ws-bgtile-pv ws-pv-${k}${theme === 'light' ? ' light' : ''}`}
                  style={k === 'custom' ? { backgroundImage: `url("${image}")` } : b.print ? { backgroundImage: `url("${b.print}")` } : undefined} />
                <span>{b.label}</span>
              </button>
            );
          })}
          <button type="button" className="ws-bgtile add" onClick={() => file.current?.click()}>
            <span className="ws-bgtile-pv"><ImagePlus size={16} /></span>
            <span>{image ? 'Change image' : 'Add image'}</span>
          </button>
          <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={pick} />
        </div>
        {msg && <p className="ws-warn-msg" role="alert">{msg}</p>}
        {image && (
          <button type="button" className="ws-btn ws-btn-quiet" onClick={() => { setImage(''); setMsg(''); }}><Trash2 size={12} /> Remove your image</button>
        )}
      </li>
      {bg.kind !== 'none' && (
        <>
          <li><div>Dim<small>Darkens the background so text stays readable</small></div>
            <div className="ws-range">
              <input type="range" min="0" max="0.85" step="0.05" value={bg.dim} aria-label="Dim"
                onChange={(e) => setBg((x) => ({ ...x, dim: Number(e.target.value) }))} />
              <span>{Math.round(bg.dim * 100)}%</span>
            </div></li>
          {bg.kind === 'custom' && (
            <li><div>Blur</div>
              <Seg label="Blur" value={bg.blur ? 'on' : 'off'} options={[['off', 'Off'], ['on', 'On']]} onChange={(v) => setBg((x) => ({ ...x, blur: v === 'on' }))} /></li>
          )}
        </>
      )}
    </>
  );
}

export function SettingsModal({ section, onSection, onClose, prefs, onPrefs, theme, onTheme, accent, onAccent, email, onSignOut, background }) {
  const set = (k) => (v) => onPrefs({ ...prefs, [k]: v });
  const current = SECTIONS.find((x) => x.id === section) || SECTIONS[0];
  return (
    <div className="ws-modal-layer" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="ws-modal" role="dialog" aria-modal="true" aria-label="Settings">
        <nav className="ws-modal-nav">
          {SECTIONS.map(({ id, label, icon: Icon }) => (
            <button key={id} type="button" className={`ws-nav${current.id === id ? ' on' : ''}`} onClick={() => onSection(id)}>
              <Icon size={14} /><span>{label}</span><ChevronRight size={13} className="ws-nav-chev" />
            </button>
          ))}
        </nav>
        <div className="ws-modal-body">
          <div className="ws-modal-head">
            <span className="ws-crumb">Settings <ChevronRight size={12} /> {current.label}</span>
            <button type="button" className="ws-ib" onClick={onClose} aria-label="Close settings" autoFocus><X size={15} /></button>
          </div>

          {current.id === 'agent' && (
            <>
              <p className="ws-modal-lead">These take effect once the app is connected to the agent. Until then, the agent reads them from its <code>.env</code> file.</p>
              <ul className="ws-list">
                <li><div>Input<small>Dry run plans and looks but clicks and types nothing · <code>NELLY_LIVE_INPUT</code></small></div>
                  <Seg label="Input" value={prefs.dryRun ? 'dry' : 'live'} options={[['dry', 'Dry run'], ['live', 'Real input']]} onChange={(v) => set('dryRun')(v === 'dry')} /></li>
                <li><div>Approvals<small>Standard asks for sending, deleting and buying. Strict also asks above low risk · <code>NELLY_POLICY_MODE</code></small></div>
                  <Seg label="Approvals" value={prefs.policy} options={[['standard', 'Standard'], ['strict', 'Strict']]} onChange={set('policy')} /></li>
                <li><div>Read only the window in front<small>Much faster screen reading · <code>NELLY_CAPTURE=window</code></small></div>
                  <Seg label="Capture" value={prefs.windowOnly ? 'on' : 'off'} options={[['off', 'Off'], ['on', 'On']]} onChange={(v) => set('windowOnly')(v === 'on')} /></li>
                <li><div>Model provider<small>Any OpenAI-compatible provider. Keys stay in the agent's <code>.env</code> for now, not in this app.</small></div></li>
              </ul>
            </>
          )}

          {current.id === 'appearance' && (
            <ul className="ws-list">
              <li><div>Theme</div><Seg label="Theme" value={theme} options={[['dark', 'Dark'], ['light', 'Light']]} onChange={onTheme} /></li>
              <li><div>Accent</div>
                <div className="ws-swatches" role="radiogroup" aria-label="Accent">
                  {Object.entries(ACCENTS).map(([k, a]) => (
                    <button key={k} type="button" role="radio" aria-checked={accent === k} aria-label={a.label} title={a.label}
                      className={`ws-swatch${accent === k ? ' on' : ''}`} style={{ '--sw': theme === 'dark' ? a.dark : a.light }} onClick={() => onAccent(k)} />
                  ))}
                </div></li>
              {background && <BackgroundPicker background={background} theme={theme} />}
            </ul>
          )}

          {current.id === 'account' && (
            <ul className="ws-list">
              <li><div>{email}<small>Managed on the NELLY website</small></div>
                <button type="button" className="ws-btn" onClick={() => openWebsite('account')}><ExternalLink size={12} /> Open website</button></li>
              <li><div>Sign out<small>Your sessions and settings stay on this PC</small></div>
                <button type="button" className="ws-btn" onClick={onSignOut}><LogOut size={12} /> Sign out</button></li>
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
