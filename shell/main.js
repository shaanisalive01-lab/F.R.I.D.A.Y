// A transparent strip at the top centre of the screen. Clicks pass through it
// except where the island itself is.
const { app, BrowserWindow, globalShortcut, ipcMain, screen, Tray, Menu, nativeImage, dialog, shell } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const PORT = process.env.ULTRON_PORT || '8765';
const HOME = process.env.ULTRON_HOME || path.join(os.homedir(), '.ultron');
const URL_BASE = `http://127.0.0.1:${PORT}`;
const HOTKEY = 'CommandOrControl+Shift+Space';
const TALK = 'CommandOrControl+Shift+U'; // talk without the wake word
const SIZE = { width: 520, height: 420 };
let win, tray, backend, token;
let menuShown = '';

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
  win.loadURL(`${URL_BASE}/island#${token}`);
}

// -- tray menu --
const ACCENT = { en_US: 'American', en_GB: 'British' };

async function ask(path, changes) {
  try {
    const r = await fetch(`${URL_BASE}${path}`, {
      method: changes ? 'POST' : 'GET',
      headers: { 'X-Ultron-Token': token, 'Content-Type': 'application/json' },
      body: changes && JSON.stringify(changes),
      signal: AbortSignal.timeout(4000),
    });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

async function addFolder(have) {
  const r = await dialog.showOpenDialog({ title: 'Choose a folder Ultron may search', properties: ['openDirectory', 'multiSelections'] });
  if (!r.canceled) refreshMenu({ folders: [...new Set([...have, ...r.filePaths])] });
}

async function openAppsFile() {
  const r = await ask('/apps-file', {});
  if (r && (await shell.openPath(r.path))) shell.showItemInFolder(r.path);
}

function moreMenu(s, change) {
  return [
    {
      label: 'Language',
      submenu: Object.entries(s.languages).map(([k, name]) => ({ label: name, type: 'radio', checked: k === s.language, click: change({ language: k }) })),
    },
    {
      label: 'My files',
      submenu: [
        ...(s.folders.length ? [{ label: s.files_working ? 'Reading…' : `${s.files_known} files known`, enabled: false }] : []),
        ...s.folders.map((f) => ({ label: f.replaceAll('&', '&&'), submenu: [{ label: 'Stop searching this folder', click: change({ folders: s.folders.filter((x) => x !== f) }) }] })),
        { label: 'Add a folder…', click: () => addFolder(s.folders) },
      ],
    },
    {
      label: 'Connected apps',
      submenu: [
        ...Object.entries(s.apps).map(([name, state]) => ({ label: `${name}: ${state}`, enabled: state.includes('sign'), click: () => ask('/connect', { name }) })),
        ...(s.apps.notion ? [] : [{ label: 'Connect Notion', click: () => ask('/connect', { name: 'notion' }) }]),
        { label: 'Edit the list…', click: openAppsFile },
      ],
    },
    s.phone?.paired
      ? { label: 'Disconnect my phone', click: () => ask('/connect', { name: 'no phone' }) }
      : { label: 'Connect my phone', click: () => ask('/connect', { name: 'phone' }) },
    { label: 'Speak up when useful', type: 'checkbox', checked: s.nudges, click: change({ nudges: !s.nudges }) },
  ];
}

// Starting this script again needs Electron's path and the script's folder as its argument.
const LOGIN = { path: process.execPath, args: [__dirname] };

async function refreshMenu(changes) {
  const s = await ask('/settings', changes);
  const login = process.platform === 'win32' && app.getLoginItemSettings(LOGIN).openAtLogin;
  const now = JSON.stringify([s, login]);
  if (now === menuShown && !changes) return; // rebuilding would close a menu you have open
  menuShown = now;
  const muted = !!s && !s.listening;
  const change = (c) => () => refreshMenu(c);
  const template = [
    { label: `Voice: ${s ? s.status : 'not connected'}`, enabled: false },
    { type: 'separator' },
    { label: 'Talk to Ultron', accelerator: TALK, click: talk },
    { label: 'Type to Ultron', accelerator: HOTKEY, click: summon },
    { type: 'separator' },
    ...(s?.available
      ? [
          { label: 'Listen for "Ultron"', type: 'checkbox', checked: s.listening, click: change({ listening: !s.listening }) },
          {
            label: 'Microphone',
            submenu: [
              { label: `${process.platform === 'win32' ? 'Windows' : 'System'} default`, type: 'radio', checked: !s.mics.includes(s.mic), click: change({ mic: '' }) },
              ...s.mics.map((m) => ({ label: m, type: 'radio', checked: m === s.mic, click: change({ mic: m }) })),
            ],
          },
          {
            label: 'Voice',
            submenu: Object.entries(s.voices).map(([v, accent]) => ({
              label: `${v[0].toUpperCase()}${v.slice(1)} (${v === 'alba' ? 'Scottish, ' : ACCENT[accent] ? ACCENT[accent] + ', ' : ''}${s.male.includes(v) ? 'male' : 'female'})`,
              type: 'radio',
              checked: v === s.voice,
              click: change({ voice: v }),
            })),
          },
        ]
      : [{ label: s ? 'Voice is off' : 'Not connected', enabled: false }]),
    ...(s ? moreMenu(s, change) : []),
    ...(s?.screen_available
      ? [{ label: 'Let Ultron use my screen', type: 'checkbox', checked: s.screen, click: change({ screen: !s.screen }) }]
      : []),
    ...(s?.calls_available
      ? [{ label: 'Help with my calls', type: 'checkbox', checked: s.calls, click: change({ calls: !s.calls }) }]
      : []),
    ...(process.platform === 'win32'
      ? [{ label: 'Start with Windows', type: 'checkbox', checked: login, click: () => { app.setLoginItemSettings({ ...LOGIN, openAtLogin: !login }); refreshMenu(); } }]
      : []),
    { type: 'separator' },
    { label: 'Quit', click: () => app.quit() },
  ];
  tray.setContextMenu(Menu.buildFromTemplate(template));
  tray.setImage(path.join(__dirname, muted ? 'tray-muted.png' : 'tray.png'));
  tray.setToolTip(muted ? 'Ultron (microphone off)' : 'Ultron');
  return template;
}

const talk = () => win.webContents.send('talk');
const summon = () => win.webContents.send('summon');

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
    token = fs.readFileSync(path.join(HOME, 'token'), 'utf8').trim();
    createWindow();
    if (!globalShortcut.register(TALK, talk)) console.error(`${TALK} is taken by another app.`);
    if (!globalShortcut.register(HOTKEY, summon)) console.error(`${HOTKEY} is taken by another app.`);
    tray = new Tray(nativeImage.createFromPath(path.join(__dirname, 'tray.png')));
    await refreshMenu();
    setInterval(() => refreshMenu(), 4000); // notices voice getting ready, or a mute by voice
  });

app.on('window-all-closed', () => app.quit());
app.on('will-quit', () => {
  globalShortcut.unregisterAll();
  if (!backend) return;
  // uv starts Python as a child; on Windows killing uv alone would leave it running.
  if (process.platform === 'win32') spawn('taskkill', ['/pid', String(backend.pid), '/t', '/f'], { windowsHide: true });
  else backend.kill();
});
