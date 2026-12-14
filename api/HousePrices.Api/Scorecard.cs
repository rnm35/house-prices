using System.Globalization;
using System.Security.Cryptography;
using System.Text;

namespace HousePrices.Api;

/// <summary>A row of HM Land Registry's Price Paid file.</summary>
public sealed record PaidSale(
    string Id, int Price, DateOnly Date, string Postcode, string Type, string New, string Tenure,
    string Paon, string Saon, string Street, string County, string Category, string Status)
{
    /// <summary>"postcode|paon|saon|street", as Python keys homes. Without a house number or name there is none.</summary>
    public string? HomeKey => Paon == "" ? null : $"{Postcode}|{Paon}|{Saon}|{Street}";
}

public static class PricePaid
{
    public const string MonthlyUrl =
        "https://price-paid-data.publicdata.landregistry.gov.uk/pp-monthly-update-new-version.csv";
    private static readonly string[] HomeTypes = ["D", "S", "T", "F"];
    private const int MinPrice = 1000;  // below this, the record isn't a real sale price

    /// <summary>The file has no header; every field is quoted, and a quote inside one is doubled.</summary>
    public static IEnumerable<PaidSale> Read(TextReader text)
    {
        while (text.ReadLine() is { } line)
        {
            if (line.Length == 0) continue;
            var f = Fields(line);
            if (f.Count < 16) throw new FormatException($"expected 16 fields, got {f.Count}: {line}");
            yield return new(f[0], int.TryParse(f[1], CultureInfo.InvariantCulture, out var price) ? price : 0,
                DateOnly.ParseExact(f[2][..10], "yyyy-MM-dd", CultureInfo.InvariantCulture),
                f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[13], f[14], f[15]);
        }
    }

    public static List<string> Fields(string line)
    {
        var fields = new List<string>();
        var field = new StringBuilder();
        var quoted = false;
        for (var i = 0; i < line.Length; i++)
        {
            var c = line[i];
            if (quoted)
            {
                if (c != '"') field.Append(c);
                else if (i + 1 < line.Length && line[i + 1] == '"') { field.Append('"'); i++; }
                else quoted = false;
            }
            else if (c == '"') quoted = true;
            else if (c == ',') { fields.Add(field.ToString()); field.Clear(); }
            else field.Append(c);
        }
        fields.Add(field.ToString());
        return fields;
    }

    /// <summary>
    /// A sale the scorecard counts: newly added to the register, a standard sale of an existing
    /// home (as the model is tested on), and made after the date the site's estimates are for, so
    /// the estimate was shown before the sale could be known.
    /// </summary>
    public static bool Counts(PaidSale s, DateOnly asOf) =>
        s.Status == "A" && s.Category == "A" && HomeTypes.Contains(s.Type) && s.Postcode != ""
        && s.Price >= MinPrice && s.New == "N" && s.HomeKey is not null
        && (s.Date.Year, s.Date.Month).CompareTo((asOf.Year, asOf.Month)) > 0;
}

/// <summary>A sale, and what the site's estimate for that home was before it.</summary>
public sealed record Scored(PaidSale Sale, StoredHome Home, double Low, double Mid, double High);

/// <summary>How close the estimates were for one group of sales. Shares are 0-1.</summary>
public sealed record Score(
    string Group, int Sales, double TypicalMiss, double Within10, double Within20, double RangeRight, double RangeWidth);

public static class Scoring
{
    /// <summary>Counties with fewer sales than this aren't shown on their own: too few to judge.</summary>
    public const int MinForCounty = 300;
    private static readonly Dictionary<string, string> TypeNames = new()
    {
        ["D"] = "detached",
        ["S"] = "semi-detached",
        ["T"] = "terraced",
        ["F"] = "flat",
    };

    /// <summary>
    /// The same measures as the development tests (<c>evaluate.score</c> in Python): the middle
    /// miss as a share of the price, how often the price fell inside the range, and the range's width.
    /// </summary>
    public static Score Measure(string group, IReadOnlyList<Scored> sales)
    {
        var miss = sales.Select(s => Math.Abs(Math.Exp(s.Mid - Math.Log(s.Sale.Price)) - 1)).ToArray();
        return new(group, sales.Count, Median(miss),
            miss.Count(m => m <= 0.1) / (double)sales.Count,
            miss.Count(m => m <= 0.2) / (double)sales.Count,
            sales.Count(s => Math.Log(s.Sale.Price) is var y && y >= s.Low && y <= s.High) / (double)sales.Count,
            Median([.. sales.Select(s => Math.Exp(s.High - s.Mid) - Math.Exp(s.Low - s.Mid))]));
    }

    /// <summary>All sales, then by type, estimate, month sold and county.</summary>
    public static IReadOnlyList<Score> Summaries(IReadOnlyList<Scored> sales)
    {
        if (sales.Count == 0) return [];
        var groups = new List<(string, IReadOnlyList<Scored>)> { ("all homes", sales) };
        foreach (var (code, name) in TypeNames)
            groups.Add((name, [.. sales.Where(s => s.Sale.Type == code)]));
        // By estimate, not real price: homes that sold for little are more often overestimated.
        foreach (var (name, from, to) in new[]
        {
            ("estimate under 150k", 0.0, 150_000.0), ("estimate 150k-300k", 150_000, 300_000),
            ("estimate 300k-600k", 300_000, 600_000), ("estimate over 600k", 600_000, double.MaxValue),
        })
            groups.Add((name, [.. sales.Where(s => Math.Exp(s.Mid) >= from && Math.Exp(s.Mid) < to)]));
        // The estimates stay as they were, so later months show how much prices have moved since.
        foreach (var month in sales.GroupBy(s => new DateOnly(s.Sale.Date.Year, s.Sale.Date.Month, 1)).OrderBy(g => g.Key))
            groups.Add(($"sold {month.Key:yyyy-MM}", [.. month]));
        foreach (var county in sales.GroupBy(s => s.Sale.County).Where(g => g.Count() >= MinForCounty).OrderBy(g => g.Key))
            groups.Add(($"county: {county.Key}", [.. county]));
        return [.. groups.Where(g => g.Item2.Count > 0).Select(g => Measure(g.Item1, g.Item2))];
    }

    /// <summary>As numpy's median: the mean of the middle two when there's an even number.</summary>
    public static double Median(double[] values)
    {
        var sorted = values.Order().ToArray();
        var half = sorted.Length / 2;
        return sorted.Length % 2 == 1 ? sorted[half] : (sorted[half - 1] + sorted[half]) / 2;
    }
}

/// <summary>Names the model in use: a hash of its two files, so any change gives a new name.</summary>
public static class ModelFingerprint
{
    public static string Of(string folder)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        foreach (var file in new[] { "model.onnx", "model.json" })
            hash.AppendData(File.ReadAllBytes(Path.Combine(folder, file)));
        return Convert.ToHexStringLower(hash.GetHashAndReset())[..16];
    }
}
