
import os
import re
from pathlib import Path

from devflow.projects.models import (
    InspectedFile,
    ProjectInspection,
    ProjectFileEntry,
    ProjectInventory,
)

class ProjectInspector:
    """Inspects selected source files without modifying the project."""

    IGNORED_DIRECTORIES = {
        ".git",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        "bin",
        "obj",
        "dist",
        "build",
        "target",
        "out",
        "coverage",
        ".next",
        ".nuxt",
        ".gradle",
        ".idea",
        ".vs",
        ".terraform",
        "vendor",
    }

    SOURCE_EXTENSIONS = {
        ".py", ".pyi",
        ".cs", ".vb", ".razor",
        ".js", ".jsx", ".mjs", ".cjs",
        ".ts", ".tsx",
        ".java", ".kt", ".kts",
        ".go", ".rs",
        ".php", ".rb", ".swift",
        ".sql",
    }

    README_NAMES = {
        "readme.md",
        "readme.rst",
        "readme.txt",
    }

    MANIFEST_NAMES = {
        "pyproject.toml",
        "requirements.txt",
        "requirements-dev.txt",
        "setup.py",
        "setup.cfg",
        "pipfile",
        "poetry.lock",
        "pytest.ini",
        "tox.ini",
        "package.json",
        "tsconfig.json",
        "jsconfig.json",
        "cargo.toml",
        "go.mod",
        "go.sum",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "settings.gradle",
        "settings.gradle.kts",
        "composer.json",
        "gemfile",
        "gemfile.lock",
        "pubspec.yaml",
        "cmakelists.txt",
        "makefile",
        "dockerfile",
        "docker-compose.yml",
        "compose.yml",
        "compose.yaml",
        "directory.build.props",
        "directory.build.targets",
    }

    MANIFEST_EXTENSIONS = {
        ".csproj",
        ".fsproj",
        ".vbproj",
        ".sln",
        ".slnx",
        ".props",
        ".targets",
    }

    LANGUAGE_BY_EXTENSION = {
        ".py": "Python",
        ".pyi": "Python",
        ".cs": "C#",
        ".vb": "VB.NET",
        ".razor": "Razor",
        ".js": "JavaScript",
        ".jsx": "JavaScript",
        ".mjs": "JavaScript",
        ".cjs": "JavaScript",
        ".ts": "TypeScript",
        ".tsx": "TypeScript",
        ".java": "Java",
        ".kt": "Kotlin",
        ".kts": "Kotlin",
        ".go": "Go",
        ".rs": "Rust",
        ".php": "PHP",
        ".rb": "Ruby",
        ".swift": "Swift",
        ".sql": "SQL",
    }

    ENTRYPOINT_NAMES = {
        "main.py",
        "app.py",
        "__main__.py",
        "manage.py",
        "wsgi.py",
        "asgi.py",
        "program.cs",
        "startup.cs",
        "program.vb",
        "index.js",
        "index.ts",
        "index.jsx",
        "index.tsx",
        "main.js",
        "main.ts",
        "app.js",
        "app.ts",
        "server.js",
        "server.ts",
        "main.go",
        "main.rs",
        "lib.rs",
    }

    SENSITIVE_NAMES = {
        ".env",
        ".npmrc",
        ".pypirc",
        "credentials",
        "credentials.json",
        "secrets",
        "secrets.json",
        "id_rsa",
        "id_ed25519",
        "known_hosts",
    }

    SENSITIVE_EXTENSIONS = {
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".jks",
        ".keystore",
        ".db",
        ".sqlite",
        ".sqlite3",
    }

    MAX_FILE_BYTES = 32_000
    MAX_FILE_CHARACTERS = 12_000
    MAX_TOTAL_CHARACTERS = 50_000
    MAX_TREE_ENTRIES = 200
    MAX_FILES = 12

    # Ranking limits. These reads are local and are not sent to Copilot.
    MAX_CONTENT_SCAN_BYTES = 8_000
    MAX_CANDIDATES_FOR_CONTENT_SCORING = 300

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

    TOKEN_PATTERN = re.compile(
        r"c\+\+|c#|f#|[a-z0-9]+",
        re.IGNORECASE,
    )

    # Lightweight domain synonyms for common software requirements.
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

    # Redact common credential assignments.
    SECRET_ASSIGNMENT_PATTERN = re.compile(
        r"""(?i)(\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|secret)\b\s*[:=]\s*)(["'])([^"'\r\n]+)(["'])"""
    )

    # Redact common bearer tokens.
    BEARER_PATTERN = re.compile(
        r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"
    )

    # Redact GitHub personal access tokens.
    GITHUB_TOKEN_PATTERN = re.compile(
        r"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"
    )

    PRIVATE_KEY_PATTERN = re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
        re.DOTALL,
    )

    def build_inventory(
        self,
        workspace: str | Path,
    ) -> ProjectInventory:
        """
        Discover all eligible project files without reading their contents.

        This method creates a local metadata inventory. It does not select
        source excerpts or send project data to an AI provider.

        No arbitrary file-count or character limit is applied here.
        """

        root = Path(workspace).expanduser().resolve()

        if not root.exists():
            raise FileNotFoundError(
                f"Project directory does not exist: {root}"
            )

        if not root.is_dir():
            raise NotADirectoryError(
                f"Project path is not a directory: {root}"
            )

        directories: list[str] = []
        files: list[ProjectFileEntry] = []
        warnings: list[str] = []

        total_files_seen = 0
        skipped_sensitive_files = 0
        scan_completed = True

        def record_walk_error(error: OSError) -> None:
            nonlocal scan_completed

            scan_completed = False

            warnings.append(
                f"Could not inspect directory: {error}"
            )

        # Traverse the complete eligible directory tree.
        for current_root, directory_names, filenames in os.walk(
            root,
            followlinks=False,
            onerror=record_walk_error,
        ):
            current_path = Path(current_root)

            # Exclude generated, hidden, and linked directories.
            directory_names[:] = sorted(
                name
                for name in directory_names
                if name.lower() not in self.IGNORED_DIRECTORIES
                and not name.startswith(".")
                and not (current_path / name).is_symlink()
            )

            # Record discovered directories.
            for directory_name in directory_names:
                directory_path = current_path / directory_name

                relative_directory = (
                    directory_path.relative_to(root).as_posix()
                )

                directories.append(
                    f"{relative_directory}/"
                )

            # Examine file metadata only.
            for filename in filenames:
                total_files_seen += 1

                file_path = current_path / filename

                if file_path.is_symlink():
                    continue

                relative_path = file_path.relative_to(root)

                if self._is_sensitive(relative_path):
                    skipped_sensitive_files += 1
                    continue

                category = self._get_file_category(
                    relative_path
                )

                if category is None:
                    continue

                try:
                    file_size = file_path.stat().st_size

                except OSError as exc:
                    scan_completed = False

                    warnings.append(
                        f"Could not read metadata for "
                        f"{relative_path.as_posix()}: {exc}"
                    )

                    continue

                extension = file_path.suffix.lower()

                is_entrypoint = (
                    filename.lower() in self.ENTRYPOINT_NAMES
                )

                entry = ProjectFileEntry(
                    path=relative_path.as_posix(),
                    size_bytes=file_size,
                    extension=extension,
                    language=self.LANGUAGE_BY_EXTENSION.get(
                        extension
                    ),
                    category=category,
                    is_entrypoint=is_entrypoint,
                )

                files.append(entry)

        files.sort(
            key=lambda item: item.path.lower()
        )

        directories.sort(key=str.lower)

        return ProjectInventory(
            workspace_path=str(root),
            directories=directories,
            files=files,
            total_files_seen=total_files_seen,
            eligible_files_count=len(files),
            skipped_sensitive_files=skipped_sensitive_files,
            scan_completed=scan_completed,
            warnings=warnings,
        )

    def _get_file_category(
        self,
        relative_path: Path,
    ) -> str | None:
        """Classify files eligible for the project inventory."""

        name = relative_path.name.lower()
        extension = relative_path.suffix.lower()

        if name in self.README_NAMES:
            return "documentation"

        if name in self.MANIFEST_NAMES:
            return "manifest"

        if extension in self.MANIFEST_EXTENSIONS:
            return "manifest"

        if extension not in self.SOURCE_EXTENSIONS:
            return None

        parts = {
            part.lower()
            for part in relative_path.parts[:-1]
        }

        if (
            "tests" in parts
            or "test" in parts
            or name.startswith("test_")
            or name.endswith("_test.py")
        ):
            return "test"

        if name in self.ENTRYPOINT_NAMES:
            return "entrypoint"

        return "source"

    def inspect(
        self,
        workspace: str | Path,
        requirement: str | None = None,
    ) -> ProjectInspection:
        """
        Collect a bounded project tree and selected source excerpts.

        When a requirement is supplied, candidate files are ranked
        according to relevant path, filename, and content keywords.
        """

        root = Path(workspace).expanduser().resolve()

        if not root.exists():
            raise FileNotFoundError(
                f"Project directory does not exist: {root}"
            )

        if not root.is_dir():
            raise NotADirectoryError(
                f"Project path is not a directory: {root}"
            )

        warnings: list[str] = []
        tree_entries: list[str] = []
        candidates: list[Path] = []

        skipped_sensitive_files = 0
        tree_limit_reached = False

        def record_walk_error(error: OSError) -> None:
            warnings.append(
                f"Could not inspect directory: {error}"
            )

        # Discover files without following directory symlinks.
        for current_root, directory_names, filenames in os.walk(
            root,
            followlinks=False,
            onerror=record_walk_error,
        ):
            directory_names[:] = sorted(
                name
                for name in directory_names
                if name.lower() not in self.IGNORED_DIRECTORIES
                and not name.startswith(".")
                and not (Path(current_root) / name).is_symlink()
            )

            current_path = Path(current_root)

            for directory_name in directory_names:
                directory_path = current_path / directory_name
                relative = directory_path.relative_to(root).as_posix()

                if len(tree_entries) < self.MAX_TREE_ENTRIES:
                    tree_entries.append(f"{relative}/")
                else:
                    tree_limit_reached = True

            for filename in sorted(filenames):
                file_path = current_path / filename

                if file_path.is_symlink():
                    continue

                relative_path = file_path.relative_to(root)

                if self._is_sensitive(relative_path):
                    skipped_sensitive_files += 1
                    continue

                filename_lower = filename.lower()

                is_readme = filename_lower in self.README_NAMES
                is_source = (
                    file_path.suffix.lower()
                    in self.SOURCE_EXTENSIONS
                )

                if not is_readme and not is_source:
                    continue

                relative_text = relative_path.as_posix()

                if len(tree_entries) < self.MAX_TREE_ENTRIES:
                    tree_entries.append(relative_text)
                else:
                    tree_limit_reached = True

                candidates.append(relative_path)

        # Rank candidates using the user's requirement.
        ranked_candidates = self._rank_candidates(
            root=root,
            candidates=candidates,
            requirement=requirement,
            warnings=warnings,
        )

        inspected_files: list[InspectedFile] = []
        total_characters = 0

        for relative_path in ranked_candidates:
            if len(inspected_files) >= self.MAX_FILES:
                warnings.append(
                    f"Inspection stopped after reaching the "
                    f"{self.MAX_FILES}-file limit."
                )
                break

            absolute_path = root / relative_path

            remaining_characters = (
                self.MAX_TOTAL_CHARACTERS - total_characters
            )

            if remaining_characters <= 0:
                warnings.append(
                    "Inspection stopped after reaching the "
                    "total content-size limit."
                )
                break

            try:
                file_size = absolute_path.stat().st_size

                if file_size == 0:
                    continue

                # Avoid reading unexpectedly large files.
                bytes_to_read = min(
                    file_size,
                    self.MAX_FILE_BYTES,
                )

                with absolute_path.open("rb") as file:
                    raw_content = file.read(bytes_to_read)

                # Skip binary files.
                if b"\x00" in raw_content:
                    continue

                content = raw_content.decode(
                    "utf-8",
                    errors="replace",
                )

                was_truncated = file_size > bytes_to_read

                original_content = content

                content = self._redact_secrets(content)

                redactions_applied = (
                    content != original_content
                )

                # Apply per-file and total context limits.
                allowed_characters = min(
                    self.MAX_FILE_CHARACTERS,
                    remaining_characters,
                )

                if len(content) > allowed_characters:
                    content = content[:allowed_characters]
                    was_truncated = True

                if was_truncated:
                    content += "\n\n[Excerpt truncated by DevFlow AI.]"

                if not content.strip():
                    continue

                inspected_files.append(
                    InspectedFile(
                        path=relative_path.as_posix(),
                        content=content,
                        truncated=was_truncated,
                        redactions_applied=redactions_applied,
                    )
                )

                total_characters += len(content)

            except OSError as exc:
                warnings.append(
                    f"Could not read {relative_path.as_posix()}: {exc}"
                )

        if tree_limit_reached:
            warnings.append(
                f"Project tree limited to "
                f"{self.MAX_TREE_ENTRIES} entries."
            )

        if skipped_sensitive_files:
            warnings.append(
                f"Skipped {skipped_sensitive_files} files "
                "identified as sensitive."
            )

        return ProjectInspection(
            project_tree=tree_entries,
            inspected_files=inspected_files,
            files_inspected=len(inspected_files),
            total_characters=total_characters,
            skipped_sensitive_files=skipped_sensitive_files,
            warnings=warnings,
        )

    # --------------------------------------------------
    # Requirement-aware ranking
    # --------------------------------------------------

    def _rank_candidates(
        self,
        root: Path,
        candidates: list[Path],
        requirement: str | None,
        warnings: list[str],
    ) -> list[Path]:
        """Rank source files according to requirement relevance."""

        default_order = sorted(
            candidates,
            key=self._candidate_sort_key,
        )

        if not requirement or not requirement.strip():
            return default_order

        requirement_terms = self._expand_requirement_terms(
            self._tokenize(requirement)
        )

        if not requirement_terms:
            return default_order

        # Calculate cheap filename and directory matches first.
        path_scores: dict[Path, int] = {}

        for relative_path in candidates:
            filename_terms = self._tokenize(
                relative_path.stem
            )

            directory_text = "/".join(
                relative_path.parts[:-1]
            )

            directory_terms = self._tokenize(directory_text)

            filename_matches = len(
                requirement_terms & filename_terms
            )

            directory_matches = len(
                requirement_terms & directory_terms
            )

            path_scores[relative_path] = (
                filename_matches * 12
                + directory_matches * 8
            )

        # Inspect a bounded sample of candidate contents locally.
        content_scan_order = sorted(
            candidates,
            key=lambda item: (
                -path_scores[item],
                self._candidate_sort_key(item),
            ),
        )

        files_to_scan = content_scan_order[
            :self.MAX_CANDIDATES_FOR_CONTENT_SCORING
        ]

        if len(candidates) > len(files_to_scan):
            warnings.append(
                "Requirement relevance scoring examined "
                f"{len(files_to_scan)} of {len(candidates)} candidate files. "
                "Remaining candidates were ranked using file paths."
            )

        relevance_scores = dict(path_scores)

        for relative_path in files_to_scan:
            absolute_path = root / relative_path

            try:
                with absolute_path.open("rb") as file:
                    sample = file.read(
                        self.MAX_CONTENT_SCAN_BYTES
                    )

                if b"\x00" in sample:
                    continue

                sample_text = sample.decode(
                    "utf-8",
                    errors="replace",
                )

                content_terms = self._tokenize(sample_text)

                content_matches = len(
                    requirement_terms & content_terms
                )

                relevance_scores[relative_path] += min(
                    content_matches,
                    15,
                )

            except OSError:
                # The normal inspection stage reports read errors.
                continue

        # If there are no keyword matches, retain architecture priorities.
        if not any(relevance_scores.values()):
            warnings.append(
                "No direct requirement keyword matches were found. "
                "Using general project-structure priorities instead."
            )
            return default_order

        # Keep one README as general project context when available.
        readme_candidates = [
            item
            for item in candidates
            if item.name.lower() in self.README_NAMES
        ]

        readme_anchor = (
            sorted(readme_candidates, key=self._candidate_sort_key)[:1]
        )

        remaining_candidates = [
            item
            for item in candidates
            if item not in readme_anchor
        ]

        remaining_candidates.sort(
            key=lambda item: (
                -relevance_scores[item],
                self._candidate_sort_key(item),
            )
        )

        return readme_anchor + remaining_candidates

    def _tokenize(self, value: str) -> set[str]:
        """Extract useful keywords from text and camelCase identifiers."""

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

            # Lightweight plural normalization.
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
        """Expand common requirement terms with relevant synonyms."""

        expanded = set(terms)

        for canonical, synonyms in self.REQUIREMENT_SYNONYMS.items():
            group = {canonical, *synonyms}

            if expanded.intersection(group):
                expanded.update(group)

        return expanded

    # --------------------------------------------------
    # File safety and prioritization
    # --------------------------------------------------

    def _is_sensitive(self, relative_path: Path) -> bool:
        """Identify files that should never be included in excerpts."""

        name = relative_path.name.lower()

        if name in self.SENSITIVE_NAMES:
            return True

        if name.startswith(".env."):
            return True

        if relative_path.suffix.lower() in self.SENSITIVE_EXTENSIONS:
            return True

        return False

    def _candidate_sort_key(
        self,
        relative_path: Path,
    ) -> tuple[int, str]:
        """Prioritize files likely to explain application architecture."""

        name = relative_path.name.lower()
        parts = {
            part.lower()
            for part in relative_path.parts[:-1]
        }

        if name in self.README_NAMES:
            priority = 0
        elif name in self.ENTRYPOINT_NAMES:
            priority = 1
        elif "src" in parts or "app" in parts or "lib" in parts:
            priority = 2
        elif "tests" in parts or "test" in parts:
            priority = 4
        else:
            priority = 3

        return priority, relative_path.as_posix().lower()

    # --------------------------------------------------
    # Secret redaction
    # --------------------------------------------------

    def _redact_secrets(self, content: str) -> str:
        """Redact common secret patterns from source excerpts."""

        content = self.SECRET_ASSIGNMENT_PATTERN.sub(
            r"\1\2[REDACTED]\4",
            content,
        )

        content = self.BEARER_PATTERN.sub(
            "Bearer [REDACTED]",
            content,
        )

        content = self.GITHUB_TOKEN_PATTERN.sub(
            "[REDACTED_GITHUB_TOKEN]",
            content,
        )

        content = self.PRIVATE_KEY_PATTERN.sub(
            "[REDACTED_PRIVATE_KEY]",
            content,
        )

        return content