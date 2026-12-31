// A transparent strip at the top centre of the screen. Clicks pass through it
// except where the island itself is.
const { app, BrowserWindow, globalShortcut, ipcMain, screen, Tray, Menu, nativeImage, dialog, shell, session, systemPreferences } = require('electron');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const PORT = process.env.ULTRON_PORT || '8765';
const HOME = process.env.ULTRON_HOME || path.join(os.homedir(), '.ultron');
const URL_BASE = `http://127.0.0.1:${PORT}`;
const HOTKEY = 'CommandOrControl+Shift+Space';
const TALK = 'CommandOrControl+Shift+U'; // talk without the wake word
const SIZE = { width: 520, height: 420 };
const DIR = __dirname;
const AT_LOGIN = '--at-login'; // Windows started it, so it should stay out of the way
const START_LOG = path.join(HOME, 'start.log'); // what the backend said while starting
// The installed app has its own folder, and with it its own "only run once" lock. Sharing one with a copy
// started from the code made the installed app quit without a word while that copy was running.
const MAC = process.platform === 'darwin', WINDOWS = process.platform === 'win32', LINUX = process.platform === 'linux';
const RELEASES = 'https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/latest';
// A Wayland desktop doesn't let an app choose its place or stay on top. Its X11 side does.
if (LINUX) app.commandLine.appendSwitch('ozone-platform', 'x11');
if (app.isPackaged) app.setPath('userData', path.join(app.getPath('appData'), 'Ultron App'));
let win, tray, backend, token, homeWin, splash;
let update = ''; // the version that is downloaded and waiting for a restart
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
  if (app.isPackaged) return h.version !== app.getVersion();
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
  if (app.isPackaged) stopOldShell(h.pid);
  try {
    process.kill(h.pid);
  } catch {}
  for (let i = 0; i < 20 && (await healthy()); i++) await new Promise((r) => setTimeout(r, 250));
  return true;
}

// The older copy's own window must go too, or there would be two islands. It is the Electron that started that backend.
function stopOldShell(pid) {
  if (process.platform !== 'win32') return;
  const find = `$p=${Number(pid)}; for($i=0; $p -and $i -lt 6; $i++) { $q=Get-CimInstance Win32_Process -Filter "ProcessId=$p"; if(!$q){break}; if($q.Name -in 'electron.exe','Ultron.exe'){$q.ProcessId; break}; $p=$q.ParentProcessId }`;
  const found = Number(String(spawnSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', find], { windowsHide: true, timeout: 15000 }).stdout || '').trim());
  if (found && found !== process.pid) spawnSync('taskkill', ['/pid', String(found), '/t', '/f'], { windowsHide: true });
}

function lastWords() {
  try {
    return fs.readFileSync(START_LOG, 'utf8').trim().split('\n').slice(-6).join('\n').slice(-700);
  } catch {
    return '';
  }
}

async function ensureBackend() {
  const running = await healthy();
  if (running && !app.isPackaged && running.version) {
    console.error('The installed Ultron is running. Quit it from the tray first.');
    return false;
  }
  if (running && !isStale(running)) return true;
  if (running && !(await stopStale(running))) return false;
  // The installed app carries its own Python; -I keeps any other Python on the computer out of it.
  const own = path.join(process.resourcesPath, 'backend', 'python');
  let log = 'ignore', gone = false;
  if (app.isPackaged) {
    fs.mkdirSync(HOME, { recursive: true });
    log = fs.openSync(START_LOG, 'w');
  }
  backend = app.isPackaged
    ? spawn(path.join(own, process.platform === 'win32' ? 'python.exe' : 'bin/python3'), ['-I', '-X', 'utf8', '-m', 'ultron'], {
        cwd: own, stdio: ['ignore', log, log], windowsHide: true, env: { ...process.env, ULTRON_VERSION: app.getVersion() },
      })
    : spawn('uv', ['run', '--no-sync', 'python', '-m', 'ultron'], { cwd: path.join(__dirname, '..'), stdio: 'inherit', windowsHide: true });
  backend.on('error', (e) => {
    gone = true;
    console.error('Could not start the backend. Is uv installed?', e.message);
    if (app.isPackaged) fs.appendFileSync(START_LOG, `Could not start the backend: ${e.message}\n`);
  });
  backend.on('exit', () => { gone = true; });
  for (let i = 0; i < 120; i++) { // the very first start is slow while Windows checks the new files
    if (await healthy()) return true;
    if (gone) return false;
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

const NOWHERE = [{ x: 0, y: 0, width: 1, height: 1 }]; // an empty list would mean the whole window
function createWindow() {
  const main = screen.getPrimaryDisplay();
  const { x, y, width } = MAC ? main.workArea : main.bounds; // on a Mac just under the menu bar and the notch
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
    webPreferences: { preload: path.join(__dirname, 'preload.js'), sandbox: true, contextIsolation: true, spellcheck: false, autoplayPolicy: 'no-user-gesture-required' },
  });
  win.setAlwaysOnTop(true, 'screen-saver');
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  if (LINUX) win.setShape(NOWHERE);
  else win.setIgnoreMouseEvents(true, { forward: true });
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (e) => e.preventDefault());
  win.loadURL(`${URL_BASE}/island#${token}`);
}

// -- modes, memory and AI key --
function openHome(tab) {
  const url = `${URL_BASE}/home#${token}/${tab}`;
  if (homeWin) homeWin.destroy();
  homeWin = new BrowserWindow({
    width: 720, height: 720, minWidth: 380, title: 'My Ultron', backgroundColor: '#141110', autoHideMenuBar: true, icon: path.join(DIR, 'icon.png'),
    webPreferences: { sandbox: true, contextIsolation: true },
  });
  homeWin.webContents.setWindowOpenHandler(({ url: link }) => {
    if (link.startsWith('https://')) shell.openExternal(link); // where to get a key
    return { action: 'deny' };
  });
  homeWin.webContents.on('will-navigate', (e) => e.preventDefault());
  homeWin.on('closed', () => { homeWin = null; });
  homeWin.loadURL(url);
}

// -- the command centre: and the vision board: one full screen, Esc closes it (the pages do that) --
const big = {}; // these windows, by the name of their page
function openBig(page, title) {
  if (big[page]) return big[page].focus();
  const w = big[page] = new BrowserWindow({
    fullscreen: true, title, backgroundColor: '#0b0a0a', autoHideMenuBar: true, icon: path.join(DIR, 'icon.png'),
    webPreferences: { sandbox: true, contextIsolation: true },
  });
  w.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  w.webContents.on('will-navigate', (e) => e.preventDefault());
  w.on('closed', () => { big[page] = null; });
  w.loadURL(`${URL_BASE}/${page}#${token}`);
}
const openCentre = () => openBig('centre', 'Command centre');
const openBoard = () => openBig('board', 'Vision board');
ipcMain.on('centre', (_e, open) => (open ? openCentre() : big.centre?.close()));
ipcMain.on('board', (_e, open) => (open ? openBoard() : big.board?.close()));

// -- updates: fetched quietly, put in place when you quit or restart --
let updating = ''; // what the tray says about it
function watchUpdates() {
  if (!app.isPackaged) return;
  if (!WINDOWS && !process.env.APPIMAGE) { // a Mac only updates apps signed with a paid certificate, so there you do it yourself
    lookForUpdates = () => shell.openExternal(RELEASES);
    updating = 'click for the newest';
    return;
  }
  const { autoUpdater } = require('electron-updater');
  autoUpdater.autoInstallOnAppQuit = false; // it did that unseen, and opening Ultron again meanwhile left half an installation
  const show = (text) => { if (text !== updating) { updating = text; menuShown = ''; refreshMenu(); } };
  let timer;
  const look = () => {
    clearTimeout(timer);
    timer = setTimeout(look, 3600 * 1000);
    if (!update) autoUpdater.checkForUpdates().catch(() => {}); // 'error' below hears about it
  };
  autoUpdater.on('checking-for-update', () => show('looking for updates…'));
  autoUpdater.on('update-not-available', () => show('up to date'));
  autoUpdater.on('update-available', (u) => show(`downloading ${u.version}…`));
  autoUpdater.on('download-progress', (p) => show(`downloading the update, ${Math.floor(p.percent / 25) * 25}%`));
  autoUpdater.on('error', (e) => {
    console.error('Update check failed:', e.message);
    show('could not update, trying again soon');
    clearTimeout(timer);
    timer = setTimeout(look, 10 * 60 * 1000); // a new release has no files for its first minutes
  });
  autoUpdater.on('update-downloaded', (u) => { update = u.version; show(`${u.version} is ready`); });
  lookForUpdates = look;
  look();
}
let lookForUpdates = () => {};
function installUpdate() {
  stopBackend(); // its files are about to be replaced
  require('electron-updater').autoUpdater.quitAndInstall(false, true); // not silent: you see it working, and it opens Ultron when it's done
}

// -- tray menu --
const ACCENT = { en_US: 'American', en_GB: 'British', natural: 'natural', en_US_human: 'American', en_GB_human: 'British' };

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

function openSettingsFile() {
  const file = path.join(HOME, '.env');
  if (!fs.existsSync(file)) fs.writeFileSync(file, '# One setting per line. The README lists them all.\n', { mode: 0o600 });
  if (process.platform === 'win32') spawn('notepad.exe', [file], { detached: true, stdio: 'ignore' }).unref();
  else shell.openPath(file);
}

function moreMenu(s, change) {
  return [
    {
      label: 'Modes',
      submenu: [
        ...s.modes.map((m) => ({ label: (m[0].toUpperCase() + m.slice(1)).replaceAll('&', '&&'), click: () => ask('/home-data', { do: 'run mode', name: m }) })),
        ...(s.modes.length ? [{ type: 'separator' }] : []),
        { label: 'Add or change modes…', click: () => openHome('modes') },
      ],
    },
    { label: 'Schedule…', click: () => openHome('schedule') },
    { label: 'How the island looks…', click: () => openHome('looks') },
    { label: 'What Ultron knows about me…', click: () => openHome('memory') },
    { label: 'AI key…', click: () => openHome('ai') },
    { label: 'Connect my calendar…', click: () => openHome('calendar') },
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
      : { label: 'Connect my phone', submenu: ['Telegram', 'Discord'].map((name) => ({ label: name, click: () => ask('/connect', { name: `phone ${name.toLowerCase()}` }) })) },
    { label: 'Show music on the island', type: 'checkbox', checked: s.playing, click: change({ playing: !s.playing }) },
    ...(s.whatsapp_available ? [{ label: 'Press send in WhatsApp after my click', type: 'checkbox', checked: s.whatsapp, click: change({ whatsapp: !s.whatsapp }) }] : []),
    { label: 'Speak up when useful', type: 'checkbox', checked: s.nudges, click: change({ nudges: !s.nudges }) },
    ...(s.screen_available ? [{ label: 'Let Ultron have its own ideas (reads the window in front)', type: 'checkbox', checked: s.ideas, click: change({ ideas: !s.ideas }) }] : []),
  ];
}

// Starting this script again needs Electron's path and the script's folder as its argument.
const LOGIN = { path: process.execPath, args: [...(app.isPackaged ? [] : [__dirname]), AT_LOGIN] };

const AUTOSTART = path.join(process.env.XDG_CONFIG_HOME || path.join(os.homedir(), '.config'), 'autostart', 'ultron.desktop');
const startsAtLogin = () => (LINUX ? fs.existsSync(AUTOSTART) : app.getLoginItemSettings(WINDOWS ? LOGIN : {}).openAtLogin);
function startAtLogin(on) {
  if (!LINUX) return app.setLoginItemSettings(WINDOWS ? { ...LOGIN, openAtLogin: on } : { openAtLogin: on });
  if (!on) return fs.rmSync(AUTOSTART, { force: true });
  fs.mkdirSync(path.dirname(AUTOSTART), { recursive: true });
  fs.writeFileSync(AUTOSTART, `[Desktop Entry]\nType=Application\nName=Ultron\nExec="${process.env.APPIMAGE || process.execPath}" ${AT_LOGIN}\n`);
}

// The first time only, so turning it off or deleting the icon later sticks.
function settleIn() {
  const chosen = path.join(process.resourcesPath, 'start-with-windows'); // what you ticked in the installer
  if (app.isPackaged && WINDOWS && fs.existsSync(chosen)) {
    try {
      startAtLogin(fs.readFileSync(chosen, 'utf8').trim() === '1');
      fs.rmSync(chosen, { force: true }); // so that changing it in the tray later sticks
    } catch (e) { console.error('Could not set whether Ultron starts with Windows:', e.message); }
  }
  const mark = path.join(app.getPath('userData'), app.isPackaged ? 'settled-app' : 'settled-code');
  if (!(WINDOWS || app.isPackaged) || fs.existsSync(mark)) return;
  try {
    if (!(app.isPackaged && WINDOWS)) startAtLogin(true); // on Windows only when you ticked it
    if (app.isPackaged && WINDOWS) app.setLoginItemSettings({ openAtLogin: false, name: 'electron.app.ultron-shell' }); // the copy from the code, under its first name
    const made = app.isPackaged || // the installer makes its own icon
      shell.writeShortcutLink(path.join(app.getPath('desktop'), 'Ultron.lnk'), {
        target: process.execPath, args: `"${__dirname}"`, cwd: __dirname, icon: path.join(DIR, 'icon.ico'), iconIndex: 0, description: 'Ultron',
      });
    if (!made) throw new Error('Windows refused the shortcut');
    fs.writeFileSync(mark, '');
  } catch (e) {
    console.error('Could not set up the desktop icon:', e.message);
  }
}

async function refreshMenu(changes) {
  const s = await ask('/settings', changes);
  const login = startsAtLogin();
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
    { label: 'Command centre', enabled: !!s, click: openCentre },
    { label: 'Vision board', enabled: !!s, click: openBoard },
    { type: 'separator' },
    ...(s?.available
      ? [
          { label: 'Teach Ultron my voice…', click: change({ learn_voice: true }) },
          { label: 'Asleep (say "Ultron, wake up")', type: 'checkbox', checked: s.asleep, click: change({ asleep: !s.asleep }) },
          ...(s.language === 'en' && !s.light ? [{ label: 'Fast voice (simpler, answers sooner)', type: 'checkbox', checked: s.quick, click: change({ quick: !s.quick }) }] : []),
          { label: 'Plain commands without its name (your voice only)', type: 'checkbox', checked: s.alone, click: change({ alone: !s.alone }) },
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
              label: `${v[0].toUpperCase()}${v.slice(1)} (${ACCENT[accent] ? ACCENT[accent] + ', ' : ''}${s.male.includes(v) ? 'male' : 'female'})`,
              type: 'radio',
              checked: v === s.voice,
              click: change({ voice: v }),
            })),
          },
        ]
      : [{ label: s ? 'Voice is off' : 'Not connected', enabled: false }]),
    ...(s ? moreMenu(s, change) : []),
    ...(s?.available && s.dictate_available
      ? [{ label: 'Hold a key to dictate', submenu: Object.entries({ 'right ctrl': MAC ? 'Right Option' : 'Right Ctrl', f8: 'F8', f9: 'F9', off: 'Off' }).map(([k, label]) => ({ label, type: 'radio', checked: k === s.dictate, click: change({ dictate: k }) })) }]
      : []),
    ...(s?.screen_available
      ? [{ label: 'Let Ultron use my screen', type: 'checkbox', checked: s.screen, click: change({ screen: !s.screen }) },
          { label: 'Full access: always sees the window in front, longer tasks, fewer questions', type: 'checkbox', checked: s.free && s.see, enabled: s.screen, click: change({ free: !(s.free && s.see), see: !(s.free && s.see) }) }]
      : []),
    ...(s?.calls_available
      ? [{ label: 'Help with my calls', type: 'checkbox', checked: s.calls, click: change({ calls: !s.calls }) }]
      : []),
    ...(WINDOWS || app.isPackaged
      ? [{ label: WINDOWS ? 'Start with Windows' : 'Start when I log in', type: 'checkbox', checked: login, click: () => { startAtLogin(!login); refreshMenu(); } }]
      : []),
    { type: 'separator' },
    ...(s ? [{ label: 'Light mode (for slower laptops, simpler voice)', type: 'checkbox', checked: s.light, click: change({ light: !s.light }) }] : []),
    { label: 'Check Ultron', click: () => openHome('check') },
    { label: 'Save a problem report', click: () => openHome('report') },
    { label: 'Open the settings file', click: openSettingsFile },
    ...(update ? [{ label: `Restart to update to ${update}`, click: installUpdate }] : []),
    ...(app.isPackaged ? [{ label: `Version ${app.getVersion()}${updating ? `: ${updating}` : ''}`, enabled: !update, click: () => lookForUpdates() }] : []),
    { label: 'Quit', click: () => app.quit() },
  ];
  tray.setContextMenu(Menu.buildFromTemplate(template));
  tray.setImage(trayIcon(muted ? 'tray-muted.png' : 'tray.png'));
  tray.setToolTip(muted ? 'Ultron (microphone off)' : 'Ultron');
  return template;
}

function trayIcon(file) {
  const image = nativeImage.createFromPath(path.join(__dirname, file));
  return MAC ? image.resize({ width: 18, height: 18 }) : image; // a menu bar doesn't shrink it
}

const talk = () => win.webContents.send('talk');
const summon = () => win.webContents.send('summon');

ipcMain.on('hover', (_e, over) => LINUX || win.setIgnoreMouseEvents(!over, { forward: true }));
// Linux can't pass on the mouse while clicks go through, so there the window is cut to the size of the island.
ipcMain.on('shape', (_e, areas) => {
  if (!LINUX || !Array.isArray(areas)) return;
  const cut = areas.filter((a) => Array.isArray(a) && a.length === 4 && a.every(Number.isFinite)).map(([x, y, w, h]) => ({
    x: Math.max(0, Math.floor(x) - 14), y: 0, width: Math.ceil(w) + 28, height: Math.ceil(y + h) + 24 }));
  win.setShape(cut.length ? cut : NOWHERE);
});
// Ultron's own pointer: a small window that glides to what it presses, while your mouse stays where it is.
const DOT = 44;
let dot, dotAt, dotMove, dotHide;
const DOT_PAGE = 'data:text/html,' + encodeURIComponent(`<title>Ultron</title><style>body{margin:0;background:transparent;overflow:hidden}
i{position:absolute;left:14px;top:14px;width:16px;height:16px;border-radius:50%;background:radial-gradient(circle at 35% 35%,#ffb199,#ff4b33 60%,#c22a15);box-shadow:0 0 12px 3px #ff4b3399}
b{position:absolute;left:8px;top:8px;width:24px;height:24px;border:2px solid #ff4b33;border-radius:50%;opacity:0}.hit b{animation:hit .45s ease-out}@keyframes hit{from{opacity:1;scale:.5}to{opacity:0;scale:1.4}}</style><b></b><i></i>`);
ipcMain.on('point', (_e, x, y) => {
  clearTimeout(dotHide);
  if (!Number.isFinite(x) || !Number.isFinite(y)) {
    dotHide = setTimeout(() => dot && !dot.isDestroyed() && dot.hide(), 700);
    return;
  }
  if (LINUX) return; // without a compositor a see-through window is a black square there
  if (!dot || dot.isDestroyed()) {
    dot = new BrowserWindow({ width: DOT, height: DOT, frame: false, transparent: true, resizable: false, hasShadow: false, skipTaskbar: true, focusable: false, alwaysOnTop: true, show: false, title: 'Ultron', webPreferences: { sandbox: true } });
    dot.setIgnoreMouseEvents(true);
    dot.setAlwaysOnTop(true, 'screen-saver');
    dot.loadURL(DOT_PAGE);
    dotAt = null;
  }
  const to = WINDOWS ? screen.screenToDipPoint({ x: Math.round(x), y: Math.round(y) }) : { x, y };
  const from = dotAt || screen.getCursorScreenPoint(), began = Date.now();
  if (!dot.isVisible()) dot.showInactive();
  clearInterval(dotMove);
  dotMove = setInterval(() => {
    if (dot.isDestroyed()) return clearInterval(dotMove);
    const t = Math.min(1, (Date.now() - began) / 140), f = 1 - (1 - t) ** 3;
    dotAt = { x: from.x + (to.x - from.x) * f, y: from.y + (to.y - from.y) * f };
    dot.setBounds({ x: Math.round(dotAt.x - DOT / 2), y: Math.round(dotAt.y - DOT / 2), width: DOT, height: DOT });
    if (t === 1) {
      clearInterval(dotMove);
      dot.webContents.executeJavaScript("document.body.className='';void document.body.offsetWidth;document.body.className='hit'").catch(() => {});
    }
  }, 12);
});
ipcMain.on('typing', (_e, on) => {
  win.setFocusable(on); // only take the keyboard while you are typing to Ultron
  if (on) win.focus();
  else win.blur();
  win.setAlwaysOnTop(true, 'screen-saver');
});

if (!app.requestSingleInstanceLock()) app.quit();
else
  app.whenReady().then(async () => {
    const byHand = !process.argv.includes(AT_LOGIN) && !(MAC && app.getLoginItemSettings().wasOpenedAtLogin);
    if (MAC && systemPreferences.getMediaAccessStatus('microphone') === 'not-determined') systemPreferences.askForMediaAccess('microphone'); // so the question comes from Ultron
    if (byHand && app.isPackaged) {
      splash = new BrowserWindow({ width: 340, height: 220, frame: false, resizable: false, center: true, title: 'Ultron', backgroundColor: '#141110', icon: path.join(DIR, 'icon.png') });
      splash.loadFile('starting.html');
    }
    if (app.isPackaged && process.platform === 'win32' && !fs.existsSync(path.join(process.resourcesPath, 'backend', 'python', 'Lib', 'site-packages', 'ultron', '__main__.py'))) {
      const again = dialog.showMessageBoxSync({ type: 'warning', title: 'Ultron', message: 'Ultron is not completely installed',
        detail: 'An update may still be running: wait two minutes and open Ultron again. If you see this a second time, download the installer and open it. Your settings and memory stay.', buttons: ['Close', 'Download the installer'] });
      if (again === 1) await shell.openExternal('https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/latest/download/Ultron-Setup.exe');
      return app.quit();
    }
    if (!(await ensureBackend())) {
      console.error('The backend did not start.');
      if (app.isPackaged) dialog.showErrorBox('Ultron could not start', `${lastWords() || 'It did not answer within a minute. A virus scanner may still be checking it.'}\n\nOpen Ultron again. If it still fails, send a picture of this window.`);
      return app.quit();
    }
    token = fs.readFileSync(path.join(HOME, 'token'), 'utf8').trim();
    await session.defaultSession.clearCache(); // it may still hold the pages of the version before
    createWindow();
    if (splash) splash.destroy();
    if (!globalShortcut.register(TALK, talk)) console.error(`${TALK} is taken by another app.`);
    if (!globalShortcut.register(HOTKEY, summon)) console.error(`${HOTKEY} is taken by another app.`);
    tray = new Tray(trayIcon('tray.png'));
    await refreshMenu();
    settleIn();
    watchUpdates();
    if (app.isPackaged && !fs.existsSync(path.join(HOME, '.env'))) openHome('ai'); // a new computer: it needs a key first
    else if (byHand && app.isPackaged) openHome('modes'); // you opened it, so show that it runs
    setInterval(() => refreshMenu(), 4000); // notices voice getting ready, or a mute by voice
  });

function stopBackend() {
  if (!backend) return;
  // uv starts Python as a child; on Windows killing uv alone would leave it running.
  if (process.platform === 'win32') spawnSync('taskkill', ['/pid', String(backend.pid), '/t', '/f'], { windowsHide: true });
  else backend.kill();
  backend = null;
}

// Closing the My Ultron window must not end the app: the island's own window stays.
app.on('window-all-closed', () => token && app.quit());
app.on('second-instance', () => token && openHome('modes')); // opening it again shows the window
app.on('will-quit', () => {
  globalShortcut.unregisterAll();
  stopBackend();
});
