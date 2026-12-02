
from pathlib import Path

import pytest

from devflow.projects.adapters.registry import LanguageAdapterRegistry
from devflow.projects.code_models import LanguageIndex
from devflow.projects.models import ProjectFileEntry

class FakeCSharpAdapter:
    adapter_id = "csharp"

    def supports_file(self, file: ProjectFileEntry) -> bool:
        return file.extension.lower() in {
            ".cs",
            ".csproj",
            ".razor",
        }

    def analyze(self, workspace, files) -> LanguageIndex:
        return LanguageIndex(
            adapter_id=self.adapter_id,
            language_id="csharp",
            files_analyzed=len(files),
        )

class FakePythonAdapter:
    adapter_id = "python"

    def supports_file(self, file: ProjectFileEntry) -> bool:
        return file.extension.lower() == ".py"

    def analyze(self, workspace, files) -> LanguageIndex:
        return LanguageIndex(
            adapter_id=self.adapter_id,
            language_id="python",
            files_analyzed=len(files),
        )

def test_register_and_get_adapter():
    registry = LanguageAdapterRegistry()

    adapter = FakeCSharpAdapter()

    registry.register(adapter)

    assert registry.get("csharp") is adapter

def test_duplicate_registration_is_rejected():
    registry = LanguageAdapterRegistry()

    registry.register(FakeCSharpAdapter())

    with pytest.raises(ValueError):
        registry.register(FakeCSharpAdapter())

def test_find_supporting_adapters():
    registry = LanguageAdapterRegistry()

    registry.register(FakeCSharpAdapter())
    registry.register(FakePythonAdapter())

    file = ProjectFileEntry(
        path="src/Program.cs",
        size_bytes=100,
        extension=".cs",
        language="C#",
        category="source",
    )

    adapters = registry.find_supporting_adapters(file)

    assert len(adapters) == 1
    assert adapters[0].adapter_id == "csharp"

def test_group_files_by_adapter():
    registry = LanguageAdapterRegistry()

    registry.register(FakeCSharpAdapter())
    registry.register(FakePythonAdapter())

    files = [
        ProjectFileEntry(
            path="src/Program.cs",
            size_bytes=100,
            extension=".cs",
            language="C#",
            category="source",
        ),
        ProjectFileEntry(
            path="src/main.py",
            size_bytes=100,
            extension=".py",
            language="Python",
            category="source",
        ),
        ProjectFileEntry(
            path="src/Main.razor",
            size_bytes=100,
            extension=".razor",
            language="Razor",
            category="source",
        ),
    ]

    grouped = registry.group_files_by_adapter(files)

    assert len(grouped["csharp"]) == 2
    assert len(grouped["python"]) == 1

def test_unknown_adapter_raises_error():
    registry = LanguageAdapterRegistry()

    with pytest.raises(KeyError):
        registry.get("unknown")

def test_empty_adapter_id_is_rejected():
    class InvalidAdapter(FakeCSharpAdapter):
        adapter_id = ""

    registry = LanguageAdapterRegistry()

    with pytest.raises(ValueError):
        registry.register(InvalidAdapter())