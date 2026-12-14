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
        Estimate = Estimate.FromLog(low, mid, high),
        Why = Explanation.For(home, model.SimpleGuess(home.Facts), mid),
    });
});

api.MapGet("/homes/{id:long}/similar-sales",
    async (long id, int? limit, IHomeStore store, CancellationToken cancel) =>
        await store.Get(id, cancel) is { } home
            ? Results.Ok(await store.SimilarNearby(home, Math.Clamp(limit ?? 10, 1, 50), cancel))
            : Results.NotFound());

api.MapGet("/about", async (IHomeStore store, CancellationToken cancel) => Results.Ok(await store.About(cancel)));

app.Run();

/// <summary>Visible to the tests, which start the app in memory.</summary>
public partial class Program;
