// Builds a single self-contained AML Canvas preview page (no editor needed):
//   node tools/canvas-preview/build.js [file.aml] [out.html]
// Default input: test/canvas-station.aml; default output: out/aml-canvas-preview.html (plus an
// -artifact.html variant without the document skeleton).
'use strict';
const fs = require('fs'), path = require('path');
const root = path.join(__dirname, '..', '..');
const here = __dirname;
const aml = fs.readFileSync(process.argv[2] || path.join(root, 'test', 'canvas-station.aml'), 'utf8');
const out = process.argv[3] || path.join(root, 'out', 'aml-canvas-preview.html');
const r = (p) => fs.readFileSync(path.join(root, p), 'utf8');
let html = fs.readFileSync(path.join(here, 'template.html'), 'utf8');
fs.mkdirSync(path.dirname(out), { recursive: true });
const put = (key, val) => { html = html.split(key).join(val.replace(/<\/script/gi, '<\\/script')); };
put('/*VIEW_CSS*/', r('media/canvas/view.css'));
put('/*MODEL_JS*/', r('media/canvas/model.js'));
put('/*VIEW_JS*/', r('media/canvas/view.js'));
put('/*STATION_AML*/', '\n' + aml);
fs.writeFileSync(out, html);
// Artifact variant: content only (the host adds the document skeleton), no download button.
const art = html.replace(/<!--DL-->[\s\S]*?<!--\/DL-->/, '')
  .replace(/^<!doctype html>\s*<html[^>]*>\s*<head>\s*/i, '').replace(/<\/head>\s*<body>/i, '').replace(/<\/body>\s*<\/html>\s*$/i, '')
  .replace('<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n', '');
fs.writeFileSync(out.replace(/\.html$/, '-artifact.html'), art.replace(':root { color-scheme: dark;', 'html, body { height: 100%; }\n:root { color-scheme: dark;'));
console.log('wrote', out, (html.length / 1024).toFixed(0) + ' KB');
