import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr

NUMERIC_CLIF_COLUMNS = [
    "blood_flow_rate",
    "pre_filter_replacement_fluid_rate",
    "post_filter_replacement_fluid_rate",
    "dialysate_flow_rate",
    "ultrafiltration_out",
]

CRRT_COLUMNS = [
    "hospitalization_id",
    "device_id",
    "recorded_dttm",
    "crrt_mode_name",
    "crrt_mode_category",
    "dialysis_machine_name",
    "blood_flow_rate",
    "pre_filter_replacement_fluid_rate",
    "post_filter_replacement_fluid_rate",
    "dialysate_flow_rate",
    "ultrafiltration_out",
]


class CrrtTherapyTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "crrt_therapy.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        # Step 1: Pivot numeric parameters from long → wide
        numeric_wide = self._build_numeric_wide(raw["numericitems"])

        # Step 2: Derive dialysis machine name from which itemids contributed
        mft_itemids = raw["machine_name"]["mft_itemids"]
        mft_name = raw["machine_name"]["mft_name"]
        numeric_wide = self._add_machine_name(
            numeric_wide, raw["numericitems"], mft_itemids, mft_name
        )

        # Step 3: Add crrt_mode (always cvvh for Amsterdam)
        mode_config = raw["crrt_mode"]
        result = numeric_wide.with_columns(
            pl.lit(mode_config["default_category"]).alias("crrt_mode_category"),
            pl.lit(mode_config["default_name"]).alias("crrt_mode_name"),
            pl.lit(None).cast(pl.Utf8).alias("device_id"),
            pl.lit(None).cast(pl.Float64).alias("dialysate_flow_rate"),
        )

        # Step 4: Join admission lookup for hospitalization_id + _epoch_yeargroup
        result = result.join(
            self._admission_lookup(), on="admissionid", how="inner"
        )

        # Step 5: Build final CLIF columns
        ts_config = self.config.timestamp
        result = result.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            build_timestamp_expr("measuredat", ts_config).alias("recorded_dttm"),
        )

        # Fill missing columns with null
        for col in CRRT_COLUMNS:
            if col not in result.collect_schema().names():
                result = result.with_columns(pl.lit(None).alias(col))

        return result.select(*CRRT_COLUMNS)

    def _build_numeric_wide(self, ni_config: dict) -> pl.LazyFrame:
        """Scan numericitems, filter CRRT items, pivot long → wide."""
        items = ni_config["items"]
        item_ids = [e["itemid"] for e in items]

        mapping_df = pl.DataFrame(
            {
                "itemid": [e["itemid"] for e in items],
                "clif_column": [e["clif_column"] for e in items],
                "conversion_factor": [
                    float(e.get("conversion_factor", 1.0)) for e in items
                ],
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

        # Pivot: group by (admissionid, measuredat), conditional first() per column
        agg_exprs = [
            pl.col("converted_value")
            .filter(pl.col("clif_column") == col)
            .first()
            .alias(col)
            for col in NUMERIC_CLIF_COLUMNS
            if col != "dialysate_flow_rate"  # not in source data
        ]

        return lf.group_by("admissionid", "measuredat").agg(agg_exprs)

    def _add_machine_name(
        self,
        wide_lf: pl.LazyFrame,
        ni_config: dict,
        mft_itemids: list[int],
        mft_name: str,
    ) -> pl.LazyFrame:
        """Determine dialysis machine name based on which itemids contributed."""
        items = ni_config["items"]
        item_ids = [e["itemid"] for e in items]

        source_path = self.config.input_path / ni_config["source_table"]
        # Build a lookup: for each (admissionid, measuredat), was any MFT item present?
        mft_flag = (
            pl.scan_csv(
                source_path, infer_schema_length=10000, encoding="utf8-lossy"
            )
            .filter(pl.col("itemid").is_in(item_ids))
            .select("admissionid", "measuredat", "itemid")
            .with_columns(
                pl.col("itemid").is_in(mft_itemids).alias("_is_mft")
            )
            .group_by("admissionid", "measuredat")
            .agg(pl.col("_is_mft").any().alias("_has_mft"))
        )

        wide_lf = wide_lf.join(mft_flag, on=["admissionid", "measuredat"], how="left")
        wide_lf = wide_lf.with_columns(
            pl.when(pl.col("_has_mft") == True)
            .then(pl.lit(mft_name))
            .otherwise(pl.lit(None))
            .alias("dialysis_machine_name")
        ).drop("_has_mft")

        return wide_lf
