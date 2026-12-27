#!/usr/bin/env bash
# Refresh the CPIC snapshot in raw/.
#
# CPIC revises its guidelines, so re-run this, then build_bundle.py,
# assemble.py and both test suites. If CPIC has changed anything, the
# verification will say so rather than the change passing silently.
set -euo pipefail

cd "$(dirname "$0")"
API="https://api.cpicpgx.org/v1"
GUIDELINE=100419   # DPYD and Fluoropyrimidines
mkdir -p raw

get() { curl -sSf --max-time 90 "$1" -o "raw/$2"; echo "  raw/$2  $(wc -c <"raw/$2") bytes"; }

echo "Fetching CPIC guideline $GUIDELINE ..."
get "$API/guideline?id=eq.$GUIDELINE"              guideline.json
get "$API/recommendation?guidelineid=eq.$GUIDELINE" recommendation.json
get "$API/drug?guidelineid=eq.$GUIDELINE"           drug.json
get "$API/publication?guidelineid=eq.$GUIDELINE"    publication.json
get "$API/allele?genesymbol=eq.DPYD"                allele.json
get "$API/allele_definition?genesymbol=eq.DPYD"     alleledef.json
get "$API/sequence_location?genesymbol=eq.DPYD"     seqloc.json
get "$API/gene_result?genesymbol=eq.DPYD"           gene_result.json
get "$API/diplotype?genesymbol=eq.DPYD"             diplotype_full.json

# CPIC's allele -> variant join, for the allele definitions just fetched.
IDS=$(python3 -c "import json;print(','.join(str(x['id']) for x in json.load(open('raw/alleledef.json'))))")
curl -sSf --max-time 120 --get "$API/allele_location_value" \
  --data-urlencode "alleledefinitionid=in.($IDS)" -o raw/allele_location_value.json
echo "  raw/allele_location_value.json  $(wc -c <raw/allele_location_value.json) bytes"

# The diplotype table is the verification fixture, not shipped data. Keep only
# the fields verify_data.py checks; the prose fields are ~75% of its size.
python3 - <<'PY'
import json
keep = ["diplotype", "totalactivityscore", "generesult", "lookupkey",
        "activityvalue1", "activityvalue2", "function1", "function2"]
rows = json.load(open("raw/diplotype_full.json"))
json.dump([{k: r[k] for k in keep} for r in rows],
          open("raw/diplotype.json", "w"), separators=(",", ":"))
print(f"  raw/diplotype.json  {len(rows)} rows (trimmed)")
PY
rm -f raw/diplotype_full.json

date -u +%Y-%m-%d > raw/FETCHED
echo "Snapshot dated $(cat raw/FETCHED)"
echo
echo "Next: python3 build_bundle.py && python3 assemble.py && python3 verify_data.py && python3 tests/run_tests.py"
