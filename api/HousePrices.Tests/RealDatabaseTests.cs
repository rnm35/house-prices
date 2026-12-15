using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using HousePrices.Api;
using HousePrices.Model;
using Microsoft.AspNetCore.Mvc.Testing;
using Npgsql;

namespace HousePrices.Tests;

/// <summary>
/// A PostgreSQL server with PostGIS to make throwaway databases on: TEST_DATABASE on CI (a
/// service container), otherwise the local server from the repository's <c>.env</c>, if it's
/// running. Each test run makes its own database and drops it at the end.
/// </summary>
public static class TestServer
{
    public static readonly string? Admin = Find();

    private static string? Find()
    {
        if (Environment.GetEnvironmentVariable("TEST_DATABASE") is { Length: > 0 } ci) return ci;
        if (LocalDatabase.Setting("PGUSER") is null) return null;
        var local = new NpgsqlConnectionStringBuilder(PostgresHomeStore.FromSettings(LocalDatabase.Setting))
        {
            Timeout = 3,
            Pooling = false,
        }.ConnectionString;
        try
        {
            using var db = new NpgsqlConnection(local);
            db.Open();
            return local;
        }
        catch (Exception e) when (e is NpgsqlException or System.Net.Sockets.SocketException) { return null; }
    }
}

public sealed class RealDatabaseFactAttribute : FactAttribute
{
    public RealDatabaseFactAttribute()
    {
        if (TestServer.Admin is null) Skip = "Needs PostgreSQL with PostGIS: TEST_DATABASE, or the local one in .env.";
    }
}

/// <summary>
/// The database made from <c>fixture/database.sql</c>: a few hundred real homes and their
/// sectors' recent sales, built by the load's own schema.sql and swap.sql (<c>houseprices
/// fixture-db</c>), then ask.sql, the scorecard's tables and the <c>asker</c> login. And the API
/// running on it, with the test model.
/// </summary>
public sealed class RealDatabase : IAsyncLifetime
{
    private static readonly string Fixture = Path.Combine(AppContext.BaseDirectory, "fixture");
    public string Name { get; } = $"houseprices_test_{Guid.NewGuid():N}"[..28];
    public string ConnectionString { get; private set; } = "";
    public string AskerConnectionString { get; private set; } = "";
    public NpgsqlDataSource Db { get; private set; } = null!;
    public WebApplicationFactory<Program> App { get; private set; } = null!;

    public async Task InitializeAsync()
    {
        if (TestServer.Admin is not { } admin) return;
        await using (var server = new NpgsqlConnection(admin))
        {
            await server.OpenAsync();
            await Run(server, $"create database {Name}");
        }
        ConnectionString = new NpgsqlConnectionStringBuilder(admin) { Database = Name, Pooling = true }.ConnectionString;
        var password = Environment.GetEnvironmentVariable("ASKER_PASSWORD") ?? LocalDatabase.Setting("ASKER_PASSWORD")
            ?? throw new InvalidOperationException("Set ASKER_PASSWORD for the asker login.");
        await using (var db = new NpgsqlConnection(new NpgsqlConnectionStringBuilder(ConnectionString) { Pooling = false }.ConnectionString))
        {
            await db.OpenAsync();
            await Run(db, File.ReadAllText(Path.Combine(Fixture, "database.sql")));
            await Run(db, "set search_path to public");  // pg_dump's script empties it
            // A server that has the login already keeps its password: the local one is real.
            await Run(db, $"""
                do $$ begin
                    if not exists (select from pg_roles where rolname = 'asker') then
                        create role asker login password '{password.Replace("'", "''")}';
                    end if;
                end $$;
                grant connect on database {Name} to asker;
                """);
            await Run(db, File.ReadAllText(Path.Combine(Fixture, "ask.sql")));
        }
        Db = NpgsqlDataSource.Create(ConnectionString);
        await new PostgresScorecard(Db).Prepare(default);
        AskerConnectionString = new NpgsqlConnectionStringBuilder(ConnectionString)
        { Username = "asker", Password = password, Pooling = false }.ConnectionString;
        App = new Factory(ConnectionString);
    }

    public async Task DisposeAsync()
    {
        if (TestServer.Admin is not { } admin) return;
        await App.DisposeAsync();
        await Db.DisposeAsync();
        NpgsqlConnection.ClearAllPools();
        await using var server = new NpgsqlConnection(admin);
        await server.OpenAsync();
        await Run(server, $"drop database if exists {Name} with (force)");
    }

    private static async Task Run(NpgsqlConnection db, string sql)
    {
        await using var cmd = new NpgsqlCommand(sql, db);
        await cmd.ExecuteNonQueryAsync();
    }

    private sealed class Factory(string connection) : WebApplicationFactory<Program>
    {
        protected override void ConfigureWebHost(Microsoft.AspNetCore.Hosting.IWebHostBuilder builder)
        {
            builder.UseSetting("ModelFolder", Fixture);
            builder.UseSetting("ConnectionStrings:Homes", connection);
            builder.UseSetting("ANTHROPIC_API_KEY", "");
        }
    }
}

/// <summary>The API's own SQL, run on a real database: what the fake store in the other tests can't check.</summary>
public class RealDatabaseTests(RealDatabase db) : IClassFixture<RealDatabase>
{
    private static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);
    private readonly HttpClient _client = db.App?.CreateClient()!;

    private sealed record HomeAnswer(long Id, string Address, string Postcode, string Type, Estimate Estimate);

    private async Task<T> Get<T>(string url) => (await _client.GetFromJsonAsync<T>(url, Web))!;

    private async Task<List<T>> Rows<T>(string sql, Func<NpgsqlDataReader, T> read)
    {
        await using var cmd = db.Db.CreateCommand(sql);
        await using var r = await cmd.ExecuteReaderAsync();
        var rows = new List<T>();
        while (await r.ReadAsync()) rows.Add(read(r));
        return rows;
    }

    [RealDatabaseFact]
    public async Task A_postcode_typed_any_way_finds_all_its_homes()
    {
        var (postcode, homes) = (await Rows(
            "select postcode, count(*)::int from homes group by postcode order by 2 desc, 1 limit 1",
            r => (r.GetString(0), r.GetInt32(1))))[0];

        foreach (var typed in new[] { postcode, postcode.Replace(" ", "").ToLowerInvariant() })
        {
            var found = await Get<Address[]>($"/api/addresses?q={Uri.EscapeDataString(typed)}&limit=50");
            Assert.Equal(Math.Min(homes, 50), found.Length);
            Assert.All(found, a => Assert.Equal(postcode, a.Postcode));
        }
    }

    [RealDatabaseFact]
    public async Task A_number_and_street_finds_that_home_first()
    {
        var picked = await Rows("""
            select id, paon, street, outward from homes
            where saon = '' and paon ~ '^[0-9]+$' and street <> '' order by id limit 5
            """, r => (Id: r.GetInt64(0), Number: r.GetString(1), Street: r.GetString(2), Outward: r.GetString(3)));
        Assert.Equal(5, picked.Count);
        foreach (var home in picked)
        {
            var found = await Get<Address[]>(
                $"/api/addresses?q={Uri.EscapeDataString($"{home.Number} {home.Street} {home.Outward}".ToLowerInvariant())}");
            Assert.Equal(home.Id, found[0].Id);
        }
    }

    [RealDatabaseFact]
    public async Task A_misspelt_street_still_finds_its_homes()
    {
        var id = (await Rows("select id from homes where length(street) >= 10 order by id limit 1", r => r.GetInt64(0)))[0];
        var home = await Get<HomeAnswer>($"/api/homes/{id}");
        var street = home.Address.Split(", ")[^1];
        var misspelt = street.Remove(street.Length / 2, 1);

        var found = await Get<Address[]>($"/api/addresses?q={Uri.EscapeDataString(misspelt)}&limit=50");
        Assert.Contains(found, a => a.Text.EndsWith(street));
    }

    [RealDatabaseFact]
    public async Task Every_home_gets_an_estimate_and_an_unknown_one_doesnt()
    {
        var ids = await Rows("select id from homes", r => r.GetInt64(0));
        Assert.True(ids.Count > 300, $"only {ids.Count} homes in the fixture");
        foreach (var id in ids)
        {
            var e = (await Get<HomeAnswer>($"/api/homes/{id}")).Estimate;
            Assert.True(e.Low > 0 && e.Low <= e.Middle && e.Middle <= e.High && double.IsFinite(e.High), $"home {id}: {e}");
        }
        Assert.Equal(HttpStatusCode.NotFound, (await _client.GetAsync($"/api/homes/{ids.Max() + 1}")).StatusCode);
    }

    [RealDatabaseFact]
    public async Task A_person_looking_at_an_estimate_is_counted()
    {
        var id = (await Rows("select min(id) from homes", r => r.GetInt64(0)))[0];
        using var request = new HttpRequestMessage(HttpMethod.Get, $"/api/homes/{id}");
        request.Headers.UserAgent.ParseAdd("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Firefox/140.0");
        (await _client.SendAsync(request)).EnsureSuccessStatusCode();
        var counts = await Rows("select kind, count from visits where day = current_date", r => (r.GetString(0), r.GetInt64(1)));
        Assert.Contains(counts, c => c.Item1 == "estimate" && c.Item2 >= 1);
    }

    [RealDatabaseFact]
    public async Task Similar_sales_are_the_same_type_nearby_and_closest_first()
    {
        var ids = await Rows("select id from homes order by id limit 40", r => r.GetInt64(0));
        var found = 0;
        foreach (var id in ids)
        {
            var home = await Get<HomeAnswer>($"/api/homes/{id}");
            var sales = await Get<Sale[]>($"/api/homes/{id}/similar-sales");
            Assert.InRange(sales.Length, 0, 10);
            Assert.All(sales, s => Assert.Equal(home.Type, s.Type));
            var metres = sales.Where(s => s.Metres is not null).Select(s => s.Metres!.Value).ToArray();
            Assert.All(metres, m => Assert.InRange(m, 0, PostgresHomeStore.NearbyMetres));
            Assert.Equal(metres.Order(), metres);
            Assert.All(sales.Where(s => s.Metres is not null), s =>
            {
                Assert.InRange(s.Where!.Lat, 49.8, 55.9);
                Assert.InRange(s.Where.Lon, -6.5, 1.8);
            });
            // Two years of sales registered by the estimate date, 15 August 2026.
            Assert.All(sales, s => Assert.InRange(s.Date, new DateOnly(2024, 6, 1), new DateOnly(2026, 8, 15)));
            found += sales.Length;
        }
        Assert.True(found > 40, $"only {found} similar sales for {ids.Count} homes");
    }

    [RealDatabaseFact]
    public async Task Homes_found_by_key_are_the_same_as_by_id()
    {
        var keys = (await Rows("select home, id from homes order by id limit 50", r => (r.GetString(0), r.GetInt64(1))))
            .ToDictionary(k => k.Item1, k => k.Item2);
        var store = new PostgresHomeStore(db.Db, new Streets(db.Db));

        var found = await store.GetByKeys([.. keys.Keys, "NO SUCH|HOME||"], default);
        Assert.Equal(keys.Count, found.Count);
        foreach (var (key, id) in keys.Take(5))
        {
            var byId = (await store.Get(id, default))!;
            Assert.Equal((byId.Id, byId.Address), (found[key].Id, found[key].Address));
            Assert.Equal(byId.Facts.Numbers, found[key].Facts.Numbers);
        }
    }

    [RealDatabaseFact]
    public async Task About_gives_the_date_the_estimates_are_for()
    {
        var about = await Get<JsonElement>("/api/about");
        Assert.Equal("2026-08-15", about.GetProperty("as_of").GetString());
    }

    [RealDatabaseFact]
    public async Task The_asker_login_starts_read_only_with_a_time_limit_and_sees_only_its_schema()
    {
        await using var asker = new NpgsqlConnection(db.AskerConnectionString);
        await asker.OpenAsync();
        async Task<object?> One(string sql, NpgsqlTransaction? tx = null)
        {
            await using var cmd = new NpgsqlCommand(sql, asker, tx);
            return await cmd.ExecuteScalarAsync();
        }

        Assert.Equal("on", await One("show default_transaction_read_only"));
        Assert.Equal("8s", await One("show statement_timeout"));
        Assert.Equal("ask", await One("show search_path"));
        Assert.True((long)(await One("select count(*) from sales"))! > 500);
        Assert.True((long)(await One("select count(*) from outwards"))! > 0);

        // The site's tables, and the day's AI use, are out of reach.
        foreach (var table in new[] { "public.homes", "public.recent_sales", "public.ai_usage", "public.visits" })
            Assert.Equal(PostgresErrorCodes.InsufficientPrivilege,
                (await Assert.ThrowsAsync<PostgresException>(() => One($"select count(*) from {table}"))).SqlState);

        // Read-only to start with; and turning that off still leaves it nothing it may change.
        Assert.Equal(PostgresErrorCodes.ReadOnlySqlTransaction,
            (await Assert.ThrowsAsync<PostgresException>(() => One("delete from districts"))).SqlState);
        foreach (var change in new[] { "delete from districts", "create table ask.mine (a int)", "create table public.mine (a int)" })
        {
            await using var tx = await asker.BeginTransactionAsync();
            await One("set transaction read write", tx);
            Assert.Equal(PostgresErrorCodes.InsufficientPrivilege,
                (await Assert.ThrowsAsync<PostgresException>(() => One(change, tx))).SqlState);
        }
    }

    [RealDatabaseFact]
    public async Task The_asker_login_gives_up_on_a_slow_query_after_8_seconds()
    {
        await using var asker = new NpgsqlConnection(db.AskerConnectionString);
        await asker.OpenAsync();
        await using var cmd = new NpgsqlCommand("select pg_sleep(10)", asker);
        var started = DateTime.UtcNow;
        var e = await Assert.ThrowsAsync<PostgresException>(() => cmd.ExecuteScalarAsync());
        Assert.Equal(PostgresErrorCodes.QueryCanceled, e.SqlState);
        Assert.InRange((DateTime.UtcNow - started).TotalSeconds, 7, 9.5);
    }

    [RealDatabaseFact]
    public async Task Ask_the_datas_queries_run_as_the_asker_and_explain_their_mistakes()
    {
        await using var source = NpgsqlDataSource.Create(db.AskerConnectionString);
        var ask = new AskDatabase(source);

        var run = await ask.Run("select outward, sales, median_price from outwards order by sales desc", default);
        Assert.Null(run.Problem);
        Assert.Equal(["outward", "sales", "median_price"], run.Columns);
        Assert.Contains(run.Rows, r => r[0] is "DL14" or "SE15");

        var wrong = await ask.Run("select price from sales where town = 'Bishop Auckland'", default);
        Assert.Contains("town", wrong.Problem);

        var many = await ask.Run("select price from sales", default);
        Assert.Equal(AskDatabase.MostRows, many.Rows.Count);
        Assert.True(many.More);
    }

    [RealDatabaseFact]
    public async Task AI_use_is_counted_across_visitors_up_to_the_days_limit()
    {
        var usage = new PostgresAiUsage(db.Db);
        var before = await usage.UsedToday(default);
        var allowed = 0;
        for (var i = 0; i < 5; i++) if (await usage.TryUse(before + 3, default)) allowed++;
        Assert.Equal(3, allowed);
        Assert.Equal(before + 3, await usage.UsedToday(default));
    }

    [RealDatabaseFact]
    public async Task A_scored_release_is_saved_whole_once_and_read_back()
    {
        var scorecard = new PostgresScorecard(db.Db);
        var released = new DateOnly(2026, 11, 27);
        var model = await scorecard.Record("test-model", new DateOnly(2026, 8, 15), null, default);
        Assert.Equal(model, await scorecard.Record("test-model", new DateOnly(2026, 8, 15), null, default));
        Assert.False(await scorecard.Scored(released, default));

        var store = new PostgresHomeStore(db.Db, new Streets(db.Db));
        var home = (await store.Get((await Rows("select min(id) from homes", r => r.GetInt64(0)))[0], default))!;
        var sale = new PaidSale("{TEST-1}", 150_000, new DateOnly(2026, 9, 12), home.Postcode, "T", "N", "F",
            "1", "", "TEST STREET", "DURHAM", "A", "A");
        var scores = new[] { new Score("All", 1, 0.05, 1, 1, 1, 0.3) };
        var release = new ReleaseScores(released, "test-model", new DateOnly(2026, 8, 15), 10, 9, 1, 1, DateTimeOffset.UtcNow, scores);
        await scorecard.Save(release, [new Scored(sale, home, 140_000, 155_000, 170_000)], default);

        Assert.True(await scorecard.Scored(released, default));
        var read = (await scorecard.Read(default)).Releases.Single(r => r.Released == released);
        Assert.Equal((1, 1, "All"), (read.Counted, read.Scored, read.Scores.Single().Group));

        // Saving the same release again fails and leaves the first as it was.
        await Assert.ThrowsAsync<PostgresException>(() => scorecard.Save(release, [new Scored(sale, home, 1, 2, 3)], default));
        Assert.Equal([155_000f], await Rows("select mid from scored_sales where sale = '{TEST-1}'", r => r.GetFloat(0)));
    }
}
