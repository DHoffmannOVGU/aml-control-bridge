"""Build the standalone Behaviour view page: one HTML file with the view, the engine and
the flow nets of the example models inlined. The simulation runs live in the page.

    python packs/ppr/tools/build_preview.py -o behaviour-view.html [MODEL ...]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from amlbridge_ppr import net as netmod

REPO = Path(__file__).resolve().parents[3]
MEDIA = REPO / "editors" / "aml-ppr" / "media" / "flow"
DEFAULT = [
    REPO / "packs/ppr/examples/assembly-cell/assembly-cell.amlt",
    REPO / "packs/ppr/examples/syrup-batch/syrup-batch.amlt",
    REPO / "examples/typed/05-product-process-resource.amlt",
]
NOTES = {
    "assembly-cell.amlt": "Gear unit assembly with the OpenPPR library. The operator screws and packs, so both steps share one resource.",
    "syrup-batch.amlt": "Process engineering with the same rules. One vessel doses, mixes, heats and is cleaned after each filling. There are bottles for three of the four batches, so the run stalls on purpose.",
    "05-product-process-resource.amlt": "The plain AutomationML base roles with PPRConnector links only (examples/typed). No durations or quantities, so sources are unlimited and every step takes 1 s.",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="*", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    a = ap.parse_args()
    models = a.models or DEFAULT
    nets = []
    for m in models:
        n = netmod.build(m)
        n["note"] = NOTES.get(m.name, "")
        n["source"] = str(m.resolve().relative_to(REPO)) if m.resolve().is_relative_to(REPO) else m.name
        nets.append(n)
    read = lambda f: (MEDIA / f).read_text(encoding="utf-8")
    data = json.dumps(nets, ensure_ascii=False).replace("</", "<\\/")
    html = f"""<title>PPR Behaviour View</title>
<meta name="claude:viewport-fit-sides" content="cover">
<style>
/* VOICE work. IDEA an engineering tool pane. PICTURE the live flow net of the model.
   COLOUR neutral ground, green for running, blue/amber/violet for product/energy/information.
   TYPE system UI. LAYOUT header strip, then the view filling the screen; side panel stacks under 760px. */
:root{{color-scheme:light dark}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
html,body{{height:100%}}
body{{margin:0;background:light-dark(#f7f8f6,#121815);color:light-dark(#17201b,#e3eae5);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}}
:root[data-theme=light] body{{background:#f7f8f6;color:#17201b}}:root[data-theme=dark] body{{background:#121815;color:#e3eae5}}
.head{{padding:14px max(16px,env(safe-area-inset-right,0px)) 10px max(16px,env(safe-area-inset-left,0px));display:flex;flex-wrap:wrap;gap:8px 20px;align-items:end;justify-content:space-between}}
.head h1{{font-size:22px;margin:0;letter-spacing:-.01em}}
.head p{{margin:2px 0 0;max-width:70ch;opacity:.8}}
.pick{{display:flex;gap:6px;flex-wrap:wrap}}
.pick button{{font:inherit;padding:6px 12px;border-radius:6px;border:1px solid color-mix(in srgb,currentColor 25%,transparent);background:transparent;color:inherit;cursor:pointer;min-height:36px}}
.pick button[aria-pressed=true]{{background:#1f7a4d;border-color:#1f7a4d;color:#fff}}
.note{{padding:0 max(16px,env(safe-area-inset-right,0px)) 10px max(16px,env(safe-area-inset-left,0px));opacity:.85}}
.note code{{font-size:12px;overflow-wrap:anywhere}}
#view{{margin:0 max(16px,env(safe-area-inset-right,0px)) 16px max(16px,env(safe-area-inset-left,0px));border:1px solid color-mix(in srgb,currentColor 18%,transparent);border-radius:8px;overflow:hidden}}
{read("view.css")}
</style>
<div class="head"><div><h1>PPR Behaviour view</h1>
<p>The flow of a product / process / resource model, simulated live in this page from the model's flow net. Built from AMLT models typed with the OpenPPR library of AML Atelier.</p></div>
<div class="pick" id="pick"></div></div>
<p class="note" id="note"></p>
<div id="view"></div>
<script>
{{
const NETS = {data};
{read("engine.js")}
{read("view.js")}
const pick = document.getElementById('pick'), note = document.getElementById('note');
let view = null;
function show(i) {{
  const n = NETS[i];
  [...pick.children].forEach((b, k) => b.setAttribute('aria-pressed', String(k === i)));
  note.textContent = n.note + ' ';
  const c = document.createElement('code'); c.textContent = n.source; note.appendChild(c);
  if (view) view.update(n); else view = PPRFlowView.mount(document.getElementById('view'), {{ net: n, badge: 'Live: simulated in this page', autoplay: true }});
}}
NETS.forEach((n, i) => {{ const b = document.createElement('button'); b.textContent = n.model.replace(/\\.amlt?$/, ''); b.onclick = () => show(i); pick.appendChild(b); }});
show(0);
}}
</script>
"""
    a.output.write_text(html, encoding="utf-8")
    print(f"wrote {a.output} ({len(nets)} models)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
