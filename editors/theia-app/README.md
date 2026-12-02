# AML Workbench app (Eclipse Theia)

A branded Theia application around the AML Workbench extension. One code base, two targets:

- `applications/browser`: a Node server plus web front end, for hosting (for example behind the AML website).
- `applications/electron`: a desktop app for Windows, macOS and Linux.

`theia-extensions/aml-product` holds the branding: welcome page with AML toolchain actions, about dialog, logo. The name, logo and colours are placeholders; using the AutomationML name or logo needs permission from AutomationML e.V.

Licences: our code is MIT. Theia is EPL-2.0 (or GPL-2.0 with Classpath exception); ship its notices with any binary.

## Build and run the browser version

Needs Node 22, Python 3, a C++ toolchain, and on Linux `libx11-dev libxkbfile-dev libsecret-1-dev`.

```
cp /path/to/aml-workbench-0.0.2.vsix aml-workbench.vsix
npm install
npm run plugins          # unpacks the .vsix into plugins/
npm run build:browser
npm run start:browser    # http://localhost:3000
```

Install amlbridge (`pip install -e .` from the amlbridge bundle) and set `amlbridge.path` in the settings if it is not on PATH.

## Host it

`Dockerfile` builds an image with the browser app and amlbridge (copy the amlbridge source to `./amlbridge` first):

```
docker build -t aml-workbench .
docker run -p 3000:3000 -v $PWD/projects:/workspace aml-workbench
```

Put it behind a reverse proxy with TLS and a login. A Theia server gives every visitor a terminal and file access on that container, so for a public site run one container per user (for example with Theia Cloud) rather than one shared server.

## Build the desktop app

```
npm run rebuild -w aml-workbench-electron   # native modules for Electron
npm run build:electron
npm run start:electron                       # run from source
npm run package:electron                     # installers in applications/electron/dist
```

`.github/workflows/desktop.yml` builds Windows, macOS and Linux installers on GitHub Actions once this lives in a repository. Builds are unsigned until a Windows code-signing certificate and an Apple developer account are added.
