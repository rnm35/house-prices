using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using HousePrices.Api;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;

namespace HousePrices.Tests;

/// <summary>Map tiles come through the API, with Ordnance Survey replaced by a fake.</summary>
public class MapTileTests
{
    private const string Key = "test-key-not-real";
    private static readonly byte[] Png = [0x89, 0x50, 0x4E, 0x47, 1, 2, 3];

    /// <summary>Pretends to be Ordnance Survey, and records what it was asked.</summary>
    private sealed class FakeOs : HttpMessageHandler
    {
        public readonly List<HttpRequestMessage> Asked = [];

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancel)
        {
            Asked.Add(request);
            return Task.FromResult(request.RequestUri!.AbsolutePath.Contains("/7/63/40.png")
                ? new HttpResponseMessage(HttpStatusCode.NotFound)
                : new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent(Png) });
        }
    }

    private static (HttpClient Client, FakeOs Os) Start(string? key)
    {
        var os = new FakeOs();
        var app = new WebApplicationFactory<Program>().WithWebHostBuilder(b =>
        {
            b.UseSetting("ModelFolder", EndpointTests.App.Folder);
            b.UseSetting("OsMaps:Key", key ?? "");
            b.ConfigureTestServices(s => s.AddHttpClient<MapTiles>().ConfigurePrimaryHttpMessageHandler(() => os));
        });
        return (app.CreateClient(), os);
    }

    [Fact]
    public async Task Tiles_are_fetched_with_the_key_in_a_header_and_kept()
    {
        var (client, os) = Start(Key);
        var first = await client.GetAsync("/api/tiles/15/16200/10300.png");
        Assert.Equal(HttpStatusCode.OK, first.StatusCode);
        Assert.Equal("image/png", first.Content.Headers.ContentType!.MediaType);
        Assert.Equal(Png, await first.Content.ReadAsByteArrayAsync());
        Assert.Contains("max-age=604800", first.Headers.CacheControl!.ToString());

        var asked = Assert.Single(os.Asked);
        Assert.Equal("https://api.os.uk/maps/raster/v1/zxy/Light_3857/15/16200/10300.png", asked.RequestUri!.ToString());
        Assert.Equal(Key, asked.Headers.GetValues("key").Single());

        await client.GetAsync("/api/tiles/15/16200/10300.png");
        Assert.Single(os.Asked);  // the second came from the copy kept
    }

    [Theory]
    [InlineData("/api/tiles/17/64800/41200.png")]  // paid Premium data
    [InlineData("/api/tiles/6/30/20.png")]
    [InlineData("/api/tiles/10/1024/0.png")]  // past the edge of the world
    [InlineData("/api/tiles/10/301/385.png")]  // New York: Ordnance Survey has nothing there
    [InlineData("/api/tiles/7/0/0.png")]
    public async Task Only_free_tiles_of_Great_Britain_are_fetched(string url)
    {
        var (client, os) = Start(Key);
        Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync(url)).StatusCode);
        Assert.Empty(os.Asked);
    }

    [Fact]
    public async Task A_missing_tile_is_not_found_and_not_kept()
    {
        var (client, os) = Start(Key);
        Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync("/api/tiles/7/63/40.png")).StatusCode);
        await client.GetAsync("/api/tiles/7/63/40.png");
        Assert.Equal(2, os.Asked.Count);
    }

    [Fact]
    public async Task The_key_never_reaches_the_browser()
    {
        var (client, _) = Start(Key);
        var map = await client.GetStringAsync("/api/map");
        Assert.DoesNotContain(Key, map);
        var tile = await client.GetAsync("/api/tiles/15/16200/10300.png");
        Assert.DoesNotContain(Key, string.Join(" ", tile.Headers.Concat(tile.Content.Headers).SelectMany(h => h.Value)));
    }

    [Fact]
    public async Task Without_a_key_the_site_is_told_there_is_no_map()
    {
        var (client, os) = Start(null);
        var map = await client.GetFromJsonAsync<JsonElement>("/api/map");
        Assert.False(map.GetProperty("available").GetBoolean());
        Assert.Equal(16, map.GetProperty("maxZoom").GetInt32());
        Assert.StartsWith("Contains OS data", map.GetProperty("attribution").GetString());
        Assert.Equal(HttpStatusCode.ServiceUnavailable, (await client.GetAsync("/api/tiles/15/16200/10300.png")).StatusCode);
        Assert.Empty(os.Asked);
    }
}
