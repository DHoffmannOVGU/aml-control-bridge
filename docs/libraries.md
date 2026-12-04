# AutomationML libraries in the box

Users model system unit classes and instances; role classes, interface classes and
attribute types come from the AutomationML association. So the association's libraries
have to be there without any setup, browsable, and importable by name
(`from AutomationMLCSRoleClassLib import Sensor`).

amlbridge knows libraries from four places, and the AML Workbench shows them in the
**AML Libraries** side bar in the same groups:

| Group | Where | Notes |
| --- | --- | --- |
| Standard libraries | `src/amlbridge/amlt/stdlib/*.amlt`, ship with amlbridge and the desktop app | Always importable. Where each came from: `stdlib/LIBRARIES.json` |
| Domain packs | the libraries of installed packs (control: APCBridgeExt; PPR: OpenPPR) | |
| Your library folder | `~/.amlbridge/libraries` (or `AMLBRIDGE_LIBRARIES`) | Added or downloaded on this machine. Replaces a bundled library of the same name |
| This project | a `libs` folder next to the model, or `--lib` | |

## What ships, and under which terms

`amlbridge library sources` lists every installed library with version, origin and licence.

**Official, MIT.** AutomationML e.V. publishes its base libraries under the MIT licence in the
NuGet package [Aml.Engine.Resources 4.2.1](https://www.nuget.org/packages/Aml.Engine.Resources/4.2.1)
(copyright AutomationML e.V., the resources used by the association's AML Engine and
AutomationML Editor). From it we ship, converted to AMLT without changes:

- `AutomationMLBaseAttributeTypeLib` 2.10.0 (CAEX 3.0): `Direction`, `Cardinality`, `refURI`, `MIMEType`, ...
- `AutomationMLLogicRoleClassLib`, `AutomationMLLogicInterfaceClassLib` 1.0.0 (Whitepaper Part 4)
- `AutomationMLPLCopenXMLInterfaceClassLib` 1.0.0
- `AutomationMLBPRRoleClassLib`, `AutomationMLBPRInterfaceClassLib` 1.0.0

The package also holds `AutomationMLBaseRoleClassLib` and `AutomationMLInterfaceClassLib`
in version 2.10.0 (CAEX 3.0, IEC 62714) and 2.0 (CAEX 2.15). We do not ship those yet,
because the copies below (2.2.1) are newer and the examples are written against them; see
"Open questions".

**Origin not verified.** `AutomationMLBaseRoleClassLib` and `AutomationMLInterfaceClassLib`
2.2.1 (Part 1 with Part 3 content), `AutomationMLCSRoleClassLib`, `AutomationMLExtendedRoleClassLib`,
`AutomationMLDMIRoleClassLib`, `AutomationMLCMIRoleClassLib` and `AutomationMLBMIRoleClassLib`
were converted on 2026-12-02 from copies in public repositories; which repository was not
recorded, and no licence for them was found. The editor marks them "origin unverified".

**Not shipped: application recommendations, best practice recommendations, whitepaper
libraries.** AutomationML e.V. offers them as zip files in its
[download archive](https://www.automationml.org/download-archive/), which states no licence for
them. Instead of redistributing them, amlbridge downloads them on the user's machine:

```
amlbridge library available            # the archives amlbridge knows (stdlib/association-downloads.json)
amlbridge library download ar-apc      # AR Automation Project Configuration 1.4.0
amlbridge library download all
amlbridge library add AR-APC-V1.4.0.zip  # a file you already have: .aml, .amlx or .zip
amlbridge library remove NAME
```

`download` and `add` look into archives (also nested zips and `.amlx` containers), take every
role class, interface class, system unit class and attribute type library they find, keep the
newest version when an archive repeats a library, and store each library as a CAEX file of its
own with the header of the document it came from. `sources.json` in the folder records the
source URL or file, the member inside the archive, its SHA-256 and the date.

In the editor: the cloud button in the AML Libraries view ("Download AutomationML e.V.
libraries...") and the plus button ("Add library file...").

The download URLs were read from the download archive on 2026-12-04. The archive's contents
were not inspected, because automationml.org cannot be reached from the machine this was
built on; the parsing is tested with archives of the same shape.

## Browsing and picking

The AML Libraries view lists each library with its version (hover: description, source,
licence) and its class tree; attribute types are listed with their data type. Clicking a class
opens its library read-only as AMLT text at that class. The arrow on a class imports it into the
AMLT model in front (the import line is added or extended); "Copy import line" and "Copy class
path" are in the context menu. Completion in AMLT (Ctrl+Space) and the AML Diagram palette use
the same libraries.

`amlbridge libs --json [--for MODEL]` is what the editor reads: per library `name`, `origin`,
`version`, `description`, `file`, `source`, `licence`, `status`, `classes` (with `parent`,
`base`, `kind`) and `attributeTypes`.

## Open questions

- Redistribution of the unverified copies: ask AutomationML e.V. for permission, or replace
  them with the official MIT base libraries (2.10.0) and move CS, Extended, DMI, CMI and BMI
  to download on first use.
- Attribute types are browsable but not yet usable as types in AMLT
  (`Direction: Direction` for `RefAttributeType`).
- The logic role class library refers to `AutomationMLInterfaceClassLib/.../AMLLogicXMLInterface`,
  which no shipped interface library defines (also so in the official file).
