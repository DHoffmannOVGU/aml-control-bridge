// Copies the examples an extension lists in its package.json ("amlWorkbench.examples", each
// with a `source` folder relative to the extension) to <dest>/examples/<id>, so they ship
// inside the packaged extension. Used by `vscode:prepublish` and by the Theia app's
// scripts/copy-plugins.cjs.
//   node tools/bundle-examples.cjs <extension folder> [destination folder]
// SPDX-License-Identifier: MIT
'use strict';
const fs = require('fs');
const path = require('path');

const SKIP = new Set(['__pycache__', '.pytest_cache', 'node_modules', 'out']);

function bundleExamples(extDir, destDir = extDir) {
  const pj = JSON.parse(fs.readFileSync(path.join(extDir, 'package.json'), 'utf8'));
  const list = (pj.amlWorkbench && pj.amlWorkbench.examples) || [];
  const root = path.join(destDir, 'examples');
  fs.rmSync(root, { recursive: true, force: true });
  const done = [];
  for (const e of list) {
    const src = path.resolve(extDir, e.source);
    if (!fs.existsSync(path.join(src, e.open))) throw new Error(`example ${e.id}: ${path.join(src, e.open)} not found`);
    fs.cpSync(src, path.join(root, e.id), {
      recursive: true,
      filter: (p) => !SKIP.has(path.basename(p)) && !p.endsWith('.pyc'),
    });
    done.push(e.id);
  }
  return done;
}

module.exports = { bundleExamples };

if (require.main === module) {
  const [ext, dest] = process.argv.slice(2);
  if (!ext) { console.error('usage: bundle-examples.cjs <extension folder> [destination folder]'); process.exit(2); }
  const ids = bundleExamples(path.resolve(ext), path.resolve(dest || ext));
  console.log(`examples bundled: ${ids.join(', ') || 'none'}`);
}
