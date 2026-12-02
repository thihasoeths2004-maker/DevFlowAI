
using System.Text.Json.Serialization;

namespace DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection.Models;

public sealed class DependencyInjectionAnalysisResult
{
    [JsonPropertyName("registrations")]
    public List<ServiceRegistration> Registrations { get; init; } = [];

    [JsonPropertyName("constructor_dependencies")]
    public List<ConstructorDependency> ConstructorDependencies { get; init; } = [];

    [JsonPropertyName("service_dependencies")]
    public List<ServiceDependency> ServiceDependencies { get; init; } = [];

    [JsonPropertyName("registration_count")]
    public int RegistrationCount => Registrations.Count;

    [JsonPropertyName("constructor_dependency_count")]
    public int ConstructorDependencyCount => ConstructorDependencies.Count;

    [JsonPropertyName("missing_dependency_count")]
    public int MissingDependencyCount =>
        ServiceDependencies.Count(x => x.ResolutionStatus == "Missing");

    [JsonPropertyName("lifetime_mismatch_count")]
    public int LifetimeMismatchCount =>
        ServiceDependencies.Count(x => x.HasLifetimeMismatch);

    [JsonPropertyName("warnings")]
    public List<string> Warnings { get; init; } = [];
}