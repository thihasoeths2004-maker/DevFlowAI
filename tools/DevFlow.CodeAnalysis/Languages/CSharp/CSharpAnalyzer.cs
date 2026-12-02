
using DevFlow.CodeAnalysis.Common;
using DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection;

namespace DevFlow.CodeAnalysis.Languages.CSharp;

public sealed class CSharpAnalyzer : ICodeAnalyzer
{
    private readonly WorkspaceLoader _workspaceLoader;
    private readonly CSharpSymbolExtractor _symbolExtractor;
    private readonly CSharpRelationshipResolver _relationshipResolver;
    private readonly DotNetDependencyInjectionAnalyzer _dependencyInjectionAnalyzer;

    public string AnalyzerId => "csharp-roslyn";

    public CSharpAnalyzer()
        : this(
            new WorkspaceLoader(),
            new CSharpSymbolExtractor(),
            new CSharpRelationshipResolver(),
            new DotNetDependencyInjectionAnalyzer())
    {
    }

    public CSharpAnalyzer(
        WorkspaceLoader workspaceLoader,
        CSharpSymbolExtractor symbolExtractor,
        CSharpRelationshipResolver relationshipResolver)
        : this(
            workspaceLoader,
            symbolExtractor,
            relationshipResolver,
            new DotNetDependencyInjectionAnalyzer())
    {
    }

    public CSharpAnalyzer(
        WorkspaceLoader workspaceLoader,
        CSharpSymbolExtractor symbolExtractor,
        CSharpRelationshipResolver relationshipResolver,
        DotNetDependencyInjectionAnalyzer dependencyInjectionAnalyzer)
    {
        _workspaceLoader = workspaceLoader
            ?? throw new ArgumentNullException(nameof(workspaceLoader));

        _symbolExtractor = symbolExtractor
            ?? throw new ArgumentNullException(nameof(symbolExtractor));

        _relationshipResolver = relationshipResolver
            ?? throw new ArgumentNullException(nameof(relationshipResolver));

        _dependencyInjectionAnalyzer = dependencyInjectionAnalyzer
            ?? throw new ArgumentNullException(nameof(dependencyInjectionAnalyzer));
    }

    public bool Supports(AnalysisContext context)
    {
        if (context is null ||
            string.IsNullOrWhiteSpace(context.WorkspacePath) ||
            !Directory.Exists(context.WorkspacePath))
        {
            return false;
        }

        if (string.IsNullOrWhiteSpace(context.EntryPointPath))
        {
            return true;
        }

        var extension = Path.GetExtension(context.EntryPointPath);

        return extension.Equals(".sln", StringComparison.OrdinalIgnoreCase)
            || extension.Equals(".slnx", StringComparison.OrdinalIgnoreCase)
            || extension.Equals(".csproj", StringComparison.OrdinalIgnoreCase);
    }

    public async Task<AnalysisResult> AnalyzeAsync(
        AnalysisContext context,
        CancellationToken cancellationToken = default)
    {
        if (!Supports(context))
        {
            throw new InvalidOperationException(
                "The selected workspace is not supported by the C# analyzer.");
        }

        using var csharpContext = await _workspaceLoader.LoadAsync(
            context,
            cancellationToken);

        var symbols = await _symbolExtractor.ExtractAsync(
            csharpContext,
            cancellationToken);

        var relationships = await _relationshipResolver.ResolveAsync(
            csharpContext,
            symbols,
            cancellationToken);

        var dependencyInjection =
            await _dependencyInjectionAnalyzer.AnalyzeAsync(
                csharpContext,
                cancellationToken);

        var analyzedFiles = csharpContext.CSharpProjects
            .SelectMany(project => project.Documents)
            .Where(document => !string.IsNullOrWhiteSpace(document.FilePath))
            .Select(document => Path.GetFullPath(document.FilePath!))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .Count();

        return new AnalysisResult
        {
            WorkspacePath = context.WorkspacePath,
            Languages = ["csharp"],
            FilesAnalyzed = analyzedFiles,
            Symbols = symbols.ToList(),
            Relationships = relationships.ToList(),
            DependencyInjection = dependencyInjection,

            Warnings = csharpContext.Warnings
                .Concat(dependencyInjection.Warnings)
                .ToList()
        };
    }
}