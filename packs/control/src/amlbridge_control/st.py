"""A small Structured Text (IEC 61131-3) subset: lexer, parser and AST.

The toolchain carries algorithm bodies as opaque text (spec, non-goals). This
parser exists only to

* check that sequence conditions and actions reference declared variables, and
* let the optional FORTE C++ test exporter (``amlbridge.genforte``) compile
  generated function blocks without the 4diac IDE.

Supported: assignments, IF/ELSIF/ELSE/END_IF, expressions with
OR, XOR, AND (&), NOT, comparisons (= <> < <= > >=), + - * / MOD, unary minus,
parentheses, TRUE/FALSE, integer and real literals, typed literals (INT#5),
'strings',
and ``(* comments *)`` / ``// comments``. Anything else raises STSyntaxError,
and callers fall back to treating the text as opaque.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterator, Union

KEYWORDS = {"IF", "THEN", "ELSIF", "ELSE", "END_IF", "AND", "OR", "XOR", "NOT", "MOD", "TRUE", "FALSE"}


class STSyntaxError(ValueError):
    pass


@dataclass(frozen=True)
class Token:
    kind: str  # ident, kw, num, op, end
    text: str
    line: int


_TOKEN_RE = re.compile(
    r"""
    (?P<ws>[ \t\r]+)
  | (?P<nl>\n)
  | (?P<bcomment>\(\*.*?\*\))
  | (?P<lcomment>//[^\n]*)
  | (?P<str>'(?:\$.|[^'$\n])*')
  | (?P<typed>[A-Za-z_][A-Za-z0-9_]*\#[A-Za-z0-9_.+\-]+)
  | (?P<num>\d+\.\d+(?:[eE][+-]?\d+)?|\d+)
  | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>:=|<>|<=|>=|[=<>+\-*/();&])
    """,
    re.VERBOSE | re.DOTALL,
)


def tokenize(text: str) -> list[Token]:
    pos, line, out = 0, 1, []
    while pos < len(text):
        m = _TOKEN_RE.match(text, pos)
        if not m:
            raise STSyntaxError(f"line {line}: unexpected character {text[pos]!r}")
        kind = m.lastgroup
        val = m.group()
        if kind == "nl":
            line += 1
        elif kind in ("bcomment",):
            line += val.count("\n")
        elif kind in ("ws", "lcomment"):
            pass
        elif kind == "ident":
            up = val.upper()
            out.append(Token("kw", up, line) if up in KEYWORDS else Token("ident", val, line))
        elif kind == "typed":
            out.append(Token("num", val, line))
        elif kind == "str":
            out.append(Token("str", val, line))
        else:
            out.append(Token(kind, val, line))
        pos = m.end()
    out.append(Token("end", "", line))
    return out


# ----------------------------------------------------------------------------- AST
@dataclass(frozen=True)
class Var:
    name: str


@dataclass(frozen=True)
class Literal:
    text: str  # TRUE, FALSE, 12, 1.5, INT#5, 'text'

    @property
    def is_bool(self) -> bool:
        return self.text in ("TRUE", "FALSE")


@dataclass(frozen=True)
class Unary:
    op: str  # NOT, -
    operand: "Expr"


@dataclass(frozen=True)
class Binary:
    op: str  # OR XOR AND = <> < <= > >= + - * / MOD
    left: "Expr"
    right: "Expr"


Expr = Union[Var, Literal, Unary, Binary]


@dataclass(frozen=True)
class Assign:
    target: str
    value: Expr
    line: int


@dataclass(frozen=True)
class If:
    branches: tuple[tuple[Expr, tuple["Stmt", ...]], ...]
    orelse: tuple["Stmt", ...]
    line: int


Stmt = Union[Assign, If]


# ----------------------------------------------------------------------------- parser
@dataclass
class _Parser:
    toks: list[Token]
    i: int = 0

    def peek(self) -> Token:
        return self.toks[self.i]

    def take(self) -> Token:
        t = self.toks[self.i]
        self.i += 1
        return t

    def accept(self, kind: str, text: str | None = None) -> Token | None:
        t = self.peek()
        if t.kind == kind and (text is None or t.text == text):
            return self.take()
        return None

    def expect(self, kind: str, text: str | None = None) -> Token:
        t = self.accept(kind, text)
        if t is None:
            got = self.peek()
            raise STSyntaxError(f"line {got.line}: expected {text or kind}, got {got.text or 'end of text'!r}")
        return t

    # statements
    def statements(self, stop: set[str]) -> tuple[Stmt, ...]:
        out: list[Stmt] = []
        while True:
            t = self.peek()
            if t.kind == "end" or (t.kind == "kw" and t.text in stop):
                return tuple(out)
            if self.accept("op", ";"):
                continue
            out.append(self.statement())

    def statement(self) -> Stmt:
        t = self.peek()
        if t.kind == "kw" and t.text == "IF":
            return self.if_stmt()
        if t.kind == "ident":
            name = self.take().text
            self.expect("op", ":=")
            value = self.expr()
            self.expect("op", ";")
            return Assign(name, value, t.line)
        raise STSyntaxError(f"line {t.line}: unsupported statement starting with {t.text!r}")

    def if_stmt(self) -> If:
        line = self.expect("kw", "IF").line
        branches = []
        cond = self.expr()
        self.expect("kw", "THEN")
        body = self.statements({"ELSIF", "ELSE", "END_IF"})
        branches.append((cond, body))
        orelse: tuple[Stmt, ...] = ()
        while True:
            if self.accept("kw", "ELSIF"):
                cond = self.expr()
                self.expect("kw", "THEN")
                branches.append((cond, self.statements({"ELSIF", "ELSE", "END_IF"})))
                continue
            if self.accept("kw", "ELSE"):
                orelse = self.statements({"END_IF"})
            self.expect("kw", "END_IF")
            self.accept("op", ";")
            return If(tuple(branches), orelse, line)

    # expressions, lowest to highest precedence
    def expr(self) -> Expr:
        left = self.xor_expr()
        while self.accept("kw", "OR"):
            left = Binary("OR", left, self.xor_expr())
        return left

    def xor_expr(self) -> Expr:
        left = self.and_expr()
        while self.accept("kw", "XOR"):
            left = Binary("XOR", left, self.and_expr())
        return left

    def and_expr(self) -> Expr:
        left = self.cmp_expr()
        while self.accept("kw", "AND") or self.accept("op", "&"):
            left = Binary("AND", left, self.cmp_expr())
        return left

    def cmp_expr(self) -> Expr:
        left = self.add_expr()
        while True:
            t = self.peek()
            if t.kind == "op" and t.text in ("=", "<>", "<", "<=", ">", ">="):
                self.take()
                left = Binary(t.text, left, self.add_expr())
            else:
                return left

    def add_expr(self) -> Expr:
        left = self.mul_expr()
        while True:
            t = self.peek()
            if t.kind == "op" and t.text in ("+", "-"):
                self.take()
                left = Binary(t.text, left, self.mul_expr())
            else:
                return left

    def mul_expr(self) -> Expr:
        left = self.unary()
        while True:
            t = self.peek()
            if (t.kind == "op" and t.text in ("*", "/")) or (t.kind == "kw" and t.text == "MOD"):
                self.take()
                left = Binary(t.text, left, self.unary())
            else:
                return left

    def unary(self) -> Expr:
        if self.accept("kw", "NOT"):
            return Unary("NOT", self.unary())
        if self.accept("op", "-"):
            return Unary("-", self.unary())
        return self.primary()

    def primary(self) -> Expr:
        t = self.take()
        if t.kind == "op" and t.text == "(":
            e = self.expr()
            self.expect("op", ")")
            return e
        if t.kind == "kw" and t.text in ("TRUE", "FALSE"):
            return Literal(t.text)
        if t.kind in ("num", "str"):
            return Literal(t.text)
        if t.kind == "ident":
            if self.peek().kind == "op" and self.peek().text == "(":
                raise STSyntaxError(f"line {t.line}: function calls are not in the supported subset ({t.text})")
            return Var(t.text)
        raise STSyntaxError(f"line {t.line}: unexpected {t.text or 'end of text'!r}")


def parse_statements(text: str) -> tuple[Stmt, ...]:
    p = _Parser(tokenize(text))
    stmts = p.statements(set())
    p.expect("end")
    return stmts


def parse_expression(text: str) -> Expr:
    p = _Parser(tokenize(text))
    e = p.expr()
    p.expect("end")
    return e


# ----------------------------------------------------------------------------- analysis
def expr_vars(e: Expr) -> Iterator[str]:
    if isinstance(e, Var):
        yield e.name
    elif isinstance(e, Unary):
        yield from expr_vars(e.operand)
    elif isinstance(e, Binary):
        yield from expr_vars(e.left)
        yield from expr_vars(e.right)


@dataclass
class VarUse:
    read: set[str] = field(default_factory=set)
    written: set[str] = field(default_factory=set)


def stmt_vars(stmts: tuple[Stmt, ...], use: VarUse | None = None) -> VarUse:
    use = use or VarUse()
    for s in stmts:
        if isinstance(s, Assign):
            use.written.add(s.target)
            use.read.update(expr_vars(s.value))
        else:
            for cond, body in s.branches:
                use.read.update(expr_vars(cond))
                stmt_vars(body, use)
            stmt_vars(s.orelse, use)
    return use


def undeclared(names: set[str], declared: set[str]) -> list[str]:
    """IEC identifiers are case-insensitive."""
    low = {d.lower() for d in declared}
    return sorted(n for n in names if n.lower() not in low)
