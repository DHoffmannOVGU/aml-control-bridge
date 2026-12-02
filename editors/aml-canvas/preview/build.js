// Builds a single self-contained preview page: node preview/build.js [file.aml] [out.html]
'use strict';
const fs = require('fs'), path = require('path');
const root = path.join(__dirname, '..');
const aml = fs.readFileSync(process.argv[2] || path.join(root, 'test', 'station.aml'), 'utf8');
const out = process.argv[3] || path.join(root, 'preview', 'aml-canvas-preview.html');
const r = (p) => fs.readFileSync(path.join(root, p), 'utf8');
let html = r('preview/template.html');
const put = (key, val) => { html = html.split(key).join(val.replace(/<\/script/gi, '<\\/script')); };
put('/*VIEW_CSS*/', r('media/view.css'));
put('/*MODEL_JS*/', r('media/model.js'));
put('/*VIEW_JS*/', r('media/view.js'));
put('/*STATION_AML*/', '\n' + aml);
fs.writeFileSync(out, html);
// Artifact variant: content only (the host adds the document skeleton), no download button.
const art = html.replace(/<!--DL-->[\s\S]*?<!--\/DL-->/, '')
  .replace(/^<!doctype html>\s*<html[^>]*>\s*<head>\s*/i, '').replace(/<\/head>\s*<body>/i, '').replace(/<\/body>\s*<\/html>\s*$/i, '')
  .replace('<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n', '');
fs.writeFileSync(out.replace(/\.html$/, '-artifact.html'), art.replace(':root { color-scheme: dark;', 'html, body { height: 100%; }\n:root { color-scheme: dark;'));
console.log('wrote', out, (html.length / 1024).toFixed(0) + ' KB');
