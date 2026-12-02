"""The committed example file is what build_example.py produces."""

import runpy
import shutil


def test_example_is_up_to_date(tmp_path, example_path):
    script = example_path.parent / "build_example.py"
    copy = tmp_path / "build_example.py"
    shutil.copy(script, copy)
    # build_example writes next to itself and reads the extension library via a relative path
    mod = runpy.run_path(str(script), run_name="not_main")
    import xml.etree.ElementTree as ET
    root = mod["build"]()
    ET.indent(root, space="\t")
    text = '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"
    assert text == example_path.read_text(encoding="utf-8")
