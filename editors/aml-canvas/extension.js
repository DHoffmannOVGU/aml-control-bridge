// AML Canvas: a custom text editor for .aml files. The webview renders diagrams and sends
// back minimal text edits; the document stays the single source of truth, so undo, save,
// dirty state, git diffs and the text editor all keep working.
// SPDX-License-Identifier: MIT
'use strict';
const vscode = require('vscode');

const VIEW_TYPE = 'amlCanvas.editor';

class AmlCanvasProvider {
  constructor(context) { this.context = context; }

  async resolveCustomTextEditor(document, panel) {
    const media = vscode.Uri.joinPath(this.context.extensionUri, 'media');
    panel.webview.options = { enableScripts: true, localResourceRoots: [media] };
    panel.webview.html = this.html(panel.webview, media);

    let pending = null;
    const push = (summary) => panel.webview.postMessage({ type: 'text', text: document.getText(), summary });
    const sub = vscode.workspace.onDidChangeTextDocument((e) => {
      if (e.document.uri.toString() !== document.uri.toString() || !e.contentChanges.length) return;
      clearTimeout(pending);
      const summary = this.lastSummary;
      this.lastSummary = undefined;
      pending = setTimeout(() => push(summary), summary ? 0 : 150);
    });
    panel.onDidDispose(() => sub.dispose());

    panel.webview.onDidReceiveMessage(async (msg) => {
      if (msg.type === 'ready') push();
      else if (msg.type === 'edit') {
        const we = new vscode.WorkspaceEdit();
        for (const e of msg.edits) {
          we.replace(document.uri, new vscode.Range(document.positionAt(e.start), document.positionAt(e.end)), e.text);
        }
        this.lastSummary = msg.summary;
        const ok = await vscode.workspace.applyEdit(we);
        if (!ok) vscode.window.showWarningMessage('AML Canvas could not apply the edit; the file changed meanwhile.');
      } else if (msg.type === 'reveal') {
        const pos = document.positionAt(msg.offset);
        await vscode.window.showTextDocument(document, { viewColumn: vscode.ViewColumn.Beside, selection: new vscode.Range(pos, pos), preserveFocus: false });
      }
    });
  }

  html(webview, media) {
    const u = (f) => webview.asWebviewUri(vscode.Uri.joinPath(media, f));
    const nonce = [...Array(32)].map(() => Math.random().toString(36)[2]).join('');
    return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}';">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${u('view.css')}">
<style>html,body{margin:0;padding:0;height:100%;overflow:hidden}#canvas{height:100vh}</style>
</head><body><div id="canvas"></div>
<script nonce="${nonce}" src="${u('model.js')}"></script>
<script nonce="${nonce}" src="${u('view.js')}"></script>
<script nonce="${nonce}" src="${u('main.js')}"></script>
</body></html>`;
  }
}

function activate(context) {
  const provider = new AmlCanvasProvider(context);
  context.subscriptions.push(
    vscode.window.registerCustomEditorProvider(VIEW_TYPE, provider, { webviewOptions: { retainContextWhenHidden: true } }),
    vscode.commands.registerCommand('amlCanvas.open', (uri) => {
      const target = uri || (vscode.window.activeTextEditor && vscode.window.activeTextEditor.document.uri);
      if (target) vscode.commands.executeCommand('vscode.openWith', target, VIEW_TYPE);
    }),
    vscode.commands.registerCommand('amlCanvas.openText', (uri) => {
      const tab = vscode.window.tabGroups.activeTabGroup.activeTab;
      const target = uri || (tab && tab.input && tab.input.uri);
      if (target) vscode.commands.executeCommand('vscode.openWith', target, 'default', vscode.ViewColumn.Beside);
    }),
  );
}

module.exports = { activate, deactivate() {} };
