
using DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection.Models;

using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

namespace DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection;

public sealed class ServiceRegistrationExtractor
{
    private static readonly SymbolDisplayFormat DisplayFormat =
        SymbolDisplayFormat.FullyQualifiedFormat;

    public async Task<IReadOnlyList<ServiceRegistration>> ExtractAsync(
        Languages.CSharp.CSharpAnalysisContext context,
        CancellationToken cancellationToken = default)
    {
        var registrations = new List<ServiceRegistration>();
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        var order = 0;

        foreach (var project in context.CSharpProjects.OrderBy(x => x.Name))
        {
            foreach (var document in project.Documents
                         .OrderBy(x => x.FilePath ?? x.Name))
            {
                cancellationToken.ThrowIfCancellationRequested();

                if (string.IsNullOrWhiteSpace(document.FilePath))
                {
                    continue;
                }

                var root = await document.GetSyntaxRootAsync(cancellationToken);

                var semanticModel = await document.GetSemanticModelAsync(
                    cancellationToken
                );

                if (root is null || semanticModel is null)
                {
                    continue;
                }

                var compilation = semanticModel.Compilation;

                foreach (var invocation in root.DescendantNodes()
                             .OfType<InvocationExpressionSyntax>()
                             .OrderBy(x => x.SpanStart))
                {
                    cancellationToken.ThrowIfCancellationRequested();

                    var symbol = semanticModel.GetSymbolInfo(
                        invocation,
                        cancellationToken
                    ).Symbol as IMethodSymbol;

                    if (symbol is null)
                    {
                        continue;
                    }

                    var method = symbol.ReducedFrom ?? symbol;

                    if (!IsServiceCollectionExtension(method, compilation))
                    {
                        continue;
                    }

                    var extracted = ExtractRegistration(
                        invocation,
                        symbol,
                        method,
                        semanticModel,
                        project.Name,
                        cancellationToken
                    );

                    foreach (var registration in extracted)
                    {
                        if (!seen.Add(registration.RegistrationId))
                        {
                            continue;
                        }

                        registrations.Add(
                            CopyWithOrder(registration, order++)
                        );
                    }
                }
            }
        }

        return registrations;
    }

    private static bool IsServiceCollectionExtension(
        IMethodSymbol method,
        Compilation compilation)
    {
        var extensionMethod = method.ReducedFrom ?? method;

        if (!extensionMethod.IsExtensionMethod ||
            extensionMethod.Parameters.Length == 0)
        {
            return false;
        }

        var serviceCollectionType = compilation.GetTypeByMetadataName(
            "Microsoft.Extensions.DependencyInjection.IServiceCollection"
        );

        var parameterType = extensionMethod.Parameters[0].Type;

        if (serviceCollectionType is not null)
        {
            return SymbolEqualityComparer.Default.Equals(
                parameterType,
                serviceCollectionType
            );
        }

        return parameterType.ToDisplayString() ==
               "Microsoft.Extensions.DependencyInjection.IServiceCollection";
    }

    private static List<ServiceRegistration> ExtractRegistration(
        InvocationExpressionSyntax invocation,
        IMethodSymbol symbol,
        IMethodSymbol method,
        SemanticModel semanticModel,
        string projectName,
        CancellationToken cancellationToken)
    {
        var name = method.Name;

        if (!method.ContainingNamespace.ToDisplayString().StartsWith(
                "Microsoft.Extensions.DependencyInjection",
                StringComparison.Ordinal))
        {
            return [];
        }

        if (name == "TryAddEnumerable")
        {
            return TryExtractEnumerableRegistration(
                invocation,
                semanticModel,
                projectName,
                cancellationToken
            );
        }

        if (TryGetLifetime(name, out var lifetime))
        {
            var registration = TryExtractServiceRegistration(
                invocation,
                symbol,
                method,
                semanticModel,
                projectName,
                lifetime,
                cancellationToken
            );

            return registration is null ? [] : [registration];
        }

        if (name == "AddHostedService")
        {
            return ExtractHostedService(
                invocation,
                symbol,
                semanticModel,
                projectName
            );
        }

        if (name is "AddDbContext"
            or "AddDbContextPool"
            or "AddDbContextFactory"
            or "AddPooledDbContextFactory")
        {
            return ExtractDbContextRegistration(
                invocation,
                symbol,
                method,
                semanticModel,
                projectName
            );
        }

        if (name == "AddHttpClient")
        {
            return ExtractHttpClientRegistration(
                invocation,
                symbol,
                semanticModel,
                projectName
            );
        }

        if (name == "AddHttpContextAccessor")
        {
            return
            [
                CreateRegistration(
                    invocation,
                    semanticModel,
                    projectName,
                    "Microsoft.AspNetCore.Http.IHttpContextAccessor",
                    "Microsoft.AspNetCore.Http.HttpContextAccessor",
                    "Singleton",
                    "Framework",
                    name,
                    false,
                    false,
                    null
                )
            ];
        }

        return ExtractKnownFrameworkRegistration(
            invocation,
            method,
            semanticModel,
            projectName
        );
    }

    // --------------------------------------------------
    // Standard service registrations
    // --------------------------------------------------

    private static ServiceRegistration? TryExtractServiceRegistration(
        InvocationExpressionSyntax invocation,
        IMethodSymbol symbol,
        IMethodSymbol method,
        SemanticModel semanticModel,
        string projectName,
        string lifetime,
        CancellationToken cancellationToken)
    {
        // Use the bound invocation symbol for actual generic arguments.
        var typeArguments = symbol.TypeArguments;

        ITypeSymbol? serviceType = typeArguments.Length > 0
            ? typeArguments[0]
            : null;

        ITypeSymbol? implementationType = typeArguments.Length > 1
            ? typeArguments[1]
            : null;

        var factoryArgument = FindArgument(
            invocation,
            symbol,
            "implementationFactory"
        );

        var instanceArgument = FindArgument(
            invocation,
            symbol,
            "implementationInstance"
        );

        var serviceTypeArgument = FindArgument(
            invocation,
            symbol,
            "serviceType"
        );

        var implementationTypeArgument = FindArgument(
            invocation,
            symbol,
            "implementationType"
        );

        if (serviceType is null)
        {
            serviceType = GetTypeOfArgument(
                serviceTypeArgument,
                semanticModel,
                cancellationToken
            );
        }

        if (serviceType is null)
        {
            return null;
        }

        var isFactory = factoryArgument is not null;

        if (isFactory)
        {
            implementationType = InferFactoryReturnType(
                factoryArgument!,
                semanticModel,
                cancellationToken
            );
        }
        else if (implementationType is null &&
                 implementationTypeArgument is not null)
        {
            implementationType = GetTypeOfArgument(
                implementationTypeArgument,
                semanticModel,
                cancellationToken
            );
        }
        else if (implementationType is null &&
                 instanceArgument is not null)
        {
            implementationType = semanticModel.GetTypeInfo(
                instanceArgument.Expression,
                cancellationToken
            ).Type;
        }

        if (implementationType is null)
        {
            implementationType = serviceType;
        }

        var kind = isFactory
            ? "Factory"
            : instanceArgument is not null
                ? "Instance"
                : implementationTypeArgument is not null ||
                  typeArguments.Length > 1
                    ? "TypeMapping"
                    : "Self";

        var serviceKey = GetServiceKey(
            invocation,
            symbol,
            semanticModel,
            cancellationToken
        );

        return CreateRegistration(
            invocation,
            semanticModel,
            projectName,
            TypeName(serviceType),
            TypeName(implementationType),
            lifetime,
            kind,
            method.Name,
            isFactory,
            IsOpenGeneric(serviceType),
            serviceKey,
            method.Name.StartsWith(
                "TryAdd",
                StringComparison.Ordinal
            )
        );
    }

    // --------------------------------------------------
    // Hosted services
    // --------------------------------------------------

    private static List<ServiceRegistration> ExtractHostedService(
        InvocationExpressionSyntax invocation,
        IMethodSymbol symbol,
        SemanticModel semanticModel,
        string projectName)
    {
        // Use the bound invocation symbol, not ReducedFrom.
        if (symbol.TypeArguments.Length == 0)
        {
            return [];
        }

        var implementation = symbol.TypeArguments[0];

        return
        [
            CreateRegistration(
                invocation,
                semanticModel,
                projectName,
                "Microsoft.Extensions.Hosting.IHostedService",
                TypeName(implementation),
                "Singleton",
                "HostedService",
                symbol.Name,
                false,
                false,
                null
            )
        ];
    }

    // --------------------------------------------------
    // Entity Framework Core registrations
    // --------------------------------------------------

    private static List<ServiceRegistration> ExtractDbContextRegistration(
        InvocationExpressionSyntax invocation,
        IMethodSymbol symbol,
        IMethodSymbol method,
        SemanticModel semanticModel,
        string projectName)
    {
        // IMPORTANT:
        // The reduced/original extension method can contain TContext.
        // The bound invocation symbol contains the actual type argument.
        if (symbol.TypeArguments.Length == 0)
        {
            return [];
        }

        var contextType = symbol.TypeArguments[0];

        var isFactory = method.Name.Contains(
            "Factory",
            StringComparison.Ordinal
        );

        var lifetime = GetNamedLifetime(
            invocation,
            method,
            semanticModel,
            isFactory ? "lifetime" : "contextLifetime",
            isFactory ? "Singleton" : "Scoped"
        );

        if (isFactory)
        {
            var serviceType = ConstructGenericType(
                semanticModel.Compilation,
                "Microsoft.EntityFrameworkCore.IDbContextFactory`1",
                contextType
            );

            return
            [
                CreateRegistration(
                    invocation,
                    semanticModel,
                    projectName,
                    serviceType,
                    null,
                    lifetime,
                    "FrameworkFactory",
                    method.Name,
                    true,
                    false,
                    null
                )
            ];
        }

        // AddDbContext and AddDbContextPool register the DbContext type.
        return
        [
            CreateRegistration(
                invocation,
                semanticModel,
                projectName,
                TypeName(contextType),
                TypeName(contextType),
                lifetime,
                "Framework",
                method.Name,
                false,
                false,
                null
            )
        ];
    }

    // --------------------------------------------------
    // HttpClient registrations
    // --------------------------------------------------

    private static List<ServiceRegistration> ExtractHttpClientRegistration(
        InvocationExpressionSyntax invocation,
        IMethodSymbol symbol,
        SemanticModel semanticModel,
        string projectName)
    {
        // Use the constructed invocation symbol for generic registrations.
        if (symbol.TypeArguments.Length > 0)
        {
            var serviceType = symbol.TypeArguments[0];

            var implementationType = symbol.TypeArguments.Length > 1
                ? symbol.TypeArguments[1]
                : serviceType;

            return
            [
                CreateRegistration(
                    invocation,
                    semanticModel,
                    projectName,
                    TypeName(serviceType),
                    TypeName(implementationType),
                    "Transient",
                    "TypedHttpClient",
                    symbol.Name,
                    false,
                    false,
                    null
                )
            ];
        }

        return
        [
            CreateRegistration(
                invocation,
                semanticModel,
                projectName,
                "System.Net.Http.IHttpClientFactory",
                null,
                "Singleton",
                "Framework",
                symbol.Name,
                false,
                false,
                null
            )
        ];
    }

    // --------------------------------------------------
    // TryAddEnumerable registrations
    // --------------------------------------------------

    private static List<ServiceRegistration> TryExtractEnumerableRegistration(
        InvocationExpressionSyntax invocation,
        SemanticModel semanticModel,
        string projectName,
        CancellationToken cancellationToken)
    {
        var descriptorInvocation = invocation.ArgumentList.Arguments
            .SelectMany(x => x.Expression.DescendantNodesAndSelf())
            .OfType<InvocationExpressionSyntax>()
            .FirstOrDefault();

        if (descriptorInvocation is null)
        {
            return [];
        }

        var descriptorMethod = semanticModel.GetSymbolInfo(
            descriptorInvocation,
            cancellationToken
        ).Symbol as IMethodSymbol;

        if (descriptorMethod is null ||
            descriptorMethod.TypeArguments.Length == 0)
        {
            return [];
        }

        if (!TryGetLifetime(
                descriptorMethod.Name,
                out var lifetime))
        {
            return [];
        }

        var serviceType = descriptorMethod.TypeArguments[0];

        var implementationType = descriptorMethod.TypeArguments.Length > 1
            ? descriptorMethod.TypeArguments[1]
            : serviceType;

        return
        [
            CreateRegistration(
                invocation,
                semanticModel,
                projectName,
                TypeName(serviceType),
                TypeName(implementationType),
                lifetime,
                "Enumerable",
                "TryAddEnumerable",
                false,
                IsOpenGeneric(serviceType),
                null,
                true
            )
        ];
    }

    // --------------------------------------------------
    // Known framework registrations
    // --------------------------------------------------

    private static List<ServiceRegistration> ExtractKnownFrameworkRegistration(
        InvocationExpressionSyntax invocation,
        IMethodSymbol method,
        SemanticModel semanticModel,
        string projectName)
    {
        var name = method.Name;

        var registrations = new List<ServiceRegistration>();

        void Add(string serviceType, string lifetime, bool openGeneric = false)
        {
            registrations.Add(
                CreateRegistration(
                    invocation,
                    semanticModel,
                    projectName,
                    serviceType,
                    null,
                    lifetime,
                    "FrameworkFeature",
                    name,
                    false,
                    openGeneric,
                    null
                )
            );
        }

        switch (name)
        {
            case "AddLogging":
                Add(
                    "Microsoft.Extensions.Logging.ILoggerFactory",
                    "Singleton"
                );

                Add(
                    "Microsoft.Extensions.Logging.ILogger<>",
                    "Transient",
                    true
                );
                break;

            case "AddOptions":
                Add(
                    "Microsoft.Extensions.Options.IOptions<>",
                    "Singleton",
                    true
                );

                Add(
                    "Microsoft.Extensions.Options.IOptionsSnapshot<>",
                    "Scoped",
                    true
                );

                Add(
                    "Microsoft.Extensions.Options.IOptionsMonitor<>",
                    "Singleton",
                    true
                );

                Add(
                    "Microsoft.Extensions.Options.IOptionsFactory<>",
                    "Transient",
                    true
                );

                Add(
                    "Microsoft.Extensions.Options.IOptionsMonitorCache<>",
                    "Singleton",
                    true
                );
                break;

            case "AddAuthorization":
                Add(
                    "Microsoft.AspNetCore.Authorization.IAuthorizationService",
                    "Transient"
                );
                break;

            case "AddDataProtection":
                Add(
                    "Microsoft.AspNetCore.DataProtection.IDataProtectionProvider",
                    "Singleton"
                );
                break;

            case "AddMemoryCache":
                Add(
                    "Microsoft.Extensions.Caching.Memory.IMemoryCache",
                    "Singleton"
                );
                break;

            case "AddDistributedMemoryCache":
                Add(
                    "Microsoft.Extensions.Caching.Distributed.IDistributedCache",
                    "Singleton"
                );
                break;

            case "AddAuthentication":
                Add(
                    "Microsoft.AspNetCore.Authentication.IAuthenticationService",
                    "Scoped"
                );
                break;
        }

        return registrations;
    }

    // --------------------------------------------------
    // Lifetime helpers
    // --------------------------------------------------

    private static bool TryGetLifetime(
        string methodName,
        out string lifetime)
    {
        if (methodName.EndsWith(
                "Singleton",
                StringComparison.Ordinal))
        {
            lifetime = "Singleton";
            return true;
        }

        if (methodName.EndsWith(
                "Scoped",
                StringComparison.Ordinal))
        {
            lifetime = "Scoped";
            return true;
        }

        if (methodName.EndsWith(
                "Transient",
                StringComparison.Ordinal))
        {
            lifetime = "Transient";
            return true;
        }

        lifetime = string.Empty;
        return false;
    }

    private static bool IsOpenGeneric(ITypeSymbol type)
    {
        return type is INamedTypeSymbol named &&
               (named.IsUnboundGenericType ||
                named.TypeArguments.Any(x =>
                    x.TypeKind == TypeKind.TypeParameter));
    }

    // --------------------------------------------------
    // Type helpers
    // --------------------------------------------------

    private static string TypeName(ITypeSymbol? type)
    {
        return type?.ToDisplayString(DisplayFormat) ?? string.Empty;
    }

    private static string ConstructGenericType(
        Compilation compilation,
        string metadataName,
        ITypeSymbol argument)
    {
        var genericType = compilation.GetTypeByMetadataName(metadataName);

        if (genericType is INamedTypeSymbol named &&
            named.Arity == 1)
        {
            return TypeName(named.Construct(argument));
        }

        var typeName = metadataName
            .Replace("`1", string.Empty, StringComparison.Ordinal);

        return $"global::{typeName}<{TypeName(argument)}>";
    }

    private static TypeSyntax? UnwrapTypeOf(
        ExpressionSyntax? expression)
    {
        while (expression is ParenthesizedExpressionSyntax parenthesized)
        {
            expression = parenthesized.Expression;
        }

        return expression is TypeOfExpressionSyntax typeOf
            ? typeOf.Type
            : null;
    }

    private static ITypeSymbol? GetTypeOfArgument(
        ArgumentSyntax? argument,
        SemanticModel semanticModel,
        CancellationToken cancellationToken)
    {
        var typeSyntax = UnwrapTypeOf(argument?.Expression);

        return typeSyntax is null
            ? null
            : semanticModel.GetTypeInfo(
                typeSyntax,
                cancellationToken
            ).Type;
    }

    // --------------------------------------------------
    // Argument helpers
    // --------------------------------------------------

    private static ArgumentSyntax? FindArgument(
        InvocationExpressionSyntax invocation,
        IMethodSymbol method,
        params string[] parameterNames)
    {
        var offset = method.ReducedFrom is null && method.IsExtensionMethod
            ? 1
            : 0;

        for (var i = 0; i < invocation.ArgumentList.Arguments.Count; i++)
        {
            var parameterIndex = i + offset;

            if (parameterIndex >= method.Parameters.Length)
            {
                continue;
            }

            var parameterName = method.Parameters[parameterIndex].Name;

            if (parameterNames.Contains(
                    parameterName,
                    StringComparer.Ordinal))
            {
                return invocation.ArgumentList.Arguments[i];
            }
        }

        return null;
    }

    private static string? GetServiceKey(
        InvocationExpressionSyntax invocation,
        IMethodSymbol method,
        SemanticModel semanticModel,
        CancellationToken cancellationToken)
    {
        var argument = FindArgument(
            invocation,
            method,
            "serviceKey"
        );

        if (argument is null)
        {
            return null;
        }

        var constant = semanticModel.GetConstantValue(
            argument.Expression,
            cancellationToken
        );

        return constant.HasValue
            ? constant.Value?.ToString()
            : argument.Expression.ToString();
    }

    // --------------------------------------------------
    // Factory inference
    // --------------------------------------------------

    private static ITypeSymbol? InferFactoryReturnType(
        ArgumentSyntax argument,
        SemanticModel semanticModel,
        CancellationToken cancellationToken)
    {
        var expression = argument.Expression;

        ExpressionSyntax? returnExpression = expression switch
        {
            SimpleLambdaExpressionSyntax simple
                => simple.Body as ExpressionSyntax,

            ParenthesizedLambdaExpressionSyntax parenthesized
                => parenthesized.Body as ExpressionSyntax,

            AnonymousMethodExpressionSyntax anonymous
                => anonymous.Block.Statements
                    .OfType<ReturnStatementSyntax>()
                    .Select(x => x.Expression)
                    .FirstOrDefault(x => x is not null),

            _ => null
        };

        if (returnExpression is not null)
        {
            return semanticModel.GetTypeInfo(
                returnExpression,
                cancellationToken
            ).Type;
        }

        if (expression is SimpleLambdaExpressionSyntax simpleLambda &&
            simpleLambda.Body is BlockSyntax simpleBlock)
        {
            return GetBlockReturnType(
                simpleBlock,
                semanticModel,
                cancellationToken
            );
        }

        if (expression is ParenthesizedLambdaExpressionSyntax parenthesizedLambda &&
            parenthesizedLambda.Body is BlockSyntax parenthesizedBlock)
        {
            return GetBlockReturnType(
                parenthesizedBlock,
                semanticModel,
                cancellationToken
            );
        }

        var method = semanticModel.GetSymbolInfo(
            expression,
            cancellationToken
        ).Symbol as IMethodSymbol;

        return method?.ReturnType;
    }

    private static ITypeSymbol? GetBlockReturnType(
        BlockSyntax block,
        SemanticModel semanticModel,
        CancellationToken cancellationToken)
    {
        foreach (var statement in block.Statements.OfType<ReturnStatementSyntax>())
        {
            if (statement.Expression is null)
            {
                continue;
            }

            var type = semanticModel.GetTypeInfo(
                statement.Expression,
                cancellationToken
            ).Type;

            if (type is not null)
            {
                return type;
            }
        }

        return null;
    }

    // --------------------------------------------------
    // Named lifetime extraction
    // --------------------------------------------------

    private static string GetNamedLifetime(
        InvocationExpressionSyntax invocation,
        IMethodSymbol method,
        SemanticModel semanticModel,
        string parameterName,
        string defaultLifetime)
    {
        var argument = FindArgument(
            invocation,
            method,
            parameterName
        );

        if (argument is null)
        {
            return defaultLifetime;
        }

        var symbol = semanticModel.GetSymbolInfo(
            argument.Expression
        ).Symbol;

        if (symbol is IFieldSymbol field &&
            field.ContainingType.Name == "ServiceLifetime")
        {
            return field.Name;
        }

        var text = argument.Expression.ToString();

        if (text.EndsWith(
                ".Singleton",
                StringComparison.Ordinal))
        {
            return "Singleton";
        }

        if (text.EndsWith(
                ".Scoped",
                StringComparison.Ordinal))
        {
            return "Scoped";
        }

        if (text.EndsWith(
                ".Transient",
                StringComparison.Ordinal))
        {
            return "Transient";
        }

        return defaultLifetime;
    }

    // --------------------------------------------------
    // Registration creation
    // --------------------------------------------------

    private static ServiceRegistration CreateRegistration(
        InvocationExpressionSyntax invocation,
        SemanticModel semanticModel,
        string projectName,
        string serviceType,
        string? implementationType,
        string lifetime,
        string registrationKind,
        string registrationMethod,
        bool isFactory,
        bool isOpenGeneric,
        string? serviceKey,
        bool isConditional = false)
    {
        var location = invocation.GetLocation().GetLineSpan();

        var sourcePath = Path.GetFullPath(
            location.Path
        );

        var line = location.StartLinePosition.Line + 1;

        var column = location.StartLinePosition.Character + 1;

        var registrationId =
            $"{sourcePath}|{line}|{column}|{registrationMethod}|{serviceType}";

        return new ServiceRegistration
        {
            RegistrationId = registrationId,
            ServiceType = serviceType,
            ImplementationType = implementationType,
            Lifetime = lifetime,
            RegistrationKind = registrationKind,
            RegistrationMethod = registrationMethod,
            SourcePath = sourcePath,
            Line = line,
            ProjectName = projectName,
            RegistrationOrder = 0,
            IsFactory = isFactory,
            IsOpenGeneric = isOpenGeneric,
            IsConditional = isConditional,
            IsKeyed = serviceKey is not null,
            ServiceKey = serviceKey
        };
    }

    private static ServiceRegistration CopyWithOrder(
        ServiceRegistration registration,
        int order)
    {
        return new ServiceRegistration
        {
            RegistrationId = registration.RegistrationId,
            ServiceType = registration.ServiceType,
            ImplementationType = registration.ImplementationType,
            Lifetime = registration.Lifetime,
            RegistrationKind = registration.RegistrationKind,
            RegistrationMethod = registration.RegistrationMethod,
            SourcePath = registration.SourcePath,
            Line = registration.Line,
            ProjectName = registration.ProjectName,
            RegistrationOrder = order,
            IsFactory = registration.IsFactory,
            IsOpenGeneric = registration.IsOpenGeneric,
            IsConditional = registration.IsConditional,
            IsKeyed = registration.IsKeyed,
            ServiceKey = registration.ServiceKey
        };
    }
}