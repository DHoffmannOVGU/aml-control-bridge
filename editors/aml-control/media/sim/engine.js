// AML conveyor simulation: plant physics and a small browser preview engine for the
// control logic. The real controller is truST (amlbridge simulate); this engine exists so
// the view also works with no runtime at hand, and it is labelled as a preview wherever it
// is used.
// SPDX-License-Identifier: MIT
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.AmlSimEngine = api;
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  // ------------------------------------------------------------------ plant
  // Same rules as amlbridge_control/sim/plant.py: the box moves at belt speed in the motor
  // direction, falls off past either end, a light barrier sees it while its beam is inside
  // the box, buttons are NO (TRUE while pressed) or NC (TRUE while not pressed).
  class PlantState {
    constructor(plant) {
      this.plant = plant;
      this.reset();
    }
    reset() {
      this.x = this.plant.product.start;
      this.onBelt = true;
      this.dir = 0;
      this.fault = null;
      this.pressed = {};
      this.reversals = 0;
      this.lastDir = 0;
    }
    place(x) {
      this.x = Math.max(0, Math.min(this.plant.belt.length, x));
      this.onBelt = true;
    }
    step(dt, outputs) {
      const p = this.plant;
      const fwd = !!outputs[p.motor.forward.address];
      const rev = !!outputs[p.motor.reverse.address];
      let d = 0;
      if (fwd && rev) this.fault = 'Motor told to run forward and reverse at once';
      else d = fwd ? 1 : rev ? -1 : 0;
      if (d && this.lastDir && d !== this.lastDir) this.reversals++;
      if (d) this.lastDir = d;
      this.dir = d;
      if (this.onBelt && d) {
        this.x += d * p.belt.speed * dt;
        if (this.x < 0 || this.x > p.belt.length) {
          this.onBelt = false;
          this.x = Math.max(-p.product.length, Math.min(p.belt.length + p.product.length, this.x));
        }
      }
    }
    sensorValues() {
      const half = this.plant.product.length / 2;
      const out = {};
      for (const s of this.plant.sensors) out[s.name] = this.onBelt && Math.abs(this.x - s.position) <= half;
      return out;
    }
    inputs() {
      const out = {};
      const sv = this.sensorValues();
      for (const s of this.plant.sensors) out[s.signal.address] = sv[s.name];
      for (const b of this.plant.buttons) {
        const p = !!this.pressed[b.name];
        out[b.signal.address] = b.normallyClosed ? !p : p;
      }
      return out;
    }
  }

  // ------------------------------------------------------------------ ST subset
  const KW = new Set(['IF', 'THEN', 'ELSIF', 'ELSE', 'END_IF', 'AND', 'OR', 'XOR', 'NOT', 'TRUE', 'FALSE', 'MOD']);
  function tokenize(src) {
    const out = [];
    const re = /\s+|\(\*[\s\S]*?\*\)|\/\/[^\n]*|(:=|<>|<=|>=|[();=<>+\-*/&])|([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)|(\d+(?:\.\d+)?)|(.)/g;
    let m;
    while ((m = re.exec(src))) {
      if (m[1]) out.push({ t: 'op', v: m[1] });
      else if (m[2]) {
        const u = m[2].toUpperCase();
        out.push(KW.has(u) ? { t: 'kw', v: u } : { t: 'id', v: m[2] });
      } else if (m[3]) out.push({ t: 'num', v: Number(m[3]) });
      else if (m[4]) throw new Error(`unexpected '${m[4]}'`);
    }
    return out;
  }
  function parse(src) {
    const tk = tokenize(src);
    let i = 0;
    const peek = () => tk[i];
    const is = (t, v) => tk[i] && tk[i].t === t && (v === undefined || tk[i].v === v);
    const eat = (t, v) => {
      if (!is(t, v)) throw new Error(`expected ${v || t} near ${tk[i] ? tk[i].v : 'end'}`);
      return tk[i++];
    };
    function stmts(stop) {
      const out = [];
      while (i < tk.length && !(tk[i].t === 'kw' && stop.includes(tk[i].v))) out.push(stmt());
      return out;
    }
    function stmt() {
      if (is('kw', 'IF')) {
        i++;
        const arms = [];
        let cond = expr();
        eat('kw', 'THEN');
        arms.push([cond, stmts(['ELSIF', 'ELSE', 'END_IF'])]);
        while (is('kw', 'ELSIF')) {
          i++; cond = expr(); eat('kw', 'THEN');
          arms.push([cond, stmts(['ELSIF', 'ELSE', 'END_IF'])]);
        }
        let other = [];
        if (is('kw', 'ELSE')) { i++; other = stmts(['END_IF']); }
        eat('kw', 'END_IF');
        if (is('op', ';')) i++;
        return { k: 'if', arms, other };
      }
      const name = eat('id').v;
      eat('op', ':=');
      const e = expr();
      eat('op', ';');
      return { k: 'set', name, e };
    }
    function bin(next, ops) {
      return function () {
        let l = next();
        while (peek() && ops.includes(peek().v) && (peek().t === 'kw' || peek().t === 'op')) {
          const op = tk[i++].v;
          l = { k: 'bin', op, l, r: next() };
        }
        return l;
      };
    }
    function unary() {
      if (is('kw', 'NOT')) { i++; return { k: 'not', e: unary() }; }
      if (is('op', '-')) { i++; return { k: 'neg', e: unary() }; }
      return primary();
    }
    function primary() {
      if (is('kw', 'TRUE')) { i++; return { k: 'lit', v: true }; }
      if (is('kw', 'FALSE')) { i++; return { k: 'lit', v: false }; }
      if (is('num')) return { k: 'lit', v: tk[i++].v };
      if (is('id')) return { k: 'var', name: tk[i++].v };
      if (is('op', '(')) { i++; const e = expr(); eat('op', ')'); return e; }
      throw new Error(`unexpected ${tk[i] ? tk[i].v : 'end of text'}`);
    }
    const mul = bin(unary, ['*', '/', 'MOD']);
    const add = bin(mul, ['+', '-']);
    const cmp = bin(add, ['=', '<>', '<', '>', '<=', '>=']);
    const and = bin(cmp, ['AND', '&']);
    const xor = bin(and, ['XOR']);
    const expr = bin(xor, ['OR']);
    return { stmts: () => { const s = stmts([]); if (i < tk.length) throw new Error(`unexpected ${tk[i].v}`); return s; }, expr: () => { const e = expr(); if (i < tk.length) throw new Error(`unexpected ${tk[i].v}`); return e; } };
  }
  const parseStatements = (src) => parse(src).stmts();
  const parseExpression = (src) => parse(src).expr();
  function evaluate(e, env) {
    switch (e.k) {
      case 'lit': return e.v;
      case 'var': if (!(e.name in env)) throw new Error(`unknown variable ${e.name}`); return env[e.name];
      case 'not': return !evaluate(e.e, env);
      case 'neg': return -evaluate(e.e, env);
      case 'bin': {
        const a = evaluate(e.l, env), b = evaluate(e.r, env);
        switch (e.op) {
          case 'AND': case '&': return !!(a && b);
          case 'OR': return !!(a || b);
          case 'XOR': return !!a !== !!b;
          case '=': return a === b;
          case '<>': return a !== b;
          case '<': return a < b;
          case '>': return a > b;
          case '<=': return a <= b;
          case '>=': return a >= b;
          case '+': return a + b;
          case '-': return a - b;
          case '*': return a * b;
          case '/': return a / b;
          case 'MOD': return a % b;
        }
      }
    }
    throw new Error('bad expression');
  }
  function execute(list, env) {
    for (const s of list) {
      if (s.k === 'set') env[s.name] = evaluate(s.e, env);
      else {
        let done = false;
        for (const [c, body] of s.arms) if (evaluate(c, env)) { execute(body, env); done = true; break; }
        if (!done) execute(s.other, env);
      }
    }
  }

  // ------------------------------------------------------------------ preview PLC
  // Runs the build plan the way the generated code does: inputs read at scan start, the
  // components called in data-flow order, outputs written at the end; a sequence takes at
  // most one transition per scan (listed order is priority) and then runs the action of its
  // active step.
  class PreviewPlc {
    constructor(plan) {
      this.plan = plan;
      const types = Object.fromEntries(plan.componentTypes.map((t) => [t.name, t]));
      const app = plan.applications[0];
      this.signals = Object.fromEntries(plan.signals.map((s) => [s.name, s]));
      this.addr = (s) => (s.direction === 'input' ? '%IX' : '%QX') + s.address;
      this.comps = app.components.map((c) => {
        const t = types[c.type];
        const comp = { name: c.name, type: t, vars: {}, step: null };
        for (const v of [...t.inputs, ...t.outputs, ...(t.internals || [])]) comp.vars[v.name] = v.dataType === 'BOOL' ? false : 0;
        for (const p of c.parameters || []) comp.vars[p.port] = p.value === 'TRUE' ? true : p.value === 'FALSE' ? false : Number(p.value);
        if (t.kind === 'sequence') {
          comp.steps = t.sequence.steps.map((s) => ({ name: s.name, initial: s.initial, action: parseStatements(s.action || '') }));
          comp.trans = t.sequence.transitions.map((x) => ({ name: x.name, from: x.from, to: x.to, cond: parseExpression(x.condition) }));
        } else comp.body = parseStatements((t.body && t.body.text) || '');
        return comp;
      });
      const byName = Object.fromEntries(this.comps.map((c) => [c.name, c]));
      this.byName = byName;
      this.inLinks = []; this.outLinks = [];
      for (const c of plan.connections) {
        if (c.to.component) this.inLinks.push(c);
        else if (c.to.signal) this.outLinks.push(c);
      }
      // data-flow order (Kahn); a feedback loop keeps the listed order
      const deps = new Map(this.comps.map((c) => [c.name, new Set()]));
      for (const l of this.inLinks) if (l.from.component && l.from.component !== l.to.component) deps.get(l.to.component).add(l.from.component);
      const order = [], done = new Set();
      let progress = true;
      while (order.length < this.comps.length && progress) {
        progress = false;
        for (const c of this.comps) {
          if (done.has(c.name)) continue;
          if ([...deps.get(c.name)].every((d) => done.has(d))) { order.push(c); done.add(c.name); progress = true; }
        }
      }
      for (const c of this.comps) if (!done.has(c.name)) order.push(c);
      this.order = order;
      this.image = {};
      for (const s of plan.signals) this.image[this.addr(s)] = false;
    }
    write(inputs) { Object.assign(this.image, inputs); }
    outputs() {
      const o = {};
      for (const [a, v] of Object.entries(this.image)) if (a.startsWith('%Q')) o[a] = v;
      return o;
    }
    activeSteps() {
      return Object.fromEntries(this.comps.filter((c) => c.steps).map((c) => [c.name, c.step]));
    }
    scan() {
      const sigVal = (name) => this.image[this.addr(this.signals[name])];
      for (const c of this.order) {
        for (const l of this.inLinks) {
          if (l.to.component !== c.name) continue;
          c.vars[l.to.port] = l.from.signal ? sigVal(l.from.signal) : this.byName[l.from.component].vars[l.from.port];
        }
        if (c.steps) {
          if (!c.step) c.step = (c.steps.find((s) => s.initial) || c.steps[0]).name;
          else {
            for (const t of c.trans) if (t.from === c.step && evaluate(t.cond, c.vars)) { c.step = t.to; break; }
          }
          execute(c.steps.find((s) => s.name === c.step).action, c.vars);
        } else execute(c.body, c.vars);
      }
      for (const l of this.outLinks) {
        const s = this.signals[l.to.signal];
        this.image[this.addr(s)] = l.from.component ? this.byName[l.from.component].vars[l.from.port] : sigVal(l.from.signal);
      }
    }
  }

  return { PlantState, PreviewPlc, parseStatements, parseExpression, evaluate, execute };
});
