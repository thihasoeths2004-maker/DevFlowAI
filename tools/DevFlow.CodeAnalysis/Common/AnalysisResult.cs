
using System.Text.Json.Serialization;

using DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection.Models;

namespace DevFlow.CodeAnalysis.Common;

public sealed class AnalysisResult
{
    [JsonPropertyName("workspace_path")]
    public required string WorkspacePath { get; init; }

    [JsonPropertyName("languages")]
    public List<string> Languages { get; init; } = new();

    [JsonPropertyName("files_analyzed")]
    public int FilesAnalyzed { get; set; }

    [JsonPropertyName("symbols")]
    public List<CodeSymbol> Symbols { get; init; } = new();

    [JsonPropertyName("relationships")]
    public List<CodeRelationship> Relationships { get; init; } = new();

    [JsonPropertyName("dependency_injection")]
    public DependencyInjectionAnalysisResult DependencyInjection { get; init; } = new();

    [JsonPropertyName("warnings")]
    public List<string> Warnings { get; init; } = new();
}