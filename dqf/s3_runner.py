"""
Run the same DQ suite against the AWS output by pulling conformed/gold from S3.

    python -m dqf.s3_runner --bucket clinlab-demo-20261017

Downloads Parquet partitions into ./data_s3 with the same layout as the local
run, then reuses runner.py unchanged: same tests, different environment.
The framework does not care where the data lives.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import pandas as pd

TABLES = {"conformed": ["ae", "labs", "variants"], "quarantine": ["ae_rejects", "variant_rejects"],
          "gold": ["ae_summary_by_arm", "subject_safety_profile", "variant_ae_cohort"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--local", default="data_s3")
    a = ap.parse_args()
    root = Path(a.local)
    subprocess.run(["aws", "s3", "sync", f"s3://{a.bucket}/raw/", str(root / "raw")], check=True)
    for layer, names in TABLES.items():
        for n in names:
            # pandas + s3fs reads a whole partitioned Parquet folder as one table
            df = pd.read_parquet(f"s3://{a.bucket}/{layer}/{n}/")
            (root / layer).mkdir(parents=True, exist_ok=True)
            df.to_parquet(root / layer / f"{n}.parquet", index=False)
    dm = pd.read_csv(root / "raw" / "dm" / "dm_subjects.csv")
    dm.to_parquet(root / "conformed" / "dm.parquet", index=False)
    # lab_rejects is not produced by the Spark job (it converts units inline); keep schema
    pd.DataFrame(columns=["source_file", "reason"]).to_parquet(root / "quarantine" / "lab_rejects.parquet")
    sys.argv = ["runner", "--data", str(root), "--report", "reports_s3"]
    from dqf.runner import main as run
    run()


if __name__ == "__main__":
    main()
