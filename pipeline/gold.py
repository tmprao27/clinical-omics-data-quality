"""
Conformed -> Gold: analysis-ready tables.

Governance rule baked in: genomic data is only used for subjects with
consent_genomics == 'Y'. Gold is where business rules live; conformed is where
data is clean but still 'as reported'.
"""
import pandas as pd

SEV_LABEL = {1: "mild", 2: "moderate", 3: "severe"}


def ae_summary_by_arm(ae: pd.DataFrame, dm: pd.DataFrame) -> pd.DataFrame:
    """Classic safety table: subjects with >=1 AE per arm and System Organ Class."""
    n_arm = dm.groupby("arm")["subject_id"].nunique().rename("n_arm")
    x = ae.merge(dm[["subject_id", "arm"]], on="subject_id", how="inner")
    g = (x.groupby(["arm", "ae_soc"])
          .agg(n_subjects=("subject_id", "nunique"), n_events=("ae_id", "count"))
          .reset_index().merge(n_arm, on="arm"))
    g["pct_subjects"] = (100 * g["n_subjects"] / g["n_arm"]).round(1)
    return g.sort_values(["arm", "n_subjects"], ascending=[True, False])


def subject_safety_profile(ae, labs, dm) -> pd.DataFrame:
    a = (ae.groupby("subject_id")
           .agg(n_ae=("ae_id", "count"), max_severity_rank=("severity_rank", "max"),
                any_serious=("serious", lambda s: "Y" if (s == "Y").any() else "N"))
           .reset_index())
    alt = (labs[labs["lab_code"] == "ALT"].groupby("subject_id")["x_uln"].max()
           .rename("alt_max_x_uln").reset_index())
    p = dm[["subject_id", "arm", "age", "sex", "country"]].merge(a, on="subject_id", how="left") \
        .merge(alt, on="subject_id", how="left")
    p["n_ae"] = p["n_ae"].fillna(0).astype(int)
    p["any_serious"] = p["any_serious"].fillna("N")
    p["max_severity"] = p["max_severity_rank"].map(SEV_LABEL)
    p["liver_signal"] = (p["alt_max_x_uln"] > 3).map({True: "Y", False: "N"})  # ALT > 3x ULN
    return p.drop(columns="max_severity_rank")


def variant_ae_cohort(variants, ae, dm) -> pd.DataFrame:
    """Gene-level view: carriers per arm, and how many of them had an AE. Consented only."""
    consented = dm[dm["consent_genomics"] == "Y"][["subject_id", "arm"]]
    v = variants[variants["filter"] == "PASS"].merge(consented, on="subject_id", how="inner")
    had_ae = set(ae["subject_id"])
    v = v.drop_duplicates(["subject_id", "gene"])
    v["had_ae"] = v["subject_id"].isin(had_ae)
    g = (v.groupby(["gene", "arm"])
          .agg(n_carriers=("subject_id", "nunique"), n_carriers_with_ae=("had_ae", "sum"))
          .reset_index())
    g["n_carriers_with_ae"] = g["n_carriers_with_ae"].astype(int)
    return g
