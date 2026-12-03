import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer

DIAGNOSIS_COLUMNS = [
    "hospitalization_id",
    "diagnosis_code",
    "diagnosis_code_format",
    "diagnosis_name",
    "diagnosis_primary",
    "poa_present",
]


class HospitalDiagnosisTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "hospital_diagnosis.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        diag_config = raw["diagnosis_items"]
        item_ids = diag_config["level2_itemids"]
        nice_ids = diag_config["nice_itemids"]

        # Scan listitems.csv lazily with encoding fix, filter early
        source_path = self.config.input_path / diag_config["source_table"]
        lf = (
            pl.scan_csv(source_path, infer_schema_length=10000, encoding="utf8-lossy")
            .filter(pl.col("itemid").is_in(item_ids))
            .select(
                "admissionid",
                "itemid",
                "valueid",
                "value",
                "item",
                "updatedat",
                "measuredat",
            )
        )

        # Join admission lookup for hospitalization_id
        lf = lf.join(self._admission_lookup(), on="admissionid", how="inner")

        # Build diagnosis_name:
        #   NICE items (18669/18671): value = "Group - Diagnosis" → part after " - "
        #   Others: use value directly
        lf = lf.with_columns(
            pl.when(pl.col("itemid").is_in(nice_ids))
            .then(
                pl.when(pl.col("value").str.contains(" - "))
                .then(pl.col("value").str.splitn(" - ", 2).struct.field("field_1"))
                .otherwise(pl.col("value"))
            )
            .otherwise(pl.col("value"))
            .alias("diagnosis_name")
        )

        # Build diagnosis_code as "itemid-valueid" (AMSTEL source_concept_id format)
        lf = lf.with_columns(
            (
                pl.col("itemid").cast(pl.Utf8)
                + pl.lit("-")
                + pl.col("valueid").cast(pl.Utf8)
            ).alias("diagnosis_code")
        )

        # Assign priority score per diagnosis system
        # NICE APACHEIV=6, NICE APACHEII=5, APACHE IV=4, APACHE II=3,
        # Legacy ICU=2, Legacy MCU=1
        priority_expr = (
            pl.when(pl.col("itemid") == 18671)
            .then(pl.lit(6))
            .when(pl.col("itemid") == 18669)
            .then(pl.lit(5))
            .when(pl.col("itemid").is_between(16998, 17017))
            .then(pl.lit(4))
            .when(pl.col("itemid").is_between(18589, 18602))
            .then(pl.lit(3))
            .when(pl.col("itemid").is_between(13116, 13145))
            .then(pl.lit(2))
            .when(pl.col("itemid").is_between(16642, 16673))
            .then(pl.lit(1))
            .otherwise(pl.lit(0))
        )
        lf = lf.with_columns(priority_expr.alias("_priority"))

        # Rank diagnoses per admission: highest priority first, then recency
        # Sort then assign row number per group (Polars ROW_NUMBER equivalent)
        lf = lf.sort(
            [
                "admissionid",
                "_priority",
                "updatedat",
                "measuredat",
                "valueid",
                "itemid",
            ],
            descending=[False, True, True, True, False, False],
        )
        lf = lf.with_columns(
            pl.cum_count("admissionid").over("admissionid").alias("_rownum")
        )

        # diagnosis_primary = 1 for the top-ranked diagnosis per admission
        lf = lf.with_columns(
            pl.when(pl.col("_rownum") == 1)
            .then(pl.lit(1))
            .otherwise(pl.lit(0))
            .cast(pl.Int64)
            .alias("diagnosis_primary")
        )

        # Static columns
        lf = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            pl.lit("AMSTERDAM_APACHE").alias("diagnosis_code_format"),
            pl.lit(1).cast(pl.Int64).alias("poa_present"),
        )

        return lf.select(*DIAGNOSIS_COLUMNS)
