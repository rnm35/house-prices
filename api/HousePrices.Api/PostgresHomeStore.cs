using System.Data.Common;
using System.Text.Json;
using HousePrices.Model;
using Npgsql;

namespace HousePrices.Api;

/// <summary>Reads the tables <c>houseprices load-homes</c> writes.</summary>
public sealed class PostgresHomeStore(NpgsqlDataSource db) : IHomeStore
{
    public const int NearbyMetres = 2_000;
    private const string Point = "ST_SetSRID(ST_MakePoint(@east, @north), 27700)";
    // Positions are stored on the British National Grid; maps want latitude and longitude.
    private const string LatLon = "ST_Y(ST_Transform(place, 4326)), ST_X(ST_Transform(place, 4326))";

    public async Task<IReadOnlyList<Address>> Search(string query, int limit, CancellationToken cancel)
    {
        // A postcode lists its homes in street order; anything else is matched loosely on the
        // number and street, so "24 dene terace" still finds 24 DENE TERRACE.
        var postcode = Addresses.AsPostcode(query);
        await using var cmd = postcode is null
            ? db.CreateCommand("""
                select id, saon, paon, street, postcode, type from homes
                where (coalesce(paon, '') || ' ' || coalesce(street, '')) % @text
                order by similarity(coalesce(paon, '') || ' ' || coalesce(street, ''), @text) desc, id
                limit @limit
                """)
            : db.CreateCommand("""
                select id, saon, paon, street, postcode, type from homes
                where replace(postcode, ' ', '') = @postcode
                order by street, nullif(substring(paon from '^[0-9]+'), '')::int nulls last, paon, saon
                limit @limit
                """);
        cmd.Parameters.AddWithValue("text", query.Trim().ToUpperInvariant());
        cmd.Parameters.AddWithValue("postcode", postcode?.Replace(" ", "") ?? "");
        cmd.Parameters.AddWithValue("limit", limit);
        var found = new List<Address>();
        await using var r = await cmd.ExecuteReaderAsync(cancel);
        while (await r.ReadAsync(cancel))
            found.Add(new(r.GetInt64(0), Addresses.Join(Text(r, 1), Text(r, 2), Text(r, 3)),
                          r.GetString(4), r.GetString(5)));
        return found;
    }

    public async Task<StoredHome?> Get(long id, CancellationToken cancel)
    {
        await using var cmd = db.CreateCommand($"select *, {LatLon} from homes where id = @id");
        cmd.Parameters.AddWithValue("id", id);
        await using var r = await cmd.ExecuteReaderAsync(cancel);
        if (!await r.ReadAsync(cancel)) return null;

        var columns = Enumerable.Range(0, r.FieldCount).ToDictionary(r.GetName);
        string? S(string name) => Text(r, columns[name]);
        // Every double column is a model input, named as Python names it.
        int lat = r.FieldCount - 2, lon = r.FieldCount - 1;
        var numbers = Enumerable.Range(0, lat)
            .Where(i => r.GetDataTypeName(i) == "double precision")
            .ToDictionary(r.GetName, i => r.IsDBNull(i) ? (double?)null : r.GetDouble(i));
        var facts = new Home
        {
            Type = S("type")!,
            Tenure = S("tenure"),
            Saon = S("saon"),
            Areas = new() { ["district"] = S("district"), ["outward"] = S("outward"), ["sector"] = S("sector") },
            Numbers = numbers,
        };
        var lastDate = r.IsDBNull(columns["last_date"]) ? (DateOnly?)null
            : r.GetFieldValue<DateOnly>(columns["last_date"]);
        return new(id, Addresses.Join(S("saon"), S("paon"), S("street")), S("postcode")!, S("sector"),
                   lastDate, numbers.GetValueOrDefault("east"), numbers.GetValueOrDefault("north"), facts, Where(r, lat, lon));
    }

    public async Task<IReadOnlyList<Sale>> SimilarNearby(StoredHome home, int limit, CancellationToken cancel)
    {
        // Same type of home, closest first. Without a position, the same postcode sector, newest first.
        var placed = home.East is not null && home.North is not null;
        await using var cmd = placed
            ? db.CreateCommand($"""
                select price, date, saon, paon, street, postcode, type, ST_Distance(place, {Point}), {LatLon}
                from recent_sales
                where type = @type and ST_DWithin(place, {Point}, @metres)
                order by place <-> {Point}, date desc
                limit @limit
                """)
            : db.CreateCommand($"""
                select price, date, saon, paon, street, postcode, type, null::float8, {LatLon}
                from recent_sales
                where type = @type and postcode like @sector || ' %'
                order by date desc
                limit @limit
                """);
        cmd.Parameters.AddWithValue("type", home.Facts.Type);
        cmd.Parameters.AddWithValue("east", home.East ?? 0);
        cmd.Parameters.AddWithValue("north", home.North ?? 0);
        cmd.Parameters.AddWithValue("metres", NearbyMetres);
        cmd.Parameters.AddWithValue("sector", home.Sector ?? "");
        cmd.Parameters.AddWithValue("limit", limit);
        var sales = new List<Sale>();
        await using var r = await cmd.ExecuteReaderAsync(cancel);
        while (await r.ReadAsync(cancel))
            sales.Add(new(r.GetInt32(0), r.GetFieldValue<DateOnly>(1),
                          Addresses.Join(Text(r, 2), Text(r, 3), Text(r, 4)), r.GetString(5), r.GetString(6),
                          r.IsDBNull(7) ? null : Math.Round(r.GetDouble(7)), Where(r, 8, 9)));
        return sales;
    }

    public async Task<IReadOnlyDictionary<string, JsonElement>> About(CancellationToken cancel)
    {
        await using var cmd = db.CreateCommand("select key, value from about");
        await using var r = await cmd.ExecuteReaderAsync(cancel);
        var about = new Dictionary<string, JsonElement>();
        while (await r.ReadAsync(cancel)) about[r.GetString(0)] = JsonDocument.Parse(r.GetString(1)).RootElement.Clone();  // stored as JSON
        return about;
    }

    /// <summary>A connection string from the usual PGHOST, PGPORT, PGUSER... settings.</summary>
    public static string FromSettings(Func<string, string?> setting) => new NpgsqlConnectionStringBuilder
    {
        Host = setting("PGHOST") ?? "localhost",
        Port = int.TryParse(setting("PGPORT"), out var port) ? port : 5432,
        Username = setting("PGUSER"),
        Password = setting("PGPASSWORD"),
        Database = setting("PGDATABASE"),
    }.ConnectionString;

    private static Position? Where(DbDataReader r, int lat, int lon) =>
        r.IsDBNull(lat) ? null : new(Math.Round(r.GetDouble(lat), 6), Math.Round(r.GetDouble(lon), 6));

    private static string? Text(DbDataReader r, int i) => r.IsDBNull(i) ? null : r.GetString(i);
}
