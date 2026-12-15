using System.Diagnostics;
using System.IO.Compression;
using Microsoft.AspNetCore.ResponseCompression;
using System.Threading.RateLimiting;
using Anthropic;
using Anthropic.Exceptions;
using HousePrices.Api;
using HousePrices.Model;
using Npgsql;

var builder = WebApplication.CreateBuilder(args);
// On Cloud Run (which sets K_SERVICE), logs go out as JSON that Cloud Logging reads, each linked to
// its request's trace. GOOGLE_CLOUD_PROJECT names the project the traces are in.
var cloudProject = Environment.GetEnvironmentVariable("K_SERVICE") is { Length: > 0 }
    ? builder.Configuration["GOOGLE_CLOUD_PROJECT"] : null;
if (cloudProject is not null) builder.Logging.UseCloudLogging();
// Nothing sent to this site is large: the biggest is a pasted listing of 8,000 characters.
builder.WebHost.ConfigureKestrel(o => o.Limits.MaxRequestBodySize = 64 * 1024);

// The model bundle from `houseprices export`, relative to this project unless given in full.
var modelFolder = Path.GetFullPath(builder.Configuration["ModelFolder"] ?? "../../model", builder.Environment.ContentRootPath);
builder.Services.AddSingleton(_ => new Estimator(modelFolder));
// ConnectionStrings:Homes if given, otherwise the usual PGHOST, PGUSER, PGPASSWORD... settings.
builder.Services.AddSingleton(_ => NpgsqlDataSource.Create(
    builder.Configuration.GetConnectionString("Homes") is { Length: > 0 } text
        ? text : PostgresHomeStore.FromSettings(Environment.GetEnvironmentVariable)));
builder.Services.AddSingleton(s => new Streets(s.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IHomeStore>(s =>
    new PostgresHomeStore(s.GetRequiredService<NpgsqlDataSource>(), s.GetRequiredService<Streets>()));
builder.Services.AddSingleton<IVisits>(s => new PostgresVisits(s.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IScorecard>(s => new PostgresScorecard(s.GetRequiredService<NpgsqlDataSource>()));
var fingerprint = File.Exists(Path.Combine(modelFolder, "model.onnx")) ? ModelFingerprint.Of(modelFolder) : null;

// `HousePrices.Api score`: the monthly scorecard, run as a Cloud Run job from the same container,
// so it uses exactly the model and facts the site shows. See ScorecardJob.
if (args.FirstOrDefault() == "score")
{
    // Looking up tens of thousands of homes takes longer than a visitor would wait, so allow it.
    await using var db = NpgsqlDataSource.Create(new NpgsqlConnectionStringBuilder(
        builder.Configuration.GetConnectionString("Homes") is { Length: > 0 } homes
            ? homes : PostgresHomeStore.FromSettings(Environment.GetEnvironmentVariable))
    { CommandTimeout = 600 }.ConnectionString);
    using var model = new Estimator(modelFolder);
    using var http = new HttpClient { Timeout = TimeSpan.FromMinutes(5) };
    Environment.ExitCode = await ScorecardJob.Run(args, db, model, modelFolder, http, Console.Out, Console.Error, default);
    return;
}

// The AI features, when an Anthropic API key is set (ANTHROPIC_API_KEY). Asking the data also
// needs the `asker` login's password (ASKER_PASSWORD): that login can read only the ask schema.
var ai = AiSettings.From(builder.Configuration);
builder.Services.AddSingleton(ai);
builder.Services.AddSingleton<IAiUsage>(s => new PostgresAiUsage(s.GetRequiredService<NpgsqlDataSource>()));
if (builder.Configuration["ANTHROPIC_API_KEY"] is { Length: > 0 } anthropicKey)
{
    builder.Services.AddSingleton(_ => new AnthropicClient { ApiKey = anthropicKey, Timeout = TimeSpan.FromSeconds(60) });
    builder.Services.AddSingleton<IListingReader>(s => new ListingReader(
        s.GetRequiredService<AnthropicClient>(), s.GetRequiredService<IHomeStore>(), ai));
    if (Environment.GetEnvironmentVariable("ASKER_PASSWORD") is { Length: > 0 })
        builder.Services.AddSingleton<IAsker>(s => new Asker(
            s.GetRequiredService<AnthropicClient>(),
            new AskDatabase(NpgsqlDataSource.Create(AskDatabase.FromSettings(Environment.GetEnvironmentVariable))),
            ai));
}
// A few uses an hour for each visitor, so one person can't use up the day's allowance at once.
// Kept in memory only, by the address the request came from; nothing is stored.
builder.Services.AddRateLimiter(o =>
{
    o.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
    o.AddPolicy("ai", context => RateLimitPartition.GetFixedWindowLimiter(
        Visitor(context), _ => new FixedWindowRateLimiterOptions
        {
            PermitLimit = Math.Max(1, ai.PerVisitorHourly),
            Window = TimeSpan.FromHours(1),
        }));
    o.OnRejected = (rejected, _) =>
    {
        rejected.HttpContext.RequestServices.GetRequiredService<ILoggerFactory>().CreateLogger(Events.Category)
            .LogInformation("{Event} {Feature}: {Outcome}", "ai", rejected.HttpContext.Request.Path.Value?.Split('/')[^1], "visitor limit");
        return ValueTask.CompletedTask;
    };
});

// Map tiles: the key comes from OsMaps:Key (or the OsMaps__Key environment setting).
builder.Services.AddMemoryCache(o => o.SizeLimit = 200_000_000);  // bytes of tiles kept
builder.Services.AddHttpClient<MapTiles>(c => c.Timeout = TimeSpan.FromSeconds(10));

// The site's own files are sent compressed: the map's data shrinks from about 230 KB to under 100 KB.
// Not the API's answers: compressing those buys little, and compressed answers that echo what a
// visitor sent can leak secrets (BREACH). The site's files hold none.
builder.Services.AddResponseCompression(o =>
{
    o.EnableForHttps = true;
    o.MimeTypes = ResponseCompressionDefaults.MimeTypes.Concat(["image/svg+xml"]);
});
builder.Services.Configure<BrotliCompressionProviderOptions>(o => o.Level = CompressionLevel.Fastest);
builder.Services.Configure<GzipCompressionProviderOptions>(o => o.Level = CompressionLevel.Fastest);

var app = builder.Build();
// One line for each search, estimate and use of the AI: how long it took and how it went, never
// what was searched, which home, or what was asked. Log-based metrics count them (infra/monitoring.tf).
var events = app.Services.GetRequiredService<ILoggerFactory>().CreateLogger(Events.Category);
if (cloudProject is not null)
    app.Use(async (context, next) =>
    {
        if (CloudTrace.From(context.Request.Headers, cloudProject) is not { } trace)
        {
            await next();
            return;
        }
        using (events.BeginScope(trace)) await next();
    });
// Read the streets for address searches as soon as the app starts, not on the first search.
// Not where the test fake stands in for the database.
app.Lifetime.ApplicationStarted.Register(() =>
{
    if (app.Services.GetRequiredService<IHomeStore>() is PostgresHomeStore)
        _ = app.Services.GetRequiredService<Streets>().Index();
});

// No cookies, no third parties: the page may only load what this service sends.
app.Use(async (context, next) =>
{
    var headers = context.Response.Headers;
    headers.ContentSecurityPolicy =
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; " +
        "base-uri 'none'; form-action 'self'; object-src 'none'";
    headers.XContentTypeOptions = "nosniff";
    headers["Referrer-Policy"] = "no-referrer";
    headers["Cross-Origin-Opener-Policy"] = "same-origin";
    headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()";
    await next();
});
// Count the site being opened (the page itself, not its scripts, pictures or API calls).
app.Use(async (context, next) =>
{
    var opened = context.Request.Path == "/";  // read first: serving it renames it /index.html
    await next();
    if (opened && context.Response.StatusCode == StatusCodes.Status200OK)
        await context.RequestServices.GetRequiredService<IVisits>()
            .CountQuietly(context, VisitCounting.Page, app.Logger);
});
app.UseRateLimiter();
// The React site, built into wwwroot by `npm run build` in site/.
app.UseWhen(c => !c.Request.Path.StartsWithSegments("/api"), site => site.UseResponseCompression());
app.UseDefaultFiles();
app.UseStaticFiles();
// The scorecard is a page of the same site, at its own address.
app.MapFallbackToFile("/scorecard", "index.html");
app.MapFallbackToFile("/ask", "index.html");
app.MapFallbackToFile("/listing", "index.html");

var api = app.MapGroup("/api");

api.MapGet("/addresses", async (string? q, int? limit, IHomeStore store, HttpContext context, CancellationToken cancel) =>
{
    if (q is null || q.Trim().Length < 3)
        return Results.ValidationProblem(new Dictionary<string, string[]> { ["q"] = ["Give at least 3 characters."] });
    var timings = new Timings();
    var found = await timings.Time("search", () => store.Search(q, Math.Clamp(limit ?? 20, 1, 50), cancel));
    context.Response.Headers["Server-Timing"] = timings.Header;
    events.LogInformation("{Event}: {Found} found in {Ms} ms", "search", found.Count, Math.Round(timings.TotalMs, 1));
    return Results.Ok(found);
});

api.MapGet("/homes/{id:long}", async (
    long id, IHomeStore store, Estimator model, IVisits visits, HttpContext context, CancellationToken cancel) =>
{
    var timings = new Timings();
    if (await timings.Time("db", () => store.Get(id, cancel)) is not { } home) return Results.NotFound();
    await timings.Time("db", async () =>
    {
        await visits.CountQuietly(context, VisitCounting.Estimate, app.Logger);
        return true;
    });
    var (low, mid, high) = timings.Time("model", () => model.PredictLog([home.Facts])[0]);
    var why = timings.Time("model", () => Explanation.For(home, model.SimpleGuess(home.Facts), mid));
    context.Response.Headers["Server-Timing"] = timings.Header;
    events.LogInformation("{Event}: {Ms} ms ({DbMs} database, {ModelMs} model)", "estimate",
        Math.Round(timings.TotalMs, 1), Math.Round(timings.Ms("db"), 1), Math.Round(timings.Ms("model"), 1));
    return Results.Ok(new
    {
        home.Id,
        home.Address,
        home.Postcode,
        home.Facts.Type,
        home.Facts.Tenure,
        home.Where,
        Estimate = Estimate.FromLog(low, mid, high),
        Why = why,
    });
});

api.MapGet("/homes/{id:long}/similar-sales",
    async (long id, int? limit, IHomeStore store, HttpContext context, CancellationToken cancel) =>
    {
        var timings = new Timings();
        if (await timings.Time("db", () => store.Get(id, cancel)) is not { } home) return Results.NotFound();
        var sales = await timings.Time("db", () => store.SimilarNearby(home, Math.Clamp(limit ?? 10, 1, 50), cancel));
        context.Response.Headers["Server-Timing"] = timings.Header;
        events.LogInformation("{Event}: {Found} found in {Ms} ms", "similar sales", sales.Count, Math.Round(timings.TotalMs, 1));
        return Results.Ok(sales);
    });

api.MapGet("/map", (MapTiles tiles) => Results.Ok(new
{
    tiles.Available,
    Tiles = "/api/tiles/{z}/{x}/{y}.png",
    MapTiles.MinZoom,
    MapTiles.MaxZoom,
    MapTiles.Attribution,
}));

api.MapGet("/tiles/{z:int}/{x:int}/{y:int}.png",
    async (int z, int x, int y, MapTiles tiles, HttpContext context, CancellationToken cancel) =>
    {
        if (!tiles.Available) return Results.StatusCode(StatusCodes.Status503ServiceUnavailable);
        if (!MapTiles.Valid(z, x, y)) return Results.NotFound();
        if (await tiles.Get(z, x, y, cancel) is not { } png) return Results.NotFound();
        context.Response.Headers.CacheControl = $"public, max-age={(int)MapTiles.KeepFor.TotalSeconds}";
        return Results.File(png, "image/png");
    });

// Daily totals, public: there is nothing personal in them.
api.MapGet("/visits", async (int? days, IVisits visits, CancellationToken cancel) =>
    Results.Ok(await visits.Recent(Math.Clamp(days ?? 30, 1, 366), cancel)));

api.MapGet("/about", async (IHomeStore store, CancellationToken cancel) =>
{
    var about = new Dictionary<string, object?>((await store.About(cancel)).ToDictionary(p => p.Key, p => (object?)p.Value))
    {
        ["model"] = fingerprint,
    };
    return Results.Ok(about);
});

// How close the estimates shown were to the sales each monthly file added. Public.
api.MapGet("/scorecard", async (IScorecard scorecard, CancellationToken cancel) => Results.Ok(await scorecard.Read(cancel)));

// The AI features: whether they are on, and how many uses are left today.
api.MapGet("/ai", async (IAiUsage usage, HttpContext context, CancellationToken cancel) => Results.Ok(new
{
    Ask = context.RequestServices.GetService<IAsker>() is not null,
    Listing = context.RequestServices.GetService<IListingReader>() is not null,
    ai.Model,
    ai.DailyLimit,
    LeftToday = Math.Max(0, ai.DailyLimit - await usage.UsedToday(cancel)),
}));

api.MapPost("/ask", async (AskRequest request, IAiUsage usage, HttpContext context, CancellationToken cancel) =>
{
    if (context.RequestServices.GetService<IAsker>() is not { } asker) return AiUnavailable();
    var question = request.Question?.Trim() ?? "";
    if (question.Length is < 5 or > 300)
        return Results.ValidationProblem(new Dictionary<string, string[]> { ["question"] = ["Ask in 5 to 300 characters."] });
    return await UseAi("ask", usage, cancel, async c =>
    {
        var answer = await asker.Ask(question, c);
        return new(Results.Ok(answer), answer.Answered ? "answered" : "not answered", answer.Tokens);
    });
}).RequireRateLimiting("ai");

api.MapPost("/listing", async (ListingRequest request, IAiUsage usage, HttpContext context, CancellationToken cancel) =>
{
    if (context.RequestServices.GetService<IListingReader>() is not { } reader) return AiUnavailable();
    var text = request.Text?.Trim() ?? "";
    if (text.Length is < 50 or > ListingReader.MostLength)
        return Results.ValidationProblem(new Dictionary<string, string[]>
        {
            ["text"] = [$"Paste the listing's text: 50 to {ListingReader.MostLength} characters."],
        });
    return await UseAi("listing", usage, cancel, async c => await reader.Read(text, c) is { } read
        ? new(Results.Ok(read), "read", read.Tokens)
        : new(Results.Problem("Couldn't read that listing.", statusCode: StatusCodes.Status422UnprocessableEntity), "unreadable", null));
}).RequireRateLimiting("ai");

app.Run();

static IResult AiUnavailable() =>
    Results.Problem("This isn't switched on here.", statusCode: StatusCodes.Status503ServiceUnavailable);

// Counts the use against today's limit, then gives up after 55 seconds at most: Firebase Hosting,
// in front of the site on its own domain, waits 60 seconds for an answer.
// Each use is logged with how it went, how long it took, its tokens and what it cost.
async Task<IResult> UseAi(string feature, IAiUsage usage, CancellationToken cancel, Func<CancellationToken, Task<AiOutcome>> work)
{
    var started = Stopwatch.GetTimestamp();
    if (!await usage.TryUse(ai.DailyLimit, cancel))
    {
        LogAi(feature, "daily limit", started, null);
        return Results.Problem("Today's questions have all been used. Try again tomorrow.",
            statusCode: StatusCodes.Status429TooManyRequests);
    }
    using var limit = CancellationTokenSource.CreateLinkedTokenSource(cancel);
    limit.CancelAfter(TimeSpan.FromSeconds(55));
    try
    {
        var done = await work(limit.Token);
        LogAi(feature, done.Outcome, started, done.Tokens);
        return done.Result;
    }
    catch (Exception error) when (error is AnthropicException or OperationCanceledException && !cancel.IsCancellationRequested)
    {
        app.Logger.LogWarning("The AI service failed: {Problem}", error.Message);
        LogAi(feature, "failed", started, null);
        return Results.Problem("The AI service didn't answer. Try again later.", statusCode: StatusCodes.Status502BadGateway);
    }
}

void LogAi(string feature, string outcome, long started, AiTokens? tokens) =>
    events.LogInformation(
        "{Event} {Feature}: {Outcome} in {Ms} ms; tokens {InputTokens} in, {OutputTokens} out, {CacheReadTokens} cache read, {CacheWriteTokens} cache written; ${CostUsd}",
        "ai", feature, outcome, Math.Round(Stopwatch.GetElapsedTime(started).TotalMilliseconds), tokens?.Input,
        tokens?.Output, tokens?.CacheRead, tokens?.CacheWrite, tokens is null ? null : AiPrices.Dollars(ai.Model, tokens));

// The visitor's address (see VisitorAddress). Only the number of entries is logged, never the
// addresses: enough to check the rule against real traffic.
static string Visitor(HttpContext context)
{
    var forwarded = context.Request.Headers["X-Forwarded-For"].ToString();
    context.RequestServices.GetRequiredService<ILoggerFactory>().CreateLogger("HousePrices.Api.Visitors")
        .LogInformation("AI request: X-Forwarded-For had {Entries} entries", VisitorAddress.Entries(forwarded));
    return VisitorAddress.Of(forwarded, context.Connection.RemoteIpAddress?.ToString());
}

public sealed record AskRequest(string? Question);
public sealed record ListingRequest(string? Text);

/// <summary>Visible to the tests, which start the app in memory.</summary>
public partial class Program;

/// <summary>A use of the AI: the answer to send, how it went (for the logs), and its tokens.</summary>
sealed record AiOutcome(IResult Result, string Outcome, AiTokens? Tokens);
