using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using HousePrices.Api;
using HousePrices.Model;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;

namespace HousePrices.Tests;

/// <summary>The API, run in memory on the fixture model with a fake database.</summary>
public class EndpointTests : IClassFixture<EndpointTests.App>
{
    public sealed class App : WebApplicationFactory<Program>
    {
        public static readonly string Folder = Path.Combine(AppContext.BaseDirectory, "fixture");
        public readonly FakeHomeStore Store = new(ParityExamples.Load(Folder).Homes);

        protected override void ConfigureWebHost(Microsoft.AspNetCore.Hosting.IWebHostBuilder builder)
        {
            builder.UseSetting("ModelFolder", Folder);
            builder.ConfigureServices(s =>
            {
                s.AddSingleton<IHomeStore>(Store);
                s.AddSingleton<IVisits>(new NoVisits());
                s.AddSingleton<IScorecard>(new OneScorecard());
            });
        }
    }

    /// <summary>Visits are tested in VisitTests; here they're ignored.</summary>
    private sealed class NoVisits : IVisits
    {
        public Task Count(string kind, CancellationToken cancel) => Task.CompletedTask;

        public Task<IReadOnlyList<DayVisits>> Recent(int days, CancellationToken cancel) =>
            Task.FromResult<IReadOnlyList<DayVisits>>([]);
    }

    /// <summary>One release's scores, as the database would give them.</summary>
    private sealed class OneScorecard : IScorecard
    {
        public static readonly ScorecardView View = new(
            [new("cd3c57c94e4123bf", new(2026, 8, 15), null, new(2026, 12, 15, 9, 0, 0, TimeSpan.Zero))],
            [new(new(2026, 12, 30), "cd3c57c94e4123bf", new(2026, 8, 15), 95_000, 90_000, 40_000, 36_000,
                 new(2026, 12, 30, 9, 0, 0, TimeSpan.Zero), [new("all homes", 36_000, 0.078, 0.62, 0.89, 0.79, 0.33)])]);

        public Task<ScorecardView> Read(CancellationToken cancel) => Task.FromResult(View);
    }

    private static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);
    private readonly App _app;
    private readonly HttpClient _client;

    public EndpointTests(App app) => (_app, _client) = (app, app.CreateClient());

    private sealed record HomeAnswer(long Id, string Address, string Type, Estimate Estimate, Explanation Why);

    private async Task<HomeAnswer> GetHome(long id) =>
        (await _client.GetFromJsonAsync<HomeAnswer>($"/api/homes/{id}", Web))!;

    private long FirstHome(bool soldBefore) => soldBefore ? 1 : _app.Store.NeverSoldId;

    [Fact]
    public async Task A_home_gets_the_same_estimate_as_the_model_gives_directly()
    {
        using var estimator = new Estimator(App.Folder);
        for (long id = 1; id <= 20; id++)
        {
            var answer = await GetHome(id);
            var expected = estimator.Predict([_app.Store.Home(id).Facts])[0];
            Assert.Equal(expected.Middle, answer.Estimate.Middle, 6);
            Assert.InRange(answer.Estimate.Middle, answer.Estimate.Low, answer.Estimate.High);
        }
    }

    [Fact]
    public async Task The_explanation_adds_up_to_the_estimate()
    {
        foreach (var id in new[] { FirstHome(soldBefore: true), FirstHome(soldBefore: false) })
        {
            var (estimate, why) = (await GetHome(id)) is var a ? (a.Estimate, a.Why) : default;
            Assert.Equal(estimate.Middle, why.StartingPrice * (1 + why.ModelAdjustment), 3);
            if (why.StartingPoint == Explanation.LastSale)
                Assert.Equal(why.StartingPrice, why.LastPrice!.Value * (1 + why.LocalPriceChange!.Value), 0.6);
        }
    }

    [Fact]
    public async Task A_home_sold_before_starts_from_its_last_sale_and_a_new_one_from_the_local_average()
    {
        var sold = (await GetHome(FirstHome(soldBefore: true))).Why;
        Assert.Equal(Explanation.LastSale, sold.StartingPoint);
        Assert.NotNull(sold.LastSold);

        var unsold = (await GetHome(FirstHome(soldBefore: false))).Why;
        Assert.Equal(Explanation.LocalAverage, unsold.StartingPoint);
        Assert.Null(unsold.LastPrice);
    }

    [Fact]
    public async Task Unknown_homes_are_not_found()
    {
        Assert.Equal(HttpStatusCode.NotFound, (await _client.GetAsync("/api/homes/999999")).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await _client.GetAsync("/api/homes/999999/similar-sales")).StatusCode);
    }

    [Theory]
    [InlineData("/api/addresses")]
    [InlineData("/api/addresses?q=ab")]
    [InlineData("/api/addresses?q=%20%20%20ab")]
    public async Task Searches_need_three_characters(string url) =>
        Assert.Equal(HttpStatusCode.BadRequest, (await _client.GetAsync(url)).StatusCode);

    [Fact]
    public async Task Search_finds_homes_and_respects_the_limit()
    {
        var found = await _client.GetFromJsonAsync<Address[]>("/api/addresses?q=street 3&limit=2", Web);
        Assert.Equal(2, found!.Length);
        Assert.All(found, a => Assert.Contains("STREET 3", a.Text));
    }

    [Fact]
    public async Task Similar_sales_and_about_are_passed_through()
    {
        var sales = await _client.GetFromJsonAsync<Sale[]>("/api/homes/1/similar-sales?limit=1", Web);
        Assert.Equal([FakeHomeStore.Sales[0]], sales!);
        var about = await _client.GetFromJsonAsync<Dictionary<string, JsonElement>>("/api/about", Web);
        Assert.Equal("2026-08-15", about!["as_of"].GetString());
    }

    [Fact]
    public async Task Every_answer_forbids_outside_content_and_unknown_api_paths_are_not_found()
    {
        var response = await _client.GetAsync("/api/about");
        Assert.Contains("default-src 'self'", response.Headers.GetValues("Content-Security-Policy").Single());
        Assert.Equal("nosniff", response.Headers.GetValues("X-Content-Type-Options").Single());
        Assert.Contains("base-uri 'none'", response.Headers.GetValues("Content-Security-Policy").Single());
        Assert.Equal("same-origin", response.Headers.GetValues("Cross-Origin-Opener-Policy").Single());
        Assert.Contains("geolocation=()", response.Headers.GetValues("Permissions-Policy").Single());
        Assert.Equal(HttpStatusCode.NotFound, (await _client.GetAsync("/api/nothing-here")).StatusCode);
    }

    [Theory]
    [InlineData("dl17 0ht", "DL17 0HT")]
    [InlineData("DL170HT", "DL17 0HT")]
    [InlineData("sw1a 1aa", "SW1A 1AA")]
    [InlineData("M1 1AE", "M1 1AE")]
    [InlineData("DENE TERRACE", null)]
    [InlineData("DL17", null)]
    public void Postcodes_are_recognised_with_or_without_the_space(string text, string? postcode) =>
        Assert.Equal(postcode, Addresses.AsPostcode(text));

    [Fact]
    public void Addresses_join_their_parts_in_the_usual_order()
    {
        Assert.Equal("FLAT 2, 24 DENE TERRACE", Addresses.Join("FLAT 2", "24", "DENE TERRACE"));
        Assert.Equal("ROSE COTTAGE", Addresses.Join("", "ROSE COTTAGE", null));
    }

    [Fact]
    public async Task The_scorecard_and_the_model_in_use_are_public()
    {
        var scorecard = await _client.GetFromJsonAsync<JsonElement>("/api/scorecard", Web);
        var release = scorecard.GetProperty("releases")[0];
        Assert.Equal("2026-12-30", release.GetProperty("released").GetString());
        Assert.Equal(0.078, release.GetProperty("scores")[0].GetProperty("typicalMiss").GetDouble());
        Assert.Equal("cd3c57c94e4123bf", scorecard.GetProperty("models")[0].GetProperty("fingerprint").GetString());

        var about = await _client.GetFromJsonAsync<JsonElement>("/api/about", Web);
        Assert.Equal(ModelFingerprint.Of(App.Folder), about.GetProperty("model").GetString());
        Assert.Equal("2026-08-15", about.GetProperty("as_of").GetString());
    }
}
