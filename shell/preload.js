const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('shell', {
  hover: (over) => ipcRenderer.send('hover', over === true),
  typing: (on) => ipcRenderer.send('typing', on === true),
  onSummon: (fn) => ipcRenderer.on('summon', () => fn()),
});
