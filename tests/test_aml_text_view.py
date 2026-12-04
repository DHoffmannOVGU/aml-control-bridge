"""Editing an .aml file through its AMLT text (the editor's text view): what the user did not
change keeps its bytes, and the CLI path the editor uses (text --verify, xml --stdin -o)."""

import subprocess
import sys
from pathlib import Path

import pytest

from amlbridge.amlt import differences, parse_xml, to_text, to_xml
from amlbridge.container import in_layout_of

ROOT = Path(__file__).resolve().parents[1]
FOREIGN = ROOT / "tests" / "data" / "foreign-layout.aml"  # BOM, CRLF, 2 spaces, char refs, <Value></Value>
SAMPLES = [
    FOREIGN,
    ROOT / "examples" / "sorting-station" / "station.aml",
    ROOT / "tests" / "data" / "caex3-edge-cases.aml",
]


def through_text(base: bytes, edit=lambda t: t) -> bytes:
    return in_layout_of(to_xml(edit(to_text(base))), base)


def changed(a: bytes, b: bytes) -> tuple[list[str], list[str]]:
    import difflib

    la, lb = a.decode("utf-8-sig").splitlines(), b.decode("utf-8-sig").splitlines()
    sm = difflib.SequenceMatcher(None, la, lb, autojunk=False)
    gone, new = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "equal":
            gone += la[i1:i2]
            new += lb[j1:j2]
    return gone, new


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.name)
def test_unchanged_text_gives_the_same_bytes(path):
    base = path.read_bytes()
    assert through_text(base) == base


def test_foreign_layout_is_not_ours():
    # the point of writing in the layout of the file: the plain writer would change the whole file
    base = FOREIGN.read_bytes()
    assert to_xml(to_text(base)) != base


def test_value_change_touches_one_line():
    base = FOREIGN.read_bytes()
    out = through_text(base, lambda t: t.replace("= 12.5", "= 15"))
    assert changed(base, out) == (["        <Value>12.5</Value>"], ["        <Value>15</Value>"])
    assert out.startswith(b"\xef\xbb\xbf") and b"\r\n" in out and b"\n" not in out.replace(b"\r\n", b"")


def test_rename_keeps_id_and_touches_the_start_tag_only():
    base = FOREIGN.read_bytes()
    out = through_text(base, lambda t: t.replace("Robot Robot1 exact", "Robot Gripper exact")
                       .replace("link Robot1", "link Gripper").replace("Cell/Robot1", "Cell/Gripper"))
    gone, new = changed(base, out)
    assert len(gone) == len(new) == 1
    assert 'Name="Gripper" ID="0d7a0f6b-7a4e-4c1d-9e4b-1d2a7f3b1c01"' in new[0]
    assert b"M&#xFC;ller" in out  # an untouched character reference stays as it was


def test_new_element_uses_the_file_layout():
    base = FOREIGN.read_bytes()
    out = through_text(base, lambda t: t.replace(
        "    element Motor { ExternalDataConnector Power }",
        '    element Motor { ExternalDataConnector Power }\n    element Sensor1 { Range: double = 3 unit "m" }'))
    gone, new = changed(base, out)
    assert gone == []
    assert new[0].startswith('      <InternalElement Name="Sensor1"')  # 6 spaces, as its siblings
    assert new[1] == '        <Attribute Name="Range" AttributeDataType="xs:double" Unit="m">'
    assert b"\r\n" in out and b"\n" not in out.replace(b"\r\n", b"")


def test_deleted_element_leaves_no_gap():
    base = FOREIGN.read_bytes()
    out = through_text(base, lambda t: t.replace('    Comment = ""\n', ""))
    gone, new = changed(base, out)
    assert new == [] and len(gone) == 3
    assert differences(parse_xml(out), parse_xml(to_xml(to_text(base).replace('    Comment = ""\n', "")))) == []


def test_content_is_always_right():
    # many edits at once: whatever the layout, the content is what the text says
    base = FOREIGN.read_bytes()
    text = (to_text(base).replace("= 12.5", "= 1").replace('version "1.0.0"', 'version "2.0.0"')
            .replace("    Speed: double = 0.5 unit \"m/s\"\n", ""))
    out = in_layout_of(to_xml(text), base)
    assert differences(parse_xml(out), parse_xml(to_xml(text))) == []


def test_cli_onto_and_verify(tmp_path):
    aml = tmp_path / "cell.aml"
    aml.write_bytes(FOREIGN.read_bytes())
    run = lambda *a, **k: subprocess.run([sys.executable, "-m", "amlbridge", *a], capture_output=True, **k)  # noqa: E731
    r = run("text", str(aml), "--verify")
    assert r.returncode == 0, r.stderr
    view = str(aml) + ".amlt"  # how an editor names the text of cell.aml; the file does not exist
    r = run("xml", view, "--stdin", "-o", str(aml), input=r.stdout.replace(b"= 12.5", b"= 20"))
    assert r.returncode == 0, r.stderr
    gone, new = changed(FOREIGN.read_bytes(), aml.read_bytes())
    assert new == ["        <Value>20</Value>"]
    assert not Path(view).exists()  # --stdin never writes the ids table back into INPUT
