// Model changes panel: the parts that do not need the editor.
'use strict';
const assert = require('assert');
const Module = require('module');

const load = Module._load;
Module._load = function (req, ...rest) { return req === 'vscode' ? {} : load.call(this, req, ...rest); };
const { parseLog, groupChanges, sideLabel } = require('../versions-ext');
Module._load = load;

const log = 'a1b2c3d4e5\ta1b2c3d\t2026-12-04\tDavid\tRename PN_1\tand more\n0f0f0f0f\t0f0f0f0\t2026-12-03\tDavid\t\n';
assert.deepStrictEqual(parseLog(log), [
  { hash: 'a1b2c3d4e5', label: 'Rename PN_1\tand more', description: 'a1b2c3d · 2026-12-04 · David' },
  { hash: '0f0f0f0f', label: '(no message)', description: '0f0f0f0 · 2026-12-03 · David' },
]);

const groups = groupChanges([
  { op: 'changed', group: 'Line/Cell1/Outfeed' }, { op: 'added', group: 'Line/Cell1' },
  { op: 'changed', group: '' }, { op: 'renamed', group: 'Line/Cell1' },
]);
assert.deepStrictEqual(groups.map(([g, items]) => [g, items.length]), [['Line/Cell1', 2], ['Line/Cell1/Outfeed', 1], ['', 1]]);

assert.strictEqual(sideLabel('HEAD:/work/station.aml'), 'HEAD');
assert.strictEqual(sideLabel('/work/station.aml'), 'station.aml');
assert.strictEqual(sideLabel('C:\\work\\station.aml'), 'station.aml');
console.log('versions: ok');
