// AML Libraries: a side bar view of every library the editor knows, so users can browse the
// AutomationML association's role classes, interface classes and attribute types and pick from
// them instead of defining their own.
//
// Groups: the standard libraries that ship with the editor, the libraries of installed domain
// packs, the user's library folder (added or downloaded on this machine) and the project's own
// `libs` folder. Data comes from `amlbridge libs --json`; downloads and added files go through
// `amlbridge library download|add`, which keep a record of where each library came from.
// Library files open read-only (aml-library: documents), as AMLT text.
// SPDX-License-Identifier: MIT
'use strict';
const path = require('path');
const complete = require('./amlt-complete');

const SCHEME = 'aml-library';
const GROUPS = [
  { id: 'standard', label: 'Standard libraries', detail: 'ship with the editor' },
  { id: 'pack', label: 'Domain packs', detail: 'from installed packs' },
  { id: 'user', label: 'Your library folder', detail: 'added or downloaded on this machine' },
  { id: 'project', label: 'This project', detail: "the model's libs folder" },
];

function groupOf(lib) {
  const o = lib.origin || '';
  if (o === 'standard library') return 'standard';
  if (o.startsWith('pack ')) return 'pack';
  if (o === 'your library folder') return 'user';
  return 'project';
}

// The class tree of one library: [{ cls, children }] from the flat list with parent paths.
function classTree(lib) {
  const byParent = new Map();
  for (const c of lib.classes || []) {
    const key = c.parent || '';
    if (!byParent.has(key)) byParent.set(key, []);
    byParent.get(key).push(c);
  }
  const build = (key) => (byParent.get(key) || []).map((c) => ({ cls: c, children: build(c.path) }));
  return build('');
}

// The import line for a class: `from Lib import Name` (kind words are not needed for installed libs).
function importLine(cls) {
  return `from ${cls.path.split('/')[0]} import ${cls.name}`;
}

// The line where a class or attribute type is written in AMLT text of its library.
function findLine(text, item) {
  const lines = text.split('\n');
  const name = item.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const pats = [
    new RegExp(`^\\s*(roleclass|interfaceclass|unitclass|attributetype)\\s+"?${name}"?\\b`),
    new RegExp(`Name = "${name}"`),
  ];
  for (const re of pats) {
    const i = lines.findIndex((l) => re.test(l));
    if (i >= 0) return i;
  }
  return 0;
}

// Tooltip text (Markdown) for a library.
function libraryTooltip(lib) {
  const parts = [`**${lib.name}**${lib.version ? ' ' + lib.version : ''}`];
  if (lib.description) parts.push(lib.description);
  if (lib.source) parts.push(`Source: ${lib.source}`);
  if (lib.licence) parts.push(`Licence: ${lib.licence}`);
  if (lib.status === 'unverified') parts.push('_The origin and redistribution terms of this copy are not verified yet._');
  return parts.join('\n\n');
}

function register(context, { run, notFound, output }) {
  const vscode = require('vscode');
  let data = null; // [{ ...library }]
  let loading = null;
  const changed = new vscode.EventEmitter();

  async function load() {
    const ed = vscode.window.activeTextEditor;
    const file = ed && /^(aml|amlt)$/.test(ed.document.languageId) && ed.document.uri.scheme === 'file' ? ed.document.uri.fsPath : null;
    const args = ['libs', '--json', ...(file ? ['--for', file] : [])];
    const res = await run(args, file ? path.dirname(file) : undefined);
    if (notFound(res)) return [];
    try { return JSON.parse(res.stdout); } catch (e) {
      output.append(res.stderr || String(e));
      return [];
    }
  }

  function refresh() {
    data = null;
    loading = null;
    changed.fire();
  }

  // Another model in front: reload quietly and redraw only when its libraries differ
  // (another project's libs folder), so the expanded tree stays as it is.
  let lastKey = '';
  async function reloadIfChanged() {
    const fresh = await load();
    const key = JSON.stringify(fresh.map((l) => [l.name, l.origin, l.version, l.file]));
    if (data && key === lastKey) return;
    lastKey = key;
    data = fresh;
    loading = null;
    changed.fire();
  }

  async function libraries() {
    if (data) return data;
    if (!loading) loading = load().then((d) => {
      lastKey = JSON.stringify(d.map((l) => [l.name, l.origin, l.version, l.file]));
      return (data = d);
    });
    return loading;
  }

  const provider = {
    onDidChangeTreeData: changed.event,
    async getChildren(node) {
      const libs = await libraries();
      if (!node) {
        if (!libs.length) return [{ type: 'message' }];
        return GROUPS.map((g) => ({ type: 'group', group: g, libs: libs.filter((l) => groupOf(l) === g.id) }))
          .filter((g) => g.libs.length || g.group.id === 'user');
      }
      if (node.type === 'group') return node.libs.map((lib) => ({ type: 'library', lib }));
      if (node.type === 'library') {
        const out = classTree(node.lib).map((n) => ({ type: 'class', lib: node.lib, cls: n.cls, children: n.children }));
        for (const t of node.lib.attributeTypes || []) out.push({ type: 'attributeType', lib: node.lib, at: t });
        return out;
      }
      if (node.type === 'class') return node.children.map((n) => ({ type: 'class', lib: node.lib, cls: n.cls, children: n.children }));
      return [];
    },
    getTreeItem(node) {
      const T = vscode.TreeItemCollapsibleState;
      if (node.type === 'message') {
        // (no viewsWelcome: Theia then never asks the provider for children)
        const item = new vscode.TreeItem('No libraries: amlbridge was not found or failed', T.None);
        item.iconPath = new vscode.ThemeIcon('warning');
        item.tooltip = 'Click to see the AML output. The refresh button tries again.';
        item.command = { command: 'workbench.action.output.toggleOutput', title: 'Show output' };
        return item;
      }
      if (node.type === 'group') {
        const item = new vscode.TreeItem(node.group.label, node.group.id === 'standard' ? T.Expanded : T.Collapsed);
        item.id = 'group:' + node.group.id;
        item.description = node.libs.length ? node.group.detail : 'empty: download or add libraries';
        item.contextValue = `amlLibGroup.${node.group.id}`;
        return item;
      }
      if (node.type === 'library') {
        const lib = node.lib;
        const empty = !(lib.classes || []).length && !(lib.attributeTypes || []).length;
        const item = new vscode.TreeItem(lib.name, empty ? T.None : T.Collapsed);
        item.id = `lib:${lib.origin}:${lib.name}`;
        item.description = [lib.version, lib.status === 'unverified' ? 'origin unverified' : ''].filter(Boolean).join(' · ');
        item.tooltip = new vscode.MarkdownString(libraryTooltip(lib));
        item.iconPath = new vscode.ThemeIcon(lib.status === 'official' ? 'verified' : 'library');
        item.contextValue = groupOf(lib) === 'user' ? 'amlLibrary.user' : 'amlLibrary';
        if (lib.file) item.command = { command: 'amlLibraries.reveal', title: 'Open', arguments: [node] };
        return item;
      }
      if (node.type === 'class') {
        const c = node.cls;
        const item = new vscode.TreeItem(c.name, node.children.length ? T.Collapsed : T.None);
        item.id = `class:${node.lib.origin}:${c.path}`;
        const icon = { roles: 'symbol-enum', interfaces: 'symbol-interface', units: 'symbol-class' }[c.kind] || 'symbol-class';
        item.iconPath = new vscode.ThemeIcon(icon);
        item.description = c.kind === 'roles' ? 'role' : c.kind === 'interfaces' ? 'interface' : 'system unit class';
        const tip = [`**${c.name}** (${item.description})`, '`' + c.path + '`'];
        if (c.base) tip.push(`Derived from \`${c.base}\``);
        if (c.description) tip.push(c.description);
        tip.push('Import: `' + importLine(c) + '`');
        item.tooltip = new vscode.MarkdownString(tip.join('\n\n'));
        item.contextValue = 'amlClass';
        if (node.lib.file) item.command = { command: 'amlLibraries.reveal', title: 'Show in library', arguments: [node] };
        return item;
      }
      const t = node.at;
      const item = new vscode.TreeItem(t.name, T.None);
      item.id = `at:${node.lib.origin}:${t.path}`;
      item.iconPath = new vscode.ThemeIcon('symbol-property');
      item.description = ['attribute type', t.dataType, t.unit].filter(Boolean).join(' · ');
      item.tooltip = new vscode.MarkdownString([`**${t.name}** (attribute type)`, '`' + t.path + '`', t.description].filter(Boolean).join('\n\n'));
      item.contextValue = 'amlAttributeType';
      if (node.lib.file) item.command = { command: 'amlLibraries.reveal', title: 'Show in library', arguments: [node] };
      return item;
    },
  };

  // Library files open read-only as AMLT text: aml-library:/<file>.amlt?<file>
  const contents = {
    async provideTextDocumentContent(uri) {
      const file = decodeURIComponent(uri.query);
      if (/\.amlt$/i.test(file)) return Buffer.from(await vscode.workspace.fs.readFile(vscode.Uri.file(file))).toString('utf8');
      const res = await run(['text', file], path.dirname(file));
      return res.code === 0 ? res.stdout : `// Could not show ${file} as text:\n// ${String(res.stderr).trim().replace(/\n/g, '\n// ')}`;
    },
  };

  async function open(node) {
    if (!node || !node.lib || !node.lib.file) return;
    const file = node.lib.file;
    const shown = path.basename(file).replace(/\.aml$/i, '.amlt');
    const uri = vscode.Uri.from({ scheme: SCHEME, path: '/' + shown, query: encodeURIComponent(file) });
    const doc = await vscode.workspace.openTextDocument(uri);
    if (doc.languageId !== 'amlt') await vscode.languages.setTextDocumentLanguage(doc, 'amlt');
    const item = node.cls || node.at;
    const line = item ? findLine(doc.getText(), item) : 0;
    const pos = new vscode.Position(line, 0);
    await vscode.window.showTextDocument(doc, { preview: true, selection: new vscode.Range(pos, pos) });
  }

  async function insertImport(node) {
    const ed = vscode.window.activeTextEditor || vscode.window.visibleTextEditors.find((e) => e.document.languageId === 'amlt');
    if (!ed || ed.document.languageId !== 'amlt' || ed.document.uri.scheme === SCHEME) {
      await vscode.env.clipboard.writeText(importLine(node.cls));
      return vscode.window.showInformationMessage(`Copied "${importLine(node.cls)}". Open an .amlt model to import it there directly.`);
    }
    const lib = node.cls.path.split('/')[0];
    if (complete.imported(ed.document.getText()).has(node.cls.name)) {
      return vscode.window.setStatusBarMessage(`${node.cls.name} is already imported`, 3000);
    }
    const e = complete.importEdit(ed.document.getText(), lib, node.cls.name, null);
    await ed.edit((b) => {
      if (e.append) b.insert(new vscode.Position(e.line, e.column), e.append);
      else b.insert(new vscode.Position(e.line, 0), e.text);
    });
    vscode.window.setStatusBarMessage(`Imported ${node.cls.name} from ${lib}`, 3000);
  }

  async function download() {
    const res = await run(['library', 'available', '--json']);
    if (notFound(res)) return;
    let items;
    try { items = JSON.parse(res.stdout); } catch (e) { output.append(res.stderr); output.show(); return; }
    const picks = await vscode.window.showQuickPick(items.map((d) => ({
      label: d.title, description: [d.version, d.downloaded ? 'downloaded' : ''].filter(Boolean).join(' · '),
      detail: `${d.kind} · published ${d.published} · ${d.url}`, id: d.id,
    })), {
      canPickMany: true, matchOnDetail: true,
      title: 'Download AutomationML e.V. libraries',
      placeHolder: 'Pick the libraries to download from automationml.org into your library folder',
    });
    if (!picks || !picks.length) return;
    await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: 'Downloading AutomationML libraries' }, async () => {
      const r = await run(['library', 'download', ...picks.map((p) => p.id), '--json']);
      let stored = [];
      try { stored = JSON.parse(r.stdout); } catch (e) { /* reported below */ }
      if (r.stderr) { output.append(r.stderr); }
      refresh();
      if (r.code !== 0) {
        const more = await vscode.window.showWarningMessage(
          `Some downloads failed${stored.length ? ` (${stored.length} libraries were added)` : ''}. ` +
          'If automationml.org cannot be reached from here, download the zip in a browser and use "Add library file...".',
          'Show details', 'Add library file...');
        if (more === 'Show details') output.show();
        if (more === 'Add library file...') addFile();
      } else {
        vscode.window.showInformationMessage(`Added ${stored.length} libraries: ${stored.map((s) => s.name).join(', ')}`);
      }
    });
  }

  async function addFile() {
    const files = await vscode.window.showOpenDialog({
      canSelectMany: true, openLabel: 'Add libraries',
      filters: { 'AutomationML libraries': ['aml', 'amlx', 'zip'] },
    });
    if (!files || !files.length) return;
    const r = await run(['library', 'add', ...files.map((f) => f.fsPath), '--json']);
    if (notFound(r)) return;
    let stored = [];
    try { stored = JSON.parse(r.stdout); } catch (e) { /* reported below */ }
    refresh();
    if (r.code !== 0) {
      output.append(r.stderr); output.show();
      vscode.window.showWarningMessage('Some files had no libraries in them or could not be read. See the AML output.');
    } else {
      vscode.window.showInformationMessage(`Added ${stored.length} libraries: ${stored.map((s) => s.name).join(', ')}`);
    }
  }

  async function remove(node) {
    if (!node || !node.lib) return;
    const ok = await vscode.window.showWarningMessage(`Remove ${node.lib.name} from your library folder?`, { modal: true }, 'Remove');
    if (ok !== 'Remove') return;
    const r = await run(['library', 'remove', node.lib.name]);
    if (r.code !== 0) { output.append(r.stderr); output.show(); }
    refresh();
  }

  async function openFolder() {
    const r = await run(['library', 'folder']);
    if (notFound(r) || r.code !== 0) return;
    const dir = r.stdout.trim();
    await vscode.workspace.fs.createDirectory(vscode.Uri.file(dir));
    vscode.commands.executeCommand('revealFileInOS', vscode.Uri.file(path.join(dir, 'sources.json')));
  }

  const view = vscode.window.createTreeView('amlLibraries', { treeDataProvider: provider, showCollapseAll: true });
  // Theia may show the view before the provider is registered and not ask again: ask it to
  // (re)load whenever the view becomes visible and the data is not there yet.
  const kick = () => { if (!data) changed.fire(); };
  setTimeout(kick, 0);
  context.subscriptions.push(
    view,
    view.onDidChangeVisibility((e) => e.visible && kick()),
    vscode.workspace.registerTextDocumentContentProvider(SCHEME, contents),
    vscode.commands.registerCommand('amlLibraries.refresh', refresh),
    vscode.commands.registerCommand('amlLibraries.reveal', open),
    vscode.commands.registerCommand('amlLibraries.import', insertImport),
    vscode.commands.registerCommand('amlLibraries.copyImport', (n) => n && vscode.env.clipboard.writeText(importLine(n.cls))),
    vscode.commands.registerCommand('amlLibraries.copyPath', (n) => n && vscode.env.clipboard.writeText((n.cls || n.at).path)),
    vscode.commands.registerCommand('amlLibraries.download', download),
    vscode.commands.registerCommand('amlLibraries.addFile', addFile),
    vscode.commands.registerCommand('amlLibraries.remove', remove),
    vscode.commands.registerCommand('amlLibraries.openFolder', openFolder),
    // a model with its own libs folder: show the project's libraries for the file in front
    vscode.window.onDidChangeActiveTextEditor((ed) => {
      if (ed && /^(aml|amlt)$/.test(ed.document.languageId) && ed.document.uri.scheme === 'file' && view.visible) reloadIfChanged();
    }),
  );
  return { refresh };
}

module.exports = { register, groupOf, classTree, importLine, findLine, libraryTooltip, GROUPS };
