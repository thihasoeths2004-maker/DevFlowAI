import json
import subprocess
import sys

import pytest

from devflow.projects.context_service import collect_project_context


def test_collects_bounded_redacted_evidence_without_a_model(tmp_path):
    source = tmp_path / "service.py"
    source.write_text(
        'def login():\n    password = "fixture-secret"\n    return True\n',
        encoding="utf-8",
    )
    report = collect_project_context(tmp_path, "login password", character_budget=500)
    inspection = report["source_inspection"]
    assert inspection["files_inspected"] == 1
    assert inspection["total_characters"] <= 500
    serialized = json.dumps(report)
    assert "fixture-secret" not in serialized
    assert "[REDACTED]" in serialized


def test_semantic_paths_map_sibling_projects_to_trusted_inventory(tmp_path):
    workspace = tmp_path / "app"
    workspace.mkdir()
    sibling = tmp_path / "services"
    sibling.mkdir()
    (sibling / "Login.cs").write_text(
        "class Login { public bool Authenticate() => true; }", encoding="utf-8"
    )
    index = tmp_path / "index.json"
    index.write_text(
        json.dumps(
            {
                "workspace_path": str(workspace),
                "symbols": [
                    {
                        "symbol_id": "login",
                        "name": "Authenticate",
                        "kind": "method",
                        "file_path": "../services/Login.cs",
                        "start_line": 1,
                    }
                ],
                "relationships": [],
            }
        ),
        encoding="utf-8",
    )
    report = collect_project_context(
        workspace, "Authenticate", source_root=tmp_path, code_index_path=index
    )
    assert report["semantic_code_context"]["identified_source_files"] == [
        "services/Login.cs"
    ]
    assert any(
        file["path"] == "services/Login.cs"
        for file in report["source_inspection"]["inspected_files"]
    )


def test_rejects_workspace_outside_source_root(tmp_path):
    with pytest.raises(ValueError, match="contain the workspace"):
        collect_project_context(tmp_path, "login", source_root=tmp_path / "child")


def test_cli_exports_context_and_does_not_overwrite(tmp_path):
    (tmp_path / "main.py").write_text("def login(): pass", encoding="utf-8")
    output = tmp_path / "evidence.json"
    command = [
        sys.executable,
        "-m",
        "devflow.cli",
        "--workspace",
        str(tmp_path),
        "--prompt=login",
        "--context-file",
        str(output),
    ]
    result = subprocess.run(
        command, capture_output=True, text=True, timeout=20, check=False
    )
    assert result.returncode == 0, result.stderr
    assert not result.stdout
    original = output.read_bytes()
    assert json.loads(original)["source_inspection"]["files_inspected"] == 1
    second = subprocess.run(
        command, capture_output=True, text=True, timeout=20, check=False
    )
    assert second.returncode == 1
    assert output.read_bytes() == original
