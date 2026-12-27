#!/usr/bin/env python3
"""Turn the CPIC API dump into one compact JSON bundle for offline use.

Input : raw/*.json  (fetched from api.cpicpgx.org)
Output: bundle.json (embedded into the single-page tool)

Nothing here is invented. Every field is copied from CPIC; the only derived
value is the activity score, which build_bundle verifies against all 3,570
CPIC-published diplotypes in verify.py.
"""
import json
import os
import re
import sys

RAW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw")


def fetched_on():
    """The date the CPIC snapshot in raw/ was taken.

    Read from raw/FETCHED, not from the clock: the build has to be
    reproducible, so that rebuilding on any later day gives a byte-identical
    index.html and CI can prove the committed file matches its inputs.
    """
    path = os.path.join(RAW, "FETCHED")
    if not os.path.exists(path):
        sys.exit("raw/FETCHED is missing: write the snapshot date (YYYY-MM-DD) into it")
    with open(path, encoding="utf-8") as fh:
        stamp = fh.read().strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp):
        sys.exit(f"raw/FETCHED should hold a YYYY-MM-DD date, found {stamp!r}")
    return stamp


def load(name):
    with open(os.path.join(RAW, name), encoding="utf-8") as fh:
        return json.load(fh)


# Allele names look like "c.1905+1G>A (*2A)" or
# "c.1129-5923C>G, c.1236G>A (HapB3)". Split the HGVS part from the
# traditional star/haplotype name so both are searchable.
PAREN = re.compile(r"^(?P<hgvs>.+?)\s*\((?P<alias>[^()]+)\)\s*$")


def split_name(name):
    m = PAREN.match(name)
    if not m:
        return name, None
    return m.group("hgvs").strip(), m.group("alias").strip()


def main():
    alleles = load("allele.json")
    seqlocs = load("sequence_location.json") if os.path.exists(
        os.path.join(RAW, "sequence_location.json")) else load("seqloc.json")
    recs = load("recommendation.json")
    gene_results = load("gene_result.json")
    guideline = load("guideline.json")[0]
    pubs = load("publication.json")
    drugs = load("drug.json")
    defs = {d["name"]: d for d in load("alleledef.json")}

    # CPIC's own allele -> sequence-location join. String matching on the HGVS
    # name is not safe: the allele table calls DPYD*7 "c.295_298delTCAT" while
    # the location table calls the same variant "c.299_302del" (the HGVS 3'
    # alignment rule shifts a repeat deletion), so only this join is reliable.
    by_locid = {s["id"]: s for s in seqlocs}
    links = {}
    for row in load("allele_location_value.json"):
        links.setdefault(row["alleledefinitionid"], []).append(row)

    out_alleles = []
    unmatched = []
    for a in alleles:
        hgvs, alias = split_name(a["name"])
        d = defs.get(a["name"], {})
        variants = []
        if a["name"] != "Reference":
            # Reference carries one row per position (the reference base at
            # each), which describes no variant.
            for row in links.get(d.get("id"), []):
                s = by_locid.get(row["locationid"])
                if s is None:
                    unmatched.append(f"{a['name']} -> locationid {row['locationid']}")
                    continue
                variants.append({
                    "hgvs": s["name"],
                    "rsid": s.get("dbsnpid"),
                    "protein": s.get("proteinlocation"),
                    "genomic": s.get("chromosomelocation"),
                })
            if not variants:
                unmatched.append(f"{a['name']} -> no location rows")
        out_alleles.append({
            "name": a["name"],
            "hgvs": hgvs,
            "alias": alias,
            "activity": a["activityvalue"],
            "function": a["clinicalfunctionalstatus"],
            "strength": a["strength"],
            "comments": a.get("functioncomments") or None,
            "findings": a.get("findings") or None,
            "pharmvar": d.get("pharmvarid"),
            "variants": variants,
        })

    # score -> phenotype / consultation text
    phenotypes = {}
    for g in gene_results:
        phenotypes[str(g["activityscore"])] = {
            "phenotype": g["result"],
            "priority": g.get("ehrpriority"),
            "consultation": g.get("consultationtext"),
        }

    drug_name = {d["drugid"]: d["name"] for d in drugs}
    recommendations = {}
    for r in recs:
        key = (r.get("lookupkey") or {}).get("DPYD")
        if key is None:
            continue
        recommendations.setdefault(key, {})[drug_name.get(r["drugid"], r["drugid"])] = {
            "recommendation": r.get("drugrecommendation"),
            "implications": (r.get("implications") or {}).get("DPYD")
            if isinstance(r.get("implications"), dict) else r.get("implications"),
            "classification": r.get("classification"),
            "dosing": r.get("dosinginformation"),
            "other": r.get("otherprescribingguidance"),
            "comments": r.get("comments"),
            "alternate": r.get("alternatedrugavailable"),
        }

    bundle = {
        "meta": {
            "source": "CPIC (Clinical Pharmacogenetics Implementation Consortium)",
            "guideline": guideline["name"],
            "guideline_url": guideline["url"],
            "guideline_version": guideline["version"],
            "allele_table_version": max(
                (a.get("version") or 0) for a in alleles),
            "fetched": fetched_on(),
            "api": "https://api.cpicpgx.org/v1",
            "publications": [{
                "title": p["title"], "journal": p["journal"], "year": p["year"],
                "pmid": p["pmid"], "doi": p["doi"], "url": p.get("url"),
            } for p in sorted(pubs, key=lambda x: -(x["year"] or 0))],
        },
        "alleles": sorted(out_alleles, key=lambda a: (
            {"No function": 0, "Decreased function": 1,
             "Normal function": 2}.get(a["function"], 3), a["name"])),
        "phenotypes": phenotypes,
        "recommendations": recommendations,
    }

    path = os.path.join(os.path.dirname(RAW), "bundle.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(bundle, fh, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    print(f"alleles          : {len(out_alleles)}")
    print(f"  with variants  : {sum(1 for a in out_alleles if a['variants'])}")
    print(f"  with rsID      : {sum(1 for a in out_alleles if any(v['rsid'] for v in a['variants']))}")
    print(f"  with alias     : {sum(1 for a in out_alleles if a['alias'])}")
    print(f"phenotype buckets: {len(phenotypes)}  {sorted(phenotypes)}")
    print(f"recommendations  : {len(recommendations)} scores x "
          f"{len(next(iter(recommendations.values())))} drugs")
    print(f"unmatched hgvs   : {sorted(set(unmatched)) or 'none'}")
    print(f"bundle           : {os.path.getsize(path):,} bytes -> {path}")
    return 0 if not unmatched else 1


if __name__ == "__main__":
    sys.exit(main())
