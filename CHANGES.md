# Changes

This file records the changes made on 2026-12-01 before the first full local run
of the AmsterdamUMCdb - version Rembrandt → CLIF 2.1 pipeline, the
[CLIF 2.1 schema fixes of 2026-12-02](#2026-12-02-clif-21-schema-fixes), the
[procedure code fixes of 2026-12-03](#2026-12-03-procedure-codes), the
[deterministic tie-breaks of 2026-12-03](#2026-12-03-deterministic-tie-breaks),
the
[removal of zero-length ADT stays on 2026-12-03](#2026-12-03-zero-length-adt-stays),
the [formatting and lint fixes of 2026-12-03](#2026-12-03-formatting-and-lint),
and the
[switch to tombi for TOML formatting on 2026-12-04](#2026-12-04-toml-formatting-with-tombi).
Each entry gives what changed, why, and the effect on the outputs. Evidence
figures were measured on the full AmsterdamUMCdb - version Rembrandt dataset
unless stated otherwise.

[DECISIONS.md](DECISIONS.md) ranks the decisions recorded here by their effect on
the outputs, together with the questions still open. When an entry here changes a
decision, update DECISIONS.md as well.

## Summary

|   # | Change                                                        | Files                                                                                          | Output tables affected                |
| --: | ------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- | ------------------------------------- |
|   1 | Input path points at `./AmesDB`                               | `config.yaml`                                                                                  | all (configuration only)              |
|   2 | Source CSVs converted from Windows-1252 to UTF-8 (new script) | `scripts/convert_to_utf8.py`, source data in `AmesDB/`                                         | every table with source text          |
|   3 | Deterministic choice when several items fill one column       | `respiratory_support.py`, `crrt_therapy.py`, their YAMLs                                       | `respiratory_support`, `crrt_therapy` |
|   4 | Complete dose-rate units for continuous medications           | `medication_admin_continuous.py` and `.yaml`                                                   | `medication_admin_continuous`         |
|   5 | Four incorrect ventilator item mappings removed               | `respiratory_support.yaml`                                                                     | `respiratory_support`                 |
|   6 | Zero urine output kept                                        | `output.py`                                                                                    | `output`                              |
|   7 | Duplicate HCO₃ mapping (`carbon_dioxide`) removed             | `labs.yaml`                                                                                    | `labs`                                |
|   8 | kPa blood-gas items added, converted to mmHg                  | `labs.yaml`                                                                                    | `labs`                                |
|   9 | Documentation brought in line with the changes                | `README.md`, `GUIDE_FOR_CLIF_PROJECT.md`, `PROJECT_GUIDE.md`, `respiratory_support_mapping.md` | none                                  |

`vitals`, `patient`, `hospitalization` and `adt` are not affected by any of these
changes.

## 1. Input path

**What:** in [config.yaml](config.yaml), `input_path` changed from
`/home/vchaudha/CLIF-AmsterdamUMCdb/AmsterdamUMCdb_files` to `./AmesDB`. The path
is resolved relative to the config file.

**Why:** the old path only existed on the original author's server. `load_config`
raises an error if the input path is missing, so the pipeline, including
`--dry-run`, failed on every other machine. `./AmesDB` is the layout the README
already documents.

## 2. Source CSVs converted to UTF-8

**What:** added [scripts/convert_to_utf8.py](scripts/convert_to_utf8.py). It
converts `drugitems`, `listitems`, `freetextitems`, `procedureorderitems` and
`processitems` from Windows-1252 to UTF-8 in place, and moves each original to
`AmesDB/original_cp1252/`. Before converting, it classifies every non-ASCII byte
sequence in the file:

- It refuses files that mix encodings.
- It refuses files containing bytes that have no Windows-1252 meaning.
- It skips files that are already UTF-8, so re-running it is safe.
- It never overwrites an existing backup.

`admissions.csv` is plain ASCII. `numericitems.csv` (80 GB) is not converted
because the pipeline reads only its numeric columns.

**Why:** the legacy CSVs store non-ASCII characters as single Windows-1252 bytes,
but every transformer reads CSVs as UTF-8 (`encoding="utf8-lossy"`), which turned
those characters into U+FFFD (`�`). On the full dataset this affected:

- 4,214 medication rows whose dose unit was `�g` instead of `µg`
- 115,931 assessment rows (e.g. `Ge�ntubeerd`)
- 2,163 diagnosis names (e.g. `Respiratoire insuffici�ntie`)

Codes, categories and numeric values were not affected. A scan of all five files
found no valid UTF-8 sequences at all, so a whole-file conversion was safe.

**Result** (run on 2026-12-01):

| File                      | Characters converted | Size before → after (bytes)   | Most frequent characters |
| ------------------------- | -------------------: | ----------------------------- | ------------------------ |
| `drugitems.csv`           |              344,864 | 818,558,125 → 818,902,989     | è, µ, ï, ä, ö, °, ë      |
| `listitems.csv`           |            2,212,040 | 2,840,658,401 → 2,842,870,442 | ë, é, ï, ö, è, ó, ’      |
| `freetextitems.csv`       |                   69 | 52,253,520 → 52,253,589       | ë, ï, é, è, ì            |
| `procedureorderitems.csv` |                4,132 | 208,347,366 → 208,351,498     | ë, é, ï                  |
| `processitems.csv`        |                1,745 | 13,046,999 → 13,048,744       | ë                        |

Each file grew by exactly one byte per converted character, plus one more for the
single `’`, which takes three bytes in UTF-8. To revert, move the files in
`AmesDB/original_cp1252/` back to `AmesDB/`.

## 3. Deterministic choice when several items fill one column

**What:** in `respiratory_support` and `crrt_therapy`, each source item gets a
priority equal to its position in the YAML list. When several items fill the same
CLIF column at the same `(admissionid, measuredat)`, the pivot keeps the non-null
value of the earliest-listed item. Duplicate rows of a single item resolve to the
lowest value. The selection uses two `min()` aggregations. Both YAML files now
start their item list with an "ORDER MATTERS" comment.

The existing YAML order produces these preferences:

| CLIF column                         | Preferred item              | Over                                                       |
| ----------------------------------- | --------------------------- | ---------------------------------------------------------- |
| `tidal_volume_obs`                  | 12275 Exp. tidal volume     | 12277 Insp. tidal volume                                   |
| `minute_vent_obs`                   | 12273 Exp. minuut volume    | 12276 Insp. minuut volume                                  |
| `resp_rate_set`                     | 12283 Adem Frequentie (Set) | 12287 SIMV Frequentie (Set)                                |
| `pre_filter_replacement_fluid_rate` | 20710 MFT pre-dilution flow | 14848 MFT total substitution flow, then 12452 (old system) |

**Why:** the pivot previously took `first()` after an unordered join, so which
value survived depended on row order inside Polars. Reversing two input rows in a
synthetic test flipped `tidal_volume_obs` from 450 to 520 mL. In the full dataset
the collisions are frequent, and the values really differ:

| Pair                                   | Timestamps with both items | Values differ | Median difference | 90th percentile |
| -------------------------------------- | -------------------------: | ------------: | ----------------: | --------------: |
| Exp./insp. tidal volume                |                 15,612,649 |    15,339,661 |             19 mL |          107 mL |
| Exp./insp. minute volume               |                 15,620,136 |    13,886,433 |         0.3 L/min |       0.9 L/min |
| Set RR / SIMV RR                       |                        212 |           128 |            6 /min |         19 /min |
| CRRT pre-dilution / total substitution |                     11,222 |        11,222 |        2,100 mL/h |      2,100 mL/h |

Expiratory (exhaled) volumes are the values conventionally reported as observed
tidal and minute volume.

**Effect:** row counts are unchanged by this change. Values change wherever the
old arbitrary pick was the non-preferred item.

## 4. Dose-rate units for continuous medications

**What:** `med_dose_unit` is now built from the dose unit, then `/kg` when
`doserateperkg = 1`, then `/` and the time unit of `doserateunit`. Two maps in
[medication_admin_continuous.yaml](mappings/medication_admin_continuous.yaml)
translate the Dutch spellings:

- dose units: `µg` → `mcg`, `IE` → `u`
- time units: `uur` → `hr`, `min` → `min`, `dag` → `day`

Other units (`mg`, `g`, `ml`) pass through unchanged. The target spellings are
the ones clifpy's unit parser recognises. The dose values themselves are not
converted.

**Why:** for continuous infusions, `drugitems.dose` is a rate. AmsterdamUMCdb's
own `vasopressors_inotropes.sql` reads `doserateperkg` and `doserateunitid` the
same way. Previously `med_dose_unit` was `doseunit` alone, so all 1,161,296 rows
had an incomplete unit:

- 827,231 rows labelled `mg` were mg per hour.
- 281,970 rows labelled `IE` were units per hour.
- `µg` covered µg/kg/min, µg/min and µg/hour.

**Effect:** see the unit distribution under [Verification](#verification). The
277 per-day rows keep `/day` as recorded; clifpy's converter only parses `/hr`
and `/min`, so it will flag them. The 137 `IE` rows with no rate unit become `u`.

**Not changed:** `medication_admin_intermittent`, where `med_dose_unit` is an
amount (e.g. `mg`) and stays as recorded.

## 5. Four ventilator item mappings removed

**What:** removed these entries from
[respiratory_support.yaml](mappings/respiratory_support.yaml) and recorded each
exclusion as a comment there and in
[respiratory_support_mapping.md](mappings/respiratory_support_mapping.md):

| Item                                 | Was mapped to                   | Evidence that the mapping was wrong                                                                 |
| ------------------------------------ | ------------------------------- | --------------------------------------------------------------------------------------------------- |
| 8852 `Pmax` (Evita)                  | `pressure_control_set`          | It is the pressure limit: median 39 mbar, against 14 cmH₂O for the real pressure-control item 12285 |
| 8856 `Flow trigger ASB` (Evita)      | `pressure_support_set`          | It is a flow-trigger sensitivity recorded in l/min (median 1), not a pressure                       |
| 12293 `Backup druk (Set)` (Servo)    | `peak_inspiratory_pressure_set` | It is the apnea-backup pressure, which applies only if backup ventilation starts (10.1M rows)       |
| 12297 `T peep (Set)` (Servo Bi-Vent) | `inspiratory_time_set`          | It is the time at the low (PEEP) pressure level, i.e. the expiratory phase (10,221 rows)            |

**Effect:** `peak_inspiratory_pressure_set` now has no source item and is null.
`pressure_control_set`, `pressure_support_set` and `inspiratory_time_set` keep
their other items (12285, 12286 and 9532). Timestamps where one of the removed
items was the only item recorded no longer produce a row.

## 6. Zero urine output kept

**What:** in [output.py](clif_etl/transformers/output.py), the filter
`output_volume > 0` became `output_volume >= 0`.

**Why:** a recorded 0 mL means no urine was produced (for example anuria).
Dropping it made those hours look like missing data, which biases urine-output
measures such as oliguria criteria. This affected 28,869 rows. The single
negative value is still dropped.

## 7. Duplicate HCO₃ mapping removed

**What:** removed the second `labs.yaml` entry for itemid 9992
(`Act.HCO3 (bloed)` as `carbon_dioxide`, order category `bmp`). The item is still
mapped once, as `bicarbonate`.

**Why:** the duplicate emitted every HCO₃ result twice. `carbon_dioxide` is not a
lab category in CLIF 2.1, 2.2 or 3.0, and CLIF's `bicarbonate` category already
lists CO2/HCO3 as examples.

## 8. kPa blood-gas items added

**What:** added two `labs.yaml` entries:

- 21213 `PCO2 (bloed) - kPa`, mapped to `pco2_arterial`
- 21214 `PO2 (bloed) - kPa`, mapped to `po2_arterial`

Both use reference unit mmHg and `conversion_factor: 7.50061683`, the factor
AmsterdamUMCdb's own `pO2_pCO2_FiO2.sql` uses.

**Why:** these results (9,464 PCO₂ and 9,392 PO₂, almost all from 2010–2016) were
missing from the labs output. The mmHg items already mapped contain no kPa rows
(all are `unitid` 173), so nothing else needed converting.

**Limitation (unchanged):** like the other blood-gas items, these are labelled
arterial whatever the specimen type. See
[Known issues not addressed](#known-issues-not-addressed).

## 9. Documentation

- [README.md](README.md): added an "Encoding" data note; updated the
  progress-table notes for `labs`, `respiratory_support`,
  `medication_admin_continuous` and `output`, and the row counts and sizes of
  re-run tables. Rewrote the run instructions so they work from a fresh checkout:
    - **Prerequisites:** uv instead of a separate Python install; measured disk
      space; memory needs.
    - **Usage:** seven steps. Step 2 covers the two-stage extraction of
      `numericitems` and its expected size. Step 3 downloads the AMSTEL file
      pinned to commit `25c58a1`, whose content is identical to the tested file.
      Step 4 is the UTF-8 conversion. Step 5 is a table of configuration
      settings. Step 6 covers running, including building `vitals` separately on
      low-memory machines and the fact that misspelled `--tables` names are
      skipped silently. Step 7 is an output check.
    - **New Troubleshooting section,** including a guarded one-byte fix for the
      malformed ZIP64 record in the official `numericitems.zip`.
    - **Formatting:** removed the `{#…}` heading attributes, which GitHub renders
      literally, so the internal links work on GitHub; added a note that
      open-ended ranges use their boundary.
    - **Naming:** the README now calls the dataset "AmsterdamUMCdb version
      Rembrandt" instead of "v1.0.2", in the badge and the text, matching this
      file.
- [GUIDE_FOR_CLIF_PROJECT.md](GUIDE_FOR_CLIF_PROJECT.md): added an input-file
  note about the conversion; updated the known limitations for `labs`,
  `respiratory_support` and `medication_admin_continuous`.
- [PROJECT_GUIDE.md](PROJECT_GUIDE.md): added `scripts/` to the directory layout.
- [respiratory_support_mapping.md](mappings/respiratory_support_mapping.md):
  marked the four removed items; re-measured their row counts and that of 9532;
  added a section on precedence when items collide.
- [labs.yaml](mappings/labs.yaml): the description now says 71 items across 42
  categories.

## Verification

**Synthetic end-to-end test.** A small synthetic dataset in the AmsterdamUMCdb
layout was run through the full pipeline twice, the second time with the
colliding input rows in reverse order. `drugitems` and `listitems` were first
written as Windows-1252 and converted with the new script. All 18 checks passed:

- Fix 3: expiratory tidal volume and CRRT pre-dilution win in both input orders;
  a null preferred value falls back to the next item; a duplicate of the same
  item resolves to the lowest value.
- Fix 4: µg + per kg + min becomes `mcg/kg/min`; mg + dag becomes `mg/day`; IE +
  uur becomes `u/hr`; IE with no rate unit becomes `u`.
- Fixes 5–8: the four removed items no longer fill their columns; 0 mL urine is
  kept; HCO₃ appears once; 10 kPa PO₂ becomes 75.0062 mmHg and 5 kPa PCO₂ becomes
  37.5031 mmHg.
- Encoding: Windows-1252 text is decoded correctly and no U+FFFD characters
  remain.

The converter was also tested on crafted files: Windows-1252, mixed, ASCII,
undefined bytes, a re-run, and reads split mid-character.

**Performance.** On the first 100M rows of `numericitems.csv`, the original and
changed `respiratory_support` transformers took 37 s and 45 s, with peak memory
of 8.1 and 7.6 GB.

**Full dataset.** After the conversion, the 12 tables affected by these changes
were re-run on the full dataset. They took 12.2 minutes, with peak memory of 14.3
GB on a 24 GiB machine. The "before" counts are the README figures from the
original full run.

| Table                                                                                                                                     |     Before |      After |   Change | Explanation                                                                           |
| ----------------------------------------------------------------------------------------------------------------------------------------- | ---------: | ---------: | -------: | ------------------------------------------------------------------------------------- |
| `labs`                                                                                                                                    | 10,248,660 |  9,610,074 | −638,586 | 657,442 duplicate HCO₃ rows removed (fix 7), and 9,464 + 9,392 kPa rows added (fix 8) |
| `respiratory_support`                                                                                                                     | 16,464,183 | 16,458,868 |   −5,315 | Timestamps where a removed item was the only one recorded (fix 5)                     |
| `output`                                                                                                                                  |  1,645,441 |  1,674,310 |  +28,869 | Zero-volume urine rows kept (fix 6)                                                   |
| `crrt_therapy`                                                                                                                            |  2,019,666 |  2,019,666 |        0 | Values change only where items collided (fix 3)                                       |
| `medication_admin_continuous`                                                                                                             |  1,161,296 |  1,161,296 |        0 | Units change (fix 4)                                                                  |
| `hospital_diagnosis`, `patient_procedures`, `medication_admin_intermittent`, `patient_assessments`, `position`, `ecmo_mcs`, `code_status` |          — |          — |        0 | Text decoded correctly (fix 2)                                                        |

Other checks on the full outputs:

- No U+FFFD characters remain in any string column of the 12 tables. Before the
  conversion there were 4,214 in medication dose units, 115,931 in assessment
  rows and 2,163 in diagnosis names.
- `labs`: there are no `carbon_dioxide` rows, and 9992 appears once (657,442
  `bicarbonate` rows). The converted kPa results look physiological: PCO₂ median
  41.3 mmHg and PO₂ median 85.5 mmHg, against 41.0 and 93.0 for all items in
  those categories.
- `respiratory_support`:
    - Each affected column now holds exactly the rows of its remaining source
      items: `pressure_control_set` 4,069,976 (item 12285),
      `pressure_support_set` 10,799,693 (12286) and `inspiratory_time_set` 56,260
      (9532).
    - `peak_inspiratory_pressure_set` is empty.
    - `tidal_volume_obs` has 15,622,476 values, median 459 mL.
- `medication_admin_continuous` now has 17 distinct dose-rate units.
  Norepinephrine, for example, is charted mostly in `mg/hr` (260,984 rows), with
  a few rows in `mcg/min` (193) and `mcg/kg/min` (53).

| `med_dose_unit`                                                                |    Rows |
| ------------------------------------------------------------------------------ | ------: |
| `mg/hr`                                                                        | 827,231 |
| `u/hr`                                                                         | 281,970 |
| `ml/hr`                                                                        |  49,258 |
| `mcg/kg/min`                                                                   |     841 |
| `ml/kg/hr`                                                                     |     811 |
| `mcg/hr`                                                                       |     273 |
| `mg/day`                                                                       |     252 |
| `mcg/min`                                                                      |     232 |
| `u`                                                                            |     137 |
| `mg/kg/hr`                                                                     |     110 |
| other (`g/hr`, `mg/min`, `g/day`, `ml/day`, `u/min`, `mcg/kg/hr`, `mg/kg/min`) |     181 |

`vitals`, `patient`, `hospitalization` and `adt` were not re-run because none of
these changes affect them.

## 2026-12-02: CLIF 2.1 schema fixes

**Trigger:** the SOFA step of
[CLIF-preprocessing](https://github.com/bbj-lab/CLIF-preprocessing) failed on
these outputs with
`TypeError: Can only merge Series or DataFrame objects, a <class 'NoneType'> was passed`.
clifpy's encounter stitching requires `adt.hospital_id`. Without it, stitching
raises `ValueError: Missing required columns in ADT DataFrame: ['hospital_id']`,
clifpy logs that error and carries on without an encounter mapping, and the SOFA
merge then fails.

**Audit:** every output table was then checked against clifpy 2.1.0's CLIF 2.1
schemas and the CLIF 2.1 data dictionary and mCIDE lists. The checks covered
required columns, data types, permissible category values, lab reference units,
and the medication category-to-group map. The fixes below are the discrepancies
with an unambiguous correct value. The rest are listed under
[Known issues not addressed](#known-issues-not-addressed).

|   # | Change                                                                                                                                               | Files                                                                    |                        Rows changed |
| --: | ---------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ | ----------------------------------: |
|  10 | `adt.hospital_id` added: constant `vumc`                                                                                                             | `adt.py`, `adt.yaml`                                                     |                              42,298 |
|  11 | `adt.location_type` added: `general_icu` on ICU rows, null elsewhere                                                                                 | `adt.py`, `adt.yaml`                                                     |                     19,070 ICU rows |
|  12 | `patient.language_category` `Unknown` → `Unknown or NA`; `patient.birth_date` added, all null                                                        | `patient.py`, `patient.yaml`                                             |                              20,109 |
|  13 | pH and INR `reference_unit` `""` → `(no units)`                                                                                                      | `labs.yaml`                                                              |                             878,838 |
|  14 | Medication vocabulary: `imipenem_cilastatin` → `imipenem`, `penicillin_g` → `penicillin`; `magnesium_sulfate` group `fluids_electrolytes` → `others` | `medication_admin_intermittent.yaml`, `medication_admin_continuous.yaml` | 15,148 intermittent, 455 continuous |

### 10. `adt.hospital_id`

`hospital_id` is a required CLIF 2.1 column ("a unique ID to each hospital within
a healthsystem"), and clifpy needs it to stitch encounters. AmsterdamUMCdb comes
from one hospital, Amsterdam UMC location VUmc; the source's own destination
names are "VU afdeling ...". Every row gets the constant `vumc`, set in
`adt.yaml`.

### 11. `adt.location_type`

`location_type` is a required CLIF 2.1 column that gives the type of ICU. The
data dictionary maps it only for ICU locations, and its examples leave it blank
on ward and procedural rows. AmsterdamUMCdb does not record an ICU type. Every
ICU row (19,070: the `IC` and `IC&MC` episodes and the ICU destination rows)
therefore gets `general_icu`, which CLIF describes as "no restrictions on patient
type … choose this if unsure about ICU type details". All other rows (23,228)
have a null `location_type`. The ICU destination codes (for example `ICAR` and
`ICVI`) could later be mapped to a more specific type if their meanings are
confirmed.

### 12. `patient.language_category` and `patient.birth_date`

CLIF 2.1's language vocabulary spells the unknown value `Unknown or NA`, unlike
race, ethnicity and sex, which use `Unknown`. `birth_date` is a required CLIF 2.1
column (DATE). AmsterdamUMCdb gives only an age group, so the column is present
and all null. clifpy's validator reports this column as "High Missingness". It
also reports it as a TIMESTAMP, although the Parquet type is DATE; clifpy reports
the same for its own demo data.

### 13. pH and INR reference unit

The CLIF 2.1 lab vocabulary gives `ph_arterial` and `inr` the reference unit
`(no units)`. The four items (12310, 6848, 11893, 11894) had an empty string.
This affected 685,148 pH and 193,690 INR rows. The other lab units differ from
clifpy's spellings only in case (`mg/dL` against `mg/dl`), and clifpy compares
units case-insensitively, so they were left alone.

### 14. Medication vocabulary

- **`imipenem` (item 7123, 14,593 rows):** CLIF has no `imipenem_cilastatin`
  category. Its `imipenem` category lists "IMIPENEM-CILASTATIN" among its
  examples, and imipenem-relebactam has a category of its own.
- **`penicillin` (item 6871, 555 rows):** CLIF has no `penicillin_g` category.
  Its `penicillin` category lists "PENICILLIN G" among its examples.
- **`magnesium_sulfate` group (item 9002, 455 rows):** clifpy's 2.1
  category-to-group map puts `magnesium_sulfate` in `others`.

### Verification

`adt`, `patient`, `labs`, `medication_admin_continuous` and
`medication_admin_intermittent` were re-run on the full dataset, which took 83 s
with peak memory of 9.9 GB. For each table:

- Row counts are unchanged.
- The old and new outputs are identical, row for row, in every column other than
  the ones changed above.
- The schema audit no longer reports the problems fixed here.

clifpy's encounter stitching now succeeds on the new `adt` and the existing
`hospitalization`, linking 23,106 hospitalizations into 22,742 encounter blocks.

## 2026-12-03: procedure codes

|   # | Change                                                                                                                                                             | Files                                                                                                                         | Rows changed |
| --: | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------- | -----------: |
|  15 | `procedure_code` is the concept's code (SNOMED CT, HCPCS or ICD-9-CM) instead of its OMOP concept ID, and `procedure_code_format` follows the concept's vocabulary | `patient_procedures.py`, `patient_procedures.yaml`, new `patient_procedures_codes.csv` and `scripts/build_procedure_codes.py` |    2,124,513 |
|  16 | Mapping description corrected                                                                                                                                      | `patient_procedures.yaml`                                                                                                     |            0 |
|  17 | Documentation: the AMSTEL mapping is part of the repository                                                                                                        | `README.md`, `GUIDE_FOR_CLIF_PROJECT.md`, `PROJECT_GUIDE.md`                                                                  |            0 |

### 15. Procedure codes

**Why:** the AMSTEL mapping identifies each concept by its OMOP `concept_id`
(Usagi's `conceptId` column). The transformer wrote that ID to `procedure_code`
and labelled every row `SNOMED`. An OMOP `concept_id` is a database key, not a
code: `4147691` is the OMOP ID of SNOMED CT `30549001` "Removal of suture".
Looking the concepts up also showed that 3 of the 206 are not SNOMED concepts:

- HCPCS `S0630`, for item 9522 "Removing stitches" (613 rows)
- ICD-9-CM `96.36`, for item 10733 "Flush jejunal tube" (320 rows)
- ICD-9-CM `96.48`, for item 9528 "Supra Pubic Catheter Flushing" (198 rows; the
  item also maps to a SNOMED concept)

**What:**

- New script [build_procedure_codes.py](scripts/build_procedure_codes.py). It
  looks every kept concept up in the OMOP vocabulary of an OHDSI WebAPI server,
  and writes
  [patient_procedures_codes.csv](mappings/patient_procedures_codes.csv) with each
  concept's code, name, vocabulary, standard flag, validity and vocabulary
  version. It was run against the public server `atlas-demo.ohdsi.org`
  (vocabulary v5.0 27-FEB-25), because Athena refuses automated requests.
- The transformer joins this crosswalk. `procedure_code` is the concept's code,
  and `procedure_code_format` comes from its vocabulary through a `format_map` in
  the YAML: `SNOMED` → `SNOMED`, `HCPCS` → `HCPCS`, `ICD9Proc` → `ICD9`. `ICD9`
  is the spelling CLIF-MIMIC uses.
- The transformer stops with an error if a concept has no code, if its vocabulary
  has no `format_map` entry, or if the crosswalk lists a concept twice.
- AMSTEL's mapping itself is unchanged. The three non-SNOMED concepts are kept
  and labelled with their own vocabulary, rather than replaced with SNOMED
  concepts.

**Checks:**

- All 206 concepts were found. Two have been renamed in later releases ("Plain
  chest X-ray" is now "Plain X-ray of chest", and "Plain X-ray abdomen" is now
  "Plain X-ray of abdomen"); the other 204 names match AMSTEL's. `procedure_name`
  keeps AMSTEL's names.
- All 203 SNOMED codes have a valid check digit and partition identifier. 191 are
  International Edition codes. The other 12 come from national extensions (9 UK,
  2 US, 1 other) and account for 369,956 rows (17.4%), including the most
  frequent code, `299311000000100` "Checking procedure".
- Four concepts are no longer standard in this vocabulary release: HCPCS `S0630`
  and three SNOMED concepts. These are `117610000` "Measurement of cardiac
  output", `168566009` "Plain X-ray facial sinuses" and `90473008` "Anesthesia
  for MRI scan", together 1,610 rows; the last two have been replaced by newer
  concepts. They keep the codes AMSTEL chose.
- On the full dataset, `patient_procedures` still has 2,124,513 rows. Translating
  the previous output's OMOP IDs through the crosswalk reproduces the new output
  exactly, comparing all columns and treating both as multisets.
  `procedure_code_format` is `SNOMED` for 2,123,382 rows, `HCPCS` for 613 and
  `ICD9` for 518, with no nulls.
- On copies of the crosswalk, removing a concept, changing a vocabulary to one
  not in `format_map`, or listing a concept twice each stopped the transformer
  with an error. The script refused to write when a vocabulary was missing from
  `format_map`.

### 16. Mapping description

The description in [patient_procedures.yaml](mappings/patient_procedures.yaml)
said "466 of 478 Amsterdam procedure items are mapped to SNOMED concept IDs". In
fact 478 is the number of rows in the AMSTEL file, which covers 428 items, and
466 is the number of rows with a concept of any domain. The description now gives
the figures the pipeline uses: 391 rows with a Procedure-domain concept, for 384
items and 206 concepts.

### 17. AMSTEL mapping in the repository

The AMSTEL procedure mapping,
`ref/AMSTEL/data/mappings/procedureorderitems_item.usagi.csv`, is tracked in git
together with AMSTEL's MIT license and a provenance note. It was added in commit
`5d83991`, which also removed `ref/` from `.gitignore`. The committed copy is
byte-identical to the file at AMSTEL commit `25c58a1` (SHA-256
`2c96b3f2…a86101fe`). The documentation now matches:

- [README.md](README.md): removed the download step (old step 3) and renumbered
  the later steps, so a run is now step 5; removed the troubleshooting row for a
  missing mapping file; added a "Procedure Codes" data note covering coverage,
  codes and the crosswalk; corrected the `patient_procedures` descriptions in the
  Output and progress tables.
- [GUIDE_FOR_CLIF_PROJECT.md](GUIDE_FOR_CLIF_PROJECT.md): the
  `patient_procedures` limitation no longer calls the mapping an ignored local
  file, and describes the codes.
- [PROJECT_GUIDE.md](PROJECT_GUIDE.md): the `ref/` layout shows which parts are
  committed, and the new script and crosswalk are listed.

Coverage, measured against the full `procedureorderitems.csv`:

- The mapping has 478 rows for all 428 source items. The pipeline keeps only rows
  with a non-zero concept in the Procedure domain: 391 rows for 384 items,
  covering 2,124,022 of the 2,188,626 orders (97.0%).
- The 44 dropped items (64,604 orders) map to Measurement, Observation, Device or
  Provider concepts, or are unmapped.
- 7 items map to two concepts each, so their orders produce two rows.

## 2026-12-03: deterministic tie-breaks

**Trigger:** the full pipeline was run twice on 2026-12-03, at 10:25 and at
10:51, with the same code (commit `7ade011`) and the same data. 14 tables came
out with identical content, but two did not:

- `respiratory_support`: 76 timestamps changed ventilator (`Servo-i/U` against
  `Servo-i/U (2nd)`), and 3 of them also changed mode.
- `patient_assessments`: 495 GCS totals changed, by 1 to 9 points.

Where several source records shared a timestamp, the transformers kept one with
`unique(..., keep="first")` or `.first()`. These keep whichever row Polars sees
first, and the streaming engine does not fix row order.
[Fix 3](#3-deterministic-choice-when-several-items-fill-one-column) had made the
numeric ventilator pivot deterministic, but not these record picks. `ecmo_mcs`
used the same pattern, although its output happened not to change.

Each pick now follows an explicit order:

|   # | Change                                                                                         | Files                                                                                  | Keys with conflicting records |
| --: | ---------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- | ----------------------------: |
|  18 | Ventilator mode: the first-listed item, then the most recent entry, then the lowest `valueid`  | `respiratory_support.py`, `respiratory_support.yaml`                                   |                505 timestamps |
|  19 | O2 device: the highest level of support, then the most recent entry, then the lowest `valueid` | `respiratory_support.py`, `respiratory_support.yaml`                                   |              5,017 timestamps |
|  20 | GCS and BPS totals: one record per component, chosen as in AmsterdamUMCdb's `gcs.sql`          | `patient_assessments.py`, `patient_assessments.yaml`                                   |   3,860 GCS and 12 BPS totals |
|  21 | `ecmo_mcs`: numeric values as in fix 3, IABP by item order, ECMO type by name                  | `ecmo_mcs.py`, `ecmo_mcs.yaml`                                                         |      7 values, 23 IABP starts |
|  22 | New helper `pick_first()`; documentation                                                       | `utils.py`, `README.md`, `GUIDE_FOR_CLIF_PROJECT.md`, `respiratory_support_mapping.md` |                          none |

**Status:** adopted on 2026-12-03 and open to review. The item orders and
precedence lists are in the mapping YAML files.

Row counts are unchanged. Values change only at these keys, and only where the
old, arbitrary pick differed from the rule.

### 18. Ventilator mode

**Why:** 505 of the 15,700,796 timestamps with a ventilator mode have two or more
conflicting mode records:

- 91 come from two ventilator items: Servo-i/U (12290) with its second-ventilator
  item 12347 "Ventilatie Mode (Set) (2)" at 80 timestamps in 7 admissions, Evita
  1 with Evita 4 at 8, and Servo-i/U with an Evita at 3.
- 414 are one item charted with two modes at the same time, mostly on the Evita 1
  (329) and the Evita 4 (62). The most frequent pairs are `CPAP` with `CPAP_ASB`
  (100), `ASB` with `CPAP` (82), `ASB` with `CPAP_ASB` (70) and `CPPV_Assist`
  with `Pressure Controled` (44).

The records differ in `mode_name` at 427 of these timestamps and in
`mode_category` at 137. No conflict mixes an invasive with a non-invasive mode,
so `device_category` is not affected.

**What:** each timestamp keeps one mode record, chosen in this order:

1. The item listed first in `mode_items`: Servo-i/U (12290), Servo-i/U (2nd)
   (12347), Evita 4 (6685), Evita 1 (9534), BiPAP Vision (12376). This is the
   "first-listed item wins" rule of fix 3.
2. The most recent entry (highest `updatedat`), as in AmsterdamUMCdb's `gcs.sql`
   and this repository's `hospital_diagnosis` ranking.
3. The lowest `valueid`, which is the first option in the ventilator's mode list.

Step 3 decides most same-item conflicts, because those records were entered
together and never corrected: `updatedat` equals `registeredat` in all 832 of
their rows, and step 2 separates only 58 of the 414. Step 3 is a fixed fallback,
not a clinical judgement. The mode lists of all three ventilators put most
controlled modes before spontaneous ones (Evita 1: `IPPV` 1, `CPPV_Assist` 4,
`ASB` 7, `CPAP` 8, `CPAP_ASB` 9), so in mixed pairs it usually keeps the
controlled mode, for example `CPPV_Assist` over `CPAP_ASB`.

**Alternatives considered:**

- Most recent entry first: it separates only 54 of the 91 conflicts between two
  ventilator items.
- Ranking modes by level of support: CLIF defines no such ranking for
  `mode_category`, and most conflicts are between modes of the same category.

### 19. O2 device

**Why:** 5,017 of the 642,233 timestamps with an O2-device record (item 8189
"Toedieningsweg") have two or three different devices. 4,977 of them have no
ventilator mode, so the pick sets the row's `device_name` and `device_category`.
At 3,587 timestamps the devices fall into different CLIF categories. Most are two
devices used together:

| Devices                              | CLIF categories           | Timestamps |
| ------------------------------------ | ------------------------- | ---------: |
| Diep Nasaal + O2-bril                | Nasal Cannula             |        927 |
| Diep Nasaal + Kapje                  | Nasal Cannula + Face Mask |        885 |
| Diep Nasaal + Kinnebak               | Nasal Cannula + Face Mask |        437 |
| Kapje + O2-bril                      | Face Mask + Nasal Cannula |        401 |
| Kinnebak + O2-bril                   | Face Mask + Nasal Cannula |        396 |
| Diep Nasaal + Non-Rebreathing masker | Nasal Cannula + Face Mask |        365 |

**What:** each timestamp keeps one O2-device record, chosen in this order:

1. The highest level of support, in the order clifpy uses to rank devices for the
   respiratory SOFA score (`DEVICE_RANK_DICT` in `clifpy/utils/sofa_polars.py`,
   commit `1abce93`): IMV, NIPPV, CPAP, High Flow NC, Face Mask, Trach Collar,
   Nasal Cannula, Other, Room Air. The list is `o2_device_precedence` in the
   YAML.
2. The most recent entry.
3. The lowest `valueid`.

When oxygen is given through two devices at once, the one with more support
describes the level of respiratory support, and it is the device clifpy's SOFA
score would count. Step 2 separates only 12 of the 5,017 timestamps. At 2,707 of
the 4,977 timestamps without a mode, a face mask now wins over a nasal cannula.

### 20. GCS and BPS totals

**Why:** every component row stays in the output, but a total needs one score per
component. At 3,860 of the 241,366 GCS totals, at least one component was
recorded more than once with different scores, and a different pick could move
the total by up to 12 points (median 4). Per component there are 2,517 such
timestamps for eye, 2,407 for motor and 2,949 for verbal. Most pair a bedside
item with one of the NICE registry items (19635–19640): for eye, 2,261 pair 6732
"Actief openen van de ogen" with 19638 "E_EMV_NICE_Opname", and 125 pair the NICE
items 19635 and 19638. 12 of the 60,078 BPS totals have the same problem (14
component conflicts, all recorded by nurses).

**What:** AmsterdamUMCdb's own
[`gcs.sql`](https://github.com/AmsterdamUMC/AmsterdamUMCdb/blob/5422b94/amsterdamumcdb/sql/common/legacy/gcs.sql)
keeps one record per `(admissionid, measuredat)`, in this order:

1. Who recorded it ("prefer documentation by senior staff/SOFA trained staff"):
   `ICV_Medisch Staflid`, `ICV_Medisch`, `ANES_Anesthesiologie`,
   `ICV_Physician assistant`, `ICH_Neurochirurgie`, `ICV_IC-Verpleegkundig`,
   `ICV_MC-Verpleegkundig`, then anyone else.
2. The most recent `updatedat` ("prefer most recent updates/corrections").
3. The highest score.

The totals now use this order for each component. `gcs.sql` sorts whole
combinations of eye, motor and verbal records, but it compares each component's
keys separately, so the result is the same as choosing each component on its own,
which is what the pipeline does. BPS uses the same order. The list is
`total_component_precedence` in the YAML.

**Evidence:** staff rank decides 963 of the eye conflicts, 906 of the motor and
1,179 of the verbal ones; the most recent entry decides 1,531, 1,475 and 1,738;
the highest score decides the remaining 23, 26 and 32. For BPS, the most recent
entry decides all 14.

**Effect:** the kept record is a NICE registry item at about 90% of the
conflicting component timestamps (eye 2,299 of 2,517, motor 2,247 of 2,407,
verbal 2,702 of 2,949), because the registry items are entered by physicians, and
usually later. At 3,334 of the conflicting timestamps a total can be formed both
from bedside items alone and from registry items alone. The two differ in both
directions (registry minus bedside: median −1 point, interquartile range −6 to
+3), and the kept total equals the registry total at 2,987 of them. See
[Known issues](#known-issues-not-addressed).

### 21. `ecmo_mcs`

- **Numeric values:** the pivot took `first()` within each timestamp. It now uses
  the rule of fix 3: the earliest-listed item, then the lowest value. Each column
  has one item, so only duplicate rows matter. 7 item-timestamps have two
  different values, for example blood flow 3.7 and 365 L/min, and sweep 2.4 and
  77 L/min. In these two the higher value is not plausible, and the lowest value
  keeps 3.7 and 2.4.
- **IABP:** the two IABP process items, 10430 "IABP" and 9164 "IABP femoralis",
  start at the same time 23 times. The item listed first in `iabp_itemids`,
  10430, now wins, so `device_name` is "IABP".
- **ECMO type:** 213 timestamps have repeated type records. They all agree, but
  the pick is now by name, so it cannot depend on row order.

### 22. Helper and documentation

- [utils.py](clif_etl/utils.py): the new
  `pick_first(lf, key, order_by, descending)` keeps one row per key, the first in
  an explicit order, with nulls last. It sorts inside each group of a `group_by`,
  so the result does not depend on input order. All the picks above use it,
  except the numeric pivots, which use ordered `min()` aggregations as in fix 3.
- [GUIDE_FOR_CLIF_PROJECT.md](GUIDE_FOR_CLIF_PROJECT.md): a new "Conflicting
  Records" section says not to use `unique(keep="first")`, `.first()` or
  `.last()` to choose among records. New checklist items: make that choice
  independent of row order, and build a new table twice to confirm identical
  content. Updated limitations for `respiratory_support` and
  `patient_assessments`.
- [README.md](README.md): progress-table notes for `respiratory_support` and
  `patient_assessments`. The Output section says that rebuilding a table gives
  the same content, while row order and file size vary.
- [respiratory_support_mapping.md](mappings/respiratory_support_mapping.md): the
  precedence section covers modes and O2 devices.
- Comments in the three YAML files. The `patient_assessments.yaml` description
  now cites the upstream `gcs.sql`, because the local `ref/AmsterdamUMCdb/` path
  it named is not in the repository.

### Verification

- **Synthetic test:** a small dataset in the AmsterdamUMCdb layout, with a
  constructed tie for each rule and each of its steps, went through the three
  transformers with the CSV rows in 8 orders: as written, reversed, and 6
  shuffles. All 8 gave identical output, and all 17 expected winners were picked.
  On its own, `pick_first()` chose the same row in all 720 orderings of a 6-row
  example.
- **Reproducibility on the full dataset:** the three tables were built twice,
  with Polars' default 15 threads and with `POLARS_MAX_THREADS=6`. Row order and
  file size differed (267,626,638 and 273,612,833 bytes for
  `respiratory_support`), but the content was identical, comparing
  order-independent hashes of every row.
- **Correctness on the full dataset:** an independent recomputation from the
  source, which sorts eagerly instead of using `pick_first()`, reproduces the
  winner at all 505 conflicting mode timestamps and all 4,977 conflicting O2
  timestamps without a mode, and every GCS (241,366) and BPS (60,078) total.
- **Changes from the previous output** (the 10:51 run): row counts are unchanged.
    - `respiratory_support` changed at 2,817 timestamps, all of them with
      conflicting mode or O2 records: `device_name` 2,588, `device_category`
      1,799, `mode_name` 235, `mode_category` 73.
    - `patient_assessments` changed in 3,395 GCS totals and 8 BPS totals, and
      nowhere else.
    - `ecmo_mcs` changed in 3 ECMO rows and 23 IABP rows.
- **Performance:** the three tables took 4.1 minutes with peak memory of 15.0 GB,
  against about 3.9 minutes before; `respiratory_support` took 159 s instead of
  150 s.

## 2026-12-03: zero-length ADT stays

|   # | Change                                                                   | Files                                                          |         Rows changed |
| --: | ------------------------------------------------------------------------ | -------------------------------------------------------------- | -------------------: |
|  23 | ADT records whose `out_dttm` equals `in_dttm` are dropped; documentation | `adt.py`, `adt.yaml`, `README.md`, `GUIDE_FOR_CLIF_PROJECT.md` | 3 `adt` rows removed |

**Status:** dropping the zero-length stays was requested on 2026-12-03. Keeping
the three hospitalizations and their destination rows was adopted while
implementing it, and is open to review.

### 23. Zero-length ADT stays

**Why:** the
[CLIF 2.1 ETL guide](https://clif-icu.com/etl-guide/etl-guide-2.1.0)'s steps for
`adt` say "Remove zero-duration stays: Filter out records where
`in_dttm == out_dttm`" (step 4a). Its checks require `out_dttm > in_dttm` for all
records, and no duplicates of the composite key (`hospitalization_id`,
`in_dttm`). In `admissions.csv`, three admissions have `dischargedat` equal to
`admittedat`: 557, 4333 and 15814, all `IC` episodes. Their ICU rows failed both
checks. clifpy 2.1.0's validator reported 3 rows where `in_dttm` is not strictly
before `out_dttm`, and 2 duplicate keys: 557 and 15814 were discharged to VU
wards (MICV and SCCH), so their destination rows started at the same instant.

**What:** the ADT transformer drops ICU/MC episode records whose `out_dttm`
equals `in_dttm`. Destination records have a null `out_dttm` and are not
affected. Short stays are kept; the shortest remaining ones are three 1-minute
stays.

**Kept:**

- The three `hospitalization` rows, unchanged. The guide's check for that table
  is `discharge_dttm ≥ admission_dttm`, so a zero-length hospitalization is
  allowed.
- The destination rows of 557 and 15814 (`stepdown`, `VU afdeling MICV` and
  `VU afdeling SCCH`), which start at the recorded discharge time. Admission 4333
  ended in death (`Overleden`), so it has no destination row and now has no ADT
  row at all.
- The clinical data of the three admissions: 1,864 rows in 9 tables, including
  789 vitals, 740 labs and 82 `respiratory_support` rows. Their vitals continue
  for 48 (557), 46 (4333) and 20 hours (15814) after admission, so the recorded
  discharge times are probably wrong, rather than the stays empty. See
  [Known issues](#known-issues-not-addressed).

**Alternatives considered:**

- Dropping the three hospitalizations from every table: the guide's rule applies
  to ADT records, and this would discard 1,864 rows of clinical data.
- Replacing the discharge time with the last charted time: the source does not
  record when these stays ended, and the times it does record conflict; for 4333,
  86 vitals are charted after the recorded time of death.
- Dropping the two destination rows as well: they are not zero-duration, and the
  source records the destination.

**Effect:** `adt` has 42,295 rows instead of 42,298. 19,067 of them are ICU rows
with `location_type` `general_icu` (19,070 before). All other rows are unchanged,
including the 19,192 destination rows.

### Verification

- `adt` was rebuilt on the full dataset. The old and new outputs differ by
  exactly the three zero-length ICU rows, comparing all columns and treating both
  as multisets.
- No row has `out_dttm` at or before `in_dttm`, and (`hospitalization_id`,
  `in_dttm`) is unique.
- clifpy 2.1.0's validator no longer reports the chronological-order violation or
  the duplicate composite keys. Its other 6 findings are unchanged: missing
  `out_dttm` (the open-ended destination rows), mCIDE coverage gaps, and category
  distribution shifts.
- clifpy's encounter stitching still links the 23,106 hospitalizations into
  22,742 encounter blocks, and 4333 keeps its own block.
- No other table was rebuilt: `hospitalization` and the clinical tables do not
  read the ADT output.

## 2026-12-03: formatting and lint

|   # | Change                                                 | Files                                    | Output tables affected |
| --: | ------------------------------------------------------ | ---------------------------------------- | ---------------------- |
|  24 | Prettier and ruff formatting; ruff lint findings fixed | 16 files in `mappings/`, 11 Python files | none                   |

**Status:** requested on 2026-12-03. The wording of the re-wrapped comments and
docstrings was chosen while implementing it, and is open to review, as is whether
to restore the aligned layout of the inline YAML lists with `# prettier-ignore`.

### 24. Formatting and lint

**Why:** the files now match the repository's own formatter settings
(`.prettierrc.toml`, `[tool.ruff]` in `pyproject.toml`), and `ruff check` passes.

**What:**

- **Prettier** reformatted 15 YAML files and `respiratory_support_mapping.md` in
  `mappings/`. In the YAML, folded text is re-wrapped at 100 columns, trailing
  comments have one space before them, and 104 inline `{ itemid: … }` entries
  longer than 100 columns now span several lines, so the hand-aligned columns are
  gone. In the Markdown, prose is re-wrapped at 81 columns and table columns are
  aligned. The other Markdown and YAML files already matched.
- **Ruff formatting:** all Python files were already formatted, with sorted
  imports.
- **Ruff lint:**
    - The unused import `field` was removed from `mapping.py`.
    - The unused variable `trach_admissions` was removed from
      `respiratory_support.py`. It was computed for a filter that was never
      written; the left join that follows covers every row.
    - In `crrt_therapy.py`, the condition `pl.col("_has_mft") == True` became
      `pl.col("_has_mft")`.
    - 24 lines over 88 characters: comments and docstrings were re-wrapped, and
      long strings split into adjacent parts.

**Effect:** none on the outputs.

### Verification

- The 15 YAML files load to identical data with `yaml.safe_load`, including key
  order and types, and keep all 679 comments.
- `respiratory_support_mapping.md` renders to identical HTML with cmark-gfm,
  GitHub's renderer.
- The Python syntax trees are identical except for the three lint fixes above and
  the wording of three docstrings. The split strings parse to the same values.
- `_has_mft` is a Boolean column (`.any()` per timestamp, null after the left
  join), so both conditions are true, false or null for the same rows. On
  synthetic data with all three cases, Polars 1.39.3 gave identical output.
- The pipeline was not rerun.

## 2026-12-04: TOML formatting with tombi

|   # | Change                                     | Files                                                                                  | Output tables affected |
| --: | ------------------------------------------ | -------------------------------------------------------------------------------------- | ---------------------- |
|  25 | TOML formatted with tombi instead of taplo | `pyproject.toml`, `.prettierrc.toml`, `.vscode/settings.json`, `.taplo.toml` (removed) | none                   |

**Status:** requested on 2026-12-04. Sorting the `[project]` keys alphabetically
was chosen while implementing it, and is open to review.

### 25. TOML formatting with tombi

**Why:** the lab's cocoa, cotorra, CLIF-preprocessing and CLIF-eICU repositories
format TOML with [tombi](https://github.com/tombi-toml/tombi), and this
repository now uses the same settings.

**What:**

- `.taplo.toml` was removed, and tombi's settings went into `[tool.tombi]` in
  `pyproject.toml`: keys and sub-tables indented by 4 spaces, `=` signs aligned,
  a space inside array brackets, LF line endings and 80 columns. Schemas are off
  (`[tool.tombi.schema]`), so tombi neither checks `pyproject.toml` against a
  schema nor reorders its keys.
- `.vscode/settings.json` formats TOML with tombi's VS Code extension
  (`tombi-toml.tombi`) instead of Even Better TOML. `tombi format`, on PyPI, does
  the same from the command line.
- tombi reformatted both TOML files. The `[project]` table of `pyproject.toml` is
  now indented and aligned like the `[tool.ruff]` tables, and `.prettierrc.toml`
  has a blank line before each `[overrides.options]` table. The `[project]` keys
  were also sorted alphabetically by hand, as `.taplo.toml`'s `reorder_keys`
  asked; tombi leaves key order alone.

**Effect:** none on the outputs.

### Verification

- Both files load to the same data with Python's `tomllib`, apart from the new
  `[tool.tombi]` table, and the dependency list keeps its order.
- tombi 1.11.4, the version in the VS Code extension, finds nothing to change
  (`tombi format --check`) and nothing to report (`tombi lint`). Prettier 3.7.4
  still reads its settings from `.prettierrc.toml`.
- `uv lock --check` passes.
- The pipeline was not rerun.

## Known issues not addressed

These were identified in the reviews above and deliberately left for a later
decision:

- **Blood-gas specimen type:** all blood gases are labelled arterial. About 4% of
  the specimen records in `freetextitems` (itemid 11646) are venous or mixed
  venous. About 1% hold other entries such as "volgt" (follows), "Vervalt"
  (cancelled) or "ZIE-OPM" (see comment).
- **Drug mapping approximations:** terlipressin is mapped to `vasopressin`,
  thiopental to `pentobarbital`, esketamine to `ketamine`, and piperacillin to
  `piperacillin_tazobactam`. The enteral colistin, tobramycin and amphotericin B
  used for selective digestive decontamination are grouped with
  `CMS_sepsis_qualifying_antibiotics`.
- **CLIF 2.1 conformance gaps remaining after the 2026-12-02 fixes**, as checked
  against clifpy's 2.1 schemas and the CLIF 2.1 data dictionary. Each has no
  correct CLIF 2.1 value, or needs a decision about the data:
    - **Medication categories with no CLIF 2.1 equivalent:** `flucloxacillin`
      (item 7227, 12,072 intermittent rows); CLIF lists cloxacillin,
      dicloxacillin, oxacillin and nafcillin, but not flucloxacillin. `naloxone`
      (item 7212, 156 intermittent rows) is a category in CLIF 3.0 but not in
      2.1. `alteplase` (item 6963, 99 continuous rows) is a 2.1 category for
      intermittent medications only.
    - **Code formats:** `diagnosis_code_format` is `AMSTERDAM_APACHE`, where CLIF
      2.1 allows only `ICD10CM` and `ICD9CM`. `procedure_code_format` is `SNOMED`
      for 203 of the 206 procedure concepts and `ICD9` for 2 (see
      [fix 15](#15-procedure-codes)), where CLIF 2.1 allows only `CPT`,
      `ICD10PCS` and `HCPCS`. The source has no ICD, CPT or HCPCS codes of its
      own. The procedure codes come from AMSTEL's mapping, which assigns no CPT
      or ICD-10-PCS codes; its one HCPCS code is already a permitted format.
    - **`hospitalization.age_at_admission`** is a decimal (age-group midpoints
      such as 28.5, and 80 for `80+`), where CLIF 2.1 specifies an integer.
    - **Open-ended destination rows:** the 19,192 post-ICU destination rows in
      `adt` have a null `out_dttm`. This is by design (see the
      [guide](GUIDE_FOR_CLIF_PROJECT.md#adt-is-icumc-centered)); CLIF 2.1 lists
      `out_dttm` as required but does not say whether it may be null.
    - **`output`** has no CLIF 2.1 schema in clifpy, so it was not checked.
- **Zero-length admissions:** admissions 557, 4333 and 15814 have
  `discharge_dttm` equal to `admission_dttm` in `hospitalization`, although their
  vitals continue for 20 to 48 hours. Their zero-length ICU rows were dropped
  from `adt` ([fix 23](#23-zero-length-adt-stays)). As a result, 4333 has no ADT
  row, and a join on ADT times places the ICU data of 557 and 15814 in their
  stepdown destination rows. Whether to estimate their discharge times has not
  been decided.
- **NICE registry items in GCS totals:** the six NICE registry items
  (19635–19640, 227,931 rows, mostly entered by physicians) are mapped as GCS
  components alongside the bedside items, as in `gcs.sql`. Where a registry item
  and a bedside item disagree at the same timestamp, the `gcs.sql` precedence
  keeps the registry item about 90% of the time
  ([fix 20](#20-gcs-and-bps-totals)). Whether registry entries should feed
  `gcs_total`, or appear as component rows at all, has not been decided.
- **Memory:** `vitals` holds about 13 GiB in memory before it is written. Run it
  separately on machines with 24 GiB of RAM or less.
- **Deprecated Polars APIs:** `replace(..., default=)` and
  `collect(streaming=True)` work on the locked Polars 1.39.3 but print
  deprecation warnings.
