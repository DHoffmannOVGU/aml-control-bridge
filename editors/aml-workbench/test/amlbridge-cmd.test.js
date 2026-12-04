'use strict';
// How the extension finds amlbridge without PATH setup (amlbridge-cmd.js). Needs amlbridge
// installed in the python3 on PATH, like the other tests that drive the CLI.
const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');
const { createRunner, candidates } = require('../amlbridge-cmd');

const cfg = (own, def = 'amlbridge') => ({
  inspect: () => ({ defaultValue: def, globalValue: own }),
  get: () => own || def,
});

(async () => {
  // order of candidates
  assert.deepStrictEqual(candidates(cfg('/opt/x/amlbridge'), {}, 'linux'), [{ file: '/opt/x/amlbridge', pre: [] }]);
  assert.deepStrictEqual(candidates(cfg(), { AMLBRIDGE_PYTHON: '/app/python/bin/python3' }, 'linux').map((c) => c.file),
    ['/app/python/bin/python3', 'amlbridge', 'python3', 'python']);
  assert.deepStrictEqual(candidates(cfg(), {}, 'win32').map((c) => [c.file, ...c.pre].join(' ')),
    ['amlbridge', 'py -3 -m amlbridge', 'python3 -m amlbridge', 'python -m amlbridge']);

  const python = execFileSync('python3', ['-c', 'import sys; print(sys.executable)']).toString().trim();
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'amlbridge-cmd-'));
  const savedPath = process.env.PATH;
  try {
    // the bundled Python of the desktop app, with an empty PATH
    process.env.PATH = tmp;
    let r = createRunner(() => cfg(), { AMLBRIDGE_PYTHON: python });
    assert.deepStrictEqual(await r.command(), { file: python, pre: ['-m', 'amlbridge'] });
    let res = await r.run(['--version'], tmp);
    assert.strictEqual(res.code, 0);
    assert.match(res.stdout, /^amlbridge /);

    // no amlbridge on PATH, but a python with amlbridge in it (pip install, Scripts not on PATH)
    fs.symlinkSync(python, path.join(tmp, 'python3'));
    r = createRunner(() => cfg(), {});
    assert.deepStrictEqual(await r.command(), { file: 'python3', pre: ['-m', 'amlbridge'] });

    // nothing found: the error is ENOENT, which notFound() turns into the hint
    fs.rmSync(path.join(tmp, 'python3'));
    r = createRunner(() => cfg(), {});
    res = await r.run(['--version'], tmp);
    assert.strictEqual(res.err && res.err.code, 'ENOENT');

    // a python without amlbridge in it also counts as not found
    fs.writeFileSync(path.join(tmp, 'python3'), '#!/bin/sh\necho "python3: No module named amlbridge" >&2\nexit 1\n', { mode: 0o755 });
    r = createRunner(() => cfg(), { AMLBRIDGE_PYTHON: path.join(tmp, 'python3') });
    res = await r.run(['--version'], tmp);
    assert.strictEqual(res.err && res.err.code, 'ENOENT');
  } finally {
    process.env.PATH = savedPath;
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log('amlbridge-cmd tests passed');
})().catch((e) => { console.error(e); process.exit(1); });
