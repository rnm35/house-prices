using HousePrices.Api;
using HousePrices.Model;
using Npgsql;

var builder = WebApplication.CreateBuilder(args);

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

// Map tiles: the key comes from OsMaps:Key (or the OsMaps__Key environment setting).
builder.Services.AddMemoryCache(o => o.SizeLimit = 200_000_000);  // bytes of tiles kept
builder.Services.AddHttpClient<MapTiles>(c => c.Timeout = TimeSpan.FromSeconds(10));

var app = builder.Build();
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
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'";
    headers.XContentTypeOptions = "nosniff";
    headers["Referrer-Policy"] = "no-referrer";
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
// The React site, built into wwwroot by `npm run build` in site/.
app.UseDefaultFiles();
app.UseStaticFiles();
// The scorecard is a page of the same site, at its own address.
app.MapFallbackToFile("/scorecard", "index.html");

var api = app.MapGroup("/api");

api.MapGet("/addresses", async (string? q, int? limit, IHomeStore store, CancellationToken cancel) =>
    q is null || q.Trim().Length < 3
        ? Results.ValidationProblem(new Dictionary<string, string[]> { ["q"] = ["Give at least 3 characters."] })
        : Results.Ok(await store.Search(q, Math.Clamp(limit ?? 20, 1, 50), cancel)));

api.MapGet("/homes/{id:long}", async (
    long id, IHomeStore store, Estimator model, IVisits visits, HttpContext context, CancellationToken cancel) =>
{
    if (await store.Get(id, cancel) is not { } home) return Results.NotFound();
    await visits.CountQuietly(context, VisitCounting.Estimate, app.Logger);
    var (low, mid, high) = model.PredictLog([home.Facts])[0];
    return Results.Ok(new
    {
        home.Id,
        home.Address,
        home.Postcode,
        home.Facts.Type,
        home.Facts.Tenure,
        home.Where,
        Estimate = Estimate.FromLog(low, mid, high),
        Why = Explanation.For(home, model.SimpleGuess(home.Facts), mid),
    });
});

api.MapGet("/homes/{id:long}/similar-sales",
    async (long id, int? limit, IHomeStore store, CancellationToken cancel) =>
        await store.Get(id, cancel) is { } home
            ? Results.Ok(await store.SimilarNearby(home, Math.Clamp(limit ?? 10, 1, 50), cancel))
            : Results.NotFound());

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

app.Run();

/// <summary>Visible to the tests, which start the app in memory.</summary>
public partial class Program;
