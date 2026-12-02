// Lightweight CAEX scanner: element outline and ID lookup without a full XML parser.
// Kept free of the vscode API so it can be unit tested with plain node.
'use strict';

const OUTLINE_TAGS = {
  InstanceHierarchy: 'Namespace',
  InternalElement: 'Object',
  SystemUnitClassLib: 'Package',
  SystemUnitClass: 'Class',
  RoleClassLib: 'Package',
  RoleClass: 'Interface',
  InterfaceClassLib: 'Package',
  InterfaceClass: 'Interface',
  AttributeTypeLib: 'Package',
  AttributeType: 'TypeParameter',
  ExternalInterface: 'Event',
  Attribute: 'Field',
  InternalLink: 'Operator',
};

const TAG_RE = /<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|<\?[\s\S]*?\?>|<(\/?)([A-Za-z_][\w.-]*)((?:[^>"']|"[^"]*"|'[^']*')*?)(\/?)>/g;
const ATTR_RE = /([A-Za-z_][\w.:-]*)\s*=\s*("([^"]*)"|'([^']*)')/g;

function attrs(text) {
  const out = {};
  let m;
  ATTR_RE.lastIndex = 0;
  while ((m = ATTR_RE.exec(text))) out[m[1]] = m[3] !== undefined ? m[3] : m[4];
  return out;
}

// Returns a tree of { tag, kind, name, detail, start, end, nameStart, children } with offsets.
function outline(text) {
  const root = { children: [] };
  const stack = [{ node: root, tag: null }];
  let m;
  TAG_RE.lastIndex = 0;
  while ((m = TAG_RE.exec(text))) {
    if (!m[2]) continue; // comment, CDATA, processing instruction
    const [whole, closing, tag, rest, selfClosing] = m;
    if (closing) {
      // pop to the matching open tag (tolerates malformed input)
      for (let i = stack.length - 1; i > 0; i--) {
        if (stack[i].tag === tag) {
          for (let j = stack.length - 1; j >= i; j--) {
            if (stack[j].node.end === undefined) stack[j].node.end = m.index + whole.length;
          }
          stack.length = i;
          break;
        }
      }
      continue;
    }
    const kind = OUTLINE_TAGS[tag];
    let node = null;
    if (kind) {
      const a = attrs(rest);
      const nameIdx = rest.search(/\bName\s*=/);
      node = {
        tag, kind,
        name: a.Name || (tag === 'InternalLink' ? 'link' : tag),
        detail: detailFor(tag, a),
        id: a.ID,
        start: m.index,
        nameStart: nameIdx >= 0 ? m.index + 1 + tag.length + nameIdx : m.index,
        children: [],
      };
      parentNode(stack).children.push(node);
    }
    if (selfClosing) {
      if (node) node.end = m.index + whole.length;
    } else {
      stack.push({ node: node || { children: parentNode(stack).children, synthetic: true }, tag });
    }
  }
  return root.children;
}

function parentNode(stack) {
  return stack[stack.length - 1].node;
}

function detailFor(tag, a) {
  if (tag === 'Attribute') return a.AttributeDataType || '';
  if (tag === 'InternalLink') return `${a.RefPartnerSideA || '?'} → ${a.RefPartnerSideB || '?'}`;
  return a.RefBaseSystemUnitPath || a.RefBaseClassPath || '';
}

// Offset of the element that carries ID="<id>", pointing at its Name attribute when present.
function findById(text, id) {
  const esc = id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp(`<([A-Za-z_][\\w.-]*)((?:[^>"']|"[^"]*"|'[^']*')*?)\\bID\\s*=\\s*["']${esc}["']`);
  const m = re.exec(text);
  if (!m) return null;
  const nameIdx = m[2].search(/\bName\s*=/);
  const start = nameIdx >= 0 ? m.index + 1 + m[1].length + nameIdx : m.index;
  const nameMatch = /Name\s*=\s*"([^"]*)"/.exec(text.slice(start));
  const length = nameIdx >= 0 && nameMatch ? nameMatch[0].length : m[1].length + 1;
  return { start, length };
}

// Parses `amlbridge validate` output lines: "<severity>: <code>: <message> [<sourceId>]"
const DIAG_RE = /^(error|warning|info): ([\w.-]+): (.*?)(?: \[([^\]]+)\])?$/;
function parseDiagnostics(stdout) {
  const out = [];
  for (const line of stdout.split(/\r?\n/)) {
    const m = DIAG_RE.exec(line.trim());
    if (m) out.push({ severity: m[1], code: m[2], message: m[3], sourceId: m[4] || null });
  }
  return out;
}

module.exports = { outline, findById, parseDiagnostics, attrs };
