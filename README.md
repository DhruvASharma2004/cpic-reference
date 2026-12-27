# DPYD & fluoropyrimidines — a CPIC prescribing reference

A single-page tool that reports what the CPIC guideline says for a DPYD
genotype, shows how that result was derived, and links to the source.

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

So this tool reports the published guideline text with its evidence grade and
shows every step that produced it — the two alleles, their CPIC function calls,
their activity values, the arithmetic, and the score-to-phenotype table. It
never computes a milligram dose for a patient. FDA also treats software for
time-critical decisions as failing the independent-review criterion; pre-treatment
fluoropyrimidine dosing is not time-critical, which is part of why this indication
works and an acute-care one would not.

**Patient data.** Putting PHI into a tool needs a business associate agreement, a
security review, usually IRB approval, and procurement. The way around that is not
to handle PHI at all: the page makes **zero network requests**. All CPIC data is
bundled into the file. A Content-Security-Policy of `default-src 'none'` with
`connect-src 'none'` enforces it at the browser level, and the test suite fails if
any request is attempted.

## Scope

DPYD and the fluoropyrimidines — 5-fluorouracil and capecitabine. Patients
carrying DPYD variants can suffer severe or fatal toxicity at standard doses.
One gene, one drug class, one clear pre-treatment decision.

The guideline also covers tegafur, for which CPIC publishes no activity-score
recommendation table; the page says so rather than leaving a silent gap.

## Data

Everything comes from the CPIC API (`api.cpicpgx.org`), guideline 100419,
"DPYD and Fluoropyrimidines". Nothing is inferred, edited or summarised.

| Table | Rows | Use |
|---|---|---|
| `allele` | 84 | function call, activity value, evidence grade |
| `sequence_location` | 83 | rsID, protein change, genomic coordinate |
| `allele_location_value` | 167 | the allele-to-variant join |
| `recommendation` | 10 | 5 activity scores x 2 drugs |
| `gene_result` | 5 | score to phenotype, consultation text |
| `diplotype` | 3,570 | verification fixture only, not shipped |

Two details that string matching would have got wrong, and which the join table
settles:

- The allele table calls DPYD\*3 `c.1898delC`; the location table calls the same
  variant `c.1898del`.
- The allele table calls DPYD\*7 `c.295_298delTCAT`; the location table calls it
  `c.299_302del` — **different coordinates**, because the HGVS 3' rule shifts a
  repeat deletion. Only CPIC's own `allele_location_value` join establishes that
  these are the same variant.

## What the evidence actually looks like

Of the 84 DPYD alleles CPIC has graded:

| Evidence for the function assignment | Alleles |
|---|---|
| Limited | 62 |
| Moderate | 15 |
| Strong | 6 |
| Not graded | 1 |

Six alleles out of 84 rest on strong evidence. The page says so: when either
allele carries less than strong evidence, a caveat appears **above** the
recommendation, naming the allele and its grade. Most PGx tools state the
recommendation without showing what it rests on.

## Verifying it

```
./fetch_cpic.sh              # refresh the CPIC snapshot in raw/ (optional)
python3 build_bundle.py      # raw/*.json  -> bundle.json
python3 assemble.py          # + template.html -> index.html, recomputes CSP hashes
python3 verify_data.py       # all 3,570 CPIC diplotypes
python3 tests/run_tests.py   # 66 browser checks
```

`verify_data.py` is exhaustive, not sampled. The bundle ships only the 84 alleles
and derives the activity score, so the check asserts that derivation reproduces
every one of CPIC's 3,570 published diplotypes — score, phenotype, lookup key,
function calls and activity values — and that the recommendation text is CPIC's
character for character.

```
CPIC diplotypes published : 3570
reproduced exactly        : 3570
failures                  : 0
```

`tests/run_tests.py` drives the real UI in Chromium: search by rsID, HGVS,
protein change and star name; nine representative diplotypes end to end across
all five activity scores; the evidence caveat appearing only when it should;
axe-core WCAG 2 AA at desktop and phone widths; and layout at 360px. Any request
leaving the page fails the run.

Both suites were regression-tested by deliberately breaking the thing they
check — altering an allele's activity value (84 failures), altering CPIC's
recommendation text (1), breaking the score-to-phenotype map (147), injecting a
`fetch()` (caught by the CSP, the test and the build script), and reverting the
dropdown race fix (4) — then restoring to a byte-identical build.

## Known limits

- One gene, two drugs. It is not a general PGx tool.
- It takes a diplotype, not a raw VCF or a lab PDF.
- The CPIC data is a snapshot, dated in the page footer. CPIC revises guidelines;
  re-running `build_bundle.py` and `assemble.py` refreshes it.
- It has not been evaluated in clinical use. Anything beyond a reference tool —
  EHR integration, a pilot under IRB, published evaluation — is future work.

## Attribution

CPIC guideline content is reproduced with attribution and linked to the source on
every result. CPIC publishes this API for clinical implementation; the page cites
the guideline, its version, the retrieval date and both underlying papers
(PMID 29152729, PMID 23988873).
