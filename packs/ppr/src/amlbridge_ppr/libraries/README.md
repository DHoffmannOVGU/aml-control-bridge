# OpenPPR library

`OpenPPR.amlt` is the open product / process / resource library of AML Atelier
(github.com/DHoffmannOVGU/AML-Atelier, `fixtures/libraries/OpenPPR_Libraries.aml`,
OriginVersion 1.2.0, 2026-11-25), converted with `amlbridge text`.

* Left out: the copies of `AutomationMLBaseRoleClassLib` and `AutomationMLInterfaceClassLib`
  in the original file. They come from the pre-installed standard libraries, and OpenPPR's
  classes derive from those.
* Dropped: `ChangeMode="state"` (the CAEX default) on every element.
* Unchanged: class names, attributes, units, interfaces, descriptions and IDs.

To update: convert the new Atelier export the same way and replace the file; the tests in
`packs/ppr/tests` show what the flow semantics rely on (Process with `Duration` and the
interfaces Inputs, Outputs, Resources, Predecessor, Successor; Product with `Quantity`).
