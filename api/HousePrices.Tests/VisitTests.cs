using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using HousePrices.Api;
using HousePrices.Model;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Npgsql;

namespace HousePrices.Tests;

/// <summary>Visits are counted per day, with nothing about the visitor kept.</summary>
public class VisitTests
{
    private const string Browser = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Firefox/140.0";

    /// <summary>Remembers counts in memory, or fails every time if asked to.</summary>
    private sealed class FakeVisits(bool broken = false) : IVisits
    {
        public readonly List<string> Counted = [];

        public Task Count(string kind, CancellationToken cancel)
        {
            if (broken) throw new NpgsqlException("database unavailable");
            Counted.Add(kind);
            return Task.CompletedTask;
        }

        public Task<IReadOnlyList<DayVisits>> Recent(int days, CancellationToken cancel) =>
            Task.FromResult<IReadOnlyList<DayVisits>>(
                [new(DateOnly.FromDateTime(DateTime.UtcNow), Counted.Count(k => k == "page"), Counted.Count(k => k == "estimate"))]);
    }

    private static (HttpClient Client, FakeVisits Visits) Start(bool broken = false)
    {
        var site = Directory.CreateTempSubdirectory("site");
        File.WriteAllText(Path.Combine(site.FullName, "index.html"), "<!doctype html><div id=\"root\"></div>");
        File.WriteAllText(Path.Combine(site.FullName, "privacy.html"), "<!doctype html><h1>Privacy</h1>");
        File.WriteAllText(Path.Combine(site.FullName, "districts.json"), "[" + string.Join(",", Enumerable.Repeat("[\"DH5 9\",1,2,3,4]", 500)) + "]");
        var visits = new FakeVisits(broken);
        var app = new WebApplicationFactory<Program>().WithWebHostBuilder(b =>
        {
            b.UseSetting("ModelFolder", EndpointTests.App.Folder);
            b.UseSetting("webroot", site.FullName);
            b.ConfigureTestServices(s =>
            {
                s.AddSingleton<IHomeStore>(new FakeHomeStore(ParityExamples.Load(EndpointTests.App.Folder).Homes));
                s.AddSingleton<IVisits>(visits);
            });
        });
        return (app.CreateClient(), visits);
    }

    private static Task<HttpResponseMessage> Get(HttpClient client, string url, string? agent = Browser)
    {
        var request = new HttpRequestMessage(HttpMethod.Get, url);
        if (agent is not null) request.Headers.UserAgent.ParseAdd(agent);
        return client.SendAsync(request);
    }

    [Fact]
    public async Task The_sites_files_are_sent_compressed_but_the_APIs_answers_are_not()
    {
        var (client, _) = Start();
        async Task<string> Encoding(string url)
        {
            var request = new HttpRequestMessage(HttpMethod.Get, url);
            request.Headers.AcceptEncoding.ParseAdd("br, gzip");
            var response = await client.SendAsync(request);
            Assert.Equal(HttpStatusCode.OK, response.StatusCode);
            return string.Join(",", response.Content.Headers.ContentEncoding);
        }
        Assert.Equal("br", await Encoding("/districts.json"));
        Assert.Equal("", await Encoding("/api/homes/3"));
    }

    [Fact]
    public async Task Opening_the_site_and_looking_at_an_estimate_are_counted()
    {
        var (client, visits) = Start();
        Assert.Equal(HttpStatusCode.OK, (await Get(client, "/")).StatusCode);
        Assert.Equal(HttpStatusCode.OK, (await Get(client, "/?home=3")).StatusCode);
        Assert.Equal(HttpStatusCode.OK, (await Get(client, "/api/homes/3")).StatusCode);
        Assert.Equal(["page", "page", "estimate"], visits.Counted);
    }

    [Fact]
    public async Task Other_requests_are_not_counted()
    {
        var (client, visits) = Start();
        await Get(client, "/privacy.html");
        await Get(client, "/api/about");
        await Get(client, "/api/addresses?q=street");
        await Get(client, "/api/homes/1/similar-sales");
        await Get(client, "/api/homes/999999");  // not found
        await client.SendAsync(new HttpRequestMessage(HttpMethod.Head, "/") { Headers = { { "User-Agent", Browser } } });
        Assert.Empty(visits.Counted);
    }

    [Theory]
    [InlineData("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)")]
    [InlineData("curl/8.5.0")]
    [InlineData("python-requests/2.32")]
    [InlineData(null)]
    public async Task Robots_and_scripts_are_not_counted(string? agent)
    {
        var (client, visits) = Start();
        await Get(client, "/", agent);
        await Get(client, "/api/homes/3", agent);
        Assert.Empty(visits.Counted);
    }

    [Fact]
    public async Task If_counting_fails_the_site_still_works()
    {
        var (client, _) = Start(broken: true);
        Assert.Equal(HttpStatusCode.OK, (await Get(client, "/")).StatusCode);
        Assert.Equal(HttpStatusCode.OK, (await Get(client, "/api/homes/3")).StatusCode);
    }

    [Fact]
    public async Task Daily_totals_are_public_and_hold_only_numbers()
    {
        var (client, _) = Start();
        await Get(client, "/");
        await Get(client, "/api/homes/3");
        var days = await client.GetFromJsonAsync<JsonElement>("/api/visits");
        var today = Assert.Single(days.EnumerateArray());
        Assert.Equal(["day", "pages", "estimates"], today.EnumerateObject().Select(p => p.Name));
        Assert.Equal(1, today.GetProperty("pages").GetInt64());
        Assert.Equal(1, today.GetProperty("estimates").GetInt64());
    }
}
