'use strict';
// Finds and runs the amlbridge command line. A command is { file, pre }: it runs `file ...pre ...args`.
// Tried in order:
// 1. "amlbridge.path" when the user set it (then nothing else is tried);
// 2. the Python with amlbridge in it that the desktop app ships (AMLBRIDGE_PYTHON, set by the app);
// 3. `amlbridge` on PATH, then `python -m amlbridge` (`py -3` first on Windows), which also finds an
//    amlbridge installed with pip whose Scripts folder is not on PATH.
// The first that answers `--version` is kept until reset() or until a run finds it gone.
const cp = require('child_process');

const MODULE = ['-m', 'amlbridge'];

function candidates(cfg, env = process.env, platform = process.platform) {
  const set = (cfg.inspect && cfg.inspect('path')) || { globalValue: cfg.get('path') !== 'amlbridge' ? cfg.get('path') : undefined };
  const own = set.workspaceFolderValue ?? set.workspaceValue ?? set.globalValue;
  if (own) return [{ file: own, pre: [] }];
  const list = [];
  if (env.AMLBRIDGE_PYTHON) list.push({ file: env.AMLBRIDGE_PYTHON, pre: MODULE });
  list.push({ file: cfg.get('path') || 'amlbridge', pre: [] });
  if (platform === 'win32') list.push({ file: 'py', pre: ['-3', ...MODULE] });
  list.push({ file: 'python3', pre: MODULE }, { file: 'python', pre: MODULE });
  return list;
}

function probe(cand) {
  return new Promise((resolve) => {
    cp.execFile(cand.file, [...cand.pre, '--version'], { timeout: 20000, windowsHide: true }, (err, stdout) =>
      resolve(!err && /^amlbridge /.test(String(stdout).trim())));
  });
}

function createRunner(getCfg, env = process.env) {
  let found;

  function command() {
    if (!found) {
      found = (async () => {
        const list = candidates(getCfg(), env);
        for (const cand of list) if (await probe(cand)) return cand;
        return list[0]; // none answers: run the first, so the error says what is missing
      })();
    }
    return found;
  }

  async function run(args, cwd, input) {
    const cmd = await command();
    return new Promise((resolve) => {
      const opts = { cwd, maxBuffer: 32 * 1024 * 1024, windowsHide: true };
      const child = cp.execFile(cmd.file, [...cmd.pre, ...args], opts, (err, stdout, stderr) => {
        // a Python without amlbridge in it counts as amlbridge not found
        if (err && cmd.pre.length && /No module named amlbridge/.test(stderr)) err.code = 'ENOENT';
        if (err && err.code === 'ENOENT') found = undefined; // look again next time (it may be installed by then)
        resolve({ code: err && typeof err.code === 'number' ? err.code : err ? -1 : 0, stdout, stderr, err });
      });
      if (input !== undefined && child.stdin) {
        child.stdin.on('error', () => {}); // amlbridge missing: the callback reports it
        child.stdin.end(input, 'utf8');
      }
    });
  }

  return { run, command, reset: () => { found = undefined; } };
}

module.exports = { createRunner, candidates };
