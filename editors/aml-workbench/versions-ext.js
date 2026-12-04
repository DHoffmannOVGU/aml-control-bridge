// Model changes: compare two versions of an .aml or .amlt model in model terms (elements added,
// removed, renamed, moved, values changed, links broken) instead of XML lines.
// The work is done by `amlbridge diff --json`; this file finds the versions (git history, two
// files, unsaved editor text), shows the result in a panel and opens either side at a change.
// "Text diff" opens the editor's own diff on the AMLT text of both versions, which reads well
// even for .aml files. "Set up Git for AML files" runs `amlbridge git setup`.
// SPDX-License-Identifier: MIT
'use strict';
const cp = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const vscode = require('vscode');

const SCHEME = 'aml-version';
const isModel = (p) => /\.amlt?$/i.test(p || '');

function git(args, cwd) {
  return new Promise((resolve) => {
    cp.execFile('git', args, { cwd, maxBuffer: 64 * 1024 * 1024, windowsHide: true }, (err, stdout, stderr) =>
      resolve({ ok: !err, stdout, stderr: String(stderr || (err && err.message) || '').trim(), missing: err && err.code === 'ENOENT' }));
  });
}

// "abc123\t2026-12-04\tDavid\tAdd conveyor" lines -> quick pick items
function parseLog(out) {
  return String(out).split(/\r?\n/).filter(Boolean).map((l) => {
    const [hash, short, date, author, ...subject] = l.split('\t');
    return { hash, label: subject.join('\t') || '(no message)', description: `${short} · ${date} · ${author}` };
  });
}

// A short label for one side: "HEAD", "a1b2c3d", "station.aml", "station.aml (unsaved)".
function sideLabel(spec) {
  const m = /^([^:]+):(.+)$/.exec(spec);
  return m && m[1].length > 1 ? m[1] : spec.split(/[\\/]/).pop();
}

// Groups changes as the command line does: by the element or class they belong to.
function groupChanges(changes) {
  const groups = new Map();
  for (const c of changes) {
    const g = c.group || '';
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(c);
  }
  return [...groups.entries()].sort(([a], [b]) => (a === '') - (b === '') || a.localeCompare(b));
}

class VersionContent {
  // aml-version:/abs/path/station.aml?{"rev":"HEAD","as":"amlt"} -> the file as of a commit,
  // raw or as AMLT text. rev "" is the working copy.
  constructor(run) { this.run = run; }

  async provideTextDocumentContent(uri) {
    const q = JSON.parse(uri.query || '{}');
    const file = uri.fsPath;
    let raw;
    if (q.rev) {
      const top = await git(['rev-parse', '--show-toplevel'], path.dirname(file));
      const rel = path.relative(top.stdout.trim(), file).split(path.sep).join('/');
      const res = await git(['show', `${q.rev}:${rel}`], top.stdout.trim());
      if (!res.ok) return `// ${res.stderr}`;
      raw = res.stdout;
    } else {
      const open = vscode.workspace.textDocuments.find((d) => d.uri.fsPath === file);
      raw = open ? open.getText() : fs.readFileSync(file, 'utf8');
    }
    if (q.as !== 'amlt' || /\.amlt$/i.test(file)) return raw;
    const tmp = path.join(os.tmpdir(), `aml-version-${process.pid}-${Date.now()}.aml`);
    fs.writeFileSync(tmp, raw);
    try {
      const res = await this.run(['git', 'textconv', tmp], path.dirname(file));
      return res.code === 0 ? res.stdout : `// amlbridge: ${(res.stderr || '').trim()}\n${raw}`;
    } finally {
      fs.unlink(tmp, () => {});
    }
  }
}

function versionUri(file, rev, as) {
  return vscode.Uri.file(file).with({ scheme: SCHEME, query: JSON.stringify({ rev: rev || '', as: as || 'raw' }) });
}

class ChangesPanel {
  constructor(context, api, sides) {
    this.api = api;
    this.sides = sides; // { old: {file, rev}, new: {file, rev} }; rev '' = working copy
    this.panel = vscode.window.createWebviewPanel('amlModelChanges', this.title(), vscode.ViewColumn.Active,
      { enableScripts: true, retainContextWhenHidden: true });
    this.panel.iconPath = vscode.Uri.joinPath(context.extensionUri, 'media', 'icon.png');
    this.panel.webview.html = html(this.panel.webview);
    this.panel.webview.onDidReceiveMessage((m) => this.onMessage(m));
    const live = [sides.old, sides.new].filter((s) => !s.rev).map((s) => s.file);
    const sub = vscode.workspace.onDidSaveTextDocument((d) => live.includes(d.uri.fsPath) && this.refresh());
    this.panel.onDidDispose(() => sub.dispose());
  }

  title() {
    const s = this.sides;
    const name = path.basename(s.new.file);
    const l = (x) => (x.rev ? (x.rev.length === 40 ? x.rev.slice(0, 7) : x.rev) : path.basename(x.file) === name ? 'working copy' : path.basename(x.file));
    return `Model changes: ${name} (${l(s.old)} ↔ ${l(s.new)})`;
  }

  label(side, spec) {
    if (side.label) return side.label;
    if (side.rev) return side.rev.length === 40 ? side.rev.slice(0, 7) : side.rev;
    const other = side === this.sides.new ? this.sides.old : this.sides.new;
    return other.file === side.file ? 'working copy' : sideLabel(spec);
  }

  spec(side) {
    return side.rev ? `${side.rev}:${side.file}` : side.file;
  }

  async refresh() {
    const { run, notFound } = this.api;
    const s = this.sides;
    const args = ['diff', this.spec(s.old), this.spec(s.new), '--json'];
    let input;
    const open = !s.new.rev && vscode.workspace.textDocuments.find((d) => d.uri.fsPath === s.new.file);
    if (open && open.isDirty) {
      args.push('--stdin');
      input = open.getText();
    }
    this.panel.webview.postMessage({ type: 'busy' });
    const res = await run(args, path.dirname(s.new.file), input);
    if (notFound(res)) return;
    let data = null;
    try { data = res.code === 0 ? JSON.parse(res.stdout) : null; } catch (e) { data = null; }
    if (!data) {
      this.panel.webview.postMessage({ type: 'error', error: (res.stderr || res.stdout || String(res.err)).trim().replace(/^error: /, '') });
      return;
    }
    data.groups = groupChanges(data.changes);
    data.oldLabel = this.label(s.old, data.old);
    data.newLabel = this.label(s.new, data.new);
    this.panel.webview.postMessage({ type: 'changes', data });
  }

  async onMessage(m) {
    const s = this.sides;
    if (m.type === 'ready' || m.type === 'refresh') return this.refresh();
    if (m.type === 'textDiff') {
      const l = (x) => (x.rev ? (x.rev.length === 40 ? x.rev.slice(0, 7) : x.rev) : 'working copy');
      const a = versionUri(s.old.file, s.old.rev, 'amlt');
      const b = !s.new.rev && /\.amlt$/i.test(s.new.file) ? vscode.Uri.file(s.new.file) : versionUri(s.new.file, s.new.rev, 'amlt');
      return vscode.commands.executeCommand('vscode.diff', a, b,
        `${path.basename(s.new.file)} as AMLT (${l(s.old)} ↔ ${l(s.new)})`);
    }
    if (m.type === 'reveal') {
      const side = m.side === 'old' ? s.old : s.new;
      const file = m.file || side.file;
      const uri = side.rev ? versionUri(file, side.rev, 'raw') : vscode.Uri.file(file);
      const doc = await vscode.workspace.openTextDocument(uri);
      const line = Math.max(0, Math.min((m.line || 1) - 1, doc.lineCount - 1));
      const pos = new vscode.Position(line, 0);
      await vscode.window.showTextDocument(doc, { viewColumn: vscode.ViewColumn.Beside, selection: new vscode.Range(pos, pos), preview: true });
    }
  }
}

function html(webview) {
  const nonce = [...Array(32)].map(() => Math.random().toString(36)[2]).join('');
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}';">
<style>
body { font-family: var(--vscode-font-family); font-size: var(--vscode-font-size); color: var(--vscode-foreground); padding: 0 16px 24px; }
header { position: sticky; top: 0; background: var(--vscode-editor-background); padding: 12px 0 8px; border-bottom: 1px solid var(--vscode-panel-border); z-index: 1; }
h1 { font-size: 1.15em; margin: 0 0 4px; font-weight: 600; }
.sub { color: var(--vscode-descriptionForeground); }
.bar { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; align-items: center; }
button { background: var(--vscode-button-secondaryBackground); color: var(--vscode-button-secondaryForeground); border: none; padding: 3px 10px; border-radius: 2px; cursor: pointer; font: inherit; }
button.primary { background: var(--vscode-button-background); color: var(--vscode-button-foreground); }
button.on { outline: 1px solid var(--vscode-focusBorder); }
.group { margin-top: 14px; }
.group h2 { font-size: 1em; margin: 0 0 4px; font-weight: 600; font-family: var(--vscode-editor-font-family); }
.ch { display: flex; gap: 8px; padding: 2px 6px; border-radius: 3px; cursor: pointer; font-family: var(--vscode-editor-font-family); font-size: var(--vscode-editor-font-size); }
.ch:hover { background: var(--vscode-list-hoverBackground); }
.sign { width: 1.2em; text-align: center; font-weight: bold; flex: none; }
.added .sign { color: var(--vscode-gitDecoration-addedResourceForeground, #2ea043); }
.removed .sign { color: var(--vscode-gitDecoration-deletedResourceForeground, #f85149); }
.changed .sign, .renamed .sign { color: var(--vscode-gitDecoration-modifiedResourceForeground, #d29922); }
.moved .sign { color: var(--vscode-gitDecoration-renamedResourceForeground, #58a6ff); }
.broken { color: var(--vscode-errorForeground); }
.kind { color: var(--vscode-descriptionForeground); }
.empty { margin-top: 24px; color: var(--vscode-descriptionForeground); }
.error { margin-top: 16px; color: var(--vscode-errorForeground); white-space: pre-wrap; }
</style></head><body>
<header><h1 id="title">Model changes</h1><div class="sub" id="summary">Comparing…</div>
<div class="bar" id="bar"><button class="primary" id="textDiff">Text diff (AMLT)</button><button id="refresh">Refresh</button>
<span class="sub" style="margin-left:8px">Show:</span></div></header>
<main id="list"></main>
<script nonce="${nonce}">
const vscode = acquireVsCodeApi();
const SIGN = { added: '+', removed: '−', renamed: '~', moved: '›', changed: '~', broken: '!' };
const FILTERS = [['all', 'All'], ['structure', 'Added, removed, moved'], ['values', 'Values'], ['broken', 'Broken links']];
let data = null, filter = 'all';
const bar = document.getElementById('bar');
for (const [k, label] of FILTERS) {
  const b = document.createElement('button'); b.textContent = label; b.dataset.f = k;
  b.onclick = () => { filter = k; render(); }; bar.appendChild(b);
}
document.getElementById('textDiff').onclick = () => vscode.postMessage({ type: 'textDiff' });
document.getElementById('refresh').onclick = () => vscode.postMessage({ type: 'refresh' });
const keep = (c) => filter === 'all' || (filter === 'structure' && ['added', 'removed', 'renamed', 'moved'].includes(c.op))
  || (filter === 'values' && c.op === 'changed') || (filter === 'broken' && c.op === 'broken');
function render() {
  for (const b of bar.querySelectorAll('button[data-f]')) b.classList.toggle('on', b.dataset.f === filter);
  const list = document.getElementById('list'); list.textContent = '';
  if (!data) return;
  document.getElementById('title').textContent = data.oldLabel + '  →  ' + data.newLabel;
  document.getElementById('summary').textContent = data.summary;
  const conflicts = data.conflicts || [];
  if (conflicts.length) {
    const sec = document.createElement('section'); sec.className = 'group';
    const h = document.createElement('h2'); h.className = 'broken'; h.textContent = 'Unresolved merge conflicts (' + conflicts.length + ')'; sec.appendChild(h);
    for (const c of conflicts) {
      const row = document.createElement('div'); row.className = 'ch broken';
      const s = document.createElement('span'); s.className = 'sign'; s.textContent = '!';
      const t = document.createElement('span'); t.textContent = c.text;
      row.title = 'Show it in the file'; row.onclick = () => vscode.postMessage({ type: 'reveal', side: 'new', line: c.line });
      row.append(s, t); sec.appendChild(row);
    }
    list.appendChild(sec);
  }
  if (!data.changes.length) { const d = document.createElement('div'); d.className = 'empty'; d.textContent = 'The two versions hold the same model. Differences in layout, order or comments are not model changes.'; list.appendChild(d); return; }
  for (const [g, items] of data.groups) {
    const shown = items.filter(keep); if (!shown.length) continue;
    const sec = document.createElement('section'); sec.className = 'group';
    const h = document.createElement('h2'); h.textContent = g || '(file)'; sec.appendChild(h);
    for (const c of shown) {
      const row = document.createElement('div'); row.className = 'ch ' + c.op;
      const s = document.createElement('span'); s.className = 'sign'; s.textContent = SIGN[c.op] || '~';
      const t = document.createElement('span'); let text = c.detail || (c.op + ' ' + c.kind);
      if (g) text = text.split(' ' + g + '/').join(' ').split('(' + g + '/').join('(');
      text = text.split(' -> ').join(' → ').split(' <-> ').join(' ↔ ');
      t.textContent = text;
      row.title = c.op === 'removed' ? 'Show it in the older version' : 'Show it in the newer version';
      row.onclick = () => c.op === 'removed'
        ? vscode.postMessage({ type: 'reveal', side: 'old', line: c.line_a, file: c.file_a })
        : vscode.postMessage({ type: 'reveal', side: 'new', line: c.line_b, file: c.file_b });
      row.append(s, t); sec.appendChild(row);
    }
    list.appendChild(sec);
  }
}
window.addEventListener('message', (e) => {
  const m = e.data;
  if (m.type === 'busy') document.getElementById('summary').textContent = 'Comparing…';
  if (m.type === 'changes') { data = m.data; render(); }
  if (m.type === 'error') { data = null; render(); document.getElementById('summary').textContent = '';
    const d = document.createElement('div'); d.className = 'error'; d.textContent = m.error; document.getElementById('list').appendChild(d); }
});
render();
vscode.postMessage({ type: 'ready' });
</script></body></html>`;
}

// The file a command is about: the explorer/SCM item it was started on, else the active editor.
function fileOf(arg) {
  if (arg && arg.resourceUri) return arg.resourceUri.fsPath; // SCM resource state
  if (arg && arg.fsPath) return arg.fsPath;
  const ed = vscode.window.activeTextEditor;
  if (ed && isModel(ed.document.uri.fsPath)) return ed.document.uri.fsPath;
  const tab = vscode.window.tabGroups && vscode.window.tabGroups.activeTabGroup.activeTab;
  const uri = tab && tab.input && tab.input.uri;
  return uri && isModel(uri.fsPath) ? uri.fsPath : undefined;
}

async function gitOk(file) {
  const res = await git(['rev-parse', '--show-toplevel'], path.dirname(file));
  if (res.missing) { vscode.window.showErrorMessage('Git was not found. Install Git to compare with earlier versions.'); return null; }
  if (!res.ok) { vscode.window.showWarningMessage(`${path.basename(file)} is not in a Git repository. Use "AML: Compare two models" for two files.`); return null; }
  return res.stdout.trim();
}

function register(context, api) {
  const open = (sides) => new ChangesPanel(context, api, sides);
  context.subscriptions.push(
    vscode.workspace.registerTextDocumentContentProvider(SCHEME, new VersionContent(api.run)),

    vscode.commands.registerCommand('amlbridge.compareWithHead', async (arg) => {
      const file = fileOf(arg);
      if (!file) return vscode.window.showInformationMessage('Open an .aml or .amlt file first.');
      if (!(await gitOk(file))) return;
      open({ old: { file, rev: 'HEAD' }, new: { file, rev: '' } });
    }),

    vscode.commands.registerCommand('amlbridge.compareWithRevision', async (arg) => {
      const file = fileOf(arg);
      if (!file) return vscode.window.showInformationMessage('Open an .aml or .amlt file first.');
      const top = await gitOk(file);
      if (!top) return;
      const log = await git(['log', '-n', '100', '--date=short', '--format=%H%x09%h%x09%ad%x09%an%x09%s', '--follow', '--', file], top);
      const items = parseLog(log.stdout);
      if (!items.length) return vscode.window.showInformationMessage(`${path.basename(file)} has no commits yet.`);
      const pick = await vscode.window.showQuickPick(items, { placeHolder: `Compare the working copy of ${path.basename(file)} with…`, matchOnDescription: true });
      if (pick) open({ old: { file, rev: pick.hash, label: `${pick.hash.slice(0, 7)} · ${pick.label}` }, new: { file, rev: '' } });
    }),

    vscode.commands.registerCommand('amlbridge.compareFiles', async (arg, selected) => {
      let files = (selected || []).map((u) => u.fsPath).filter(isModel);
      if (files.length !== 2) {
        const first = fileOf(arg);
        const picked = await vscode.window.showOpenDialog({ canSelectMany: false, openLabel: 'Compare',
          title: first ? `Compare ${path.basename(first)} with…` : 'Older version of the model', filters: { AutomationML: ['aml', 'amlt'] } });
        if (!picked) return;
        files = first ? [picked[0].fsPath, first] : [picked[0].fsPath];
        if (files.length === 1) {
          const second = await vscode.window.showOpenDialog({ canSelectMany: false, openLabel: 'Compare', title: 'Newer version of the model', filters: { AutomationML: ['aml', 'amlt'] } });
          if (!second) return;
          files.push(second[0].fsPath);
        }
      }
      open({ old: { file: files[0], rev: '' }, new: { file: files[1], rev: '' } });
    }),

    vscode.commands.registerCommand('amlbridge.gitSetup', async () => {
      const folder = vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders[0];
      const file = fileOf();
      const cwd = file ? path.dirname(file) : folder && folder.uri.fsPath;
      if (!cwd) return vscode.window.showInformationMessage('Open the folder of a Git repository first.');
      const res = await api.run(['git', 'setup'], cwd);
      if (api.notFound(res)) return;
      api.output.appendLine('$ amlbridge git setup');
      api.output.append(res.stdout + res.stderr);
      if (res.code === 0) {
        vscode.window.showInformationMessage('Git now shows .aml files as AMLT text in diffs and merges them by element. Commit the new .gitattributes line so that everyone gets the same.', 'Show details')
          .then((c) => c && api.output.show());
      } else {
        vscode.window.showErrorMessage(`amlbridge git setup: ${(res.stderr || res.stdout).trim()}`);
      }
    }),
  );
}

module.exports = { register, parseLog, groupChanges, sideLabel };
