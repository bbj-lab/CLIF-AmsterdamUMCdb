import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr

OUTPUT_COLUMNS = [
    "hospitalization_id",
    "recorded_dttm",
    "output_name",
    "output_category",
    "output_group",
    "output_volume",
]


class OutputTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "output.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        ni_config = raw["numericitems"]
        items = ni_config["items"]
        item_ids = [e["itemid"] for e in items]

        # Build mapping DataFrame
        mapping_df = pl.DataFrame(
            {
                "itemid": [e["itemid"] for e in items],
                "output_name": [e["output_name"] for e in items],
                "output_category": [e["output_category"] for e in items],
                "output_group": [e["output_group"] for e in items],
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

        # Join mapping
        lf = lf.join(mapping_df, on="itemid", how="inner")

        # Output volume (ml). Keep zeros: a recorded 0 ml means no urine was produced
        # (e.g. anuria), which is different from a missing measurement.
        # Drop nulls and negative values.
        lf = lf.with_columns(
            pl.col("value").cast(pl.Float64).alias("output_volume")
        ).filter(pl.col("output_volume") >= 0)

        # Join admission lookup
        lf = lf.join(
            self._admission_lookup(), on="admissionid", how="inner"
        )

        # Build final columns
        ts_config = self.config.timestamp
        lf = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            build_timestamp_expr("measuredat", ts_config).alias("recorded_dttm"),
        )

        return lf.select(*OUTPUT_COLUMNS)
