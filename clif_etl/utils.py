from datetime import datetime

import polars as pl

from clif_etl.config import RangeConfig, TimestampConfig


def build_range_expr(col_name: str, config: RangeConfig) -> pl.Expr:
    """Build a Polars expression that parses Amsterdam range strings into floats.

    Handles:
      "60-69"  → midpoint=64.5, lower=60, upper=69
      "80+"    → midpoint=80+add, lower=80, upper=None
      "59-"    → midpoint=59-sub, lower=None, upper=59
      "" / null → None
    """
    col = pl.col(col_name).cast(pl.Utf8).str.strip_chars()

    # Extract numbers from standard range "NN-NN"
    low_standard = col.str.extract(r"^(\d+)-(\d+)$", 1).cast(pl.Float64)
    high_standard = col.str.extract(r"^(\d+)-(\d+)$", 2).cast(pl.Float64)

    # Open high "NN+"
    low_open_high = col.str.extract(r"^(\d+)\+$", 1).cast(pl.Float64)

    # Open low "NN-" (number followed by dash, no second number)
    high_open_low = col.str.extract(r"^(\d+)-$", 1).cast(pl.Float64)

    is_standard = col.str.contains(r"^\d+-\d+$")
    is_open_high = col.str.contains(r"^\d+\+$")
    is_open_low = col.str.contains(r"^\d+-$")

    if config.strategy == "midpoint":
        return (
            pl.when(is_standard)
            .then((low_standard + high_standard) / 2.0)
            .when(is_open_high)
            .then(low_open_high)
            .when(is_open_low)
            .then(high_open_low)
            .otherwise(pl.lit(None, dtype=pl.Float64))
        )
    elif config.strategy == "lower_bound":
        return (
            pl.when(is_standard)
            .then(low_standard)
            .when(is_open_high)
            .then(low_open_high)
            .when(is_open_low)
            .then(pl.lit(None, dtype=pl.Float64))
            .otherwise(pl.lit(None, dtype=pl.Float64))
        )
    elif config.strategy == "upper_bound":
        return (
            pl.when(is_standard)
            .then(high_standard)
            .when(is_open_high)
            .then(pl.lit(None, dtype=pl.Float64))
            .when(is_open_low)
            .then(high_open_low)
            .otherwise(pl.lit(None, dtype=pl.Float64))
        )
    else:  # "null"
        return pl.lit(None, dtype=pl.Float64)


def build_timestamp_expr(
    col_name: str, config: TimestampConfig, yeargroup_col: str = "_epoch_yeargroup"
) -> pl.Expr:
    """Convert relative ms timestamp to datetime using yeargroup-anchored epochs.

    ALL AmsterdamUMCdb timestamps across ALL tables are GLOBAL — milliseconds
    since the patient's FIRST ICU admission (admittedat=0). This applies to:
      - admissions: admittedat, dischargedat, dateofdeath
      - numericitems/listitems/freetextitems: measuredat, registeredat, updatedat
      - drugitems: start, stop
      - processitems: start, stop

    Negative values are valid (pre-admission measurements, e.g., labs drawn
    before the first ICU admission).

    The epoch is anchored to the patient's FIRST admission yeargroup (joined as
    _epoch_yeargroup by BaseTransformer.scan_source):
      "2003-2009" → 2003-01-01, "2010-2016" → 2010-01-01

    For ANY timestamp column in ANY table, the formula is simply:
      epoch + duration(milliseconds=column_value)
    No need to add admittedat — the values already include the full offset.
    """
    ms = pl.duration(milliseconds=pl.col(col_name).cast(pl.Int64))
    fallback = datetime.fromisoformat(config.fallback_epoch)

    # Build when/then chain for each yeargroup → epoch
    expr = None
    for yeargroup, epoch_str in config.epoch_map.items():
        epoch = datetime.fromisoformat(epoch_str)
        branch = pl.when(pl.col(yeargroup_col) == yeargroup).then(pl.lit(epoch) + ms)
        expr = (
            branch
            if expr is None
            else expr.when(pl.col(yeargroup_col) == yeargroup).then(pl.lit(epoch) + ms)
        )

    if expr is None:
        return pl.lit(fallback) + ms

    return expr.otherwise(pl.lit(fallback) + ms)


def pick_first(
    lf: pl.LazyFrame, key: list[str], order_by: list[str], descending: list[bool]
) -> pl.LazyFrame:
    """Keep one row per `key`: the first row when sorted by `order_by` (nulls last).

    Use this instead of `unique(subset=key, keep="first")` or `.first()`, which keep
    whichever row Polars happens to see first. The streaming engine does not fix that
    order, so the choice can change from run to run. `order_by` must separate every pair
    of rows that differ in the columns used later; then the result never depends on
    input order. See CHANGES.md, fixes 18-21.
    """
    return lf.group_by(key).agg(
        pl.all().sort_by(order_by, descending=descending, nulls_last=True).first()
    )
