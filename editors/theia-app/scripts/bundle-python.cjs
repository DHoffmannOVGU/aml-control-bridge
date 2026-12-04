// Puts a self-contained Python with amlbridge (core and control pack) into python/, which the
// desktop app ships as resources/python. The app points the AML Workbench extension at it
// (AMLBRIDGE_PYTHON, see applications/electron/scripts/aml-electron-main.cjs), so a fresh install
// needs no Python, no pip install and no PATH change.
// Python comes from python-build-standalone (relocatable CPython builds), pinned and checksummed.
// Usage: node scripts/bundle-python.cjs   (needs network access, and git for the control pack's SDK)
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { execFileSync } = require('child_process');

const RELEASE = '20261201';
const VERSION = '3.12.16';
const BUILDS = {
  'win32-x64': ['x86_64-pc-windows-msvc', '67d952ecde2c1e0b8d1ccc2912944e44399a7b6d67e5d23184d63c8ae6e8f4fa'],
  'darwin-arm64': ['aarch64-apple-darwin', '0e261d16dc690890b864c7e4895dd353b2b90d53177822ad3c16c5949e1417c2'],
  'darwin-x64': ['x86_64-apple-darwin', '5f511089f588c511ed3c26bbbc1de5047dcbead229d2a715160f4dd159c0180e'],
  'linux-x64': ['x86_64-unknown-linux-gnu', 'ed82eead6b80ced86c75b6c7ecaa204e2dc4cb5b780eea0475f68414595afe55'],
};

const root = path.join(__dirname, '..');
const repo = path.join(root, '..', '..');
const dest = path.join(root, 'python');

async function main() {
  const key = `${process.platform}-${process.arch}`;
  if (!BUILDS[key]) throw new Error(`no bundled Python for ${key}; add it to BUILDS`);
  const [triple, sha256] = BUILDS[key];
  const name = `cpython-${VERSION}+${RELEASE}-${triple}-install_only.tar.gz`;
  const url = `https://github.com/astral-sh/python-build-standalone/releases/download/${RELEASE}/${encodeURIComponent(name)}`;

  console.log(`downloading ${name}`);
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  const data = Buffer.from(await res.arrayBuffer());
  const got = crypto.createHash('sha256').update(data).digest('hex');
  if (got !== sha256) throw new Error(`${name}: checksum ${got}, expected ${sha256}`);

  // The archive holds a top-level python/ folder. Extract with relative paths only,
  // so tar never sees a drive letter (GNU tar on Windows reads "C:" as a remote host).
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'aml-python-'));
  fs.writeFileSync(path.join(tmp, 'python.tar.gz'), data);
  execFileSync('tar', ['-xzf', 'python.tar.gz'], { cwd: tmp, stdio: 'inherit' });
  fs.rmSync(dest, { recursive: true, force: true });
  fs.cpSync(path.join(tmp, 'python'), dest, { recursive: true, verbatimSymlinks: true });
  fs.rmSync(tmp, { recursive: true, force: true });

  const python = process.platform === 'win32' ? path.join(dest, 'python.exe') : path.join(dest, 'bin', 'python3');
  execFileSync(python, ['-m', 'pip', 'install', '--no-cache-dir', '--no-warn-script-location',
    '--disable-pip-version-check', repo, path.join(repo, 'packs', 'control')], { stdio: 'inherit' });

  // Smoke test: the CLI answers and the control pack is registered.
  const version = execFileSync(python, ['-m', 'amlbridge', '--version']).toString().trim();
  const packs = execFileSync(python, ['-m', 'amlbridge', 'packs']).toString();
  if (!/^control\b/m.test(packs)) throw new Error(`control pack missing from the bundled amlbridge:\n${packs}`);
  console.log(`${version} with packs:\n${packs}bundled in ${path.relative(root, dest)}`);
}

main().catch((e) => { console.error(e.message || e); process.exit(1); });
