/* ═══════════════════════════════════════════════════════════
   NELLY desktop app: Electron main process

   - Frameless window, window controls, widget mode
   - Sign-in through the website: the app opens the sign-in page
     in the browser, and the website hands the session back with
     a nelly://auth/callback?... link that this process receives.
   ═══════════════════════════════════════════════════════════ */

import { app, BrowserWindow, ipcMain, screen, shell } from 'electron';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const PROTOCOL = 'nelly';
const isDev = !app.isPackaged;
const DEV_URL = process.env.NELLY_DEV_URL || 'http://localhost:5173';

/* Where the website lives. In development it is the website's own
   dev server (website/, `npm run dev`). Set NELLY_WEBSITE_URL once
   the site is deployed. */
/* The app icon: the seal from the identity design (build/icon.png, copied
   to public/ so Vite ships it in dist/). Windows shows it on the window and
   in the taskbar; build/icon.ico is the one an installer would use. */
const ICON = path.join(__dirname, isDev ? 'public' : 'dist', 'icon.png');

const WEBSITE_URL = (process.env.NELLY_WEBSITE_URL || 'http://localhost:5174').replace(/\/$/, '');

/* The only website pages the app may open. */
const WEBSITE_PAGES = {
  signin: '/#/signin?from=app',
  signup: '/#/signup?from=app',
  account: '/#/account',
  download: '/#/download',
  docs: '/#/docs',
};

let mainWindow = null;
let isWidgetMode = false;
let normalBounds = null;
let pendingAuth = null; // a callback that arrived before the window could take it

// ── One running copy ──
// On Windows a nelly:// link starts a second copy of the app with the
// link in its arguments; that copy hands it over here and quits.
if (!app.requestSingleInstanceLock()) {
  app.quit();
}

// ── Register nelly:// ──
// In development Electron runs as `electron .`, so the path to this
// folder has to be passed along for Windows to start the right app.
if (isDev && process.defaultApp) {
  app.setAsDefaultProtocolClient(PROTOCOL, process.execPath, [path.resolve(process.argv[1] || '.')]);
} else {
  app.setAsDefaultProtocolClient(PROTOCOL);
}

/* Read a nelly://auth/callback link. Returns null for anything else.
   PLACEHOLDER: the website's auth is a placeholder too, and passes the
   session token and email in the link. The real version should pass a
   short-lived one-time code that the app exchanges with the backend. */
function parseAuthLink(raw) {
  if (typeof raw !== 'string' || !raw.startsWith(`${PROTOCOL}://`)) return null;
  let url;
  try { url = new URL(raw); } catch { return null; }
  if (url.hostname !== 'auth' || url.pathname !== '/callback') return null;
  const token = url.searchParams.get('token') || '';
  const email = url.searchParams.get('email') || '';
  if (!/^[\w.-]{8,200}$/.test(token)) return null;
  if (email && !/^[^\s@]{1,64}@[^\s@]{1,255}$/.test(email)) return null;
  return { token, email };
}

function deliverAuth(link) {
  const auth = parseAuthLink(link);
  if (!auth) return;
  if (mainWindow && !mainWindow.webContents.isLoading()) {
    mainWindow.webContents.send('auth-callback', auth);
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  } else {
    pendingAuth = auth;
  }
}

const findLink = (argv) => argv.find((a) => typeof a === 'string' && a.startsWith(`${PROTOCOL}://`));

app.on('second-instance', (_event, argv) => {
  const link = findLink(argv);
  if (link) deliverAuth(link);
  else if (mainWindow) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  }
});

// macOS hands links over this way
app.on('open-url', (event, link) => {
  event.preventDefault();
  deliverAuth(link);
});

function createMainWindow() {
  const { width, height } = screen.getPrimaryDisplay().workAreaSize;

  mainWindow = new BrowserWindow({
    width: Math.min(1400, width),
    height: Math.min(900, height),
    minWidth: 800,
    minHeight: 600,
    frame: false,
    titleBarStyle: 'hidden',
    backgroundColor: '#100d0f',
    icon: ICON,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
    show: false,
  });

  if (isDev) {
    mainWindow.loadURL(DEV_URL).catch(() => {
      // Vite may still be starting
      setTimeout(() => mainWindow?.loadURL(DEV_URL), 2000);
    });
  } else {
    mainWindow.loadFile(path.join(__dirname, 'dist', 'index.html'));
  }

  // The app never navigates away or opens windows of its own:
  // links go to the user's browser instead.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  mainWindow.webContents.on('will-navigate', (event, url) => {
    const own = isDev ? url.startsWith(DEV_URL) : url.startsWith('file://');
    if (!own) event.preventDefault();
  });

  mainWindow.once('ready-to-show', () => {
    mainWindow.show();
    if (isDev && process.env.NELLY_DEVTOOLS === '1') {
      mainWindow.webContents.openDevTools({ mode: 'detach' });
    }
  });

  mainWindow.webContents.on('did-finish-load', () => {
    if (pendingAuth) {
      mainWindow.webContents.send('auth-callback', pendingAuth);
      pendingAuth = null;
    }
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

// ── IPC Handlers ──

ipcMain.handle('minimize-window', () => {
  mainWindow?.minimize();
});

ipcMain.handle('maximize-window', () => {
  if (mainWindow?.isMaximized()) {
    mainWindow.unmaximize();
  } else {
    mainWindow?.maximize();
  }
});

ipcMain.handle('close-window', () => {
  mainWindow?.close();
});

ipcMain.handle('open-website', (_event, page) => {
  const route = WEBSITE_PAGES[page];
  if (!route) return false;
  shell.openExternal(`${WEBSITE_URL}${route}`);
  return true;
});

/* Fallback when the browser could not open the app: the user pastes
   the nelly:// link from the account page. Same checks as a real link. */
ipcMain.handle('submit-auth-link', (_event, link) => parseAuthLink(String(link || '').trim()));

ipcMain.handle('enter-widget-mode', () => {
  if (!mainWindow || isWidgetMode) return;

  isWidgetMode = true;
  normalBounds = mainWindow.getBounds();

  const { width: screenWidth } = screen.getPrimaryDisplay().workAreaSize;
  const widgetWidth = 420;
  const widgetHeight = 64;

  mainWindow.setMinimumSize(widgetWidth, widgetHeight);
  mainWindow.setBounds({
    x: Math.round((screenWidth - widgetWidth) / 2),
    y: 40,
    width: widgetWidth,
    height: widgetHeight,
  });
  mainWindow.setAlwaysOnTop(true, 'floating');
  mainWindow.setResizable(false);
});

ipcMain.handle('exit-widget-mode', () => {
  if (!mainWindow || !isWidgetMode) return;

  isWidgetMode = false;
  mainWindow.setAlwaysOnTop(false);
  mainWindow.setResizable(true);
  mainWindow.setMinimumSize(800, 600);

  if (normalBounds) {
    mainWindow.setBounds(normalBounds);
  }
});

// ── App Lifecycle ──

app.whenReady().then(() => {
  // groups the taskbar button under NELLY with its own icon on Windows
  if (process.platform === 'win32') app.setAppUserModelId('com.nelly.desktop');
  createMainWindow();
  // Started by a nelly:// link while the app was closed (Windows)
  const link = findLink(process.argv);
  if (link) deliverAuth(link);
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    createMainWindow();
  }
});
