// Entry point for the desktop app: points Theia at the bundled AML Workbench extension and the
// AML Workbench extension at the bundled Python with amlbridge in it, then starts Theia.
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');

const packaged = process.resourcesPath && path.join(process.resourcesPath, 'app', 'plugins');
const pluginsDir = packaged && fs.existsSync(packaged) ? packaged : path.resolve(__dirname, '..', '..', '..', 'plugins');
process.env.THEIA_DEFAULT_PLUGINS = process.env.THEIA_DEFAULT_PLUGINS || `local-dir:${pluginsDir}`;

// The Python with amlbridge in it, in resources/python (see scripts/bundle-python.cjs).
// The backend and the extensions inherit the variable; a user-set "amlbridge.path" still wins.
const pythonDir = [process.resourcesPath && path.join(process.resourcesPath, 'python'), path.resolve(__dirname, '..', '..', '..', 'python')]
  .find((d) => d && fs.existsSync(d));
if (pythonDir && !process.env.AMLBRIDGE_PYTHON) {
  const exe = process.platform === 'win32' ? path.join(pythonDir, 'python.exe') : path.join(pythonDir, 'bin', 'python3');
  if (fs.existsSync(exe)) process.env.AMLBRIDGE_PYTHON = exe;
}

import(pathToFileURL(path.join(__dirname, '..', 'lib', 'backend', 'electron-main.js')).href);
