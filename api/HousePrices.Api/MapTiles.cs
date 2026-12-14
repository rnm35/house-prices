using Microsoft.Extensions.Caching.Memory;

namespace HousePrices.Api;

/// <summary>
/// Map tiles from the Ordnance Survey Maps API, fetched by this server so the key never reaches
/// the browser and visitors' browsers only ever talk to this site. Zoom 7 to 16 only: those are
/// OS OpenData (free, Open Government Licence); closer zooms are paid Premium data.
/// </summary>
public sealed class MapTiles(HttpClient http, IMemoryCache cache, IConfiguration config)
{
    public const int MinZoom = 7, MaxZoom = 16;
    public const string Style = "Light_3857";
    public static string Attribution => $"Contains OS data © Crown copyright and database right {DateTime.UtcNow.Year}";
    public static readonly TimeSpan KeepFor = TimeSpan.FromDays(7);

    private string? Key => config["OsMaps:Key"] is { Length: > 0 } key ? key : null;

    public bool Available => Key is not null;

    public static bool Valid(int z, int x, int y) =>
        z is >= MinZoom and <= MaxZoom && x >= 0 && y >= 0 && x < 1 << z && y < 1 << z;

    /// <summary>The tile's PNG bytes, or null if Ordnance Survey had none.</summary>
    public async Task<byte[]?> Get(int z, int x, int y, CancellationToken cancel)
    {
        var name = $"tile/{z}/{x}/{y}";
        if (cache.TryGetValue(name, out byte[]? kept)) return kept;

        using var request = new HttpRequestMessage(HttpMethod.Get,
            $"https://api.os.uk/maps/raster/v1/zxy/{Style}/{z}/{x}/{y}.png");
        request.Headers.Add("key", Key);  // a header, so the key stays out of logged URLs
        using var response = await http.SendAsync(request, cancel);
        if (!response.IsSuccessStatusCode) return null;
        var png = await response.Content.ReadAsByteArrayAsync(cancel);
        cache.Set(name, png, new MemoryCacheEntryOptions { Size = png.Length, AbsoluteExpirationRelativeToNow = KeepFor });
        return png;
    }
}
