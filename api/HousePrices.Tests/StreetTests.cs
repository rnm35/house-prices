using HousePrices.Api;

namespace HousePrices.Tests;

public class StreetTests
{
    private static (Street, string) S(string name, string town, string outward, int homes = 10) =>
        (new Street(name, outward, homes), $"{name} {town} {outward}");

    private static readonly StreetIndex Index = new([
        S("DENE TERRACE", "DURHAM", "DH6"),
        S("DURHAM TERRACE", "SUNDERLAND", "SR2"),
        S("CHURCH ROAD", "LYTHAM", "FY8", homes: 5),
        S("NEW CHURCH ROAD", "BOLTON", "BL1", homes: 500),
        S("CHURCH ROAD", "ALTHAM", "BB5", homes: 50),
        S("KINGS ROAD", "READING", "RG1"),
    ]);

    private static string[] Names(string text) =>
        [.. Index.Find(text, 10).Select(m => $"{m.Street.Name} {m.Street.Outward}")];

    [Fact]
    public void Triples_are_counted_as_pg_trgm_counts_them()
    {
        // pg_trgm: show_trgm('dene') = {"  d"," de","den","ene","ne "}, and case and commas don't matter.
        Assert.Equal(5, StreetIndex.Triples("dene").Length);
        Assert.Equal(StreetIndex.Triples("dene terrace").Order(), StreetIndex.Triples("DENE, Terrace").Order());
        Assert.Empty(StreetIndex.Triples(" ,- "));
    }

    [Fact]
    public void A_misspelt_street_and_town_find_the_street() =>
        Assert.Equal("DENE TERRACE DH6", Names("DENE TERACE DURHAM")[0]);

    [Fact]
    public void The_street_as_typed_comes_before_one_that_only_contains_it()
    {
        // NEW CHURCH ROAD has the most homes, but is a worse match; between the two exact
        // matches, the one with more homes comes first.
        Assert.Equal(["CHURCH ROAD BB5", "CHURCH ROAD FY8", "NEW CHURCH ROAD BL1"], Names("CHURCH ROAD"));
        Assert.Equal("CHURCH ROAD FY8", Names("CHURCH ROAD LYTHAM")[0]);
    }

    [Fact]
    public void Streets_too_far_from_the_search_are_left_out()
    {
        Assert.Empty(Names("ZEBRA CROSSING"));
        Assert.DoesNotContain("KINGS ROAD RG1", Names("CHURCH ROAD"));
        Assert.Single(Index.Find("CHURCH ROAD", 1));
    }
}
