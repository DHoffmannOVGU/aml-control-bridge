# AML Workbench app (Eclipse Theia)

A branded Theia application around the AML Workbench extension. One code base, two targets:

- `applications/browser`: a Node server plus web front end, for hosting (for example behind the AML website).
- `applications/electron`: a desktop app for Windows, macOS and Linux.

`theia-extensions/aml-product` holds the branding: welcome page with starter examples and AML toolchain actions, about dialog, logo. The name, logo and colours are placeholders; using the AutomationML name or logo needs permission from AutomationML e.V.

Licences: our code is MIT. Theia is EPL-2.0 (or GPL-2.0 with Classpath exception); ship its notices with any binary.

## Build and run the browser version

Needs Node 22, Python 3, a C++ toolchain, and on Linux `libx11-dev libxkbfile-dev libsecret-1-dev`.

```
npm install
npm run plugins          # copies ../aml-workbench into plugins/ (or: node scripts/copy-plugins.cjs some.vsix)
npm run build:browser
npm run start:browser    # http://localhost:3000
```

Install amlbridge (`pip install -e .` from the repository root) and set `amlbridge.path` in the settings if it is not on PATH.

## Host it

`Dockerfile` builds an image with the browser app and amlbridge. Run it from the repository root:

```
docker build -f editors/theia-app/Dockerfile -t aml-workbench .
docker run -p 3000:3000 -v $PWD/projects:/workspace aml-workbench
```

AML Canvas runs in a webview, which Theia serves from a subdomain (`<id>.webview.<host>` by default). The DNS name and TLS certificate must cover `*.webview.<your host>`, or set `THEIA_WEBVIEW_EXTERNAL_ENDPOINT` to another pattern. Locally, open `http://localhost:3000`, not `127.0.0.1`, or the canvas stays blank.

Put it behind a reverse proxy with TLS and a login. A Theia server gives every visitor a terminal and file access on that container, so for a public site run one container per user (for example with Theia Cloud) rather than one shared server.

## Build the desktop app

```
npm run rebuild -w aml-workbench-electron   # native modules for Electron
npm run build:electron
npm run start:electron                       # run from source
npm run package:electron                     # installers in applications/electron/dist
```

`.github/workflows/desktop.yml` (at the repository root) builds Windows, macOS and Linux installers on GitHub Actions: run it from the Actions tab, or push a `v*` tag. Builds are unsigned until a Windows code-signing certificate and an Apple developer account are added.
