'use strict';
// AML PPR: the product / process / resource pack for AML Workbench. It adds the PPR check
// and the Behaviour view, which simulates the flow a model describes. The view reads the
// flow net from `amlbridge flow net` (Python side: pip install packs/ppr), so the model
// stays the only source; it re-reads the net whenever the file is saved.
// SPDX-License-Identifier: MIT
const vscode = require('vscode');
const path = require('path');

const CORE_ID = 'amlbridge.aml-workbench';

async function coreApi() {
  const ext = vscode.extensions.getExtension(CORE_ID);
  if (!ext) throw new Error('AML PPR needs the AML Workbench extension.');
  const api = ext.isActive ? ext.exports : await ext.activate();
  if (!api || api.apiVersion !== 1) throw new Error('AML PPR needs AML Workbench with pack API version 1.');
  return api;
}

// Where an element is written in the model text: AMLT `Keyword Name` or XML `Name="..."`.
function findElement(text, item) {
  const name = item.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const pats = [new RegExp(`^\\s*[A-Za-z_][\\w]*\\s+(?:"${name}"|${name})\\b`, 'm'), new RegExp(`Name="${name}"`)];
  for (const re of pats) {
    const m = re.exec(text);
    if (m) return m.index + m[0].length - item.name.length;
  }
  return -1;
}

class BehaviourView {
  constructor(context, core) {
    this.context = context;
    this.core = core;
    this.panels = new Map(); // file -> panel
  }

  async open(uri) {
    uri = await this.core.targetAml(uri);
    if (!uri) return;
    const key = uri.fsPath;
    if (this.panels.has(key)) { this.panels.get(key).reveal(); return; }
    const media = vscode.Uri.joinPath(this.context.extensionUri, 'media', 'flow');
    const panel = vscode.window.createWebviewPanel('amlPpr.behaviour', `Behaviour: ${path.basename(key)}`, vscode.ViewColumn.Beside,
      { enableScripts: true, localResourceRoots: [media], retainContextWhenHidden: true });
    panel.iconPath = vscode.Uri.joinPath(this.context.extensionUri, 'media', 'icon.png');
    panel.webview.html = this.html(panel.webview, media);
    this.panels.set(key, panel);
    const refresh = () => this.send(panel, uri);
    const sub = vscode.workspace.onDidSaveTextDocument((d) => { if (d.uri.fsPath === key) refresh(); });
    panel.onDidDispose(() => { sub.dispose(); this.panels.delete(key); });
    panel.webview.onDidReceiveMessage(async (msg) => {
      if (msg.type === 'ready') refresh();
      else if (msg.type === 'reveal') {
        const doc = await vscode.workspace.openTextDocument(uri);
        const at = findElement(doc.getText(), msg.item);
        if (at < 0) return;
        const pos = doc.positionAt(at);
        vscode.window.showTextDocument(doc, { viewColumn: vscode.ViewColumn.One, selection: new vscode.Range(pos, doc.positionAt(at + msg.item.name.length)), preserveFocus: true });
      }
    });
  }

  async send(panel, uri) {
    const res = await this.core.run(['flow', 'net', uri.fsPath], path.dirname(uri.fsPath));
    if (this.core.notFound(res)) return;
    if (res.code !== 0) {
      panel.webview.postMessage({ type: 'error', text: (res.stderr || res.stdout).trim() || `amlbridge flow net failed (exit ${res.code})` });
      return;
    }
    try {
      panel.webview.postMessage({ type: 'net', net: JSON.parse(res.stdout) });
    } catch (e) {
      panel.webview.postMessage({ type: 'error', text: `could not read the flow net: ${e.message}` });
    }
  }

  html(webview, media) {
    const u = (f) => webview.asWebviewUri(vscode.Uri.joinPath(media, f));
    const nonce = [...Array(32)].map(() => Math.random().toString(36)[2]).join('');
    return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${webview.cspSource} data:; style-src ${webview.cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}';">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${u('view.css')}">
<style>html,body{margin:0;padding:0;min-height:100%}#err{padding:16px;white-space:pre-wrap;font-family:var(--vscode-editor-font-family)}</style>
</head><body><div id="err" hidden></div><div id="view"></div>
<script nonce="${nonce}" src="${u('engine.js')}"></script>
<script nonce="${nonce}" src="${u('view.js')}"></script>
<script nonce="${nonce}">
(function () {
  const vscode = acquireVsCodeApi();
  let view = null;
  const err = document.getElementById('err');
  window.addEventListener('message', (e) => {
    const m = e.data;
    if (m.type === 'error') { err.hidden = false; err.textContent = m.text; return; }
    if (m.type !== 'net') return;
    err.hidden = true;
    if (view) view.update(m.net);
    else view = PPRFlowView.mount(document.getElementById('view'), { net: m.net, badge: 'Live: simulated from the saved model',
      onReveal: (item) => vscode.postMessage({ type: 'reveal', item: { id: item.id, name: item.name } }) });
  });
  vscode.postMessage({ type: 'ready' });
})();
</script></body></html>`;
  }
}

async function activate(context) {
  const core = await coreApi();
  // PPR findings (missing durations, unconnected products, ...) next to the core's checks.
  context.subscriptions.push(core.registerValidator({ name: 'ppr', source: 'amlbridge ppr', args: (file) => ['flow', 'check', file] }));
  const view = new BehaviourView(context, core);
  context.subscriptions.push(vscode.commands.registerCommand('amlPpr.behaviour', (uri) => view.open(uri)));
  context.subscriptions.push(vscode.commands.registerCommand('amlPpr.simulate', async (uri) => {
    uri = await core.targetAml(uri);
    if (!uri) return;
    const res = await core.run(['flow', 'run', uri.fsPath], path.dirname(uri.fsPath));
    if (core.notFound(res)) return;
    core.output.appendLine(`$ amlbridge flow run ${uri.fsPath}`);
    core.output.append(res.stdout + res.stderr);
    core.output.show(true);
  }));
}

function deactivate() {}

module.exports = { activate, deactivate, findElement };
