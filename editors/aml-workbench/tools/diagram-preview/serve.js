#!/usr/bin/env node
// Serves the AML Diagram webview in a plain browser, next to the AMLT text it edits, with
// amlbridge as the backend: the same `amlbridge diagram` calls the editor extension makes.
// For trying the view without VS Code / Theia, and for screenshots.
//
//   node tools/diagram-preview/serve.js examples/typed/04-signals-and-links.amlt [--port 8090] [--write]
//
// Without --write the file on disk is not changed (edits live in memory).
// SPDX-License-Identifier: MIT
'use strict';
const http = require('http');
const fs = require('fs');
const path = require('path');
const cp = require('child_process');

const args = process.argv.slice(2);
const file = path.resolve(args.find((a) => !a.startsWith('--') && !/^\d+$/.test(a)) || '');
const port = Number(args[args.indexOf('--port') + 1]) || 8090;
const write = args.includes('--write');
const amlbridge = process.env.AMLBRIDGE || 'amlbridge';
if (!fs.existsSync(file)) {
  console.error('usage: serve.js FILE.amlt [--port N] [--write]');
  process.exit(2);
}
let text = fs.readFileSync(file, 'utf8');
const media = path.join(__dirname, '..', '..', 'media', 'diagram');

function run(extra) {
  const r = cp.spawnSync(amlbridge, ['diagram', file, '--stdin', ...extra], { input: text, cwd: path.dirname(file), encoding: 'utf8', maxBuffer: 64 << 20 });
  return { code: r.status, stdout: r.stdout, stderr: r.stderr };
}

function body(req) {
  return new Promise((resolve) => {
    let s = '';
    req.on('data', (c) => (s += c));
    req.on('end', () => resolve(s ? JSON.parse(s) : {}));
  });
}

const send = (res, code, type, data) => { res.writeHead(code, { 'content-type': type }); res.end(data); };

http.createServer(async (req, res) => {
  const url = req.url.split('?')[0];
  if (url === '/') return send(res, 200, 'text/html', fs.readFileSync(path.join(__dirname, 'index.html')));
  if (url === '/diagram.js' || url === '/diagram.css') {
    return send(res, 200, url.endsWith('.js') ? 'text/javascript' : 'text/css', fs.readFileSync(path.join(media, url.slice(1))));
  }
  if (url === '/api/model') {
    const r = run([]);
    if (r.code === 0) return send(res, 200, 'application/json', JSON.stringify({ model: JSON.parse(r.stdout), text, file: path.basename(file) }));
    return send(res, 200, 'application/json', JSON.stringify({ error: (r.stderr || '').trim(), text, file: path.basename(file) }));
  }
  if (url === '/api/edit' && req.method === 'POST') {
    const { op } = await body(req);
    const r = run(['--edit', JSON.stringify(op)]);
    if (r.code !== 0) return send(res, 200, 'application/json', JSON.stringify({ error: (r.stderr || '').trim().replace(/^error: /, '') }));
    const out = JSON.parse(r.stdout);
    const before = text;
    text = out.text;
    if (write) fs.writeFileSync(file, text);
    return send(res, 200, 'application/json', JSON.stringify({ notes: out.notes, before }));
  }
  if (url === '/api/text' && req.method === 'POST') {
    text = (await body(req)).text;
    if (write) fs.writeFileSync(file, text);
    return send(res, 200, 'application/json', '{}');
  }
  send(res, 404, 'text/plain', 'not found');
}).listen(port, () => console.log(`AML Diagram preview of ${path.basename(file)}: http://localhost:${port}/`));
