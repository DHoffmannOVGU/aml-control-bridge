# Diagram example

`packaging-cell.amlt` was built with the operations of the AML Diagram view (the same
`amlbridge diagram --edit` calls the editor makes), following the modeling storyline:

* role classes, interface classes and attribute types come from the AutomationML
  standard libraries and are only picked (`BeltConveyor`, `Actuator`, `Sensor`, `IODevice`,
  `SignalInterface`, ...);
* the file defines system unit classes (`Conveyor`, `Gripper`, `VacuumGripper`, `Camera`,
  `IOModule`), each supporting a role, and instances of them in a `WorkCell`;
* links connect the interfaces of the instances.

It passes the strict check: `amlbridge check examples/diagram/packaging-cell.amlt`.

To try the view without an editor:

```
node editors/aml-workbench/tools/diagram-preview/serve.js examples/diagram/packaging-cell.amlt
```

and open http://localhost:8090/. Edits stay in memory unless `--write` is given.
