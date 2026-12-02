// AML conveyor simulation view: a 2D schematic of the belt, motor, light barriers and box,
// drawn from the plant in the AML file and animated from frames. Frames come from one of
//   live    - amlbridge simulate --stream (truST running the generated code), via the host
//   replay  - a recorded trace of such a run
//   preview - the browser preview engine (engine.js), when no runtime is at hand
// The view never pretends one is the other: the source is always shown.
// SPDX-License-Identifier: MIT
(function (root) {
  'use strict';
  const NS = 'http://www.w3.org/2000/svg';
  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids.flat()) if (c !== null && c !== undefined) e.append(c.nodeType ? c : document.createTextNode(String(c)));
    return e;
  }
  function s(tag, attrs, ...kids) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== undefined && v !== null) e.setAttribute(k, v);
    for (const c of kids.flat()) if (c) e.append(c.nodeType ? c : document.createTextNode(String(c)));
    return e;
  }
  const SOURCE_TEXT = {
    live: ['Live', 'truST runtime running the code generated from this file'],
    replay: ['Recorded', 'replay of a recorded run of the generated code on truST'],
    preview: ['Preview', 'browser preview engine: the same logic, interpreted in the page, not truST'],
  };

  function mount(rootEl, opts) {
    const E = root.AmlSimEngine;
    const plant = opts.plant;
    const L = plant.belt.length;
    let source = opts.source || (opts.trace ? 'replay' : opts.plan ? 'preview' : 'live');
    let frame = null;
    let stepNames = opts.steps || [];
    let seqName = opts.sequence || null;
    if (!stepNames.length && opts.plan) {
      const seqType = opts.plan.componentTypes.find((t) => t.kind === 'sequence');
      if (seqType) {
        stepNames = seqType.sequence.steps.map((x) => x.name);
        const inst = opts.plan.applications[0].components.find((c) => c.type === seqType.name);
        seqName = inst ? `${inst.name} : ${seqType.name}` : seqType.name;
      }
    }
    const restFrame = () => ({ t: 0, x: plant.product.start, onBelt: true, dir: 0, sensors: {}, pressed: {}, io: {}, reversals: 0, step: null });

    // ------------------------------------------------------------ layout
    const PAD = 70, BELT_Y = 150, BELT_H = 22, ROLL = 16;
    const W = L + PAD * 2 + 60, H = 330, FLOOR = BELT_Y + BELT_H + 84;
    const X = (mm) => PAD + mm;
    const svg = s('svg', { class: 'cs-svg', viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Conveyor schematic' });
    const defs = s('defs', {},
      s('pattern', { id: 'cs-belt', width: '24', height: BELT_H, patternUnits: 'userSpaceOnUse' },
        s('rect', { width: '24', height: BELT_H, class: 'cs-belt-fill' }),
        s('path', { d: `M4,4 l6,${(BELT_H - 8) / 2} l-6,${(BELT_H - 8) / 2}`, class: 'cs-belt-chev' })),
      s('marker', { id: 'cs-arrow', viewBox: '0 0 10 10', refX: '5', refY: '5', markerWidth: '6', markerHeight: '6', orient: 'auto-start-reverse' },
        s('path', { d: 'M0,0 L10,5 L0,10 z', class: 'cs-arrowhead' })));
    svg.append(defs);

    // frame & legs
    const g = s('g', {});
    svg.append(g);
    g.append(s('rect', { x: X(-ROLL), y: BELT_Y + BELT_H + 6, width: L + ROLL * 2, height: 8, rx: 3, class: 'cs-frame' }));
    for (const lx of [X(30), X(L - 30)]) g.append(s('rect', { x: lx - 4, y: BELT_Y + BELT_H + 14, width: 8, height: 70, class: 'cs-frame' }));
    g.append(s('line', { x1: X(-40), x2: X(L + 40), y1: BELT_Y + BELT_H + 84, y2: BELT_Y + BELT_H + 84, class: 'cs-floor' }));
    // ruler
    const ruler = s('g', { class: 'cs-ruler' });
    for (let mm = 0; mm <= L + 0.1; mm += 50) {
      const big = mm % 100 === 0;
      ruler.append(s('line', { x1: X(mm), x2: X(mm), y1: FLOOR + 10, y2: FLOOR + (big ? 22 : 16) }));
      if (big) ruler.append(s('text', { x: X(mm), y: FLOOR + 36, 'text-anchor': 'middle' }, `${mm}`));
    }
    ruler.append(s('line', { x1: X(0), x2: X(L), y1: FLOOR + 10, y2: FLOOR + 10 }));
    ruler.append(s('text', { x: X(L) + 24, y: FLOOR + 36 }, 'mm'));
    g.append(ruler);
    // belt
    const beltSurface = s('rect', { x: X(0), y: BELT_Y, width: L, height: BELT_H, fill: 'url(#cs-belt)', class: 'cs-belt' });
    g.append(s('rect', { x: X(-ROLL), y: BELT_Y - 1, width: L + ROLL * 2, height: BELT_H + 2, rx: BELT_H / 2 + 1, class: 'cs-belt-outline' }));
    g.append(beltSurface);
    const rollers = [X(0), X(L)].map((cx) => {
      const r = s('g', { transform: `translate(${cx},${BELT_Y + BELT_H / 2})` },
        s('circle', { r: ROLL - 4, class: 'cs-roller' }),
        s('line', { x1: -(ROLL - 6), x2: ROLL - 6, y1: 0, y2: 0, class: 'cs-roller-spoke' }),
        s('line', { y1: -(ROLL - 6), y2: ROLL - 6, x1: 0, x2: 0, class: 'cs-roller-spoke' }));
      g.append(r);
      return r;
    });
    // motor at the right roller
    const motorG = s('g', { transform: `translate(${X(L) + 30},${BELT_Y + BELT_H / 2})` });
    const motorBody = s('rect', { x: -2, y: -22, width: 56, height: 44, rx: 6, class: 'cs-motor' });
    const motorArrow = s('path', { d: '', class: 'cs-motor-arrow', 'marker-end': 'url(#cs-arrow)' });
    const motorText = s('text', { x: 26, y: 38, 'text-anchor': 'middle', class: 'cs-label' }, plant.motor.name);
    const motorState = s('text', { x: 26, y: 17, 'text-anchor': 'middle', class: 'cs-motor-state' }, '');
    motorG.append(s('line', { x1: -30 + ROLL - 4, x2: -2, y1: 0, y2: 0, class: 'cs-shaft' }), motorBody, motorArrow, motorState, motorText);
    g.append(motorG);
    // light barriers
    const sensorEls = plant.sensors.map((sn) => {
      const x = X(sn.position);
      const beam = s('line', { x1: x, x2: x, y1: BELT_Y - 70, y2: BELT_Y + BELT_H + 4, class: 'cs-beam' });
      const led = s('circle', { cx: x, cy: BELT_Y - 96, r: 7, class: 'cs-led' });
      const grp = s('g', { class: 'cs-sensor' },
        s('rect', { x: x - 9, y: BELT_Y - 86, width: 18, height: 16, rx: 3, class: 'cs-sensor-head' }),
        s('line', { x1: x, x2: x, y1: BELT_Y - 86, y2: BELT_Y - 104, class: 'cs-post' }),
        beam, led,
        s('text', { x, y: BELT_Y - 112, 'text-anchor': 'middle', class: 'cs-label strong' }, sn.name),
        s('text', { x, y: BELT_Y - 126, 'text-anchor': 'middle', class: 'cs-label dim' }, `${sn.signal.tag} ${sn.signal.address}`));
      g.append(grp);
      return { beam, led, grp };
    });
    // box
    const bl = plant.product.length, bh = Math.min(60, plant.product.length);
    const boxG = s('g', { class: 'cs-box', 'data-drag': 'box' },
      s('rect', { x: -bl / 2, y: -bh, width: bl, height: bh, rx: 3, class: 'cs-box-body' }),
      s('path', { d: `M${-bl / 2 + 6},${-bh + 8} h${bl - 12}`, class: 'cs-box-tape' }),
      s('text', { x: 0, y: -bh / 2 + 4, 'text-anchor': 'middle', class: 'cs-box-label' }, plant.product.name));
    g.append(boxG);
    const badge = s('g', { class: 'cs-badge', visibility: 'hidden' },
      s('rect', { x: W / 2 - 120, y: 14, width: 240, height: 30, rx: 15 }),
      s('text', { x: W / 2, y: 34, 'text-anchor': 'middle' }, ''));
    svg.append(badge);

    // ------------------------------------------------------------ panel
    const srcChip = h('span', { class: 'cs-chip' });
    const srcText = h('span', { class: 'cs-src' });
    const clock = h('span', { class: 'cs-clock' }, '0.0 s');
    const header = h('div', { class: 'cs-head' }, srcChip, srcText, h('span', { class: 'cs-exp', title: 'Experimental: knows one conveyor kind only' }, 'experimental'), clock);
    const buttons = plant.buttons.map((b) => {
      const label = b.normallyClosed ? 'Stop' : 'Start';
      const el = h('button', { class: `cs-push ${b.normallyClosed ? 'stop' : 'start'}`, title: `${b.name}: ${b.normallyClosed ? 'NC' : 'NO'} contact, ${b.signal.tag} ${b.signal.address}` },
        h('span', { class: 'cs-push-cap' }), h('span', {}, `${label} (${b.name})`));
      const press = (v) => (ev) => { ev.preventDefault(); command(v ? { press: b.name } : { release: b.name }); };
      el.addEventListener('pointerdown', press(true));
      el.addEventListener('pointerup', press(false));
      el.addEventListener('pointerleave', (ev) => { if (frame && frame.pressed && frame.pressed[b.name]) press(false)(ev); });
      el.addEventListener('keydown', (ev) => { if (ev.key === ' ' || ev.key === 'Enter') press(true)(ev); });
      el.addEventListener('keyup', (ev) => { if (ev.key === ' ' || ev.key === 'Enter') press(false)(ev); });
      return { b, el };
    });
    const resetBtn = h('button', { class: 'cs-btn', onclick: () => command({ reset: true }) }, 'Reset box');
    const opPanel = h('div', { class: 'cs-section' }, h('h3', {}, 'Operator panel'),
      h('div', { class: 'cs-row' }, ...buttons.map((x) => x.el)),
      h('div', { class: 'cs-row' }, resetBtn, h('span', { class: 'cs-hint' }, 'Drag the box to place it')));
    const stepEls = {};
    const stepRow = h('div', { class: 'cs-steps' });
    function renderSteps() {
      stepRow.replaceChildren(...stepNames.map((n, i) => {
        stepEls[n] = h('span', { class: 'cs-step' }, n);
        return i ? [h('span', { class: 'cs-step-arrow' }, '›'), stepEls[n]] : stepEls[n];
      }).flat());
    }
    renderSteps();
    const seqPanel = h('div', { class: 'cs-section' }, h('h3', {}, 'Sequence ', h('span', { class: 'cs-dim' }, seqName || '')), stepRow);
    const ioRows = {};
    const ioTable = h('table', { class: 'cs-io' }, h('thead', {}, h('tr', {}, h('th', {}, ''), h('th', {}, 'Tag'), h('th', {}, 'Address'), h('th', {}, 'Wired to'))));
    const tb = h('tbody', {});
    const sigs = [...plant.sensors.map((x) => [x.signal, `${x.name} ${x.signal.interface}`]), ...plant.buttons.map((x) => [x.signal, `${x.name} ${x.normallyClosed ? '(NC)' : '(NO)'}`]),
      [plant.motor.forward, `${plant.motor.name} Forward`], [plant.motor.reverse, `${plant.motor.name} Reverse`]];
    // controller signals that no plant device is wired to (a lamp, say) still show their value
    if (opts.plan) {
      const known = new Set(sigs.map((x) => x[0].tag));
      for (const sg of opts.plan.signals) {
        if (known.has(sg.name) || !['input', 'output'].includes(sg.direction)) continue;
        sigs.push([{ tag: sg.name, address: (sg.direction === 'input' ? '%IX' : '%QX') + sg.address }, 'not in the plant']);
      }
    }
    sigs.sort((a, b) => (a[0].address < b[0].address ? -1 : 1));
    for (const [sg, dev] of sigs) {
      const led = h('span', { class: 'cs-io-led' });
      ioRows[sg.tag] = led;
      tb.append(h('tr', {}, h('td', {}, led), h('td', {}, sg.tag), h('td', { class: 'cs-mono' }, sg.address), h('td', { class: 'cs-dim' }, dev)));
    }
    ioTable.append(tb);
    const ioPanel = h('div', { class: 'cs-section' }, h('h3', {}, 'Controller I/O'), ioTable);
    const stats = h('div', { class: 'cs-stats' });
    // replay controls
    const playBtn = h('button', { class: 'cs-btn' }, 'Pause');
    const scrub = h('input', { type: 'range', min: '0', max: '1000', value: '0', class: 'cs-scrub', 'aria-label': 'Replay position' });
    const speedSel = h('select', { class: 'cs-select', 'aria-label': 'Replay speed' }, ...[['1', '1×'], ['2', '2×'], ['4', '4×']].map(([v, t]) => h('option', { value: v }, t)));
    const replayPanel = h('div', { class: 'cs-section cs-replay' }, h('h3', {}, 'Replay'), h('div', { class: 'cs-row' }, playBtn, speedSel, scrub));
    const modeSel = h('div', { class: 'cs-modes', role: 'tablist' });
    const panel = h('aside', { class: 'cs-panel' }, modeSel, opPanel, seqPanel, ioPanel, replayPanel, stats);
    const stage = h('div', { class: 'cs-stage' }, svg);
    rootEl.classList.add('cs-root');
    rootEl.replaceChildren(h('div', { class: 'cs-main' }, header, stage), panel);

    // ------------------------------------------------------------ sources
    const sources = [];
    if (opts.host) sources.push('live');
    if (opts.trace) sources.push('replay');
    if (opts.plan && E) sources.push('preview');
    function renderModes() {
      modeSel.replaceChildren(...sources.map((m) => h('button', {
        class: 'cs-mode' + (m === source ? ' on' : ''), role: 'tab', 'aria-selected': String(m === source),
        title: SOURCE_TEXT[m][1], onclick: () => setSource(m),
      }, m === 'live' ? 'Live on truST' : m === 'replay' ? 'Recorded truST run' : 'Browser preview')));
      modeSel.style.display = sources.length > 1 ? '' : 'none';
    }

    // preview engine
    let plc = null, pstate = null, pTime = 0;
    function startPreview() {
      plc = new E.PreviewPlc(opts.plan);
      pstate = new E.PlantState(plant);
      pTime = 0;
    }
    function previewTick(dt) {
      const SCAN = 0.05;
      pTime += dt;
      // one scan per 50 ms of plant time, like the generated task
      plc.write(pstate.inputs());
      plc.scan();
      pstate.step(dt, plc.outputs());
      const img = Object.assign({}, plc.image, pstate.inputs());
      const io = {};
      for (const [sg] of sigs) io[sg.tag] = !!img[sg.address];
      const seq = plc.comps.find((c) => c.steps);
      return { t: pTime, x: pstate.x, onBelt: pstate.onBelt, dir: pstate.dir, sensors: pstate.sensorValues(), pressed: Object.assign({}, pstate.pressed), io, reversals: pstate.reversals, step: seq ? seq.step : null, fault: pstate.fault, _scan: SCAN };
    }
    // replay
    let rIdx = 0, rTime = 0, playing = true;
    const frames = opts.trace ? opts.trace.frames : [];
    const tEnd = frames.length ? frames[frames.length - 1].t : 0;
    playBtn.addEventListener('click', () => { playing = !playing; playBtn.textContent = playing ? 'Pause' : 'Play'; });
    scrub.addEventListener('input', () => { rTime = (scrub.value / 1000) * tEnd; rIdx = 0; });
    function replayFrame(dt) {
      if (playing) rTime += dt * Number(speedSel.value);
      if (rTime > tEnd + 1.5) rTime = 0;
      if (rIdx >= frames.length || frames[rIdx].t > rTime) rIdx = 0;
      while (rIdx + 1 < frames.length && frames[rIdx + 1].t <= rTime) rIdx++;
      scrub.value = String(Math.round((Math.min(rTime, tEnd) / (tEnd || 1)) * 1000));
      const a = frames[rIdx], b = frames[rIdx + 1];
      if (!a) return null;
      if (b && b.onBelt === a.onBelt) {
        const k = (rTime - a.t) / ((b.t - a.t) || 1);
        return Object.assign({}, a, { x: a.x + (b.x - a.x) * Math.max(0, Math.min(1, k)), t: Math.min(rTime, tEnd) });
      }
      return a;
    }
    // live
    let liveMsg = '', liveOn = false;
    if (opts.host) {
      opts.host.onFrame((f) => { if (source === 'live') { frame = f; } });
      opts.host.onLog && opts.host.onLog((msg) => { liveMsg = msg; if (source === 'live') srcText.textContent = msg; });
    }

    function command(cmd) {
      if (source === 'live' && opts.host) opts.host.send(cmd);
      else if (source === 'preview' && pstate) {
        if (cmd.press) pstate.pressed[cmd.press] = true;
        if (cmd.release) pstate.pressed[cmd.release] = false;
        if (cmd.place !== undefined) pstate.place(cmd.place);
        if (cmd.reset) { pstate.reset(); }
      }
    }

    function setSource(m) {
      if (opts.host && opts.host.live && (m === 'live') !== liveOn) { liveOn = m === 'live'; opts.host.live(liveOn); }
      source = m;
      if (m === 'preview') startPreview();
      if (m === 'replay') { rTime = 0; rIdx = 0; playing = true; playBtn.textContent = 'Pause'; }
      frame = m === 'live' ? restFrame() : null;
      const [chip, text] = SOURCE_TEXT[m];
      srcChip.textContent = chip;
      srcChip.className = 'cs-chip ' + m;
      srcText.textContent = m === 'live' && liveMsg ? liveMsg : text;
      srcText.title = text;
      const interactive = m !== 'replay';
      opPanel.classList.toggle('disabled', !interactive);
      buttons.forEach((x) => (x.el.disabled = !interactive));
      resetBtn.disabled = !interactive;
      replayPanel.style.display = m === 'replay' ? '' : 'none';
      boxG.classList.toggle('draggable', interactive);
      renderModes();
    }

    // dragging the box
    let dragging = null;
    boxG.addEventListener('pointerdown', (ev) => {
      if (source === 'replay') return;
      dragging = true;
      boxG.setPointerCapture(ev.pointerId);
    });
    boxG.addEventListener('pointermove', (ev) => {
      if (!dragging) return;
      const pt = svg.createSVGPoint();
      pt.x = ev.clientX; pt.y = ev.clientY;
      const p = pt.matrixTransform(svg.getScreenCTM().inverse());
      dragging = Math.max(0, Math.min(L, p.x - PAD));
      command({ place: dragging });
    });
    boxG.addEventListener('pointerup', () => { dragging = null; });

    // ------------------------------------------------------------ draw
    let beltOffset = 0, rollAngle = 0, fallY = 0, fallRot = 0;
    function draw(f, dt) {
      if (!f) return;
      clock.textContent = `${f.t.toFixed(1)} s`;
      // belt motion
      beltOffset += (f.dir || 0) * plant.belt.speed * dt;
      rollAngle += (f.dir || 0) * (plant.belt.speed * dt / (ROLL - 4)) * (180 / Math.PI);
      defs.firstChild.setAttribute('patternTransform', `translate(${(beltOffset % 24 + 24) % 24},0)`);
      defs.firstChild.querySelector('path').setAttribute('d', f.dir < 0
        ? `M10,4 l-6,${(BELT_H - 8) / 2} l6,${(BELT_H - 8) / 2}` : `M4,4 l6,${(BELT_H - 8) / 2} l-6,${(BELT_H - 8) / 2}`);
      rollers.forEach((r, i) => r.setAttribute('transform', `translate(${i ? X(L) : X(0)},${BELT_Y + BELT_H / 2}) rotate(${rollAngle})`));
      // motor
      motorBody.classList.toggle('on', !!f.dir);
      motorBody.classList.toggle('fault', !!f.fault);
      motorArrow.style.visibility = f.dir ? 'visible' : 'hidden';
      // a 3/4 circle around (26,-6), clockwise for forward, counter-clockwise for reverse
      motorArrow.setAttribute('d', f.dir > 0 ? 'M19,-12 A9,9 0 1,1 19,0' : 'M33,-12 A9,9 0 1,0 33,0');
      motorState.textContent = f.fault ? 'FAULT' : f.dir > 0 ? 'FWD' : f.dir < 0 ? 'REV' : 'off';
      // sensors
      plant.sensors.forEach((sn, i) => {
        const on = !!(f.sensors && f.sensors[sn.name]);
        sensorEls[i].beam.classList.toggle('broken', on);
        sensorEls[i].led.classList.toggle('on', on);
      });
      // box
      if (f.onBelt) { fallY = 0; fallRot = 0; }
      else { fallY = Math.min(110, fallY + 260 * dt); fallRot = Math.min(80, fallRot + 200 * dt) * (f.x > L / 2 ? 1 : -1); }
      boxG.setAttribute('transform', `translate(${X(f.x)},${BELT_Y + fallY}) rotate(${fallRot})`);
      boxG.classList.toggle('fallen', !f.onBelt);
      const msg = f.fault ? f.fault : !f.onBelt ? 'The box fell off the belt' : '';
      badge.setAttribute('visibility', msg ? 'visible' : 'hidden');
      badge.lastChild.textContent = msg;
      // panel
      for (const { b, el } of buttons) el.classList.toggle('pressed', !!(f.pressed && f.pressed[b.name]));
      for (const n of stepNames) if (stepEls[n]) stepEls[n].classList.toggle('on', f.step === n);
      for (const [tag, led] of Object.entries(ioRows)) led.classList.toggle('on', !!(f.io && f.io[tag]));
      stats.textContent = `Box at ${Math.round(f.x)} mm · ${f.reversals || 0} reversals`;
    }

    let lastT = null, raf = null, acc = 0;
    function loop(ts) {
      const dt = lastT === null ? 0 : Math.min(0.1, (ts - lastT) / 1000);
      lastT = ts;
      let f = null;
      if (source === 'preview') {
        acc += dt;
        while (acc >= 0.05) { frame = previewTick(0.05); acc -= 0.05; }
        f = frame;
      } else if (source === 'replay') f = replayFrame(dt);
      else f = frame;
      draw(f, f === null ? 0 : dt);
      raf = requestAnimationFrame(loop);
    }
    setSource(sources.includes(source) ? source : sources[0]);
    if (source === 'preview') frame = previewTick(0);
    raf = requestAnimationFrame(loop);
    return {
      setSource,
      dispose: () => cancelAnimationFrame(raf),
      get frame() { return frame; },
    };
  }

  root.AmlSimView = { mount };
})(typeof self !== 'undefined' ? self : this);
