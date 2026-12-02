
using DevFlow.CodeAnalysis.Common;

using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

namespace DevFlow.CodeAnalysis.Languages.CSharp;

public sealed class CSharpSymbolExtractor
{
    public async Task<IReadOnlyList<CodeSymbol>> ExtractAsync(
        CSharpAnalysisContext context,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(context);

        var symbols = new Dictionary<string, CodeSymbol>(
            StringComparer.Ordinal
        );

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

                var filePath = GetRelativeFilePath(
                    context.Request.WorkspacePath,
                    document
                );

                foreach (var node in syntaxRoot.DescendantNodesAndSelf())
                {
                    cancellationToken.ThrowIfCancellationRequested();

                    if (!IsSupportedDeclaration(node))
                    {
                        continue;
                    }

                    ISymbol? symbol;
                    var isPositionalRecordProperty = false;

                    // Extract synthesized properties generated from
                    // positional record parameters.
                    if (
                        node is ParameterSyntax parameter
                        && parameter.Parent is ParameterListSyntax parameterList
                        && parameterList.Parent is RecordDeclarationSyntax record
                    )
                    {
                        var recordSymbol = semanticModel.GetDeclaredSymbol(
                            record,
                            cancellationToken
                        ) as INamedTypeSymbol;

                        symbol = recordSymbol?
                            .GetMembers(parameter.Identifier.ValueText)
                            .OfType<IPropertySymbol>()
                            .FirstOrDefault(property =>
                                property.DeclaringSyntaxReferences.Any(reference =>
                                    reference.GetSyntax(cancellationToken)
                                        is ParameterSyntax
                                )
                            );

                        if (symbol is null)
                        {
                            continue;
                        }

                        isPositionalRecordProperty = true;
                    }
                    else
                    {
                        symbol = semanticModel.GetDeclaredSymbol(
                            node,
                            cancellationToken
                        );
                    }

                    if (symbol is null)
                    {
                        continue;
                    }

                    // Ignore compiler-generated symbols except positional
                    // record properties explicitly handled above.
                    if (
                        symbol.IsImplicitlyDeclared
                        && !isPositionalRecordProperty
                    )
                    {
                        continue;
                    }

                    // Only retain actual fields and events, not local variables.
                    if (
                        node is VariableDeclaratorSyntax
                        && symbol is not IFieldSymbol
                        && symbol is not IEventSymbol
                    )
                    {
                        continue;
                    }

                    // Ignore the global namespace.
                    if (
                        symbol is INamespaceSymbol namespaceSymbol
                        && namespaceSymbol.IsGlobalNamespace
                    )
                    {
                        continue;
                    }

                    var kind = GetSymbolKind(node, symbol);

                    if (kind is null)
                    {
                        continue;
                    }

                    var symbolId = CreateSymbolId(
                        project,
                        symbol,
                        node
                    );

                    var location = node.GetLocation().GetLineSpan();

                    var startLine =
                        location.StartLinePosition.Line + 1;

                    var endLine =
                        location.EndLinePosition.Line + 1;

                    // Partial declarations and repeated namespace
                    // declarations share a semantic symbol ID.
                    // Preserve every declaration location.
                    if (symbols.TryGetValue(
                        symbolId,
                        out var existingSymbol))
                    {
                        AddDeclarationLocation(
                            existingSymbol,
                            filePath,
                            startLine,
                            endLine
                        );

                        continue;
                    }

                    var codeSymbol = new CodeSymbol
                    {
                        SymbolId = symbolId,
                        Name = symbol.Name,
                        QualifiedName = GetQualifiedName(symbol),
                        Kind = kind,
                        LanguageId = "csharp",
                        FilePath = filePath,
                        StartLine = startLine,
                        EndLine = endLine,
                        ParentSymbolId = CreateParentSymbolId(
                            project,
                            symbol.ContainingSymbol
                        ),
                        Signature = symbol.ToDisplayString(
                            SymbolDisplayFormat.CSharpErrorMessageFormat
                        ),
                        Metadata = BuildMetadata(
                            project,
                            symbol,
                            node,
                            filePath,
                            startLine,
                            endLine,
                            isPositionalRecordProperty
                        )
                    };

                    symbols.Add(
                        symbolId,
                        codeSymbol
                    );
                }
            }
        }

        return symbols.Values
            .OrderBy(symbol => symbol.FilePath)
            .ThenBy(symbol => symbol.StartLine)
            .ToList();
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
            or EnumMemberDeclarationSyntax
            or NamespaceDeclarationSyntax
            or FileScopedNamespaceDeclarationSyntax
            or VariableDeclaratorSyntax
            or ParameterSyntax;
    }

    // --------------------------------------------------
    // Symbol classification
    // --------------------------------------------------

    private static string? GetSymbolKind(
        SyntaxNode node,
        ISymbol symbol)
    {
        if (symbol is INamespaceSymbol)
        {
            return "namespace";
        }

        if (symbol is INamedTypeSymbol namedType)
        {
            if (node is RecordDeclarationSyntax)
            {
                return "record";
            }

            return namedType.TypeKind switch
            {
                TypeKind.Class => "class",
                TypeKind.Interface => "interface",
                TypeKind.Struct => "struct",
                TypeKind.Enum => "enum",
                TypeKind.Delegate => "delegate",
                _ => null
            };
        }

        if (symbol is IMethodSymbol method)
        {
            return method.MethodKind switch
            {
                MethodKind.Constructor => "constructor",
                MethodKind.StaticConstructor => "constructor",
                MethodKind.Destructor => "destructor",
                MethodKind.UserDefinedOperator => "operator",
                MethodKind.Conversion => "operator",
                MethodKind.LocalFunction => "local_function",
                _ => "method"
            };
        }

        if (symbol is IPropertySymbol)
        {
            return node is IndexerDeclarationSyntax
                ? "indexer"
                : "property";
        }

        if (symbol is IEventSymbol)
        {
            return "event";
        }

        if (symbol is IFieldSymbol field)
        {
            return field.ContainingType?.TypeKind == TypeKind.Enum
                ? "enum_member"
                : "field";
        }

        return null;
    }

    // --------------------------------------------------
    // Stable symbol identifiers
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

    private static string? CreateParentSymbolId(
        Project project,
        ISymbol? parent)
    {
        if (
            parent is null
            or IAssemblySymbol
            or IModuleSymbol
        )
        {
            return null;
        }

        if (
            parent is INamespaceSymbol namespaceSymbol
            && namespaceSymbol.IsGlobalNamespace
        )
        {
            return null;
        }

        var declarationId = parent.GetDocumentationCommentId();

        if (string.IsNullOrWhiteSpace(declarationId))
        {
            return null;
        }

        return $"{project.Id.Id:N}:{declarationId}";
    }

    // --------------------------------------------------
    // Qualified names
    // --------------------------------------------------

    private static string GetQualifiedName(ISymbol symbol)
    {
        if (symbol is INamespaceSymbol or INamedTypeSymbol)
        {
            return symbol.ToDisplayString(
                SymbolDisplayFormat.FullyQualifiedFormat
            );
        }

        var container = GetQualifiedContainer(
            symbol.ContainingSymbol
        );

        return string.IsNullOrEmpty(container)
            ? symbol.Name
            : $"{container}.{symbol.Name}";
    }

    private static string GetQualifiedContainer(ISymbol? symbol)
    {
        if (symbol is null)
        {
            return string.Empty;
        }

        if (
            symbol is INamespaceSymbol namespaceSymbol
            && namespaceSymbol.IsGlobalNamespace
        )
        {
            return string.Empty;
        }

        if (symbol is INamespaceSymbol or INamedTypeSymbol)
        {
            return symbol.ToDisplayString(
                SymbolDisplayFormat.FullyQualifiedFormat
            );
        }

        var parent = GetQualifiedContainer(
            symbol.ContainingSymbol
        );

        return string.IsNullOrEmpty(parent)
            ? symbol.Name
            : $"{parent}.{symbol.Name}";
    }

    // --------------------------------------------------
    // File paths
    // --------------------------------------------------

    private static string GetRelativeFilePath(
        string workspacePath,
        Document document)
    {
        var documentPath = document.FilePath;

        if (string.IsNullOrWhiteSpace(documentPath))
        {
            return document.Name.Replace('\\', '/');
        }

        var fullPath = Path.GetFullPath(documentPath);

        return Path.GetRelativePath(
            workspacePath,
            fullPath
        ).Replace('\\', '/');
    }

    // --------------------------------------------------
    // Metadata extraction
    // --------------------------------------------------

    private static Dictionary<string, object?> BuildMetadata(
        Project project,
        ISymbol symbol,
        SyntaxNode node,
        string filePath,
        int startLine,
        int endLine,
        bool isPositionalRecordProperty)
    {
        var locations = new List<Dictionary<string, object?>>
        {
            new()
            {
                ["file_path"] = filePath,
                ["start_line"] = startLine,
                ["end_line"] = endLine
            }
        };

        var metadata = new Dictionary<string, object?>
        {
            ["project_name"] = project.Name,
            ["symbol_kind"] = symbol.Kind.ToString(),
            ["accessibility"] = symbol.DeclaredAccessibility.ToString(),
            ["is_static"] = symbol.IsStatic,
            ["is_implicitly_declared"] = symbol.IsImplicitlyDeclared,
            ["documentation_id"] = symbol.GetDocumentationCommentId(),
            ["declaration_locations"] = locations
        };

        if (isPositionalRecordProperty)
        {
            metadata["is_synthesized_positional_record_property"] = true;
        }

        // Type-specific information.
        if (symbol is INamedTypeSymbol namedType)
        {
            metadata["type_kind"] =
                namedType.TypeKind.ToString();

            metadata["is_record"] =
                node is RecordDeclarationSyntax;

            metadata["is_generic"] =
                namedType.IsGenericType;

            metadata["base_type"] =
                namedType.BaseType?.ToDisplayString(
                    SymbolDisplayFormat.FullyQualifiedFormat
                );

            metadata["interfaces"] =
                namedType.Interfaces
                    .Select(item => item.ToDisplayString(
                        SymbolDisplayFormat.FullyQualifiedFormat
                    ))
                    .ToArray();

            metadata["type_parameters"] =
                namedType.TypeParameters
                    .Select(parameter => parameter.Name)
                    .ToArray();
        }

        // Method-specific information.
        if (symbol is IMethodSymbol method)
        {
            metadata["method_kind"] =
                method.MethodKind.ToString();

            metadata["return_type"] =
                method.ReturnType.ToDisplayString(
                    SymbolDisplayFormat.FullyQualifiedFormat
                );

            metadata["is_async"] = method.IsAsync;

            metadata["is_extension_method"] =
                method.IsExtensionMethod;

            metadata["parameters"] =
                method.Parameters.Select(parameter =>
                    new Dictionary<string, object?>
                    {
                        ["name"] = parameter.Name,
                        ["type"] = parameter.Type.ToDisplayString(
                            SymbolDisplayFormat.FullyQualifiedFormat
                        ),
                        ["ref_kind"] = parameter.RefKind.ToString(),
                        ["is_optional"] = parameter.IsOptional,
                        ["is_params"] = parameter.IsParams
                    }
                ).ToArray();
        }

        // Property-specific information.
        if (symbol is IPropertySymbol property)
        {
            metadata["property_type"] =
                property.Type.ToDisplayString(
                    SymbolDisplayFormat.FullyQualifiedFormat
                );

            metadata["has_getter"] =
                property.GetMethod is not null;

            metadata["has_setter"] =
                property.SetMethod is not null;

            metadata["is_indexer"] =
                property.IsIndexer;
        }

        // Field-specific information.
        if (symbol is IFieldSymbol field)
        {
            metadata["field_type"] =
                field.Type.ToDisplayString(
                    SymbolDisplayFormat.FullyQualifiedFormat
                );

            metadata["is_const"] =
                field.IsConst;

            metadata["is_readonly"] =
                field.IsReadOnly;
        }

        // Event-specific information.
        if (symbol is IEventSymbol eventSymbol)
        {
            metadata["event_type"] =
                eventSymbol.Type.ToDisplayString(
                    SymbolDisplayFormat.FullyQualifiedFormat
                );
        }

        return metadata;
    }

    // --------------------------------------------------
    // Partial declaration handling
    // --------------------------------------------------

    private static void AddDeclarationLocation(
        CodeSymbol existingSymbol,
        string filePath,
        int startLine,
        int endLine)
    {
        if (
            !existingSymbol.Metadata.TryGetValue(
                "declaration_locations",
                out var value
            )
            || value is not List<Dictionary<string, object?>> locations
        )
        {
            return;
        }

        var alreadyExists = locations.Any(location =>
            Equals(location.GetValueOrDefault("file_path"), filePath)
            && Equals(location.GetValueOrDefault("start_line"), startLine)
        );

        if (alreadyExists)
        {
            return;
        }

        locations.Add(
            new Dictionary<string, object?>
            {
                ["file_path"] = filePath,
                ["start_line"] = startLine,
                ["end_line"] = endLine
            }
        );
    }
}