import polars as pl

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_range_expr, build_timestamp_expr


class HospitalizationTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        lf = self.scan_source()

        # IDs
        lf = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            pl.col("patientid").cast(pl.Utf8).alias("patient_id"),
        )

        # Timestamps (yeargroup-anchored)
        ts_config = self.config.timestamp
        lf = lf.with_columns(
            build_timestamp_expr("admittedat", ts_config).alias("admission_dttm"),
            build_timestamp_expr("dischargedat", ts_config).alias("discharge_dttm"),
        )

        # Age from range
        age_config = self.config.range_handling["age"]
        lf = lf.with_columns(
            build_range_expr("agegroup", age_config).alias("age_at_admission"),
        )

        # Discharge category + discharge_name
        discharge_spec = self.mapping.columns["discharge_category"]
        discharge_map = discharge_spec.value_map or {}
        discharge_default = discharge_spec.default or "Other"
        discharge_name_map = discharge_spec.name_map or {}
        discharge_name_default = discharge_spec.name_default or ""

        lf = lf.with_columns(
            pl.col("destination").cast(pl.Utf8).fill_null("").alias("_dest_str"),
        )
        lf = lf.with_columns(
            pl.col("_dest_str")
            .replace(discharge_map, default=discharge_default)
            .alias("discharge_category"),
            pl.col("_dest_str")
            .replace(discharge_name_map, default=discharge_name_default)
            .alias("discharge_name"),
        )

        # Admission type + admission_type_name
        lf = self._derive_admission_type(lf)

        return lf.select(
            "hospitalization_id",
            "patient_id",
            "admission_dttm",
            "discharge_dttm",
            "age_at_admission",
            "admission_type_category",
            "admission_type_name",
            "discharge_category",
            "discharge_name",
        )

    def _derive_admission_type(self, lf: pl.LazyFrame) -> pl.LazyFrame:
        """Priority-ordered rule chain for admission_type_category."""
        lf = lf.with_columns(
            pl.col("origin").cast(pl.Utf8).fill_null("").alias("_origin"),
            pl.col("urgency").cast(pl.Int32).alias("_urgency"),
        )

        # Build admission_type_name: "Planned | {origin}" or "Unplanned | {origin}"
        lf = lf.with_columns(
            (
                pl.when(pl.col("_urgency") == 1)
                .then(pl.lit("Unplanned | ") + pl.col("_origin"))
                .otherwise(pl.lit("Planned | ") + pl.col("_origin"))
            ).alias("admission_type_name"),
        )

        expr = (
            # Unplanned + ED (any hospital)
            pl.when(
                (pl.col("_urgency") == 1)
                & pl.col("_origin").str.contains("Eerste Hulp")
            )
            .then(pl.lit("ed"))
            # Unplanned + other hospital (non-ED)
            .when(
                (pl.col("_urgency") == 1)
                & pl.col("_origin").str.contains("ander ziekenhuis")
                & ~pl.col("_origin").str.contains("Eerste Hulp")
            )
            .then(pl.lit("osh"))
            # Unplanned + same hospital (non-ED)
            .when(
                (pl.col("_urgency") == 1)
                & pl.col("_origin").str.contains("zelfde ziekenhuis")
                & ~pl.col("_origin").str.contains("Eerste Hulp")
            )
            .then(pl.lit("direct"))
            # Unplanned + Home
            .when((pl.col("_urgency") == 1) & (pl.col("_origin") == "Huis"))
            .then(pl.lit("ed"))
            # Unplanned + empty origin -> ed (per user)
            .when((pl.col("_urgency") == 1) & (pl.col("_origin") == ""))
            .then(pl.lit("ed"))
            # Unplanned + anything else
            .when(pl.col("_urgency") == 1)
            .then(pl.lit("other"))
            # Planned + same hospital
            .when(
                (pl.col("_urgency") == 0)
                & pl.col("_origin").str.contains("zelfde ziekenhuis")
            )
            .then(pl.lit("direct"))
            # Planned + other hospital
            .when(
                (pl.col("_urgency") == 0)
                & pl.col("_origin").str.contains("ander ziekenhuis")
            )
            .then(pl.lit("osh"))
            # Planned + Home
            .when((pl.col("_urgency") == 0) & (pl.col("_origin") == "Huis"))
            .then(pl.lit("elective"))
            # Planned + empty origin -> elective
            .when((pl.col("_urgency") == 0) & (pl.col("_origin") == ""))
            .then(pl.lit("elective"))
            # Planned + anything else
            .when(pl.col("_urgency") == 0)
            .then(pl.lit("other"))
            # Catchall
            .otherwise(pl.lit("other"))
        )

        lf = lf.with_columns(expr.alias("admission_type_category"))
        return lf.drop("_origin", "_urgency", "_dest_str")
