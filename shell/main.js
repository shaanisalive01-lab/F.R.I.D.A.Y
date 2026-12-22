// A transparent strip at the top centre of the screen. Clicks pass through it
// except where the island itself is.
const { app, BrowserWindow, globalShortcut, ipcMain, screen, Tray, Menu, nativeImage } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const PORT = process.env.ULTRON_PORT || '8765';
const HOME = process.env.ULTRON_HOME || path.join(os.homedir(), '.ultron');
const URL_BASE = `http://127.0.0.1:${PORT}`;
const HOTKEY = 'CommandOrControl+Shift+Space';
const SIZE = { width: 520, height: 420 };
let win, tray, backend;

async function healthy() {
  try {
    const r = await fetch(`${URL_BASE}/health`, { signal: AbortSignal.timeout(1000) });
    const h = await r.json();
    return h.app === 'ultron' && h;
  } catch {
    return false;
  }
}

// A backend left over from before an update would quietly run the old code.
function isStale(h) {
  const dir = path.join(__dirname, '..', 'ultron');
  const newest = Math.max(...fs.readdirSync(dir).map((f) => fs.statSync(path.join(dir, f)).mtimeMs));
  return !h.started || h.started * 1000 < newest;
}

async function stopStale(h) {
  if (!h.pid) {
    console.error(`An old Ultron is still running on port ${PORT}. End its "python" task, then start again.`);
    return false;
  }
  console.log('Replacing an Ultron from before the last update.');
  try {
    process.kill(h.pid);
  } catch {}
  for (let i = 0; i < 20 && (await healthy()); i++) await new Promise((r) => setTimeout(r, 250));
  return true;
}

async function ensureBackend() {
  const running = await healthy();
  if (running && !isStale(running)) return true;
  if (running && !(await stopStale(running))) return false;
  backend = spawn('uv', ['run', '--no-sync', 'python', '-m', 'ultron'], {
    cwd: path.join(__dirname, '..'),
    stdio: 'inherit',
    windowsHide: true,
  });
  backend.on('error', (e) => console.error('Could not start the backend. Is uv installed?', e.message));
  for (let i = 0; i < 60; i++) {
    if (await healthy()) return true;
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

function createWindow() {
  const { x, y, width } = screen.getPrimaryDisplay().bounds;
  win = new BrowserWindow({
    ...SIZE,
    x: Math.round(x + (width - SIZE.width) / 2),
    y,
    frame: false,
    transparent: true,
    resizable: false,
    hasShadow: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    focusable: false,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), sandbox: true, contextIsolation: true, spellcheck: false },
  });
  win.setAlwaysOnTop(true, 'screen-saver');
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  win.setIgnoreMouseEvents(true, { forward: true });
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (e) => e.preventDefault());
  win.loadURL(`${URL_BASE}/island#${fs.readFileSync(path.join(HOME, 'token'), 'utf8').trim()}`);
}

ipcMain.on('hover', (_e, over) => win.setIgnoreMouseEvents(!over, { forward: true }));
ipcMain.on('typing', (_e, on) => {
  win.setFocusable(on); // only take the keyboard while you are typing to Ultron
  if (on) win.focus();
  else win.blur();
  win.setAlwaysOnTop(true, 'screen-saver');
});

if (!app.requestSingleInstanceLock()) app.quit();
else
  app.whenReady().then(async () => {
    if (!(await ensureBackend())) {
      console.error('The backend did not start.');
      return app.quit();
    }
    createWindow();
    const summon = () => win.webContents.send('summon');
    if (!globalShortcut.register(HOTKEY, summon)) console.error(`${HOTKEY} is taken by another app.`);
    tray = new Tray(nativeImage.createFromPath(path.join(__dirname, 'tray.png')));
    tray.setToolTip('Ultron');
    tray.setContextMenu(
      Menu.buildFromTemplate([
        { label: 'Type to Ultron', accelerator: HOTKEY, click: summon },
        { type: 'separator' },
        { label: 'Quit', click: () => app.quit() },
      ]),
    );
  });

app.on('window-all-closed', () => app.quit());
app.on('will-quit', () => {
  globalShortcut.unregisterAll();
  if (!backend) return;
  // uv starts Python as a child; on Windows killing uv alone would leave it running.
  if (process.platform === 'win32') spawn('taskkill', ['/pid', String(backend.pid), '/t', '/f'], { windowsHide: true });
  else backend.kill();
});
