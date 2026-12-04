// AutomationML containers: reading parts and writing one part back without touching the others.
'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const zip = require('../amlx-zip');

// test/plant.amlx was written by Python's zipfile to a stream, so every entry has a data
// descriptor (flag bit 3); one part is stored, the others deflated.
const box = fs.readFileSync(path.join(__dirname, 'plant.amlx'));

assert.strictEqual(zip.crc32(Buffer.from('123456789')), 0xcbf43926);

const info = zip.describe(box);
assert.strictEqual(info.root, 'model/plant.aml');
const kinds = Object.fromEntries(info.parts.map((p) => [p.name, p.kind]));
assert.strictEqual(kinds['lib/Devices.aml'], 'library');
assert.strictEqual(kinds['geometry/cell.dae'], 'COLLADA');
assert.strictEqual(kinds['model/plant.aml'], 'root document');

const root = zip.read(box, 'model/plant.aml').toString('utf8');
assert.ok(root.includes('Name="Förderband"'));
assert.strictEqual(zip.read(box, 'geometry/cell.dae').toString(), '<COLLADA/>'.repeat(40));

// replace the root document: the other parts keep their stored bytes, dates and order
const edited = root.replace('Förderband', 'Förderband 2');
const out = zip.replace(box, 'model/plant.aml', Buffer.from(edited, 'utf8'));
assert.strictEqual(zip.read(out, 'model/plant.aml').toString('utf8'), edited);
const before = zip.entries(box);
const after = zip.entries(out);
assert.deepStrictEqual(after.map((e) => e.name), before.map((e) => e.name));
const raw = (z, e) => {
  const s = e.offset + 30 + z.readUInt16LE(e.offset + 26) + z.readUInt16LE(e.offset + 28);
  return z.subarray(s, s + e.csize);
};
for (let i = 0; i < before.length; i++) {
  const [b, a] = [before[i], after[i]];
  assert.strictEqual(a.method, b.method, b.name);
  assert.strictEqual(a.flags & 8, 0, 'no data descriptor after rewriting');
  if (b.name === 'model/plant.aml') {
    assert.strictEqual(a.crc, zip.crc32(Buffer.from(edited, 'utf8')));
    continue;
  }
  assert.ok(raw(out, a).equals(raw(box, b)), `${b.name} keeps its stored bytes`);
  assert.strictEqual(a.crc, b.crc);
  assert.strictEqual(a.central.readUInt32LE(12), b.central.readUInt32LE(12), `${b.name} keeps its date`);
}
// every part still inflates to what it held, and the result reads again
for (const e of after) zip.read(out, e.name);
assert.strictEqual(zip.describe(out).root, 'model/plant.aml');
// a stored part stays stored when it is the one replaced
const lib = zip.replace(box, 'lib/Devices.aml', Buffer.from('<CAEXFile/>'));
assert.strictEqual(zip.entries(lib).find((e) => e.name === 'lib/Devices.aml').method, 0);
assert.strictEqual(zip.read(lib, 'lib/Devices.aml').toString(), '<CAEXFile/>');
// a new part is added
const added = zip.replace(box, 'notes/readme.txt', Buffer.from('hi'));
assert.strictEqual(zip.read(added, 'notes/readme.txt').toString(), 'hi');
assert.strictEqual(zip.entries(added).length, before.length + 1);

// not a container
assert.throws(() => zip.describe(Buffer.from('<CAEXFile/>')), /not an AutomationML container/);

// the amlx: URIs of the editor
const Module = require('module');
const load = Module._load;
const fake = { Uri: { file: (p) => ({ path: p, fsPath: p }), from: (o) => o } };
Module._load = function (req, ...rest) { return req === 'vscode' ? fake : load.call(this, req, ...rest); };
const amlx = require('../amlx-ext');
Module._load = load;
const u = amlx.partUri('/home/me/Plant Data/plant.amlx', 'model/plant.aml');
assert.strictEqual(u.scheme, 'amlx');
assert.deepStrictEqual(amlx.split(u), { container: '/home/me/Plant Data/plant.amlx', part: 'model/plant.aml' });
assert.deepStrictEqual(amlx.fileOf(u), { file: '/home/me/Plant Data/plant.amlx', cwd: '/home/me/Plant Data' });

console.log('amlx tests passed');
