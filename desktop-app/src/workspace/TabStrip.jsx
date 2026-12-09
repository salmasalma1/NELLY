import React from 'react';
import { PanelLeft, PanelRight, Plus, X, PictureInPicture2, Settings } from 'lucide-react';
import WindowControls from './WindowControls';
import { statusDot } from './status';

/* Session tabs across the top. The empty strip is the window's drag area. */
export default function TabStrip({ sessions, open, currentId, viewIsSession, onSelect, onClose, onNew,
  onToggleSide, onToggleInspector, inspectorOpen, onCompact, onSettings }) {
  const byId = Object.fromEntries(sessions.map((s) => [s.id, s]));
  const onKey = (e, id) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(id); }
    if (e.key === 'Delete') onClose(id);
  };
  return (
    <header className="ws-top">
      <button type="button" className="ws-ib" onClick={onToggleSide} aria-label="Toggle sidebar" title="Toggle sidebar"><PanelLeft size={15} /></button>
      <div className="ws-tabs" role="tablist" aria-label="Open sessions">
        {open.map((id) => {
          const s = byId[id];
          if (!s) return null;
          const on = viewIsSession && id === currentId;
          return (
            <div key={id} className={`ws-tab${on ? ' on' : ''}`} role="tab" aria-selected={on} tabIndex={0}
              onClick={() => onSelect(id)} onKeyDown={(e) => onKey(e, id)} title={s.title}>
              {s.status !== 'new' && <span className={`ws-dot ${statusDot(s.status)}`} />}
              <span className="ws-tab-title">{s.title}</span>
              <button type="button" className="ws-tab-x" aria-label={`Close ${s.title}`}
                onClick={(e) => { e.stopPropagation(); onClose(id); }}><X size={11} /></button>
            </div>
          );
        })}
        <button type="button" className="ws-ib ws-addtab" onClick={onNew} aria-label="New session" title="New session (Ctrl N)"><Plus size={14} /></button>
      </div>
      <div className="ws-tools">
        <button type="button" className="ws-ib" onClick={onSettings} aria-label="Settings" title="Settings (Ctrl ,)"><Settings size={14} /></button>
        <button type="button" className="ws-ib" onClick={onCompact} aria-label="Compact mode" title="Compact mode"><PictureInPicture2 size={14} /></button>
        {viewIsSession && (
          <button type="button" className={`ws-ib${inspectorOpen ? ' on' : ''}`} onClick={onToggleInspector} aria-pressed={inspectorOpen}
            aria-label="Inspector" title="Inspector (Ctrl I)"><PanelRight size={15} /></button>
        )}
      </div>
      <WindowControls />
    </header>
  );
}
