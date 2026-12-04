// Starter examples: "AML: Open an example..." copies an example folder that ships with the
// editor into the user's examples folder (default ~/AML Examples) and opens it, so a first-time
// user has a model to look at right away and can change it freely.
//
// Each extension lists its examples in its package.json under "amlWorkbench.examples"
// ({ id, title, description, source, open, view? }), so domain packs bring their own.
// `source` is the example folder in this repository, relative to the extension; packaging
// (tools/bundle-examples.cjs) copies it to examples/<id> inside the extension. Run from the
// repository (F5, tests), the source folder is used directly.
// SPDX-License-Identifier: MIT
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');

const PENDING = 'amlbridge.pendingExample';
const SKIP = new Set(['__pycache__', '.pytest_cache', 'node_modules', 'out']);

// The examples the given extensions offer: [{ id, title, description, dir, open, view, pack }].
// The core's own examples come first, then those of the packs.
function collect(extensions) {
  const out = [];
  const core = (e) => ((e.packageJSON || {}).name === 'aml-workbench' ? 0 : 1);
  for (const ext of [...extensions].sort((a, b) => core(a) - core(b))) {
    const pj = ext.packageJSON || {};
    const list = (pj.amlWorkbench && pj.amlWorkbench.examples) || [];
    for (const e of list) {
      if (!e || !e.id || !e.open || out.some((x) => x.id === e.id)) continue;
      const bundled = path.join(ext.extensionPath, 'examples', e.id);
      const dir = fs.existsSync(bundled) ? bundled : e.source ? path.resolve(ext.extensionPath, e.source) : null;
      if (!dir || !fs.existsSync(path.join(dir, e.open))) continue;
      out.push({ id: e.id, title: e.title || e.id, description: e.description || '', dir, open: e.open, view: e.view, pack: pj.displayName || pj.name });
    }
  }
  return out;
}

function examplesRoot(setting) {
  const s = (setting || '').trim();
  if (!s) return path.join(os.homedir(), 'AML Examples');
  return path.resolve(s.replace(/^~(?=$|[\\/])/, os.homedir()));
}

// Copies the example to <root>/<id> unless that folder is already there (the user's own copy,
// maybe changed, is never overwritten). Returns { folder, created }.
function copyExample(example, root) {
  const folder = path.join(root, example.id);
  if (fs.existsSync(path.join(folder, example.open))) return { folder, created: false };
  fs.mkdirSync(root, { recursive: true });
  fs.cpSync(example.dir, folder, {
    recursive: true,
    filter: (src) => !SKIP.has(path.basename(src)) && !src.endsWith('.pyc'),
  });
  return { folder, created: true };
}

function samePath(a, b) {
  const norm = (p) => path.resolve(p).replace(/[\\/]+$/, '');
  return process.platform === 'win32' || process.platform === 'darwin'
    ? norm(a).toLowerCase() === norm(b).toLowerCase()
    : norm(a) === norm(b);
}

function register(context) {
  const vscode = require('vscode');

  const openFile = async (file, view) => {
    const uri = vscode.Uri.file(file);
    if (view) {
      try {
        await vscode.commands.executeCommand('vscode.openWith', uri, view);
        return;
      } catch (e) { /* no custom editors here: fall back to the text */ }
    }
    await vscode.window.showTextDocument(uri, { preview: false });
  };

  const openExample = async (id) => {
    const all = collect(vscode.extensions.all);
    if (!all.length) {
      vscode.window.showWarningMessage('No AML examples are installed with this editor.');
      return;
    }
    let ex = typeof id === 'string' ? all.find((e) => e.id === id) : null;
    if (!ex) {
      const pick = await vscode.window.showQuickPick(
        all.map((e) => ({ label: e.title, detail: e.description, description: e.pack, ex: e })),
        { title: 'Open an AML example', placeHolder: 'The example is copied to your examples folder, so you can change it', matchOnDetail: true }
      );
      if (!pick) return;
      ex = pick.ex;
    }
    let res;
    try {
      res = copyExample(ex, examplesRoot(vscode.workspace.getConfiguration('amlbridge').get('examplesFolder')));
    } catch (e) {
      vscode.window.showErrorMessage(`Could not copy the example: ${e.message}`);
      return;
    }
    const file = path.join(res.folder, ex.open);
    const folders = vscode.workspace.workspaceFolders || [];
    if (folders.some((f) => f.uri.scheme === 'file' && samePath(f.uri.fsPath, res.folder))) {
      await openFile(file, ex.view);
      return;
    }
    if (!res.created) {
      vscode.window.showInformationMessage(`Opening your copy in ${res.folder}. Delete that folder to start again from the original.`);
    }
    // Opening the folder reloads the window; activate() opens the file afterwards.
    await context.globalState.update(PENDING, { folder: res.folder, file, view: ex.view, at: Date.now() });
    await vscode.commands.executeCommand('vscode.openFolder', vscode.Uri.file(res.folder), { forceNewWindow: false });
  };

  context.subscriptions.push(vscode.commands.registerCommand('amlbridge.openExample', openExample));

  // After "Open an example" switched folders: open the example's main file once.
  const pending = context.globalState && context.globalState.get(PENDING);
  if (pending) {
    const folders = vscode.workspace.workspaceFolders || [];
    const here = folders.some((f) => f.uri.scheme === 'file' && samePath(f.uri.fsPath, pending.folder));
    if (here || Date.now() - (pending.at || 0) > 10 * 60 * 1000) context.globalState.update(PENDING, undefined);
    if (here && fs.existsSync(pending.file)) openFile(pending.file, pending.view);
  }
}

module.exports = { register, collect, copyExample, examplesRoot };
