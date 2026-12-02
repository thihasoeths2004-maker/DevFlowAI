
from pydantic import BaseModel, ConfigDict, Field

class CodeSymbol(BaseModel):
    """A normalized symbol discovered in source code."""

    model_config = ConfigDict(extra="forbid")

    symbol_id: str
    name: str
    qualified_name: str | None = None

    kind: str

    language_id: str

    file_path: str

    start_line: int = Field(ge=1)
    end_line: int | None = Field(default=None, ge=1)

    parent_symbol_id: str | None = None

    signature: str | None = None

    metadata: dict[str, object] = Field(
        default_factory=dict
    )

class CodeRelationship(BaseModel):
    """A relationship between source-code elements."""

    model_config = ConfigDict(extra="forbid")

    relationship_id: str

    kind: str

    source_path: str

    source_symbol_id: str | None = None

    target_path: str | None = None

    target_symbol_id: str | None = None

    target_name: str | None = None

    line: int | None = Field(default=None, ge=1)

    resolved: bool = False

    metadata: dict[str, object] = Field(
        default_factory=dict
    )

class LanguageIndex(BaseModel):
    """Normalized index produced by one language adapter."""

    model_config = ConfigDict(extra="forbid")

    adapter_id: str

    language_id: str

    files_analyzed: int = 0

    symbols: list[CodeSymbol] = Field(
        default_factory=list
    )

    relationships: list[CodeRelationship] = Field(
        default_factory=list
    )

    warnings: list[str] = Field(
        default_factory=list
    )

class ProjectCodeIndex(BaseModel):
    """Combined code index produced from all registered adapters."""

    model_config = ConfigDict(extra="forbid")

    workspace_path: str

    languages: list[str] = Field(
        default_factory=list
    )

    files_analyzed: int = 0

    symbols: list[CodeSymbol] = Field(
        default_factory=list
    )

    relationships: list[CodeRelationship] = Field(
        default_factory=list
    )

    warnings: list[str] = Field(
        default_factory=list
    )