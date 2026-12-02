/* PPR flow engine: the discrete-event simulation of a flow net, step by step.
 * Same semantics and same event order as amlbridge_ppr/sim.py (a test compares both):
 * a process starts when each input holds a unit, each predecessor has finished once more,
 * its resources are free and it is not already running; processes are tried in model order.
 * Works in a browser (window.PPRFlowEngine) and in Node (module.exports).
 * SPDX-License-Identifier: MIT */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.PPRFlowEngine = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  function create(net, opts) {
    opts = opts || {};
    const overrides = opts.initial || {};
    const procs = net.processes;
    const byId = {};
    for (const p of procs) byId[p.id] = p;
    const s = {
      net, t: 0, seq: 0, until: opts.until == null ? 3600 : opts.until, maxEvents: opts.maxEvents || 100000,
      tokens: {}, order: {}, busy: {}, cap: {}, running: {}, runs: {}, procBusy: {}, resBusy: {},
      heap: [], events: [], outcome: null, done: false,
    };
    for (const p of net.places) {
      const init = p.id in overrides ? overrides[p.id] : p.initial;
      s.tokens[p.id] = init == null ? Infinity : init;
    }
    for (const p of procs) {
      for (const a of p.after) s.order[a + '>' + p.id] = 0;
      s.running[p.id] = null; s.runs[p.id] = 0; s.procBusy[p.id] = 0;
    }
    for (const r of net.resources) { s.busy[r.id] = 0; s.cap[r.id] = r.capacity || 1; s.resBusy[r.id] = 0; }

    function canStart(p) {
      if (s.running[p.id]) return false;
      for (const i of p.inputs) if (s.tokens[i] < 1) return false;
      for (const a of p.after) if (s.order[a + '>' + p.id] < 1) return false;
      for (const r of p.resources) if (s.busy[r] >= s.cap[r]) return false;
      return true;
    }

    function push(item) { // keep the heap as a list sorted by (end, seq)
      let i = s.heap.length;
      while (i > 0 && (s.heap[i - 1].end > item.end || (s.heap[i - 1].end === item.end && s.heap[i - 1].seq > item.seq))) i--;
      s.heap.splice(i, 0, item);
    }

    // Start everything that can start at the current time; returns the start events.
    function startAll() {
      const out = [];
      let started = true;
      while (started) {
        started = false;
        for (const p of procs) {
          if (!canStart(p)) continue;
          for (const i of p.inputs) s.tokens[i] -= 1;
          for (const a of p.after) s.order[a + '>' + p.id] -= 1;
          for (const r of p.resources) s.busy[r] += 1;
          const end = s.t + p.duration;
          s.running[p.id] = { start: s.t, end };
          push({ end, seq: s.seq++, id: p.id });
          const ev = { t: s.t, type: 'start', process: p.id, end };
          s.events.push(ev); out.push(ev);
          started = true;
        }
      }
      return out;
    }

    function finishRest() {
      for (const h of s.heap) {
        const d = byId[h.id].duration - (h.end - s.t);
        s.procBusy[h.id] += d;
        for (const r of byId[h.id].resources) s.resBusy[r] += d;
      }
    }

    function conclude(outcome) {
      s.done = true;
      s.outcome = outcome;
      s.waiting = {};
      if (outcome === 'time-limit') finishRest();
      if (outcome === 'complete') {
        for (const p of procs) {
          const missing = p.inputs.filter((i) => s.tokens[i] < 1);
          const have = p.inputs.filter((i) => s.tokens[i] >= 1 && s.tokens[i] < Infinity);
          if (have.length && missing.length) s.waiting[p.id] = missing;
        }
        if (Object.keys(s.waiting).length) s.outcome = 'stalled';
      }
    }

    // Time of the next finish (Infinity when nothing runs).
    function nextTime() { return s.heap.length ? s.heap[0].end : Infinity; }

    // Process the next finish and the starts it allows. Returns the events, or null when done.
    function step() {
      if (s.done) return null;
      if (!s.heap.length) { conclude('complete'); return null; }
      if (s.events.length >= s.maxEvents) { conclude('event-limit'); return null; }
      const h = s.heap[0];
      if (h.end > s.until) { s.t = s.until; conclude('time-limit'); return null; }
      s.heap.shift();
      s.t = h.end;
      const p = byId[h.id];
      s.running[h.id] = null;
      s.runs[h.id] += 1;
      s.procBusy[h.id] += p.duration;
      for (const o of p.outputs) s.tokens[o] += 1;
      for (const r of p.resources) { s.busy[r] -= 1; s.resBusy[r] += p.duration; }
      for (const q of procs) if (q.after.indexOf(h.id) >= 0) s.order[h.id + '>' + q.id] += 1;
      const fin = { t: s.t, type: 'finish', process: h.id };
      s.events.push(fin);
      return [fin].concat(startAll());
    }

    s.start = startAll;
    s.step = step;
    s.nextTime = nextTime;
    s.blockers = function (p) { // why a process is not running right now
      if (s.running[p.id]) return null;
      const why = [];
      for (const i of p.inputs) if (s.tokens[i] < 1) why.push({ kind: 'input', id: i });
      for (const a of p.after) if (s.order[a + '>' + p.id] < 1) why.push({ kind: 'after', id: a });
      for (const r of p.resources) if (s.busy[r] >= s.cap[r]) why.push({ kind: 'resource', id: r });
      return why;
    };
    s.result = function () {
      const span = s.t > 0 ? s.t : 1;
      const round = (v) => Math.round((v / span) * 10000) / 10000;
      const final = {}, util = {}, pb = {};
      for (const k in s.tokens) final[k] = s.tokens[k] === Infinity ? null : s.tokens[k];
      for (const k in s.resBusy) util[k] = round(s.resBusy[k]);
      for (const k in s.procBusy) pb[k] = round(s.procBusy[k]);
      return { outcome: s.outcome, time: s.t, events: s.events, runs: Object.assign({}, s.runs), final,
        utilisation: util, processBusy: pb, waiting: s.waiting || {} };
    };
    return s;
  }

  // Run to the end in one go; the result has the same shape as amlbridge_ppr.sim.simulate().
  function simulate(net, opts) {
    const s = create(net, opts);
    s.start();
    while (s.step()) { /* next event */ }
    return s.result();
  }

  return { create, simulate };
});
