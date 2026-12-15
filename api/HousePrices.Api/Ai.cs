using System.Text.RegularExpressions;
using Npgsql;

namespace HousePrices.Api;

/// <summary>
/// The two AI features, "Ask the data" and "Read a listing": which Claude model they use and how
/// many times a day, across all visitors, they may be used. Each costs money, so a public site
/// needs a limit; past it they say "try again tomorrow".
/// </summary>
public sealed record AiSettings(string Model, int DailyLimit, int PerVisitorHourly)
{
    public const string DefaultModel = "claude-haiku-5-5";

    public static AiSettings From(IConfiguration config) => new(
        config["Ai:Model"] is { Length: > 0 } model ? model : DefaultModel,
        int.TryParse(config["Ai:DailyLimit"], out var daily) ? daily : 20,
        int.TryParse(config["Ai:PerVisitorHourly"], out var hourly) ? hourly : 5);
}

/// <summary>
/// Who a visitor is, for the hourly limit, from X-Forwarded-For. The site is reached two ways,
/// and each fills the list differently (both checked on the live site):
/// - through Firebase Hosting, on the site's own domain: exactly [visitor, Firebase's server].
///   Firebase drops whatever the visitor sent, and its servers change from request to request.
/// - straight to Cloud Run's run.app address: [anything the visitor sent..., visitor], since
///   Google's front end adds the address it was reached from at the end.
/// So two entries means the first, otherwise the last. A visitor going straight to run.app and
/// sending exactly one made-up address can still pass as someone else; the daily limit for
/// everyone holds regardless.
/// </summary>
public static class VisitorAddress
{
    public static string Of(string? forwardedFor, string? connectedFrom)
    {
        var entries = (forwardedFor ?? "").Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
        return entries.Length switch
        {
            0 => connectedFrom ?? "",
            2 => entries[0],
            _ => entries[^1],
        };
    }

    /// <summary>How many entries the header had: logged, so the setting can be checked without logging addresses.</summary>
    public static int Entries(string? forwardedFor) =>
        (forwardedFor ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries).Length;
}

/// <summary>
/// Tokens a use took, for working out what it cost: read (not counting the cache), written, read
/// from the cache and written to it.
/// </summary>
public sealed record AiTokens(long Input, long Output, long CacheRead, long CacheWrite = 0)
{
    public static AiTokens Of(Anthropic.Models.Messages.Usage usage) =>
        new(usage.InputTokens, usage.OutputTokens, usage.CacheReadInputTokens ?? 0, usage.CacheCreationInputTokens ?? 0);

    public static AiTokens operator +(AiTokens a, AiTokens b) =>
        new(a.Input + b.Input, a.Output + b.Output, a.CacheRead + b.CacheRead, a.CacheWrite + b.CacheWrite);
}

/// <summary>Uses counted per day across all visitors. Nothing about the visitor is kept.</summary>
public interface IAiUsage
{
    /// <summary>Counts one use if today's are under the limit; false if they aren't.</summary>
    Task<bool> TryUse(int limit, CancellationToken cancel);
    Task<int> UsedToday(CancellationToken cancel);
}

public sealed class PostgresAiUsage(NpgsqlDataSource db) : IAiUsage
{
    public async Task<bool> TryUse(int limit, CancellationToken cancel)
    {
        // One statement, so two visitors at once can't both take the last use.
        await using var cmd = db.CreateCommand("""
            insert into ai_usage as u (day, used) values (current_date, 1)
            on conflict (day) do update set used = u.used + 1 where u.used < @limit
            returning used
            """);
        cmd.Parameters.AddWithValue("limit", limit);
        return limit > 0 && await cmd.ExecuteScalarAsync(cancel) is not null;
    }

    public async Task<int> UsedToday(CancellationToken cancel)
    {
        await using var cmd = db.CreateCommand("select used from ai_usage where day = current_date");
        return await cmd.ExecuteScalarAsync(cancel) is int used ? used : 0;
    }
}

/// <summary>
/// Checks SQL written by the model before it is run. The database is the real guard (the login can
/// read only the `ask` schema, in read-only transactions, for a few seconds), so this only turns
/// away the obviously wrong early, with a reason the model can act on.
/// </summary>
public static partial class SqlGuard
{
    public const int MostLength = 4000;

    [GeneratedRegex(@"^\s*(select|with)\b", RegexOptions.IgnoreCase)]
    private static partial Regex Reads();

    // Words that only make sense for changing things, or for reaching outside the ask schema.
    [GeneratedRegex(
        @"\b(insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|copy|call|do|execute|prepare|listen|notify|vacuum|analyze|lock|set|reset|begin|commit|rollback|savepoint|pg_\w+|lo_\w+|dblink\w*|current_setting|set_config|public|pg_catalog|information_schema|\w*to_xml\w*|ts_stat)\b",
        RegexOptions.IgnoreCase)]
    private static partial Regex Forbidden();

    // Escaped names (U&"..."), escaped strings (E'...') and dollar quoting ($$...$$): the word check
    // below can't see through them, so they aren't needed and aren't allowed.
    [GeneratedRegex(@"(?<![\w'])(U&|E')|\$\w*\$", RegexOptions.IgnoreCase)]
    private static partial Regex Escapes();

    /// <summary>Why the SQL won't be run, or null if it may be.</summary>
    public static string? Problem(string? sql)
    {
        if (string.IsNullOrWhiteSpace(sql)) return "No SQL was given.";
        if (sql.Length > MostLength) return $"The query is too long (at most {MostLength} characters).";
        if (Escapes().IsMatch(sql)) return "Write names and strings plainly: no U&, E'' or $$ quoting.";
        var text = WithoutStrings(sql).TrimEnd().TrimEnd(';');
        if (text.Contains(';')) return "Run one statement at a time.";
        if (!Reads().IsMatch(text)) return "Only SELECT queries can be run.";
        if (Forbidden().Match(text) is { Success: true } word)
            return $"\"{word.Value}\" isn't allowed: only read the tables sales, districts and outwards.";
        return null;
    }

    /// <summary>Text with quoted strings and comments blanked, so 'a;b' or -- drop isn't misread.</summary>
    public static string WithoutStrings(string sql) =>
        Regex.Replace(sql, @"'(?:[^']|'')*'|""(?:[^""]|"""")*""|--[^\n]*|/\*.*?\*/", m =>
            m.Value[0] == '"' ? m.Value : "''", RegexOptions.Singleline);
}
