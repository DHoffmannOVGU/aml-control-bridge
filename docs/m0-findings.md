# M0 findings: where reality differs from spec draft v0.2

Checked 2026-12-02. "Verified" means checked against a primary source
(published file, source code or vendor page) in this session.

## AR APC

| Spec says | Finding | Source |
|---|---|---|
| AR APC V1.4.0 is the newest public version | Consistent: the AutomationML news page announces 1.4 as the new version; class libraries are versioned 1.4.0. automationml.org could not be fetched from the build environment, so the download archive was not opened directly. | Library listing in a published translation of AR APC 1.4 (asu-in-ua/atpv, `exportfmt/aml_caex/apc.md`); AutomationML news "new version of the AR APC is now available" |
| Files valid as 1.4.0 must load unchanged | **Current exports write AR APC 1.4.0 as CAEX 2.15, not CAEX 3.0** (seen in two independent TIA Portal V20 exports on GitHub, `Document DocumentIdentifier="AR APC" Version="1.4.0"`, `SchemaVersion="2.15"`). Libraries are referenced by path and not embedded. The reader therefore accepts CAEX 2.15 and 3.0 and treats the AR APC and AML base libraries as known external libraries. The extension library is written in CAEX 2.15 to match. | Public GitHub repos with TIA exports (structure studied only; files not copied into this repo, licence unknown) |
| AR APC 1.4.0 classes | 1.4.0 adds e.g. `ComplexTag` role and `CommunicationPortProxyInterface` compared with 1.2.1; `Tag` and `Channel` are unchanged (Tag: DataType, IoType, LogicalAddress, Comment; Channel: Type, IoType, Number, Length). Exporters link Tag to Channel with an InternalLink placed in the lowest common parent. | Same as above |
| Real AR APC sample files may be missing (risk) | Partly resolved. Vendor exports exist publicly but their licences are unclear, and the only openly licensed sample (EPLAN export in AML-UA-XSLT, MIT) is AR APC 1.0.0 / CAEX 2.15. The repo ships its own synthetic 1.4.0 example. **Asking community members for anonymised 1.4.0 exports is still needed.** | AutomationML/AML-UA-XSLT test data (vendored in automationml-python) |
| ARE Drive V1.2.0 | Not checked (not needed for the MVP). | – |
| Open question 3: does a 2.0 draft exist? | Nothing public found. | Web search |

## AutomationML Python SDK

| Spec says | Finding |
|---|---|
| Reader uses the automationml-python SDK | Works, but the SDK is **alpha and not on PyPI**; it is installed from GitHub, pinned to commit `6dffa0e` (2026-10-18). It upgrades CAEX 2.15 to 3.0 on load, converts `IEID:Name` link partners to interface IDs and generates missing interface IDs deterministically (UUIDv5), which keeps source IDs stable. All SDK calls are isolated in `reader/caex.py`. |

## Eclipse 4diac

| Spec says | Finding | Source |
|---|---|---|
| Generate .sys / .fbt for 4diac | 4diac IDE 3.x and FORTE 3.x use **package-qualified type names** (`iec61499::events::E_CYCLE`, `eclipse4diac::io::IX`), `CompilerInfo packageName`, a project `MANIFEST.MF` with library dependencies (standard libraries 3.0.0), and `Mapping From="App.FB" To="Device.Resource"` (mapping to a resource, not to an FB copy). The generator follows this. | 4diac-ide repo `data/typelibrary/*-3.0.0`, 4diac-examples `SystemTests` |
| "I/O binding is specific to each hardware target" | Confirmed. FORTE 3.3 has two I/O styles: the generic `IX`/`QX` blocks, whose `PARAMS` refers to a name registered by a hardware configuration block (e.g. `GPIOChip` for Linux `/dev/gpiochipN`, one block per line), and older module-specific process interfaces. There is **no simulated I/O module in FORTE**, so the CI target uses two small generated types `SIM_IX`/`SIM_QX` with the same interface as `IX`/`QX`. | 4diac-forte 3.3.0 `core/src/io`, `modules/gpiochip`; IDE `io-3.0.0/typelib/GPIOChip` |
| Deploy to FORTE headless | FORTE 3.3 boots from a `.fboot` file (`-f`) and accepts management commands on TCP 61499 (FBDK framing). The generator writes the `.fboot`; the test client uses `WRITE` and `READ` (`Destination="*"`). | 4diac-forte `stdfblib/system/src/CommandParser.cpp` |
| (implicit) FORTE runs the generated FB types | **FORTE 3.x only runs FB types compiled into it.** Normally the 4diac IDE exports them to C++. The Lua-based dynamic type loading in the FORTE sources is out of date (uses interface-spec fields removed in 3.x). Since the IDE is not available headless here, amlbridge has a small C++ exporter (`genforte`) for the generated basic FBs, modelled on the IDE-generated types in the FORTE sources. It is a test harness, not a replacement for the IDE export. | 4diac-forte 3.3.0 `core/src/lua`, `core/include/forte/interfacespec.h` |
| FORTE build | FORTE 3.3.0 needs CMake >= 3.30 and C++20; builds in about 2 minutes on 4 cores. | – |

## CODESYS 4 (Phase 2, format check only)

| Spec says | Finding | Source |
|---|---|---|
| Project is a folder of text files | Confirmed: "Projects are stored as directories in JSON, XML, and plain text, without a proprietary binary format"; IEC source as UTF-8 text, structured data as JSON, device descriptions as XML; each element in its own file. | CODESYS news "CODESYS 4 Version 1.0.0.0 is available"; CODESYS 4 help start page |
| UTF-8 without BOM, LF, tabs, deterministic key order | Only "consistent line breaks, a fixed order in JSON files, consistent indentation" is stated. **Exact line-ending, indentation and key-order rules are not on the public pages read**; they must be taken from the full help or from files written by CODESYS 4. | CODESYS 4 help start page |
| ST objects hold declaration and implementation in one file; XML fallback | **Not confirmed** for CODESYS 4. The XML export fallback is described for the CODESYS 3 File-Based Storage add-on, not for CODESYS 4. | CODESYS store page "File-Based Storage" |
| Library references and project information are JSON | Library references: `Libraries.json` plus `Libraries.lock.json` (resolved versions with SHA384). Project folder kinds: `.fbslib`, `.fbsdev`, `.fbsws`. | CODESYS 4 product page, help start page |
| Command line for headless builds | Confirmed: `c4-cli` (Windows x64, Linux x64/ARM64): compiled libraries, boot applications, dependencies, workspaces. | CODESYS news, product page |
| Format does not detect external edits; reload needed | **Differs**: the help says CODESYS 4 detects changed files via file-system monitoring after a merge or checkout. Whether an open project reloads automatically is not stated. | CODESYS 4 help start page |
| Device configuration: Modbus in 1.0 | Confirmed: Modbus TCP only (Modbus Configurator); runtimes CODESYS Control SL only. Missing in 1.0: online change, breakpoints, writing/forcing variables. | CODESYS news, product page |
| Release | CODESYS 4 1.0.0.0, released 23 or 24 September 2026 (the vendor page gives both). Free until end of 2028. | CODESYS news |
| File-Based Storage for CODESYS 3 needs Professional Developer Edition | Confirmed: part of the PDE bundle (PDE from EUR 550 per user); V3.5.22.0 or later; without licence projects open read-only. | CODESYS store page |
| Open question 5: format reference and terms | The store page says the format is "open and documented" but links no specification; no CODESYS 4 format specification or terms for it were found. **Still open; ask CODESYS early** (spec risk table). | – |

## Effort reality check (spec 12)

M1, M2 and the 4diac part of M3/M4 exist as a working first version (see
README "Status"). The largest remaining risks are (1) opening the generated
project in the 4diac IDE, which was not possible headless here, (2) real AR APC
1.4.0 sample files, and (3) the CODESYS 4 file layout for ST objects.
