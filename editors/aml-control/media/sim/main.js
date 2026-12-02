// Webview bridge for the simulation view. SPDX-License-Identifier: MIT
(function () {
  'use strict';
  const vscode = acquireVsCodeApi();
  let frameCb = () => {}, logCb = () => {};
  let view = null;
  window.addEventListener('message', (e) => {
    const m = e.data || {};
    if (m.type === 'init') {
      view = AmlSimView.mount(document.getElementById('sim'), {
        plant: m.plant,
        plan: m.plan,
        source: 'live',
        host: {
          onFrame: (cb) => (frameCb = cb),
          onLog: (cb) => (logCb = cb),
          send: (cmd) => vscode.postMessage({ type: 'cmd', cmd }),
          live: (on) => vscode.postMessage({ type: 'live', on }),
        },
      });
    } else if (m.type === 'frame') frameCb(m.frame);
    else if (m.type === 'log') logCb(m.message);
  });
  vscode.postMessage({ type: 'ready' });
})();
