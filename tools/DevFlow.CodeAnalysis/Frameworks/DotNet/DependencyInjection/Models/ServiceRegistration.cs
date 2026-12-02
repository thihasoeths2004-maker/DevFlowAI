
using System.Text.Json.Serialization;

namespace DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection.Models;

public sealed class ServiceRegistration
{
    [JsonPropertyName("registration_id")]
    public required string RegistrationId { get; init; }

    [JsonPropertyName("service_type")]
    public required string ServiceType { get; init; }

    [JsonPropertyName("implementation_type")]
    public string? ImplementationType { get; init; }

    [JsonPropertyName("lifetime")]
    public required string Lifetime { get; init; }

    [JsonPropertyName("registration_kind")]
    public required string RegistrationKind { get; init; }

    [JsonPropertyName("registration_method")]
    public required string RegistrationMethod { get; init; }

    [JsonPropertyName("source_path")]
    public required string SourcePath { get; init; }

    [JsonPropertyName("line")]
    public int Line { get; init; }

    [JsonPropertyName("project_name")]
    public required string ProjectName { get; init; }

    [JsonPropertyName("registration_order")]
    public int RegistrationOrder { get; init; }

    [JsonPropertyName("is_factory")]
    public bool IsFactory { get; init; }

    [JsonPropertyName("is_open_generic")]
    public bool IsOpenGeneric { get; init; }

    [JsonPropertyName("is_conditional")]
    public bool IsConditional { get; init; }

    [JsonPropertyName("is_keyed")]
    public bool IsKeyed { get; init; }

    [JsonPropertyName("service_key")]
    public string? ServiceKey { get; init; }
}