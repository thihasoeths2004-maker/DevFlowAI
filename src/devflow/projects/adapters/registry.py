
from collections.abc import Sequence

from devflow.projects.adapters.base import LanguageAdapter
from devflow.projects.models import ProjectFileEntry

class LanguageAdapterRegistry:
    """Registers and discovers language-specific adapters."""

    def __init__(self) -> None:
        self._adapters: dict[str, LanguageAdapter] = {}

    def register(
        self,
        adapter: LanguageAdapter,
    ) -> None:
        """Register a language adapter."""

        adapter_id = adapter.adapter_id

        if not adapter_id.strip():
            raise ValueError(
                "Adapter ID cannot be empty."
            )

        if adapter_id in self._adapters:
            raise ValueError(
                f"Language adapter '{adapter_id}' "
                "is already registered."
            )

        self._adapters[adapter_id] = adapter

    def get(
        self,
        adapter_id: str,
    ) -> LanguageAdapter:
        """Get an adapter by its ID."""

        try:
            return self._adapters[adapter_id]

        except KeyError as exc:
            raise KeyError(
                f"Language adapter '{adapter_id}' "
                "is not registered."
            ) from exc

    def list_adapters(self) -> list[LanguageAdapter]:
        """Return all registered adapters."""

        return list(self._adapters.values())

    def find_supporting_adapters(
        self,
        file: ProjectFileEntry,
    ) -> list[LanguageAdapter]:
        """Find adapters capable of analyzing a file."""

        return [
            adapter
            for adapter in self._adapters.values()
            if adapter.supports_file(file)
        ]

    def group_files_by_adapter(
        self,
        files: Sequence[ProjectFileEntry],
    ) -> dict[str, list[ProjectFileEntry]]:
        """Group inventory files according to adapter support."""

        grouped: dict[str, list[ProjectFileEntry]] = {}

        for file in files:
            for adapter in self.find_supporting_adapters(file):
                grouped.setdefault(
                    adapter.adapter_id,
                    [],
                ).append(file)

        return grouped

    def contains(self, adapter_id: str) -> bool:
        """Check whether an adapter is registered."""

        return adapter_id in self._adapters