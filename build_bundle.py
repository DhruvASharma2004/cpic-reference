#!/usr/bin/env python3
"""Turn the CPIC API dump into one compact JSON bundle for offline use.

Input : raw/*.json  (fetched by fetch_cpic.py from api.cpicpgx.org)
Output: bundle.json (embedded into the single-page tool)

Nothing is invented. Every value is copied from CPIC. The one derived value is
the activity score for ACTIVITY_SCORE genes, and verify_data.py asserts that
derivation against every diplotype CPIC publishes.

Two lookup methods are handled, because CPIC uses both:

  ACTIVITY_SCORE (DPYD)   each allele carries an activity value; the score is
                          their sum, and the score is the lookup key.
  PHENOTYPE (TPMT,        alleles carry no activity value at all, so the
  NUDT15)                 diplotype-to-phenotype mapping is itself the data
                          and has to be shipped; the phenotype is the key.

A recommendation is keyed on one gene (DPYD) or several at once (TPMT with
NUDT15), so lookup keys are objects throughout rather than bare values.
"""
import json
import os
import re
import sys
from collections import defaultdict

RAW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw")

# Allele names carry the traditional star or haplotype name in brackets:
# "c.1905+1G>A (*2A)", "c.1129-5923C>G, c.1236G>A (HapB3)". Split it out so
# both the HGVS name and the familiar one are searchable.
PAREN = re.compile(r"^(?P<hgvs>.+?)\s*\((?P<alias>[^()]+)\)\s*$")


def load(name):
    with open(os.path.join(RAW, name), encoding="utf-8") as fh:
        return json.load(fh)


def fetched_on():
    """The date the snapshot in raw/ was taken, not today's date.

    The build has to be reproducible so CI can prove the committed index.html
    is what the committed inputs produce; reading the clock would break that
    the day after any commit.
    """
    path = os.path.join(RAW, "FETCHED")
    if not os.path.exists(path):
        sys.exit("raw/FETCHED is missing: run fetch_cpic.py")
    stamp = open(path, encoding="utf-8").read().strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp):
        sys.exit(f"raw/FETCHED should hold a YYYY-MM-DD date, found {stamp!r}")
    return stamp


def split_name(name):
    m = PAREN.match(name)
    return (name, None) if not m else (m.group("hgvs").strip(), m.group("alias").strip())


def build_alleles(alleles, defs, by_locid, links, warn):
    """Allele records for one gene, with the variants CPIC says define them."""
    out = []
    for a in alleles:
        hgvs, alias = split_name(a["name"])
        d = defs.get((a["genesymbol"], a["name"]), {})
        variants = []
        # The reference allele carries one row per position giving the
        # reference base, which describes no variant.
        if not d.get("matchesreferencesequence"):
            for row in links.get(d.get("id"), []):
                s = by_locid.get(row["locationid"])
                if s is None:
                    warn.append(f"{a['genesymbol']} {a['name']}: location "
                                f"{row['locationid']} not in sequence_location")
                    continue
                variants.append({"hgvs": s["name"], "rsid": s.get("dbsnpid"),
                                 "protein": s.get("proteinlocation"),
                                 "genomic": s.get("chromosomelocation")})
        out.append({
            "name": a["name"], "hgvs": hgvs, "alias": alias,
            "activity": a["activityvalue"],
            "function": a["clinicalfunctionalstatus"],
            "strength": a["strength"],
            "pharmvar": d.get("pharmvarid"),
            "reference": bool(d.get("matchesreferencesequence")),
            "variants": variants,
        })
    order = {"No function": 0, "Decreased function": 1, "Uncertain function": 2,
             "Unknown function": 3, "Normal function": 4}
    return sorted(out, key=lambda a: (order.get(a["function"], 5), a["name"]))


def main():
    guidelines = load("guideline.json")
    recs = load("recommendation.json")
    alleles = load("allele.json")
    defs_raw = load("alleledef.json")
    seqlocs = load("seqloc.json")
    gene_results = load("gene_result.json")
    genes_meta = {g["symbol"]: g for g in load("gene.json")}
    drugs = {d["drugid"]: d["name"] for d in load("drug.json")}
    pairs = load("pair.json")
    pubs = load("publication.json")
    diplotypes = load("diplotype.json")

    defs = {(d["genesymbol"], d["name"]): d for d in defs_raw}
    by_locid = {s["id"]: s for s in seqlocs}
    links = defaultdict(list)
    for row in load("allele_location_value.json"):
        links[row["alleledefinitionid"]].append(row)

    warn = []
    by_gene = defaultdict(list)
    for a in alleles:
        by_gene[a["genesymbol"]].append(a)

    # Which phenotype or score CPIC assigns each diplotype, per gene.
    dip_by_gene = defaultdict(dict)
    for d in diplotypes:
        dip_by_gene[d["genesymbol"]][d["diplotype"]] = d

    genes = {}
    for sym, rows in sorted(by_gene.items()):
        method = genes_meta.get(sym, {}).get("lookupmethod")
        g = {
            "lookup": method,
            "alleles": build_alleles(rows, defs, by_locid, links, warn),
            "results": {},
        }
        for r in gene_results:
            if r["genesymbol"] != sym:
                continue
            key = (str(r["activityscore"]) if method == "ACTIVITY_SCORE"
                   else r["result"])
            g["results"][key] = {"phenotype": r["result"],
                                 "priority": r.get("ehrpriority"),
                                 "consultation": r.get("consultationtext")}
        if method == "PHENOTYPE":
            # No activity values exist for these genes, so the diplotype table
            # is the lookup and has to ship. Invert it: one entry per
            # phenotype holding its diplotypes, which is far smaller than one
            # entry per diplotype.
            inv = defaultdict(list)
            for dip, row in dip_by_gene[sym].items():
                inv[row["generesult"]].append(dip)
            g["diplotypes"] = {k: sorted(v) for k, v in sorted(inv.items())}
        elif method != "ACTIVITY_SCORE":
            warn.append(f"{sym}: unhandled lookup method {method!r}")
        genes[sym] = g

    # Which genes each guideline is keyed on, taken from its own
    # recommendations rather than assumed.
    gl_genes = defaultdict(set)
    for r in recs:
        gl_genes[r["guidelineid"]].update((r.get("lookupkey") or {}).keys())

    pubs_by_gl = defaultdict(list)
    for p in pubs:
        pubs_by_gl[p["guidelineid"]].append(
            {"title": p["title"], "journal": p["journal"], "year": p["year"],
             "pmid": p["pmid"], "doi": p["doi"]})

    # Drugs CPIC pairs with the guideline but writes no recommendation table
    # for; the page says so rather than leaving a silent gap.
    rec_drugs = defaultdict(set)
    for r in recs:
        rec_drugs[r["guidelineid"]].add(drugs.get(r["drugid"], r["drugid"]))
    paired = defaultdict(set)
    for p in pairs:
        if not p.get("removed"):
            paired[p["guidelineid"]].add(drugs.get(p["drugid"], p["drugid"]))

    out_gl = {}
    for gl in guidelines:
        gid = gl["id"]
        # Present genes in the order CPIC's own guideline title names them
        # ("TPMT, NUDT15 and Thiopurines"), not alphabetically, which would
        # put the secondary gene first.
        title = gl["name"]
        ordered = sorted(gl_genes[gid],
                         key=lambda s: (title.find(s) if s in title else len(title), s))
        out_gl[str(gid)] = {
            "name": gl["name"], "url": gl["url"], "version": gl["version"],
            "genes": ordered,
            "drugs": sorted(rec_drugs[gid]),
            "no_table": sorted(paired[gid] - rec_drugs[gid]),
            "publications": sorted(pubs_by_gl[gid], key=lambda p: -(p["year"] or 0)),
        }

    out_recs = defaultdict(dict)
    for r in recs:
        key = r.get("lookupkey") or {}
        if not key:
            warn.append(f"recommendation {r['id']}: no lookup key")
            continue
        sig = json.dumps(key, sort_keys=True)
        entry = out_recs[str(r["guidelineid"])].setdefault(sig, {"key": key, "drugs": {}})
        imp = r.get("implications")
        entry["drugs"][drugs.get(r["drugid"], r["drugid"])] = {
            "recommendation": r.get("drugrecommendation"),
            "implications": imp if isinstance(imp, dict) else {"_": imp} if imp else None,
            "classification": r.get("classification"),
            "comments": r.get("comments"),
        }
    out_recs = {gid: sorted(v.values(), key=lambda e: json.dumps(e["key"], sort_keys=True))
                for gid, v in out_recs.items()}

    bundle = {
        "meta": {
            "source": "CPIC (Clinical Pharmacogenetics Implementation Consortium)",
            "api": "https://api.cpicpgx.org/v1",
            "fetched": fetched_on(),
        },
        "guidelines": out_gl,
        "genes": genes,
        "recommendations": out_recs,
    }

    path = os.path.join(os.path.dirname(RAW), "bundle.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(bundle, fh, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    print(f"guidelines : {len(out_gl)}")
    for gid, g in sorted(out_gl.items()):
        print(f"  {gid}  {g['name'][:44]:46} genes={','.join(g['genes'])} "
              f"drugs={len(g['drugs'])} keys={len(out_recs.get(gid, []))}")
    print(f"genes      : {len(genes)}")
    for sym, g in sorted(genes.items()):
        extra = (f" diplotypes={sum(len(v) for v in g['diplotypes'].values())}"
                 if "diplotypes" in g else "")
        print(f"  {sym:8} {g['lookup']:15} alleles={len(g['alleles']):3} "
              f"results={len(g['results'])}{extra}")
    print(f"warnings   : {warn or 'none'}")
    print(f"bundle     : {os.path.getsize(path):,} bytes")
    return 1 if warn else 0


if __name__ == "__main__":
    sys.exit(main())
