// Starter examples: every example listed in a package.json exists, opens a real file, and
// copying it leaves an existing (maybe changed) copy alone.
'use strict';
const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { collect, copyExample, examplesRoot } = require('../examples-ext');
const { bundleExamples } = require('../tools/bundle-examples.cjs');

const editors = path.join(__dirname, '..', '..');
const ext = (name) => ({ extensionPath: path.join(editors, name), packageJSON: require(path.join(editors, name, 'package.json')) });
const exts = [ext('aml-workbench'), ext('aml-control')];
assert.deepStrictEqual(collect([exts[1], exts[0]]).map((e) => e.id)[0], 'packaging-cell'); // core first, whatever the load order

const all = collect(exts);
const ids = all.map((e) => e.id);
assert.deepStrictEqual(ids, ['packaging-cell', 'gearbox-ppr', 'calculations', 'typed-aml', 'sorting-station', 'split-station']);
for (const e of all) {
  assert.ok(fs.existsSync(path.join(e.dir, e.open)), e.id);
  assert.ok(e.title && e.description, e.id);
}
// the core's examples are not about control; the control pack brings its own
assert.ok(all.filter((e) => e.pack.startsWith('AML Workbench')).every((e) => !/AR APC/.test(e.title)));

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'aml-examples-'));
try {
  const ppr = all.find((e) => e.id === 'gearbox-ppr');
  let r = copyExample(ppr, path.join(tmp, 'AML Examples'));
  assert.ok(r.created);
  const file = path.join(r.folder, ppr.open);
  assert.ok(fs.existsSync(file));
  fs.writeFileSync(file, '// changed by the user\n');
  r = copyExample(ppr, path.join(tmp, 'AML Examples'));
  assert.ok(!r.created);
  assert.strictEqual(fs.readFileSync(file, 'utf8'), '// changed by the user\n');

  // packaged layout: examples/<id> inside the extension wins over the repository folder
  const dest = path.join(tmp, 'plugin');
  fs.mkdirSync(dest);
  assert.deepStrictEqual(bundleExamples(exts[0].extensionPath, dest), ['packaging-cell', 'gearbox-ppr', 'calculations', 'typed-aml']);
  const packaged = collect([{ extensionPath: dest, packageJSON: exts[0].packageJSON }]);
  assert.strictEqual(packaged.length, 4);
  assert.ok(packaged.every((e) => e.dir.startsWith(path.join(dest, 'examples'))));
  assert.ok(fs.existsSync(path.join(dest, 'examples', 'typed-aml', 'libs', 'DeviceLib.amlt')));
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}

assert.strictEqual(examplesRoot(''), path.join(os.homedir(), 'AML Examples'));
assert.strictEqual(examplesRoot('~/x'), path.join(os.homedir(), 'x'));
console.log('examples ok');
