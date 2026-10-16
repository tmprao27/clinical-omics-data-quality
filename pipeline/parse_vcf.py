"""
Raw -> Conformed for genomic variant files (VCF).

VCF = a text file: '##' meta lines, one '#CHROM' header line, then one row per
variant. Each file here holds one sample (one trial subject).
"""
import re
from pathlib import Path

import pandas as pd

BASES = re.compile(r"^[ACGTN]+$")
COLS = ["CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER", "INFO", "FORMAT"]


def parse_vcf(text: str, source_file: str):
    lines = text.splitlines()
    if not lines or not lines[0].startswith("##fileformat=VCF"):
        return None, "MISSING_FILEFORMAT_HEADER"
    header = next((l for l in lines if l.startswith("#CHROM")), None)
    if header is None:
        return None, "MISSING_COLUMN_HEADER"
    hcols = header.lstrip("#").split("\t")
    if hcols[:9] != COLS or len(hcols) != 10:
        return None, "UNEXPECTED_COLUMNS"
    sample = hcols[9]
    rows = []
    for l in lines:
        if l.startswith("#") or not l.strip():
            continue
        p = l.split("\t")
        info = dict(kv.split("=", 1) for kv in p[7].split(";") if "=" in kv)
        rows.append({
            "sample_id": sample, "chrom": p[0], "pos": int(p[1]), "ref": p[3], "alt": p[4],
            "qual": float(p[5]), "filter": p[6], "gene": info.get("GENE"), "genotype": p[9],
            "valid_bases": bool(BASES.match(p[3]) and BASES.match(p[4])),
            "source_file": source_file,
        })
    return rows, None


def conform_vcf(raw_dir: Path):
    rows, bad = [], []
    for f in sorted(Path(raw_dir).glob("*.vcf")):
        expected_subject = f.stem.replace("WGS_", "")
        recs, err = parse_vcf(f.read_text(), f.name)
        if err:
            bad.append({"source_file": f.name, "reason": err})
            continue
        if recs and recs[0]["sample_id"] != expected_subject:
            # Sample swap: the most dangerous genomics defect. Never guess - quarantine.
            bad.append({"source_file": f.name, "reason": "SAMPLE_ID_MISMATCH"})
            continue
        for r in recs:
            r["subject_id"] = expected_subject
        rows.extend(recs)
    return pd.DataFrame(rows), pd.DataFrame(bad, columns=["source_file", "reason"])
