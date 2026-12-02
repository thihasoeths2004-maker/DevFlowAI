
using System.Text.Json.Serialization;

namespace DevFlow.CodeAnalysis.Common;

public sealed class CodeSymbol
{
    [JsonPropertyName("symbol_id")]
    public required string SymbolId { get; init; }

    [JsonPropertyName("name")]
    public required string Name { get; init; }

    [JsonPropertyName("qualified_name")]
    public string? QualifiedName { get; init; }

    [JsonPropertyName("kind")]
    public required string Kind { get; init; }

    [JsonPropertyName("language_id")]
    public required string LanguageId { get; init; }

    [JsonPropertyName("file_path")]
    public required string FilePath { get; init; }

    [JsonPropertyName("start_line")]
    public int StartLine { get; init; }

    [JsonPropertyName("end_line")]
    public int? EndLine { get; init; }

    [JsonPropertyName("parent_symbol_id")]
    public string? ParentSymbolId { get; init; }

    [JsonPropertyName("signature")]
    public string? Signature { get; init; }

    [JsonPropertyName("metadata")]
    public Dictionary<string, object?> Metadata { get; init; } = new();
}