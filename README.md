# CPIC prescribing reference

A single-page pharmacogenomics tool that reports what the CPIC guideline says
for a patient's genotype, shows how that result was derived, and links to the
source. It runs entirely offline.

Covers two guidelines:

| Guideline | Genes | Drugs |
|---|---|---|
| DPYD and Fluoropyrimidines | DPYD | fluorouracil, capecitabine |
| TPMT, NUDT15 and Thiopurines | TPMT, NUDT15 | azathioprine, mercaptopurine, thioguanine |

It is deliberately **not** a dosing calculator. Two constraints shaped it, and
both are design decisions rather than disclaimers.

## Why it is shaped this way

**Regulatory.** FDA's Clinical Decision Support Software guidance (reissued
January 2026, docket FDA-2017-D-6569) sets four criteria for software to sit
outside device regulation. Two of them bite here:

- Software that produces a single specific output or directive generally fails
  the criterion on supporting rather than replacing clinical judgement; lists of
  options are treated more favourably.
- The clinician must be able to **independently review the basis** for the
  recommendation rather than rely primarily on it.

So the tool reports published guideline text with its evidence grade and shows
every step that produced it — each allele, its CPIC function call, the activity
arithmetic or diplotype mapping, the lookup key, and every key the guideline
publishes. It never computes a milligram dose for a patient. FDA also treats
software for time-critical decisions as failing the independent-review
criterion; both of these are pre-treatment decisions, which is part of why they
work as a first scope and an acute-care indication would not.

**Patient data.** Putting PHI into a tool needs a business associate agreement,
a security review, usually IRB approval, and procurement. The way around that is
not to handle PHI at all: the page makes **zero network requests**. All CPIC
data is bundled into the file. A Content-Security-Policy of `default-src 'none'`
with `connect-src 'none'` enforces it at the browser level, and the test suite
fails if any request is attempted.

## Why these two guidelines

Both are pre-treatment decisions where a genotype changes the starting dose and
the downside of missing it is severe toxicity. They also exercise the two lookup
methods CPIC uses, so the architecture is not shaped around a single case:

| | DPYD | TPMT, NUDT15 |
|---|---|---|
| CPIC lookup method | `ACTIVITY_SCORE` | `PHENOTYPE` |
| Alleles carry activity values | yes | **no** |
| How the phenotype is reached | sum the two activity values, then map the score | CPIC's diplotype-to-phenotype table, which therefore has to ship |
| Recommendation keyed on | one gene | **both genes at once** (35 combinations) |

Because TPMT and NUDT15 have no activity values at all, the mapping *is* the
data. Forcing them into DPYD's model would have meant inventing values CPIC does
not publish.

CPIC keys on a `No Result` value when a gene was not tested, so the tool offers
a "not tested" checkbox per gene — a real situation when only one of a pair has
been assayed — and says plainly in the result that the recommendation assumes
nothing about that gene.

Adding another drug–gene pair means adding its id to `GUIDELINES` in
`fetch_cpic.py`, provided its lookup method is one of those two.

## Data

Everything comes from the CPIC API (`api.cpicpgx.org`). Nothing is inferred,
edited or summarised.

| Table | Rows | Use |
|---|---|---|
| `allele` | 156 | function call, activity value, evidence grade |
| `sequence_location` | 148 | rsID, protein change, genomic coordinate |
| `allele_location_value` | 305 | the allele-to-variant join |
| `recommendation` | 115 | 40 lookup keys across 5 drugs |
| `gene_result` | 15 | phenotypes, EHR priority, consultation text |
| `diplotype` | 5,071 | shipped for PHENOTYPE genes; verification fixture for all |

Two details that string matching would have got wrong, and which CPIC's own
join table settles:

- The allele table calls DPYD\*3 `c.1898delC`; the location table calls the same
  variant `c.1898del`.
- The allele table calls DPYD\*7 `c.295_298delTCAT`; the location table calls it
  `c.299_302del` — **different coordinates**, because the HGVS 3' rule shifts a
  repeat deletion. Only `allele_location_value` establishes that these are the
  same variant.

## What the evidence actually looks like

CPIC grades how well each allele's *function assignment* is supported. That
grade is not the same thing as the strength of the recommendation, and it is
usually weaker:

| Gene | Definitive | Strong | Moderate | Limited | Inadequate | No evidence | Not graded |
|---|---|---|---|---|---|---|---|
| DPYD | — | 6 | 15 | 62 | — | — | 1 |
| TPMT | 5 | 3 | 8 | 24 | 7 | 2 | — |
| NUDT15 | 3 | 2 | 3 | 7 | 8 | — | — |

Six of 84 DPYD alleles rest on strong evidence. The tool says so: when any
chosen allele is graded below Strong, a caveat appears **above** the
recommendation naming the allele and its grade. Most PGx tools state the
recommendation without showing what it rests on.

## Verifying it

```
python3 fetch_cpic.py        # refresh the CPIC snapshot in raw/ (optional)
python3 build_bundle.py      # raw/*.json  -> bundle.json
python3 assemble.py          # + template.html -> index.html, recomputes CSP hashes
python3 verify_data.py       # every diplotype and recommendation CPIC publishes
python3 tests/run_tests.py   # 81 browser checks
```

`verify_data.py` is exhaustive, not sampled:

```
DPYD                       3570      TPMT allele pairs          1225
NUDT15                      276      guideline 100419 keys         5
NUDT15 allele pairs         276      guideline 100428 keys        35
TPMT                       1225      recommendation texts        115
failures: 0
```

For DPYD it re-derives the activity score for every CPIC diplotype and compares
the score, phenotype, lookup key, function calls and activity values. For TPMT
and NUDT15 it resolves every diplotype through the shipped map, and checks that
every *unordered* allele pair resolves through one ordering or the other, since
a user can pick two alleles in either order. It also asserts every lookup key a
user can reach has a recommendation, and that all 115 recommendation texts are
CPIC's character for character.

`tests/run_tests.py` drives the real UI in Chromium: search by rsID, HGVS,
protein change and star name; genotypes end to end across both lookup methods;
the "not tested" path; the evidence caveat appearing only when it should;
axe-core WCAG 2 AA for both guidelines at desktop and phone widths; and no
horizontal scroll at 320, 360 and 390px with every panel expanded. Any request
leaving the page fails the run.

CI additionally rebuilds `index.html` from the committed data and fails if it
differs from the committed file, so a hand-edit to the built page cannot ship.
The build is reproducible for that reason: it reads the snapshot date from
`raw/FETCHED` rather than the clock.

Both suites were regression-tested by deliberately breaking what they check —
altering an allele's activity value, altering CPIC's recommendation text,
breaking the score-to-phenotype map, injecting a `fetch()`, and reverting a
dropdown race fix — then restoring to a byte-identical build.

## Known limits

- Two guidelines, three genes, five drugs. Not a general PGx tool.
- It takes a genotype, not a raw VCF or a lab PDF.
- It handles CPIC's `ACTIVITY_SCORE` and `PHENOTYPE` lookups. `ALLELE_STATUS`
  (HLA-A, HLA-B, IFNL3) is not implemented. CYP2D6 is deliberately excluded:
  its activity score involves gene duplications and hybrid alleles, which this
  model does not represent and would get subtly wrong.
- The CPIC data is a snapshot, dated in the page footer. Re-run `fetch_cpic.py`
  and rebuild to refresh it.
- It has not been evaluated in clinical use. Anything beyond a reference tool —
  EHR integration, a pilot under IRB, published evaluation — is future work.

## Attribution

CPIC guideline content is reproduced with attribution and linked to the source
on every result. CPIC publishes this API for clinical implementation; the page
cites each guideline, its version, the retrieval date and the underlying papers.
