using System.Text.RegularExpressions;
using Npgsql;

namespace HousePrices.Api;

/// <summary>Visits on one day: pages loaded and estimates looked at.</summary>
public sealed record DayVisits(DateOnly Day, long Pages, long Estimates);

/// <summary>
/// Counts visits without cookies or anything else that identifies a visitor: only a running
/// total per day of pages loaded and estimates looked at. No addresses, IPs or browsers are kept.
/// </summary>
public interface IVisits
{
    Task Count(string kind, CancellationToken cancel);
    Task<IReadOnlyList<DayVisits>> Recent(int days, CancellationToken cancel);
}

public static partial class VisitCounting
{
    public const string Page = "page", Estimate = "estimate";

    /// <summary>Search engines, link previews and scripts aren't visitors.</summary>
    [GeneratedRegex("bot|crawl|spider|slurp|preview|curl|wget|python|http-client|headless", RegexOptions.IgnoreCase)]
    private static partial Regex Automated();

    public static bool IsPerson(HttpRequest request) =>
        request.Headers.UserAgent.ToString() is { Length: > 0 } agent && !Automated().IsMatch(agent);

    /// <summary>Counting must never break the site, so a failure is only logged.</summary>
    public static async Task CountQuietly(this IVisits visits, HttpContext context, string kind, ILogger log)
    {
        if (!HttpMethods.IsGet(context.Request.Method) || !IsPerson(context.Request)) return;
        try
        {
            await visits.Count(kind, context.RequestAborted);
        }
        catch (Exception error) when (error is NpgsqlException or TimeoutException or OperationCanceledException)
        {
            log.LogWarning("Couldn't count a visit: {Problem}", error.Message);
        }
    }
}

public sealed class PostgresVisits(NpgsqlDataSource db) : IVisits
{
    public async Task Count(string kind, CancellationToken cancel)
    {
        await using var cmd = db.CreateCommand("""
            insert into visits (day, kind, count) values (current_date, @kind, 1)
            on conflict (day, kind) do update set count = visits.count + 1
            """);
        cmd.Parameters.AddWithValue("kind", kind);
        await cmd.ExecuteNonQueryAsync(cancel);
    }

    public async Task<IReadOnlyList<DayVisits>> Recent(int days, CancellationToken cancel)
    {
        await using var cmd = db.CreateCommand("""
            select day,
                   coalesce(sum(count) filter (where kind = 'page'), 0),
                   coalesce(sum(count) filter (where kind = 'estimate'), 0)
            from visits where day > current_date - @days
            group by day order by day
            """);
        cmd.Parameters.AddWithValue("days", days);
        var found = new List<DayVisits>();
        await using var r = await cmd.ExecuteReaderAsync(cancel);
        while (await r.ReadAsync(cancel))
            found.Add(new(r.GetFieldValue<DateOnly>(0), r.GetInt64(1), r.GetInt64(2)));
        return found;
    }
}
