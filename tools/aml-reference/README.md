# Reference checker: the official AutomationML engine

`amlbridge check` is compared with the AutomationML engine, the .NET library the
AutomationML Editor is built on (Aml.Engine and Aml.Engine.Services from NuGet, MIT,
AutomationML e.V.). Not part of amlbridge; used by the tests and CI. Needs the .NET 8 SDK
(on Ubuntu: `apt install dotnet-sdk-8.0`).

```bash
dotnet run --project tools/aml-reference -- FILE.aml [...] > ref.jsonl   # the engine's verdict, one JSON line per file
python tools/aml-reference/compare.py ref.jsonl --show                    # matched with amlbridge's standard check
./tools/aml-reference/record.sh                                           # re-record tests/data/standard/reference.jsonl
```

Each JSON line holds the schema errors (`CAEXDocument.Validate`) and every
`ValidatorService.ValidateAll` result with its element's index path. `compare.py` sorts both
sides into the same categories and lists what the engine found and amlbridge did not
("missed") and errors amlbridge reports that the engine does not ("extra"), apart from the
engine quirks and the extra rules listed in [docs/standard-coverage.md](../../docs/standard-coverage.md).

The audit of 2026-12-04 ran it on the 61 `.aml` files of
[automationml-python](https://github.com/AutomationML/automationml-python) at commit 6dffa0e
(its validation suite and the association's test data vendored there): 59 agree, 2 cannot be
read by either tool (a DTD, malformed XML).
