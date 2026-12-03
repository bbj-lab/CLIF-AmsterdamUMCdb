import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr, pick_first

NUMERIC_CLIF_COLUMNS = [
    "fio2_set",
    "lpm_set",
    "tidal_volume_set",
    "resp_rate_set",
    "pressure_control_set",
    "pressure_support_set",
    "flow_rate_set",
    "peak_inspiratory_pressure_set",
    "inspiratory_time_set",
    "peep_set",
    "tidal_volume_obs",
    "resp_rate_obs",
    "plateau_pressure_obs",
    "peak_inspiratory_pressure_obs",
    "peep_obs",
    "minute_vent_obs",
    "mean_airway_pressure_obs",
]

RESP_COLUMNS = [
    "hospitalization_id",
    "recorded_dttm",
    "device_name",
    "device_category",
    "vent_brand_name",
    "mode_name",
    "mode_category",
    "tracheostomy",
    *NUMERIC_CLIF_COLUMNS,
]


class RespiratorySupportTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "respiratory_support.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        # Step 1: Pivot numeric parameters from long → wide
        numeric_wide = self._build_numeric_wide(raw["numericitems"])

        # Step 2: Build mode/device data from listitems
        modes_lf, o2_lf = self._build_mode_device(raw)

        # Step 3: Build tracheostomy intervals from processitems
        trach_df = self._build_tracheostomy(raw["processitems"])

        # Step 4: Join everything on (admissionid, measuredat)
        # Start with numeric pivot as the backbone
        result = numeric_wide

        # Left join mode data (modes share timestamps with numeric params)
        result = result.join(
            modes_lf, on=["admissionid", "measuredat"], how="full", coalesce=True
        )

        # Left join O2 device data (for non-vent patients)
        result = result.join(
            o2_lf, on=["admissionid", "measuredat"], how="full", coalesce=True
        )

        # Derive device_category from mode + O2 device rules
        result = self._derive_device_category(result, raw)

        # Join tracheostomy intervals
        result = self._join_tracheostomy(result, trach_df)

        # Join admission lookup for hospitalization_id + _epoch_yeargroup
        result = result.join(self._admission_lookup(), on="admissionid", how="inner")

        # Build final CLIF columns
        ts_config = self.config.timestamp
        result = result.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            build_timestamp_expr("measuredat", ts_config).alias("recorded_dttm"),
        )

        # Fill missing columns with null
        for col in RESP_COLUMNS:
            if col not in result.collect_schema().names():
                result = result.with_columns(pl.lit(None).alias(col))

        return result.select(*RESP_COLUMNS)

    def _build_numeric_wide(self, ni_config: dict) -> pl.LazyFrame:
        """Scan numericitems, filter respiratory items, pivot long → wide."""
        items = ni_config["items"]
        item_ids = [e["itemid"] for e in items]

        # Mapping DataFrame: itemid → clif_column + conversion_factor.
        # _priority is the item's position in the YAML list: when several items
        # feed the same CLIF column at the same timestamp, the earliest-listed wins.
        mapping_df = pl.DataFrame(
            {
                "itemid": [e["itemid"] for e in items],
                "clif_column": [e["clif_column"] for e in items],
                "conversion_factor": [
                    float(e.get("conversion_factor", 1.0)) for e in items
                ],
                "_priority": list(range(len(items))),
            }
        ).lazy()

        source_path = self.config.input_path / ni_config["source_table"]
        lf = (
            pl.scan_csv(source_path, infer_schema_length=10000, encoding="utf8-lossy")
            .filter(pl.col("itemid").is_in(item_ids))
            .select("admissionid", "itemid", ni_config["timestamp_column"], "value")
        )

        # Rename timestamp column to standard name
        ts_col = ni_config["timestamp_column"]
        if ts_col != "measuredat":
            lf = lf.rename({ts_col: "measuredat"})

        # Join mapping to get clif_column and conversion_factor
        lf = lf.join(mapping_df, on="itemid", how="inner")

        # Apply conversion and cast
        lf = lf.with_columns(
            (pl.col("value").cast(pl.Float64) * pl.col("conversion_factor")).alias(
                "converted_value"
            )
        )

        # Pivot: group by (admissionid, measuredat), one value per CLIF column.
        # Several items can feed one column at the same timestamp (e.g. Servo
        # expiratory vs inspiratory tidal volume), so pick deterministically:
        # skip nulls, prefer the lowest _priority (earliest YAML entry), and break
        # ties between duplicate rows of the same item by taking the lowest value.
        # Two min() aggregations select the value without sorting each group.
        agg_exprs = []
        for col in NUMERIC_CLIF_COLUMNS:
            candidate = (pl.col("clif_column") == col) & pl.col(
                "converted_value"
            ).is_not_null()
            best_priority = pl.col("_priority").filter(candidate).min()
            agg_exprs.append(
                pl.col("converted_value")
                .filter(candidate & (pl.col("_priority") == best_priority))
                .min()
                .alias(col)
            )

        return lf.group_by("admissionid", "measuredat").agg(agg_exprs)

    def _build_mode_device(self, raw: dict) -> tuple[pl.LazyFrame, pl.LazyFrame]:
        """Extract ventilation modes and O2 device from listitems."""
        li_config = raw["listitems"]
        mode_items = li_config["mode_items"]
        o2_itemid = li_config["o2_device_item"]["itemid"]

        mode_itemids = [e["itemid"] for e in mode_items]
        all_itemids = mode_itemids + [o2_itemid]

        # Build mode itemid → device_name mapping. _priority is the item's position in
        # the YAML list, used when several mode records share a timestamp (see below).
        mode_device_map = pl.DataFrame(
            {
                "itemid": [e["itemid"] for e in mode_items],
                "_device_name": [e["device_name"] for e in mode_items],
                "_priority": list(range(len(mode_items))),
            }
        ).lazy()

        # Mode category mapping from YAML
        mode_cat_map = raw["mode_category_map"]

        source_path = self.config.input_path / li_config["source_table"]
        lf = (
            pl.scan_csv(source_path, infer_schema_length=10000, encoding="utf8-lossy")
            .filter(pl.col("itemid").is_in(all_itemids))
            .select(
                "admissionid", "itemid", "valueid", "value", "measuredat", "updatedat"
            )
        )

        # Split into mode entries and O2 device entries
        modes_lf = lf.filter(pl.col("itemid").is_in(mode_itemids))
        o2_lf = lf.filter(pl.col("itemid") == o2_itemid)

        # Process modes: strip whitespace, map to mode_category, add device_name
        modes_lf = modes_lf.with_columns(
            pl.col("value").str.strip_chars().alias("_mode_raw")
        )

        # Build mode_category via replace mapping
        mode_keys = list(mode_cat_map.keys())
        mode_vals = [mode_cat_map[k] for k in mode_keys]
        modes_lf = modes_lf.with_columns(
            pl.col("_mode_raw")
            .replace(mode_keys, mode_vals, default=None)
            .alias("mode_category")
        )

        # Filter out Stand By (mapped to null mode_category)
        modes_lf = modes_lf.filter(pl.col("mode_category").is_not_null())

        # Add mode_name and join device_name
        modes_lf = modes_lf.with_columns(
            pl.col("_mode_raw").alias("mode_name"),
            pl.col("itemid").alias("_mode_itemid"),
        )
        modes_lf = modes_lf.join(mode_device_map, on="itemid", how="left")

        # One mode record per (admissionid, measuredat). Some timestamps have two or
        # more conflicting records (two ventilators, or two modes charted at once), so
        # pick deterministically (CHANGES.md fix 18): the earliest-listed item, then the
        # most recent entry (updatedat), then the lowest valueid, i.e. the first option
        # in the ventilator's mode list.
        modes_lf = pick_first(
            modes_lf.select(
                "admissionid",
                "measuredat",
                "mode_name",
                "mode_category",
                "_mode_raw",
                "_mode_itemid",
                "_device_name",
                "_priority",
                "updatedat",
                "valueid",
            ),
            ["admissionid", "measuredat"],
            ["_priority", "updatedat", "valueid"],
            [False, True, False],
        )

        # Keep only needed columns for join
        modes_lf = modes_lf.select(
            "admissionid",
            "measuredat",
            "mode_name",
            "mode_category",
            "_mode_raw",
            "_mode_itemid",
            pl.col("_device_name").alias("device_name"),
            pl.col("_device_name").alias("vent_brand_name"),
        )

        # Process O2 devices: map valueid → device_category, then rank the category by
        # level of support (o2_device_precedence; unmapped categories rank last)
        o2_cat_map = raw["o2_device_category_map"]
        o2_keys = [str(k) for k in o2_cat_map.keys()]
        o2_vals = [o2_cat_map[k] for k in o2_cat_map.keys()]
        precedence = raw["o2_device_precedence"]

        o2_lf = o2_lf.with_columns(
            pl.col("valueid")
            .cast(pl.Utf8)
            .replace(o2_keys, o2_vals, default=None)
            .alias("_o2_device_category"),
            pl.col("value").alias("_o2_device_name"),
        ).with_columns(
            pl.col("_o2_device_category")
            .replace_strict(
                precedence,
                list(range(len(precedence))),
                default=len(precedence),
                return_dtype=pl.Int64,
            )
            .fill_null(len(precedence))
            .alias("_o2_rank")
        )

        # One O2 device per (admissionid, measuredat). Some timestamps record two or
        # more devices, so pick deterministically (CHANGES.md fix 19): the highest level
        # of support, then the most recent entry (updatedat), then the lowest valueid.
        o2_lf = pick_first(
            o2_lf.select(
                "admissionid",
                "measuredat",
                "_o2_device_category",
                "_o2_device_name",
                "_o2_rank",
                "updatedat",
                "valueid",
            ),
            ["admissionid", "measuredat"],
            ["_o2_rank", "updatedat", "valueid"],
            [False, True, False],
        ).select("admissionid", "measuredat", "_o2_device_category", "_o2_device_name")

        return modes_lf, o2_lf

    def _derive_device_category(self, lf: pl.LazyFrame, raw: dict) -> pl.LazyFrame:
        """Derive device_category from mode + O2 device rules."""
        niv_modes = raw.get("niv_modes", [])
        bipap_itemid = raw.get("bipap_vision_itemid", 12376)

        device_cat_expr = (
            # Rule 1: NIV modes → NIPPV
            pl.when(pl.col("_mode_raw").is_in(niv_modes))
            .then(pl.lit("NIPPV"))
            # Rule 2: BiPAP Vision BIPAP → NIPPV
            .when(
                (pl.col("_mode_itemid") == bipap_itemid)
                & (pl.col("_mode_raw") == "BIPAP")
            )
            .then(pl.lit("NIPPV"))
            # Rule 3: BiPAP Vision CPAP → CPAP
            .when(
                (pl.col("_mode_itemid") == bipap_itemid)
                & (pl.col("_mode_raw") == "CPAP")
            )
            .then(pl.lit("CPAP"))
            # Rule 4: Any ventilator mode (non-NIV) → IMV
            .when(pl.col("_mode_raw").is_not_null())
            .then(pl.lit("IMV"))
            # Rule 5: O2 device category (non-vent patients)
            .when(pl.col("_o2_device_category").is_not_null())
            .then(pl.col("_o2_device_category"))
            .otherwise(pl.lit(None))
        )

        lf = lf.with_columns(device_cat_expr.alias("device_category"))

        # Fill device_name from O2 device if no vent device_name
        lf = lf.with_columns(
            pl.coalesce("device_name", "_o2_device_name").alias("device_name")
        )

        return lf

    def _build_tracheostomy(self, pi_config: dict) -> pl.DataFrame:
        """Load tracheostomy intervals from processitems (small, ~1.9K rows)."""
        trach_itemid = pi_config["tracheostomy_itemid"]
        source_path = self.config.input_path / pi_config["source_table"]

        df = (
            pl.scan_csv(source_path, infer_schema_length=10000, encoding="utf8-lossy")
            .filter(pl.col("itemid") == trach_itemid)
            .select(
                "admissionid",
                pl.col("start").cast(pl.Int64).alias("_trach_start"),
                pl.col("stop").cast(pl.Int64).alias("_trach_stop"),
            )
            .collect()
        )
        return df

    def _join_tracheostomy(
        self, lf: pl.LazyFrame, trach_df: pl.DataFrame
    ) -> pl.LazyFrame:
        """Join trach intervals: tracheostomy=1 if measuredat in [start, stop]."""
        if trach_df.is_empty():
            return lf.with_columns(pl.lit(0).cast(pl.Int64).alias("tracheostomy"))

        # Left join trach intervals (may duplicate rows for multi-interval admissions)
        lf = lf.join(trach_df.lazy(), on="admissionid", how="left")

        # Check if measuredat falls within any trach interval
        lf = lf.with_columns(
            pl.when(
                pl.col("_trach_start").is_not_null()
                & (pl.col("measuredat").cast(pl.Int64) >= pl.col("_trach_start"))
                & (pl.col("measuredat").cast(pl.Int64) <= pl.col("_trach_stop"))
            )
            .then(pl.lit(1))
            .otherwise(pl.lit(0))
            .alias("_trach_match")
        )

        # Aggregate back: take max trach_match per (admissionid, measuredat)
        # to handle multi-interval admissions
        group_cols = [
            c
            for c in lf.collect_schema().names()
            if c not in ("_trach_start", "_trach_stop", "_trach_match")
        ]

        lf = lf.group_by(group_cols).agg(
            pl.col("_trach_match").max().alias("tracheostomy")
        )

        return lf
