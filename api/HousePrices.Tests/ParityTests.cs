using HousePrices.Model;

namespace HousePrices.Tests;

/// <summary>C# must give the same answers as Python for the same homes.</summary>
public class ParityTests
{
    private const double MostDifferent = 1e-4;  // in log price, about 0.01%

    public static TheoryData<string> Folders()
    {
        var folders = new TheoryData<string> { Path.Combine(AppContext.BaseDirectory, "fixture") };
        // The real model, if it has been exported locally. It isn't in git.
        var real = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "../../../../../model"));
        if (File.Exists(Path.Combine(real, Bundle.Parity))) folders.Add(real);
        return folders;
    }

    [Theory, MemberData(nameof(Folders))]
    public void Matches_python_on_every_example(string folder)
    {
        var examples = ParityExamples.Load(folder);
        using var estimator = new Estimator(folder);
        var answers = estimator.PredictLog(examples.Homes);

        Assert.True(examples.Homes.Length >= 100);
        for (var i = 0; i < answers.Length; i++)
        {
            Assert.Equal(examples.Low[i], answers[i].Low, MostDifferent);
            Assert.Equal(examples.Mid[i], answers[i].Mid, MostDifferent);
            Assert.Equal(examples.High[i], answers[i].High, MostDifferent);
        }
    }

    [Fact]
    public void Ranges_surround_the_estimate_and_prices_are_in_pounds()
    {
        var folder = Path.Combine(AppContext.BaseDirectory, "fixture");
        using var estimator = new Estimator(folder);
        foreach (var e in estimator.Predict(ParityExamples.Load(folder).Homes))
        {
            Assert.InRange(e.Middle, e.Low, e.High);
            Assert.InRange(e.Middle, 10_000, 10_000_000);
        }
    }

    [Fact]
    public void Unknown_areas_and_missing_facts_still_get_an_estimate()
    {
        var folder = Path.Combine(AppContext.BaseDirectory, "fixture");
        using var estimator = new Estimator(folder);
        var home = ParityExamples.Load(folder).Homes[0];
        var odd = new Home
        {
            Type = home.Type,
            Tenure = null,
            Saon = home.Saon,
            Areas = new() { ["district"] = "NOWHERE", ["outward"] = null, ["sector"] = "ZZ99 9" },
            Numbers = home.Numbers.ToDictionary(p => p.Key, p => p.Key == "east" ? null : p.Value),
        };
        var e = estimator.Predict([odd])[0];
        Assert.True(double.IsFinite(e.Low) && double.IsFinite(e.High));
    }
}
