// Entry of the AML Diagram webview: connects the React app to its host.
// In VS Code / Theia the host is the extension (acquireVsCodeApi); the preview page in
// tools/diagram-preview provides the same small interface over HTTP.
// SPDX-License-Identifier: MIT
import React from 'react';
import { createRoot } from 'react-dom/client';
import '@xyflow/react/dist/style.css';
import './diagram.css';
import { App } from './app.jsx';

function vscodeHost() {
  const vscode = acquireVsCodeApi();
  const listeners = new Set();
  window.addEventListener('message', (e) => listeners.forEach((f) => f(e.data)));
  return {
    getState: () => vscode.getState(),
    setState: (s) => { vscode.setState(s); },
    edit: (op) => vscode.postMessage({ type: 'edit', op }),
    reveal: (line) => vscode.postMessage({ type: 'reveal', line }),
    openText: () => vscode.postMessage({ type: 'openText' }),
    saveLayout: (positions) => vscode.postMessage({ type: 'layout', positions }),
    listen: (f) => { listeners.add(f); return () => listeners.delete(f); },
    ready: () => vscode.postMessage({ type: 'ready' }),
  };
}

const host = window.AmlDiagramHost || vscodeHost();
createRoot(document.getElementById('root')).render(<App host={host} />);
setTimeout(() => host.ready(), 0);
