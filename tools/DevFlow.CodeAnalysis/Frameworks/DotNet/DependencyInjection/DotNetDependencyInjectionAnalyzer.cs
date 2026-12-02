
using DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection.Models;
using DevFlow.CodeAnalysis.Languages.CSharp;

namespace DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection;

public sealed class DotNetDependencyInjectionAnalyzer
{
    private readonly ServiceRegistrationExtractor _registrationExtractor;
    private readonly ConstructorDependencyExtractor _constructorExtractor;
    private readonly ServiceDependencyResolver _dependencyResolver;

    public DotNetDependencyInjectionAnalyzer()
        : this(
            new ServiceRegistrationExtractor(),
            new ConstructorDependencyExtractor(),
            new ServiceDependencyResolver())
    {
    }

    public DotNetDependencyInjectionAnalyzer(
        ServiceRegistrationExtractor registrationExtractor,
        ConstructorDependencyExtractor constructorExtractor,
        ServiceDependencyResolver dependencyResolver)
    {
        _registrationExtractor = registrationExtractor
            ?? throw new ArgumentNullException(nameof(registrationExtractor));

        _constructorExtractor = constructorExtractor
            ?? throw new ArgumentNullException(nameof(constructorExtractor));

        _dependencyResolver = dependencyResolver
            ?? throw new ArgumentNullException(nameof(dependencyResolver));
    }

    public async Task<DependencyInjectionAnalysisResult> AnalyzeAsync(
        CSharpAnalysisContext context,
        CancellationToken cancellationToken = default)
    {
        var registrations = await _registrationExtractor.ExtractAsync(
            context,
            cancellationToken);

        var constructorDependencies = await _constructorExtractor.ExtractAsync(
    context,
    registrations,
    cancellationToken);

        var serviceDependencies = _dependencyResolver.Resolve(
            registrations,
            constructorDependencies);

        return new DependencyInjectionAnalysisResult
        {
            Registrations = registrations.ToList(),
            ConstructorDependencies = constructorDependencies.ToList(),
            ServiceDependencies = serviceDependencies.ToList()
        };
    }
}