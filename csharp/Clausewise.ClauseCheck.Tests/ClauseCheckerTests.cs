using Clausewise.ClauseCheck;

namespace Clausewise.ClauseCheck.Tests;

public class ClauseCheckerTests
{
    private static ClauseIndex TinyIndex() => new("2026-11-19", new Dictionary<string, ClauseEntry>
    {
        ["52.204-21"] = new("52.204-21", "Basic Safeguarding of Covered Contractor Information Systems", "NOV 2021", false),
        ["52.212-4"] = new("52.212-4", "Contract Terms and Conditions—Commercial Products and Commercial Services", "NOV 2023", false),
        ["52.219-9"] = new("52.219-9", "Small Business Subcontracting Plan", "JAN 2025", false),
        ["52.204-1"] = new("52.204-1", "[Reserved]", null, true),
    });

    [Theory]
    [InlineData("NOV 2021", 2021, 11)]
    [InlineData("Sept 2016", 2016, 9)]
    [InlineData("jan 1998", 1998, 1)]
    public void ParseDate_ReadsMonthYear(string text, int year, int month)
    {
        Assert.Equal((year, month), ClauseChecker.ParseDate(text));
    }

    [Fact]
    public void ParseDate_RejectsGarbage()
    {
        Assert.Null(ClauseChecker.ParseDate("2021"));
        Assert.Null(ClauseChecker.ParseDate("FOO 2021"));
    }

    [Fact]
    public void Statuses_CoverEveryCase()
    {
        var text = string.Join("\n",
            "52.204-21 Basic Safeguarding of Covered Contractor Information Systems (JUN 2016)",
            "52.212-4 Contract Terms and Conditions (NOV 2023)",
            "52.219-9 Small Business Subcontracting Plan",
            "52.204-99 Made Up Clause (DEC 2025)",
            "52.204-21 Basic Safeguarding (DEC 2030)",
            "52.204-1 Reserved thing (JAN 2020)");
        var f = ClauseChecker.CheckText(text, TinyIndex());
        Assert.Equal(new[] { "OUTDATED", "CURRENT", "NO_DATE", "UNKNOWN", "UNKNOWN", "UNKNOWN" }, f.Select(x => x.Status));
        Assert.Equal("cited JUN 2016 is older than current NOV 2021", f[0].Reason);
        Assert.Equal("Basic Safeguarding of Covered Contractor Information Systems", f[0].CitedTitle);
        Assert.Equal("clause number not found in eCFR Part 52 index", f[3].Reason);
        Assert.Equal("cited DEC 2030 is later than eCFR date NOV 2021", f[4].Reason);
        Assert.Equal("clause is [Reserved] in the eCFR", f[5].Reason);
    }

    [Fact]
    public void IgnoresNonPart52SectionReferences()
    {
        var f = ClauseChecker.CheckText("See FAR 15.404-1 and 4.1903; also 152.204-21 and 52.204-2101.", TinyIndex());
        Assert.Empty(f);
    }

    [Fact]
    public void SeveralReferencesOnOneLine_EachGetsItsOwnDate()
    {
        var f = ClauseChecker.CheckText("52.204-21 (NOV 2021); 52.212-4 (OCT 2018)", TinyIndex());
        Assert.Equal(2, f.Count);
        Assert.Equal("CURRENT", f[0].Status);
        Assert.Equal("OUTDATED", f[1].Status);
        Assert.Equal("OCT 2018", f[1].CitedDate);
    }

    [Fact]
    public void AlternateDateIsNotMistakenForTheBaseDate()
    {
        var f = ClauseChecker.CheckText("52.219-9 Small Business Subcontracting Plan Alternate II (NOV 2016)", TinyIndex());
        Assert.Single(f);
        Assert.Equal("NO_DATE", f[0].Status);
        Assert.Equal("Small Business Subcontracting Plan", f[0].CitedTitle);
    }

    [Fact]
    public void ReportsOneBasedLineNumbersAndHandlesCrLf()
    {
        var f = ClauseChecker.CheckText("header\r\n\r\n52.212-4 Terms (NOV 2023)\r\n", TinyIndex());
        Assert.Equal(3, f.Single().Line);
    }

    [Fact]
    public void Summary_CountsEveryStatus()
    {
        var report = ClauseChecker.CheckDocument("52.204-21 (JUN 2016)\n52.212-4 (NOV 2023)", TinyIndex(), "x.txt");
        Assert.Equal(1, report.Summary["OUTDATED"]);
        Assert.Equal(1, report.Summary["CURRENT"]);
        Assert.Equal(0, report.Summary["NO_DATE"]);
        Assert.Equal(2, report.Summary["total"]);
    }

    [Fact]
    public void SampleSolicitation_FlagsThePlantedIssues()
    {
        var root = RepoRoot();
        var index = ClauseIndex.Load(Path.Combine(root, "data", "processed", "clauses.json"));
        var text = File.ReadAllText(Path.Combine(root, "samples", "sample_solicitation.txt"));
        var report = ClauseChecker.CheckDocument(text, index, "sample_solicitation.txt");

        Assert.Equal(3, report.Summary["OUTDATED"]);
        Assert.Equal(1, report.Summary["NO_DATE"]);
        Assert.Equal(1, report.Summary["UNKNOWN"]);
        var outdated = report.Findings.Where(x => x.Status == "OUTDATED").Select(x => x.Clause).ToArray();
        Assert.Equal(new[] { "52.204-7", "52.204-21", "52.232-33" }, outdated);
        Assert.Equal("52.222-50", report.Findings.Single(x => x.Status == "NO_DATE").Clause);
        Assert.Equal("52.204-99", report.Findings.Single(x => x.Status == "UNKNOWN").Clause);
    }

    private static string RepoRoot()
    {
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "data", "processed", "clauses.json")))
        {
            dir = dir.Parent;
        }
        return dir?.FullName ?? throw new InvalidOperationException("repository root with data/processed/clauses.json not found");
    }
}
