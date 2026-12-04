'use strict';
const vscode = require('vscode');
const path = require('path');
const cp = require('child_process');
const caex = require('./caex');
const amltExt = require('./amlt-ext');
const canvasExt = require('./canvas-ext');
const diagramExt = require('./diagram-ext');
const examplesExt = require('./examples-ext');

let diagnostics;
let status;
let output;
let amltFeatures;

function cfg() {
  return vscode.workspace.getConfiguration('amlbridge');
}

function run(args, cwd, input) {
  return new Promise((resolve) => {
    const child = cp.execFile(cfg().get('path'), args, { cwd, maxBuffer: 32 * 1024 * 1024 }, (err, stdout, stderr) => {
      resolve({ code: err && typeof err.code === 'number' ? err.code : err ? -1 : 0, stdout, stderr, err });
    });
    if (input !== undefined && child.stdin) {
      child.stdin.on('error', () => {}); // amlbridge missing: the callback reports it
      child.stdin.end(input, 'utf8');
    }
  });
}

function notFound(res) {
  if (res.err && res.err.code === 'ENOENT') {
    vscode.window
      .showErrorMessage('amlbridge was not found. Set "amlbridge.path" to the executable.', 'Open settings')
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

async function runValidators(doc, findRange) {
  const file = doc.uri.fsPath;
  const cwd = path.dirname(file);
  const items = [];
  const summaries = [];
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
  return { items, summary: summaries.join('; ') || 'no checks installed (add a domain pack such as AML Control)' };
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
