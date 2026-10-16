"""
Raw -> Conformed for adverse-event narratives (unstructured text).

Three different writing styles come in (formal narrative, nurse note, email).
We pull out structured fields with regex + a small coding dictionary.
In production this step is where NLP / an LLM extractor would sit, but the
contract is the same: text in, typed rows out, rejects to quarantine.
"""
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

# Stand-in for MedDRA (licensed). Maps verbatim term -> preferred term + System Organ Class
CODING = {
    "nausea": ("Nausea", "Gastrointestinal disorders"),
    "vomiting": ("Vomiting", "Gastrointestinal disorders"),
    "diarrhoea": ("Diarrhoea", "Gastrointestinal disorders"),
    "headache": ("Headache", "Nervous system disorders"),
    "dizziness": ("Dizziness", "Nervous system disorders"),
    "fatigue": ("Fatigue", "General disorders"),
    "rash": ("Rash", "Skin and subcutaneous tissue disorders"),
    "elevated alt": ("Alanine aminotransferase increased", "Investigations"),
    "neutropenia": ("Neutropenia", "Blood and lymphatic system disorders"),
    "insomnia": ("Insomnia", "Psychiatric disorders"),
}
SEVERITY_RANK = {"mild": 1, "moderate": 2, "severe": 3}

RX = {
    "study_id": re.compile(r"Study:?\s*(CLIN-\d{3})|(CLIN-\d{3})/"),
    "site_id": re.compile(r"Site:?\s*([A-Z]{2}\d{2})|site\s+([A-Z]{2}\d{2})", re.I),
    "subject_id": re.compile(r"\b([A-Z]{2}\d{2}-\d{4})\b"),
    "report_date": re.compile(r"(?:Report date:|Reported|Date:)\s*([0-9A-Za-z-]{9,11})"),
    "onset_date": re.compile(r"(?:starting on|onset|began)\s*([0-9A-Za-z-]{9,11})"),
    "severity": re.compile(r"\b(mild|moderate|severe)\b", re.I),
    "causality": re.compile(r"\b(not related|unlikely related|possibly related|related)\b", re.I),
    "outcome": re.compile(r"(?:Outcome:|Status:|outcome)\s*(not recovered|recovered|recovering)", re.I),
}
SERIOUS_RX = re.compile(r"\b(non-serious|serious|Seriousness:\s*[YN])\b", re.I)
PII_RX = {
    "uk_phone": re.compile(r"\b0\d{4}\s?\d{6}\b"),
    "nhs_number": re.compile(r"\b\d{3}\s?\d{3}\s?\d{4}\b"),
    "title_name": re.compile(r"\b(Mr|Mrs|Ms|Miss|Dr)\.?\s+[A-Z][a-z]+\s+[A-Z][a-z]+"),
    "email": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),
}


def _first_group(m):
    return next((g for g in m.groups() if g), None) if m else None


def parse_date(s):
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d-%b-%Y"):
        try:
            return datetime.strptime(s.strip().rstrip("."), fmt).date().isoformat()
        except ValueError:
            pass
    return None


def detect_pii(text: str) -> list:
    return [k for k, rx in PII_RX.items() if rx.search(text)]


def redact(text: str) -> str:
    for rx in PII_RX.values():
        text = rx.sub("[REDACTED]", text)
    return text


def extract(text: str, source_file: str) -> dict:
    rec = {k: _first_group(rx.search(text)) for k, rx in RX.items()}
    rec["report_date"] = parse_date(rec["report_date"])
    rec["onset_date"] = parse_date(rec["onset_date"])
    rec["severity"] = (rec["severity"] or "").lower() or None
    rec["causality"] = (rec["causality"] or "").lower() or None
    rec["outcome"] = (rec["outcome"] or "").lower() or None
    sm = SERIOUS_RX.search(text)
    tok = sm.group(1).lower() if sm else ""
    rec["serious"] = "Y" if tok in ("serious", "seriousness: y") else ("N" if tok else None)
    term = next((t for t in CODING if re.search(rf"\b{re.escape(t)}\b", text, re.I)), None)
    rec["ae_verbatim"] = term
    rec["ae_pt"], rec["ae_soc"] = CODING.get(term, (None, None))
    pii = detect_pii(text)
    rec["pii_detected"] = ",".join(pii) if pii else ""
    rec["narrative_redacted"] = redact(text.strip())[:500]
    rec["source_file"] = source_file
    return rec


REQUIRED = ["study_id", "subject_id", "report_date", "onset_date", "ae_pt", "severity"]


def conform_ae(raw_dir: Path):
    """Returns (conformed_df, quarantine_df). Never silently drops a file."""
    good, bad = [], []
    for f in sorted(Path(raw_dir).glob("*.txt")):
        text = f.read_text(errors="replace")
        if not text.strip():
            bad.append({"source_file": f.name, "reason": "EMPTY_FILE"})
            continue
        rec = extract(text, f.name)
        missing = [c for c in REQUIRED if not rec.get(c)]
        if missing:
            bad.append({"source_file": f.name, "reason": "MISSING_" + "|".join(missing).upper()})
            continue
        good.append(rec)
    df = pd.DataFrame(good)
    if not df.empty:
        df.insert(0, "ae_id", [f"AE{i:05d}" for i in range(1, len(df) + 1)])
        df["severity_rank"] = df["severity"].map(SEVERITY_RANK)
    return df, pd.DataFrame(bad, columns=["source_file", "reason"])
