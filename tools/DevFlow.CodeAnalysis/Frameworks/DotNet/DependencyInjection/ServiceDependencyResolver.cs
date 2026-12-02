using DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection.Models;

namespace DevFlow.CodeAnalysis.Frameworks.DotNet.DependencyInjection;

public sealed class ServiceDependencyResolver
{
    private const string Singleton = "Singleton";
    private const string Scoped = "Scoped";

    public IReadOnlyList<ServiceDependency> Resolve(
        IReadOnlyList<ServiceRegistration> registrations,
        IReadOnlyList<ConstructorDependency> constructorDependencies)
    {
        ArgumentNullException.ThrowIfNull(registrations);
        ArgumentNullException.ThrowIfNull(constructorDependencies);

        var dependencies = new List<ServiceDependency>(
            constructorDependencies.Count);

        foreach (var constructorDependency in constructorDependencies)
        {
            var serviceType = NormalizeTypeName(
                constructorDependency.ServiceType);

            var matchingRegistrations = registrations
                .Where(registration =>
                    !registration.IsKeyed &&
                    Matches(registration.ServiceType, serviceType))
                .ToList();

            var isCollection = constructorDependency.IsCollection;

            var resolutionStatus = GetResolutionStatus(
                serviceType,
                isCollection,
                constructorDependency.IsOptional,
                constructorDependency.HasDefaultValue,
                matchingRegistrations,
                registrations);

            var consumerLifetime = FindConsumerLifetime(
                constructorDependency.ConsumerType,
                registrations);

            var dependencyLifetime = GetDependencyLifetime(
                matchingRegistrations);

            var hasLifetimeMismatch = HasLifetimeMismatch(
                consumerLifetime,
                matchingRegistrations);

            var lifetimeIssue = hasLifetimeMismatch
                ? CreateLifetimeIssue(
                    constructorDependency.ConsumerType,
                    serviceType,
                    consumerLifetime)
                : null;

            dependencies.Add(new ServiceDependency
            {
                DependencyId = constructorDependency.DependencyId,
                ConsumerType = constructorDependency.ConsumerType,
                ServiceType = serviceType,
                ResolutionStatus = resolutionStatus,
                RegistrationIds = matchingRegistrations
                    .Select(registration => registration.RegistrationId)
                    .Distinct(StringComparer.Ordinal)
                    .ToList(),
                ConsumerLifetime = consumerLifetime,
                DependencyLifetime = dependencyLifetime,
                IsCollection = isCollection,
                HasLifetimeMismatch = hasLifetimeMismatch,
                LifetimeIssue = lifetimeIssue
            });
        }

        return dependencies;
    }

    // --------------------------------------------------
    // Dependency resolution
    // --------------------------------------------------

    private static string GetResolutionStatus(
        string serviceType,
        bool isCollection,
        bool isOptional,
        bool hasDefaultValue,
        IReadOnlyList<ServiceRegistration> matchingRegistrations,
        IReadOnlyList<ServiceRegistration> allRegistrations)
    {
        if (matchingRegistrations.Count > 0)
        {
            return isCollection
                ? "RegisteredCollection"
                : "Registered";
        }

        // Microsoft DI resolves an empty IEnumerable<T>
        // when no registrations exist for T.
        if (isCollection)
        {
            return "EmptyCollection";
        }

        if (IsFrameworkProvided(serviceType, allRegistrations))
        {
            return "FrameworkProvided";
        }

        if (isOptional || hasDefaultValue)
        {
            return "OptionalDefault";
        }

        return "Missing";
    }

    private static bool Matches(
        string? registeredServiceType,
        string requestedServiceType)
    {
        if (string.IsNullOrWhiteSpace(registeredServiceType))
        {
            return false;
        }

        var registered = NormalizeTypeName(registeredServiceType);
        var requested = NormalizeTypeName(requestedServiceType);

        // Exact service match.
        if (string.Equals(
            registered,
            requested,
            StringComparison.Ordinal))
        {
            return true;
        }

        // Open generic registration, for example:
        // IRepository<T> -> IRepository<Customer>
        if (registered.EndsWith("<>", StringComparison.Ordinal))
        {
            var genericPrefix = registered[..^2];

            return requested.StartsWith(
                       genericPrefix + "<",
                       StringComparison.Ordinal) &&
                   requested.EndsWith(
                       ">",
                       StringComparison.Ordinal);
        }

        return false;
    }

    // --------------------------------------------------
    // Consumer lifetime
    // --------------------------------------------------

    private static string? FindConsumerLifetime(
        string consumerType,
        IReadOnlyList<ServiceRegistration> registrations)
    {
        var normalizedConsumerType = NormalizeTypeName(consumerType);

        var consumerRegistrations = registrations
            .Where(registration =>
                IsConsumerRegistration(
                    registration,
                    normalizedConsumerType))
            .Select(registration => registration.Lifetime)
            .Where(lifetime => !string.IsNullOrWhiteSpace(lifetime))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToList();

        // Only report a lifetime when the static registrations
        // provide one unambiguous answer.
        return consumerRegistrations.Count == 1
            ? consumerRegistrations[0]
            : null;
    }

    private static bool IsConsumerRegistration(
        ServiceRegistration registration,
        string normalizedConsumerType)
    {
        if (string.Equals(
            NormalizeTypeName(registration.ServiceType),
            normalizedConsumerType,
            StringComparison.Ordinal))
        {
            return true;
        }

        return !string.IsNullOrWhiteSpace(registration.ImplementationType) &&
               string.Equals(
                   NormalizeTypeName(registration.ImplementationType),
                   normalizedConsumerType,
                   StringComparison.Ordinal);
    }

    // --------------------------------------------------
    // Dependency lifetime
    // --------------------------------------------------

    private static string? GetDependencyLifetime(
        IReadOnlyList<ServiceRegistration> registrations)
    {
        var lifetimes = registrations
            .Select(registration => registration.Lifetime)
            .Where(lifetime => !string.IsNullOrWhiteSpace(lifetime))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToList();

        return lifetimes.Count switch
        {
            0 => null,
            1 => lifetimes[0],
            _ => "Mixed"
        };
    }

    private static bool HasLifetimeMismatch(
        string? consumerLifetime,
        IReadOnlyList<ServiceRegistration> dependencyRegistrations)
    {
        // The primary captive-dependency case checked here:
        // Singleton consumer directly depending on Scoped service.
        if (!string.Equals(
            consumerLifetime,
            Singleton,
            StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        return dependencyRegistrations.Any(registration =>
            string.Equals(
                registration.Lifetime,
                Scoped,
                StringComparison.OrdinalIgnoreCase));
    }

    private static string CreateLifetimeIssue(
        string consumerType,
        string dependencyType,
        string? consumerLifetime)
    {
        return
            $"{consumerLifetime} service '{consumerType}' directly depends " +
            $"on scoped service '{dependencyType}'.";
    }

    // --------------------------------------------------
    // Framework-provided services
    // --------------------------------------------------

    private static bool IsFrameworkProvided(
        string serviceType,
        IReadOnlyList<ServiceRegistration> registrations)
    {
        var normalizedType = NormalizeTypeName(serviceType);

        // Built-in dependency injection services.
        if (IsOneOf(
            normalizedType,
            "System.IServiceProvider",
            "Microsoft.Extensions.DependencyInjection.IServiceScopeFactory",
            "Microsoft.Extensions.DependencyInjection.IServiceProviderIsService",
            "Microsoft.Extensions.DependencyInjection.IServiceProviderIsKeyedService"))
        {
            return true;
        }

        // Configuration services commonly registered by the host.
        if (IsOneOf(
            normalizedType,
            "Microsoft.Extensions.Configuration.IConfiguration",
            "Microsoft.Extensions.Configuration.IConfigurationRoot"))
        {
            return true;
        }

        // Generic host services.
        if (IsOneOf(
            normalizedType,
            "Microsoft.Extensions.Hosting.IHostEnvironment",
            "Microsoft.Extensions.Hosting.IHostingEnvironment",
            "Microsoft.AspNetCore.Hosting.IWebHostEnvironment",
            "Microsoft.AspNetCore.Hosting.IHostingEnvironment",
            "Microsoft.Extensions.Hosting.IHostApplicationLifetime"))
        {
            return true;
        }

        // Logging services.
        if (normalizedType ==
            "Microsoft.Extensions.Logging.ILoggerFactory")
        {
            return true;
        }

        if (IsGenericType(
            normalizedType,
            "Microsoft.Extensions.Logging.ILogger"))
        {
            return true;
        }

        // Options services supplied by Microsoft.Extensions.Options.
        if (IsGenericType(
                normalizedType,
                "Microsoft.Extensions.Options.IOptions") ||
            IsGenericType(
                normalizedType,
                "Microsoft.Extensions.Options.IOptionsSnapshot") ||
            IsGenericType(
                normalizedType,
                "Microsoft.Extensions.Options.IOptionsMonitor") ||
            IsGenericType(
                normalizedType,
                "Microsoft.Extensions.Options.IOptionsFactory") ||
            IsGenericType(
                normalizedType,
                "Microsoft.Extensions.Options.IOptionsMonitorCache"))
        {
            return true;
        }

        // EF Core DbContextOptions<TContext> is provided by
        // AddDbContext / AddDbContextFactory registrations.
        if (IsGenericType(
                normalizedType,
                "Microsoft.EntityFrameworkCore.DbContextOptions") &&
            HasEntityFrameworkContextRegistration(registrations))
        {
            return true;
        }

        return false;
    }

    private static bool HasEntityFrameworkContextRegistration(
        IReadOnlyList<ServiceRegistration> registrations)
    {
        return registrations.Any(registration =>
            registration.RegistrationMethod.Contains(
                "AddDbContext",
                StringComparison.Ordinal) ||
            registration.RegistrationMethod.Contains(
                "AddDbContextFactory",
                StringComparison.Ordinal));
    }

    // --------------------------------------------------
    // Type-name helpers
    // --------------------------------------------------

    private static bool IsGenericType(
        string typeName,
        string genericTypeName)
    {
        return typeName.StartsWith(
                   genericTypeName + "<",
                   StringComparison.Ordinal) &&
               typeName.EndsWith(
                   ">",
                   StringComparison.Ordinal);
    }

    private static bool IsOneOf(
        string value,
        params string[] candidates)
    {
        return candidates.Contains(
            value,
            StringComparer.Ordinal);
    }

    private static string NormalizeTypeName(string? typeName)
    {
        if (string.IsNullOrWhiteSpace(typeName))
        {
            return string.Empty;
        }

        return typeName
            .Replace("global::", string.Empty, StringComparison.Ordinal)
            .Replace(" ", string.Empty, StringComparison.Ordinal)
            .Trim();
    }
}