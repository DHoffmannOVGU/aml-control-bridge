"""The examples do what their READMEs say: each one is a small, runnable promise."""

from pathlib import Path

import pytest

from amlbridge.amlt import AmltError, check, installed, parse_text, parse_xml, to_text, to_xml
from amlbridge.amlt import project

EXAMPLES = Path(__file__).parent.parent / "examples"
CALC = EXAMPLES / "calc"


def _findings(path: Path):
    libs = installed(path)
    if path.suffix == ".aml":
        doc = parse_xml(path.read_bytes())
    else:
        read = project.Reader()
        doc = parse_text(read(path), libs, path=path, read=read)
    return [(f.severity, f.code) for f in check(doc, libs)]


@pytest.mark.parametrize("name", ["01-formula", "02-units", "03-children", "05-class-instances"])
def test_calc_examples_are_clean(name):
    assert _findings(CALC / f"{name}.amlt") == []


@pytest.mark.parametrize("name, code", [("04-requirement", "requirement"), ("06-error-unit-mismatch", "unit-mismatch"),
                                        ("07-error-unknown-name", "unknown-name"), ("08-error-circular", "circular")])
def test_calc_error_examples_show_their_error(name, code):
    found = _findings(CALC / f"{name}.amlt")
    assert found and all(sev == "error" and c == code for sev, c in found)


@pytest.mark.parametrize("name", ["06-error-unit-mismatch", "07-error-unknown-name", "08-error-circular"])
def test_formula_errors_stop_the_conversion(name):
    path = CALC / f"{name}.amlt"
    with pytest.raises(AmltError):
        to_xml(path.read_text(encoding="utf-8"), installed(path), path=path)


def test_stale_value_is_warned_and_kept():
    path = CALC / "09-stale-value.aml"
    # ConveyorLib comes from the libs folder, which a plain .aml file cannot name
    assert _findings(path) == [("warning", "library-not-in-file"), ("warning", "stale-value")]
    xml = path.read_bytes()
    assert to_xml(to_text(xml, installed(path)), installed(path)) == xml


def test_split_station_gives_the_sorting_station_byte_for_byte():
    station = (EXAMPLES / "sorting-station" / "station.aml").read_bytes()
    for part in ("station.amlt", "control/application.amlt", "hardware/controller.amlt"):
        path = EXAMPLES / "split-station" / part
        read = project.Reader()
        entry = project.entry_of(path, read)
        assert to_xml(read(entry), installed(entry), path=entry, read=read) == station


def test_ppr_example_is_clean_and_keeps_its_takt():
    from amlbridge.amlt import diagram

    path = EXAMPLES / "ppr" / "gearbox-assembly.amlt"
    assert _findings(path) == []
    m = diagram.model(path.read_text(encoding="utf-8"), installed(path), path=path)
    assert len(m["links"]) == 9
    assert all(c["supports"] for c in m["classes"])  # every class plays a standard role
    slow = path.read_text(encoding="utf-8").replace("Inspect    { Duration = 6 }", "Inspect    { Duration = 50 }")
    libs = installed(path)
    found = [(f.severity, f.code) for f in check(parse_text(slow, libs, path=path), libs)]
    assert found == [("error", "requirement")]
