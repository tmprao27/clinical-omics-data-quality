"""
Check library. Each check is a small pure function:
    (context, **params) -> (failed_row_count, sample_of_failures, message)

New check = write a function + decorate it with @check("name"). The YAML suite
refers to checks by name, so testers add coverage without touching Python.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

REGISTRY = {}


def check(name):
    def deco(fn):
        REGISTRY[name] = fn
        return fn
    return deco


@dataclass
class Context:
    datasets: dict            # name -> DataFrame
    paths: dict = field(default_factory=dict)  # raw folder paths for file-level checks

    def df(self, name):
        if name not in self.datasets:
            raise KeyError(f"dataset '{name}' not loaded")
        return self.datasets[name]


def _sample(df, n=5):
    return df.head(n).to_dict(orient="records")


# ---------- structural ----------
@check("schema")
def schema(ctx, dataset, columns):
    missing = [c for c in columns if c not in ctx.df(dataset).columns]
    return len(missing), missing, f"missing columns: {missing}" if missing else "all columns present"


@check("row_count_min")
def row_count_min(ctx, dataset, min_rows):
    n = len(ctx.df(dataset))
    return (0 if n >= min_rows else 1), [], f"{n} rows (min {min_rows})"


@check("row_count_max")
def row_count_max(ctx, dataset, max_rows):
    n = len(ctx.df(dataset))
    return (0 if n <= max_rows else n - max_rows), [], f"{n} rows (max {max_rows})"


# ---------- completeness / validity ----------
@check("not_null")
def not_null(ctx, dataset, columns):
    df = ctx.df(dataset)
    bad = df[df[columns].isna().any(axis=1)]
    return len(bad), _sample(bad), f"{len(bad)} rows with nulls in {columns}"


@check("unique")
def unique(ctx, dataset, columns):
    df = ctx.df(dataset)
    bad = df[df.duplicated(columns, keep=False)]
    return len(bad), _sample(bad), f"{len(bad)} duplicate rows on {columns}"


@check("allowed_values")
def allowed_values(ctx, dataset, column, values):
    df = ctx.df(dataset)
    bad = df[df[column].notna() & ~df[column].isin(values)]
    return len(bad), _sample(bad), f"{len(bad)} rows outside {values}"


@check("regex")
def regex(ctx, dataset, column, pattern):
    df = ctx.df(dataset)
    bad = df[~df[column].astype(str).str.fullmatch(pattern)]
    return len(bad), _sample(bad), f"{len(bad)} rows not matching /{pattern}/"


@check("range")
def value_range(ctx, dataset, column, min=None, max=None):
    s = pd.to_numeric(ctx.df(dataset)[column], errors="coerce")
    mask = pd.Series(False, index=s.index)
    if min is not None:
        mask |= s < min
    if max is not None:
        mask |= s > max
    bad = ctx.df(dataset)[mask]
    return len(bad), _sample(bad), f"{len(bad)} rows outside [{min}, {max}]"


@check("rule")
def rule(ctx, dataset, failure_query, description=""):
    """Business rule as a pandas query that selects the FAILING rows."""
    df = ctx.df(dataset)
    bad = df.query(failure_query, engine="python")
    return len(bad), _sample(bad), f"{len(bad)} rows violate: {description or failure_query}"


# ---------- integrity / governance ----------
@check("referential_integrity")
def referential_integrity(ctx, dataset, column, ref_dataset, ref_column, ref_filter=None):
    ref = ctx.df(ref_dataset)
    if ref_filter:
        ref = ref.query(ref_filter, engine="python")
    df = ctx.df(dataset)
    bad = df[~df[column].isin(set(ref[ref_column]))]
    where = f" where {ref_filter}" if ref_filter else ""
    return len(bad), _sample(bad), f"{len(bad)} rows with {column} not in {ref_dataset}.{ref_column}{where}"


PII_PATTERNS = {
    "uk_phone": r"\b0\d{4}\s?\d{6}\b",
    "nhs_number": r"\b\d{3}\s?\d{3}\s?\d{4}\b",
    "email": r"\b[\w.+-]+@[\w-]+\.[\w.]+\b",
    "title_name": r"\b(?:Mr|Mrs|Ms|Miss|Dr)\.?\s+[A-Z][a-z]+\s+[A-Z][a-z]+",
}


@check("no_pii")
def no_pii(ctx, dataset, columns):
    df = ctx.df(dataset)
    combined = re.compile("|".join(PII_PATTERNS.values()))
    mask = pd.Series(False, index=df.index)
    for c in columns:
        mask |= df[c].astype(str).str.contains(combined, regex=True)
    bad = df[mask]
    return len(bad), _sample(bad[columns]), f"{len(bad)} rows with PII patterns in {columns}"


# ---------- reconciliation (cross-layer) ----------
@check("file_reconciliation")
def file_reconciliation(ctx, raw_path_key, pattern, conformed, quarantine, file_column="source_file"):
    """Every raw file must end up in conformed OR quarantine. Nothing silently lost."""
    raw_files = {p.name for p in Path(ctx.paths[raw_path_key]).glob(pattern)}
    landed = set(ctx.df(conformed)[file_column]) | set(ctx.df(quarantine)[file_column])
    lost = sorted(raw_files - landed)
    return len(lost), lost[:5], f"raw={len(raw_files)} accounted={len(raw_files) - len(lost)} lost={len(lost)}"


@check("aggregate_reconciliation")
def aggregate_reconciliation(ctx, source, target, target_sum_column, source_filter=None, join_ref=None):
    """Gold totals must equal conformed detail. e.g. sum(n_events) == count(ae rows)."""
    src = ctx.df(source)
    if join_ref:  # only count rows that can join to the reference (e.g. known subjects)
        ref = ctx.df(join_ref["dataset"])
        src = src[src[join_ref["column"]].isin(set(ref[join_ref["column"]]))]
    if source_filter:
        src = src.query(source_filter, engine="python")
    expected, actual = len(src), int(ctx.df(target)[target_sum_column].sum())
    diff = abs(expected - actual)
    return diff, [], f"source rows={expected} target sum({target_sum_column})={actual}"
