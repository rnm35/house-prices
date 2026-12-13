using System.Text.Json;
using System.Text.Json.Serialization;

namespace HousePrices.Model;

/// <summary>Everything needed to turn a home's facts into model inputs: Python's <c>Preparation</c>.</summary>
public sealed record Preparation(
    [property: JsonPropertyName("features")] string[] Features,
    [property: JsonPropertyName("middle")] double[] Middle,
    [property: JsonPropertyName("spread")] double[] Spread,
    [property: JsonPropertyName("sometimes_missing")] bool[] SometimesMissing,
    [property: JsonPropertyName("areas")] Dictionary<string, string[]> Areas,
    [property: JsonPropertyName("scale")] double Scale);

/// <summary>How much to widen each range, by home type and whether it has sold before.</summary>
public sealed record Ranges(
    [property: JsonPropertyName("usual")] double Usual,
    [property: JsonPropertyName("by_type_and_sold_before")] Dictionary<string, double> ByGroup)
{
    public double For(string type, bool soldBefore) =>
        ByGroup.TryGetValue($"{type}|{(soldBefore ? 1 : 0)}", out var s) ? s : Usual;
}

/// <summary>The contents of <c>model.json</c>, written by <c>houseprices export</c>.</summary>
public sealed record Bundle(
    [property: JsonPropertyName("preparation")] Preparation Preparation,
    [property: JsonPropertyName("ranges")] Ranges Ranges,
    [property: JsonPropertyName("home_types")] string[] HomeTypes,
    [property: JsonPropertyName("relative_to_simple_guess")] string[] RelativeToGuess,
    [property: JsonPropertyName("simple_guess")] string[] SimpleGuess,
    [property: JsonPropertyName("squashed")] string[] Squashed,
    [property: JsonPropertyName("clip")] double Clip)
{
    public const string Network = "model.onnx", Settings = "model.json", Parity = "parity.json";

    public static Bundle Load(string folder) =>
        JsonSerializer.Deserialize<Bundle>(File.ReadAllText(Path.Combine(folder, Settings)))
        ?? throw new InvalidDataException($"{Settings} is empty");
}
