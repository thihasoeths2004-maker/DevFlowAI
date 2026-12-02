
from devflow.projects.inspector import ProjectInspector

def test_inspects_readme_and_application_entrypoint(tmp_path):
    (tmp_path / "README.md").write_text(
        "# Sample Application\nA web application.",
        encoding="utf-8",
    )

    (tmp_path / "main.py").write_text(
        "def main():\n    print('Hello')\n",
        encoding="utf-8",
    )

    (tmp_path / "helper.py").write_text(
        "def helper():\n    return True\n",
        encoding="utf-8",
    )

    result = ProjectInspector().inspect(tmp_path)

    inspected_paths = [
        file.path for file in result.inspected_files
    ]

    assert inspected_paths[0] == "README.md"
    assert "main.py" in inspected_paths
    assert "helper.py" in inspected_paths

    assert result.files_inspected == 3
    assert result.total_characters > 0

def test_skips_generated_and_hidden_directories(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / ".git").mkdir()
    (tmp_path / ".venv").mkdir()
    (tmp_path / "node_modules").mkdir()

    (tmp_path / "src" / "main.py").write_text(
        "print('application')",
        encoding="utf-8",
    )

    (tmp_path / ".git" / "secret.py").write_text(
        "ignored",
        encoding="utf-8",
    )

    (tmp_path / ".venv" / "environment.py").write_text(
        "ignored",
        encoding="utf-8",
    )

    (tmp_path / "node_modules" / "library.js").write_text(
        "ignored",
        encoding="utf-8",
    )

    result = ProjectInspector().inspect(tmp_path)

    inspected_paths = [
        file.path for file in result.inspected_files
    ]

    assert inspected_paths == ["src/main.py"]
    assert all(".git" not in path for path in result.project_tree)
    assert all(".venv" not in path for path in result.project_tree)
    assert all("node_modules" not in path for path in result.project_tree)

def test_skips_sensitive_files(tmp_path):
    (tmp_path / "main.py").write_text(
        "print('hello')",
        encoding="utf-8",
    )

    (tmp_path / ".env").write_text(
        "PASSWORD=secret123",
        encoding="utf-8",
    )

    (tmp_path / "credentials.json").write_text(
        '{"password": "secret123"}',
        encoding="utf-8",
    )

    (tmp_path / "private.pem").write_text(
        "private key data",
        encoding="utf-8",
    )

    result = ProjectInspector().inspect(tmp_path)

    inspected_paths = [
        file.path for file in result.inspected_files
    ]

    assert "main.py" in inspected_paths
    assert ".env" not in inspected_paths
    assert "credentials.json" not in inspected_paths
    assert "private.pem" not in inspected_paths

    assert result.skipped_sensitive_files == 3

def test_redacts_common_secrets(tmp_path):
    (tmp_path / "config.py").write_text(
        """
api_key = "example-secret-value"
password = "example-password"
authorization = "Bearer abc.def.ghi"
""",
        encoding="utf-8",
    )

    result = ProjectInspector().inspect(tmp_path)

    assert result.files_inspected == 1

    inspected = result.inspected_files[0]

    assert inspected.redactions_applied is True
    assert "example-secret-value" not in inspected.content
    assert "example-password" not in inspected.content
    assert "abc.def.ghi" not in inspected.content
    assert "[REDACTED]" in inspected.content

def test_limits_number_of_inspected_files(tmp_path):
    for index in range(15):
        (tmp_path / f"module_{index:02}.py").write_text(
            f"value = {index}",
            encoding="utf-8",
        )

    result = ProjectInspector().inspect(tmp_path)

    assert result.files_inspected == ProjectInspector.MAX_FILES

    assert any(
        "file limit" in warning.lower()
        for warning in result.warnings
    )

def test_truncates_large_file_excerpts(tmp_path):
    (tmp_path / "main.py").write_text(
        "x = 'a'\n" * 5000,
        encoding="utf-8",
    )

    result = ProjectInspector().inspect(tmp_path)

    assert result.files_inspected == 1

    inspected = result.inspected_files[0]

    assert inspected.truncated is True
    assert len(inspected.content) <= (
        ProjectInspector.MAX_FILE_CHARACTERS + 100
    )

def test_rejects_nonexistent_workspace(tmp_path):
    missing = tmp_path / "missing-project"

    try:
        ProjectInspector().inspect(missing)
        assert False, "Expected FileNotFoundError"
    except FileNotFoundError:
        pass