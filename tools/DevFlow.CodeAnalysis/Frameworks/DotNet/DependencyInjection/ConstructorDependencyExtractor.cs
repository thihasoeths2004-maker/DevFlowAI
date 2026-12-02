
using DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection.Models;

using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp.Syntax;

namespace DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection;

public sealed class ConstructorDependencyExtractor
{
    private static readonly SymbolDisplayFormat DisplayFormat =
        SymbolDisplayFormat.FullyQualifiedFormat;

    public async Task<IReadOnlyList<ConstructorDependency>> ExtractAsync(
        Languages.CSharp.CSharpAnalysisContext context,
        IReadOnlyList<ServiceRegistration> registrations,
        CancellationToken cancellationToken = default)
    {
        var dependencies = new List<ConstructorDependency>();

        var seen = new HashSet<string>(StringComparer.Ordinal);

        // Only inspect types registered for constructor-based activation.
        var registeredImplementationTypes = registrations
            .Where(IsConstructorActivatedRegistration)
            .Select(x => Normalize(x.ImplementationType))
            .Where(x => x.Length > 0)
            .ToHashSet(StringComparer.Ordinal);

        if (registeredImplementationTypes.Count == 0)
        {
            return dependencies;
        }

        foreach (var project in context.CSharpProjects)
        {
            foreach (var document in project.Documents)
            {
                cancellationToken.ThrowIfCancellationRequested();

                if (string.IsNullOrWhiteSpace(document.FilePath))
                {
                    continue;
                }

                var root = await document.GetSyntaxRootAsync(
                    cancellationToken);

                var semanticModel = await document.GetSemanticModelAsync(
                    cancellationToken);

                if (root is null || semanticModel is null)
                {
                    continue;
                }

                var sourcePath = Path.GetFullPath(document.FilePath);

                foreach (var parameterList in GetConstructorParameterLists(root))
                {
                    foreach (var parameterSyntax in parameterList.Parameters)
                    {
                        cancellationToken.ThrowIfCancellationRequested();

                        var parameter = semanticModel.GetDeclaredSymbol(
                            parameterSyntax,
                            cancellationToken) as IParameterSymbol;

                        if (parameter is null ||
                            parameter.ContainingSymbol is not IMethodSymbol constructor ||
                            constructor.MethodKind != MethodKind.Constructor ||
                            constructor.DeclaredAccessibility != Accessibility.Public)
                        {
                            continue;
                        }

                        var consumerType = constructor.ContainingType;

                        var consumerTypeName = TypeName(consumerType);

                        // Ignore DTOs, records, entities and other types
                        // that are not registered for DI activation.
                        if (!registeredImplementationTypes.Contains(
                                Normalize(consumerTypeName)))
                        {
                            continue;
                        }

                        var dependencyType = parameter.Type;

                        var isCollection = IsEnumerable(dependencyType);

                        var serviceType = isCollection &&
                                          dependencyType is INamedTypeSymbol named
                            ? named.TypeArguments[0]
                            : dependencyType;

                        var line = parameterSyntax.GetLocation()
                            .GetLineSpan()
                            .StartLinePosition.Line + 1;

                        var constructorSignature = constructor.ToDisplayString(
                            SymbolDisplayFormat.CSharpErrorMessageFormat);

                        var dependencyId =
                            $"{sourcePath}|{line}|{consumerTypeName}|{parameter.Ordinal}|{constructorSignature}";

                        if (!seen.Add(dependencyId))
                        {
                            continue;
                        }

                        dependencies.Add(new ConstructorDependency
                        {
                            DependencyId = dependencyId,
                            ConsumerType = consumerTypeName,
                            ConstructorSignature = constructorSignature,
                            DependencyType = TypeName(dependencyType),
                            ServiceType = TypeName(serviceType),
                            ParameterName = parameter.Name,
                            SourcePath = sourcePath,
                            Line = line,
                            IsOptional = parameter.IsOptional,
                            HasDefaultValue = parameter.HasExplicitDefaultValue,
                            IsCollection = isCollection,
                            IsPublicConstructor = true,
                            ProjectName = project.Name
                        });
                    }
                }
            }
        }

        return dependencies;
    }

    private static bool IsConstructorActivatedRegistration(
        ServiceRegistration registration)
    {
        if (registration.IsFactory)
        {
            return false;
        }

        if (registration.RegistrationKind.Contains(
                "Instance",
                StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        return !string.IsNullOrWhiteSpace(registration.ImplementationType);
    }

    private static IEnumerable<ParameterListSyntax> GetConstructorParameterLists(
        SyntaxNode root)
    {
        foreach (var constructor in root.DescendantNodes()
                     .OfType<ConstructorDeclarationSyntax>())
        {
            yield return constructor.ParameterList;
        }

        foreach (var classDeclaration in root.DescendantNodes()
                     .OfType<ClassDeclarationSyntax>())
        {
            if (classDeclaration.ParameterList is not null)
            {
                yield return classDeclaration.ParameterList;
            }
        }

        foreach (var structDeclaration in root.DescendantNodes()
                     .OfType<StructDeclarationSyntax>())
        {
            if (structDeclaration.ParameterList is not null)
            {
                yield return structDeclaration.ParameterList;
            }
        }

        foreach (var recordDeclaration in root.DescendantNodes()
                     .OfType<RecordDeclarationSyntax>())
        {
            if (recordDeclaration.ParameterList is not null)
            {
                yield return recordDeclaration.ParameterList;
            }
        }
    }

    private static bool IsEnumerable(ITypeSymbol type)
    {
        return type is INamedTypeSymbol named &&
               named.OriginalDefinition.MetadataName == "IEnumerable`1" &&
               named.ContainingNamespace.ToDisplayString() ==
               "System.Collections.Generic";
    }

    private static string TypeName(ITypeSymbol type)
    {
        return type.ToDisplayString(DisplayFormat);
    }

    private static string Normalize(string? typeName)
    {
        return (typeName ?? string.Empty)
            .Replace("global::", string.Empty, StringComparison.Ordinal)
            .Replace(" ", string.Empty, StringComparison.Ordinal);
    }
}