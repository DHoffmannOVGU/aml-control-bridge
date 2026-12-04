"""The standard profile of `amlbridge check`: the CAEX schema and the AutomationML rules.

The reference verdicts in tests/data/standard/reference.jsonl come from the official
AutomationML engine (Aml.Engine + Aml.Engine.Services, the libraries the AutomationML
Editor is built on), recorded with tools/aml-reference/record.sh. amlbridge must find
everything the engine finds and report no error the engine does not, apart from the
documented engine quirks and the rules beyond the engine (docs/standard-coverage.md).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from amlbridge.amlt import check, installed, parse_text, parse_xml, to_text, to_xml
from amlbridge.amlt.xmlmodel import XmlError, differences

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data" / "standard"
REFERENCE = [json.loads(line) for line in (DATA / "reference.jsonl").read_text(encoding="utf-8").splitlines()]

_spec = importlib.util.spec_from_file_location("aml_reference_compare", ROOT / "tools" / "aml-reference" / "compare.py")
compare = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compare)


def standard(path: Path):
    return check(parse_xml(path.read_bytes()), installed(path), profile="standard", path=path)


@pytest.mark.parametrize("ref", REFERENCE, ids=lambda r: Path(r["file"]).name)
def test_agrees_with_the_automationml_engine(ref):
    r = compare.compare(ref, ROOT / ref["file"])
    assert r["missed"] == [], "the engine finds these and amlbridge does not"
    assert r["extra"] == [], "amlbridge reports these errors and the engine does not"
    assert r["unmapped"] == []


@pytest.mark.parametrize("name", ["features-caex3.aml", "features-caex215.aml"])
def test_every_supported_feature_is_clean_and_survives_the_round_trip(name):
    """Mirror objects, facets and groups, role requirements with mapping objects, several
    supported roles, aliases through an ExternalReference, RefSemantic, revisions and
    ChangeMode, constraints, nested interfaces, COLLADA / PLCopen XML connectors and
    (CAEX 3.0) attribute types: no finding, and .aml -> .amlt -> .aml changes nothing."""
    path = DATA / name
    assert [(f.line, f.code, f.message) for f in standard(path)] == []
    xml = path.read_bytes()
    libs = installed(path)
    assert differences(parse_xml(xml), parse_xml(to_xml(to_text(xml, libs), libs))) == []


def test_each_caex3_violation_is_reported_once_where_it_is():
    found = [(f.line, f.code, f.severity) for f in standard(DATA / "violations-caex3.aml")
             if f.code != "unknown-class" or f.line < 80]   # (the stub attribute type library is incomplete)
    assert found == [
        (9, "external-file", "warning"),
        (11, "duplicate-id", "error"),
        (12, "link-cardinality", "warning"),
        (21, "duplicate-name", "warning"), (22, "duplicate-name", "warning"),
        (24, "attribute-value", "warning"), (24, "schema", "error"),
        (32, "unknown-alias", "error"),
        (34, "unknown-class", "error"),
        (36, "wrong-kind", "error"),
        (44, "link-category", "warning"), (44, "link-direction", "warning"),
        (48, "link-end", "error"), (49, "link-end", "error"),
        (52, "mirror-target", "error"),
        (54, "duplicate-id", "error"),
        (56, "missing-id", "error"),
        (58, "unknown-class", "error"),
        (62, "mapping-attribute", "error"), (62, "mapping-attribute", "error"),
        (106, "ambiguous-path", "error"), (107, "ambiguous-path", "error"),
        (108, "cyclic-inheritance", "error"),
    ]


def test_each_caex215_violation_is_reported():
    codes = [(f.line, f.code) for f in standard(DATA / "violations-caex215.aml")]
    assert codes == [(3, "metadata"), (6, "missing-id"), (10, "link-end"), (11, "link-end"), (15, "missing-id"),
                     (18, "mapping-interface"), (22, "library-not-loaded"), (27, "schema"), (36, "missing-id")]


def test_caex3_links_by_interface_id_and_mirror_objects_are_not_errors():
    """The two CAEX 3.0 forms real files use: a link partner given as the interface ID,
    and a mirror object naming its master by ID (false errors before)."""
    src = b'''<?xml version="1.0" encoding="utf-8"?>
<CAEXFile SchemaVersion="3.0" FileName="m.aml" xmlns="http://www.dke.de/CAEX">
  <SuperiorStandardVersion>AutomationML 2.10</SuperiorStandardVersion>
  <SourceDocumentInformation OriginName="t" OriginID="t" OriginVersion="1" LastWritingDateTime="2026-12-04T00:00:00" />
  <InstanceHierarchy Name="P">
    <InternalElement Name="A" ID="a">
      <ExternalInterface Name="O" ID="a-o" />
      <InternalElement Name="B" ID="b"><ExternalInterface Name="I" ID="b-i" /></InternalElement>
      <InternalElement Name="BMirror" ID="b-m" RefBaseSystemUnitPath="b" />
      <InternalLink Name="l" RefPartnerSideA="a-o" RefPartnerSideB="b-i" />
    </InternalElement>
  </InstanceHierarchy>
</CAEXFile>'''
    doc = parse_xml(src)
    for profile in ("standard", "strict"):
        assert [f for f in check(doc, installed(), profile=profile) if f.severity == "error"
                and f.code != "untyped-element" and f.code != "untyped-interface"] == []


def test_standard_profile_does_not_apply_typed_rules():
    """An AR APC link from a Channel to a Tag (different interface classes) is normal in
    the association's own example files; only the strict profile has an opinion on it."""
    path = ROOT / "examples" / "sorting-station" / "station.aml"
    std = standard(path)
    assert not [f for f in std if f.rule == "typed"]
    assert not [f for f in std if f.severity == "error"]


def test_values_are_warnings_in_standard_and_errors_in_strict():
    src = (b'<CAEXFile SchemaVersion="2.15" FileName="v.aml"><InstanceHierarchy Name="P">'
           b'<InternalElement Name="E" ID="e"><Attribute Name="N" AttributeDataType="xs:int"><Value>Channel 1</Value>'
           b'</Attribute></InternalElement></InstanceHierarchy></CAEXFile>')
    doc = parse_xml(src)
    pick = lambda fs: [(f.code, f.severity) for f in fs if f.code == "attribute-value"]  # noqa: E731
    assert pick(check(doc, installed(), profile="standard")) == [("attribute-value", "warning")]
    assert pick(check(doc, installed(), profile="strict")) == [("attribute-value", "error")]


def test_a_dtd_is_refused():
    with pytest.raises(XmlError, match="DOCTYPE"):
        parse_xml(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "boom">]><CAEXFile SchemaVersion="3.0"/>')


@pytest.mark.parametrize("path", sorted((ROOT / "examples").glob("**/*.amlt")), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_the_caex_written_for_every_example_is_schema_valid(path):
    """What `amlbridge xml` writes follows the CAEX schema: child order, namespace, and no
    link directly in an instance hierarchy (the examples and the diagram used to put them there)."""
    from amlbridge.amlt import project

    read = project.Reader()
    entry = project.entry_of(path, read)
    libs = installed(entry)
    doc = parse_text(read(entry), libs, path=entry, read=read)
    assert [(f.line, f.message) for f in check(doc, libs, profile="standard", path=entry) if f.rule == "schema"] == []


def test_written_caex_is_in_schema_order():
    from amlbridge.amlt.schema import validate

    src = ('caex 3.0 file "o.aml"\nfrom AutomationMLBaseRoleClassLib import Resource\n'
           'from AutomationMLInterfaceClassLib import SignalInterface\n'
           'instances P { Resource A {\n link A.S -> A.T "l"\n SignalInterface S\n SignalInterface T\n Speed: double = 1 } }')
    doc = parse_xml(to_xml(src))
    a = doc.root.elements[0].elements[0]
    assert [c.tag for c in a.elements] == ["Attribute", "ExternalInterface", "ExternalInterface", "InternalLink",
                                           "RoleRequirements"]
    assert doc.root.get("xmlns") == "http://www.dke.de/CAEX"
    assert [m for _, m in validate(doc) if "SourceDocumentInformation" not in m] == []


def test_text_of_an_existing_file_is_written_back_as_that_file():
    """Text made from a CAEX file (header lists its root attributes) is not normalized: a file
    without xmlns or with children out of schema order comes back unchanged. Hand-written
    AMLT (no root attributes in the header) still gets both."""
    from amlbridge.amlt.xmlmodel import serialize

    doc = parse_xml((DATA / "features-caex3.aml").read_bytes())
    doc.root.attrs = [(k, v) for k, v in doc.root.attrs if k != "xmlns"]
    doc.root.children.reverse()  # header elements after the hierarchies: not schema order
    odd = serialize(doc)
    back = to_xml(to_text(odd))
    assert differences(parse_xml(odd), parse_xml(back)) == []
    assert b'xmlns="http://www.dke.de/CAEX"' not in back
    hand = 'caex 3.0 file "x.aml"\n\nelement A\n'
    assert b'xmlns="http://www.dke.de/CAEX"' in to_xml(hand)
