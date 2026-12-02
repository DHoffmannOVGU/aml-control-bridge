# AML Canvas (prototype)

Visual editing for AutomationML (AR APC 1.4.0 + APC-Bridge-Ext) files. Open any `.aml` file with
**Open in AML Canvas** (editor title bar, explorer context menu, or *Open With…*). Three views:

- **Signal wiring**: input tags, component instances and output tags as a block diagram. Drag from a
  port to another port to add an `InternalLink`; select a wire and press Delete to remove it. Add a
  component instance from the project type library. Rename in the side panel.
- **Hardware**: controller, rack, modules and channels. Drag a tag onto another channel to rewire it,
  or pick a channel's tag in the side panel.
- **Sequence**: steps and transitions of a `SequenceType` as a chart. Edit conditions and actions,
  add steps, drag from a step's handle to another step to add a transition. Unknown names in a
  condition are flagged.

Every diagram edit is a small text edit on the open document, so undo/redo, save, dirty state,
git diffs and the normal text editor keep working, and the file stays the single source of truth.
Edits are checked first: one driver per input, matching data types, input vs output channels.

Runs in VS Code, VSCodium and Eclipse Theia (custom editor API). No runtime dependencies.

## Develop

```
node test/model.test.js            # exercises every edit operation on test/station.aml
node preview/build.js              # standalone browser preview in preview/aml-canvas-preview.html
```

Layout positions are kept per view in the editor's webview state, not in the AML file.

MIT licence.
