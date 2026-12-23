const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('shell', {
  hover: (over) => ipcRenderer.send('hover', over === true),
  typing: (on) => ipcRenderer.send('typing', on === true),
  onTalk: (fn) => ipcRenderer.on('talk', () => fn()),
  onSummon: (fn) => ipcRenderer.on('summon', () => fn()),
});
