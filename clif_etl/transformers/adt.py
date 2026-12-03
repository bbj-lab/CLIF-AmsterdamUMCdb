import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr


class AdtTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        lf = self.scan_source()
        ts_config = self.config.timestamp

        # --- Part 1: ICU stay records ---
        location_spec = self.mapping.columns["location_category"]
        location_map = location_spec.value_map or {}
        location_default = location_spec.default or "other"

        icu_records = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            pl.col("patientid").cast(pl.Utf8).alias("patient_id"),
            build_timestamp_expr("admittedat", ts_config).alias("in_dttm"),
            build_timestamp_expr("dischargedat", ts_config).alias("out_dttm"),
            # location_name = raw source value
            pl.col("location").cast(pl.Utf8).alias("location_name"),
            pl.col("location")
            .cast(pl.Utf8)
            .replace(location_map, default=location_default)
            .alias("location_category"),
            pl.lit("academic").alias("hospital_type"),
        ).select(
            "hospitalization_id",
            "patient_id",
            "in_dttm",
            "out_dttm",
            "location_category",
            "location_name",
            "hospital_type",
        )
        # CLIF ETL guide, ADT step 4a: remove zero-duration stays (in_dttm == out_dttm).
        # Only ICU/MC episode records can qualify: destination records have a null out_dttm.
        # The hospitalization rows are kept (CHANGES.md, fix 23).
        icu_records = icu_records.filter(
            (pl.col("out_dttm") != pl.col("in_dttm")).fill_null(True)
        )

        # --- Part 2: Destination ward transfer records ---
        mapping_path = self.config.mappings_path / "adt.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)
        dest_adt_map = raw.get("destination_adt", {})
        dest_name_map = raw.get("destination_name_map", {})

        if not dest_adt_map:
            return self._add_site_columns(icu_records)

        dest_codes = list(dest_adt_map.keys())
        dest_locations = list(dest_adt_map.values())

        ward_records = (
            lf.with_columns(
                pl.col("destination").cast(pl.Utf8).fill_null("").alias("_dest"),
            )
            .filter(pl.col("_dest").is_in(dest_codes))
            .with_columns(
                pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
                pl.col("patientid").cast(pl.Utf8).alias("patient_id"),
                build_timestamp_expr("dischargedat", ts_config).alias("in_dttm"),
                pl.lit(None, dtype=pl.Datetime("us")).alias("out_dttm"),
                pl.col("_dest")
                .replace(dict(zip(dest_codes, dest_locations)), default="ward")
                .alias("location_category"),
                # location_name = human-readable destination description
                pl.col("_dest")
                .replace(dest_name_map, default="")
                .alias("location_name"),
                pl.lit("academic").alias("hospital_type"),
            )
            .select(
                "hospitalization_id",
                "patient_id",
                "in_dttm",
                "out_dttm",
                "location_category",
                "location_name",
                "hospital_type",
            )
        )

        return self._add_site_columns(pl.concat([icu_records, ward_records]))

    def _add_site_columns(self, lf: pl.LazyFrame) -> pl.LazyFrame:
        """Add CLIF 2.1's hospital_id (constant) and location_type (ICU rows only)."""
        hospital_id = self.mapping.columns["hospital_id"].constant_value
        icu_type = self.mapping.columns["location_type"].constant_value
        return lf.with_columns(
            pl.lit(hospital_id, dtype=pl.Utf8).alias("hospital_id"),
            pl.when(pl.col("location_category") == "icu")
            .then(pl.lit(icu_type, dtype=pl.Utf8))
            .otherwise(pl.lit(None, dtype=pl.Utf8))
            .alias("location_type"),
        ).select(
            "hospitalization_id",
            "patient_id",
            "hospital_id",
            "hospital_type",
            "in_dttm",
            "out_dttm",
            "location_category",
            "location_name",
            "location_type",
        )
