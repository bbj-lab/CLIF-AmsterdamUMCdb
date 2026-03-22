import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_range_expr, build_timestamp_expr

VITALS_COLUMNS = [
    "hospitalization_id",
    "patient_id",
    "recorded_dttm",
    "vital_category",
    "vital_name",
    "vital_value",
    "meas_site_name",
]

VITALS_SCHEMA = {
    "hospitalization_id": pl.Utf8,
    "patient_id": pl.Utf8,
    "recorded_dttm": pl.Datetime("us"),
    "vital_category": pl.Utf8,
    "vital_name": pl.Utf8,
    "vital_value": pl.Float64,
    "meas_site_name": pl.Utf8,
}


class VitalsTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "vitals.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        frames: list[pl.LazyFrame] = []

        # Part 1: Weight/height from admissions (existing logic)
        frames.extend(self._transform_admissions_vitals(raw))

        # Part 2: Continuous vitals from numericitems
        ni_config = raw.get("numericitems")
        if ni_config:
            frames.append(self._transform_numericitems(ni_config))

        if not frames:
            return pl.LazyFrame(schema=VITALS_SCHEMA)

        return pl.concat(frames)

    def _transform_admissions_vitals(self, raw: dict) -> list[pl.LazyFrame]:
        """Extract weight_kg and height_cm from admissions.csv range columns."""
        unpivot_specs = raw.get("unpivot", [])
        if not unpivot_specs:
            return []

        lf = self.scan_source()
        ts_config = self.config.timestamp

        base = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            pl.col("patientid").cast(pl.Utf8).alias("patient_id"),
            build_timestamp_expr("admittedat", ts_config).alias("recorded_dttm"),
        )

        frames = []
        for spec in unpivot_specs:
            vital_cat = spec["vital_category"]
            value_col = spec["value_column"]
            range_key = spec["range_config_key"]
            source_col = spec["source_column"]
            source_map = spec.get("source_value_map", {})
            source_default = spec.get("source_default", "unknown")

            range_config = self.config.range_handling[range_key]

            vital_lf = (
                base.with_columns(
                    pl.lit(vital_cat).alias("vital_category"),
                    pl.col(value_col).cast(pl.Utf8).fill_null("").alias("vital_name"),
                    build_range_expr(value_col, range_config).alias("vital_value"),
                    pl.col(source_col)
                    .cast(pl.Utf8)
                    .fill_null("")
                    .replace(source_map, default=source_default)
                    .alias("meas_site_name"),
                )
                .filter(pl.col("vital_value").is_not_null())
                .select(*VITALS_COLUMNS)
            )
            frames.append(vital_lf)

        return frames

    def _transform_numericitems(self, ni_config: dict) -> pl.LazyFrame:
        """Extract continuous vital signs from numericitems.csv.

        Optimised for 75GB: filter by itemid early, select minimal columns,
        join with small lookup DataFrames, stay lazy for streaming collection.
        """
        source_table = ni_config["source_table"]
        ts_col = ni_config["timestamp_column"]
        items = ni_config["items"]

        item_ids = [entry["itemid"] for entry in items]

        # Small mapping DataFrame (25 rows) — joined instead of .replace()
        mapping_df = pl.DataFrame(
            {
                "itemid": [entry["itemid"] for entry in items],
                "vital_category": [entry["vital_category"] for entry in items],
                "meas_site_name": [entry["meas_site_name"] for entry in items],
                "vital_name": [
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

        # Join item mapping for vital_category, vital_name, meas_site_name
        lf = lf.join(mapping_df, on="itemid", how="inner")

        # Build CLIF columns
        ts_config = self.config.timestamp
        lf = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            pl.col("patientid").cast(pl.Utf8).alias("patient_id"),
            build_timestamp_expr(ts_col, ts_config).alias("recorded_dttm"),
            pl.col("value").cast(pl.Float64).alias("vital_value"),
        )

        return lf.filter(pl.col("vital_value").is_not_null()).select(*VITALS_COLUMNS)
