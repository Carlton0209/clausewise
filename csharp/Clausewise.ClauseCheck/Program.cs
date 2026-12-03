using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using Clausewise.ClauseCheck;

// Usage: dotnet run -- <contract.txt> [--json] [--clauses path/to/clauses.json]
Console.OutputEncoding = Encoding.UTF8;

string? file = null;
string? clausesPath = null;
var json = false;
for (var i = 0; i < args.Length; i++)
{
    switch (args[i])
    {
        case "--json":
            json = true;
            break;
        case "--clauses" when i + 1 < args.Length:
            clausesPath = args[++i];
            break;
        case "-h" or "--help":
            PrintUsage();
            return 0;
        default:
            if (file is null && !args[i].StartsWith("--"))
            {
                file = args[i];
                break;
            }
            Console.Error.WriteLine($"unexpected argument: {args[i]}");
            PrintUsage();
            return 2;
    }
}

if (file is null)
{
    PrintUsage();
    return 2;
}
if (!File.Exists(file))
{
    Console.Error.WriteLine($"file not found: {file}");
    return 3;
}

clausesPath ??= ClauseIndex.Locate();
if (clausesPath is null || !File.Exists(clausesPath))
{
    Console.Error.WriteLine("clauses.json not found; pass --clauses or run `python -m clausewise ingest` first");
    return 3;
}

var index = ClauseIndex.Load(clausesPath);
var report = ClauseChecker.CheckDocument(File.ReadAllText(file, Encoding.UTF8), index, Path.GetFileName(file));

if (json)
{
    var options = new JsonSerializerOptions
    {
        WriteIndented = true,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping, // keep em dashes readable; output is not embedded in HTML
    };
    Console.WriteLine(JsonSerializer.Serialize(report, options));
}
else
{
    Console.WriteLine(ClauseChecker.FormatTable(report));
}
return 0;

static void PrintUsage() =>
    Console.Error.WriteLine("usage: Clausewise.ClauseCheck <contract.txt> [--json] [--clauses clauses.json]");
