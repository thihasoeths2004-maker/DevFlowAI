import argparse
import asyncio
import json
import os
import sys

from collections import Counter
from pathlib import Path
from typing import Any
from uuid import uuid4

from devflow.agents.builtin import register_builtin_agents
from devflow.agents.registry import AgentRegistry
from devflow.agents.runtime import AgentRuntime
from devflow.core.agent import AgentContext, AgentRequest
from devflow.models.bootstrap import create_model_registry
from devflow.projects.analyzer import ProjectAnalyzer
from devflow.projects.code_index import CodeIndexService
from devflow.projects.context_retriever import ContextRetriever
from devflow.projects.inspector import ProjectInspector

# --------------------------------------------------
# Unicode safety
# --------------------------------------------------

def make_unicode_safe(value: Any) -> Any:
    """Replace invalid Unicode surrogate characters recursively."""

    if isinstance(value, str):
        return "".join(
            "\uFFFD" if 0xD800 <= ord(char) <= 0xDFFF else char
            for char in value
        )

    if isinstance(value, dict):
        return {
            key: make_unicode_safe(item)
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [
            make_unicode_safe(item)
            for item in value
        ]

    if isinstance(value, tuple):
        return tuple(
            make_unicode_safe(item)
            for item in value
        )

    return value

# --------------------------------------------------
# Argument parsing
# --------------------------------------------------

def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Execute a DevFlow AI agent."
    )

    parser.add_argument(
        "--agent-id",
        required=True,
        help="ID of the registered agent to execute.",
    )

    parser.add_argument(
        "--prompt",
        required=True,
        help="User requirement or task for the agent.",
    )

    parser.add_argument(
        "--workspace",
        required=True,
        type=Path,
        help="Path to the target project workspace.",
    )

    parser.add_argument(
        "--context-budget",
        type=int,
        default=50_000,
        help=(
            "Maximum source characters retrieved for one AI request. "
            "This does not limit the size of the local project scan."
        ),
    )

    parser.add_argument(
        "--code-index",
        type=Path,
        default=None,
        help=(
            "Optional path to a Roslyn-generated code index JSON file. "
            "When supplied, semantic code search is used to guide "
            "source retrieval."
        ),
    )

    parser.add_argument(
        "--source-root",
        type=Path,
        help=(
            "Trusted repository root for source inventory and retrieval. "
            "Must contain --workspace. Defaults to --workspace."
        ),
    )

    output_file = parser.add_mutually_exclusive_group()
    output_file.add_argument(
        "--result-file",
        type=Path,
        help="Write the final AgentResult JSON to a new file.",
    )

    output_file.add_argument(
        "--context-file",
        type=Path,
        help="Write project evidence to a new JSON file and exit before calling a model.",
    )

    return parser.parse_args()

# --------------------------------------------------
# Project inventory summary
# --------------------------------------------------

def build_inventory_summary(inventory: Any) -> dict[str, Any]:
    """Build compact inventory metadata for the AI agent."""

    extension_counts = Counter(
        entry.extension or "[no extension]"
        for entry in inventory.files
    )

    category_counts = Counter(
        entry.category
        for entry in inventory.files
    )

    return {
        "total_files_seen": inventory.total_files_seen,
        "eligible_files_count": inventory.eligible_files_count,
        "directories_discovered": len(inventory.directories),
        "file_counts_by_extension": dict(extension_counts),
        "file_counts_by_category": dict(category_counts),
        "skipped_sensitive_files": inventory.skipped_sensitive_files,
        "scan_completed": inventory.scan_completed,
        "warnings": inventory.warnings,
    }

# --------------------------------------------------
# Semantic code index
# --------------------------------------------------

def extract_semantic_file_paths(
    semantic_context: dict[str, Any],
    *,
    workspace: Path,
    source_root: Path,
    inventory_paths: dict[Path, str],
) -> list[str]:
    """
    Extract source paths from matched Roslyn symbols
    and relationships.

    These paths are hints for ContextRetriever. They do not
    independently grant access to files.
    """

    file_paths: set[str] = set()

    def add_path(value: Any) -> None:
        if isinstance(value, str) and value.strip():
            index_path = Path(value.strip().replace("\\", "/"))
            if index_path.anchor and not index_path.is_absolute():
                return

            # Roslyn relative paths are relative to the indexed workspace.
            # Use lexical normalization so a hint never probes the filesystem.
            absolute_path = Path(os.path.abspath(workspace / index_path))
            if not absolute_path.is_relative_to(source_root):
                return

            inventory_path = inventory_paths.get(absolute_path)
            if inventory_path is not None:
                file_paths.add(inventory_path)

    matched_symbols = semantic_context.get(
        "matched_symbols",
        [],
    )

    for symbol in matched_symbols:
        if not isinstance(symbol, dict):
            continue

        add_path(symbol.get("file_path"))

        metadata = symbol.get("metadata") or {}

        if isinstance(metadata, dict):
            declaration_locations = metadata.get(
                "declaration_locations",
                [],
            )

            if isinstance(declaration_locations, list):
                for location in declaration_locations:
                    if isinstance(location, dict):
                        add_path(location.get("file_path"))

    relationships = semantic_context.get(
        "relationships",
        [],
    )

    for relationship in relationships:
        if not isinstance(relationship, dict):
            continue

        add_path(relationship.get("source_path"))
        add_path(relationship.get("target_path"))

    return sorted(file_paths)

def build_semantic_context_summary(
    semantic_context: dict[str, Any],
    semantic_file_paths: list[str],
) -> dict[str, Any]:
    """
    Build compact semantic context for the AI agent.

    The complete code index is never included here.
    """

    return {
        "query": semantic_context.get("query", ""),
        "matched_symbols": semantic_context.get(
            "matched_symbols",
            [],
        ),
        "relationships": semantic_context.get(
            "relationships",
            [],
        ),
        "identified_source_files": semantic_file_paths,
        "matched_symbol_count": len(
            semantic_context.get("matched_symbols", [])
        ),
        "relationship_count": len(
            semantic_context.get("relationships", [])
        ),
    }

# --------------------------------------------------
# Main execution
# --------------------------------------------------

async def main() -> int:
    args = parse_arguments()

    workspace = args.workspace.expanduser().resolve()

    if not workspace.exists() or not workspace.is_dir():
        print(
            f"Invalid workspace directory: {workspace}",
            file=sys.stderr,
        )
        return 1

    source_root = (
        args.source_root.expanduser().resolve()
        if args.source_root is not None
        else workspace
    )

    if not workspace.is_relative_to(source_root):
        print(
            f"Source root must contain the workspace: {source_root}",
            file=sys.stderr,
        )
        return 1

    if args.context_budget <= 0:
        print(
            "Context budget must be greater than zero.",
            file=sys.stderr,
        )
        return 1

    code_index_path = None

    if args.code_index is not None:
        code_index_path = args.code_index.expanduser().resolve()

        if not code_index_path.is_file():
            print(
                f"Code index file not found: {code_index_path}",
                file=sys.stderr,
            )
            return 1

    # ----------------------------------------------
    # 1. Analyze project technologies and structure
    # ----------------------------------------------

    print(
        "Analyzing project technologies and structure...",
        file=sys.stderr,
    )

    project_analysis = ProjectAnalyzer().analyze(workspace)

    print(
        f"Project: {project_analysis.project_name}",
        file=sys.stderr,
    )

    print(
        f"Languages: {', '.join(project_analysis.languages) or 'Unknown'}",
        file=sys.stderr,
    )

    print(
        f"Frameworks: {', '.join(project_analysis.frameworks) or 'None detected'}",
        file=sys.stderr,
    )

    print(
        f"Build tools: {', '.join(project_analysis.build_tools) or 'None detected'}",
        file=sys.stderr,
    )

    print(
        f"Test frameworks: {', '.join(project_analysis.test_frameworks) or 'None detected'}",
        file=sys.stderr,
    )

    # ----------------------------------------------
    # 2. Build complete local project inventory
    # ----------------------------------------------

    print(
        f"\nBuilding local source inventory under {source_root}...",
        file=sys.stderr,
    )

    inspector = ProjectInspector()

    inventory = inspector.build_inventory(source_root)

    print(
        f"Total files discovered: {inventory.total_files_seen}",
        file=sys.stderr,
    )

    print(
        f"Eligible project files: {inventory.eligible_files_count}",
        file=sys.stderr,
    )

    print(
        f"Directories discovered: {len(inventory.directories)}",
        file=sys.stderr,
    )

    print(
        f"Sensitive files skipped: {inventory.skipped_sensitive_files}",
        file=sys.stderr,
    )

    if not inventory.scan_completed:
        print(
            "Warning: Project inventory scan was incomplete.",
            file=sys.stderr,
        )

    # ----------------------------------------------
    # 3. Query optional Roslyn code index
    # ----------------------------------------------

    code_index = None
    semantic_context: dict[str, Any] = {}
    semantic_file_paths: list[str] = []
    semantic_context_summary: dict[str, Any] | None = None
    code_index_status = "not_configured"

    if code_index_path is not None:
        print(
            "\nLoading Roslyn code index...",
            file=sys.stderr,
        )

        try:
            code_index = CodeIndexService(
                index_path=code_index_path,
                expected_workspace=workspace,
            )

            code_index_status = "loaded"

            print(
                f"Indexed workspace: {code_index.workspace_path}",
                file=sys.stderr,
            )

            print(
                f"Indexed files: {code_index.files_analyzed}",
                file=sys.stderr,
            )

            # Search the semantic index using the user's requirement.
            print(
                "\nSearching semantic code index...",
                file=sys.stderr,
            )

            semantic_context = code_index.get_relevant_context(
                query=args.prompt,
                symbol_limit=8,
                reference_limit=20,
            )

            semantic_file_paths = extract_semantic_file_paths(
                semantic_context,
                workspace=workspace,
                source_root=source_root,
                inventory_paths={
                    source_root / entry.path: entry.path
                    for entry in inventory.files
                },
            )

            semantic_context_summary = build_semantic_context_summary(
                semantic_context,
                semantic_file_paths,
            )

            print(
                f"Matched symbols: "
                f"{semantic_context_summary['matched_symbol_count']}",
                file=sys.stderr,
            )

            print(
                f"Related relationships: "
                f"{semantic_context_summary['relationship_count']}",
                file=sys.stderr,
            )

            print(
                f"Semantic paths matched to inventory: {len(semantic_file_paths)}",
                file=sys.stderr,
            )

            if semantic_file_paths:
                print(
                    "\nSemantic source paths:",
                    file=sys.stderr,
                )

                for path in semantic_file_paths:
                    print(
                        f"  - {path}",
                        file=sys.stderr,
                    )

            else:
                print(
                    "No semantic source paths matched the eligible inventory.",
                    file=sys.stderr,
                )

            for warning in code_index.warnings:
                print(
                    f"Code index warning: {warning}",
                    file=sys.stderr,
                )

        except Exception as exc:
            print(
                f"Code index initialization or search failed: {exc}",
                file=sys.stderr,
            )
            return 1

    # ----------------------------------------------
    # 4. Retrieve relevant source context
    # ----------------------------------------------

    print(
        "\nRetrieving requirement-relevant source context...",
        file=sys.stderr,
    )

    context_retriever = ContextRetriever(
        inspector=inspector
    )

    retrieved_context = context_retriever.retrieve(
        workspace=source_root,
        inventory=inventory,
        requirement=args.prompt,
        character_budget=args.context_budget,
        semantic_file_paths=semantic_file_paths,
    )

    print(
        f"Candidate files considered: "
        f"{retrieved_context.candidate_files_considered}",
        file=sys.stderr,
    )

    print(
        f"Files retrieved: {retrieved_context.files_retrieved}",
        file=sys.stderr,
    )

    print(
        f"Characters retrieved: "
        f"{retrieved_context.total_characters:,}",
        file=sys.stderr,
    )

    print(
        f"AI context character budget: "
        f"{retrieved_context.character_budget:,}",
        file=sys.stderr,
    )

    print(
        "\nSelected source files:",
        file=sys.stderr,
    )

    for inspected_file in retrieved_context.selected_files:
        print(
            f"  - {inspected_file.path}",
            file=sys.stderr,
        )

    # ----------------------------------------------
    # 5. Display project and retrieval warnings
    # ----------------------------------------------

    for warning in project_analysis.warnings:
        print(
            f"Analyzer warning: {warning}",
            file=sys.stderr,
        )

    for warning in inventory.warnings:
        print(
            f"Inventory warning: {warning}",
            file=sys.stderr,
        )

    for warning in retrieved_context.warnings:
        print(
            f"Retrieval warning: {warning}",
            file=sys.stderr,
        )

    # ----------------------------------------------
    # 6. Combine project information
    # ----------------------------------------------

    project_info = project_analysis.model_dump(
        mode="json"
    )

    # Compact local inventory summary.
    project_info["project_inventory"] = (
        build_inventory_summary(inventory)
    )

    # Preserve the source_inspection structure expected
    # by the existing RequirementAnalystAgent.
    project_info["source_inspection"] = {
        "source_root": str(source_root),
        "project_tree": inventory.directories[:200],
        "inspected_files": [
            inspected_file.model_dump(mode="json")
            for inspected_file in retrieved_context.selected_files
        ],
        "files_inspected": retrieved_context.files_retrieved,
        "total_characters": retrieved_context.total_characters,
        "skipped_sensitive_files": inventory.skipped_sensitive_files,
        "warnings": retrieved_context.warnings,
        "total_files_available": retrieved_context.total_files_available,
        "candidate_files_considered": (
            retrieved_context.candidate_files_considered
        ),
        "character_budget": retrieved_context.character_budget,
    }

    # Include compact semantic results only.
    # Never include the complete Roslyn JSON index.
    if semantic_context_summary is not None:
        project_info["semantic_code_context"] = (
            semantic_context_summary
        )

    if args.context_file is not None:
        try:
            with args.context_file.open("x", encoding="utf-8") as context_file:
                json.dump(make_unicode_safe(project_info), context_file, ensure_ascii=True)
        except OSError as exc:
            print(f"Could not write project context: {exc}", file=sys.stderr)
            return 1
        return 0

    # ----------------------------------------------
    # 7. Initialize agent registry
    # ----------------------------------------------

    agent_registry = AgentRegistry()

    register_builtin_agents(agent_registry)

    # ----------------------------------------------
    # 8. Initialize model registry
    # ----------------------------------------------

    model_registry = create_model_registry()

    # ----------------------------------------------
    # 9. Initialize agent runtime
    # ----------------------------------------------

    runtime = AgentRuntime(
        agent_registry=agent_registry,
        model_registry=model_registry,
    )

    # ----------------------------------------------
    # 10. Prepare agent request and context
    # ----------------------------------------------

    request = AgentRequest(
        prompt=args.prompt,
    )

    context = AgentContext(
        workspace=workspace,
        run_id=str(uuid4()),
        project_info=project_info,
        metadata={
            "project_analysis_status": "completed",
            "project_inventory_status": (
                "completed"
                if inventory.scan_completed
                else "partial"
            ),
            "project_inventory_file_count": (
                inventory.eligible_files_count
            ),
            "code_index_status": code_index_status,
            "semantic_symbol_count": (
                semantic_context_summary["matched_symbol_count"]
                if semantic_context_summary is not None
                else 0
            ),
            "semantic_relationship_count": (
                semantic_context_summary["relationship_count"]
                if semantic_context_summary is not None
                else 0
            ),
            "semantic_source_path_count": len(
                semantic_file_paths
            ),
            "context_retrieval_status": "completed",
            "retrieved_file_count": (
                retrieved_context.files_retrieved
            ),
            "retrieved_character_count": (
                retrieved_context.total_characters
            ),
            "context_character_budget": (
                retrieved_context.character_budget
            ),
            "context_warnings": retrieved_context.warnings,
        },
    )

    # ----------------------------------------------
    # 11. Execute selected agent
    # ----------------------------------------------

    print(
        f"\nExecuting agent: {args.agent_id}",
        file=sys.stderr,
    )

    result = await runtime.execute(
        agent_id=args.agent_id,
        request=request,
        context=context,
    )

    # ----------------------------------------------
    # 12. Display structured result
    # ----------------------------------------------

    result_data = make_unicode_safe(
        result.model_dump(mode="python")
    )

    if args.result_file is not None:
        try:
            with args.result_file.open("x", encoding="utf-8") as result_file:
                json.dump(result_data, result_file, ensure_ascii=True)
        except OSError as exc:
            print(f"Could not write the agent result: {exc}", file=sys.stderr)
            return 1

    print(
        "\n========== AGENT RESULT ==========",
        file=sys.stderr,
    )

    print(
        result_data.get("summary", ""),
        file=sys.stderr,
    )

    print(
        json.dumps(
            result_data,
            indent=2,
            ensure_ascii=True,
        ),
        file=sys.stderr,
    )

    print(
        "==================================",
        file=sys.stderr,
    )

    if result.status != "succeeded":
        print(
            "Agent execution failed.",
            file=sys.stderr,
        )
        return 1

    print(
        "Agent execution completed successfully.",
        file=sys.stderr,
    )

    return 0

if __name__ == "__main__":
    exit_code = asyncio.run(main())
    raise SystemExit(exit_code)