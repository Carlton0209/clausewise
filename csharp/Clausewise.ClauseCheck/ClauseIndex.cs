using System.Text.Json;

namespace Clausewise.ClauseCheck;

/// <summary>One FAR Part 52 clause or provision from data/processed/clauses.json.</summary>
public sealed record ClauseEntry(string Number, string Title, string? Date, bool Reserved);

/// <summary>
/// The clause index produced by the Python ingester (python -m clausewise ingest).
/// Both the Python and the C# checkers read this same file.
/// </summary>
public sealed class ClauseIndex
{
    public string? IssueDate { get; }
    public IReadOnlyDictionary<string, ClauseEntry> Clauses { get; }

    public ClauseIndex(string? issueDate, IReadOnlyDictionary<string, ClauseEntry> clauses)
    {
        IssueDate = issueDate;
        Clauses = clauses;
    }

    public static ClauseIndex Load(string path)
    {
        using var stream = File.OpenRead(path);
        using var doc = JsonDocument.Parse(stream);
        var root = doc.RootElement;
        string? issueDate = root.TryGetProperty("issue_date", out var d) && d.ValueKind == JsonValueKind.String
            ? d.GetString()
            : null;
        var clauses = new Dictionary<string, ClauseEntry>(StringComparer.Ordinal);
        foreach (var c in root.GetProperty("clauses").EnumerateArray())
        {
            var number = c.GetProperty("number").GetString() ?? "";
            var title = c.TryGetProperty("title", out var t) ? t.GetString() ?? "" : "";
            string? date = c.TryGetProperty("date", out var dt) && dt.ValueKind == JsonValueKind.String ? dt.GetString() : null;
            var reserved = c.TryGetProperty("reserved", out var r) && r.ValueKind == JsonValueKind.True;
            clauses[number] = new ClauseEntry(number, title, date, reserved);
        }
        return new ClauseIndex(issueDate, clauses);
    }

    /// <summary>Find data/processed/clauses.json by walking up from the working directory, then from the binary.</summary>
    public static string? Locate()
    {
        foreach (var start in new[] { Directory.GetCurrentDirectory(), AppContext.BaseDirectory })
        {
            var dir = new DirectoryInfo(start);
            while (dir is not null)
            {
                var candidate = Path.Combine(dir.FullName, "data", "processed", "clauses.json");
                if (File.Exists(candidate))
                {
                    return candidate;
                }
                dir = dir.Parent;
            }
        }
        return null;
    }
}
