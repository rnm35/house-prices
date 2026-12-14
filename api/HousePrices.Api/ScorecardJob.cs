using System.Text.Json;
using HousePrices.Model;
using Npgsql;
using NpgsqlTypes;

namespace HousePrices.Api;

/// <summary>A model as first seen in use: its fingerprint and the date its estimates are for.</summary>
public sealed record ModelRecord(string Fingerprint, DateOnly AsOf, JsonElement? TrainedOn, DateTimeOffset FirstSeen);

/// <summary>One monthly file's scores.</summary>
public sealed record ReleaseScores(
    DateOnly Released, string Fingerprint, DateOnly AsOf, int Rows, int Additions, int Counted, int Scored,
    DateTimeOffset ScoredAt, IReadOnlyList<Score> Scores);

public sealed record ScorecardView(IReadOnlyList<ModelRecord> Models, IReadOnlyList<ReleaseScores> Releases);

/// <summary>The public scorecard, as the site shows it.</summary>
public interface IScorecard
{
    Task<ScorecardView> Read(CancellationToken cancel);
}

/// <summary>Scorecard tables. They outlive loads of new homes, which replace other tables.</summary>
public sealed class PostgresScorecard(NpgsqlDataSource db) : IScorecard
{
    public async Task Prepare(CancellationToken cancel)
    {
        await using var cmd = db.CreateCommand("""
            create table if not exists models (
                fingerprint text not null, as_of date not null, trained_on jsonb,
                first_seen timestamptz not null default now(), primary key (fingerprint, as_of));
            create table if not exists scored_releases (
                released date primary key, fingerprint text not null, as_of date not null,
                rows integer not null, additions integer not null, counted integer not null,
                scored integer not null, scored_at timestamptz not null default now());
            create table if not exists scorecard (
                released date not null references scored_releases on delete cascade,
                position integer not null, grp text not null, sales integer not null,
                typical_miss real not null, within_10 real not null, within_20 real not null,
                range_right real not null, range_width real not null, primary key (released, grp));
            -- Each sale scored, so later questions can be answered without the file.
            create table if not exists scored_sales (
                released date not null references scored_releases on delete cascade, sale text not null,
                home bigint not null, date date not null, price integer not null, county text,
                low real not null, mid real not null, high real not null, primary key (released, sale));
            do $$ begin
                if exists (select from pg_roles where rolname = 'reader') then
                    grant select on models, scored_releases, scorecard to reader;
                end if;
            end $$;
            """);
        await cmd.ExecuteNonQueryAsync(cancel);
    }

    /// <summary>Notes the model in use, if new, and when it was first seen.</summary>
    public async Task<ModelRecord> Record(string fingerprint, DateOnly asOf, JsonElement? trainedOn, CancellationToken cancel)
    {
        await using var cmd = db.CreateCommand("""
            insert into models (fingerprint, as_of, trained_on) values (@f, @a, @t::jsonb)
            on conflict do nothing;
            select first_seen from models where fingerprint = @f and as_of = @a;
            """);
        cmd.Parameters.AddWithValue("f", fingerprint);
        cmd.Parameters.AddWithValue("a", asOf);
        cmd.Parameters.AddWithValue("t", NpgsqlDbType.Text, (object?)trainedOn?.GetRawText() ?? DBNull.Value);
        var seen = (DateTime)(await cmd.ExecuteScalarAsync(cancel))!;
        return new(fingerprint, asOf, trainedOn, new DateTimeOffset(seen, TimeSpan.Zero));
    }

    public async Task<bool> Scored(DateOnly released, CancellationToken cancel)
    {
        await using var cmd = db.CreateCommand("select exists (select from scored_releases where released = @r)");
        cmd.Parameters.AddWithValue("r", released);
        return (bool)(await cmd.ExecuteScalarAsync(cancel))!;
    }

    /// <summary>A release's scores and sales, all or nothing.</summary>
    public async Task Save(ReleaseScores release, IReadOnlyList<Scored> sales, CancellationToken cancel)
    {
        await using var con = await db.OpenConnectionAsync(cancel);
        await using var tx = await con.BeginTransactionAsync(cancel);
        await using (var cmd = new NpgsqlCommand("""
            insert into scored_releases (released, fingerprint, as_of, rows, additions, counted, scored)
            values (@r, @f, @a, @rows, @add, @counted, @scored)
            """, con, tx))
        {
            cmd.Parameters.AddWithValue("r", release.Released);
            cmd.Parameters.AddWithValue("f", release.Fingerprint);
            cmd.Parameters.AddWithValue("a", release.AsOf);
            cmd.Parameters.AddWithValue("rows", release.Rows);
            cmd.Parameters.AddWithValue("add", release.Additions);
            cmd.Parameters.AddWithValue("counted", release.Counted);
            cmd.Parameters.AddWithValue("scored", release.Scored);
            await cmd.ExecuteNonQueryAsync(cancel);
        }
        await using (var w = await con.BeginBinaryImportAsync(
            "copy scorecard (released, position, grp, sales, typical_miss, within_10, within_20, range_right, range_width) from stdin (format binary)", cancel))
        {
            foreach (var (s, i) in release.Scores.Select((s, i) => (s, i)))
            {
                await w.StartRowAsync(cancel);
                await w.WriteAsync(release.Released, NpgsqlDbType.Date, cancel);
                await w.WriteAsync(i, NpgsqlDbType.Integer, cancel);
                await w.WriteAsync(s.Group, NpgsqlDbType.Text, cancel);
                await w.WriteAsync(s.Sales, NpgsqlDbType.Integer, cancel);
                foreach (var v in new[] { s.TypicalMiss, s.Within10, s.Within20, s.RangeRight, s.RangeWidth })
                    await w.WriteAsync((float)v, NpgsqlDbType.Real, cancel);
            }
            await w.CompleteAsync(cancel);
        }
        await using (var w = await con.BeginBinaryImportAsync(
            "copy scored_sales (released, sale, home, date, price, county, low, mid, high) from stdin (format binary)", cancel))
        {
            foreach (var s in sales)
            {
                await w.StartRowAsync(cancel);
                await w.WriteAsync(release.Released, NpgsqlDbType.Date, cancel);
                await w.WriteAsync(s.Sale.Id, NpgsqlDbType.Text, cancel);
                await w.WriteAsync(s.Home.Id, NpgsqlDbType.Bigint, cancel);
                await w.WriteAsync(s.Sale.Date, NpgsqlDbType.Date, cancel);
                await w.WriteAsync(s.Sale.Price, NpgsqlDbType.Integer, cancel);
                await w.WriteAsync(s.Sale.County, NpgsqlDbType.Text, cancel);
                await w.WriteAsync((float)s.Low, NpgsqlDbType.Real, cancel);
                await w.WriteAsync((float)s.Mid, NpgsqlDbType.Real, cancel);
                await w.WriteAsync((float)s.High, NpgsqlDbType.Real, cancel);
            }
            await w.CompleteAsync(cancel);
        }
        await tx.CommitAsync(cancel);
    }

    public async Task<ScorecardView> Read(CancellationToken cancel)
    {
        var models = new List<ModelRecord>();
        await using (var cmd = db.CreateCommand(
            "select fingerprint, as_of, trained_on::text, first_seen from models order by first_seen"))
        await using (var r = await cmd.ExecuteReaderAsync(cancel))
            while (await r.ReadAsync(cancel))
                models.Add(new(r.GetString(0), r.GetFieldValue<DateOnly>(1),
                    r.IsDBNull(2) ? null : JsonDocument.Parse(r.GetString(2)).RootElement.Clone(),
                    new DateTimeOffset(r.GetDateTime(3), TimeSpan.Zero)));

        var scores = new Dictionary<DateOnly, List<Score>>();
        await using (var cmd = db.CreateCommand("""
            select released, grp, sales, typical_miss, within_10, within_20, range_right, range_width
            from scorecard order by released, position
            """))
        await using (var r = await cmd.ExecuteReaderAsync(cancel))
            while (await r.ReadAsync(cancel))
            {
                var released = r.GetFieldValue<DateOnly>(0);
                if (!scores.TryGetValue(released, out var list)) scores[released] = list = [];
                list.Add(new(r.GetString(1), r.GetInt32(2), Round(r.GetFloat(3)), Round(r.GetFloat(4)),
                    Round(r.GetFloat(5)), Round(r.GetFloat(6)), Round(r.GetFloat(7))));
            }

        var releases = new List<ReleaseScores>();
        await using (var cmd = db.CreateCommand("""
            select released, fingerprint, as_of, rows, additions, counted, scored, scored_at
            from scored_releases order by released desc
            """))
        await using (var r = await cmd.ExecuteReaderAsync(cancel))
            while (await r.ReadAsync(cancel))
            {
                var released = r.GetFieldValue<DateOnly>(0);
                releases.Add(new(released, r.GetString(1), r.GetFieldValue<DateOnly>(2), r.GetInt32(3),
                    r.GetInt32(4), r.GetInt32(5), r.GetInt32(6), new DateTimeOffset(r.GetDateTime(7), TimeSpan.Zero),
                    scores.GetValueOrDefault(released) ?? []));
            }
        return new(models, releases);
    }

    private static double Round(float v) => Math.Round(v, 4);
}

/// <summary>
/// Run daily by Cloud Scheduler: notes the model in use, and when a new monthly file is out,
/// scores the estimates the site was showing against the sales the file adds.
/// </summary>
public static class ScorecardJob
{
    // Development results for the live model were an 8.1% typical miss and 80.5% of prices in range.
    // Estimates aren't updated between loads, so some drift is expected; beyond these, something's wrong.
    public const double AlertMiss = 0.12, AlertRangeLow = 0.70, AlertRangeHigh = 0.90;
    private const int MinRows = 10_000, MaxRows = 1_000_000;  // as the Python pipeline checks

    /// <summary>
    /// <c>score</c>, or <c>score --file F --released YYYY-MM-DD</c> to score a file already downloaded.
    /// Returns the exit code: 0 done (or nothing to do), 1 failed.
    /// </summary>
    public static async Task<int> Run(
        string[] args, NpgsqlDataSource db, Estimator model, string modelFolder, HttpClient http,
        TextWriter log, TextWriter alert, CancellationToken cancel)
    {
        var store = new PostgresScorecard(db);
        await store.Prepare(cancel);
        var about = await new PostgresHomeStore(db, new Streets(db)).About(cancel);
        var asOf = DateOnly.Parse(about["as_of"].GetString()!, System.Globalization.CultureInfo.InvariantCulture);
        var used = await store.Record(ModelFingerprint.Of(modelFolder), asOf, about.GetValueOrDefault("trained_on"), cancel);
        log.WriteLine($"Model {used.Fingerprint}, estimates as of {asOf:yyyy-MM-dd}, first seen {used.FirstSeen:u}.");

        var file = Option(args, "--file");
        var (released, lastModified) = file is null
            ? await Released(http, cancel)
            : (DateOnly.Parse(Option(args, "--released")!, System.Globalization.CultureInfo.InvariantCulture),
               (DateTimeOffset?)null);
        if (await store.Scored(released, cancel))
        {
            log.WriteLine($"The file released {released:yyyy-MM-dd} is already scored. Nothing to do.");
            return 0;
        }
        // The model must have been in use before the file came out: no scoring with hindsight.
        var publishedAt = lastModified ?? new DateTimeOffset(released.ToDateTime(TimeOnly.MinValue), TimeSpan.Zero);
        if (used.FirstSeen >= publishedAt)
        {
            log.WriteLine($"Model first seen {used.FirstSeen:u}, after the file released {released:yyyy-MM-dd}: " +
                          "waiting for the next file.");
            return 0;
        }

        List<PaidSale> rows;
        using (var text = file is null
            ? new StreamReader(await http.GetStreamAsync(PricePaid.MonthlyUrl, cancel))
            : new StreamReader(file))
            rows = [.. PricePaid.Read(text)];
        if (rows.Count is < MinRows or > MaxRows)
        {
            alert.WriteLine($"Scorecard: the file released {released:yyyy-MM-dd} has {rows.Count:N0} rows, " +
                            $"outside {MinRows:N0}-{MaxRows:N0}. Not scored.");
            return 1;
        }
        var counted = rows.Where(s => PricePaid.Counts(s, asOf)).ToList();
        var homes = await new PostgresHomeStore(db, new Streets(db)).GetByKeys([.. counted.Select(s => s.HomeKey!)], cancel);
        var known = counted.Where(s => homes.ContainsKey(s.HomeKey!)).ToList();
        var estimates = known.Count == 0 ? [] : model.PredictLog([.. known.Select(s => homes[s.HomeKey!].Facts)]);
        var scored = known.Select((s, i) => new Scored(s, homes[s.HomeKey!], estimates[i].Low, estimates[i].Mid, estimates[i].High)).ToList();
        var scores = Scoring.Summaries(scored);
        var release = new ReleaseScores(released, used.Fingerprint, asOf, rows.Count,
            rows.Count(s => s.Status == "A"), counted.Count, scored.Count, DateTimeOffset.UtcNow, scores);
        await store.Save(release, scored, cancel);

        log.WriteLine($"Scored the file released {released:yyyy-MM-dd}: {rows.Count:N0} rows, {release.Additions:N0} " +
                      $"new sales, {counted.Count:N0} counted, {scored.Count:N0} of homes the site knew.");
        if (scores.FirstOrDefault() is { } all)
        {
            log.WriteLine($"Typical miss {all.TypicalMiss:P1}, range right {all.RangeRight:P1}, width {all.RangeWidth:P0}.");
            if (all.TypicalMiss > AlertMiss || all.RangeRight < AlertRangeLow || all.RangeRight > AlertRangeHigh)
                alert.WriteLine($"Scorecard alert: typical miss {all.TypicalMiss:P1} (alert above {AlertMiss:P0}), " +
                                $"range right {all.RangeRight:P1} (alert outside {AlertRangeLow:P0}-{AlertRangeHigh:P0}).");
        }
        else alert.WriteLine($"Scorecard alert: no sales could be scored from the file released {released:yyyy-MM-dd}.");
        return 0;
    }

    /// <summary>When the monthly file was last replaced, without downloading it.</summary>
    private static async Task<(DateOnly, DateTimeOffset?)> Released(HttpClient http, CancellationToken cancel)
    {
        using var reply = await http.SendAsync(new HttpRequestMessage(HttpMethod.Head, PricePaid.MonthlyUrl), cancel);
        reply.EnsureSuccessStatusCode();
        var at = reply.Content.Headers.LastModified ?? throw new InvalidOperationException("no Last-Modified date");
        return (DateOnly.FromDateTime(at.UtcDateTime), at);
    }

    private static string? Option(string[] args, string name) =>
        Array.IndexOf(args, name) is var i and >= 0 && i + 1 < args.Length ? args[i + 1] : null;
}
