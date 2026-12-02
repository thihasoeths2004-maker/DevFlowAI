
from pydantic import BaseModel, ConfigDict, Field

class ProjectAnalysis(BaseModel):
    """Structured information discovered about a project."""

    model_config = ConfigDict(extra="forbid")

    project_name: str
    workspace_path: str

    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    build_tools: list[str] = Field(default_factory=list)
    test_frameworks: list[str] = Field(default_factory=list)

    manifest_files: list[str] = Field(default_factory=list)

    source_directories: list[str] = Field(default_factory=list)
    test_directories: list[str] = Field(default_factory=list)
    top_level_entries: list[str] = Field(default_factory=list)

    file_counts_by_language: dict[str, int] = Field(
        default_factory=dict
    )

    total_files_scanned: int = 0
    scan_limit_reached: bool = False

    warnings: list[str] = Field(default_factory=list)

# --------------------------------------------------
# Project inventory
# --------------------------------------------------

class ProjectFileEntry(BaseModel):
    """Metadata about one eligible project file."""

    model_config = ConfigDict(extra="forbid")

    # Always relative to the project workspace.
    path: str

    size_bytes: int = Field(ge=0)

    extension: str = ""

    language: str | None = None

    category: str = "source"

    is_entrypoint: bool = False

class ProjectInventory(BaseModel):
    """
    Local inventory of eligible project files.

    Contains file metadata, not complete source contents.
    """

    model_config = ConfigDict(extra="forbid")

    workspace_path: str

    directories: list[str] = Field(
        default_factory=list
    )

    files: list[ProjectFileEntry] = Field(
        default_factory=list
    )

    total_files_seen: int = 0

    eligible_files_count: int = 0

    skipped_sensitive_files: int = 0

    scan_completed: bool = True

    warnings: list[str] = Field(
        default_factory=list
    )

# --------------------------------------------------
# Source inspection
# --------------------------------------------------

class InspectedFile(BaseModel):
    """A bounded source-file excerpt inspected by DevFlow AI."""

    model_config = ConfigDict(extra="forbid")

    path: str
    content: str
    truncated: bool = False
    redactions_applied: bool = False

class ProjectInspection(BaseModel):
    """Source-level information collected from a project."""

    model_config = ConfigDict(extra="forbid")

    project_tree: list[str] = Field(default_factory=list)

    inspected_files: list[InspectedFile] = Field(
        default_factory=list
    )

    files_inspected: int = 0
    total_characters: int = 0
    skipped_sensitive_files: int = 0

    warnings: list[str] = Field(default_factory=list)

# --------------------------------------------------
# AI context retrieval
# --------------------------------------------------

class RetrievedContext(BaseModel):
    """
    Source excerpts selected for a particular AI request.

    This is separate from the complete local project inventory.
    """

    model_config = ConfigDict(extra="forbid")

    selected_files: list[InspectedFile] = Field(
        default_factory=list
    )

    total_files_available: int = 0

    candidate_files_considered: int = 0

    files_retrieved: int = 0

    total_characters: int = 0

    character_budget: int = 0

    warnings: list[str] = Field(
        default_factory=list
    )