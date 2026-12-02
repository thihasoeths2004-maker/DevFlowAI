
import json

import pytest

from devflow.projects.code_index import (
    CodeIndexError,
    CodeIndexService,
)

@pytest.fixture
def code_index_data(tmp_path):
    repository = tmp_path / "ProjectLens"
    workspace = repository / "ProjectLens"
    application = repository / "ProjectLens.Application"

    workspace.mkdir(parents=True)
    (application / "Services").mkdir(parents=True)

    source_file = (
        application
        / "Services"
        / "ProjectService.cs"
    )

    source_file.write_text(
        """
namespace ProjectLens.Application.Services;

public class ProjectService
{
    public void GetProjects()
    {
    }
}
""".strip(),
        encoding="utf-8",
    )

    return {
        "workspace": workspace,
        "source_file": source_file,
        "data": {
            "workspace_path": str(workspace),
            "languages": [],
            "files_analyzed": 1,
            "symbols": [
                {
                    "symbol_id": "type-project-service",
                    "name": "ProjectService",
                    "qualified_name": (
                        "global::ProjectLens.Application.Services."
                        "ProjectService"
                    ),
                    "kind": "class",
                    "language_id": "csharp",
                    "file_path": (
                        "../ProjectLens.Application/Services/"
                        "ProjectService.cs"
                    ),
                    "start_line": 3,
                    "end_line": 8,
                    "signature": "ProjectService",
                    "metadata": {
                        "project_name": "ProjectLens.Application",
                        "accessibility": "Public",
                        "declaration_locations": [
                            {
                                "file_path": (
                                    "../ProjectLens.Application/Services/"
                                    "ProjectService.cs"
                                ),
                                "start_line": 3,
                                "end_line": 8,
                            }
                        ],
                    },
                },
                {
                    "symbol_id": "method-get-projects",
                    "name": "GetProjects",
                    "qualified_name": (
                        "global::ProjectLens.Application.Services."
                        "ProjectService.GetProjects"
                    ),
                    "kind": "method",
                    "language_id": "csharp",
                    "file_path": (
                        "../ProjectLens.Application/Services/"
                        "ProjectService.cs"
                    ),
                    "start_line": 5,
                    "end_line": 7,
                    "signature": "void GetProjects()",
                    "metadata": {
                        "project_name": "ProjectLens.Application",
                    },
                },
            ],
            "relationships": [
                {
                    "relationship_id": "calls-get-projects",
                    "kind": "calls",
                    "source_path": (
                        "../ProjectLens.Application/Services/"
                        "ProjectService.cs"
                    ),
                    "source_symbol_id": "method-caller",
                    "target_path": (
                        "../ProjectLens.Application/Services/"
                        "ProjectService.cs"
                    ),
                    "target_symbol_id": "method-get-projects",
                    "target_name": "GetProjects",
                    "line": 12,
                    "resolved": True,
                    "metadata": {},
                }
            ],
            "dependency_injection": {
                "registration_count": 1,
                "constructor_dependency_count": 1,
                "missing_dependency_count": 0,
                "lifetime_mismatch_count": 0,
            },
            "warnings": [],
        },
    }

@pytest.fixture
def loaded_index(tmp_path, code_index_data):
    index_path = tmp_path / "code-index.json"

    index_path.write_text(
        json.dumps(code_index_data["data"]),
        encoding="utf-8",
    )

    return CodeIndexService(
        index_path,
        expected_workspace=code_index_data["workspace"],
    )

def test_loads_index_and_project_summary(loaded_index):
    summary = loaded_index.get_project_structure()

    assert summary["files_analyzed"] == 1
    assert summary["symbol_count"] == 2
    assert summary["relationship_count"] == 1
    assert summary["projects"] == ["ProjectLens.Application"]

def test_search_code_finds_symbol(loaded_index):
    results = loaded_index.search_code("ProjectService")

    assert results
    assert results[0]["name"] == "ProjectService"

def test_find_symbol_by_qualified_name(loaded_index):
    results = loaded_index.find_symbol(
        "global::ProjectLens.Application.Services.ProjectService"
    )

    assert len(results) == 1
    assert results[0]["symbol_id"] == "type-project-service"

def test_find_references_by_symbol_id(loaded_index):
    results = loaded_index.find_references(
        "method-get-projects"
    )

    assert len(results) == 1
    assert results[0]["kind"] == "calls"
    assert results[0]["line"] == 12

def test_read_file_supports_sibling_project_paths(
    loaded_index,
    code_index_data,
):
    result = loaded_index.read_file(
        "../ProjectLens.Application/Services/ProjectService.cs"
    )

    assert "class ProjectService" in result["content"]
    assert result["path"].startswith("../ProjectLens.Application/")

def test_read_file_rejects_unindexed_path(loaded_index):
    with pytest.raises(PermissionError):
        loaded_index.read_file("../ProjectLens.Application/secret.txt")

def test_rejects_workspace_mismatch(tmp_path, code_index_data):
    index_path = tmp_path / "code-index.json"

    index_path.write_text(
        json.dumps(code_index_data["data"]),
        encoding="utf-8",
    )

    with pytest.raises(CodeIndexError):
        CodeIndexService(
            index_path,
            expected_workspace=tmp_path,
        )