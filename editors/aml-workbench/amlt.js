'use strict';
// AMLT (AutomationML text notation) support that does not need the editor API:
// a tolerant scanner for the outline, path keys, and ID -> line lookup.

const KINDS = {
  instances: 'Namespace', unitclasslib: 'Package', roleclasslib: 'Package', interfaceclasslib: 'Package',
  attributetypelib: 'Package', element: 'Object', unitclass: 'Class', roleclass: 'Class',
  interfaceclass: 'Interface', interface: 'Interface', interfaces: 'Array', link: 'Event',
};
const NOT_TYPES = new Set(['caex', 'file', 'using', 'from', 'import', 'part', 'of', 'ids', 'doc', 'version', 'role', 'supports',
  'writer', 'recommendations', 'automationml', 'default', 'unit', 'true', 'false', 'id', 'none', 'exact', 'as', 'roles', 'units']);
const CONTAINERS = new Set(['instances', 'unitclasslib', 'roleclasslib', 'interfaceclasslib', 'attributetypelib',
  'element', 'unitclass', 'roleclass', 'interfaceclass']);

// Tokens: words, "strings" (JSON escapes), """text blocks""", comments, punctuation.
function tokens(text) {
  const out = [];
  const re = /\/\/[^\n]*|\/\*[\s\S]*?\*\/|"""[\s\S]*?"""|"(?:[^"\\\n]|\\.)*"|[A-Za-z_]\w*|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|->|<[A-Za-z_][\w.:-]*>|\S/g;
  let m;
  while ((m = re.exec(text))) {
    const v = m[0];
    if (v.startsWith('//') || v.startsWith('/*')) continue;
    let kind = 'punct';
    if (v.startsWith('"""')) kind = 'tstr';
    else if (v[0] === '"') kind = 'str';
    else if (/^[A-Za-z_]/.test(v)) kind = 'ident';
    else if (/^-?\d/.test(v)) kind = 'num';
    out.push({ kind, v, start: m.index, end: m.index + v.length });
  }
  return out;
}

function unq(t) {
  if (!t) return '';
  if (t.kind === 'str') { try { return JSON.parse(t.v); } catch (e) { return t.v.slice(1, -1); } }
  return t.v;
}

// Outline: [{ kw, name, detail, start, nameStart, end, children, kind }]
function outline(text) {
  const toks = tokens(text);
  const root = { children: [] };
  const stack = [root];
  let pending = null; // node whose '{' may follow
  for (let i = 0; i < toks.length; i++) {
    const t = toks[i];
    const top = stack[stack.length - 1];
    if (t.kind === 'punct' && t.v === '{') {
      if (pending) { stack.push(pending); pending.open = true; } else stack.push({ children: [], anon: true, parent: top });
      pending = null;
      continue;
    }
    if (t.kind === 'punct' && t.v === '}') {
      const n = stack.pop();
      if (n && !n.anon) n.end = t.end;
      if (stack.length === 0) stack.push(root);
      continue;
    }
    const prev = toks[i - 1];
    // typed keywords: 'Motor M1 { ... }', 'Sensor B1', 'Tag [DataType] { ... }' (an imported class as keyword)
    if (t.kind === 'ident' && !KINDS[t.v] && !NOT_TYPES.has(t.v) && !top.table && toks[i + 1]
        && (!prev || prev.v === '{' || prev.v === '}' || /\n/.test(text.slice(prev.end, t.start)))) {
      const nt = toks[i + 1];
      const after = toks[i + 2];
      if (nt.v === '[') {
        const node = { kw: 'interfaces', kind: 'Array', name: `${t.v} table`, detail: '', start: t.start, nameStart: t.start, children: [], table: true };
        top.children.push(node);
        pending = node;
        continue;
      }
      if ((nt.kind === 'ident' || nt.kind === 'str') && (!after || ['{', '}', ':', '(', '='].includes(after.v)
          || (after.kind === 'ident' && (after.v === 'from' || after.v === 'id')) || /\n/.test(text.slice(nt.end, after.start)))) {
        if (after && after.v === '=') continue; // 'Name "x" = ...' is not a typed element
        const node = { kw: 'element', kind: 'Object', name: unq(nt), detail: t.v, start: t.start, nameStart: nt.start, nameEnd: nt.end, end: nt.end, children: [] };
        let k = i + 2;
        while (toks[k] && !(toks[k].kind === 'ident' && toks[k].v === 'from') && toks[k].v !== '{' && toks[k].v !== '}' && !/\n/.test(text.slice(toks[k - 1].end, toks[k].start)) && k - i < 14) k++;
        top.children.push(node);
        if (toks[k] && toks[k].v === 'from' && toks[k + 1] && toks[k + 1].kind === 'str') {
          node.detail = `${t.v} → ${unq(toks[k + 1])}`;
          node.file = unq(toks[k + 1]);
          node.end = toks[k + 1].end;
          i = k + 1;
          continue;
        }
        pending = after && after.v === '{' ? node : null;
        if (pending) pending = node;
        i = i + 1;
        continue;
      }
    }
    if (t.kind !== 'ident' || !KINDS[t.v]) continue;
    // a keyword only starts a statement after '{', '}', a value or at file start; good enough for the outline
    if (prev && prev.kind === 'punct' && ['.', '/', ':', '=', '(', '['].includes(prev.v)) continue;
    let node;
    if (t.v === 'link') {
      let j = i + 1;
      const parts = [];
      while (j < toks.length && !(toks[j].kind === 'str' && toks[j - 1].v !== '/' && toks[j - 1].v !== '.' && toks[j - 1].v !== '->' && j > i + 1 && toks[j + 1] && toks[j + 1].v !== '.' && toks[j + 1].v !== '/')) {
        parts.push(toks[j].kind === 'str' ? unq(toks[j]) : toks[j].v);
        j++;
        if (j - i > 40) break;
      }
      node = { kw: 'link', name: unq(toks[j]) || parts.join(''), detail: parts.join(' ').replace(/ ([./]) /g, '$1'), start: t.start, nameStart: t.start, end: (toks[j] || t).end, children: [] };
      i = j;
    } else if (t.v === 'interfaces') {
      let j = i + 1;
      let detail = '';
      if (toks[j] && toks[j].v === ':') { j++; while (toks[j] && toks[j].v !== '[' && toks[j].v !== '{') detail += unq(toks[j++]); }
      node = { kw: 'interfaces', name: `${detail || 'interfaces'} table`, detail: '', start: t.start, nameStart: t.start, children: [], table: true };
      pending = node;
    } else {
      const nt = toks[i + 1];
      if (!nt || (nt.kind !== 'ident' && nt.kind !== 'str')) continue;
      let detail = '';
      let j = i + 2;
      if (toks[j] && toks[j].v === ':') { j++; while (toks[j] && (toks[j].kind === 'ident' || toks[j].kind === 'str' || toks[j].v === '/')) detail += unq(toks[j++]); }
      node = { kw: t.v, name: unq(nt), detail, start: t.start, nameStart: nt.start, nameEnd: nt.end, end: nt.end, children: [] };
      // 'element X from "x.amlt"': the body lives in another file
      let k = j;
      while (toks[k] && !(toks[k].kind === 'ident' && toks[k].v === 'from') && toks[k].v !== '{' && toks[k].v !== '}' && k - j < 12) k++;
      if (toks[k] && toks[k].v === 'from' && toks[k + 1] && toks[k + 1].kind === 'str') {
        node.detail = `${detail ? detail + ' ' : ''}→ ${unq(toks[k + 1])}`;
        node.file = unq(toks[k + 1]);
        node.end = toks[k + 1].end;
        i = k + 1;
        node.kind = KINDS[node.kw];
        top.children.push(node);
        continue;
      }
      pending = node;
      i = i + 1;
    }
    node.kind = KINDS[node.kw];
    top.children.push(node);
    if (node.kw === 'link') pending = null;
  }
  // rows of interface tables become interface symbols
  const rows = (n) => {
    if (n.table && n.open) {
      const inner = toks.filter((t) => t.start > n.start && t.end < n.end);
      const body = inner.slice(inner.findIndex((t) => t.v === '{') + 1);
      const cols = (() => { const a = inner.findIndex((t) => t.v === '['); const b = inner.findIndex((t) => t.v === ']'); return inner.slice(a + 1, b).filter((t, k, arr) => (t.kind === 'ident' || t.kind === 'str') && (k === 0 || arr[k - 1].v === ',')).length; })();
      for (let k = 0; k < body.length; k += cols + 1) {
        const r = body[k];
        if (!r || r.v === ',' || r.v === ';') continue;
        n.children.push({ kw: 'interface', kind: 'Interface', name: unq(r), detail: '', start: r.start, nameStart: r.start, nameEnd: r.end, end: (body[k + cols] || r).end, children: [] });
      }
    }
    n.children.forEach(rows);
  };
  root.children.forEach(rows);
  return root.children;
}

// "A"/B/"C d".Port -> { segs: ['A','B','C d'], ifaces: ['Port'] }
function parseKey(s) {
  const toks = tokens(s);
  const segs = [];
  const ifaces = [];
  let target = segs;
  for (const t of toks) {
    if (t.v === '/') continue;
    if (t.v === '.') { target = ifaces; continue; }
    if (t.kind === 'ident' || t.kind === 'str' || t.kind === 'num') target.push(unq(t));
  }
  return { segs, ifaces };
}

// Finds the symbol for a path key (or the shortest unique tail of one).
function findByPath(tree, segs, ifaces = [], tailMatch = false) {
  const all = [];
  const walk = (ns, path) => ns.forEach((n) => {
    if (CONTAINERS.has(n.kw)) {
      const p = path.concat([n.name]);
      all.push({ n, p });
      walk(n.children, p);
    } else if (n.table) walk(n.children, path);
  });
  walk(tree, []);
  const hits = all.filter(({ p }) => (tailMatch ? p.length >= segs.length && segs.every((s, k) => p[p.length - segs.length + k] === s)
    : p.length === segs.length && segs.every((s, k) => p[k] === s)));
  if (hits.length !== 1) return null;
  let node = hits[0].n;
  for (const name of ifaces) {
    const flat = [];
    const collect = (ns) => ns.forEach((c) => { if (c.kw === 'interface') flat.push(c); else if (c.table) collect(c.children); });
    collect(node.children);
    const c = flat.find((x) => x.name === name);
    if (!c) break;
    node = c;
  }
  return node;
}

// ID -> { start, length } of the element that carries it: inline `id "..."` or the ids table.
function findById(text, id, tree) {
  const q = JSON.stringify(id);
  let at = -1;
  const re = new RegExp(`\\bid\\s+${q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`);
  const inl = re.exec(text);
  if (inl) {
    const lineStart = text.lastIndexOf('\n', inl.index) + 1;
    return { start: lineStart + (text.slice(lineStart).length - text.slice(lineStart).trimStart().length), length: inl.index - lineStart };
  }
  const idsAt = text.search(/^ids\s*\{/m);
  if (idsAt < 0) return null;
  at = text.indexOf(q, idsAt);
  if (at < 0) return null;
  const lineStart = text.lastIndexOf('\n', at) + 1;
  const keyText = text.slice(lineStart, at).replace(/=\s*$/, '').trim();
  const { segs, ifaces } = parseKey(keyText);
  const node = findByPath(tree || outline(text), segs, ifaces);
  if (!node) return { start: lineStart, length: at - lineStart };
  return { start: node.nameStart, length: Math.max(1, (node.nameEnd || node.nameStart + 1) - node.nameStart) };
}

// file:line:col: error: message  (amlbridge xml --check). In a multi-file project the file
// can be another file of the project than the one that was checked.
function parseSyntaxErrors(stderr) {
  const out = [];
  for (const line of stderr.split(/\r?\n/)) {
    const m = /^(.*?):(\d+):(\d+): error: (.*)$/.exec(line);
    if (m) out.push({ file: m[1], line: Number(m[2]) - 1, col: Number(m[3]) - 1, message: m[4] });
  }
  return out;
}

// ---- multi-file models
// The 'part of "..."' target of a part file, else null.
function partOf(text) {
  const t = tokens(text);
  return t.length >= 3 && t[0].v === 'part' && t[1].v === 'of' && t[2].kind === 'str' ? unq(t[2]) : null;
}

// File references: 'part of "x"' and 'X Name from "x.amlt"' (not the 'from Lib import' lines).
function fileRefs(text) {
  const t = tokens(text);
  const out = [];
  for (let i = 0; i + 1 < t.length; i++) {
    if (t[i + 1].kind !== 'str') continue;
    const prev = t[i - 1];
    if (t[i].v === 'of' && prev && prev.v === 'part' && i === 1) out.push({ kind: 'part', file: unq(t[i + 1]), start: t[i + 1].start, end: t[i + 1].end });
    else if (t[i].kind === 'ident' && t[i].v === 'from' && prev && (prev.kind !== 'punct' || prev.v === ')')) {
      const f = unq(t[i + 1]);
      if (/\.amlt$/i.test(f)) out.push({ kind: 'body', file: f, start: t[i + 1].start, end: t[i + 1].end });
    }
  }
  return out;
}

// A line like 'Device "Station controller" from "hardware/controller.amlt"'
function isPartHead(line) {
  return /^\s*(?!from\b)\S.*\sfrom\s+"(?:[^"\\]|\\.)*\.amlt"\s*$/.test(line);
}

// A line that opens the body of a container: 'Motor M1 {', 'instances Plant {' (not interfaces, links, attributes)
function isContainerHead(line) {
  const m = /^\s*([A-Za-z_]\w*)\s+("(?:[^"\\]|\\.)*"|[A-Za-z_]\w*)[^=]*\{\s*$/.exec(line);
  return !!m && !['interface', 'interfaces', 'link', 'role', 'supports', 'writer', 'recommendations', 'ids', 'doc', 'version'].includes(m[1]);
}

// The reference under the cursor in a link line, e.g. "IO tags".S1_Start
function refAt(lineText, ch) {
  const re = /(?:(?:"(?:[^"\\]|\\.)*"|[A-Za-z_]\w*)\s*\/\s*)*(?:"(?:[^"\\]|\\.)*"|[A-Za-z_]\w*)(?:\s*\.\s*(?:"(?:[^"\\]|\\.)*"|[A-Za-z_]\w*))*/g;
  let m;
  while ((m = re.exec(lineText))) {
    if (ch >= m.index && ch <= m.index + m[0].length) return { text: m[0], start: m.index, end: m.index + m[0].length };
  }
  return null;
}

// Element IDs (amlbridge ids ... --json): edits are whole-line replacements
// { start, end, text } with 0-based line numbers, end exclusive, in ascending order.
function applyLineEdits(text, edits) {
  const lines = text.match(/[^\n]*\n|[^\n]+$/g) || [];
  for (let i = edits.length - 1; i >= 0; i--) {
    const e = edits[i];
    lines.splice(e.start, e.end - e.start, e.text);
  }
  return lines.join('');
}

// Which ID quick fixes fit a diagnostic from "amlbridge xml --check".
function idFixesFor(message) {
  if (!/^ids: |^ID .* is used by /.test(message)) return [];
  const out = [];
  if (/It looks (renamed|moved)/.test(message)) out.push('keep');
  if (/no element at/.test(message) && !/It looks/.test(message)) out.push('drop');
  return out;
}

function typedRenameMessage(oldName, newName) {
  return `'${oldName}' renamed by typing to '${newName}'. The ids table is keyed by name, so two elements that swap names `
    + 'by typing would swap IDs. Use Rename (F2), or the quick fix to keep the IDs with the elements.';
}


// ---- calculations: what `amlbridge calc --json` says, as inlay hints and problems for one file
function samePath(a, b) {
  const norm = (p) => String(p || '').replace(/\\/g, '/').replace(/\/+$/, '');
  return norm(a) === norm(b);
}

function calcView(result, file, { maxLabel = 90 } = {}) {
  const hints = [];
  const problems = [];
  const atEol = new Map(); // instance head line -> results of the formulas its class gives it
  for (const it of (result && result.items) || []) {
    if (!samePath(it.file, file) || !it.start) continue;
    const range = { start: it.start, end: it.end || it.start };
    if (it.error) {
      problems.push({ range, message: it.error, severity: it.severity === 'warning' ? 'warning' : 'error', code: it.code || 'formula' });
    }
    if (it.kind === 'formula' && it.instance) {
      const key = `${it.eol.line}:${it.eol.character}`;
      if (!atEol.has(key)) atEol.set(key, { position: it.eol, parts: [] });
      atEol.get(key).parts.push(`${it.attribute} = ${it.error ? '⚠' : it.value}`);
      continue;
    }
    if (it.kind === 'formula') {
      if (it.error) continue;
      hints.push({ position: it.end, label: `= ${it.value}`, tooltip: it.why ? `no value: ${it.why}` : `${it.attribute} = ${it.text} = ${it.value}`, kind: 'value' });
    } else if (it.kind === 'require' || it.kind === 'constraint') {
      const label = it.error ? '✗ not met' : it.value === true ? '✓ holds' : '· not checked';
      hints.push({ position: it.end, label, tooltip: it.error || (it.value === true ? `${it.text}: holds` : `${it.text}: an input has no value`), kind: 'require' });
    }
  }
  for (const { position, parts } of atEol.values()) {
    let label = parts.join(' · ');
    if (label.length > maxLabel) label = label.slice(0, maxLabel - 1) + '…';
    hints.push({ position, label, tooltip: `From its class:\n${parts.join('\n')}`, kind: 'instance' });
  }
  hints.sort((a, b) => a.position.line - b.position.line || a.position.character - b.position.character);
  return { hints, problems };
}

module.exports = { calcView, partOf, fileRefs, isPartHead, isContainerHead, applyLineEdits, idFixesFor, typedRenameMessage, tokens, outline, parseKey, findByPath, findById, parseSyntaxErrors, refAt };
