using HousePrices.Model;

namespace HousePrices.Api;

/// <summary>
/// Why the estimate is what it is, in three steps: where the model starts (the last sale brought
/// up to date with local prices or, for a home not sold before, the local average for its kind),
/// then the model's own adjustment for everything else it knows.
/// </summary>
public sealed record Explanation(
    string StartingPoint,
    double StartingPrice,
    int? LastPrice,
    DateOnly? LastSold,
    double? LocalPriceChange,
    double ModelAdjustment)
{
    public const string LastSale = "last sale", LocalAverage = "local average";

    public static Explanation For(StoredHome home, double guess, double middle)
    {
        var facts = home.Facts;
        var adjustment = Math.Exp(middle - guess) - 1;
        double updated = facts.Get("updated_last"), last = facts.Get("last_y");
        if (!double.IsNaN(updated) && !double.IsNaN(last))
            return new(LastSale, Math.Exp(guess), (int)Math.Round(Math.Exp(last)), home.LastDate,
                       Math.Exp(updated - last) - 1, adjustment);
        return new(LocalAverage, Math.Exp(guess), null, null, null, adjustment);
    }
}
