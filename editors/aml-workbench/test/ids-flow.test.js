'use strict';
// The element-ID features of the editor, driven end to end: a simulated editor (just enough
// of the VS Code API) around the real extension code and the real amlbridge CLI.
// Skipped when amlbridge is not installed.
const assert = require('assert');
const cp = require('child_process');
const Module = require('module');
const amlt = require('../amlt');

const AMLBRIDGE = process.env.AMLBRIDGE || 'amlbridge';
if (cp.spawnSync(AMLBRIDGE, ['--version']).status !== 0) {
  console.log('ids flow tests skipped (amlbridge not found)');
  process.exit(0);
}

// ---- a tiny editor
class Range { constructor(a, b, c, d) { Object.assign(this, { start: { line: a, character: b }, end: { line: c, character: d } }); } }
const handlers = {};
const on = (name) => (fn) => { (handlers[name] = handlers[name] || []).push(fn); return { dispose() {} }; };
const diags = new Map();
const commands = new Map();
const warnings = [];
let renameProvider;
let codeActions;
const vscode = {
  Range,
  Position: class { constructor(l, c) { Object.assign(this, { line: l, character: c }); } },
  Diagnostic: class { constructor(range, message, severity) { Object.assign(this, { range, message, severity }); } },
  DiagnosticSeverity: { Error: 0, Warning: 1 },
  TextEdit: { replace: (range, text) => ({ range, text }) },
  CodeAction: class { constructor(title, kind) { Object.assign(this, { title, kind }); } },
  CodeActionKind: { QuickFix: 'quickfix', Empty: '', RefactorExtract: 'refactor.extract', RefactorInline: 'refactor.inline' },
  WorkspaceEdit: class {
    set(uri, edits) {
      (this.all = this.all || new Map()).set(uri.fsPath || uri.toString(), edits);
      if (!this.uri) { this.uri = uri; this.edits = edits; }
    }
  },
  Uri: { parse: (s) => ({ toString: () => s }), file: (f) => ({ fsPath: f, toString: () => 'file://' + f }) },
  languages: {
    createDiagnosticCollection: () => ({ set: (u, d) => diags.set(u.toString(), d), get: (u) => diags.get(u.toString()), delete: (u) => diags.delete(u.toString()) }),
    registerDocumentSymbolProvider: () => ({}), registerDefinitionProvider: () => ({}), registerHoverProvider: () => ({}),
    registerRenameProvider: (s, p) => { renameProvider = p; return {}; },
    registerCodeActionsProvider: (s, p, m) => { if (m.providedCodeActionKinds.includes('quickfix')) codeActions = p; return {}; },
    registerDocumentLinkProvider: () => ({}),
  },
  window: {
    setStatusBarMessage: () => {}, showErrorMessage: async (m) => { throw new Error(m); },
    showWarningMessage: async (m) => { warnings.push(m); return undefined; },
    showInformationMessage: async () => {}, activeTextEditor: null,
  },
  commands: { registerCommand: (id, fn) => { commands.set(id, fn); return {}; }, executeCommand() {} },
  workspace: {
    textDocuments: [],
    onWillSaveTextDocument: on('willSave'), onDidSaveTextDocument: on('didSave'), onDidOpenTextDocument: on('open'),
    onDidChangeTextDocument: on('change'), onDidCloseTextDocument: on('close'),
    openTextDocument: async () => doc,
    applyEdit: async (we) => { doc.apply(we.edits); return true; },
  },
};
const load = Module._load;
Module._load = function (req, ...rest) { return req === 'vscode' ? vscode : load.call(this, req, ...rest); };

const fs = require('fs');
const os = require('os');
const path = require('path');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'amlt-ids-'));
const file = path.join(dir, 's.amlt');
const doc = {
  languageId: 'amlt', isDirty: false, text: '',
  uri: { fsPath: file, toString: () => 'file://' + file },
  getText() { return this.text; },
  offsetAt(p) { const ls = this.text.split('\n'); let o = 0; for (let i = 0; i < p.line; i++) o += ls[i].length + 1; return o + p.character; },
  apply(edits) {
    this.text = amlt.applyLineEdits(this.text, edits.map((e) => ({ start: e.range.start.line, end: e.range.end.line, text: e.text })));
  },
};
async function type(newText) { doc.text = newText; doc.isDirty = true; }
async function save() {
  const waits = [];
  for (const h of handlers.willSave) h({ document: doc, waitUntil: (p) => waits.push(p) });
  for (const edits of await Promise.all(waits)) doc.apply(edits || []);
  fs.writeFileSync(file, doc.text);
  doc.isDirty = false;
  for (const h of handlers.didSave || []) await h(doc);
}
const tick = (ms) => new Promise((r) => setTimeout(r, ms));
const settings = { 'amlt.keepIdsOnSave': true, 'amlt.syncXmlOnSave': false };
const ids = (text) => cp.execFileSync(AMLBRIDGE, ['ids', 'check', file, '--stdin', '--json'], { input: text }).toString();
const tableId = (text, key) => (new RegExp(`^\\s*${key.replace(/\//g, '\\/')} = "([^"]+)"`, 'm').exec(text) || [])[1];

(async () => {
  require('../amlt-ext').register({ subscriptions: [] }, {
    run: (args, cwd, input) => new Promise((resolve) => {
      const c = cp.execFile(AMLBRIDGE, args, { cwd }, (err, stdout, stderr) => resolve({ code: err ? err.code || 1 : 0, stdout, stderr, err }));
      if (input !== undefined) c.stdin.end(input);
    }),
    cfg: () => ({ get: (k) => settings[k] }),
    diagnostics: { set() {} }, output: { append() {}, appendLine() {}, show() {} }, notFound: () => false, runValidators: async () => null,
  });

  // 1. a new file: saving pins the IDs
  doc.text = 'caex 3.0 file "s.aml"\ninstances P {\n  element Robot { Payload: double = 6 }\n  element Conveyor { Speed: double = 0.5 }\n}\n';
  for (const h of handlers.open) h(doc);
  doc.isDirty = true;
  await save();
  const robot = tableId(doc.text, 'P/Robot');
  const conveyor = tableId(doc.text, 'P/Conveyor');
  assert(robot && conveyor, 'IDs pinned on save');

  // 2. swapping the names by typing: warned on the spot
  const swapped = doc.text.replace('element Robot', 'element @').replace('element Conveyor', 'element Robot').replace('element @', 'element Conveyor');
  await type(swapped);
  for (const h of handlers.change) h({ document: doc });
  await tick(1500);
  const hints = diags.get(doc.uri.toString()) || [];
  assert.strictEqual(hints.length, 2, 'both typed names are flagged');
  assert.match(hints[0].message, /'Robot' renamed by typing to 'Conveyor'/);
  const actions = codeActions.provideCodeActions(doc, null, { diagnostics: [hints[0]] });
  assert.match(actions[0].title, /Keep the IDs with the elements/);

  // 3. saving anyway: the swap is reported, the IDs are not silently swapped for good
  warnings.length = 0;
  await save();
  assert(warnings.some((w) => /swapped names/.test(w)), 'warned on save');
  // 4. the quick fix gives the IDs back to the elements
  await commands.get('amlbridge.syncIds')(doc.uri, actions[0].command.arguments[1]);
  assert.strictEqual(tableId(doc.text, 'P/Conveyor'), robot, 'the element that was Robot keeps its ID');
  assert.strictEqual(tableId(doc.text, 'P/Robot'), conveyor);
  assert.strictEqual((diags.get(doc.uri.toString()) || []).length, 0, 'hints cleared');
  await save();
  assert.strictEqual(JSON.parse(ids(doc.text)).problems.length, 0);

  // 5. a proper rename (F2) is not flagged and keeps the ID
  const at = doc.text.indexOf('Conveyor {') + 2;
  const pos = { line: doc.text.slice(0, at).split('\n').length - 1, character: at - doc.text.lastIndexOf('\n', at - 1) - 1 };
  await renameProvider.prepareRename(doc, pos);
  const we = await renameProvider.provideRenameEdits(doc, pos, 'Arm');
  doc.apply(we.edits);
  doc.isDirty = true;
  for (const h of handlers.change) h({ document: doc });
  await tick(1500);
  assert.strictEqual((diags.get(doc.uri.toString()) || []).length, 0, 'F2 rename is not a typed rename');
  await save();
  assert.strictEqual(tableId(doc.text, 'P/Arm'), robot);

  // 6. a single rename by typing: kept on save, no question asked
  await type(doc.text.replace('element Robot', 'element Belt'));
  await save();
  assert.strictEqual(tableId(doc.text, 'P/Belt'), conveyor);

  // 7. a model in two files: F2 in the part file renames there, and the link end and the ids
  //    entry in the entry file follow; the element keeps its ID
  const dir2 = fs.mkdtempSync(path.join(os.tmpdir(), 'amlt-project-'));
  const entry = path.join(dir2, 'plant.amlt');
  const partFile = path.join(dir2, 'cell.amlt');
  fs.writeFileSync(entry, 'caex 3.0 file "plant.aml"\ninstances P {\n  element Cell from "cell.amlt"\n  link Robot.A -> Belt.B "l"\n}\n');
  fs.writeFileSync(partFile, 'part of "plant.amlt"\n\nelement Robot { interface A }\nelement Belt { interface B }\n');
  cp.execFileSync(AMLBRIDGE, ['ids', 'sync', partFile]);
  const robot2 = tableId(fs.readFileSync(entry, 'utf8'), 'P/Cell/Robot');
  assert(robot2, 'IDs pinned in the entry file when syncing from the part file');
  const part = Object.assign(Object.create(doc), { text: fs.readFileSync(partFile, 'utf8'), uri: { fsPath: partFile, toString: () => 'file://' + partFile } });
  const at2 = part.text.indexOf('Robot') + 1;
  const pos2 = { line: part.text.slice(0, at2).split('\n').length - 1, character: at2 - part.text.lastIndexOf('\n', at2 - 1) - 1 };
  const we2 = await renameProvider.provideRenameEdits(part, pos2, 'Arm');
  part.apply(we2.edits);
  fs.writeFileSync(partFile, part.text);
  const entryEdits = we2.all.get(entry);
  assert(entryEdits, 'the rename also edits the entry file');
  fs.writeFileSync(entry, amlt.applyLineEdits(fs.readFileSync(entry, 'utf8'), entryEdits.map((e) => ({ start: e.range.start.line, end: e.range.end.line, text: e.text }))));
  assert.match(fs.readFileSync(entry, 'utf8'), /link Arm\.A -> Belt\.B/);
  assert.strictEqual(tableId(fs.readFileSync(entry, 'utf8'), 'P/Cell/Arm'), robot2);
  assert.strictEqual(cp.spawnSync(AMLBRIDGE, ['xml', '--check', partFile]).status, 0);
  console.log('ids flow tests passed');
})().catch((e) => { console.error(e); process.exit(1); });
