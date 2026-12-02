'use strict';
// "AML: Simulate" - opens the conveyor simulation for an .aml / .amlt file beside the editor.
// The plant and the build plan come from amlbridge (simulate --plant, plan). "Live on truST"
// starts `amlbridge simulate --stream`, which generates the control project from the same
// file, builds and runs it on truST and streams one frame per tick; button presses and box
// moves go back on its stdin. "Browser preview" runs the same logic in the webview.
// SPDX-License-Identifier: MIT
const vscode = require('vscode');
const cp = require('child_process');
const path = require('path');
const readline = require('readline');

function register(context, core) {
  const { run, cfg, output, notFound, targetAml } = core;

  async function simulate(uri) {
    uri = await targetAml(uri);
    if (!uri) return;
    const file = uri.fsPath;
    const cwd = path.dirname(file);
    const [plantRes, planRes] = await Promise.all([run(['simulate', file, '--plant'], cwd), run(['plan', file], cwd)]);
    if (notFound(plantRes)) return;
    if (plantRes.code !== 0) {
      output.append(plantRes.stdout + plantRes.stderr); output.show();
      vscode.window.showErrorMessage('This file has no plant the simulator understands (belt, motor, light barriers, product). See the AML output.');
      return;
    }
    const plant = JSON.parse(plantRes.stdout);
    let plan = null;
    try { plan = planRes.code === 0 ? JSON.parse(planRes.stdout) : null; } catch (e) { plan = null; }

    const media = vscode.Uri.joinPath(context.extensionUri, 'media', 'sim');
    const panel = vscode.window.createWebviewPanel('amlControl.simulation', `Simulation: ${path.basename(file)}`,
      vscode.ViewColumn.Beside, { enableScripts: true, retainContextWhenHidden: true, localResourceRoots: [media] });
    panel.webview.html = html(panel.webview, media);

    let proc = null;
    const post = (m) => panel.webview.postMessage(m);
    function startLive() {
      if (proc) return;
      const exe = cfg().get('path');
      proc = cp.spawn(exe, ['simulate', file, '--stream'], { cwd });
      post({ type: 'log', message: 'Generating the control code and starting truST…' });
      readline.createInterface({ input: proc.stdout }).on('line', (line) => {
        let m;
        try { m = JSON.parse(line); } catch (e) { return; }
        if (m.type === 'frame') post({ type: 'frame', frame: m });
        else if (m.type === 'log') { output.appendLine(`[simulate] ${m.message}`); post({ type: 'log', message: m.message }); }
        else if (m.type === 'plant') post({ type: 'log', message: 'Live: truST is running the generated code' });
      });
      proc.stderr.on('data', (d) => output.append(d.toString()));
      proc.on('exit', (code) => {
        proc = null;
        post({ type: 'log', message: code ? `truST run ended (exit ${code}); see the AML output` : 'truST run ended' });
      });
      proc.on('error', (e) => { proc = null; post({ type: 'log', message: `Could not start amlbridge: ${e.message}` }); });
    }
    function stopLive() {
      if (!proc) return;
      try { proc.stdin.write(JSON.stringify({ cmd: 'stop' }) + '\n'); } catch (e) { /* gone */ }
      const p = proc;
      setTimeout(() => { if (p.exitCode === null) p.kill(); }, 5000);
    }
    panel.onDidDispose(stopLive);
    panel.webview.onDidReceiveMessage((m) => {
      if (m.type === 'ready') post({ type: 'init', plant, plan, live: true });
      else if (m.type === 'live') (m.on ? startLive : stopLive)();
      else if (m.type === 'cmd' && proc) proc.stdin.write(JSON.stringify(m.cmd) + '\n');
    });
  }

  function html(webview, media) {
    const u = (f) => webview.asWebviewUri(vscode.Uri.joinPath(media, f));
    const nonce = [...Array(32)].map(() => Math.random().toString(36)[2]).join('');
    return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}';">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${u('view.css')}">
<style>html,body{margin:0;padding:0;height:100%;overflow:hidden}#sim{height:100vh}</style>
</head><body><div id="sim"></div>
<script nonce="${nonce}" src="${u('engine.js')}"></script>
<script nonce="${nonce}" src="${u('view.js')}"></script>
<script nonce="${nonce}" src="${u('main.js')}"></script>
</body></html>`;
  }

  context.subscriptions.push(vscode.commands.registerCommand('amlbridge.simulate', simulate));
}

module.exports = { register };
