'use strict';
// "amlbridge check --json" as the editor reads it.
const assert = require('assert');
const { parseCheck, RULE_SOURCES } = require('../caex');

const out = JSON.stringify({
  profile: 'standard',
  summary: '1 error(s), 1 warning(s); standard profile',
  findings: [
    { file: null, line: 12, severity: 'error', code: 'link-end', rule: 'aml', message: "link 'l': no interface with ID 'x'" },
    { file: 'parts/a.amlt', line: 3, severity: 'warning', code: 'attribute-value', rule: 'data', message: 'not a valid int' },
  ],
});
const r = parseCheck(out + '\n');
assert.strictEqual(r.profile, 'standard');
assert.deepStrictEqual(r.findings.map((f) => [f.line, f.severity, f.code, f.file]),
  [[11, 'error', 'link-end', null], [2, 'warning', 'attribute-value', 'parts/a.amlt']]);
assert.strictEqual(RULE_SOURCES[r.findings[0].rule], 'AutomationML');
assert.strictEqual(parseCheck('error: something else'), null);
assert.strictEqual(parseCheck(''), null);
console.log('check.test.js ok');
