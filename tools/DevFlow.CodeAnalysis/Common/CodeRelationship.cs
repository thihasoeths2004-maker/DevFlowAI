
using System.Text.Json.Serialization;

namespace DevFlow.CodeAnalysis.Common;

public sealed class CodeRelationship
{
    [JsonPropertyName("relationship_id")]
    public required string RelationshipId { get; init; }

    [JsonPropertyName("kind")]
    public required string Kind { get; init; }

    [JsonPropertyName("source_path")]
    public required string SourcePath { get; init; }

    [JsonPropertyName("source_symbol_id")]
    public string? SourceSymbolId { get; init; }

    [JsonPropertyName("target_path")]
    public string? TargetPath { get; init; }

    [JsonPropertyName("target_symbol_id")]
    public string? TargetSymbolId { get; init; }

    [JsonPropertyName("target_name")]
    public string? TargetName { get; init; }

    [JsonPropertyName("line")]
    public int? Line { get; init; }

    [JsonPropertyName("resolved")]
    public bool Resolved { get; init; }

    [JsonPropertyName("metadata")]
    public Dictionary<string, object?> Metadata { get; init; } = new();
}