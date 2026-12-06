// AML Diagram: a general visual modeling view for .amlt files and for .aml files (through their
// text, see aml-view-ext.js, so that saving writes the .aml file).
// The webview (React Flow, media/diagram) shows the model that `amlbridge diagram` reads from
// the document and sends back operations; `amlbridge diagram --edit` turns each operation into
// new text, and only the changed range is replaced. The document stays the single source of
// truth: undo, save, dirty state, git diffs and the text editor keep working.
// SPDX-License-Identifier: MIT
'use strict';
const path = require('path');
const vscode = require('vscode');
const { fileOf } = require('./amlx-ext');
const layout = require('./amlt-layout');

const VIEW_TYPE = 'amlDiagram.editor';

// The smallest replacement that turns a into b: [start, end, text] on a.
function minimalEdit(a, b) {
  let s = 0;
  const n = Math.min(a.length, b.length);
  while (s < n && a.charCodeAt(s) === b.charCodeAt(s)) s++;
  let ea = a.length, eb = b.length;
  while (ea > s && eb > s && a.charCodeAt(ea - 1) === b.charCodeAt(eb - 1)) { ea--; eb--; }
  return [s, ea, b.slice(s, eb)];
}

class AmlDiagramProvider {
  constructor(context, api) { this.context = context; this.api = api; }

  async resolveCustomTextEditor(document, panel) {
    const { run, notFound } = this.api;
    const media = vscode.Uri.joinPath(this.context.extensionUri, 'media', 'diagram');
    panel.webview.options = { enableScripts: true, localResourceRoots: [media] };
    panel.webview.html = this.html(panel.webview, media);
    const { file, cwd } = fileOf(document.uri); // a part of an .amlx: its container

    let pending = null, seq = 0;
    const push = async () => {
      const mine = ++seq;
      const res = await run(['diagram', file, '--stdin'], cwd, document.getText());
      if (mine !== seq) return; // a newer read is on its way
      if (notFound(res)) return;
      if (res.code === 0) {
        try {
          sendLayout();
          const model = JSON.parse(res.stdout);
          // the text of an .aml file: name the .aml file, which is what gets saved
          if (this.api.views && this.api.views.isView(document.uri) && typeof model.file === 'string') model.file = model.file.replace(/\.amlt$/, '');
          panel.webview.postMessage({ type: 'model', model });
          return;
        } catch (e) { /* fall through */ }
      }
      panel.webview.postMessage({ type: 'model', error: (res.stderr || res.stdout || String(res.err)).trim() });
    };
    const sub = vscode.workspace.onDidChangeTextDocument((e) => {
      if (e.document.uri.toString() !== document.uri.toString() || !e.contentChanges.length) return;
      clearTimeout(pending);
      pending = setTimeout(push, 250);
    });
    panel.onDidDispose(() => sub.dispose());

    // Dragged positions are saved in the text, in the layout block at the end of the file
    // (amlt-layout.js), so they travel with the model.
    // In the text of an .aml file (aml-view-ext.js) the block is saved into the .aml file as
    // DiagramPosition attributes (amlbridge --positions).
    const isView = !!(this.api.views && this.api.views.isView(document.uri));
    const editable = path.extname(file).toLowerCase() === '.amlt';
    const sendLayout = () => panel.webview.postMessage({ type: 'layout', positions: editable ? layout.read(document.getText()) : null });

    panel.webview.onDidReceiveMessage(async (msg) => {
      if (msg.type === 'ready') {
        sendLayout();
        push();
      } else if (msg.type === 'layout') {
        if (!editable) return;
        const before = document.getText();
        const after = layout.write(before, msg.positions || {}, isView ? layout.VIEW_HEADER : layout.HEADER);
        if (after === before) return;
        const [s, e, text] = minimalEdit(before, after);
        const we = new vscode.WorkspaceEdit();
        we.replace(document.uri, new vscode.Range(document.positionAt(s), document.positionAt(e)), text);
        await vscode.workspace.applyEdit(we);
      } else if (msg.type === 'edit') {
        const before = document.getText();
        const res = await run(['diagram', file, '--stdin', '--edit', JSON.stringify(msg.op)], cwd, before);
        if (notFound(res)) return;
        let out = null;
        try { out = res.code === 0 ? JSON.parse(res.stdout) : null; } catch (e) { out = null; }
        if (!out) {
          panel.webview.postMessage({ type: 'editResult', error: (res.stderr || 'the edit failed').trim().replace(/^error: /, '') });
          return;
        }
        if (document.getText() !== before) {
          panel.webview.postMessage({ type: 'editResult', error: 'The file changed meanwhile; try again.' });
          return;
        }
        const [s, e, text] = minimalEdit(before, out.text);
        const we = new vscode.WorkspaceEdit();
        we.replace(document.uri, new vscode.Range(document.positionAt(s), document.positionAt(e)), text);
        const ok = await vscode.workspace.applyEdit(we);
        panel.webview.postMessage(ok ? { type: 'editResult', notes: out.notes } : { type: 'editResult', error: 'The edit could not be applied.' });
        clearTimeout(pending);
        push();
      } else if (msg.type === 'reveal') {
        const line = Math.max(0, (msg.line || 1) - 1);
        const pos = new vscode.Position(line, 0);
        await vscode.window.showTextDocument(document, { viewColumn: vscode.ViewColumn.Beside, selection: new vscode.Range(pos, pos) });
      } else if (msg.type === 'openText') {
        await vscode.window.showTextDocument(document, { viewColumn: vscode.ViewColumn.Beside });
      }
    });
  }

  html(webview, media) {
    const u = (f) => webview.asWebviewUri(vscode.Uri.joinPath(media, f));
    const nonce = [...Array(32)].map(() => Math.random().toString(36)[2]).join('');
    return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${webview.cspSource} data:; style-src ${webview.cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}';">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${u('diagram.css')}">
</head><body><div id="root"></div>
<script nonce="${nonce}" src="${u('diagram.js')}"></script>
</body></html>`;
  }
}

function register(context, api) {
  const provider = new AmlDiagramProvider(context, api);
  context.subscriptions.push(
    vscode.window.registerCustomEditorProvider(VIEW_TYPE, provider, { webviewOptions: { retainContextWhenHidden: true } }),
    vscode.commands.registerCommand('amlDiagram.open', async (uri) => {
      let target = uri || (vscode.window.activeTextEditor && vscode.window.activeTextEditor.document.uri);
      if (!target) return;
      // an .aml file (or the root document of an .amlx) opens through its text (aml-view-ext.js): diagram edits are saved into the .aml file
      if (api.views && target.scheme === 'amlx') target = api.views.containerOf(target) || target;
      if (api.views && api.views.isAml(target)) {
        const open = vscode.workspace.textDocuments.find((d) => d.uri.toString() === target.toString());
        if (open && open.isDirty) await open.save();
        target = api.views.viewUri(target);
      }
      vscode.commands.executeCommand('vscode.openWith', target, VIEW_TYPE);
    }),
  );
}

module.exports = { register, minimalEdit };
