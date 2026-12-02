'use strict';
// AML Control: the control domain pack for AML Workbench. It plugs into the core
// extension through the API the core returns from activate() and adds the AR APC check,
// the build plan, the 4diac / IEC 61131-3 generators and the headless FORTE test. It
// needs the amlbridge control pack on the Python side (pip install packs/control).
// SPDX-License-Identifier: MIT
const vscode = require('vscode');
const path = require('path');

const CORE_ID = 'amlbridge.aml-workbench';

async function coreApi() {
  const ext = vscode.extensions.getExtension(CORE_ID);
  if (!ext) throw new Error('AML Control needs the AML Workbench extension.');
  const api = ext.isActive ? ext.exports : await ext.activate();
  if (!api || api.apiVersion !== 1) throw new Error('AML Control needs AML Workbench with pack API version 1.');
  return api;
}

function commands(core) {
  const { run, cfg, output, notFound, targetAml } = core;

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

  async function newBaseline() {
    const doc = await vscode.workspace.openTextDocument({ language: 'aml', content: '' });
    const ed = await vscode.window.showTextDocument(doc);
    ed.insertSnippet(new vscode.SnippetString(NEW_BASELINE));
  }

  return {
    'amlbridge.plan': showPlan,
    'amlbridge.generate4diac': (uri) => generate(uri, '4diac'),
    'amlbridge.generatePlcopen': (uri) => generate(uri, 'trust'),
    'amlbridge.forteTest': forteTest,
    'amlbridge.newBaseline': newBaseline,
  };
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

async function activate(context) {
  const core = await coreApi();
  // The AR APC check runs on open and save next to the core's own checks.
  context.subscriptions.push(core.registerValidator({ name: 'control', source: 'amlbridge', args: (file) => ['validate', file] }));
  for (const [id, fn] of Object.entries(commands(core))) {
    context.subscriptions.push(vscode.commands.registerCommand(id, fn));
  }
  require('./simulate').register(context, core);
}

function deactivate() {}

module.exports = { activate, deactivate };
