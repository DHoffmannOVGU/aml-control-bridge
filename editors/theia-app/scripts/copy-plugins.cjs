// Copies the AML Workbench extension from ../aml-workbench into plugins/aml-workbench,
// the unpacked layout Theia loads with --plugins=local-dir:plugins. Cross-platform (no unzip).
// To use a packaged build instead, pass a .vsix path: node scripts/copy-plugins.cjs my.vsix
'use strict';
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const root = path.join(__dirname, '..');
const dest = path.join(root, 'plugins', 'aml-workbench');
const skip = new Set(['test', 'node_modules', '.vscode', '.vscodeignore']);

fs.rmSync(dest, { recursive: true, force: true });
fs.mkdirSync(dest, { recursive: true });

const vsix = process.argv[2];
if (vsix) {
  const tmp = path.join(root, 'plugins', '.vsix-tmp');
  fs.rmSync(tmp, { recursive: true, force: true });
  fs.mkdirSync(tmp, { recursive: true });
  execFileSync('unzip', ['-q', path.resolve(vsix), 'extension/*', '-d', tmp], { stdio: 'inherit' });
  fs.cpSync(path.join(tmp, 'extension'), dest, { recursive: true });
  fs.rmSync(tmp, { recursive: true, force: true });
} else {
  const src = path.join(root, '..', 'aml-workbench');
  for (const name of fs.readdirSync(src)) {
    if (skip.has(name) || name.endsWith('.vsix')) continue;
    fs.cpSync(path.join(src, name), path.join(dest, name), { recursive: true });
  }
}
console.log(`AML Workbench extension copied to ${path.relative(root, dest)}`);
