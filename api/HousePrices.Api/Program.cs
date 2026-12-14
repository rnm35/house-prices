using HousePrices.Api;
using HousePrices.Model;
using Npgsql;

var builder = WebApplication.CreateBuilder(args);

// The model bundle from `houseprices export`, relative to this project unless given in full.
builder.Services.AddSingleton(_ => new Estimator(Path.GetFullPath(
    builder.Configuration["ModelFolder"] ?? "../../model", builder.Environment.ContentRootPath)));
// ConnectionStrings:Homes if given, otherwise the usual PGHOST, PGUSER, PGPASSWORD... settings.
builder.Services.AddSingleton<IHomeStore>(_ => new PostgresHomeStore(NpgsqlDataSource.Create(
    builder.Configuration.GetConnectionString("Homes") is { Length: > 0 } text
        ? text : PostgresHomeStore.FromSettings(Environment.GetEnvironmentVariable))));

// Map tiles: the key comes from OsMaps:Key (or the OsMaps__Key environment setting).
builder.Services.AddMemoryCache(o => o.SizeLimit = 200_000_000);  // bytes of tiles kept
builder.Services.AddHttpClient<MapTiles>(c => c.Timeout = TimeSpan.FromSeconds(10));

var app = builder.Build();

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
// The React site, built into wwwroot by `npm run build` in site/.
app.UseDefaultFiles();
app.UseStaticFiles();

var api = app.MapGroup("/api");

api.MapGet("/addresses", async (string? q, int? limit, IHomeStore store, CancellationToken cancel) =>
    q is null || q.Trim().Length < 3
        ? Results.ValidationProblem(new Dictionary<string, string[]> { ["q"] = ["Give at least 3 characters."] })
        : Results.Ok(await store.Search(q, Math.Clamp(limit ?? 20, 1, 50), cancel)));

api.MapGet("/homes/{id:long}", async (long id, IHomeStore store, Estimator model, CancellationToken cancel) =>
{
    if (await store.Get(id, cancel) is not { } home) return Results.NotFound();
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

api.MapGet("/about", async (IHomeStore store, CancellationToken cancel) => Results.Ok(await store.About(cancel)));

app.Run();

/// <summary>Visible to the tests, which start the app in memory.</summary>
public partial class Program;
