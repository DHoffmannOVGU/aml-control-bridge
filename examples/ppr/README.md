# Product, process, resource

`gearbox-assembly.amlt`: assembling a small gearbox. Parts (product), four assembly steps
(process) and the station equipment (resource), connected by PPR links. The roles and the
`PPRConnector` interface come from the AutomationML standard libraries; the file only defines
system unit classes (`AssemblyLib`) and instances of them. `CycleTime` adds up the step
durations and has to fit the line's takt.

```
amlbridge check gearbox-assembly.amlt   # clean
amlbridge calc gearbox-assembly.amlt    # CycleTime = 53 s, the takt requirement holds
```

Ships with the editor as the starter example "Gearbox assembly".
