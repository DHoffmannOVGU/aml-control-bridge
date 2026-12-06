// AutomationML containers (.amlx) in the editor.
// - Opening an .amlx shows what is inside (root document, libraries, attachments) instead of
//   VS Code's "binary file" notice, with buttons to open the parts.
// - The parts open through the `amlx:` file system: amlx:/<container path>/<part>. Saving such
//   a document writes that one part back into the container; every other part keeps its stored
//   bytes (see amlx-zip.js). So the root document of a container can be edited as XML, in the
//   AML Diagram and with "Open as text (AMLT)", like any .aml file.
// SPDX-License-Identifier: MIT
'use strict';
const fs = require('fs');
const path = require('path');
const vscode = require('vscode');
const zip = require('./amlx-zip');

const SCHEME = 'amlx';
const VIEW_TYPE = 'amlx.container';

// amlx URI <-> { container (fs path), part }
function split(uri) {
  const p = uri.path;
  const i = p.toLowerCase().indexOf('.amlx/');
  if (i < 0) return { container: vscode.Uri.file(p).fsPath, part: '' };
  return { container: vscode.Uri.file(p.slice(0, i + 5)).fsPath, part: p.slice(i + 6) };
}

function partUri(container, part) {
  return vscode.Uri.from({ scheme: SCHEME, path: `${vscode.Uri.file(container).path}/${part}` });
}

// For commands that run amlbridge on a document: the file to name, and a folder that exists.
// A part of a container is named by its container (amlbridge reads the root document of an
// .amlx, and the other CAEX parts in it count as libraries).
function fileOf(uri) {
  if (uri.scheme === SCHEME) {
    const { container } = split(uri);
    return { file: container, cwd: path.dirname(container) };
  }
  return { file: uri.fsPath, cwd: path.dirname(uri.fsPath) };
}

class AmlxFileSystem {
  constructor() {
    this._emitter = new vscode.EventEmitter();
    this.onDidChangeFile = this._emitter.event;
  }

  _zip(container) {
    try {
      return fs.readFileSync(container);
    } catch (e) {
      throw vscode.FileSystemError.FileNotFound(container);
    }
  }

  stat(uri) {
    const { container, part } = split(uri);
    const st = fs.statSync(container, { throwIfNoEntry: false });
    if (!st) throw vscode.FileSystemError.FileNotFound(uri);
    if (!part) return { type: vscode.FileType.Directory, ctime: st.ctimeMs, mtime: st.mtimeMs, size: 0 };
    const es = zip.entries(this._zip(container));
    const e = es.find((x) => x.name === part);
    if (e) return { type: vscode.FileType.File, ctime: st.ctimeMs, mtime: st.mtimeMs, size: e.size };
    if (es.some((x) => x.name.startsWith(part + '/'))) return { type: vscode.FileType.Directory, ctime: st.ctimeMs, mtime: st.mtimeMs, size: 0 };
    throw vscode.FileSystemError.FileNotFound(uri);
  }

  readDirectory(uri) {
    const { container, part } = split(uri);
    const prefix = part ? part.replace(/\/$/, '') + '/' : '';
    const seen = new Map();
    for (const e of zip.entries(this._zip(container))) {
      if (!e.name.startsWith(prefix) || e.name === prefix) continue;
      const rest = e.name.slice(prefix.length).split('/');
      seen.set(rest[0], rest.length > 1 ? vscode.FileType.Directory : vscode.FileType.File);
    }
    return [...seen];
  }

  readFile(uri) {
    const { container, part } = split(uri);
    try {
      return zip.read(this._zip(container), part);
    } catch (e) {
      throw vscode.FileSystemError.FileNotFound(uri);
    }
  }

  writeFile(uri, content) {
    const { container, part } = split(uri);
    const before = this._zip(container);
    const after = zip.replace(before, part, Buffer.from(content));
    const tmp = `${container}.${process.pid}.tmp`;
    fs.writeFileSync(tmp, after);
    fs.renameSync(tmp, container); // one step: the container is never half written
    this._emitter.fire([{ type: vscode.FileChangeType.Changed, uri }]);
  }

  watch() {
    return new vscode.Disposable(() => {});
  }

  createDirectory(uri) { throw vscode.FileSystemError.NoPermissions(uri); }
  delete(uri) { throw vscode.FileSystemError.NoPermissions(uri); }
  rename(uri) { throw vscode.FileSystemError.NoPermissions(uri); }
}

function human(n) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

class ContainerView {
  async openCustomDocument(uri) {
    return { uri, dispose() {} };
  }

  async resolveCustomEditor(document, panel) {
    const container = document.uri.fsPath;
    const render = () => {
      let info;
      try {
        info = zip.describe(fs.readFileSync(container));
      } catch (e) {
        panel.webview.html = this.html(`<p class="err">${esc(path.basename(container))} cannot be opened: ${esc(e.message)}</p>`);
        return;
      }
      const rows = info.parts
        .filter((p) => !p.name.endsWith('.rels') && p.name !== '[Content_Types].xml')
        .map((p) => `<tr><td><a href="#" data-part="${esc(p.name)}">${esc(p.name)}</a></td><td>${esc(p.kind || 'part')}</td><td class="n">${human(p.size)}</td></tr>`)
        .join('');
      const root = info.root
        ? `<p>Root document: <b>${esc(info.root)}</b></p>
           <p class="buttons"><button data-cmd="xml">Edit the root document (CAEX XML)</button>
           <button data-cmd="diagram">Open in AML Diagram</button>
           <button data-cmd="text">Open as text (AMLT)</button></p>`
        : '<p class="err">This container names no root document (no RootDocument relationship), and it holds more than one .aml file.</p>';
      panel.webview.html = this.html(`<h2>${esc(path.basename(container))}</h2>
        <p class="muted">AutomationML container. Saving a part writes only that part back; everything else in the container stays as it is.</p>
        ${root}<table><thead><tr><th>Part</th><th>Kind</th><th class="n">Size</th></tr></thead><tbody>${rows}</tbody></table>`);
      this.root = info.root;
    };
    panel.webview.options = { enableScripts: true };
    render();
    const watcher = vscode.workspace.createFileSystemWatcher(new vscode.RelativePattern(vscode.Uri.file(path.dirname(container)), path.basename(container)));
    watcher.onDidChange(render);
    panel.onDidDispose(() => watcher.dispose());
    panel.webview.onDidReceiveMessage(async (msg) => {
      const root = this.root && partUri(container, this.root);
      if (msg.part) return vscode.commands.executeCommand('vscode.open', partUri(container, msg.part));
      if (!root) return;
      if (msg.cmd === 'xml') return vscode.window.showTextDocument(root);
      // through the text of the container (aml-view-ext.js), so that diagram edits can be saved
      if (msg.cmd === 'diagram') return vscode.commands.executeCommand('amlDiagram.open', document.uri);
      if (msg.cmd === 'text') return vscode.commands.executeCommand('amlbridge.toText', document.uri);
    });
  }

  html(body) {
    const nonce = [...Array(32)].map(() => Math.random().toString(36)[2]).join('');
    return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}';">
<style>
body{font-family:var(--vscode-font-family);color:var(--vscode-foreground);padding:12px 20px;max-width:900px}
.muted{color:var(--vscode-descriptionForeground)} .err{color:var(--vscode-errorForeground)}
table{border-collapse:collapse;width:100%;margin-top:12px} th,td{text-align:left;padding:4px 10px;border-bottom:1px solid var(--vscode-widget-border,#8883)}
td.n,th.n{text-align:right} a{color:var(--vscode-textLink-foreground);text-decoration:none} a:hover{text-decoration:underline}
button{background:var(--vscode-button-background);color:var(--vscode-button-foreground);border:0;padding:6px 12px;margin-right:6px;cursor:pointer}
button:hover{background:var(--vscode-button-hoverBackground)}
</style></head><body>${body}
<script nonce="${nonce}">
const vscode = acquireVsCodeApi();
document.addEventListener('click', (e) => {
  const t = e.target.closest('[data-part],[data-cmd]');
  if (!t) return;
  e.preventDefault();
  vscode.postMessage(t.dataset.part ? { part: t.dataset.part } : { cmd: t.dataset.cmd });
});
</script></body></html>`;
  }
}

function register(context) {
  context.subscriptions.push(
    vscode.workspace.registerFileSystemProvider(SCHEME, new AmlxFileSystem(), { isCaseSensitive: true }),
    vscode.window.registerCustomEditorProvider(VIEW_TYPE, new ContainerView(), { supportsMultipleEditorsPerDocument: true }),
  );
}

module.exports = { register, fileOf, split, partUri, SCHEME };
