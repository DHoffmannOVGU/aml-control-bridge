'use strict';
// Completion for AMLT, kept free of the VS Code API so it can be tested in plain node.
//
// What a modeller types most is a class name: after "from <Library> import", after
// "supports", and at the start of a statement, where a type keyword such as Conveyor or
// SignalInterface creates an element or an interface. The names come from the installed
// libraries (amlbridge libs --json) and from the libraries written in the file itself.
// Picking a class that is not imported yet also adds its import line at the top.
// SPDX-License-Identifier: MIT

const PLURAL = { unitclass: 'units', roleclass: 'roles', interfaceclass: 'interfaces' };
const LIB_KW = /^(unitclasslib|roleclasslib|interfaceclasslib|attributetypelib)$/;

// Strips comments and strings so that braces and words inside them do not count.
function blank(text) {
  return text
    .replace(/"""[\s\S]*?(?:"""|$)/g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/"(?:[^"\\\n]|\\.)*"?/g, (m) => ' '.repeat(m.length))
    .replace(/\/\*[\s\S]*?(?:\*\/|$)/g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/\/\/[^\n]*/g, (m) => ' '.repeat(m.length));
}

// The first words of the headers of the open blocks at the end of `before`, outermost first.
function openBlocks(before) {
  const s = blank(before);
  const stack = [];
  let lineStart = 0;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === '\n') lineStart = i + 1;
    else if (ch === '{') {
      const head = s.slice(lineStart, i).trim().split(/\s+/);
      stack.push({ kw: head[0] || '', name: head[1] || '' });
    } else if (ch === '}') stack.pop();
  }
  return stack;
}

// Names the file imports: name -> library (as written in the import line).
function imported(text) {
  const out = new Map();
  const re = /^[ \t]*from[ \t]+(\S+)[ \t]+import[ \t]+(?:(?:roles|units|interfaces)[ \t]+)?([^\n]*)$/gm;
  let m;
  while ((m = re.exec(blank(text)))) {
    for (const n of m[2].split(',').map((x) => x.trim()).filter(Boolean)) out.set(n, m[1]);
  }
  return out;
}

// Classes of the libraries written in this file: [{ name, lib, kind }] (kind: units, roles, interfaces).
function localClasses(text) {
  const s = blank(text);
  const out = [];
  let depth = 0, lib = null;
  const re = /[{}]|\b[A-Za-z_]\w*\b/g;
  let m, prev = null, prevPrev = null;
  while ((m = re.exec(s))) {
    const t = m[0];
    if (t === '{') depth++;
    else if (t === '}') { depth--; if (depth === 0) lib = null; }
    else if (depth === 0 && prev && LIB_KW.test(prev)) lib = t;
    else if (lib && prev && PLURAL[prev]) out.push({ name: t, lib, kind: PLURAL[prev] });
    prevPrev = prev;
    prev = t === '{' || t === '}' ? null : t;
  }
  void prevPrev;
  return out;
}

// What is being typed at the end of `line` (the text of the line before the cursor).
function context(line, before) {
  let m;
  if ((m = /^\s*from\s+([\w/]*)$/.exec(line))) return { kind: 'library', prefix: m[1] };
  if ((m = /^\s*from\s+(\S+)\s+import\s+(?:(roles|units|interfaces)\s+)?(?:[\w]+\s*,\s*)*(\w*)$/.exec(line))) {
    return { kind: 'import', lib: m[1], only: m[2] || null, prefix: m[3] };
  }
  if ((m = /^\s*supports\s+(\w*)$/.exec(line))) return { kind: 'supports', prefix: m[1] };
  // at the start of a line, or right after a '{' on the same line ("Cell1 { Conveyor B1 }")
  if ((m = /(?:^|\{)\s*(\w*)$/.exec(line))) {
    const blocks = openBlocks(before);
    if (!blocks.length) return { kind: 'top', prefix: m[1] };
    return { kind: 'statement', prefix: m[1], block: blocks[blocks.length - 1].kw, inClass: blocks.some((b) => PLURAL[b.kw]) };
  }
  return null;
}

// Where an import of `name` from `lib` goes: { line, text } to insert a new line before `line`,
// or { line, append } to add ", name" at the end of an existing import line of the same library.
function importEdit(text, lib, name, kindWord) {
  const lines = text.split('\n');
  let last = -1, header = -1;
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    const m = /^\s*from\s+(\S+)\s+import\s+(?:(roles|units|interfaces)\s+)?(.*)$/.exec(l);
    if (m) {
      last = i;
      if (m[1] === lib && (m[2] || null) === (kindWord || null) && !/\/\/|\/\*/.test(l)) {
        return { line: i, append: `, ${name}`, column: l.replace(/\s+$/, '').length };
      }
    } else if (/^\s*using\s/.test(l)) last = i;
    else if (/^\s*caex\s/.test(l) && header < 0) header = i;
  }
  const stmt = `from ${lib} import ${kindWord ? kindWord + ' ' : ''}${name}`;
  if (last >= 0) return { line: last + 1, text: stmt + '\n' };
  if (header >= 0) return { line: header + 1, text: '\n' + stmt + '\n' };
  return { line: 0, text: stmt + '\n\n' };
}

const STATEMENT_KW = {
  instances: ['link', 'require'],
  unitclasslib: ['unitclass'],
  unitclass: ['supports', 'require'],
  element: ['link', 'require'],
};

// The completion items for `ctx`: [{ label, detail, kind, sort, insert?, importFrom?, importKind? }]
// kind: 'library' | 'unit' | 'role' | 'interface' | 'keyword'.
function items(ctx, catalogue, text) {
  if (!ctx) return [];
  const have = imported(text);
  const local = localClasses(text);
  const kindOf = { units: 'unit', roles: 'role', interfaces: 'interface' };
  const out = [];
  const classes = [];
  for (const l of catalogue || []) {
    for (const c of l.classes || []) classes.push({ name: c.name, lib: l.name, kind: c.kind, origin: l.origin });
  }
  for (const c of local) classes.push({ name: c.name, lib: c.lib, kind: c.kind, origin: 'this file', local: true });

  if (ctx.kind === 'library') {
    const libs = new Map();
    for (const l of catalogue || []) libs.set(l.name, l.origin);
    for (const c of local) libs.set(c.lib, 'this file');
    for (const [name, origin] of libs) out.push({ label: name, detail: origin, kind: 'library', sort: '0' });
    return out;
  }
  if (ctx.kind === 'import') {
    const lib = ctx.lib.split('/')[0];
    const seen = new Set();
    for (const c of classes) {
      if (c.lib !== lib || seen.has(c.name) || have.has(c.name)) continue;
      if (ctx.only && c.kind !== ctx.only) continue;
      seen.add(c.name);
      out.push({ label: c.name, detail: `${kindOf[c.kind] || c.kind} class`, kind: kindOf[c.kind] || 'unit', sort: '0' });
    }
    return out;
  }
  const want = ctx.kind === 'supports' ? ['roles']
    : ctx.kind === 'statement' && ctx.inClass ? ['interfaces', 'units', 'roles']
    : ctx.kind === 'statement' ? ['units', 'roles', 'interfaces'] : [];
  if (!want.length) return out;
  const rank = (k) => String(want.indexOf(k));
  // imported names first, then everything else (picking it adds the import)
  const seen = new Set();
  for (const [name, lib] of have) {
    const c = classes.find((x) => x.name === name && x.lib === lib.split('/')[0]) || classes.find((x) => x.name === name);
    const k = c ? c.kind : 'units';
    if (!want.includes(k)) continue;
    seen.add(name);
    out.push({ label: name, detail: `${kindOf[k]} class · ${lib}`, kind: kindOf[k], sort: '0' + rank(k) });
  }
  for (const c of classes) {
    if (seen.has(c.name) || !want.includes(c.kind)) continue;
    seen.add(c.name);
    out.push({
      label: c.name, detail: `${kindOf[c.kind]} class · ${c.lib} (adds the import)`, kind: kindOf[c.kind], sort: '1' + rank(c.kind),
      importFrom: c.lib, importKind: c.local ? c.kind : null,
    });
  }
  for (const kw of STATEMENT_KW[ctx.block] || []) out.push({ label: kw, kind: 'keyword', sort: '2' });
  return out;
}

// A quick fix in an error message: "... import it at the top: from Lib import [kind] Name".
function importFix(message) {
  const m = /import it at the top: from (\S+) import (?:(roles|units|interfaces) )?(\w+)\s*$/.exec(message || '');
  return m ? { lib: m[1], kind: m[2] || null, name: m[3] } : null;
}

// "... Did you mean 'Sensor' or 'Sender'?" -> ['Sensor', 'Sender']
function didYouMean(message) {
  const m = /Did you mean (.+)\?\s*$/.exec(message || '');
  return m ? [...m[1].matchAll(/'([^']+)'/g)].map((x) => x[1]) : [];
}

// Where imported class names are used: [{ line, char, length, kind }] with kind unit, role or
// interface. `kinds` maps a class name to its kind (from the libraries); the import line's own
// kind word ("import units X") wins. Names after a '.' (link ends) are element names, not types.
function typeUses(text, kinds) {
  const s = blank(text);
  const names = new Map();
  const re = /^[ \t]*from[ \t]+\S+[ \t]+import[ \t]+(?:(roles|units|interfaces)[ \t]+)?([^\n]*)$/gm;
  let m;
  while ((m = re.exec(s))) {
    for (const n of m[2].split(',').map((x) => x.trim()).filter(Boolean)) {
      const k = m[1] ? { roles: 'role', units: 'unit', interfaces: 'interface' }[m[1]] : (kinds && kinds.get(n)) || 'unit';
      names.set(n, k);
    }
  }
  if (!names.size) return [];
  const out = [];
  const lines = s.split('\n');
  const word = /[A-Za-z_]\w*/g;
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    word.lastIndex = 0;
    while ((m = word.exec(l))) {
      const k = names.get(m[0]);
      if (!k) continue;
      const prev = l[m.index - 1], next = l[m.index + m[0].length];
      if (prev === '.' || next === '.' || next === '/' || prev === '/') continue;
      out.push({ line: i, char: m.index, length: m[0].length, kind: k });
    }
  }
  return out;
}

const NEW_MODEL = `// Roles and interfaces come from the libraries; this file defines system unit classes and
// instances of them. Ctrl+Space at the start of a line lists the classes you can use.
caex 3.0 file "\${1:model}.aml"

from AutomationMLBaseRoleClassLib import Resource
from AutomationMLInterfaceClassLib import SignalInterface
from \${2:MyClasses} import units \${3:Machine}

unitclasslib \${2:MyClasses} {
  unitclass \${3:Machine} {
    supports Resource
    SignalInterface Start
    Power: double = 1.5 unit "kW"
  }
}

instances \${4:Plant} {
  \${3:Machine} \${5:Machine1}
  $0
}
`;

module.exports = { typeUses, blank, openBlocks, imported, localClasses, context, importEdit, items, importFix, didYouMean, NEW_MODEL };
