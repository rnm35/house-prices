using Microsoft.ML.OnnxRuntime;
using Microsoft.ML.OnnxRuntime.Tensors;

namespace HousePrices.Model;

/// <summary>Runs the exported model. Mirrors Python's <c>OnnxModel</c>: same inputs, same answers.</summary>
public sealed class Estimator : IDisposable
{
    private readonly Bundle _bundle;
    private readonly InferenceSession _session;
    private readonly HashSet<string> _relative, _squashed;
    private readonly Dictionary<string, Dictionary<string, int>> _codes;
    private readonly int[] _missingColumns;

    public Estimator(string folder)
    {
        _bundle = Bundle.Load(folder);
        _session = new InferenceSession(Path.Combine(folder, Bundle.Network));
        _relative = [.. _bundle.RelativeToGuess];
        _squashed = [.. _bundle.Squashed];
        _codes = _bundle.Preparation.Areas.ToDictionary(
            a => a.Key, a => a.Value.Select((name, i) => (name, i)).ToDictionary(p => p.name, p => p.i + 1));
        _missingColumns = [.. _bundle.Preparation.SometimesMissing
            .Select((missing, i) => (missing, i)).Where(p => p.missing).Select(p => p.i)];
    }

    public Bundle Bundle => _bundle;

    /// <summary>Low, middle and high log prices, before and after the range is set.</summary>
    public (double Low, double Mid, double High)[] PredictLog(IReadOnlyList<Home> homes)
    {
        var prep = _bundle.Preparation;
        int n = homes.Count, f = prep.Features.Length, width = f + _missingColumns.Length;
        var numbers = new DenseTensor<float>([n, width]);
        var areas = _codes.ToDictionary(a => a.Key, _ => new DenseTensor<int>([n]));
        var guesses = new double[n];

        for (var row = 0; row < n; row++)
        {
            var home = homes[row];
            guesses[row] = SimpleGuess(home);
            var x = Raw(home, guesses[row]);
            for (var j = 0; j < _missingColumns.Length; j++)
                numbers[row, f + j] = double.IsNaN(x[_missingColumns[j]]) ? 1f : 0f;
            for (var j = 0; j < f; j++)
            {
                var z = Math.Clamp((x[j] - prep.Middle[j]) / prep.Spread[j], -_bundle.Clip, _bundle.Clip);
                numbers[row, j] = double.IsNaN(z) ? 0f : (float)z;
            }
            foreach (var (area, codes) in _codes)
                areas[area][row] = home.Areas.GetValueOrDefault(area) is { } name
                    && codes.TryGetValue(name, out var code) ? code : 0;
        }

        var inputs = new List<NamedOnnxValue> { NamedOnnxValue.CreateFromTensor("numbers", numbers) };
        inputs.AddRange(areas.Select(a => NamedOnnxValue.CreateFromTensor(a.Key, a.Value)));
        using var results = _session.Run(inputs);
        var output = results[0].AsTensor<float>();

        var answers = new (double, double, double)[n];
        for (var row = 0; row < n; row++)
        {
            double Value(int k) => output[row, k] * prep.Scale + guesses[row];
            double low = Value(0), mid = Value(1), high = Value(2);
            var s = _bundle.Ranges.For(homes[row].Type, homes[row].SoldBefore);
            answers[row] = (Math.Min(low - s, mid), mid, Math.Max(high + s, mid));
        }
        return answers;
    }

    public Estimate[] Predict(IReadOnlyList<Home> homes) =>
        [.. PredictLog(homes).Select(p => Estimate.FromLog(p.Low, p.Mid, p.High))];

    /// <summary>The home's last price brought up to date or, failing that, the local average.</summary>
    private double SimpleGuess(Home home) =>
        _bundle.SimpleGuess.Select(home.Get).FirstOrDefault(v => !double.IsNaN(v), double.NaN);

    /// <summary>One home's inputs before standardising: Python's <c>matrix</c> and <c>numbers</c>.</summary>
    private double[] Raw(Home home, double guess)
    {
        var features = _bundle.Preparation.Features;
        var x = new double[features.Length];
        for (var j = 0; j < features.Length; j++)
        {
            var name = features[j];
            var v = name switch
            {
                "type_code" => Array.IndexOf(_bundle.HomeTypes, home.Type) is var i and >= 0
                    ? i : throw new ArgumentException($"unknown home type {home.Type}"),
                "freehold" => home.Tenure is null ? double.NaN : home.Tenure == "F" ? 1 : 0,
                "is_flat" => string.IsNullOrEmpty(home.Saon) ? 0 : 1,
                _ => home.Get(name),
            };
            if (_relative.Contains(name)) v -= guess;
            if (_squashed.Contains(name)) v = Math.Log(1 + Math.Max(v, 0));  // Max keeps NaN
            x[j] = v;
        }
        return x;
    }

    public void Dispose() => _session.Dispose();
}
