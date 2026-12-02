"""PPR pack: product / process / resource models and their flow.

Installs the OpenPPR library of AML Atelier (product, process and resource role classes
with the VDI 3682 interfaces Inputs, Outputs, Resources, Predecessor, Successor) and adds
``amlbridge flow``: it reads the PPR structure of a model into a *flow net* (a published
JSON intermediate) and simulates it. The AML PPR editor extension animates the same net in
its Behaviour view.

The pack needs nothing but the core.
"""

__version__ = "0.1.0"
NET_FORMAT = "amlbridge-ppr-flow"
NET_VERSION = "0.1"


def _libraries():
    from importlib import resources

    folder = resources.files(__name__).joinpath("libraries")
    return [f for f in folder.iterdir() if f.name.endswith((".aml", ".amlt"))]


def _add_commands(sub):
    from .cli import add_commands

    add_commands(sub)


def _pack():
    from amlbridge.packs import Pack

    return Pack(
        name="ppr",
        title="PPR (OpenPPR library, flow simulation of product / process / resource models)",
        version=__version__,
        add_commands=_add_commands,
        libraries=_libraries,
    )


PACK = _pack()
