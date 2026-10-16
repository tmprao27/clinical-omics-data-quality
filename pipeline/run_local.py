"""
Run the whole medallion pipeline on your laptop: raw -> conformed -> gold.

    python pipeline/run_local.py --raw data/raw --out data

Writes data/conformed/*, data/quarantine/*, data/gold/* and data/run_manifest.json.
The AWS version (aws/glue_spark_job.py + aws/athena_gold.sql) does the same thing at scale.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline.common import write_table, FORMAT  # noqa: E402
from pipeline.parse_ae import conform_ae  # noqa: E402
from pipeline.parse_labs import conform_labs  # noqa: E402
from pipeline.parse_vcf import conform_vcf  # noqa: E402
from pipeline import gold  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--out", default="data")
    a = ap.parse_args()
    raw, out = Path(a.raw), Path(a.out)
    conf, quar, gld = out / "conformed", out / "quarantine", out / "gold"

    dm = pd.read_csv(raw / "dm" / "dm_subjects.csv")
    ae, ae_bad = conform_ae(raw / "adverse_events")
    labs, lab_bad = conform_labs(raw / "lab_results")
    var, var_bad = conform_vcf(raw / "genomics")

    for name, df in [("dm", dm), ("ae", ae), ("labs", labs), ("variants", var)]:
        write_table(df, conf, name)
    for name, df in [("ae_rejects", ae_bad), ("lab_rejects", lab_bad), ("variant_rejects", var_bad)]:
        write_table(df, quar, name)

    write_table(gold.ae_summary_by_arm(ae, dm), gld, "ae_summary_by_arm")
    write_table(gold.subject_safety_profile(ae, labs, dm), gld, "subject_safety_profile")
    write_table(gold.variant_ae_cohort(var, ae, dm), gld, "variant_ae_cohort")

    manifest = {  # lineage / audit trail: what came in, what went where
        "run_at": datetime.now(timezone.utc).isoformat(), "format": FORMAT,
        "raw_files": {d: len(list((raw / d).glob("*"))) for d in
                      ["adverse_events", "lab_results", "genomics", "dm"]},
        "conformed_rows": {"ae": len(ae), "labs": len(labs), "variants": len(var), "dm": len(dm)},
        "quarantined": {"ae": len(ae_bad), "labs": len(lab_bad), "variants": len(var_bad)},
        "ae_files_conformed": int(ae["source_file"].nunique()) if not ae.empty else 0,
        "vcf_files_conformed": int(var["source_file"].nunique()) if not var.empty else 0,
    }
    (out / "run_manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
