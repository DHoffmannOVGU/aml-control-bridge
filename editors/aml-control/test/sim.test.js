'use strict';
// Browser preview engine of the Simulation view: ST subset and, with AMLBRIDGE set (path to
// an amlbridge executable with the control pack), the conveyor example in a closed loop.
const assert = require('assert');
const path = require('path');
const cp = require('child_process');
const E = require('../media/sim/engine.js');

const env = { A: true, B: false, n: 3 };
const run = (src) => { const v = Object.assign({}, env); E.execute(E.parseStatements(src), v); return v; };
assert.strictEqual(E.evaluate(E.parseExpression('A AND NOT B'), env), true);
assert.strictEqual(E.evaluate(E.parseExpression('(A OR B) AND n > 2'), env), true);
assert.strictEqual(run('IF B THEN X := 1; ELSIF A THEN X := 2; ELSE X := 3; END_IF;').X, 2);
assert.strictEqual(run('Y := A XOR TRUE; (* comment *)').Y, false);
assert.throws(() => E.parseStatements('X := ;'));

const exe = process.env.AMLBRIDGE;
if (exe) {
  const model = path.join(__dirname, '..', '..', '..', 'packs', 'control', 'examples', 'conveyor', 'conveyor.amlt');
  const plant = JSON.parse(cp.execFileSync(exe, ['simulate', model, '--plant']));
  const plan = JSON.parse(cp.execFileSync(exe, ['plan', model]));
  const plc = new E.PreviewPlc(plan), st = new E.PlantState(plant);
  let maxX = 0;
  for (let k = 0; k < 500; k++) {
    const t = k * 0.05;
    st.pressed.S1 = t > 1 && t < 1.3;
    plc.write(st.inputs()); plc.scan(); st.step(0.05, plc.outputs());
    maxX = Math.max(maxX, st.x);
  }
  assert.ok(st.onBelt, 'box fell off');
  assert.ok(st.reversals >= 2, `reversals ${st.reversals}`);
  assert.ok(maxX <= 540 + 25 + 5, `went to ${maxX}`);
  console.log(`sim engine tests passed (closed loop: ${st.reversals} reversals)`);
} else console.log('sim engine tests passed (set AMLBRIDGE for the closed-loop check)');
