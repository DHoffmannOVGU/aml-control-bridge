'use strict';
const vscode = require('vscode');
const path = require('path');
const caex = require('./caex');
const amltExt = require('./amlt-ext');
const canvasExt = require('./canvas-ext');
const diagramExt = require('./diagram-ext');
const { createRunner } = require('./amlbridge-cmd');
const examplesExt = require('./examples-ext');

let diagnostics;
let status;
let output;
let amltFeatures;

function cfg() {
  return vscode.workspace.getConfiguration('amlbridge');
}

// Finds and runs amlbridge (see amlbridge-cmd.js); reset when "amlbridge.path" changes.
const amlbridge = createRunner(() => cfg());
const run = amlbridge.run;

function notFound(res) {
  if (res.err && res.err.code === 'ENOENT') {
    vscode.window
      .showErrorMessage(
        'amlbridge was not found. Install it with pip (see the README), or set "amlbridge.path" to the executable.',
        'Open settings'
      )
      .then((c) => c && vscode.commands.executeCommand('workbench.action.openSettings', 'amlbridge.path'));
    return true;
  }
  return false;
}

const SEVERITY = {
  error: vscode.DiagnosticSeverity.Error,
  warning: vscode.DiagnosticSeverity.Warning,
  info: vscode.DiagnosticSeverity.Information,
};

// Validators come from domain packs (separate extensions, see registerValidator below).
// Each one names an amlbridge command whose output uses the diagnostic line format
// "severity: code: message [sourceId]"; the core runs it and places the findings.
const validators = [];

// The core check of the AutomationML standard (and, in the strict profile, typed AML):
// "amlbridge check --json". .aml files get the standard profile and .amlt files the strict
// one unless "amlbridge.check.profile" says otherwise.
async function coreCheck(doc) {
  const file = doc.uri.fsPath;
  const profile = cfg().get('check.profile') || 'auto';
  const args = ['check', '--json'];
  if (profile === 'standard' || profile === 'strict') args.push(`--${profile}`);
  if (doc.languageId === 'amlt') args.push('--no-calc'); // the calculation pass shows formulas
  args.push(file);
  const res = await run(args, path.dirname(file));
  if (notFound(res)) return null;
  const parsed = caex.parseCheck(res.stdout);
  if (!parsed) {
    // an amlbridge without "check --json", or a file it cannot read
    const msg = (res.stderr || '').trim();
    if (!msg) return { items: [], summary: '' };
    output.appendLine(`$ amlbridge ${args.join(' ')}`);
    output.append(res.stderr);
    return { items: [new vscode.Diagnostic(new vscode.Range(0, 0, 0, 0), msg.split(/\r?\n/)[0], vscode.DiagnosticSeverity.Error)], summary: msg };
  }
  const items = [];
  for (const f of parsed.findings) {
    if (f.severity === 'info' && !cfg().get('showInfo')) continue;
    let line = f.line;
    let message = f.message;
    if (f.file && path.resolve(path.dirname(file), f.file) !== path.resolve(file)) {
      message = `${f.file}:${f.line + 1}: ${message}`; // a part file of a multi-file model
      line = 0;
    }
    const at = Math.min(line, Math.max(0, doc.lineCount - 1));
    const text = doc.lineAt(at).text;
    const start = text.length - text.trimStart().length;
    const d = new vscode.Diagnostic(new vscode.Range(at, start, at, text.length), message, SEVERITY[f.severity]);
    d.code = f.code;
    d.source = caex.RULE_SOURCES[f.rule] || 'amlbridge';
    items.push(d);
  }
  return { items, summary: parsed.summary };
}

async function runValidators(doc, findRange) {
  const file = doc.uri.fsPath;
  const cwd = path.dirname(file);
  const items = [];
  const summaries = [];
  if (cfg().get('check.enabled') !== false) {
    const core = await coreCheck(doc);
    if (!core) return null;
    items.push(...core.items);
    if (core.summary) summaries.push(core.summary);
  }
  for (const v of validators) {
    if (v.languages && !v.languages.includes(doc.languageId)) continue;
    const args = v.args(file);
    const res = await run(args, cwd);
    if (notFound(res)) return null;
    output.appendLine(`$ amlbridge ${args.join(' ')}`);
    output.append(res.stdout + res.stderr);
    for (const d of caex.parseDiagnostics(res.stdout + '\n' + res.stderr)) {
      if (d.severity === 'info' && !cfg().get('showInfo')) continue;
      const diag = new vscode.Diagnostic(findRange(d.sourceId) || new vscode.Range(0, 0, 0, 0), d.message, SEVERITY[d.severity]);
      diag.code = d.code;
      diag.source = v.source || 'amlbridge';
      items.push(diag);
    }
    summaries.push((res.stdout.trim().split(/\r?\n/).pop() || '').replace(/^.*?: /, ''));
  }
  return { items, summary: summaries.join('; ') || 'no checks ran' };
}

function registerValidator(v) {
  validators.push(v);
  revalidateOpen();
  return new vscode.Disposable(() => {
    const i = validators.indexOf(v);
    if (i >= 0) validators.splice(i, 1);
  });
}

function revalidateOpen() {
  vscode.workspace.textDocuments.forEach((d) => cfg().get('validateOnSave') && validate(d));
}

async function validate(doc, { reveal = false } = {}) {
  if (!doc || !['aml', 'amlt'].includes(doc.languageId) || doc.uri.scheme !== 'file') return;
  status.text = '$(sync~spin) AML';
  let r;
  if (doc.languageId === 'amlt') {
    r = await amltFeatures.validate(doc, { reveal });
  } else {
    const text = doc.getText();
    const v = await runValidators(doc, (id) => {
      const hit = id && caex.findById(text, id);
      return hit && new vscode.Range(doc.positionAt(hit.start), doc.positionAt(hit.start + hit.length));
    });
    if (!v) { status.text = '$(warning) AML'; return; }
    diagnostics.set(doc.uri, v.items);
    r = { errs: v.items.filter((d) => d.severity === vscode.DiagnosticSeverity.Error).length, summary: v.summary };
  }
  status.text = r.errs ? `$(error) AML ${r.errs}` : '$(pass) AML';
  status.tooltip = `amlbridge: ${r.summary}`;
  if (reveal) {
    vscode.window.showInformationMessage(`amlbridge: ${r.summary}`);
    if (r.errs) vscode.commands.executeCommand('workbench.actions.view.problems');
  }
}

async function targetAml(uri) {
  if (uri && uri.fsPath) return uri;
  const ed = vscode.window.activeTextEditor;
  if (ed && ['aml', 'amlt'].includes(ed.document.languageId)) {
    await ed.document.save();
    return ed.document.uri;
  }
  const picked = await vscode.window.showOpenDialog({ filters: { AutomationML: ['aml', 'amlt'] }, canSelectMany: false });
  return picked && picked[0];
}

class OutlineProvider {
  provideDocumentSymbols(doc) {
    const toSymbol = (n) => {
      const end = n.end !== undefined ? n.end : n.start + 1;
      const range = new vscode.Range(doc.positionAt(n.start), doc.positionAt(end));
      const sel = new vscode.Range(doc.positionAt(n.nameStart), doc.positionAt(n.nameStart));
      const s = new vscode.DocumentSymbol(n.name, n.detail, vscode.SymbolKind[n.kind], range, range.contains(sel) ? sel : range);
      s.children = n.children.map(toSymbol);
      return s;
    };
    return caex.outline(doc.getText()).map(toSymbol);
  }
}

class IdHover {
  // Hover over an InternalLink partner reference (ID:Interface) shows the element it points to.
  provideHover(doc, pos) {
    const range = doc.getWordRangeAtPosition(pos, /RefPartnerSide[AB]\s*=\s*"[^"]*"/);
    if (!range) return;
    const ref = /"([^"]*)"/.exec(doc.getText(range))[1];
    const [id, iface] = ref.split(':');
    const text = doc.getText();
    const hit = caex.findById(text, id);
    if (!hit) return new vscode.Hover(`$(warning) No element with ID \`${id}\``);
    const line = doc.lineAt(doc.positionAt(hit.start).line).text.trim();
    const name = (/Name="([^"]*)"/.exec(line) || [])[1] || id;
    return new vscode.Hover(new vscode.MarkdownString(`**${name}** · interface \`${iface || '?'}\`\n\n\`\`\`xml\n${line}\n\`\`\``), range);
  }
}

function activate(context) {
  diagnostics = vscode.languages.createDiagnosticCollection('amlbridge');
  output = vscode.window.createOutputChannel('AML');
  status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 100);
  status.text = '$(symbol-structure) AML';
  status.command = 'amlbridge.validate';
  status.show();
  amltFeatures = amltExt.register(context, { run, cfg, diagnostics, output, notFound, runValidators });
  canvasExt.register(context);
  diagramExt.register(context, { run, notFound });
  examplesExt.register(context);

  context.subscriptions.push(
    vscode.workspace.onDidChangeConfiguration((e) => e.affectsConfiguration('amlbridge.path') && amlbridge.reset()),
    diagnostics, output, status,
    vscode.commands.registerCommand('amlbridge.validate', async (uri) => {
      uri = await targetAml(uri);
      if (uri) validate(await vscode.workspace.openTextDocument(uri), { reveal: true });
    }),
    vscode.languages.registerDocumentSymbolProvider({ language: 'aml' }, new OutlineProvider()),
    vscode.languages.registerHoverProvider({ language: 'aml' }, new IdHover()),
    vscode.workspace.onDidOpenTextDocument((d) => cfg().get('validateOnSave') && validate(d)),
    vscode.workspace.onDidSaveTextDocument((d) => cfg().get('validateOnSave') && validate(d)),
    vscode.workspace.onDidCloseTextDocument((d) => diagnostics.delete(d.uri))
  );
  revalidateOpen();

  // The API domain packs use (vscode.extensions.getExtension('amlbridge.aml-workbench').exports).
  return { apiVersion: 1, run, cfg, output, notFound, targetAml, registerValidator, validate };
}

function deactivate() {}

module.exports = { activate, deactivate };
