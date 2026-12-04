// Layout of the AML Diagram: nested boxes for the instance hierarchy, layers for classes.
// Pure functions (no React, no DOM), so node tests can run them.
// SPDX-License-Identifier: MIT

export const LEAF_W = 230;
export const HEAD_H = 52;
export const ROW_H = 22;
export const ATTR_H = 19;
export const MAX_ATTRS = 4;
export const PAD = 16;
export const GAP = 28;

// Which side each port is drawn on: the side that faces the other end of its first link
// (centerOf(id) -> x of an element's centre). Without positions: start right, end left.
export function portSides(model, centerOf) {
  const side = new Map();
  for (const l of model.links) {
    const ka = l.a.element + '\u0000' + l.a.port, kb = l.b.element + '\u0000' + l.b.port;
    let ra = true;
    if (centerOf && l.a.element && l.b.element) {
      const xa = centerOf(l.a.element), xb = centerOf(l.b.element);
      if (xa != null && xb != null) ra = xb >= xa;
    }
    if (l.a.element && !side.has(ka)) side.set(ka, ra ? 'right' : 'left');
    if (l.b.element && !side.has(kb)) side.set(kb, ra ? 'left' : 'right');
  }
  return side;
}

export function visibleAttrs(el) {
  return el.attributes.filter((a) => a.name !== 'Formula');
}

function leafSize(el) {
  const attrs = Math.min(visibleAttrs(el).length, MAX_ATTRS) + (visibleAttrs(el).length > MAX_ATTRS ? 1 : 0);
  return { w: LEAF_W, h: HEAD_H + el.ports.length * ROW_H + (attrs ? attrs * ATTR_H + 8 : 0) + 8 };
}

// Packs boxes in rows, wrapping at maxW. Returns positions and the size of the whole.
function pack(sizes, maxW) {
  let x = 0, y = 0, rowH = 0, w = 0;
  const pos = [];
  for (const s of sizes) {
    if (x > 0 && x + s.w > maxW) {
      x = 0;
      y += rowH + GAP;
      rowH = 0;
    }
    pos.push({ x, y });
    x += s.w + GAP;
    rowH = Math.max(rowH, s.h);
    w = Math.max(w, x - GAP);
  }
  return { pos, w, h: y + rowH };
}

// Nested layout of the elements below `roots`. saved: id -> {x, y} (relative to the parent),
// positions the user dragged. Returns id -> { x, y, w, h, parent, container }.
export function layoutInstances(model, roots, saved = {}) {
  const out = new Map();
  const els = model.elements;

  const sizes = new Map();
  function size(id) {
    if (!sizes.has(id)) sizes.set(id, measure(id));
    return sizes.get(id);
  }
  function measure(id) {
    const el = els[id];
    if (!el.children.length) return leafSize(el);
    const head = HEAD_H + el.ports.length * ROW_H;
    const placed = place(el.children.map((c) => ({ id: c, ...size(c) })), PAD, head + PAD);
    return { w: Math.max(LEAF_W + 40, placed.w + PAD), h: placed.h + PAD, head, placed };
  }

  // Positions relative to the parent box: dragged ones as saved, the others packed in rows.
  function place(kids, offX, offY) {
    const area = kids.reduce((s, k) => s + (k.w + GAP) * (k.h + GAP), 0);
    const maxW = Math.max(LEAF_W * 2 + GAP, Math.sqrt(area) * 1.6);
    const auto = pack(kids, maxW);
    let w = 0, h = 0;
    kids.forEach((k, i) => {
      const s = saved[k.id];
      k.x = s ? s.x : auto.pos[i].x + offX;
      k.y = s ? s.y : auto.pos[i].y + offY;
      w = Math.max(w, k.x + k.w);
      h = Math.max(h, k.y + k.h);
    });
    return { kids, w, h };
  }

  function emit(id, x, y, parent) {
    const el = els[id];
    const s = size(id);
    out.set(id, { x, y, w: s.w, h: s.h, parent, container: el.children.length > 0, head: s.head });
    if (s.placed) for (const k of s.placed.kids) emit(k.id, k.x, k.y, id);
  }

  const top = place(roots.map((id) => ({ id, ...size(id) })), 0, 0);
  for (const k of top.kids) emit(k.id, k.x, k.y, null);
  return out;
}

// Classes: base classes above the classes derived from them.
export function layoutClasses(classes, saved = {}) {
  const byPath = new Map(classes.map((c) => [c.path, c]));
  const depth = new Map();
  const d = (c, seen = new Set()) => {
    if (depth.has(c.path)) return depth.get(c.path);
    if (seen.has(c.path)) return 0;
    seen.add(c.path);
    const base = c.base && byPath.get(c.base.path);
    const v = base ? d(base, seen) + 1 : 0;
    depth.set(c.path, v);
    return v;
  };
  classes.forEach((c) => d(c));
  const rows = [];
  for (const c of classes) (rows[depth.get(c.path)] = rows[depth.get(c.path)] || []).push(c);
  const out = new Map();
  let y = 0;
  for (const row of rows.filter(Boolean)) {
    let x = 0, rowH = 0;
    for (const c of row) {
      const h = HEAD_H + 26 + (c.supports.length ? 20 : 0) + c.ports.length * ROW_H
        + visibleAttrs(c).length * ATTR_H + c.parts.length * ATTR_H + 24;
      const s = saved['class:' + c.path];
      out.set(c.path, { x: s ? s.x : x, y: s ? s.y : y, w: 250, h });
      x += 250 + GAP * 2;
      rowH = Math.max(rowH, h);
    }
    y += rowH + GAP * 3;
  }
  return out;
}
