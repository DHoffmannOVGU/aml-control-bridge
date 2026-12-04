// Pure helpers of the AML Libraries view (no VS Code needed).
'use strict';
const assert = require('assert');
const cp = require('child_process');
const path = require('path');
const lib = require('../libraries-ext');

const sample = {
  name: 'AutomationMLCSRoleClassLib', origin: 'standard library', version: '2.3.1', status: 'unverified',
  source: 'copy', licence: 'not verified',
  classes: [
    { name: 'ControlEquipment', path: 'AutomationMLCSRoleClassLib/ControlEquipment', kind: 'roles', parent: null },
    { name: 'Sensor', path: 'AutomationMLCSRoleClassLib/ControlEquipment/Sensor', kind: 'roles', parent: 'AutomationMLCSRoleClassLib/ControlEquipment' },
    { name: 'Actuator', path: 'AutomationMLCSRoleClassLib/ControlEquipment/Actuator', kind: 'roles', parent: 'AutomationMLCSRoleClassLib/ControlEquipment' },
  ],
  attributeTypes: [],
};

// groups
assert.strictEqual(lib.groupOf({ origin: 'standard library' }), 'standard');
assert.strictEqual(lib.groupOf({ origin: 'pack control' }), 'pack');
assert.strictEqual(lib.groupOf({ origin: 'your library folder' }), 'user');
assert.strictEqual(lib.groupOf({ origin: '/home/x/libs/DeviceLib.amlt' }), 'project');

// class tree follows parent paths
const tree = lib.classTree(sample);
assert.deepStrictEqual(tree.map((n) => n.cls.name), ['ControlEquipment']);
assert.deepStrictEqual(tree[0].children.map((n) => n.cls.name), ['Sensor', 'Actuator']);

// import line uses the library name only
assert.strictEqual(lib.importLine(sample.classes[1]), 'from AutomationMLCSRoleClassLib import Sensor');

// finding a class or attribute type in AMLT text
const text = 'roleclasslib X {\n  roleclass ControlEquipment {\n    roleclass Sensor : ControlEquipment\n  }\n  <AttributeType> (Name = "Direction")\n}';
assert.strictEqual(lib.findLine(text, { name: 'Sensor' }), 2);
assert.strictEqual(lib.findLine(text, { name: 'Direction' }), 4);
assert.strictEqual(lib.findLine(text, { name: 'Nope' }), 0);

// unverified copies say so
assert.ok(/not verified yet/.test(lib.libraryTooltip(sample)));

// against the real amlbridge, when it is installed: every standard library lands in a group
const py = process.env.AMLBRIDGE_PYTHON;
if (py) {
  const out = cp.execFileSync(py, ['-m', 'amlbridge', 'libs', '--json'], { cwd: path.join(__dirname, '..', '..', '..') });
  const libs = JSON.parse(out);
  const std = libs.filter((l) => lib.groupOf(l) === 'standard');
  assert.ok(std.some((l) => l.name === 'AutomationMLBaseAttributeTypeLib' && l.attributeTypes.length && l.licence === 'MIT'));
  for (const l of std) lib.classTree(l); // no throw
}
console.log('libraries: ok');
