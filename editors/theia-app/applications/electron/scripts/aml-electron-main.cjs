// Entry point for the desktop app: points Theia at the bundled AML Workbench extension, then starts Theia.
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');

const packaged = process.resourcesPath && path.join(process.resourcesPath, 'app', 'plugins');
const pluginsDir = packaged && fs.existsSync(packaged) ? packaged : path.resolve(__dirname, '..', '..', '..', 'plugins');
process.env.THEIA_DEFAULT_PLUGINS = process.env.THEIA_DEFAULT_PLUGINS || `local-dir:${pluginsDir}`;

import(pathToFileURL(path.join(__dirname, '..', 'lib', 'backend', 'electron-main.js')).href);
