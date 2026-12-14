using Npgsql;

namespace HousePrices.Api;

/// <summary>A street in one postcode district, and how many homes it has.</summary>
public sealed record Street(string Name, string Outward, int Homes);

/// <summary>A street that may be the one searched for, and how closely it matched.</summary>
public sealed record StreetMatch(Street Street, double Score);

/// <summary>
/// Every street in memory, matched loosely by shared letter triples, as PostgreSQL's pg_trgm
/// does it. "dene terace durham" still finds DENE TERRACE in Durham. Doing this here rather
/// than in the database keeps a small database fast: it only looks up the homes on a few streets.
/// </summary>
public sealed class StreetIndex
{
    /// <summary>The share of the searched triples a street must have, as pg_trgm's 0.6.</summary>
    public const double Needed = 0.6;

    private const int Letters = 37;  // a space, 0-9 and a-z
    private readonly Street[] _streets;
    private readonly int[] _sizes;   // triples in each street's words
    private readonly int[][] _with;  // for each triple, the streets that have it, in order

    /// <summary>Each street with the words it is matched on: its name, town and district.</summary>
    public StreetIndex(IReadOnlyList<(Street Street, string Words)> streets)
    {
        _streets = [.. streets.Select(s => s.Street)];
        _sizes = new int[_streets.Length];
        var each = new int[_streets.Length][];
        var counts = new int[Letters * Letters * Letters];
        for (var i = 0; i < _streets.Length; i++)
        {
            each[i] = Triples(streets[i].Words);
            _sizes[i] = each[i].Length;
            foreach (var t in each[i]) counts[t]++;
        }
        _with = counts.Select(n => n == 0 ? [] : new int[n]).ToArray();
        Array.Clear(counts);
        for (var i = 0; i < _streets.Length; i++)
            foreach (var t in each[i]) _with[t][counts[t]++] = i;
    }

    public int Count => _streets.Length;

    /// <summary>
    /// The closest streets, best first: close within the street and town (the share of the
    /// searched triples it has) and close as a whole (shared over all the triples of both), so
    /// "CHURCH ROAD" beats "NEW CHURCH ROAD". Ties go to streets with more homes.
    /// </summary>
    public IReadOnlyList<StreetMatch> Find(string text, int most)
    {
        var wanted = Triples(text);
        if (wanted.Length == 0) return [];
        var need = (int)Math.Ceiling(Needed * wanted.Length - 1e-9);
        var shared = new ushort[_streets.Length];
        var seen = new List<int>();
        foreach (var t in wanted)
            foreach (var i in _with[t])
                if (shared[i]++ == 0) seen.Add(i);
        return seen
            .Where(i => shared[i] >= need)
            .Select(i => new StreetMatch(_streets[i],
                (double)shared[i] / wanted.Length + (double)shared[i] / (wanted.Length + _sizes[i] - shared[i])))
            .OrderByDescending(m => m.Score).ThenByDescending(m => m.Street.Homes)
            .ThenBy(m => m.Street.Outward, StringComparer.Ordinal).ThenBy(m => m.Street.Name, StringComparer.Ordinal)
            .Take(most)
            .ToList();
    }

    /// <summary>
    /// The distinct letter triples of each word, padded as pg_trgm pads them: "  w" and "w " at
    /// its ends, so the start of a word counts for most. Anything but letters and digits splits words.
    /// </summary>
    public static int[] Triples(string text)
    {
        var found = new HashSet<int>();
        var word = new List<int>();
        void Add()
        {
            if (word.Count == 0) return;
            int[] padded = [0, 0, .. word, 0];
            for (var k = 0; k + 2 < padded.Length; k++)
                found.Add((padded[k] * Letters + padded[k + 1]) * Letters + padded[k + 2]);
            word.Clear();
        }
        foreach (var c in text)
        {
            var code = c is >= '0' and <= '9' ? c - '0' + 1
                : char.ToLowerInvariant(c) is >= 'a' and <= 'z' and var l ? l - 'a' + 11 : 0;
            if (code == 0) Add(); else word.Add(code);
        }
        Add();
        return [.. found];
    }
}

/// <summary>The streets table, read once and kept: it only changes with a new load.</summary>
public sealed class Streets(NpgsqlDataSource db)
{
    private readonly Lock _lock = new();
    private Task<StreetIndex>? _loading;

    /// <summary>The index, read on first use; read again if that failed.</summary>
    public Task<StreetIndex> Index()
    {
        lock (_lock)
        {
            if (_loading is null || _loading.IsFaulted || _loading.IsCanceled) _loading = Load();
            return _loading;
        }
    }

    private async Task<StreetIndex> Load()
    {
        var streets = new List<(Street, string)>();
        var names = new Dictionary<string, string>();  // one copy of each name
        await using var cmd = db.CreateCommand("select street, outward, homes, words from streets");
        await using var r = await cmd.ExecuteReaderAsync();
        while (await r.ReadAsync())
        {
            string Shared(int i)
            {
                var s = r.GetString(i);
                return names.TryGetValue(s, out var kept) ? kept : names[s] = s;
            }
            streets.Add((new(Shared(0), Shared(1), (int)r.GetInt64(2)), r.GetString(3)));
        }
        return new StreetIndex(streets);
    }
}
