// AMLT as a view on an .aml file: open a CAEX file, edit it as text or in the AML Diagram, save,
// and the .aml file is what gets written. No second file: the text lives in the editor only.
//
// The text of station.aml is the virtual document aml-text:/…/station.aml.amlt (the name says
// what it is: station.aml, as AMLT). A FileSystemProvider makes it a normal document for VS Code
// and Theia, so every AMLT feature (outline, completion, checks, calculations, F2 rename, the
// diagram) works on it as on an .amlt file. Reading it runs `amlbridge text --verify` on the
// .aml file; saving it runs `amlbridge xml -o station.aml`, which writes into the existing file in
// its own layout: what the user did not change stays byte for byte, only changed parts are new.
//
// Diagram positions: the text shows them as its layout block, the .aml file keeps them as
// DiagramPosition attributes (`--positions`, see src/amlbridge/amlt/positions.py).
//
// Safety rules:
// * if the text cannot hold everything in the .aml file (`--verify` reports a difference), the
//   view opens read only and says why: saving it would lose content;
// * a text with errors is not saved: the save fails with the first error and the .aml file is
//   left as it was;
// * an .aml file is one file, so the view cannot be split into part files.
// SPDX-License-Identifier: MIT
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const vscode = require('vscode');

const SCHEME = 'aml-text';
const SUFFIX = '.amlt';

// aml-text:/x/station.aml.amlt <-> file:/x/station.aml (and station.amlx.amlt <-> station.amlx)
function viewUri(amlUri) {
  return amlUri.with({ scheme: SCHEME, path: amlUri.path + SUFFIX });
}
function isView(uri) {
  return !!uri && uri.scheme === SCHEME;
}
function amlUri(uri) {
  if (!isView(uri)) return null;
  return uri.with({ scheme: 'file', path: uri.path.slice(0, -SUFFIX.length) });
}
// an .aml file, or an .amlx container (its root document is what the text shows and what saving writes)
const isAml = (uri) => !!uri && uri.scheme === 'file' && /\.amlx?$/i.test(uri.path);
const AMLX_SCHEME = 'amlx'; // a part inside a container (amlx-ext.js): amlx:/<container>.amlx/<part>
function containerOf(uri) {
  const i = uri.path.toLowerCase().indexOf('.amlx/');
  return i < 0 ? null : uri.with({ scheme: 'file', path: uri.path.slice(0, i + 5) });
}
const hash = (b) => crypto.createHash('sha1').update(b).digest('hex');

// The first error amlbridge printed, without the file name of the view (the user never sees it).
function firstError(stderr, viewPath) {
  const line = (stderr || '').split(/\r?\n/).find((l) => /error:/.test(l)) || (stderr || '').trim().split(/\r?\n/)[0] || 'unknown error';
  const base = path.basename(viewPath);
  return line.replace(viewPath, base).replace(/^.*?(\d+):(\d+): error: /, (m, l, c) => `line ${l}: `).replace(/^.*?: error: /, '');
}

class AmlTextProvider {
  constructor(api) {
    this.api = api; // { run, output }
    this.emitter = new vscode.EventEmitter();
    this.onDidChangeFile = this.emitter.event;
    this.state = new Map(); // view uri -> { amlHash, text, lossy: [..] }
  }

  key(uri) { return uri.toString(); }

  watch(uri) {
    const aml = amlUri(uri);
    const w = vscode.workspace.createFileSystemWatcher(new vscode.RelativePattern(vscode.Uri.file(path.dirname(aml.fsPath)), path.basename(aml.fsPath)));
    const fire = (type) => () => {
      // our own save does not count: the text in the editor is already what the file holds
      const st = this.state.get(this.key(uri));
      if (type === vscode.FileChangeType.Changed && st && fs.existsSync(aml.fsPath) && hash(fs.readFileSync(aml.fsPath)) === st.amlHash) return;
      this.state.delete(this.key(uri));
      this.emitter.fire([{ type, uri }]);
    };
    const subs = [w.onDidChange(fire(vscode.FileChangeType.Changed)), w.onDidCreate(fire(vscode.FileChangeType.Changed)), w.onDidDelete(fire(vscode.FileChangeType.Deleted))];
    return new vscode.Disposable(() => { subs.forEach((s) => s.dispose()); w.dispose(); });
  }

  stat(uri) {
    const aml = amlUri(uri);
    let s;
    try { s = fs.statSync(aml.fsPath); } catch (e) { throw vscode.FileSystemError.FileNotFound(uri); }
    const st = this.state.get(this.key(uri));
    const out = { type: vscode.FileType.File, ctime: s.ctimeMs, mtime: s.mtimeMs, size: st ? Buffer.byteLength(st.text) : s.size };
    if (st && st.lossy.length && vscode.FilePermission) out.permissions = vscode.FilePermission.Readonly;
    return out;
  }

  async readFile(uri) {
    const aml = amlUri(uri);
    let bytes;
    try { bytes = fs.readFileSync(aml.fsPath); } catch (e) { throw vscode.FileSystemError.FileNotFound(uri); }
    const h = hash(bytes);
    const st = this.state.get(this.key(uri));
    if (st && st.amlHash === h) return Buffer.from(st.text, 'utf8');
    const res = await this.api.run(['text', aml.fsPath, '--verify', '--positions'], path.dirname(aml.fsPath));
    if (res.err && res.err.code === 'ENOENT') throw vscode.FileSystemError.Unavailable('amlbridge was not found, so the .aml file cannot be shown as text.');
    if (res.code !== 0 && res.code !== 3) throw vscode.FileSystemError.Unavailable(`${path.basename(aml.fsPath)} cannot be shown as text: ${firstError(res.stderr, aml.fsPath)}`);
    const lossy = res.code === 3 ? res.stderr.split(/\r?\n/).filter((l) => /not kept in the text/.test(l)).map((l) => l.replace(/^.*not kept in the text: /, '')) : [];
    this.state.set(this.key(uri), { amlHash: h, text: res.stdout, lossy });
    if (lossy.length) {
      if (this.api.output) {
        this.api.output.appendLine(`${aml.fsPath}: the text cannot hold everything in this file, so it opens read only:`);
        lossy.forEach((l) => this.api.output.appendLine(`  ${l}`));
      }
      vscode.window.showWarningMessage(`${path.basename(aml.fsPath)} opens read only as text: the text cannot hold all of it (${lossy[0]}${lossy.length > 1 ? ', …' : ''}). Edit it as XML instead.`, 'Open as XML')
        .then((c) => c && vscode.window.showTextDocument(aml));
    }
    return Buffer.from(res.stdout, 'utf8');
  }

  async writeFile(uri, content) {
    const aml = amlUri(uri);
    const st = this.state.get(this.key(uri));
    if (st && st.lossy.length) throw vscode.FileSystemError.NoPermissions(`${path.basename(aml.fsPath)} cannot be saved from the text: the text cannot hold all of it (${st.lossy[0]}).`);
    const text = Buffer.from(content).toString('utf8');
    if (/^\s*part\s+of\s+"/m.test(text) || /^[^/\n"]*\bfrom\s+"[^"]+\.amlt"/m.test(text)) {
      throw vscode.FileSystemError.NoPermissions('An .aml file is one file: its text cannot include part files. Convert it to an .amlt file to split it.');
    }
    // someone else changed the .aml file since it was read: do not overwrite their change
    if (st && fs.existsSync(aml.fsPath) && hash(fs.readFileSync(aml.fsPath)) !== st.amlHash) {
      throw vscode.FileSystemError.Unavailable(`${path.basename(aml.fsPath)} changed on disk since it was opened as text. Close the text without saving and open it again.`);
    }
    const res = await this.api.run(['xml', uri.fsPath, '--stdin', '--no-pin', '--positions', '-o', aml.fsPath], path.dirname(aml.fsPath), text);
    if (res.err && res.err.code === 'ENOENT') throw vscode.FileSystemError.Unavailable('amlbridge was not found; the .aml file was not changed.');
    if (res.code !== 0) {
      throw vscode.FileSystemError.Unavailable(`The text has errors, so ${path.basename(aml.fsPath)} was not changed. ${firstError(res.stderr, uri.fsPath)}`);
    }
    if (res.stderr && this.api.output) this.api.output.append(res.stderr);
    this.state.set(this.key(uri), { amlHash: hash(fs.readFileSync(aml.fsPath)), text, lossy: [] });
  }

  readDirectory() { return []; }
  createDirectory() { throw vscode.FileSystemError.NoPermissions('not supported'); }
  delete() { throw vscode.FileSystemError.NoPermissions('Delete the .aml file itself.'); }
  rename() { throw vscode.FileSystemError.NoPermissions('Rename the .aml file itself.'); }
}

function register(context, api) {
  const provider = new AmlTextProvider(api);
  const cfg = api.cfg;

  // the .aml file of the active editor (XML text, a view, or a diagram tab of either)
  function activeAml() {
    const ed = vscode.window.activeTextEditor;
    if (ed && isAml(ed.document.uri)) return ed.document.uri;
    if (ed && isView(ed.document.uri)) return amlUri(ed.document.uri);
    if (ed && ed.document.uri.scheme === AMLX_SCHEME) return containerOf(ed.document.uri);
    return null;
  }

  async function openAsText(uri, opts = {}) {
    uri = uri && uri.fsPath ? uri : activeAml();
    if (uri && uri.scheme === AMLX_SCHEME) uri = containerOf(uri);
    if (!uri || !(isAml(uri) || isView(uri))) return vscode.window.showWarningMessage('Open an .aml or .amlx file first.');
    if (isView(uri)) return vscode.window.showTextDocument(uri);
    // the text is read from the file: unsaved XML edits go first
    const open = vscode.workspace.textDocuments.find((d) => d.uri.toString() === uri.toString());
    if (open && open.isDirty) await open.save();
    return vscode.window.showTextDocument(viewUri(uri), { viewColumn: opts.viewColumn || vscode.ViewColumn.Beside, preview: false });
  }

  async function openXml(uri) {
    uri = uri && uri.fsPath ? uri : null;
    const aml = uri ? (isView(uri) ? amlUri(uri) : uri) : activeAml();
    if (!aml) return;
    return vscode.window.showTextDocument(aml, { viewColumn: vscode.ViewColumn.Beside });
  }

  // "amlbridge.openAmlAs": text opens .aml files as AMLT text right away (the XML stays one click away)
  const shownAsXml = new Set(); // .aml files the user asked to see as XML
  async function redirect(ed) {
    if (!ed || !isAml(ed.document.uri) || cfg().get('openAmlAs') !== 'text') return;
    const k = ed.document.uri.toString();
    if (shownAsXml.has(k) || ed.document.isDirty) return;
    shownAsXml.add(k); // once per file and session: closing the text and opening the XML again shows XML
    const col = ed.viewColumn;
    await vscode.commands.executeCommand('workbench.action.closeActiveEditor');
    await vscode.window.showTextDocument(viewUri(ed.document.uri), { viewColumn: col, preview: false });
  }

  context.subscriptions.push(
    vscode.workspace.registerFileSystemProvider(SCHEME, provider, { isCaseSensitive: process.platform === 'linux' }),
    vscode.commands.registerCommand('amlbridge.toText', openAsText),
    vscode.commands.registerCommand('amlbridge.openXml', async (uri) => {
      const aml = uri && uri.fsPath ? (isView(uri) ? amlUri(uri) : uri) : activeAml();
      if (aml) shownAsXml.add(aml.toString());
      return openXml(aml);
    }),
    vscode.window.onDidChangeActiveTextEditor(redirect),
  );
  return { provider, viewUri, amlUri, isView, isAml, containerOf, openAsText };
}

module.exports = { register, viewUri, amlUri, isView, isAml, firstError, AmlTextProvider, SCHEME };
