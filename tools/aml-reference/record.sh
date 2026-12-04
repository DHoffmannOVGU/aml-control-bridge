#!/bin/sh
# Records the AutomationML engine's verdict on the reference files of tests/test_standard.py.
# Run from the repository root after changing those files; needs the .NET 8 SDK.
set -e
FILES="tests/data/standard/features-caex3.aml tests/data/standard/features-caex215.aml
tests/data/standard/violations-caex3.aml tests/data/standard/violations-caex215.aml
tests/data/standard/ext-lib-caex3.aml tests/data/standard/ext-lib-caex215.aml
tests/data/caex3-edge-cases.aml examples/sorting-station/station.aml examples/calc/09-stale-value.aml
packs/control/src/amlbridge_control/baseline/APCBridgeExt_0.1.0.aml"
dotnet run --project tools/aml-reference -c Release -- $FILES > tests/data/standard/reference.jsonl
echo "wrote tests/data/standard/reference.jsonl"
