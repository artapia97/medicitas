"""Print surviving mutants from a cosmic-ray dump (JSON-lines).

Each line of the dump is a JSON array of two elements:

    [ {"job_id": ..., "mutations": [{...}]},
      {"worker_outcome": ..., "test_outcome": "killed"|"survived"|..., ...} ]

Note on start_pos: cosmic-ray reports [line, column] with the line
1-indexed and the column 0-indexed. No offset needed.
"""
from __future__ import annotations

import json
import sys
from collections import Counter


def _iter_mutations(block) -> list[dict]:
    if not isinstance(block, dict):
        return []
    raw = block.get("mutations")
    if not isinstance(raw, list):
        return []
    return [m for m in raw if isinstance(m, dict)]


def _format_mutation(m: dict) -> str:
    path = m.get("module_path", "?")
    start = m.get("start_pos") or []
    line = start[0] if start and isinstance(start[0], int) else "?"
    operator = m.get("operator_name", "?")
    occurrence = m.get("occurrence", 0)
    definition = m.get("definition_name")

    parts = [f"{path}:{line}", operator]
    if occurrence:
        parts.append(f"occurrence={occurrence}")
    if definition:
        parts.append(f"in {definition}")
    return " ".join(parts)


def _extract_pair(item):
    if isinstance(item, list) and len(item) == 2:
        return item[0], item[1]
    if isinstance(item, dict):
        return item, item
    return None, None


def main(path: str) -> int:
    outcomes: Counter[str] = Counter()
    survivors: list[dict] = []
    unparseable = 0

    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                item = json.loads(raw)
            except json.JSONDecodeError:
                unparseable += 1
                continue

            mutation_block, result_block = _extract_pair(item)
            if result_block is None:
                unparseable += 1
                continue

            outcome = result_block.get("test_outcome", "unknown")
            mutations = _iter_mutations(mutation_block)
            if not mutations:
                outcomes[outcome] += 1
                continue
            for m in mutations:
                outcomes[outcome] += 1
                if outcome == "survived":
                    survivors.append(m)

    total = sum(outcomes.values())
    print(f"Total mutants: {total}")
    for outcome, count in sorted(outcomes.items()):
        print(f"  {outcome}: {count}")
    if unparseable:
        print(f"  unparseable lines: {unparseable}")

    print()
    print(f"Survivors ({len(survivors)}):")
    for m in survivors:
        print(f"  {_format_mutation(m)}")

    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: mutmut-survivors.py <dump-file>", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))