# PROJECT STRUCTURE — what every folder and file is, in one line each

**Purpose:** find the right file without opening five wrong ones. One sentence per
item, no history, no reasoning. For *why* something is the way it is, see
`STATUS.md`; for what happened when, `HISTORY.md`.

**Keep this current.** Any new file added to the project gets a line here in the
same session it is created — see [Maintenance](#maintenance) at the foot.

Two machines hold this project:

| | |
| --- | --- |
| **HOST** | this laptop — where code is written and transfer bundles are built |
| **ROOM** | the air-gapped VDI at `Z:\R10-Headquarters\R10-AF\Noam\prediction_model\pipline3\` — where the real data lives and everything actually runs |

Room layout (verified by the user 2026-11-21):

```
Z:\R10-Headquarters\R10-AF\Noam\prediction_model\
    data_full\                          static data (88,547 patients)
    pipline3\                           = host sliding-window-tirp-pipeline/pipeline2_py39_selfcontained/
        try-tirp-prediction\            = host try-tirp-prediction/
        exp_single_window_strict_k7y3\  = host exp_single_window_strict_k7y3/
```

Code travels host → room by **paste only**. Data never leaves the room.

---

## 1. Root — `research room/`

**Git:** `research room/` is the repo root — `github.com/noama11/sliding-window-tirp-pipeline`,
branch `master`, public as of 2026-12-26 (some files hold the room's server address). The root `.gitignore` keeps out `archive/` (except its README),
`personal.md`, `STATUS.md.bak`, generated `_drop/out/` bundles and every
room-only `data/`, `input/`, `output/`, `mining/` folder. Data never enters git.

| File | What it is |
| --- | --- |
| `README.md` | GitHub landing page — what the project is and where to start reading. |
| `.gitignore` | What stays out of git (see the Git line above). |
| `STATUS.md` | **Read first.** Current phase, the next command to run, every measured number, open caveats. |
| `HISTORY.md` | The trail behind `STATUS.md` — superseded result sections and one dated paragraph per session. |
| `PROJECT_STRUCTURE.md` | This file. |
| `paper/README.md` | **Paper material starts here**: how the folder works, and what we have or still miss. |
| `paper/RESULTS.md` | Every result to quote, with its source, and a log of what arrived when. |
| `paper/METHODS.md` | Data, patient numbers, design, model, statistics, software, limitations. |
| `paper/inbox/` | Everything from the room as received (screenshots, text). Group numbers only. |
| `CLAUDE.md` | Short instructions Claude Code loads automatically in every session. |
| `REMOTE_DESKTOP.md` | How Claude controls the research room by screen: screenshot loop, folder map, navigation, safety rules. |
| `RESEARCH_ROOM.md` | The original deployment options write-up; **partly superseded**, carries a banner pointing at `STATUS.md`. |
| `input_all-descirption.md` | The user's own provenance log of the data exports. |
| `personal.md` | The user's private notes; not part of the pipeline. |
| `STATUS.md.bak` | Pre-split copy of `STATUS.md` from 2026-08-29; safe to delete. |
| `image.png` | Screenshot: `audit.py` output, part 1 — DEATH, WINDOW, COMORB, CLOSURE, AGE. |
| `image-1.png` | Screenshot: `audit.py` output, part 2 — RATE, MISSING, SEX, NOAC. |
| `image-2.png` | Screenshot: run C SHAP beeswarm — the 67-feature model's feature importances. |

| Folder | What it is |
| --- | --- |
| `try-tirp-prediction/` | **The deliverable.** Discovery → matching → prediction. Section 2. |
| `exp_single_window_strict_k7y3/` | The single-window STRICT experiment — its scripts AND its output in one folder. Section 2b. |
| `sliding-window-tirp-pipeline/` | The TIRP mining pipeline — finished, do not modify. Section 3. |
| `stroke_static_baseline/` | The fixed static-features core; owns `make_baseline_inputs.py`. Section 4. |
| `TAKS/` | Source knowledge base — 376 XML concept-definition files, provenance for `tak_2700.json`. |
| `archive/` | Superseded folders, kept for reference only. Section 5. |

---

## 2. `try-tirp-prediction/` — the prediction package

This is where all current work happens. Everything here also exists in the room
under `...\pipline3\try-tirp-prediction\`.

### Pipeline code — runs in order

| File | What it does |
| --- | --- |
| `config.yaml` | All settings: cutoff year, window plan, 50-pattern count, P3 on/off, train/test split. |
| `common.py` | Shared window arithmetic — **owns the `KE`-is-exclusive rule**; never re-derive it elsewhere. |
| `precheck.py` | Stage 0 — verifies the input files exist and are the right shape before anything runs. |
| `run_discovery.py` | Stage 1 — Z-test + BH-FDR over YES/NO patterns, freezes the significant set. |
| `convert_and_match.py` | Stage 2 — matches frozen patterns against the prediction-window ALL matrices, keeps the top 50. |
| `predict_with_patterns.py` | Stage 3 — builds the feature matrix, trains XGBoost, computes SHAP. **The main script.** |

### Diagnostics — read-only, none of them change the model

| File | What it does |
| --- | --- |
| `audit.py` | Full cohort audit — mortality, comorbidity blanking, age gradient; the script that found the §3a bugs. |
| `rate_followup.py` | Tests whether the age inversion is caused by patients dying during the outcome year. |
| `p3_denominator.py` | Builds and validates a real per-patient event count for the P3 denominator. |
| `compare_runs.py` | Paired bootstrap over **patients** — says whether an AUC difference between two runs is real. In the room since 2026-12-19 (CRLF sha256 `0525E4817E73`). |

### Patches — applied once, then kept as the undo button

| File | What it does |
| --- | --- |
| `patch_cohort.py` | Adds `--cohort-from-matrix`: takes the cohort from the mined population instead of the static export. |
| `patch_p3.py` | Adds `--p3-event-counts` and a hard stop when the P3 denominator would be zero. |
| `predict_with_patterns.py.pre3a` | Backup made by `patch_cohort.py` — the file before the cohort fix. |
| `predict_with_patterns.py.prep3` | Backup made by `patch_p3.py` — the file before the P3 fix. |

### `try-single-window/` — the single-window experiment (**SUPERSEDED**, has a leak)

**Do not use for results.** Its YES/NO mining sees test labels (STATUS.md §5j "LEAK FOUND"). Replaced by `exp_single_window_strict_k7y3/` (Section 2b). Kept because the strict version is a copy of its driver.

One fixed `(k, y)` window per patient, separated by **patient** (70/30 + 5-fold
CV) instead of by a calendar cutoff. Imports the modules above and modifies none
of them.

| File | What it does |
| --- | --- |
| `run_single_window.py` | The driver — one window, 70/30 patient split, pattern discovery re-run inside every CV fold, final fit, one pass over the 30% test set. |
| `config_single.yaml` | `k`, `y`, `start_year` and the split/CV settings; the only file to edit when changing window size. |
| `make_fixture.py` | **Host only.** Builds a synthetic fixture with a planted pattern signal, used to prove the driver before a mining run. |
| `README.md` | Run order including the mining step, the y>1 label problem, and what the fixture verification established. |
| `output/<run>/` | Room-only results, one folder per run; same file set as the parent package plus `dev_oof_predictions.csv` and `fold_pattern_stability.csv`. |

### Other

| Path | What it is |
| --- | --- |
| `README.md` | Run order, what each gate means, the two gotchas that bite newcomers. |
| `_drop/make_drop_pred.py` | Builds the base64 transfer bundle for pasting this package into the room. |
| `_drop/README.md` | How the transfer route works. |
| `_drop/out/drop/` | Generated bundle — `SETUP_ROOM.ps1` + `p01..p03.b64`; disposable, rebuild any time. |
| `__pycache__/` | Python bytecode; ignore. |

### Room-only — these exist in the room, not on the host

| Path | What it is |
| --- | --- |
| `data/raw_patient_data.csv` | The slim static export — demographics, comorbidities, death dates (~5.5 rows/patient). |
| `data/df_Noac_QA.csv` | Anticoagulation quality scores. **CANNOT BE REBUILT — never delete or overwrite.** |
| `input/2_discovery_patterns/` | YES/NO pattern files from the discovery windows, input to stage 1. |
| `input/3_windowed_patterns/` | The ALL matrices, one per prediction window — the mined population. |
| `output/discovery/frozen_patterns.csv` | Stage 1 result — the patterns that survived FDR. |
| `output/discovery/matched_patterns.csv` | Stage 2 result — the 50 patterns used as features. |
| `output/audit/` | CSVs written by `audit.py` and `p3_denominator.py`, including `p3_event_counts.csv`. |
| `output/run_A_static/` | Run A results — static features only. |
| `output/run_C_normalised/` | Run C results — static + 50 P3-normalised patterns. |
| `output/run_B_rawcounts/` | Run B results — static + raw pattern counts. *(done 2026-12-25, test AUC 0.7539)* |
| `config_B.yaml` | Room-only. `config.yaml` with `rate_normalize: false`, for run B. |
| `run_B.log` | Room-only. Log of run B. |
| `compare_ABC.log`, `compare_ABC_baseB.log` | Room-only. `compare_runs.py` on runs A/B/C, baseline A and baseline B. *(done 2026-12-25)* |

Each run directory holds `RESULTS.txt` (the summary), `test_predictions.csv` (per-row
predictions, read by `compare_runs.py`), `shap_features.csv`, `cv_metrics.csv` and
`plots/`.

---

## 2b. `exp_single_window_strict_k7y3/` — single-window STRICT experiment

One k=7/y=3 window per patient, 70/30 patient split, 5-fold CV, **YES/NO mining
redone per fold** on training patients only. One folder holds the scripts and all
output (room: `pipline3\exp_single_window_strict_k7y3\`). Scripts find the shared
code by position: `..\..\try-tirp-prediction\` and `..\..\run_pipeline.py`.
Room steps: its `README.md`.

| Path | What it is |
| --- | --- |
| `README.md` | Layout, the 4 room steps, safety checks. |
| `GUIDE.md` | **Start here.** Where we are now, and for each of the 5 steps: command, log command, what the log shows, output. |
| `HELPER_STEPS.txt` | Click-by-click room steps 1–4 for a helper in CMD (pushd UNC path, logs to `..\mining_all_2.log` / `..\mining_yesno.log`). |
| `scripts/run_subset_mining.py` | Wraps `run_pipeline.py` unchanged. Window from `--k --y --start-year` (no `config.json` edit); `--patients --tag` mines YES/NO on listed patients only and writes `subset_manifest.json`. Its `--data-dir` is relative to `pipline3\` — always `.\data`. |
| `scripts/lowmem_mining.py` | Used by `run_subset_mining.py`: runs the Mediator and KarmaLego in patient batches on disk (low RAM, `--resume` after a reboot), same results as the original engines. |
| `scripts/run_single_window_strict.py` | Copy of `try-single-window/run_single_window.py` plus `--write-splits` (patient lists + `mining_commands.txt`) and a LEAK GUARD on each fold's manifest. |
| `scripts/config_single.yaml` | Unchanged copy of the `try-single-window/` config. |
| `scripts/fake_subset_mining.py` | **Host only.** Fakes the 6 per-fold mining runs on the synthetic fixture. |
| `scripts/run_all_steps.py` | One command for all 5 steps (ALL mining, lists, YES/NO mining, 2 models, compare); checks each step, writes `runs/<name>/state/*.done`, resumes on rerun. |
| `scripts/config_k7y3.yaml` | `config_single.yaml` + a `run_all:` section (name, mining dir, data dirs, model flags): the one file to change per experiment. |
| `scripts/make_outcome_script.py` | Writes `run_single_window_outcome.py` from the unchanged strict script, one block changed (prior-stroke feature reads `prior_event`); checks source and prints the output sha256. |
| `scripts/run_single_window_outcome.py` | Generated by `make_outcome_script.py` (never edit by hand): the strict model for any outcome, e.g. mortality. |
| `scripts/config_death.yaml` | Mortality run `death_k7y3`: `target_event: Date_Ptira`, `prior_event: Ischemic_Stroke`, `MORTALITY_` prefix, miner `--label mortality`, its own `mining_death/`. |
| `scripts/fake_miner_cli.py` | **Host only.** Stands in for `run_subset_mining.py` when testing `run_all_steps.py`; can fail or sleep at a tag. |
| `scripts/run_checks_ab.py` | One command for checks A (static / + simple features / + patterns, dev CV) and B (months before a first stroke). Trial with time estimate first, resumes on rerun, never uses the test patients. |
| `scripts/make_fixture_ab.py` | **Host only.** Synthetic test bed for `run_checks_ab.py` with planted effects (`--null`: none). |
| `scripts/run_patterns_existing.py` | One command: stroke-label check, then recent (2018-2019) and changing patterns from the ALREADY mined 2-year ALL matrices, against 7-year patterns and simple features. No mining. Needs a finished `run_checks_ab.py`. |
| `scripts/make_fixture_recent.py` | **Host only.** Adds synthetic 2-year ALL matrices to a `make_fixture_ab.py` test bed. |
| `runs/patterns_existing/` | Room-only, written by `run_patterns_existing.py`: `RESULTS_LABEL.txt`, `RESULTS_PATTERNS.txt`, `recent_patterns.csv`, `progress.log`; `oof_patterns.csv` and `state/` hold patient rows - DO NOT OPEN. |
| `runs/checks_ab/` | Room-only, written by `run_checks_ab.py`: `RESULTS_A.txt`, `RESULTS_B.txt`, `B_signals.csv`, `ESTIMATE.txt`, `coverage.csv`, `progress.log`; `oof_A.csv`, `state/`, `raw_*/` hold patient rows - DO NOT OPEN. |
| `runs/<name>/` | Room-only, written by `run_all_steps.py`: `config_used.yaml`, `state/`, `logs/`, `splits/`, `progress.log`. |
| `mining/` | Room-only: ALL matrix, `splits_2013-2020_y3/` (6 patient lists), 12 per-fold YES/NO legs. |
| `scripts/run_yesno.bat` | Room-only: the 6 YES/NO mining commands from `mining_commands.txt`, rewritten to UNC paths by a python one-liner (GUIDE step 3). |
| `*.log` (experiment root) | Room-only run logs: `mining_all_2`, `splits`, `mining_yesno` (dead try), `mining_yesno_2`, `mining_yesno_3`, `model_patterns`, `model_static`, `compare`. Which command made which: `STATUS.md` §5k. |
| `output/strict_k7y3/`, `output/strict_k7y3_static/` | Room-only: the model with patterns and the control without. |

---

## 3. `sliding-window-tirp-pipeline/` — the mining pipeline

Finished and verified. **Do not modify.** It produced the ALL matrices that
`try-tirp-prediction/` consumes.

| Path | What it is |
| --- | --- |
| `pipeline2_py39_selfcontained/` | **The bundle that actually mined the room's patterns** — Mediator + KarmaLego in pure Python 3.9. |
| `try-paste-py_pipeline/` | Its transfer generator — `make_drop.py` → 6 base64 chunks, plus `copy_part.ps1`. |
| `py_pipeline/` | The Python 3.10 development tree; byte-similar to the above but **not** what ran in the room. |
| `csv_pipeline/` | Earlier CSV-driven route using the compiled .NET engines; needs a runtime the room lacks. |
| `room_scale_validation/` | Scale tests done before the full room run. |
| `pipeline_*.py`, `config_*.json` | The original SQL-Server-era drivers; historical. |
| `RESEARCH_ROOM.md`, `COMMANDS.md`, `readme.md` | Pipeline-side documentation. |

Since 2026-12-11 the git repo is the whole `research room/` (see Section 1);
this folder is one subfolder of it. Tag `room-mining-v1` marks the commit whose
bundle mined the room.

---

## 4. `stroke_static_baseline/` — the static-features core

| File | What it does |
| --- | --- |
| `make_baseline_inputs.py` | Builds the static export from the raw source data; **shipped to the room by `_drop`, not forked.** |
| `predict_standalone.py` | The static-only model that stage 3 was built on; has all 7 bug fixes. |
| `run_static_baseline.py`, `run_static_fixed.py` | Driver scripts for the baseline model. |
| `run_mortality.py` | The same model pointed at a mortality outcome instead of stroke. |
| `diagnose_shap.py` | SHAP debugging helper. |
| `config.yaml`, `README.txt` | Settings and notes for this folder. |
| `data/`, `debug/`, `scrennshots/` | Its own inputs, debug dumps and saved screenshots *(folder name is misspelled in the repo)*. |

---

## 5. `archive/` — superseded, reference only

`archive/README.md` explains why each was retired. Nothing here is live.

| Folder | Why it is here |
| --- | --- |
| `vdi_stroke_v2/` | The predecessor predictor — **has all 7 static bugs and no temporal cutoff; do not build on it.** |
| `vdi_stroke/` | Its earlier version; `vdi_stroke/wheels/` is **the only offline pip kit in existence** (xgboost/shap, py39). |
| `python_mode/` | Single-file pure-Python KarmaLego; skips Mediator entirely, so it mines pre-abstracted CSVs. |
| `csv_mode/` | An earlier CSV-driven mining route. |
| `pipeline_package/` | An old packaged copy of the mining pipeline. |

---

## Maintenance

**The rule:** when a file is added, moved, renamed or retired, its line here is
updated **in the same session**. One sentence, plain language, says what the file
*does* — not why it exists and not what it found.

This is step 7 of the update protocol in `STATUS.md`.

If a file is in the room but not on the host (or the reverse), say so in its line —
that asymmetry is the thing most likely to confuse someone picking this up cold.
