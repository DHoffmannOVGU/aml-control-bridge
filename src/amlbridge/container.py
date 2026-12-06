"""AutomationML containers (.amlx) and saving model files without collateral changes.

An .amlx file is an OPC package (a ZIP file, IEC 62714-1 and the AutomationML container
whitepaper): ``[Content_Types].xml``, relationships in ``_rels/*.rels``, one root CAEX
document (relationship type ``.../RootDocument``), and any number of further parts:
libraries, other CAEX documents, COLLADA and PLCopen XML files, pictures, PDFs.

amlbridge works on the root document. Everything else in the container is kept: when a
model is written back into an .amlx, only the root document part changes, every other
part keeps its content, name, date and compression.

``write_model`` is also how an existing .aml file is saved: the new content is written in
the layout of the old file (``in_layout_of``, see ``xmlmodel.serialize``), so a file from another tool keeps
its encoding, BOM, line endings and indentation, and a diff shows only the edit.
Writes go to a temporary file first and replace the target in one step.
"""

from __future__ import annotations

import os
import posixpath
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT_REL = "http://schemas.automationml.org/container/relationship/RootDocument"
REL_NAMES = {
    "http://schemas.automationml.org/container/relationship/RootDocument": "root document",
    "http://schemas.automationml.org/container/relationship/Library": "library",
    "http://schemas.automationml.org/container/relationship/AnyContent": "content",
    "http://schemas.automationml.org/container/relationship/Collada": "COLLADA",
    "http://schemas.automationml.org/container/relationship/PLCopenXML": "PLCopen XML",
    "http://schemas.automationml.org/container/relationship/CAEX": "CAEX document",
    "http://schemas.automationml.org/container/relationship/PublicKey": "public key",
    "http://schemas.automationml.org/container/relationship/Signature": "signature",
    "http://schemas.automationml.org/container/relationship/Thumbnail": "thumbnail",
}
RELS_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CONTENT_TYPES = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml" />'
    '<Default Extension="aml" ContentType="model/vnd.automationml+xml" />'
    "</Types>"
)


class ContainerError(ValueError):
    pass


@dataclass
class Part:
    name: str  # path inside the container, without a leading slash
    size: int
    compressed: int
    kind: str = ""  # from the relationship that points to it ("library", "COLLADA", ...)


@dataclass
class Container:
    path: Path
    root: str  # part name of the root CAEX document
    parts: list[Part] = field(default_factory=list)

    @property
    def caex_parts(self) -> list[str]:
        """The CAEX documents in the container other than the root document."""
        return [p.name for p in self.parts if p.name.lower().endswith(".aml") and p.name != self.root]


def is_container(path: Path) -> bool:
    path = Path(path)
    if path.suffix.lower() == ".amlx":
        return True
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"PK\x03\x04"
    except OSError:
        return False


def _rels_targets(z: zipfile.ZipFile, rels_name: str, source_dir: str) -> list[tuple[str, str]]:
    """(type, part name) of every internal relationship in a .rels part."""
    try:
        data = z.read(rels_name)
    except KeyError:
        return []
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ContainerError(f"{rels_name}: {e}") from None
    out = []
    for r in root.iter(f"{RELS_NS}Relationship"):
        if r.get("TargetMode", "Internal") != "Internal":
            continue
        t = r.get("Target", "")
        name = t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join(source_dir, t))
        out.append((r.get("Type", ""), name))
    return out


def open_container(path: Path) -> Container:
    path = Path(path)
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ContainerError(f"{path}: not an AutomationML container (not a ZIP file)") from None
    with z:
        names = {i.filename for i in z.infolist()}
        kinds: dict[str, str] = {}
        root = None
        for rels in sorted(n for n in names if n.endswith(".rels")):
            # _rels/.rels belongs to the package, a/_rels/b.rels to the part a/b
            folder = posixpath.dirname(posixpath.dirname(rels))
            for typ, target in _rels_targets(z, rels, folder):
                kinds.setdefault(target, REL_NAMES.get(typ, typ.rsplit("/", 1)[-1]))
                if typ == ROOT_REL and rels == "_rels/.rels":
                    root = target
        if root is None:
            # no root relationship: accept a container with exactly one CAEX document
            cands = [n for n in names if n.lower().endswith(".aml")]
            if len(cands) != 1:
                raise ContainerError(f"{path}: no root document (no RootDocument relationship in _rels/.rels"
                                     f"{' and ' + str(len(cands)) + ' .aml parts' if cands else ''})")
            root = cands[0]
        if root not in names:
            raise ContainerError(f"{path}: the root document {root} is not in the container")
        parts = [Part(i.filename, i.file_size, i.compress_size, kinds.get(i.filename, ""))
                 for i in z.infolist() if not i.is_dir()]
    return Container(path, root, parts)


def read_part(path: Path, name: str) -> bytes:
    with zipfile.ZipFile(path) as z:
        return z.read(name)


def read_model(path: Path) -> bytes:
    """The CAEX XML of a model file: the file itself, or the root document of an .amlx container."""
    path = Path(path)
    if is_container(path):
        c = open_container(path)
        return read_part(path, c.root)
    return path.read_bytes()


def _atomic_write(path: Path, write) -> None:
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent or "."))
    try:
        with os.fdopen(fd, "wb") as f:
            write(f)
        if path.exists():
            try:
                os.chmod(tmp, path.stat().st_mode & 0o7777)
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def in_layout_of(new: bytes, old: bytes | None) -> bytes:
    """``new`` written in the layout of ``old``; ``new`` itself if that is not possible.

    The result is checked: it must have exactly the content of ``new``.
    """
    if not old:
        return new
    from .amlt.xmlmodel import XmlError, differences, parse, serialize

    try:
        before = parse(old)
    except (XmlError, ValueError):
        return new  # the old file was not well-formed XML: nothing to keep
    doc = parse(new)
    out = serialize(doc, like=before)
    if out == old:
        return old
    if differences(doc, parse(out), limit=1):  # never trade content for layout
        return new
    return out


def write_model(path: Path, data: bytes, keep_layout: bool = True) -> None:
    """Write CAEX XML to an .aml file or into the root document of an .amlx container.

    An existing file keeps its layout (``keep_layout``); an existing container keeps all
    its other parts. A new .amlx gets a minimal package around the document.
    """
    path = Path(path)
    if path.exists() and is_container(path):
        c = open_container(path)
        old = read_part(path, c.root)
        new = in_layout_of(data, old) if keep_layout else data
        if new == old:
            return
        with zipfile.ZipFile(path) as src:
            infos = src.infolist()

            def write(f):
                with zipfile.ZipFile(f, "w") as dst:
                    dst.comment = src.comment
                    for i in infos:
                        body = new if i.filename == c.root else src.read(i)
                        when = i.date_time if i.filename != c.root else time.localtime()[:6]
                        info = zipfile.ZipInfo(i.filename, date_time=when)
                        info.compress_type = i.compress_type
                        info.external_attr = i.external_attr
                        info.create_system = i.create_system
                        info.comment = i.comment
                        dst.writestr(info, body)

            _atomic_write(path, write)
        return
    if path.suffix.lower() == ".amlx":
        root = path.stem + ".aml"
        rels = ('<?xml version="1.0" encoding="utf-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Type="{ROOT_REL}" Target="/{root}" Id="R1" /></Relationships>')

        def write_new(f):
            with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as dst:
                dst.writestr("[Content_Types].xml", CONTENT_TYPES)
                dst.writestr("_rels/.rels", rels)
                dst.writestr(root, data)

        _atomic_write(path, write_new)
        return
    old = path.read_bytes() if path.exists() else None
    new = in_layout_of(data, old) if keep_layout else data
    if new == old:
        return
    _atomic_write(path, lambda f: f.write(new))


def extract(path: Path, folder: Path) -> list[Path]:
    """Unpack every part of a container into ``folder`` (no part may leave it)."""
    folder = Path(folder)
    out = []
    base = folder.resolve()
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            if i.is_dir():
                continue
            target = (folder / i.filename).resolve()
            if base != target and base not in target.parents:
                raise ContainerError(f"{path}: part {i.filename} would be written outside {folder}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(i))
            out.append(target)
    return out
