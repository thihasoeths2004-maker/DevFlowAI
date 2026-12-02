using DevFlow.CodeAnalysis.Common;

using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.MSBuild;

namespace DevFlow.CodeAnalysis.Languages.CSharp;

public sealed class CSharpAnalysisContext : IDisposable
{
    public required AnalysisContext Request { get; init; }

    public required MSBuildWorkspace Workspace { get; init; }

    public required Solution Solution { get; init; }

    public required string EntryPointPath { get; init; }

    public IReadOnlyList<string> Warnings { get; init; }
        = Array.Empty<string>();

    public IReadOnlyList<Project> Projects =>
        Solution.Projects.ToList();

    public IReadOnlyList<Project> CSharpProjects =>
        Solution.Projects
            .Where(project =>
                project.Language == LanguageNames.CSharp)
            .ToList();

    public void Dispose()
    {
        Workspace.Dispose();
    }
}