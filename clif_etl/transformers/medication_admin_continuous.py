import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr

MED_CONTINUOUS_COLUMNS = [
    "hospitalization_id",
    "admin_dttm",
    "med_order_id",
    "med_name",
    "med_category",
    "med_group",
    "med_route_name",
    "med_route_category",
    "med_dose",
    "med_dose_unit",
    "mar_action_name",
    "mar_action_category",
    "mar_action_group",
]


class MedicationAdminContinuousTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "medication_admin_continuous.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        di_config = raw["drugitems"]
        items = di_config["items"]
        item_ids = [e["itemid"] for e in items]
        action_map = di_config["action_map"]
        action_default = di_config["action_default"]
        route_map = di_config["route_map"]
        dose_unit_map = di_config.get("dose_unit_map", {})
        dose_rate_time_map = di_config.get("dose_rate_time_map", {})

        # Build mapping DataFrame
        mapping_df = pl.DataFrame(
            {
                "itemid": [e["itemid"] for e in items],
                "med_category": [e["med_category"] for e in items],
                "med_group": [e["med_group"] for e in items],
                "med_name": [f"{e['itemid']}: {e['item']}" for e in items],
            }
        ).lazy()

        # Scan drugitems.csv, filter early
        source_path = self.config.input_path / di_config["source_table"]
        lf = (
            pl.scan_csv(
                str(source_path), infer_schema_length=10000, encoding="utf8-lossy"
            )
            .filter(
                (pl.col("iscontinuous") == di_config["filter_iscontinuous"])
                & pl.col("itemid").is_in(item_ids)
            )
            .select(
                "admissionid",
                "orderid",
                "itemid",
                "ordercategoryid",
                "ordercategory",
                "action",
                di_config["timestamp_column"],
                "dose",
                "doseunit",
                "doserateperkg",
                "doserateunit",
            )
        )

        # Join admission lookup
        lf = lf.join(self._admission_lookup(), on="admissionid", how="inner")

        # Join item mapping
        lf = lf.join(mapping_df, on="itemid", how="inner")

        # Build action and route mappings
        act_keys = list(action_map.keys())
        act_cat_vals = [action_map[k]["mar_action_category"] for k in act_keys]
        act_grp_vals = [action_map[k]["mar_action_group"] for k in act_keys]

        route_keys = [int(k) for k in route_map.keys()]
        route_vals = list(route_map.values())

        # med_dose_unit: full dose-rate unit, e.g. "mcg/kg/min" or "mg/hr".
        # doseunit alone ("mg") would hide the per-kg and per-time parts of the rate.
        dose_unit = pl.col("doseunit").str.strip_chars()
        if dose_unit_map:
            dose_unit = dose_unit.replace(dose_unit_map)
        rate_time = pl.col("doserateunit").str.strip_chars()
        if dose_rate_time_map:
            rate_time = rate_time.replace(dose_rate_time_map)
        per_kg = (
            pl.when(pl.col("doserateperkg") == 1)
            .then(pl.lit("/kg"))
            .otherwise(pl.lit(""))
        )
        med_dose_unit = (
            pl.when(rate_time.is_not_null())
            .then(pl.concat_str([dose_unit, per_kg, pl.lit("/"), rate_time]))
            .otherwise(pl.concat_str([dose_unit, per_kg]))
        )

        # Build CLIF columns
        ts_config = self.config.timestamp
        lf = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            build_timestamp_expr(di_config["timestamp_column"], ts_config).alias(
                "admin_dttm"
            ),
            pl.col("orderid").cast(pl.Utf8).alias("med_order_id"),
            pl.col("ordercategory").alias("med_route_name"),
            pl.col("ordercategoryid")
            .replace(route_keys, route_vals, default=None)
            .alias("med_route_category"),
            pl.col("dose").cast(pl.Float64).alias("med_dose"),
            med_dose_unit.alias("med_dose_unit"),
            pl.col("action").alias("mar_action_name"),
            pl.col("action")
            .replace(
                act_keys, act_cat_vals, default=action_default["mar_action_category"]
            )
            .alias("mar_action_category"),
            pl.col("action")
            .replace(act_keys, act_grp_vals, default=action_default["mar_action_group"])
            .alias("mar_action_group"),
        )

        return lf.select(*MED_CONTINUOUS_COLUMNS)
