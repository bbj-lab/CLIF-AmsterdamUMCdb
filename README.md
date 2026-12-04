# AmsterdamUMCdb to CLIF ETL Pipeline

This repository provides an ELT pipeline to transform the
[AmsterdamUMCdb](https://amsterdammedicaldatascience.nl/amsterdamumcdb/) version
Rembrandt (legacy CSV format) into the
[Common Longitudinal ICU data Format (CLIF)](https://clif-icu.com/) v2.1.

AmsterdamUMCdb contains data from 23,106 ICU and high dependency unit admissions
from 20,109 patients (2003-2016) at Amsterdam University Medical Centers.

**Current status:** 16 of the 20 tracked CLIF table pipelines are implemented
(80%) and have been run against the full AmsterdamUMCdb dataset. The three
microbiology tables and a standalone `scores` table are not yet implemented. See
[CLIF 2.1 Table Progress](#clif-21-table-progress) for coverage and limitations.

## Table of Contents

- [Getting Started](#getting-started)
- [Prerequisites](#prerequisites)
- [Usage](#usage)
- [Troubleshooting](#troubleshooting)
- [Output](#output)
- [Data Notes](#data-notes)
- [Adding New Tables](#adding-new-tables)
- [Resources](#resources)
- [CLIF 2.1 Table Progress](#clif-21-table-progress)

## Getting Started

Check the [Prerequisites](#prerequisites), then follow the [Usage](#usage) steps
in order. Steps 1–4 only need to be done once; after that, a run is step 5.

Before changing the ETL or interpreting its output, read
[GUIDE_FOR_CLIF_PROJECT.md](GUIDE_FOR_CLIF_PROJECT.md). The per-table YAML files
in `mappings/` document every source column, value map, and English translation,
and [CHANGES.md](CHANGES.md) records changes to the mappings and the reasons for
them. [DECISIONS.md](DECISIONS.md) ranks the decisions that most affect the
outputs, including those still open. `patient_procedures` also uses a third-party
mapping in `ref/AMSTEL/` and a code crosswalk built from the OMOP vocabulary (see
[Procedure Codes](#procedure-codes)).

## Prerequisites

- **AmsterdamUMCdb access**: request access at
  [amsterdammedicaldatascience.nl](https://amsterdammedicaldatascience.nl/amsterdamumcdb/),
  then download the **version Rembrandt legacy CSV files** (not the OMOP
  version).
- **[uv](https://docs.astral.sh/uv/getting-started/installation/) and Git**: uv
  installs Python 3.12 for the project if you don't already have it.
- **Disk space**:
    - \~88 GB for the source data: 84 GB of extracted CSVs (`numericitems.csv`
      alone is 80 GB) plus 4 GB of originals kept by the UTF-8 conversion
    - \~16 GB more while extracting `numericitems`; you can delete the archives
      afterwards
    - \~1.1 GB for the 16 CLIF output tables
- **Memory**: in testing on a 24 GB machine, building every table except `vitals`
  peaked at about 14 GB of memory. `vitals` holds an estimated 14 GB in memory
  before it is written, so with 24 GB of RAM or less build it on its own (step
  5).

## Usage

### 1. Clone and install

```bash
git clone https://github.com/bbj-lab/CLIF-AmsterdamUMCdb.git
cd CLIF-AmsterdamUMCdb
uv sync
```

`uv sync` creates `.venv/` with the locked package versions. Run all later
commands from the repository folder.

The clone already includes the AMSTEL procedure mapping and its code crosswalk
(see [Procedure Codes](#procedure-codes)), so the source data is the only thing
to download.

### 2. Add the source data

Create `AmesDB/` in the repository folder. Copy the AmsterdamUMCdb version
Rembrandt CSV files into it, or symlink them using absolute paths:

```text
AmesDB/
  admissions.csv
  drugitems.csv
  freetextitems.csv
  listitems.csv
  numericitems.csv
  procedureorderitems.csv
  processitems.csv
```

`numericitems` comes as a zip file inside another zip file, and the inner file
has the same name as the download. Extract the outer archive into its own folder,
then extract the inner one into `AmesDB/`:

```bash
mkdir numericitems_outer
unzip /path/to/numericitems.zip -d numericitems_outer
unzip numericitems_outer/numericitems.zip -d AmesDB
rm -r numericitems_outer        # optional: frees 8 GB
```

Check that `AmesDB/numericitems.csv` exists and is 80,177,836,504 bytes. If
`unzip` reports "zipfile corrupt", or Archive Utility can't open the download,
the file isn't damaged; see [Troubleshooting](#troubleshooting).

### 3. Convert the text files to UTF-8

The legacy CSVs store characters such as µ and ë in the Windows-1252 encoding,
but the pipeline reads UTF-8. Without this step those characters appear as `�` in
the output (see [Encoding](#encoding)). Run it once:

```bash
uv run python scripts/convert_to_utf8.py AmesDB --dry-run   # report what would change
uv run python scripts/convert_to_utf8.py AmesDB
```

The script converts five files in place, which takes about a minute, and keeps
the originals in `AmesDB/original_cp1252/`. If you symlinked the files, your
originals are left untouched and converted copies are written to `AmesDB/`.
Running the script again is safe: files that are already converted are skipped.

### 4. Configure

The defaults in `config.yaml` match the layout above, so usually nothing needs to
change. Relative paths are resolved from the folder that contains `config.yaml`.

| Setting          | Default         | What it controls                                                                                                                          |
| ---------------- | --------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `input_path`     | `./AmesDB`      | Folder with the source CSVs                                                                                                               |
| `output_path`    | `./output`      | Where the Parquet and summary files are written; created if missing                                                                       |
| `clif_tables`    | every table `1` | Set a table to `0` to skip it                                                                                                             |
| `range_handling` | `midpoint`      | How binned age, weight and height become numbers: `midpoint`, `lower_bound`, `upper_bound` or `null`; see [Range Columns](#range-columns) |

`output_format` is currently ignored: the output is always Parquet.

### 5. Run the pipeline

First check the setup. `--dry-run` only loads `config.yaml` and the mapping
files; it doesn't read any data:

```bash
uv run main.py --config config.yaml --dry-run
```

Then build all enabled tables:

```bash
uv run main.py --config config.yaml
```

Tables are built one at a time in the order listed in `config.yaml`, and each is
written as soon as it is finished. `vitals` comes fourth and needs the most
memory; if it fails, none of the tables after it are built. With 24 GB of RAM or
less, build everything else first and `vitals` last:

```bash
uv run main.py --config config.yaml --tables patient hospitalization adt labs hospital_diagnosis patient_procedures respiratory_support medication_admin_continuous medication_admin_intermittent patient_assessments position crrt_therapy ecmo_mcs code_status output
uv run main.py --config config.yaml --tables vitals
```

Names given to `--tables` must match the names under `clif_tables` exactly.
Misspelled names are skipped without an error, so check the `Enabled CLIF tables`
line at the start of the log. Re-running a table overwrites its previous output.

Most of the run time goes into reading the 80 GB `numericitems.csv`, which takes
2–3 minutes per pass on a recent laptop. On an Apple M5 Pro with 24 GB of RAM,
all tables except `vitals` took about 12 minutes. Polars deprecation warnings in
the log are expected and harmless.

### 6. Check the output

Each table produces `output/clif_<table>.parquet` and a descriptive
`output/clif_<table>_summary.csv`. The log prints each table's row count; compare
these with the [Output](#output) table. To list the counts later:

```bash
uv run python -c "import glob, polars as pl; [print(f'{f}: {pl.scan_parquet(f).select(pl.len()).collect().item():,}') for f in sorted(glob.glob('output/clif_*.parquet'))]"
```

The source and output files contain patient-level data covered by your
AmsterdamUMCdb data use agreement. `AmesDB/` and `output/` are excluded from git;
don't commit or share them.

## Troubleshooting

| Symptom                                                                                                                   | Cause and fix                                                                         |
| ------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| `FileNotFoundError: Input path does not exist`                                                                            | `input_path` in `config.yaml` doesn't point at the folder with the CSVs               |
| `unzip` reports "start of central directory not found; zipfile corrupt", or Archive Utility can't open `numericitems.zip` | The archive is intact but has a known defect; see "numericitems.zip won't open" below |
| Text columns contain `�`, e.g. dose unit `�g`                                                                             | Step 3 wasn't run; run it, then rebuild the affected tables                           |
| The log shows `Enabled CLIF tables: []` and nothing is built                                                              | The names passed to `--tables` don't match `config.yaml`                              |
| The machine becomes very slow, or the process is killed, during `vitals`                                                  | Not enough memory; close other applications and build `vitals` on its own             |

### numericitems.zip won't open

The download is not damaged. The outer archive's ZIP64 end record says the
archive spans 0 disks, where the format requires 1, and the archive is compressed
with Deflate64. Info-ZIP `unzip` (the `unzip` command on macOS and Linux) rejects
it because of the disk count. Archive Utility, `ditto` and `bsdtar` can't
decompress Deflate64 at all.

Correcting that one byte lets `unzip` extract the archive. The snippet below
checks the file's layout first and changes nothing if the layout is unexpected or
already correct:

```bash
python3 - /path/to/numericitems.zip <<'EOF'
import os, sys
path = sys.argv[1]
size = os.path.getsize(path)
with open(path, "r+b") as f:
    f.seek(size - 42)
    locator = f.read(20)          # ZIP64 end-of-central-directory locator
    eocd_signature = f.read(4)    # end-of-central-directory record follows it
    if locator[:4] != b"PK\x06\x07" or eocd_signature != b"PK\x05\x06":
        sys.exit("Unexpected archive layout; nothing changed.")
    if locator[16:20] != b"\x00\x00\x00\x00":
        sys.exit("Disk count is already set; nothing to fix.")
    f.seek(size - 26)
    f.write(b"\x01")              # total number of disks: 0 -> 1
    print("Fixed the ZIP64 disk count; now extract with unzip.")
EOF
```

Then extract as in step 2.

## Output

Generated Parquet files are written to `output/`:

| Table                                        |        Rows |     Size | Description                                                                                 |
| -------------------------------------------- | ----------: | -------: | ------------------------------------------------------------------------------------------- |
| `clif_patient.parquet`                       |      20,109 |  \~72 KB | Patient demographics and death time                                                         |
| `clif_hospitalization.parquet`               |      23,106 | \~228 KB | Admission/discharge records                                                                 |
| `clif_adt.parquet`                           |      42,295 | \~438 KB | ICU/MC locations and selected post-ICU destinations                                         |
| `clif_vitals.parquet`                        | 223,042,392 | \~628 MB | Weight, height, and continuous vital signs                                                  |
| `clif_labs.parquet`                          |   9,610,074 |  \~73 MB | Mapped numeric laboratory results                                                           |
| `clif_hospital_diagnosis.parquet`            |     185,854 | \~360 KB | APACHE/NICE diagnosis records                                                               |
| `clif_patient_procedures.parquet`            |   2,124,513 |  \~11 MB | Procedure orders mapped via AMSTEL, with SNOMED CT codes except for 3 HCPCS and ICD-9 codes |
| `clif_respiratory_support.parquet`           |  16,458,868 | \~255 MB | Respiratory devices, modes, and parameters                                                  |
| `clif_medication_admin_continuous.parquet`   |   1,161,296 |  \~11 MB | Curated continuous medications                                                              |
| `clif_medication_admin_intermittent.parquet` |     663,161 | \~5.9 MB | Curated intermittent medications                                                            |
| `clif_patient_assessments.parquet`           |   1,415,874 | \~7.4 MB | GCS, RASS, VAS, CAM-ICU, and BPS assessments                                                |
| `clif_position.parquet`                      |   1,059,872 | \~4.4 MB | Prone/not-prone observations                                                                |
| `clif_crrt_therapy.parquet`                  |   2,019,666 |  \~15 MB | CVVH therapy parameters                                                                     |
| `clif_ecmo_mcs.parquet`                      |         749 |  \~12 KB | ECMO and IABP observations                                                                  |
| `clif_code_status.parquet`                   |      15,762 |  \~88 KB | Full code, DNAR, and AND status                                                             |
| `clif_output.parquet`                        |   1,674,310 | \~9.5 MB | Urine output measurements                                                                   |

These counts and sizes are from a full local pipeline run and may change as
mappings evolve. The rows for `labs`, `respiratory_support`,
`medication_admin_continuous` and `output` were updated on 2026-12-01, and those
for `adt` on 2026-12-03, after the changes recorded in [CHANGES.md](CHANGES.md).
Rebuilding a table from the same code and data gives the same content, but row
order is not fixed, so file sizes can differ between runs: across four runs on
2026-12-03, `clif_respiratory_support.parquet` ranged from 228 MB to 261 MB. Each
Parquet file has a companion `clif_<table>_summary.csv` with descriptive counts,
value frequencies, and numeric ranges. Source labels are retained where the
corresponding CLIF table provides a name field, but naming and provenance vary by
table.

### Validation status

The generated summaries are descriptive, not pass/fail validation. The repository
does not yet include automated CLIF schema, category, referential-integrity, or
clinical-range tests. Several implemented tables intentionally cover only source
concepts currently mapped below.

## Data Notes

### Timestamps

All AmsterdamUMCdb timestamps across all tables are **global per patient** —
milliseconds since the patient's first ICU admission (`admittedat=0`). The epoch
is anchored by the first admission's `admissionyeargroup`:

| Year Group  | Epoch        |
| ----------- | ------------ |
| `2003-2009` | `2003-01-01` |
| `2010-2016` | `2010-01-01` |

Timestamps across different patients are **not directly comparable**. Negative
timestamps are valid (pre-admission lab results).

### Encoding

The legacy CSVs of AmsterdamUMCdb version Rembrandt store non-ASCII characters
(µ, ë, é, ï, è, …) as Windows-1252 bytes, but the pipeline reads CSVs as UTF-8.
Without conversion these characters become `�` in the output: for example, the
dose unit `µg` becomes `�g` and `Geïntubeerd` becomes `Ge�ntubeerd`. Codes and
numeric values are unaffected.

`scripts/convert_to_utf8.py` converts `drugitems`, `listitems`, `freetextitems`,
`procedureorderitems` and `processitems` in place. It refuses files with mixed
encodings, skips files that are already UTF-8, and keeps the originals in
`AmesDB/original_cp1252/`. `admissions.csv` is plain ASCII. `numericitems.csv` is
not converted because the pipeline reads only its numeric columns.

### Dutch Terminology

AmsterdamUMCdb uses Dutch medical terminology. All mappings include English
translations in the YAML files. Key terms:

| Dutch            | English              |
| ---------------- | -------------------- |
| Man / Vrouw      | Male / Female        |
| Overleden        | Deceased             |
| Eerste Hulp      | Emergency Department |
| Verpleegafdeling | Nursing ward         |
| Cardiochirurgie  | Cardiac Surgery      |
| Huis             | Home                 |

### Range Columns

Age, weight, and height are stored as binned ranges (e.g., `"60-69"`, `"80+"`,
`"59-"`). The `range_handling` config controls extraction strategy (midpoint,
lower bound, upper bound, or null). Open-ended bins currently use their boundary,
so `80+` becomes 80 and `59-` becomes 59. The `open_high_add` and
`open_low_subtract` settings in `config.yaml` are not applied yet.

### Race/Ethnicity/Language

Not collected in AmsterdamUMCdb (Dutch single-center hospital). Race and
ethnicity are set to `Unknown` and language to `Unknown or NA`, the spellings
used by the CLIF 2.1 vocabularies. Birth date is not available either, so
`patient.birth_date` is null.

### Hospital and ICU Type

AmsterdamUMCdb comes from one hospital, so every ADT row has `hospital_id` `vumc`
(Amsterdam UMC, location VUmc). The source does not record what kind of ICU a
patient was in, so every ICU row has CLIF's default `location_type`
`general_icu`; other rows have a null `location_type`.

### Procedure Codes

`patient_procedures` gets its procedures from AMSTEL's mapping of procedure order
items,
[procedureorderitems_item.usagi.csv](ref/AMSTEL/data/mappings/procedureorderitems_item.usagi.csv).
[AMSTEL](https://github.com/AmsterdamUMC/AMSTEL) is the ETL that converts
AmsterdamUMCdb to the OMOP common data model. The file is included in this
repository, copied unchanged from AMSTEL commit `25c58a1`, under AMSTEL's MIT
license ([LICENSE.md](ref/AMSTEL/data/mappings/LICENSE.md)). Its path is set in
`mappings/patient_procedures.yaml`.

The file has an entry for each of the 428 items in `procedureorderitems.csv`.
Each entry maps the item to one or two OMOP concepts, or marks it as unmapped.
The pipeline keeps only mappings to concepts in the Procedure domain:

- 384 items, covering 2,124,022 of the 2,188,626 procedure orders (97.0%), map to
  206 distinct procedure concepts.
- The other 44 items (64,604 orders) are dropped. Most map to Measurement,
  Observation, Device or Provider concepts, for example "Determine VAS score",
  "Take a sputum culture" and "Weigh the patient"; the rest are unmapped, for
  example "Reset CVVH".
- 7 items map to two concepts each, so each of their orders produces two rows.
  For example, "Swap Swan Ganz" maps to both "Removal of pulmonary artery
  catheter" and "Pulmonary catheterization with Swan-Ganz catheter".

AMSTEL identifies each concept by its OMOP `concept_id`, which is a database key
rather than a procedure code.
[patient_procedures_codes.csv](mappings/patient_procedures_codes.csv) gives the
code and vocabulary of each of the 206 concepts, and the pipeline stops if a
concept is missing from it. `procedure_code_format` comes from the concept's
vocabulary:

| `procedure_code_format` | Concepts |      Rows | Example                                                                                               |
| ----------------------- | -------: | --------: | ----------------------------------------------------------------------------------------------------- |
| `SNOMED`                |      203 | 2,123,382 | `30549001` "Removal of suture"                                                                        |
| `HCPCS`                 |        1 |       613 | `S0630` "Removal of sutures; by a physician other than the physician who originally closed the wound" |
| `ICD9`                  |        2 |       518 | `96.36` "Irrigation of gastrostomy or enterostomy"                                                    |

CLIF 2.1 permits only `CPT`, `ICD10PCS` and `HCPCS` as `procedure_code_format`.
Neither SNOMED CT nor ICD-9-CM procedure codes have a permitted value; `ICD9` is
the spelling that CLIF-MIMIC uses. 12 of the SNOMED codes, used in 369,956 rows
(17.4%), come from national extensions of SNOMED CT, mostly the UK's, rather than
the International Edition. The most frequent code, `299311000000100` "Checking
procedure", is one of them. `procedure_name` is AMSTEL's English concept name.

`scripts/build_procedure_codes.py` built the crosswalk by looking the concepts up
on the public OHDSI WebAPI server (OMOP vocabulary v5.0 27-FEB-25). Rebuild it
whenever the AMSTEL file changes:

```bash
uv run python scripts/build_procedure_codes.py
```

## Adding New Tables

1.  Create `mappings/<table>.yaml` with source columns, value maps, and `_name`
    maps
2.  Create `clif_etl/transformers/<table>.py` extending `BaseTransformer`
3.  Register the transformer in `TRANSFORMER_REGISTRY` in `clif_etl/pipeline.py`
4.  Enable the table in `config.yaml` under `clif_tables`

See existing mapping YAMLs and transformers for the pattern.

## Resources

- [CLIF Website & Data Dictionary](https://clif-icu.com/)
- [CLIF mCIDE Categories](https://clif-icu.com/mCIDE)
- [AmsterdamUMCdb Documentation](https://amsterdammedicaldatascience.nl/amsterdamumcdb/)
- [AmsterdamUMCdb GitHub](https://github.com/AmsterdamUMC/AmsterdamUMCdb)
- [AMSTEL (OMOP ETL)](https://github.com/AmsterdamUMC/AMSTEL)

## CLIF 2.1 Table Progress

`Implemented` means that a transformer and mapping are registered and a
full-dataset output has been generated. It does not imply complete source-domain
coverage or formal CLIF validation.

|  \# | CLIF Table                      | Status      | Amsterdam Source                                    | Notes                                                                                                                                                                                                                                                                                                     |
| --: | ------------------------------- | ----------- | --------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
|   1 | `patient`                       | Implemented | admissions.csv                                      | Sex and death time; race and ethnicity are unavailable and set to `Unknown`, language to `Unknown or NA`; birth date is unavailable and null                                                                                                                                                              |
|   2 | `hospitalization`               | Implemented | admissions.csv                                      | Admission/discharge times, binned age, admission type, and discharge category                                                                                                                                                                                                                             |
|   3 | `adt`                           | Implemented | admissions.csv                                      | ICU/MC locations and selected post-ICU destinations; not a complete movement feed; one `hospital_id` (`vumc`), and every ICU row has `location_type` `general_icu`; the 3 zero-length ICU episodes are dropped, as the CLIF ETL guide requires                                                            |
|   4 | `vitals`                        | Implemented | admissions.csv + numericitems.csv                   | Weight/height ranges plus heart rate, blood pressure, SpO2, respiratory rate, and temperature; no clinical-range filtering                                                                                                                                                                                |
|   5 | `labs`                          | Implemented | numericitems.csv                                    | 71 numeric lab mappings with unit conversions, including kPa blood gases converted to mmHg; order, collection, and result times all use `measuredat`; blood-gas specimen type (arterial or venous) is not yet used                                                                                        |
|   6 | `hospital_diagnosis`            | Implemented | listitems.csv                                       | APACHE/NICE custom codes rather than ICD codes                                                                                                                                                                                                                                                            |
|   7 | `patient_procedures`            | Implemented | procedureorderitems.csv + AMSTEL mapping in `ref/`  | 384 of 428 items (97% of orders) map to a procedure concept; the rest are excluded; 7 items map to two concepts, so their orders appear twice; 203 of the 206 concepts have SNOMED CT codes, which CLIF 2.1 does not list as a `procedure_code_format` (see [Procedure Codes](#procedure-codes))          |
|   8 | `respiratory_support`           | Implemented | numericitems.csv + listitems.csv + processitems.csv | Devices, modes, tracheostomy, and respiratory parameters; when records collide at a timestamp, a fixed precedence keeps one: the first-listed item for parameters and modes (e.g. expiratory tidal volume), the highest level of support for O2 devices; `peak_inspiratory_pressure_set` is not populated |
|   9 | `medication_admin_continuous`   | Implemented | drugitems.csv                                       | Curated continuous medication subset; dose-rate units are composed from the source (e.g. `mg/hr`, `mcg/kg/min`) but not normalized                                                                                                                                                                        |
|  10 | `medication_admin_intermittent` | Implemented | drugitems.csv                                       | Curated intermittent medication subset; dose units are not normalized                                                                                                                                                                                                                                     |
|  11 | `patient_assessments`           | Implemented | listitems.csv                                       | GCS, RASS, VAS, CAM-ICU, and BPS; when a component is recorded more than once at a timestamp, the GCS and BPS totals use one record per component, chosen as in AmsterdamUMCdb's `gcs.sql`; Braden is not mapped                                                                                          |
|  12 | `position`                      | Implemented | listitems.csv                                       | Prone versus not-prone observations only                                                                                                                                                                                                                                                                  |
|  13 | `crrt_therapy`                  | Implemented | numericitems.csv                                    | CVVH parameters; device ID and dialysate flow are unavailable                                                                                                                                                                                                                                             |
|  14 | `ecmo_mcs`                      | Implemented | numericitems.csv + listitems.csv + processitems.csv | Limited ECMO metrics and IABP start observations                                                                                                                                                                                                                                                          |
|  15 | `code_status`                   | Implemented | listitems.csv                                       | Patient-level Full, DNAR, and AND categories                                                                                                                                                                                                                                                              |
|  16 | `output`                        | Implemented | numericitems.csv                                    | Urine output only, including recorded 0 ml values; other drains and intake are not mapped                                                                                                                                                                                                                 |
|  17 | `microbiology_culture`          | Not started | -                                                   | Culture-based microbiology results                                                                                                                                                                                                                                                                        |
|  18 | `microbiology_nonculture`       | Not started | -                                                   | Non-culture microbiology results                                                                                                                                                                                                                                                                          |
|  19 | `microbiology_susceptibility`   | Not started | -                                                   | Antibiotic susceptibility testing                                                                                                                                                                                                                                                                         |
|  20 | `scores`                        | Not started | -                                                   | No standalone scores transformer; GCS and BPS totals are in `patient_assessments`                                                                                                                                                                                                                         |
