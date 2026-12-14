using HousePrices.Api;
using HousePrices.Model;

namespace HousePrices.Tests;

public class ScorecardTests
{
    private const string Line =
        "\"{5F5A685F-2D26-6453-E063-4804A8C065F1}\",\"360000\",\"2026-09-30 00:00\",\"CO9 1PH\",\"D\",\"N\",\"F\"," +
        "\"13\",\"\",\"HIGHLANDS\",\"GOSFIELD\",\"HALSTEAD\",\"BRAINTREE\",\"ESSEX\",\"A\",\"A\"";
    private static readonly DateOnly AsOf = new(2026, 8, 15);

    private static PaidSale Sale(string line = Line) => PricePaid.Read(new StringReader(line)).Single();

    [Fact]
    public void Quoted_fields_keep_their_commas_and_quotes() =>
        Assert.Equal(["A, B", "say \"hi\"", "", "x"], PricePaid.Fields("\"A, B\",\"say \"\"hi\"\"\",\"\",\"x\""));

    [Fact]
    public void A_row_is_read_with_the_same_home_key_as_python_makes()
    {
        var s = Sale();
        Assert.Equal((360_000, new DateOnly(2026, 9, 30), "ESSEX"), (s.Price, s.Date, s.County));
        Assert.Equal("CO9 1PH|13||HIGHLANDS", s.HomeKey);
        Assert.Null((s with { Paon = "" }).HomeKey);
    }

    [Fact]
    public void Only_new_standard_sales_of_existing_homes_after_the_estimates_count()
    {
        var s = Sale();
        Assert.True(PricePaid.Counts(s, AsOf));
        Assert.False(PricePaid.Counts(s with { Date = new(2026, 8, 31) }, AsOf));  // the estimates' own month
        Assert.False(PricePaid.Counts(s with { Status = "C" }, AsOf));             // a correction, not a new sale
        Assert.False(PricePaid.Counts(s with { Category = "B" }, AsOf));           // repossession, bulk sale...
        Assert.False(PricePaid.Counts(s with { New = "Y" }, AsOf));
        Assert.False(PricePaid.Counts(s with { Type = "O" }, AsOf));
        Assert.False(PricePaid.Counts(s with { Price = 500 }, AsOf));
        Assert.False(PricePaid.Counts(s with { Paon = "" }, AsOf));
    }

    [Fact]
    public void The_median_is_numpys()
    {
        Assert.Equal(2, Scoring.Median([3, 1, 2]));
        Assert.Equal(2.5, Scoring.Median([4, 1, 3, 2]));
    }

    private static Scored Estimated(int price, double estimate, string type = "D", string county = "ESSEX", int month = 9) =>
        new(Sale() with { Price = price, Type = type, County = county, Date = new(2026, month, 1) },
            new StoredHome(1, "13 HIGHLANDS", "CO9 1PH", null, null, null, null, new Home { Type = type }),
            Math.Log(estimate * 0.8), Math.Log(estimate), Math.Log(estimate * 1.25));

    [Fact]
    public void Sales_are_measured_as_the_development_tests_measure_them()
    {
        // Misses of 0%, 9% and 50%; the last price falls outside its range.
        var score = Scoring.Measure("all", [Estimated(100_000, 100_000), Estimated(100_000, 109_000), Estimated(100_000, 150_000)]);
        Assert.Equal(3, score.Sales);
        Assert.Equal(0.09, score.TypicalMiss, 9);
        Assert.Equal(2 / 3.0, score.Within10, 9);
        Assert.Equal(2 / 3.0, score.RangeRight, 9);
        Assert.Equal(0.45, score.RangeWidth, 9);
    }

    [Fact]
    public void Summaries_cover_types_estimates_months_and_large_counties()
    {
        var sales = Enumerable.Range(0, Scoring.MinForCounty).Select(_ => Estimated(200_000, 210_000))
            .Append(Estimated(90_000, 100_000, type: "F", county: "RUTLAND", month: 10)).ToList();
        var groups = Scoring.Summaries(sales).Select(s => s.Group).ToList();
        Assert.Equal("all homes", groups[0]);
        Assert.Contains("detached", groups);
        Assert.Contains("flat", groups);
        Assert.DoesNotContain("terraced", groups);  // none sold
        Assert.Contains("estimate under 150k", groups);
        Assert.Contains("sold 2026-09", groups);
        Assert.Contains("sold 2026-10", groups);
        Assert.Contains("county: ESSEX", groups);
        Assert.DoesNotContain("county: RUTLAND", groups);  // too few to judge
        Assert.Empty(Scoring.Summaries([]));
    }

    [Fact]
    public void Any_change_to_the_model_changes_its_fingerprint()
    {
        var folder = Directory.CreateTempSubdirectory().FullName;
        try
        {
            foreach (var f in new[] { "model.onnx", "model.json" })
                File.Copy(Path.Combine(EndpointTests.App.Folder, f), Path.Combine(folder, f));
            var before = ModelFingerprint.Of(folder);
            Assert.Equal(ModelFingerprint.Of(EndpointTests.App.Folder), before);
            Assert.Matches("^[0-9a-f]{16}$", before);
            File.AppendAllText(Path.Combine(folder, "model.json"), " ");
            Assert.NotEqual(before, ModelFingerprint.Of(folder));
        }
        finally { Directory.Delete(folder, true); }
    }
}
