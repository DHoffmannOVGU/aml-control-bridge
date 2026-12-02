// node test/model.test.js [station.aml] — exercises every diagram operation and writes the results.
'use strict';
const fs = require('fs'), path = require('path'), assert = require('assert');
const M = require('../media/canvas/model.js');
const file = process.argv[2] || path.join(__dirname, 'canvas-station.aml');
const outDir = process.argv[3] || path.join(__dirname, 'out');
fs.mkdirSync(outDir, { recursive: true });
let text = fs.readFileSync(file, 'utf8');
const original = text;
let m = M.read(text);
console.log(`tags ${m.tags.length}, types ${m.types.length}, components ${m.components.length}, wiring ${m.wiring.length}, devices ${m.hardware.length}, sequences ${m.sequences.length}`);
assert.strictEqual(m.tags.length, 20);
assert.strictEqual(m.components.length, 5);
assert.strictEqual(m.wiring.length, 24);
assert.strictEqual(m.sequences[0].steps.length, 4);
assert.strictEqual(m.sequences[0].transitions.length, 5);
const mods = m.hardware[0].items.filter((i) => i.channels.length);
assert.deepStrictEqual(mods.map((x) => x.channels.length), [16, 16]);
assert.strictEqual(mods[0].channels.filter((c) => c.tag).length, 12);

function apply(label, r) {
  const before = text;
  text = M.applyEdits(text, r.edits);
  m = M.read(text);
  const changed = before.split('\n').length - text.split('\n').length;
  console.log(`ok  ${label}: ${r.summary} (${r.edits.length} edit(s), ${-changed >= 0 ? '+' : ''}${-changed} lines)`);
  return r;
}
const c = (name) => m.components.find((x) => x.name === name);
const tag = (name) => m.tags.find((x) => x.name === name);
const tt = (name) => tag(name).key;

// 1. errors are user-facing, not crashes
assert.throws(() => M.ops.connect(m, c('Operation').id + ':Running', c('Sorter').id + ':Enable'), /already connected/);
assert.throws(() => M.ops.connect(m, tt('S3_Reset'), c('Sorter').id + ':Enable'), /already has a driver/);
assert.throws(() => M.ops.connect(m, tt('S3_Reset'), tt('K2_Horn')), /Tags cannot/);
// 2. add a component from the type library, wire it (sink given first: direction is normalised)
const add = apply('addComponent', M.ops.addComponent(m, 'SortingStationComponents/StartStop'));
assert.ok(c('StartStop'));
apply('connect', M.ops.connect(m, c('StartStop').id + ':Start', tt('S3_Reset')));
apply('connect', M.ops.connect(m, tt('K2_Horn'), c('StartStop').id + ':Lamp'));
apply('connect', M.ops.connect(m, tt('S2_Stop'), c('StartStop').id + ':Stop'));
assert.throws(() => M.ops.connect(m, c('StartStop').id + ':Running', tt('H1_Green')), /already written/);
const horn = m.wiring.find((l) => l.b.kind === 'tag' && l.b.tag.name === 'K2_Horn');
assert.strictEqual(horn.a.label, 'StartStop.Lamp');
apply('rename', M.ops.rename(m, add.newId, 'HornLogic'));
assert.ok(m.links.some((l) => l.name === 'Link HornLogic.Lamp -> Tag:K2_Horn'));
fs.writeFileSync(path.join(outDir, '1-wiring.aml'), text);
// 3. hardware: move S3_Reset from DI 8 to DI 12, and put Y2_Blower on DO 8
const di = m.hardware[0].items.find((i) => i.name.startsWith('DI') && i.channels.length);
const dq = m.hardware[0].items.find((i) => i.name.startsWith('DQ') && i.channels.length);
apply('assignChannel', M.ops.assignChannel(m, di.channels[12].ref, tt('S3_Reset')));
apply('assignChannel', M.ops.assignChannel(m, dq.channels[8].ref, tt('Y2_Blower')));
assert.strictEqual(tag('S3_Reset').channel.number, 12);
assert.strictEqual(tag('Y2_Blower').channel.number, 8);
fs.writeFileSync(path.join(outDir, '2-hardware.aml'), text);
// 4. sequence: add a Count step between Push and Return
let seq = () => m.sequences[0];
const st = (n) => seq().steps.find((s) => s.name === n);
const tr = (n) => seq().transitions.find((s) => s.name === n);
const ns = apply('addStep', M.ops.addStep(m, seq().id, st('Push').id));
apply('rename', M.ops.rename(m, st(ns.newName).id, 'Count'));
apply('setAction', M.ops.setAction(m, st('Count').id, 'SortedCount := SortedCount + 1;\nPusherExtend := FALSE;'));
apply('addTransition', M.ops.addTransition(m, seq().id, 'Count', 'Return'));
apply('setCondition', M.ops.setCondition(m, seq().transitions.find((t) => t.from === 'Count').id, 'NOT PusherExtended'));
apply('rename', M.ops.rename(m, st('Return').id, 'Retract'));
assert.strictEqual(tr('T5_Return_Idle').from, 'Retract');
assert.strictEqual(seq().transitions.find((t) => t.from === 'Count').to, 'Retract');
apply('setCondition', M.ops.setCondition(m, tr('T4_Push_Return').id, 'PusherExtended'));
// re-route T4 to Count by deleting and recreating it
apply('deleteSeqElement', M.ops.deleteSeqElement(m, seq().id, tr('T4_Push_Return').id));
apply('addTransition', M.ops.addTransition(m, seq().id, 'Push', 'Count'));
apply('setCondition', M.ops.setCondition(m, seq().transitions.find((t) => t.from === 'Push').id, 'PusherExtended'));
assert.strictEqual(seq().steps.length, 5);
fs.writeFileSync(path.join(outDir, '3-sequence.aml'), text);
// 5. undo-ish: delete the added component removes its links
apply('deleteComponent', M.ops.deleteComponent(m, c('HornLogic').id));
assert.strictEqual(m.components.length, 5);
assert.strictEqual(m.wiring.length, 24);
fs.writeFileSync(path.join(outDir, '4-deleted.aml'), text);
console.log('all model tests passed');
