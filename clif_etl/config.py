from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class RangeConfig:
    strategy: str  # "midpoint" | "lower_bound" | "upper_bound" | "null"
    open_high_add: float = 5.0
    open_low_subtract: float = 5.0


@dataclass
class TimestampConfig:
    epoch_map: dict[str, str] = field(
        default_factory=lambda: {
            "2003-2009": "2003-01-01T00:00:00",
            "2010-2016": "2010-01-01T00:00:00",
        }
    )
    fallback_epoch: str = "2000-01-01T00:00:00"
    unit: str = "ms"


@dataclass
class PipelineConfig:
    amsterdam_version: str
    clif_version: str
    input_path: Path
    output_path: Path
    mappings_path: Path
    output_format: str
    clif_tables: dict[str, int]
    range_handling: dict[str, RangeConfig]
    timestamp: TimestampConfig


def load_config(config_path: Path) -> PipelineConfig:
    with open(config_path) as f:
        raw = yaml.safe_load(f)

    base_dir = config_path.parent

    def resolve(p: str) -> Path:
        path = Path(p)
        if not path.is_absolute():
            path = base_dir / path
        return path.resolve()

    range_handling = {}
    for key, val in raw.get("range_handling", {}).items():
        range_handling[key] = RangeConfig(
            strategy=val["strategy"],
            open_high_add=float(val.get("open_high_add", 5)),
            open_low_subtract=float(val.get("open_low_subtract", 5)),
        )

    ts_raw = raw.get("timestamp", {})
    timestamp = TimestampConfig(
        epoch_map=ts_raw.get(
            "epoch_map",
            {"2003-2009": "2003-01-01T00:00:00", "2010-2016": "2010-01-01T00:00:00"},
        ),
        fallback_epoch=ts_raw.get("fallback_epoch", "2000-01-01T00:00:00"),
        unit=ts_raw.get("unit", "ms"),
    )

    config = PipelineConfig(
        amsterdam_version=raw["amsterdam_version"],
        clif_version=raw["clif_version"],
        input_path=resolve(raw["input_path"]),
        output_path=resolve(raw["output_path"]),
        mappings_path=resolve(raw["mappings_path"]),
        output_format=raw.get("output_format", "parquet"),
        clif_tables=raw.get("clif_tables", {}),
        range_handling=range_handling,
        timestamp=timestamp,
    )

    if not config.input_path.exists():
        raise FileNotFoundError(f"Input path does not exist: {config.input_path}")
    if not config.mappings_path.exists():
        raise FileNotFoundError(f"Mappings path does not exist: {config.mappings_path}")

    return config
