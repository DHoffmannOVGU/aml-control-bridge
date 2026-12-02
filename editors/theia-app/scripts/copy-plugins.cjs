// Copies the bundled extensions into plugins/<name>, the unpacked layout Theia loads with
// --plugins=local-dir:plugins. Cross-platform (no unzip). Bundled: the AML Workbench core
// (../aml-workbench) and the domain packs that ship with the app (../aml-control, ../aml-ppr).
// To use packaged builds instead, pass .vsix paths: node scripts/copy-plugins.cjs a.vsix b.vsix
'use strict';
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const root = path.join(__dirname, '..');
const BUNDLED = ['aml-workbench', 'aml-control', 'aml-ppr'];
const skip = new Set(['test', 'node_modules', '.vscode', '.vscodeignore']);

function copyFolder(name) {
  const src = path.join(root, '..', name);
  const dest = path.join(root, 'plugins', name);
  fs.rmSync(dest, { recursive: true, force: true });
  fs.mkdirSync(dest, { recursive: true });
  for (const entry of fs.readdirSync(src)) {
    if (skip.has(entry) || entry.endsWith('.vsix')) continue;
    fs.cpSync(path.join(src, entry), path.join(dest, entry), { recursive: true });
  }
  return dest;
}

function copyVsix(vsix) {
  const name = path.basename(vsix, '.vsix').replace(/-\d+\.\d+\.\d+.*$/, '');
  const dest = path.join(root, 'plugins', name);
  const tmp = path.join(root, 'plugins', '.vsix-tmp');
  for (const d of [dest, tmp]) { fs.rmSync(d, { recursive: true, force: true }); fs.mkdirSync(d, { recursive: true }); }
  execFileSync('unzip', ['-q', path.resolve(vsix), 'extension/*', '-d', tmp], { stdio: 'inherit' });
  fs.cpSync(path.join(tmp, 'extension'), dest, { recursive: true });
  fs.rmSync(tmp, { recursive: true, force: true });
  return dest;
}

const vsixes = process.argv.slice(2);
for (const dest of vsixes.length ? vsixes.map(copyVsix) : BUNDLED.map(copyFolder)) {
  console.log(`extension copied to ${path.relative(root, dest)}`);
}
