# amlbridge PPR pack

Product / process / resource (PPR) models and their flow. The second domain pack on the
amlbridge core, next to the control pack.

* **OpenPPR library** of AML Atelier, pre-installed as AMLT: 92 process roles (DIN 8580
  manufacturing, VDI 2860 handling, testing, logistics, packaging, process engineering,
  maintenance), 32 product roles including energy and information, 6 resource roles, and the
  VDI 3682 interfaces `ProcessInput`, `ProcessOutput`, `ResourceUse`.
  `from OpenPPRProcessRoleClassLib import Drilling` works in every model.
* **Flow net**: `amlbridge flow net MODEL` reads which products go into and come out of
  which process on which resource, purely from role and interface classes, into a small
  JSON intermediate.
* **Simulation**: `amlbridge flow run MODEL` plays the flow as a timed Petri net and reports
  the outcome, end products, resource utilisation and what a stalled step waits for.
* **Behaviour view**: the same simulation, animated, in the AML PPR editor extension and as a
  standalone page (`python packs/ppr/tools/build_preview.py -o behaviour-view.html`).

```bash
pip install -e ".[dev]" -e packs/ppr
amlbridge flow check packs/ppr/examples/assembly-cell/assembly-cell.amlt
amlbridge flow run   packs/ppr/examples/assembly-cell/assembly-cell.amlt
amlbridge flow net   packs/ppr/examples/syrup-batch/syrup-batch.amlt -o net.json
```

Examples: `examples/assembly-cell` (discrete assembly, a shared operator is the bottleneck),
`examples/syrup-batch` (batch process, energy, an order link, a deliberate stall), and the
core's `examples/typed/05-product-process-resource.amlt` (plain base roles, PPRConnector
only). How it works and where it is going: [docs/behaviour-view.md](docs/behaviour-view.md).
