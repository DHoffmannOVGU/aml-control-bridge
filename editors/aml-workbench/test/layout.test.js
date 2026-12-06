'use strict';
// The AML Diagram's layout block in AMLT text (amlt-layout.js).
const assert = require('assert');
const L = require('../amlt-layout');

const model = 'caex 3.0 file "x.aml"\n\ninstances P {\n  Resource A\n}\n';
const withIds = model + '\n// Element IDs, keyed by path. Kept here so the model above stays readable.\nids {\n  P/A = "u"\n}\n';

// written at the end, after the ids table; read back the same
const t1 = L.write(withIds, { 'P/A': { x: 10.4, y: -20 }, 'class:Lib/C "q"': { x: 1, y: 2 } });
assert.ok(t1.startsWith(withIds));
assert.ok(t1.endsWith('layout {\n  "P/A" = 10, -20\n  class "Lib/C \\"q\\"" = 1, 2\n}\n'), t1);
assert.deepStrictEqual(L.read(t1), { 'P/A': { x: 10, y: -20 }, 'class:Lib/C "q"': { x: 1, y: 2 } });

// replaced in place, not duplicated; no entries removes the block and its header
const t2 = L.write(t1, { 'P/A': { x: 5, y: 5 } });
assert.strictEqual((t2.match(/layout \{/g) || []).length, 1);
assert.strictEqual((t2.match(/Diagram positions/g) || []).length, 1);
assert.deepStrictEqual(L.read(t2), { 'P/A': { x: 5, y: 5 } });
assert.strictEqual(L.write(t2, {}), withIds);
assert.strictEqual(L.write(model, {}), model);
assert.deepStrictEqual(L.read(model), {});

// the text of an .aml file: its own header line, recognised and removed like ours
const v1 = L.write(withIds, { 'P/A': { x: 1, y: 2 } }, L.VIEW_HEADER);
assert.ok(v1.includes(L.VIEW_HEADER + '\nlayout {'));
assert.strictEqual(L.write(v1, {}), withIds);
assert.strictEqual((L.write(v1, { 'P/A': { x: 3, y: 4 } }, L.VIEW_HEADER).match(/Diagram positions/g) || []).length, 1);

console.log('layout: ok');
