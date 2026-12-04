// AML Diagram: the host's minimal text edit and the layout of the view.
'use strict';
const assert = require('assert');
const Module = require('module');

// diagram-ext.js needs the vscode module only at run time; a stub is enough here.
const load = Module._load;
Module._load = function (req, ...rest) { return req === 'vscode' ? {} : load.call(this, req, ...rest); };
const { minimalEdit } = require('../diagram-ext');
Module._load = load;

assert.deepStrictEqual(minimalEdit('abc', 'abc'), [3, 3, '']);
assert.deepStrictEqual(minimalEdit('a\nb\nc', 'a\nX\nb\nc'), [2, 2, 'X\n']);
assert.deepStrictEqual(minimalEdit('Motor M1\n', 'Motor Main\n'), [7, 8, 'ain']);
for (const [a, b] of [['', 'x'], ['xyz', ''], ['aaa', 'aa'], ['link A.B -> C.D', 'link A.B -> C.E']]) {
  const [s, e, t] = minimalEdit(a, b);
  assert.strictEqual(a.slice(0, s) + t + a.slice(e), b);
}

(async () => {
  const L = await import('../webview/diagram/layout.js');
  const el = (id, children = [], ports = 1, parent = null) => ({ id, name: id, children, parent, ports: Array.from({ length: ports }, (_, i) => ({ name: 'P' + i })), attributes: [] });
  const model = {
    elements: { cell: el('cell', ['a', 'b', 'c']), a: el('a', [], 2, 'cell'), b: el('b', [], 1, 'cell'), c: el('c', [], 0, 'cell'), d: el('d') },
    links: [{ a: { element: 'a', port: 'P0' }, b: { element: 'b', port: 'P0' } }],
  };
  const lay = L.layoutInstances(model, ['cell', 'd']);
  const cell = lay.get('cell');
  assert.ok(cell.container && !lay.get('a').container);
  for (const k of ['a', 'b', 'c']) {
    const n = lay.get(k);
    assert.strictEqual(n.parent, 'cell');
    assert.ok(n.x >= 0 && n.y >= cell.head && n.x + n.w <= cell.w && n.y + n.h <= cell.h, k + ' inside its container');
  }
  // boxes of one container do not overlap
  const boxes = ['a', 'b', 'c'].map((k) => lay.get(k));
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const p = boxes[i], q = boxes[j];
    assert.ok(p.x + p.w <= q.x || q.x + q.w <= p.x || p.y + p.h <= q.y || q.y + q.h <= p.y, 'no overlap');
  }
  // a dragged position is kept, and the container grows around it
  const moved = L.layoutInstances(model, ['cell', 'd'], { a: { x: 900, y: 400 } });
  assert.deepStrictEqual([moved.get('a').x, moved.get('a').y], [900, 400]);
  assert.ok(moved.get('cell').w >= 900 + moved.get('a').w);
  const sides = L.portSides(model);
  assert.strictEqual(sides.get('a\u0000P0'), 'right');
  assert.strictEqual(sides.get('b\u0000P0'), 'left');
  // classes: a derived class below its base
  const cls = (path, base) => ({ path, name: path, base: base ? { path: base } : null, supports: [], ports: [], attributes: [], parts: [] });
  const cl = L.layoutClasses([cls('L/Motor'), cls('L/GearMotor', 'L/Motor')]);
  assert.ok(cl.get('L/GearMotor').y > cl.get('L/Motor').y);
  console.log('diagram tests passed');
})().catch((e) => { console.error(e); process.exit(1); });
