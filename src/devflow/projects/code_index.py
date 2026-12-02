
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from devflow.projects.inspector import ProjectInspector

class CodeIndexError(Exception):
    """Raised when the Roslyn code index cannot be loaded or queried."""

class CodeIndexService:
    """
    Loads and queries a Roslyn-generated code index.

    The index is loaded once. Queries operate against in-memory indexes
    and return bounded results rather than exposing the complete JSON
    document to an AI model.
    """

    MAX_SEARCH_RESULTS = 50
    MAX_REFERENCE_RESULTS = 100
    MAX_FILE_LINES = 160
    MAX_FILE_CHARACTERS = 12_000

    TOKEN_PATTERN = re.compile(r"c\+\+|c#|f#|[a-z0-9]+", re.IGNORECASE)

    def __init__(
        self,
        index_path: str | Path,
        expected_workspace: str | Path | None = None,
    ) -> None:
        self.index_path = Path(index_path).expanduser().resolve()

        if not self.index_path.is_file():
            raise FileNotFoundError(
                f"Code index not found: {self.index_path}"
            )

        self._inspector = ProjectInspector()

        self.workspace_path: Path
        self.allowed_root: Path

        self.languages: list[Any] = []
        self.files_analyzed = 0
        self.warnings: list[str] = []
        self.dependency_injection: dict[str, Any] = {}

        self.symbols: dict[str, dict[str, Any]] = {}
        self.relationships: list[dict[str, Any]] = []

        self._symbols_by_name: dict[str, list[str]] = defaultdict(list)
        self._symbols_by_qualified_name: dict[str, list[str]] = defaultdict(list)
        self._symbols_by_file: dict[str, list[str]] = defaultdict(list)

        self._relationships_by_target: dict[str, list[int]] = defaultdict(list)
        self._relationships_by_source: dict[str, list[int]] = defaultdict(list)

        self._indexed_files: set[str] = set()

        self._load(expected_workspace)

    # ---------------------------------------------------------
    # Loading
    # ---------------------------------------------------------

    def _load(
        self,
        expected_workspace: str | Path | None,
    ) -> None:
        """Load the Roslyn JSON and construct local query indexes."""

        try:
            with self.index_path.open(
                "r",
                encoding="utf-8",
            ) as file:
                data = json.load(file)

        except (OSError, json.JSONDecodeError) as exc:
            raise CodeIndexError(
                f"Could not load Roslyn index: {exc}"
            ) from exc

        if not isinstance(data, dict):
            raise CodeIndexError(
                "Roslyn index root must be a JSON object."
            )

        raw_workspace = data.get("workspace_path")

        if not isinstance(raw_workspace, str) or not raw_workspace:
            raise CodeIndexError(
                "Roslyn index does not contain a valid workspace_path."
            )

        self.workspace_path = Path(raw_workspace).expanduser().resolve()

        if expected_workspace is not None:
            expected = Path(expected_workspace).expanduser().resolve()

            if expected != self.workspace_path:
                raise CodeIndexError(
                    "Roslyn index workspace does not match the requested "
                    f"workspace. Expected '{expected}', "
                    f"but index contains '{self.workspace_path}'."
                )

        if not self.workspace_path.is_dir():
            raise CodeIndexError(
                f"Roslyn workspace does not exist: {self.workspace_path}"
            )

        # ProjectLens has projects in sibling directories.
        # The solution directory's parent is therefore the repository root.
        self.allowed_root = self.workspace_path.parent.resolve()

        self.languages = data.get("languages", [])
        self.files_analyzed = int(data.get("files_analyzed", 0))
        self.warnings = list(data.get("warnings", []))

        raw_di = data.get("dependency_injection", {})
        self.dependency_injection = (
            raw_di if isinstance(raw_di, dict) else {}
        )

        raw_symbols = data.get("symbols", [])
        raw_relationships = data.get("relationships", [])

        if not isinstance(raw_symbols, list):
            raise CodeIndexError("Roslyn symbols must be a JSON array.")

        if not isinstance(raw_relationships, list):
            raise CodeIndexError(
                "Roslyn relationships must be a JSON array."
            )

        self._load_symbols(raw_symbols)
        self._load_relationships(raw_relationships)

    def _load_symbols(
        self,
        raw_symbols: list[Any],
    ) -> None:
        """Load symbols and build lookup indexes."""

        for item in raw_symbols:
            if not isinstance(item, dict):
                continue

            symbol_id = item.get("symbol_id")

            if not isinstance(symbol_id, str) or not symbol_id:
                continue

            symbol = item

            self.symbols[symbol_id] = symbol

            name = self._normalize_text(symbol.get("name"))
            qualified_name = self._normalize_text(
                symbol.get("qualified_name")
            )

            if name:
                self._symbols_by_name[name.lower()].append(symbol_id)

            if qualified_name:
                self._symbols_by_qualified_name[
                 qualified_name.lower()
                 ].append(symbol_id)

            self._register_symbol_file(
                symbol.get("file_path")
            )

            metadata = symbol.get("metadata", {})

            if isinstance(metadata, dict):
                declaration_locations = metadata.get(
                    "declaration_locations",
                    [],
                )

                if isinstance(declaration_locations, list):
                    for location in declaration_locations:
                        if isinstance(location, dict):
                            self._register_symbol_file(
                                location.get("file_path")
                            )

    def _load_relationships(
        self,
        raw_relationships: list[Any],
    ) -> None:
        """Load relationships and build source/target lookup indexes."""

        for item in raw_relationships:
            if not isinstance(item, dict):
                continue

            relationship_index = len(self.relationships)

            self.relationships.append(item)

            source_symbol_id = item.get("source_symbol_id")
            target_symbol_id = item.get("target_symbol_id")

            if isinstance(source_symbol_id, str):
                self._relationships_by_source[
                    source_symbol_id
                ].append(relationship_index)

            if isinstance(target_symbol_id, str):
                self._relationships_by_target[
                    target_symbol_id
                ].append(relationship_index)

            self._register_symbol_file(item.get("source_path"))
            self._register_symbol_file(item.get("target_path"))

    def _register_symbol_file(self, raw_path: Any) -> None:
        """Register an indexed file path if it is safe and valid."""

        if not isinstance(raw_path, str) or not raw_path:
            return

        try:
            resolved = self._resolve_path(raw_path)
        except (ValueError, OSError):
            return

        relative_path = raw_path.replace("\\", "/")

        self._indexed_files.add(relative_path)

        # Also index normalized resolved paths for file lookup.
        self._symbols_by_file[str(resolved).lower()].append(
            raw_path
        )

    # ---------------------------------------------------------
    # Symbol search
    # ---------------------------------------------------------

    def search_code(
        self,
        query: str,
        limit: int = 10,
        kinds: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Search indexed symbols using names, qualified names,
        signatures, and source paths.
        """

        if not query or not query.strip():
            return []

        limit = self._validate_limit(
            limit,
            self.MAX_SEARCH_RESULTS,
        )

        query_text = query.strip().lower()
        query_terms = self._tokenize(query)

        allowed_kinds = (
            {kind.lower() for kind in kinds}
            if kinds
            else None
        )

        results: list[tuple[int, dict[str, Any]]] = []

        for symbol in self.symbols.values():
            kind = str(symbol.get("kind", "")).lower()

            if allowed_kinds and kind not in allowed_kinds:
                continue

            name = self._normalize_text(symbol.get("name"))
            qualified_name = self._normalize_text(
                symbol.get("qualified_name")
            )
            signature = self._normalize_text(
                symbol.get("signature")
            )
            file_path = self._normalize_text(
                symbol.get("file_path")
            )

            searchable_text = " ".join(
                value
                for value in (
                    name,
                    qualified_name,
                    signature,
                    file_path,
                )
                if value
            )

            searchable_lower = searchable_text.lower()
            searchable_terms = self._tokenize(searchable_text)

            score = 0

            if name == query_text:
                score += 100

            if qualified_name == query_text:
                score += 120

            if query_text in qualified_name:
                score += 40

            if query_text in name:
                score += 30

            score += len(
                query_terms.intersection(searchable_terms)
            ) * 10

            if query_text in searchable_lower:
                score += 10

            if score <= 0:
                continue

            results.append(
                (
                    score,
                    self._symbol_summary(symbol),
                )
            )

        results.sort(
            key=lambda item: (
                -item[0],
                item[1].get("qualified_name") or "",
            )
        )

        return [
            result
            for _, result in results[:limit]
        ]

    def find_symbol(
        self,
        name: str,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Find symbols by ID, name, or qualified name."""

        if not name or not name.strip():
            return []

        limit = self._validate_limit(
            limit,
            self.MAX_SEARCH_RESULTS,
        )

        query = name.strip()
        query_lower = query.lower()

        # Exact symbol ID.
        if query in self.symbols:
            return [
                self._symbol_summary(self.symbols[query])
            ]

        # Exact name and qualified name.
        symbol_ids = list(
            dict.fromkeys(
                self._symbols_by_name.get(query_lower, [])
                + self._symbols_by_qualified_name.get(query_lower, [])
            )
        )

        if symbol_ids:
            return [
                self._symbol_summary(self.symbols[symbol_id])
                for symbol_id in symbol_ids[:limit]
            ]

        # Fall back to ranked search.
        return self.search_code(query, limit=limit)

    # ---------------------------------------------------------
    # Relationship queries
    # ---------------------------------------------------------

    def find_references(
        self,
        symbol: str,
        limit: int = 30,
        relationship_kinds: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Find relationships targeting a symbol.

        Accepts a symbol ID, name, or qualified name.
        """

        if not symbol or not symbol.strip():
            return []

        limit = self._validate_limit(
            limit,
            self.MAX_REFERENCE_RESULTS,
        )

        matches = self.find_symbol(symbol, limit=20)

        symbol_ids = {
            item["symbol_id"]
            for item in matches
            if item.get("symbol_id")
        }

        target_names = {
            value.lower()
            for item in matches
            for value in (
                item.get("name"),
                item.get("qualified_name"),
            )
            if isinstance(value, str)
        }

        query_lower = symbol.strip().lower()

        # Also allow direct lookup of unresolved/external targets.
        target_names.add(query_lower)

        allowed_kinds = (
            {kind.lower() for kind in relationship_kinds}
            if relationship_kinds
            else None
        )

        relationship_indices: set[int] = set()

        for symbol_id in symbol_ids:
            relationship_indices.update(
                self._relationships_by_target.get(symbol_id, [])
            )

        results: list[dict[str, Any]] = []

        for index, relationship in enumerate(self.relationships):
            target_name = relationship.get("target_name")

            is_name_match = (
                isinstance(target_name, str)
                and target_name.lower() in target_names
            )

            if index not in relationship_indices and not is_name_match:
                continue

            kind = str(relationship.get("kind", "")).lower()

            if allowed_kinds and kind not in allowed_kinds:
                continue

            results.append(
                self._relationship_summary(relationship)
            )

            if len(results) >= limit:
                break

        return results

    def get_symbol_relationships(
        self,
        symbol_id: str,
        limit: int = 30,
    ) -> dict[str, list[dict[str, Any]]]:
        """Return incoming and outgoing relationships for a symbol."""

        if symbol_id not in self.symbols:
            raise KeyError(f"Symbol not found: {symbol_id}")

        limit = self._validate_limit(
            limit,
            self.MAX_REFERENCE_RESULTS,
        )

        incoming = [
            self._relationship_summary(
                self.relationships[index]
            )
            for index in self._relationships_by_target.get(
                symbol_id,
                [],
            )[:limit]
        ]

        outgoing = [
            self._relationship_summary(
                self.relationships[index]
            )
            for index in self._relationships_by_source.get(
                symbol_id,
                [],
            )[:limit]
        ]

        return {
            "incoming": incoming,
            "outgoing": outgoing,
        }

    # ---------------------------------------------------------
    # Source file reading
    # ---------------------------------------------------------

    def read_file(
        self,
        path: str,
        start_line: int = 1,
        end_line: int | None = None,
    ) -> dict[str, Any]:
        """
        Read a bounded excerpt from a file represented in the index.

        Paths are resolved relative to the Roslyn workspace.
        """

        if not path or not path.strip():
            raise ValueError("A file path is required.")

        if start_line < 1:
            raise ValueError("start_line must be at least 1.")

        if end_line is not None and end_line < start_line:
            raise ValueError(
                "end_line cannot be smaller than start_line."
            )

        requested_path = path.replace("\\", "/")

        if requested_path not in self._indexed_files:
            raise PermissionError(
                "The requested file is not present in the code index."
            )

        resolved_path = self._resolve_path(requested_path)

        relative_to_root = resolved_path.relative_to(
            self.allowed_root
        )

        if self._inspector._is_sensitive(relative_to_root):
            raise PermissionError(
                "Reading sensitive files is not permitted."
            )

        try:
            content = resolved_path.read_text(
                encoding="utf-8",
                errors="replace",
            )

        except OSError as exc:
            raise CodeIndexError(
                f"Could not read source file '{path}': {exc}"
            ) from exc

        all_lines = content.splitlines()

        actual_end = (
            end_line
            if end_line is not None
            else min(
                len(all_lines),
                start_line + self.MAX_FILE_LINES - 1,
            )
        )

        actual_end = min(
            actual_end,
            start_line + self.MAX_FILE_LINES - 1,
            len(all_lines),
        )

        selected_lines = all_lines[
            start_line - 1:actual_end
        ]

        excerpt = "\n".join(selected_lines)

        excerpt = self._inspector._redact_secrets(excerpt)

        truncated = False

        if len(excerpt) > self.MAX_FILE_CHARACTERS:
            excerpt = excerpt[:self.MAX_FILE_CHARACTERS]
            truncated = True

        return {
            "path": requested_path,
            "start_line": start_line,
            "end_line": actual_end,
            "total_lines": len(all_lines),
            "content": excerpt,
            "truncated": truncated,
        }

    # ---------------------------------------------------------
    # Project information
    # ---------------------------------------------------------

    def get_project_structure(self) -> dict[str, Any]:
        """Return a compact overview of the indexed project."""

        symbol_kinds = Counter(
            str(symbol.get("kind", "unknown"))
            for symbol in self.symbols.values()
        )

        relationship_kinds = Counter(
            str(item.get("kind", "unknown"))
            for item in self.relationships
        )

        project_names = sorted(
            {
                metadata.get("project_name")
                for symbol in self.symbols.values()
                if isinstance(
                    metadata := symbol.get("metadata"),
                    dict,
                )
                and isinstance(
                    metadata.get("project_name"),
                    str,
                )
            }
        )

        di = self.dependency_injection

        return {
            "workspace_path": str(self.workspace_path),
            "projects": project_names,
            "languages": self.languages,
            "files_analyzed": self.files_analyzed,
            "indexed_files": len(self._indexed_files),
            "symbol_count": len(self.symbols),
            "symbols_by_kind": dict(symbol_kinds),
            "relationship_count": len(self.relationships),
            "relationships_by_kind": dict(relationship_kinds),
            "dependency_injection": {
                "registration_count": di.get(
                    "registration_count",
                    0,
                ),
                "constructor_dependency_count": di.get(
                    "constructor_dependency_count",
                    0,
                ),
                "missing_dependency_count": di.get(
                    "missing_dependency_count",
                    0,
                ),
                "lifetime_mismatch_count": di.get(
                    "lifetime_mismatch_count",
                    0,
                ),
            },
            "warnings": self.warnings,
        }

    def get_relevant_context(
        self,
        query: str,
        symbol_limit: int = 8,
        reference_limit: int = 20,
    ) -> dict[str, Any]:
        """
        Return bounded semantic evidence relevant to a requirement.

        This is intended for adding compact code intelligence to an
        agent's context. It does not read or send entire source files.
        """

        symbols = self.search_code(
            query,
            limit=symbol_limit,
        )

        references: list[dict[str, Any]] = []
        seen_relationships: set[str] = set()

        for symbol in symbols:
            symbol_id = symbol.get("symbol_id")

            if not symbol_id:
                continue

            relationships = self.get_symbol_relationships(
                symbol_id,
                limit=reference_limit,
            )

            for direction in ("incoming", "outgoing"):
                for relationship in relationships[direction]:
                    relationship_id = relationship.get(
                        "relationship_id"
                    )

                    if (
                        relationship_id
                        and relationship_id in seen_relationships
                    ):
                        continue

                    if relationship_id:
                        seen_relationships.add(relationship_id)

                    references.append({
                        **relationship,
                        "direction": direction,
                    })

                    if len(references) >= reference_limit:
                        break

                if len(references) >= reference_limit:
                    break

            if len(references) >= reference_limit:
                break

        return {
            "query": query,
            "matched_symbols": symbols,
            "relationships": references,
        }

    # ---------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------

    def _resolve_path(self, raw_path: str) -> Path:
        """Resolve an indexed source path within the repository root."""

        candidate_path = Path(raw_path)

        if candidate_path.is_absolute():
            raise ValueError(
                "Absolute paths are not accepted in the code index."
            )

        resolved = (
            self.workspace_path / candidate_path
        ).resolve()

        try:
            resolved.relative_to(self.allowed_root)
        except ValueError as exc:
            raise ValueError(
                f"Indexed path escapes the allowed repository root: "
                f"{raw_path}"
            ) from exc

        return resolved

    @staticmethod
    def _normalize_text(value: Any) -> str:
        if not isinstance(value, str):
            return ""

        return value.strip()

    def _tokenize(self, value: str) -> set[str]:
        value = re.sub(
            r"([a-z0-9])([A-Z])",
            r"\1 \2",
            value,
        )

        return {
            token.lower()
            for token in self.TOKEN_PATTERN.findall(value)
        }

    @staticmethod
    def _validate_limit(
        limit: int,
        maximum: int,
    ) -> int:
        if limit < 1:
            raise ValueError("limit must be at least 1.")

        return min(limit, maximum)

    @staticmethod
    def _symbol_summary(
        symbol: dict[str, Any],
    ) -> dict[str, Any]:
        metadata = symbol.get("metadata", {})

        if not isinstance(metadata, dict):
            metadata = {}

        return {
            "symbol_id": symbol.get("symbol_id"),
            "name": symbol.get("name"),
            "qualified_name": symbol.get("qualified_name"),
            "kind": symbol.get("kind"),
            "file_path": symbol.get("file_path"),
            "start_line": symbol.get("start_line"),
            "end_line": symbol.get("end_line"),
            "signature": symbol.get("signature"),
            "project_name": metadata.get("project_name"),
            "accessibility": metadata.get("accessibility"),
            "declaration_locations": metadata.get(
                "declaration_locations",
                [],
            ),
        }

    @staticmethod
    def _relationship_summary(
        relationship: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "relationship_id": relationship.get("relationship_id"),
            "kind": relationship.get("kind"),
            "source_path": relationship.get("source_path"),
            "source_symbol_id": relationship.get("source_symbol_id"),
            "target_path": relationship.get("target_path"),
            "target_symbol_id": relationship.get("target_symbol_id"),
            "target_name": relationship.get("target_name"),
            "line": relationship.get("line"),
            "resolved": relationship.get("resolved"),
            "metadata": relationship.get("metadata", {}),
        }