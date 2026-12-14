using System.Text.Json;
using HousePrices.Model;

namespace HousePrices.Api;

/// <summary>A home found by an address search.</summary>
public sealed record Address(long Id, string Text, string Postcode, string Type);

/// <summary>Latitude and longitude, for the map.</summary>
public sealed record Position(double Lat, double Lon);

/// <summary>A loaded home: its address, where it is, and the facts the model needs.</summary>
public sealed record StoredHome(
    long Id, string Address, string Postcode, string? Sector, DateOnly? LastDate,
    double? East, double? North, Home Facts, Position? Where = null);

/// <summary>A sale from the last two years. Metres is the distance from the home, if known.</summary>
public sealed record Sale(
    int Price, DateOnly Date, string Address, string Postcode, string Type, double? Metres,
    Position? Where = null);

/// <summary>Where homes and recent sales come from. PostgreSQL in use; a fake in tests.</summary>
public interface IHomeStore
{
    Task<IReadOnlyList<Address>> Search(string query, int limit, CancellationToken cancel);
    Task<StoredHome?> Get(long id, CancellationToken cancel);
    Task<IReadOnlyList<Sale>> SimilarNearby(StoredHome home, int limit, CancellationToken cancel);
    /// <summary>When the facts date from and what the model was trained on.</summary>
    Task<IReadOnlyDictionary<string, JsonElement>> About(CancellationToken cancel);
}

public static class Addresses
{
    /// <summary>"FLAT 2, 24 DENE TERRACE": the parts the Land Registry gives, in the usual order.</summary>
    public static string Join(string? saon, string? paon, string? street)
    {
        var number = string.Join(" ", new[] { paon, street }.Where(s => !string.IsNullOrWhiteSpace(s)));
        return string.Join(", ", new[] { saon, number }.Where(s => !string.IsNullOrWhiteSpace(s)));
    }

    /// <summary>
    /// Ways to read a search as a house and then a street: "24 DENE TERRACE" could be house "24" on
    /// DENE TERRACE, or no house on "24 DENE TERRACE". Up to three words are tried as the house,
    /// for "ROSE COTTAGE" or "FLAT 2 24".
    /// </summary>
    public static IReadOnlyList<(string House, string Street)> HouseAndStreet(string text)
    {
        var words = System.Text.RegularExpressions.Regex.Split(text.ToUpperInvariant().Replace(",", " ").Trim(), @"\s+");
        return Enumerable.Range(0, Math.Min(4, words.Length))
            .Select(k => (string.Join(" ", words[..k]), string.Join(" ", words[k..])))
            .Where(t => t.Item2.Length >= 3)
            .ToList();
    }

    /// <summary>A full postcode, with or without its space, as stored: "DL17 0HT".</summary>
    public static string? AsPostcode(string text)
    {
        var bare = text.Replace(" ", "").ToUpperInvariant();
        return System.Text.RegularExpressions.Regex.IsMatch(bare, "^[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}$")
            ? $"{bare[..^3]} {bare[^3..]}" : null;
    }
}
