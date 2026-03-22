from abc import ABC, abstractmethod

import polars as pl

from clif_etl.config import PipelineConfig
from clif_etl.mapping import TableMapping


class BaseTransformer(ABC):
    def __init__(self, config: PipelineConfig, mapping: TableMapping):
        self.config = config
        self.mapping = mapping

    @abstractmethod
    def transform(self) -> pl.LazyFrame:
        ...

    def scan_source(self) -> pl.LazyFrame:
        source_path = self.config.input_path / self.mapping.source_table
        lf = pl.scan_csv(source_path, infer_schema_length=10000)
        # All Amsterdam timestamps (admissions, numericitems, listitems, drugitems,
        # processitems, freetextitems) are GLOBAL: ms since the patient's first
        # admission. The epoch must come from admissioncount==1's yeargroup.
        # build_timestamp_expr() uses _epoch_yeargroup for all timestamp conversions.
        first_yg = (
            lf.filter(pl.col("admissioncount") == 1)
            .select(
                pl.col("patientid"),
                pl.col("admissionyeargroup").alias("_epoch_yeargroup"),
            )
        )
        return lf.join(first_yg, on="patientid", how="left", maintain_order="left")

    def _admission_lookup(self) -> pl.LazyFrame:
        """LazyFrame of admissionid → (patientid, _epoch_yeargroup).

        For tables keyed by admissionid (numericitems, drugitems, listitems,
        etc.) that lack patientid and yeargroup columns.
        """
        admissions_path = self.config.input_path / "admissions.csv"
        adm = pl.scan_csv(admissions_path, infer_schema_length=10000)
        first_yg = (
            adm.filter(pl.col("admissioncount") == 1)
            .select(
                pl.col("patientid"),
                pl.col("admissionyeargroup").alias("_epoch_yeargroup"),
            )
        )
        return (
            adm.join(first_yg, on="patientid", how="left", maintain_order="left")
            .select("admissionid", "patientid", "_epoch_yeargroup")
            .unique(subset=["admissionid"])
        )

    def write_output(self, df: pl.DataFrame, table_name: str) -> None:
        self.config.output_path.mkdir(parents=True, exist_ok=True)
        out = self.config.output_path / f"clif_{table_name}.parquet"
        df.write_parquet(out)
