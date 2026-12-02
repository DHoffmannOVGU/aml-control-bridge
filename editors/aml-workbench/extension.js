'use strict';
const vscode = require('vscode');
const path = require('path');
const cp = require('child_process');
const caex = require('./caex');
const amltExt = require('./amlt-ext');
const canvasExt = require('./canvas-ext');

let diagnostics;
let status;
let output;
let amltFeatures;

function cfg() {
  return vscode.workspace.getConfiguration('amlbridge');
}

function run(args, cwd) {
  return new Promise((resolve) => {
    cp.execFile(cfg().get('path'), args, { cwd, maxBuffer: 32 * 1024 * 1024 }, (err, stdout, stderr) => {
      resolve({ code: err && typeof err.code === 'number' ? err.code : err ? -1 : 0, stdout, stderr, err });
    });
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

async function validate(doc, { reveal = false } = {}) {
  if (!doc || !['aml', 'amlt'].includes(doc.languageId) || doc.uri.scheme !== 'file') return;
  status.text = '$(sync~spin) AML';
  if (doc.languageId === 'amlt') {
    const r = await amltFeatures.validate(doc, { reveal });
    status.text = r.errs ? `$(error) AML ${r.errs}` : '$(pass) AML';
    status.tooltip = `amlbridge: ${r.summary}`;
    if (reveal) vscode.window.showInformationMessage(`amlbridge: ${r.summary}`);
    return;
  }
  const file = doc.uri.fsPath;
  const res = await run(['validate', file], path.dirname(file));
  if (notFound(res)) { status.text = '$(warning) AML'; return; }
  output.appendLine(`$ amlbridge validate ${file}`);
  output.append(res.stdout + res.stderr);

  const text = doc.getText();
  const showInfo = cfg().get('showInfo');
  const items = [];
  for (const d of caex.parseDiagnostics(res.stdout + '\n' + res.stderr)) {
    if (d.severity === 'info' && !showInfo) continue;
    let range = new vscode.Range(0, 0, 0, 0);
    if (d.sourceId) {
      const hit = caex.findById(text, d.sourceId);
      if (hit) range = new vscode.Range(doc.positionAt(hit.start), doc.positionAt(hit.start + hit.length));
    }
    const diag = new vscode.Diagnostic(range, d.message, SEVERITY[d.severity]);
    diag.code = d.code;
    diag.source = 'amlbridge';
    items.push(diag);
  }
  diagnostics.set(doc.uri, items);

  const summary = (res.stdout.trim().split(/\r?\n/).pop() || '').replace(/^.*?: /, '');
  const errs = items.filter((d) => d.severity === vscode.DiagnosticSeverity.Error).length;
  status.text = errs ? `$(error) AML ${errs}` : '$(pass) AML';
  status.tooltip = `amlbridge: ${summary}`;
  if (reveal) {
    vscode.window.showInformationMessage(`amlbridge: ${summary}`);
    if (errs) vscode.commands.executeCommand('workbench.actions.view.problems');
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

async function showPlan(uri) {
  uri = await targetAml(uri);
  if (!uri) return;
  const res = await run(['plan', uri.fsPath], path.dirname(uri.fsPath));
  if (notFound(res)) return;
  if (res.code !== 0 && !res.stdout) {
    output.append(res.stderr); output.show(); return;
  }
  const doc = await vscode.workspace.openTextDocument({ language: 'json', content: res.stdout });
  vscode.window.showTextDocument(doc, { preview: true, viewColumn: vscode.ViewColumn.Beside });
}

async function generate(uri, target) {
  uri = await targetAml(uri);
  if (!uri) return;
  const base = path.basename(uri.fsPath, path.extname(uri.fsPath));
  const outDir = path.join(path.dirname(uri.fsPath), 'out', `${base}-${target}`);
  const args = ['generate', '--target', target, uri.fsPath, '-o', outDir];
  if (target === '4diac') {
    const profile = await vscode.window.showQuickPick(['forte-sim', 'raspberrypi-gpiochip'], {
      title: 'Target profile', placeHolder: cfg().get('defaultProfile'),
    });
    if (!profile) return;
    args.push('--profile', profile);
  }
  await vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: `Generating ${target} project…` },
    async () => {
      const res = await run(args, path.dirname(uri.fsPath));
      if (notFound(res)) return;
      output.appendLine(`$ amlbridge ${args.join(' ')}`);
      output.append(res.stdout + res.stderr);
      if (res.code === 0) {
        const c = await vscode.window.showInformationMessage(`Generated ${target} project in ${path.relative(path.dirname(uri.fsPath), outDir)}`, 'Reveal');
        if (c) vscode.commands.executeCommand('revealInExplorer', vscode.Uri.file(outDir));
      } else {
        output.show();
        vscode.window.showErrorMessage(`amlbridge generate failed (exit ${res.code}). See the AML output.`);
      }
    }
  );
}

async function forteTest() {
  const forte = cfg().get('forteSource');
  if (!forte) {
    const c = await vscode.window.showWarningMessage('Set "amlbridge.forteSource" to a 4diac FORTE 3.3 checkout first.', 'Open settings');
    if (c) vscode.commands.executeCommand('workbench.action.openSettings', 'amlbridge.forteSource');
    return;
  }
  const folder = vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders[0];
  const task = new vscode.Task(
    { type: 'shell', task: 'forte-test' }, folder || vscode.TaskScope.Workspace, 'Headless FORTE test', 'amlbridge',
    new vscode.ShellExecution('pytest -m forte', { env: { AMLBRIDGE_FORTE_SRC: forte } })
  );
  vscode.tasks.executeTask(task);
}

const NEW_BASELINE = `<?xml version="1.0" encoding="utf-8"?>
<CAEXFile FileName="\${1:plant}.aml" SchemaVersion="3.0" xmlns="http://www.dke.de/CAEX">
\t<SuperiorStandardVersion>AutomationML 2.10</SuperiorStandardVersion>
\t<SourceDocumentInformation OriginName="AML Workbench" OriginID="aml-workbench" OriginVersion="0.0.1" LastWritingDateTime="\${CURRENT_YEAR}-\${CURRENT_MONTH}-\${CURRENT_DATE}T00:00:00Z" />
\t<InstanceHierarchy Name="APC Instance Hierarchy">
\t\t<InternalElement Name="\${2:Station}" ID="\${UUID}">
\t\t\t$0
\t\t</InternalElement>
\t</InstanceHierarchy>
</CAEXFile>
`;

async function newBaseline() {
  const doc = await vscode.workspace.openTextDocument({ language: 'aml', content: '' });
  const ed = await vscode.window.showTextDocument(doc);
  ed.insertSnippet(new vscode.SnippetString(NEW_BASELINE));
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
  amltFeatures = amltExt.register(context, { run, cfg, diagnostics, output, notFound, SEVERITY, caex });
  canvasExt.register(context);

  context.subscriptions.push(
    diagnostics, output, status,
    vscode.commands.registerCommand('amlbridge.validate', async (uri) => {
      uri = await targetAml(uri);
      if (uri) validate(await vscode.workspace.openTextDocument(uri), { reveal: true });
    }),
    vscode.commands.registerCommand('amlbridge.plan', showPlan),
    vscode.commands.registerCommand('amlbridge.generate4diac', (uri) => generate(uri, '4diac')),
    vscode.commands.registerCommand('amlbridge.generatePlcopen', () =>
      vscode.window.showInformationMessage('The IEC 61131-3 generator (PLCopen XML for truST) is not in amlbridge yet. This command is a placeholder.')),
    vscode.commands.registerCommand('amlbridge.forteTest', forteTest),
    vscode.commands.registerCommand('amlbridge.newBaseline', newBaseline),
    vscode.languages.registerDocumentSymbolProvider({ language: 'aml' }, new OutlineProvider()),
    vscode.languages.registerHoverProvider({ language: 'aml' }, new IdHover()),
    vscode.workspace.onDidOpenTextDocument((d) => cfg().get('validateOnSave') && validate(d)),
    vscode.workspace.onDidSaveTextDocument((d) => cfg().get('validateOnSave') && validate(d)),
    vscode.workspace.onDidCloseTextDocument((d) => diagnostics.delete(d.uri))
  );
  vscode.workspace.textDocuments.forEach((d) => cfg().get('validateOnSave') && validate(d));
}

function deactivate() {}

module.exports = { activate, deactivate };
