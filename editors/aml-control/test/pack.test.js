'use strict';
// Activates the core extension (AML Workbench) and this pack against a small stand-in for
// the vscode API, and checks the pack contract: the pack's commands are registered, its
// validator runs through the core, and the manifests do not overlap.
// With AMLBRIDGE (path to an amlbridge executable with the control pack installed) set,
// it also validates the example station end to end.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const Module = require('module');

const commands = new Map();
const diagnostics = new Map();
const settings = { path: process.env.AMLBRIDGE || 'amlbridge-not-installed', validateOnSave: false, showInfo: true };
class Range { constructor(a, b, c, d) { Object.assign(this, { a, b, c, d }); } contains() { return true; } }
const vscode = {
  DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2 },
  StatusBarAlignment: { Left: 1 },
  SymbolKind: {},
  Range,
  Position: class {},
  EventEmitter: class { constructor() { this.event = () => ({}); } fire() {} dispose() {} },
  Disposable: class { constructor(fn) { this.dispose = fn; } },
  Diagnostic: class { constructor(range, message, severity) { Object.assign(this, { range, message, severity }); } },
  Uri: { joinPath: () => ({}), file: (p) => ({ fsPath: p }) },
  languages: {
    createDiagnosticCollection: () => ({ set: (u, i) => diagnostics.set(u.fsPath, i), delete: () => {}, dispose() {} }),
    registerDocumentSymbolProvider: () => ({}), registerHoverProvider: () => ({}), registerDefinitionProvider: () => ({}),
    registerRenameProvider: () => ({}), registerCodeActionsProvider: () => ({}), registerDocumentLinkProvider: () => ({}),
  },
  CodeActionKind: { QuickFix: 'quickfix', RefactorExtract: 'refactor.extract', RefactorInline: 'refactor.inline' },
  window: {
    createOutputChannel: () => ({ append() {}, appendLine() {}, show() {}, dispose() {} }),
    createStatusBarItem: () => ({ show() {}, dispose() {} }),
    registerCustomEditorProvider: () => ({}),
    createTreeView: () => ({ visible: false, onDidChangeVisibility: () => ({}), dispose() {} }),
    onDidChangeActiveTextEditor: () => ({}),
    showInformationMessage: async () => {}, showErrorMessage: async () => {}, showWarningMessage: async () => {},
  },
  commands: { registerCommand: (id, fn) => { assert(!commands.has(id), `command ${id} registered twice`); commands.set(id, fn); return {}; }, executeCommand() {} },
  workspace: {
    getConfiguration: () => ({ get: (k) => settings[k] }),
    textDocuments: [],
    onDidOpenTextDocument: () => ({}), onDidSaveTextDocument: () => ({}), onDidCloseTextDocument: () => ({}),
    onDidChangeConfiguration: () => ({}),
    registerTextDocumentContentProvider: () => ({}),
    onDidChangeTextDocument: () => ({}), onWillSaveTextDocument: () => ({}),
  },
  extensions: { getExtension: () => coreExt },
};
const load = Module._load;
Module._load = function (req, ...rest) { return req === 'vscode' ? vscode : load.call(this, req, ...rest); };

const coreDir = path.join(__dirname, '..', '..', 'aml-workbench');
const core = require(path.join(coreDir, 'extension.js'));
const pack = require('../extension.js');
const ctx = () => ({ subscriptions: [], extensionUri: {} });
let coreExt;

(async () => {
  const api = core.activate(ctx());
  coreExt = { isActive: true, exports: api };
  assert.strictEqual(api.apiVersion, 1);
  const coreCommands = new Set(commands.keys());
  await pack.activate(ctx());
  const packCommands = [...commands.keys()].filter((c) => !coreCommands.has(c));

  // Manifests: every pack command is declared by the pack and none by the core.
  const coreManifest = JSON.parse(fs.readFileSync(path.join(coreDir, 'package.json'), 'utf8'));
  const packManifest = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
  const declared = (m) => new Set(m.contributes.commands.map((c) => c.command));
  assert.deepStrictEqual([...declared(packManifest)].sort(), packCommands.sort());
  for (const c of declared(coreManifest)) assert(coreCommands.has(c), `core declares ${c} but does not register it`);
  for (const c of packCommands) assert(!declared(coreManifest).has(c), `core manifest declares pack command ${c}`);
  assert(packManifest.extensionDependencies.includes(`${coreManifest.publisher}.${coreManifest.name}`));

  if (process.env.AMLBRIDGE) {
    const file = path.resolve(__dirname, '..', '..', '..', 'examples', 'sorting-station', 'station.aml');
    const text = fs.readFileSync(file, 'utf8');
    const doc = { uri: { fsPath: file, scheme: 'file' }, languageId: 'aml', getText: () => text, positionAt: (o) => o };
    await api.validate(doc);
    const items = diagnostics.get(file);
    assert(items && items.length > 0, 'the control validator produced no diagnostics');
    assert(items.every((d) => d.severity !== 0), 'example should validate without errors');
    console.log(`end to end: ${items.length} finding(s) from amlbridge validate`);
  }
  console.log(`pack contract ok: ${packCommands.length} pack commands, ${coreCommands.size} core commands`);
})().catch((e) => { console.error(e); process.exit(1); });
