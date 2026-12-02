
from __future__ import annotations

import posixpath
import re

from collections import deque
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

from devflow.projects.inspector import ProjectInspector
from devflow.projects.models import (
    InspectedFile,
    ProjectInventory,
    RetrievedContext,
)

class ContextRetriever:
    """
    Retrieves requirement-relevant source excerpts from a project.

    Features:
    - Searches all eligible inventory files locally.
    - Prioritizes implementation files over tests by default.
    - Resolves Python and JavaScript/TypeScript imports.
    - Expands retrieval through discovered dependencies.
    - Uses optional Roslyn semantic file matches.
    - Allocates context across multiple relevant files.
    - Redacts common credentials before returning source excerpts.
    """

    TOKEN_PATTERN = re.compile(
        r"c\+\+|c#|f#|[a-zA-Z][a-zA-Z0-9]*",
        re.IGNORECASE,
    )

    PYTHON_FROM_PATTERN = re.compile(
        r"^\s*from\s+([A-Za-z_][\w.]*)\s+import\s+(.+)"
    )

    PYTHON_IMPORT_PATTERN = re.compile(
        r"^\s*import\s+(.+)"
    )

    TS_MODULE_PATTERN = re.compile(
        r"""(?:\bfrom\s*|\bimport\s*|\brequire\s*\()\s*["']([^"']+)["']"""
    )

    QUALIFIED_MODULE_PATTERN = re.compile(
        r"""["']((?:[A-Za-z_]\w*\.)+[A-Za-z_]\w*)["']"""
    )

    PRIVATE_KEY_BEGIN = re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    )

    PRIVATE_KEY_END = re.compile(
        r"-----END [A-Z ]*PRIVATE KEY-----"
    )

    STOP_WORDS = {
        "a", "an", "and", "are", "as", "at", "be", "by",
        "for", "from", "has", "have", "how", "in", "into",
        "is", "it", "its", "of", "on", "or", "that", "the",
        "their", "this", "to", "use", "using", "with",
        "add", "build", "create", "develop", "implement",
        "make", "need", "please", "support", "want",
        "application", "codebase", "code", "feature",
        "project", "software", "system",
        "analysis", "analyze", "review",
    }

    REQUIREMENT_SYNONYMS = {
        "authentication": {
            "auth", "login", "identity", "signin",
        },
        "authorization": {
            "authz", "permission", "permissions", "role", "access",
        },
        "user": {
            "account", "profile", "member",
        },
        "password": {
            "credential", "credentials",
        },
        "email": {
            "mail",
        },
        "notification": {
            "alert", "message",
        },
        "payment": {
            "billing", "checkout", "transaction",
        },
        "report": {
            "dashboard", "analytics", "export",
        },
        "task": {
            "workitem", "issue",
        },
    }

    TEST_INTENT_PATTERN = re.compile(
        r"\b("
        r"unit tests?|integration tests?|"
        r"test coverage|test suites?|"
        r"testing strategy|test failures?|"
        r"pytest|unittest|jest|vitest"
        r")\b",
        re.IGNORECASE,
    )

    MAX_CAPTURED_LINES_PER_FILE = 160
    MAX_FALLBACK_LINES = 40
    MAX_LINE_CHARACTERS = 1_000
    MAX_READ_CHUNK_CHARACTERS = 64_000

    MAX_EXCERPT_CHARACTERS_PER_FILE = 8_000

    MAX_DEPENDENCY_DEPTH = 2

    CONTEXT_LINES = 1

    # Semantic matches should be preferred over ordinary keyword matches,
    # but should not bypass context-budget allocation.
    SEMANTIC_MATCH_BONUS = 100

    CATEGORY_PRIORITY = {
        "entrypoint": 0,
        "source": 1,
        "manifest": 2,
        "documentation": 3,
        "test": 4,
    }

    TEST_CATEGORY_PRIORITY = {
        "test": 0,
        "source": 1,
        "entrypoint": 2,
        "manifest": 3,
        "documentation": 4,
    }

    def __init__(
        self,
        inspector: ProjectInspector | None = None,
    ) -> None:
        self._inspector = inspector or ProjectInspector()

    # ==================================================
    # PUBLIC API
    # ==================================================

    def retrieve(
        self,
        workspace: str | Path,
        inventory: ProjectInventory,
        requirement: str,
        *,
        character_budget: int,
        semantic_file_paths: Sequence[str] | None = None,
    ) -> RetrievedContext:
        """
        Retrieve relevant source excerpts.

        The complete eligible inventory is searched locally.
        Only selected excerpts are returned within character_budget.

        semantic_file_paths optionally supplies file paths identified
        through semantic code analysis, such as Roslyn.
        """

        if character_budget <= 0:
            raise ValueError(
                "character_budget must be greater than zero."
            )

        root = Path(workspace).expanduser().resolve()

        inventory_root = (
            Path(inventory.workspace_path)
            .expanduser()
            .resolve()
        )

        if root != inventory_root:
            raise ValueError(
                "The inventory workspace does not match the "
                "requested workspace."
            )

        warnings = list(inventory.warnings)

        semantic_paths = self._normalize_semantic_paths(
            semantic_file_paths
        )

        query_terms = self._expand_requirement_terms(
            self._tokenize(requirement)
        )

        test_focused = bool(
            self.TEST_INTENT_PATTERN.search(requirement)
        )

        path_index, python_module_index = (
            self._build_dependency_indexes(inventory)
        )

        candidate_files_considered = 0

        all_candidates: dict[str, dict[str, Any]] = {}

        # --------------------------------------------------
        # 1. Scan every eligible inventory file locally
        # --------------------------------------------------

        for entry in inventory.files:
            absolute_path = self._resolve_inventory_file(
                root,
                entry.path,
            )

            if absolute_path is None:
                warnings.append(
                    f"Skipped unsafe or unavailable path: {entry.path}"
                )
                continue

            candidate_files_considered += 1

            normalized_path = self._normalize_path(entry.path)

            semantic_match = (
                normalized_path in semantic_paths
            )

            path_score = self._score_path(
                entry.path,
                query_terms,
            )

            capture_fallback = (
                entry.category == "documentation"
                or path_score > 0
                or semantic_match
                or not query_terms
            )

            try:
                (
                    content_score,
                    excerpt,
                    redactions_applied,
                    has_matches,
                    truncated,
                    dependencies,
                ) = self._scan_file(
                    absolute_path,
                    query_terms,
                    capture_fallback=capture_fallback,
                    stop_after_fallback=not query_terms,
                )

            except OSError as exc:
                warnings.append(
                    f"Could not inspect {entry.path}: {exc}"
                )
                continue

            semantic_score = (
                self.SEMANTIC_MATCH_BONUS
                if semantic_match
                else 0
            )

            score = (
                path_score * 20
                + content_score
                + self._category_bonus(
                    entry.category,
                    test_focused,
                )
                + semantic_score
            )

            all_candidates[entry.path] = {
                "path": entry.path,
                "category": entry.category,
                "score": score,
                "path_score": path_score,
                "content_score": content_score,
                "semantic_match": semantic_match,
                "semantic_score": semantic_score,
                "excerpt": excerpt,
                "redactions_applied": redactions_applied,
                "truncated": truncated,
                "has_matches": has_matches,
                "dependencies": dependencies,
                "dependency_of": [],
                "dependency_depth": 0,
            }

        # --------------------------------------------------
        # 2. Select initial requirement matches
        # --------------------------------------------------

        direct_candidates = [
            candidate
            for candidate in all_candidates.values()
            if (
                candidate["has_matches"]
                or candidate["path_score"] > 0
                or candidate["semantic_match"]
                or candidate["category"] == "documentation"
            )
        ]

        if not direct_candidates:
            warnings.append(
                "No direct requirement keyword or semantic matches "
                "were found. Using general project-structure priorities."
            )

            direct_candidates = (
                self._build_fallback_candidates(
                    root=root,
                    inventory=inventory,
                    all_candidates=all_candidates,
                    test_focused=test_focused,
                    warnings=warnings,
                )
            )

        # --------------------------------------------------
        # 3. Expand through discovered dependencies
        # --------------------------------------------------

        candidates = self._expand_dependencies(
            root=root,
            initial_candidates=direct_candidates,
            all_candidates=all_candidates,
            path_index=path_index,
            python_module_index=python_module_index,
            query_terms=query_terms,
            test_focused=test_focused,
            warnings=warnings,
        )

        # --------------------------------------------------
        # 4. Rank semantic matches before keyword and dependency matches
        # --------------------------------------------------

        candidates.sort(
            key=lambda candidate: (
                not candidate["semantic_match"],
                -candidate["score"],
                candidate["dependency_depth"],
                self._category_order(
                    candidate["category"],
                    test_focused,
                ),
                candidate["path"].lower(),
            )
        )

        # --------------------------------------------------
        # 5. Allocate context budget across files
        # --------------------------------------------------

        selected_files: list[InspectedFile] = []

        total_characters = 0
        budget_exhausted = False

        if candidates:
            allocation_slots = min(
                len(candidates),
                8,
            )

            per_file_budget = min(
                self.MAX_EXCERPT_CHARACTERS_PER_FILE,
                max(
                    1,
                    character_budget // allocation_slots,
                ),
            )

        else:
            per_file_budget = 0

        for candidate in candidates:
            remaining_budget = (
                character_budget - total_characters
            )

            if remaining_budget <= 0:
                budget_exhausted = True
                break

            excerpt = candidate["excerpt"]

            if not excerpt.strip():
                continue

            relative_path = candidate["path"]

            header = f"File: {relative_path}\n"

            available_budget = min(
                per_file_budget,
                remaining_budget,
            )

            content_budget = available_budget - len(header)

            if content_budget <= 0:
                budget_exhausted = True
                break

            truncated = candidate["truncated"]

            if len(excerpt) > content_budget:
                marker = (
                    "\n[Excerpt truncated to fit the AI context budget.]"
                )

                if content_budget > len(marker):
                    excerpt = (
                        excerpt[:content_budget - len(marker)]
                        + marker
                    )
                else:
                    excerpt = excerpt[:content_budget]

                truncated = True

            content = header + excerpt

            selected_files.append(
                InspectedFile(
                    path=relative_path,
                    content=content,
                    truncated=truncated,
                    redactions_applied=candidate[
                        "redactions_applied"
                    ],
                )
            )

            total_characters += len(content)

        if budget_exhausted or (
            len(selected_files) < len(candidates)
        ):
            warnings.append(
                "Context retrieval stopped after reaching "
                "the caller-provided character budget."
            )

        if not selected_files:
            warnings.append(
                "No usable source excerpts were retrieved."
            )

        return RetrievedContext(
            selected_files=selected_files,
            total_files_available=inventory.eligible_files_count,
            candidate_files_considered=candidate_files_considered,
            files_retrieved=len(selected_files),
            total_characters=total_characters,
            character_budget=character_budget,
            warnings=warnings,
        )

    # ==================================================
    # SEMANTIC PATH NORMALIZATION
    # ==================================================

    @staticmethod
    def _normalize_path(path: str) -> str:
        """
        Normalize paths for comparison with inventory entries.

        Roslyn may emit paths using Windows separators even when
        inventory entries use POSIX separators.
        """

        return PurePosixPath(
            str(path).replace("\\", "/")
        ).as_posix().lstrip("./")

    def _normalize_semantic_paths(
        self,
        paths: Sequence[str] | None,
    ) -> set[str]:
        """
        Normalize semantic paths.

        These paths are only matching hints. They never bypass
        inventory membership or the inventory path security checks.
        """

        normalized: set[str] = set()

        if not paths:
            return normalized

        for path in paths:
            if not isinstance(path, str) or not path.strip():
                continue

            value = self._normalize_path(path.strip())

            relative = PurePosixPath(value)

            if (
                relative.is_absolute()
                or not relative.parts
                or ".." in relative.parts
                or "." in relative.parts
            ):
                continue

            normalized.add(value)

        return normalized

    # ==================================================
    # IMPLEMENTATION-FIRST RANKING
    # ==================================================

    def _category_order(
        self,
        category: str,
        test_focused: bool,
    ) -> int:
        """Return the category ordering for the current request."""

        priorities = (
            self.TEST_CATEGORY_PRIORITY
            if test_focused
            else self.CATEGORY_PRIORITY
        )

        return priorities.get(category, 5)

    def _category_bonus(
        self,
        category: str,
        test_focused: bool,
    ) -> int:
        """Prefer implementation files for architecture requests."""

        priority = self._category_order(
            category,
            test_focused,
        )

        return max(0, 5 - priority) * 5

    # ==================================================
    # DEPENDENCY-AWARE RETRIEVAL
    # ==================================================

    def _expand_dependencies(
        self,
        root: Path,
        initial_candidates: list[dict[str, Any]],
        all_candidates: dict[str, dict[str, Any]],
        path_index: set[str],
        python_module_index: dict[str, str],
        query_terms: set[str],
        test_focused: bool,
        warnings: list[str],
    ) -> list[dict[str, Any]]:
        """
        Follow imports from relevant files to discover related
        implementation files.

        Python module imports and relative JS/TS imports are supported.
        """

        selected: dict[str, dict[str, Any]] = {
            candidate["path"]: candidate
            for candidate in initial_candidates
        }

        queue: deque[tuple[str, int]] = deque()

        for candidate in initial_candidates:
            queue.append(
                (candidate["path"], 0)
            )

        visited_depth: dict[str, int] = {}

        while queue:
            source_path, depth = queue.popleft()

            previous_depth = visited_depth.get(source_path)

            if previous_depth is not None and previous_depth <= depth:
                continue

            visited_depth[source_path] = depth

            if depth >= self.MAX_DEPENDENCY_DEPTH:
                continue

            source_candidate = all_candidates.get(source_path)

            if source_candidate is None:
                source_candidate = selected.get(source_path)

            if source_candidate is None:
                continue

            for dependency in sorted(
                source_candidate["dependencies"]
            ):
                resolved_paths = self._resolve_dependency_paths(
                    source_path=source_path,
                    dependency=dependency,
                    path_index=path_index,
                    python_module_index=python_module_index,
                )

                for target_path in resolved_paths:
                    if target_path == source_path:
                        continue

                    target = all_candidates.get(target_path)

                    if target is None:
                        continue

                    if not target["excerpt"].strip():
                        absolute_path = self._resolve_inventory_file(
                            root,
                            target_path,
                        )

                        if absolute_path is None:
                            continue

                        dependency_terms = (
                            self._dependency_terms(dependency)
                        )

                        search_terms = (
                            query_terms | dependency_terms
                        )

                        try:
                            (
                                content_score,
                                excerpt,
                                redactions_applied,
                                has_matches,
                                truncated,
                                nested_dependencies,
                            ) = self._scan_file(
                                absolute_path,
                                search_terms,
                                capture_fallback=True,
                            )

                        except OSError as exc:
                            warnings.append(
                                f"Could not inspect dependency "
                                f"{target_path}: {exc}"
                            )
                            continue

                        target["content_score"] = content_score
                        target["excerpt"] = excerpt
                        target["redactions_applied"] = (
                            redactions_applied
                        )
                        target["has_matches"] = has_matches
                        target["truncated"] = truncated

                        target["dependencies"].update(
                            nested_dependencies
                        )

                    if not target["excerpt"].strip():
                        continue

                    target["dependency_of"].append(
                        source_path
                    )

                    target["dependency_depth"] = (
                        min(
                            target["dependency_depth"],
                            depth + 1,
                        )
                        if target_path in selected
                        else depth + 1
                    )

                    # Give imported implementation files a ranking boost.
                    target["score"] = max(
                        target["score"],
                        source_candidate["score"] // 2,
                    ) + 20

                    selected[target_path] = target

                    queue.append(
                        (target_path, depth + 1)
                    )

        return list(selected.values())

    def _build_dependency_indexes(
        self,
        inventory: ProjectInventory,
    ) -> tuple[set[str], dict[str, str]]:
        """Build local path and Python module lookup indexes."""

        path_index: set[str] = set()

        python_module_index: dict[str, str] = {}

        for entry in inventory.files:
            relative = PurePosixPath(entry.path)

            path_index.add(relative.as_posix())

            if relative.suffix.lower() not in {
                ".py",
                ".pyi",
            }:
                continue

            parts = list(relative.with_suffix("").parts)

            aliases = [
                parts,
            ]

            if parts and parts[0].lower() in {
                "src",
                "lib",
                "python",
            }:
                aliases.append(parts[1:])

            for alias_parts in aliases:
                if not alias_parts:
                    continue

                if alias_parts[-1] == "__init__":
                    module_parts = alias_parts[:-1]
                else:
                    module_parts = alias_parts

                if not module_parts:
                    continue

                module_name = ".".join(module_parts)

                python_module_index.setdefault(
                    module_name,
                    entry.path,
                )

                python_module_index.setdefault(
                    module_name.lower(),
                    entry.path,
                )

        return path_index, python_module_index

    def _extract_dependencies(
        self,
        line: str,
    ) -> set[str]:
        """Extract supported imports and module references from a line."""

        dependencies: set[str] = set()

        from_match = self.PYTHON_FROM_PATTERN.match(line)

        if from_match:
            module = from_match.group(1)
            imported_names = from_match.group(2)

            dependencies.add(
                f"python:{module}|{imported_names}"
            )

        else:
            import_match = self.PYTHON_IMPORT_PATTERN.match(line)

            if import_match:
                for module_part in import_match.group(1).split(","):
                    module = (
                        module_part.strip()
                        .split(" as ")[0]
                        .strip()
                    )

                    if module and re.match(
                        r"^[A-Za-z_][\w.]*$",
                        module,
                    ):
                        dependencies.add(
                            f"python:{module}|"
                        )

        for match in self.TS_MODULE_PATTERN.finditer(line):
            specifier = match.group(1)

            if specifier.startswith("."):
                dependencies.add(
                    f"relative:{specifier}"
                )

        for match in self.QUALIFIED_MODULE_PATTERN.finditer(line):
            module = match.group(1)

            if not module.startswith("."):
                dependencies.add(
                    f"python:{module}|"
                )

        return dependencies

    def _resolve_dependency_paths(
        self,
        source_path: str,
        dependency: str,
        path_index: set[str],
        python_module_index: dict[str, str],
    ) -> list[str]:
        """Resolve an import to one or more inventory paths."""

        resolved: list[str] = []

        if dependency.startswith("python:"):
            value = dependency[len("python:"):]

            module, _, imported_names = value.partition("|")

            module = module.strip()

            target = (
                python_module_index.get(module)
                or python_module_index.get(module.lower())
            )

            if target:
                resolved.append(target)

            if imported_names.strip():
                for imported in re.findall(
                    r"[A-Za-z_]\w*",
                    imported_names,
                ):
                    child_module = f"{module}.{imported}"

                    child_target = (
                        python_module_index.get(child_module)
                        or python_module_index.get(
                            child_module.lower()
                        )
                    )

                    if child_target:
                        resolved.append(child_target)

            return list(dict.fromkeys(resolved))

        if dependency.startswith("relative:"):
            specifier = dependency[len("relative:"):]

            source_directory = (
                PurePosixPath(source_path).parent.as_posix()
            )

            target_base = posixpath.normpath(
                posixpath.join(
                    source_directory,
                    specifier,
                )
            )

            if (
                target_base == ".."
                or target_base.startswith("../")
                or target_base.startswith("/")
            ):
                return []

            extensions = (
                "",
                ".ts",
                ".tsx",
                ".js",
                ".jsx",
                ".mjs",
                ".cjs",
                ".py",
            )

            for extension in extensions:
                candidate = target_base + extension

                if candidate in path_index:
                    resolved.append(candidate)

            for extension in extensions[1:]:
                candidate = (
                    target_base
                    + "/index"
                    + extension
                )

                if candidate in path_index:
                    resolved.append(candidate)

            return list(dict.fromkeys(resolved))

        return []

    def _dependency_terms(
        self,
        dependency: str,
    ) -> set[str]:
        """Extract useful terms from a dependency reference."""

        value = dependency.split(":", 1)[-1]
        value = value.replace("|", " ")

        return self._expand_requirement_terms(
            self._tokenize(value)
        )

    # ==================================================
    # GENERAL FALLBACK
    # ==================================================

    def _build_fallback_candidates(
        self,
        root: Path,
        inventory: ProjectInventory,
        all_candidates: dict[str, dict[str, Any]],
        test_focused: bool,
        warnings: list[str],
    ) -> list[dict[str, Any]]:
        """Retrieve general project context when there are no matches."""

        entries = sorted(
            inventory.files,
            key=lambda entry: (
                self._category_order(
                    entry.category,
                    test_focused,
                ),
                entry.path.lower(),
            ),
        )

        candidates: list[dict[str, Any]] = []

        for entry in entries:
            candidate = all_candidates.get(entry.path)

            if candidate is None:
                continue

            if candidate["excerpt"].strip():
                candidates.append(candidate)
                continue

            absolute_path = self._resolve_inventory_file(
                root,
                entry.path,
            )

            if absolute_path is None:
                continue

            try:
                (
                    content_score,
                    excerpt,
                    redactions_applied,
                    has_matches,
                    truncated,
                    dependencies,
                ) = self._scan_file(
                    absolute_path,
                    set(),
                    capture_fallback=True,
                    stop_after_fallback=True,
                )

            except OSError as exc:
                warnings.append(
                    f"Could not inspect {entry.path}: {exc}"
                )
                continue

            if not excerpt.strip():
                continue

            candidate.update({
                "content_score": content_score,
                "excerpt": excerpt,
                "redactions_applied": redactions_applied,
                "has_matches": has_matches,
                "truncated": truncated,
                "dependencies": dependencies,
            })

            candidates.append(candidate)

        return candidates

    # ==================================================
    # SAFE INVENTORY PATHS
    # ==================================================

    def _resolve_inventory_file(
        self,
        root: Path,
        relative_path: str,
    ) -> Path | None:
        """Resolve an inventory path without allowing traversal or symlinks."""

        if (
            not relative_path
            or "\\" in relative_path
            or "\x00" in relative_path
        ):
            return None

        relative = PurePosixPath(relative_path)

        if (
            relative.is_absolute()
            or not relative.parts
            or ".." in relative.parts
            or "." in relative.parts
            or ":" in relative.parts[0]
        ):
            return None

        current = root

        for part in relative.parts:
            current = current / part

            if current.is_symlink():
                return None

        try:
            resolved = current.resolve(strict=True)

        except OSError:
            return None

        if root not in resolved.parents:
            return None

        if not resolved.is_file():
            return None

        if self._inspector._is_sensitive(
            Path(*relative.parts)
        ):
            return None

        return resolved

    # ==================================================
    # REQUIREMENT MATCHING
    # ==================================================

    def _tokenize(self, value: str) -> set[str]:
        """Extract searchable terms from requirements and code."""

        value = re.sub(
            r"([a-z0-9])([A-Z])",
            r"\1 \2",
            value,
        )

        tokens = {
            token.lower()
            for token in self.TOKEN_PATTERN.findall(value)
        }

        normalized: set[str] = set()

        for token in tokens:
            if token in self.STOP_WORDS:
                continue

            if token.endswith("ies") and len(token) > 4:
                token = token[:-3] + "y"

            elif (
                token.endswith("s")
                and not token.endswith("ss")
                and len(token) > 3
            ):
                token = token[:-1]

            if len(token) >= 2:
                normalized.add(token)

        return normalized

    def _expand_requirement_terms(
        self,
        terms: set[str],
    ) -> set[str]:
        """Expand common software terminology."""

        expanded = set(terms)

        for canonical, synonyms in self.REQUIREMENT_SYNONYMS.items():
            group = {canonical, *synonyms}

            if expanded.intersection(group):
                expanded.update(group)

        return expanded

    def _score_path(
        self,
        relative_path: str,
        query_terms: set[str],
    ) -> int:
        """Score filename and directory-name matches."""

        path_terms = self._tokenize(
            relative_path.replace("/", " ").replace(".", " ")
        )

        return len(
            path_terms.intersection(query_terms)
        )

    # ==================================================
    # LOCAL SOURCE SCANNING
    # ==================================================

    def _scan_file(
        self,
        file_path: Path,
        query_terms: set[str],
        *,
        capture_fallback: bool,
        stop_after_fallback: bool = False,
    ) -> tuple[int, str, bool, bool, bool, set[str]]:
        """
        Search a file locally, line by line.

        Returns:
            Content score.
            Selected excerpt.
            Whether redactions were applied.
            Whether direct content matches were found.
            Whether captured lines were truncated.
            Discovered dependencies.
        """

        previous_lines: deque[tuple[int, str]] = deque(
            maxlen=self.CONTEXT_LINES
        )

        selected_lines: dict[int, str] = {}
        fallback_lines: dict[int, str] = {}

        dependencies: set[str] = set()

        content_score = 0
        matched = False
        redactions_applied = False
        truncated = False

        after_context_until = 0
        private_key_active = False

        line_number = 0

        with file_path.open(
            "r",
            encoding="utf-8",
            errors="replace",
        ) as file:

            while True:
                original_line = file.readline(
                    self.MAX_READ_CHUNK_CHARACTERS
                )

                if not original_line:
                    break

                line_number += 1

                if "\x00" in original_line:
                    return 0, "", False, False, False, set()

                dependencies.update(
                    self._extract_dependencies(original_line)
                )

                clean_line, private_key_active = (
                    self._sanitize_line(
                        original_line,
                        private_key_active,
                    )
                )

                if clean_line != original_line:
                    redactions_applied = True

                searchable_terms = self._tokenize(
                    original_line
                )

                matches = query_terms.intersection(
                    searchable_terms
                )

                if (
                    capture_fallback
                    and line_number <= self.MAX_FALLBACK_LINES
                ):
                    added = self._add_captured_line(
                        fallback_lines,
                        line_number,
                        clean_line,
                    )

                    if not added:
                        truncated = True

                if line_number <= after_context_until:
                    if not self._add_captured_line(
                        selected_lines,
                        line_number,
                        clean_line,
                    ):
                        truncated = True

                if matches:
                    matched = True

                    content_score += (
                        min(len(matches), 4) * 5
                    )

                    for previous_number, previous_line in previous_lines:
                        if not self._add_captured_line(
                            selected_lines,
                            previous_number,
                            previous_line,
                        ):
                            truncated = True

                    if not self._add_captured_line(
                        selected_lines,
                        line_number,
                        clean_line,
                    ):
                        truncated = True

                    after_context_until = max(
                        after_context_until,
                        line_number + self.CONTEXT_LINES,
                    )

                previous_lines.append(
                    (
                        line_number,
                        clean_line[:self.MAX_LINE_CHARACTERS],
                    )
                )

                if (
                    stop_after_fallback
                    and line_number >= self.MAX_FALLBACK_LINES
                ):
                    break

        if matched:
            chosen_lines = selected_lines
        else:
            chosen_lines = fallback_lines

        excerpt = "\n".join(
            f"L{number}: {content}"
            for number, content in sorted(chosen_lines.items())
        )

        return (
            min(content_score, 500),
            excerpt,
            redactions_applied,
            matched,
            truncated,
            dependencies,
        )

    def _add_captured_line(
        self,
        target: dict[int, str],
        line_number: int,
        content: str,
    ) -> bool:
        """Add one bounded, sanitized line to an excerpt."""

        if line_number in target:
            return True

        if len(target) >= self.MAX_CAPTURED_LINES_PER_FILE:
            return False

        target[line_number] = (
            content.rstrip("\r\n")[:self.MAX_LINE_CHARACTERS]
        )

        return True

    # ==================================================
    # SECRET REDACTION
    # ==================================================

    def _sanitize_line(
        self,
        line: str,
        private_key_active: bool,
    ) -> tuple[str, bool]:
        """Redact credentials and multiline private keys."""

        has_begin = bool(
            self.PRIVATE_KEY_BEGIN.search(line)
        )

        has_end = bool(
            self.PRIVATE_KEY_END.search(line)
        )

        if private_key_active or has_begin:
            private_key_active = not has_end

            return (
                "[REDACTED_PRIVATE_KEY]\n",
                private_key_active,
            )

        sanitized = self._inspector._redact_secrets(line)

        return sanitized, private_key_active