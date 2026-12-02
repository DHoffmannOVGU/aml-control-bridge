// End-to-end check of the extension host glue without an editor: loads extension.js against a
// small fake of the vscode API, renders the real webview HTML in Chromium (Playwright), and runs
// diagram edits through webview -> extension -> WorkspaceEdit -> document -> webview.
// Usage: node test/host.test.js   (needs the playwright package)
'use strict';
const fs = require('fs'), path = require('path'), Module = require('module'), assert = require('assert');
const { chromium } = require('playwright');
const root = path.join(__dirname, '..');
let text = fs.readFileSync(path.join(__dirname, 'station.aml'), 'utf8');

// ---- fake vscode
const listeners = { change: [] };
let panel;
const doc = {
  uri: { toString: () => 'file:///station.aml' },
  getText: () => text,
  positionAt: (off) => ({ _off: off }),
};
const vscode = {
  Uri: { joinPath: (u, ...p) => ({ fsPath: path.join(u.fsPath, ...p) }) },
  Range: class { constructor(a, b) { this.start = a; this.end = b; } },
  WorkspaceEdit: class { constructor() { this.list = []; } replace(uri, range, t) { this.list.push({ start: range.start._off, end: range.end._off, text: t }); } },
  ViewColumn: { Beside: -2 },
  workspace: {
    onDidChangeTextDocument: (fn) => { listeners.change.push(fn); return { dispose() {} }; },
    applyEdit: async (we) => {
      const sorted = [...we.list].sort((a, b) => b.start - a.start);
      for (const e of sorted) text = text.slice(0, e.start) + e.text + text.slice(e.end);
      for (const fn of listeners.change) fn({ document: doc, contentChanges: we.list });
      return true;
    },
  },
  window: {
    registerCustomEditorProvider: (id, provider) => { vscode._provider = provider; return { dispose() {} }; },
    showTextDocument: async (d, opts) => { vscode._revealed = opts.selection.start._off; },
    showWarningMessage: (m) => { throw new Error(m); },
  },
  commands: { registerCommand: () => ({ dispose() {} }), executeCommand: () => {} },
};
const origLoad = Module._load;
Module._load = function (req, ...rest) { return req === 'vscode' ? vscode : origLoad.call(this, req, ...rest); };
const ext = require(path.join(root, 'extension.js'));
ext.activate({ extensionUri: { fsPath: root }, subscriptions: [] });

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 850 } });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.exposeFunction('__toHost', (msg) => panel._recv(msg));
  panel = {
    webview: {
      options: {}, cspSource: 'file:',
      asWebviewUri: (u) => 'file://' + u.fsPath,
      postMessage: (msg) => page.evaluate((m) => window.postMessage(m, '*'), msg),
      onDidReceiveMessage: (fn) => { panel._recv = fn; },
    },
    onDidDispose: () => {},
  };
  await vscode._provider.resolveCustomTextEditor(doc, panel);
  assert.ok(/Content-Security-Policy/.test(panel.webview.html), 'webview HTML sets a CSP');
  // The fake API shim runs inline, so this local harness drops the CSP.
  const html = panel.webview.html
    .replace(/<meta http-equiv="Content-Security-Policy"[^>]*>/, '')
    .replace('<head>', '<head><script>window.acquireVsCodeApi=()=>({postMessage:(m)=>window.__toHost(m),getState:()=>null,setState:()=>{}});</script>');
  const file = path.join(__dirname, 'out', 'webview.html');
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, html);
  await page.goto('file://' + file);
  await page.waitForSelector('.ac-block');
  const before = text.length;
  await page.selectOption('.ac-actions select', 'SortingStationComponents/Pusher');
  await page.waitForFunction(() => document.querySelectorAll('.ac-block').length === 6);
  assert.ok(text.length > before && (text.match(/RefBaseSystemUnitPath="SortingStationComponents\/Pusher"/g) || []).length === 2, 'document received the new instance');
  await page.click('.ac-inspector .ac-link >> text=Show in text');
  await page.waitForTimeout(100);
  assert.ok(vscode._revealed > 0, 'reveal reached the host');
  // An external text edit (as if typed in the text editor) re-renders the canvas
  const at = text.indexOf('Name="Lights"') + 6;
  await vscode.workspace.applyEdit(Object.assign(new vscode.WorkspaceEdit(), { list: [{ start: at, end: at + 6, text: 'Beacon' }] }));
  await page.waitForFunction(() => [...document.querySelectorAll('.ac-block-name')].some((t) => t.textContent === 'Beacon'), null, { timeout: 3000 });
  assert.deepStrictEqual(errors, []);
  console.log('host round trip ok: add component, reveal in text, external edit re-renders');
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
