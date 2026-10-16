"""Raw -> Conformed for central-lab JSON (semi-structured, nested)."""
import json
from pathlib import Path

import pandas as pd

# Unit harmonisation: convert everything to the standard unit per test
UNIT_STD = {"ALT": "U/L", "AST": "U/L", "HGB": "g/dL", "NEUT": "10^9/L"}
CONVERT = {("ALT", "ukat/L"): 60.0, ("AST", "ukat/L"): 60.0}  # 1 ukat/L = 60 U/L


def conform_labs(raw_dir: Path):
    rows, bad = [], []
    for f in sorted(Path(raw_dir).glob("*.json")):
        try:
            doc = json.loads(f.read_text())
        except json.JSONDecodeError:
            bad.append({"source_file": f.name, "reason": "INVALID_JSON"})
            continue
        for v in doc.get("visits", []):  # flatten: one row per subject/visit/test
            for t in v.get("tests", []):
                raw_val, unit = t.get("value"), t.get("unit")
                censored = isinstance(raw_val, str) and raw_val[:1] in "<>"
                try:
                    val = float(str(raw_val).lstrip("<>"))
                except (TypeError, ValueError):
                    val = None
                factor = CONVERT.get((t["code"], unit), 1.0)
                if unit != UNIT_STD.get(t["code"]) and (t["code"], unit) not in CONVERT:
                    bad.append({"source_file": f.name, "reason": f"UNKNOWN_UNIT_{t['code']}_{unit}"})
                    continue
                val_std = round(val * factor, 2) if val is not None else None
                lo, hi = t.get("ref_low"), t.get("ref_high")
                flag = None if val_std is None else ("H" if val_std > hi else "L" if val_std < lo else "N")
                rows.append({
                    "study_id": doc.get("study_id"), "subject_id": doc.get("subject_id"),
                    "visit": v.get("visit"), "visit_date": v.get("visit_date"),
                    "lab_code": t["code"], "value_raw": str(raw_val), "unit_raw": unit,
                    "value_std": val_std, "unit_std": UNIT_STD[t["code"]],
                    "ref_low": lo, "ref_high": hi, "flag": flag,
                    "x_uln": round(val_std / hi, 2) if val_std is not None else None,
                    "censored": "Y" if censored else "N", "source_file": f.name,
                })
    return pd.DataFrame(rows), pd.DataFrame(bad, columns=["source_file", "reason"])
