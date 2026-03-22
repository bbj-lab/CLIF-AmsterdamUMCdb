"""Generate a summary CSV for a CLIF output DataFrame.

Produces a long-format table with one row per metric so the user can
quickly understand what's in a parquet file without loading it.
"""

import polars as pl


def generate_summary(df: pl.DataFrame) -> pl.DataFrame:
    """Summarise every column of *df* into a long-format DataFrame.

    Returns a DataFrame with columns:
        column, value, count, pct, min, max, mean, median, std
    """
    total = df.height
    rows: list[dict] = []

    # ── Overview row ──
    rows.append(_row("_overview", "total_rows", count=total))

    # ── Detect paired category+value columns ──
    # e.g. vital_category + vital_value → group numeric stats by category
    paired: dict[str, str] = {}  # value_col → category_col
    for col in df.columns:
        if col.endswith("_value"):
            prefix = col.removesuffix("_value")
            cat_col = f"{prefix}_category"
            if cat_col in df.columns:
                paired[col] = cat_col

    # ── Per-column summaries ──
    for col in df.columns:
        dtype = df.schema[col]

        if col.endswith("_id"):
            # ID column → unique count
            n_unique = df[col].n_unique()
            rows.append(_row(col, "unique", count=n_unique))

        elif dtype in (pl.Datetime, pl.Datetime("us"), pl.Datetime("ns"), pl.Datetime("ms")):
            # Datetime → min/max
            rows.append(
                _row(col, "range", min_val=str(df[col].min()), max_val=str(df[col].max()))
            )

        elif dtype in (pl.Float64, pl.Float32, pl.Int64, pl.Int32, pl.Int16, pl.Int8,
                        pl.UInt64, pl.UInt32, pl.UInt16, pl.UInt8):
            if col in paired:
                # Grouped numeric stats by paired category
                cat_col = paired[col]
                grouped = (
                    df.group_by(cat_col)
                    .agg(
                        pl.col(col).count().alias("_count"),
                        pl.col(col).min().alias("_min"),
                        pl.col(col).max().alias("_max"),
                        pl.col(col).mean().alias("_mean"),
                        pl.col(col).median().alias("_median"),
                        pl.col(col).std().alias("_std"),
                    )
                    .sort("_count", descending=True)
                )
                for r in grouped.iter_rows(named=True):
                    label = f"{col} ({r[cat_col]})"
                    rows.append(
                        _row(
                            label, "",
                            count=r["_count"],
                            min_val=_fmt(r["_min"]),
                            max_val=_fmt(r["_max"]),
                            mean_val=_fmt(r["_mean"]),
                            median_val=_fmt(r["_median"]),
                            std_val=_fmt(r["_std"]),
                        )
                    )
            else:
                # Overall numeric stats
                s = df[col]
                rows.append(
                    _row(
                        col, "",
                        count=s.count(),
                        min_val=_fmt(s.min()),
                        max_val=_fmt(s.max()),
                        mean_val=_fmt(s.mean()),
                        median_val=_fmt(s.median()),
                        std_val=_fmt(s.std()),
                    )
                )

        elif dtype == pl.Utf8 or dtype == pl.String:
            # String column → value counts (all unique values)
            vc = df[col].value_counts().sort("count", descending=True)
            for r in vc.iter_rows():
                val, cnt = r[0], r[1]
                pct = round(cnt / total * 100, 2) if total else 0
                rows.append(_row(col, str(val) if val is not None else "null", count=cnt, pct=pct))

    return pl.DataFrame(rows)


def _row(
    column: str,
    value: str,
    *,
    count: int | None = None,
    pct: float | None = None,
    min_val: str | None = None,
    max_val: str | None = None,
    mean_val: str | None = None,
    median_val: str | None = None,
    std_val: str | None = None,
) -> dict:
    return {
        "column": column,
        "value": value,
        "count": count,
        "pct": pct,
        "min": min_val,
        "max": max_val,
        "mean": mean_val,
        "median": median_val,
        "std": std_val,
    }


def _fmt(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, float):
        return f"{v:.4f}"
    return str(v)
