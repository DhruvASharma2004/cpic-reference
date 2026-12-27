#!/usr/bin/env python3
"""Fetch the CPIC tables this tool needs, for every guideline in GUIDELINES.

CPIC revises its guidelines, so re-run this, then build_bundle.py, assemble.py
and both test suites. If CPIC has changed anything, verification says so rather
than the change passing silently.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
API = "https://api.cpicpgx.org/v1"

# Guideline id -> the genes it is keyed on. Adding one here is the only change
# needed to cover another drug-gene pair, provided its lookup method is one the
# builder handles (ACTIVITY_SCORE or PHENOTYPE).
GUIDELINES = {
    100419: ["DPYD"],                 # fluoropyrimidines
    100428: ["TPMT", "NUDT15"],       # thiopurines
}


def get(path, out):
    """curl, because this sandbox's HTTPS goes through a proxy urllib ignores."""
    dest = os.path.join(RAW, out)
    subprocess.run(["curl", "-sSf", "--max-time", "120", f"{API}/{path}", "-o", dest],
                   check=True)
    with open(dest, encoding="utf-8") as fh:
        data = json.load(fh)
    print(f"  {out:34} {len(data):5} rows  {os.path.getsize(dest):>9,} bytes")
    return data


def main():
    os.makedirs(RAW, exist_ok=True)
    genes = sorted({g for gs in GUIDELINES.values() for g in gs})
    gids = ",".join(str(i) for i in GUIDELINES)
    glist = ",".join(genes)
    print(f"Guidelines {gids}; genes {glist}")

    get(f"guideline?id=in.({gids})", "guideline.json")
    get(f"recommendation?guidelineid=in.({gids})", "recommendation.json")
    get(f"drug?guidelineid=in.({gids})", "drug.json")
    get(f"publication?guidelineid=in.({gids})", "publication.json")
    get(f"pair?guidelineid=in.({gids})&select=genesymbol,drugid,guidelineid,cpiclevel,"
        f"usedforrecommendation,removed", "pair.json")
    get(f"gene?symbol=in.({glist})&select=symbol,lookupmethod,chr,genesequenceid,"
        f"proteinsequenceid,mrnasequenceid,hgncid,ensemblid", "gene.json")
    get(f"allele?genesymbol=in.({glist})", "allele.json")
    defs = get(f"allele_definition?genesymbol=in.({glist})", "alleledef.json")
    get(f"sequence_location?genesymbol=in.({glist})", "seqloc.json")
    get(f"gene_result?genesymbol=in.({glist})", "gene_result.json")

    # CPIC's own allele -> variant join. Matching HGVS names by string is not
    # safe: for DPYD*7 the allele table says c.295_298delTCAT and the location
    # table says c.299_302del, because the HGVS 3' rule shifts a repeat deletion.
    ids = ",".join(str(d["id"]) for d in defs)
    subprocess.run(
        ["curl", "-sSf", "--max-time", "180", "--get", f"{API}/allele_location_value",
         "--data-urlencode", f"alleledefinitionid=in.({ids})",
         "-o", os.path.join(RAW, "allele_location_value.json")], check=True)
    with open(os.path.join(RAW, "allele_location_value.json"), encoding="utf-8") as fh:
        print(f"  {'allele_location_value.json':34} {len(json.load(fh)):5} rows")

    # The diplotype table is both shipped data (for PHENOTYPE genes, which have
    # no activity values, so the mapping itself is the lookup) and the
    # verification fixture. Keep only the fields used; the prose fields are
    # most of its bulk.
    keep = ["genesymbol", "diplotype", "totalactivityscore", "generesult", "lookupkey",
            "activityvalue1", "activityvalue2", "function1", "function2"]
    subprocess.run(
        ["curl", "-sSf", "--max-time", "180",
         f"{API}/diplotype?genesymbol=in.({glist})",
         "-o", os.path.join(RAW, "diplotype_full.json")], check=True)
    with open(os.path.join(RAW, "diplotype_full.json"), encoding="utf-8") as fh:
        rows = json.load(fh)
    trimmed = [{k: r.get(k) for k in keep} for r in rows]
    path = os.path.join(RAW, "diplotype.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(trimmed, fh, separators=(",", ":"))
    os.remove(os.path.join(RAW, "diplotype_full.json"))
    print(f"  {'diplotype.json':34} {len(trimmed):5} rows  {os.path.getsize(path):>9,} bytes"
          f"  (trimmed)")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with open(os.path.join(RAW, "FETCHED"), "w", encoding="utf-8") as fh:
        fh.write(stamp + "\n")
    print(f"\nSnapshot dated {stamp}")
    print("Next: python3 build_bundle.py && python3 assemble.py "
          "&& python3 verify_data.py && python3 tests/run_tests.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
