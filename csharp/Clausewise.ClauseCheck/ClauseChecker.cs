using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace Clausewise.ClauseCheck;

public sealed record Finding(
    [property: JsonPropertyName("line")] int Line,
    [property: JsonPropertyName("clause")] string Clause,
    [property: JsonPropertyName("cited_title")] string CitedTitle,
    [property: JsonPropertyName("cited_date")] string? CitedDate,
    [property: JsonPropertyName("current_date")] string? CurrentDate,
    [property: JsonPropertyName("current_title")] string? CurrentTitle,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("reason")] string Reason);

public sealed record Report(
    [property: JsonPropertyName("source")] string Source,
    [property: JsonPropertyName("clause_index_issue_date")] string? ClauseIndexIssueDate,
    [property: JsonPropertyName("findings")] IReadOnlyList<Finding> Findings,
    [property: JsonPropertyName("summary")] IReadOnlyDictionary<string, int> Summary);

/// <summary>
/// Clause-date checker. Mirrors clausewise/clausecheck.py rule for rule: same regular
/// expressions, same line handling and the same reason strings, so the two
/// implementations produce identical findings (see tests/test_parity.py).
/// </summary>
public static class ClauseChecker
{
    public const string Outdated = "OUTDATED";
    public const string Current = "CURRENT";
    public const string Unknown = "UNKNOWN";
    public const string NoDate = "NO_DATE";
    public static readonly string[] Statuses = [Outdated, Current, Unknown, NoDate];

    private const RegexOptions Opts = RegexOptions.CultureInvariant;

    // Keep these patterns in sync with clausecheck.py
    private static readonly Regex ClauseRef = new(@"(?<![0-9.])(52\.2[0-9]{2}-[0-9]{1,3})(?![0-9])", Opts);
    private static readonly Regex DateRx = new(
        @"\(\s*(JAN|FEB|MAR|APR|MAY|JUNE?|JULY?|AUG|SEPT?|OCT|NOV|DEC)\.?\s*,?\s*([0-9]{4})\s*\)",
        Opts | RegexOptions.IgnoreCase);
    private static readonly Regex Alternate = new(@"\bAlternate\s+[IVX]+\b", Opts);
    private static readonly Regex Ws = new(@"\s+", Opts);
    private static readonly Regex DateText = new(@"^([A-Za-z]{3,4})\s+([0-9]{4})$", Opts);
    private static readonly char[] TrimChars = [' ', '\t', ',', ';', ':', '-', '–', '—'];
    private static readonly string[] Months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
    private const int MaxTitle = 160;

    /// <summary>"NOV 2021" -> (2021, 11); null when not a month-year date.</summary>
    public static (int Year, int Month)? ParseDate(string text)
    {
        var m = DateText.Match(text.Trim());
        if (!m.Success)
        {
            return null;
        }
        var mon = m.Groups[1].Value.ToUpperInvariant()[..3];
        var i = Array.IndexOf(Months, mon);
        if (i < 0)
        {
            return null;
        }
        return (int.Parse(m.Groups[2].Value), i + 1);
    }

    private static string CleanTitle(string s)
    {
        s = Ws.Replace(s, " ").Trim(TrimChars);
        return s.Length > MaxTitle ? s[..MaxTitle] : s;
    }

    public static IReadOnlyList<Finding> CheckText(string text, ClauseIndex index)
    {
        var findings = new List<Finding>();
        var lines = text.TrimStart('﻿').Split('\n');
        for (var li = 0; li < lines.Length; li++)
        {
            var line = lines[li].TrimEnd('\r');
            var matches = ClauseRef.Matches(line);
            for (var i = 0; i < matches.Count; i++)
            {
                var m = matches[i];
                var number = m.Groups[1].Value;
                var windowStart = m.Index + m.Length;
                var windowEnd = i + 1 < matches.Count ? matches[i + 1].Index : line.Length;
                var window = line[windowStart..windowEnd];
                var alt = Alternate.Match(window);
                var dm = DateRx.Match(window);
                if (alt.Success && (!dm.Success || alt.Index < dm.Index))
                {
                    window = window[..alt.Index];
                    dm = DateRx.Match(window);
                }
                string? citedDate = dm.Success ? $"{dm.Groups[1].Value.ToUpperInvariant()[..3]} {dm.Groups[2].Value}" : null;
                var citedTitle = CleanTitle(dm.Success ? window[..dm.Index] : window);

                index.Clauses.TryGetValue(number, out var entry);
                var current = entry?.Date;
                string status, reason;
                if (entry is null)
                {
                    (status, reason) = (Unknown, "clause number not found in eCFR Part 52 index");
                }
                else if (entry.Reserved || string.IsNullOrEmpty(current))
                {
                    (status, reason) = (Unknown, "clause is [Reserved] in the eCFR");
                }
                else if (citedDate is null)
                {
                    (status, reason) = (NoDate, $"no date cited; current is {current}");
                }
                else
                {
                    var c = ParseDate(citedDate)!.Value;
                    var k = ParseDate(current)!.Value;
                    var cmp = c.CompareTo(k);
                    if (cmp == 0)
                    {
                        (status, reason) = (Current, "matches current eCFR date");
                    }
                    else if (cmp < 0)
                    {
                        (status, reason) = (Outdated, $"cited {citedDate} is older than current {current}");
                    }
                    else
                    {
                        (status, reason) = (Unknown, $"cited {citedDate} is later than eCFR date {current}");
                    }
                }
                findings.Add(new Finding(li + 1, number, citedTitle, citedDate, current, entry?.Title, status, reason));
            }
        }
        return findings;
    }

    public static IReadOnlyDictionary<string, int> Summarize(IReadOnlyList<Finding> findings)
    {
        var summary = new Dictionary<string, int>();
        foreach (var s in Statuses)
        {
            summary[s] = 0;
        }
        foreach (var f in findings)
        {
            summary[f.Status]++;
        }
        summary["total"] = findings.Count;
        return summary;
    }

    public static Report CheckDocument(string text, ClauseIndex index, string source)
    {
        var findings = CheckText(text, index);
        return new Report(source, index.IssueDate, findings, Summarize(findings));
    }

    public static string FormatTable(Report report)
    {
        var sb = new System.Text.StringBuilder();
        sb.AppendLine($"Clause-date check against eCFR issue {report.ClauseIndexIssueDate}  ({report.Source})");
        sb.AppendLine();
        sb.AppendLine($"{"LINE",4}  {"CLAUSE",-11} {"CITED",-9} {"CURRENT",-9} {"STATUS",-9} REASON");
        foreach (var f in report.Findings)
        {
            sb.AppendLine($"{f.Line,4}  {f.Clause,-11} {f.CitedDate ?? "-",-9} {f.CurrentDate ?? "-",-9} {f.Status,-9} {f.Reason}");
        }
        var s = report.Summary;
        sb.AppendLine();
        sb.Append($"{s["total"]} references: {s[Outdated]} OUTDATED, {s[Current]} CURRENT, {s[NoDate]} NO_DATE, {s[Unknown]} UNKNOWN");
        return sb.ToString();
    }
}
