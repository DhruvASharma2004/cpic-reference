#!/usr/bin/env python3
"""Check the bundle against every diplotype CPIC publishes.

CPIC precomputes 3,570 DPYD diplotypes with their total activity score,
phenotype and lookup key. The bundle ships only the 84 alleles and derives the
score, so this asserts the derivation reproduces all 3,570 CPIC rows exactly.
A single mismatch means the tool would show a clinician something CPIC does not
say, so nothing here is sampled.
"""
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    with open(os.path.join(HERE, "bundle.json"), encoding="utf-8") as fh:
        b = json.load(fh)
    with open(os.path.join(HERE, "raw", "diplotype.json"), encoding="utf-8") as fh:
        cpic = json.load(fh)
    with open(os.path.join(HERE, "raw", "recommendation.json"), encoding="utf-8") as fh:
        raw_recs = json.load(fh)

    alleles = {a["name"]: a for a in b["alleles"]}
    fails, checked = [], 0

    for d in cpic:
        name1, name2 = d["diplotype"].split("/")
        a1, a2 = alleles.get(name1), alleles.get(name2)
        if a1 is None or a2 is None:
            fails.append(f"{d['diplotype']}: allele missing from bundle")
            continue

        score = f"{float(a1['activity']) + float(a2['activity']):.1f}"
        if score != d["totalactivityscore"]:
            fails.append(f"{d['diplotype']}: score {score} != CPIC {d['totalactivityscore']}")
            continue

        ph = b["phenotypes"].get(score)
        if ph is None:
            fails.append(f"{d['diplotype']}: no phenotype for score {score}")
            continue
        if ph["phenotype"] != d["generesult"]:
            fails.append(f"{d['diplotype']}: phenotype {ph['phenotype']!r} != "
                         f"CPIC {d['generesult']!r}")
            continue

        if d["lookupkey"] != {"DPYD": score}:
            fails.append(f"{d['diplotype']}: lookupkey {d['lookupkey']} != score {score}")
            continue

        # The score must reach a recommendation for both drugs.
        recs = b["recommendations"].get(score, {})
        if len(recs) != 2:
            fails.append(f"{d['diplotype']}: {len(recs)} recommendations for score {score}")
            continue

        # Activity values must agree with CPIC as a multiset: CPIC orders
        # activityvalue1/2 by value, not by the order of the diplotype string.
        if sorted([str(a1["activity"]), str(a2["activity"])]) != \
           sorted([str(d["activityvalue1"]), str(d["activityvalue2"])]):
            fails.append(f"{d['diplotype']}: activity values disagree with CPIC")
            continue

        # Function calls likewise.
        if sorted([a1["function"], a2["function"]]) != sorted([d["function1"], d["function2"]]):
            fails.append(f"{d['diplotype']}: function calls disagree with CPIC")
            continue

        checked += 1

    # Recommendation text must be CPIC's, character for character.
    drugs = {"RxNorm:4492": "fluorouracil", "RxNorm:194000": "capecitabine"}
    for r in raw_recs:
        key = (r.get("lookupkey") or {}).get("DPYD")
        drug = drugs.get(r["drugid"])
        if key is None or drug is None:
            continue
        mine = b["recommendations"].get(key, {}).get(drug)
        if mine is None:
            fails.append(f"recommendation missing: {drug} @ {key}")
            continue
        if mine["recommendation"] != r["drugrecommendation"]:
            fails.append(f"recommendation text altered: {drug} @ {key}")
        if mine["classification"] != r["classification"]:
            fails.append(f"classification altered: {drug} @ {key}")

    print(f"CPIC diplotypes published : {len(cpic)}")
    print(f"reproduced exactly        : {checked}")
    print(f"failures                  : {len(fails)}")
    for f in fails[:15]:
        print("   " + f)
    if len(fails) > 15:
        print(f"   ... and {len(fails) - 15} more")

    ev = Counter(a["strength"] or "not graded" for a in b["alleles"])
    print("\nevidence grades across the 84 alleles:")
    for k, v in sorted(ev.items(), key=lambda x: -x[1]):
        print(f"   {k:12} {v}")

    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
