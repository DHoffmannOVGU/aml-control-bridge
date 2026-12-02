"""Control pack: AR APC 1.4.0 baselines to control projects (4diac / IEC 61499 and
PLCopen XML / IEC 61131-3 on truST).

This is the first domain pack on top of the domain-neutral amlbridge core; see
``amlbridge.packs`` for how packs plug in.
"""

__version__ = "0.1.0"
PLAN_VERSION = "0.1.0"


def _libraries():
    from importlib import resources

    return [resources.files(__name__).joinpath("baseline", "APCBridgeExt_0.1.0.aml")]


def _add_commands(sub):
    from .cli import add_commands

    add_commands(sub)


def _pack():
    from amlbridge.packs import Pack

    return Pack(
        name="control",
        title="Control (AR APC 1.4.0 -> 4diac FORTE, PLCopen XML / truST)",
        version=__version__,
        add_commands=_add_commands,
        libraries=_libraries,
    )


PACK = _pack()
