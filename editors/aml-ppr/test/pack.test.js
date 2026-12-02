'use strict';
// Checks the pack against a small stand-in for the vscode API (like editors/aml-control),
// and checks that the view's engine replays the Python simulator exactly on the example
// traces in packs/ppr/tests/traces (written by the Python tests).
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const Module = require('module');

const commands = new Map();
const validators = [];
const vscode = {
  Range: class {}, ViewColumn: { Beside: 2, One: 1 }, Uri: { joinPath: () => ({}) },
  workspace: { onDidSaveTextDocument: () => ({ dispose() {} }) },
  window: {},
  commands: { registerCommand: (id, fn) => { assert(!commands.has(id), `command ${id} registered twice`); commands.set(id, fn); return {}; } },
  extensions: { getExtension: () => ({ isActive: true, exports: { apiVersion: 1, registerValidator: (v) => { validators.push(v); return {}; } } }) },
};
const load = Module._load;
Module._load = function (req, ...rest) { return req === 'vscode' ? vscode : load.call(this, req, ...rest); };

const pack = require('../extension.js');
const Engine = require('../media/flow/engine.js');

(async () => {
  await pack.activate({ subscriptions: [], extensionUri: {} });
  // manifest and code agree
  const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
  const declared = manifest.contributes.commands.map((c) => c.command).sort();
  assert.deepStrictEqual([...commands.keys()].sort(), declared);
  assert.strictEqual(validators.length, 1);
  assert.deepStrictEqual(validators[0].args('m.amlt'), ['flow', 'check', 'm.amlt']);
  const core = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'aml-workbench', 'package.json'), 'utf8'));
  const coreCmds = new Set(core.contributes.commands.map((c) => c.command));
  declared.forEach((c) => assert(!coreCmds.has(c), `${c} clashes with the core`));

  // reveal finds elements in AMLT and XML
  assert(pack.findElement('  Drilling Drill { }', { name: 'Drill' }) === 11);
  assert(pack.findElement('<InternalElement Name="Drill" ID="x">', { name: 'Drill' }) > 0);

  // engine parity with the Python simulator
  const dir = path.join(__dirname, '..', '..', '..', 'packs', 'ppr', 'tests', 'traces');
  const files = fs.readdirSync(dir).filter((f) => f.endsWith('.json'));
  assert(files.length >= 3, 'expected example traces');
  for (const f of files) {
    const { net, until, result } = JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'));
    const js = Engine.simulate(net, { until });
    assert.deepStrictEqual(js.events, result.events, `${f}: events differ`);
    assert.deepStrictEqual(js.final, result.final, `${f}: final stock differs`);
    assert.strictEqual(js.outcome, result.outcome, `${f}: outcome differs`);
    assert.deepStrictEqual(js.waiting, result.waiting, `${f}: waiting differs`);
    for (const k of Object.keys(result.utilisation)) assert(Math.abs(js.utilisation[k] - result.utilisation[k]) < 1e-3, `${f}: utilisation ${k}`);
  }
  console.log(`aml-ppr: pack contract ok, engine matches Python on ${files.length} traces`);
})().catch((e) => { console.error(e); process.exit(1); });
