// AML Canvas model: reads a CAEX document into diagram views and turns diagram edits
// into minimal text edits on the original file. No dependencies, no vscode API, so the
// same file runs in the VS Code / Theia webview, in a plain browser and in node tests.
// SPDX-License-Identifier: MIT
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.AmlModel = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  // ---------------------------------------------------------------- parsing

  const TAG_RE = /<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|<\?[\s\S]*?\?>|<(\/?)([A-Za-z_][\w.:-]*)((?:[^>"']|"[^"]*"|'[^']*')*?)(\/?)>/g;
  const ATTR_RE = /([A-Za-z_][\w.:-]*)\s*=\s*("([^"]*)"|'([^']*)')/g;

  function decode(s) {
    return s.replace(/&(lt|gt|amp|quot|apos|#\d+|#x[0-9a-fA-F]+);/g, (m, e) => {
      if (e === 'lt') return '<';
      if (e === 'gt') return '>';
      if (e === 'amp') return '&';
      if (e === 'quot') return '"';
      if (e === 'apos') return "'";
      if (e[1] === 'x') return String.fromCodePoint(parseInt(e.slice(2), 16));
      return String.fromCodePoint(parseInt(e.slice(1), 10));
    });
  }
  const escText = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const escAttr = (s) => escText(s).replace(/"/g, '&quot;');

  // Element tree with offsets: { tag, attrs, attrSpans, start, openEnd, closeStart, end, children, parent }
  function parse(text) {
    const doc = { tag: '#document', children: [], start: 0, end: text.length, attrs: {}, attrSpans: {} };
    const stack = [doc];
    let m;
    TAG_RE.lastIndex = 0;
    while ((m = TAG_RE.exec(text))) {
      if (!m[2]) continue;
      const [whole, closing, tag, rest, selfClosing] = m;
      if (closing) {
        for (let i = stack.length - 1; i > 0; i--) {
          if (stack[i].tag === tag) {
            for (let j = stack.length - 1; j >= i; j--) {
              stack[j].closeStart = m.index;
              stack[j].end = m.index + whole.length;
            }
            stack.length = i;
            break;
          }
        }
        continue;
      }
      const el = { tag, attrs: {}, attrSpans: {}, start: m.index, openEnd: m.index + whole.length, children: [], parent: stack[stack.length - 1] };
      const restStart = m.index + 1 + tag.length;
      let a;
      ATTR_RE.lastIndex = 0;
      while ((a = ATTR_RE.exec(rest))) {
        const raw = a[3] !== undefined ? a[3] : a[4];
        const vStart = restStart + a.index + a[0].length - raw.length - 1;
        el.attrs[a[1]] = decode(raw);
        el.attrSpans[a[1]] = { start: vStart, end: vStart + raw.length };
      }
      el.parent.children.push(el);
      if (selfClosing) {
        el.selfClosing = true;
        el.closeStart = el.end = el.openEnd;
      } else stack.push(el);
    }
    return doc;
  }

  const kids = (el, tag) => el.children.filter((c) => c.tag === tag);
  const kid = (el, tag) => el.children.find((c) => c.tag === tag);
  function walk(el, fn) {
    for (const c of el.children) {
      if (fn(c) === false) continue;
      walk(c, fn);
    }
  }
  const innerText = (text, el) => (el && !el.selfClosing ? decode(text.slice(el.openEnd, el.closeStart)) : '');
  function attrValue(text, el, name) {
    const at = kids(el, 'Attribute').find((x) => x.attrs.Name === name);
    if (!at) return undefined;
    return innerText(text, kid(at, 'Value'));
  }
  const lastSeg = (p) => (p || '').split('/').pop();
  function roles(el) {
    const r = [];
    for (const c of el.children) {
      if (c.tag === 'RoleRequirements') r.push(lastSeg(c.attrs.RefBaseRoleClassPath));
      if (c.tag === 'SupportedRoleClass') r.push(lastSeg(c.attrs.RefRoleClassPath));
    }
    return r;
  }
  const hasRole = (el, name) => roles(el).includes(name);

  // ---------------------------------------------------------------- views

  // Reads everything the three diagram views need in one pass.
  function read(text) {
    const doc = parse(text);
    const caex = kid(doc, 'CAEXFile') || doc;
    const byId = new Map();
    const links = [];
    const ifaces = new Map(); // "ownerId:Name" -> { owner, el, name }
    walk(caex, (el) => {
      if (el.attrs.ID) byId.set(el.attrs.ID, el);
      if (el.tag === 'InternalLink') links.push(el);
      if (el.tag === 'ExternalInterface' && el.parent.attrs.ID) {
        ifaces.set(el.parent.attrs.ID + ':' + el.attrs.Name, { owner: el.parent, el, name: el.attrs.Name });
      }
    });
    const hierarchies = kids(caex, 'InstanceHierarchy');
    const sucLibs = kids(caex, 'SystemUnitClassLib');

    // Tags and channels
    const tagTables = [];
    const devices = [];
    const subnets = [];
    let app = null;
    for (const ih of hierarchies) {
      walk(ih, (el) => {
        if (el.tag !== 'InternalElement') return;
        if (hasRole(el, 'TagTable')) tagTables.push(el);
        if (hasRole(el, 'Device')) devices.push(el);
        if (hasRole(el, 'Subnet')) subnets.push(el);
        if (!app && hasRole(el, 'ControlApplication')) app = el;
      });
    }
    const tags = [];
    for (const tt of tagTables) {
      for (const ei of kids(tt, 'ExternalInterface')) {
        if (lastSeg(ei.attrs.RefBaseClassPath) !== 'Tag') continue;
        tags.push({
          key: tt.attrs.ID + ':' + ei.attrs.Name,
          id: ei.attrs.ID, name: ei.attrs.Name,
          dataType: attrValue(text, ei, 'DataType') || '',
          io: (attrValue(text, ei, 'IoType') || '').toLowerCase() === 'output' ? 'out' : 'in',
          address: attrValue(text, ei, 'LogicalAddress') || '',
          comment: attrValue(text, ei, 'Comment') || '',
          start: ei.start,
        });
      }
    }

    // Component types (project library)
    const types = [];
    for (const lib of sucLibs) {
      for (const suc of kids(lib, 'SystemUnitClass')) {
        const r = roles(suc);
        if (!r.includes('ComponentType') && !r.includes('SequenceType')) continue;
        types.push({
          path: lib.attrs.Name + '/' + suc.attrs.Name, name: suc.attrs.Name, id: suc.attrs.ID,
          sequence: r.includes('SequenceType'),
          comment: attrValue(text, suc, 'Comment') || '',
          ports: portsOf(text, suc),
          start: suc.start,
        });
      }
    }

    // Component instances
    const components = [];
    if (app) {
      for (const ie of kids(app, 'InternalElement')) {
        components.push({
          id: ie.attrs.ID, name: ie.attrs.Name,
          type: ie.attrs.RefBaseSystemUnitPath || '',
          ports: portsOf(text, ie),
          start: ie.start,
        });
      }
    }

    // Links, resolved
    const tagByKey = new Map(tags.map((t) => [t.key, t]));
    const compById = new Map(components.map((c) => [c.id, c]));
    const resolve = (ref) => {
      const i = (ref || '').lastIndexOf(':');
      const ownerId = ref.slice(0, i), name = ref.slice(i + 1);
      if (tagByKey.has(ref)) return { kind: 'tag', ref, tag: tagByKey.get(ref), label: 'Tag:' + name };
      const comp = compById.get(ownerId);
      if (comp) {
        const port = comp.ports.find((p) => p.name === name);
        if (port) return { kind: 'port', ref, comp, port, label: comp.name + '.' + name };
      }
      const f = ifaces.get(ref);
      if (f) return { kind: lastSeg(f.el.attrs.RefBaseClassPath) === 'Channel' ? 'channel' : 'iface', ref, owner: f.owner, el: f.el, label: f.owner.attrs.Name + '.' + name };
      return { kind: 'missing', ref, label: ref };
    };
    const resolvedLinks = links.map((l) => ({
      name: l.attrs.Name || '', start: l.start, end: l.end,
      a: resolve(l.attrs.RefPartnerSideA || ''), b: resolve(l.attrs.RefPartnerSideB || ''),
      refA: l.attrs.RefPartnerSideA, refB: l.attrs.RefPartnerSideB,
    }));

    // Hardware
    const channelTag = new Map(); // channel ref -> tag
    for (const l of resolvedLinks) {
      if (l.a.kind === 'channel' && l.b.kind === 'tag') channelTag.set(l.a.ref, { tag: l.b.tag, link: l });
      if (l.b.kind === 'channel' && l.a.kind === 'tag') channelTag.set(l.b.ref, { tag: l.a.tag, link: l });
    }
    const tagChannel = new Map();
    const hardware = devices.map((dev) => readDevice(text, dev, channelTag, tagChannel));
    for (const t of tags) {
      const ch = tagChannel.get(t.key);
      if (ch) t.channel = ch;
    }
    const nets = subnets.map((s) => ({
      id: s.attrs.ID, name: s.attrs.Name, type: attrValue(text, s, 'Type') || '',
      nodes: resolvedLinks
        .filter((l) => l.b.kind === 'iface' && l.b.owner === s && l.a.owner)
        .map((l) => ({ name: l.a.owner.attrs.Name, address: attrValue(text, l.a.owner, 'NetworkAddress') || '', device: deviceName(l.a.owner) })),
    }));

    // Sequences
    const sequences = [];
    for (const lib of sucLibs) {
      for (const suc of kids(lib, 'SystemUnitClass')) {
        if (!hasRole(suc, 'SequenceType')) continue;
        const steps = [], transitions = [];
        for (const ie of kids(suc, 'InternalElement')) {
          if (hasRole(ie, 'Step')) {
            steps.push({
              id: ie.attrs.ID, name: ie.attrs.Name,
              initial: (attrValue(text, ie, 'Initial') || '').trim() === 'true',
              action: (attrValue(text, ie, 'Action') || '').replace(/\n$/, ''),
              start: ie.start,
            });
          } else if (hasRole(ie, 'Transition')) {
            transitions.push({
              id: ie.attrs.ID, name: ie.attrs.Name,
              from: (attrValue(text, ie, 'From') || '').trim(),
              to: (attrValue(text, ie, 'To') || '').trim(),
              condition: (attrValue(text, ie, 'Condition') || '').trim(),
              start: ie.start,
            });
          }
        }
        const iv = kids(suc, 'Attribute').find((x) => x.attrs.Name === 'InternalVars');
        sequences.push({
          id: suc.attrs.ID, name: suc.attrs.Name, path: lib.attrs.Name + '/' + suc.attrs.Name, start: suc.start,
          ports: portsOf(text, suc), steps, transitions,
          vars: iv ? kids(iv, 'Attribute').map((v) => ({ name: v.attrs.Name, dataType: attrValue(text, v, 'DataType') || '' })) : [],
          instances: components.filter((c) => c.type === lib.attrs.Name + '/' + suc.attrs.Name).map((c) => c.name),
        });
      }
    }

    const wiring = resolvedLinks.filter((l) => isSignal(l.a) && isSignal(l.b));
    return { text, doc, byId, app, tags, types, components, links: resolvedLinks, wiring, hardware, nets, sequences };
  }

  const isSignal = (e) => e.kind === 'tag' || e.kind === 'port';

  function deviceName(el) {
    for (let p = el; p && p.tag === 'InternalElement'; p = p.parent) if (hasRole(p, 'Device')) return p.attrs.Name;
    return '';
  }

  function portsOf(text, el) {
    const out = [];
    for (const ei of kids(el, 'ExternalInterface')) {
      const cls = lastSeg(ei.attrs.RefBaseClassPath);
      if (cls !== 'ComponentInput' && cls !== 'ComponentOutput') continue;
      out.push({ name: ei.attrs.Name, id: ei.attrs.ID, dir: cls === 'ComponentInput' ? 'in' : 'out', dataType: attrValue(text, ei, 'DataType') || '' });
    }
    return out;
  }

  function readDevice(text, dev, channelTag, tagChannel) {
    const items = [];
    const absorbed = new Set();
    const visit = (el, depth) => {
      for (const ie of kids(el, 'InternalElement')) {
        if (absorbed.has(ie)) continue;
        if (!hasRole(ie, 'DeviceItem') && !hasRole(ie, 'CommunicationInterface') && !hasRole(ie, 'Node') && !hasRole(ie, 'TagTable')) continue;
        if (hasRole(ie, 'TagTable')) continue;
        const channels = [];
        const collect = (x) => {
          for (const ei of kids(x, 'ExternalInterface')) {
            if (lastSeg(ei.attrs.RefBaseClassPath) !== 'Channel') continue;
            const ref = x.attrs.ID + ':' + ei.attrs.Name;
            const hit = channelTag.get(ref);
            const ch = {
              ref, name: ei.attrs.Name,
              io: (attrValue(text, ei, 'IoType') || '').toLowerCase() === 'output' ? 'out' : 'in',
              number: Number(attrValue(text, ei, 'Number') || 0),
              type: attrValue(text, ei, 'Type') || '',
              tag: hit ? hit.tag : null,
              linkStart: hit ? hit.link.start : null,
              module: ie.attrs.Name,
            };
            if (hit) tagChannel.set(hit.tag.key, { module: ie.attrs.Name, channel: ei.attrs.Name, number: ch.number, io: ch.io });
            channels.push(ch);
          }
        };
        collect(ie);
        // built-in submodules carry the channels in AR APC
        for (const sub of kids(ie, 'InternalElement')) {
          if ((attrValue(text, sub, 'BuiltIn') || '') !== 'true') continue;
          const n = channels.length;
          collect(sub);
          if (channels.length > n) absorbed.add(sub);
        }
        const isTop = depth === 0;
        items.push({
          id: ie.attrs.ID, name: ie.attrs.Name, depth,
          typeName: attrValue(text, ie, 'TypeName') || '',
          kind: attrValue(text, ie, 'DeviceItemType') || (hasRole(ie, 'CommunicationInterface') ? 'Interface' : hasRole(ie, 'Node') ? 'Node' : ''),
          position: Number(attrValue(text, ie, 'PositionNumber') || 0),
          builtIn: (attrValue(text, ie, 'BuiltIn') || '') === 'true',
          order: (attrValue(text, ie, 'TypeIdentifier') || '').replace(/^OrderNumber:/, ''),
          address: attrValue(text, ie, 'NetworkAddress') || '',
          channels, isTop,
        });
        visit(ie, depth + 1);
      }
    };
    visit(dev, 0);
    return { id: dev.attrs.ID, name: dev.attrs.Name, type: (attrValue(text, dev, 'TypeIdentifier') || '').replace(/^System:/, ''), items };
  }

  // ---------------------------------------------------------------- text edits

  // CAEX content model order for InternalElement / SystemUnitClass children.
  const ORDER = ['Description', 'Version', 'Revision', 'Copyright', 'AdditionalInformation', 'Attribute', 'ExternalInterface', 'InternalElement', 'SupportedRoleClass', 'InternalLink', 'RoleRequirements', 'MappingObject'];
  const rank = (tag) => { const i = ORDER.indexOf(tag); return i < 0 ? ORDER.length : i; };

  function lineStart(text, off) { return text.lastIndexOf('\n', off - 1) + 1; }
  function indentAt(text, off) { const ls = lineStart(text, off); return /^[ \t]*/.exec(text.slice(ls, off))[0]; }
  function indentUnit(text) {
    const m = /\n([ \t]+)</.exec(text);
    return m ? (m[1][0] === '\t' ? '\t' : m[1].length >= 4 ? '    ' : '  ') : '\t';
  }
  const eol = (text) => (text.includes('\r\n') ? '\r\n' : '\n');

  // Edit that inserts a block of lines as a child of `parent` at its schema position.
  function insertChild(text, parent, tag, lines) {
    const unit = indentUnit(text), nl = eol(text);
    const pIndent = indentAt(text, parent.start);
    const ind = pIndent + unit;
    const block = lines.map((l) => ind + l).join(nl) + nl;
    if (parent.selfClosing) {
      const s = parent.openEnd - 2; // "/>"
      return { start: s, end: parent.openEnd, text: '>' + nl + block + pIndent + '</' + parent.tag + '>' };
    }
    const r = rank(tag);
    const before = parent.children.find((c) => rank(c.tag) > r);
    const at = before ? lineStart(text, before.start) : lineStart(text, parent.closeStart);
    return { start: at, end: at, text: block };
  }

  // Edit that removes an element together with its own lines.
  function removeEl(text, el) {
    let s = el.start, e = el.end;
    const ls = lineStart(text, s);
    if (/^[ \t]*$/.test(text.slice(ls, s))) s = ls;
    const m = /^[ \t]*\r?\n/.exec(text.slice(e));
    if (m) e += m[0].length;
    return { start: s, end: e, text: '' };
  }

  function setAttr(el, name, value) {
    const sp = el.attrSpans[name];
    if (sp) return { start: sp.start, end: sp.end, text: escAttr(value) };
    const at = el.openEnd - (el.selfClosing ? 2 : 1);
    return { start: at, end: at, text: ` ${name}="${escAttr(value)}"` };
  }

  // Sets <Attribute Name=name><Value>value</Value></Attribute> on el.
  function setAttributeValue(text, el, name, value, dataType) {
    const at = kids(el, 'Attribute').find((x) => x.attrs.Name === name);
    const v = kid(at || { children: [] }, 'Value');
    if (v && !v.selfClosing) return { start: v.openEnd, end: v.closeStart, text: escText(value) };
    const unit = indentUnit(text), nl = eol(text);
    const dt = dataType || (at && at.attrs.AttributeDataType) || 'xs:string';
    const lines = [`<Attribute Name="${escAttr(name)}" AttributeDataType="${dt}">`, `${unit}<Value>${escText(value)}</Value>`, `</Attribute>`];
    if (at) {
      const ind = indentAt(text, at.start);
      return { start: at.start, end: at.end, text: lines.map((l, i) => (i ? ind : '') + l).join(nl) };
    }
    return insertChild(text, el, 'Attribute', lines);
  }

  function applyEdits(text, edits) {
    const sorted = dropContained(edits).sort((x, y) => y.start - x.start || y.end - x.end);
    let out = text;
    for (const e of sorted) out = out.slice(0, e.start) + e.text + out.slice(e.end);
    return out;
  }
  // Removing a parent element makes edits inside it redundant.
  function dropContained(edits) {
    return edits.filter((e, i) => !edits.some((o, j) => j !== i && o.text === '' && o.start <= e.start && e.end <= o.end && (o.end - o.start) > (e.end - e.start)));
  }

  function uuid() {
    if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
      const r = (Math.random() * 16) | 0;
      return (c === 'x' ? r : (r & 3) | 8).toString(16);
    });
  }

  // Lowest common InternalElement ancestor of two elements.
  function commonParent(a, b) {
    const chain = new Set();
    for (let p = a; p; p = p.parent) chain.add(p);
    for (let p = b; p; p = p.parent) if (chain.has(p) && (p.tag === 'InternalElement' || p.tag === 'InstanceHierarchy' || p.tag === 'SystemUnitClass')) return p;
    return null;
  }

  // ---------------------------------------------------------------- operations
  // Each returns { edits, summary } or throws Error with a user-facing message.

  const ops = {};

  ops.connect = function (m, fromRef, toRef) {
    const all = m.links;
    const ends = [fromRef, toRef].map((r) => endpointInfo(m, r));
    let [src, dst] = ends;
    // normalise: source drives, sink is driven
    const drives = (e) => (e.kind === 'tag' ? e.io === 'in' : e.dir === 'out');
    if (!drives(src) && drives(dst)) [src, dst] = [dst, src];
    if (!drives(src)) throw new Error(`${src.label} and ${dst.label} are both sinks. Connect an output or input tag to an input.`);
    if (drives(dst)) throw new Error(`${src.label} and ${dst.label} are both sources. Connect a source to an input or output tag.`);
    if (src.kind === 'tag' && dst.kind === 'tag') throw new Error('Tags cannot be wired to each other directly.');
    if (src.comp && dst.comp && src.comp.id === dst.comp.id) throw new Error('A component cannot feed itself directly.');
    const dt = (e) => (e.dataType || '').toUpperCase();
    if (dt(src) && dt(dst) && dt(src) !== dt(dst)) throw new Error(`Type mismatch: ${src.label} is ${src.dataType}, ${dst.label} is ${dst.dataType}.`);
    const existing = all.find((l) => (l.refA === dst.ref || l.refB === dst.ref) && (l.refA === src.ref || l.refB === src.ref));
    if (existing) throw new Error('These two are already connected.');
    if (dst.kind === 'port') {
      const driver = m.wiring.find((l) => l.b.ref === dst.ref || (l.a.ref === dst.ref && l.b.kind === 'tag' && l.b.tag.io === 'in'));
      if (driver) throw new Error(`${dst.label} already has a driver (${(driver.a.ref === dst.ref ? driver.b : driver.a).label}). Delete that wire first.`);
    }
    if (dst.kind === 'tag') {
      const driver = m.wiring.find((l) => l.b.ref === dst.ref);
      if (driver) throw new Error(`Output tag ${dst.name} is already written by ${driver.a.label}.`);
    }
    const parent = commonParent(src.el, dst.el);
    const name = `Link ${src.label} -> ${dst.label}`;
    const edit = insertChild(m.text, parent, 'InternalLink', [`<InternalLink Name="${escAttr(name)}" RefPartnerSideA="${escAttr(src.ref)}" RefPartnerSideB="${escAttr(dst.ref)}" />`]);
    return { edits: [edit], summary: `Added InternalLink "${name}" in ${parent.attrs.Name}` };
  };

  function endpointInfo(m, ref) {
    const t = m.tags.find((x) => x.key === ref);
    if (t) return { kind: 'tag', ref, io: t.io, dataType: t.dataType, label: 'Tag:' + t.name, name: t.name, el: m.byId.get(ref.slice(0, ref.lastIndexOf(':'))) };
    const i = ref.lastIndexOf(':');
    const comp = m.components.find((c) => c.id === ref.slice(0, i));
    const port = comp && comp.ports.find((p) => p.name === ref.slice(i + 1));
    if (!port) throw new Error('Unknown connection point ' + ref);
    return { kind: 'port', ref, comp, dir: port.dir, dataType: port.dataType, label: comp.name + '.' + port.name, el: m.byId.get(comp.id) };
  }

  ops.deleteLink = function (m, linkStart) {
    const el = findAt(m.doc, linkStart, 'InternalLink');
    if (!el) throw new Error('Link not found.');
    return { edits: [removeEl(m.text, el)], summary: `Removed InternalLink "${el.attrs.Name || ''}"` };
  };

  ops.rename = function (m, id, newName) {
    newName = String(newName).trim();
    const el = m.byId.get(id);
    if (!el) throw new Error('Element not found.');
    if (!newName) throw new Error('Name cannot be empty.');
    const old = el.attrs.Name;
    if (old === newName) return { edits: [], summary: '' };
    const sib = el.parent.children.find((c) => c !== el && c.tag === el.tag && c.attrs.Name === newName);
    if (sib) throw new Error(`"${newName}" already exists here.`);
    const edits = [setAttr(el, 'Name', newName)];
    // Steps are referenced by name from transitions
    if (hasRole(el, 'Step')) {
      for (const t of kids(el.parent, 'InternalElement').filter((x) => hasRole(x, 'Transition'))) {
        for (const k of ['From', 'To']) if ((attrValue(m.text, t, k) || '').trim() === old) edits.push(setAttributeValue(m.text, t, k, newName));
      }
    }
    // Link names that mention the component are refreshed for readability
    if (el.parent === m.app) {
      for (const l of m.links) {
        if (!l.name.includes(old + '.')) continue;
        const lel = findAt(m.doc, l.start, 'InternalLink');
        edits.push(setAttr(lel, 'Name', l.name.split(old + '.').join(newName + '.')));
      }
    }
    return { edits, summary: `Renamed ${el.tag} "${old}" to "${newName}"` + (edits.length > 1 ? ` and updated ${edits.length - 1} reference(s)` : '') };
  };

  ops.addComponent = function (m, typePath) {
    if (!m.app) throw new Error('No ControlApplication in this file.');
    const [libName, className] = typePath.split('/');
    const lib = kids(kid(m.doc, 'CAEXFile') || m.doc, 'SystemUnitClassLib').find((l) => l.attrs.Name === libName);
    const suc = lib && kids(lib, 'SystemUnitClass').find((s) => s.attrs.Name === className);
    if (!suc) throw new Error('Type not found: ' + typePath);
    const taken = new Set(kids(m.app, 'InternalElement').map((e) => e.attrs.Name));
    let n = 1, name = className;
    while (taken.has(name)) name = className + '_' + ++n;
    const unit = indentUnit(m.text);
    const id = uuid();
    const lines = [`<InternalElement Name="${escAttr(name)}" ID="${id}" RefBaseSystemUnitPath="${escAttr(typePath)}">`];
    const baseInd = indentAt(m.text, suc.start) + unit;
    for (const ei of kids(suc, 'ExternalInterface')) {
      const cls = lastSeg(ei.attrs.RefBaseClassPath);
      if (cls !== 'ComponentInput' && cls !== 'ComponentOutput') continue;
      let src = m.text.slice(ei.start, ei.end);
      src = src.replace(/\bID="[^"]*"/, `ID="${uuid()}"`);
      for (const line of src.split(/\r?\n/)) lines.push(unit + (line.startsWith(baseInd) ? line.slice(baseInd.length) : line.replace(/^[ \t]+/, '')));
    }
    lines.push(`${unit}<RoleRequirements RefBaseRoleClassPath="APCBridgeExtRoleClassLib/ComponentInstance" />`);
    lines.push('</InternalElement>');
    return { edits: [insertChild(m.text, m.app, 'InternalElement', lines)], summary: `Added component "${name}" (${className}) with ${kids(suc, 'ExternalInterface').length} ports`, newId: id };
  };

  ops.deleteComponent = function (m, id) {
    const el = m.byId.get(id);
    if (!el) throw new Error('Component not found.');
    const edits = [removeEl(m.text, el)];
    let n = 0;
    for (const l of m.links) {
      if ((l.refA || '').startsWith(id + ':') || (l.refB || '').startsWith(id + ':')) {
        edits.push(removeEl(m.text, findAt(m.doc, l.start, 'InternalLink')));
        n++;
      }
    }
    return { edits, summary: `Deleted component "${el.attrs.Name}" and ${n} link(s)` };
  };

  // Hardware: assign a tag to a channel (replaces the channel's current tag link).
  ops.assignChannel = function (m, channelRef, tagKey) {
    const edits = [];
    let removed = '';
    for (const l of m.links) {
      const touchesChannel = l.refA === channelRef || l.refB === channelRef;
      const touchesTagChannel = (l.refA === tagKey || l.refB === tagKey) && (l.a.kind === 'channel' || l.b.kind === 'channel');
      if (touchesChannel || (tagKey && touchesTagChannel)) {
        edits.push(removeEl(m.text, findAt(m.doc, l.start, 'InternalLink')));
        removed = removed || l.name;
      }
    }
    if (!tagKey) return { edits, summary: `Unassigned channel (removed "${removed}")` };
    const tag = m.tags.find((t) => t.key === tagKey);
    const i = channelRef.lastIndexOf(':');
    const chOwner = m.byId.get(channelRef.slice(0, i));
    const tagOwner = m.byId.get(tagKey.slice(0, tagKey.lastIndexOf(':')));
    const parent = commonParent(chOwner, tagOwner);
    const name = `Link to ${tag.name}`;
    edits.push(insertChild(m.text, parent, 'InternalLink', [`<InternalLink Name="${escAttr(name)}" RefPartnerSideA="${escAttr(channelRef)}" RefPartnerSideB="${escAttr(tagKey)}" />`]));
    return { edits, summary: `Wired ${tag.name} to ${chOwner.attrs.Name} ${channelRef.slice(i + 1)}` + (removed ? ` (replaced "${removed}")` : '') };
  };

  // Sequence edits
  function seqEl(m, seqId) {
    const el = m.byId.get(seqId);
    if (!el) throw new Error('Sequence not found.');
    return el;
  }
  ops.setCondition = function (m, transId, cond) {
    const el = m.byId.get(transId);
    return { edits: [setAttributeValue(m.text, el, 'Condition', cond.trim())], summary: `Condition of ${el.attrs.Name}: ${cond.trim()}` };
  };
  ops.setAction = function (m, stepId, action) {
    const el = m.byId.get(stepId);
    const v = action.replace(/\s+$/, '') + '\n';
    return { edits: [setAttributeValue(m.text, el, 'Action', v)], summary: `Action of step ${el.attrs.Name} updated` };
  };
  ops.setInitial = function (m, seqId, stepId) {
    const seq = seqEl(m, seqId);
    const edits = [];
    for (const s of kids(seq, 'InternalElement').filter((x) => hasRole(x, 'Step'))) {
      const want = s.attrs.ID === stepId ? 'true' : 'false';
      if ((attrValue(m.text, s, 'Initial') || '').trim() !== want) edits.push(setAttributeValue(m.text, s, 'Initial', want, 'xs:boolean'));
    }
    return { edits, summary: `Initial step: ${m.byId.get(stepId).attrs.Name}` };
  };
  ops.addStep = function (m, seqId, afterStepId) {
    const seq = seqEl(m, seqId);
    const stepEls = kids(seq, 'InternalElement').filter((x) => hasRole(x, 'Step'));
    const taken = new Set(kids(seq, 'InternalElement').map((x) => x.attrs.Name));
    let n = stepEls.length + 1, name = 'Step' + n;
    while (taken.has(name)) name = 'Step' + ++n;
    const unit = indentUnit(m.text);
    const lines = [
      `<InternalElement Name="${name}" ID="${uuid()}">`,
      `${unit}<Attribute Name="Initial" AttributeDataType="xs:boolean">`, `${unit}${unit}<Value>false</Value>`, `${unit}</Attribute>`,
      `${unit}<Attribute Name="Action" AttributeDataType="xs:string">`, `${unit}${unit}<Value></Value>`, `${unit}</Attribute>`,
      `${unit}<RoleRequirements RefBaseRoleClassPath="APCBridgeExtRoleClassLib/Step" />`,
      `</InternalElement>`,
    ];
    const after = afterStepId ? m.byId.get(afterStepId) : stepEls[stepEls.length - 1];
    let edit;
    if (after) {
      const at = after.end + (/^[ \t]*\r?\n/.exec(m.text.slice(after.end)) || [''])[0].length;
      const ind = indentAt(m.text, after.start), nl = eol(m.text);
      edit = { start: at, end: at, text: lines.map((l) => ind + l).join(nl) + nl };
    } else edit = insertChild(m.text, seq, 'InternalElement', lines);
    return { edits: [edit], summary: `Added step ${name}`, newName: name };
  };
  ops.addTransition = function (m, seqId, fromName, toName) {
    const seq = seqEl(m, seqId);
    const ies = kids(seq, 'InternalElement');
    const trans = ies.filter((x) => hasRole(x, 'Transition'));
    const taken = new Set(ies.map((x) => x.attrs.Name));
    let n = trans.length + 1, name;
    do name = `T${n++}_${fromName}_${toName}`; while (taken.has(name));
    const unit = indentUnit(m.text);
    const av = (k, v) => [`${unit}<Attribute Name="${k}" AttributeDataType="xs:string">`, `${unit}${unit}<Value>${escText(v)}</Value>`, `${unit}</Attribute>`];
    const lines = [`<InternalElement Name="${escAttr(name)}" ID="${uuid()}">`, ...av('From', fromName), ...av('To', toName), ...av('Condition', 'TRUE'),
      `${unit}<RoleRequirements RefBaseRoleClassPath="APCBridgeExtRoleClassLib/Transition" />`, `</InternalElement>`];
    return { edits: [insertChild(m.text, seq, 'InternalElement', lines)], summary: `Added transition ${name} (condition TRUE)`, newName: name };
  };
  ops.deleteSeqElement = function (m, seqId, id) {
    const seq = seqEl(m, seqId);
    const el = m.byId.get(id);
    const edits = [removeEl(m.text, el)];
    let n = 0;
    if (hasRole(el, 'Step')) {
      for (const t of kids(seq, 'InternalElement').filter((x) => hasRole(x, 'Transition'))) {
        const f = (attrValue(m.text, t, 'From') || '').trim(), to = (attrValue(m.text, t, 'To') || '').trim();
        if (f === el.attrs.Name || to === el.attrs.Name) { edits.push(removeEl(m.text, t)); n++; }
      }
    }
    return { edits, summary: `Deleted ${hasRole(el, 'Step') ? 'step' : 'transition'} ${el.attrs.Name}` + (n ? ` and ${n} transition(s)` : '') };
  };

  function findAt(doc, start, tag) {
    let hit = null;
    walk(doc, (el) => {
      if (hit) return false;
      if (el.start === start && (!tag || el.tag === tag)) { hit = el; return false; }
      if (el.start > start || (el.end !== undefined && el.end < start)) return false;
    });
    return hit;
  }

  function lineOf(text, off) {
    let n = 1;
    for (let i = text.indexOf('\n'); i >= 0 && i < off; i = text.indexOf('\n', i + 1)) n++;
    return n;
  }

  return { parse, read, ops, applyEdits, lineOf, decode, escText };
});
