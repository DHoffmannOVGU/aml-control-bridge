'use strict';
// The AML Diagram's positions live in the AMLT text, in a `layout { ... }` block at the end of
// the entry file (after the ids table), keyed by path like the ids table:
//
//   layout {
//     "PackagingLine/Cell1/Inspection" = 420, 310
//     class "PackagingCellClasses/Conveyor" = 40, 60
//   }
//
// amlbridge skips the block: it is not part of the model and not written to CAEX XML.
// Plain functions, no VS Code API, so they can be tested in node.
// SPDX-License-Identifier: MIT

const HEADER = '// Diagram positions (AML Diagram), keyed by path. Not part of the CAEX XML.';
const LINE = /^\s*(class\s+)?"((?:[^"\\]|\\.)*)"\s*=\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/;

// The layout block of `text`: { start, end, entries } (offsets of the block including its
// header comment and the blank line before it), or null.
function find(text) {
  const re = /^layout[ \t]*\{[ \t]*$/gm;
  let m, last = null;
  while ((m = re.exec(text))) last = m;
  if (!last) return null;
  const close = text.indexOf('\n}', last.index);
  if (close < 0) return null;
  let end = close + 2;
  if (text[end] === '\n') end++;
  let start = last.index;
  const before = text.slice(0, start);
  // the comment line above the block: ours, or the one written for the text of an .aml file
  const prev = before.slice(before.lastIndexOf('\n', before.length - 2) + 1);
  const head = /^\/\/ Diagram positions \(AML Diagram\)[^\n]*\n$/.test(prev) ? start - prev.length : start;
  start = head;
  while (start > 0 && text[start - 1] === '\n' && text[start - 2] === '\n') start--;
  const entries = {};
  for (const l of text.slice(last.index, close).split('\n').slice(1)) {
    const e = LINE.exec(l);
    if (e) entries[(e[1] ? 'class:' : '') + e[2].replace(/\\(.)/g, '$1')] = { x: Math.round(+e[3]), y: Math.round(+e[4]) };
  }
  return { start, end, entries };
}

function read(text) {
  const b = find(text);
  return b ? b.entries : {};
}

function quote(s) {
  return '"' + s.replace(/(["\\])/g, '\\$1') + '"';
}

// `text` with its layout block replaced by `entries` ({ path or "class:"+path: {x, y} }), or
// removed when there are none. The block goes at the end of the file.
// `header`: the comment line above the block (default: HEADER).
function write(text, entries, header = HEADER) {
  const b = find(text);
  let rest = b ? text.slice(0, b.start) + text.slice(b.end) : text;
  const keys = Object.keys(entries || {}).sort((a, c) => (a.startsWith('class:') - c.startsWith('class:')) || (a < c ? -1 : a > c ? 1 : 0));
  if (!keys.length) return rest;
  if (!rest.endsWith('\n')) rest += '\n';
  const lines = keys.map((k) => {
    const p = entries[k];
    const cls = k.startsWith('class:');
    return `  ${cls ? 'class ' : ''}${quote(cls ? k.slice(6) : k)} = ${Math.round(p.x)}, ${Math.round(p.y)}`;
  });
  return `${rest}\n${header}\nlayout {\n${lines.join('\n')}\n}\n`;
}

// The text of an .aml file (aml-view-ext.js): amlbridge stores the block in the .aml file.
const VIEW_HEADER = '// Diagram positions (AML Diagram), keyed by path. Saved in the .aml file as DiagramPosition attributes.';

module.exports = { find, read, write, HEADER, VIEW_HEADER };
