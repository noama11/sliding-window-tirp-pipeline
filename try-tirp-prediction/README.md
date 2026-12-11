# try-tirp-prediction — stroke prediction with strict temporal separation

Downstream half of the pipeline: **significance testing → pattern matching →
prediction**. It consumes the `results/` tree that
`sliding-window-tirp-pipeline/pipeline2_py39_selfcontained` produces and never
touches, restarts or reconfigures that run.

`vdi_stroke_v2/` and `stroke_static_baseline/` are left untouched — both remain
working references.

---

## The design

```
        ── discovery period ──┐        ┌── prediction period ──
  2010 …………………………… 2014      │ CUTOFF │  2015 …………………………… 2023
  YES/NO pattern files        │  2015  │  ALL-patients matrices
  Z-test + BH-FDR ────────────┼────────┼─▶ FROZEN pattern set
                              │        │  + 17 static features
                              │        │  patient-grouped 80/20 split
```

- **Discovery window** ⇔ outcome year `KE` **<** cutoff — the whole window, its
  observation span *and* its labelled outcome year, precedes the cutoff.
- **Prediction window** ⇔ observation start `KS` **≥** cutoff — no observation
  data comes from the discovery period.
- Windows in between **straddle** and are used by neither. They are reported,
  never silently dropped.

`vdi_stroke_v2` does **not** do this: `1_run_discovery.py:65` globs *every*
discovery folder and pools them, and the split is by patient over the same
calendar era. v1 had a "discovery must precede training" rule; v2 deleted it.

Set the cutoff in `config.yaml`. Run step 1 below to see the split before
committing to it.

### A second, different design lives in `try-single-window/`

That folder runs **one fixed `(k, y)` window per patient** and separates
discovery from prediction **by patient** (70% development with 5-fold CV, 30%
held out) rather than by a calendar cutoff. It imports this package's modules
and changes none of them, so everything below is unaffected. See
`try-single-window/README.md`.

---

## Two things that will bite if you skip them

**1. `KE` is EXCLUSIVE.** The folder `2018-2020` observes **2018–2019** and its
outcome year is **2020** (`run_pipeline.py:7-8`, `generate_windows()` at
`:605-616`). But `vdi_stroke_v2` reads `{obs_start, obs_end}` as *inclusive*
(`pipeline.py:196-199`). So the mapping is `obs_start = KS`, `obs_end = KE-1`,
and the downstream file is `all_results_window_<KS>_<KE-1>.csv`. Passing
`2018-2020` through unchanged would make the observation window swallow outcome
year 2020 (leakage) *and* label on 2021 instead of 2020. `common.py` applies
this once, in one place; nothing else should re-derive it.

**2. `--cohort all` re-mines.** It discovers patterns from scratch over the whole
population (`HANDBOOK.md:262-266`), so its columns are population-frequent TIRPs,
not the YES/NO vocabulary the Z-test selected from. And `MVS` is a *fraction of
the cohort*, so 0.2 over ~88k patients is a far higher absolute bar than 0.2 over
a 2,590-patient YES cohort. A frozen pattern missing from the ALL matrix would
otherwise become 0 for every patient, **silently**
(`vdi_stroke_v2/pipeline.py:225`). `convert_and_match.py --reconcile` measures
the overlap and refuses to continue below `matching.min_matched`.

---

## Run order

Run from this folder. In the room that is
`Z:\...\pipline3\try-tirp-prediction`, one level below `data\` and `results\` —
hence `..\data` and `..\results`.

```bat
: 0. Data validation - read this before anything else. ~39 lines, one screenshot.
python precheck.py --data-dir ..\data --results-dir ..\results
python precheck.py --data-dir ..\data --brief          : ~19 lines if it overflows

: 1. See the window split, write nothing.
python convert_and_match.py --results-dir ..\results --dry-run

: 2. Copy the results tree into input\ (applies the KE-1 mapping).
python convert_and_match.py --results-dir ..\results

: 3. Significance test on the DISCOVERY windows only; freeze the set.
python run_discovery.py

: 4. Match the frozen set against the prediction windows' ALL matrices.
python convert_and_match.py --results-dir ..\results --no-convert --reconcile

: 5. Smoke test: one window, small cohort. FIRST run of the training code.
python predict_with_patterns.py --data-dir ..\data --window 2018-2020 --limit-patients 300

: 6. AUDIT THE COHORT. Do this before believing any AUC. See below.
python audit.py --data-dir ..\data

: 7. Full run, then the like-for-like static control.
python predict_with_patterns.py --data-dir ..\data
python predict_with_patterns.py --data-dir ..\data --no-patterns
```

Steps 2 and 4 are separate because step 3 sits between them: you cannot match a
frozen set that does not exist yet. Re-run step 2 once the ALL-patients pipeline
finishes more windows — it reports which legs are still missing rather than
failing.

---

## Files

| File | Stage | What it does |
|---|---|---|
| `common.py` | — | The window plan, the cutoff rules, and the `KE-1` mapping. Every other script imports it so the plan is derived once. |
| `config.yaml` | — | Cutoff, window params, thresholds, XGBoost params. |
| `precheck.py` | 0 | Short-output data validation. Exits 1 on `STOP`. |
| `convert_and_match.py` | 2 | Layout conversion + the reconciliation report and its gate. |
| `run_discovery.py` | 1 | Z-test + Benjamini–Hochberg FDR on discovery windows; freezes the set. |
| `predict_with_patterns.py` | 3 | Static features + frozen patterns + P3 + XGBoost + SHAP. |
| `audit.py` | 3 | Cohort and feature sanity audit. Read-only, ~45 lines + 5 CSVs. |

Outputs land in `output/discovery/`, `output/prediction/` and `output/audit/`
(`output/prediction_static/` for the `--no-patterns` control).

---

## `audit.py` — run it before believing any AUC

The first real runs gave `Age` a mean|SHAP| of 0.281 with direction **-0.908**:
older age strongly *reducing* predicted stroke risk. Adding
`--alive-at-prediction-start` collapsed that to 0.009 and dropped the test AUC
from 0.7947 to 0.6664, taking CHA2DS2-VASc down with it, 0.7787 → 0.6346.

That last number is the tell. If the removed patients were merely old and sick,
CHA2DS2-VASc would rank them *high* against a label of 0, so removing them would
have **raised** its AUC. It fell. The only arrangement that does that is a large
block of rows sitting at the *bottom* of the score with label 0 — and two
mechanisms in this code produce exactly that block:

1. The cohort comes from `raw_patient_data.csv`, the slim static export (5.5
   rows per patient), not the event stream. `Date_Ptira` lives in that file, so
   **dying is one of the things that recruits a patient into the cohort.**
2. `extract_comorbidities` counts a flag only if its interval is still open at
   `obs_end`, so anyone whose records terminate mid-window loses all 12 flags
   and their CCI. `--chronic-persistent` turns that rule off.

`audit.py` measures both on the real feature matrix — it imports
`predict_with_patterns` and calls its `build_features`, so it cannot drift from
what the model trains on. The two decisive lines:

- **`COMORB`** — prevalence alive vs dead-before-prediction. Near-zero for the
  dead confirms mechanism 2.
- **`RATE`** — stroke rate by age decile, full cohort vs alive-only. If `full`
  slopes down with age while `alive` slopes up — or is merely much flatter —
  the negative Age effect is a cohort artifact, not biology.

```powershell
python audit.py --data-dir ..\data                        : full, ~45 lines
python audit.py --data-dir ..\data --limit-patients 5000  : fast; rates valid, counts not
python audit.py --data-dir ..\data --chronic-persistent   : audit without the closure rule
```

---

## What each gate means

| Message | Meaning |
|---|---|
| `VERDICT STOP` | Do not proceed. The first reason is printed, plus up to two more. |
| `BIRTH_Y ==1 SENTINEL n` | `make_baseline_inputs.py:462-466` rewrote blank values as `'1'`, so those patients arrive with `Birth_Year=1` and `Age≈2019` — rows that parse cleanly and that no null check catches. The prediction code range-validates and turns them into NaN, but **`sex` is corrupted the same way and cannot be repaired**. |
| `ENDTIME missing n in the 12 comorbidities` | Expected to be 0: the ~2,313 empty-`EndTime` rows recorded in `input_all-descirption.md` §8 are all in `Bleeding`/`Hemorrhage`/etc., none of which is a comorbidity feature. A non-zero count means that assumption no longer holds. |
| `frozen matched n/N` | How many frozen patterns actually exist as columns in that window's ALL matrix. A low number is a finding about the ALL run's `MVS`, to be reported — not worked around. |
| `STOP: only n frozen pattern(s) survive` | Below `matching.min_matched`. The model would be static-only with a few near-empty columns. |
| `n patient(s) had no row in the ALL matrix` | `run_karmalego` writes rows only for patients kept by the size-1 MVS filter (`pyengine/karmalego.py:531-537`). Those patients are dropped so that the `--no-patterns` control runs on the **same** cohort and the comparison is like-for-like. `--no-cohort-restrict` keeps them with patterns = 0. |
| `patient grouping OK` | No patient is on both sides of the split. Also asserted per CV fold. The rows-per-patient line shows how many windows each patient appears in. |

---

## Static-feature fixes, inherited not rewritten

`predict_with_patterns.py` is built on
`stroke_static_baseline/predict_standalone.py`, which already contains every fix
from the static-model diagnosis. **`vdi_stroke_v2/pipeline.py` contains none of
them** — do not build on that file.

| Fix | `vdi_stroke_v2/pipeline.py` still has |
|---|---|
| Age range-validated → NaN + reject counters | `Age = 0` when `Birth_Year` missing (`:92`) |
| `Sex` → NaN when missing | `Sex = 0` when missing (`:90`) |
| Demographics sorted by `StartTime` | `.iloc[-1]` on **file order** (`:90, 92`) |
| Comorbidity honours `row['Value']` | `Value` ignored, flag hardcoded to 1 (`:99-109`) |
| NOAC filtered to `Using_*` | filters by **time only** (`:137-141`), averaging a measure with its own complement |
| `Age`/`NOAC_Quality_Score` kept NaN | blanket `fillna(0)` (`:250-254`) makes "never assessed" the worst score |
| TreeExplainer over every fold + sign stability | PermutationExplainer (`:405`), last fold only |

Added on top: the cutoff plan, pattern joining, P3 rate normalisation (ported
from `vdi_stroke_v2/pipeline.py:287-299`), the patient-grouping guards, and typed
/ component-level SHAP (ported from `:388-448`).

---

## Known caveats, reported not hidden

These are printed in `RESULTS.txt` on every run:

- The F1 threshold is chosen on the **test set**. AUC and Brier are unaffected;
  precision/recall/F1 at that threshold are optimistic.
- Competing risk is unhandled — deaths *during* the prediction year are not
  censored. `--alive-at-prediction-start` removes only guaranteed negatives.
- The input builder still writes the `'1'` sentinel, corrupting `sex`.
- `calculate_cci` reads `Ischemic_Stroke`, which is never a comorbidity feature,
  so the prior-stroke CCI point only fires via TIA. Kept for comparability with
  earlier runs.

## Sensitivity runs

```bash
# recover the straddling windows (no label leak, but observation spans overlap)
#   set relaxed_prediction_start: true in config.yaml
python predict_with_patterns.py --data-dir ..\data

# one row per patient, instead of one per window
python predict_with_patterns.py --data-dir ..\data --one-row-per-patient

# v2 behaviour: select on raw alpha with no multiple-testing correction
#   set discovery.use_fdr: false in config.yaml
python run_discovery.py
```

## Requirements

Python 3.9+. `numpy`, `pandas` for stages 0–2; plus `scikit-learn`, `xgboost`,
`shap`, `matplotlib` for stage 3. `PyYAML` is optional — without it the built-in
defaults in `common.py` are used and `config.yaml` is ignored, which is reported
on the first line of every run. Check what is already installed before
installing anything:

```bash
python -c "import numpy,pandas,sklearn,xgboost,shap,matplotlib,yaml;print('all present')"
```
