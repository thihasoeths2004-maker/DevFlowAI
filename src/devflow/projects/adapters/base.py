
from pathlib import Path
from typing import Protocol, Sequence

from devflow.projects.code_models import LanguageIndex
from devflow.projects.models import ProjectFileEntry

class LanguageAdapter(Protocol):
    """
    Contract for language-specific source analysis.

    Adapters understand their own languages but return
    the common DevFlow AI code-index representation.
    """

    adapter_id: str

    def supports_file(
        self,
        file: ProjectFileEntry,
    ) -> bool:
        """Determine whether this adapter can analyze a file."""
        ...

    def analyze(
        self,
        workspace: Path,
        files: Sequence[ProjectFileEntry],
    ) -> LanguageIndex:
        """
        Analyze supported files and return normalized symbols
        and relationships.
        """
        ...