"""Calculations in AMLT: attribute values from formulas, and requirements.

    BeltConveyor Belt1 {
      Length: double = 1.2 unit "m"
      Speed: double = 0.3 unit "m/s"
      TransitTime: double = Length / Speed unit "s"       // 4, worked out and checked for units
      require TransitTime <= 5 "s"
    }

Storage in CAEX
---------------
* The attribute keeps a plain ``Value`` with the result, so every AutomationML tool reads a
  number. The formula is a nested attribute of the attribute it computes, named ``Formula``
  (``xs:string``); tools that do not know it show it as an ordinary nested attribute.
* A requirement is a CAEX ``Constraint`` of the attribute it is about, of the standard
  ``UnknownType`` with the expression as its ``Requirements`` text (the way the AutomationML
  best practice recommendation for regular expressions stores its patterns).
* CAEX's own constraints (``OrdinalScaledType``: required min / max / value; ``NominalScaledType``:
  allowed values) are checked too.

Expressions
-----------
Python-like: ``+ - * / % ^ ( )``, comparisons (chained, ``0 <= x < 5``), ``and or not``,
``a if cond else b``, numbers with a unit (``50 "mm"``), strings, ``true``/``false``.
Names are attributes of the element the formula is in, then of the elements around it
(inner to outer, like nested scopes in Python), or child elements: ``Motor.RatedPower``.
``parent``, ``self``, ``children`` and ``descendants`` name elements; a dotted name on a
list (``children.RatedPower``) gives the list of values of the elements that have it.
Functions: sum, count, min, max, avg, abs, sqrt, round, floor, ceil.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from . import units as U
from .xmlmodel import Comment, Node

FORMULA = "Formula"
FUNCTIONS = {"sum", "count", "min", "max", "avg", "abs", "sqrt", "round", "floor", "ceil"}
WORDS = {"and", "or", "not", "if", "else", "true", "false"}
SPECIAL = {"self", "parent", "children", "descendants"}
NUMERIC = {"xs:double", "xs:float", "xs:decimal", "xs:int", "xs:integer", "xs:long", "xs:short",
           "xs:byte", "xs:unsignedInt", "xs:unsignedLong", "xs:unsignedShort", "xs:unsignedByte",
           "xs:nonNegativeInteger", "xs:positiveInteger", "xs:negativeInteger", "xs:nonPositiveInteger"}
INTEGER = NUMERIC - {"xs:double", "xs:float", "xs:decimal"}
ELEMENTS = ("InternalElement", "SystemUnitClass", "ExternalInterface", "InstanceHierarchy",
            "SystemUnitClassLib", "RoleClass", "InterfaceClass")


class CalcError(ValueError):
    def __init__(self, msg: str, pos: int = 0):
        super().__init__(msg)
        self.msg = msg
        self.pos = pos


# ------------------------------------------------------------------ syntax

@dataclass
class T:
    kind: str   # num str name op eof
    val: str
    pos: int
    end: int
    line: int


_TOK = re.compile(r"""
    (?P<ws>[ \t\r]+|\n) |
    (?P<num>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?) |
    (?P<str>"(?:[^"\\\n]|\\.)*") |
    (?P<name>[A-Za-z_][A-Za-z0-9_]*) |
    (?P<op>\*\*|<=|>=|==|!=|[-+*/%^()<>.,])
""", re.X)


def itokens(src: str, start: int = 0):
    i, line = start, 0
    while i < len(src):
        m = _TOK.match(src, i)
        if not m:
            yield T("bad", src[i], i, i + 1, line)
            break
        k = m.lastgroup
        if k == "ws":
            if m.group(0) == "\n":
                line += 1
        else:
            yield T(k, m.group(0), i, m.end(), line)
        i = m.end()
    while True:
        yield T("eof", "", i, i, line + 1000000)


class _Toks:
    """Tokens read on demand (an expression inside a long AMLT file reads only what it needs)."""

    def __init__(self, src: str, start: int):
        self.gen = itokens(src, start)
        self.buf: list[T] = []

    def __getitem__(self, i: int) -> T:
        while len(self.buf) <= i:
            self.buf.append(next(self.gen))
        return self.buf[i]


@dataclass
class Num:
    value: float
    unit: str | None
    pos: int


@dataclass
class Str:
    value: str
    pos: int


@dataclass
class Bool:
    value: bool
    pos: int


@dataclass
class Name:
    name: str
    pos: int
    end: int


@dataclass
class Attr:
    obj: object
    name: str
    pos: int
    end: int


@dataclass
class Call:
    fn: str
    args: list
    pos: int


@dataclass
class Unary:
    op: str
    arg: object
    pos: int


@dataclass
class Binary:
    op: str
    left: object
    right: object
    pos: int


@dataclass
class Compare:
    ops: list
    args: list
    pos: int


@dataclass
class Cond:
    cond: object
    yes: object
    no: object
    pos: int


_BIN = {"+", "-", "*", "/", "%", "^", "**", "<", "<=", ">", ">=", "==", "!=", "and", "or", "if", "else"}


class _P:
    """Recursive descent over the expression tokens. An expression ends at the end of a line
    unless a bracket is open or the line ends with an operator (as in Python)."""

    def __init__(self, src: str, start: int = 0):
        self.src = src
        self.t = _Toks(src, start)
        self.i = 0
        self.depth = 0

    @property
    def c(self) -> T:
        return self.t[self.i]

    def cont(self) -> bool:
        """May the expression go on with the current token?"""
        c = self.c
        if c.kind == "eof" or c.kind == "bad":
            return False
        prev = self.t[self.i - 1] if self.i else None
        if self.depth or prev is None or c.line == prev.line:
            return True
        return prev.kind == "op" and prev.val in _BIN - {")"} or (prev.kind == "name" and prev.val in _BIN)

    def at_op(self, *ops) -> bool:
        c = self.c
        return self.cont() and ((c.kind == "op" and c.val in ops) or (c.kind == "name" and c.val in ops))

    def take(self) -> T:
        t = self.t[self.i]
        self.i += 1
        return t

    def need(self, val: str) -> T:
        if not (self.c.kind == "op" and self.c.val == val) or not self.cont():
            raise CalcError(f"expected '{val}'", self.c.pos)
        return self.take()

    def expr(self):
        e = self.or_()
        if self.at_op("if"):
            pos = self.take().pos
            cond = self.or_()
            if not self.at_op("else"):
                raise CalcError("'... if condition' needs 'else ...'", self.c.pos)
            self.take()
            e = Cond(cond, e, self.expr(), pos)
        return e

    def or_(self):
        e = self.and_()
        while self.at_op("or"):
            pos = self.take().pos
            e = Binary("or", e, self.and_(), pos)
        return e

    def and_(self):
        e = self.not_()
        while self.at_op("and"):
            pos = self.take().pos
            e = Binary("and", e, self.not_(), pos)
        return e

    def not_(self):
        if self.c.kind == "name" and self.c.val == "not":
            pos = self.take().pos
            return Unary("not", self.not_(), pos)
        return self.cmp()

    def cmp(self):
        first = self.sum()
        ops, args = [], [first]
        while self.at_op("<", "<=", ">", ">=", "==", "!="):
            ops.append(self.take().val)
            args.append(self.sum())
        return Compare(ops, args, getattr(first, "pos", 0)) if ops else first

    def sum(self):
        e = self.term()
        while self.at_op("+", "-"):
            t = self.take()
            e = Binary(t.val, e, self.term(), t.pos)
        return e

    def term(self):
        e = self.unary()
        while self.at_op("*", "/", "%"):
            t = self.take()
            e = Binary(t.val, e, self.unary(), t.pos)
        return e

    def unary(self):
        if self.c.kind == "op" and self.c.val in ("-", "+"):
            t = self.take()
            return Unary(t.val, self.unary(), t.pos)
        return self.power()

    def power(self):
        e = self.postfix()
        if self.at_op("^", "**"):
            t = self.take()
            e = Binary("^", e, self.unary(), t.pos)
        return e

    def postfix(self):
        e = self.atom()
        while self.at_op(".") and self.t[self.i + 1].kind in ("name", "str"):
            self.take()
            t = self.take()
            nm = t.val if t.kind == "name" else _unquote(t.val)
            e = Attr(e, nm, t.pos, t.end)
        return e

    def atom(self):
        c = self.c
        if c.kind == "eof" or (self.i and not self.cont()):
            raise CalcError("the formula ends too early", c.pos)
        if c.kind == "num":
            self.take()
            unit = None
            if self.c.kind == "str" and self.c.line == c.line:
                unit = _unquote(self.take().val)
            return Num(float(c.val), unit, c.pos)
        if c.kind == "str":
            self.take()
            if self.at_op(".") and self.t[self.i + 1].kind in ("name", "str"):
                return Name(_unquote(c.val), c.pos, c.end)  # a quoted name: "Station controller".Power
            return Str(_unquote(c.val), c.pos)
        if c.kind == "name":
            self.take()
            if c.val in ("true", "false"):
                return Bool(c.val == "true", c.pos)
            if c.val in WORDS:
                raise CalcError(f"'{c.val}' cannot start a value", c.pos)
            if c.val in FUNCTIONS and self.c.kind == "op" and self.c.val == "(" and self.c.pos == c.end:
                self.take()
                self.depth += 1
                args = []
                while not (self.c.kind == "op" and self.c.val == ")"):
                    args.append(self.expr())
                    if self.c.kind == "op" and self.c.val == ",":
                        self.take()
                    elif not (self.c.kind == "op" and self.c.val == ")"):
                        raise CalcError("expected ',' or ')'", self.c.pos)
                self.depth -= 1
                self.take()
                return Call(c.val, args, c.pos)
            return Name(c.val, c.pos, c.end)
        if c.kind == "op" and c.val == "(":
            self.take()
            self.depth += 1
            e = self.expr()
            self.depth -= 1
            self.need(")")
            return e
        raise CalcError(f"unexpected {c.val!r} in a formula", c.pos)


def _unquote(s: str) -> str:
    import json
    return json.loads(s)


def parse_prefix(src: str, start: int = 0):
    """Parses the expression that starts at ``start``; returns (tree, end offset)."""
    p = _P(src, start)
    tree = p.expr()
    end = p.t[p.i - 1].end if p.i else start
    return tree, end


def parse(src: str):
    """Parses a whole formula (the text of a Formula attribute or a requirement)."""
    p = _P(src)
    tree = p.expr()
    if p.c.kind != "eof":
        raise CalcError(f"unexpected {p.c.val!r} after the end of the formula", p.c.pos)
    return tree


def is_literal(tree) -> bool:
    return isinstance(tree, (Str, Bool)) or (isinstance(tree, Num) and tree.unit is None)


def is_condition(tree) -> bool:
    return isinstance(tree, Compare) or (isinstance(tree, Binary) and tree.op in ("and", "or")) or \
        (isinstance(tree, Unary) and tree.op == "not")


def names(tree) -> list[Name]:
    out = []

    def walk(t):
        if isinstance(t, Name):
            out.append(t)
        for v in getattr(t, "__dict__", {}).values():
            if isinstance(v, list):
                for x in v:
                    walk(x)
            elif hasattr(v, "__dict__") and not isinstance(v, (str, float)):
                walk(v)

    walk(tree)
    return out


def first_name(src: str) -> str | None:
    """The first plain name of a requirement (the attribute it is stored with)."""
    try:
        tree = parse(src)
    except CalcError:
        return None

    def first(t):
        if isinstance(t, Name):
            return t.name
        if isinstance(t, Attr):
            return None
        for k in ("args", "left", "arg", "cond", "yes"):
            v = getattr(t, k, None)
            if isinstance(v, list):
                for x in v:
                    r = first(x)
                    if r:
                        return r
                return None
            if v is not None:
                r = first(v)
                if r:
                    return r
        return None

    return first(tree)


# ------------------------------------------------------------------ values

class Missing:
    """No value: an input without a value, or a name outside the class (in a class)."""

    def __init__(self, why: str):
        self.why = why


@dataclass
class Q:
    """A number with a unit. ``si`` is the value in SI base units; ``unit`` is the unit
    string to show it in, kept as long as the calculation allows."""
    si: float
    dim: tuple = ()
    unit: str | None = None

    def shown(self) -> tuple[float, str]:
        if self.unit is not None:
            try:
                return self.si / U.parse(self.unit).factor, self.unit
            except U.UnitError:
                pass
        return self.si, U.compose(self.dim)


def fmt_number(v: float) -> str:
    if v == 0:
        return "0"
    s = format(v, ".12g")
    if "e" in s:
        m, e = s.split("e")
        return f"{m}e{int(e)}"
    return s


def show(v) -> str:
    if isinstance(v, Missing):
        return "no value"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Q):
        x, u = v.shown()
        return fmt_number(x) + (f" {u}" if u else "")
    if isinstance(v, list):
        return "[" + ", ".join(show(x) for x in v) + "]"
    if isinstance(v, Node):
        return v.get("Name") or v.tag
    return repr(v) if isinstance(v, str) else str(v)


# ------------------------------------------------------------------ results

@dataclass
class Item:
    """One formula or requirement and what came of it."""
    kind: str                 # formula | require | constraint | stale
    node: Node                # the Attribute (for require/constraint: the attribute it is about)
    owner: Node | None
    text: str                 # the formula or requirement as written
    value: object = None      # result (formula), True/False (require)
    error: str | None = None
    severity: str = "error"
    note: str = ""            # for a failed requirement: the values it compared
    constraint: Node | None = None
    pos: int = 0              # offset of the error inside the formula

    @property
    def shown(self) -> str:
        return show(self.value)


@dataclass
class Result:
    items: list = field(default_factory=list)

    @property
    def errors(self) -> list:
        return [i for i in self.items if i.error and i.severity == "error" and i.kind == "formula"
                and getattr(i.node, "computed", False)]


# ------------------------------------------------------------------ evaluation

def formula_of(attr: Node):
    """The Formula nested attribute of an Attribute, if it has a simple one (last child)."""
    els = [c for c in attr.children if isinstance(c, Node)]
    if not els:
        return None
    f = els[-1]
    if (f.tag == "Attribute" and f.get("Name") == FORMULA and f.attrs == [("Name", FORMULA), ("AttributeDataType", "xs:string")]
            and len(f.children) == 1 and isinstance(f.children[0], Node) and f.children[0].tag == "Value"
            and not f.children[0].attrs and not f.children[0].children and f.children[0].text):
        return f
    return None


def value_node(attr: Node):
    for c in attr.children:
        if isinstance(c, Node) and c.tag == "Value":
            return c
    return None


def requirement_of(c: Node) -> str | None:
    """The expression of a Constraint written by 'require', else None."""
    if c.tag != "Constraint" or c.text or len(c.children) != 1:
        return None
    u = c.children[0]
    if not isinstance(u, Node) or u.tag != "UnknownType" or u.attrs or u.text or len(u.children) != 1:
        return None
    r = u.children[0]
    if not isinstance(r, Node) or r.tag != "Requirements" or r.attrs or r.children or not r.text:
        return None
    if c.get("Name") == "aml-RegExp" or [k for k, _ in c.attrs] != ["Name"]:
        return None
    try:
        tree = parse(r.text)
    except CalcError:
        return None
    return r.text if is_condition(tree) else None


class Evaluator:
    def __init__(self, root: Node, write: bool):
        self.root = root
        self.write = write
        self.parent: dict[int, Node] = {}
        self._parents(root)
        self.memo: dict[int, object] = {}
        self.busy: list[Node] = []
        self.result = Result()
        self.items: dict[int, Item] = {}
        self.trees: dict[int, object] = {}

    def _parents(self, n: Node):
        for c in n.children:
            if isinstance(c, Node):
                self.parent[id(c)] = n
                self._parents(c)

    # -- the tree
    def owner(self, attr: Node) -> Node | None:
        return self.parent.get(id(attr))

    def in_class(self, n: Node) -> Node | None:
        while n is not None:
            if n.tag in ("SystemUnitClass", "RoleClass", "InterfaceClass"):
                return n
            n = self.parent.get(id(n))
        return None

    @staticmethod
    def attrs(n: Node) -> list[Node]:
        return [c for c in n.children if isinstance(c, Node) and c.tag == "Attribute"]

    @staticmethod
    def kids(n: Node) -> list[Node]:
        return [c for c in n.children if isinstance(c, Node) and c.tag in ("InternalElement", "ExternalInterface")]

    def member(self, n: Node, name: str):
        hits = [c for c in self.attrs(n) if c.get("Name") == name]
        if n.tag != "Attribute":
            hits += [c for c in self.kids(n) if c.get("Name") == name]
        return hits

    # -- running
    def run(self):
        self._walk(self.root)
        return self.result

    def _walk(self, n: Node):
        for c in n.children:
            if not isinstance(c, Node):
                continue
            if c.tag == "Attribute":
                self.attribute(c)
            self._walk(c)

    def attribute(self, a: Node):
        f = formula_of(a)
        if f is not None and id(a) not in self.items:
            self.value_of(a)
        for c in a.children:
            if isinstance(c, Node) and c.tag == "Constraint":
                self.constraint(a, c)

    def computed(self, a: Node) -> bool:
        return getattr(a, "computed", False)

    def value_of(self, a: Node):
        """The value of an attribute: its formula's result, or its Value read by its type."""
        if id(a) in self.memo:
            return self.memo[id(a)]
        f = formula_of(a)
        if f is None or getattr(a, "override", None) is not None and not self.computed(a):
            v = self.stored(a)
            self.memo[id(a)] = v
            return v
        at = next((i for i, x in enumerate(self.busy) if x is a), None)
        if at is not None:
            cyc = self.busy[at:] + [a]
            msg = "circular: " + " -> ".join(c.get("Name") or "?" for c in cyc)
            for x in self.busy[at:]:
                self.items[id(x)].error = msg
            raise CalcError(msg)
        text = f.children[0].text
        if not self.computed(a):
            # a nested attribute called Formula that someone else wrote: a formula only if it reads as one
            try:
                if is_literal(parse(text)):
                    raise CalcError("a plain value")
            except CalcError:
                v = self.stored(a)
                self.memo[id(a)] = v
                return v
        item = Item("formula", a, self.owner(a), text, severity="error" if self.computed(a) else "warning")
        self.items[id(a)] = item
        self.result.items.append(item)
        self.busy.append(a)
        try:
            if getattr(a, "override", None) is not None:
                raise CalcError(f"'{a.get('Name')}' is calculated by its class (= {text}); it cannot be set here. "
                                f"Set its inputs, or give it a formula of its own")
            tree = parse(text)
            v = self.eval(tree, self.owner(a), a)
            v = self.fit(a, v)
            item.value = v
        except CalcError as e:
            item.error = item.error or e.msg
            item.pos = e.pos
            item.value = v = Missing("error")
        finally:
            self.busy.pop()
        self.memo[id(a)] = v
        self.finish(a, item, v)
        return v

    def finish(self, a: Node, item: Item, v):
        stored = value_node(a)
        if self.computed(a):
            if not self.write:
                return
            if isinstance(v, Missing):
                if stored is not None:
                    a.children.remove(stored)
                return
            from .expand import set_value
            text = self.text_of(a, v)
            set_value(a, text)
            return
        # a Formula someone else wrote (XML from another tool, or written out as a nested attribute)
        if isinstance(v, Missing):
            a.formula_fresh = stored is None and item.error is None
            return
        text = self.text_of(a, v, change=False)
        if stored is not None and stored.text == text:
            a.formula_fresh = True
        elif item.error is None:
            old = self.stored(a)
            same = isinstance(old, Q) and isinstance(v, Q) and math.isclose(old.si, v.si, rel_tol=1e-9, abs_tol=1e-12) \
                or (not isinstance(old, (Q, Missing)) and old == v)
            if not same:
                self.result.items.append(Item("stale", a, self.owner(a), item.text, v, severity="warning",
                                              error=f"'{a.get('Name')}' is {show(old)}, but its formula "
                                                    f"({item.text}) gives {show(v)}: the value is out of date"))

    def text_of(self, a: Node, v, change: bool = True) -> str:
        """The Value text for a result, in the attribute's unit and type."""
        dt = a.get("AttributeDataType")
        if isinstance(v, bool):
            if change and getattr(a, "untyped_head", False):
                a.set("AttributeDataType", "xs:boolean", ["Name", "AttributeDataType", "Unit"])
            return "true" if v else "false"
        if isinstance(v, Q):
            x, unit = v.shown()
            if a.get("Unit") is None and unit and change:
                a.set("Unit", unit, ["Name", "AttributeDataType", "Unit"])
            if change and getattr(a, "untyped_head", False):
                a.set("AttributeDataType", "xs:double", ["Name", "AttributeDataType", "Unit"])
                dt = "xs:double"
            if dt in INTEGER:
                return str(int(round(x)))
            return fmt_number(x)
        return str(v)

    def fit(self, a: Node, v):
        """Checks a result against the attribute's unit and type and converts it."""
        if isinstance(v, Missing):
            return v
        if isinstance(v, list):
            raise CalcError(f"the formula gives a list ({show(v)}); use sum(...), count(...), min(...) or max(...)")
        if isinstance(v, Node):
            raise CalcError(f"the formula names the element '{v.get('Name')}', not a value; "
                            f"write one of its attributes, for example {v.get('Name')}.<attribute>")
        dt = a.get("AttributeDataType")
        unit = a.get("Unit")
        typed = not getattr(a, "untyped_head", False) or not self.computed(a)
        if isinstance(v, bool):
            if typed and dt not in ("xs:boolean", None, "xs:string"):
                raise CalcError(f"the formula gives true/false, but '{a.get('Name')}' is {_tn(dt)}")
            return v
        if isinstance(v, str):
            if typed and dt in NUMERIC:
                raise CalcError(f"the formula gives text, but '{a.get('Name')}' is {_tn(dt)}")
            return v
        if typed and dt in ("xs:boolean",):
            raise CalcError(f"the formula gives a number, but '{a.get('Name')}' is {_tn(dt)}")
        if unit is not None:
            try:
                u = U.parse(unit)
            except U.UnitError as e:
                raise CalcError(str(e))
            if u.dim != v.dim:
                raise CalcError(f"unit mismatch: the formula gives {_unit_words(v)}, but '{a.get('Name')}' "
                                f"is in {unit} ({u.describe()})")
            v = Q(v.si, v.dim, unit)
        if typed and dt in INTEGER:
            x, _ = v.shown()
            if abs(x - round(x)) > 1e-9 * max(1, abs(x)):
                raise CalcError(f"the formula gives {show(v)}, but '{a.get('Name')}' is {_tn(dt)}; "
                                f"use round(...) or make it a double")
        return v

    def stored(self, a: Node):
        vn = value_node(a)
        if vn is None or vn.text is None:
            return Missing(f"'{a.get('Name')}' has no value")
        text = vn.text
        dt = a.get("AttributeDataType")
        if dt == "xs:boolean":
            if text.strip() in ("true", "1"):
                return True
            if text.strip() in ("false", "0"):
                return False
            raise CalcError(f"'{a.get('Name')}' is boolean but its value is {text!r}")
        if dt in NUMERIC or (dt in (None, "xs:string") and a.get("Unit") is not None):
            try:
                x = float(text)
            except ValueError:
                raise CalcError(f"'{a.get('Name')}' = {text!r} is not a number") from None
            return self.quantity(x, a.get("Unit"))
        return text

    @staticmethod
    def quantity(x: float, unit: str | None) -> Q:
        if not unit:
            return Q(x)
        try:
            u = U.parse(unit)
        except U.UnitError as e:
            raise CalcError(str(e))
        return Q(x * u.factor, u.dim, unit)

    # -- names
    def lookup(self, name: str, scope: Node, at: Node, pos: int):
        if name == "self":
            return scope
        if name == "parent":
            p = self.element_parent(scope)
            if p is None:
                return self.outside(scope, "'parent'")
            return p
        if name == "children":
            return [c for c in self.kids(scope) if c.tag == "InternalElement"]
        if name == "descendants":
            out = []

            def walk(n):
                for c in self.kids(n):
                    if c.tag == "InternalElement":
                        out.append(c)
                        walk(c)
            walk(scope)
            return out
        n = scope
        while n is not None and n.tag not in ("CAEXFile",):
            hits = [h for h in self.member(n, name) if h is not at]
            if len(hits) > 1:
                raise CalcError(f"'{name}' is ambiguous in {n.get('Name')}", pos)
            if hits:
                return hits[0]
            if n.tag in ("SystemUnitClass", "InstanceHierarchy", "SystemUnitClassLib", "RoleClass", "InterfaceClass"):
                if n.tag in ("SystemUnitClass", "RoleClass", "InterfaceClass"):
                    return Missing(f"'{name}' is not in the class")
                break
            n = self.parent.get(id(n))
        near = _near(name, self.visible(scope))
        hint = f" (did you mean {near}?)" if near else ""
        raise CalcError(f"unknown name '{name}'{hint}", pos)

    def outside(self, scope: Node, what: str):
        if self.in_class(scope) is not None:
            return Missing(f"{what} is outside the class")
        raise CalcError(f"{what}: '{scope.get('Name')}' has no parent element")

    def element_parent(self, n: Node) -> Node | None:
        if n.tag == "Attribute":
            while n is not None and n.tag == "Attribute":
                n = self.parent.get(id(n))
            return n
        p = self.parent.get(id(n))
        if p is None or p.tag not in ("InternalElement", "SystemUnitClass", "ExternalInterface"):
            return None
        return p

    def visible(self, scope: Node) -> list[str]:
        out, n = [], scope
        while n is not None and n.tag != "CAEXFile":
            out += [c.get("Name") for c in self.attrs(n) + self.kids(n) if c.get("Name")]
            n = self.parent.get(id(n))
        return out

    def get(self, obj, name: str, pos: int):
        if isinstance(obj, Missing):
            return obj
        if isinstance(obj, list):
            out = []
            for x in obj:
                if isinstance(x, Node) and self.member(x, name):
                    out.append(self.get(x, name, pos))
            flat = []
            for x in out:
                flat += x if isinstance(x, list) else [x]
            return flat
        if isinstance(obj, Node):
            if name == "parent":
                p = self.element_parent(obj)
                return p if p is not None else self.outside(obj, "'parent'")
            if name in ("children", "descendants"):
                return self.lookup(name, obj, None, pos)
            hits = self.member(obj, name)
            if not hits:
                near = _near(name, [c.get("Name") for c in self.attrs(obj) + self.kids(obj) if c.get("Name")])
                hint = f" (did you mean {near}?)" if near else ""
                raise CalcError(f"'{obj.get('Name')}' has no attribute or element '{name}'{hint}", pos)
            if len(hits) > 1:
                raise CalcError(f"'{obj.get('Name')}.{name}' is ambiguous", pos)
            return hits[0]
        raise CalcError(f"'.{name}' needs an element or attribute on the left, not {show(obj)}", pos)

    def val(self, x, pos: int):
        """A looked-up thing as a value: an attribute gives its value."""
        if isinstance(x, list):
            return [self.val(y, pos) for y in x]
        if isinstance(x, Node) and x.tag == "Attribute":
            try:
                return self.value_of(x)
            except CalcError as e:
                if e.msg.startswith("circular"):
                    raise CalcError(e.msg, pos) from None
                raise
        return x

    # -- expressions
    def eval(self, t, scope: Node, at: Node):
        if isinstance(t, Num):
            return self.quantity(t.value, t.unit)
        if isinstance(t, Str):
            return t.value
        if isinstance(t, Bool):
            return t.value
        if isinstance(t, Name):
            return self.val(self.lookup(t.name, scope, at, t.pos), t.pos)
        if isinstance(t, Attr):
            obj = self.ref(t.obj, scope, at)
            return self.val(self.get(obj, t.name, t.pos), t.pos)
        if isinstance(t, Unary):
            v = self.eval(t.arg, scope, at)
            if isinstance(v, Missing):
                return v
            if t.op == "not":
                return not self.boolean(v, t.pos)
            q = self.number(v, t.pos)
            return Q(-q.si if t.op == "-" else q.si, q.dim, q.unit)
        if isinstance(t, Binary):
            if t.op in ("and", "or"):
                a = self.eval(t.left, scope, at)
                if isinstance(a, Missing):
                    return a
                a = self.boolean(a, t.pos)
                if (t.op == "and" and not a) or (t.op == "or" and a):
                    return a
                b = self.eval(t.right, scope, at)
                return b if isinstance(b, Missing) else self.boolean(b, t.pos)
            a = self.eval(t.left, scope, at)
            b = self.eval(t.right, scope, at)
            if isinstance(a, Missing):
                return a
            if isinstance(b, Missing):
                return b
            return self.arith(t.op, a, b, t.pos)
        if isinstance(t, Compare):
            vals = [self.eval(x, scope, at) for x in t.args]
            for v in vals:
                if isinstance(v, Missing):
                    return v
            ok = True
            for op, a, b in zip(t.ops, vals, vals[1:]):
                ok = ok and self.compare(op, a, b, t.pos)
            return ok
        if isinstance(t, Cond):
            c = self.eval(t.cond, scope, at)
            if isinstance(c, Missing):
                return c
            return self.eval(t.yes if self.boolean(c, t.pos) else t.no, scope, at)
        if isinstance(t, Call):
            return self.call(t, scope, at)
        raise CalcError("cannot evaluate this", getattr(t, "pos", 0))

    def ref(self, t, scope, at):
        """The left side of a dot: an element, attribute or list (not yet a value)."""
        if isinstance(t, Name):
            return self.lookup(t.name, scope, at, t.pos)
        if isinstance(t, Attr):
            return self.get(self.ref(t.obj, scope, at), t.name, t.pos)
        raise CalcError("a dot needs a name on its left", getattr(t, "pos", 0))

    def number(self, v, pos) -> Q:
        if isinstance(v, Q):
            return v
        if isinstance(v, bool):
            raise CalcError("true/false cannot be calculated with", pos)
        if isinstance(v, Node):
            raise CalcError(f"'{v.get('Name')}' is an element, not a value", pos)
        if isinstance(v, list):
            raise CalcError(f"a list ({show(v)}) needs sum(...), count(...), min(...) or max(...)", pos)
        raise CalcError(f"text ({v!r}) cannot be calculated with", pos)

    def boolean(self, v, pos) -> bool:
        if isinstance(v, bool):
            return v
        raise CalcError(f"expected true/false, found {show(v)}", pos)

    def arith(self, op, a, b, pos):
        if op == "+" and isinstance(a, str) and isinstance(b, str):
            return a + b
        a, b = self.number(a, pos), self.number(b, pos)
        if op in ("+", "-", "%"):
            if a.dim != b.dim:
                raise CalcError(f"unit mismatch: cannot {'add' if op == '+' else 'subtract' if op == '-' else 'take the remainder of'} "
                                f"{show(a)} ({_unit_words(a, short=True)}) and {show(b)} ({_unit_words(b, short=True)})", pos)
            unit = a.unit if a.unit == b.unit or b.unit is None else (a.unit or b.unit)
            if a.unit and b.unit and a.unit != b.unit:
                unit = a.unit
            if op == "+":
                return Q(a.si + b.si, a.dim, unit)
            if op == "-":
                return Q(a.si - b.si, a.dim, unit)
            if b.si == 0:
                raise CalcError("remainder of a division by zero", pos)
            return Q(math.fmod(a.si, b.si), a.dim, unit)
        if op == "*":
            unit = a.unit if not b.dim else b.unit if not a.dim else None
            if not a.dim and not b.dim:
                unit = None
            return Q(a.si * b.si, U._mul(a.dim, b.dim), unit)
        if op == "/":
            if b.si == 0:
                raise CalcError("division by zero", pos)
            unit = a.unit if not b.dim else None
            return Q(a.si / b.si, U._mul(a.dim, b.dim, -1), unit)
        if op == "^":
            if b.dim:
                raise CalcError(f"an exponent has no unit (found {show(b)})", pos)
            k = b.si
            if a.dim and not float(k).is_integer():
                raise CalcError(f"{show(a)} can only be raised to a whole power", pos)
            try:
                return Q(a.si ** k, U._mul((), a.dim, k), None if a.dim else a.unit)
            except (OverflowError, ZeroDivisionError):
                raise CalcError("the power is out of range", pos) from None
        raise CalcError(f"unknown operator {op}", pos)

    def compare(self, op, a, b, pos) -> bool:
        if isinstance(a, Q) or isinstance(b, Q):
            a, b = self.number(a, pos), self.number(b, pos)
            if a.dim != b.dim:
                raise CalcError(f"unit mismatch: cannot compare {show(a)} ({_unit_words(a, short=True)}) "
                                f"with {show(b)} ({_unit_words(b, short=True)})", pos)
            x, y = a.si, b.si
            eps = 1e-9 * max(abs(x), abs(y), 1e-300)
            eq = abs(x - y) <= eps
            return {"<": x < y and not eq, "<=": x < y or eq, ">": x > y and not eq, ">=": x > y or eq,
                    "==": eq, "!=": not eq}[op]
        if op in ("==", "!="):
            return (a == b) == (op == "==")
        if isinstance(a, str) and isinstance(b, str):
            return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
        raise CalcError(f"cannot compare {show(a)} with {show(b)}", pos)

    def call(self, t: Call, scope, at):
        fn = t.fn
        args = [self.eval(x, scope, at) for x in t.args]
        if fn in ("sum", "count", "min", "max", "avg"):
            items = []
            for v in args:
                items += v if isinstance(v, list) else [v]
            if fn == "count":
                return Q(float(len(items)))
            for v in items:
                if isinstance(v, Missing):
                    return v
            if not items:
                if fn == "sum":
                    return Q(0.0)
                raise CalcError(f"{fn}() of nothing: no element has this attribute", t.pos)
            qs = [self.number(v, t.pos) for v in items]
            for q in qs[1:]:
                if q.dim != qs[0].dim:
                    raise CalcError(f"unit mismatch in {fn}(): {show(qs[0])} and {show(q)}", t.pos)
            unit = qs[0].unit if all(q.unit == qs[0].unit for q in qs) else None
            if fn == "sum":
                return Q(sum(q.si for q in qs), qs[0].dim, unit)
            if fn == "avg":
                return Q(sum(q.si for q in qs) / len(qs), qs[0].dim, unit)
            pick = min(qs, key=lambda q: q.si) if fn == "min" else max(qs, key=lambda q: q.si)
            return Q(pick.si, pick.dim, unit or pick.unit)
        for v in args:
            if isinstance(v, Missing):
                return v
        if fn in ("abs", "sqrt", "floor", "ceil") and len(args) != 1:
            raise CalcError(f"{fn}() takes one value", t.pos)
        if fn == "round" and len(args) not in (1, 2):
            raise CalcError("round() takes a value and optionally the number of decimals", t.pos)
        q = self.number(args[0], t.pos)
        if fn == "abs":
            return Q(abs(q.si), q.dim, q.unit)
        if fn == "sqrt":
            if q.si < 0:
                raise CalcError("sqrt() of a negative number", t.pos)
            if any(not float(e / 2).is_integer() for _, e in q.dim):
                raise CalcError(f"sqrt() of {show(q)} has no whole unit", t.pos)
            return Q(math.sqrt(q.si), U._mul((), q.dim, 0.5))
        x, unit = q.shown()
        if fn == "round":
            nd = int(self.number(args[1], t.pos).si) if len(args) == 2 else 0
            r = round(x, nd)
        else:
            r = math.floor(x) if fn == "floor" else math.ceil(x)
        f = U.parse(unit).factor if unit else 1
        return Q(r * f, q.dim, unit or None)

    # -- requirements
    def constraint(self, a: Node, c: Node):
        text = requirement_of(c)
        name = c.get("Name") or ""
        if text is not None:
            item = Item("require", a, self.owner(a), text, constraint=c)
            self.result.items.append(item)
            try:
                tree = parse(text)
                ok = self.eval(tree, self.owner(a), None)
                if isinstance(ok, Missing):
                    item.value = ok
                    return
                item.value = self.boolean(ok, 0)
                if not item.value:
                    item.error = f"requirement not met: {text}" + (f" ({name})" if name and name != text else "")
                    item.note = self.explain(tree, self.owner(a))
                    if item.note:
                        item.error += f": {item.note}"
            except CalcError as e:
                item.error = f"requirement {text}: {e.msg}"
            return
        self.ordinal(a, c)

    def explain(self, tree, scope) -> str:
        if not isinstance(tree, Compare):
            return ""
        parts = []
        for x in tree.args:
            try:
                v = self.eval(x, scope, None)
            except CalcError:
                return ""
            if not isinstance(x, Num):
                parts.append(f"{_src(x)} is {show(v)}")
        return ", ".join(parts)

    def ordinal(self, a: Node, c: Node):
        """CAEX's own constraints: OrdinalScaledType (min / max / value), NominalScaledType."""
        kinds = [x for x in c.children if isinstance(x, Node)]
        if len(kinds) != 1 or kinds[0].tag not in ("OrdinalScaledType", "NominalScaledType"):
            return
        k = kinds[0]
        try:
            v = self.value_of(a)
        except CalcError:
            return
        if isinstance(v, Missing):
            return
        name = c.get("Name") or "constraint"
        fails = []
        if k.tag == "OrdinalScaledType":
            for x in k.children:
                if not isinstance(x, Node) or x.text is None:
                    continue
                try:
                    lim = float(x.text)
                except ValueError:
                    continue
                if not isinstance(v, Q):
                    continue
                shown, _ = v.shown() if v.unit else (v.si, None)
                if a.get("Unit"):
                    shown = v.si / U.parse(a.get("Unit")).factor
                if x.tag == "RequiredMaxValue" and shown > lim + 1e-12:
                    fails.append(f"at most {x.text}")
                elif x.tag == "RequiredMinValue" and shown < lim - 1e-12:
                    fails.append(f"at least {x.text}")
                elif x.tag == "RequiredValue" and abs(shown - lim) > 1e-12:
                    fails.append(f"exactly {x.text}")
        else:
            allowed = [x.text for x in k.children if isinstance(x, Node) and x.tag == "RequiredValue" and x.text is not None]
            vn = value_node(a)
            if allowed and vn is not None and vn.text not in allowed:
                fails.append("one of " + ", ".join(repr(s) for s in allowed))
        item = Item("constraint", a, self.owner(a), name, not fails, constraint=c)
        if fails:
            item.error = f"constraint '{name}' not met: '{a.get('Name')}' is {show(v)}, must be {' and '.join(fails)}"
        self.result.items.append(item)


def _src(t) -> str:
    if isinstance(t, Name):
        return t.name
    if isinstance(t, Attr):
        return f"{_src(t.obj)}.{t.name}"
    if isinstance(t, Call):
        return f"{t.fn}(...)"
    return "the left side" if isinstance(t, Binary) else "it"


def _tn(dt) -> str:
    return (dt or "untyped").replace("xs:", "")


def _unit_words(q: Q, short: bool = False) -> str:
    d = U.describe(q.dim)
    if short:
        return d
    unit = q.unit or U.compose(q.dim)
    return f"{d} ({unit})" if unit and d != unit else d


def _near(name: str, options) -> str | None:
    import difflib
    m = difflib.get_close_matches(name, [o for o in options if o], n=1, cutoff=0.7)
    return m[0] if m else None


def evaluate(root: Node, write: bool = True) -> Result:
    """Works out every formula of the model and checks every requirement.

    ``write``: attributes written with a formula in AMLT (``computed``) get their Value (and,
    when the text gave none, their type and unit). Other Formula attributes are compared with
    their stored value: ``formula_fresh`` marks the ones that match, a mismatch is a warning."""
    return Evaluator(root, write).run()
