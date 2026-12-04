'use strict';
// AMLT completion and the unknown-type quick fixes (amlt-complete.js), without VS Code.
const assert = require('assert');
const c = require('../amlt-complete');

const CAT = [
  { name: 'AutomationMLCSRoleClassLib', origin: 'standard library', classes: [{ name: 'Sensor', kind: 'roles' }, { name: 'Actuator', kind: 'roles' }] },
  { name: 'AutomationMLInterfaceClassLib', origin: 'standard library', classes: [{ name: 'SignalInterface', kind: 'interfaces' }] },
];
const TEXT = `caex 3.0 file "x.aml"

from AutomationMLCSRoleClassLib import Sensor

unitclasslib MyClasses {
  unitclass LightBarrier {
    supports Sensor
    // a { brace in a comment
    Label: string = "not a { brace"
  }
}

instances Cell {
  `;

// where the cursor is
assert.deepStrictEqual(c.context('from Auto', ''), { kind: 'library', prefix: 'Auto' });
assert.deepStrictEqual(c.context('from AutomationMLCSRoleClassLib import Sensor, Ac', ''),
  { kind: 'import', lib: 'AutomationMLCSRoleClassLib', only: null, prefix: 'Ac' });
assert.strictEqual(c.context('from MyClasses import units Li', '').only, 'units');
assert.strictEqual(c.context('    supports ', '').kind, 'supports');
const st = c.context('  ', TEXT);
assert.strictEqual(st.kind, 'statement');
assert.strictEqual(st.block, 'instances');
assert.strictEqual(c.context('', 'caex 3.0 file "x.aml"\n').kind, 'top');
const inline = 'instances P {\n  Machine M2 { Sig';
assert.strictEqual(c.context('  Machine M2 { Sig', inline).kind, 'statement');
assert.strictEqual(c.context('  Machine M2 { Sig', inline).prefix, 'Sig');
assert.strictEqual(c.context('  Length: double = 3', inline), null);

// the file's own classes and imports
assert.deepStrictEqual(c.localClasses(TEXT), [{ name: 'LightBarrier', lib: 'MyClasses', kind: 'units' }]);
assert.deepStrictEqual([...c.imported(TEXT)], [['Sensor', 'AutomationMLCSRoleClassLib']]);

// libraries after "from", classes not imported yet after "import"
assert.deepStrictEqual(c.items(c.context('from ', ''), CAT, TEXT).map((x) => x.label),
  ['AutomationMLCSRoleClassLib', 'AutomationMLInterfaceClassLib', 'MyClasses']);
assert.deepStrictEqual(c.items(c.context('from AutomationMLCSRoleClassLib import ', ''), CAT, TEXT).map((x) => x.label), ['Actuator']);

// at the start of a statement in instances: imported first, the rest adds its import
const inst = c.items(st, CAT, TEXT);
const byName = Object.fromEntries(inst.map((x) => [x.label, x]));
assert.strictEqual(byName.Sensor.importFrom, undefined);
assert.strictEqual(byName.LightBarrier.importFrom, 'MyClasses');
assert.strictEqual(byName.LightBarrier.importKind, 'units');
assert.strictEqual(byName.Actuator.importFrom, 'AutomationMLCSRoleClassLib');
assert.ok(byName.link && byName.link.kind === 'keyword');
assert.ok(byName.LightBarrier.sort < byName.SignalInterface.sort, 'classes before interfaces in instances');

// inside a class, interfaces come first
const inClass = c.items(c.context('    ', TEXT.slice(0, TEXT.indexOf('// a {'))), CAT, TEXT);
assert.strictEqual(inClass.find((x) => x.label === 'SignalInterface').sort, '10');

// import edits: append to the import line of the same library, else a new line after the imports
const e1 = c.importEdit(TEXT, 'AutomationMLCSRoleClassLib', 'Actuator', null);
assert.deepStrictEqual(e1, { line: 2, append: ', Actuator', column: 'from AutomationMLCSRoleClassLib import Sensor'.length });
assert.deepStrictEqual(c.importEdit(TEXT, 'MyClasses', 'LightBarrier', 'units'), { line: 3, text: 'from MyClasses import units LightBarrier\n' });
assert.deepStrictEqual(c.importEdit('caex 3.0 file "a.aml"\n\ninstances P {\n}\n', 'L', 'X', null), { line: 1, text: '\nfrom L import X\n' });

// messages from amlbridge
assert.deepStrictEqual(c.importFix("unknown type 'LightBarrier': it is a class of MyClasses in this file, so import it at the top: from MyClasses import units LightBarrier"),
  { lib: 'MyClasses', kind: 'units', name: 'LightBarrier' });
assert.deepStrictEqual(c.importFix("unknown type 'SignalInterface': it is in AutomationMLInterfaceClassLib, so import it at the top: from AutomationMLInterfaceClassLib import SignalInterface"),
  { lib: 'AutomationMLInterfaceClassLib', kind: null, name: 'SignalInterface' });
assert.deepStrictEqual(c.didYouMean("unknown type 'Sensr'. Did you mean 'Sensor' or 'Sender'?"), ['Sensor', 'Sender']);

// imported class names are highlighted where they are used as types
const uses = c.typeUses(TEXT + 'Sensor S1\n  link S1.Out -> X.In "x"\n}\n', new Map([['Sensor', 'role']]));
assert.deepStrictEqual(uses.map((u) => [u.line, u.kind]), [[2, 'role'], [6, 'role'], [13, 'role']]);
assert.deepStrictEqual(c.typeUses('from L import units Machine\ninstances P { Machine M1 }\n', null).map((u) => u.kind), ['unit', 'unit']);

console.log('complete: ok');
