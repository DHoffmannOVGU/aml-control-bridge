"""Element IDs survive renames, moves, reorders and merges of AMLT text."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from amlbridge.amlt import AmltError, parse_xml, to_text, to_xml
from amlbridge.amlt.ids import line_edits, rename, sync

ROOT = Path(__file__).resolve().parents[1]
STATION_AML = ROOT / "examples" / "sorting-station" / "station.aml"
STATION_AMLT = ROOT / "examples" / "sorting-station" / "station.amlt"

PLANT = '''caex 3.0 file "plant.aml"
instances Plant {
  element Cell {
    element Robot { interface Power }
    element Conveyor { interface Power }
  }
  element Spare
  link Robot.Power -> Conveyor.Power "L1"
}
'''


def ids_by_name(src: str) -> dict:
    """Element name path -> ID, from the XML the text converts to."""
    out = {}

    def walk(n, path):
        for c in n.elements:
            if c.get("Name") is None:
                continue
            p = f"{path}/{c.get('Name')}"
            if c.get("ID"):
                out[p] = c.get("ID")
            walk(c, p)

    walk(parse_xml(to_xml(src)).root, "")
    return out


def all_ids(xml: bytes) -> list:
    out = []

    def walk(n):
        for c in n.elements:
            if c.get("ID"):
                out.append(c.get("ID"))
            walk(c)

    walk(parse_xml(xml).root)
    return out


@pytest.fixture
def pinned():
    return sync(PLANT).text


def test_sync_pins_new_elements_with_the_ids_they_already_had():
    before = ids_by_name(PLANT)
    res = sync(PLANT)
    assert "pinned the IDs of 4 new element(s)" in res.notes
    assert ids_by_name(res.text) == before
    assert "ids {" in res.text and 'Plant/Cell/Robot = "' in res.text
    assert sync(res.text).text == res.text  # idempotent


def test_rename_by_hand_is_caught_and_sync_keeps_the_id(pinned):
    old = ids_by_name(pinned)["/Plant/Cell/Robot"]
    edited = pinned.replace("element Robot", "element Arm").replace("link Robot.", "link Arm.")
    with pytest.raises(AmltError, match=r"no element at Plant/Cell/Robot\. It looks renamed to Plant/Cell/Arm"):
        to_xml(edited)
    res = sync(edited)
    assert res.notes == ["kept the ID of Plant/Cell/Arm (renamed from Plant/Cell/Robot)"]
    assert ids_by_name(res.text)["/Plant/Cell/Arm"] == old


def test_renamed_container_takes_its_children_along(pinned):
    before = ids_by_name(pinned)
    res = sync(pinned.replace("element Cell", "element Station"))
    assert res.notes == ["kept the ID of Plant/Station (renamed from Plant/Cell) and the IDs of 2 element(s) below it"]
    after = ids_by_name(res.text)
    assert after["/Plant/Station"] == before["/Plant/Cell"]
    assert after["/Plant/Station/Robot"] == before["/Plant/Cell/Robot"]


def test_move_to_another_parent_keeps_the_id(pinned):
    before = ids_by_name(pinned)
    moved = pinned.replace("    element Conveyor { interface Power }\n", "") \
                  .replace("  element Spare\n", "  element Spare\n  element Conveyor { interface Power }\n")
    res = sync(moved)
    assert res.notes == ["kept the ID of Plant/Conveyor (moved from Plant/Cell/Conveyor)"]
    assert ids_by_name(res.text)["/Plant/Conveyor"] == before["/Plant/Cell/Conveyor"]


def test_reordering_siblings_changes_nothing(pinned):
    swapped = pinned.replace("    element Robot { interface Power }\n    element Conveyor { interface Power }\n",
                             "    element Conveyor { interface Power }\n    element Robot { interface Power }\n")
    assert swapped != pinned
    assert ids_by_name(swapped) == ids_by_name(pinned)
    assert sync(swapped).text == swapped


def test_pinned_ids_do_not_depend_on_the_file_name_any_more(pinned):
    assert ids_by_name(pinned.replace('"plant.aml"', '"other.aml"')) == ids_by_name(pinned)
    # unpinned ones do, which is why they get pinned
    assert ids_by_name(PLANT.replace('"plant.aml"', '"other.aml"')) != ids_by_name(PLANT)


def test_renamed_interface_keeps_its_id():
    src = to_text(STATION_AML.read_bytes())
    old = ids_by_name(src)
    head, table = src.split("\nids {")
    edited = re.sub(r"\bS1_Start\b", "S1_StartButton", head) + "\nids {" + table  # the table is left alone
    with pytest.raises(AmltError, match="renamed"):
        to_xml(edited)
    res = sync(edited)
    assert len(res.notes) == 1 and "S1_StartButton (renamed from" in res.notes[0]
    new = ids_by_name(res.text)
    key = next(k for k in old if k.endswith("/S1_Start"))
    assert new[key.replace("S1_Start", "S1_StartButton")] == old[key]


def test_deleted_element_is_reported_not_guessed(pinned):
    edited = pinned.replace("  element Spare\n", "")
    res = sync(edited)
    assert res.text == edited and "no element at Plant/Spare" in res.problems[0][1]
    res = sync(edited, drop_deleted=True)
    assert res.notes == ["removed the entry of the deleted element Plant/Spare"]
    assert "Plant/Spare" not in res.text
    to_xml(res.text)


def test_two_renames_in_one_parent_are_ambiguous(pinned):
    edited = pinned.replace("element Robot", "element A").replace("element Conveyor", "element B") \
                   .replace("link Robot.Power -> Conveyor.Power", "link A.Power -> B.Power")
    res = sync(edited)
    assert res.text == edited
    assert len(res.problems) == 2 and all("not clear which" in m for _, m in res.problems)
    assert "not pinned yet" in res.notes[-1]
    with pytest.raises(AmltError, match="could have been renamed or moved to"):
        to_xml(edited)


def test_children_decide_between_candidates():
    src = sync('''caex 3.0 file "x.aml"
instances P {
  element Old { element Motor element Sensor }
  element Other
}
''').text
    edited = src.replace("element Old", "element New").replace("  element Other\n", "  element Fresh\n  element Other\n")
    res = sync(edited)
    assert not res.problems
    assert res.notes[0].startswith("kept the ID of P/New (renamed from P/Old) and the IDs of 2")
    assert "pinned the IDs of 1 new element(s)" in res.notes


def test_new_element_after_sync_gets_its_own_id(pinned):
    edited = pinned.replace("  element Spare\n", "  element Spare\n  element Extra\n")
    res = sync(edited)
    assert res.notes == ["pinned the IDs of 1 new element(s)"]
    ids = ids_by_name(res.text)
    assert len(set(ids.values())) == len(ids)


def test_copied_element_with_an_inline_id_is_an_error():
    src = 'caex 3.0\ninstances P {\n  element A id "1111"\n  element B id "1111"\n}\n'
    with pytest.raises(AmltError, match="ID 1111 is used by P/A and P/B"):
        to_xml(src)


def test_new_siblings_with_the_same_name_never_share_an_id():
    src = 'caex 3.0 file "d.aml"\ninstances P {\n  element Twin\n  element Twin\n}\n'
    a, b = list(ids_by_name(src).values()) or [None, None], None
    xml_ids = all_ids(to_xml(src))
    assert len(xml_ids) == 2 and xml_ids[0] != xml_ids[1]
    res = sync(src)
    assert res.text.count(" id \"") == 2  # written inline, since the path does not tell them apart
    assert all_ids(to_xml(res.text)) == xml_ids


def test_merge_conflict_in_the_ids_table_keeps_both_sides(pinned):
    ours = pinned.replace("  element Spare\n", "  element Spare\n  element Ours\n")
    theirs = pinned.replace("  element Spare\n", "  element Spare\n  element Theirs\n")
    ours, theirs = sync(ours).text, sync(theirs).text
    # what git leaves behind when both sides added a line at the same place
    o_line = next(l for l in ours.splitlines() if l.strip().startswith("Plant/Ours"))
    t_line = next(l for l in theirs.splitlines() if l.strip().startswith("Plant/Theirs"))
    merged = ours.replace("  element Ours\n", "  element Ours\n  element Theirs\n").replace(
        o_line + "\n", f"<<<<<<< HEAD\n{o_line}\n=======\n{t_line}\n>>>>>>> theirs\n")
    res = sync(merged)
    assert not res.problems and "merge conflict" in res.notes[0]
    ids = ids_by_name(res.text)
    assert ids["/Plant/Ours"] == ids_by_name(ours)["/Plant/Ours"]
    assert ids["/Plant/Theirs"] == ids_by_name(theirs)["/Plant/Theirs"]


def test_merge_conflict_in_the_model_is_left_to_the_person(pinned):
    merged = pinned.replace("  element Spare\n", "<<<<<<< HEAD\n  element A\n=======\n  element B\n>>>>>>> x\n")
    with pytest.raises(AmltError, match="merge conflict in the model"):
        sync(merged)


def test_stale_entry_after_a_merge_is_dropped(pinned):
    # one side renamed Robot to Arm, the other kept the old table line: both lines end up in the table
    renamed = rename(pinned, "Plant/Cell/Robot", "Arm").text
    old_line = next(l for l in pinned.splitlines() if l.strip().startswith("Plant/Cell/Robot"))
    merged = renamed.replace("ids {\n", "ids {\n" + old_line + "\n")
    res = sync(merged)
    assert not res.problems
    assert res.notes == ["removed the stale entry Plant/Cell/Robot; its ID belongs to Plant/Cell/Arm"]


def test_same_path_with_two_ids_after_a_merge_is_reported(pinned):
    merged = pinned.replace("ids {\n", 'ids {\n  Plant/Spare = "22222222-2222-2222-2222-222222222222"\n')
    res = sync(merged)
    assert "listed twice with different IDs" in res.problems[0][1]


# --------------------------------------------------------------- rename

def test_rename_command_keeps_all_ids_and_updates_links():
    before = ids_by_name(PLANT)  # nothing pinned yet: the rename pins what it moves
    res = rename(PLANT, "Plant/Cell/Robot", "Arm")
    assert 'link Arm.Power -> Conveyor.Power "L1"' in res.text
    after = ids_by_name(res.text)
    assert after["/Plant/Cell/Arm"] == before["/Plant/Cell/Robot"]
    assert list(after.values()) == list(before.values())


def test_rename_lengthens_a_link_end_that_would_become_ambiguous():
    src = '''caex 3.0 file "x.aml"
instances P {
  element Cell { element Robot { interface Power } }
  element Line { element Feeder { interface Power } }
  link Robot.Power -> Feeder.Power "L"
}
'''
    res = rename(src, "Line/Feeder", "Robot")
    assert 'link Cell/Robot.Power -> Line/Robot.Power "L"' in res.text
    x = parse_xml(to_xml(res.text))
    link = [n for n in x.root.elements[0].elements if n.tag == "InternalLink"][0]
    assert link.get("RefPartnerSideA").startswith(ids_by_name(src)["/P/Cell/Robot"])


def test_renaming_an_interface_updates_the_links_to_it():
    src = STATION_AMLT.read_text(encoding="utf-8")
    res = rename(src, '"IO tags".S1_Start', "S1_StartButton")
    head, table = res.text.split("\nids {")
    assert '"IO tags".S1_Start ' not in head and '"IO tags".S1_StartButton -> ' in head
    old = parse_xml(STATION_AML.read_bytes())
    new = parse_xml(to_xml(res.text))
    links = lambda d: [(n.get("RefPartnerSideA"), n.get("RefPartnerSideB")) for n in _iter(d.root) if n.tag == "InternalLink"]
    fix = lambda r: r.replace(":S1_Start", ":S1_StartButton") if r.endswith(":S1_Start") else r
    assert links(new) == [(fix(a), fix(b)) for a, b in links(old)]
    assert all_ids(to_xml(res.text)) == all_ids(STATION_AML.read_bytes())


def _iter(n):
    for c in n.elements:
        yield c
        yield from _iter(c)


def test_rename_by_offset_and_refusals(pinned):
    at = pinned.index("Spare") + 2
    res = rename(pinned, at, "Reserve")
    assert "element Reserve" in res.text
    with pytest.raises(ValueError, match="exists already"):
        rename(pinned, "Plant/Cell/Robot", "Conveyor")
    with pytest.raises(ValueError, match="no element name"):
        rename(pinned, 0, "X")


def test_rename_quotes_names_that_are_keywords_or_spaced(pinned):
    res = rename(pinned, "Plant/Spare", "spare part")
    assert 'element "spare part"' in res.text and '"spare part" = "' in res.text
    res = rename(pinned, "Plant/Spare", "element")
    assert 'element "element"' in res.text
    to_xml(res.text)


def test_rename_in_the_station_changes_names_only():
    src = STATION_AMLT.read_text(encoding="utf-8")
    res = rename(src, '"Station controller"', "Main controller")
    assert all_ids(to_xml(res.text)) == all_ids(STATION_AML.read_bytes())
    # the same rename by hand plus sync gives the same file
    by_hand = src.replace('Device "Station controller"', 'Device "Main controller"')
    assert sync(by_hand).text == res.text


def test_station_hand_edits_keep_every_id():
    src = STATION_AMLT.read_text(encoding="utf-8")
    edited = src.replace("Device \"Station controller\"", "Device Controller").replace("DeviceItem Rack_0", "DeviceItem MainRack")
    res = sync(edited)
    assert not res.problems
    assert all_ids(to_xml(res.text)) == all_ids(STATION_AML.read_bytes())


def test_line_edits_rebuild_the_new_text(pinned):
    new = rename(pinned, "Plant/Cell", "Station").text
    lines = pinned.splitlines(keepends=True)
    for e in reversed(line_edits(pinned, new)):
        lines[e["start"]:e["end"]] = [e["text"]]
    assert "".join(lines) == new


# ------------------------------------------------------------------ CLI

def _cli(*args, input=None, cwd=None):
    return subprocess.run([sys.executable, "-m", "amlbridge.cli", *args], input=input, capture_output=True,
                          text=True, cwd=cwd)


def test_cli_xml_pins_new_ids_into_the_text(tmp_path):
    f = tmp_path / "plant.amlt"
    f.write_text(PLANT, encoding="utf-8")
    r = _cli("xml", str(f), "-o", str(tmp_path / "plant.aml"))
    assert r.returncode == 0 and "pinned the IDs of 4" in r.stderr
    assert "ids {" in f.read_text(encoding="utf-8")
    f.write_text(PLANT, encoding="utf-8")
    _cli("xml", str(f), "-o", str(tmp_path / "plant.aml"), "--no-pin")
    assert f.read_text(encoding="utf-8") == PLANT


def test_cli_ids_json_for_editors(tmp_path):
    f = tmp_path / "plant.amlt"
    text = sync(PLANT).text
    f.write_text(text, encoding="utf-8")
    edited = text.replace("element Robot", "element Arm").replace("link Robot.", "link Arm.")
    r = _cli("ids", "sync", str(f), "--stdin", "--json", input=edited)
    out = json.loads(r.stdout)
    assert out["changed"] and out["notes"][0].startswith("kept the ID of Plant/Cell/Arm")
    assert f.read_text(encoding="utf-8") == text  # --json never writes
    r = _cli("ids", "at", str(f), "--stdin", "--json", "--at", str(text.index("Robot") + 1), input=text)
    assert json.loads(r.stdout)["path"] == "Plant/Cell/Robot"
    r = _cli("ids", "rename", str(f), "--at", str(text.index("Robot") + 1), "Arm", "--stdin", "--json", input=text)
    assert json.loads(r.stdout)["changed"]
    r = _cli("ids", "check", str(f))
    assert r.returncode == 0 and "ids ok" in r.stderr


# ------------------------------------------------- names typed over by hand

SWAP = '''caex 3.0 file "s.aml"
instances P {
  element Robot { Payload: double = 6 }
  element Conveyor { Speed: double = 0.5 }
  link Robot.Power -> Conveyor.Power "L"
}
'''.replace('  link Robot.Power -> Conveyor.Power "L"\n', "")


def test_swapped_names_are_caught_with_the_previous_version():
    before = sync(SWAP).text
    ids = ids_by_name(before)
    # the names are typed over, contents stay where they are: the IDs would follow the names
    swapped = before.replace("element Robot", "element @").replace("element Conveyor", "element Robot") \
                    .replace("element @", "element Conveyor")
    assert sync(swapped).text == swapped and not sync(swapped).problems  # without history it cannot be seen
    res = sync(swapped, previous=before)
    assert res.swaps == 1 and "P/Robot and P/Conveyor swapped names" in res.problems[0][1]
    res = sync(swapped, previous=before, fix_swaps=True)
    assert res.notes == ["kept the IDs with the elements: P/Robot and P/Conveyor had swapped names"]
    after = ids_by_name(res.text)
    assert after["/P/Conveyor"] == ids["/P/Robot"] and after["/P/Robot"] == ids["/P/Conveyor"]
    assert not sync(res.text, previous=before).problems  # fixed state is consistent with the old one


def test_proper_renames_and_edits_are_not_reported_as_swaps():
    before = sync(SWAP).text
    renamed = rename(before, "P/Robot", "Arm").text
    assert not sync(renamed, previous=before).problems
    edited = before.replace("Payload: double = 6", "Payload: double = 8")
    res = sync(edited, previous=before)
    assert not res.problems and not res.warnings


def test_name_typed_over_another_elements_content_is_a_warning():
    src = sync('caex 3.0 file "w.aml"\ninstances P {\n  element A { x = "1" }\n  element B { x = "2" }\n}\n').text
    # B is deleted and A takes its name: the element called B is now the one that was A
    edited = src.replace('  element B { x = "2" }\n', "").replace("element A", "element B")
    res = sync(edited, previous=src, drop_deleted=True)
    assert res.warnings and "now has the content that P/A had" in res.warnings[0][1]


def test_names_typed_over_are_listed_for_the_editor(tmp_path):
    from amlbridge.amlt.ids import _load, typed_names

    before = sync(SWAP).text
    swapped = before.replace("element Robot", "element @").replace("element Conveyor", "element Robot") \
                    .replace("element @", "element Conveyor")
    found = [(old, e.node.get("Name")) for e, old in typed_names(_load(before, None), _load(swapped, None))]
    assert found == [("Robot", "Conveyor"), ("Conveyor", "Robot")]
    assert typed_names(_load(before, None), _load(rename(before, "P/Robot", "Arm").text, None)) != []
    prev = tmp_path / "prev.amlt"
    prev.write_text(before, encoding="utf-8")
    r = _cli("ids", "names", str(tmp_path / "s.amlt"), "--previous", str(prev), "--stdin", "--json", input=swapped)
    out = json.loads(r.stdout)["renames"]
    assert [x["old"] for x in out] == ["Robot", "Conveyor"] and out[0]["start"]["line"] == 2
