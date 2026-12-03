import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr

PROCEDURES_COLUMNS = [
    "hospitalization_id",
    "procedure_billed_dttm",
    "procedure_code",
    "procedure_code_format",
    "procedure_name",
    "performing_provider_id",
]


class PatientProceduresTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "patient_procedures.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        amstel_config = raw["amstel_mapping"]

        # Load AMSTEL mapping of procedure items to OMOP concepts (small, 478 rows)
        amstel_path = self.config.mappings_path.parent / amstel_config["path"]
        amstel_df = pl.read_csv(str(amstel_path), infer_schema_length=1000)

        # Filter to Procedure domain, exclude unmapped (conceptId=0)
        domain_filter = amstel_config.get("domain_filter", "Procedure")
        amstel_df = amstel_df.filter(
            (pl.col(amstel_config["concept_id_column"]) != 0)
            & (pl.col(amstel_config["domain_id_column"]) == domain_filter)
        ).select(
            pl.col(amstel_config["source_code_column"]).cast(pl.Int64).alias("itemid"),
            pl.col(amstel_config["concept_id_column"])
            .cast(pl.Int64)
            .alias("concept_id"),
            pl.col(amstel_config["concept_name_column"]).alias("procedure_name"),
        )

        # AMSTEL gives OMOP concept_ids, not codes: look up each concept's code and
        # vocabulary in the crosswalk built by scripts/build_procedure_codes.py
        codes_config = raw["procedure_codes"]
        codes_path = self.config.mappings_path.parent / codes_config["path"]
        codes_df = pl.read_csv(
            str(codes_path), schema_overrides={codes_config["code_column"]: pl.Utf8}
        ).select(
            pl.col(codes_config["concept_id_column"])
            .cast(pl.Int64)
            .alias("concept_id"),
            pl.col(codes_config["code_column"]).alias("procedure_code"),
            pl.col(codes_config["vocabulary_column"])
            .replace_strict(
                codes_config["format_map"], default=None, return_dtype=pl.Utf8
            )
            .alias("procedure_code_format"),
        )
        if codes_df["concept_id"].is_duplicated().any():
            raise ValueError(f"Duplicate concept_id in {codes_path}")
        amstel_df = amstel_df.join(codes_df, on="concept_id", how="left")
        unresolved = amstel_df.filter(
            pl.col("procedure_code").is_null()
            | pl.col("procedure_code_format").is_null()
        )
        if unresolved.height:
            raise ValueError(
                f"OMOP concepts {sorted(unresolved['concept_id'].unique().to_list())} "
                f"have no code in {codes_path}, or a vocabulary missing from "
                "format_map; rebuild it with scripts/build_procedure_codes.py"
            )
        amstel_lf = amstel_df.drop("concept_id").lazy()

        # Get mapped itemids for early filtering
        mapped_itemids = amstel_df["itemid"].unique().to_list()

        # Scan procedureorderitems.csv lazily, filter to mapped items
        source_path = self.config.input_path / raw["source"]["table"]
        lf = (
            pl.scan_csv(source_path, infer_schema_length=10000, encoding="utf8-lossy")
            .filter(pl.col("itemid").is_in(mapped_itemids))
            .select("admissionid", "itemid", "registeredat", "registeredby")
        )

        # Join admission lookup for patientid + _epoch_yeargroup
        lf = lf.join(self._admission_lookup(), on="admissionid", how="inner")

        # Join AMSTEL mapping (one-to-many: some items map to two concepts)
        lf = lf.join(amstel_lf, on="itemid", how="inner")

        # Build CLIF columns
        ts_config = self.config.timestamp
        lf = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            build_timestamp_expr("registeredat", ts_config).alias(
                "procedure_billed_dttm"
            ),
            pl.col("registeredby").cast(pl.Utf8).alias("performing_provider_id"),
        )

        return lf.select(*PROCEDURES_COLUMNS)
