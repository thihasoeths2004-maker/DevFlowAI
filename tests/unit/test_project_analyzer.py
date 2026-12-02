
import json

import pytest

from devflow.projects.analyzer import ProjectAnalyzer

def test_analyzes_python_project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / ".venv").mkdir()

    (tmp_path / "src" / "main.py").write_text(
        "print('Hello')",
        encoding="utf-8",
    )

    (tmp_path / "tests" / "test_main.py").write_text(
        "def test_example(): pass",
        encoding="utf-8",
    )

    (tmp_path / ".venv" / "ignored.py").write_text(
        "ignored",
        encoding="utf-8",
    )

    (tmp_path / "requirements.txt").write_text(
        "fastapi>=0.100\npytest>=8.0\n",
        encoding="utf-8",
    )

    result = ProjectAnalyzer().analyze(tmp_path)

    assert result.project_name == tmp_path.name
    assert "Python" in result.languages
    assert "FastAPI" in result.frameworks
    assert "pytest" in result.test_frameworks
    assert "pip" in result.build_tools

    assert result.source_directories == ["src"]
    assert result.test_directories == ["tests"]

    assert result.file_counts_by_language["Python"] == 2
    assert not result.scan_limit_reached

def test_analyzes_dotnet_project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()

    (tmp_path / "src" / "Program.cs").write_text(
        "public class Program {}",
        encoding="utf-8",
    )

    (tmp_path / "tests" / "ExampleTests.cs").write_text(
        "public class ExampleTests {}",
        encoding="utf-8",
    )

    (tmp_path / "Application.csproj").write_text(
        """
        <Project Sdk="Microsoft.NET.Sdk.Web">
            <PropertyGroup>
                <TargetFramework>net10.0</TargetFramework>
            </PropertyGroup>
            <ItemGroup>
                <PackageReference Include="Microsoft.AspNetCore.Components.Web" />
                <PackageReference Include="xunit" />
            </ItemGroup>
        </Project>
        """,
        encoding="utf-8",
    )

    result = ProjectAnalyzer().analyze(tmp_path)

    assert "C#" in result.languages
    assert ".NET SDK / MSBuild" in result.build_tools
    assert "ASP.NET Core" in result.frameworks
    assert "Blazor" in result.frameworks
    assert "xUnit" in result.test_frameworks

def test_analyzes_javascript_project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.tsx").write_text(
        "export default function App() {}",
        encoding="utf-8",
    )

    package_data = {
        "name": "sample-app",
        "dependencies": {
            "react": "^19.0.0",
            "next": "^15.0.0",
        },
        "devDependencies": {
            "vitest": "^3.0.0",
        },
    }

    (tmp_path / "package.json").write_text(
        json.dumps(package_data),
        encoding="utf-8",
    )

    result = ProjectAnalyzer().analyze(tmp_path)

    assert "TypeScript" in result.languages
    assert "React" in result.frameworks
    assert "Next.js" in result.frameworks
    assert "Vitest" in result.test_frameworks
    assert "npm" in result.build_tools

def test_ignores_generated_directories(tmp_path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "bin").mkdir()
    (tmp_path / "src").mkdir()

    (tmp_path / "node_modules" / "library.js").write_text(
        "ignored",
        encoding="utf-8",
    )

    (tmp_path / "bin" / "generated.cs").write_text(
        "ignored",
        encoding="utf-8",
    )

    (tmp_path / "src" / "main.py").write_text(
        "print('hello')",
        encoding="utf-8",
    )

    result = ProjectAnalyzer().analyze(tmp_path)

    assert result.file_counts_by_language == {"Python": 1}
    assert "node_modules" not in result.top_level_entries
    assert "bin" not in result.top_level_entries

def test_respects_file_scan_limit(tmp_path):
    for index in range(5):
        (tmp_path / f"file_{index}.py").write_text(
            "print('hello')",
            encoding="utf-8",
        )

    result = ProjectAnalyzer(max_files=2).analyze(tmp_path)

    assert result.total_files_scanned == 2
    assert result.scan_limit_reached is True
    assert any(
        "limit" in warning.lower()
        for warning in result.warnings
    )

def test_rejects_nonexistent_workspace(tmp_path):
    missing = tmp_path / "does-not-exist"

    with pytest.raises(FileNotFoundError):
        ProjectAnalyzer().analyze(missing)