using HousePrices.Api;

namespace HousePrices.Tests;

public class AddressTests
{
    [Fact]
    public void A_search_is_tried_with_up_to_three_words_as_the_house()
    {
        Assert.Equal(
            [("", "24 DENE TERRACE"), ("24", "DENE TERRACE"), ("24 DENE", "TERRACE")],
            Addresses.HouseAndStreet(" 24 dene  terrace "));
        Assert.Contains(("ROSE COTTAGE", "CHURCH LANE, LEEDS".Replace(",", "")),
            Addresses.HouseAndStreet("Rose Cottage, Church Lane, Leeds"));
        Assert.Contains(("FLAT 2 24", "DENE TERRACE"), Addresses.HouseAndStreet("flat 2 24 dene terrace"));
    }

    [Fact]
    public void Streets_too_short_to_match_are_not_tried() =>
        Assert.Equal([("", "HIGH ST")], Addresses.HouseAndStreet("high st"));
}
