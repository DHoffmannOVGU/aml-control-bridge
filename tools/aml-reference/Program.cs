// The verdict of the official AutomationML engine on .aml files, as JSON lines.
//
//   dotnet run --project tools/aml-reference -- FILE.aml [...]
//
// For each file: the CAEX schema errors (CAEXDocument.Validate, the XSD the engine ships)
// and every result of ValidatorService.ValidateAll (IDs, ID and path references, aliases,
// external files, mapping objects, ...). Each result names its element by an index path
// (/CAEXFile/InstanceHierarchy[0]/InternalElement[2], counting element children with the
// same tag) so amlbridge can match it to its own findings.
using System.Text.Json;
using System.Xml.Linq;
using Aml.Engine.CAEX;
using Aml.Engine.Services;

var validator = ValidatorService.Register();
var cwd = Directory.GetCurrentDirectory().TrimEnd('/', '\\') + Path.DirectorySeparatorChar;
var options = new JsonSerializerOptions { WriteIndented = false };
foreach (var file in args)
{
    var result = new Dictionary<string, object?> { ["file"] = file };
    try
    {
        var doc = CAEXDocument.LoadFromFile(file);
        result["schemaVersion"] = doc.CAEXFile.SchemaVersion;
        doc.Validate(out string[] messages);
        result["schema"] = (messages ?? Array.Empty<string>()).Select(m => m.Trim()).ToArray();
        var items = new List<Dictionary<string, object?>>();
        foreach (var v in validator.ValidateAll(doc, false))
        {
            items.Add(new()
            {
                ["type"] = v.ValidationType.ToString(),
                ["info"] = v.ValidationInformation?.Replace(cwd, ""),   // no machine-specific paths
                ["attribute"] = v.ValidatedAttribute,
                ["tag"] = v.Element?.Name.LocalName,
                ["name"] = v.Element?.Attribute("Name")?.Value,
                ["path"] = v.Element is null ? null : IndexPath(v.Element),
            });
        }
        // the engine reports some problems twice (once per check that finds them)
        result["validator"] = items.DistinctBy(i => (i["type"], i["info"], i["attribute"], i["path"])).ToList();
    }
    catch (Exception e)
    {
        result["exception"] = e.GetType().Name + ": " + e.Message;
    }
    Console.WriteLine(JsonSerializer.Serialize(result, options));
}

static string IndexPath(XElement e)
{
    var parts = new List<string>();
    for (var x = e; x != null; x = x.Parent)
    {
        if (x.Parent is null) { parts.Add(x.Name.LocalName); break; }
        var i = x.Parent.Elements(x.Name).TakeWhile(s => s != x).Count();
        parts.Add($"{x.Name.LocalName}[{i}]");
    }
    parts.Reverse();
    return "/" + string.Join("/", parts);
}
