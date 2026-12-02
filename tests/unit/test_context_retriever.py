
from pathlib import Path

from devflow.projects.context_retriever import ContextRetriever
from devflow.projects.inspector import ProjectInspector

def create_inventory(workspace: Path):
    return ProjectInspector().build_inventory(workspace)

def test_retrieves_relevant_source_files(tmp_path: Path):
    source = tmp_path / "src"
    source.mkdir()

    (tmp_path / "README.md").write_text(
        "# Example project\n",
        encoding="utf-8",
    )

    (source / "auth_service.py").write_text(
        "def login_user():\n"
        "    return authenticate_user()\n",
        encoding="utf-8",
    )

    (source / "billing_service.py").write_text(
        "def create_invoice():\n"
        "    return calculate_total()\n",
        encoding="utf-8",
    )

    inventory = create_inventory(tmp_path)

    result = ContextRetriever().retrieve(
        tmp_path,
        inventory,
        "Analyze authentication and login implementation",
        character_budget=5_000,
    )

    paths = {
        item.path
        for item in result.selected_files
    }

    assert "src/auth_service.py" in paths
    assert "src/billing_service.py" not in paths

    auth_excerpt = next(
        item for item in result.selected_files
        if item.path == "src/auth_service.py"
    )

    assert "login_user" in auth_excerpt.content

def test_retrieval_respects_character_budget(tmp_path: Path):
    source = tmp_path / "src"
    source.mkdir()

    (source / "auth.py").write_text(
        "def authenticate_user():\n"
        "    return True\n" * 100,
        encoding="utf-8",
    )

    inventory = create_inventory(tmp_path)

    budget = 500

    result = ContextRetriever().retrieve(
        tmp_path,
        inventory,
        "authentication",
        character_budget=budget,
    )

    assert result.total_characters <= budget
    assert result.character_budget == budget
    assert result.total_characters == sum(
        len(item.content)
        for item in result.selected_files
    )

def test_retriever_searches_all_inventory_files(tmp_path: Path):
    source = tmp_path / "src"
    source.mkdir()

    for index in range(305):
        (source / f"module_{index}.py").write_text(
            "def authenticate_user():\n"
            "    return True\n",
            encoding="utf-8",
        )

    inventory = create_inventory(tmp_path)

    result = ContextRetriever().retrieve(
        tmp_path,
        inventory,
        "authentication",
        character_budget=5_000,
    )

    assert inventory.eligible_files_count == 305
    assert result.candidate_files_considered == 305
    assert result.files_retrieved > 0

def test_retriever_redacts_secrets(tmp_path: Path):
    source = tmp_path / "src"
    source.mkdir()

    (source / "auth.py").write_text(
        'api_key = "super-secret-value"\n'
        "def authenticate_user():\n"
        "    return True\n",
        encoding="utf-8",
    )

    inventory = create_inventory(tmp_path)

    result = ContextRetriever().retrieve(
        tmp_path,
        inventory,
        "authentication",
        character_budget=5_000,
    )

    combined = "\n".join(
        item.content
        for item in result.selected_files
    )

    assert "super-secret-value" not in combined
    assert "[REDACTED]" in combined

def test_retriever_rejects_path_traversal(tmp_path: Path):
    (tmp_path / "main.py").write_text(
        "def authenticate_user(): pass",
        encoding="utf-8",
    )

    inventory = create_inventory(tmp_path)

    inventory.files[0].path = "../outside.py"

    result = ContextRetriever().retrieve(
        tmp_path,
        inventory,
        "authentication",
        character_budget=5_000,
    )

    assert result.files_retrieved == 0
    assert any(
        "unsafe or unavailable path" in warning
        for warning in result.warnings
    )

def test_retriever_rejects_different_workspace(tmp_path: Path):
    inventory = create_inventory(tmp_path)

    other_workspace = tmp_path / "other"
    other_workspace.mkdir()

    try:
        ContextRetriever().retrieve(
            other_workspace,
            inventory,
            "authentication",
            character_budget=5_000,
        )
    except ValueError as exc:
        assert "does not match" in str(exc)
    else:
        raise AssertionError(
            "Expected workspace mismatch to be rejected."
        )

def test_retriever_supports_general_project_overview(tmp_path: Path):
    (tmp_path / "README.md").write_text(
        "# Example project\nThis is a sample application.",
        encoding="utf-8",
    )

    (tmp_path / "main.py").write_text(
        "def main():\n    print('Hello')\n",
        encoding="utf-8",
    )

    inventory = create_inventory(tmp_path)

    result = ContextRetriever().retrieve(
        tmp_path,
        inventory,
        "Analyze the project",
        character_budget=5_000,
    )

    assert result.files_retrieved > 0
    assert result.total_characters <= 5_000


def test_retriever_follows_python_import_dependencies(tmp_path: Path):
    package = tmp_path / "src" / "example"
    package.mkdir(parents=True)

    (package / "__init__.py").write_text(
        "",
        encoding="utf-8",
    )

    (package / "main.py").write_text(
        "from example.auth_service import AuthService\n"
        "\n"
        "def start():\n"
        "    return AuthService().login()\n",
        encoding="utf-8",
    )

    (package / "auth_service.py").write_text(
        "class AuthService:\n"
        "    def login(self):\n"
        "        return authenticate_user()\n",
        encoding="utf-8",
    )

    inventory = ProjectInspector().build_inventory(tmp_path)

    result = ContextRetriever().retrieve(
        tmp_path,
        inventory,
        "Analyze the main application startup flow",
        character_budget=10_000,
    )

    paths = {
        item.path
        for item in result.selected_files
    }

    assert "src/example/main.py" in paths
    assert "src/example/auth_service.py" in paths

def test_retriever_follows_typescript_relative_imports(tmp_path: Path):
    source = tmp_path / "src"
    bridge = source / "bridge"

    bridge.mkdir(parents=True)

    (source / "extension.ts").write_text(
        "import { runBridge } from './bridge/pythonBridge';\n"
        "runBridge();\n",
        encoding="utf-8",
    )

    (bridge / "pythonBridge.ts").write_text(
        "export function runBridge(): void {\n"
        "    console.log('bridge');\n"
        "}\n",
        encoding="utf-8",
    )

    inventory = ProjectInspector().build_inventory(tmp_path)

    result = ContextRetriever().retrieve(
        tmp_path,
        inventory,
        "Analyze the extension implementation",
        character_budget=10_000,
    )

    paths = {
        item.path
        for item in result.selected_files
    }

    assert "src/extension.ts" in paths
    assert "src/bridge/pythonBridge.ts" in paths