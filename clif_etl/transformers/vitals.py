import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_range_expr, build_timestamp_expr


class VitalsTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "vitals.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)
        unpivot_specs = raw.get("unpivot", [])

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
                    # vital_name = raw range string for provenance
                    pl.col(value_col).cast(pl.Utf8).fill_null("").alias("vital_name"),
                    build_range_expr(value_col, range_config).alias("vital_value"),
                    pl.col(source_col)
                    .cast(pl.Utf8)
                    .fill_null("")
                    .replace(source_map, default=source_default)
                    .alias("meas_site_name"),
                )
                .filter(pl.col("vital_value").is_not_null())
                .select(
                    "hospitalization_id",
                    "patient_id",
                    "recorded_dttm",
                    "vital_category",
                    "vital_name",
                    "vital_value",
                    "meas_site_name",
                )
            )
            frames.append(vital_lf)

        if not frames:
            return pl.LazyFrame(
                schema={
                    "hospitalization_id": pl.Utf8,
                    "patient_id": pl.Utf8,
                    "recorded_dttm": pl.Datetime("us"),
                    "vital_category": pl.Utf8,
                    "vital_name": pl.Utf8,
                    "vital_value": pl.Float64,
                    "meas_site_name": pl.Utf8,
                }
            )

        return pl.concat(frames)
