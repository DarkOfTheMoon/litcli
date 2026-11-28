"""Shared parsing helpers for the doc-pinning tests (backend docs, AGENTS.md, the two indexes)."""

#: Both Markdown fence markers; a sample table is usually shown in one of them.
_FENCE = ("```", "~~~")


def _fenced(lines):
    """Per line: True while inside a fence, the fence markers themselves included.

    A fence only closes on its own marker, so a ``~~~`` line inside a ``` block does not end it.
    """
    flags = []
    marker = None
    for line in lines:
        stripped = line.lstrip()
        if marker is None:
            marker = next((m for m in _FENCE if stripped.startswith(m)), None)
            flags.append(marker is not None)
        elif stripped.startswith(marker):
            flags.append(True)
            marker = None
        else:
            flags.append(True)
    return flags
