import React from 'react';
import { SquarePen, Sparkles, Clock3, FolderOpen, Settings, Trash2, Sun, Moon, MessagesSquare } from 'lucide-react';
import { statusDot, statusLabel } from './status';

const NAV = [
  { id: 'skills', label: 'Skills', icon: Sparkles },
  { id: 'scheduled', label: 'Scheduled tasks', icon: Clock3 },
  { id: 'files', label: 'Files', icon: FolderOpen },
];

function when(iso) {
  const d = new Date(iso);
  if (d.toDateString() === new Date().toDateString()) return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  return d.toLocaleDateString([], { weekday: 'short' });
}

export default function Sidebar({ open, collapsed, view, onView, sessions, currentId, onOpen, onDelete, onNew,
  email, theme, onTheme, onSettings }) {
  const recent = sessions.filter((s) => s.status !== 'new');
  return (
    <nav className={`ws-side${open ? ' open' : ''}${collapsed ? ' collapsed' : ''}`} aria-label="NELLY">
      <div className="ws-side-head">Workspace</div>
      <button type="button" className="ws-nav" onClick={onNew}>
        <SquarePen size={14} /><span>New session</span><kbd>Ctrl N</kbd>
      </button>
      {NAV.map(({ id, label, icon: Icon }) => (
        <button key={id} type="button" className={`ws-nav${view === id ? ' on' : ''}`} onClick={() => onView(id)} aria-current={view === id ? 'page' : undefined}>
          <Icon size={14} /><span>{label}</span>
        </button>
      ))}

      <div className="ws-side-head">Sessions{recent.length > 0 && <small>{recent.length}</small>}</div>
      <div className="ws-sess-list">
        {recent.length === 0 && (
          <div className="ws-side-empty"><MessagesSquare size={18} /><span>No sessions yet</span></div>
        )}
        {recent.map((s) => (
          <div key={s.id} className={`ws-sess${view === 'session' && s.id === currentId ? ' on' : ''}`}>
            <button type="button" onClick={() => onOpen(s.id)} title={s.title}>
              <span className={`ws-dot ${statusDot(s.status)}`} />
              <span className="ws-sess-title">{s.title}</span>
              <small>{s.status === 'waiting' || s.status === 'running' ? statusLabel(s.status) : when(s.createdAt)}</small>
            </button>
            <button type="button" className="ws-sess-del" onClick={() => onDelete(s.id)} aria-label={`Delete ${s.title}`} title="Delete session"><Trash2 size={12} /></button>
          </div>
        ))}
      </div>

      <div className="ws-side-foot">
        <button type="button" className="ws-av" onClick={() => onSettings('account')} title={email} aria-label={`Account: ${email}`}>{(email || '?')[0].toUpperCase()}</button>
        <span className="ws-side-email">{email}</span>
        <button type="button" className="ws-ib" onClick={() => onTheme(theme === 'dark' ? 'light' : 'dark')} aria-label="Switch theme" title="Switch theme">
          {theme === 'dark' ? <Sun size={14} /> : <Moon size={14} />}
        </button>
        <button type="button" className="ws-ib" onClick={() => onSettings('agent')} aria-label="Settings" title="Settings"><Settings size={14} /></button>
      </div>
    </nav>
  );
}
