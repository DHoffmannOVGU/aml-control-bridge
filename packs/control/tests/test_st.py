import pytest

from amlbridge_control import st


def test_statements_and_vars():
    stmts = st.parse_statements(
        "(* latch *)\nIF Start AND Stop THEN Running := TRUE; ELSIF NOT Stop THEN Running := FALSE; END_IF;\n"
        "Lamp := Running; // copy\nX := -(A + 2) * B MOD 3;\n"
    )
    use = st.stmt_vars(stmts)
    assert use.written == {"Running", "Lamp", "X"}
    assert use.read == {"Start", "Stop", "Running", "A", "B"}


def test_precedence():
    e = st.parse_expression("a OR b AND NOT c = d")
    assert isinstance(e, st.Binary) and e.op == "OR"
    assert e.right.op == "AND"


@pytest.mark.parametrize("text", ["x := ;", "IF a THEN x := 1;", "x := f(1);", "WHILE a DO END_WHILE;"])
def test_rejects_outside_subset(text):
    with pytest.raises(st.STSyntaxError):
        st.parse_statements(text)


def test_case_insensitive_declarations():
    assert st.undeclared({"start", "Other"}, {"Start"}) == ["Other"]


def test_string_and_typed_literals():
    (a, b) = st.parse_statements("S := 'it$'s';\nN := INT#5;")
    assert a.value == st.Literal("'it$'s'")
    assert b.value == st.Literal("INT#5")
