using System.Collections.Concurrent;
using System.Text.Json;
using HousePrices.Api;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Logging.Console;
using Microsoft.Extensions.Options;

namespace HousePrices.Tests;

public class TelemetryTests
{
    private sealed class Options(bool scopes) : IOptionsMonitor<ConsoleFormatterOptions>
    {
        public ConsoleFormatterOptions CurrentValue { get; } = new() { IncludeScopes = scopes };
        public ConsoleFormatterOptions Get(string? name) => CurrentValue;
        public IDisposable? OnChange(Action<ConsoleFormatterOptions, string?> listener) => null;
    }

    private static JsonElement Line(LogLevel level, string template, object?[] args, params object[] scopes)
    {
        var state = new FormattedState(template, args);
        var provider = new LoggerExternalScopeProvider();
        var opened = scopes.Select(provider.Push).ToList();
        using var output = new StringWriter();
        new CloudLogFormatter(new Options(true)).Write(
            new LogEntry<FormattedState>(level, "Test", default, state, null, (s, _) => s.ToString()), provider, output);
        opened.ForEach(o => o.Dispose());
        Assert.Single(output.ToString().TrimEnd().Split('\n'));
        return JsonDocument.Parse(output.ToString()).RootElement;
    }

    /// <summary>A message template with values, as ILogger makes them.</summary>
    private sealed class FormattedState(string template, object?[] args) : IReadOnlyList<KeyValuePair<string, object?>>
    {
        private readonly List<KeyValuePair<string, object?>> _pairs =
            [.. System.Text.RegularExpressions.Regex.Matches(template, @"\{(\w+)\}").Select((m, i) =>
                new KeyValuePair<string, object?>(m.Groups[1].Value, args[i])),
             new("{OriginalFormat}", template)];

        public KeyValuePair<string, object?> this[int index] => _pairs[index];
        public int Count => _pairs.Count;
        public IEnumerator<KeyValuePair<string, object?>> GetEnumerator() => _pairs.GetEnumerator();
        System.Collections.IEnumerator System.Collections.IEnumerable.GetEnumerator() => GetEnumerator();
        public override string ToString() => template;
    }

    [Fact]
    public void Lines_are_json_with_a_severity_and_the_messages_values_as_fields()
    {
        var line = Line(LogLevel.Warning, "{Event}: {Ms} ms, {Found} found", ["search", 12.34, 7]);
        Assert.Equal("WARNING", line.GetProperty("severity").GetString());
        Assert.Equal("search", line.GetProperty("Event").GetString());
        Assert.Equal(12.34, line.GetProperty("Ms").GetDouble());
        Assert.Equal(7, line.GetProperty("Found").GetInt32());
        Assert.False(line.TryGetProperty("{OriginalFormat}", out _));
    }

    [Fact]
    public void The_trace_is_kept_but_not_the_request_path()
    {
        var headers = new HeaderDictionary { ["traceparent"] = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01" };
        var line = Line(LogLevel.Information, "{Event}", ["estimate"],
            new Dictionary<string, object?> { ["RequestPath"] = "/api/homes/12345" },
            CloudTrace.From(headers, "my-project")!);

        Assert.Equal("projects/my-project/traces/0af7651916cd43dd8448eb211c80319c",
            line.GetProperty(CloudLogFormatter.TraceField).GetString());
        Assert.Equal("b7ad6b7169203331", line.GetProperty(CloudLogFormatter.SpanField).GetString());
        Assert.True(line.GetProperty(CloudLogFormatter.SampledField).GetBoolean());
        Assert.DoesNotContain("12345", line.GetRawText());
    }

    [Theory]
    [InlineData("traceparent", "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-00", "b7ad6b7169203331", false)]
    [InlineData("X-Cloud-Trace-Context", "0af7651916cd43dd8448eb211c80319c/1;o=1", "0000000000000001", true)]
    [InlineData("X-Cloud-Trace-Context", "0af7651916cd43dd8448eb211c80319c/255", "00000000000000ff", false)]
    public void Traces_are_read_from_either_header(string header, string value, string span, bool sampled)
    {
        var fields = CloudTrace.From(new HeaderDictionary { [header] = value }, "p")!.ToDictionary();
        Assert.Equal("projects/p/traces/0af7651916cd43dd8448eb211c80319c", fields[CloudLogFormatter.TraceField]);
        Assert.Equal(span, fields[CloudLogFormatter.SpanField]);
        Assert.Equal(sampled, fields[CloudLogFormatter.SampledField]);
    }

    [Theory]
    [InlineData("traceparent", "garbage")]
    [InlineData("X-Cloud-Trace-Context", "not-hex-not-hex-not-hex-not-hexx/1")]
    [InlineData("Other", "0af7651916cd43dd8448eb211c80319c/1")]
    public void Without_a_proper_trace_header_there_is_no_trace(string header, string value) =>
        Assert.Null(CloudTrace.From(new HeaderDictionary { [header] = value }, "p"));

    [Fact]
    public void AI_cost_comes_from_the_tokens_and_the_models_prices()
    {
        Assert.Equal(0.10 + 0.50 + 0.01 + 0.125, AiPrices.Dollars("claude-haiku-5-5", new(1_000_000, 1_000_000, 1_000_000, 1_000_000))!.Value, 9);
        Assert.Null(AiPrices.Dollars("some-other-model", new(1, 1, 1)));
    }

    /// <summary>Every log line the app writes, with its values.</summary>
    private sealed class Captured : ILoggerProvider
    {
        public readonly ConcurrentQueue<(string Category, Dictionary<string, object?> Values)> Lines = new();

        public ILogger CreateLogger(string category) => new One(this, category);
        public void Dispose() { }

        private sealed class One(Captured to, string category) : ILogger
        {
            public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
            public bool IsEnabled(LogLevel level) => true;

            public void Log<TState>(LogLevel level, EventId id, TState state, Exception? error, Func<TState, Exception?, string> format)
            {
                var values = state is IEnumerable<KeyValuePair<string, object?>> pairs ? pairs.ToDictionary() : [];
                values["message"] = format(state, error);
                to.Lines.Enqueue((category, values));
            }
        }
    }

    private sealed class App : Microsoft.AspNetCore.Mvc.Testing.WebApplicationFactory<Program>
    {
        public readonly Captured Logs = new();
        public readonly FakeHomeStore Store = new EndpointTests.App().Store;

        protected override void ConfigureWebHost(Microsoft.AspNetCore.Hosting.IWebHostBuilder builder)
        {
            builder.UseSetting("ModelFolder", EndpointTests.App.Folder);
            builder.ConfigureLogging(l => l.AddProvider(Logs));
            builder.ConfigureServices(s => s.AddSingleton<IHomeStore>(Store));
        }
    }

    [Fact]
    public async Task Searches_and_estimates_report_their_timings_and_log_nothing_about_the_visitor()
    {
        await using var app = new App();
        var client = app.CreateClient();
        var home = app.Store.Home(3);

        var search = await client.GetAsync($"/api/addresses?q={Uri.EscapeDataString(home.Address)}");
        Assert.Matches(@"^search;dur=\d+\.\d$", search.Headers.GetValues("Server-Timing").Single());
        var estimate = await client.GetAsync($"/api/homes/{home.Id}");
        Assert.Matches(@"^db;dur=\d+\.\d, model;dur=\d+\.\d$", estimate.Headers.GetValues("Server-Timing").Single());
        var similar = await client.GetAsync($"/api/homes/{home.Id}/similar-sales");
        Assert.Matches(@"^db;dur=\d+\.\d$", similar.Headers.GetValues("Server-Timing").Single());

        var events = app.Logs.Lines.Where(l => l.Category == Events.Category).Select(l => l.Values).ToList();
        Assert.Equal(["search", "estimate", "similar sales"], events.Select(e => (string)e["Event"]!));
        Assert.Contains(events, e => e.ContainsKey("ModelMs") && e.ContainsKey("DbMs") && e["Ms"] is double);
        // Nothing the visitor typed or looked at: not the address searched for, not the home's id.
        foreach (var (_, values) in app.Logs.Lines)
            foreach (var value in values.Values.Select(v => Convert.ToString(v, System.Globalization.CultureInfo.InvariantCulture) ?? ""))
            {
                Assert.DoesNotContain(home.Address, value);
                Assert.DoesNotContain($"/{home.Id}", value);
            }
    }
}
