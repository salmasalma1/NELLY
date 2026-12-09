import React from 'react';
import { Minus, Square, X } from 'lucide-react';

/* Minimise / maximise / close for the frameless window.
   They do nothing outside Electron (plain `npm run dev`). */
export default function WindowControls() {
  const api = window.electronAPI;
  return (
    <div className="ws-winctl">
      <button type="button" onClick={() => api?.minimizeWindow?.()} aria-label="Minimise" title="Minimise"><Minus size={15} /></button>
      <button type="button" onClick={() => api?.maximizeWindow?.()} aria-label="Maximise" title="Maximise"><Square size={12} /></button>
      <button type="button" className="close" onClick={() => api?.closeWindow?.()} aria-label="Close" title="Close"><X size={15} /></button>
    </div>
  );
}

/* The bar shown before the workspace (sign-in, setup): drag area,
   wordmark and window controls. */
export function WindowBar() {
  return (
    <header className="ws-top ws-top--plain">
      <span className="ws-top-word">NELLY</span>
      <WindowControls />
    </header>
  );
}
