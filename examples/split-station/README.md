# Sorting station in six files

The [sorting station](../sorting-station) written as one model in several AMLT files:

| File | Holds |
|---|---|
| `station.amlt` | Model file: header, project skeleton (subnet, devices, control application), the links between hardware and control, the ids table |
| `hardware/controller.amlt` | Fragment: body of `Device "Station controller"`: rack, CPU, IO modules, tag table |
| `control/application.amlt` | Fragment: body of `ControlApplication ControlApplication`: component instances and their links |
| `types/components.amlt` | Fragment: body of the project type library `SortingStationComponents` |
| `types/ext-roles.amlt`, `types/ext-interfaces.amlt` | Fragments: bodies of the APC-Bridge-Ext role and interface class libraries |

```
amlbridge xml control/application.amlt | cmp - ../sorting-station/station.aml   # identical, byte for byte
amlbridge roundtrip station.amlt                                                  # text -> XML -> text, 6 files
amlbridge check hardware/controller.amlt                                          # checks the whole project
```

The files were made with `amlbridge split` from the single-file version and then
written by `amlbridge text ../sorting-station/station.aml -o station.amlt`, which keeps
the split. See [Models in several files](../../docs/amlt.md#models-in-several-files-added-2026-12-02).
