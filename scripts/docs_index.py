#!/usr/bin/env python3
"""Render the per-backend index in ``docs/backends/README.md`` and its English twin.

A guarded reader's gate and key shapes are read off its class, so the index cannot disagree
with the code; every other backend's are read back from its own doc's two pinned lines, so the
index cannot disagree with the docs either.
"""

from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from litcli import config  # noqa: E402
from litcli.backends._gated import GatedBackend  # noqa: E402

DOCS = ROOT / "docs" / "backends"
HEADING = "# Backend reference (index)"
SIBLING = {"README.md": "[English](README.en.md)", "README.en.md": "[中文](README.md)"}
NO_GATE = ("none", "—")
#: The only values a ``Gate:`` line may carry.
GATES = frozenset({"cf", "waf", "anubis", "altcha", "ddos-guard", "browser", "none"})
HEADER = ["| Backend | Gate | Key | Capability |", "|---|---|---|---|"]
#: The cookie caveat sits above the table in the reader's language: the table itself cannot carry it.
NOTES = {
    "README.md": [
        "清关 cookie 多是 HttpOnly，手抄 `Cookie:` 头会漏掉它们；从浏览器扩展或 `curl` 导出 Netscape "
        "`cookies.txt` 指给 `cookie_file`（`#HttpOnly_` 行会被读）。",
        "`cookie` 与 `user_agent` 须成对给：清关凭据绑定 UA 与出口 IP。",
    ],
    "README.en.md": [
        "Clearance cookies are usually HttpOnly, so a hand-copied `Cookie:` header loses them; export a "
        "Netscape `cookies.txt` and point `cookie_file` at it (`#HttpOnly_` lines are read).",
        "`cookie` and `user_agent` must be set as a pair: clearance is bound to the UA and the egress IP.",
    ],
}


def doc_link(name: str, backend: str) -> str:
    """The per-backend doc in the index's own language."""
    return f"{backend}.en.md" if name == "README.en.md" else f"{backend}.md"


def _pinned(path: pathlib.Path) -> tuple[str, str] | None:
    """A doc's two pinned lines, or ``None`` when either is missing or malformed."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) < 2 or not lines[0].startswith("Gate: ") or not lines[1].startswith("Key: "):
        return None
    gate, key = lines[0].removeprefix("Gate: ").strip(), lines[1].removeprefix("Key: ").strip()
    return (gate, key) if gate in GATES and key else None


def facts(name: str, index: str = "README.md") -> tuple[str, str]:
    """The Gate and Key of one backend, read in the index's own language.

    A guarded reader's class wins (a doc cannot disagree with the code); anything else is read
    back from its own doc's two pinned lines — the ``.en.md`` twin for the English index, so a
    wording fix there is not thrown away on the next ``--write``. A doc not written yet, or
    malformed, reads as "no gate" so the index stays renderable while the tree is filled in.
    """
    cls = config._registry()[name]
    if issubclass(cls, GatedBackend):
        return cls.GATE_KIND, cls.KEY_FORMS
    path = DOCS / doc_link(index, name)
    return (_pinned(path) if path.is_file() else None) or NO_GATE


def rows(index: str = "README.md") -> list[str]:
    """One markdown table row per registry entry, in registry order, after the header pair."""
    out = list(HEADER)
    for name, cls in config._registry().items():
        gate, key = facts(name, index)
        # ``capabilities`` is a property and none of its getters reads ``self``, so read it off
        # the class instead of instantiating the backend.
        capability = ",".join(sorted(cls.capabilities.fget(None)))
        out.append(f"| [`{name}`]({doc_link(index, name)}) | {gate} | `{key}` | {capability} |")
    return out


def render(name: str) -> str:
    return "\n".join([HEADING, "", SIBLING[name], "", *NOTES[name], "", *rows(name), ""])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true",
                        help="rewrite docs/backends/README.md and README.en.md")
    args = parser.parse_args(argv)
    if args.write:
        DOCS.mkdir(parents=True, exist_ok=True)
        for name in SIBLING:
            (DOCS / name).write_text(render(name), encoding="utf-8")
    else:
        print("\n".join(rows()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
