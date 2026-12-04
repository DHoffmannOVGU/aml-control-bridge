# Working with AML models: a guide for AI assistants

AutomationML (AML) models plants and products as CAEX XML (`.aml`). AML Workbench and
`amlbridge` add AMLT (`.amlt`), a text notation that converts to and from CAEX XML without
losing anything. Read and write AMLT; produce `.aml` only when someone needs the XML.

## The modeling rule

Users model **system unit classes and instances of them**. Role classes, interface
classes and attribute types are defined by the AutomationML association and other
library authors. They are outside the editing scope: look them up and use them, never
create or change them. `aml_write_model` refuses a change that would.

So, before writing an element, find the class it should have: `aml_find_classes`
("motor", "conveyor", "sensor", "signal"), then `aml_describe_class` for its attributes,
interfaces and how to import it. Prefer a system unit class from a project library
(`libs/` next to the model) or a pack; otherwise give the element a standard role class.

## AMLT in one screen

```
caex 3.0 file "cell.aml"                        // header: CAEX version and the XML file name

from AutomationMLExtendedRoleClassLib import WorkCell, ControlCabinet, BeltConveyor  // role classes
from DeviceLib import Motor, LightBarrier, DigitalInputModule   // system unit classes (libs/DeviceLib.amlt)
from AutomationMLInterfaceClassLib import SignalInterface       // an interface class
from CellLib import units Feeder                                // a class of this file

instances Plant {                               // an instance hierarchy
  WorkCell Sorting {                            // the imported class is the keyword: typed AML
    Motor M1 { RatedPower: double = 0.75 unit "kW" }   // a value for an attribute Motor declares
    LightBarrier B1 { Range: double = 800 unit "mm" }
    ControlCabinet Cabinet {
      DigitalInputModule A1
    }
    Feeder Infeed { Length = 1200 }             // instance of a class of this file: only what differs
    link B1.Detected -> Cabinet/A1.DI0 "part at infeed"   // Element.Interface, by path
  }
}

unitclasslib CellLib {                          // your own system unit classes
  unitclass Feeder {
    doc "Belt with a light barrier at its end"
    supports BeltConveyor                       // the role it can play
    Length: double unit "mm"                    // declared without a value: instances must set it
    Speed: double = 0.3 unit "m/s"
    TransitTime: double = Length / Speed unit "s"   // a formula; units are checked and converted
    require Speed <= 0.5 "m/s" "speed limit"   // a requirement, reported by the check
    SignalInterface Start                       // an interface of a library interface class
    LightBarrier EndSensor                      // parts are copied into every instance
  }
}
```

* Names with spaces or special characters are quoted: `element "IO tags"`, `"IO tags".S1`.
* `element Name { ... }` is an untyped element. Avoid it: the check warns, and the model
  says less. Use a class keyword.
* An instance of a class of the same model lists only what differs from its class
  (`Name = value`). On an instance of a library class, write the attribute with its
  declared type and unit (`RatedPower: double = 0.75 unit "kW"`); `aml_describe_class`
  lists them. Types: `string` (default), `int`, `double`, `boolean`, `dateTime`, ...
* An attribute may only be set if the element's class or role declares it; anything else
  is an `undeclared-attribute` error. Declare new attributes in your own unit class.
* Import a class of the same file with `from CellLib import units Feeder` (the kind word
  is needed because the library is not installed). Link ends must be unique: write more of
  the path (`Cabinet/A1.DI0`) when a name occurs twice.
* `ids { ... }` at the end of a file maps element paths to CAEX IDs. Do not edit it by hand:
  the tools keep IDs stable through renames (`aml_edit` with `rename`) and pin new ones when
  the XML is written.
* A model can be split into files: `WorkCell Sorting from "cell.amlt"` takes the body from
  `cell.amlt`, which starts with `part of "plant.amlt"` and has its own imports.

## How to work

1. `aml_list_models`, then `aml_outline` or `aml_read_model` to see what is there.
2. Look up classes (`aml_find_classes`, `aml_describe_class`) instead of guessing names.
3. Small changes: `aml_edit` with operations (add an instance, set a value, link, rename,
   delete). It changes the text minimally and keeps comments, layout and IDs.
   Larger changes or new models: `aml_write_model` with the whole text. Both return the
   diff and the check result; `dry_run: true` shows them without writing.
4. Fix what `aml_check` reports (it also runs after every write). Errors name the file and
   line. `aml_calc` shows formula results and whether requirements hold.
5. `aml_convert` writes the CAEX XML when it is needed.

The same tools are on the command line, with JSON in and out:

```
amlbridge tool aml_find_classes '{"query": "motor"}'
amlbridge tool aml_check '{"file": "plant.amlt"}'
amlbridge check plant.amlt --json
```

`amlbridge tool --list` lists them with their input schemas.
