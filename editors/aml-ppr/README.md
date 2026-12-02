# AML PPR (prototype)

The product / process / resource (PPR) pack for AML Workbench.

* **Behaviour view** (`AML: Open Behaviour view`, or the play icon in the editor title): the
  flow a model describes, simulated. Products, processes and resources come from their role
  classes (OpenPPR library of AML Atelier, or the plain AutomationML base roles), the
  layout from the input / output links, the timing from `Duration`. Play, step, reset,
  change the start quantities, click an element to jump to it in the model. The view
  updates when the model is saved.
* **PPR check**: missing durations, products no process uses, steps with no input.

Needs the AML Workbench extension and the Python pack:
`pip install -e ".[dev]" -e packs/ppr` in the repository. See `packs/ppr/docs/behaviour-view.md`.
