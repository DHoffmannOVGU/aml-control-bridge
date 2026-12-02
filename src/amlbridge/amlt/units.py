"""Physical units for AMLT calculations.

A unit string as it appears in a CAEX ``Unit`` attribute ("m/s", "kW", "1/min", "kg*m^2",
"N·m", "m/s2") is read into a scale factor and a dimension: exponents of the SI base units.
Symbols that are not known ("pcs", "EUR", "parts") become base units of their own, so
``parts/h`` still divides correctly and adding parts to seconds is still an error.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

BASE = ("m", "kg", "s", "A", "K", "mol", "cd")
NAMES = {"m": "length", "kg": "mass", "s": "time", "A": "current", "K": "temperature",
         "mol": "amount", "cd": "luminous intensity"}

Dim = tuple  # sorted tuple of (base symbol, exponent)


def _d(**exp) -> Dim:
    return tuple(sorted((k, v) for k, v in exp.items() if v))


NONE: Dim = ()

# symbol -> (factor to SI, dimension)
_UNITS: dict[str, tuple[float, Dim]] = {
    "m": (1, _d(m=1)), "g": (1e-3, _d(kg=1)), "s": (1, _d(s=1)), "A": (1, _d(A=1)),
    "K": (1, _d(K=1)), "mol": (1, _d(mol=1)), "cd": (1, _d(cd=1)),
    "N": (1, _d(kg=1, m=1, s=-2)), "J": (1, _d(kg=1, m=2, s=-2)), "W": (1, _d(kg=1, m=2, s=-3)),
    "Pa": (1, _d(kg=1, m=-1, s=-2)), "Hz": (1, _d(s=-1)), "V": (1, _d(kg=1, m=2, s=-3, A=-1)),
    "C": (1, _d(s=1, A=1)), "Ohm": (1, _d(kg=1, m=2, s=-3, A=-2)), "Ω": (1, _d(kg=1, m=2, s=-3, A=-2)),
    "F": (1, _d(kg=-1, m=-2, s=4, A=2)), "Wh": (3600, _d(kg=1, m=2, s=-2)),
    "VA": (1, _d(kg=1, m=2, s=-3)), "var": (1, _d(kg=1, m=2, s=-3)),
    "l": (1e-3, _d(m=3)), "L": (1e-3, _d(m=3)), "bar": (1e5, _d(kg=1, m=-1, s=-2)),
    "t": (1e3, _d(kg=1)),
}
# not combined with prefixes
_PLAIN: dict[str, tuple[float, Dim]] = {
    "min": (60, _d(s=1)), "h": (3600, _d(s=1)), "d": (86400, _d(s=1)),
    "rpm": (1 / 60, _d(s=-1)), "%": (0.01, NONE), "1": (1, NONE),
    "rad": (1, NONE), "deg": (math.pi / 180, NONE), "°": (math.pi / 180, NONE),
    "°C": (1, _d(degC=1)), "degC": (1, _d(degC=1)),
    "in": (0.0254, _d(m=1)), "ft": (0.3048, _d(m=1)), "lb": (0.45359237, _d(kg=1)),
    "kWh": (3.6e6, _d(kg=1, m=2, s=-2)), "Nm": (1, _d(kg=1, m=2, s=-2)),
}
_PREFIX = {"Y": 1e24, "Z": 1e21, "E": 1e18, "P": 1e15, "T": 1e12, "G": 1e9, "M": 1e6, "k": 1e3,
           "h": 1e2, "da": 1e1, "d": 1e-1, "c": 1e-2, "m": 1e-3, "µ": 1e-6, "μ": 1e-6, "u": 1e-6,
           "n": 1e-9, "p": 1e-12}

# Names for derived dimensions, used when a result has no unit of its own.
_NAMED = [("N", _UNITS["N"][1]), ("J", _UNITS["J"][1]), ("W", _UNITS["W"][1]), ("Pa", _UNITS["Pa"][1]),
          ("V", _UNITS["V"][1])]

_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")


class UnitError(ValueError):
    pass


@dataclass(frozen=True)
class Unit:
    factor: float
    dim: Dim
    text: str | None = None   # as written, if it came from a unit string

    def describe(self) -> str:
        return describe(self.dim)


def _symbol(sym: str) -> tuple[float, Dim]:
    if sym in _PLAIN:
        return _PLAIN[sym]
    if sym in _UNITS:
        return _UNITS[sym]
    for p in sorted(_PREFIX, key=len, reverse=True):
        if sym.startswith(p) and sym[len(p):] in _UNITS:
            f, d = _UNITS[sym[len(p):]]
            return _PREFIX[p] * f, d
    return 1, ((sym, 1),)  # unknown: a base unit of its own


def _mul(a: Dim, b: Dim, k: float = 1) -> Dim:
    out = dict(a)
    for s, e in b:
        out[s] = out.get(s, 0) + e * k
    return tuple(sorted((s, (int(e) if float(e).is_integer() else e)) for s, e in out.items() if e))


def parse(text: str) -> Unit:
    """A CAEX unit string -> Unit. An empty string is dimensionless."""
    s = text.strip().translate(_SUP)
    if not s:
        return Unit(1, NONE, text)
    factor, dim = 1.0, NONE
    # tokens: symbols with optional exponent, separated by * · . space or /
    pos, sign = 0, 1
    pat = re.compile(r"\s*([*·.\s/])?\s*([^\s*·/^0-9\-.]+|1)\s*(?:\^?\s*(-?\d+(?:\.\d+)?))?")
    first = True
    while pos < len(s):
        m = pat.match(s, pos)
        if not m or m.end() == pos:
            raise UnitError(f"cannot read the unit {text!r}")
        sep, sym, exp = m.groups()
        if sep == "/":
            sign = -1
        elif sep is None and not first:
            raise UnitError(f"cannot read the unit {text!r}")
        elif sep is not None and sep != "/":
            pass  # a product keeps the side of the slash it is on
        f, d = _symbol(sym)
        e = float(exp) if exp else 1.0
        e *= sign
        factor *= f ** e
        dim = _mul(dim, d, e)
        pos, first = m.end(), False
    return Unit(factor, dim, text)


_KINDS = {_d(m=1, s=-1): "speed", _d(m=1, s=-2): "acceleration", _d(kg=1, m=2, s=-3): "power",
          _d(kg=1, m=2, s=-2): "energy", _d(kg=1, m=1, s=-2): "force", _d(kg=1, m=-1, s=-2): "pressure",
          _d(s=-1): "frequency", _d(m=2): "area", _d(m=3): "volume", _d(kg=1, m=-3): "density",
          _d(m=3, s=-1): "flow", _d(kg=1, s=-1): "mass flow", _d(kg=1, m=2, s=-3, A=-1): "voltage"}


def describe(dim: Dim) -> str:
    if not dim:
        return "no unit"
    if dim in _KINDS:
        return _KINDS[dim]
    if len(dim) == 1 and dim[0][1] == 1 and dim[0][0] in NAMES:
        return NAMES[dim[0][0]]
    return compose(dim)


def compose(dim: Dim) -> str:
    """A unit string for a dimension, in SI base units (or a named derived unit)."""
    if not dim:
        return ""
    for name, d in _NAMED:
        if d == dim:
            return name
    num = [(s, e) for s, e in dim if e > 0]
    den = [(s, -e) for s, e in dim if e < 0]

    def part(xs):
        shown = [({"degC": "°C"}.get(s, s), e) for s, e in xs]
        return "*".join(s if e == 1 else f"{s}^{e:g}" for s, e in shown)

    order = {b: i for i, b in enumerate(("kg", "m", "s", "A", "K", "mol", "cd"))}
    num.sort(key=lambda x: order.get(x[0], 99))
    den.sort(key=lambda x: order.get(x[0], 99))
    if not num:
        return "1/" + part(den)
    return part(num) + ("/" + part(den) if den else "")


def mul(a: Unit, b: Unit) -> Unit:
    return Unit(a.factor * b.factor, _mul(a.dim, b.dim))


def div(a: Unit, b: Unit) -> Unit:
    return Unit(a.factor / b.factor, _mul(a.dim, b.dim, -1))


def power(a: Unit, k: float) -> Unit:
    return Unit(a.factor ** k, _mul(NONE, a.dim, k))
