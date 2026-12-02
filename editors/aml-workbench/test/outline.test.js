'use strict';
const assert = require('assert');
const fs = require('fs');
const caex = require('../caex');
const file = process.argv[2];
const text = file ? fs.readFileSync(file, 'utf8') : `<?xml version="1.0"?>
<CAEXFile><!-- <InternalElement Name="ignored"/> -->
<InstanceHierarchy Name="IH"><InternalElement Name="A" ID="id-a"><Attribute Name="x" AttributeDataType="xs:int"><Value>1</Value></Attribute>
<ExternalInterface Name="P" ID="id-p" RefBaseClassPath="Lib/If"/></InternalElement>
<InternalElement Name="B" ID="id-b"/><InternalLink Name="L" RefPartnerSideA="id-a:P" RefPartnerSideB="id-b:Q"/></InstanceHierarchy></CAEXFile>`;
const tree = caex.outline(text);
if (!file) {
  assert.strictEqual(tree.length, 1);
  assert.strictEqual(tree[0].name, 'IH');
  assert.deepStrictEqual(tree[0].children.map((c) => c.name), ['A', 'B', 'L']);
  assert.deepStrictEqual(tree[0].children[0].children.map((c) => c.name), ['x', 'P']);
  assert.strictEqual(tree[0].children[0].children[0].detail, 'xs:int');
  const hit = caex.findById(text, 'id-b');
  assert.strictEqual(text.substr(hit.start, hit.length), 'Name="B"');
  const d = caex.parseDiagnostics("info: signal-unused: Signal 'X' is not used. [id-b]\nerror: bad-ref: Broken\nx.aml: 0 error(s)");
  assert.deepStrictEqual(d.map((x) => [x.severity, x.code, x.sourceId]), [['info', 'signal-unused', 'id-b'], ['error', 'bad-ref', null]]);
  console.log('outline tests passed');
} else {
  const count = (ns) => ns.reduce((s, n) => s + 1 + count(n.children), 0);
  const unclosed = [];
  const walk = (ns) => ns.forEach((n) => { if (n.end === undefined) unclosed.push(n.name); walk(n.children); });
  walk(tree);
  console.log(`${file}: ${tree.length} top-level, ${count(tree)} symbols, unclosed: ${unclosed.length}`);
  console.log(tree.map((n) => `${n.tag} ${n.name}: ${n.children.length} children`).join('\n'));
}
