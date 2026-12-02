namespace DevFlow.CodeAnalysis.Common;

public sealed class AnalysisContext
{
    public required string WorkspacePath { get; init; }

    public string? EntryPointPath { get; init; }

    public IReadOnlyList<string> FilePaths { get; init; }
        = Array.Empty<string>();

    public IReadOnlyDictionary<string, string> Options { get; init; }
        = new Dictionary<string, string>();
}