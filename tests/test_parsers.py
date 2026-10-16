"""
Unit tests for the transformation logic itself (no data files needed).
These are the 'shift-left' tests: they run in CI on every commit, in seconds.
"""
import pytest

from pipeline.parse_ae import extract, parse_date, detect_pii, redact
from pipeline.parse_vcf import parse_vcf

NURSE_NOTE = ("Site UK01 | Pt UK01-0007 | Study CLIN-001\nReported 05-Mar-2026\n"
              "Pt c/o headache, moderate intensity, onset 02-Mar-2026. Seriousness: Y. "
              "Relationship to IMP: possibly related. Status: recovering.\n")
FORMAL = ("CLINICAL NARRATIVE REPORT\nStudy: CLIN-001   Site: SE03   Subject: SE03-0012\n"
          "Report date: 2026-03-14\n\nNarrative:\nThe 54-year-old female subject experienced "
          "mild nausea starting on 2026-03-02. The event was considered non-serious. "
          "The investigator assessed the event as not related to study drug. Outcome: recovered.\n")


@pytest.mark.parametrize("raw,expected", [
    ("2026-03-02", "2026-03-02"),
    ("02-Mar-2026", "2026-03-02"),
    ("2026/03/02", None),        # unsupported format -> None, not a crash
    (None, None),
])
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


def test_extract_nurse_note():
    r = extract(NURSE_NOTE, "f.txt")
    assert r["subject_id"] == "UK01-0007"
    assert r["onset_date"] == "2026-03-02" and r["report_date"] == "2026-03-05"
    assert r["severity"] == "moderate" and r["serious"] == "Y"
    assert r["causality"] == "possibly related"
    assert r["ae_soc"] == "Nervous system disorders"


def test_extract_formal_non_serious_is_not_read_as_serious():
    r = extract(FORMAL, "f.txt")
    assert r["serious"] == "N"            # 'non-serious' contains the word 'serious'
    assert r["causality"] == "not related"  # 'not related' contains 'related'
    assert r["ae_pt"] == "Nausea"


def test_pii_detected_and_redacted():
    text = "Mrs Jane Holloway (tel 07700 900123, NHS No 943 476 5919) had a rash"
    assert set(detect_pii(text)) >= {"title_name", "uk_phone", "nhs_number"}
    cleaned = redact(text)
    assert "Holloway" not in cleaned and "07700" not in cleaned and "943" not in cleaned


def test_vcf_missing_header_rejected():
    rows, err = parse_vcf("17\t100\t.\tA\tG\t50\tPASS\tGENE=BRCA1\tGT\t0/1\n", "x.vcf")
    assert rows is None and err == "MISSING_FILEFORMAT_HEADER"


def test_vcf_parses_info_gene():
    vcf = ("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tUK01-0001\n"
           "7\t55019017\t.\tC\tT\t70\tPASS\tGENE=EGFR;DP=30\tGT\t0/1\n")
    rows, err = parse_vcf(vcf, "x.vcf")
    assert err is None and rows[0]["gene"] == "EGFR" and rows[0]["pos"] == 55019017
