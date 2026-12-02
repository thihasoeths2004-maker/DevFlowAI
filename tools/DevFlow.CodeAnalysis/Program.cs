
using System.Text.Json;

using DevFlow.CodeAnalysis.Common;
using DevFlow.CodeAnalysis.Languages.CSharp;

using Microsoft.Build.Locator;

internal static class Program
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase
    };

    public static async Task<int> Main(string[] args)
    {
        if (args.Length is < 1 or > 2)
        {
            Console.Error.WriteLine(
                "Usage: DevFlow.CodeAnalysis <workspace> [solution-or-project]"
            );

            return 2;
        }

        try
        {
            // Register MSBuild before accessing MSBuildWorkspace.
            if (!MSBuildLocator.IsRegistered)
            {
                if (!MSBuildLocator.CanRegister)
                {
                    throw new InvalidOperationException(
                        "MSBuildLocator cannot register an MSBuild instance."
                    );
                }

                var instance = MSBuildLocator.RegisterDefaults();

                Console.Error.WriteLine(
                    $"Registered MSBuild: {instance.Name}, version {instance.Version}"
                );
            }

            return await RunAnalysisAsync(args);
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine(
                $"Code analysis failed: {exception}"
            );

            return 1;
        }
    }

    private static async Task<int> RunAnalysisAsync(string[] args)
    {
        var workspaceRoot = Path.GetFullPath(args[0]);

        var request = new AnalysisContext
        {
            WorkspacePath = workspaceRoot,
            EntryPointPath = args.Length == 2
                ? Path.GetFullPath(
                    Path.IsPathRooted(args[1])
                        ? args[1]
                        : Path.Combine(workspaceRoot, args[1])
                )
                : null
        };

        // Create the C# analyzer.
        var analyzer = new CSharpAnalyzer();

        if (!analyzer.Supports(request))
        {
            throw new InvalidOperationException(
                "The C# analyzer does not support the supplied workspace."
            );
        }

        Console.Error.WriteLine(
            "Starting Roslyn C# semantic analysis..."
        );

        var result = await analyzer.AnalyzeAsync(request);

        // Diagnostics go to stderr. Stdout is reserved for JSON.
        Console.Error.WriteLine();
        Console.Error.WriteLine("========== ANALYSIS SUMMARY ==========");
        Console.Error.WriteLine(
            $"Analyzer: {analyzer.AnalyzerId}"
        );
        Console.Error.WriteLine(
            $"Files analyzed: {result.FilesAnalyzed}"
        );
        Console.Error.WriteLine(
            $"Symbols extracted: {result.Symbols.Count}"
        );
        Console.Error.WriteLine(
            $"Warnings: {result.Warnings.Count}"
        );
        Console.Error.WriteLine(
            "======================================"
        );

        // Return the normalized shared analysis contract.
        Console.Out.WriteLine(
            JsonSerializer.Serialize(
                result,
                JsonOptions
            )
        );


        Console.Error.WriteLine(
             $"DI registrations: {result.DependencyInjection.RegistrationCount}");

Console.Error.WriteLine(
    $"Constructor dependencies: {result.DependencyInjection.ConstructorDependencyCount}");

Console.Error.WriteLine(
    $"Missing DI dependencies: {result.DependencyInjection.MissingDependencyCount}");

Console.Error.WriteLine(
    $"DI lifetime mismatches: {result.DependencyInjection.LifetimeMismatchCount}");

        return 0;
    }
}