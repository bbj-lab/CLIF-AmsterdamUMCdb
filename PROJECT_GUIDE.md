# Project Guide

## Overview

ELT pipeline converting AmsterdamUMCdb v1.0.2 (legacy CSV) into CLIF v2.1 format
using pure Polars.

## Commands

```bash
uv run main.py --config config.yaml              # Run full pipeline
uv run main.py --config config.yaml --tables patient hospitalization  # Specific tables
uv run main.py --config config.yaml --dry-run     # Validate only
uv sync                                           # Install/update deps
```

## Architecture

- **Config-driven**: `config.yaml` controls tables, paths, range handling,
  timestamps
- **Mapping YAMLs**: one per CLIF table in `mappings/`, specifies column + value
  mappings
- **Pure Polars**: all transforms use LazyFrame expressions, collected with
  `streaming=True`
- **Output**: parquet files in `output/`

## Directory Layout

```
main.py              - CLI entry point (argparse)
config.yaml          - Pipeline configuration
mappings/            - Per-table mapping YAML files, plus patient_procedures_codes.csv
clif_etl/            - Python package
  config.py          - Config loading (dataclasses + yaml)
  mapping.py         - Mapping YAML loader
  pipeline.py        - Orchestrator
  utils.py           - Range parsing, timestamp conversion
  transformers/      - One module per CLIF table
    base.py          - Abstract base transformer
    patient.py       - patient table
    hospitalization.py - hospitalization table
    adt.py           - ADT (admission/discharge/transfer) table
    vitals.py        - vitals table (weight/height from admissions)
scripts/
  convert_to_utf8.py - One-time Windows-1252 → UTF-8 conversion of the source CSVs
  build_procedure_codes.py - Rebuilds mappings/patient_procedures_codes.csv (OMOP concept → code) via OHDSI WebAPI
mCIDE_mapping/       - CLIF mCIDE category definitions (read-only reference)
ref/                 - Reference material
  AMSTEL/data/mappings/ - AMSTEL procedure mapping used by patient_procedures (committed, MIT license)
  AmsterdamUMCdb/    - AmsterdamUMCdb docs, dictionary, concepts (local clone, not committed)
AmesDB/              - Source AmsterdamUMCdb CSV files (not committed)
output/              - Generated parquet files (not committed)
```

## Data Notes

- **Timestamps — GLOBAL per patient**: ALL timestamps in ALL Amsterdam tables
  (admissions, numericitems, listitems, drugitems, processitems, freetextitems)
  are milliseconds since the patient's FIRST admission (admittedat=0). This is a
  single global timeline per patient. Epoch is anchored by the first admission's
  `admissionyeargroup`: "2003-2009" → 2003-01-01, "2010-2016" → 2010-01-01. For
  ANY timestamp column, the conversion is `epoch + duration(ms=value)`. Negative
  timestamps are valid (pre-admission labs). Timestamps across different patients
  are NOT comparable.
- **`_name` columns**: Every `_category` column has a companion `_name` column
  preserving the original source value for traceability. For future tables using
  numericitems, `_name` will contain `"itemid: description"`.
- **Range columns**: age, weight, height are binned ranges (e.g., "60-69", "80+",
  "59-"). Config `range_handling` controls extraction
  (midpoint/lower/upper/null).
- **Gender**: Dutch "Man"/"Vrouw"/"" → Male/Female/Unknown.
- **Race/Ethnicity/Language**: Not in AmsterdamUMCdb; race and ethnicity set to
  "Unknown", language to "Unknown or NA" (CLIF 2.1 spellings). Birth date is
  unavailable; `birth_date` is null.
- **Hospital/ICU type**: single-center, so ADT `hospital_id` is the constant
  "vumc"; ICU rows get `location_type` "general_icu" (CLIF's default), other rows
  null.
- **Destination codes**: numeric codes 8-51 = VU hospital wards (tracked in ADT
  table). Codes 6,7 and "Overleden" = Expired.
- **Admission type**: derived from `urgency` (0/1) + `origin` (Dutch string) via
  priority rule chain.

## Adding New Tables

1. Create `mappings/<table>.yaml` with column/value mappings
2. Create `clif_etl/transformers/<table>.py` extending `BaseTransformer`
3. Register in `TRANSFORMER_REGISTRY` in `clif_etl/pipeline.py`
4. Add to `clif_tables` in `config.yaml`

## Dependencies

- Python >= 3.12
- polars >= 1.39.3
- pyyaml >= 6.0
