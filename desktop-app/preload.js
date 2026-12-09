/* ═══════════════════════════════════════════════════════════
   NELLY desktop app: preload (secure context bridge)
   The only main-process features the interface can reach.
   ═══════════════════════════════════════════════════════════ */

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronAPI', {
  // Window controls
  minimizeWindow: () => ipcRenderer.invoke('minimize-window'),
  maximizeWindow: () => ipcRenderer.invoke('maximize-window'),
  closeWindow: () => ipcRenderer.invoke('close-window'),

  // Widget mode
  enterWidgetMode: () => ipcRenderer.invoke('enter-widget-mode'),
  exitWidgetMode: () => ipcRenderer.invoke('exit-widget-mode'),

  // Website: 'signin' | 'signup' | 'account' | 'download' | 'docs'
  openWebsite: (page) => ipcRenderer.invoke('open-website', page),

  // Sign-in hand-back from the website (nelly://auth/callback)
  onAuthCallback: (callback) => {
    const listener = (_event, auth) => callback(auth);
    ipcRenderer.on('auth-callback', listener);
    return () => ipcRenderer.removeListener('auth-callback', listener);
  },
  submitAuthLink: (link) => ipcRenderer.invoke('submit-auth-link', link),

  platform: process.platform,
});
