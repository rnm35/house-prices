using System.Diagnostics;
using System.Globalization;
using System.Text.Json;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Logging.Console;
using Microsoft.Extensions.Options;

namespace HousePrices.Api;

/// <summary>
/// Logs as Cloud Logging reads them: one JSON object a line, with its severity, so warnings show as
/// warnings, and the request's trace, so each line links to Cloud Run's trace of that request.
/// Named values in the message become fields (jsonPayload.Event, jsonPayload.Ms...), which
/// log-based metrics read (infra/monitoring.tf).
/// </summary>
/// <remarks>
/// Of the logging scopes, only the trace fields are written. ASP.NET Core's own scopes hold the
/// request's path, such as the id of the home looked at, which isn't kept (see docs/security.md).
/// </remarks>
public sealed class CloudLogFormatter(IOptionsMonitor<ConsoleFormatterOptions> options) : ConsoleFormatter(Name)
{
    public new const string Name = "cloud";
    public const string TraceField = "logging.googleapis.com/trace";
    public const string SpanField = "logging.googleapis.com/spanId";
    public const string SampledField = "logging.googleapis.com/trace_sampled";
    private static readonly HashSet<string> Kept = [TraceField, SpanField, SampledField];

    public override void Write<TState>(in LogEntry<TState> entry, IExternalScopeProvider? scopes, TextWriter output)
    {
        var message = entry.Formatter(entry.State, entry.Exception);
        if (message is null && entry.Exception is null) return;
        using var buffer = new MemoryStream();
        using (var json = new Utf8JsonWriter(buffer))
        {
            json.WriteStartObject();
            json.WriteString("severity", Severity(entry.LogLevel));
            json.WriteString("message", entry.Exception is null ? message : $"{message}\n{entry.Exception}");
            json.WriteString("category", entry.Category);
            if (entry.State is IEnumerable<KeyValuePair<string, object?>> values)
                foreach (var (key, value) in values)
                    if (key != "{OriginalFormat}") Field(json, key, value);
            if (options.CurrentValue.IncludeScopes)
                scopes?.ForEachScope((scope, w) =>
                {
                    if (scope is IEnumerable<KeyValuePair<string, object?>> pairs)
                        foreach (var (key, value) in pairs)
                            if (Kept.Contains(key)) Field(w, key, value);
                }, json);
            json.WriteEndObject();
        }
        output.WriteLine(System.Text.Encoding.UTF8.GetString(buffer.ToArray()));
    }

    public static string Severity(LogLevel level) => level switch
    {
        LogLevel.Trace or LogLevel.Debug => "DEBUG",
        LogLevel.Information => "INFO",
        LogLevel.Warning => "WARNING",
        LogLevel.Error => "ERROR",
        LogLevel.Critical => "CRITICAL",
        _ => "DEFAULT",
    };

    private static void Field(Utf8JsonWriter json, string key, object? value)
    {
        switch (value)
        {
            case null: json.WriteNull(key); break;
            case bool b: json.WriteBoolean(key, b); break;
            case int or long or short or byte: json.WriteNumber(key, Convert.ToInt64(value, CultureInfo.InvariantCulture)); break;
            case double or float or decimal:
                json.WriteNumber(key, Math.Round(Convert.ToDouble(value, CultureInfo.InvariantCulture), 6)); break;
            default: json.WriteString(key, Convert.ToString(value, CultureInfo.InvariantCulture)); break;
        }
    }
}

/// <summary>The trace Cloud Run gives each request, in the fields Cloud Logging links logs to it by.</summary>
public static class CloudTrace
{
    /// <summary>From <c>traceparent</c> (W3C) or <c>X-Cloud-Trace-Context</c>; null if neither is there.</summary>
    public static IReadOnlyList<KeyValuePair<string, object?>>? From(IHeaderDictionary headers, string project)
    {
        string? trace = null, span = null;
        var sampled = false;
        // 00-<32 hex trace id>-<16 hex span id>-<flags>
        if (headers.TryGetValue("traceparent", out var parent) && parent.ToString().Split('-') is
            [_, { Length: 32 } t, { Length: 16 } s, { Length: 2 } flags])
            (trace, span, sampled) = (t, s, (Convert.ToByte(flags, 16) & 1) == 1);
        // <32 hex trace id>/<decimal span id>;o=<1 if sampled>
        else if (headers.TryGetValue("X-Cloud-Trace-Context", out var context) &&
                 context.ToString().Split('/', ';') is [{ Length: 32 } t2, var s2, ..] parts)
            (trace, span, sampled) = (t2, ulong.TryParse(s2, out var id) ? id.ToString("x16") : null,
                parts.Contains("o=1"));
        if (trace is null || !trace.All(Uri.IsHexDigit)) return null;
        var fields = new List<KeyValuePair<string, object?>>
        {
            new(CloudLogFormatter.TraceField, $"projects/{project}/traces/{trace}"),
            new(CloudLogFormatter.SampledField, sampled),
        };
        if (span is not null) fields.Add(new(CloudLogFormatter.SpanField, span));
        return fields;
    }
}

/// <summary>What a use of the AI cost, from its tokens, for the logs and the dashboard.</summary>
public static class AiPrices
{
    // Dollars per million tokens: input, output, cache read. Writing the cache costs 1.25 times input.
    private static readonly Dictionary<string, (double Input, double Output, double CacheRead)> PerMillion = new()
    {
        ["claude-haiku-5-5"] = (0.10, 0.50, 0.01),
        ["claude-sonnet-5-5"] = (2.00, 10.00, 0.10),
        ["claude-opus-5-5"] = (4.00, 20.00, 0.20),
    };

    /// <summary>Dollars, or null for a model not listed.</summary>
    public static double? Dollars(string model, AiTokens tokens) =>
        PerMillion.TryGetValue(model, out var p)
            ? (tokens.Input * p.Input + tokens.CacheWrite * p.Input * 1.25 + tokens.Output * p.Output
               + tokens.CacheRead * p.CacheRead) / 1e6
            : null;
}

/// <summary>Time spent on parts of a request, sent as a Server-Timing header (shown in a browser's developer tools).</summary>
public sealed class Timings
{
    private readonly List<(string Name, double Ms)> _parts = [];
    private readonly long _start = Stopwatch.GetTimestamp();

    /// <summary>Runs one part, timing it.</summary>
    public async Task<T> Time<T>(string name, Func<Task<T>> part)
    {
        var started = Stopwatch.GetTimestamp();
        try { return await part(); }
        finally { _parts.Add((name, Stopwatch.GetElapsedTime(started).TotalMilliseconds)); }
    }

    public T Time<T>(string name, Func<T> part)
    {
        var started = Stopwatch.GetTimestamp();
        try { return part(); }
        finally { _parts.Add((name, Stopwatch.GetElapsedTime(started).TotalMilliseconds)); }
    }

    public double Ms(string name) => _parts.Where(p => p.Name == name).Sum(p => p.Ms);
    public double TotalMs => Stopwatch.GetElapsedTime(_start).TotalMilliseconds;

    public string Header => string.Join(", ", _parts.GroupBy(p => p.Name)
        .Select(g => string.Create(CultureInfo.InvariantCulture, $"{g.Key};dur={g.Sum(p => p.Ms):0.0}")));
}

public static class CloudLogging
{
    /// <summary>On Cloud Run (K_SERVICE is set there), logs go out as JSON for Cloud Logging.</summary>
    public static void UseCloudLogging(this ILoggingBuilder logging)
    {
        logging.ClearProviders();
        logging.AddConsole(o => o.FormatterName = CloudLogFormatter.Name);
        logging.AddConsoleFormatter<CloudLogFormatter, ConsoleFormatterOptions>(o => o.IncludeScopes = true);
    }
}

/// <summary>The log lines metrics are made from: one for each search, estimate and use of the AI.</summary>
public static class Events
{
    public const string Category = "HousePrices.Api.Events";
}
