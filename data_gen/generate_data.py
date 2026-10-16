"""
Generate a synthetic clinical-trial + genomics dataset for the lab.

Everything here is FAKE. Study CLIN-001 is a made-up Phase II trial of "Drug X"
vs placebo. Defects are injected on purpose so the validation framework has
something to catch (see DEFECTS at the bottom of this file).

Usage:
    python data_gen/generate_data.py --out data/raw --subjects 60 --seed 42
"""
import argparse
import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

STUDY = "CLIN-001"
SITES = ["UK01", "US02", "SE03"]
ARMS = ["DRUGX_10MG", "PLACEBO"]
AE_TERMS = ["nausea", "headache", "fatigue", "rash", "diarrhoea",
            "dizziness", "elevated ALT", "neutropenia", "insomnia", "vomiting"]
SEVERITIES = ["mild", "moderate", "severe"]
CAUSALITY = ["not related", "unlikely related", "possibly related", "related"]
OUTCOMES = ["recovered", "recovering", "not recovered"]
GENES = [("BRCA1", "17", 43044295), ("EGFR", "7", 55019017),
         ("KRAS", "12", 25205246), ("TP53", "17", 7668402),
         ("CYP2D6", "22", 42126499)]
LAB_TESTS = {  # code: (unit, ref_low, ref_high, typical_mean, sd)
    "ALT": ("U/L", 7, 56, 30, 12),
    "AST": ("U/L", 10, 40, 25, 8),
    "HGB": ("g/dL", 12.0, 17.5, 14.0, 1.2),
    "NEUT": ("10^9/L", 1.8, 7.5, 4.0, 1.2),
}
VISITS = ["SCREENING", "WEEK4", "WEEK8"]

TEMPLATES = [
    # Formal investigator narrative
    ("CLINICAL NARRATIVE REPORT\nStudy: {study}   Site: {site}   Subject: {subj}\n"
     "Report date: {report_iso}\n\nNarrative:\nThe {age}-year-old {sex_word} subject "
     "experienced {severity} {term} starting on {onset_iso}. The event was considered "
     "{serious_word}. The investigator assessed the event as {causality} to study drug. "
     "Outcome: {outcome}.\n"),
    # Terse site-nurse note, different date format and ordering
    ("Site {site} | Pt {subj} | Study {study}\nReported {report_dmy}\n"
     "Pt c/o {term}, {severity} intensity, onset {onset_dmy}. Seriousness: {serious_yn}. "
     "Relationship to IMP: {causality}. Status: {outcome}.\n"),
    # Free-flowing email-style text
    ("From: site {site} coordinator\nSubject line: AE follow-up {study}/{subj}\n"
     "Date: {report_iso}\n\nHi team, following the last visit the participant told us about "
     "{term} which they described as {severity}. It began {onset_iso}. Not life threatening, "
     "{serious_word}. PI thinks it is {causality}. Current outcome {outcome}.\nThanks\n"),
]


def dmy(d: date) -> str:
    return d.strftime("%d-%b-%Y")  # 02-Mar-2026


def make_subjects(n, rng):
    subjects = []
    for i in range(1, n + 1):
        site = SITES[i % len(SITES)]
        subjects.append({
            "study_id": STUDY,
            "subject_id": f"{site}-{i:04d}",
            "site_id": site,
            "arm": ARMS[i % 2],
            "age": rng.randint(28, 79),
            "sex": rng.choice(["F", "M"]),
            "country": {"UK01": "GBR", "US02": "USA", "SE03": "SWE"}[site],
            "first_dose_date": (date(2026, 1, 5) + timedelta(days=rng.randint(0, 40))).isoformat(),
            "consent_genomics": "Y" if rng.random() > 0.2 else "N",
        })
    return subjects


def write_dm(subjects, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "dm_subjects.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(subjects[0].keys()))
        w.writeheader()
        w.writerows(subjects)


def write_ae_narratives(subjects, out: Path, rng):
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for s in subjects:
        # Drug arm gets more AEs so the gold layer shows a real signal
        k = rng.choice([0, 1, 1, 2, 3]) if s["arm"] == "DRUGX_10MG" else rng.choice([0, 0, 1, 1, 2])
        first = date.fromisoformat(s["first_dose_date"])
        for _ in range(k):
            onset = first + timedelta(days=rng.randint(1, 50))
            report = onset + timedelta(days=rng.randint(1, 10))
            serious = rng.random() < 0.08
            text = rng.choice(TEMPLATES).format(
                study=STUDY, site=s["site_id"], subj=s["subject_id"], age=s["age"],
                sex_word="female" if s["sex"] == "F" else "male",
                severity=rng.choices(SEVERITIES, [6, 3, 1])[0],
                term=rng.choice(AE_TERMS),
                onset_iso=onset.isoformat(), onset_dmy=dmy(onset),
                report_iso=report.isoformat(), report_dmy=dmy(report),
                serious_word="serious" if serious else "non-serious",
                serious_yn="Y" if serious else "N",
                causality=rng.choice(CAUSALITY), outcome=rng.choice(OUTCOMES))
            n += 1
            (out / f"AE_{s['subject_id']}_{n:04d}.txt").write_text(text)
    return n


def write_labs(subjects, out: Path, rng):
    out.mkdir(parents=True, exist_ok=True)
    first_dose_by = {s["subject_id"]: date.fromisoformat(s["first_dose_date"]) for s in subjects}
    for s in subjects:
        visits = []
        for vi, v in enumerate(VISITS):
            vdate = first_dose_by[s["subject_id"]] + timedelta(days=-7 + 28 * vi)
            tests = []
            for code, (unit, lo, hi, mu, sd) in LAB_TESTS.items():
                val = rng.gauss(mu, sd)
                if code == "ALT" and s["arm"] == "DRUGX_10MG" and v != "SCREENING" and rng.random() < 0.12:
                    val = rng.uniform(170, 260)  # >3x ULN: liver signal
                tests.append({"code": code, "value": round(max(val, 0.1), 1),
                              "unit": unit, "ref_low": lo, "ref_high": hi})
            visits.append({"visit": v, "visit_date": vdate.isoformat(), "tests": tests})
        doc = {"study_id": STUDY, "subject_id": s["subject_id"], "lab_vendor": "CentralLabCo",
               "visits": visits}
        (out / f"LB_{s['subject_id']}.json").write_text(json.dumps(doc, indent=2))


def vcf_text(sample, variants):
    head = ["##fileformat=VCFv4.2", "##source=SyntheticSequencer",
            "##reference=GRCh38",
            '##INFO=<ID=GENE,Number=1,Type=String,Description="Gene symbol">',
            '##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">',
            "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t" + sample]
    return "\n".join(head + variants) + "\n"


def write_vcfs(subjects, out: Path, rng):
    out.mkdir(parents=True, exist_ok=True)
    for s in subjects:
        if rng.random() < 0.25 or s["consent_genomics"] == "N":  # sequenced only with consent
            continue
        rows = []
        for gene, chrom, pos in rng.sample(GENES, rng.randint(1, 3)):
            ref, alt = rng.sample("ACGT", 2)
            rows.append("\t".join([chrom, str(pos + rng.randint(0, 500)), ".", ref, alt,
                                   str(rng.randint(30, 99)), rng.choice(["PASS"] * 9 + ["LowQual"]),
                                   f"GENE={gene}", "GT", rng.choice(["0/1", "1/1"])]))
        (out / f"WGS_{s['subject_id']}.vcf").write_text(vcf_text(s["subject_id"], rows))


def inject_defects(raw: Path, subjects, rng):
    """Deliberate data problems. Each one maps to a check in config/dq_suite.yaml."""
    ae = raw / "adverse_events"
    drug = [s for s in subjects if s["arm"] == "DRUGX_10MG"]
    # D1: narrative with no subject ID (should land in quarantine)
    (ae / "AE_UNKNOWN_9001.txt").write_text(
        "Site UK01 | Study CLIN-001\nReported 2026-03-01\nPt c/o headache, mild intensity, "
        "onset 2026-02-27. Seriousness: N. Relationship to IMP: not related. Status: recovered.\n")
    # D2: PII leakage - patient name, phone and NHS number inside free text
    s = drug[0]
    (ae / f"AE_{s['subject_id']}_9002.txt").write_text(
        f"CLINICAL NARRATIVE REPORT\nStudy: CLIN-001   Site: {s['site_id']}   Subject: {s['subject_id']}\n"
        "Report date: 2026-03-10\n\nNarrative:\nMrs Jane Holloway (tel 07700 900123, NHS No 943 476 5919) "
        "experienced moderate rash starting on 2026-03-03. The event was considered non-serious. "
        "The investigator assessed the event as related to study drug. Outcome: recovering.\n")
    # D3: onset date AFTER report date (impossible chronology)
    s = drug[1]
    (ae / f"AE_{s['subject_id']}_9003.txt").write_text(
        f"Site {s['site_id']} | Pt {s['subject_id']} | Study CLIN-001\nReported 01-Mar-2026\n"
        "Pt c/o fatigue, mild intensity, onset 15-Mar-2026. Seriousness: N. "
        "Relationship to IMP: possibly related. Status: recovering.\n")
    # D4: subject not in the DM master (orphan record -> referential integrity)
    (ae / "AE_US02-0999_9004.txt").write_text(
        "Site US02 | Pt US02-0999 | Study CLIN-001\nReported 2026-02-20\nPt c/o nausea, "
        "moderate intensity, onset 2026-02-18. Seriousness: N. Relationship to IMP: related. "
        "Status: recovered.\n")
    # D5: empty file (truncated transfer)
    (ae / "AE_US02-0002_9005.txt").write_text("")
    # D6: lab unit mismatch (ALT reported in ukat/L by a local lab) and a censored value
    lb = raw / "lab_results"
    f = lb / f"LB_{drug[2]['subject_id']}.json"
    doc = json.loads(f.read_text())
    doc["visits"][1]["tests"][0].update({"value": 0.6, "unit": "ukat/L"})
    doc["visits"][2]["tests"][1]["value"] = "<5"
    f.write_text(json.dumps(doc, indent=2))
    # D7: malformed VCF (header missing) and D8: sample name != subject ID
    g = raw / "genomics"
    (g / "WGS_SE03-0003.vcf").write_text("17\t43044300\t.\tA\tG\t50\tPASS\tGENE=BRCA1\tGT\t0/1\n")
    no_consent = next(x for x in subjects if x["consent_genomics"] == "N")
    # D9: genomic data received for a subject who did NOT consent to genomics
    (g / f"WGS_{no_consent['subject_id']}.vcf").write_text(
        vcf_text(no_consent["subject_id"], ["7\t55019100\t.\tC\tT\t70\tPASS\tGENE=EGFR\tGT\t0/1"]))
    swapped = subjects[10]
    (g / f"WGS_{swapped['subject_id']}.vcf").write_text(
        vcf_text("SAMPLE_X_77", ["12\t25205300\t.\tG\tA\t88\tPASS\tGENE=KRAS\tGT\t0/1"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/raw")
    ap.add_argument("--subjects", type=int, default=60)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    raw = Path(a.out)
    subjects = make_subjects(a.subjects, rng)
    write_dm(subjects, raw / "dm")
    n_ae = write_ae_narratives(subjects, raw / "adverse_events", rng)
    write_labs(subjects, raw / "lab_results", rng)
    write_vcfs(subjects, raw / "genomics", rng)
    inject_defects(raw, subjects, rng)
    print(f"Generated {len(subjects)} subjects, {n_ae} clean AE narratives (+5 defective), "
          f"labs and VCFs under {raw}/")


if __name__ == "__main__":
    main()
