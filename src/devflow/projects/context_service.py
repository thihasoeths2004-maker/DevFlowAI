"""Shared, read-only project evidence collection for MCP and the CLI."""

import os
from collections import Counter
from pathlib import Path
from typing import Any

from devflow.projects.analyzer import ProjectAnalyzer
from devflow.projects.code_index import CodeIndexService
from devflow.projects.context_retriever import ContextRetriever
from devflow.projects.inspector import ProjectInspector


def build_inventory_summary(inventory: Any) -> dict[str, Any]:
    """Build compact inventory metadata for the AI agent."""

    extension_counts = Counter(
        entry.extension or "[no extension]" for entry in inventory.files
    )

    category_counts = Counter(entry.category for entry in inventory.files)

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
        "matched_symbol_count": len(semantic_context.get("matched_symbols", [])),
        "relationship_count": len(semantic_context.get("relationships", [])),
    }


def collect_project_context(
    workspace: str | Path,
    requirement: str,
    *,
    source_root: str | Path | None = None,
    character_budget: int = 50_000,
    code_index_path: str | Path | None = None,
) -> dict[str, Any]:
    """Collect bounded evidence without initializing agents or model providers."""
    workspace = Path(workspace).expanduser().resolve()
    root = (
        Path(source_root).expanduser().resolve()
        if source_root is not None
        else workspace
    )
    if not workspace.is_dir():
        raise ValueError(f"Invalid workspace directory: {workspace}")
    if not workspace.is_relative_to(root):
        raise ValueError(f"Source root must contain the workspace: {root}")
    if not requirement.strip():
        raise ValueError("A requirement is required.")
    if character_budget <= 0:
        raise ValueError("Context budget must be greater than zero.")

    analysis = ProjectAnalyzer().analyze(workspace)
    inspector = ProjectInspector()
    inventory = inspector.build_inventory(root)
    semantic_paths: list[str] = []
    semantic_summary = None
    if code_index_path is not None:
        index = CodeIndexService(code_index_path, expected_workspace=workspace)
        semantic = index.get_relevant_context(
            requirement, symbol_limit=8, reference_limit=20
        )
        semantic_paths = extract_semantic_file_paths(
            semantic,
            workspace=workspace,
            source_root=root,
            inventory_paths={
                root / entry.path: entry.path for entry in inventory.files
            },
        )
        semantic_summary = build_semantic_context_summary(semantic, semantic_paths)

    retrieved = ContextRetriever(inspector=inspector).retrieve(
        workspace=root,
        inventory=inventory,
        requirement=requirement,
        character_budget=character_budget,
        semantic_file_paths=semantic_paths,
    )
    report = analysis.model_dump(mode="json")
    report["project_inventory"] = build_inventory_summary(inventory)
    report["source_inspection"] = {
        "source_root": str(root),
        "project_tree": inventory.directories[:200],
        "inspected_files": [
            entry.model_dump(mode="json") for entry in retrieved.selected_files
        ],
        "files_inspected": retrieved.files_retrieved,
        "total_characters": retrieved.total_characters,
        "skipped_sensitive_files": inventory.skipped_sensitive_files,
        "warnings": retrieved.warnings,
        "total_files_available": retrieved.total_files_available,
        "candidate_files_considered": retrieved.candidate_files_considered,
        "character_budget": retrieved.character_budget,
    }
    if semantic_summary is not None:
        report["semantic_code_context"] = semantic_summary
        report["warnings"] = [*report.get("warnings", []), *index.warnings]
    return report
