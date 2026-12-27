#!/usr/bin/env python3
"""Check the bundle against everything CPIC publishes.

Nothing here is sampled. A single mismatch means the tool would show a
clinician something CPIC does not say.

  ACTIVITY_SCORE genes  the bundle ships allele activity values and derives
                        the score, so every CPIC diplotype is re-derived and
                        compared: score, phenotype, lookup key, function calls.
  PHENOTYPE genes       the bundle ships an inverted diplotype map, so every
                        CPIC diplotype is looked up through it and compared.

Then: every lookup key a user can reach must resolve to a recommendation, and
every recommendation's text must be CPIC's character for character.
"""
import json
import os
import sys
from collections import Counter
from itertools import product

HERE = os.path.dirname(os.path.abspath(__file__))


def load(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as fh:
        return json.load(fh)


def main():
    b = load("bundle.json")
    cpic_dips = load("raw", "diplotype.json")
    raw_recs = load("raw", "recommendation.json")
    drugs = {d["drugid"]: d["name"] for d in load("raw", "drug.json")}

    fails = []
    checked = Counter()

    # ---- per-gene diplotype resolution ---------------------------------
    for sym, g in sorted(b["genes"].items()):
        alleles = {a["name"]: a for a in g["alleles"]}
        rows = [d for d in cpic_dips if d["genesymbol"] == sym]

        if g["lookup"] == "PHENOTYPE":
            # Invert the shipped map once; a diplotype listed under two
            # phenotypes would make the lookup ambiguous.
            lookup = {}
            for phen, dips in g["diplotypes"].items():
                for dip in dips:
                    if dip in lookup:
                        fails.append(f"{sym} {dip}: listed under two phenotypes")
                    lookup[dip] = phen
            for d in rows:
                got = lookup.get(d["diplotype"])
                if got is None:
                    fails.append(f"{sym} {d['diplotype']}: missing from bundle")
                elif got != d["generesult"]:
                    fails.append(f"{sym} {d['diplotype']}: {got!r} != CPIC "
                                 f"{d['generesult']!r}")
                else:
                    checked[sym] += 1

            # The UI lets a user pick two alleles in either order, so every
            # unordered pair must resolve through one ordering or the other.
            # CPIC lists each diplotype once, in its own canonical order.
            names = sorted(alleles)
            unresolved = 0
            for i, x in enumerate(names):
                for y in names[i:]:
                    if x + "/" + y not in lookup and y + "/" + x not in lookup:
                        unresolved += 1
                        if unresolved <= 3:
                            fails.append(f"{sym}: no diplotype for the pair {x} + {y}")
            if unresolved > 3:
                fails.append(f"{sym}: {unresolved} allele pairs have no diplotype")
            checked[f"{sym} allele pairs"] = len(names) * (len(names) + 1) // 2 - unresolved

        elif g["lookup"] == "ACTIVITY_SCORE":
            for d in rows:
                parts = d["diplotype"].split("/")
                if len(parts) != 2:
                    fails.append(f"{sym} {d['diplotype']}: not a two-allele diplotype")
                    continue
                a1, a2 = (alleles.get(p) for p in parts)
                if a1 is None or a2 is None:
                    fails.append(f"{sym} {d['diplotype']}: allele missing from bundle")
                    continue
                score = f"{float(a1['activity']) + float(a2['activity']):.1f}"
                if score != d["totalactivityscore"]:
                    fails.append(f"{sym} {d['diplotype']}: score {score} != CPIC "
                                 f"{d['totalactivityscore']}")
                    continue
                res = g["results"].get(score)
                if res is None:
                    fails.append(f"{sym} {d['diplotype']}: no result for score {score}")
                    continue
                if res["phenotype"] != d["generesult"]:
                    fails.append(f"{sym} {d['diplotype']}: phenotype "
                                 f"{res['phenotype']!r} != CPIC {d['generesult']!r}")
                    continue
                if d["lookupkey"] != {sym: score}:
                    fails.append(f"{sym} {d['diplotype']}: lookupkey {d['lookupkey']} "
                                 f"!= score {score}")
                    continue
                # CPIC orders activityvalue1/2 by value, not by the order of
                # the diplotype string, so compare as a multiset.
                if sorted([str(a1["activity"]), str(a2["activity"])]) != \
                   sorted([str(d["activityvalue1"]), str(d["activityvalue2"])]):
                    fails.append(f"{sym} {d['diplotype']}: activity values disagree")
                    continue
                if sorted([a1["function"], a2["function"]]) != \
                   sorted([d["function1"], d["function2"]]):
                    fails.append(f"{sym} {d['diplotype']}: function calls disagree")
                    continue
                checked[sym] += 1
        else:
            fails.append(f"{sym}: unhandled lookup method {g['lookup']!r}")

    # ---- every reachable lookup key resolves ---------------------------
    # "No Result" is what CPIC keys on when a gene was not tested, so a user
    # who has only one of a guideline's genes assayed must still get an answer.
    NO_RESULT = "No Result"
    for gid, gl in sorted(b["guidelines"].items()):
        have = {json.dumps(e["key"], sort_keys=True) for e in b["recommendations"][gid]}
        per_gene = []
        for sym in gl["genes"]:
            g = b["genes"][sym]
            vals = sorted(g["results"])
            uses_no_result = any(
                e["key"].get(sym) == NO_RESULT for e in b["recommendations"][gid])
            per_gene.append(vals + ([NO_RESULT] if uses_no_result else []))
        missing = []
        for combo in product(*per_gene):
            key = dict(zip(gl["genes"], combo))
            if json.dumps(key, sort_keys=True) not in have:
                missing.append(key)
        # Every gene untested is the one combination with nothing to say.
        allowed = [dict.fromkeys(gl["genes"], NO_RESULT)] if len(gl["genes"]) > 1 else []
        for m in missing:
            if m not in allowed:
                fails.append(f"guideline {gid}: no recommendation for {m}")
        checked[f"guideline {gid} keys"] = len(have)

    # ---- recommendation text is CPIC's, unaltered ----------------------
    for r in raw_recs:
        key = r.get("lookupkey") or {}
        gid, drug = str(r["guidelineid"]), drugs.get(r["drugid"])
        entry = next((e for e in b["recommendations"].get(gid, [])
                      if e["key"] == key), None)
        if entry is None:
            fails.append(f"missing lookup key {key} in guideline {gid}")
            continue
        mine = entry["drugs"].get(drug)
        if mine is None:
            fails.append(f"missing {drug} at {key}")
            continue
        if mine["recommendation"] != r.get("drugrecommendation"):
            fails.append(f"recommendation text altered: {drug} @ {key}")
        if mine["classification"] != r.get("classification"):
            fails.append(f"classification altered: {drug} @ {key}")
        checked["recommendation texts"] += 1

    # ---- report ---------------------------------------------------------
    print("resolved against CPIC:")
    for k, v in sorted(checked.items()):
        print(f"   {k:24} {v:>6}")
    print(f"\nfailures: {len(fails)}")
    for f in fails[:15]:
        print("   " + f)
    if len(fails) > 15:
        print(f"   ... and {len(fails) - 15} more")

    print("\nevidence grades for allele function assignments:")
    for sym, g in sorted(b["genes"].items()):
        ev = Counter(a["strength"] or "not graded" for a in g["alleles"])
        inner = "  ".join(f"{k} {v}" for k, v in sorted(ev.items(), key=lambda x: -x[1]))
        print(f"   {sym:8} {inner}")

    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
