# Guide for the CLIF Project

## Read This Before Changing the ETL

This file documents assumptions built into the AmsterdamUMCdb to CLIF pipeline.
Read and complete the checklists before adding a transformer, changing a mapping,
or interpreting an output table.

An output file being generated does not prove that it is clinically correct or
fully CLIF-compliant. The pipeline currently produces descriptive summaries, but
it does not run automated schema, category, referential-integrity, or
clinical-range validation.

## Source Data Invariants

### ICU/MC Episodes Are Not Full Hospital Encounters

Each row in `admissions.csv` represents an ICU or Medium Care (MC) episode. The
source `admissionid` is used as the CLIF `hospitalization_id`, but it is not a
complete hospital encounter identifier.

Consequences:

- `hospitalization` admission and discharge times describe the ICU/MC episode.
- Hospital length of stay cannot be derived from these times.
- Pre-ICU ED, operating room, ward, and hospital admission intervals are not
  available as complete encounter records.
- Multiple ICU/MC episodes may belong to the same patient.
- Do not join records only by `patient_id` when an `admissionid` is available.

### ADT Is ICU/MC-Centered

The ADT transformer creates:

- One row for each recorded ICU/MC episode, except episodes whose discharge time
  equals their admission time, which the CLIF ETL guide says to drop.
- A second inferred row for selected intra-hospital destinations after ICU/MC
  discharge.

Destination rows start at the ICU/MC discharge time and have a null `out_dttm`.
They are inferred from the discharge destination, not from a complete hospital
movement feed.

Three episodes (557, 4333 and 15814) have zero length but keep their
`hospitalization` rows and clinical data. Episode 4333 therefore has no ADT row,
and 557 and 15814 have only their destination row, which starts at admission. See
[CHANGES.md](CHANGES.md#23-zero-length-adt-stays), fix 23.

The ADT output does not provide a complete sequence of ED, operating room, ward,
ICU, and discharge movements. Do not use it as a complete hospital ADT feed or
assume that every transfer is represented.

### Age, Weight, and Height Are Ranges

AmsterdamUMCdb does not provide exact values for these fields:

| Field  | Source column            | Example values            |
| ------ | ------------------------ | ------------------------- |
| Age    | `admissions.agegroup`    | `18-39`, `60-69`, `80+`   |
| Weight | `admissions.weightgroup` | `59-`, `80-89`, `110+`    |
| Height | `admissions.heightgroup` | `159-`, `170-179`, `190+` |

The pipeline converts ranges with `build_range_expr()` according to
`range_handling` in `config.yaml`. A derived number is an estimate or boundary,
not an observed exact measurement.

Current implementation warning:

- Closed ranges use their midpoint when `strategy: midpoint`.
- Open-high values currently use the lower boundary, so `80+` becomes `80`.
- Open-low values currently use the upper boundary, so `59-` becomes `59`.
- `open_high_add` and `open_low_subtract` are present in configuration but are
  not currently applied by `build_range_expr()`.

Never describe derived age, height, or weight as exact. Preserve the original
range in a name or provenance field when the CLIF table permits it.

### Timestamps Are Patient-Relative

All AmsterdamUMCdb timestamps are milliseconds on a timeline relative to the
patient's first ICU admission. This applies to admissions, numeric items, list
items, free-text items, medications, and processes.

The ETL creates synthetic datetimes by anchoring each patient's first-admission
year group:

| First-admission year group | Synthetic epoch |
| -------------------------- | --------------- |
| `2003-2009`                | `2003-01-01`    |
| `2010-2016`                | `2010-01-01`    |

Rules:

- Use `build_timestamp_expr()` for timestamp conversion.
- Join `_epoch_yeargroup` from the patient's first admission before conversion.
- Do not add `admittedat` to another timestamp; source timestamps already contain
  the full patient-relative offset.
- Negative values are valid and can represent pre-admission measurements.
- Datetimes preserve ordering within a patient, but calendar dates across
  different patients are not comparable.
- Do not use these datetimes for calendar-time trends, seasonality, or
  cross-patient simultaneous-event analysis.

### Demographics Are Limited

- Sex is mapped from the Dutch source values in `admissions.gender`.
- Race, ethnicity, and language are not collected. Race and ethnicity are set to
  `Unknown` and language to `Unknown or NA`, the spellings of the CLIF 2.1
  vocabularies.
- Birth date is not collected; `patient.birth_date` is null.
- Empty provenance names for unavailable demographics do not mean the values were
  measured.
- Death time uses the same synthetic patient-relative timestamp conversion.

## Pipeline Assumptions

### Input Files

- Transformers read legacy CSV files directly, including the large
  `numericitems.csv` file.
- `numericitems.zip` must be extracted before running the pipeline.
- The text-bearing CSVs are Windows-1252, but the pipeline reads UTF-8. Run
  `scripts/convert_to_utf8.py` once beforehand. Otherwise characters such as `µ`
  and `ë` become `�` (e.g. dose unit `�g`).
- Source and output paths come from `config.yaml`.
- The current writer always writes Parquet even though `output_format` is
  configurable.

### Base Transformer

`BaseTransformer.scan_source()` is suitable for an admissions-like source
containing `patientid`, `admissioncount`, and `admissionyeargroup`. It
automatically joins the first-admission year group.

Event tables such as `numericitems.csv`, `listitems.csv`, `drugitems.csv`, and
`processitems.csv` are keyed by `admissionid` and generally lack the required
patient/year-group fields. Scan these tables directly, select only required
columns, and join `BaseTransformer._admission_lookup()` before converting
timestamps.

An inner join to the admission lookup drops events whose `admissionid` is absent
from `admissions.csv`. Measure and document any dropped records when adding a
table.

### Mapping Files

Every runnable table needs:

- `mappings/<table>.yaml`
- `clif_etl/transformers/<table>.py`
- An entry in `TRANSFORMER_REGISTRY` in `clif_etl/pipeline.py`
- An entry under `clif_tables` in `config.yaml`

The generic mapping loader parses `source`, `ids`, `columns`, `aggregation`, and
`derivation_rules`. Several transformers also reopen their YAML file to read
custom sections. A successful dry run only proves that the config path and basic
mapping structure can be loaded. It does not validate source columns, custom
mapping sections, output schemas, or values.

The `--tables` option can run only table names already present in `config.yaml`.

### Large-File Processing

`numericitems.csv` is approximately 75 GB. A transformer using it must:

- Use `pl.scan_csv()` rather than eager CSV loading.
- Filter required `itemid` values as early as possible.
- Select only required columns before joins or transformations.
- Keep operations lazy until the pipeline collects the result.
- Avoid Python row loops and large in-memory mapping dictionaries applied per
  row.
- Test one table at a time before running the full pipeline.

The pipeline calls `collect(streaming=True)` and then writes the resulting
DataFrame. The final result is still materialized in memory, so row expansion,
broad joins, and accidental many-to-many joins can exhaust memory.

### Conflicting Records

Several source records often share a key, for example two ventilator modes or two
GCS eye scores at one timestamp. Keep one of them with `pick_first()` from
`clif_etl/utils.py` and an explicit order, or with ordered aggregations such as
the `min()` pivots in `respiratory_support`.

Never use `unique(keep="first")`, `.first()` or `.last()` for this. Polars'
streaming engine does not fix row order, so the record they keep can change from
run to run. Before the 2026-12-03 fixes, two runs of the same code gave different
GCS totals and ventilator modes (see
[CHANGES.md](CHANGES.md#2026-12-03-deterministic-tie-breaks)).

Make the order end with columns that separate every pair of records that differ
in the values used later, such as `valueid`. Record each precedence rule in the
mapping YAML and in CHANGES.md.

### Output and Validation

Each table produces:

- `output/clif_<table>.parquet`
- `output/clif_<table>_summary.csv`

The summary is descriptive only. It does not fail the run for invalid categories,
null required fields, duplicate records, implausible clinical values, broken
foreign keys, or timestamp errors.

No general physiological or laboratory outlier filtering is currently applied. Do
not assume that a value is clinically valid because it appears in an output file.

## Known Table Limitations

| Table                           | Limitation to check before use                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `patient`                       | Race and ethnicity are unavailable and set to `Unknown`, language to `Unknown or NA`; birth date is unavailable and null.                                                                                                                                                                                                                                                                                                                                                                             |
| `hospitalization`               | Represents an ICU/MC episode, not the complete hospital encounter; age is range-derived; 3 episodes have `discharge_dttm` equal to `admission_dttm`, although their vitals continue for up to 48 hours.                                                                                                                                                                                                                                                                                               |
| `adt`                           | ICU/MC-centered with inferred, open-ended destination rows; not a complete movement feed; `location_type` is CLIF's default `general_icu` on every ICU row because the source has no ICU type; the 3 zero-length ICU episodes are dropped, so hospitalization 4333 has no ADT row.                                                                                                                                                                                                                    |
| `vitals`                        | Weight and height are range-derived; continuous values are not clinically range-filtered.                                                                                                                                                                                                                                                                                                                                                                                                             |
| `labs`                          | Only mapped numeric results are included; order, collection, and result times all use `measuredat`; all blood gases are labelled arterial, although about 4% are venous or mixed venous (specimen source in `freetextitems` 11646 is not yet used).                                                                                                                                                                                                                                                   |
| `hospital_diagnosis`            | Uses APACHE/NICE-derived custom codes, not ICD codes; present-on-admission is assumed.                                                                                                                                                                                                                                                                                                                                                                                                                |
| `patient_procedures`            | Uses the AMSTEL mapping committed in `ref/AMSTEL/data/mappings/`; items without a Procedure-domain concept are dropped (44 of 428 items, 3% of orders), and one-to-many mappings duplicate source events (7 items); codes are SNOMED CT for 203 of the 206 concepts, with 1 HCPCS and 2 ICD-9-CM codes, and neither SNOMED nor ICD-9 is a CLIF 2.1 `procedure_code_format`; rebuild `mappings/patient_procedures_codes.csv` with `scripts/build_procedure_codes.py` whenever the AMSTEL file changes. |
| `respiratory_support`           | Device and mode coverage is incomplete; HFNC is not reliably distinguishable and exact-time joins can leave fields null; when several records fill one field at a timestamp, a fixed precedence keeps one (the first-listed YAML item for parameters and modes, the highest level of support for O2 devices), so a second ventilator or a second O2 device at the same time is not represented; `peak_inspiratory_pressure_set` is not populated.                                                     |
| `medication_admin_continuous`   | Curated medication subset; dose-rate units are composed from the source (e.g. `mg/hr`, `mcg/kg/min`) but not normalized, and stop events are not emitted.                                                                                                                                                                                                                                                                                                                                             |
| `medication_admin_intermittent` | Curated medication subset; dose units are not normalized.                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `patient_assessments`           | Covers GCS, RASS, VAS, CAM-ICU, and BPS; component totals require matching timestamps; when a component is recorded more than once at a timestamp, every component row is kept but the total uses one record per component, chosen as in AmsterdamUMCdb's `gcs.sql`; GCS totals mix bedside items with NICE registry items; Braden is not mapped.                                                                                                                                                     |
| `position`                      | Represents prone versus not-prone only.                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `crrt_therapy`                  | Mode is treated as CVVH; device ID and dialysate flow are unavailable.                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `ecmo_mcs`                      | ECMO metrics are limited; IABP is represented at process start rather than as a complete interval.                                                                                                                                                                                                                                                                                                                                                                                                    |
| `code_status`                   | Patient-level records only; no hospitalization ID or end time.                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `output`                        | Urine output only; intake, drains, stool, and chest-tube output are not mapped.                                                                                                                                                                                                                                                                                                                                                                                                                       |

The microbiology tables and standalone `scores` table are not implemented.

## Before Coding Checklist

- [ ] Read the CLIF 2.1 table definition and required mCIDE categories.
- [ ] Confirm that the Amsterdam source contains the needed concept rather than
      inferring an unavailable value.
- [ ] Confirm the source file, columns, data types, item IDs, units, and Dutch
      value meanings.
- [ ] Decide whether the record belongs to an ICU/MC episode or the patient as a
      whole.
- [ ] Join by `admissionid` when available and cast CLIF identifiers consistently
      to strings.
- [ ] Confirm that every timestamp is converted with the first-admission
      `_epoch_yeargroup`.
- [ ] Decide how null, unknown, unmapped, duplicate, and conflicting values will
      be handled, and make the choice independent of row order (see
      [Conflicting Records](#conflicting-records)).
- [ ] Decide whether source units require conversion and preserve the resulting
      reference unit.
- [ ] Preserve useful source labels in CLIF name fields without claiming they are
      standardized categories.
- [ ] Filter and project large source tables before joining.
- [ ] Check that joins cannot create unintended many-to-many row expansion.
- [ ] Add or update the mapping YAML, transformer registry, and `config.yaml`
      entry.
- [ ] Document source limitations in the mapping and README rather than hiding
      them with defaults.

## Before Calling a Table Implemented

- [ ] Run `uv run main.py --config config.yaml --dry-run` and remember that this
      is only a basic mapping-load check.
- [ ] Run the table alone with
      `uv run main.py --config config.yaml --tables <table>`.
- [ ] Confirm the Parquet and summary files were generated.
- [ ] Run the table a second time and confirm that the content is identical; row
      order and file size may differ.
- [ ] Compare source and output row counts and explain filters, dropped joins,
      unpivoting, aggregation, and duplication.
- [ ] Check identifier uniqueness at the correct grain.
- [ ] Check patient and hospitalization foreign-key coverage.
- [ ] Check required fields, null rates, category values, and units.
- [ ] Check timestamp ordering, negative timestamps, and values outside the
      ICU/MC episode.
- [ ] Check numeric minima, maxima, and common values for impossible or
      unit-mismatched results.
- [ ] Check that range-derived age, weight, and height are described as
      estimates.
- [ ] Review a sample of source records against transformed records.
- [ ] Update `README.md` output counts, progress, source coverage, and known
      limitations.

## Key Code References

- Pipeline orchestration and registry: `clif_etl/pipeline.py`
- Source scanning and admission lookup: `clif_etl/transformers/base.py`
- Range and timestamp conversion: `clif_etl/utils.py`
- Config loading: `clif_etl/config.py`
- Generic mapping loading: `clif_etl/mapping.py`
- Table mappings: `mappings/`
- Table transformers: `clif_etl/transformers/`
