# AmsterdamUMCdb to CLIF ETL Pipeline

![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue) ![uv](https://img.shields.io/badge/uv-package%20manager-blueviolet) ![CLIF 2.1](https://img.shields.io/badge/CLIF-2.1-green) ![AmsterdamUMCdb 1.0.2](https://img.shields.io/badge/AmsterdamUMCdb-1.0.2-orange)

This repository provides an ELT pipeline to transform the [AmsterdamUMCdb](https://amsterdammedicaldatascience.nl/amsterdamumcdb/) v1.0.2 (legacy CSV format) into the [Common Longitudinal ICU data Format (CLIF)](https://clif-icu.com/) v2.1.

AmsterdamUMCdb contains data from 23,106 ICU and high dependency unit admissions from 20,109 patients (2003-2016) at Amsterdam University Medical Centers.

## Table of Contents

-   [Getting Started](#getting-started)
-   [Prerequisites](#prerequisites)
-   [Usage](#usage)
-   [Output](#output)
-   [Data Notes](#data-notes)
-   [Adding New Tables](#adding-new-tables)
-   [Resources](#resources)
-   [CLIF 2.1 Table Progress](#clif-21-table-progress)

## Getting Started {#getting-started}

To run the pipeline, ensure you have the prerequisites below, then follow the [Usage](#usage) instructions.

For mapping decisions, see the per-table YAML files in `mappings/` which document every source column, value map, and English translation.

## Prerequisites {#prerequisites}

Before running the pipeline, ensure you have:

-   **AmsterdamUMCdb access**: Request access at [amsterdammedicaldatascience.nl](https://amsterdammedicaldatascience.nl/amsterdamumcdb/)
-   **AmsterdamUMCdb v1.0.2 CSV files** (legacy format, not OMOP) downloaded to a local directory
-   **Python 3.12+** and **Git** installed
-   **Disk space**:
    -   \~120 GB for AmsterdamUMCdb CSV files (including `numericitems.zip`)
    -   \~1 GB for CLIF output tables (Phase 1)

## Usage {#usage}

### 1. Clone and install

``` bash
git clone https://github.com/<your-org>/CLIF-AmsterdamUMCdb.git
cd CLIF-AmsterdamUMCdb
uv sync
```

### 2. Place source data

Copy or symlink the AmsterdamUMCdb v1.0.2 CSV files into `AmesDB/`:

```         
AmesDB/
  admissions.csv
  drugitems.csv
  freetextitems.csv
  listitems.csv
  numericitems.zip
  procedureorderitems.csv
  processitems.csv
```

### 3. Configure

Edit `config.yaml` to customize:

``` yaml
# Enable/disable specific CLIF tables (1=enabled, 0=disabled)
clif_tables:
  patient: 1
  hospitalization: 1
  adt: 1
  vitals: 1
  labs: 0
  # ...

# Paths
input_path: "./AmesDB"
output_path: "./output"

# Range handling strategy for binned columns (midpoint | lower_bound | upper_bound | null)
range_handling:
  age:
    strategy: "midpoint"
    open_high_add: 5       # "80+" -> 85
```

### 4. Run the pipeline

``` bash
# Run all enabled tables
uv run main.py --config config.yaml

# Run specific tables only
uv run main.py --config config.yaml --tables patient hospitalization

# Validate config and mappings without running transforms
uv run main.py --config config.yaml --dry-run
```

## Output {#output}

Generated Parquet files are written to `output/`:

| Table | Rows | Size | Description |
|------------------|------------------|------------------|------------------|
| `clif_patient.parquet` | 20,109 | \~22 KB | Patient demographics |
| `clif_hospitalization.parquet` | 23,106 | \~234 KB | Admission/discharge records |
| `clif_adt.parquet` | 42,298 | \~444 KB | ICU location + ward transfer tracking |
| `clif_vitals.parquet` | 43,784 | \~300 KB | Weight/height from admission ranges |

Each table includes `_name` provenance columns alongside `_category` columns, preserving the original source values for traceability.

## Data Notes {#data-notes}

### Timestamps

All AmsterdamUMCdb timestamps across all tables are **global per patient** — milliseconds since the patient's first ICU admission (`admittedat=0`). The epoch is anchored by the first admission's `admissionyeargroup`:

| Year Group  | Epoch        |
|-------------|--------------|
| `2003-2009` | `2003-01-01` |
| `2010-2016` | `2010-01-01` |

Timestamps across different patients are **not directly comparable**. Negative timestamps are valid (pre-admission lab results).

### Dutch Terminology

AmsterdamUMCdb uses Dutch medical terminology. All mappings include English translations in the YAML files. Key terms:

| Dutch            | English              |
|------------------|----------------------|
| Man / Vrouw      | Male / Female        |
| Overleden        | Deceased             |
| Eerste Hulp      | Emergency Department |
| Verpleegafdeling | Nursing ward         |
| Cardiochirurgie  | Cardiac Surgery      |
| Huis             | Home                 |

### Range Columns

Age, weight, and height are stored as binned ranges (e.g., `"60-69"`, `"80+"`, `"59-"`). The `range_handling` config controls extraction strategy (midpoint, lower bound, upper bound, or null).

### Race/Ethnicity/Language

Not collected in AmsterdamUMCdb (Dutch single-center hospital). Set to `"Unknown"` in CLIF output.

## Adding New Tables {#adding-new-tables}

1.  Create `mappings/<table>.yaml` with source columns, value maps, and `_name` maps
2.  Create `clif_etl/transformers/<table>.py` extending `BaseTransformer`
3.  Register the transformer in `TRANSFORMER_REGISTRY` in `clif_etl/pipeline.py`
4.  Enable the table in `config.yaml` under `clif_tables`

See existing mapping YAMLs and transformers for the pattern.

## Resources {#resources}

-   [CLIF Website & Data Dictionary](https://clif-icu.com/)
-   [CLIF mCIDE Categories](https://clif-icu.com/mCIDE)
-   [AmsterdamUMCdb Documentation](https://amsterdammedicaldatascience.nl/amsterdamumcdb/)
-   [AmsterdamUMCdb GitHub](https://github.com/AmsterdamUMC/AmsterdamUMCdb)
-   [AMSTEL (OMOP ETL)](https://github.com/AmsterdamUMC/AMSTEL)

## CLIF 2.1 Table Progress

| \# | CLIF Table | Status | Amsterdam Source | Notes |
|---------------|---------------|---------------|---------------|---------------|
| 1 | `patient` | Done | admissions.csv | sex, race, ethnicity, language + `_name` columns |
| 2 | `hospitalization` | Done | admissions.csv | admission/discharge times, age, admission type, discharge category |
| 3 | `adt` | Done | admissions.csv | ICU/MC location + ward transfer records |
| 4 | `vitals` | Partial | admissions.csv | Weight/height from admission ranges only; full vitals from numericitems pending |
| 5 | `labs` | Not started | numericitems.csv | Lab results via legacy dictionary item mappings |
| 6 | `patient_assessments` | Not started | listitems.csv | GCS, RASS, CAM-ICU, Braden, etc. |
| 7 | `respiratory_support` | Not started | listitems.csv + processitems.csv | Vent modes, device types |
| 8 | `medication_admin_continuous` | Not started | drugitems.csv | Continuous infusions (vasopressors, sedatives, etc.) |
| 9 | `medication_admin_intermittent` | Not started | drugitems.csv | Intermittent medications |
| 10 | `position` | Not started | listitems.csv | Patient positioning (prone, supine, etc.) |
| 11 | `crrt_therapy` | Not started | processitems.csv | Continuous renal replacement therapy |
| 12 | `ecmo_mcs` | Not started | processitems.csv | ECMO and mechanical circulatory support |
| 13 | `admission_diagnosis` | Not started | listitems.csv | APACHE II diagnostic categories |
| 14 | `microbiology_culture` | Not started | — | Culture-based microbiology results |
| 15 | `microbiology_nonculture` | Not started | — | Non-culture microbiology results |
| 16 | `microbiology_susceptibility` | Not started | — | Antibiotic susceptibility testing |
| 17 | `code_status` | Not started | — | DNR/DNI/Full code status |
| 18 | `intake_output` | Not started | — | Fluid balance records |
| 19 | `procedures` | Not started | procedureorderitems.csv | Procedures and tasks |
| 20 | `scores` | Not started | — | Clinical scores (SOFA, APACHE II, etc.) |