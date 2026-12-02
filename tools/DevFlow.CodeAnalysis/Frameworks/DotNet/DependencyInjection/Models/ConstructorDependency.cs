
using System.Text.Json.Serialization;

namespace DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection.Models;

public sealed class ConstructorDependency
{
    [JsonPropertyName("dependency_id")]
    public required string DependencyId { get; init; }

    [JsonPropertyName("consumer_type")]
    public required string ConsumerType { get; init; }

    [JsonPropertyName("constructor_signature")]
    public required string ConstructorSignature { get; init; }

    [JsonPropertyName("dependency_type")]
    public required string DependencyType { get; init; }

    [JsonPropertyName("service_type")]
    public required string ServiceType { get; init; }

    [JsonPropertyName("parameter_name")]
    public required string ParameterName { get; init; }

    [JsonPropertyName("source_path")]
    public required string SourcePath { get; init; }

    [JsonPropertyName("line")]
    public int Line { get; init; }

    [JsonPropertyName("is_optional")]
    public bool IsOptional { get; init; }

    [JsonPropertyName("has_default_value")]
    public bool HasDefaultValue { get; init; }

    [JsonPropertyName("is_collection")]
    public bool IsCollection { get; init; }

    [JsonPropertyName("is_public_constructor")]
    public bool IsPublicConstructor { get; init; }

    [JsonPropertyName("project_name")]
    public required string ProjectName { get; init; }
}