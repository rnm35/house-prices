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
    public static readonly string? ConnectionString = Read();

    private static string? Read()
    {
        var env = Path.Combine(Root, ".env");
        if (!File.Exists(env) || !File.Exists(Check)) return null;
        var settings = File.ReadAllLines(env).Select(l => l.Split('=', 2)).Where(p => p.Length == 2)
            .ToDictionary(p => p[0].Trim(), p => p[1].Trim().Trim('"'));
        var text = PostgresHomeStore.FromSettings(settings.GetValueOrDefault) + ";Timeout=3";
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
    private readonly HttpClient _client;

    public DatabaseTests(App app) => _client = app.CreateClient();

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
            // Positions for the map: all in or near County Durham.
            Assert.All(sales.Where(s => s.Metres is not null), s =>
            {
                Assert.InRange(s.Where!.Lat, 54.0, 55.5);
                Assert.InRange(s.Where.Lon, -2.6, -0.8);
            });
            Assert.Equal(metres.Order(), metres);
            // Two years of sales registered by the estimate date, 15 August 2026.
            Assert.All(sales, s => Assert.InRange(s.Date, new DateOnly(2024, 6, 1), new DateOnly(2026, 8, 15)));
            found += sales.Length;
        }
        Assert.True(found > 100, $"only {found} similar sales for 30 homes");
    }
}
