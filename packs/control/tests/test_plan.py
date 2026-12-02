"""Build plan schema and canonical serialisation."""

import copy

from amlbridge_control import plan as P
from amlbridge_control.reader import read


def test_example_plan_matches_schema(example_plan):
    assert P.validate(example_plan) == []


def test_schema_rejects_missing_source_id(example_plan):
    bad = copy.deepcopy(example_plan)
    del bad["signals"][0]["sourceId"]
    assert any("sourceId" in e for e in P.validate(bad))


def test_schema_requires_sequence_for_sequence_kind(example_plan):
    bad = copy.deepcopy(example_plan)
    seq = next(t for t in bad["componentTypes"] if t["kind"] == "sequence")
    del seq["sequence"]
    assert P.validate(bad)


def test_plan_is_deterministic(example_path):
    a, _ = read(example_path)
    b, _ = read(example_path)
    assert P.dumps(a) == P.dumps(b)
    assert P.dumps(a).endswith("\n") and "\r" not in P.dumps(a)
