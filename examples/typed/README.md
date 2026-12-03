# Typed AML

One feature per file. `libs/DeviceLib.amlt` is a small device library they import; the
AutomationML standard libraries are built in.

| File | Shows |
|---|---|
| 01-typed-elements.amlt | role classes as keywords: `Sensor B1` instead of `element B1` with a role |
| 02-device-library.amlt | system unit classes from your own library (`libs/DeviceLib.amlt`) |
| 03-strict-checking.amlt | five mistakes on purpose: an untyped element, a wrong data type, an invalid value, an undeclared attribute, a link to a missing interface |
| 04-signals-and-links.amlt | typed interfaces and links between them |
| 05-product-process-resource.amlt | product, process and resource with PPR connectors |

```
amlbridge check 03-strict-checking.amlt
amlbridge xml 02-device-library.amlt -o 02-device-library.aml
amlbridge libs DeviceLib --lib libs
```

See [docs/amlt.md](../../docs/amlt.md#typed-aml), section "Typed AML".
