using Microsoft.Extensions.DependencyInjection;
using System.Net.Http.Json;
using System.Text.Json;
using HousePrices.Api;
using HousePrices.Model;
using Microsoft.AspNetCore.Mvc.Testing;
using Npgsql;

namespace HousePrices.Tests;

/// <summary>
/// The local database and real model, if both are set up: the repository's <c>.env</c>, the
/// loaded homes, and <c>model/loaded_check.json</c> from <c>houseprices check-loaded</c>.
/// None of these are in git, so on CI these tests are skipped.
/// </summary>
public static class LocalDatabase
{
    public static readonly string Root = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "../../../../.."));
    public static readonly string Model = Path.Combine(Root, "model");
    public static readonly string Check = Path.Combine(Model, "loaded_check.json");
    private static readonly Dictionary<string, string> Settings = ReadSettings();
    public static readonly string? ConnectionString = Read();

    /// <summary>The login "Ask the data" uses, if ASKER_PASSWORD is set up (houseprices ask-setup).</summary>
    public static readonly string? AskerConnectionString =
        ConnectionString is not null && Settings.ContainsKey("ASKER_PASSWORD")
            ? AskDatabase.FromSettings(Settings.GetValueOrDefault) : null;

    private static Dictionary<string, string> ReadSettings()
    {
        var env = Path.Combine(Root, ".env");
        return File.Exists(env)
            ? File.ReadAllLines(env).Select(l => l.Split('=', 2)).Where(p => p.Length == 2)
                .ToDictionary(p => p[0].Trim(), p => p[1].Trim().Trim('"'))
            : [];
    }

    private static string? Read()
    {
        if (Settings.Count == 0 || !File.Exists(Check)) return null;
        var text = PostgresHomeStore.FromSettings(Settings.GetValueOrDefault) + ";Timeout=3";
        try
        {
            using var db = new NpgsqlConnection(text);
            db.Open();
            return text;
        }
        catch (NpgsqlException) { return null; }  // not running: skip
    }
}

public sealed class LocalDatabaseFactAttribute : FactAttribute
{
    public LocalDatabaseFactAttribute()
    {
        if (LocalDatabase.ConnectionString is null)
            Skip = "Needs the local database, the real model and model/loaded_check.json.";
    }
}

public class DatabaseTests : IClassFixture<DatabaseTests.App>
{
    public sealed class App : WebApplicationFactory<Program>
    {
        protected override void ConfigureWebHost(Microsoft.AspNetCore.Hosting.IWebHostBuilder builder)
        {
            builder.UseSetting("ModelFolder", LocalDatabase.Model);
            builder.UseSetting("ConnectionStrings:Homes", LocalDatabase.ConnectionString ?? "");
        }
    }

    private const double MostDifferent = 1e-4;  // in log price, as in the parity tests
    private static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);
    private readonly App _app;
    private readonly HttpClient _client;

    public DatabaseTests(App app) => (_app, _client) = (app, app.CreateClient());

    private sealed record HomeAnswer(long Id, string Address, string Postcode, string Type, Estimate Estimate);

    private sealed record Check(long[] Ids, double[] Low, double[] Mid, double[] High);

    [LocalDatabaseFact]
    public async Task Loaded_homes_get_the_same_estimates_as_python()
    {
        var check = JsonSerializer.Deserialize<Check>(File.ReadAllText(LocalDatabase.Check), Web)!;
        Assert.Equal(300, check.Ids.Length);
        for (var i = 0; i < check.Ids.Length; i++)
        {
            var e = (await _client.GetFromJsonAsync<HomeAnswer>($"/api/homes/{check.Ids[i]}", Web))!.Estimate;
            Assert.Equal(check.Low[i], Math.Log(e.Low), MostDifferent);
            Assert.Equal(check.Mid[i], Math.Log(e.Middle), MostDifferent);
            Assert.Equal(check.High[i], Math.Log(e.High), MostDifferent);
        }
    }

    [LocalDatabaseFact]
    public async Task A_postcode_or_a_misspelt_street_finds_the_home()
    {
        var check = JsonSerializer.Deserialize<Check>(File.ReadAllText(LocalDatabase.Check), Web)!;
        var home = (await _client.GetFromJsonAsync<HomeAnswer>($"/api/homes/{check.Ids[0]}", Web))!;

        var byPostcode = await _client.GetFromJsonAsync<Address[]>(
            $"/api/addresses?q={home.Postcode.Replace(" ", "").ToLowerInvariant()}&limit=50", Web);
        Assert.All(byPostcode!, a => Assert.Equal(home.Postcode, a.Postcode));
        Assert.Contains(byPostcode!, a => a.Id == home.Id);

        var street = home.Address.Split(", ")[^1];
        var misspelt = street.Remove(street.Length - 2, 1);  // drop one letter
        var byText = await _client.GetFromJsonAsync<Address[]>($"/api/addresses?q={Uri.EscapeDataString(misspelt)}&limit=50", Web);
        Assert.NotEmpty(byText!);
        Assert.Contains(byText!, a => a.Text.EndsWith(street.Split(' ', 2)[^1]));
    }

    [LocalDatabaseFact]
    public async Task Similar_sales_are_the_same_type_nearby_and_closest_first()
    {
        var check = JsonSerializer.Deserialize<Check>(File.ReadAllText(LocalDatabase.Check), Web)!;
        var found = 0;
        foreach (var id in check.Ids.Take(30))
        {
            var home = (await _client.GetFromJsonAsync<HomeAnswer>($"/api/homes/{id}", Web))!;
            var sales = (await _client.GetFromJsonAsync<Sale[]>($"/api/homes/{id}/similar-sales", Web))!;
            Assert.InRange(sales.Length, 0, 10);
            Assert.All(sales, s => Assert.Equal(home.Type, s.Type));
            var metres = sales.Where(s => s.Metres is not null).Select(s => s.Metres!.Value).ToArray();
            Assert.All(metres, m => Assert.InRange(m, 0, PostgresHomeStore.NearbyMetres));
            // Positions for the map: all in England and Wales.
            Assert.All(sales.Where(s => s.Metres is not null), s =>
            {
                Assert.InRange(s.Where!.Lat, 49.8, 55.9);
                Assert.InRange(s.Where.Lon, -6.5, 1.8);
            });
            Assert.Equal(metres.Order(), metres);
            // Two years of sales registered by the estimate date, 15 August 2026.
            Assert.All(sales, s => Assert.InRange(s.Date, new DateOnly(2024, 6, 1), new DateOnly(2026, 8, 15)));
            found += sales.Length;
        }
        Assert.True(found > 100, $"only {found} similar sales for 30 homes");
    }

    [LocalDatabaseFact]
    public async Task Homes_found_by_key_are_the_same_as_by_id()
    {
        var db = _app.Services.GetRequiredService<Npgsql.NpgsqlDataSource>();
        var keys = new Dictionary<string, long>();
        await using (var cmd = db.CreateCommand("select home, id from homes where home is not null order by id limit 50"))
        await using (var r = await cmd.ExecuteReaderAsync())
            while (await r.ReadAsync()) keys[r.GetString(0)] = r.GetInt64(1);
        var store = (PostgresHomeStore)_app.Services.GetRequiredService<IHomeStore>();

        var found = await store.GetByKeys([.. keys.Keys, "NO SUCH|HOME||"], default);
        Assert.Equal(keys.Count, found.Count);
        foreach (var (key, id) in keys.Take(5))
        {
            var byId = (await store.Get(id, default))!;
            Assert.Equal((byId.Id, byId.Address, byId.Facts.Numbers.Count), (found[key].Id, found[key].Address, found[key].Facts.Numbers.Count));
            Assert.Equal(byId.Facts.Numbers, found[key].Facts.Numbers);
        }
    }
}
