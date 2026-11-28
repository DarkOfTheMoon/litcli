"""Measure the cl100k context cost of the tree and compare it with the budget."""

import argparse
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUDGET = ROOT / "scripts" / "context_budget.toml"

_ENCODING = None


def _enc():
    global _ENCODING
    if _ENCODING is None:
        try:
            import tiktoken
        except ImportError:
            raise SystemExit("context_cost needs tiktoken: python3 -m pip install -e '.[dev]'") from None
        _ENCODING = tiktoken.get_encoding("cl100k_base")
    return _ENCODING


def measure(path: Path) -> int:
    return len(_enc().encode(path.read_text(encoding="utf-8")))


def _files(root: Path, budget: dict) -> Iterator[Path]:
    # Root-level modules count as source too, and so do the scripts: the helpers here are read
    # before a change like any other file, and one that grows unwatched is the same problem.
    patterns = ["litcli/**/*.py", "tests/**/*.py", "scripts/*.py", "*.py", *budget.get("docs", [])]
    seen = set()
    for pattern in patterns:
        for path in root.glob(pattern):
            if path.is_file() and path not in seen:
                seen.add(path)
                yield path


def violations(root: Path, budget: dict) -> list[str]:
    exceptions = budget.get("exceptions", {})
    found = []
    for path in _files(root, budget):
        rel = path.relative_to(root).as_posix()
        if rel in exceptions:
            limit = exceptions[rel]
        elif rel.startswith("tests/"):
            limit = budget["test"]
        elif rel.startswith("docs/"):
            limit = budget["doc"]
        else:
            limit = budget["source"]
        count = measure(path)
        if count > limit:
            found.append(f"{rel}: {count} tokens > {limit}")
    return sorted(found)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", required=True, help="exit 1 on any violation")
    parser.add_argument("--root", type=Path, default=ROOT, help="tree to measure")
    args = parser.parse_args(argv)

    budget = tomllib.loads(BUDGET.read_text(encoding="utf-8"))
    found = violations(args.root, budget)
    if found:
        for message in found:
            print(f"[over budget] {message}", file=sys.stderr)
        return 1
    print(f"all {sum(1 for _ in _files(args.root, budget))} files within budget")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
