
using System.Text.Json.Serialization;

namespace DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection.Models;

public sealed class ServiceDependency
{
    [JsonPropertyName("dependency_id")]
    public required string DependencyId { get; init; }

    [JsonPropertyName("consumer_type")]
    public required string ConsumerType { get; init; }

    [JsonPropertyName("service_type")]
    public required string ServiceType { get; init; }

    [JsonPropertyName("resolution_status")]
    public required string ResolutionStatus { get; init; }

    [JsonPropertyName("registration_ids")]
    public List<string> RegistrationIds { get; init; } = [];

    [JsonPropertyName("consumer_lifetime")]
    public string? ConsumerLifetime { get; init; }

    [JsonPropertyName("dependency_lifetime")]
    public string? DependencyLifetime { get; init; }

    [JsonPropertyName("is_collection")]
    public bool IsCollection { get; init; }

    [JsonPropertyName("has_lifetime_mismatch")]
    public bool HasLifetimeMismatch { get; init; }

    [JsonPropertyName("lifetime_issue")]
    public string? LifetimeIssue { get; init; }
}