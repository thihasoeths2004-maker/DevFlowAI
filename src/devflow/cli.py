"""Export project evidence as JSON without calling a model."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from devflow.projects.context_service import collect_project_context


def make_unicode_safe(value: Any) -> Any:
    """Replace invalid Unicode surrogate characters recursively."""

    if isinstance(value, str):
        return "".join(
            "\ufffd" if 0xD800 <= ord(char) <= 0xDFFF else char for char in value
        )

    if isinstance(value, dict):
        return {key: make_unicode_safe(item) for key, item in value.items()}

    if isinstance(value, list):
        return [make_unicode_safe(item) for item in value]

    if isinstance(value, tuple):
        return tuple(make_unicode_safe(item) for item in value)

    return value


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect DevFlow project evidence without calling a model."
    )
    parser.add_argument(
        "--prompt", required=True, help="Requirement or investigation question."
    )
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument(
        "--source-root", type=Path, help="Trusted source root containing the workspace."
    )
    parser.add_argument("--code-index", type=Path, help="Optional Roslyn code index.")
    parser.add_argument("--context-budget", type=int, default=50_000)
    parser.add_argument(
        "--context-file",
        type=Path,
        help="Write evidence to a new JSON file; otherwise use stdout.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_arguments()
    try:
        report = collect_project_context(
            args.workspace,
            args.prompt,
            source_root=args.source_root,
            character_budget=args.context_budget,
            code_index_path=args.code_index,
        )
        report = make_unicode_safe(report)
        if args.context_file is not None:
            with args.context_file.open("x", encoding="utf-8") as output:
                json.dump(report, output, ensure_ascii=True)
        else:
            print(json.dumps(report, ensure_ascii=True))
    except (OSError, ValueError) as exc:
        print(f"Could not collect project evidence: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
