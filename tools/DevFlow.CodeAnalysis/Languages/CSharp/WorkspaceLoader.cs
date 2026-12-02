
using System.Collections.Concurrent;

using DevFlow.CodeAnalysis.Common;

using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.MSBuild;

namespace DevFlow.CodeAnalysis.Languages.CSharp;

public sealed class WorkspaceLoader
{
    private static readonly HashSet<string> IgnoredDirectories =
        new(StringComparer.OrdinalIgnoreCase)
        {
            ".git",
            ".vs",
            ".idea",
            ".venv",
            "venv",
            "node_modules",
            "bin",
            "obj",
            "packages",
            "dist",
            "build",
            "out",
            "TestResults"
        };

    private static readonly HashSet<string> SupportedEntryPointExtensions =
        new(StringComparer.OrdinalIgnoreCase)
        {
            ".sln",
            ".slnx",
            ".csproj"
        };

    public async Task<CSharpAnalysisContext> LoadAsync(
        AnalysisContext request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);

        var workspaceRoot = Path.GetFullPath(
            request.WorkspacePath
        );

        if (!Directory.Exists(workspaceRoot))
        {
            throw new DirectoryNotFoundException(
                $"Workspace directory does not exist: {workspaceRoot}"
            );
        }

        var entryPointPath = ResolveEntryPoint(
            workspaceRoot,
            request.EntryPointPath
        );

        var warnings = new ConcurrentQueue<string>();

        var workspace = MSBuildWorkspace.Create();

        workspace.RegisterWorkspaceFailedHandler(args =>
{
    warnings.Enqueue(
        $"{args.Diagnostic.Kind}: {args.Diagnostic.Message}"
    );
});

        try
        {
            Console.Error.WriteLine(
                $"Loading .NET workspace: {entryPointPath}"
            );

            Solution solution;

            var extension = Path.GetExtension(
                entryPointPath
            );

            if (
                extension.Equals(".sln", StringComparison.OrdinalIgnoreCase)
                || extension.Equals(".slnx", StringComparison.OrdinalIgnoreCase)
            )
            {
                solution = await workspace.OpenSolutionAsync(
                    entryPointPath,
                    cancellationToken: cancellationToken
                );
            }
            else
            {
                var project = await workspace.OpenProjectAsync(
                    entryPointPath,
                    cancellationToken: cancellationToken
                );

                solution = project.Solution;
            }

            var csharpProjects = solution.Projects
                .Where(project =>
                    project.Language == LanguageNames.CSharp)
                .ToList();

            Console.Error.WriteLine(
                $"Projects loaded: {solution.ProjectIds.Count}"
            );

            Console.Error.WriteLine(
                $"C# projects found: {csharpProjects.Count}"
            );

            if (csharpProjects.Count == 0)
            {
                warnings.Enqueue(
                    "No C# projects were found in the loaded workspace."
                );
            }

            return new CSharpAnalysisContext
            {
                Request = request,
                Workspace = workspace,
                Solution = solution,
                EntryPointPath = entryPointPath,
                Warnings = warnings.ToArray()
            };
        }
        catch
        {
            workspace.Dispose();
            throw;
        }
    }

    // --------------------------------------------------
    // Entry point resolution
    // --------------------------------------------------

    private static string ResolveEntryPoint(
        string workspaceRoot,
        string? requestedEntryPoint)
    {
        string entryPoint;

        if (!string.IsNullOrWhiteSpace(requestedEntryPoint))
        {
            entryPoint = Path.IsPathRooted(requestedEntryPoint)
                ? Path.GetFullPath(requestedEntryPoint)
                : Path.GetFullPath(
                    Path.Combine(
                        workspaceRoot,
                        requestedEntryPoint
                    )
                );
        }
        else
        {
            var solutionFiles = EnumerateProjectFiles(
                    workspaceRoot,
                    "*.sln"
                )
                .Concat(
                    EnumerateProjectFiles(
                        workspaceRoot,
                        "*.slnx"
                    )
                )
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .ToList();

            if (solutionFiles.Count > 1)
            {
                throw new InvalidOperationException(
                    "Multiple solution files were found. " +
                    "Specify the desired solution using EntryPointPath."
                );
            }

            if (solutionFiles.Count == 1)
            {
                entryPoint = solutionFiles[0];
            }
            else
            {
                var projectFiles = EnumerateProjectFiles(
                    workspaceRoot,
                    "*.csproj"
                ).ToList();

                if (projectFiles.Count == 0)
                {
                    throw new FileNotFoundException(
                        "No .sln, .slnx, or .csproj file was found."
                    );
                }

                if (projectFiles.Count > 1)
                {
                    throw new InvalidOperationException(
                        "Multiple .csproj files were found but no solution exists. " +
                        "Specify the desired project using EntryPointPath."
                    );
                }

                entryPoint = projectFiles[0];
            }
        }

        ValidateEntryPoint(
            workspaceRoot,
            entryPoint
        );

        return entryPoint;
    }

    // --------------------------------------------------
    // Safe project file discovery
    // --------------------------------------------------

    private static IEnumerable<string> EnumerateProjectFiles(
        string root,
        string pattern)
    {
        var pendingDirectories = new Stack<string>();

        pendingDirectories.Push(root);

        while (pendingDirectories.Count > 0)
        {
            var currentDirectory = pendingDirectories.Pop();

            string[] files;
            string[] directories;

            try
            {
                files = Directory
                    .EnumerateFiles(
                        currentDirectory,
                        pattern,
                        SearchOption.TopDirectoryOnly
                    )
                    .ToArray();

                directories = Directory
                    .EnumerateDirectories(
                        currentDirectory,
                        "*",
                        SearchOption.TopDirectoryOnly
                    )
                    .ToArray();
            }
            catch (UnauthorizedAccessException)
            {
                continue;
            }
            catch (IOException)
            {
                continue;
            }

            foreach (var file in files)
            {
                yield return Path.GetFullPath(file);
            }

            foreach (var directory in directories)
            {
                var directoryName = Path.GetFileName(
                    directory
                );

                if (
                    IgnoredDirectories.Contains(directoryName)
                    || directoryName.StartsWith('.')
                )
                {
                    continue;
                }

                try
                {
                    var attributes = File.GetAttributes(
                        directory
                    );

                    // Avoid following junctions and symbolic links.
                    if (
                        (attributes & FileAttributes.ReparsePoint) != 0
                    )
                    {
                        continue;
                    }
                }
                catch (IOException)
                {
                    continue;
                }
                catch (UnauthorizedAccessException)
                {
                    continue;
                }

                pendingDirectories.Push(directory);
            }
        }
    }

    // --------------------------------------------------
    // Entry point validation
    // --------------------------------------------------

    private static void ValidateEntryPoint(
        string workspaceRoot,
        string entryPoint)
    {
        if (!File.Exists(entryPoint))
        {
            throw new FileNotFoundException(
                $"Solution or project file does not exist: {entryPoint}"
            );
        }

        var extension = Path.GetExtension(entryPoint);

        if (!SupportedEntryPointExtensions.Contains(extension))
        {
            throw new InvalidOperationException(
                $"Unsupported workspace entry point: {extension}"
            );
        }

        var relativePath = Path.GetRelativePath(
            workspaceRoot,
            entryPoint
        );

        if (
            relativePath == ".."
            || relativePath.StartsWith(
                ".." + Path.DirectorySeparatorChar,
                StringComparison.Ordinal
            )
            || Path.IsPathRooted(relativePath)
        )
        {
            throw new InvalidOperationException(
                "The solution or project must be inside the selected workspace."
            );
        }
    }
}