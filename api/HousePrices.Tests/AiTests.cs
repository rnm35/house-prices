using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using HousePrices.Api;
using HousePrices.Model;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Npgsql;

namespace HousePrices.Tests;

public class VisitorAddressTests
{
    [Theory]
    [InlineData("203.0.113.9", 0, "203.0.113.9")]
    [InlineData("6.6.6.6, 203.0.113.9", 0, "203.0.113.9")]  // a made-up address in front is ignored
    [InlineData(" 6.6.6.6 ,203.0.113.9 ", 0, "203.0.113.9")]
    [InlineData("6.6.6.6, 203.0.113.9, 35.191.0.1", 1, "203.0.113.9")]  // behind a load balancer
    [InlineData("", 0, "10.0.0.1")]  // no header: the connection's own address
    [InlineData("203.0.113.9", 1, "10.0.0.1")]  // fewer entries than proxies: the connection's
    public void The_entry_our_own_front_end_added_is_used(string header, int hops, string visitor) =>
        Assert.Equal(visitor, VisitorAddress.Of(header, "10.0.0.1", hops));

    [Fact]
    public void Only_the_number_of_entries_is_reported() =>
        Assert.Equal(2, VisitorAddress.Entries("6.6.6.6, 203.0.113.9"));
}

public class SqlGuardTests
{
    [Theory]
    [InlineData("select count(*) from sales")]
    [InlineData("  SELECT price FROM sales WHERE street = 'SET; DROP' ;")]
    [InlineData("with o as (select * from outwards where outward = 'DH1') select * from o")]
    [InlineData("select percentile_cont(0.5) within group (order by price) from sales -- the median; drop")]
    [InlineData("select count(*) from sales where type = 'F' or saon = 'E'")]
    public void Reading_queries_may_run(string sql) => Assert.Null(SqlGuard.Problem(sql));

    [Theory]
    [InlineData("")]
    [InlineData("delete from sales")]
    [InlineData("select 1; select 2")]
    [InlineData("select 1; drop table sales")]
    [InlineData("with x as (delete from sales returning *) select * from x")]
    [InlineData("select * from public.homes")]
    [InlineData("select * from \"public\".homes")]
    [InlineData("select pg_sleep(60)")]
    [InlineData("select set_config('statement_timeout', '0', false)")]
    [InlineData("select * from pg_catalog.pg_roles")]
    [InlineData("set transaction read write")]
    // Ways round the word check: escaped names, SQL run from a string, and quoting the check misreads.
    [InlineData("select U&\"\\0073et_config\"('work_mem', '1GB', false)")]
    [InlineData("select query_to_xml('select set_config(''work_mem'', ''1GB'', false)', true, true, '')")]
    [InlineData("select ts_stat('select to_tsvector(set_config(''work_mem'', ''1GB'', false))')")]
    [InlineData("select E'\\'', set_config('work_mem', '1GB', false) --'")]
    [InlineData("select $$'$$, set_config('work_mem', '1GB', false), '$$'")]
    public void Anything_else_is_turned_away_with_a_reason(string sql) => Assert.NotNull(SqlGuard.Problem(sql));

    [Fact]
    public void Very_long_queries_are_turned_away() =>
        Assert.NotNull(SqlGuard.Problem("select 1" + new string(' ', SqlGuard.MostLength)));
}

public class ListingParseTests
{
    [Fact]
    public void Known_flags_are_kept_once_and_unknown_ones_dropped()
    {
        var read = ListingReader.Parse("""
            {"details": {"address": "14 Mill Lane, Hexham", "postcode": "NE46 3AB", "type": "S",
                         "tenure": "L", "bedrooms": 3, "asking_price": 185000, "floor_area_sqm": 81.5,
                         "lease_years_left": 62},
             "flags": [{"flag": "short_lease", "quote": "62 years remaining"},
                       {"flag": "short_lease", "quote": "short lease"},
                       {"flag": "lovely_garden", "quote": "a lovely garden"}]}
            """);
        Assert.NotNull(read);
        Assert.Equal("14 Mill Lane, Hexham", read.Details.Address);
        Assert.Equal(185000, read.Details.AskingPrice);
        Assert.Equal(62, read.Details.LeaseYearsLeft);
        Assert.Equal(["short_lease"], read.Flags.Select(f => f.Flag));
    }

    [Theory]
    [InlineData("not json")]
    [InlineData("{\"flags\": []}")]
    public void Unreadable_answers_give_nothing(string json) => Assert.Null(ListingReader.Parse(json));
}

/// <summary>The AI endpoints, with the model replaced by fakes: no API calls, no cost.</summary>
public class AiEndpointTests
{
    private sealed class FakeAsker : IAsker
    {
        public readonly List<string> Asked = [];

        public Task<AskAnswer> Ask(string question, CancellationToken cancel)
        {
            Asked.Add(question);
            return Task.FromResult(new AskAnswer("42 sales.", [new("select 42", ["n"], [[42]], false, null)], true));
        }
    }

    private sealed class FakeReader : IListingReader
    {
        public Task<ListingReading?> Read(string listing, CancellationToken cancel) => Task.FromResult<ListingReading?>(
            new(new(null, null, "F", "L", 2, 150000, null, 70), [new("short_lease", "70 years left")], null));
    }

    private sealed class CountedUsage : IAiUsage
    {
        public int Used;

        public Task<bool> TryUse(int limit, CancellationToken cancel) =>
            Task.FromResult(Used < limit && ++Used > 0);

        public Task<int> UsedToday(CancellationToken cancel) => Task.FromResult(Used);
    }

    private sealed class App(bool on, int daily = 20, int hourly = 5) : WebApplicationFactory<Program>
    {
        public readonly FakeAsker Asker = new();
        public readonly CountedUsage Usage = new();

        protected override void ConfigureWebHost(Microsoft.AspNetCore.Hosting.IWebHostBuilder builder)
        {
            builder.UseSetting("ModelFolder", EndpointTests.App.Folder);
            builder.UseSetting("Ai:DailyLimit", daily.ToString());
            builder.UseSetting("Ai:PerVisitorHourly", hourly.ToString());
            builder.ConfigureServices(s =>
            {
                s.AddSingleton<IHomeStore>(new FakeHomeStore(ParityExamples.Load(EndpointTests.App.Folder).Homes));
                s.AddSingleton<IAiUsage>(Usage);
                s.RemoveAll<IAsker>();
                s.RemoveAll<IListingReader>();
                if (on)
                {
                    s.AddSingleton<IAsker>(Asker);
                    s.AddSingleton<IListingReader>(new FakeReader());
                }
            });
        }
    }

    private static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);
    private static readonly string Listing = new('x', 60);

    private sealed record Status(bool Ask, bool Listing, string Model, int DailyLimit, int LeftToday);

    private static Task<HttpResponseMessage> Ask(HttpClient client, string question, string visitor = "1.2.3.4")
    {
        var request = new HttpRequestMessage(HttpMethod.Post, "/api/ask") { Content = JsonContent.Create(new { question }) };
        request.Headers.Add("X-Forwarded-For", visitor);
        return client.SendAsync(request);
    }

    [Fact]
    public async Task Questions_are_answered_with_their_queries_and_counted()
    {
        await using var app = new App(on: true);
        var client = app.CreateClient();
        var response = await Ask(client, "  How many sales in DH1?  ");
        response.EnsureSuccessStatusCode();
        var answer = await response.Content.ReadFromJsonAsync<AskAnswer>(Web);
        Assert.Equal("42 sales.", answer!.Answer);
        Assert.Single(answer.Queries);
        Assert.Equal(["How many sales in DH1?"], app.Asker.Asked);
        var status = await client.GetFromJsonAsync<Status>("/api/ai", Web);
        Assert.Equal(new Status(true, true, AiSettings.DefaultModel, 20, 19), status);
    }

    [Theory]
    [InlineData("hi")]
    [InlineData("")]
    public async Task Questions_too_short_are_refused_without_being_counted(string question)
    {
        await using var app = new App(on: true);
        Assert.Equal(HttpStatusCode.BadRequest, (await Ask(app.CreateClient(), question)).StatusCode);
        Assert.Equal(0, app.Usage.Used);
    }

    [Fact]
    public async Task Past_the_daily_limit_everyone_is_told_to_come_back_tomorrow()
    {
        await using var app = new App(on: true, daily: 2);
        var client = app.CreateClient();
        Assert.True((await Ask(client, "Question one?", "1.1.1.1")).IsSuccessStatusCode);
        Assert.True((await Ask(client, "Question two?", "2.2.2.2")).IsSuccessStatusCode);
        var third = await Ask(client, "Question three?", "3.3.3.3");
        Assert.Equal(HttpStatusCode.TooManyRequests, third.StatusCode);
        Assert.Contains("tomorrow", await third.Content.ReadAsStringAsync());
        Assert.Equal(2, app.Asker.Asked.Count);
    }

    [Fact]
    public async Task One_visitor_gets_a_few_an_hour_and_others_are_unaffected()
    {
        await using var app = new App(on: true, hourly: 2);
        var client = app.CreateClient();
        Assert.True((await Ask(client, "Question one?")).IsSuccessStatusCode);
        Assert.True((await Ask(client, "Question two?")).IsSuccessStatusCode);
        Assert.Equal(HttpStatusCode.TooManyRequests, (await Ask(client, "Question three?")).StatusCode);
        Assert.True((await Ask(client, "Someone else's?", "9.9.9.9")).IsSuccessStatusCode);
    }

    [Fact]
    public async Task Made_up_addresses_in_front_dont_get_a_visitor_round_the_limit()
    {
        await using var app = new App(on: true, hourly: 2);
        var client = app.CreateClient();
        Assert.True((await Ask(client, "Question one?", "1.2.3.4")).IsSuccessStatusCode);
        Assert.True((await Ask(client, "Question two?", "7.7.7.7, 1.2.3.4")).IsSuccessStatusCode);
        Assert.Equal(HttpStatusCode.TooManyRequests, (await Ask(client, "Question three?", "8.8.8.8, 1.2.3.4")).StatusCode);
    }

    [Fact]
    public async Task Listings_are_read()
    {
        await using var app = new App(on: true);
        var response = await app.CreateClient().PostAsJsonAsync("/api/listing", new { text = Listing });
        response.EnsureSuccessStatusCode();
        var read = await response.Content.ReadFromJsonAsync<ListingReading>(Web);
        Assert.Equal("short_lease", read!.Flags.Single().Flag);
        Assert.Equal(70, read.Details.LeaseYearsLeft);
    }

    [Fact]
    public async Task Without_a_key_both_say_they_are_off_and_nothing_is_counted()
    {
        await using var app = new App(on: false);
        var client = app.CreateClient();
        Assert.Equal(HttpStatusCode.ServiceUnavailable, (await Ask(client, "How many sales in DH1?")).StatusCode);
        Assert.Equal(HttpStatusCode.ServiceUnavailable,
            (await client.PostAsJsonAsync("/api/listing", new { text = Listing })).StatusCode);
        var status = await client.GetFromJsonAsync<Status>("/api/ai", Web);
        Assert.False(status!.Ask || status.Listing);
        Assert.Equal(0, app.Usage.Used);
    }

    [Theory]
    [InlineData("/ask")]
    [InlineData("/listing")]
    public async Task The_pages_are_part_of_the_site(string path)
    {
        await using var app = new App(on: true);
        var response = await app.CreateClient().GetAsync(path);
        // The built site isn't there in tests; the address still goes to the page, not "not found".
        Assert.NotEqual(HttpStatusCode.MethodNotAllowed, response.StatusCode);
    }
}

public sealed class AskerDatabaseFactAttribute : FactAttribute
{
    public AskerDatabaseFactAttribute()
    {
        if (LocalDatabase.AskerConnectionString is null)
            Skip = "Needs the local database with the asker login (houseprices ask-setup).";
    }
}

/// <summary>What the model's queries can and can't do, on the local database as the asker login.</summary>
public class AskerDatabaseTests
{
    private static AskDatabase Db() => new(NpgsqlDataSource.Create(LocalDatabase.AskerConnectionString!));

    [AskerDatabaseFact]
    public async Task It_reads_the_ask_tables()
    {
        var run = await Db().Run("select count(*) as n from outwards where outward = 'DH1'", default);
        Assert.Null(run.Problem);
        Assert.Equal(["n"], run.Columns);
        Assert.Equal(1L, run.Rows.Single()[0]);
    }

    [AskerDatabaseFact]
    public async Task It_shows_at_most_fifty_rows_and_says_there_are_more()
    {
        var run = await Db().Run("select outward from outwards", default);
        Assert.Equal(AskDatabase.MostRows, run.Rows.Count);
        Assert.True(run.More);
    }

    [AskerDatabaseFact]
    public async Task Mistakes_come_back_as_reasons_the_model_can_fix()
    {
        var run = await Db().Run("select prise from sales limit 1", default);
        Assert.Contains("prise", run.Problem);
    }

    [AskerDatabaseFact]
    public async Task The_login_itself_can_read_nothing_else_and_change_nothing()
    {
        // Past the guard, straight to the database: the login's own limits hold.
        await using var db = new NpgsqlConnection(LocalDatabase.AskerConnectionString);
        await db.OpenAsync();
        foreach (var sql in new[]
        {
            "select count(*) from public.homes",
            "select count(*) from public.recent_sales",
            "select * from public.ai_usage",
            "create table ask.x (a int)",
            "insert into ask.districts (district) values ('x')",
        })
        {
            await using var cmd = new NpgsqlCommand(sql, db);
            await Assert.ThrowsAsync<PostgresException>(() => cmd.ExecuteNonQueryAsync());
        }
    }
}
