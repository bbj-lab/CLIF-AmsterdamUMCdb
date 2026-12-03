import polars as pl
import yaml

from clif_etl.transformers.base import BaseTransformer
from clif_etl.utils import build_timestamp_expr, pick_first

ASSESSMENT_COLUMNS = [
    "hospitalization_id",
    "recorded_dttm",
    "assessment_name",
    "assessment_category",
    "assessment_group",
    "numerical_value",
    "categorical_value",
    "text_value",
]


class PatientAssessmentsTransformer(BaseTransformer):
    def transform(self) -> pl.LazyFrame:
        mapping_path = self.config.mappings_path / "patient_assessments.yaml"
        with open(mapping_path) as f:
            raw = yaml.safe_load(f)

        source_path = self.config.input_path / raw["source"]["table"]
        ts_config = self.config.timestamp
        adm_lookup = self._admission_lookup()
        # registeredby precedence for picking one record per component for the totals
        staff = raw["total_component_precedence"]["registeredby"]

        frames: list[pl.LazyFrame] = []

        # Step 1: GCS components + total
        gcs_frames = self._transform_gcs(
            raw["gcs"], source_path, ts_config, adm_lookup, staff
        )
        frames.extend(gcs_frames)

        # Step 2: RASS
        frames.append(
            self._transform_simple(raw["rass"], source_path, ts_config, adm_lookup)
        )

        # Step 3: VAS Pain
        frames.append(
            self._transform_simple(raw["vas"], source_path, ts_config, adm_lookup)
        )

        # Step 4: CAM-ICU
        frames.append(
            self._transform_cam(raw["cam_icu"], source_path, ts_config, adm_lookup)
        )

        # Step 5: BPS total
        frames.append(
            self._transform_bps(raw["bps"], source_path, ts_config, adm_lookup, staff)
        )

        return pl.concat(frames)

    def _scan_listitems(self, source_path, item_ids: list[int]) -> pl.LazyFrame:
        return (
            pl.scan_csv(
                str(source_path), infer_schema_length=10000, encoding="utf8-lossy"
            )
            .filter(pl.col("itemid").is_in(item_ids))
            .select(
                "admissionid",
                "itemid",
                "valueid",
                "value",
                "measuredat",
                "registeredby",
                "updatedat",
            )
        )

    @staticmethod
    def _staff_rank_expr(staff: list[str]) -> pl.Expr:
        """Position of registeredby in the precedence list; others rank after it."""
        return (
            pl.col("registeredby")
            .replace_strict(
                staff,
                list(range(len(staff))),
                default=len(staff),
                return_dtype=pl.Int64,
            )
            .fill_null(len(staff))
        )

    @staticmethod
    def _pick_component(lf: pl.LazyFrame, key: list[str], score: str) -> pl.LazyFrame:
        """One record per key for a total, as in AmsterdamUMCdb's gcs.sql (CHANGES.md
        fix 20): the highest-ranked registeredby, then the most recent entry, then the
        highest score."""
        return pick_first(
            lf, key, ["_staff_rank", "updatedat", score], [False, True, True]
        )

    def _transform_simple(
        self, config: dict, source_path, ts_config, adm_lookup: pl.LazyFrame
    ) -> pl.LazyFrame:
        """RASS or VAS: single itemid with linear score formula."""
        itemid = config["itemid"]
        mult = config["multiplier"]
        offset = config["offset"]
        category = config["assessment_category"]
        group = config["assessment_group"]
        item_name = config["item"]
        exclude = config.get("exclude_valueids", [])

        lf = self._scan_listitems(source_path, [itemid])

        if exclude:
            lf = lf.filter(~pl.col("valueid").is_in(exclude))

        lf = lf.join(adm_lookup, on="admissionid", how="inner")

        lf = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            build_timestamp_expr("measuredat", ts_config).alias("recorded_dttm"),
            pl.lit(f"{itemid}: {item_name}").alias("assessment_name"),
            pl.lit(category).alias("assessment_category"),
            pl.lit(group).alias("assessment_group"),
            (pl.col("valueid").cast(pl.Float64) * mult + offset).alias(
                "numerical_value"
            ),
            pl.lit(None, dtype=pl.Utf8).alias("categorical_value"),
            pl.col("value").alias("text_value"),
        )

        return lf.select(*ASSESSMENT_COLUMNS)

    def _transform_gcs(
        self,
        gcs_config: dict,
        source_path,
        ts_config,
        adm_lookup: pl.LazyFrame,
        staff: list[str],
    ) -> list[pl.LazyFrame]:
        """GCS: 3 components (eye, motor, verbal) + derived total."""
        component_frames = {}
        total_inputs = {}

        for component, category in [
            ("eye_items", "gcs_eye"),
            ("motor_items", "gcs_motor"),
            ("verbal_items", "gcs_verbal"),
        ]:
            items = gcs_config[component]
            item_ids = [e["itemid"] for e in items]

            # Build per-itemid score expression
            score_expr = pl.lit(None, dtype=pl.Float64)
            for entry in items:
                iid = entry["itemid"]
                mult = entry["multiplier"]
                off = entry["offset"]
                score_expr = (
                    pl.when(pl.col("itemid") == iid)
                    .then(pl.col("valueid").cast(pl.Float64) * mult + off)
                    .otherwise(score_expr)
                )

            lf = self._scan_listitems(source_path, item_ids)
            lf = lf.join(adm_lookup, on="admissionid", how="inner")

            # Clamp scores to valid GCS ranges (handles intubated verbal = 1)
            if category == "gcs_eye":
                clamped = score_expr.clip(1, 4)
            elif category == "gcs_motor":
                clamped = score_expr.clip(1, 6)
            else:  # gcs_verbal
                clamped = score_expr.clip(1, 5)

            lf = lf.with_columns(
                pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
                build_timestamp_expr("measuredat", ts_config).alias("recorded_dttm"),
                (pl.col("itemid").cast(pl.Utf8) + pl.lit(": ") + pl.col("value")).alias(
                    "assessment_name"
                ),
                pl.lit(category).alias("assessment_category"),
                pl.lit("Neurological").alias("assessment_group"),
                clamped.alias("numerical_value"),
                pl.lit(None, dtype=pl.Utf8).alias("categorical_value"),
                pl.col("value").alias("text_value"),
            )

            component_lf = lf.select(*ASSESSMENT_COLUMNS)
            component_frames[category] = component_lf
            total_inputs[category] = lf.select(
                "hospitalization_id",
                "recorded_dttm",
                "numerical_value",
                "updatedat",
                self._staff_rank_expr(staff).alias("_staff_rank"),
            )

        # Derive GCS total: join eye+motor+verbal at (admissionid, measuredat). Every
        # component row stays in the output, but a component can be recorded more than
        # once at a timestamp with different scores, so the total uses one record each.
        key = ["hospitalization_id", "recorded_dttm"]

        def best(category: str, alias: str) -> pl.LazyFrame:
            return self._pick_component(
                total_inputs[category], key, "numerical_value"
            ).select(*key, pl.col("numerical_value").alias(alias))

        eye_scores = best("gcs_eye", "_eye_score")
        motor_scores = best("gcs_motor", "_motor_score")
        verbal_scores = best("gcs_verbal", "_verbal_score")

        gcs_total = (
            eye_scores.join(
                motor_scores, on=["hospitalization_id", "recorded_dttm"], how="inner"
            )
            .join(
                verbal_scores, on=["hospitalization_id", "recorded_dttm"], how="inner"
            )
            .with_columns(
                (
                    pl.col("_eye_score")
                    + pl.col("_motor_score")
                    + pl.max_horizontal(pl.col("_verbal_score"), pl.lit(1.0))
                ).alias("numerical_value"),
                pl.lit(None, dtype=pl.Utf8).alias("assessment_name"),
                pl.lit("gcs_total").alias("assessment_category"),
                pl.lit("Neurological").alias("assessment_group"),
                pl.lit(None, dtype=pl.Utf8).alias("categorical_value"),
                pl.lit(None, dtype=pl.Utf8).alias("text_value"),
            )
            .select(*ASSESSMENT_COLUMNS)
        )

        return [
            component_frames["gcs_eye"],
            component_frames["gcs_motor"],
            component_frames["gcs_verbal"],
            gcs_total,
        ]

    def _transform_cam(
        self, config: dict, source_path, ts_config, adm_lookup: pl.LazyFrame
    ) -> pl.LazyFrame:
        """CAM-ICU: categorical Positive/Negative."""
        itemid = config["itemid"]
        vmap = config["value_map"]
        category = config["assessment_category"]
        group = config["assessment_group"]

        num_keys = [int(k) for k in vmap.keys()]
        num_vals = [float(vmap[k]["numerical_value"]) for k in vmap.keys()]
        cat_keys = [int(k) for k in vmap.keys()]
        cat_vals = [vmap[k]["categorical_value"] for k in vmap.keys()]

        lf = self._scan_listitems(source_path, [itemid])
        lf = lf.join(adm_lookup, on="admissionid", how="inner")

        lf = lf.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            build_timestamp_expr("measuredat", ts_config).alias("recorded_dttm"),
            pl.lit(f"{itemid}: {config['item']}").alias("assessment_name"),
            pl.lit(category).alias("assessment_category"),
            pl.lit(group).alias("assessment_group"),
            pl.col("valueid")
            .replace(num_keys, num_vals, default=None)
            .cast(pl.Float64)
            .alias("numerical_value"),
            pl.col("valueid")
            .cast(pl.Utf8)
            .replace([str(k) for k in cat_keys], cat_vals, default=None)
            .alias("categorical_value"),
            pl.col("value").alias("text_value"),
        )

        return lf.select(*ASSESSMENT_COLUMNS)

    def _transform_bps(
        self,
        config: dict,
        source_path,
        ts_config,
        adm_lookup: pl.LazyFrame,
        staff: list[str],
    ) -> pl.LazyFrame:
        """BPS: 3 components joined at same timestamp, total = sum."""
        items = config["items"]
        category = config["assessment_category"]
        group = config["assessment_group"]

        # Scan all 3 BPS items
        all_ids = [e["itemid"] for e in items]
        lf = self._scan_listitems(source_path, all_ids)
        lf = lf.join(adm_lookup, on="admissionid", how="inner")
        lf = lf.with_columns(self._staff_rank_expr(staff).alias("_staff_rank"))

        # Build per-component frames with only the columns needed for join, one record
        # per (admissionid, measuredat) chosen as for the GCS total
        key = ["admissionid", "measuredat"]

        def component(
            itemid: int, alias: str, extra: tuple[str, ...] = ()
        ) -> pl.LazyFrame:
            comp = lf.filter(pl.col("itemid") == itemid).select(
                *key,
                *extra,
                pl.col("valueid").cast(pl.Float64).alias(alias),
                "_staff_rank",
                "updatedat",
            )
            return self._pick_component(comp, key, alias).select(*key, *extra, alias)

        facial = component(
            items[0]["itemid"], "_facial_score", ("patientid", "_epoch_yeargroup")
        )
        body = component(items[1]["itemid"], "_body_score")
        vent = component(items[2]["itemid"], "_vent_score")

        # Join all 3 components
        joined = facial.join(body, on=["admissionid", "measuredat"], how="inner").join(
            vent, on=["admissionid", "measuredat"], how="inner"
        )

        # Compute total
        joined = joined.with_columns(
            pl.col("admissionid").cast(pl.Utf8).alias("hospitalization_id"),
            build_timestamp_expr("measuredat", ts_config).alias("recorded_dttm"),
            pl.lit("BPS Total").alias("assessment_name"),
            pl.lit(category).alias("assessment_category"),
            pl.lit(group).alias("assessment_group"),
            (
                pl.col("_facial_score") + pl.col("_body_score") + pl.col("_vent_score")
            ).alias("numerical_value"),
            pl.lit(None, dtype=pl.Utf8).alias("categorical_value"),
            pl.lit(None, dtype=pl.Utf8).alias("text_value"),
        )

        return joined.select(*ASSESSMENT_COLUMNS)
