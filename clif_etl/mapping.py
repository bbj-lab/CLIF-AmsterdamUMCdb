from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class ColumnSpec:
    source_column: str | None = None
    transform: str = "direct"  # direct, value_map, range_extract, timestamp_convert, constant, derived
    value_map: dict[str, str] | None = None
    default: str | None = None
    constant_value: str | None = None
    range_config_key: str | None = None
    derived_from: list[str] | None = None
    derivation_logic: str | None = None
    name_map: dict[str, str] | None = None
    name_default: str | None = None


@dataclass
class TableMapping:
    clif_table: str
    clif_version: str
    description: str
    source_table: str
    ids: dict[str, ColumnSpec]
    columns: dict[str, ColumnSpec]
    aggregation: dict | None = None
    derivation_rules: dict | None = None


def _parse_column_spec(raw: dict) -> ColumnSpec:
    return ColumnSpec(
        source_column=raw.get("source_column"),
        transform=raw.get("transform", "direct"),
        value_map=raw.get("value_map"),
        default=raw.get("default"),
        constant_value=raw.get("constant_value"),
        range_config_key=raw.get("range_config_key"),
        derived_from=raw.get("derived_from"),
        derivation_logic=raw.get("derivation_logic"),
        name_map=raw.get("name_map"),
        name_default=raw.get("name_default"),
    )


def load_mapping(path: Path) -> TableMapping:
    with open(path) as f:
        raw = yaml.safe_load(f)

    ids = {}
    for col_name, col_raw in raw.get("ids", {}).items():
        ids[col_name] = _parse_column_spec(col_raw)

    columns = {}
    for col_name, col_raw in raw.get("columns", {}).items():
        columns[col_name] = _parse_column_spec(col_raw)

    return TableMapping(
        clif_table=raw["clif_table"],
        clif_version=raw.get("clif_version", "2.1"),
        description=raw.get("description", ""),
        source_table=raw.get("source", {}).get("table", ""),
        ids=ids,
        columns=columns,
        aggregation=raw.get("aggregation"),
        derivation_rules=raw.get("derivation_rules"),
    )
