# Clinical + Omics Data Quality Framework

![data-quality](https://github.com/<your-github-username>/clinical-omics-data-quality/actions/workflows/data-quality.yml/badge.svg)

A config-driven Python framework for validating clinical-trial and genomic data
as it moves through a medallion lake (raw → conformed → gold), with a reference
pipeline that runs locally in pandas and on AWS (S3, Glue Spark, Athena).

It answers the question every regulated data platform has to answer: **how do
you prove that nothing was lost, nothing was corrupted, and nothing sensitive
leaked between the file a site sent and the table an analyst queries?**

All data is synthetic: study CLIN-001, "Drug X" vs placebo, 60 subjects, three sites.

## What it does

```
 Sources                 Raw (S3)         Conformed           Gold
 ───────                 ────────         ─────────           ────
 AE narratives (.txt) ─┐                  ae          ─┐
 Lab results (.json)  ─┼─► as received ─► labs        ─┼─► safety tables
 Genomics (.vcf)      ─┤   immutable      variants    ─┤   liver signal
 Demographics (.csv)  ─┘                  quarantine   ┘   genomics × AE (consented only)
                         ▲                ▲                ▲
                         └──── dqf: 27 checks, one gate between every layer ────┘
```

- **Unstructured text → structured rows.** Adverse-event narratives in three
  writing styles and two date formats are parsed, coded to preferred term and
  body system, and redacted for PII.
- **Semi-structured and scientific formats.** Nested lab JSON is flattened with
  unit harmonisation (µkat/L → U/L); VCF files are validated, including
  sample-swap detection.
- **Nothing is silently dropped.** Every raw file lands in conformed or in
  quarantine with a reason, and a reconciliation check proves it.
- **Governance in code.** Genomic data is only used for consented subjects; free
  text is scanned for names, phone numbers and NHS numbers.

## The validation framework (`dqf/`)

| Layer | File | Role |
| --- | --- | --- |
| Config | `config/dq_suite.yaml` | 27 declarative checks with severity (critical blocks promotion, warning reports) |
| Library | `dqf/checks.py` | 13 check types behind a `@check("name")` registry |
| Engine | `dqf/runner.py` | Loads data once, runs the suite, writes JSON + HTML evidence, exits 1 on a critical failure |
| Harness | `tests/` | pytest parametrised from the same YAML, markers per layer, plus parser unit tests |

Check types cover completeness, validity, uniqueness, referential integrity,
business rules, PII, and file- and aggregate-level reconciliation.

Adding coverage needs no Python:

```yaml
- {id: ae_onset_not_after_report, layer: conformed, check: rule, severity: critical,
   dataset: ae, failure_query: "onset_date > report_date"}
```

## Quick start

**In the browser (no install):** click **Code > Codespaces > Create codespace on main**.
The dev container installs Python 3.11, the AWS CLI and all dependencies; then run the
commands below without the venv lines.

**On your own machine:**

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python data_gen/generate_data.py --out data/raw
python pipeline/run_local.py
python -m dqf.runner          # console summary + reports/dq_report.html
pytest -v                     # or: pytest -v -m gold / -k pii
```

**Expected result:** parser unit tests pass; the data suite fails exactly two
critical checks and raises three warnings. Those are planted defects being caught:

| # | Planted defect | Caught by |
| --- | --- | --- |
| D1 | AE narrative with no subject ID | Quarantine: `MISSING_SUBJECT_ID` |
| D2 | Patient name, phone and NHS number in free text | Redacted; `ae_pii_seen_at_source` warning |
| D3 | AE onset after report date | `ae_onset_not_after_report` (critical) |
| D4 | AE for a subject not in demographics | `ae_subject_exists_in_dm` (critical) |
| D5 | Empty file (truncated transfer) | Quarantine: `EMPTY_FILE` |
| D6 | ALT in µkat/L; value reported as `"<5"` | Converted ×60; censored-value warning |
| D7 | VCF with no header | Quarantine: `MISSING_FILEFORMAT_HEADER` |
| D8 | VCF sample name ≠ subject (sample swap) | Quarantine: `SAMPLE_ID_MISMATCH` |
| D9 | Genomic data for a non-consented subject | Consent warning; excluded from gold |

## Running on AWS

```bash
export BUCKET=clinlab-demo-$(date +%Y%m%d)
bash aws/setup.sh                                  # S3, IAM role, Glue job, crawler, Athena
aws glue start-job-run --job-name clinlab-raw-to-conformed
aws glue start-crawler --name clinlab-conformed-crawler
# then run aws/athena_gold.sql in the Athena console
python -m dqf.s3_runner --bucket $BUCKET           # same suite, against the AWS output
bash aws/teardown.sh                               # remove everything
```

The Glue job reuses the same parsing modules as the local pipeline
(`--extra-py-files`), so the logic is written once. It is sized at 2 G.1X
workers with a 10-minute timeout; a full run costs cents.

## Repository layout

```
data_gen/        synthetic data generator with planted defects
pipeline/        parsers (AE text, lab JSON, VCF), gold builders, local runner
dqf/             validation framework: checks, runner, S3 runner
config/          dq_suite.yaml
tests/           parser unit tests + data tests generated from the suite
aws/             setup/teardown, Glue Spark job, Athena gold SQL, IAM policy
.github/         CI: unit tests as a hard gate, data suite as a published report
```

## Design notes

- **Parsers check form; tests check meaning.** An AE whose onset follows its
  report date parses fine, so it reaches conformed; the validation layer is what
  stops it reaching gold.
- **Medallion as evidence.** Raw is never edited, so you can always show what a
  source actually sent; every gold row traces back to a source file through
  `run_manifest.json`.
- **At scale** the same rules move into Spark (Deequ or Great Expectations) as
  in-pipeline gates; Parquet becomes Iceberg for merges, deletes (consent
  withdrawal) and time travel.

The coding dictionary is a 10-term stand-in for MedDRA, which is licensed.

## Licence

MIT. See [LICENSE](LICENSE).
