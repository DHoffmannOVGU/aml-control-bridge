'use strict';
// Editing an .aml file as AMLT text: the file system behind the text view, driven with the
// real amlbridge CLI and just enough of the VS Code API. Skipped when amlbridge is not installed.
const assert = require('assert');
const cp = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const Module = require('module');

const AMLBRIDGE = process.env.AMLBRIDGE || 'amlbridge';
if (cp.spawnSync(AMLBRIDGE, ['--version']).status !== 0) {
  console.log('aml view tests skipped (amlbridge not found)');
  process.exit(0);
}

class Uri {
  constructor(scheme, p) { this.scheme = scheme; this.path = p; }
  static file(p) { return new Uri('file', p); }
  with(o) { return new Uri(o.scheme || this.scheme, o.path || this.path); }
  get fsPath() { return this.path; }
  toString() { return `${this.scheme}://${this.path}`; }
}
class FsError extends Error {}
const warnings = [];
const vscode = {
  Uri,
  EventEmitter: class { constructor() { this.event = () => ({ dispose() {} }); } fire() {} },
  FileType: { File: 1 },
  FilePermission: { Readonly: 1 },
  FileChangeType: { Changed: 1, Created: 2, Deleted: 3 },
  FileSystemError: {
    FileNotFound: (m) => new FsError(`not found: ${m}`), Unavailable: (m) => new FsError(m), NoPermissions: (m) => new FsError(m),
  },
  window: { showWarningMessage: (m) => { warnings.push(m); return Promise.resolve(undefined); } },
};
const load = Module._load;
Module._load = function (req, ...rest) { return req === 'vscode' ? vscode : load.call(this, req, ...rest); };
const view = require('../aml-view-ext');
const { createRunner } = require('../amlbridge-cmd');
Module._load = load;

const run = createRunner(() => ({ get: (k) => (k === 'path' ? AMLBRIDGE : undefined) })).run;
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'aml-view-'));
const aml = path.join(dir, 'cell.aml');
const original = fs.readFileSync(path.join(__dirname, '..', '..', '..', 'tests', 'data', 'foreign-layout.aml'));
fs.writeFileSync(aml, original);

const lines = (b) => b.toString('utf8').split(/\r?\n/);
function changedLines(a, b) {
  const x = lines(a), y = lines(b);
  return y.filter((l, i) => l !== x[i]);
}

(async () => {
  const p = new view.AmlTextProvider({ run });
  const uri = view.viewUri(Uri.file(aml));
  assert.strictEqual(uri.scheme, 'aml-text');
  assert.strictEqual(uri.fsPath, aml + '.amlt');
  assert.strictEqual(view.amlUri(uri).fsPath, aml);

  // open: the text of the .aml file, and no file next to it
  const text = (await p.readFile(uri)).toString('utf8');
  assert.match(text, /Robot Robot1 exact \{/);
  assert.ok(!fs.existsSync(aml + '.amlt') && !fs.existsSync(path.join(dir, 'cell.amlt')));
  assert.strictEqual(p.stat(uri).permissions, undefined);

  // save unchanged: the .aml file keeps every byte
  await p.writeFile(uri, Buffer.from(text));
  assert.ok(fs.readFileSync(aml).equals(original));

  // save one change: one line of the .aml file changes, in the file's own layout (CRLF, BOM)
  const edited = text.replace('= 12.5', '= 15');
  await p.writeFile(uri, Buffer.from(edited));
  const now = fs.readFileSync(aml);
  assert.deepStrictEqual(changedLines(original, now), ['        <Value>15</Value>']);
  assert.ok(now.slice(0, 3).equals(Buffer.from([0xef, 0xbb, 0xbf])));
  // reading again gives the text as typed (not a fresh conversion)
  assert.strictEqual((await p.readFile(uri)).toString('utf8'), edited);

  // a text with errors is not saved, and the .aml file stays as it was
  await assert.rejects(p.writeFile(uri, Buffer.from(edited.replace('Robot Robot1', 'Robot Robot1 {{'))), /text has errors.*line \d+/);
  assert.ok(fs.readFileSync(aml).equals(now));

  // part files are refused: an .aml file is one file
  await assert.rejects(p.writeFile(uri, Buffer.from(edited.replace('element Conveyor1 {', 'element Conveyor1 from "conveyor.amlt"\nelement X {'))), /one file/);

  // a change on disk from elsewhere is not overwritten
  fs.writeFileSync(aml, Buffer.concat([now, Buffer.from('\r\n')]));
  await assert.rejects(p.writeFile(uri, Buffer.from(edited.replace('= 15', '= 16'))), /changed on disk/);
  // after reading again, it is fine
  await p.readFile(uri);
  await p.writeFile(uri, Buffer.from(edited.replace('= 15', '= 16')));
  assert.ok(lines(fs.readFileSync(aml)).includes('        <Value>16</Value>'));

  // diagram positions: the layout block of the text is saved as DiagramPosition attributes
  const L = require('../amlt-layout');
  const cur = (await p.readFile(uri)).toString('utf8');
  const placed = L.write(cur, { 'Cell/Robot1': { x: 40, y: 60 }, 'class:CellComponents/Robot': { x: 10, y: 20 } }, L.VIEW_HEADER);
  await p.writeFile(uri, Buffer.from(placed));
  const withPos = fs.readFileSync(aml, 'utf8');
  assert.match(withPos, /<Attribute Name="DiagramPosition" RefAttributeType="AMLWorkbenchAttributeTypeLib\/DiagramPosition">/);
  assert.match(withPos, /<AttributeTypeLib Name="AMLWorkbenchAttributeTypeLib">/);
  assert.ok(!/Diagram positions \(AML Diagram\)/.test(withPos), 'the header comment must not go into the XML');
  // a fresh read (another session) shows the positions as the layout block, not as attributes
  const p2 = new view.AmlTextProvider({ run });
  const again = (await p2.readFile(uri)).toString('utf8');
  assert.deepStrictEqual(L.read(again), { 'Cell/Robot1': { x: 40, y: 60 }, 'class:CellComponents/Robot': { x: 10, y: 20 } });
  assert.ok(!/DiagramPosition/.test(again.replace(L.VIEW_HEADER, '')));
  // moving one element changes one value in the .aml file
  await p2.writeFile(uri, Buffer.from(L.write(again, { 'Cell/Robot1': { x: 41, y: 60 }, 'class:CellComponents/Robot': { x: 10, y: 20 } }, L.VIEW_HEADER)));
  assert.deepStrictEqual(changedLines(Buffer.from(withPos), fs.readFileSync(aml)), ['          <Value>41</Value>']);
  // "Arrange" (no positions) takes the attributes and the library out again
  const before = (await p2.readFile(uri)).toString('utf8');
  await p2.writeFile(uri, Buffer.from(L.write(before, {})));
  assert.ok(!/DiagramPosition|AMLWorkbenchAttributeTypeLib/.test(fs.readFileSync(aml, 'utf8')));

  // an .amlx container: the text is its root document; saving writes that part only
  const amlx = path.join(dir, 'plant.amlx');
  fs.copyFileSync(path.join(__dirname, 'plant.amlx'), amlx);
  const xuri = view.viewUri(Uri.file(amlx));
  assert.strictEqual(xuri.fsPath, amlx + '.amlt');
  const xt = (await p.readFile(xuri)).toString('utf8');
  assert.match(xt, /element "Förderband"/);
  await p.writeFile(xuri, Buffer.from(xt.replace('element "Förderband"', 'element "Förderband" { Length: double = 4 unit "m" }')));
  const parts = cp.execFileSync(AMLBRIDGE, ['amlx', amlx], { encoding: 'utf8' });
  assert.match(parts, /lib\/Devices\.aml {2}136 bytes/);
  assert.match(parts, /geometry\/cell\.dae {2}400 bytes/);
  assert.match(cp.execFileSync(AMLBRIDGE, ['text', amlx], { encoding: 'utf8' }), /Length: double = 4 unit "m"/);

  assert.strictEqual(view.firstError(`${aml}.amlt:12:5: error: expected '}'`, aml + '.amlt'), "line 12: expected '}'");
  console.log('aml view: ok');
})().catch((e) => { console.error(e); process.exit(1); });
