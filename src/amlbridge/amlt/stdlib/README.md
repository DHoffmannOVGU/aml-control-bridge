# Pre-installed libraries

AutomationML standard libraries as AMLT files. They are always importable:
`from AutomationMLCSRoleClassLib import Sensor`.

`LIBRARIES.json` records where each file came from and under which licence; a test keeps it
in step with the `.amlt` files. `association-downloads.json` lists the AutomationML e.V. library
archives that `amlbridge library download` fetches on the user's machine (they are not shipped).
See [docs/libraries.md](../../../../docs/libraries.md).

The files marked "official" are converted without changes from the MIT-licensed NuGet package
Aml.Engine.Resources 4.2.1 of AutomationML e.V.; its notice is in `NOTICE`. The files marked
"unverified" were converted from copies found in public repositories (2026-12-02); confirm their
redistribution terms or replace them before a release.
