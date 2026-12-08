"""Backend abstract base class with capability annotations.

Multiple backends must handle differing capabilities: Zotero is read/write, arXiv is
read-only. A ``capabilities`` set (read / write / attachment) captures this, and the CLI
checks ``can("write")`` before running add/patch; read-only backends such as arXiv raise
NotSupportedError.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Protocol, runtime_checkable

from ..errors import Unsupported
from ..models import AcademicItem

#: Citation-graph axes, and the method that answers each. A source declares the axes it answers
#: in ``capabilities``; the walk only ever asks a declared one. One table, because the axis name
#: and the method name are two spellings of the same thing.
GRAPH_AXES = {"refs": "references", "citing": "citing", "related": "related"}


@runtime_checkable
class GraphSource(Protocol):
    """What a source must offer to be asked a citation-graph axis.

    The walk needs no more than this: an identity to stamp rows with, a declaration of which
    axes it answers, and those methods. It is structural on purpose — every graph source is
    also a ``Backend`` today, and the protocol is only the part the walk relies on, so a
    mis-declared source is caught as a shape mismatch instead of an ``AttributeError`` deep in
    a hop.
    """

    name: str
    capabilities: set[str]

    def references(self, key: str, limit: int = 5, sort_cited: bool = True) -> list[AcademicItem]:
        ...

    def citing(self, key: str, limit: int = 5, sort_cited: bool = True) -> list[AcademicItem]:
        ...

    def related(self, key: str, limit: int = 5, sort_cited: bool = False) -> list[AcademicItem]:
        ...


def missing_axes(source) -> set[str]:
    """Axes ``source`` declares but has no method for: a broken source, not an empty one.

    A source whose ``capabilities`` is not a real set (a hand-rolled double, a mock) is taken
    at face value — the axis gate needs an iterable, not a specific type.
    """
    caps = getattr(source, "capabilities", None)
    if not isinstance(caps, (set, frozenset)):
        return set()
    return {axis for axis, method in GRAPH_AXES.items()
            if axis in caps and not callable(getattr(source, method, None))}


class NotSupportedError(Unsupported, NotImplementedError):
    """Raised when an unsupported operation is attempted on a given backend.

    Dual-derived so existing ``except NotImplementedError`` sites keep working while the CLI
    and fall-back policy see ``kind = "unsupported"``.
    """

    def __init__(self, op: str, backend: Backend):
        super().__init__(f"[{backend.name}] does not support operation {op} "
                         f"(capabilities={sorted(backend.capabilities)})")


class Backend(ABC):
    """Abstract base class for all academic backends."""

    name: str = ""
    #: Provenance of the copy this backend serves (see :mod:`litcli.provenance`): ``entitled``
    #: for a subscription copy, ``public`` for a mirror; "" when it is metadata only. Not to be
    #: confused with :attr:`capabilities`, which says what operations exist.
    access: str = ""

    @property
    def capabilities(self) -> set[str]:
        """Capability set; subclasses override. Common values: read / write / attachment."""
        return {"read"}

    def can(self, cap: str) -> bool:
        return cap in self.capabilities

    def _require(self, cap: str) -> None:
        if not self.can(cap):
            raise NotSupportedError(cap, self)

    @staticmethod
    def _filters(filters: dict | None) -> dict:
        """Coerce field-filter values to str so ``int`` years don't crash ``.isdigit()``;
        drop None/empty. Returns a fresh dict, never mutates the caller's input.
        Every backend ``search`` normalizes through this to keep a consistent contract
        ("map or fold into free-text, or ignore").
        """
        out: dict = {}
        for k, v in (filters or {}).items():
            if v is None:
                continue
            s = str(v)
            if s:
                out[k] = s
        return out

    @abstractmethod
    def search(self, query: str, limit: int = 10, filters: dict | None = None) -> list[AcademicItem]:
        """Search ``query`` and return normalized items.

        ``filters``: optional field-level predicates (AND-ed), keys are
        title/author/year/container, values str. A backend maps each to its own
        field query; unmappable fields are folded into free text or ignored.
        """

    @abstractmethod
    def get(self, key: str) -> AcademicItem:
        """Fetch a single item."""

    def list_collections(self) -> list[dict]:
        """List collections/folders (only backends that support it)."""
        raise NotSupportedError("list_collections", self)

    def collection_tree(self) -> list[dict]:
        """List full collection nodes with hierarchy (parent/child) (only backends that support it)."""
        raise NotSupportedError("collection_tree", self)

    def collection_items(self, coll_key: str, recursive: bool = True) -> list[AcademicItem]:
        """List items in a collection (optionally including all sub-collections) (only backends that support it)."""
        raise NotSupportedError("collection_items", self)

    def get_attachment(self, key: str) -> bytes:
        """Fetch the main PDF attachment bytes (only backends that support it)."""
        raise NotSupportedError("get_attachment", self)

    def related(self, key: str, limit: int = 5, sort_cited: bool = False) -> list[AcademicItem]:
        """Return works semantically related to ``key`` (citation-graph neighbors; declared ``related``)."""
        raise NotSupportedError("related", self)

    def references(self, key: str, limit: int = 5, sort_cited: bool = True) -> list[AcademicItem]:
        """Return the works ``key`` cites (backward bibliography, ranked by citation count; declared ``refs``)."""
        raise NotSupportedError("references", self)

    def citing(self, key: str, limit: int = 5, sort_cited: bool = True) -> list[AcademicItem]:
        """Return the works that cite ``key`` (forward, ranked by citation count; declared ``citing``)."""
        raise NotSupportedError("citing", self)

    def add(self, item: AcademicItem, collections: list[str] | None = None) -> str:
        """Add an item, returning the new item's key/identifier (only backends that carry 'write').

        ``collections`` files the new item into those collection keys on the way in (backends
        without collections ignore it).
        """
        self._require("write")
        raise NotImplementedError(f"[{self.name}] add not implemented")

    def patch(self, key: str, fields: dict, item: AcademicItem | None = None) -> AcademicItem:
        """Update item fields (only backends that carry 'write').

        ``item`` is the already-read current record when the caller has one, so the backend can
        skip re-reading it for concurrency control.
        """
        self._require("write")
        raise NotImplementedError(f"[{self.name}] patch not implemented")

    def create_collection(self, name: str, parent: str = "") -> str:
        """Create a collection named ``name`` under ``parent``, returning its key
        (only backends that carry 'write' and support collections)."""

        self._require("write")
        raise NotSupportedError("create_collection", self)

    def rename_collection(self, key: str, name: str) -> None:
        """Rename the collection ``key`` (only backends that carry 'write')."""
        self._require("write")
        raise NotSupportedError("rename_collection", self)

    def delete_collection(self, key: str) -> None:
        """Delete the collection ``key`` (only backends that carry 'write')."""
        self._require("write")
        raise NotSupportedError("delete_collection", self)

    def delete(self, key: str) -> None:
        """Delete an item (only backends that carry 'write')."""
        self._require("write")
        raise NotImplementedError(f"[{self.name}] delete not implemented")

    def attach(self, key: str, src: str) -> str:
        """Attach a full-text attachment to an existing item ``key``, returning the attachment key
        (only backends that carry 'write').

        src: a local file path (file:// or absolute path) or a URL. Link mode references it, does
        not copy the content.
        """
        self._require("write")
        raise NotImplementedError(f"[{self.name}] attach not implemented")
