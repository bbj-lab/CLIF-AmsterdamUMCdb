import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr

LABS_COLUMNS = [
    "hospitalization_id",
    "patient_id",
    "lab_order_dttm",
    "lab_collect_dttm",
    "lab_result_dttm",
    "lab_order_category",
    "lab_category",
    "lab_name",
    "lab_value",
    "lab_value_numeric",
    "reference_unit",
]


class LabsTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "labs.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        ni_config = raw.get("numericitems")
        if not ni_config:
            return pl.LazyFrame(
                schema={c: pl.Utf8 for c in LABS_COLUMNS}
                | {"lab_value_numeric": pl.Float64}
            )

        source_table = ni_config["source_table"]
        ts_col = ni_config["timestamp_column"]
        items = ni_config["items"]

        item_ids = [entry["itemid"] for entry in items]

        # Small mapping DataFrame — joined for category, unit, conversion
        mapping_df = pl.DataFrame(
            {
                "itemid": [entry["itemid"] for entry in items],
                "lab_category": [entry["lab_category"] for entry in items],
                "lab_order_category": [entry["lab_order_category"] for entry in items],
                "reference_unit": [entry["reference_unit"] for entry in items],
                "conversion_factor": [
                    float(entry.get("conversion_factor", 1.0)) for entry in items
                ],
                "lab_name": [
                    f"{entry['itemid']}: {entry['item']}" for entry in items
                ],
            }
        ).lazy()

        # Scan numericitems lazily, filter and prune early
        source_path = self.config.input_path / source_table
        lf = (
            pl.scan_csv(source_path, infer_schema_length=10000, encoding="utf8-lossy")
            .filter(pl.col("itemid").is_in(item_ids))
            .select("admissionid", "itemid", ts_col, "value")
        )

        # Join admission lookup for patientid + _epoch_yeargroup
        lf = lf.join(self._admission_lookup(), on="admissionid", how="inner")

        # Join item mapping for lab_category, conversion_factor, etc.
        lf = lf.join(mapping_df, on="itemid", how="inner")

        # Build CLIF columns with unit conversion
        ts_config = self.config.timestamp
        ts_expr = build_timestamp_expr(ts_col, ts_config)

        lf = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            pl.col("patientid").cast(pl.Utf8).alias("patient_id"),
            ts_expr.alias("lab_result_dttm"),
            ts_expr.alias("lab_order_dttm"),
            ts_expr.alias("lab_collect_dttm"),
            (pl.col("value").cast(pl.Float64) * pl.col("conversion_factor")).alias(
                "lab_value_numeric"
            ),
        )

        # lab_value = string representation of converted numeric value
        lf = lf.with_columns(
            pl.col("lab_value_numeric").cast(pl.Utf8).alias("lab_value"),
        )

        return lf.filter(pl.col("lab_value_numeric").is_not_null()).select(
            *LABS_COLUMNS
        )
