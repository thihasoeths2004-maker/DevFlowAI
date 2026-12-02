
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

from devflow.projects.models import ProjectAnalysis

class ProjectAnalyzer:
    """Inspects a project and identifies its technologies and structure."""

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

    SOURCE_DIRECTORY_NAMES = {
        "src",
        "source",
        "app",
        "lib",
    }

    TEST_DIRECTORY_NAMES = {
        "test",
        "tests",
        "__tests__",
        "spec",
        "specs",
    }

    LANGUAGE_EXTENSIONS = {
        ".py": "Python",
        ".pyi": "Python",
        ".cs": "C#",
        ".vb": "Visual Basic",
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
        ".html": "HTML",
        ".css": "CSS",
        ".scss": "SCSS",
        ".vue": "Vue",
        ".svelte": "Svelte",
        ".razor": "Razor",
    }

    MANIFEST_NAMES = {
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "pipfile",
        "pipfile.lock",
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "bun.lock",
        "bun.lockb",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "settings.gradle",
        "settings.gradle.kts",
        "cargo.toml",
        "go.mod",
        "composer.json",
        "gemfile",
        "makefile",
    }

    CONTENT_MANIFEST_NAMES = {
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "pipfile",
        "package.json",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
    }

    MAX_MANIFEST_BYTES = 256_000

    def __init__(self, max_files: int = 5000) -> None:
        if max_files < 1:
            raise ValueError("max_files must be greater than zero.")

        self.max_files = max_files

    def analyze(self, workspace: str | Path) -> ProjectAnalysis:
        """Analyze a project without modifying its files."""

        root = Path(workspace).expanduser().resolve()

        if not root.exists():
            raise FileNotFoundError(
                f"Project directory does not exist: {root}"
            )

        if not root.is_dir():
            raise NotADirectoryError(
                f"Project path is not a directory: {root}"
            )

        file_counts: Counter[str] = Counter()

        manifest_paths: list[Path] = []
        manifest_contents: dict[str, str] = {}
        package_dependencies: set[str] = set()

        source_directories: set[str] = set()
        test_directories: set[str] = set()

        warnings: list[str] = []

        total_files = 0
        scan_limit_reached = False

        def record_walk_error(error: OSError) -> None:
            warnings.append(
                f"Could not inspect directory: {error}"
            )

        for current_root, directory_names, filenames in os.walk(
            root,
            onerror=record_walk_error,
        ):
            # Prevent traversal into generated and dependency folders.
            directory_names[:] = sorted(
                name
                for name in directory_names
                if name.lower() not in self.IGNORED_DIRECTORIES
            )

            for filename in sorted(filenames):
                if total_files >= self.max_files:
                    scan_limit_reached = True
                    break

                total_files += 1

                file_path = Path(current_root) / filename
                relative_path = file_path.relative_to(root)
                relative_text = relative_path.as_posix()

                # Count files by programming language.
                language = self.LANGUAGE_EXTENSIONS.get(
                    file_path.suffix.lower()
                )

                if language:
                    file_counts[language] += 1

                # Identify source and test directories.
                for index, part in enumerate(relative_path.parts[:-1]):
                    part_lower = part.lower()

                    directory_path = Path(
                        *relative_path.parts[:index + 1]
                    ).as_posix()

                    if part_lower in self.SOURCE_DIRECTORY_NAMES:
                        source_directories.add(directory_path)

                    if part_lower in self.TEST_DIRECTORY_NAMES:
                        test_directories.add(directory_path)

                # Identify project manifests.
                filename_lower = filename.lower()

                is_manifest = (
                    filename_lower in self.MANIFEST_NAMES
                    or filename_lower.endswith(".sln")
                    or filename_lower.endswith(".csproj")
                    or filename_lower.endswith(".vbproj")
                    or (
                        filename_lower.startswith("requirements")
                        and filename_lower.endswith(".txt")
                    )
                )

                if not is_manifest:
                    continue

                manifest_paths.append(relative_path)

                # Read only recognized, bounded configuration manifests.
                is_readable_manifest = (
                    filename_lower in self.CONTENT_MANIFEST_NAMES
                    or filename_lower.endswith(".csproj")
                    or filename_lower.endswith(".vbproj")
                    or filename_lower.startswith("requirements")
                    and filename_lower.endswith(".txt")
                )

                if not is_readable_manifest:
                    continue

                try:
                    if file_path.stat().st_size > self.MAX_MANIFEST_BYTES:
                        warnings.append(
                            f"Manifest too large to inspect: {relative_text}"
                        )
                        continue

                    content = file_path.read_text(
                        encoding="utf-8",
                        errors="replace",
                    )

                    manifest_contents[relative_text] = content

                    # Extract package dependencies from package.json.
                    if filename_lower == "package.json":
                        package_data: Any = json.loads(content)

                        if isinstance(package_data, dict):
                            for section in (
                                "dependencies",
                                "devDependencies",
                                "peerDependencies",
                            ):
                                dependencies = package_data.get(section)

                                if isinstance(dependencies, dict):
                                    package_dependencies.update(
                                        str(name).lower()
                                        for name in dependencies
                                    )

                except (OSError, json.JSONDecodeError) as exc:
                    warnings.append(
                        f"Could not parse manifest {relative_text}: {exc}"
                    )

            if scan_limit_reached:
                break

        # Framework and build-tool detection.
        all_content = "\n".join(
            manifest_contents.values()
        ).lower()

        manifest_names = {
            path.name.lower()
            for path in manifest_paths
        }

        frameworks: set[str] = set()
        build_tools: set[str] = set()
        test_frameworks: set[str] = set()

        # Python ecosystem.
        has_python_manifest = any(
            name == "pyproject.toml"
            or name == "setup.py"
            or name == "setup.cfg"
            or name == "pipfile"
            or name.startswith("requirements")
            for name in manifest_names
        )

        if has_python_manifest:
            if "[tool.poetry]" in all_content:
                build_tools.add("Poetry")
            elif "[tool.uv]" in all_content:
                build_tools.add("uv")

            if (
                "requirements.txt" in manifest_names
                or any(
                    name.startswith("requirements")
                    for name in manifest_names
                )
                or "setup.py" in manifest_names
            ):
                build_tools.add("pip")

            if "fastapi" in all_content:
                frameworks.add("FastAPI")

            if "django" in all_content:
                frameworks.add("Django")

            if "flask" in all_content:
                frameworks.add("Flask")

            if "pytest" in all_content:
                test_frameworks.add("pytest")

        # .NET ecosystem.
        has_dotnet_manifest = any(
            name.endswith(".csproj")
            or name.endswith(".vbproj")
            or name.endswith(".sln")
            for name in manifest_names
        )

        if has_dotnet_manifest:
            build_tools.add(".NET SDK / MSBuild")

            if (
                "microsoft.net.sdk.web" in all_content
                or "microsoft.aspnetcore" in all_content
            ):
                frameworks.add("ASP.NET Core")

            if (
                "microsoft.aspnetcore.components" in all_content
                or "blazor" in all_content
            ):
                frameworks.add("Blazor")

            if "xunit" in all_content:
                test_frameworks.add("xUnit")

            if "nunit" in all_content:
                test_frameworks.add("NUnit")

            if "mstest" in all_content:
                test_frameworks.add("MSTest")

        # JavaScript and TypeScript ecosystem.
        if "package.json" in manifest_names:
            if "pnpm-lock.yaml" in manifest_names:
                build_tools.add("pnpm")
            elif "yarn.lock" in manifest_names:
                build_tools.add("Yarn")
            elif (
                "bun.lock" in manifest_names
                or "bun.lockb" in manifest_names
            ):
                build_tools.add("Bun")
            else:
                build_tools.add("npm")

            framework_dependencies = {
                "react": "React",
                "next": "Next.js",
                "vue": "Vue",
                "@angular/core": "Angular",
                "express": "Express",
                "@nestjs/core": "NestJS",
                "svelte": "Svelte",
            }

            for dependency, framework in framework_dependencies.items():
                if dependency in package_dependencies:
                    frameworks.add(framework)

            if "jest" in package_dependencies:
                test_frameworks.add("Jest")

            if "vitest" in package_dependencies:
                test_frameworks.add("Vitest")

            if "mocha" in package_dependencies:
                test_frameworks.add("Mocha")

            if "playwright" in package_dependencies:
                test_frameworks.add("Playwright")

        # Java ecosystem.
        if "pom.xml" in manifest_names:
            build_tools.add("Maven")

        if (
            "build.gradle" in manifest_names
            or "build.gradle.kts" in manifest_names
        ):
            build_tools.add("Gradle")

        if (
            "spring-boot" in all_content
            or "org.springframework.boot" in all_content
        ):
            frameworks.add("Spring Boot")

        if "junit" in all_content:
            test_frameworks.add("JUnit")

        if "testng" in all_content:
            test_frameworks.add("TestNG")

        # Go, Rust, PHP, and Ruby build tools.
        if "go.mod" in manifest_names:
            build_tools.add("Go Modules")

        if "cargo.toml" in manifest_names:
            build_tools.add("Cargo")

        if "composer.json" in manifest_names:
            build_tools.add("Composer")

        if "gemfile" in manifest_names:
            build_tools.add("Bundler")

        if "makefile" in manifest_names:
            build_tools.add("Make")

        # Record the visible top-level project structure.
        top_level_entries = sorted(
            item.name
            for item in root.iterdir()
            if item.name.lower() not in self.IGNORED_DIRECTORIES
        )

        if scan_limit_reached:
            warnings.append(
                f"Scan stopped after reaching the {self.max_files}-file limit."
            )

        if not manifest_paths:
            warnings.append(
                "No recognized project manifests were found."
            )

        return ProjectAnalysis(
            project_name=root.name,
            workspace_path=str(root),
            languages=sorted(file_counts.keys()),
            frameworks=sorted(frameworks),
            build_tools=sorted(build_tools),
            test_frameworks=sorted(test_frameworks),
            manifest_files=sorted(
                path.as_posix()
                for path in manifest_paths
            ),
            source_directories=sorted(source_directories),
            test_directories=sorted(test_directories),
            top_level_entries=top_level_entries,
            file_counts_by_language=dict(sorted(file_counts.items())),
            total_files_scanned=total_files,
            scan_limit_reached=scan_limit_reached,
            warnings=warnings,
        )