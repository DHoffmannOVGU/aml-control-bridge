// AML Canvas view: three diagram views over one AutomationML file.
// Plain SVG and DOM, no framework. The host (VS Code / Theia webview, or the browser preview)
// owns the text; every edit goes through host.edit() and comes back as new text.
// SPDX-License-Identifier: MIT
(function (root) {
  'use strict';
  const M = root.AmlModel;
  const NS = 'http://www.w3.org/2000/svg';

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'class') el.className = v;
      else if (k === 'value') el.value = v;
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) el.append(c.nodeType ? c : String(c));
    return el;
  }
  function s(tag, attrs, ...children) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v);
    }
    for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) el.append(c.nodeType ? c : document.createTextNode(String(c)));
    return el;
  }
  const clip = (t, n) => (t.length > n ? t.slice(0, n - 1) + '…' : t);

  function mount(rootEl, host) {
    const st = Object.assign({ view: 'wiring', pos: {}, cam: {}, seq: null }, host.getState ? host.getState() || {} : {});
    st.pos = st.pos || {};
    st.cam = st.cam || {};
    let model = null;
    let sel = null; // { kind, id }
    let hover = null;
    const save = () => host.setState && host.setState({ view: st.view, pos: st.pos, cam: st.cam, seq: st.seq });

    // ---------------------------------------------------------------- chrome
    const tabs = ['wiring', 'hardware', 'sequence'];
    const tabLabel = { wiring: 'Signal wiring', hardware: 'Hardware', sequence: 'Sequence' };
    const tabBar = h('div', { class: 'ac-tabs', role: 'tablist' });
    const actions = h('div', { class: 'ac-actions' });
    const status = h('div', { class: 'ac-status' });
    const svg = s('svg', { class: 'ac-svg', tabindex: '0' });
    const defs = s('defs', {},
      s('marker', { id: 'ac-arrow', viewBox: '0 0 10 10', refX: '9', refY: '5', markerWidth: '7', markerHeight: '7', orient: 'auto-start-reverse' }, s('path', { d: 'M0,1 L9,5 L0,9 z', class: 'ac-arrowhead' })));
    const vp = s('g', { class: 'ac-viewport' });
    svg.append(defs, vp);
    const stage = h('div', { class: 'ac-stage' }, svg);
    const hint = h('div', { class: 'ac-hint' });
    stage.append(hint);
    const inspector = h('aside', { class: 'ac-inspector' });
    const toast = h('div', { class: 'ac-toast', role: 'status' });
    rootEl.classList.add('ac-root');
    rootEl.append(h('div', { class: 'ac-toolbar' }, tabBar, actions, status), h('div', { class: 'ac-body' }, stage, inspector), toast);

    let toastTimer;
    function say(msg, kind) {
      toast.textContent = msg;
      toast.className = 'ac-toast show ' + (kind || '');
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => (toast.className = 'ac-toast'), kind === 'error' ? 5000 : 2600);
    }

    function run(op, ...args) {
      try {
        const r = M.ops[op](model, ...args);
        if (!r.edits.length) return r;
        if (r.newId) pendingSelect = { kind: 'comp', id: r.newId };
        else if (r.newName) pendingSelect = { kind: op === 'addStep' ? 'step' : 'trans', name: r.newName };
        host.edit(r.edits, r.summary);
        return r;
      } catch (e) {
        say(e.message, 'error');
        return null;
      }
    }

    // ---------------------------------------------------------------- camera
    let cam = { x: 40, y: 40, k: 1 };
    function applyCam() { vp.setAttribute('transform', `translate(${cam.x},${cam.y}) scale(${cam.k})`); }
    function toWorld(ev) {
      const r = svg.getBoundingClientRect();
      return { x: (ev.clientX - r.left - cam.x) / cam.k, y: (ev.clientY - r.top - cam.y) / cam.k };
    }
    function fit(bounds) {
      const r = svg.getBoundingClientRect();
      if (!r.width || !bounds) return;
      const pad = 40;
      const k = Math.min(1.25, (r.width - pad * 2) / bounds.w, (r.height - pad * 2) / bounds.h);
      cam = { k, x: (r.width - bounds.w * k) / 2 - bounds.x * k, y: Math.max(pad, (r.height - bounds.h * k) / 2) - bounds.y * k };
      st.cam[st.view] = cam;
      applyCam();
      save();
    }
    svg.addEventListener('wheel', (ev) => {
      ev.preventDefault();
      const r = svg.getBoundingClientRect();
      const mx = ev.clientX - r.left, my = ev.clientY - r.top;
      const f = Math.exp(-ev.deltaY * (ev.ctrlKey ? 0.01 : 0.0015));
      const k = Math.min(3, Math.max(0.2, cam.k * f));
      cam = { k, x: mx - ((mx - cam.x) * k) / cam.k, y: my - ((my - cam.y) * k) / cam.k };
      st.cam[st.view] = cam;
      applyCam();
      save();
    }, { passive: false });

    // generic pointer drag helper
    let drag = null;
    svg.addEventListener('pointerdown', (ev) => {
      if (ev.button !== 0) return;
      const t = ev.target.closest('[data-drag]');
      svg.focus();
      if (!t && ev.target.closest('.ac-wire-hit, .ac-trans, .ac-step, .ac-ch, .ac-action')) return; // plain click targets
      if (!t) {
        drag = { kind: 'pan', sx: ev.clientX, sy: ev.clientY, cx: cam.x, cy: cam.y, moved: false };
      } else {
        const handler = dragHandlers[t.dataset.drag];
        drag = handler ? handler.start(t, ev) : null;
        if (drag) drag.sx = ev.clientX, drag.sy = ev.clientY, drag.moved = false;
      }
      if (drag) svg.setPointerCapture(ev.pointerId);
    });
    svg.addEventListener('pointermove', (ev) => {
      if (!drag) return;
      if (Math.abs(ev.clientX - drag.sx) + Math.abs(ev.clientY - drag.sy) > 3) drag.moved = true;
      if (drag.kind === 'pan') {
        cam.x = drag.cx + ev.clientX - drag.sx;
        cam.y = drag.cy + ev.clientY - drag.sy;
        applyCam();
      } else if (drag.move) drag.move(ev);
    });
    svg.addEventListener('pointerup', (ev) => {
      if (!drag) return;
      const d = drag;
      drag = null;
      if (d.kind === 'pan') {
        st.cam[st.view] = cam;
        save();
        if (!d.moved) select(null);
      } else if (d.end) d.end(ev);
    });
    const dragHandlers = {};
    const targetAt = (ev, sel) => {
      const el = document.elementFromPoint(ev.clientX, ev.clientY);
      return el && el.closest(sel);
    };

    svg.addEventListener('keydown', (ev) => {
      if ((ev.key === 'Delete' || ev.key === 'Backspace') && sel) {
        ev.preventDefault();
        deleteSelection();
      }
      if (ev.key === 'Escape') select(null);
      if (ev.key === 'f' || ev.key === 'F') fit(currentBounds);
    });

    function deleteSelection() {
      if (!sel) return;
      if (sel.kind === 'link') run('deleteLink', sel.id);
      else if (sel.kind === 'comp') run('deleteComponent', sel.id);
      else if (sel.kind === 'step' || sel.kind === 'trans') run('deleteSeqElement', currentSeq().id, sel.id);
      else if (sel.kind === 'channel') run('assignChannel', sel.id, null);
      else return say('Tags live in the tag table; delete them in the text view.', 'error');
      sel = null;
    }

    function select(x) {
      sel = x;
      render();
    }

    // ---------------------------------------------------------------- tabs / toolbar
    function renderChrome() {
      tabBar.replaceChildren(...tabs.map((t) => h('button', {
        class: 'ac-tab' + (st.view === t ? ' on' : ''), role: 'tab', 'aria-selected': String(st.view === t),
        onclick: () => { st.view = t; sel = null; save(); render(true); },
      }, tabLabel[t])));
      const a = [];
      if (st.view === 'wiring') {
        const pick = h('select', { class: 'ac-select', title: 'Add a component instance from the project type library',
          onchange: (e) => {
            const v = e.target.value;
            e.target.value = '';
            if (!v) return;
            run('addComponent', v);
          } },
        h('option', { value: '' }, '+ Add component…'),
        ...model.types.map((t) => h('option', { value: t.path }, `${t.name}${t.sequence ? ' (sequence)' : ''}`)));
        a.push(pick);
      }
      if (st.view === 'sequence' && model.sequences.length) {
        if (model.sequences.length > 1) {
          a.push(h('select', { class: 'ac-select', onchange: (e) => { st.seq = e.target.value; sel = null; save(); render(true); } },
            ...model.sequences.map((q) => h('option', { value: q.id, selected: q.id === currentSeq().id }, q.name))));
        }
        a.push(h('button', { class: 'ac-btn', onclick: () => {
          const after = sel && sel.kind === 'step' ? sel.id : null;
          run('addStep', currentSeq().id, after);
        } }, '+ Step'));
      }
      if (sel && ['link', 'comp', 'step', 'trans', 'channel'].includes(sel.kind)) a.push(h('button', { class: 'ac-btn', onclick: deleteSelection, title: 'Delete (Del)' }, 'Delete'));
      a.push(h('button', { class: 'ac-btn ghost', onclick: () => fit(currentBounds), title: 'Fit to view (F)' }, 'Fit'));
      if (st.view === 'wiring') a.push(h('button', { class: 'ac-btn ghost', title: 'Forget dragged positions', onclick: () => { st.pos = {}; save(); render(true); } }, 'Auto-layout'));
      actions.replaceChildren(...a);
    }
    let pendingSelect = null;

    // ---------------------------------------------------------------- wiring view
    const TW = 196, TH = 30, TG = 8;
    const BW = 200, BH = 44, PR = 22;
    function wiringLayout() {
      const comps = model.components;
      const succ = new Map(comps.map((c) => [c.id, new Set()]));
      for (const l of model.wiring) if (l.a.kind === 'port' && l.b.kind === 'port') succ.get(l.a.comp.id).add(l.b.comp.id);
      // break feedback loops (DFS back edges), then longest-path layering
      const state = new Map(), back = new Set();
      const dfs = (u) => {
        state.set(u, 1);
        for (const v of succ.get(u)) {
          if (state.get(v) === 1) back.add(u + '>' + v);
          else if (!state.get(v)) dfs(v);
        }
        state.set(u, 2);
      };
      for (const c of comps) if (!state.get(c.id)) dfs(c.id);
      const layer = new Map(comps.map((c) => [c.id, 0]));
      for (let i = 0; i < comps.length; i++) {
        let changed = false;
        for (const [a, ss] of succ) for (const b of ss) {
          if (back.has(a + '>' + b)) continue;
          if (layer.get(b) < layer.get(a) + 1) { layer.set(b, layer.get(a) + 1); changed = true; }
        }
        if (!changed) break;
      }
      const nLayers = Math.max(1, ...layer.values()) + (comps.length ? 1 : 0);
      const colX = (i) => TW + 110 + i * (BW + 120);
      const outX = colX(nLayers) - 20;
      const pos = {};
      const blockH = (c) => BH + Math.max(1, Math.max(c.ports.filter((p) => p.dir === 'in').length, c.ports.filter((p) => p.dir === 'out').length)) * PR + 10;
      // input tags first, by document order, to seed the barycenters
      const inTags = model.tags.filter((t) => t.io === 'in');
      const outTags = model.tags.filter((t) => t.io === 'out');
      const used = new Set();
      for (const l of model.wiring) for (const e of [l.a, l.b]) if (e.kind === 'tag') used.add(e.tag.key);
      let y = 0;
      for (const t of inTags) { pos[t.key] = { x: 0, y }; y += TH + TG; }
      const portY = (ref) => {
        const e = endpointPos(ref, pos);
        return e ? e.y : null;
      };
      for (let L = 0; L < nLayers; L++) {
        const col = comps.filter((c) => layer.get(c.id) === L);
        const bary = (c) => {
          const ys = [];
          for (const l of model.wiring) {
            if (l.b.kind === 'port' && l.b.comp.id === c.id) { const v = portY(l.a.ref); if (v !== null) ys.push(v); }
          }
          return ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : 1e9;
        };
        const ordered = col.map((c, i) => ({ c, b: bary(c), i })).sort((p, q) => p.b - q.b || p.i - q.i);
        let yy = 0;
        for (const { c, b } of ordered) {
          const hgt = blockH(c);
          const want = b < 1e8 ? Math.max(yy, b - hgt / 2) : yy;
          pos[c.id] = { x: colX(L), y: want };
          yy = want + hgt + 36;
        }
      }
      // re-sort input tags by their consumers, unused at the bottom
      const consumerY = (t) => {
        const ys = [];
        for (const l of model.wiring) if (l.a.ref === t.key && l.b.kind === 'port') { const v = portY(l.b.ref); if (v !== null) ys.push(v); }
        return ys.length ? Math.min(...ys) : 1e9;
      };
      y = 0;
      for (const t of inTags.map((t, i) => ({ t, k: used.has(t.key) ? consumerY(t) : 2e9, i })).sort((p, q) => p.k - q.k || p.i - q.i).map((x) => x.t)) {
        pos[t.key] = { x: 0, y };
        y += TH + TG;
      }
      const producerY = (t) => {
        for (const l of model.wiring) if (l.b.ref === t.key) { const v = portY(l.a.ref); if (v !== null) return v; }
        return 1e9;
      };
      y = 0;
      for (const t of outTags.map((t, i) => ({ t, k: used.has(t.key) ? producerY(t) : 2e9, i })).sort((p, q) => p.k - q.k || p.i - q.i).map((x) => x.t)) {
        pos[t.key] = { x: outX, y };
        y += TH + TG;
      }
      for (const k of Object.keys(pos)) if (st.pos[k]) pos[k] = st.pos[k];
      return { pos, used, blockH };
    }

    function endpointPos(ref, pos) {
      const t = model.tags.find((x) => x.key === ref);
      if (t) {
        const p = pos[t.key];
        if (!p) return null;
        return t.io === 'in' ? { x: p.x + TW, y: p.y + TH / 2, side: 1 } : { x: p.x, y: p.y + TH / 2, side: -1 };
      }
      const i = ref.lastIndexOf(':');
      const c = model.components.find((x) => x.id === ref.slice(0, i));
      if (!c || !pos[c.id]) return null;
      const p = pos[c.id];
      const name = ref.slice(i + 1);
      const ins = c.ports.filter((q) => q.dir === 'in'), outs = c.ports.filter((q) => q.dir === 'out');
      let k = ins.findIndex((q) => q.name === name);
      if (k >= 0) return { x: p.x, y: p.y + BH + k * PR + PR / 2, side: -1 };
      k = outs.findIndex((q) => q.name === name);
      if (k >= 0) return { x: p.x + BW, y: p.y + BH + k * PR + PR / 2, side: 1 };
      return null;
    }

    const wirePath = (a, b) => {
      const dx = Math.max(50, Math.abs(b.x - a.x) * 0.45);
      return `M${a.x},${a.y} C${a.x + dx * a.side},${a.y} ${b.x + dx * b.side},${b.y} ${b.x},${b.y}`;
    };

    function renderWiring() {
      const { pos, used, blockH } = wiringLayout();
      const gWires = s('g', { class: 'ac-wires' });
      const gNodes = s('g');
      const focus = sel && (sel.kind === 'comp' || sel.kind === 'tag') ? sel.id : hover;
      const touches = (l, id) => id && (l.refA.startsWith(id + ':') || l.refB.startsWith(id + ':') || l.refA === id || l.refB === id);
      for (const l of model.wiring) {
        const a = endpointPos(l.a.ref, pos), b = endpointPos(l.b.ref, pos);
        if (!a || !b) continue;
        const on = sel && sel.kind === 'link' && sel.id === l.start;
        const lit = touches(l, focus);
        const d = wirePath(a, b);
        gWires.append(s('g', { class: 'ac-wire' + (on ? ' sel' : '') + (lit ? ' lit' : '') + (focus && !lit && !on ? ' dim' : '') },
          s('path', { d, class: 'ac-wire-line' }),
          s('path', { d, class: 'ac-wire-hit', onclick: (e) => { e.stopPropagation(); select({ kind: 'link', id: l.start }); } },
            s('title', {}, `${l.a.label} → ${l.b.label}`))));
      }
      // tags
      for (const t of model.tags) {
        const p = pos[t.key];
        const isSel = sel && sel.kind === 'tag' && sel.id === t.key;
        const portX = t.io === 'in' ? TW : 0;
        const ch = t.channel ? `${t.channel.io === 'in' ? 'I' : 'Q'}${t.address || t.channel.number}` : '';
        gNodes.append(s('g', { class: `ac-tag ${t.io}` + (used.has(t.key) ? '' : ' unused') + (isSel ? ' sel' : ''), transform: `translate(${p.x},${p.y})`,
          'data-drag': 'node', 'data-id': t.key,
          onpointerenter: () => { hover = t.key; refreshHover(); }, onpointerleave: () => { hover = null; refreshHover(); } },
          s('rect', { width: TW, height: TH, rx: 15, class: 'ac-tag-body' }),
          s('text', { x: t.io === 'in' ? 14 : 22, y: TH / 2 + 4, class: 'ac-tag-name' }, clip(t.name, 18)),
          s('text', { x: t.io === 'in' ? TW - 22 : TW - 14, y: TH / 2 + 4, class: 'ac-tag-addr', 'text-anchor': 'end' }, ch),
          s('circle', { cx: portX, cy: TH / 2, r: 6, class: 'ac-port', 'data-drag': 'port', 'data-ref': t.key }),
          s('title', {}, `${t.name} (${t.dataType}, ${t.io === 'in' ? 'input' : 'output'} tag)${t.comment ? '\n' + t.comment : ''}${used.has(t.key) ? '' : '\nNot used by the control application'}`)));
      }
      // components
      for (const c of model.components) {
        const p = pos[c.id];
        const type = model.types.find((t) => t.path === c.type);
        const ins = c.ports.filter((q) => q.dir === 'in'), outs = c.ports.filter((q) => q.dir === 'out');
        const isSel = sel && sel.kind === 'comp' && sel.id === c.id;
        const g = s('g', { class: 'ac-block' + (isSel ? ' sel' : '') + (type && type.sequence ? ' seq' : ''), transform: `translate(${p.x},${p.y})`,
          onpointerenter: () => { hover = c.id; refreshHover(); }, onpointerleave: () => { hover = null; refreshHover(); } },
          s('rect', { width: BW, height: blockH(c), rx: 8, class: 'ac-block-body', 'data-drag': 'node', 'data-id': c.id }),
          s('path', { d: `M0,8 a8,8 0 0 1 8,-8 h${BW - 16} a8,8 0 0 1 8,8 v${BH - 12} h-${BW} z`, class: 'ac-block-head', 'data-drag': 'node', 'data-id': c.id }),
          s('text', { x: 12, y: 19, class: 'ac-block-name', 'pointer-events': 'none' }, clip(c.name, 22)),
          s('text', { x: 12, y: 34, class: 'ac-block-type', 'pointer-events': 'none' }, (type && type.sequence ? '◇ ' : '') + (c.type.split('/').pop() || '?')));
        ins.forEach((q, i) => {
          const y = BH + i * PR + PR / 2;
          g.append(s('circle', { cx: 0, cy: y, r: 6, class: 'ac-port in', 'data-drag': 'port', 'data-ref': c.id + ':' + q.name }, s('title', {}, `${q.name}: ${q.dataType}`)),
            s('text', { x: 12, y: y + 4, class: 'ac-port-name', 'pointer-events': 'none' }, q.name));
        });
        outs.forEach((q, i) => {
          const y = BH + i * PR + PR / 2;
          g.append(s('circle', { cx: BW, cy: y, r: 6, class: 'ac-port out', 'data-drag': 'port', 'data-ref': c.id + ':' + q.name }, s('title', {}, `${q.name}: ${q.dataType}`)),
            s('text', { x: BW - 12, y: y + 4, class: 'ac-port-name', 'text-anchor': 'end', 'pointer-events': 'none' }, q.name));
        });
        gNodes.append(g);
      }
      const ghost = s('path', { class: 'ac-wire-ghost', d: '' });
      vp.replaceChildren(
        s('text', { x: 0, y: -18, class: 'ac-col-title' }, 'Input tags'),
        s('text', { x: (pos[(model.tags.find((t) => t.io === 'out') || {}).key] || { x: 0 }).x, y: -18, class: 'ac-col-title' }, 'Output tags'),
        model.app ? s('text', { x: TW + 110, y: -18, class: 'ac-col-title' }, model.app.attrs.Name) : null,
        gWires, gNodes, ghost);

      dragHandlers.node = {
        start(t, ev) {
          const id = t.dataset.id;
          const p0 = pos[id];
          const w0 = toWorld(ev);
          const g = t.closest('g.ac-tag, g.ac-block');
          return {
            move(e) {
              const w = toWorld(e);
              const np = { x: Math.round(p0.x + w.x - w0.x), y: Math.round(p0.y + w.y - w0.y) };
              pos[id] = np;
              g.setAttribute('transform', `translate(${np.x},${np.y})`);
              redrawWires();
            },
            end() {
              if (this.moved) { st.pos[id] = pos[id]; save(); }
              else select({ kind: model.tags.some((x) => x.key === id) ? 'tag' : 'comp', id });
            },
          };
        },
      };
      dragHandlers.port = {
        start(t) {
          const ref = t.dataset.ref;
          const a = endpointPos(ref, pos);
          svg.classList.add('connecting');
          return {
            move(e) {
              const w = toWorld(e);
              ghost.setAttribute('d', wirePath(a, { x: w.x, y: w.y, side: -a.side }));
            },
            end(e) {
              svg.classList.remove('connecting');
              ghost.setAttribute('d', '');
              const target = targetAt(e, '[data-ref]');
              if (target && target.dataset.ref !== ref) {
                const r = run('connect', ref, target.dataset.ref);
                if (r) say(r.summary);
              } else if (!this.moved) say('Drag from a port to another port to connect them.');
            },
          };
        },
      };
      function redrawWires() {
        let i = 0;
        const groups = gWires.children;
        for (const l of model.wiring) {
          const a = endpointPos(l.a.ref, pos), b = endpointPos(l.b.ref, pos);
          if (!a || !b) continue;
          const d = wirePath(a, b);
          for (const p of groups[i].children) p.setAttribute('d', d);
          i++;
        }
      }
      // bounds
      let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
      for (const [id, p] of Object.entries(pos)) {
        const c = model.components.find((q) => q.id === id);
        const w = c ? BW : TW, hh = c ? blockH(c) : TH;
        x1 = Math.min(x1, p.x); y1 = Math.min(y1, p.y - 30); x2 = Math.max(x2, p.x + w); y2 = Math.max(y2, p.y + hh);
      }
      hint.textContent = 'Drag from a port to another port to wire. Click a wire and press Delete to remove it. Drag blocks to arrange.';
      return isFinite(x1) ? { x: x1, y: y1, w: x2 - x1, h: y2 - y1 } : null;
    }
    function refreshHover() {
      if (st.view !== 'wiring' || (sel && (sel.kind === 'comp' || sel.kind === 'tag'))) return;
      // cheap class toggle instead of a full re-render
      const focus = hover;
      for (const g of vp.querySelectorAll('.ac-wire')) g.classList.remove('lit', 'dim');
      if (!focus) return;
      let i = 0;
      const groups = vp.querySelectorAll('.ac-wire');
      for (const l of model.wiring) {
        const g = groups[i++];
        if (!g) break;
        const lit = l.refA.startsWith(focus + ':') || l.refB.startsWith(focus + ':') || l.refA === focus || l.refB === focus;
        g.classList.add(lit ? 'lit' : 'dim');
      }
    }

    // ---------------------------------------------------------------- hardware view
    const CH = 22, MW = 230;
    function renderHardware() {
      const g = s('g');
      let x = 0, maxY = 0;
      for (const dev of model.hardware) {
        const md = dev.items.some((i) => i.depth === 1) ? 1 : 0;
        const racks = md === 1 ? dev.items.filter((i) => i.depth === 0) : [];
        const modules = [];
        for (const it of dev.items) {
          if (it.depth === md) modules.push({ ...it, subs: [] });
          else if (it.depth > md && modules.length) modules[modules.length - 1].subs.push(it);
        }
        modules.sort((a, b) => a.position - b.position);
        const top = 56;
        const modH = Math.max(150, ...modules.map((m) => 64 + m.channels.length * CH + m.subs.filter((s2) => s2.kind === 'Node' || s2.address).length * 40 + 16));
        const rackW = modules.length * (MW + 14) + 26;
        g.append(s('text', { x, y: 0, class: 'ac-dev-title' }, dev.name),
          s('text', { x, y: 18, class: 'ac-dev-sub' }, [dev.type, racks.map((r) => `${r.name} ${r.order}`).join(', ')].filter(Boolean).join(' · ')),
          s('rect', { x, y: top - 14, width: rackW, height: modH + 28, rx: 10, class: 'ac-rack' }),
          s('text', { x: x + 12, y: top - 20, class: 'ac-col-title' }, racks[0] ? racks[0].name : ''));
        let mx = x + 13;
        for (const mod of modules) {
          const mg = s('g', { transform: `translate(${mx},${top})` });
          mg.append(s('rect', { width: MW, height: modH, rx: 6, class: 'ac-module' + (mod.kind === 'CPU' ? ' cpu' : '') }),
            s('text', { x: 12, y: 20, class: 'ac-mod-name' }, clip(mod.name, 26)),
            s('text', { x: 12, y: 36, class: 'ac-mod-sub' }, clip([mod.typeName, mod.order].filter(Boolean).join(' · '), 34)),
            s('text', { x: MW - 10, y: 20, class: 'ac-mod-slot', 'text-anchor': 'end' }, 'slot ' + mod.position));
          let y = 54;
          for (const c of mod.channels) {
            const isSel = sel && sel.kind === 'channel' && sel.id === c.ref;
            const row = s('g', { class: 'ac-ch ' + c.io + (c.tag ? ' wired' : ' free') + (isSel ? ' sel' : ''), transform: `translate(0,${y})`, 'data-chref': c.ref, 'data-io': c.io,
              onclick: () => select({ kind: 'channel', id: c.ref }) },
              s('rect', { x: 6, y: 0, width: MW - 12, height: CH - 3, rx: 4, class: 'ac-ch-bg' }),
              s('circle', { cx: 18, cy: (CH - 3) / 2, r: 4.5, class: 'ac-led' }),
              s('text', { x: 30, y: CH / 2 + 2, class: 'ac-ch-num' }, `${c.io === 'in' ? 'I' : 'Q'} ${c.number}`));
            if (c.tag) {
              row.append(s('g', { class: 'ac-chip', 'data-drag': 'chip', 'data-tag': c.tag.key, 'data-io': c.io },
                s('rect', { x: 66, y: 2, width: MW - 80, height: CH - 7, rx: 7, class: 'ac-chip-bg' }),
                s('text', { x: 74, y: CH / 2 + 2, class: 'ac-chip-text' }, clip(c.tag.name, 20)),
                s('title', {}, `${c.tag.name}${c.tag.comment ? ': ' + c.tag.comment : ''}\nDrag onto another channel to rewire`)));
            } else row.append(s('text', { x: 74, y: CH / 2 + 2, class: 'ac-ch-free' }, 'free'));
            mg.append(row);
            y += CH;
          }
          for (const sub of mod.subs) {
            if (!(sub.kind === 'Node' || sub.address)) continue;
            mg.append(s('rect', { x: 8, y: y + 6, width: MW - 16, height: 32, rx: 5, class: 'ac-port-card' }),
              s('text', { x: 18, y: y + 20, class: 'ac-mod-sub' }, `${sub.name} · ${sub.address || ''}`),
              s('text', { x: 18, y: y + 33, class: 'ac-mod-sub dim' }, 'Ethernet node'));
            y += 40;
          }
          g.append(mg);
          mod._x = mx;
          mx += MW + 14;
        }
        // network
        const netY = top + modH + 70;
        for (const net of model.nets) {
          g.append(s('rect', { x, y: netY, width: rackW, height: 30, rx: 15, class: 'ac-net' }),
            s('text', { x: x + 16, y: netY + 20, class: 'ac-net-text' }, `${net.name} · ${net.type} subnet`));
          for (const node of net.nodes) {
            const mod = modules.find((m) => m.subs.some((s2) => s2.name === node.name));
            if (!mod) continue;
            const nx = mod._x + MW / 2;
            g.append(s('line', { x1: nx, y1: top + modH, x2: nx, y2: netY, class: 'ac-net-drop' }),
              s('text', { x: nx + 8, y: netY - 10, class: 'ac-mod-sub' }, node.address));
          }
        }
        maxY = Math.max(maxY, netY + 40);
        x += rackW + 60;
      }
      // unassigned tags tray
      const free = model.tags.filter((t) => !t.channel);
      const tray = s('g', { transform: `translate(${x},56)` }, s('text', { x: 0, y: -20, class: 'ac-col-title' }, 'Tags without a channel'));
      if (!free.length) tray.append(s('text', { x: 0, y: 4, class: 'ac-mod-sub' }, 'All tags have a channel.'));
      free.forEach((t, i) => tray.append(s('g', { class: 'ac-chip ' + t.io, transform: `translate(0,${i * 26})`, 'data-drag': 'chip', 'data-tag': t.key, 'data-io': t.io },
        s('rect', { width: 170, height: 20, rx: 8, class: 'ac-chip-bg' }), s('text', { x: 8, y: 14, class: 'ac-chip-text' }, `${t.io === 'in' ? 'I' : 'Q'}  ${t.name}`))));
      g.append(tray);
      vp.replaceChildren(g);

      const ghost = s('g', { class: 'ac-chip ghost', 'pointer-events': 'none' }, s('rect', { width: 150, height: 18, rx: 8, class: 'ac-chip-bg' }), s('text', { x: 8, y: 13, class: 'ac-chip-text' }, ''));
      dragHandlers.chip = {
        start(t) {
          const key = t.dataset.tag, io = t.dataset.io;
          const tag = model.tags.find((q) => q.key === key);
          ghost.querySelector('text').textContent = tag.name;
          return {
            move(e) {
              if (!ghost.parentNode) vp.append(ghost);
              const w = toWorld(e);
              ghost.setAttribute('transform', `translate(${w.x + 8},${w.y - 9})`);
              for (const r of vp.querySelectorAll('.ac-ch.drop')) r.classList.remove('drop');
              const row = targetAt(e, '[data-chref]');
              if (row && row.dataset.io === io) row.classList.add('drop');
            },
            end(e) {
              ghost.remove();
              const row = targetAt(e, '[data-chref]');
              if (!this.moved) { const ch = t.closest('[data-chref]'); if (ch) select({ kind: 'channel', id: ch.dataset.chref }); return; }
              if (!row) return render();
              if (row.dataset.io !== io) { say(`${tag.name} is an ${io === 'in' ? 'input' : 'output'} tag; drop it on an ${io === 'in' ? 'input' : 'output'} channel.`, 'error'); return render(); }
              const r = run('assignChannel', row.dataset.chref, key);
              if (r) say(r.summary);
            },
          };
        },
      };
      hint.textContent = 'Drag a tag onto another channel to rewire it. Click a channel to pick its tag in the side panel.';
      return { x: 0, y: -20, w: x + 180, h: maxY + 20 };
    }

    // ---------------------------------------------------------------- sequence view
    const SW = 160, SH = 46, GAP = 112;
    function currentSeq() {
      return model.sequences.find((q) => q.id === st.seq) || model.sequences[0];
    }
    const KW = new Set(['AND', 'OR', 'NOT', 'XOR', 'TRUE', 'FALSE', 'MOD']);
    function unknownIds(seq, expr) {
      const known = new Set([...seq.ports.map((p) => p.name), ...seq.vars.map((v) => v.name)]);
      return (expr.match(/[A-Za-z_]\w*/g) || []).filter((w) => !KW.has(w.toUpperCase()) && !known.has(w));
    }
    function renderSequence() {
      const seq = currentSeq();
      if (!seq) {
        vp.replaceChildren(s('text', { x: 0, y: 0, class: 'ac-mod-sub' }, 'No SequenceType component in this file.'));
        hint.textContent = '';
        return { x: -100, y: -40, w: 400, h: 100 };
      }
      const steps = [...seq.steps].sort((a, b) => (b.initial - a.initial) || 0);
      const idx = new Map(steps.map((p, i) => [p.name, i]));
      const sy = (i) => i * (SH + GAP);
      const gT = s('g'), gS = s('g');
      const straightUsed = new Set();
      let leftLane = 0, rightLane = 0;
      let minX = -SW / 2, maxX = SW / 2 + 160;
      const bar = (x, y, t, horizontalText) => {
        const bad = unknownIds(seq, t.condition);
        const isSel = sel && sel.kind === 'trans' && sel.id === t.id;
        return s('g', { class: 'ac-trans' + (isSel ? ' sel' : '') + (bad.length ? ' bad' : ''), onclick: (e) => { e.stopPropagation(); select({ kind: 'trans', id: t.id }); } },
          s('rect', { x: x - 26, y: y - 10, width: 52, height: 20, class: 'ac-trans-hit' }),
          s('line', { x1: x - 18, y1: y, x2: x + 18, y2: y, class: 'ac-trans-bar' }),
          s('text', { x: x + (horizontalText < 0 ? -26 : 26), y: y - 3, class: 'ac-trans-name', 'text-anchor': horizontalText < 0 ? 'end' : 'start' }, t.name),
          s('text', { x: x + (horizontalText < 0 ? -26 : 26), y: y + 13, class: 'ac-trans-cond', 'text-anchor': horizontalText < 0 ? 'end' : 'start' }, clip(t.condition || 'TRUE', 34)),
          s('title', {}, `${t.name}: ${t.from} → ${t.to}\n${t.condition}${bad.length ? '\nUnknown: ' + bad.join(', ') : ''}`));
      };
      for (const t of seq.transitions) {
        const fi = idx.get(t.from), ti = idx.get(t.to);
        if (fi === undefined || ti === undefined) continue;
        const fy = sy(fi) + SH, ty = sy(ti);
        if (ti === fi + 1 && !straightUsed.has(fi)) {
          straightUsed.add(fi);
          gT.append(s('line', { x1: 0, y1: fy, x2: 0, y2: ty, class: 'ac-flow', 'marker-end': 'url(#ac-arrow)' }), bar(0, (fy + ty) / 2, t, 1));
          continue;
        }
        const forward = ti > fi;
        const lane = forward ? SW / 2 + 70 + rightLane++ * 150 : -SW / 2 - 50 - leftLane++ * 150;
        const startX = forward ? SW / 4 : -SW / 4;
        const d = `M${startX},${fy} V${fy + 22} H${lane} V${ty - 22} H${forward ? SW / 4 : -SW / 4} V${ty}`;
        gT.append(s('path', { d, class: 'ac-flow', 'marker-end': 'url(#ac-arrow)' }), bar(lane, (fy + 22 + ty - 22) / 2, t, forward ? 1 : -1));
        minX = Math.min(minX, lane - 220);
        maxX = Math.max(maxX, lane + 220);
      }
      steps.forEach((p, i) => {
        const y = sy(i);
        const isSel = sel && sel.kind === 'step' && sel.id === p.id;
        const lines = p.action.split('\n').filter(Boolean);
        const g = s('g', { class: 'ac-step' + (p.initial ? ' initial' : '') + (isSel ? ' sel' : ''), transform: `translate(${-SW / 2},${y})`, 'data-step': p.name },
          s('rect', { width: SW, height: SH, rx: 4, class: 'ac-step-body', onclick: (e) => { e.stopPropagation(); select({ kind: 'step', id: p.id }); } }),
          p.initial ? s('rect', { x: 4, y: 4, width: SW - 8, height: SH - 8, rx: 2, class: 'ac-step-inner', 'pointer-events': 'none' }) : null,
          s('text', { x: SW / 2, y: SH / 2 + 5, class: 'ac-step-name', 'text-anchor': 'middle', 'pointer-events': 'none' }, p.name),
          s('circle', { cx: SW / 2, cy: SH, r: 5, class: 'ac-step-handle', 'data-drag': 'stepout', 'data-step': p.name }, s('title', {}, 'Drag onto another step to add a transition')));
        if (lines.length) {
          const ag = s('g', { transform: `translate(${SW + 14},0)`, class: 'ac-action', onclick: (e) => { e.stopPropagation(); select({ kind: 'step', id: p.id }); } },
            s('rect', { width: 190, height: Math.max(SH, 10 + lines.length * 15), rx: 3, class: 'ac-action-box' }),
            s('line', { x1: -14, y1: SH / 2, x2: 0, y2: SH / 2, class: 'ac-flow thin' }),
            ...lines.slice(0, 5).map((ln, k) => s('text', { x: 8, y: 16 + k * 15, class: 'ac-action-text' }, clip(ln, 28))));
          g.append(ag);
        }
        gS.append(g);
      });
      const ghost = s('path', { class: 'ac-wire-ghost', d: '' });
      vp.replaceChildren(gT, gS, ghost);
      dragHandlers.stepout = {
        start(t) {
          const from = t.dataset.step;
          const i = idx.get(from);
          const a = { x: 0, y: sy(i) + SH };
          return {
            move(e) { const w = toWorld(e); ghost.setAttribute('d', `M${a.x},${a.y} L${w.x},${w.y}`); },
            end(e) {
              ghost.setAttribute('d', '');
              const target = targetAt(e, '[data-step]');
              if (!target || !this.moved) return;
              const r = run('addTransition', seq.id, from, target.dataset.step);
              if (r) say(r.summary);
            },
          };
        },
      };
      hint.textContent = 'Drag from the dot under a step onto another step to add a transition. Click a transition to edit its condition.';
      return { x: minX, y: -30, w: maxX - minX + 120, h: sy(steps.length) + 20 };
    }

    // ---------------------------------------------------------------- inspector
    function field(label, input) { return h('label', { class: 'ac-field' }, h('span', {}, label), input); }
    function textInput(value, onCommit, opts = {}) {
      const el = h(opts.multi ? 'textarea' : 'input', { class: 'ac-input' + (opts.mono ? ' mono' : ''), value, rows: opts.rows, spellcheck: 'false' });
      if (opts.multi) el.value = value;
      const commit = () => { if (el.value !== value) { value = el.value; onCommit(el.value); } };
      el.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && (!opts.multi || e.ctrlKey || e.metaKey)) { e.preventDefault(); commit(); }
        if (e.key === 'Escape') { el.value = value; el.blur(); }
      });
      el.addEventListener('blur', commit);
      return el;
    }
    const revealBtn = (start, label) => h('button', { class: 'ac-link', onclick: () => host.reveal(start) }, label || 'Show in text');
    const kv = (k, v) => h('div', { class: 'ac-kv' }, h('span', {}, k), h('span', {}, v));

    function renderInspector() {
      const parts = [];
      if (st.view === 'wiring') {
        if (sel && sel.kind === 'comp') {
          const c = model.components.find((x) => x.id === sel.id);
          const type = c && model.types.find((t) => t.path === c.type);
          if (c) {
            parts.push(h('h3', {}, 'Component'),
              field('Name', textInput(c.name, (v) => run('rename', c.id, v))),
              kv('Type', c.type), type && type.comment ? h('p', { class: 'ac-muted' }, type.comment) : null,
              h('h4', {}, 'Ports'),
              h('ul', { class: 'ac-list' }, c.ports.map((p) => {
                const ref = c.id + ':' + p.name;
                const peers = model.wiring.filter((l) => l.refA === ref || l.refB === ref).map((l) => (l.refA === ref ? l.b : l.a).label);
                return h('li', {}, h('span', { class: 'ac-dir ' + p.dir }, p.dir === 'in' ? 'IN' : 'OUT'), ` ${p.name} `, h('span', { class: 'ac-muted' }, peers.length ? (p.dir === 'in' ? '← ' : '→ ') + peers.join(', ') : 'open'));
              })),
              type && type.sequence ? h('button', { class: 'ac-btn', onclick: () => { st.view = 'sequence'; st.seq = (model.sequences.find((q) => q.path === c.type) || {}).id; sel = null; save(); render(true); } }, 'Open sequence') : null,
              h('div', { class: 'ac-row' }, revealBtn(c.start), h('button', { class: 'ac-link danger', onclick: deleteSelection }, 'Delete component')));
          }
        } else if (sel && sel.kind === 'tag') {
          const t = model.tags.find((x) => x.key === sel.id);
          if (t) parts.push(h('h3', {}, (t.io === 'in' ? 'Input' : 'Output') + ' tag'), kv('Name', t.name), kv('Data type', t.dataType), kv('Address', t.address),
            kv('Channel', t.channel ? `${t.channel.module} · ${t.channel.channel}` : 'none'), t.comment ? h('p', { class: 'ac-muted' }, t.comment) : null,
            h('div', { class: 'ac-row' }, revealBtn(t.start), h('button', { class: 'ac-link', onclick: () => { st.view = 'hardware'; sel = null; save(); render(true); } }, 'Show in hardware')));
        } else if (sel && sel.kind === 'link') {
          const l = model.links.find((x) => x.start === sel.id);
          if (l) parts.push(h('h3', {}, 'Signal link'), kv('From', l.a.label), kv('To', l.b.label), kv('CAEX', 'InternalLink'), h('p', { class: 'ac-muted mono' }, l.name),
            h('div', { class: 'ac-row' }, revealBtn(l.start), h('button', { class: 'ac-link danger', onclick: deleteSelection }, 'Delete link')));
        }
        if (!parts.length) {
          const unused = model.tags.filter((t) => !model.wiring.some((l) => l.refA === t.key || l.refB === t.key));
          parts.push(h('h3', {}, model.app ? model.app.attrs.Name : 'No control application'),
            kv('Components', String(model.components.length)), kv('Signal links', String(model.wiring.length)), kv('Tags', String(model.tags.length)),
            unused.length ? h('p', { class: 'ac-muted' }, `Unused tags: ${unused.map((t) => t.name).join(', ')}`) : null,
            h('h4', {}, 'Type library'),
            h('ul', { class: 'ac-list' }, model.types.map((t) => h('li', {}, h('button', { class: 'ac-link', title: 'Add an instance', onclick: () => run('addComponent', t.path) }, '+ ' + t.name), ' ', h('span', { class: 'ac-muted' }, t.comment)))));
        }
      } else if (st.view === 'hardware') {
        let ch = null;
        for (const d of model.hardware) for (const it of d.items) for (const c of it.channels) if (sel && sel.kind === 'channel' && c.ref === sel.id) ch = c;
        if (ch) {
          const options = model.tags.filter((t) => t.io === ch.io);
          parts.push(h('h3', {}, `Channel ${ch.io === 'in' ? 'I' : 'Q'} ${ch.number}`), kv('Module', ch.module), kv('Name', ch.name), kv('Kind', `${ch.type} ${ch.io === 'in' ? 'input' : 'output'}`),
            field('Tag', h('select', { class: 'ac-select wide', onchange: (e) => { const r = run('assignChannel', ch.ref, e.target.value || null); if (r) say(r.summary); } },
              h('option', { value: '' }, '(free)'),
              ...options.map((t) => h('option', { value: t.key, selected: ch.tag && ch.tag.key === t.key }, t.name + (t.channel && !(ch.tag && ch.tag.key === t.key) ? `  (now on ${t.channel.io === 'in' ? 'I' : 'Q'} ${t.channel.number})` : ''))))),
            ch.tag && ch.tag.comment ? h('p', { class: 'ac-muted' }, ch.tag.comment) : null,
            ch.linkStart !== null ? h('div', { class: 'ac-row' }, revealBtn(ch.linkStart, 'Show link in text')) : null);
        } else {
          for (const d of model.hardware) {
            parts.push(h('h3', {}, d.name), kv('Type', d.type));
            for (const it of d.items.filter((i) => i.channels.length)) {
              parts.push(kv(it.name, `${it.channels.filter((c) => c.tag).length} of ${it.channels.length} channels used`));
            }
          }
          for (const n of model.nets) parts.push(h('h4', {}, `Network ${n.name}`), ...n.nodes.map((x) => kv(x.name, `${x.address} (${x.device})`)));
        }
      } else if (st.view === 'sequence') {
        const seq = currentSeq();
        if (seq && sel && sel.kind === 'step') {
          const p = seq.steps.find((x) => x.id === sel.id);
          if (p) parts.push(h('h3', {}, 'Step'),
            field('Name', textInput(p.name, (v) => run('rename', p.id, v))),
            h('label', { class: 'ac-check' }, h('input', { type: 'checkbox', checked: p.initial, disabled: p.initial, onchange: () => run('setInitial', seq.id, p.id) }), ' Initial step'),
            field('Action (ST, runs every cycle while active)', textInput(p.action, (v) => run('setAction', p.id, v), { multi: true, mono: true, rows: 6 })),
            h('p', { class: 'ac-muted' }, 'Ctrl+Enter or leaving the field writes it to the file.'),
            h('div', { class: 'ac-row' }, revealBtn(p.start), h('button', { class: 'ac-link danger', onclick: deleteSelection }, 'Delete step')));
        } else if (seq && sel && sel.kind === 'trans') {
          const t = seq.transitions.find((x) => x.id === sel.id);
          if (t) {
            const bad = unknownIds(seq, t.condition);
            parts.push(h('h3', {}, 'Transition'), kv('Name', t.name), kv('From', t.from), kv('To', t.to),
              field('Condition (ST expression)', textInput(t.condition, (v) => run('setCondition', t.id, v), { mono: true })),
              bad.length ? h('p', { class: 'ac-warn' }, `Unknown name${bad.length > 1 ? 's' : ''}: ${bad.join(', ')}`) : null,
              h('p', { class: 'ac-muted' }, 'Available: ' + [...seq.ports.map((x) => x.name), ...seq.vars.map((v) => v.name)].join(', ')),
              h('div', { class: 'ac-row' }, revealBtn(t.start), h('button', { class: 'ac-link danger', onclick: deleteSelection }, 'Delete transition')));
          }
        }
        if (seq && !parts.length) {
          parts.push(h('h3', {}, seq.name), kv('Kind', 'SequenceType'), kv('Used by', seq.instances.join(', ') || 'no instance'),
            kv('Steps', String(seq.steps.length)), kv('Transitions', String(seq.transitions.length) + ' (listed order is priority)'),
            h('h4', {}, 'Interface'),
            h('ul', { class: 'ac-list' }, seq.ports.map((p) => h('li', {}, h('span', { class: 'ac-dir ' + p.dir }, p.dir === 'in' ? 'IN' : 'OUT'), ` ${p.name} `, h('span', { class: 'ac-muted' }, p.dataType))),
              seq.vars.map((v) => h('li', {}, h('span', { class: 'ac-dir var' }, 'VAR'), ` ${v.name} `, h('span', { class: 'ac-muted' }, v.dataType)))),
            h('div', { class: 'ac-row' }, revealBtn(seq.start)));
        }
      }
      inspector.replaceChildren(...parts.filter(Boolean));
    }

    // ---------------------------------------------------------------- render loop
    let currentBounds = null;
    function render(refit) {
      if (!model) return;
      renderChrome();
      if (st.view === 'wiring') currentBounds = renderWiring();
      else if (st.view === 'hardware') currentBounds = renderHardware();
      else currentBounds = renderSequence();
      renderInspector();
      if (refit) {
        const c = st.cam[st.view];
        if (c) { cam = { ...c }; applyCam(); } else requestAnimationFrame(() => fit(currentBounds));
      }
      status.textContent = lastSummary;
    }
    let lastSummary = '';
    let first = true;

    return {
      setText(text, summary) {
        try {
          model = M.read(text);
        } catch (e) {
          status.textContent = 'Could not read the file: ' + e.message;
          return;
        }
        if (summary) lastSummary = summary;
        if (pendingSelect) {
          const p = pendingSelect;
          pendingSelect = null;
          if (p.id) sel = { kind: p.kind, id: p.id };
          else if (p.name) {
            const seq = currentSeq();
            const hit = p.kind === 'step' ? seq.steps.find((x) => x.name === p.name) : seq.transitions.find((x) => x.name === p.name);
            if (hit) sel = { kind: p.kind, id: hit.id };
          }
        }
        // a selection by text offset (links) does not survive edits elsewhere
        if (sel && sel.kind === 'link' && !model.links.some((l) => l.start === sel.id)) sel = null;
        render(first);
        first = false;
      },
      show(view) { st.view = view; sel = null; save(); render(true); },
      fit: () => fit(currentBounds),
    };
  }

  root.AmlCanvas = { mount };
})(typeof self !== 'undefined' ? self : this);
