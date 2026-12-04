# Decisions

This file ranks the decisions behind the AmsterdamUMCdb version Rembrandt → CLIF
2.1 conversion by how much they shape the output data, most important first. It
summarises [CHANGES.md](CHANGES.md), which has the evidence and verification for
each change. Figures are from the full dataset, as reported there or in the
documents it links to.

**How the decisions are ranked:**

1. How much they change values that common analyses rely on: severity scores,
   ventilation, vasopressor and renal measures, and cohort definitions.
2. How many rows they touch.
3. Whether there was a real choice. Judgement calls rank above fixes that had one
   correct answer, even fixes that unblocked downstream tools.

Open questions are ranked with the rest, by the effect of the current behaviour.

**IDs** are permanent labels. They follow the ranking of 2026-12-04 and do not
change if the order does.

**Status:** _Adopted_ means made while implementing a change, and open to review.
_Requested_ means asked for by the project owner. _Open_ means not decided yet;
the entry describes the current behaviour.

## Summary

| ID   | Decision                                                                  | Scale                                    | Status                       |
| ---- | ------------------------------------------------------------------------- | ---------------------------------------- | ---------------------------- |
| D-1  | Continuous medication doses carry their rate unit; values stay as charted | all 1,161,296 rows                       | Adopted                      |
| D-2  | Four ventilator items that measure something else are no longer mapped    | 10.1M wrong set peak pressures removed   | Adopted                      |
| D-3  | A fixed item order decides when several items fill one column             | tidal volumes differ at 15.3M timestamps | Adopted                      |
| D-4  | All blood gases are labelled arterial                                     | about 4% of specimens are venous         | Open                         |
| D-5  | Medication category approximations, including SDD antibiotics             | not measured                             | Open                         |
| D-6  | Zero urine output is kept                                                 | 28,869 rows                              | Adopted                      |
| D-7  | Procedure codes come from the OMOP vocabulary                             | all 2,124,513 rows                       | Adopted; code format Open    |
| D-8  | GCS and BPS totals follow AmsterdamUMCdb's `gcs.sql`                      | 3,860 GCS totals; 227,931 registry rows  | Adopted; registry items Open |
| D-9  | No choice among records depends on row order                              | identical content on rebuild             | Adopted                      |
| D-10 | Binned age, weight and height become midpoints                            | every admission                          | Open                         |
| D-11 | Source CSVs are converted to UTF-8 in place                               | 122,308 corrupted text values            | Adopted                      |
| D-12 | The O2 device with the most support wins                                  | 5,017 timestamps                         | Adopted                      |

[Lower-impact decisions](#lower-impact-decisions) D-13 to D-18 follow the ranked
entries.

## Decisions in order of importance

### D-1 Continuous medication doses carry their rate unit

_Adopted 2026-12-01 · `medication_admin_continuous` ·
[CHANGES.md fix 4](CHANGES.md#4-dose-rate-units-for-continuous-medications)_

**Decision:** `med_dose_unit` is the dose unit, then `/kg` when the dose is per
kilogram, then `/` and the time unit: for example `mcg/kg/min` or `mg/hr`. Dutch
spellings become the ones clifpy's unit parser recognises (`µg` → `mcg`, `IE` →
`u`, `uur` → `hr`, `dag` → `day`). Dose values stay as charted and are not
converted.

**Why:** for continuous infusions, `drugitems.dose` is a rate, and
AmsterdamUMCdb's own `vasopressors_inotropes.sql` reads it that way. Before, all
1,161,296 rows carried only the amount unit: 827,231 rows labelled `mg` were mg
per hour, 281,970 labelled `IE` were units per hour, and `µg` covered µg/kg/min,
µg/min and µg/hour.

**Impact:** every continuous infusion, including the vasopressor doses behind the
cardiovascular SOFA score. Because values are not converted, analyses must
convert them: norepinephrine is charted mostly in `mg/hr` (260,984 rows), so a
dose in mcg/kg/min needs a weight, which is only known as a binned midpoint
(D-10). The 277 per-day rows keep `/day`, which clifpy's converter does not
parse.

### D-2 Four ventilator items that measure something else are no longer mapped

_Adopted 2026-12-01 · `respiratory_support` ·
[CHANGES.md fix 5](CHANGES.md#5-four-ventilator-item-mappings-removed)_

**Decision:** these items were removed from the mapping:

- 8852 `Pmax` (Evita), mapped to `pressure_control_set`, is the pressure limit:
  median 39 mbar, against 14 cmH₂O for the pressure-control item 12285.
- 8856 `Flow trigger ASB` (Evita), mapped to `pressure_support_set`, is a
  flow-trigger sensitivity in l/min.
- 12293 `Backup druk (Set)` (Servo), mapped to `peak_inspiratory_pressure_set`,
  is the apnea-backup pressure, which applies only if backup ventilation starts
  (10.1M rows).
- 12297 `T peep (Set)` (Servo Bi-Vent), mapped to `inspiratory_time_set`, is the
  time at the low (PEEP) pressure level, i.e. the expiratory phase (10,221 rows).

**Impact:** ventilator settings are the basis of most mechanical-ventilation
analyses, and these values described a different quantity from their column.
`peak_inspiratory_pressure_set` has no source item left and is empty. The other
three columns keep only their correct items (12285, 12286 and 9532).
`respiratory_support` has 5,315 fewer rows: timestamps where a removed item was
the only one recorded.

### D-3 A fixed item order decides when several items fill one column

_Adopted 2026-12-01 · `respiratory_support`, `crrt_therapy` ·
[CHANGES.md fix 3](CHANGES.md#3-deterministic-choice-when-several-items-fill-one-column)_

**Decision:** when several items fill the same CLIF column at the same time, the
non-null value of the item listed first in the YAML wins, and duplicate rows of
one item resolve to the lowest value. The current order prefers:

- expiratory over inspiratory tidal volume (12275 over 12277) and minute volume
  (12273 over 12276);
- the set respiratory rate over the SIMV rate (12283 over 12287);
- for `pre_filter_replacement_fluid_rate`, the MFT pre-dilution flow (20710) over
  the total substitution flow (14848), then the old system (12452).

**Why:** the pivot kept whichever value Polars saw first, so the result depended
on row order; in a synthetic test, reversing two rows changed a tidal volume from
450 to 520 mL. Collisions are frequent and the values differ. Expiratory and
inspiratory tidal volume differ at 15,339,661 of the 15,612,649 timestamps that
have both (median 19 mL, 90th percentile 107 mL). The two CRRT flows differ at
all 11,222 shared timestamps (median 2,100 mL/h). Expiratory volumes are the ones
conventionally reported as observed.

**Impact:** observed tidal and minute volumes, and so tidal volume per kg of
predicted body weight, which also depends on the binned height (D-10); and the
CRRT replacement rate, and so the delivered CRRT dose. The order is a judgement
call, set by the item lists in the YAML ("ORDER MATTERS").

### D-4 All blood gases are labelled arterial

_Open · `labs` ·
[CHANGES.md known issues](CHANGES.md#known-issues-not-addressed)_

**Current behaviour:** every blood gas is mapped to an arterial category, such as
`po2_arterial`, whatever the specimen. About 4% of the specimen records in
`freetextitems` (itemid 11646) are venous or mixed venous, and about 1% hold
other entries, such as "volgt" (follows) or "Vervalt" (cancelled).

**Impact:** a venous PO₂ read as arterial gives a falsely low PaO₂/FiO₂ ratio,
which feeds the respiratory SOFA score and hypoxaemia and ARDS criteria. The kPa
results added in D-14 are labelled the same way.

**To decide:** whether to use the specimen records to separate venous from
arterial samples.

### D-5 Medication category approximations, including SDD antibiotics

_Open · `medication_admin_intermittent`, `medication_admin_continuous` ·
[CHANGES.md known issues](CHANGES.md#known-issues-not-addressed)_

**Current behaviour:**

- The enteral colistin, tobramycin and amphotericin B used for selective
  digestive decontamination (SDD) are grouped with
  `CMS_sepsis_qualifying_antibiotics`.
- Terlipressin is mapped to `vasopressin`, thiopental to `pentobarbital`,
  esketamine to `ketamine`, and piperacillin to `piperacillin_tazobactam`.
- Three categories are not in CLIF 2.1: `flucloxacillin` (item 7227, 12,072
  intermittent rows), `naloxone` (item 7212, 156 rows; a CLIF 3.0 category), and
  `alteplase` as a continuous medication (item 6963, 99 rows; CLIF 2.1 has it
  only for intermittent ones).

**Impact:** SDD is routine care in many Dutch ICUs. If it was given often here,
counting it as a sepsis-qualifying antibiotic would mark many patients as treated
with antibiotics in sepsis definitions that use this group. How many rows and
patients this affects has not been measured, and that figure decides how high
this item belongs. Counting terlipressin as vasopressin mixes two drugs with
different doses. Analyses that select drugs by CLIF 2.1 category miss the 12,072
flucloxacillin rows.

### D-6 Zero urine output is kept

_Adopted 2026-12-01 · `output` ·
[CHANGES.md fix 6](CHANGES.md#6-zero-urine-output-kept)_

**Decision:** a recorded urine output of 0 mL is kept; the filter changed from
`> 0` to `>= 0`. The single negative value is still dropped.

**Why:** 0 mL means no urine was produced, for example in anuria. Dropping it
made those hours look like missing data. 28,869 rows were affected: `output` has
1,674,310 rows instead of 1,645,441.

**Impact:** the zero hours are the ones that define oliguria and anuria, so they
matter most for urine-output criteria such as KDIGO acute kidney injury and the
renal SOFA score.

### D-7 Procedure codes come from the OMOP vocabulary

_Adopted 2026-12-03; code format open · `patient_procedures` ·
[CHANGES.md fix 15](CHANGES.md#15-procedure-codes) and
[fix 17](CHANGES.md#17-amstel-mapping-in-the-repository)_

**Decision:** `procedure_code` is the concept's own code, translated from
AMSTEL's OMOP concept IDs through a committed crosswalk,
[patient_procedures_codes.csv](mappings/patient_procedures_codes.csv).
`scripts/build_procedure_codes.py` built it from the OMOP vocabulary (v5.0
27-FEB-25) of the public OHDSI WebAPI server, because Athena refuses automated
requests. `procedure_code_format` follows each concept's vocabulary. AMSTEL's
mapping, which is committed to the repository, is used as it is:

- Only concepts in the Procedure domain are kept: they cover 2,124,022 of the
  2,188,626 orders (97.0%).
- Three non-SNOMED concepts keep their own vocabularies, HCPCS `S0630` and
  ICD-9-CM `96.36` and `96.48` (1,131 rows), rather than being replaced with
  SNOMED concepts.
- AMSTEL's procedure names are kept, and so are four concepts that are no longer
  standard.

**Why:** the transformer wrote the OMOP `concept_id`, a database key, to
`procedure_code`, and labelled every row `SNOMED`. For example, `4147691` is the
OMOP ID of SNOMED CT `30549001` "Removal of suture".

**Impact:** all 2,124,513 rows. Analyses that select procedures by code can now
work; before, no row held a real code.

**Open:** CLIF 2.1 allows only `CPT`, `ICD10PCS` and `HCPCS` as procedure code
formats. 203 of the 206 concepts are `SNOMED` and 2 are `ICD9`, and the source
has no CPT or ICD-10-PCS codes.

### D-8 GCS and BPS totals follow AmsterdamUMCdb's `gcs.sql`

_Adopted 2026-12-03; NICE registry items open · `patient_assessments` ·
[CHANGES.md fix 20](CHANGES.md#20-gcs-and-bps-totals)_

**Decision:** every component row stays in the output. For a total, each
component uses one record, chosen in the order of AmsterdamUMCdb's `gcs.sql`: who
recorded it (senior and SOFA-trained staff first), then the most recent entry,
then the highest score. BPS totals use the same order.

**Why:** at 3,860 of the 241,366 GCS totals, a component was recorded more than
once with different scores, and the pick could move the total by up to 12 points
(median 4). The old pick depended on row order: two runs of the same code gave
495 different totals.

**Impact:** GCS feeds the CNS component of SOFA. Compared with the previous
output, 3,395 GCS totals and 8 BPS totals changed. Most conflicts pair a bedside
item with one of the six NICE registry items (19635–19640), and the order keeps
the registry item at about 90% of them, because physicians enter those, usually
later.

**Open:** whether the NICE registry entries (227,931 rows) should feed
`gcs_total`, or appear as component rows at all. At 3,334 timestamps a total can
be formed both from bedside items alone and from registry items alone, and the
two differ in both directions (registry minus bedside: median −1 point,
interquartile range −6 to +3).

### D-9 No choice among records depends on row order

_Adopted 2026-12-03 · several tables ·
[CHANGES.md fixes 18–22](CHANGES.md#2026-12-03-deterministic-tie-breaks)_

**Decision:** wherever several source records compete for one value, an explicit
order decides, never the order in which Polars reads the rows;
`unique(keep="first")`, `.first()` and `.last()` are not used for this. The
helper `pick_first()` applies the order, and the
[guide](GUIDE_FOR_CLIF_PROJECT.md) asks for each new table to be built twice to
confirm identical content. Besides D-3, D-8 and D-12, the rule covers:

- **Ventilator mode:** the first-listed ventilator item, then the most recent
  entry, then the lowest `valueid`, which is the first option in the ventilator's
  mode list. 505 of 15,700,796 timestamps have conflicting modes. None mixes an
  invasive with a non-invasive mode, so `device_category` is unaffected.
  Rejected: putting the most recent entry first, which separates only 54 of the
  91 conflicts between two ventilator items; and ranking modes by level of
  support, which CLIF does not define.
- **`ecmo_mcs`:** numeric values as in D-3, IABP by item order (23 simultaneous
  starts), and ECMO type by name.

**Why:** on 2026-12-03, two full runs with the same code and data gave different
`respiratory_support` (76 timestamps changed ventilator) and
`patient_assessments` (495 GCS totals) outputs.

**Impact:** results no longer depend on how a run happens to order rows. Rebuilt
with 15 and with 6 threads, the three affected tables had identical content; row
order and file size still vary.

### D-10 Binned age, weight and height become midpoints

_Open · `hospitalization`, `vitals` ·
[CHANGES.md known issues](CHANGES.md#known-issues-not-addressed) and
[README](README.md#range-columns)_

**Current behaviour:** AmsterdamUMCdb records age, weight and height only as
groups, such as `60-69` or `80+`. The `range_handling` setting in `config.yaml`
turns closed groups into their midpoint, so `age_at_admission` is a decimal such
as 28.5. Open-ended groups use their boundary, so `80+` becomes 80; the
`open_high_add` and `open_low_subtract` settings in `config.yaml` are not applied
yet.

**Impact:** age enters almost every analysis, and weight and height enter
weight-based doses (D-1) and predicted body weight (D-3). Everyone in the `80+`
group is 80, which understates the age of the oldest patients.

**Open:** CLIF 2.1 specifies an integer `age_at_admission`; how to round, or
which convention to use, has not been decided.

### D-11 Source CSVs are converted to UTF-8 in place

_Adopted 2026-12-01 · every table with source text ·
[CHANGES.md fix 2](CHANGES.md#2-source-csvs-converted-to-utf-8)_

**Decision:** [convert_to_utf8.py](scripts/convert_to_utf8.py) converts
`drugitems`, `listitems`, `freetextitems`, `procedureorderitems` and
`processitems` from Windows-1252 to UTF-8, and moves the originals to
`AmesDB/original_cp1252/`. It refuses files that mix encodings or contain bytes
with no Windows-1252 meaning. `numericitems.csv` (80 GB) is not converted,
because the pipeline reads only its numeric columns. Each new copy of the data
must be converted before the pipeline runs.

**Why:** the transformers read CSVs as UTF-8, which turned every non-ASCII
character into `�`: 4,214 medication dose units (`�g` instead of `µg`), 115,931
assessment rows and 2,163 diagnosis names.

**Impact:** text in every table built from these files. Codes, categories and
numeric values were not affected, but the 4,214 `�g` units would not have matched
D-1's unit map.

### D-12 The O2 device with the most support wins

_Adopted 2026-12-03 · `respiratory_support` ·
[CHANGES.md fix 19](CHANGES.md#19-o2-device)_

**Decision:** when several O2 devices are recorded at one time (item 8189), the
one with the most support wins, in the order clifpy uses to rank devices for the
respiratory SOFA score: IMV, NIPPV, CPAP, High Flow NC, Face Mask, Trach Collar,
Nasal Cannula, Other, Room Air. Next comes the most recent entry, then the lowest
`valueid`.

**Why:** 5,017 of the 642,233 timestamps with an O2-device record have two or
three devices, usually used together, such as a nasal cannula with a face mask.
At 4,977 of them there is no ventilator mode, so the pick sets `device_name` and
`device_category`. The device with more support describes the level of
respiratory support, and it is the one clifpy's SOFA score would count.

**Impact:** at 2,707 timestamps a face mask now wins over a nasal cannula.
Compared with the previous output, `device_category` changed at 1,799 timestamps.

## Lower-impact decisions

- **D-13 CLIF 2.1 schema fixes** (Adopted 2026-12-02;
  [fixes 10–14](CHANGES.md#2026-12-02-clif-21-schema-fixes)). `adt.hospital_id`
  is the constant `vumc`, which clifpy needs for encounter stitching and the SOFA
  step. ICU rows (19,067) get `location_type` `general_icu`, because no ICU type
  is recorded. `language_category` is `Unknown or NA`, `birth_date` is empty, pH
  and INR have the unit `(no units)` (878,838 rows), and three medication
  categories were renamed to CLIF 2.1 names (15,603 rows).
- **D-14 kPa blood gases added** (Adopted 2026-12-01;
  [fix 8](CHANGES.md#8-kpa-blood-gas-items-added)). Items 21213 and 21214 are
  converted to mmHg with AmsterdamUMCdb's factor 7.50061683, which adds 18,856
  results, almost all from 2010–2016.
- **D-15 Open-ended destination rows** (Open;
  [guide](GUIDE_FOR_CLIF_PROJECT.md#adt-is-icumc-centered)). The 19,192 post-ICU
  destination rows in `adt` are inferred from the discharge destination and have
  no `out_dttm`. CLIF 2.1 lists `out_dttm` as required, but does not say whether
  it may be null.
- **D-16 Zero-length ICU stays dropped** (Requested 2026-12-03, details Adopted;
  [fix 23](CHANGES.md#23-zero-length-adt-stays)). Three `adt` rows whose
  `out_dttm` equals `in_dttm` are dropped. The three hospitalizations and their
  1,864 rows of clinical data are kept. Whether to estimate their discharge times
  is open.
- **D-17 Diagnosis code format** (Open;
  [known issues](CHANGES.md#known-issues-not-addressed)). `diagnosis_code_format`
  is `AMSTERDAM_APACHE`. CLIF 2.1 allows only ICD-10-CM and ICD-9-CM, and the
  source has no ICD codes.
- **D-18 Duplicate HCO₃ mapping removed** (Adopted 2026-12-01; fix 7 in
  [CHANGES.md](CHANGES.md)). Every HCO₃ result was also emitted as
  `carbon_dioxide`, which is not a CLIF category; 657,442 `labs` rows were
  removed.

Not listed separately: fixes 1, 9, 16, 24 and 25 do not change the outputs
(configuration, documentation and formatting), and fixes 17, 21 and 22 are
covered by D-7 and D-9. The memory needs of `vitals` and the deprecated Polars
APIs, listed under the known issues, are operational rather than data decisions.

## Keeping this file current

When a decision is made or changed, record it in CHANGES.md as before and update
its entry here. A new decision gets the next free ID and is placed by rank.
