# try-single-window — one fixed (k, y) window, separated by PATIENT

The cutoff design in the parent folder separates pattern discovery from
prediction **in time**: patterns come from windows whose outcome year precedes
2015, prediction runs on windows starting at or after it, and each patient
contributes ~4.9 rows (one per sliding window).

This experiment separates them **by patient** instead.

```
   observation window (k years)          outcome window (y years)
 2013 ................... 2019    |    2020 ....... 2022
 patterns discovered here         |    label taken from here
                                  |
        SAME calendar years for every patient, one row each
        |
        +-- 70% development ---+-- fold 1..5: rediscover patterns on the
        |                      |             fold's TRAIN patients only,
        |                      |             fit, score the validation fold
        |                      +-- then rediscover + fit on the whole 70%
        |
        +-- 30% test ------------- read ONCE, after the model is frozen
```

Nothing in the parent folder is modified. Runs A / B / C stay reproducible, and
the twice-patched `predict_with_patterns.py` never needs re-pasting.

---

## The window

`config_single.yaml` holds the only two numbers that change between
experiments:

```yaml
single_window:
  k: 7            # observation YEARS
  y: 3            # outcome YEARS
  start_year: 2013
```

which gives observation **2013–2019**, outcome **2020–2022**, and reads the
pipeline2 folder `2013-2020_*_patterns` (KE = KS + k, and KE is exclusive —
see `../common.py`). Override per run with `--k`, `--y`, `--start-year`; the
driver then names the mining folder it needs and stops if it is absent.

### Why not 2015–2021 → 2022–2024

That was the original brief, and this export cannot support it. Stroke
ascertainment stops after 2022:

```
2019: 4,379 | 2020: 2,811 | 2021: 2,272 | 2022: 1,908 | 2023: 6 | no 2024
```

A 2022–2024 outcome window would be a one-year outcome wearing a three-year
label, with 2023 and 2024 turning real strokes into negatives. Shifting the
whole thing back two years keeps `k=7, y=3` exactly and gives all three outcome
years real data (6,991 events). `STATUS.md` §5 has the counts; the driver prints
positives per outcome year on every run and warns on any year contributing zero.

---

## Run order

### 1. Mine the window (room, once per (k, y) choice)

In `pipeline2_py39_selfcontained/config.json`:

```json
"window": { "K": 7, "Y": 3, "STEP": 1, "START_YEAR": 2013, "END_DATE": "2023-01-01" }
```

`--list-windows` must print exactly one window, `2013-2020`. Then:

```cmd
python run_pipeline.py --data-dir .\data --window 2013 --cohort yes-no
python run_pipeline.py --data-dir .\data --window 2013 --cohort all --keep-abstractions
```

**`--keep-abstractions` is not optional if P3 might ever be wanted.** It
archives `abstractions.csv` into the results folder, which is the exact
per-window interval count `../p3_denominator.py` looks for. Without it there is
no correct P3 denominator for this window and no second chance without
re-mining.

Run YES/NO first: it is the cheap leg (~10k patients) and its pattern count
tells you what a 7-year window does to the vocabulary before you commit to the
ALL leg, which covers most of the 88,547 patients.

### 2. Check the arithmetic before paying for a fit

```cmd
python run_single_window.py --check ^
    --data-dir ..\..\..\data_full --results-dir <share>\results ^
    --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature
```

Prints the cohort, the label reconciliation, positives per outcome year, the
70/30 split and CHA2DS2-VASc on the **development** set. Trains nothing and
never touches the test set.

### 3. The run, and its control

```cmd
python run_single_window.py --data-dir ..\..\..\data_full --results-dir <share>\results ^
    --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature ^
    --out-dir output\sw_k7y3

python run_single_window.py --data-dir ..\..\..\data_full --results-dir <share>\results ^
    --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature ^
    --no-patterns --out-dir output\sw_k7y3_static

python ..\compare_runs.py --runs output\sw_k7y3_static output\sw_k7y3
```

`--no-patterns` still reads the ALL matrix, so the control runs on the
**identical** cohort — that is what makes the subtraction a measurement.
`compare_runs.py` works unchanged and will report **1.0 rows per patient**,
which is the one real simplification this design buys: the patient-clustered
bootstrap of `STATUS.md` §5i is no longer needed to avoid overstating
significance.

---

## The one thing that is not obvious

`predict_with_patterns.build_features` hard-codes **y = 1**. It reads
`window.outcome_year` and sets *both* `pred_start` and `pred_end` from it
(`predict_with_patterns.py:314-315`). Called on `2013-2020` it labels on 2020
alone and silently makes every 2021 and 2022 stroke a negative.

Rather than edit a 1,224-line file that has already been patched twice in the
room, `relabel_outcome()` recomputes the label over the real y-year range using
the same rule `has_event_in_window` uses — a target `StartTime` inside
`[pred_start, pred_end]` — and prints both counts:

```
LABEL   build_features gave 635 positive(s) for year 2020 alone;
        relabelled over 2020..2022 -> 1,664 positive(s)
        cohort positives by outcome year: 2020:635  2021:545  2022:484
```

With `--y 1` the two counts are identical, and the driver warns loudly if they
ever are not. That is the whole of the y>1 support.

---

## What is reused, and from where

| From | What |
| --- | --- |
| `../run_discovery.py` | `relative_weight`, `ztest`, `benjamini_hochberg` — the statistic, unchanged. The matrices are per-patient, so restricting the test to a fold's training patients is a row filter. |
| `../predict_with_patterns.py` | `load_raw_data`, `build_features`, `rate_normalize_patterns`, `_p3_remap`, `compute_chadsvasc`, `report_chadsvasc`, `make_xgb`, `tree_shap`, `component_level_shap`, `save_plots`, `get_feature_type`, `STATIC_FEATURE_NAMES` |
| `../common.py` | `load_config`, `Window` (name, obs range, `leg_dir`, `all_results_filename`), `script_dir` |

Genuinely new here: the 70/30 split, the fold loop, per-fold reconciliation,
the final fit, and the report.

---

## Two things this design fixes for free

Both are open caveats in the cutoff design; neither needed new statistics.

1. **CV val AUC is honest.** `run_cv:561` passes the validation fold as the
   early-stopping `eval_set` and then scores that same fold, so the tree count
   is chosen on the number being reported (`STATUS.md` §6 item 8). Here
   `fit_model()` carves the early-stopping set out of the **training** patients,
   so the validation fold and the test set stay out of model selection.
   `--es-frac 0` disables early stopping entirely.
2. **The F1 threshold is honest.** `run_cv:578-580` picks it on the test set
   (`STATUS.md` §6 item 2). Here it comes from out-of-fold **development**
   predictions, written to `dev_oof_predictions.csv`.

## Caveats that remain, and one that is new

- **Discovery and prediction share calendar years.** A pattern can reflect the
  same era it is used to predict. That is the design, not a defect, but it is
  the first thing to state when reporting it.
- **Only mined patients drive discovery.** `NEGATIVE_RATIO = 3`, so YES ∪ NO is
  a fraction of the eligible population and roughly half of each fold's
  training patients contribute to the Z-test. The driver prints the YES/NO
  counts per fold so the size of this is visible.
- **Significance is still not doing the selecting** (`STATUS.md` §6 item 1). The
  real filter is `top_n by abs_diff`. `fold_pattern_stability.csv` records how
  many folds chose each pattern; a pattern chosen by one fold out of five is
  noise, and the driver warns if nothing is common to all five.
- Competing risk, Brier calibration and the CCI/TIA point are unchanged from
  the parent package.

---

## Files

| File | What |
| --- | --- |
| `run_single_window.py` | the driver. Pure ASCII, imports only what the room already has. |
| `config_single.yaml` | k, y, start_year, thresholds, 70/30, 5 folds, xgb params. |
| `make_fixture.py` | **host only.** Builds a synthetic fixture with a planted signal, for proving the driver before a mining run. Never goes in the room. |
| `output/<run>/` | `RESULTS.txt`, `summary.json`, `test_predictions.csv`, `cv_metrics.csv`, `dev_oof_predictions.csv`, `frozen_patterns.csv`, `matched_patterns.csv`, `fold_pattern_stability.csv`, `shap_features.csv`, `plots/`. |

## Verification already done, on the host

`make_fixture.py` plants two outcome-associated pattern columns among 30 noise
columns, a real age and comorbidity effect, strokes spread across all three
outcome years, deaths before the outcome window, and — deliberately — YES/NO
columns absent from the ALL matrix plus ALL columns absent from the YES/NO
vocabulary.

```cmd
python make_fixture.py --out-dir <tmp>\fx --patients 12000
python run_single_window.py --data-dir <tmp>\fx\data --results-dir <tmp>\fx\results ^
    --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature ^
    --min-matched 1 --out-dir <tmp>\r_patterns
```

What it established:

| Check | Result |
| --- | --- |
| the y>1 relabel | 635 positives for 2020 alone, **1,664** over 2020–2022 |
| `--y 1` consistency | both counts 635, identical to `build_features` |
| reachable vocabulary | 36 YES/NO ∪ 44 ALL → **32** read, exactly the intersection |
| per-fold discovery | both planted patterns selected by **all 5 folds**, ranked 1–2 |
| pattern lift | test AUC 0.6956 with patterns vs **0.6288** `--no-patterns`, identical cohort; `compare_runs.py` CI +0.0427 to +0.0941 |
| null fixture (`--no-signal`) | **0** FDR-significant patterns; the run halts rather than inventing any |
| SHAP direction | `Age` +0.960, both planted patterns positive, noise near zero, `PVD` dropped as constant |
| patient separation | asserted, per fold and for the 70/30 split |

`--min-matched 1` is needed **only** for the fixture, whose vocabulary is 36
patterns rather than several hundred. Do not pass it against real data: the
`matching.min_matched: 10` floor exists so a model that has quietly become
static-features-only fails loudly instead of being reported.

## Transfer

Pure ASCII with no imports the room lacks, so it goes in as a single manual
paste, the route `audit.py` and `rate_followup.py` both used
(`STATUS.md` §8). Verify in the room after pasting:

| File | lines | sha256 (LF line endings) |
| --- | --- | --- |
| `run_single_window.py` | 1103 | `a4092da64a6252666c45ec582ef4c8020e0e01687f25731f46ff06d82ff59d15` |
| `config_single.yaml` | 97 | `58d19a7104e74a510cf231742f1caeadee39eae16aab9fec91933ce7aac7e9d8` |

It is also in `../_drop/make_drop_pred.py`'s `SHIP` list, so the base64 bundle
carries it if the paste is ever inconvenient. `make_fixture.py` is deliberately
**not** shipped.
