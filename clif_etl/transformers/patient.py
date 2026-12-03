import polars as pl

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr


class PatientTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        lf = self.scan_source()

        # One row per patient: first admission only
        lf = lf.filter(pl.col("admissioncount") == 1)

        sex_map = self.mapping.columns["sex_category"].value_map or {}
        sex_default = self.mapping.columns["sex_category"].default or "Unknown"

        lf = lf.with_columns(
            pl.col("patientid").cast(pl.Utf8).alias("patient_id"),
            # Preserve raw source value as _name before mapping
            pl.col("gender").cast(pl.Utf8).fill_null("").alias("sex_name"),
            pl.col("gender")
            .cast(pl.Utf8)
            .fill_null("")
            .replace(sex_map, default=sex_default)
            .alias("sex_category"),
            pl.lit("Unknown").alias("race_category"),
            pl.lit("").alias("race_name"),
            pl.lit("Unknown").alias("ethnicity_category"),
            pl.lit("").alias("ethnicity_name"),
            # CLIF 2.1's language vocabulary spells unknown "Unknown or NA"
            pl.lit("Unknown or NA").alias("language_category"),
            pl.lit("").alias("language_name"),
            # Required by CLIF 2.1; AmsterdamUMCdb has only age groups, no birth date
            pl.lit(None, dtype=pl.Date).alias("birth_date"),
            build_timestamp_expr("dateofdeath", self.config.timestamp).alias(
                "death_dttm"
            ),
        )

        return lf.select(
            "patient_id",
            "sex_category",
            "sex_name",
            "race_category",
            "race_name",
            "ethnicity_category",
            "ethnicity_name",
            "language_category",
            "language_name",
            "birth_date",
            "death_dttm",
        )
