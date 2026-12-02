# PPR flow and the Behaviour view

A middle step between modelling a plant and programming it: the product / process /
resource structure of a model is already enough to *run* it, before any graphics or
Structured Text exist. The Behaviour view shows that run.

## What is read from the model

Only role classes and interface classes count, never element names, so any model typed with
the OpenPPR library (or the AutomationML base roles) works.

| Model | Flow net |
|---|---|
| element whose role derives from base `Process` | process; `Duration` (s) is the time per run, default 1 s with a warning |
| element whose role derives from base `Product` | place holding units; `Quantity` is the stock at the start. OpenPPR `Energy` / `Information` get their own family |
| element whose role derives from base `Resource` | resource, capacity 1 |
| link to a process's `Inputs` (`ProcessInput`) | the other end is an input |
| link to a process's `Outputs` (`ProcessOutput`) | the other end is an output |
| link to a process's `Resources` (`ResourceUse`) | the process occupies that resource |
| link `A.Successor -> B.Predecessor` (`Order`) | B runs once per finished A |
| plain `PPRConnector` links | read by the arrow: product -> process input, process -> product output, process - resource use, process -> process order |

A product that no process makes and that has no `Quantity` is unlimited (water from the
mains, steam, a recipe).

## The flow net

`amlbridge flow net MODEL` writes it (format `amlbridge-ppr-flow`, version 0.1):
`places`, `processes` (with `inputs`, `outputs`, `resources`, `after`, `duration`),
`resources` and `diagnostics`. Every item carries its element `id` and path, its most
specific `role` and the chain of role class names (`["Drilling", "Separating",
"Manufacturing", "Process", ...]`), which is what views and generators key on. It is the
pack's published intermediate, as the build plan is the control pack's.

## Simulation rules

A timed Petri net after VDI 3682, deterministic:

1. A process starts when each input holds a unit, each predecessor has finished once more
   than it has started, each of its resources is free, and it is not already running.
2. Starting takes one unit from each input and occupies the resources. After `Duration` it
   puts one unit into each output, frees the resources and releases its successors.
3. Processes closer to the end product are tried first, then model order (pull: finishing
   work wins a shared resource over starting new work).
4. The run ends when nothing runs and nothing can start (**complete**, or **stalled** when
   units wait in some inputs for others that never come), or at the time limit.

The Python simulator (`amlbridge_ppr/sim.py`) and the view's engine
(`editors/aml-ppr/media/flow/engine.js`) implement the same rules. The editor test replays the
Python traces in `packs/ppr/tests/traces` with the JavaScript engine and requires identical
events.

## The view

* Layout from the links: columns by longest path from the sources, products as circles with
  their unit count, processes as boxes with a progress bar and what they wait for, resources
  in a lane underneath. Nothing is drawn by hand for a particular plant.
* Symbols come from the role chain (a drill for `Drilling`, a flask for process engineering,
  a person for `Worker`, ...). If the element or its role class has an `ExternalDataConnector`
  whose `refURI` points at an `.svg`, the flow net carries it as `symbol` and the view draws
  that graphic instead. This is the hook for building views from graphics attached to
  library classes; the OpenPPR library does not attach any yet.
* Timeline per resource: the run so far, and faintly the rest of the run, which the page
  computes in advance from the same model.
* Start quantities of the source products can be changed in the view to try "what if";
  the model file is not changed.

**Live or recorded:** both the editor view and the standalone page simulate live in the
browser from the flow net. In the editor, the net is re-read with `amlbridge flow net` each
time the model is saved. The standalone page has the nets of the three examples built in.
Nothing runs on a PLC or a plant simulator here.

## Where this is going (not built yet)

* **PPR to Structured Text.** The flow net already has what a sequence needs: each process is
  a step, its inputs, predecessors and resources are the transition condition, `Duration` is
  a timer, the outputs are the step's effect. Generating an SFC / ST skeleton per resource
  from it is the natural next pack command, reusing the control pack's PLCopen XML writer.
* **Views from library graphics.** Once library classes carry SVGs (or STEP / COLLADA via
  `ExternalDataConnector`), the `symbol` field lets the view draw them, and a 2D control view
  can be laid out from the same net instead of a hand-drawn plant.
* **Library additions worth discussing for OpenPPR** (not made; the library stays as AML
  Atelier exports it): a `Capacity` on resources, units per link (four screws per assembly),
  a yield or scrap share on outputs, and a release interval for raw material. Today these
  default to 1, 1, none and "all at the start".
