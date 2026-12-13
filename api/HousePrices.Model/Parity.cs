using System.Text.Json;

namespace HousePrices.Model;

/// <summary>Example homes and Python's answers for them, from <c>parity.json</c>.</summary>
public sealed record ParityExamples(Home[] Homes, double[] Low, double[] Mid, double[] High)
{
    private static readonly string[] Text = ["type", "tenure", "saon", "district", "outward", "sector"];

    public static ParityExamples Load(string folder)
    {
        using var doc = JsonDocument.Parse(File.ReadAllText(Path.Combine(folder, Bundle.Parity)));
        var root = doc.RootElement;
        double[] Numbers(string name) => [.. root.GetProperty(name).EnumerateArray().Select(e => e.GetDouble())];
        return new([.. root.GetProperty("homes").EnumerateArray().Select(ReadHome)],
                   Numbers("low"), Numbers("mid"), Numbers("high"));
    }

    private static Home ReadHome(JsonElement e)
    {
        string? S(string name) => e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String
            ? v.GetString() : null;
        var numbers = e.EnumerateObject()
            .Where(p => !Text.Contains(p.Name))
            .ToDictionary(p => p.Name, p => p.Value.ValueKind switch
            {
                JsonValueKind.Number => p.Value.GetDouble(),
                JsonValueKind.True => 1.0,
                JsonValueKind.False => 0.0,
                _ => (double?)null,
            });
        return new Home
        {
            Type = S("type") ?? throw new InvalidDataException("home without a type"),
            Tenure = S("tenure"),
            Saon = S("saon"),
            Areas = new() { ["district"] = S("district"), ["outward"] = S("outward"), ["sector"] = S("sector") },
            Numbers = numbers,
        };
    }
}
