// Reading and rewriting AutomationML containers (.amlx, OPC packages = ZIP files) without
// a dependency. Rewriting replaces the bytes of one part; every other part is copied as it is
// stored (same compressed bytes, name, date, attributes), so a save touches only that part.
// ZIP64 containers (over 4 GB or 65535 parts) are read-only here.
// SPDX-License-Identifier: MIT
'use strict';
const zlib = require('zlib');

const ROOT_REL = 'http://schemas.automationml.org/container/relationship/RootDocument';
const KINDS = {
  RootDocument: 'root document', Library: 'library', AnyContent: 'content', Collada: 'COLLADA',
  PLCopenXML: 'PLCopen XML', CAEX: 'CAEX document', PublicKey: 'public key', Signature: 'signature',
  Thumbnail: 'thumbnail',
};

let CRC_TABLE;
function crc32(buf) {
  if (!CRC_TABLE) {
    CRC_TABLE = new Int32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      CRC_TABLE[n] = c;
    }
  }
  let c = -1;
  for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ -1) >>> 0;
}

// The central directory: [{ name, method, crc, csize, size, offset, central (Buffer of the record) }]
function entries(zip) {
  let eocd = -1;
  for (let i = zip.length - 22; i >= Math.max(0, zip.length - 22 - 65535); i--) {
    if (zip.readUInt32LE(i) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error('not an AutomationML container (no ZIP directory found)');
  const count = zip.readUInt16LE(eocd + 10);
  let p = zip.readUInt32LE(eocd + 16);
  if (count === 0xffff || p === 0xffffffff) throw new Error('ZIP64 containers are not supported');
  const out = [];
  for (let k = 0; k < count; k++) {
    if (zip.readUInt32LE(p) !== 0x02014b50) throw new Error('damaged ZIP directory');
    const nlen = zip.readUInt16LE(p + 28), xlen = zip.readUInt16LE(p + 30), clen = zip.readUInt16LE(p + 32);
    const flags = zip.readUInt16LE(p + 8);
    const e = {
      name: zip.toString(flags & 0x800 ? 'utf8' : 'latin1', p + 46, p + 46 + nlen),
      flags,
      method: zip.readUInt16LE(p + 10),
      crc: zip.readUInt32LE(p + 16),
      csize: zip.readUInt32LE(p + 20),
      size: zip.readUInt32LE(p + 24),
      offset: zip.readUInt32LE(p + 42),
      central: zip.subarray(p, p + 46 + nlen + xlen + clen),
    };
    if (e.csize === 0xffffffff || e.size === 0xffffffff || e.offset === 0xffffffff) {
      throw new Error('ZIP64 containers are not supported');
    }
    out.push(e);
    p += 46 + nlen + xlen + clen;
  }
  return out;
}

function dataStart(zip, e) {
  if (zip.readUInt32LE(e.offset) !== 0x04034b50) throw new Error(`damaged ZIP entry ${e.name}`);
  return e.offset + 30 + zip.readUInt16LE(e.offset + 26) + zip.readUInt16LE(e.offset + 28);
}

function read(zip, name) {
  const e = entries(zip).find((x) => x.name === name);
  if (!e) throw new Error(`no part ${name} in the container`);
  const raw = zip.subarray(dataStart(zip, e), dataStart(zip, e) + e.csize);
  if (e.method === 0) return Buffer.from(raw);
  if (e.method === 8) return zlib.inflateRawSync(raw);
  throw new Error(`part ${name} uses an unsupported compression (${e.method})`);
}

function relTargets(xml, sourceDir) {
  const out = [];
  const re = /<Relationship\b([^>]*)>/g;
  let m;
  while ((m = re.exec(xml))) {
    const attr = (k) => { const a = new RegExp(`\\b${k}\\s*=\\s*["']([^"']*)["']`).exec(m[1]); return a ? a[1] : ''; };
    if (attr('TargetMode') === 'External') continue;
    let t = decodeURIComponent(attr('Target'));
    if (t.startsWith('/')) t = t.slice(1);
    else {
      const parts = (sourceDir ? sourceDir.split('/') : []).concat(t.split('/'));
      const st = [];
      for (const s of parts) { if (s === '..') st.pop(); else if (s && s !== '.') st.push(s); }
      t = st.join('/');
    }
    out.push({ type: attr('Type'), target: t });
  }
  return out;
}

// { root, parts: [{ name, size, csize, kind }] }
function describe(zip) {
  const es = entries(zip);
  const kinds = {};
  let root;
  for (const e of es) {
    if (!e.name.endsWith('.rels')) continue;
    const folder = e.name.split('/').slice(0, -2).join('/');
    for (const r of relTargets(read(zip, e.name).toString('utf8'), folder)) {
      const short = r.type.split('/').pop();
      if (!kinds[r.target]) kinds[r.target] = KINDS[short] || short;
      if (r.type === ROOT_REL && e.name === '_rels/.rels') root = r.target;
    }
  }
  if (!root) {
    const amls = es.filter((e) => /\.aml$/i.test(e.name));
    if (amls.length === 1) root = amls[0].name;
  }
  return {
    root,
    parts: es.filter((e) => !e.name.endsWith('/')).map((e) => ({ name: e.name, size: e.size, csize: e.csize, kind: e.name === root ? 'root document' : kinds[e.name] || '' })),
  };
}

function dosTime(date) {
  const d = date || new Date();
  return {
    time: (d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1),
    date: ((d.getFullYear() - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate(),
  };
}

// A new container with `name` replaced by `data` (or added, if it is not there).
// The other parts keep their stored bytes; the replaced part keeps its compression.
function replace(zip, name, data) {
  const es = entries(zip);
  const chunks = [];
  const central = [];
  let off = 0;
  let found = false;
  const now = dosTime();
  const write = (e, body, fields) => {
    const nameBuf = e.central.subarray(46, 46 + e.central.readUInt16LE(28));
    const lh = Buffer.alloc(30);
    lh.writeUInt32LE(0x04034b50, 0);
    lh.writeUInt16LE(e.central.readUInt16LE(6), 4); // version needed
    lh.writeUInt16LE(fields.flags & ~0x8, 6); // sizes are known: no data descriptor
    lh.writeUInt16LE(fields.method, 8);
    lh.writeUInt16LE(fields.time, 10);
    lh.writeUInt16LE(fields.date, 12);
    lh.writeUInt32LE(fields.crc, 14);
    lh.writeUInt32LE(body.length, 18);
    lh.writeUInt32LE(fields.size, 22);
    lh.writeUInt16LE(nameBuf.length, 26);
    lh.writeUInt16LE(0, 28);
    const c = Buffer.from(e.central);
    c.writeUInt16LE(fields.flags & ~0x8, 8);
    c.writeUInt16LE(fields.method, 10);
    c.writeUInt16LE(fields.time, 12);
    c.writeUInt16LE(fields.date, 14);
    c.writeUInt32LE(fields.crc, 16);
    c.writeUInt32LE(body.length, 20);
    c.writeUInt32LE(fields.size, 24);
    c.writeUInt32LE(off, 42);
    chunks.push(lh, nameBuf, body);
    central.push(c);
    off += lh.length + nameBuf.length + body.length;
  };
  for (const e of es) {
    const keep = { flags: e.flags, method: e.method, time: e.central.readUInt16LE(12), date: e.central.readUInt16LE(14), crc: e.crc, size: e.size };
    if (e.name !== name) {
      const s = dataStart(zip, e);
      write(e, zip.subarray(s, s + e.csize), keep);
      continue;
    }
    found = true;
    const method = e.method === 0 ? 0 : 8;
    const body = method === 8 ? zlib.deflateRawSync(data) : Buffer.from(data);
    write(e, body, { ...keep, method, crc: crc32(data), size: data.length, time: now.time, date: now.date });
  }
  if (!found) {
    const nameBuf = Buffer.from(name, 'utf8');
    const c = Buffer.alloc(46 + nameBuf.length);
    c.writeUInt32LE(0x02014b50, 0);
    c.writeUInt16LE(20, 4);
    c.writeUInt16LE(20, 6);
    nameBuf.copy(c, 46);
    c.writeUInt16LE(nameBuf.length, 28);
    write({ central: c }, zlib.deflateRawSync(data), { flags: 0x800, method: 8, crc: crc32(data), size: data.length, time: now.time, date: now.date });
  }
  const cd = Buffer.concat(central);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(central.length, 8);
  end.writeUInt16LE(central.length, 10);
  end.writeUInt32LE(cd.length, 12);
  end.writeUInt32LE(off, 16);
  return Buffer.concat([...chunks, cd, end]);
}

module.exports = { entries, read, describe, replace, crc32, ROOT_REL };
