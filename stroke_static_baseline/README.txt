======================================================================
 STROKE PREDICTION — STATIC FEATURES ONLY (no temporal/TIRP patterns)
======================================================================

Predicts ischemic stroke in the year AFTER an observation window, using only
17 static features. No pattern mining, no KarmaLego, no TIRP files.

  Age, Sex, 12 comorbidities, CCI, NOAC_Quality_Score, NOAC_On_Treatment

This folder is self-contained. Nothing outside it is required.


----------------------------------------------------------------------
 1. WHERE TO PUT THE INPUTS
----------------------------------------------------------------------
Put two CSVs in the  data/  folder:

  data/raw_patient_data.csv     PatientID, ConceptName, StartTime, EndTime, Value
  data/df_Noac_QA.csv           PatientID, ConceptName, StartTime, EndTime, Value

See data/PUT_DATA_HERE.txt for the exact ConceptName values expected.

You do not have to produce these by hand. In the research room both already
exist in another form, and make_baseline_inputs.py builds them:

  raw_patient_data.csv  <-  input_all_all_all.csv
                            (Projects$ > R10-Headquarters > R10-AF > Noam)
                            The Mediator INPUT table. Same EAV shape as
                            raw_patient_data.csv, just ~14 GB with every
                            concept in it, so it gets slimmed to the 16 the
                            model actually reads.

  df_Noac_QA.csv        <-  data-mediator/Beta_Blokers.csv, Rest_of_Data.csv,
                            Trends.csv   (... > Noam > data-mediator)
                            The Mediator OUTPUT. The NOAC quality score is NOT
                            in the input table in any form -- it is a Mediator
                            pattern concept (Using_Noac_AbsCI_QA_pattern and
                            Not_Using_NoacAbsCI_QA_pattern, numeric 0..1),
                            computed from 151 upstream concepts. Those rows are
                            already in this export, so they are filtered out of
                            it rather than recomputed.

Edit the CONFIG block at the top of make_baseline_inputs.py to point at the
room's paths, then:

  python make_baseline_inputs.py --census    <- scans only, writes nothing
  python make_baseline_inputs.py             <- writes both files into data/
  python make_baseline_inputs.py --verify    <- reports what is IN the two files

Build mode is the census PLUS writing -- same single pass, same report. Once
the census has passed once, go straight to the build; there is no need to scan
twice.

*** WHERE THE FILES GO ***
--out-dir defaults to a `data` folder next to THIS SCRIPT, not next to the
directory you run it from. If the script and run_static_baseline.py live in
different folders, the files land beside the SCRIPT and the baseline reads
somewhere else -- and a stale sample already sitting in that other folder will
be picked up silently. The run prints the resolved absolute paths at startup;
read them. When in doubt, be explicit:

  python make_baseline_inputs.py --out-dir "C:\path\to\only_static\data"

--verify then reads only those two files (nothing from the share) and prints
rows / patients / concepts for each. A raw_patient_data.csv holding far fewer
patients than the census reported is a stale file, not a built one.

--census is the go/no-go gate. It prints a row count per concept, which
spelling of the stroke concept your export uses, and the value range on the
NOAC QA rows (must be 0..1). It needs pandas/xgboost NOT to be installed yet --
it is standard library only.

If --census reports zero rows for BOTH NOAC QA concepts, the abstraction export
does not carry them and they would have to be recomputed with the Mediator
(sliding-window-tirp-pipeline/py_pipeline). That is a separate, much larger job
-- say so before going further.


----------------------------------------------------------------------
 2. REQUIREMENTS
----------------------------------------------------------------------
Python 3.8+ and:  numpy  pandas  scikit-learn  xgboost  shap  matplotlib
                  seaborn  PyYAML

Check what is already installed:

  python -c "import numpy,pandas,sklearn,xgboost,shap,matplotlib,seaborn,yaml; print('all present')"

Install only what errors out.


----------------------------------------------------------------------
 3. HOW TO RUN — BUILD IT UP IN 4 STEPS
----------------------------------------------------------------------
Do these in order. Each step is fast and tells you whether to continue.

STEP 1 — check the data (no training, a few seconds)

  python run_static_baseline.py --check

  Verifies the files, columns, dates, required concepts, and — most
  importantly — tells you for EACH configured window how many patients are
  in the cohort and how many actually have the outcome.
  Fix any PROBLEM lines before going on. Usually the fix is editing
  `windows:` in config.yaml (see section 5).

STEP 2 — tiny smoke run (one window, few patients, ~a minute)

  python run_static_baseline.py --window 2018-2020 --limit-patients 300

  Proves the whole chain works end to end: features -> split -> training ->
  plots -> RESULTS.txt. Ignore the AUC, 300 patients is far too few to mean
  anything. You are only checking that it completes without errors.

STEP 3 — one window, all patients

  python run_static_baseline.py --window 2018-2020

  First real (if partial) result. Confirms runtime is acceptable on the full
  cohort before you commit to every window.

STEP 4 — full run

  python run_static_baseline.py

  All windows from config.yaml. This is the result to report.

Use --window with any years you like, e.g. --window 2022-2024; it does not
have to be listed in config.yaml.


----------------------------------------------------------------------
 4. WHERE THE OUTPUT GOES
----------------------------------------------------------------------
Everything lands in  output/  :

  RESULTS.txt              <- START HERE. Plain-text summary: AUC, data
                              counts, SHAP feature ranking.
  summary.json             headline numbers for scripting
  cv_metrics.csv           per-fold train/val AUC
  test_predictions.csv     per-patient predicted probability on the test set
  plots/evaluation.png     ROC + confusion matrix + calibration + P/R/F1
  plots/shap_bar.png       feature importance
  plots/shap_beeswarm.png  SHAP value distribution
  plots/shap_by_type.png   importance coloured by feature type

Each run OVERWRITES output/. To keep a result, rename the folder (e.g.
output_2018_2020/) before the next run, or pass --out-dir output_run2.

A run made with --limit-patients is clearly marked in RESULTS.txt and
summary.json so you cannot mistake a smoke test for a real result.


----------------------------------------------------------------------
 5. THE ONE SETTING YOU WILL PROBABLY NEED TO CHANGE
----------------------------------------------------------------------
config.yaml -> windows:

Each window observes obs_start..obs_end and predicts the FOLLOWING year.
Only include windows whose prediction year has COMPLETE outcome data. If the
prediction year is the last, partial year in your data, it will contain
almost no recorded strokes and will drag the model down.

  windows:
    - {obs_start: 2018, obs_end: 2020}   # predicts 2021
    - {obs_start: 2019, obs_end: 2021}   # predicts 2022

`--check` prints the outcome count per window, so use it to decide.

Other settings: split.test_size (default 0.20), prediction.n_folds (5),
xgb_params (already tuned — no need to touch).


----------------------------------------------------------------------
 6. HOW IT WORKS (short)
----------------------------------------------------------------------
- Cohort: every patient with at least one event inside the observation
  window, taken straight from raw_patient_data.csv.
- Features are computed as of obs_end. Nothing after obs_end can be seen,
  so the prediction year cannot leak into the features.
- Patients are split 80/20 (stratified, seeded). Train and test patients are
  disjoint, and the script asserts this — so the AUC reflects genuinely
  unseen patients, not unseen rows.
- Patient-level 5-fold CV with tuned XGBoost; the 5 fold-models are
  ensembled to predict the held-out test set.


----------------------------------------------------------------------
 7. KNOWN QUIRK (inherited, deliberately kept)
----------------------------------------------------------------------
In the CCI calculation the "prior stroke or TIA" term reads a flag for
Ischemic_Stroke that is never set, because Ischemic_Stroke is the label and
is not one of the 12 comorbidity features. Effect: a patient with a prior
stroke but NO TIA scores one CCI point lower than a clinician would give.

This is NOT data leakage — features are bounded at obs_end, so a prior
stroke is legitimate history. It is kept as-is only to match the original
pipeline. If you want prior stroke used properly, add it as a separate
feature named Prior_Ischemic_Stroke rather than reusing the label name.
