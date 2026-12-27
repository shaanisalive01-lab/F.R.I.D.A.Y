const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('shell', {
  hover: (over) => ipcRenderer.send('hover', over === true),
  shape: (areas) => ipcRenderer.send('shape', areas), // where the island is, for systems that can't tell hovering otherwise
  typing: (on) => ipcRenderer.send('typing', on === true),
  onTalk: (fn) => ipcRenderer.on('talk', () => fn()),
  onSummon: (fn) => ipcRenderer.on('summon', () => fn()),
});
