import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr

CODE_STATUS_COLUMNS = [
    "patient_id",
    "start_dttm",
    "code_status_name",
    "code_status_category",
]


class CodeStatusTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "code_status.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        li_config = raw["listitems"]
        itemid = li_config["code_status_itemid"]
        value_map = li_config["value_map"]
        name_map = li_config["name_map"]

        source_path = self.config.input_path / li_config["source_table"]
        lf = (
            pl.scan_csv(
                source_path, infer_schema_length=10000, encoding="utf8-lossy"
            )
            .filter(pl.col("itemid") == itemid)
            .select("admissionid", "value", "measuredat")
        )

        # Map value → code_status_category and code_status_name
        val_keys = list(value_map.keys())
        val_vals = [value_map[k] for k in val_keys]
        name_keys = list(name_map.keys())
        name_vals = [name_map[k] for k in name_keys]

        lf = lf.with_columns(
            pl.col("value")
            .str.strip_chars()
            .replace(val_keys, val_vals, default="Other")
            .alias("code_status_category"),
            pl.col("value")
            .str.strip_chars()
            .replace(name_keys, name_vals, default=None)
            .alias("code_status_name"),
        )

        # Join admission lookup for patientid + _epoch_yeargroup
        # code_status uses patient_id (not hospitalization_id)
        lf = lf.join(
            self._admission_lookup(), on="admissionid", how="inner"
        )

        # Build final columns
        ts_config = self.config.timestamp
        lf = lf.with_columns(
            pl.col("patientid").cast(pl.Utf8).alias("patient_id"),
            build_timestamp_expr("measuredat", ts_config).alias("start_dttm"),
        )

        return lf.select(*CODE_STATUS_COLUMNS)
