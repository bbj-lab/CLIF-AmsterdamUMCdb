# Respiratory Support Mapping: AmsterdamUMCdb → CLIF 2.1

## Overview

The CLIF `respiratory_support` table is a **wide** longitudinal table with 26
columns capturing simultaneous ventilator settings and observed parameters.
Amsterdam stores this data in **long** format across 3 source tables, requiring a
pivot transformation.

---

## CLIF Columns → Amsterdam Source Mapping

### Core Columns

| CLIF Column        | Type     | Amsterdam Source     | ItemID(s)                   | Table                  | Status                                  |
| ------------------ | -------- | -------------------- | --------------------------- | ---------------------- | --------------------------------------- |
| hospitalization_id | VARCHAR  | admissionid          | —                           | all                    | MAPPED                                  |
| recorded_dttm      | DATETIME | measuredat           | —                           | listitems/numericitems | MAPPED (ms offset → datetime)           |
| device_name        | VARCHAR  | ventilator name      | 8848                        | listitems              | MAPPED (Evita 1, Evita 4, Bipap Vision) |
| device_id          | VARCHAR  | —                    | —                           | —                      | NOT AVAILABLE                           |
| device_category    | VARCHAR  | DERIVED              | —                           | —                      | DERIVED from mode + O2 device rules     |
| vent_brand_name    | VARCHAR  | ventilator name      | 8848                        | listitems              | MAPPED (same as device_name)            |
| mode_name          | VARCHAR  | raw mode text        | 6685/9534/12290/12347/12376 | listitems              | MAPPED                                  |
| mode_category      | VARCHAR  | DERIVED              | —                           | —                      | DERIVED from mode_name mapping          |
| tracheostomy       | INT      | Tracheostoma process | 12635                       | processitems           | MAPPED (start/stop intervals → 0/1)     |

### Numeric Settings (_set)

| CLIF Column                                       | Amsterdam ItemID | Amsterdam Name                | Rows  | Conversion                                                                         |
| ------------------------------------------------- | ---------------- | ----------------------------- | ----- | ---------------------------------------------------------------------------------- |
| fio2_set                                          | 6699             | FiO2 % (Evita)                | 977K  | ÷100 (% → fraction)                                                                |
| fio2_set                                          | 12279            | O2 concentratie (Servo)       | 15.6M | ÷100                                                                               |
| fio2_set                                          | 12369            | SET %O2 (BiPAP Vision)        | 373   | ÷100                                                                               |
| fio2_set                                          | 16246            | Zephyros FiO2                 | 239   | ÷100                                                                               |
| lpm_set                                           | 8845             | O2 l/min                      | 579K  | none                                                                               |
| lpm_set                                           | 10387            | Zuurstof toediening (bloed)   | 24    | none                                                                               |
| lpm_set                                           | 18587            | Zuurstof toediening           | 99    | none                                                                               |
| tidal_volume_set                                  | 8851             | Tidal Volume (Set) (Evita)    | 268K  | none (ml)                                                                          |
| tidal_volume_set                                  | 12291            | Teugvolume (Set) (Servo)      | 15.6M | none (ml)                                                                          |
| resp_rate_set                                     | 12283            | Adem Frequentie (Set) (Servo) | 15.6M | none (/min)                                                                        |
| resp_rate_set                                     | 12287            | SIMV Frequentie (Set) (Servo) | 1.9M  | none (/min)                                                                        |
| pressure_control_set                              | 12285            | PC boven PEEP (Set) (Servo)   | 4.1M  | none (cmH2O)                                                                       |
| _(not mapped; was pressure_control_set)_          | 8852             | Pmax (Evita)                  | 57.5K | Pressure limit, not a pressure-control level: median 39 mbar vs 14 cmH2O for 12285 |
| pressure_support_set                              | 12286            | PS boven PEEP (Set) (Servo)   | 10.8M | none (cmH2O)                                                                       |
| _(not mapped; was pressure_support_set)_          | 8856             | Flow trigger ASB (Evita)      | 45.4K | Flow-trigger sensitivity in l/min (median 1), not a pressure                       |
| flow_rate_set                                     | 8849             | Insp. Flow max (Evita)        | 267K  | none (l/min)                                                                       |
| _(not mapped; was peak_inspiratory_pressure_set)_ | 12293            | Backup druk (Set) (Servo)     | 10.1M | Apnea-backup pressure, not the set peak pressure; the column is now unpopulated    |
| inspiratory_time_set                              | 9532             | Tinspiratie (Evita)           | 56.3K | none (seconds)                                                                     |
| _(not mapped; was inspiratory_time_set)_          | 12297            | T peep (Set) (Servo Bi-Vent)  | 10.2K | Time at the low (PEEP) pressure level, i.e. the expiratory phase                   |
| peep_set                                          | 8862             | PEEP/CPAP (Evita)             | 975K  | none (mbar ≈ cmH2O)                                                                |
| peep_set                                          | 12284            | PEEP (Set) (Servo)            | 15.6M | none (cmH2O)                                                                       |

### Numeric Observations (_obs)

| CLIF Column                   | Amsterdam ItemID | Amsterdam Name                  | Rows  | Conversion    |
| ----------------------------- | ---------------- | ------------------------------- | ----- | ------------- |
| tidal_volume_obs              | 12275            | Exp. tidal volume (Servo)       | 15.6M | none (ml)     |
| tidal_volume_obs              | 12277            | Insp. tidal volume (Servo)      | 15.6M | none (ml)     |
| tidal_volume_obs              | 8872             | Tidal Volume Spirometer (Evita) | 13    | none (ml)     |
| resp_rate_obs                 | 8873             | Ademfrequentie (Evita)          | 977K  | none (/min)   |
| resp_rate_obs                 | 12266            | Ademfreq. (Servo)               | 15.6M | none (/min)   |
| plateau_pressure_obs          | 8878             | Plateau druk (Evita)            | 163K  | none (cmH2O)  |
| plateau_pressure_obs          | 12280            | Pauze druk (Servo)              | 15.6M | none (cmH2O)  |
| peak_inspiratory_pressure_obs | 8877             | Peak druk (Evita)               | 977K  | none (cmH2O)  |
| peak_inspiratory_pressure_obs | 12281            | Piek druk (Servo)               | 15.6M | none (cmH2O)  |
| peep_obs                      | 8879             | PEEP (gemeten) (Evita)          | 916K  | none (cmH2O)  |
| peep_obs                      | 12301            | PEEP tot (Servo)                | 7.3K  | none (cmH2O)  |
| minute_vent_obs               | 12273            | Exp. minuut volume (Servo)      | 15.6M | none (liters) |
| minute_vent_obs               | 12276            | Insp. Minuut volume (Servo)     | 15.6M | none (liters) |
| mean_airway_pressure_obs      | 12278            | Mean luchtweg druk (Servo)      | 15.6M | none (cmH2O)  |

Row counts for 8852, 8856, 9532, 12293 and 12297 were re-measured on the full
dataset (2026-12-01). The other counts have not been re-audited.

### Precedence when items collide

Several items can fill the same column at the same `(admissionid, measuredat)`.
The item listed first in `respiratory_support.yaml` wins. Null values are
skipped, and duplicate rows of a single item resolve to the lowest value.

This matters most for the Servo observations. Expiratory and inspiratory tidal
volume (12275, 12277) are both present at about 15.6M timestamps and differ at
98% of them (median 19 mL; 10% differ by more than 107 mL). Minute volume
(12273, 12276) behaves the same way. The expiratory values are listed first and
are therefore used.

Mode and O2-device records from `listitems` are also reduced to one per
timestamp, with a fixed precedence (CHANGES.md fixes 18 and 19):

- **Ventilator mode:** the item listed first in `mode_items` wins, so Servo-i/U
  (12290) beats its second-ventilator item 12347, followed by Evita 4, Evita 1
  and BiPAP Vision. Records of the same item go to the most recent entry
  (`updatedat`), then to the lowest `valueid`, which is the first option in the
  ventilator's mode list. 505 timestamps have conflicting mode records: 91 from
  two ventilator items and 414 from one item charted with two modes at once, such
  as `CPAP` and `CPAP_ASB`.
- **O2 device (8189):** the device with the highest level of support wins, in the
  order of `o2_device_precedence` (clifpy's device ranking for the respiratory
  SOFA score), then the most recent entry, then the lowest `valueid`. 5,017
  timestamps record two or three devices, usually two used together, such as a
  nasal cannula with a face mask.

---

## Mode Category Mapping

### Servo-i/U Ventilator (itemid 12290, 12347)

| Amsterdam Mode | CLIF mode_category                |
| -------------- | --------------------------------- |
| VC             | Assist Control-Volume Control     |
| VC (trig)      | Assist Control-Volume Control     |
| VC (No trig)   | Assist Control-Volume Control     |
| PC             | Pressure Control                  |
| PC (No trig)   | Pressure Control                  |
| PC in NIV      | Pressure Control                  |
| PRVC           | Pressure-Regulated Volume Control |
| PRVC (trig)    | Pressure-Regulated Volume Control |
| PRVC (No trig) | Pressure-Regulated Volume Control |
| SIMV(VC)+PS    | SIMV                              |
| SIMV(PC)+PS    | SIMV                              |
| PS/CPAP        | Pressure Support/CPAP             |
| PS/CPAP (trig) | Pressure Support/CPAP             |
| PS/CPAP in NIV | Pressure Support/CPAP             |
| VS             | Volume Support                    |
| Bi Vente       | Other                             |
| NAVA           | Other                             |
| Stand By       | EXCLUDE                           |

### Evita 4 Ventilator (itemid 6685)

| Amsterdam Mode | CLIF mode_category            |
| -------------- | ----------------------------- |
| CPPV           | Assist Control-Volume Control |
| CPPV/ASSIST    | Assist Control-Volume Control |
| IPPV           | Assist Control-Volume Control |
| IPPV/ASSIST    | Assist Control-Volume Control |
| ASB            | Pressure Support/CPAP         |
| CPAP           | Pressure Support/CPAP         |
| CPAP/ASB       | Pressure Support/CPAP         |
| MMV            | Pressure Support/CPAP         |
| MMV/ASB        | Pressure Support/CPAP         |
| SIMV/ASB       | SIMV                          |
| BIPAP          | Other                         |
| BIPAP/ASB      | Other                         |
| BIPAP-SIMV/ASB | SIMV                          |

### Evita 1 Ventilator (itemid 9534)

| Amsterdam Mode     | CLIF mode_category            |
| ------------------ | ----------------------------- |
| IPPV               | Assist Control-Volume Control |
| IPPV_Assist        | Assist Control-Volume Control |
| CPPV               | Assist Control-Volume Control |
| CPPV_Assist        | Assist Control-Volume Control |
| ASB                | Pressure Support/CPAP         |
| CPAP               | Pressure Support/CPAP         |
| CPAP_ASB           | Pressure Support/CPAP         |
| MMV                | Pressure Support/CPAP         |
| MMV_ASB            | Pressure Support/CPAP         |
| SIMV               | SIMV                          |
| SIMV_ASB           | SIMV                          |
| BIPAP              | Other                         |
| Pressure Controled | Pressure Control              |

### BiPAP Vision (itemid 12376)

| Amsterdam Mode | CLIF mode_category    | device_category override |
| -------------- | --------------------- | ------------------------ |
| CPAP           | Pressure Support/CPAP | CPAP                     |
| BIPAP          | Pressure Support/CPAP | NIPPV                    |

---

## Device Category Derivation Rules

Priority order (first match wins):

| Rule | Condition                                                                         | device_category |
| ---- | --------------------------------------------------------------------------------- | --------------- |
| 1    | Mode is NIV (PC in NIV, PS/CPAP in NIV)                                           | NIPPV           |
| 2    | BiPAP Vision with BIPAP mode                                                      | NIPPV           |
| 3    | BiPAP Vision with CPAP mode                                                       | CPAP            |
| 4    | Any Servo/Evita mode (non-NIV, non-Stand By)                                      | IMV             |
| 5    | O2 device = DL-tube (valueid 15)                                                  | IMV             |
| 6    | O2 device = CPAP (valueid 16)                                                     | CPAP            |
| 7    | O2 device = Trach.stoma (11), Kunstneus (4), Spreekcanule (18), Spreekklepje (19) | Trach Collar    |
| 8    | O2 device = Non-Rebreathing masker (17), Kapje (3), Kinnebak (8)                  | Face Mask       |
| 9    | O2 device = O2-bril (7), Nasaal (2), Diep Nasaal (1)                              | Nasal Cannula   |
| 10   | O2 device = B.Lucht (12)                                                          | Room Air        |
| 11   | O2 device = Waterset (10), Nebulizer (9), Ambu (13), Guedel (14)                  | Other           |

---

## Not Mappable / Gaps

| CLIF Column  | Status              | Reason                                                            |
| ------------ | ------------------- | ----------------------------------------------------------------- |
| device_id    | NOT AVAILABLE       | Amsterdam has no unique physical device identifiers               |
| High Flow NC | NOT DISTINGUISHABLE | Amsterdam doesn't code HFNC separately from regular nasal cannula |

---

## Data Volume Summary

| Source              | Respiratory Rows   | Notes                                               |
| ------------------- | ------------------ | --------------------------------------------------- |
| numericitems.csv    | ~162M              | 35 itemids across 17 CLIF columns                   |
| listitems.csv       | ~16.3M             | Mode entries (15.7M Servo + 86K Evita + O2 devices) |
| processitems.csv    | ~1.9K              | Tracheostomy intervals only                         |
| **Expected output** | **~16M wide rows** | After pivot, one row per (admissionid, measuredat)  |

## Unit Notes

- **FiO2**: Amsterdam stores as percentage (0-100), CLIF expects fraction
  (0.0-1.0). Divide by 100.
- **Pressures**: Evita uses mbar, Servo uses cmH2O. Clinically equivalent (1 mbar
  ≈ 1.02 cmH2O). No conversion needed.
- **All other numeric values**: Units match CLIF expectations (ml, l/min, /min,
  seconds, liters).
