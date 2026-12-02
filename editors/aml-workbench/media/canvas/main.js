// Webview bridge between the AML Canvas view and the VS Code / Theia extension host.
// SPDX-License-Identifier: MIT
(function () {
  'use strict';
  const vscode = acquireVsCodeApi();
  const canvas = AmlCanvas.mount(document.getElementById('canvas'), {
    getState: () => vscode.getState(),
    setState: (s) => vscode.setState(s),
    edit: (edits, summary) => vscode.postMessage({ type: 'edit', edits, summary }),
    reveal: (offset) => vscode.postMessage({ type: 'reveal', offset }),
  });
  window.addEventListener('message', (e) => {
    const msg = e.data;
    if (msg && msg.type === 'text') canvas.setText(msg.text, msg.summary);
  });
  vscode.postMessage({ type: 'ready' });
})();
