'use strict';
// Calculations in the editor, driven end to end: a simulated editor (just enough of the
// VS Code API) around the real extension code and the real amlbridge CLI.
// Skipped when amlbridge is not installed.
const assert = require('assert');
const cp = require('child_process');
const Module = require('module');
const amlt = require('../amlt');

const AMLBRIDGE = process.env.AMLBRIDGE || 'amlbridge';
if (cp.spawnSync(AMLBRIDGE, ['--version']).status !== 0) {
  console.log('calc flow tests skipped (amlbridge not found)');
  process.exit(0);
}

class Range { constructor(a, b, c, d) { Object.assign(this, { start: { line: a, character: b }, end: { line: c, character: d } }); } }
const handlers = {};
const on = (name) => (fn) => { (handlers[name] = handlers[name] || []).push(fn); return { dispose() {} }; };
const diags = new Map();
let hintsProvider;
const vscode = {
  Range,
  Position: class { constructor(l, c) { Object.assign(this, { line: l, character: c }); } },
  Diagnostic: class { constructor(range, message, severity) { Object.assign(this, { range, message, severity }); } },
  DiagnosticSeverity: { Error: 0, Warning: 1 },
  InlayHint: class { constructor(position, label) { Object.assign(this, { position, label }); } },
  EventEmitter: class { constructor() { this.event = () => ({ dispose() {} }); } fire() {} },
  CodeActionKind: { QuickFix: 'quickfix', Empty: '', RefactorExtract: 'refactor.extract', RefactorInline: 'refactor.inline' },
  Uri: { parse: (s) => ({ toString: () => s }), file: (f) => ({ fsPath: f, toString: () => 'file://' + f }) },
  languages: {
    createDiagnosticCollection: (name) => ({ set: (u, d) => diags.set(name + ' ' + u.toString(), d), get: (u) => diags.get(name + ' ' + u.toString()), delete: () => {} }),
    registerDocumentSymbolProvider: () => ({}), registerDefinitionProvider: () => ({}), registerHoverProvider: () => ({}),
    registerRenameProvider: () => ({}), registerCodeActionsProvider: () => ({}), registerDocumentLinkProvider: () => ({}),
    registerInlayHintsProvider: (s, p) => { hintsProvider = p; return {}; },
  },
  window: { setStatusBarMessage: () => {}, showErrorMessage: async () => {}, showWarningMessage: async () => {}, showInformationMessage: async () => {} },
  commands: { registerCommand: () => ({}), executeCommand() {} },
  workspace: {
    textDocuments: [],
    onWillSaveTextDocument: on('willSave'), onDidSaveTextDocument: on('didSave'), onDidOpenTextDocument: on('open'),
    onDidChangeTextDocument: on('change'), onDidCloseTextDocument: on('close'),
  },
};
const load = Module._load;
Module._load = function (req, ...rest) { return req === 'vscode' ? vscode : load.call(this, req, ...rest); };

const fs = require('fs');
const os = require('os');
const path = require('path');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'amlt-calc-'));
const file = path.join(dir, 'belt.amlt');
const doc = {
  languageId: 'amlt', text: '',
  uri: { fsPath: file, toString: () => 'file://' + file },
  getText() { return this.text; },
};
const label = (h) => h.label;

(async () => {
  const api = require('../amlt-ext').register({ subscriptions: [] }, {
    run: (args, cwd, input) => new Promise((resolve) => {
      const c = cp.execFile(AMLBRIDGE, args, { cwd }, (err, stdout, stderr) => resolve({ code: err ? err.code || 1 : 0, stdout, stderr, err }));
      if (input !== undefined) c.stdin.end(input);
    }),
    cfg: () => ({ get: () => undefined }),
    diagnostics: { set() {}, delete() {} }, output: { append() {}, appendLine() {}, show() {} }, notFound: () => false, runValidators: async () => null,
  });
  assert(hintsProvider, 'inlay hints are registered');

  // 1. the result shows up next to the formula (the file is not saved: the text comes from the editor)
  doc.text = [
    'caex 3.0 file "belt.aml"',
    'instances Plant {',
    '  element Belt1 {',
    '    Length: double = 1200 unit "mm"',
    '    Speed: double = 0.3 unit "m/s"',
    '    TransitTime: double = Length / Speed unit "s"',
    '    require TransitTime <= 5 "s"',
    '  }',
    '}',
    '',
  ].join('\n');
  await api.calculate(doc);
  let hints = hintsProvider.provideInlayHints(doc, null);
  assert.deepStrictEqual(hints.map(label), ['= 4 s', '✓ holds']);
  assert.deepStrictEqual({ ...hints[0].position }, { line: 5, character: 40 }, 'at the end of the formula');

  // 2. typing a change: the result follows
  doc.text = doc.text.replace('1200 unit', '1800 unit');
  await api.calculate(doc);
  hints = hintsProvider.provideInlayHints(doc, null);
  assert.deepStrictEqual(hints.map(label), ['= 6 s', '✗ not met']);
  let problems = diags.get('amlt-calc file://' + file);
  assert.strictEqual(problems.length, 1);
  assert.match(problems[0].message, /requirement not met: TransitTime <= 5 "s".*TransitTime is 6 s/);

  // 3. a unit mismatch is a problem on the formula, and has no result
  doc.text = doc.text.replace('Length / Speed unit "s"', 'Length + Speed unit "s"');
  await api.calculate(doc);
  problems = diags.get('amlt-calc file://' + file);
  assert(problems.some((p) => /unit mismatch: cannot add/.test(p.message) && p.range.start.line === 5));
  assert(!hintsProvider.provideInlayHints(doc, null).some((h) => /^= /.test(h.label)));

  // 4. formulas of a class: each instance shows its own results on its line
  doc.text = [
    'caex 3.0 file "cells.aml"',
    'from CellLib import units Cell',
    'instances Plant {',
    '  Cell Cell1 { Length = 2 }',
    '  Cell Cell2 { Length = 3 }',
    '}',
    'unitclasslib CellLib {',
    '  unitclass Cell {',
    '    Length: double unit "m"',
    '    Speed: double = 0.5 unit "m/s"',
    '    TransitTime: double = Length / Speed unit "s"',
    '  }',
    '}',
    '',
  ].join('\n');
  await api.calculate(doc);
  hints = hintsProvider.provideInlayHints(doc, null);
  assert.deepStrictEqual(hints.map(label), ['TransitTime = 4 s', 'TransitTime = 6 s', '= no value']);
  assert.strictEqual(hints[0].position.line, 3);

  // 5. half-typed text: the last results stay
  doc.text = doc.text.replace('Length / Speed', 'Length / (');
  await api.calculate(doc);
  assert.strictEqual(hintsProvider.provideInlayHints(doc, null).length, 3);
  console.log('calc flow tests passed');
})().catch((e) => { console.error(e); process.exit(1); });
