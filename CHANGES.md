# Changes

This file records the changes made on 2026-12-01 before the first full local run of the AmsterdamUMCdb - version Rembrandt → CLIF 2.1 pipeline, the [CLIF 2.1 schema fixes of 2026-12-02](#2026-12-02-clif-21-schema-fixes), and the [procedure code fixes of 2026-12-03](#2026-12-03-procedure-codes). Each entry gives what changed, why, and the effect on the outputs. Evidence figures were measured on the full AmsterdamUMCdb - version Rembrandt dataset unless stated otherwise.

## Summary

| # | Change | Files | Output tables affected |
|---:|---|---|---|
| 1 | Input path points at `./AmesDB` | `config.yaml` | all (configuration only) |
| 2 | Source CSVs converted from Windows-1252 to UTF-8 (new script) | `scripts/convert_to_utf8.py`, source data in `AmesDB/` | every table with source text |
| 3 | Deterministic choice when several items fill one column | `respiratory_support.py`, `crrt_therapy.py`, their YAMLs | `respiratory_support`, `crrt_therapy` |
| 4 | Complete dose-rate units for continuous medications | `medication_admin_continuous.py` and `.yaml` | `medication_admin_continuous` |
| 5 | Four incorrect ventilator item mappings removed | `respiratory_support.yaml` | `respiratory_support` |
| 6 | Zero urine output kept | `output.py` | `output` |
| 7 | Duplicate HCO₃ mapping (`carbon_dioxide`) removed | `labs.yaml` | `labs` |
| 8 | kPa blood-gas items added, converted to mmHg | `labs.yaml` | `labs` |
| 9 | Documentation brought in line with the changes | `README.md`, `GUIDE_FOR_CLIF_PROJECT.md`, `PROJECT_GUIDE.md`, `respiratory_support_mapping.md` | none |

`vitals`, `patient`, `hospitalization` and `adt` are not affected by any of these changes.

## 1. Input path

**What:** in [config.yaml](config.yaml), `input_path` changed from `/home/vchaudha/CLIF-AmsterdamUMCdb/AmsterdamUMCdb_files` to `./AmesDB`. The path is resolved relative to the config file.

**Why:** the old path only existed on the original author's server. `load_config` raises an error if the input path is missing, so the pipeline, including `--dry-run`, failed on every other machine. `./AmesDB` is the layout the README already documents.

## 2. Source CSVs converted to UTF-8

**What:** added [scripts/convert_to_utf8.py](scripts/convert_to_utf8.py). It converts `drugitems`, `listitems`, `freetextitems`, `procedureorderitems` and `processitems` from Windows-1252 to UTF-8 in place, and moves each original to `AmesDB/original_cp1252/`. Before converting, it classifies every non-ASCII byte sequence in the file:

- It refuses files that mix encodings.
- It refuses files containing bytes that have no Windows-1252 meaning.
- It skips files that are already UTF-8, so re-running it is safe.
- It never overwrites an existing backup.

`admissions.csv` is plain ASCII. `numericitems.csv` (80 GB) is not converted because the pipeline reads only its numeric columns.

**Why:** the legacy CSVs store non-ASCII characters as single Windows-1252 bytes, but every transformer reads CSVs as UTF-8 (`encoding="utf8-lossy"`), which turned those characters into U+FFFD (`�`). On the full dataset this affected:

- 4,214 medication rows whose dose unit was `�g` instead of `µg`
- 115,931 assessment rows (e.g. `Ge�ntubeerd`)
- 2,163 diagnosis names (e.g. `Respiratoire insuffici�ntie`)

Codes, categories and numeric values were not affected. A scan of all five files found no valid UTF-8 sequences at all, so a whole-file conversion was safe.

**Result** (run on 2026-12-01):

| File | Characters converted | Size before → after (bytes) | Most frequent characters |
|---|---:|---|---|
| `drugitems.csv` | 344,864 | 818,558,125 → 818,902,989 | è, µ, ï, ä, ö, °, ë |
| `listitems.csv` | 2,212,040 | 2,840,658,401 → 2,842,870,442 | ë, é, ï, ö, è, ó, ’ |
| `freetextitems.csv` | 69 | 52,253,520 → 52,253,589 | ë, ï, é, è, ì |
| `procedureorderitems.csv` | 4,132 | 208,347,366 → 208,351,498 | ë, é, ï |
| `processitems.csv` | 1,745 | 13,046,999 → 13,048,744 | ë |

Each file grew by exactly one byte per converted character, plus one more for the single `’`, which takes three bytes in UTF-8. To revert, move the files in `AmesDB/original_cp1252/` back to `AmesDB/`.

## 3. Deterministic choice when several items fill one column

**What:** in `respiratory_support` and `crrt_therapy`, each source item gets a priority equal to its position in the YAML list. When several items fill the same CLIF column at the same `(admissionid, measuredat)`, the pivot keeps the non-null value of the earliest-listed item. Duplicate rows of a single item resolve to the lowest value. The selection uses two `min()` aggregations. Both YAML files now start their item list with an "ORDER MATTERS" comment.

The existing YAML order produces these preferences:

| CLIF column | Preferred item | Over |
|---|---|---|
| `tidal_volume_obs` | 12275 Exp. tidal volume | 12277 Insp. tidal volume |
| `minute_vent_obs` | 12273 Exp. minuut volume | 12276 Insp. minuut volume |
| `resp_rate_set` | 12283 Adem Frequentie (Set) | 12287 SIMV Frequentie (Set) |
| `pre_filter_replacement_fluid_rate` | 20710 MFT pre-dilution flow | 14848 MFT total substitution flow, then 12452 (old system) |

**Why:** the pivot previously took `first()` after an unordered join, so which value survived depended on row order inside Polars. Reversing two input rows in a synthetic test flipped `tidal_volume_obs` from 450 to 520 mL. In the full dataset the collisions are frequent, and the values really differ:

| Pair | Timestamps with both items | Values differ | Median difference | 90th percentile |
|---|---:|---:|---:|---:|
| Exp./insp. tidal volume | 15,612,649 | 15,339,661 | 19 mL | 107 mL |
| Exp./insp. minute volume | 15,620,136 | 13,886,433 | 0.3 L/min | 0.9 L/min |
| Set RR / SIMV RR | 212 | 128 | 6 /min | 19 /min |
| CRRT pre-dilution / total substitution | 11,222 | 11,222 | 2,100 mL/h | 2,100 mL/h |

Expiratory (exhaled) volumes are the values conventionally reported as observed tidal and minute volume.

**Effect:** row counts are unchanged by this change. Values change wherever the old arbitrary pick was the non-preferred item.

## 4. Dose-rate units for continuous medications

**What:** `med_dose_unit` is now built from the dose unit, then `/kg` when `doserateperkg = 1`, then `/` and the time unit of `doserateunit`. Two maps in [medication_admin_continuous.yaml](mappings/medication_admin_continuous.yaml) translate the Dutch spellings:

- dose units: `µg` → `mcg`, `IE` → `u`
- time units: `uur` → `hr`, `min` → `min`, `dag` → `day`

Other units (`mg`, `g`, `ml`) pass through unchanged. The target spellings are the ones clifpy's unit parser recognises. The dose values themselves are not converted.

**Why:** for continuous infusions, `drugitems.dose` is a rate. AmsterdamUMCdb's own `vasopressors_inotropes.sql` reads `doserateperkg` and `doserateunitid` the same way. Previously `med_dose_unit` was `doseunit` alone, so all 1,161,296 rows had an incomplete unit:

- 827,231 rows labelled `mg` were mg per hour.
- 281,970 rows labelled `IE` were units per hour.
- `µg` covered µg/kg/min, µg/min and µg/hour.

**Effect:** see the unit distribution under [Verification](#verification). The 277 per-day rows keep `/day` as recorded; clifpy's converter only parses `/hr` and `/min`, so it will flag them. The 137 `IE` rows with no rate unit become `u`.

**Not changed:** `medication_admin_intermittent`, where `med_dose_unit` is an amount (e.g. `mg`) and stays as recorded.

## 5. Four ventilator item mappings removed

**What:** removed these entries from [respiratory_support.yaml](mappings/respiratory_support.yaml) and recorded each exclusion as a comment there and in [respiratory_support_mapping.md](mappings/respiratory_support_mapping.md):

| Item | Was mapped to | Evidence that the mapping was wrong |
|---|---|---|
| 8852 `Pmax` (Evita) | `pressure_control_set` | It is the pressure limit: median 39 mbar, against 14 cmH₂O for the real pressure-control item 12285 |
| 8856 `Flow trigger ASB` (Evita) | `pressure_support_set` | It is a flow-trigger sensitivity recorded in l/min (median 1), not a pressure |
| 12293 `Backup druk (Set)` (Servo) | `peak_inspiratory_pressure_set` | It is the apnea-backup pressure, which applies only if backup ventilation starts (10.1M rows) |
| 12297 `T peep (Set)` (Servo Bi-Vent) | `inspiratory_time_set` | It is the time at the low (PEEP) pressure level, i.e. the expiratory phase (10,221 rows) |

**Effect:** `peak_inspiratory_pressure_set` now has no source item and is null. `pressure_control_set`, `pressure_support_set` and `inspiratory_time_set` keep their other items (12285, 12286 and 9532). Timestamps where one of the removed items was the only item recorded no longer produce a row.

## 6. Zero urine output kept

**What:** in [output.py](clif_etl/transformers/output.py), the filter `output_volume > 0` became `output_volume >= 0`.

**Why:** a recorded 0 mL means no urine was produced (for example anuria). Dropping it made those hours look like missing data, which biases urine-output measures such as oliguria criteria. This affected 28,869 rows. The single negative value is still dropped.

## 7. Duplicate HCO₃ mapping removed

**What:** removed the second `labs.yaml` entry for itemid 9992 (`Act.HCO3 (bloed)` as `carbon_dioxide`, order category `bmp`). The item is still mapped once, as `bicarbonate`.

**Why:** the duplicate emitted every HCO₃ result twice. `carbon_dioxide` is not a lab category in CLIF 2.1, 2.2 or 3.0, and CLIF's `bicarbonate` category already lists CO2/HCO3 as examples.

## 8. kPa blood-gas items added

**What:** added two `labs.yaml` entries:

- 21213 `PCO2 (bloed) - kPa`, mapped to `pco2_arterial`
- 21214 `PO2 (bloed) - kPa`, mapped to `po2_arterial`

Both use reference unit mmHg and `conversion_factor: 7.50061683`, the factor AmsterdamUMCdb's own `pO2_pCO2_FiO2.sql` uses.

**Why:** these results (9,464 PCO₂ and 9,392 PO₂, almost all from 2010–2016) were missing from the labs output. The mmHg items already mapped contain no kPa rows (all are `unitid` 173), so nothing else needed converting.

**Limitation (unchanged):** like the other blood-gas items, these are labelled arterial whatever the specimen type. See [Known issues not addressed](#known-issues-not-addressed).

## 9. Documentation

- [README.md](README.md): added an "Encoding" data note; updated the progress-table notes for `labs`, `respiratory_support`, `medication_admin_continuous` and `output`, and the row counts and sizes of re-run tables. Rewrote the run instructions so they work from a fresh checkout:
  - **Prerequisites:** uv instead of a separate Python install; measured disk space; memory needs.
  - **Usage:** seven steps. Step 2 covers the two-stage extraction of `numericitems` and its expected size. Step 3 downloads the AMSTEL file pinned to commit `25c58a1`, whose content is identical to the tested file. Step 4 is the UTF-8 conversion. Step 5 is a table of configuration settings. Step 6 covers running, including building `vitals` separately on low-memory machines and the fact that misspelled `--tables` names are skipped silently. Step 7 is an output check.
  - **New Troubleshooting section,** including a guarded one-byte fix for the malformed ZIP64 record in the official `numericitems.zip`.
  - **Formatting:** removed the `{#…}` heading attributes, which GitHub renders literally, so the internal links work on GitHub; added a note that open-ended ranges use their boundary.
  - **Naming:** the README now calls the dataset "AmsterdamUMCdb version Rembrandt" instead of "v1.0.2", in the badge and the text, matching this file.
- [GUIDE_FOR_CLIF_PROJECT.md](GUIDE_FOR_CLIF_PROJECT.md): added an input-file note about the conversion; updated the known limitations for `labs`, `respiratory_support` and `medication_admin_continuous`.
- [PROJECT_GUIDE.md](PROJECT_GUIDE.md): added `scripts/` to the directory layout.
- [respiratory_support_mapping.md](mappings/respiratory_support_mapping.md): marked the four removed items; re-measured their row counts and that of 9532; added a section on precedence when items collide.
- [labs.yaml](mappings/labs.yaml): the description now says 71 items across 42 categories.

## Verification

**Synthetic end-to-end test.** A small synthetic dataset in the AmsterdamUMCdb layout was run through the full pipeline twice, the second time with the colliding input rows in reverse order. `drugitems` and `listitems` were first written as Windows-1252 and converted with the new script. All 18 checks passed:

- Fix 3: expiratory tidal volume and CRRT pre-dilution win in both input orders; a null preferred value falls back to the next item; a duplicate of the same item resolves to the lowest value.
- Fix 4: µg + per kg + min becomes `mcg/kg/min`; mg + dag becomes `mg/day`; IE + uur becomes `u/hr`; IE with no rate unit becomes `u`.
- Fixes 5–8: the four removed items no longer fill their columns; 0 mL urine is kept; HCO₃ appears once; 10 kPa PO₂ becomes 75.0062 mmHg and 5 kPa PCO₂ becomes 37.5031 mmHg.
- Encoding: Windows-1252 text is decoded correctly and no U+FFFD characters remain.

The converter was also tested on crafted files: Windows-1252, mixed, ASCII, undefined bytes, a re-run, and reads split mid-character.

**Performance.** On the first 100M rows of `numericitems.csv`, the original and changed `respiratory_support` transformers took 37 s and 45 s, with peak memory of 8.1 and 7.6 GB.

**Full dataset.** After the conversion, the 12 tables affected by these changes were re-run on the full dataset. They took 12.2 minutes, with peak memory of 14.3 GB on a 24 GiB machine. The "before" counts are the README figures from the original full run.

| Table | Before | After | Change | Explanation |
|---|---:|---:|---:|---|
| `labs` | 10,248,660 | 9,610,074 | −638,586 | 657,442 duplicate HCO₃ rows removed (fix 7), and 9,464 + 9,392 kPa rows added (fix 8) |
| `respiratory_support` | 16,464,183 | 16,458,868 | −5,315 | Timestamps where a removed item was the only one recorded (fix 5) |
| `output` | 1,645,441 | 1,674,310 | +28,869 | Zero-volume urine rows kept (fix 6) |
| `crrt_therapy` | 2,019,666 | 2,019,666 | 0 | Values change only where items collided (fix 3) |
| `medication_admin_continuous` | 1,161,296 | 1,161,296 | 0 | Units change (fix 4) |
| `hospital_diagnosis`, `patient_procedures`, `medication_admin_intermittent`, `patient_assessments`, `position`, `ecmo_mcs`, `code_status` | — | — | 0 | Text decoded correctly (fix 2) |

Other checks on the full outputs:

- No U+FFFD characters remain in any string column of the 12 tables. Before the conversion there were 4,214 in medication dose units, 115,931 in assessment rows and 2,163 in diagnosis names.
- `labs`: there are no `carbon_dioxide` rows, and 9992 appears once (657,442 `bicarbonate` rows). The converted kPa results look physiological: PCO₂ median 41.3 mmHg and PO₂ median 85.5 mmHg, against 41.0 and 93.0 for all items in those categories.
- `respiratory_support`:
  - Each affected column now holds exactly the rows of its remaining source items: `pressure_control_set` 4,069,976 (item 12285), `pressure_support_set` 10,799,693 (12286) and `inspiratory_time_set` 56,260 (9532).
  - `peak_inspiratory_pressure_set` is empty.
  - `tidal_volume_obs` has 15,622,476 values, median 459 mL.
- `medication_admin_continuous` now has 17 distinct dose-rate units. Norepinephrine, for example, is charted mostly in `mg/hr` (260,984 rows), with a few rows in `mcg/min` (193) and `mcg/kg/min` (53).

| `med_dose_unit` | Rows |
|---|---:|
| `mg/hr` | 827,231 |
| `u/hr` | 281,970 |
| `ml/hr` | 49,258 |
| `mcg/kg/min` | 841 |
| `ml/kg/hr` | 811 |
| `mcg/hr` | 273 |
| `mg/day` | 252 |
| `mcg/min` | 232 |
| `u` | 137 |
| `mg/kg/hr` | 110 |
| other (`g/hr`, `mg/min`, `g/day`, `ml/day`, `u/min`, `mcg/kg/hr`, `mg/kg/min`) | 181 |

`vitals`, `patient`, `hospitalization` and `adt` were not re-run because none of these changes affect them.

## 2026-12-02: CLIF 2.1 schema fixes

**Trigger:** the SOFA step of [CLIF-preprocessing](https://github.com/bbj-lab/CLIF-preprocessing) failed on these outputs with `TypeError: Can only merge Series or DataFrame objects, a <class 'NoneType'> was passed`. clifpy's encounter stitching requires `adt.hospital_id`. Without it, stitching raises `ValueError: Missing required columns in ADT DataFrame: ['hospital_id']`, clifpy logs that error and carries on without an encounter mapping, and the SOFA merge then fails.

**Audit:** every output table was then checked against clifpy 2.1.0's CLIF 2.1 schemas and the CLIF 2.1 data dictionary and mCIDE lists. The checks covered required columns, data types, permissible category values, lab reference units, and the medication category-to-group map. The fixes below are the discrepancies with an unambiguous correct value. The rest are listed under [Known issues not addressed](#known-issues-not-addressed).

| # | Change | Files | Rows changed |
|---:|---|---|---:|
| 10 | `adt.hospital_id` added: constant `vumc` | `adt.py`, `adt.yaml` | 42,298 |
| 11 | `adt.location_type` added: `general_icu` on ICU rows, null elsewhere | `adt.py`, `adt.yaml` | 19,070 ICU rows |
| 12 | `patient.language_category` `Unknown` → `Unknown or NA`; `patient.birth_date` added, all null | `patient.py`, `patient.yaml` | 20,109 |
| 13 | pH and INR `reference_unit` `""` → `(no units)` | `labs.yaml` | 878,838 |
| 14 | Medication vocabulary: `imipenem_cilastatin` → `imipenem`, `penicillin_g` → `penicillin`; `magnesium_sulfate` group `fluids_electrolytes` → `others` | `medication_admin_intermittent.yaml`, `medication_admin_continuous.yaml` | 15,148 intermittent, 455 continuous |

### 10. `adt.hospital_id`

`hospital_id` is a required CLIF 2.1 column ("a unique ID to each hospital within a healthsystem"), and clifpy needs it to stitch encounters. AmsterdamUMCdb comes from one hospital, Amsterdam UMC location VUmc; the source's own destination names are "VU afdeling ...". Every row gets the constant `vumc`, set in `adt.yaml`.

### 11. `adt.location_type`

`location_type` is a required CLIF 2.1 column that gives the type of ICU. The data dictionary maps it only for ICU locations, and its examples leave it blank on ward and procedural rows. AmsterdamUMCdb does not record an ICU type. Every ICU row (19,070: the `IC` and `IC&MC` episodes and the ICU destination rows) therefore gets `general_icu`, which CLIF describes as "no restrictions on patient type … choose this if unsure about ICU type details". All other rows (23,228) have a null `location_type`. The ICU destination codes (for example `ICAR` and `ICVI`) could later be mapped to a more specific type if their meanings are confirmed.

### 12. `patient.language_category` and `patient.birth_date`

CLIF 2.1's language vocabulary spells the unknown value `Unknown or NA`, unlike race, ethnicity and sex, which use `Unknown`. `birth_date` is a required CLIF 2.1 column (DATE). AmsterdamUMCdb gives only an age group, so the column is present and all null. clifpy's validator reports this column as "High Missingness". It also reports it as a TIMESTAMP, although the Parquet type is DATE; clifpy reports the same for its own demo data.

### 13. pH and INR reference unit

The CLIF 2.1 lab vocabulary gives `ph_arterial` and `inr` the reference unit `(no units)`. The four items (12310, 6848, 11893, 11894) had an empty string. This affected 685,148 pH and 193,690 INR rows. The other lab units differ from clifpy's spellings only in case (`mg/dL` against `mg/dl`), and clifpy compares units case-insensitively, so they were left alone.

### 14. Medication vocabulary

- **`imipenem` (item 7123, 14,593 rows):** CLIF has no `imipenem_cilastatin` category. Its `imipenem` category lists "IMIPENEM-CILASTATIN" among its examples, and imipenem-relebactam has a category of its own.
- **`penicillin` (item 6871, 555 rows):** CLIF has no `penicillin_g` category. Its `penicillin` category lists "PENICILLIN G" among its examples.
- **`magnesium_sulfate` group (item 9002, 455 rows):** clifpy's 2.1 category-to-group map puts `magnesium_sulfate` in `others`.

### Verification

`adt`, `patient`, `labs`, `medication_admin_continuous` and `medication_admin_intermittent` were re-run on the full dataset, which took 83 s with peak memory of 9.9 GB. For each table:

- Row counts are unchanged.
- The old and new outputs are identical, row for row, in every column other than the ones changed above.
- The schema audit no longer reports the problems fixed here.

clifpy's encounter stitching now succeeds on the new `adt` and the existing `hospitalization`, linking 23,106 hospitalizations into 22,742 encounter blocks.

## 2026-12-03: procedure codes

| # | Change | Files | Rows changed |
|---:|---|---|---:|
| 15 | `procedure_code` is the concept's code (SNOMED CT, HCPCS or ICD-9-CM) instead of its OMOP concept ID, and `procedure_code_format` follows the concept's vocabulary | `patient_procedures.py`, `patient_procedures.yaml`, new `patient_procedures_codes.csv` and `scripts/build_procedure_codes.py` | 2,124,513 |
| 16 | Mapping description corrected | `patient_procedures.yaml` | 0 |
| 17 | Documentation: the AMSTEL mapping is part of the repository | `README.md`, `GUIDE_FOR_CLIF_PROJECT.md`, `PROJECT_GUIDE.md` | 0 |

### 15. Procedure codes

**Why:** the AMSTEL mapping identifies each concept by its OMOP `concept_id` (Usagi's `conceptId` column). The transformer wrote that ID to `procedure_code` and labelled every row `SNOMED`. An OMOP `concept_id` is a database key, not a code: `4147691` is the OMOP ID of SNOMED CT `30549001` "Removal of suture". Looking the concepts up also showed that 3 of the 206 are not SNOMED concepts:

- HCPCS `S0630`, for item 9522 "Removing stitches" (613 rows)
- ICD-9-CM `96.36`, for item 10733 "Flush jejunal tube" (320 rows)
- ICD-9-CM `96.48`, for item 9528 "Supra Pubic Catheter Flushing" (198 rows; the item also maps to a SNOMED concept)

**What:**

- New script [build_procedure_codes.py](scripts/build_procedure_codes.py). It looks every kept concept up in the OMOP vocabulary of an OHDSI WebAPI server, and writes [patient_procedures_codes.csv](mappings/patient_procedures_codes.csv) with each concept's code, name, vocabulary, standard flag, validity and vocabulary version. It was run against the public server `atlas-demo.ohdsi.org` (vocabulary v5.0 27-FEB-25), because Athena refuses automated requests.
- The transformer joins this crosswalk. `procedure_code` is the concept's code, and `procedure_code_format` comes from its vocabulary through a `format_map` in the YAML: `SNOMED` → `SNOMED`, `HCPCS` → `HCPCS`, `ICD9Proc` → `ICD9`. `ICD9` is the spelling CLIF-MIMIC uses.
- The transformer stops with an error if a concept has no code, if its vocabulary has no `format_map` entry, or if the crosswalk lists a concept twice.
- AMSTEL's mapping itself is unchanged. The three non-SNOMED concepts are kept and labelled with their own vocabulary, rather than replaced with SNOMED concepts.

**Checks:**

- All 206 concepts were found. Two have been renamed in later releases ("Plain chest X-ray" is now "Plain X-ray of chest", and "Plain X-ray abdomen" is now "Plain X-ray of abdomen"); the other 204 names match AMSTEL's. `procedure_name` keeps AMSTEL's names.
- All 203 SNOMED codes have a valid check digit and partition identifier. 191 are International Edition codes. The other 12 come from national extensions (9 UK, 2 US, 1 other) and account for 369,956 rows (17.4%), including the most frequent code, `299311000000100` "Checking procedure".
- Four concepts are no longer standard in this vocabulary release: HCPCS `S0630` and three SNOMED concepts. These are `117610000` "Measurement of cardiac output", `168566009` "Plain X-ray facial sinuses" and `90473008` "Anesthesia for MRI scan", together 1,610 rows; the last two have been replaced by newer concepts. They keep the codes AMSTEL chose.
- On the full dataset, `patient_procedures` still has 2,124,513 rows. Translating the previous output's OMOP IDs through the crosswalk reproduces the new output exactly, comparing all columns and treating both as multisets. `procedure_code_format` is `SNOMED` for 2,123,382 rows, `HCPCS` for 613 and `ICD9` for 518, with no nulls.
- On copies of the crosswalk, removing a concept, changing a vocabulary to one not in `format_map`, or listing a concept twice each stopped the transformer with an error. The script refused to write when a vocabulary was missing from `format_map`.

### 16. Mapping description

The description in [patient_procedures.yaml](mappings/patient_procedures.yaml) said "466 of 478 Amsterdam procedure items are mapped to SNOMED concept IDs". In fact 478 is the number of rows in the AMSTEL file, which covers 428 items, and 466 is the number of rows with a concept of any domain. The description now gives the figures the pipeline uses: 391 rows with a Procedure-domain concept, for 384 items and 206 concepts.

### 17. AMSTEL mapping in the repository

The AMSTEL procedure mapping, `ref/AMSTEL/data/mappings/procedureorderitems_item.usagi.csv`, is tracked in git together with AMSTEL's MIT license and a provenance note. It was added in commit `5d83991`, which also removed `ref/` from `.gitignore`. The committed copy is byte-identical to the file at AMSTEL commit `25c58a1` (SHA-256 `2c96b3f2…a86101fe`). The documentation now matches:

- [README.md](README.md): removed the download step (old step 3) and renumbered the later steps, so a run is now step 5; removed the troubleshooting row for a missing mapping file; added a "Procedure Codes" data note covering coverage, codes and the crosswalk; corrected the `patient_procedures` descriptions in the Output and progress tables.
- [GUIDE_FOR_CLIF_PROJECT.md](GUIDE_FOR_CLIF_PROJECT.md): the `patient_procedures` limitation no longer calls the mapping an ignored local file, and describes the codes.
- [PROJECT_GUIDE.md](PROJECT_GUIDE.md): the `ref/` layout shows which parts are committed, and the new script and crosswalk are listed.

Coverage, measured against the full `procedureorderitems.csv`:

- The mapping has 478 rows for all 428 source items. The pipeline keeps only rows with a non-zero concept in the Procedure domain: 391 rows for 384 items, covering 2,124,022 of the 2,188,626 orders (97.0%).
- The 44 dropped items (64,604 orders) map to Measurement, Observation, Device or Provider concepts, or are unmapped.
- 7 items map to two concepts each, so their orders produce two rows.

## Known issues not addressed

These were identified in the reviews above and deliberately left for a later decision:

- **Blood-gas specimen type:** all blood gases are labelled arterial. About 4% of the specimen records in `freetextitems` (itemid 11646) are venous or mixed venous. About 1% hold other entries such as "volgt" (follows), "Vervalt" (cancelled) or "ZIE-OPM" (see comment).
- **Drug mapping approximations:** terlipressin is mapped to `vasopressin`, thiopental to `pentobarbital`, esketamine to `ketamine`, and piperacillin to `piperacillin_tazobactam`. The enteral colistin, tobramycin and amphotericin B used for selective digestive decontamination are grouped with `CMS_sepsis_qualifying_antibiotics`.
- **CLIF 2.1 conformance gaps remaining after the 2026-12-02 fixes**, as checked against clifpy's 2.1 schemas and the CLIF 2.1 data dictionary. Each has no correct CLIF 2.1 value, or needs a decision about the data:
  - **Medication categories with no CLIF 2.1 equivalent:** `flucloxacillin` (item 7227, 12,072 intermittent rows); CLIF lists cloxacillin, dicloxacillin, oxacillin and nafcillin, but not flucloxacillin. `naloxone` (item 7212, 156 intermittent rows) is a category in CLIF 3.0 but not in 2.1. `alteplase` (item 6963, 99 continuous rows) is a 2.1 category for intermittent medications only.
  - **Code formats:** `diagnosis_code_format` is `AMSTERDAM_APACHE`, where CLIF 2.1 allows only `ICD10CM` and `ICD9CM`. `procedure_code_format` is `SNOMED` for 203 of the 206 procedure concepts and `ICD9` for 2 (see [fix 15](#15-procedure-codes)), where CLIF 2.1 allows only `CPT`, `ICD10PCS` and `HCPCS`. The source has no ICD, CPT or HCPCS codes of its own. The procedure codes come from AMSTEL's mapping, which assigns no CPT or ICD-10-PCS codes; its one HCPCS code is already a permitted format.
  - **`hospitalization.age_at_admission`** is a decimal (age-group midpoints such as 28.5, and 80 for `80+`), where CLIF 2.1 specifies an integer.
  - **Zero-length ICU episodes:** 3 ICU rows in `adt` have `out_dttm` equal to `in_dttm`. For 2 of them, the post-ICU destination row starts at the same instant, so the key (`hospitalization_id`, `in_dttm`) repeats. The CLIF 2.1 ETL guidance says to drop zero-duration stays.
  - **Open-ended destination rows:** the 19,192 post-ICU destination rows in `adt` have a null `out_dttm`. This is by design (see the [guide](GUIDE_FOR_CLIF_PROJECT.md#adt-is-icumc-centered)); CLIF 2.1 lists `out_dttm` as required but does not say whether it may be null.
  - **`output`** has no CLIF 2.1 schema in clifpy, so it was not checked.
- **Memory:** `vitals` holds about 13 GiB in memory before it is written. Run it separately on machines with 24 GiB of RAM or less.
- **Deprecated Polars APIs:** `replace(..., default=)` and `collect(streaming=True)` work on the locked Polars 1.39.3 but print deprecation warnings.
