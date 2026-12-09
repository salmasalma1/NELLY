import React from 'react';
import PixelMark from '../components/PixelMark';
import { AGENT } from '../agent';

export const APP_VERSION = '1.0.0';

export default function StatusBar({ dryRun, policy, onSettings }) {
  return (
    <footer className="ws-statusbar">
      <span className="ws-sb-brand"><PixelMark size={11} /> NELLY</span>
      <button type="button" onClick={() => onSettings('agent')} title="Agent settings">
        <span className={`ws-dot ${AGENT.connected ? 'ok' : 'stop'}`} />{AGENT.connected ? 'Agent connected' : 'Agent not connected'}
      </button>
      <button type="button" onClick={() => onSettings('agent')} title="Agent settings">{dryRun ? 'Dry run' : 'Real input'}</button>
      <button type="button" onClick={() => onSettings('agent')} title="Agent settings">Approvals: {policy === 'strict' ? 'Strict' : 'Standard'}</button>
      <span className="ws-sb-ver">v{APP_VERSION}</span>
    </footer>
  );
}
