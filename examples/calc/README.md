# Calculations in AMLT

One feature per file. `libs/ConveyorLib.amlt` is a small device library they import.

| File | Shows |
|---|---|
| 01-formula.amlt | a value from a formula, stored as the attribute's value plus a nested `Formula` attribute |
| 02-units.amlt | units checked and converted, a number with a unit in a formula |
| 03-children.amlt | `sum(children.RatedPower)` |
| 04-requirement.amlt | `require`, stored as a CAEX Constraint; the check reports it |
| 05-class-instances.amlt | a formula in a class, worked out per instance |
| 06-error-unit-mismatch.amlt | error: adding a length and a speed |
| 07-error-unknown-name.amlt | error: a typo in a name |
| 08-error-circular.amlt | error: formulas that depend on each other |
| 09-stale-value.aml | XML from another tool with a value out of date: warned, kept as it is |

```
amlbridge calc 05-class-instances.amlt
amlbridge check 04-requirement.amlt
amlbridge xml 01-formula.amlt -o 01-formula.aml
```

See [docs/amlt.md](../../docs/amlt.md#calculations), section "Calculations".
