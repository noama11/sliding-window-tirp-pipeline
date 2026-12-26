# Methods - facts for writing

## 1. Data
- Atrial fibrillation patients: 88,547 in the export. The user confirmed on 2026-12-26 that the AF cohort was verified.
- Event data `raw_events.csv`: 14.2 GB (labs, blood pressure, drug purchases, diagnoses).
- Static data: 489,902 rows. NOAC data: 47,527 of the patients have a record.
- Stroke outcomes are usable up to the end of 2022. Later years are incomplete.

## 2. Patients, strict design (for the flow chart)

| Step | Patients |
| --- | --- |
| In the pattern matrix, 2013-2019 | 83,982 |
| Removed: died before 2020 | 29,736 |
| **Study cohort** | **54,246**, of whom 4,076 (7.51%) had a stroke in 2020-2022 |
| of the cohort: stroke already in 2013-2019 | 6,736 |
| Development set (70%) | 37,972, 2,853 strokes |
| Test set (30%) | 16,274, 1,223 strokes |

## 3. Features
- **Static (17):** age, sex, comorbidities, Charlson index (CCI), NOAC quality score, NOAC treatment, prior ischemic
  stroke. PVD is always zero and is dropped.
- **Patterns (50):** Mediator turns raw values into states and trends; KarmaLego finds their time-interval
  patterns. 2,773 patterns appear in at least 20% of patients. In every fold they are tested again between
  stroke and no-stroke training patients (Z-test, FDR 5%), and the 50 largest differences are kept.
- **Simple features (check A):** last, mean and count of 26 labs and vital signs; blood thinner purchases and
  gaps; full stroke history.

## 4. Model and statistics
- XGBoost: 100 trees, depth 4, learning rate 0.05. Full settings: `config_k7y3.yaml`. No tuning was done.
- 70/30 split by patient, stratified by outcome, seed 42; 5-fold cross-validation in the development set.
- Models are compared by paired bootstrap over patients.
- Check B: each first stroke in 2014-2019 is matched with up to 3 patients (same sex, birth year and AF year
  within 2 years, alive and stroke-free on that date). Mantel-Haenszel odds ratio, FDR 5%, and a comparison
  with the same months one year earlier. The last 7 days before the stroke are not used.

## 5. Software in the room
Python 3.9.7, xgboost 1.5.1. The pandas, scikit-learn and shap versions are not recorded yet.

## 6. Limitations to report
Details: `../STATUS.md` 6.
- In the main experiment (`RESULTS.md` 1) a stroke during 31 December 2019 is not counted as a prior stroke: fewer than
  10 development patients, no visible effect on the AUC. Checks A + B count it.
- The probabilities are not calibrated: do not quote the Brier score.
- Precision, recall and F1 are optimistic: their cutoff was chosen on the test set.
- Death during the prediction years is not handled as a competing risk.
- 46% of patients have no NOAC record and are counted as "not on treatment".
- Patterns only describe overlapping states (`maxGap = 0`), never "A, then later B".
- Early stopping is probably inactive in xgboost 1.5.1, the same for all runs.
- One data source; no external validation. The test set has already been used for the main comparison.
- Check B shows associations, not causes. Warfarin supply is assumed to be 90 days per purchase.
