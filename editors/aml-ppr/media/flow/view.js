/* PPR Behaviour view: draws the flow net of a model and plays its simulation.
 * Everything is derived from the net: layout from the input/output links, symbols from
 * the role classes (or a graphic attached to the class), timings from Duration. No plant
 * is hard-coded. Used by the AML PPR extension's webview and by the standalone preview.
 *   const view = PPRFlowView.mount(element, { net, onReveal(el) {} });  view.update(net)
 * SPDX-License-Identifier: MIT */
(function (root) {
  'use strict';
  const Engine = root.PPRFlowEngine;
  const NS = 'http://www.w3.org/2000/svg';
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = (t) => (Math.round(t * 10) / 10).toFixed(1);

  // Symbols per role family: the first name in the role chain (most specific first) that
  // has an entry wins. A graphic attached to the class (net "symbol") replaces it.
  const GLYPHS = {
    // processes
    Drilling: 'M8 1v9M5 4h6M6 10l2 5 2-5', Separating: 'M3 13L13 3M3 3l4 4M9 9l4 4', Joining: 'M3 8h10M8 3v10',
    Assembling: 'M2 6h5v5H2zM9 5h5v5H9zM7 8h2', Screwing: 'M8 2v12M5 4l6 2M5 7l6 2M5 10l6 2', Inserting: 'M8 2v8M5 7l3 3 3-3M3 13h10',
    Manufacturing: 'M8 5a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM8 1v2M8 13v2M1 8h2M13 8h2M3 3l1.5 1.5M11.5 11.5L13 13M3 13l1.5-1.5M11.5 4.5L13 3',
    Coating: 'M3 3h8v4H3zM11 5h2v4H8v5', Handling: 'M4 9V4M7 8V2M10 8V3M13 9V5M4 9c0 4 2 6 5 6s4-2 4-6',
    Testing: 'M3 8l3 3 7-7', Measuring: 'M2 12a6 6 0 0 1 12 0M8 12l3-4', Inspecting: 'M7 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM10 10l4 4',
    Logistics: 'M2 8h10M9 5l3 3-3 3', Conveying: 'M1 11h14M3 11a1.5 1.5 0 1 0 0 .1M13 11a1.5 1.5 0 1 0 0 .1M5 5h6v4H5z',
    Transporting: 'M1 5h9v6H1zM10 7h3l2 2v2h-5M4 12a1 1 0 1 0 0 .1M12 12a1 1 0 1 0 0 .1', Packaging: 'M2 5l6-3 6 3v7l-6 3-6-3zM2 5l6 3 6-3M8 8v7',
    ProcessEngineering: 'M6 2h4M7 2v4L3 13h10L9 6V2', Mixing: 'M8 2v8M4 10h8M5 13c2-2 4 2 6 0', Heating: 'M5 13c-2-3 2-5 0-9M9 13c-2-3 2-5 0-9M13 13c-2-3 2-5 0-9',
    Cooling: 'M8 1v14M2 4.5l12 7M2 11.5l12-7', Dosing: 'M5 2h6l-1 5H6zM8 7v3M8 12v1', Filling: 'M6 2h4v3H6zM8 5v3M4 9h8v6H4z',
    Maintenance: 'M10 2a3 3 0 0 0-3 4L2 11l3 3 5-5a3 3 0 0 0 4-3l-2 1-2-2 1-2z', Cleaning: 'M3 14l4-8 3 1-2 8M7 6l2-4',
    Process: 'M2 4h12v8H2z',
    // products
    Energy: 'M9 1L4 9h4l-1 6 5-8H8z', Information: 'M4 1h6l3 3v11H4zM6 7h5M6 10h5M6 13h3',
    Liquid: 'M8 2c3 4 4 6 4 8a4 4 0 0 1-8 0c0-2 1-4 4-8z', BulkMaterial: 'M2 13l3-5 3 2 3-6 3 9z', Batch: 'M3 4h10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
    Assembly: 'M2 6h6v6H2zM8 4h6v6H8z', Part: 'M8 2l5 3v6l-5 3-5-3V5z', Fastener: 'M5 2h6v3H5zM8 5v9',
    PackagingMaterial: 'M2 6l6-3 6 3-6 3zM2 6v6l6 3 6-3V6', PackagedUnit: 'M2 5l6-3 6 3v7l-6 3-6-3zM2 5l6 3 6-3M8 8v7',
    Product: 'M3 3h10v10H3z',
    // resources
    Worker: 'M8 2a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM3 15c0-3 2-6 5-6s5 3 5 6', Robot: 'M2 14h6M5 14V9l5-4 3 3M10 5l1-2',
    Conveyor: 'M1 9h14M2 12a1.5 1.5 0 1 0 0 .1M8 12a1.5 1.5 0 1 0 0 .1M14 12a1.5 1.5 0 1 0 0 .1M4 4h5v5H4z',
    MeasuringEquipment: 'M2 12a6 6 0 0 1 12 0M8 12l3-4', Machine: 'M2 4h12v9H2zM5 7h6M5 10h3', ProcessCell: 'M3 3h10v9a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3z',
    Resource: 'M2 3h12v10H2zM2 7h12',
  };
  function glyph(item, x, y, size) {
    if (item.symbol) return `<image href="${esc(item.symbol)}" x="${x}" y="${y}" width="${size}" height="${size}"/>`;
    const k = (item.roles || []).find((r) => GLYPHS[r]);
    const d = GLYPHS[k || 'Process'];
    return `<path d="${d}" transform="translate(${x},${y}) scale(${size / 16})" class="pf-glyph"/>`;
  }

  // ---- layout: columns by longest path over input -> process -> output links ----
  function layout(net) {
    const nodes = {}, succ = {}, pred = {};
    const add = (id, kind, item) => { nodes[id] = { id, kind, item, layer: 0 }; succ[id] = []; pred[id] = []; };
    net.places.forEach((p) => add(p.id, 'place', p));
    net.processes.forEach((p) => add(p.id, 'process', p));
    const edge = (a, b) => { if (nodes[a] && nodes[b]) { succ[a].push(b); pred[b].push(a); } };
    net.processes.forEach((p) => { p.inputs.forEach((i) => edge(i, p.id)); p.outputs.forEach((o) => edge(p.id, o)); p.after.forEach((a) => edge(a, p.id)); });
    // drop back edges so cycles do not stretch the layout forever
    const state = {}, fwd = {};
    Object.keys(nodes).forEach((id) => { fwd[id] = []; });
    const dfs = (id) => { state[id] = 1; succ[id].forEach((s) => { if (state[s] === 1) return; fwd[id].push(s); if (!state[s]) dfs(s); }); state[id] = 2; };
    Object.keys(nodes).filter((id) => !pred[id].length).concat(Object.keys(nodes)).forEach((id) => { if (!state[id]) dfs(id); });
    const ids = Object.keys(nodes);
    for (let it = 0; it < ids.length; it++) {
      let changed = false;
      ids.forEach((a) => fwd[a].forEach((b) => { if (nodes[b].layer < nodes[a].layer + 1) { nodes[b].layer = nodes[a].layer + 1; changed = true; } }));
      if (!changed) break;
    }
    // sources sit right before their first consumer
    net.places.forEach((p) => { if (!pred[p.id].length && succ[p.id].length) nodes[p.id].layer = Math.min(...succ[p.id].map((s) => nodes[s].layer)) - 1; });
    const min = Math.min(0, ...ids.map((i) => nodes[i].layer));
    ids.forEach((i) => { nodes[i].layer -= min; });
    const cols = [];
    ids.forEach((i) => { (cols[nodes[i].layer] = cols[nodes[i].layer] || []).push(nodes[i]); });
    for (let i = 0; i < cols.length; i++) cols[i] = cols[i] || [];
    cols.forEach((c) => c.forEach((n, k) => { n.pos = k; }));
    for (let sweep = 0; sweep < 3; sweep++) {
      cols.forEach((c) => {
        c.forEach((n) => { const ps = pred[n.id].concat(succ[n.id]).map((x) => nodes[x].pos); n.bary = ps.length ? ps.reduce((a, b) => a + b, 0) / ps.length : n.pos; });
        c.sort((a, b) => a.bary - b.bary || a.pos - b.pos).forEach((n, k) => { n.pos = k; });
      });
    }
    // process columns are wider than place columns
    const ROWH = 96, TOP = 34, LEFT = 30;
    const rows = Math.max(1, ...cols.map((c) => c.length));
    const colX = [];
    let x = LEFT;
    cols.forEach((c, li) => { const w = c.some((n) => n.kind === 'process') ? 180 : 118; colX[li] = x + w / 2; x += w; });
    cols.forEach((c, li) => c.forEach((n, k) => {
      n.x = colX[li];
      n.y = TOP + (k + (rows - c.length) / 2) * ROWH + 40;
    }));
    const flowW = x + LEFT;
    const flowH = TOP + rows * ROWH + 10;
    // resource lane under the flow, each resource below the processes it serves
    const res = net.resources.map((r) => {
      const users = net.processes.filter((p) => p.resources.indexOf(r.id) >= 0).map((p) => nodes[p.id].x);
      return { id: r.id, item: r, x: users.length ? users.reduce((a, b) => a + b, 0) / users.length : LEFT + 75 };
    }).sort((a, b) => a.x - b.x);
    for (let i = 1; i < res.length; i++) if (res[i].x < res[i - 1].x + 160) res[i].x = res[i - 1].x + 160;
    res.forEach((r) => { r.y = flowH + 50; });
    const width = Math.max(flowW, ...res.map((r) => r.x + 100));
    return { nodes, res, width, height: flowH + (res.length ? 110 : 10), laneY: flowH };
  }

  function mount(rootEl, opts) {
    rootEl.classList.add('pf-root');
    rootEl.innerHTML = `
      <div class="pf-bar">
        <div class="pf-title"><strong class="pf-model"></strong><span class="pf-badge"></span></div>
        <div class="pf-ctrl">
          <button class="pf-btn pf-play" title="Play / pause (space)">Play</button>
          <button class="pf-btn pf-step" title="Next event">Step</button>
          <button class="pf-btn pf-reset" title="Back to the start">Reset</button>
          <label class="pf-speed">Speed <select class="pf-sel">${[0.5, 1, 2, 5, 10, 20].map((s) => `<option value="${s}"${s === 2 ? ' selected' : ''}>${s}×</option>`).join('')}</select></label>
          <span class="pf-clock">t = 0.0 s</span>
        </div>
      </div>
      <div class="pf-main">
        <div class="pf-stage"><svg class="pf-svg" xmlns="${NS}"></svg></div>
        <aside class="pf-side">
          <section class="pf-sum"></section>
          <section><h3>Stock at the start</h3><p class="pf-hint">Change a number and the run starts over. The model file is not changed.</p><div class="pf-stock"></div></section>
          <section class="pf-detail"></section>
          <section class="pf-diag"></section>
        </aside>
      </div>
      <div class="pf-gantt"></div>`;
    const $ = (s) => rootEl.querySelector(s);
    const svg = $('.pf-svg');
    let net, lay, sim, full, overrides = {}, simT = 0, playing = false, last = 0, flights = [], selected = null;

    function setNet(n) {
      net = n;
      const keep = {};
      for (const p of net.places) if (p.id in overrides) keep[p.id] = overrides[p.id];
      overrides = keep;
      lay = layout(net);
      $('.pf-model').textContent = net.model || 'model';
      $('.pf-badge').textContent = opts.badge || 'Simulated live from the model';
      reset();
    }

    function reset() {
      sim = Engine.create(net, { initial: overrides });
      sim.start();
      full = Engine.simulate(net, { initial: overrides });
      simT = 0; flights = [];
      sim.events.forEach((e) => flyIn(e));
      drawStatic(); drawStock(); frame();
    }

    function flyIn(e) { // tokens travel from inputs into a starting process
      const p = net.processes.find((x) => x.id === e.process);
      const len = Math.min(0.8, p.duration * 0.3);
      p.inputs.forEach((i) => flights.push({ from: i, to: p.id, t0: e.t, t1: e.t + len, out: false }));
    }
    function flyOut(e) {
      const p = net.processes.find((x) => x.id === e.process);
      const len = Math.min(0.8, p.duration * 0.3);
      p.outputs.forEach((o) => flights.push({ from: p.id, to: o, t0: e.t, t1: e.t + len, out: true }));
    }

    function advance(to) {
      while (!sim.done && sim.nextTime() <= to) {
        const evs = sim.step();
        if (!evs) break;
        evs.forEach((e) => (e.type === 'start' ? flyIn(e) : flyOut(e)));
      }
      if (!sim.done && !sim.heap.length) sim.step(); // concludes
      simT = sim.done ? Math.min(to, sim.t) : to;
      flights = flights.filter((f) => f.t1 > simT);
    }

    function drawStatic() {
      const L = lay, N = L.nodes;
      const parts = [`<defs><marker id="pf-arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" class="pf-arrhead"/></marker></defs>`];
      if (L.res.length) parts.push(`<line x1="0" x2="${L.width}" y1="${L.laneY + 6}" y2="${L.laneY + 6}" class="pf-lane"/><text x="12" y="${L.laneY + 24}" class="pf-lanelabel">Resources</text>`);
      const edgeEnd = (n, toward) => {
        if (n.kind === 'place') { const dx = toward.x - n.x, dy = toward.y - n.y, d = Math.hypot(dx, dy) || 1; return [n.x + (dx / d) * 20, n.y + (dy / d) * 20]; }
        return [n.x + (toward.x > n.x ? 75 : -75), n.y];
      };
      const curve = (a, b) => { const [x1, y1] = edgeEnd(a, b), [x2, y2] = edgeEnd(b, a); const mx = (x1 + x2) / 2; return `M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}`; };
      net.processes.forEach((p) => {
        p.inputs.forEach((i) => parts.push(`<path d="${curve(N[i], N[p.id])}" class="pf-edge" marker-end="url(#pf-arr)"/>`));
        p.outputs.forEach((o) => parts.push(`<path d="${curve(N[p.id], N[o])}" class="pf-edge" marker-end="url(#pf-arr)"/>`));
        p.after.forEach((a) => N[a] && parts.push(`<path d="${curve(N[a], N[p.id])}" class="pf-edge pf-order" marker-end="url(#pf-arr)"/>`));
        p.resources.forEach((r) => { const R = L.res.find((x) => x.id === r); if (R) parts.push(`<path d="M${N[p.id].x} ${N[p.id].y + 30}L${R.x} ${R.y - 22}" class="pf-use"/>`); });
      });
      net.places.forEach((p) => {
        const n = N[p.id];
        parts.push(`<g class="pf-place pf-${p.family}" data-id="${esc(p.id)}" tabindex="0"><circle cx="${n.x}" cy="${n.y}" r="20"/>${glyph(p, n.x - 7, n.y - 15, 14)}
          <text x="${n.x}" y="${n.y + 11}" class="pf-count" data-count="${esc(p.id)}"></text>
          <text x="${n.x}" y="${n.y + 36}" class="pf-name">${esc(p.name)}</text><text x="${n.x}" y="${n.y + 50}" class="pf-role">${esc(p.roles[0] || '')}</text></g>`);
      });
      net.processes.forEach((p) => {
        const n = N[p.id];
        parts.push(`<g class="pf-proc" data-id="${esc(p.id)}" tabindex="0"><rect x="${n.x - 75}" y="${n.y - 30}" width="150" height="60" rx="7" class="pf-box"/>
          <rect x="${n.x - 75}" y="${n.y + 26}" width="0" height="4" class="pf-prog" data-prog="${esc(p.id)}"/>${glyph(p, n.x - 66, n.y - 22, 16)}
          <text x="${n.x - 44}" y="${n.y - 10}" class="pf-pname">${esc(p.name)}</text>
          <text x="${n.x - 44}" y="${n.y + 5}" class="pf-role pf-left">${esc(p.roles[0] || '')} · ${fmt(p.duration)} s</text>
          <text x="${n.x - 66}" y="${n.y + 20}" class="pf-state" data-state="${esc(p.id)}"></text></g>`);
      });
      L.res.forEach((r) => {
        parts.push(`<g class="pf-res" data-id="${esc(r.id)}" tabindex="0"><rect x="${r.x - 70}" y="${r.y - 22}" width="140" height="44" rx="22" class="pf-rbox" data-rbox="${esc(r.id)}"/>${glyph(r.item, r.x - 58, r.y - 8, 16)}
          <text x="${r.x - 36}" y="${r.y - 3}" class="pf-pname">${esc(r.item.name)}</text><text x="${r.x - 36}" y="${r.y + 12}" class="pf-state" data-rstate="${esc(r.id)}"></text></g>`);
      });
      parts.push('<g class="pf-flights"></g>');
      svg.setAttribute('viewBox', `0 0 ${L.width} ${L.height}`);
      // fit the stage width, but never below 72 % of the natural size (then it scrolls)
      svg.setAttribute('width', '100%');
      svg.style.maxWidth = Math.round(L.width * 1.2) + 'px';
      svg.style.minWidth = Math.round(L.width * 0.72) + 'px';
      svg.innerHTML = parts.join('');
      svg.querySelectorAll('[data-id]').forEach((g) => {
        g.addEventListener('click', () => select(g.getAttribute('data-id')));
        g.addEventListener('keydown', (e) => { if (e.key === 'Enter') select(g.getAttribute('data-id')); });
      });
      drawDiag();
    }

    const nameOf = (id) => { for (const k of ['places', 'processes', 'resources']) { const x = net[k].find((y) => y.id === id); if (x) return x.name; } return id; };

    function frame() {
      const N = lay.nodes;
      const pending = {};
      flights.forEach((f) => { if (f.out) pending[f.to] = (pending[f.to] || 0) + 1; });
      net.places.forEach((p) => {
        const v = sim.tokens[p.id];
        const el = svg.querySelector(`[data-count="${CSS.escape(p.id)}"]`);
        if (el) el.textContent = v === Infinity ? '∞' : String(Math.max(0, v - (pending[p.id] || 0)));
      });
      net.processes.forEach((p) => {
        const run = sim.running[p.id];
        const g = svg.querySelector(`.pf-proc[data-id="${CSS.escape(p.id)}"]`);
        const bar = svg.querySelector(`[data-prog="${CSS.escape(p.id)}"]`);
        const st = svg.querySelector(`[data-state="${CSS.escape(p.id)}"]`);
        let cls = 'idle', text = `done ${sim.runs[p.id]}×`;
        if (run) {
          cls = 'run'; text = `running ${fmt(simT - run.start)} / ${fmt(p.duration)} s`;
          bar.setAttribute('width', String(150 * Math.max(0, Math.min(1, (simT - run.start) / (p.duration || 1)))));
        } else {
          bar.setAttribute('width', '0');
          const why = sim.blockers(p) || [];
          const res = why.find((w) => w.kind === 'resource'), inp = why.find((w) => w.kind === 'input'), aft = why.find((w) => w.kind === 'after');
          if (res && !inp && !aft) { cls = 'wait'; text = `waits for ${nameOf(res.id)}`; }
          else if (inp) { cls = sim.done && sim.waiting && sim.waiting[p.id] ? 'stuck' : 'idle'; text = `needs ${nameOf(inp.id)} · ${sim.runs[p.id]}×`; }
          else if (aft) { text = `after ${nameOf(aft.id)} · ${sim.runs[p.id]}×`; }
        }
        g.setAttribute('data-s', cls);
        st.textContent = text;
      });
      lay.res.forEach((r) => {
        const user = net.processes.find((p) => sim.running[p.id] && p.resources.indexOf(r.id) >= 0);
        svg.querySelector(`[data-rbox="${CSS.escape(r.id)}"]`).setAttribute('data-s', user ? 'run' : 'idle');
        const used = busyUntil(r.id, simT);
        svg.querySelector(`[data-rstate="${CSS.escape(r.id)}"]`).textContent = user ? user.name : `idle · ${simT > 0 ? Math.round((used / simT) * 100) : 0} % busy`;
      });
      // tokens in flight
      // a token stops at the edge of a process box, not on its text
      const pos = (id, side) => { const n = N[id]; return n.kind === 'process' ? [n.x + side * 75, n.y] : [n.x, n.y]; };
      svg.querySelector('.pf-flights').innerHTML = flights.filter((f) => f.t0 <= simT).map((f) => {
        const k = Math.max(0, Math.min(1, (simT - f.t0) / (f.t1 - f.t0 || 1)));
        const [x1, y1] = pos(f.from, 1), [x2, y2] = pos(f.to, -1);
        const fam = (net.places.find((p) => p.id === (f.out ? f.to : f.from)) || {}).family || 'product';
        return `<circle cx="${x1 + (x2 - x1) * k}" cy="${y1 + (y2 - y1) * k}" r="6" class="pf-token pf-${fam}"/>`;
      }).join('');
      follow();
      $('.pf-clock').textContent = `t = ${fmt(simT)} s`;
      $('.pf-play').textContent = playing ? 'Pause' : (sim.done ? 'Replay' : 'Play');
      drawSummary(); drawGantt();
      if (selected) drawDetail();
    }

    // busy time of a resource up to time t, from the events so far
    function busyUntil(rid, t) {
      let sum = 0;
      const starts = {};
      for (const e of sim.events) {
        const p = net.processes.find((x) => x.id === e.process);
        if (p.resources.indexOf(rid) < 0) continue;
        if (e.type === 'start') starts[p.id] = e.t; else if (starts[p.id] != null) { sum += Math.min(e.t, t) - starts[p.id]; starts[p.id] = null; }
      }
      for (const k in starts) if (starts[k] != null && starts[k] < t) sum += t - starts[k];
      return sum;
    }

    function segments() {
      const out = [], open = {};
      for (const e of sim.events) {
        if (e.t > simT) continue;
        if (e.type === 'start') open[e.process] = e; else if (open[e.process]) { out.push({ id: e.process, a: open[e.process].t, b: e.t }); delete open[e.process]; }
      }
      for (const k in open) out.push({ id: k, a: open[k].t, b: simT, live: true });
      return out;
    }

    function drawGantt() {
      const total = Math.max(full.time, 1);
      const rows = lay.res.map((r) => ({ label: r.item.name, ids: net.processes.filter((p) => p.resources.indexOf(r.id) >= 0).map((p) => p.id) }));
      net.processes.filter((p) => !p.resources.length).forEach((p) => rows.push({ label: p.name, ids: [p.id] }));
      const segs = segments();
      const colour = {};
      net.processes.forEach((p, i) => { colour[p.id] = i % 6; });
      const ticks = [];
      const stepT = [1, 2, 5, 10, 20, 30, 60, 120, 300, 600].find((s) => total / s <= 8) || 1200;
      for (let t = 0; t <= total + 1e-9; t += stepT) ticks.push(t);
      $('.pf-gantt').innerHTML = `<div class="pf-ghead"><h3>Timeline</h3><span>solid: run so far · faint: the rest of the run, computed in advance from the same model</span></div>
        <div class="pf-grows">${rows.map((row) => `<div class="pf-grow"><div class="pf-glabel">${esc(row.label)}</div><div class="pf-gtrack">
          ${full.events.filter((e) => e.type === 'start' && row.ids.indexOf(e.process) >= 0).map((e) => `<div class="pf-seg ghost c${colour[e.process]}" style="left:${(e.t / total) * 100}%;width:${((Math.min(e.end, total) - e.t) / total) * 100}%"></div>`).join('')}
          ${segs.filter((s) => row.ids.indexOf(s.id) >= 0).map((s) => `<div class="pf-seg c${colour[s.id]}" style="left:${(s.a / total) * 100}%;width:${((s.b - s.a) / total) * 100}%" title="${esc(nameOf(s.id))} ${fmt(s.a)}–${fmt(s.b)} s">${(s.b - s.a) / total > 0.06 ? esc(nameOf(s.id)) : ''}</div>`).join('')}
          <div class="pf-cursor" style="left:${Math.min(100, (simT / total) * 100)}%"></div></div></div>`).join('')}
          <div class="pf-grow pf-axis"><div class="pf-glabel"></div><div class="pf-gtrack">${ticks.map((t) => `<span style="left:${(t / total) * 100}%">${t} s</span>`).join('')}</div></div></div>`;
    }

    function drawSummary() {
      const r = full;
      const sinks = net.places.filter((p) => !p.consumedBy.length && p.producedBy.length);
      const made = sinks.map((p) => `<div class="pf-fig"><b>${sim.tokens[p.id] === Infinity ? '∞' : sim.tokens[p.id]}</b><span>${esc(p.name)}</span></div>`).join('');
      const word = { complete: 'Runs to the end', stalled: 'Stalls', 'time-limit': 'Still running at the time limit', 'event-limit': 'Stopped at the event limit' }[r.outcome] || r.outcome;
      const stuck = Object.keys(r.waiting || {}).map((id) => `${esc(nameOf(id))} waits for ${r.waiting[id].map((m) => esc(nameOf(m))).join(', ')}`).join('; ');
      $('.pf-sum').innerHTML = `<h3>Whole run</h3><p class="pf-out pf-o-${r.outcome}">${word} after ${fmt(r.time)} s${stuck ? `: ${stuck}` : ''}.</p>
        <div class="pf-figs">${made || '<p class="pf-hint">No end products: nothing is produced that no process takes in.</p>'}</div>
        <div class="pf-util">${lay.res.map((x) => `<div><span>${esc(x.item.name)}</span><i style="--w:${Math.round((r.utilisation[x.id] || 0) * 100)}%"></i><em>${Math.round((r.utilisation[x.id] || 0) * 100)} %</em></div>`).join('')}</div>`;
    }

    function drawStock() {
      const src = net.places.filter((p) => !p.producedBy.length && p.consumedBy.length);
      $('.pf-stock').innerHTML = src.map((p) => {
        const v = p.id in overrides ? overrides[p.id] : p.initial;
        return `<label class="pf-q"><span>${esc(p.name)}</span><input type="number" min="0" step="1" data-q="${esc(p.id)}" value="${v == null ? '' : v}" placeholder="∞"></label>`;
      }).join('') || '<p class="pf-hint">No source products.</p>';
      $('.pf-stock').querySelectorAll('input').forEach((inp) => inp.addEventListener('change', () => {
        const id = inp.getAttribute('data-q');
        const p = net.places.find((x) => x.id === id);
        const v = inp.value === '' ? null : Math.max(0, Math.floor(Number(inp.value)));
        if (v === p.initial) delete overrides[id]; else overrides[id] = v;
        playing = false; reset();
      }));
    }

    function select(id) {
      selected = id;
      svg.querySelectorAll('[data-id]').forEach((g) => g.classList.toggle('sel', g.getAttribute('data-id') === id));
      drawDetail();
      if (opts.onReveal) opts.onReveal(findItem(id));
    }
    const findItem = (id) => net.places.find((x) => x.id === id) || net.processes.find((x) => x.id === id) || net.resources.find((x) => x.id === id);
    function drawDetail() {
      const it = findItem(selected);
      if (!it) { $('.pf-detail').innerHTML = ''; return; }
      const list = (label, ids) => (ids && ids.length ? `<dt>${label}</dt><dd>${ids.map((i) => esc(nameOf(i))).join(', ')}</dd>` : '');
      $('.pf-detail').innerHTML = `<h3>${esc(it.name)}</h3><p class="pf-chain">${it.roles.map(esc).join(' → ')}</p><dl>
        ${it.duration != null ? `<dt>Duration</dt><dd>${fmt(it.duration)} s · ran ${sim.runs[it.id]}×</dd>` : ''}
        ${it.family ? `<dt>Now</dt><dd>${sim.tokens[it.id] === Infinity ? 'unlimited' : sim.tokens[it.id] + ' units'}</dd>` : ''}
        ${list('Inputs', it.inputs)}${list('Outputs', it.outputs)}${list('Resources', it.resources)}${list('After', it.after)}
        ${list('Made by', it.producedBy)}${list('Used by', it.consumedBy)}<dt>Path</dt><dd class="pf-path">${esc(it.path)}</dd></dl>`;
    }

    function drawDiag() {
      const d = (net.diagnostics || []).filter((x) => x.severity !== 'info');
      $('.pf-diag').innerHTML = d.length ? `<h3>Findings</h3><ul>${d.map((x) => `<li class="pf-${x.severity}">${esc(x.message)}</li>`).join('')}</ul>` : '';
    }

    // keep the running steps in sight while playing, unless the person scrolled the stage
    const stage = $('.pf-stage');
    let touched = 0;
    stage.addEventListener('wheel', () => { touched = performance.now(); }, { passive: true });
    stage.addEventListener('pointerdown', () => { touched = performance.now(); });
    function follow() {
      if (!playing || stage.scrollWidth <= stage.clientWidth || performance.now() - touched < 4000) return;
      const xs = net.processes.filter((p) => sim.running[p.id]).map((p) => lay.nodes[p.id].x);
      if (!xs.length) return;
      const k = svg.clientWidth / lay.width;
      const mid = (Math.min(...xs) + Math.max(...xs)) / 2 * k;
      const want = Math.max(0, mid - stage.clientWidth / 2);
      if (Math.abs(stage.scrollLeft - want) > stage.clientWidth * 0.25) stage.scrollTo({ left: want, behavior: 'smooth' });
    }

    function speed() { return Number($('.pf-sel').value) || 1; }
    function tick(now) {
      if (!playing) return;
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      advance(simT + dt * speed());
      frame();
      if (sim.done && !flights.length) { playing = false; frame(); return; }
      requestAnimationFrame(tick);
    }
    function play() {
      if (sim.done && !flights.length) reset();
      playing = !playing; last = performance.now();
      if (playing) requestAnimationFrame(tick);
      frame();
    }
    $('.pf-play').addEventListener('click', play);
    $('.pf-step').addEventListener('click', () => { playing = false; const nt = sim.nextTime(); advance(nt === Infinity ? simT : nt); flights = []; frame(); });
    $('.pf-reset').addEventListener('click', () => { playing = false; reset(); });
    rootEl.addEventListener('keydown', (e) => { if (e.key === ' ' && e.target.tagName !== 'INPUT' && e.target.tagName !== 'SELECT') { e.preventDefault(); play(); } });

    setNet(opts.net);
    if (opts.autoplay) play();
    return { update: (n) => { const was = playing; playing = false; setNet(n); if (was) play(); }, play, reset: () => reset() };
  }

  root.PPRFlowView = { mount, layout };
})(typeof self !== 'undefined' ? self : this);
