namespace HousePrices.Model;

/// <summary>What is known about one home on the day of the estimate.</summary>
public sealed class Home
{
    /// <summary>D, S, T or F: detached, semi-detached, terraced or flat.</summary>
    public required string Type { get; init; }

    /// <summary>F for freehold, L for leasehold.</summary>
    public string? Tenure { get; init; }

    /// <summary>Flat or unit number, if any.</summary>
    public string? Saon { get; init; }

    /// <summary>The home's district, outward code and sector, by name.</summary>
    public Dictionary<string, string?> Areas { get; init; } = [];

    /// <summary>Every numeric fact, by the name Python gives it. Missing means unknown.</summary>
    public Dictionary<string, double?> Numbers { get; init; } = [];

    public double Get(string name) =>
        Numbers.TryGetValue(name, out var v) && v is { } value ? value : double.NaN;

    public bool SoldBefore => Get("earlier_sales") > 0;
}

/// <summary>An estimate in pounds, with a range meant to hold the real price 80% of the time.</summary>
public sealed record Estimate(double Low, double Middle, double High)
{
    public static Estimate FromLog(double low, double mid, double high) =>
        new(Math.Exp(low), Math.Exp(mid), Math.Exp(high));
}
