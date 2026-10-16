"""Shared I/O helpers. Parquet when pyarrow is installed, CSV otherwise."""
from pathlib import Path

import pandas as pd

try:
    import pyarrow  # noqa: F401
    FORMAT = "parquet"
except ImportError:  # pragma: no cover - depends on environment
    FORMAT = "csv"


def write_table(df: pd.DataFrame, base: Path, name: str) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{name}.{FORMAT}"
    if FORMAT == "parquet":
        df.to_parquet(path, index=False)
    else:
        df.to_csv(path, index=False)
    return path


def read_table(base: Path, name: str) -> pd.DataFrame:
    for ext in ("parquet", "csv"):
        p = Path(base) / f"{name}.{ext}"
        if p.exists():
            return pd.read_parquet(p) if ext == "parquet" else pd.read_csv(p, dtype=str).pipe(_retype)
    raise FileNotFoundError(f"{name} not found under {base}")


def _retype(df: pd.DataFrame) -> pd.DataFrame:
    """CSV loses types; convert numeric-looking columns back."""
    for c in df.columns:
        conv = pd.to_numeric(df[c], errors="coerce")
        if conv.notna().sum() == df[c].notna().sum() and df[c].notna().any():
            df[c] = conv
    return df
