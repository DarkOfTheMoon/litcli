"""Turn the ``<collection>`` argument into exactly one collection key.

Order: an exact key, then a unique bare name, then a unique full path. Anything else — two
collections of the same name, or no match — raises :class:`Ambiguous` so the caller can list the
candidates instead of guessing.
"""
from __future__ import annotations

#: Separator of a collection path in the CLI (``燃烧 / 固体火箭 / 烧蚀``).
SEP = " / "


class Ambiguous(Exception):
    """The spec did not resolve to one collection; ``candidates`` holds the matching keys."""

    def __init__(self, spec: str, candidates: list[str]):
        super().__init__(spec)
        self.spec = spec
        self.candidates = candidates


def path_map(nodes: list[dict]) -> dict[str, str]:
    """``{key: "root / … / name"}`` for every node, for messages and path matching."""
    name = {n["key"]: n["name"] for n in nodes}
    parent = {n["key"]: n["parent"] for n in nodes}
    out = {}
    for key in name:
        parts, cur, seen = [], key, set()
        while cur and cur in name and cur not in seen:
            seen.add(cur)
            parts.insert(0, name[cur])
            cur = parent.get(cur)
        out[key] = SEP.join(parts)
    return out


def _loose(path: str) -> str:
    """A path with the separator's spaces dropped, so ``a/b`` and ``a / b`` compare equal."""
    return SEP.join(part.strip() for part in path.split("/"))


def resolve(nodes: list[dict], spec: str) -> str:
    """The single collection key ``spec`` names; :class:`Ambiguous` otherwise."""
    keys = {n["key"] for n in nodes}
    wanted = spec.strip()
    if wanted in keys:
        return wanted
    by_name = [n["key"] for n in nodes if n["name"] == wanted]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        raise Ambiguous(wanted, by_name)
    paths = path_map(nodes)
    loose = _loose(wanted)
    by_path = [key for key, path in paths.items() if path == wanted or _loose(path) == loose]
    if len(by_path) == 1:
        return by_path[0]
    # Two identically named siblings share a path, so a path match is not proof of one collection.
    raise Ambiguous(wanted, by_path)
