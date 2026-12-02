
using DevFlow.CodeAnalysis.Common;

using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp.Syntax;

namespace DevFlow.CodeAnalysis.Languages.CSharp;

public sealed class CSharpRelationshipResolver
{
    public async Task<IReadOnlyList<CodeRelationship>> ResolveAsync(
        CSharpAnalysisContext context,
        IReadOnlyList<CodeSymbol> extractedSymbols,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(context);
        ArgumentNullException.ThrowIfNull(extractedSymbols);

        var relationships = new Dictionary<string, CodeRelationship>(
            StringComparer.Ordinal
        );

        var extractedSymbolIds = extractedSymbols
            .Select(symbol => symbol.SymbolId)
            .ToHashSet(StringComparer.Ordinal);

        var projectCompilations = new List<ProjectCompilation>();

        // --------------------------------------------------
        // Load project compilations
        // --------------------------------------------------

        foreach (var project in context.CSharpProjects)
        {
            cancellationToken.ThrowIfCancellationRequested();

            var compilation = await project.GetCompilationAsync(
                cancellationToken
            );

            if (compilation is null)
            {
                continue;
            }

            projectCompilations.Add(
                new ProjectCompilation(project, compilation)
            );
        }

        // --------------------------------------------------
        // Analyze each document
        // --------------------------------------------------

        foreach (var projectCompilation in projectCompilations)
        {
            cancellationToken.ThrowIfCancellationRequested();

            var project = projectCompilation.Project;
            var compilation = projectCompilation.Compilation;

            foreach (var document in project.Documents.OrderBy(
                document => document.FilePath,
                StringComparer.OrdinalIgnoreCase))
            {
                cancellationToken.ThrowIfCancellationRequested();

                var syntaxRoot = await document.GetSyntaxRootAsync(
                    cancellationToken
                );

                if (syntaxRoot is null)
                {
                    continue;
                }

                var semanticModel = compilation.GetSemanticModel(
                    syntaxRoot.SyntaxTree
                );

                var sourcePath = GetRelativeFilePath(
                    context.Request.WorkspacePath,
                    document
                );

                // --------------------------------------------------
                // Inheritance and interface implementation
                // --------------------------------------------------

                foreach (var node in syntaxRoot.DescendantNodesAndSelf())
                {
                    cancellationToken.ThrowIfCancellationRequested();

                    if (node is not BaseTypeDeclarationSyntax typeDeclaration)
                    {
                        continue;
                    }

                    if (
                        semanticModel.GetDeclaredSymbol(
                            typeDeclaration,
                            cancellationToken
                        ) is not INamedTypeSymbol sourceType
                    )
                    {
                        continue;
                    }

                    var sourceSymbolId = CreateSymbolId(
                        project,
                        sourceType,
                        typeDeclaration
                    );

                    if (!extractedSymbolIds.Contains(sourceSymbolId))
                    {
                        continue;
                    }

                    var line = GetLine(node);

                    // Inheritance
                    if (
                        sourceType.BaseType is not null
                        && sourceType.BaseType.SpecialType == SpecialType.None
                        && sourceType.BaseType.TypeKind != TypeKind.Error
                    )
                    {
                        AddRelationship(
                            relationships,
                            projectCompilations,
                            extractedSymbolIds,
                            "inherits",
                            sourcePath,
                            sourceSymbolId,
                            sourceType.BaseType,
                            line
                        );
                    }

                    // Directly implemented interfaces
                    foreach (var implementedInterface in sourceType.Interfaces)
                    {
                        AddRelationship(
                            relationships,
                            projectCompilations,
                            extractedSymbolIds,
                            "implements",
                            sourcePath,
                            sourceSymbolId,
                            implementedInterface,
                            line
                        );
                    }
                }

                // --------------------------------------------------
                // Method calls
                // --------------------------------------------------

                foreach (var invocation in syntaxRoot.DescendantNodes()
                    .OfType<InvocationExpressionSyntax>())
                {
                    cancellationToken.ThrowIfCancellationRequested();

                    var targetSymbol = semanticModel.GetSymbolInfo(
                        invocation,
                        cancellationToken
                    ).Symbol as IMethodSymbol;

                    if (targetSymbol is null)
                    {
                        continue;
                    }

                    var sourceSymbolId = GetEnclosingSourceSymbolId(
                        project,
                        semanticModel,
                        invocation,
                        extractedSymbolIds,
                        cancellationToken
                    );

                    if (sourceSymbolId is null)
                    {
                        continue;
                    }

                    AddRelationship(
                        relationships,
                        projectCompilations,
                        extractedSymbolIds,
                        "calls",
                        sourcePath,
                        sourceSymbolId,
                        targetSymbol,
                        GetLine(invocation)
                    );
                }

                // --------------------------------------------------
                // Property usage
                // --------------------------------------------------

                foreach (var memberAccess in syntaxRoot.DescendantNodes()
                    .OfType<MemberAccessExpressionSyntax>())
                {
                    cancellationToken.ThrowIfCancellationRequested();

                    if (
                        semanticModel.GetSymbolInfo(
                            memberAccess,
                            cancellationToken
                        ).Symbol is not IPropertySymbol propertySymbol
                    )
                    {
                        continue;
                    }

                    var sourceSymbolId = GetEnclosingSourceSymbolId(
                        project,
                        semanticModel,
                        memberAccess,
                        extractedSymbolIds,
                        cancellationToken
                    );

                    if (sourceSymbolId is null)
                    {
                        continue;
                    }

                    AddRelationship(
                        relationships,
                        projectCompilations,
                        extractedSymbolIds,
                        "uses_property",
                        sourcePath,
                        sourceSymbolId,
                        propertySymbol,
                        GetLine(memberAccess)
                    );
                }

                // --------------------------------------------------
                // Type references
                // --------------------------------------------------

                foreach (var typeSyntax in syntaxRoot.DescendantNodes()
                    .OfType<TypeSyntax>())
                {
                    cancellationToken.ThrowIfCancellationRequested();

                    var typeInfo = semanticModel.GetTypeInfo(
                        typeSyntax,
                        cancellationToken
                    );

                    var targetType = typeInfo.Type;

                    if (
                        targetType is null
                        || targetType.TypeKind == TypeKind.Error
                    )
                    {
                        continue;
                    }

                    // Use the generic type definition rather than
                    // generating a separate relationship for every
                    // constructed generic type.
                    if (targetType is INamedTypeSymbol namedType)
                    {
                        targetType = namedType.OriginalDefinition;
                    }

                    var sourceSymbolId = GetEnclosingSourceSymbolId(
                        project,
                        semanticModel,
                        typeSyntax,
                        extractedSymbolIds,
                        cancellationToken
                    );

                    if (sourceSymbolId is null)
                    {
                        continue;
                    }

                    AddRelationship(
                        relationships,
                        projectCompilations,
                        extractedSymbolIds,
                        "references_type",
                        sourcePath,
                        sourceSymbolId,
                        targetType,
                        GetLine(typeSyntax)
                    );
                }
            }
        }

        return relationships.Values
            .OrderBy(item => item.SourcePath)
            .ThenBy(item => item.Line)
            .ThenBy(item => item.Kind)
            .ToList();
    }

    // --------------------------------------------------
    // Add relationship
    // --------------------------------------------------

    private static void AddRelationship(
        Dictionary<string, CodeRelationship> relationships,
        IReadOnlyList<ProjectCompilation> projectCompilations,
        HashSet<string> extractedSymbolIds,
        string kind,
        string sourcePath,
        string sourceSymbolId,
        ISymbol targetSymbol,
        int line)
    {
        var owningProject = FindOwningProject(
            targetSymbol,
            projectCompilations
        );

        var targetPath = GetTargetFilePath(targetSymbol);

        var targetSymbolId = TryGetTargetSymbolId(
            targetSymbol,
            owningProject,
            extractedSymbolIds
        );

        var targetName = targetSymbol.ToDisplayString(
            SymbolDisplayFormat.FullyQualifiedFormat
        );

        var targetCategory = GetTargetCategory(
            targetSymbol,
            owningProject,
            targetPath
        );

        var targetIndexed = targetSymbolId is not null;

        var relationshipKey = string.Join(
            "|",
            kind,
            sourceSymbolId,
            targetSymbolId ?? targetName,
            line
        );

        if (relationships.ContainsKey(relationshipKey))
        {
            return;
        }

        relationships.Add(
            relationshipKey,
            new CodeRelationship
            {
                RelationshipId = relationshipKey,
                Kind = kind,
                SourcePath = sourcePath,
                SourceSymbolId = sourceSymbolId,
                TargetPath = targetPath,
                TargetSymbolId = targetSymbolId,
                TargetName = targetName,

                // Roslyn successfully resolved the target symbol.
                // Index availability is tracked separately.
                Resolved = true,

                Line = line,

                Metadata = new Dictionary<string, object?>
                {
                    ["target_symbol_kind"] = targetSymbol.Kind.ToString(),

                    ["target_containing_type"] =
                        targetSymbol.ContainingType?.ToDisplayString(
                            SymbolDisplayFormat.FullyQualifiedFormat
                        ),

                    ["target_indexed"] = targetIndexed,

                    ["target_category"] = targetCategory
                }
            }
        );
    }

    // --------------------------------------------------
    // Find owning project
    // --------------------------------------------------

    private static ProjectCompilation? FindOwningProject(
        ISymbol targetSymbol,
        IReadOnlyList<ProjectCompilation> projectCompilations)
    {
        var containingAssembly = targetSymbol.ContainingAssembly;

        if (containingAssembly is null)
        {
            return null;
        }

        return projectCompilations.FirstOrDefault(item =>
            item.Compilation.Assembly.Identity.Equals(
                containingAssembly.Identity
            ));
    }

    // --------------------------------------------------
    // Classify target
    // --------------------------------------------------

    private static string GetTargetCategory(
        ISymbol targetSymbol,
        ProjectCompilation? owningProject,
        string? targetPath)
    {
        if (targetSymbol.Kind == SymbolKind.TypeParameter)
        {
            return "generic_parameter";
        }

        if (IsAnonymousTarget(targetSymbol))
        {
            return "anonymous";
        }

        if (IsGeneratedTarget(targetPath))
        {
            return "generated";
        }

        if (owningProject is not null)
        {
            return "internal";
        }

        return "external";
    }

    private static bool IsAnonymousTarget(ISymbol targetSymbol)
    {
        if (
            targetSymbol is INamedTypeSymbol namedType
            && namedType.IsAnonymousType
        )
        {
            return true;
        }

        return targetSymbol.ContainingType?.IsAnonymousType == true;
    }

    private static bool IsGeneratedTarget(string? targetPath)
    {
        if (string.IsNullOrWhiteSpace(targetPath))
        {
            return false;
        }

        var normalizedPath = targetPath
            .Replace('\\', '/')
            .ToLowerInvariant();

        return normalizedPath.Contains("/obj/")
            || normalizedPath.StartsWith("obj/");
    }

    // --------------------------------------------------
    // Resolve target symbol ID
    // --------------------------------------------------

    private static string? TryGetTargetSymbolId(
        ISymbol targetSymbol,
        ProjectCompilation? owningProject,
        HashSet<string> extractedSymbolIds)
    {
        if (owningProject is null)
        {
            // External framework or NuGet dependency.
            return null;
        }

        if (targetSymbol.Kind == SymbolKind.TypeParameter)
        {
            // Generic parameters are not standalone extracted symbols.
            return null;
        }

        // Normalize constructed generic methods to their original
        // definitions so they match the extracted generic method IDs.
        var symbolForId = targetSymbol is IMethodSymbol method
            ? (method.ReducedFrom ?? method).OriginalDefinition
            : targetSymbol;

        var documentationId = symbolForId.GetDocumentationCommentId();

        if (string.IsNullOrWhiteSpace(documentationId))
        {
            return null;
        }

        var symbolId =
            $"{owningProject.Project.Id.Id:N}:{documentationId}";

        return extractedSymbolIds.Contains(symbolId)
            ? symbolId
            : null;
    }

    // --------------------------------------------------
    // Find enclosing source symbol
    // --------------------------------------------------

    private static string? GetEnclosingSourceSymbolId(
        Project project,
        SemanticModel semanticModel,
        SyntaxNode node,
        HashSet<string> extractedSymbolIds,
        CancellationToken cancellationToken)
    {
        foreach (var ancestor in node.AncestorsAndSelf())
        {
            if (!IsSupportedDeclaration(ancestor))
            {
                continue;
            }

            var symbol = semanticModel.GetDeclaredSymbol(
                ancestor,
                cancellationToken
            );

            if (
                symbol is null
                || symbol.IsImplicitlyDeclared
            )
            {
                continue;
            }

            var symbolId = CreateSymbolId(
                project,
                symbol,
                ancestor
            );

            if (extractedSymbolIds.Contains(symbolId))
            {
                return symbolId;
            }
        }

        return null;
    }

    // --------------------------------------------------
    // Supported declarations
    // --------------------------------------------------

    private static bool IsSupportedDeclaration(
        SyntaxNode node)
    {
        return node is
            BaseTypeDeclarationSyntax
            or DelegateDeclarationSyntax
            or BaseMethodDeclarationSyntax
            or LocalFunctionStatementSyntax
            or PropertyDeclarationSyntax
            or IndexerDeclarationSyntax
            or EventDeclarationSyntax
            or VariableDeclaratorSyntax;
    }

    // --------------------------------------------------
    // Symbol IDs
    // Must match CSharpSymbolExtractor
    // --------------------------------------------------

    private static string CreateSymbolId(
        Project project,
        ISymbol symbol,
        SyntaxNode node)
    {
        var declarationId = symbol.GetDocumentationCommentId();

        var identity = declarationId
            ?? $"{symbol.ToDisplayString(SymbolDisplayFormat.FullyQualifiedFormat)}"
                + $"|{symbol.Kind}|{node.RawKind}|{node.SpanStart}";

        return $"{project.Id.Id:N}:{identity}";
    }

    // --------------------------------------------------
    // File paths
    // --------------------------------------------------

    private static string GetRelativeFilePath(
        string workspacePath,
        Document document)
    {
        if (string.IsNullOrWhiteSpace(document.FilePath))
        {
            return document.Name.Replace('\\', '/');
        }

        return Path.GetRelativePath(
            workspacePath,
            Path.GetFullPath(document.FilePath)
        ).Replace('\\', '/');
    }

    private static string? GetTargetFilePath(
        ISymbol targetSymbol)
    {
        var sourceLocation = targetSymbol.Locations
            .FirstOrDefault(location => location.IsInSource);

        if (sourceLocation?.SourceTree?.FilePath is not string filePath)
        {
            return null;
        }

        if (string.IsNullOrWhiteSpace(filePath))
        {
            return null;
        }

        return filePath.Replace('\\', '/');
    }

    // --------------------------------------------------
    // Source line
    // --------------------------------------------------

    private static int GetLine(SyntaxNode node)
    {
        return node.GetLocation()
            .GetLineSpan()
            .StartLinePosition.Line + 1;
    }

    // --------------------------------------------------
    // Internal project compilation
    // --------------------------------------------------

    private sealed record ProjectCompilation(
        Project Project,
        Compilation Compilation
    );
}