
namespace DevFlow.CodeAnalysis.Common;

public interface ICodeAnalyzer
{
    string AnalyzerId { get; }

    bool Supports(AnalysisContext context);

    Task<AnalysisResult> AnalyzeAsync(
        AnalysisContext context,
        CancellationToken cancellationToken = default
    );
}