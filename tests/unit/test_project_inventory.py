
from pathlib import Path

from devflow.projects.inspector import ProjectInspector

def test_build_inventory_discovers_project_files(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()

    (tmp_path / "README.md").write_text(
        "# Example project",
        encoding="utf-8",
    )

    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname = 'example'",
        encoding="utf-8",
    )

    (tmp_path / "src" / "main.py").write_text(
        "print('hello')",
        encoding="utf-8",
    )

    (tmp_path / "tests" / "test_main.py").write_text(
        "def test_example(): pass",
        encoding="utf-8",
    )

    inventory = ProjectInspector().build_inventory(tmp_path)

    paths = {item.path for item in inventory.files}

    assert "README.md" in paths
    assert "pyproject.toml" in paths
    assert "src/main.py" in paths
    assert "tests/test_main.py" in paths

    assert inventory.eligible_files_count == 4
    assert inventory.scan_completed is True

def test_inventory_excludes_sensitive_files(tmp_path: Path):
    (tmp_path / "src").mkdir()

    (tmp_path / "src" / "main.py").write_text(
        "print('hello')",
        encoding="utf-8",
    )

    (tmp_path / ".env").write_text(
        "API_KEY='example-secret'",
        encoding="utf-8",
    )

    inventory = ProjectInspector().build_inventory(tmp_path)

    paths = {item.path for item in inventory.files}

    assert "src/main.py" in paths
    assert ".env" not in paths

    assert inventory.skipped_sensitive_files == 1

def test_inventory_does_not_read_source_contents(tmp_path: Path):
    (tmp_path / "main.py").write_text(
        "print('private source content')",
        encoding="utf-8",
    )

    inventory = ProjectInspector().build_inventory(tmp_path)

    assert inventory.eligible_files_count == 1

    file_entry = inventory.files[0]

    assert file_entry.path == "main.py"
    assert not hasattr(file_entry, "content")

def test_inventory_ignores_generated_directories(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "node_modules").mkdir()

    (tmp_path / "src" / "main.py").write_text(
        "print('hello')",
        encoding="utf-8",
    )

    (tmp_path / "node_modules" / "generated.py").write_text(
        "print('generated')",
        encoding="utf-8",
    )

    inventory = ProjectInspector().build_inventory(tmp_path)

    paths = {item.path for item in inventory.files}

    assert "src/main.py" in paths
    assert not any("node_modules" in path for path in paths)