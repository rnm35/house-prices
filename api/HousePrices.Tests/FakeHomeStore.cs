using System.Text.Json;
using HousePrices.Api;
using HousePrices.Model;

namespace HousePrices.Tests;

/// <summary>
/// The fixture's example homes, given made-up addresses, in place of PostgreSQL. They have all
/// sold before, so a copy of the first that never has is added at the end.
/// </summary>
public sealed class FakeHomeStore(IReadOnlyList<Home> examples) : IHomeStore
{
    private readonly Home[] homes = [.. examples, NeverSold(examples[0])];

    public long NeverSoldId => homes.Length;

    private static Home NeverSold(Home home)
    {
        string[] previous = ["updated_last", "updated_mean", "last_relative", "last_y", "years_since", "last_was_new"];
        var numbers = home.Numbers.ToDictionary(p => p.Key, p => previous.Contains(p.Key) ? null : p.Value);
        numbers["earlier_sales"] = 0;
        return new Home { Type = home.Type, Tenure = home.Tenure, Saon = home.Saon, Areas = home.Areas, Numbers = numbers };
    }

    public static readonly Sale[] Sales =
    [
        new(150_000, new DateOnly(2026, 7, 1), "1 HIGH STREET", "ZZ1 1AA", "T", 120, new(54.62, -1.68)),
        new(160_000, new DateOnly(2026, 6, 1), "3 HIGH STREET", "ZZ1 1AA", "T", 340, new(54.621, -1.681)),
    ];

    public StoredHome Home(long id) => new(
        id, $"{id} STREET {id % 6}", "ZZ1 1AA", "ZZ1 1",
        homes[(int)id - 1].Get("earlier_sales") > 0 ? new DateOnly(2019, 5, 1) : null,
        homes[(int)id - 1].Get("east"), homes[(int)id - 1].Get("north"), homes[(int)id - 1], new(54.6, -1.7));

    public Task<IReadOnlyList<Address>> Search(string query, int limit, CancellationToken cancel) =>
        Task.FromResult<IReadOnlyList<Address>>(
            [.. Enumerable.Range(1, homes.Length).Select(i => Home(i))
                .Where(h => h.Address.Contains(query.Trim(), StringComparison.OrdinalIgnoreCase))
                .Take(limit).Select(h => new Address(h.Id, h.Address, h.Postcode, h.Facts.Type))]);

    public Task<StoredHome?> Get(long id, CancellationToken cancel) =>
        Task.FromResult(id >= 1 && id <= homes.Length ? Home(id) : null);

    public Task<IReadOnlyList<Sale>> SimilarNearby(StoredHome home, int limit, CancellationToken cancel) =>
        Task.FromResult<IReadOnlyList<Sale>>([.. Sales.Take(limit)]);

    public Task<IReadOnlyDictionary<string, JsonElement>> About(CancellationToken cancel) =>
        Task.FromResult<IReadOnlyDictionary<string, JsonElement>>(
            new Dictionary<string, JsonElement> { ["as_of"] = JsonSerializer.SerializeToElement("2026-08-15") });
}
