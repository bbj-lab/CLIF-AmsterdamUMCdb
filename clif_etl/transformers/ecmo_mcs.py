import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr, pick_first

NUMERIC_CLIF_COLUMNS = ["flow", "device_rate", "sweep", "fdO2"]

ECMO_MCS_COLUMNS = [
    "hospitalization_id",
    "recorded_dttm",
    "device_name",
    "device_category",
    "mcs_group",
    "device_metric_name",
    "device_rate",
    "sweep",
    "flow",
    "fdO2",
]


class EcmoMcsTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "ecmo_mcs.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        group_map = raw["device_category_to_mcs_group"]

        # Step 1: Build ECMO numeric wide (flow, device_rate, sweep, fdO2)
        ecmo_wide = self._build_ecmo_wide(raw["numericitems"])

        # Step 2: Build ECMO type from listitems (device_category)
        ecmo_type = self._build_ecmo_type(raw["listitems"])

        # Step 3: Join ECMO wide + type on (admissionid, measuredat)
        ecmo = ecmo_wide.join(
            ecmo_type, on=["admissionid", "measuredat"], how="left"
        )

        # Fill device_category for ECMO rows without a type entry
        ecmo = ecmo.with_columns(
            pl.col("device_category").fill_null("VA_ECMO"),
            pl.col("device_name").fill_null("ECMO"),
        )

        # Step 4: Build IABP rows from processitems
        iabp = self._build_iabp(raw["processitems"])

        # Step 5: Union ECMO + IABP
        # Add missing numeric columns to IABP (all null)
        for col in NUMERIC_CLIF_COLUMNS:
            if col not in iabp.collect_schema().names():
                iabp = iabp.with_columns(pl.lit(None).cast(pl.Float64).alias(col))

        # Align columns before concat
        shared_cols = ["admissionid", "measuredat", "device_name", "device_category"] + NUMERIC_CLIF_COLUMNS
        ecmo_aligned = ecmo.select(shared_cols)
        iabp_aligned = iabp.select(shared_cols)

        result = pl.concat([ecmo_aligned, iabp_aligned], how="vertical_relaxed")

        # Step 6: Derive mcs_group from device_category
        cat_keys = list(group_map.keys())
        cat_vals = [group_map[k] for k in cat_keys]
        result = result.with_columns(
            pl.col("device_category")
            .replace(cat_keys, cat_vals, default=None)
            .alias("mcs_group")
        )

        # Step 7: Join admission lookup for hospitalization_id + _epoch_yeargroup
        result = result.join(
            self._admission_lookup(), on="admissionid", how="inner"
        )

        # Step 8: Build final CLIF columns
        ts_config = self.config.timestamp
        result = result.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            build_timestamp_expr("measuredat", ts_config).alias("recorded_dttm"),
            pl.lit(None).cast(pl.Utf8).alias("device_metric_name"),
        )

        return result.select(*ECMO_MCS_COLUMNS)

    def _build_ecmo_wide(self, ni_config: dict) -> pl.LazyFrame:
        """Pivot ECMO numeric items from long to wide format."""
        items = ni_config["items"]
        item_ids = [e["itemid"] for e in items]

        # _priority is the item's position in the YAML list (earliest-listed wins)
        mapping_df = pl.DataFrame(
            {
                "itemid": [e["itemid"] for e in items],
                "clif_column": [e["clif_column"] for e in items],
                "conversion_factor": [
                    float(e.get("conversion_factor", 1.0)) for e in items
                ],
                "_priority": list(range(len(items))),
            }
        ).lazy()

        source_path = self.config.input_path / ni_config["source_table"]
        lf = (
            pl.scan_csv(
                source_path, infer_schema_length=10000, encoding="utf8-lossy"
            )
            .filter(pl.col("itemid").is_in(item_ids))
            .select("admissionid", "itemid", ni_config["timestamp_column"], "value")
        )

        ts_col = ni_config["timestamp_column"]
        if ts_col != "measuredat":
            lf = lf.rename({ts_col: "measuredat"})

        lf = lf.join(mapping_df, on="itemid", how="inner")
        lf = lf.with_columns(
            (pl.col("value").cast(pl.Float64) * pl.col("conversion_factor")).alias(
                "converted_value"
            )
        )

        # One value per CLIF column, chosen as in respiratory_support (CHANGES.md fixes 3
        # and 21): skip nulls, prefer the earliest-listed item, and break ties between
        # duplicate rows of the same item by taking the lowest value.
        agg_exprs = []
        for col in NUMERIC_CLIF_COLUMNS:
            candidate = (pl.col("clif_column") == col) & pl.col("converted_value").is_not_null()
            best_priority = pl.col("_priority").filter(candidate).min()
            agg_exprs.append(
                pl.col("converted_value")
                .filter(candidate & (pl.col("_priority") == best_priority))
                .min()
                .alias(col)
            )

        return lf.group_by("admissionid", "measuredat").agg(agg_exprs)

    def _build_ecmo_type(self, li_config: dict) -> pl.LazyFrame:
        """Extract ECMO device type/category from listitems."""
        type_itemid = li_config["ecmo_type_itemid"]
        type_map = li_config["type_map"]

        source_path = self.config.input_path / li_config["source_table"]
        lf = (
            pl.scan_csv(
                source_path, infer_schema_length=10000, encoding="utf8-lossy"
            )
            .filter(pl.col("itemid") == type_itemid)
            .select("admissionid", "measuredat", "value")
        )

        type_keys = list(type_map.keys())
        type_vals = [type_map[k] for k in type_keys]
        lf = lf.with_columns(
            pl.col("value")
            .str.strip_chars()
            .replace(type_keys, type_vals, default=None)
            .alias("device_category"),
            pl.col("value").str.strip_chars().alias("device_name"),
        )

        # One type per (admissionid, measuredat). Repeated records all agree in the data,
        # but pick by name anyway so the result never depends on row order (fix 21).
        return pick_first(
            lf.select("admissionid", "measuredat", "device_category", "device_name"),
            ["admissionid", "measuredat"],
            ["device_name"],
            [False],
        )

    def _build_iabp(self, pi_config: dict) -> pl.LazyFrame:
        """Build IABP presence rows from processitems intervals."""
        iabp_itemids = pi_config["iabp_itemids"]
        source_path = self.config.input_path / pi_config["source_table"]

        lf = (
            pl.scan_csv(
                source_path, infer_schema_length=10000, encoding="utf8-lossy"
            )
            .filter(pl.col("itemid").is_in(iabp_itemids))
            .select(
                "admissionid",
                pl.col("start").alias("measuredat"),
                pl.col("item").alias("device_name"),
                pl.col("itemid")
                .replace_strict(iabp_itemids, list(range(len(iabp_itemids))), return_dtype=pl.Int64)
                .alias("_priority"),
            )
            .with_columns(
                pl.lit("IABP").alias("device_category"),
            )
        )

        # One row per (admissionid, start). Both IABP items can start at the same time,
        # so the item listed first in iabp_itemids wins (CHANGES.md fix 21).
        lf = pick_first(
            lf, ["admissionid", "measuredat"], ["_priority"], [False]
        ).drop("_priority")

        return lf
