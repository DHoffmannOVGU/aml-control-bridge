'use strict';
const assert = require('assert');
const fs = require('fs');
const amlt = require('../amlt');
const file = process.argv[2];
const sample = `caex 2.15 file "x.aml"
instances "IH" {
  element A : Lib/Unit {
    Length: double = 3.5 unit "mm"
    interface P : extIf/ComponentInput { DataType = "BOOL" }
    interfaces : apcIf/Tag [DataType, Comment] {
      S1  "Bool"  "start"
      S2  "Bool"  "stop"
    }
    Body = """
      element NotAnElement
      """
  }
  element "B c" id "id-b"
  link A.P -> "B c".Q "L1"
}
ids {
  "IH"/A = "id-a"
  IH/A.S2 = "id-s2"
}
`;
if (!file) {
  const tree = amlt.outline(sample);
  assert.deepStrictEqual(tree.map((n) => n.name), ['IH']);
  assert.deepStrictEqual(tree[0].children.map((n) => n.name), ['A', 'B c', 'L1']);
  const a = tree[0].children[0];
  assert.strictEqual(a.detail, 'Lib/Unit');
  assert.deepStrictEqual(a.children.map((n) => n.name), ['P', 'apcIf/Tag table']);
  assert.deepStrictEqual(a.children[1].children.map((n) => n.name), ['S1', 'S2']);
  assert.strictEqual(tree[0].children[2].detail, 'A.P -> B c.Q');
  let hit = amlt.findById(sample, 'id-a');
  assert.strictEqual(sample.substr(hit.start, hit.length), 'A');
  hit = amlt.findById(sample, 'id-s2');
  assert.strictEqual(sample.substr(hit.start, 2), 'S2');
  hit = amlt.findById(sample, 'id-b');
  assert.ok(sample.substr(hit.start, hit.length).startsWith('element "B c"'));
  assert.deepStrictEqual(amlt.parseKey('"IO tags".S1_Start'), { segs: ['IO tags'], ifaces: ['S1_Start'] });
  assert.strictEqual(amlt.findByPath(tree, ['B c'], [], true).name, 'B c');
  assert.strictEqual(amlt.findByPath(tree, ['A'], ['S1'], true).name, 'S1');
  const r = amlt.refAt('  link A.P -> "B c".Q "L1"', 16);
  assert.strictEqual(r.text, '"B c".Q');
  assert.deepStrictEqual(amlt.parseSyntaxErrors('x.amlt:4:15: error: link: no element ends with B'), [{ file: 'x.amlt', line: 3, col: 14, message: 'link: no element ends with B' }]);
  // multi-file models: part files, file links, refactoring targets, outline
  const part = 'part of "../station.amlt"\nfrom apcRole import roles Device\n\ninstances P {\n  Device "S c" from "hw/c.amlt"\n  Motor M1 {\n    Sensor B1\n  }\n  interfaces : X [A] {\n    S1  "x"\n  }\n}\n';
  assert.strictEqual(amlt.partOf(part), '../station.amlt');
  assert.strictEqual(amlt.partOf(sample), null);
  assert.deepStrictEqual(amlt.fileRefs(part).map((r) => [r.kind, r.file]), [['part', '../station.amlt'], ['body', 'hw/c.amlt']]);
  assert.ok(amlt.isPartHead('  Device "S c" from "hw/c.amlt"') && !amlt.isPartHead('from DeviceLib import Motor'));
  assert.ok(amlt.isContainerHead('  Motor M1 {') && !amlt.isContainerHead('  interface P : X {'));
  const pt = amlt.outline(part);
  assert.deepStrictEqual(pt[0].children.map((n) => [n.name, n.detail]), [['S c', 'Device → hw/c.amlt'], ['M1', 'Motor'], ['X table', '']]);
  assert.deepStrictEqual(pt[0].children[1].children.map((n) => n.name), ['B1']);
  assert.deepStrictEqual(amlt.parseSyntaxErrors('hw/c.amlt:3:4: error: boom'), [{ file: 'hw/c.amlt', line: 2, col: 3, message: 'boom' }]);
  // ID edits from "amlbridge ids ... --json" are whole-line replacements
  const before = 'instances P {\n  element Robot\n}\n\nids {\n  P/Robot = "1"\n}\n';
  const after = amlt.applyLineEdits(before, [
    { start: 1, end: 2, text: '  element Arm\n' },
    { start: 5, end: 6, text: '  P/Arm = "1"\n  P/New = "2"\n' },
  ]);
  assert.strictEqual(after, 'instances P {\n  element Arm\n}\n\nids {\n  P/Arm = "1"\n  P/New = "2"\n}\n');
  assert.strictEqual(amlt.applyLineEdits('a\nb', [{ start: 1, end: 2, text: 'c' }]), 'a\nc');
  assert.deepStrictEqual(amlt.idFixesFor("ids: no element at P/Robot. It looks renamed to P/Arm. Run 'amlbridge ids sync'"), ['keep']);
  assert.deepStrictEqual(amlt.idFixesFor('ids: no element at P/Spare. If the element was deleted, delete this line'), ['drop']);
  assert.deepStrictEqual(amlt.idFixesFor('link: no element ends with B'), []);
  console.log('amlt tests passed');
} else {
  const text = fs.readFileSync(file, 'utf8');
  const tree = amlt.outline(text);
  const count = (ns) => ns.reduce((s, n) => s + 1 + count(n.children), 0);
  const unclosed = [];
  const walk = (ns) => ns.forEach((n) => { if (n.end === undefined) unclosed.push(n.name); walk(n.children); });
  walk(tree);
  console.log(`${file}: ${tree.length} top-level, ${count(tree)} symbols, unclosed: ${unclosed.join(', ') || 'none'}`);
  const ids = [...text.matchAll(/= "([0-9a-f-]{36})"/g)].map((m) => m[1]);
  const missing = ids.filter((id) => { const h = amlt.findById(text, id, tree); return !h || text.substr(h.start, 3) === '  "'; });
  console.log(`ids resolved to elements: ${ids.length - missing.length}/${ids.length}`);
}
