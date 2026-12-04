// AML Diagram: a general visual modeling view for AutomationML, built with React Flow.
// Users model system unit classes and their instances. Role classes, interface classes and
// attribute types come from libraries and are only picked here, never created.
// The view never writes text itself: every change is an operation that the host turns into
// a small edit of the AMLT source (amlbridge diagram --edit), so text and diagram stay one model.
// SPDX-License-Identifier: MIT
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ReactFlow, ReactFlowProvider, Background, Controls, MiniMap, Handle, Position, MarkerType,
  ConnectionMode, useReactFlow, applyNodeChanges,
} from '@xyflow/react';
import { layoutInstances, layoutClasses, portSides, visibleAttrs, MAX_ATTRS } from './layout.js';

const SEP = '\u0000';
const DRAG_MIME = 'application/x-aml-class';

const originLabel = (o) => (o === 'standard library' ? 'AutomationML' : o === 'this file' ? 'this file'
  : o.startsWith('pack ') ? o.slice(5) + ' pack' : 'project library');

// ------------------------------------------------------------------ nodes

function TypeBadge({ type }) {
  if (!type) return <span className="badge untyped" title="no class and no role: write a type">untyped</span>;
  return (
    <span className={'badge ' + type.kind + (type.known ? '' : ' unknown')}
      title={(type.kind === 'unit' ? 'System unit class ' : 'Role ') + type.path + (type.known ? '' : ' (not found in the libraries)')}>
      {type.keyword || type.name}
    </span>
  );
}

function PortRow({ port, side, nodeId, selectable }) {
  const pos = side === 'left' ? Position.Left : Position.Right;
  return (
    <div className={'port ' + side + (port.inherited ? ' inherited' : '')} title={port.clsPath}>
      <Handle type="source" position={pos} id={port.name} className={'handle ' + (port.cls || '').toLowerCase()}
        isConnectable={selectable} />
      <span className="port-name">{port.name}</span>
      <span className="port-cls">{port.cls}</span>
    </div>
  );
}

function AttrRows({ attrs, max = MAX_ATTRS }) {
  const shown = attrs.slice(0, max);
  return (
    <div className="attrs">
      {shown.map((a) => {
        const v = a.value ?? a.default;
        return (
          <div className={'attr' + (a.inherited && a.value == null ? ' inherited' : '')} key={a.name}>
            <span className="attr-name">{a.name}</span>
            <span className="attr-val">{v == null || v === '' ? (a.formula ? '= ' + a.formula : '–') : v}{a.unit ? ' ' + a.unit : ''}</span>
          </div>
        );
      })}
      {attrs.length > max && <div className="attr more">+{attrs.length - max} more</div>}
    </div>
  );
}

function ElementNode({ data, selected }) {
  const { el, sides, dropTarget } = data;
  return (
    <div className={'aml-node' + (data.container ? ' container' : '') + (selected ? ' selected' : '')
      + (dropTarget ? ' drop-target' : '') + (el.editable ? '' : ' readonly')}>
      <div className="head">
        <TypeBadge type={el.type} />
        <span className="name">{el.name}</span>
        {!el.editable && <span className="lock" title={el.inherited ? 'comes from the class of its parent' : 'written in another file'}>⌁</span>}
      </div>
      {(el.roles.length > 1 || el.supports.length > 0) && (
        <div className="roles">
          {(el.type && el.type.kind === 'unit' ? el.supports : el.roles.slice(1)).map((r) => (
            <span className="role" key={r.path} title={r.path}>{r.name}</span>
          ))}
        </div>
      )}
      <div className="ports">
        {el.ports.map((p) => (
          <PortRow key={p.name} port={p} nodeId={el.id} side={sides.get(el.id + SEP + p.name) || 'right'} selectable={data.editable} />
        ))}
      </div>
      {!data.container && visibleAttrs(el).length > 0 && <AttrRows attrs={visibleAttrs(el)} />}
    </div>
  );
}

function ClassNode({ data, selected }) {
  const { cls } = data;
  return (
    <div className={'aml-node class' + (selected ? ' selected' : '') + (data.ghost ? ' ghost' : '')}>
      <Handle type="source" position={Position.Top} id="up" className="handle base" isConnectable={false} />
      <div className="head">
        <span className="badge suc" title="System unit class">SUC</span>
        <span className="name">{cls.name}</span>
      </div>
      <div className="sub">{data.ghost ? originLabel(cls.origin || '') + ' · ' + cls.lib : cls.lib}{cls.base ? ' · from ' + cls.base.name : ''}</div>
      {cls.supports && cls.supports.length > 0 && (
        <div className="roles">{cls.supports.map((r) => <span className="role" key={r.path || r} title={r.path}>{r.name || r}</span>)}</div>
      )}
      {!data.ghost && (
        <>
          <div className="ports">
            {cls.ports.map((p) => (
              <div className={'port right' + (p.inherited ? ' inherited' : '')} key={p.name} title={p.clsPath}>
                <span className="port-name">{p.name}</span><span className="port-cls">{p.cls}</span>
              </div>
            ))}
          </div>
          <div className="attrs">
            {visibleAttrs(cls).map((a) => (
              <div className={'attr' + (a.inherited ? ' inherited' : '')} key={a.name}>
                <span className="attr-name">{a.name}</span>
                <span className="attr-val">{a.type}{a.unit ? ' [' + a.unit + ']' : ''}{a.value != null ? ' = ' + a.value : a.default != null ? ' (' + a.default + ')' : ''}</span>
              </div>
            ))}
            {cls.parts.map((p) => (
              <div className="attr part" key={'part:' + p.name}><span className="attr-name">▣ {p.name}</span><span className="attr-val">{p.type}</span></div>
            ))}
          </div>
        </>
      )}
      <Handle type="target" position={Position.Bottom} id="down" className="handle base" isConnectable={false} />
    </div>
  );
}

const nodeTypes = { element: ElementNode, cls: ClassNode };

// ------------------------------------------------------------------ palette

function Palette({ model, mode, onPick, selectedName, toClasses }) {
  const [q, setQ] = useState('');
  const [open, setOpen] = useState({});
  const groups = useMemo(() => {
    const qq = q.trim().toLowerCase();
    const match = (c) => !qq || c.name.toLowerCase().includes(qq) || c.path.toLowerCase().includes(qq);
    const sections = mode === 'instances'
      ? [['units', 'System unit classes', 'Drag onto the canvas or into an element to create an instance'],
        ['roles', 'Roles (structure only)', 'An element typed by a role alone, for grouping such as a WorkCell']]
      : [['roles', 'Roles', 'Drag onto the canvas: a new system unit class that supports the role'],
        ['interfaces', 'Interface classes', 'Drag onto a class: it gets an interface of this class'],
        ['units', 'System unit classes', 'Drag onto the canvas: a new class derived from it']];
    return sections.map(([key, title, hint]) => {
      const byOrigin = new Map();
      for (const c of model.palette[key]) {
        if (!match(c)) continue;
        const g = originLabel(c.origin) + ' · ' + (c.origin === 'standard library' ? c.lib.replace(/^AutomationML/, '') : c.lib);
        if (!byOrigin.has(g)) byOrigin.set(g, []);
        byOrigin.get(g).push(c);
      }
      return { key, title, hint, libs: [...byOrigin.entries()] };
    });
  }, [model, mode, q]);
  return (
    <aside className="palette">
      <input className="search" placeholder="Search classes…" value={q} onChange={(e) => setQ(e.target.value)} />
      {groups.map((g) => (
        <section key={g.key}>
          <h3 title={g.hint}>{g.title}</h3>
          <p className="hint">{g.hint}</p>
          {g.libs.length === 0 && (q || g.key !== 'units' || mode !== 'instances'
            ? <p className="hint">Nothing {q ? 'matches' : 'available'}.</p>
            : <p className="hint">No system unit classes yet. <a href="#" onClick={(e) => { e.preventDefault(); toClasses(); }}>Create one in Classes</a> from a library role, then drag it here.</p>)}
          {g.libs.map(([lib, items]) => {
            const k = g.key + lib;
            const isOpen = open[k] ?? (q !== '' || lib.startsWith('this file') || lib.startsWith('project'));
            return (
              <div className="lib" key={lib}>
                <button className="lib-head" onClick={() => setOpen({ ...open, [k]: !isOpen })}>
                  <span className="chev">{isOpen ? '▾' : '▸'}</span>{lib}<span className="count">{items.length}</span>
                </button>
                {isOpen && items.map((c) => (
                  <div key={c.path} className={'item ' + g.key} draggable
                    title={c.path + (c.doc ? '\n' + c.doc : '') + (c.supports && c.supports.length ? '\nsupports ' + c.supports.join(', ') : '')}
                    onDragStart={(e) => {
                      e.dataTransfer.setData(DRAG_MIME, JSON.stringify({ path: c.path, kind: g.key, name: c.name }));
                      e.dataTransfer.effectAllowed = 'copy';
                    }}
                    onDoubleClick={() => onPick(g.key, c)}>
                    <span className="item-name">{c.name}</span>
                    {c.supports && c.supports.length > 0 && <span className="item-role">{c.supports[0]}</span>}
                    {!c.supports && c.base && <span className="item-role">{c.base}</span>}
                  </div>
                ))}
              </div>
            );
          })}
        </section>
      ))}
      <p className="hint foot">Double-click adds to {selectedName || 'the canvas'}.</p>
    </aside>
  );
}

// ------------------------------------------------------------------ inspector

function Field({ label, value, onCommit, disabled, placeholder }) {
  const [v, setV] = useState(value ?? '');
  useEffect(() => setV(value ?? ''), [value]);
  return (
    <label className="field">
      <span>{label}</span>
      <input value={v} disabled={disabled} placeholder={placeholder} onChange={(e) => setV(e.target.value)}
        onBlur={() => v !== (value ?? '') && onCommit(v)}
        onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') setV(value ?? ''); }} />
    </label>
  );
}

function Inspector({ model, sel, send, reveal, onClose, setMode, hierarchy }) {
  if (!sel) {
    return (
      <aside className="inspector empty">
        <h2>{model.file}</h2>
        <p>{Object.keys(model.elements).length} elements · {model.links.length} links · {model.classes.length} classes of this file</p>
        <p className="hint">Select an element, a class or a link. Connect two ports to link them. Delete removes the selection; Undo works as in the text.</p>
        {!model.editable && <p className="warn">This view is read only: {model.file.endsWith('.aml') ? 'open the file as text (AMLT) to model in the diagram' : 'open the entry file of the project to edit'}.</p>}
      </aside>
    );
  }
  if (sel.kind === 'link') {
    const l = model.links.find((x) => x.id === sel.id);
    if (!l) return null;
    const nm = (e) => (model.elements[e.element] ? model.elements[e.element].name : '?') + '.' + e.port;
    return (
      <aside className="inspector">
        <div className="kind">Link</div>
        <h2>{l.name || 'unnamed link'}</h2>
        <p>{nm(l.a)} → {nm(l.b)}</p>
        <div className="buttons">
          {l.editable && <button className="danger" onClick={() => send({ op: 'delete', linkAt: l.at })}>Delete link</button>}
        </div>
      </aside>
    );
  }
  if (sel.kind === 'class') {
    const c = model.classes.find((x) => x.path === sel.id);
    if (!c) return null;
    return (
      <aside className="inspector">
        <div className="kind">System unit class · {c.lib}</div>
        <h2>{c.name}</h2>
        {c.doc && <p className="doc">{c.doc}</p>}
        <Field label="Name" value={c.name} disabled={!c.editable} onCommit={(v) => send({ op: 'rename', path: c.path, name: v })} />
        <div className="kv"><span>Roles</span><span>{c.supports.map((r) => r.name).join(', ') || <em>none: pick one from a library</em>}</span></div>
        {c.base && <div className="kv"><span>Derived from</span><span>{c.base.path}</span></div>}
        <h3>Interfaces</h3>
        {c.ports.map((p) => <div className="kv" key={p.name}><span>{p.name}</span><span>{p.cls}{p.inherited ? ' (inherited)' : ''}</span></div>)}
        {!c.ports.length && <p className="hint">Drag an interface class from the palette onto the class.</p>}
        <h3>Attributes</h3>
        {visibleAttrs(c).map((a) => <div className="kv" key={a.name}><span>{a.name}</span><span>{a.type}{a.unit ? ' [' + a.unit + ']' : ''}{a.inherited ? ' (inherited)' : ''}</span></div>)}
        {c.editable && <NewAttribute onAdd={(a) => send({ op: 'addAttribute', owner: c.path, ...a })} />}
        <div className="buttons">
          {hierarchy && <button onClick={() => { send({ op: 'addElement', parent: hierarchy.path, cls: c.path }); setMode('instances'); }}>Create an instance</button>}
          <button onClick={() => reveal(c.line)}>Show in text</button>
          {c.editable && <button className="danger" onClick={() => send({ op: 'delete', path: c.path })}>Delete class</button>}
        </div>
      </aside>
    );
  }
  const el = model.elements[sel.id];
  if (!el) return null;
  const attrs = visibleAttrs(el);
  return (
    <aside className="inspector">
      <div className="kind">{el.type ? (el.type.kind === 'unit' ? 'Instance of ' : 'Element with role ') + el.type.path : 'Element without a type'}</div>
      <h2>{el.name}</h2>
      {el.doc && <p className="doc">{el.doc}</p>}
      {!el.editable && <p className="warn">{el.inherited ? 'Comes from the class of its parent: change it in the class.' : 'Written in ' + (el.file || 'another file') + '.'}</p>}
      <Field label="Name" value={el.name} disabled={!el.editable} onCommit={(v) => send({ op: 'rename', path: el.path, name: v })} />
      {el.supports.length > 0 && <div className="kv"><span>Roles</span><span>{el.supports.map((r) => r.name).join(', ')}</span></div>}
      <h3>Attributes</h3>
      {!attrs.length && <p className="hint">The class declares no attributes.</p>}
      {attrs.map((a) => (
        <Field key={a.name} label={a.name + (a.unit ? ' [' + a.unit + ']' : '') + (a.type ? ' : ' + a.type : '')}
          value={a.value ?? ''} placeholder={a.formula ? '= ' + a.formula : a.default != null ? a.default : ''}
          disabled={!el.editable || !!a.formula} onCommit={(v) => send({ op: 'setAttribute', owner: el.path, name: a.name, value: v })} />
      ))}
      <h3>Interfaces</h3>
      {el.ports.map((p) => <div className="kv" key={p.name}><span>{p.name}</span><span>{p.cls}</span></div>)}
      {!el.ports.length && <p className="hint">No interfaces: they come from the class.</p>}
      <div className="buttons">
        <button onClick={() => reveal(el.line)}>Show in text</button>
        {el.type && el.type.kind === 'unit' && model.classes.some((c) => c.path === el.type.path) && (
          <button onClick={() => setMode('classes', el.type.path)}>Open class</button>
        )}
        {el.editable && <button className="danger" onClick={() => send({ op: 'delete', path: el.path })}>Delete</button>}
      </div>
    </aside>
  );
}

const TYPES = ['string', 'double', 'int', 'boolean', 'dateTime'];

function NewAttribute({ onAdd }) {
  const [a, setA] = useState({ name: '', type: 'double', unit: '' });
  return (
    <div className="new-attr">
      <input placeholder="New attribute" value={a.name} onChange={(e) => setA({ ...a, name: e.target.value })} />
      <select value={a.type} onChange={(e) => setA({ ...a, type: e.target.value })}>{TYPES.map((t) => <option key={t}>{t}</option>)}</select>
      <input className="unit" placeholder="unit" value={a.unit} onChange={(e) => setA({ ...a, unit: e.target.value })} />
      <button disabled={!/^[A-Za-z_]\w*$/.test(a.name)} onClick={() => { onAdd(a); setA({ name: '', type: 'double', unit: '' }); }}>Add</button>
    </div>
  );
}

// ------------------------------------------------------------------ dialogs

function NewClassDialog({ model, initial, onDone, onCancel }) {
  const [name, setName] = useState(initial.name || '');
  const [role, setRole] = useState(initial.role || '');
  const [base, setBase] = useState(initial.base || '');
  const roles = model.palette.roles;
  const ok = /^[A-Za-z_]\w*$/.test(name) && (!role || roles.some((r) => r.path === role));
  return (
    <div className="dialog-back" onMouseDown={onCancel}>
      <div className="dialog" onMouseDown={(e) => e.stopPropagation()}>
        <h2>New system unit class</h2>
        <p className="hint">Roles come from the AutomationML libraries (or a pack library such as OpenPPR); the class says which role it plays.</p>
        <label className="field"><span>Name</span><input autoFocus value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label className="field"><span>Role it supports</span>
          <input list="aml-roles" value={role} onChange={(e) => setRole(e.target.value)} placeholder="e.g. AutomationMLCSRoleClassLib/ControlEquipment/Actuator" />
        </label>
        <datalist id="aml-roles">{roles.map((r) => <option key={r.path} value={r.path}>{r.name}</option>)}</datalist>
        <label className="field"><span>Derived from (optional)</span>
          <select value={base} onChange={(e) => setBase(e.target.value)}>
            <option value="">–</option>
            {model.palette.units.map((u) => <option key={u.path} value={u.path}>{u.path}</option>)}
          </select>
        </label>
        <div className="buttons">
          <button className="primary" disabled={!ok} onClick={() => onDone({ op: 'addClass', name, role: role || undefined, base: base || undefined })}>Create</button>
          <button onClick={onCancel}>Cancel</button>
        </div>
      </div>
    </div>
  );
}

function PortDialog({ dialog, onDone, onCancel }) {
  const [name, setName] = useState(dialog.name);
  const ok = /^[A-Za-z_]\w*$/.test(name);
  return (
    <div className="dialog-back" onMouseDown={onCancel}>
      <div className="dialog" onMouseDown={(e) => e.stopPropagation()}>
        <h2>New interface of {dialog.ownerName}</h2>
        <p className="hint">Interface class {dialog.cls} (from a library). Every instance of the class gets it.</p>
        <label className="field"><span>Name</span><input autoFocus value={name} onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && ok) onDone(name); if (e.key === 'Escape') onCancel(); }} /></label>
        <div className="buttons">
          <button className="primary" disabled={!ok} onClick={() => onDone(name)}>Add</button>
          <button onClick={onCancel}>Cancel</button>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ canvas

function absolute(layout, id) {
  let x = 0, y = 0, cur = layout.get(id);
  while (cur) {
    x += cur.x;
    y += cur.y;
    cur = cur.parent ? layout.get(cur.parent) : null;
  }
  return { x, y };
}

function Diagram({ host }) {
  const [model, setModel] = useState(null);
  const [error, setError] = useState(null);
  const [notes, setNotes] = useState([]);
  const [busy, setBusy] = useState(false);
  const st = host.getState() || {};
  const [mode, setModeRaw] = useState(st.mode || 'instances');
  const [hid, setHid] = useState(st.hierarchy || null);
  const [saved, setSaved] = useState(st.positions || {});
  const [sel, setSel] = useState(null);
  const [dialog, setDialog] = useState(null);
  const [dropTarget, setDropTarget] = useState(null);
  const pendingDrop = useRef(null);
  const known = useRef(new Set());
  const rf = useReactFlow();
  const wrap = useRef(null);

  useEffect(() => { host.setState({ mode, hierarchy: hid, positions: saved }); }, [mode, hid, saved]);
  // Dragged positions are saved in the text (the layout block, keyed by path), so they travel
  // with the model. The host sends the block's positions with every model; changes go back.
  const hostLayout = useRef(null);
  const savedRef = useRef(saved);
  savedRef.current = saved;
  useEffect(() => {
    if (!model || !hostLayout.current || !host.saveLayout) return;
    const out = {};
    for (const [k, p] of Object.entries(saved)) {
      const path = k.startsWith('class:') ? k : model.elements[k] && model.elements[k].path;
      if (path) out[path] = p;
    }
    host.saveLayout(out);
  }, [saved]);
  const prevPaths = useRef(new Map());
  const adoptLayout = (m) => {
    const byPath = hostLayout.current;
    if (!m || !byPath) return;
    const idOf = new Map(Object.values(m.elements).map((e) => [e.path, e.id]));
    const next = {};
    for (const [k, p] of Object.entries(byPath)) {
      const id = k.startsWith('class:') ? k : idOf.get(k);
      if (id) next[id] = p;
    }
    // an element renamed or moved since the last model keeps its place (its new path is written back)
    for (const e of Object.values(m.elements)) {
      const was = prevPaths.current.get(e.id);
      if (was && was !== e.path && !(e.id in next) && savedRef.current[e.id]) next[e.id] = savedRef.current[e.id];
    }
    prevPaths.current = new Map(Object.values(m.elements).map((e) => [e.id, e.path]));
    if (JSON.stringify(next) !== JSON.stringify(savedRef.current)) setSaved(next);
  };

  const send = useCallback((op) => {
    setBusy(true);
    host.edit(op);
  }, [host]);

  useEffect(() => host.listen((msg) => {
    if (msg.type === 'layout') {
      hostLayout.current = msg.positions || null;
    } else if (msg.type === 'model') {
      if (msg.model) {
        setModel(msg.model);
        adoptLayout(msg.model);
        setError(null);
      } else setError(msg.error);
    } else if (msg.type === 'editResult') {
      setBusy(false);
      if (msg.error) setNotes([{ error: true, text: msg.error }]);
      else setNotes((msg.notes || []).map((text) => ({ text })));
    }
  }), [host]);

  // A dropped element keeps the place it was dropped at.
  useEffect(() => {
    if (!model) return;
    const ids = Object.keys(model.elements);
    if (pendingDrop.current && known.current.size) {
      const fresh = ids.filter((id) => !known.current.has(id));
      const pd = pendingDrop.current;
      const hit = fresh.find((id) => (model.elements[id].parent || model.elements[id].hierarchy) === pd.parent);
      if (hit) {
        setSaved((s) => ({ ...s, [hit]: pd.pos }));
        setSel({ kind: 'element', id: hit });
      }
      const freshClass = pd.classPath === undefined ? null : model.classes.find((c) => !known.current.has('class:' + c.path));
      if (freshClass) {
        setSaved((s) => ({ ...s, ['class:' + freshClass.path]: pd.pos }));
        setSel({ kind: 'class', id: freshClass.path });
      }
      pendingDrop.current = null;
    } else if (known.current.size) {
      // created without a drop position (double-click, "Create an instance"): select it
      const fresh = ids.find((id) => !known.current.has(id));
      if (fresh) setSel({ kind: 'element', id: fresh });
    }
    known.current = new Set([...ids, ...model.classes.map((c) => 'class:' + c.path)]);
  }, [model]);

  const hierarchy = model && (model.hierarchies.find((h) => h.id === hid) || model.hierarchies[0]);
  const setMode = (m, focus) => {
    setModeRaw(m);
    if (focus) setSel({ kind: 'class', id: focus });
    else setSel(null);
    setTimeout(() => rf.fitView({ padding: 0.15, duration: 200, maxZoom: 1 }), 60);
  };

  const { nodes, edges, layout } = useMemo(() => {
    if (!model) return { nodes: [], edges: [], layout: new Map() };
    if (mode === 'classes') {
      const local = model.classes;
      const byPath = new Map(local.map((c) => [c.path, c]));
      const ghosts = [];
      for (const c of local) {
        if (c.base && !byPath.has(c.base.path) && !ghosts.some((g) => g.path === c.base.path)) {
          const p = model.palette.units.find((u) => u.path === c.base.path);
          ghosts.push({ path: c.base.path, name: c.base.name, lib: c.base.lib, origin: c.base.origin, supports: (p && p.supports || []).map((n) => ({ name: n })), ports: [], attributes: [], parts: [], ghost: true });
        }
      }
      const all = [...ghosts, ...local];
      const lay = layoutClasses(all, saved);
      const nodes = all.map((c) => {
        const L = lay.get(c.path);
        return { id: 'class:' + c.path, type: 'cls', position: { x: L.x, y: L.y }, data: { cls: c, ghost: !!c.ghost }, style: { width: L.w }, selected: sel && sel.kind === 'class' && sel.id === c.path, draggable: true };
      });
      const edges = local.filter((c) => c.base).map((c) => ({
        id: 'base:' + c.path, source: 'class:' + c.path, sourceHandle: 'up', target: 'class:' + c.base.path, targetHandle: 'down',
        type: 'smoothstep', className: 'inherit', markerEnd: { type: MarkerType.ArrowClosed, width: 18, height: 18 },
      }));
      return { nodes, edges, layout: lay };
    }
    if (!hierarchy) return { nodes: [], edges: [], layout: new Map() };
    const lay = layoutInstances(model, hierarchy.children, saved);
    const sides = portSides(model, (id) => (lay.has(id) ? absolute(lay, id).x + lay.get(id).w / 2 : null));
    const nodes = [];
    const visit = (id) => {
      const L = lay.get(id);
      const el = model.elements[id];
      nodes.push({
        id, type: 'element', position: { x: L.x, y: L.y }, parentId: L.parent || undefined,
        data: { el, sides, container: L.container, editable: model.editable && el.editable, dropTarget: dropTarget === id },
        style: { width: L.w, height: L.container ? L.h : undefined },
        selected: sel && sel.kind === 'element' && sel.id === id,
        zIndex: L.container ? 0 : 1,
      });
      el.children.forEach(visit);
    };
    hierarchy.children.forEach(visit);
    const inH = new Set(nodes.map((n) => n.id));
    const edges = model.links.filter((l) => inH.has(l.a.element) && inH.has(l.b.element)).map((l) => ({
      id: l.id, source: l.a.element, sourceHandle: l.a.port, target: l.b.element, targetHandle: l.b.port,
      label: l.name, type: 'default', className: 'aml-link' + (l.editable ? '' : ' readonly'),
      selected: sel && sel.kind === 'link' && sel.id === l.id, zIndex: 2,
      markerEnd: { type: MarkerType.Arrow, width: 14, height: 14 },
    }));
    return { nodes, edges, layout: lay };
  }, [model, mode, hierarchy, saved, sel, dropTarget]);

  // fit once when the first model arrives or the hierarchy changes
  const fitted = useRef(null);
  useEffect(() => {
    const key = mode + ':' + (hierarchy && hierarchy.id);
    if (model && fitted.current !== key && nodes.length) {
      fitted.current = key;
      setTimeout(() => rf.fitView({ padding: 0.15, maxZoom: 1 }), 30);
    }
  }, [model, nodes.length, mode, hierarchy]);

  // React Flow measures the nodes; keep its measurements while the model drives the rest.
  const [rfNodes, setRfNodes] = useState([]);
  useEffect(() => {
    setRfNodes((prev) => {
      const old = new Map(prev.map((n) => [n.id, n]));
      return nodes.map((n) => (old.has(n.id) && old.get(n.id).measured ? { ...n, measured: old.get(n.id).measured } : n));
    });
  }, [nodes]);

  const onNodesChange = useCallback((changes) => {
    setRfNodes((ns) => applyNodeChanges(changes, ns));
    for (const c of changes) {
      if (c.type === 'position' && c.position && c.dragging === false) {
        setSaved((s) => ({ ...s, [c.id]: { x: Math.round(c.position.x), y: Math.round(c.position.y) } }));
      } else if (c.type === 'position' && c.dragging === false) {
        const n = rfNodesRef.current.find((x) => x.id === c.id);
        if (n) setSaved((s) => ({ ...s, [c.id]: { x: Math.round(n.position.x), y: Math.round(n.position.y) } }));
      } else if (c.type === 'select' && c.selected) {
        setSel(mode === 'classes' ? { kind: 'class', id: c.id.slice(6) } : { kind: 'element', id: c.id });
      }
    }
  }, [mode]);

  const rfNodesRef = useRef(rfNodes);
  rfNodesRef.current = rfNodes;

  const onEdgesChange = useCallback((changes) => {
    for (const c of changes) if (c.type === 'select' && c.selected && mode === 'instances') setSel({ kind: 'link', id: c.id });
  }, [mode]);

  const onConnect = useCallback((p) => {
    if (!model || p.source === p.target && p.sourceHandle === p.targetHandle) return;
    const a = model.elements[p.source], b = model.elements[p.target];
    if (!a || !b) return;
    send({ op: 'addLink', a: a.path + '.' + p.sourceHandle, b: b.path + '.' + p.targetHandle });
  }, [model, send]);

  // Which element (container or leaf) is under a flow position: the innermost one.
  const elementAt = (pt) => {
    let best = null, bestDepth = -1;
    for (const [id, L] of layout) {
      if (mode !== 'instances') {
        const a = { x: L.x, y: L.y };
        if (pt.x >= a.x && pt.x <= a.x + L.w && pt.y >= a.y && pt.y <= a.y + L.h) best = id;
        continue;
      }
      const a = absolute(layout, id);
      if (pt.x >= a.x && pt.x <= a.x + L.w && pt.y >= a.y && pt.y <= a.y + L.h) {
        let d = 0, cur = L;
        while (cur.parent) { d++; cur = layout.get(cur.parent); }
        if (d > bestDepth) { best = id; bestDepth = d; }
      }
    }
    return best;
  };

  const onDragOver = (e) => {
    if (!e.dataTransfer.types.includes(DRAG_MIME)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
    const pt = rf.screenToFlowPosition({ x: e.clientX, y: e.clientY });
    const t = elementAt(pt);
    if (t !== dropTarget) setDropTarget(t);
  };

  const onDrop = (e) => {
    const raw = e.dataTransfer.getData(DRAG_MIME);
    setDropTarget(null);
    if (!raw || !model) return;
    e.preventDefault();
    const item = JSON.parse(raw);
    const pt = rf.screenToFlowPosition({ x: e.clientX, y: e.clientY });
    const target = elementAt(pt);
    addFromPalette(item, target, pt);
  };

  const addFromPalette = (item, target, pt) => {
    if (!model.editable) {
      setNotes([{ error: true, text: 'This view is read only.' }]);
      return;
    }
    if (mode === 'instances') {
      if (item.kind === 'interfaces') return;
      if (!hierarchy) {
        send({ op: 'addHierarchy', name: 'Plant' });
        return;
      }
      let parent = hierarchy.path, parentKey = hierarchy.id, rel = pt;
      const tEl = target && model.elements[target];
      if (tEl && (tEl.editable)) {
        parent = tEl.path;
        parentKey = tEl.id;
        if (pt) {
          const a = absolute(layout, target);
          rel = { x: pt.x - a.x, y: pt.y - a.y };
        }
      }
      if (rel) pendingDrop.current = { parent: parentKey, pos: { x: Math.round(rel.x), y: Math.round(rel.y) } };
      send({ op: 'addElement', parent, cls: item.path, kind: item.kind === 'roles' ? 'role' : 'unit' });
    } else {
      const cls = target && model.classes.find((c) => c.path === target);
      if (item.kind === 'interfaces') {
        const owner = cls || (sel && sel.kind === 'class' && model.classes.find((c) => c.path === sel.id));
        if (!owner) {
          setNotes([{ error: true, text: 'Drop the interface class onto a system unit class.' }]);
          return;
        }
        const have = new Set(owner.ports.map((x) => x.name));
        let k = 1;
        while (have.has(item.name.replace(/Interface$/, '') + k)) k++;
        setDialog({ kind: 'port', owner: owner.path, ownerName: owner.name, cls: item.path, clsName: item.name, name: item.name.replace(/Interface$/, '') + k });
        return;
      }
      if (pt) pendingDrop.current = { classPath: '', pos: { x: Math.round(pt.x), y: Math.round(pt.y) } };
      setDialog(item.kind === 'roles' ? { role: item.path, name: '' } : { base: item.path, name: '' });
    }
  };

  const onKeyDown = (e) => {
    if ((e.key === 'Delete' || e.key === 'Backspace') && sel && !['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName)) {
      if (sel.kind === 'link') {
        const l = model.links.find((x) => x.id === sel.id);
        if (l && l.editable) send({ op: 'delete', linkAt: l.at });
      } else if (sel.kind === 'element') {
        const el = model.elements[sel.id];
        if (el && el.editable) send({ op: 'delete', path: el.path });
      } else if (sel.kind === 'class') {
        const c = model.classes.find((x) => x.path === sel.id);
        if (c && c.editable) send({ op: 'delete', path: c.path });
      }
      setSel(null);
    }
  };

  if (!model) {
    return <div className="loading">{error ? <pre className="error">{error}</pre> : 'Reading the model…'}</div>;
  }

  const selName = sel && sel.kind === 'element' && model.elements[sel.id] ? model.elements[sel.id].name
    : sel && sel.kind === 'class' ? sel.id.split('/').pop() : hierarchy && hierarchy.name;

  return (
    <div className="app" onKeyDown={onKeyDown} tabIndex={-1}>
      <header className="toolbar">
        <div className="tabs">
          <button className={mode === 'instances' ? 'on' : ''} onClick={() => setMode('instances')}>Instances</button>
          <button className={mode === 'classes' ? 'on' : ''} onClick={() => setMode('classes')}>Classes ({model.classes.length})</button>
        </div>
        {mode === 'instances' && model.hierarchies.length > 1 && (
          <select value={hierarchy ? hierarchy.id : ''} onChange={(e) => { setHid(e.target.value); setSel(null); }}>
            {model.hierarchies.map((h) => <option key={h.id} value={h.id}>{h.name}</option>)}
          </select>
        )}
        {mode === 'instances' && model.hierarchies.length === 1 && <span className="crumb">{hierarchy.name}</span>}
        {mode === 'classes' && model.editable && <button onClick={() => setDialog({ name: '' })}>New class…</button>}
        {mode === 'instances' && model.editable && !hierarchy && <button onClick={() => send({ op: 'addHierarchy', name: 'Plant' })}>New instance hierarchy</button>}
        <span className="spacer" />
        {busy && <span className="busy">updating…</span>}
        {error && <span className="note error" title={error}>The text has an error; showing the last good model.</span>}
        {!error && notes.map((n, i) => <span key={i} className={'note' + (n.error ? ' error' : '')}>{n.text}</span>)}
        <button title="Arrange automatically (forget dragged positions)" onClick={() => { setSaved({}); setTimeout(() => rf.fitView({ padding: 0.15, duration: 200, maxZoom: 1 }), 60); }}>Arrange</button>
        <button onClick={() => host.openText()}>Text</button>
      </header>
      <div className="body">
        <Palette model={model} mode={mode} selectedName={selName} toClasses={() => setMode('classes')} onPick={(kind, c) => {
          const target = sel && (sel.kind === 'element' || sel.kind === 'class') ? sel.id : null;
          addFromPalette({ path: c.path, kind, name: c.name }, target, null);
        }} />
        <div className="canvas" ref={wrap} onDragOver={onDragOver} onDrop={onDrop} onDragLeave={() => setDropTarget(null)}>
          <ReactFlow nodes={rfNodes} edges={edges} nodeTypes={nodeTypes}
            onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onConnect={onConnect}
            onPaneClick={() => setSel(null)}
            connectionMode={ConnectionMode.Loose} deleteKeyCode={null} minZoom={0.1} maxZoom={2.5}
            nodesConnectable={model.editable && mode === 'instances'} elevateEdgesOnSelect proOptions={{ hideAttribution: true }}>
            <Background gap={20} size={1} />
            <Controls showInteractive={false} />
            <MiniMap pannable zoomable nodeStrokeWidth={2} />
          </ReactFlow>
          {mode === 'instances' && hierarchy && !hierarchy.children.length && (
            <div className="empty-hint">{model.classes.length || model.palette.units.length
              ? 'Drag a system unit class from the left onto the canvas to create the first instance.'
              : <>Instances are made from system unit classes, and this file has none yet. <button onClick={() => setMode('classes')}>Create a class</button></>}</div>
          )}
          {mode === 'instances' && !hierarchy && model.editable && (
            <div className="empty-hint">
              A model has system unit classes (your types, built from library roles) and instances of them.
              <div className="hint-actions">
                <button onClick={() => setMode('classes')}>Start with a class</button>
                <button onClick={() => send({ op: 'addHierarchy', name: 'Plant' })}>New instance hierarchy</button>
              </div>
            </div>
          )}
          {mode === 'classes' && !model.classes.length && (
            <div className="empty-hint">No system unit classes in this file yet. Drag a role from the left (for example Actuator or Sensor) to create one.</div>
          )}
        </div>
        <Inspector model={model} sel={sel} send={send} reveal={host.reveal} setMode={setMode} hierarchy={hierarchy} />
      </div>
      {dialog && dialog.kind === 'port' && (
        <PortDialog dialog={dialog} onCancel={() => setDialog(null)}
          onDone={(name) => { setDialog(null); send({ op: 'addPort', owner: dialog.owner, cls: dialog.cls, name }); }} />
      )}
      {dialog && dialog.kind !== 'port' && (
        <NewClassDialog model={model} initial={dialog} onCancel={() => { setDialog(null); pendingDrop.current = null; }}
          onDone={(op) => { setDialog(null); send(op); setModeRaw('classes'); }} />
      )}
    </div>
  );
}

export function App({ host }) {
  return (
    <ReactFlowProvider>
      <Diagram host={host} />
    </ReactFlowProvider>
  );
}
