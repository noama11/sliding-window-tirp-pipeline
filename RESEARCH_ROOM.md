# Research Room — Complete Reference

> ## ⚠ SUPERSEDED IN PART — read `STATUS.md` first (corrected 2026-08-20)
>
> This file was accurate as of early August 2026 and is still the best background
> on *why* each approach was chosen or abandoned. But it is **no longer current on
> what to run**:
>
> | This file says | Actually |
> |---|---|
> | `python_mode/run_tirp_pipeline.py` is "CURRENT — USE THIS" | **Superseded.** The mining that actually ran in the room is `sliding-window-tirp-pipeline/pipeline2_py39_selfcontained/` |
> | `vdi_stroke_v2/` is "RECOMMENDED" for prediction | **Superseded.** It has 7 static bugs and no temporal cutoff. Prediction is `try-tirp-prediction/`, built on `stroke_static_baseline/` |
> | Directory tree in §4 | Missing `sliding-window-tirp-pipeline/`, `try-tirp-prediction/`, `stroke_static_baseline/`, `TAKS/` |
> | (2026-11-21) single-window experiment | **Current one is `exp_single_window_strict_k7y3/`** — scripts + output in one folder, room `pipline3\exp_single_window_strict_k7y3\`. `try-tirp-prediction/try-single-window/` has a leak; do not use it for results. |
>
> **`STATUS.md` is the live state file.** Where the two disagree, `STATUS.md` wins.

This document is the single source of truth for reproducing and running the AF/stroke
temporal-pattern-mining + prediction pipeline inside the offline "research room" VDI.
It consolidates everything known from prior work sessions, memory notes, and a full
file-by-file audit of this repository, so that anyone can pick this up cold.

---

## 1. Overview

The pipeline has two stages:

1. **TIRP mining** (Time-Interval Related Patterns) — mines temporal patterns
   (e.g. "drug A state X overlaps lab B trend Y") out of atrial-fibrillation (AF)
   patient data using the **KarmaLego** algorithm, for sliding knowledge/outcome
   windows, separately for stroke (YES) and non-stroke (NO) patient groups.
2. **Stroke prediction** — takes the mined patterns plus static patient features
   (demographics, comorbidities, NOAC anticoagulation quality, Charlson Comorbidity
   Index) and trains an XGBoost classifier (with SHAP explainability) to predict
   ischemic stroke.

Everything here is shaped by one constraint: **the research room is an air-gapped
VDI.** No internet, no .NET SDK, no SQL Server access to real data (data exists only
as CSV exports on a network share), and the only way to get *anything* into the room
is by **pasting text** (no file transfer channel) — verification of results happens
via screenshots that get transcribed back. This is why every deliverable is
text-only and minimal-file: the mining bundle rides in as 6 base64 chunks
(`try-paste-py_pipeline/`), the prediction package as 3 (`try-tirp-prediction/_drop/`).

---

## 2. The research-room environment

- **OS / Python:** Python 3.9.7, Linux x86_64. No internet access.
- **No .NET SDK** — rules out running or rebuilding any C# component (KarmaLego's
  original console app, the Mediator API).
- **No SQL Server** reachable from the room — all data exists only as CSV exports on
  a network share.
- **Offline dependency bundling** — any package must be pre-downloaded elsewhere and
  shipped as wheels targeting the room's exact platform:
  ```
  pip download -r requirements.txt -d wheels/ --platform manylinux2014_x86_64 --python-version 39 --only-binary=:all:
  ```
- **Known version ceiling:** `matplotlib >= 3.10` requires Python >= 3.10, so any
  package targeting this room's Python 3.9.7 must pin `matplotlib==3.9.4`.
- **Text-only transfer constraints** (from the original task brief,
  `task_pipe_line_research_room.md`):
  1. Never modify existing production code — the production pipeline is correct for
     when the real tools (Mediator, SQL Server) are eventually installed; all
     room-specific work must be new, additive, separate code.
  2. Only **text** can be pasted into the room, not files — so any deliverable
     should be as few files as possible, ideally one paste-and-run script.
  3. Text **cannot** be copied *out* of the room — verification happens by the user
     taking screenshots and an AI transcribing them, so any diagnostic command
     requested of the user must produce **short** output.
  4. Pipeline output format must remain byte-compatible with what the downstream
     prediction code expects to read. (Written when that consumer was
     `vdi_stroke_v2`; it is now `try-tirp-prediction/`, which reads the same
     `2_discovery_patterns/` + `3_windowed_patterns/` layout — but note it treats
     the folder name's `KE` as **exclusive**, which `vdi_stroke_v2` did not.)
  5. Compatibility with the prediction side must never break.

---

## 3. History / lineage of the approach

Three approaches were designed, in this order — understanding *why* two were
abandoned prevents re-treading them:

1. **Origin brief** — `task_pipe_line_research_room.md`. The initial ask: reproduce
   the production `MEDIATOR → KarmaLego` pipeline without a live Mediator install,
   using a static, pre-exported CSV of all Mediator abstractions instead.
2. **Abandoned: C# rebuild** — `plan-claude.md` (the design/planning transcript) and
   `csv_mode/` (the resulting deliverables: `DataAccessCsv.cs`, `INSTRUCTIONS.md`,
   `pipeline_stroke_csv.py`). This added a CSV-backed `IDataAccess` implementation to
   the real KarmaLego C# console app and a Python driver that shelled out to the
   rebuilt `.exe`. **Abandoned because the research room has no .NET SDK to rebuild
   the binary, and no way to transfer a rebuilt binary in (text-only paste).**
3. **Superseded: single-file pure-Python KarmaLego** — `python_mode/run_tirp_pipeline.py`.
   A single file bundling a from-scratch pure-Python KarmaLego mining engine (based on
   Shahar Oded's implementation) plus a Mediator-free patient-selection/windowing driver
   (derived from `csv_mode/pipeline_stroke_csv.py`'s logic). Needs only
   pandas + numpy, runs entirely in-process — no C#, no SQL Server, no Mediator.
   It works, but it **skips Mediator entirely** (mines pre-abstracted CSVs), so it
   could not reproduce the production abstractions.
4. **CURRENT — USE THIS: full Mediator + KarmaLego port** —
   `sliding-window-tirp-pipeline/pipeline2_py39_selfcontained/`. Stdlib-only (no
   pandas/numpy), Python 3.9, a faithful port of *both* engines including the TAK
   knowledge base (`tak_2700.json`), driven by `config.json` and run with
   `python run_pipeline.py` / `run_full.py`. **This is what actually mined the
   room's patterns on 2026-08-14.** Its sibling `py_pipeline/` is the identical
   development tree (declares a 3.10 floor); `pipeline2_py39_selfcontained/` is the
   shippable 3.9 copy — see its `PY39_PORT.md`. Transfer is
   `sliding-window-tirp-pipeline/try-paste-py_pipeline/` (`make_drop.py` → 6 base64
   chunks → `SETUP_ROOM.ps1` / `next.ps1` / `unpack.py`).

Byte-for-byte parity with the old C# pattern names is **not required**: downstream
discovery unions pattern columns by name and prediction retrains XGBoost fresh every
run, so mined patterns only need to be internally self-consistent — guaranteed by
using one shared symbol map per window across YES/NO/ALL. Pattern names *are*
comparable across cohorts, which is what makes the YES/NO/ALL reconciliation step in
`try-tirp-prediction/` possible.

---

## 4. Directory tree (annotated)

```
research room/
├── STATUS.md                         ← ** LIVE STATE FILE — READ THIS FIRST **
├── RESEARCH_ROOM.md                  ← this file (background; partly superseded)
├── input_all-descirption.md          the user's own data-provenance log
│
├── sliding-window-tirp-pipeline/     [CURRENT] TIRP mining — finished, do not modify
│   ├── pipeline2_py39_selfcontained/ ← ** THE PIPELINE THAT RAN IN THE ROOM **
│   │   ├── run_pipeline.py / run_full.py    entry points
│   │   ├── config.json               K=2 Y=1, MVS 0.2, MAX_LEGO_LEVEL 7, AF_KL_Stroke
│   │   ├── pyengine/                 stdlib-only Mediator + KarmaLego port
│   │   ├── tak_2700.json             pre-parsed TAK knowledge base (947 KB)
│   │   ├── data/                     raw_events.csv, knowledge_table.csv, projects.csv
│   │   ├── PY39_PORT.md              what changed from py_pipeline/ and how it was proven
│   │   └── HANDBOOK.md, PHASE*.md    design + phase results
│   ├── py_pipeline/                  identical DEVELOPMENT tree (declares a 3.10 floor)
│   ├── try-paste-py_pipeline/        [TRANSFER] make_drop.py → 6 base64 chunks
│   ├── csv_pipeline/                 earlier CSV-only route
│   └── pipeline_stroke.py, config_*.json    original SQL/.NET orchestration scripts
│
├── try-tirp-prediction/              [CURRENT] the prediction deliverable, stages 0–3
│   ├── README.md                     run order, gate meanings, inherited fixes
│   ├── common.py                     owns the KE-is-EXCLUSIVE off-by-one — do not re-derive
│   ├── precheck.py, predict_with_patterns.py, audit.py
│   ├── try-single-window/            [SUPERSEDED] single-window v1 — leak, do not use for results
│   └── _drop/make_drop_pred.py       transfer generator → 3 pastes
│
├── exp_single_window_strict_k7y3/    [CURRENT, 2026-11-21] single-window STRICT experiment
│   ├── README.md                     layout + the 4 room steps
│   ├── scripts/                      run_subset_mining.py, run_single_window_strict.py, config_single.yaml
│   ├── mining/                       (room only) ALL matrix, patient lists, 12 per-fold YES/NO legs
│   └── output/                       (room only) model results
│
├── stroke_static_baseline/           [CURRENT] fixed static core (all 7 bugs fixed)
│   ├── make_baseline_inputs.py       builds raw_patient_data.csv / df_Noac_QA.csv
│   └── predict_standalone.py         stage 3 is built on this
│
├── TAKS/                             source TAK knowledge base (provenance for tak_2700.json)
│   ├── concept_list_for_run.md
│   └── TAKs_To_Run-*.zip
│
└── archive/                          [SUPERSEDED] see archive/README.md — nothing here is live
    ├── pipeline_package/             legacy .NET 8 + SQL Server production pipeline (277 MB)
    ├── csv_mode/                     abandoned C#-rebuild (no .NET SDK in the room)
    ├── python_mode/                  single-file pure-Python KarmaLego (skips Mediator)
    ├── vdi_stroke/                   predictor v1 (445 MB, incl. the only offline wheel kit)
    └── vdi_stroke_v2/                predictor v2 — 7 static bugs, no cutoff, DO NOT BUILD ON
```

In the room everything lives under
`Z:\R10-Headquarters\R10-AF\Noam\prediction_model\pipline3\`: the mining bundle
unpacks at that root (with the 14 GB `data\raw_events.csv`), and the prediction
package sits in the `try-tirp-prediction\` subfolder beside it. Verified by the
user 2026-11-21:

```
Z:\R10-Headquarters\R10-AF\Noam\prediction_model\
    data_full\                          static data (88,547 patients)
    pipline3\                           = host sliding-window-tirp-pipeline/pipeline2_py39_selfcontained/
        data\raw_events.csv             mining input (14 GB)
        results\                        mining output of the cutoff design
        try-tirp-prediction\            = host try-tirp-prediction/
        exp_single_window_strict_k7y3\  = host exp_single_window_strict_k7y3/ (scripts\, mining\, output\)
```

Host and room folder names differ: host `pipeline2_py39_selfcontained/X` is room
`pipline3\X`.

---

## 5. Component deep-dive

### 5.1 `archive/pipeline_package/` — legacy production pipeline (ARCHIVED, cannot run in room)

A three-tier system: **SQL Server + two compiled .NET 8.0 console apps (Mediator,
KarmaLego)**, orchestrated by Python via `subprocess`. This is the *authoritative
source* every later approach's KarmaLego parameters were derived from — but it
**cannot run in the research room** (no .NET runtime to install offline, no SQL
Server with real data, and Mediator needs an external `TakEntities` folder that
isn't bundled).

| File | Size | Description |
|---|---|---|
| `README_OFFLINE_SETUP.md` | — | Layout + offline extraction paths (`MediatorCore`→`C:\MediatorCore`, `KarmaLego`→`Desktop\karma\KarmaLego`, `pipeline`→`Desktop\karma\config files\pipeline`); prerequisites: .NET 8.0 Runtime, SQL Server ODBC Driver 17/18, pyodbc (offline pip). |
| `APPLY_PATH_FIX.md` | — | Design doc for the portability patch that produced `pipeline/bootstrap.py` (see below). |
| `docs/prompt-repo.md` | — | User's own working notes: room has no SQL Server w/ data, only CSV; Mediator's *output* is also available as CSV — this is the direct motivation for the later CSV/python_mode reimplementations. |
| `pipeline/readme.md` | — | Full pipeline description: SQL Server (patient selection) → MEDIATOR (temporal abstraction) → KarmaLego (TIRP mining), sliding K(nowledge)/Y(outcome) windows. |
| `pipeline/COMMANDS.md` | — | Exact run commands (assumes local `venv`): `pipeline_stroke.py`, `pipeline_mortality.py`, `pipeline_all_patients.py`, `pipeline_from_patient_list.py --patients ... --k-start .. --k-end ..` / `--all-windows`, `run_specific_windows_stroke.py`, `test_pipeline.py {sql,windows,stroke,nostroke,window}`. |
| `pipeline/bootstrap.py` | 6,472 B | Auto-fixes hardcoded paths so the package is relocatable: rewrites `cfg["paths"]` for the bundled exes based on the calling script's own location; validates required files exist; syncs KarmaLego's `appsettings.json`. |
| `pipeline/pipeline_stroke.py` | 11,434 B | Full YES/NO stroke pipeline. Per sliding window: selects `Stroke_Ischemic` patients in the outcome range → runs Mediator batched via `API.exe Query CalculateAbstractionsInBatchByTime` → updates KarmaLego's config/appsettings → runs `KarmaLegoConsoleApp.exe` → repeats for 3× random no-stroke controls. |
| `pipeline/pipeline_all_patients.py` | 9,306 B | Same engine, no YES/NO split — all patients with any record in the K window. |
| `pipeline/pipeline_mortality.py` | 11,450 B | Same as stroke but outcome concept is `Date_Ptira` (Hebrew: date of death). |
| `pipeline/pipeline_from_patient_list.py` | 11,063 B | Runs against a fixed patient-ID file instead of querying the DB; CLI: `--patients <file>`, `--k-start/--k-end` or `--all-windows [--start-year Y]`. |
| `pipeline/run_specific_windows_stroke.py` | 440 B | One-off script reusing `pipeline_stroke.py` internals for a hardcoded window list. |
| `pipeline/check_sql_results.py` | 1,576 B | Manual DB sanity check (`SELECT TOP 100 ... InputPatientsData`) — not part of the orchestrated pipeline. |
| `pipeline/test_pipeline.py` | 3,292 B | Diagnostic CLI. **Known bug:** imports `from tirp_pipeline import (...)` — module `tirp_pipeline` does not exist in this package (only `pipeline_stroke.py` etc.); this import fails as written. |
| `pipeline/config_stroke.json` | 1,821 B | `window`: K=2, Y=1, STEP=1, START_YEAR=2010, END_DATE="2024-10-08". `karmalego`: MVS=0.2, 76 concept IDs, maxGap=0, timeUnit="Days", statistics_type_name="HorizontalSupport". `database`: server `MLS05-T\MEDLAB_DEV`, DB `Af_Clalit_Community`, PROJECT_ID=40144. |
| `pipeline/config_mortality.json` | 1,682 B | Same window params; outcome via `Date_Ptira`-related concepts (40 concept IDs); MVS=0.2. |
| `pipeline/config_all_patients.json` | 1,793 B | window: K=2, STEP=1, START_YEAR=2000 (no Y — no outcome window); MVS=0.3 (higher than stroke/mortality); same 76-concept list as stroke. |
| `pipeline/patients/train_ids.txt` | — | **3,672 patient IDs** |
| `pipeline/patients/test_ids.txt` | — | **918 patient IDs** (~4:1 train/test ratio) |
| `KarmaLego.zip` | 58 MB (60,459,347 B) | Zipped bundle of KarmaLego build/source. |
| `KarmaLego_src/KarmaLego/` | — | Full git clone (fork of `AdarGr/KarmaLego`). Contains `KarmaLegoConsoleApp/` (CLI entry), `KarmaLegoCore/` (algorithm library: BO/DA/DS/Enumerations), `Tests/` (validates RelationsSet×SACtype combos: Two/Three/Seven × SSAC/LSAC/CSAC), `README.md`, `KarmaLego_User_Guide.md`. |
| `KarmaLego/KarmaLegoConsoleApp/bin/Release/net8.0/` | — | Compiled, ready-to-run .NET 8.0 build (`KarmaLegoConsoleApp.exe` + deps + live `appsettings.json`). Still requires the .NET 8.0 runtime installed. |
| `MediatorCore/Mediator/APICore/bin/Release/net8.0/` | — | Compiled .NET 8.0 `API.exe` ("MEDIATOR"), with layered DLLs (`DataAccessServices`, `ComputationalServices`, `TakParser`, Swagger). |

**The effective, authoritative KarmaLego mining parameters** (found in the compiled
binary's `appsettings.json`, not in the Python-side JSON configs):
```json
"RelationsSet": "Three",
"MaxLegoLevel": "7",
"SACtype": "CSAC",
"VersionType": "Generic",
"SplitData": "true",
"NumberOfFolds": "1"
```
Combined with the Python `config_*.json` `karmalego` block (`MVS` 0.2–0.3, `maxGap=0`,
`timeUnit="Days"`, `statistics_type_name="HorizontalSupport"`, per-pipeline concept-ID
lists), this is the exact parameter set every later reimplementation (`csv_mode`,
`python_mode`) mirrors.

### 5.2 `archive/csv_mode/` + `plan-claude.md` — abandoned C#-rebuild approach (ARCHIVED)

Do not use — kept only so nobody re-derives it from scratch.

| File | Size | Description |
|---|---|---|
| `plan-claude.md` | 17,399 B / 361 lines | Design/planning transcript for the C#-rebuild. Confirms KarmaLego reads `InputPatientsData ∪ OutputPatientsData` (not abstractions-only); concepts resolved via `KnowledgeTable` export; decides "Approach A" (Python pre-filters, C# stays dumb). |
| `csv_mode/DataAccessCsv.cs` | 11,617 B / 277 lines | New `IDataAccess` C# implementation reading CSV instead of SQL Server (`data=<path>;knowledge=<path>` connection string). Meant to be pasted into `KarmaLegoCore\BO\DataServices\`. |
| `csv_mode/INSTRUCTIONS.md` | 5,309 B / 136 lines | Paste/build steps: add `DataAccessCsv.cs`, patch `DataDAFactory.cs` and `KarmaLegoMain .cs` (note literal space in filename) with a `"CSV"` branch, `dotnet build -c Release`, then verify with short PowerShell diagnostics (`Get-Content ... -TotalCount N`). |
| `csv_mode/pipeline_stroke_csv.py` | 15,712 B / 405 lines | Mediator-free Python driver that still shells out to the rebuilt `KarmaLegoConsoleApp.exe` via `subprocess`. Its patient-selection/windowing logic (`get_stroke_patients`, `get_no_stroke_patients`, `build_window_csv`) is the direct ancestor of the `python_mode` driver. |

**Why abandoned:** the research room has no .NET SDK to run `dotnet build`, and there
is no channel to transfer a pre-built binary in (only text can be pasted).

### 5.3 `archive/python_mode/` — SUPERSEDED (ARCHIVED, kept for reference)

**Not what ran in the room.** See §3 item 4 —
`sliding-window-tirp-pipeline/pipeline2_py39_selfcontained/` replaced this.
The description below is retained because its parameter derivations are still
correct and were carried forward.

| File | Size | Description |
|---|---|---|
| `README.md` | 6,810 B / 111 lines | Full run instructions: this is a paste-and-run, dependency-free (pandas+numpy only) file. Documents preflight → one-window smoke test → full detached run (`nohup python -u run_tirp_pipeline.py > tirp_run.log 2>&1 &`), the resume-by-default behavior, output wiring into `vdi_stroke_v2`, and the full derived-parameter table. |
| `run_tirp_pipeline.py` | 161,897 B / 3,748 lines | Single file: pure-Python KarmaLego engine (concatenated from 4 modules) + Mediator-free driver. See breakdown below. |

**Internal structure of `run_tirp_pipeline.py`:**

| Lines | Section |
|---|---|
| 84–225 | `CONFIG` dict (all tunables, see table below) |
| 227–276 | Config flattening into module constants |
| 281–717 | `core/relation_table.py` — Allen-relation composition tables (2/3/5/7 relation granularities) |
| 718–992 | `core/utils.py` — time/relation helpers, candidate generation, pattern decoding |
| 993–1239 | `core/io.py` — CSV → engine-format preprocessing, symbol mapping, datetime parsing |
| 1240–3154 | `core/karmalego.py` — engine classes: `TreeNode`, `TIRP`, `KarmaLego`, `Karma` (singleton + frequent-pair discovery), `Lego` (DFS pattern extension) |
| 3155–3748 | Driver — windowing, patient selection, streaming/chunking, prefilter cache, resume, preflight, orchestration |

**Full `CONFIG` dict** (exact values):

```python
CONFIG = {
    "window": {"K": 2, "Y": 1, "STEP": 1, "START_YEAR": 2010, "END_DATE": "2024-10-08"},
    "karmalego": {
        "MIN_VER_SUPP": 0.2,          # from config_stroke.json MVS
        "NUM_RELATIONS": 3,            # from appsettings.json RelationsSet="Three"
        "MAX_LENGTH": 7,                # from appsettings.json MaxLegoLevel
        "MIN_LENGTH": 1,
        "EPSILON": pd.Timedelta(0),     # from C# CoreParameters Epsilon=0
        "MAX_DISTANCE": pd.Timedelta(0),# from config_stroke.json maxGap=0
        "COUNT_STRATEGY": "all",        # HorizontalSupport = instance count
    },
    "USE_CONCEPT_FILTER": True,
    "CONCEPT_IDS": "2000,2001,...,451",   # 68 numeric IDs (matches production)
    "CONCEPT_NAMES": [ ... 68 names ... ],# embedded so KnowledgeTable file not needed
    "MINE_RAW_INPUT": False,               # not implemented in streaming mode
    "TARGET_CONCEPT": "Stroke_Ischemic",
    "EXCLUDE_CONCEPTS": ["Stroke_Ischemic"],   # anti-label-leakage
    "NO_RATIO": 3,
    "RANDOM_SEED": None,
    "INPUT_ALL_CSV": r"input_all_all_all.csv",
    "ABSTRACTION_CSVS": [r"data-mediator\Beta_Blokers.csv",
                         r"data-mediator\Rest_of_Data.csv",
                         r"data-mediator\Trends.csv"],
    "KNOWLEDGE_CSV": r"Z:\R10-Headquarters\R10-AF\Noam\knowledge_table_stroke.csv",
    "OUTPUT_DIR": "<script_dir>/tirp_output",
    "SCRATCH_DIR": "<script_dir>/_scratch",
    "SHOW_PROGRESS": False,
    "LOW_MEMORY": True,                # required for the real 14GB/6GB files
    "CHUNK_ROWS": 1_000_000,
    "PREFILTER_TO_LOCAL": True,        # one network pass instead of one per window
    "RESUME": True,                    # skip windows whose outputs already exist
    "PREFLIGHT_SAMPLE_ROWS": 300_000,
    "WRITE_WINDOWED_ALL": True,
}
```

**Critical gotcha — `MAX_DISTANCE = pd.Timedelta(0)`:** reproduces the C#
`maxGap=0` semantics exactly (`es >= maxGap` in `RelationsLogicBO.GetRelation`
means any non-negative gap is dropped) — so **only overlapping/containing
interval pairs form relations; no sequential "A then B" patterns are mined.**
Raise `MAX_DISTANCE` (e.g. `pd.Timedelta(days=30)`) to also mine sequential
patterns.

**Inputs expected** (all on a network share, confirmed sizes in-room):
- `input_all_all_all.csv` ≈ **14 GB** — raw Mediator input/EAV table, used only for
  patient selection (never fully loaded — chunked scan).
- `data-mediator\Beta_Blokers.csv` ≈ **17 MB**
- `data-mediator\Rest_of_Data.csv` ≈ **5 GB**
- `data-mediator\Trends.csv` ≈ **1 GB**
  (schema: `PatientID, ConceptName, StartTime, EndTime, Value` — note the real
  header has a **trailing space on the last column** (`'Value '`), handled by
  header normalization.)
- Optional `knowledge_table_stroke.csv` — only needed if `CONCEPT_NAMES` isn't
  pre-populated (it already is, so this file is not required in practice).

**Outputs produced:**
```
<OUTPUT_DIR>/2_discovery_patterns/window_<KS>_<KE>/<KS>-<KE>_YES_patterns.csv
<OUTPUT_DIR>/2_discovery_patterns/window_<KS>_<KE>/<KS>-<KE>_NO_patterns.csv
<OUTPUT_DIR>/3_windowed_patterns/all_results_window_<KS>_<KE>.csv
```
Plus scratch/intermediate: `<SCRATCH_DIR>/window_<KS>_<KE>/symbol_map.json` +
`inverse_symbol_map.json`, and `<SCRATCH_DIR>/abstractions_cache.csv` (one-pass
local cache when `PREFILTER_TO_LOCAL=True`).

**PatientIDs are long hex strings**; `Value` dtype varies (bool in input,
numeric-strings in abstractions) — handled by the driver's normalization.

### 5.4 `archive/vdi_stroke/` (v1) — original self-contained predictor package (ARCHIVED)

Total size **~446 MB**, dominated by bundled wheels.

| File | Size | Description |
|---|---|---|
| `README.md` | 4,105 B | Setup/usage guide: `install.sh` → paste inputs → `1_run_discovery.py` → `2_run_prediction.py` → read `output/prediction/RESULTS.md`. |
| `install.sh` | 768 B | Offline installer: `python -m pip install --no-index --find-links wheels -r requirements.txt`, verifies `import xgboost, shap, pandas`. |
| `requirements.txt` | 288 B | Pinned for Python 3.9.7 / Linux x86_64: `numpy==1.26.4`, `pandas==2.2.3`, `scipy==1.13.1`, `scikit-learn==1.6.1`, `xgboost==2.0.3`, `shap==0.48.0`, `statsmodels==0.14.6`, `matplotlib==3.9.4`, `seaborn==0.13.2`, `PyYAML==6.0.2`. |
| `config.yaml` | 2,594 B | `complication: stroke`, `target_event: Ischemic_Stroke`, `K: 5`, `Y: 1`. `discovery`: alpha=0.05, min_weight=0.001, top_n=50. `prediction`: n_folds=5, ensemble=true, `train_windows: [2010-2015, 2013-2018]`, `test_windows: [2016-2021]`. `xgb_params` (conservative preset): max_depth=3, learning_rate=0.1, subsample=0.6. |
| `1_run_discovery.py` | 10,335 B | Loads YES/NO pattern CSVs, Z-test + KS-test + KL-divergence per pattern, Bonferroni correction, writes `all_test_results.csv`, `significant_patterns.csv`, `meaningful_patterns.csv`, `top50_patterns.csv`, and a 4-panel diagnostic PNG. |
| `2_run_prediction.py` | 16,779 B | Builds features per window, runs 5-fold patient-level CV + ensemble, SHAP analysis, writes `RESULTS.md` + plots. |
| `lib/data_loading.py`, `feature_building.py`, `model.py`, `shap_analysis.py`, `__init__.py` | — | Feature extraction, `DEFAULT_XGB_PARAMS`/`CONSERVATIVE_XGB_PARAMS`, patient-level `KFold` CV, SHAP explainer + component-level SHAP aggregation. |
| `src/config/base_config.py`, `src/features/**` | — | OOP-style extractor hierarchy (`BaseFeatureExtractor` ABC): `DemographicExtractor`, `ComorbidityExtractor`, `CCIExtractor`, `NOACQualityExtractor`. 16 static features total (Age, Sex, 12 comorbidities, CCI, NOAC score, NOAC on-treatment). |
| `input/1_data/PASTE_HERE.md` | 4,211 B | Spec: `raw_patient_data.csv` (EAV: PatientID/ConceptName/Value/StartTime/EndTime) + `df_Noac_QA.csv`. |
| `input/2_discovery_patterns/PASTE_HERE.md` | 2,465 B | Folder-per-window layout spec (`window_<start>_<end>/<start>-<end>_YES_patterns.csv` + `_NO_patterns.csv`). |
| `input/3_windowed_patterns/PASTE_HERE.md` | 1,979 B | Filename convention `all_results_window_{obs_start}_{obs_end}.csv`. |
| `wheels/*.whl` (29 files) | **≈444 MB total** | Offline pip bundle, Python 3.9 / manylinux2014_x86_64. See size table in §8. |
| `vdi_transfer/install_shap.py` | 614,532 B | Self-installing offline SHAP installer: embeds two wheels as base64 text (SHA-256 verified) so it can be pasted as plain text into an air-gapped room with no file-transfer channel. |
| `vdi_transfer/make_installer.py` | 2,469 B | Generator that builds `install_shap.py` from the two wheel files. |
| `vdi_transfer/shap-0.41.0-cp39-cp39-win_amd64.whl` | 435,562 B | Older SHAP wheel, **Windows** build (distinct from the Linux 0.48.0 wheel in `wheels/`). |
| `vdi_transfer/slicer-0.0.7-py3-none-any.whl` | 14,954 B | Matching slicer dependency for the wheel above. |

### 5.5 `archive/vdi_stroke_v2/` (v2) — leaner predictor rewrite (ARCHIVED — DO NOT BUILD ON)

Total size **~88 KB**, **no bundled wheels** — README instructs checking what's
already installed and installing only missing packages. States it is the
**"best method found in our experiments"**.

| File | Size | Description |
|---|---|---|
| `README.txt` | 7,946 B | Full guide. Patient-split 80/20 (disjoint patients), 2 windows (K=2, Y=1), rate-normalized pattern features ("P3"), tuned XGBoost, patient-level 5-fold CV ensembled. **Reported held-out test AUC ≈0.758, up from ≈0.702 with the old raw-count pipeline (+0.056).** |
| `config.yaml` | 2,903 B | `K: 2, Y: 1`. New `split:` block — `method: patient, test_size: 0.20, random_state: 42`. `windows: [{2018,2020}, {2019,2021}]`. New `features:` block — `rate_normalize: true` ("the unlock"). `xgb_params` (tuned via a 432-config sweep): max_depth=4, learning_rate=0.05, subsample=0.8. |
| `requirements.txt` | 898 B | Same core pins as v1 except `matplotlib==3.10.3` (tested against Python 3.10); explicitly lenient ("nearby versions are usually fine"). |
| `1_run_discovery.py` | 5,832 B | Same Z-test logic as v1 but drops KS-test/KL-divergence/plotting; adds `discovery_log.txt`. |
| `2_run_prediction.py` | 13,137 B | Patient-level 80/20 split with an explicit `assert not overlap` leakage guard; applies P3 rate-normalization; writes `RESULTS.txt` + machine-readable `summary.json`. |
| `pipeline.py` | 20,647 B | Single consolidated library file (replaces v1's `lib/`+`src/` split) — plain functions, no ABC/Config object, easy to paste as one file. Contains `make_patient_split`, `rate_normalize_patterns` (the P3 transform), `run_patient_split_cv`, SHAP functions. |
| `input/1_data/PASTE_HERE.txt`, `input/2_discovery_patterns/PASTE_HERE.txt`, `input/3_windowed_patterns/PASTE_HERE.txt` | — | Same specs as v1, condensed to plain text, matched to v2's default years. |

**The P3 trick, in one sentence:** raw pattern occurrence counts mostly reflect
healthcare-utilization/testing frequency rather than clinical state, so dividing
each pattern's count by `(patient's total events in window + K_smooth)` turns it
into a clinically meaningful *rate* — this is what raised test AUC by +0.056.

### 5.6 v1 vs v2 comparison (both archived; superseded by `try-tirp-prediction/`)

| Aspect | `vdi_stroke` (v1) | `vdi_stroke_v2` (v2) |
|---|---|---|
| Footprint | ~446 MB (wheels bundled) | ~88 KB (no binaries) |
| Dependency strategy | Full offline installer + wheels | Check-what's-installed, install only gaps |
| Code organization | `lib/` + `src/` package split, OOP/ABC | One consolidated `pipeline.py` |
| Evaluation split | Calendar-window (train 2010-2018, test 2016-2021) | Patient-level 80/20, leakage-asserted |
| Pattern features | Raw counts | Rate-normalized (P3) |
| Windows (default) | K=5, Y=1, 3 windows | K=2, Y=1, 2 windows |
| XGBoost | max_depth=3, lr=0.1, subsample=0.6 | max_depth=4, lr=0.05, subsample=0.8 (tuned) |
| Step-1 diagnostics | Z-test + KS-test + KL-divergence + PNG | Z-test only + text log |
| Outputs | `RESULTS.md` + rich plots | `RESULTS.txt` + `summary.json` (machine-readable) |
| Reported test AUC | ≈0.702 | ≈0.758 |

**Recommendation (SUPERSEDED): use v2.** No longer true — v2 has no temporal
cutoff and carries all 7 static bugs (see `archive/README.md`). Both v1 and v2 are
archived; the live predictor is `try-tirp-prediction/`, built on
`stroke_static_baseline/predict_standalone.py`.

---

## 6. End-to-end run recipe

> **⚠ This recipe is the SUPERSEDED `python_mode` + `vdi_stroke_v2` route.**
> The route that actually ran is:
> `sliding-window-tirp-pipeline/try-paste-py_pipeline/` (transfer) →
> `pipeline2_py39_selfcontained/run_pipeline.py` (mining) →
> `try-tirp-prediction/` stages 0–3 (prediction). See `STATUS.md` §7–§8 and
> `try-tirp-prediction/README.md` for the current run order.
> The steps below are kept as the historical record of the abandoned route.

1. Paste `python_mode/run_tirp_pipeline.py` into the room.
2. Edit the `CONFIG` block at the top: point `INPUT_ALL_CSV`, `ABSTRACTION_CSVS`,
   and `OUTPUT_DIR` at the room's actual paths.
3. Run preflight (seconds, no full scan): `python run_tirp_pipeline.py --preflight`.
   Fix anything it flags (especially concept-name mismatches — "the #1 silent
   failure → empty patterns").
4. Narrow the window for a one-window smoke test (e.g. `START_YEAR=2018,
   END_DATE="2021-12-31"`), run, and sanity-check the 3 output CSVs.
5. Restore the full window range and run detached + logged:
   `nohup python -u run_tirp_pipeline.py > tirp_run.log 2>&1 &`
   (resume is on by default — safe to restart if interrupted).
6. Copy (or point `OUTPUT_DIR` directly at) the resulting
   `2_discovery_patterns/` and `3_windowed_patterns/` folders into
   `vdi_stroke_v2/input/`.
7. Paste `vdi_stroke_v2/pipeline.py`, `1_run_discovery.py`, `2_run_prediction.py`,
   `config.yaml`, `requirements.txt` into the room (check what's already installed
   before installing anything).
8. Paste the two raw-data files into `vdi_stroke_v2/input/1_data/` per
   `PASTE_HERE.txt`.
9. Run `python 1_run_discovery.py`, then `python 2_run_prediction.py`.
10. Read `output/prediction/RESULTS.txt` and `summary.json` for headline metrics
    (`val_cv_auc`, `ensemble_test_auc`, `brier`).

---

## 7. Known gotchas / constraints

| Gotcha | Detail |
|---|---|
| No copy-out of text | Verification happens via user screenshots transcribed back — any diagnostic command requested of the user must have **short** output. |
| Trailing-space header | Real abstraction CSVs have `'Value '` (trailing space) as the last column header — handled by header normalization in the driver. |
| `maxGap=0` semantics | Disables sequential ("Before") pattern mining entirely — only overlapping/containing pairs are found. Intentional, to match production. Raise `MAX_DISTANCE` to change this. |
| Label leakage | `Stroke_Ischemic` must stay in `EXCLUDE_CONCEPTS` or the model will see the label as a feature. |
| matplotlib ceiling | `matplotlib >= 3.10` needs Python >= 3.10 — v1 (py3.9 room) pins `3.9.4`; v2 (py3.10-tested) uses `3.10.3`. Check the room's actual Python version before installing. |
| `test_pipeline.py` broken import | In `pipeline_package/pipeline/test_pipeline.py`: imports a nonexistent `tirp_pipeline` module — known-broken, not part of the working chain, ignore or fix if ever touched. |
| PatientID format | Long hex strings; `Value` dtype varies (bool in raw input, numeric-strings in abstractions) — both handled by the driver. |
| Big-file scale | `input_all_all_all.csv` ≈14 GB, `Rest_of_Data.csv` ≈5 GB, `Trends.csv` ≈1 GB, `Beta_Blokers.csv` ≈17 MB — never load fully; `LOW_MEMORY=True` + chunked scanning + `PREFILTER_TO_LOCAL` (one network pass, not one per window) are required. |
| No .NET, no SQL Server in room | Rules out `pipeline_package/` and `csv_mode/` entirely — use `python_mode/` only. |
| Only text pastes in | No file-transfer channel — deliverables must be minimal-file, ideally single-file, paste-and-run. |
| Checksums differ after paste | Notepad saves CRLF line endings, so a pasted file's SHA-256 differs from the host's LF file even when the text is identical. Compare against the **CRLF** hash (2026-11-21). |
| Mining `--data-dir` | The mining code resolves a relative `--data-dir` against `pipline3\` (its own folder), not the current folder — always `.\data`. Prediction scripts' paths ARE relative to the current folder (2026-11-21). |

---

## 8. Quick-reference size manifest

**`vdi_stroke/wheels/` (29 files, Python 3.9 / manylinux2014_x86_64, ≈444 MB total):**

| Wheel | Size |
|---|---|
| xgboost-2.0.3-py3-none-manylinux2014_x86_64.whl | **297,094,586 B (~283 MB)** — largest file in the repo |
| scipy-1.13.1-...whl | 38,612,244 B |
| llvmlite-0.43.0-...whl | 43,871,777 B |
| numpy-1.26.4-...whl | 18,249,516 B |
| pandas-2.2.3-...whl | 13,068,928 B |
| scikit_learn-1.6.1-...whl | 13,518,605 B |
| statsmodels-0.14.6-...whl | 10,411,609 B |
| pillow-11.3.0-...whl | 7,626,020 B |
| matplotlib-3.9.4-...whl | 8,314,492 B |
| numba-0.60.0-...whl | 3,695,086 B |
| fonttools-4.60.2-...whl | 4,835,385 B |
| shap-0.48.0-...whl | 997,247 B |
| kiwisolver-1.4.7-...whl | 1,607,044 B |
| PyYAML-6.0.2-...whl | 737,360 B |
| pytz-2026.2-...whl | 510,141 B |
| tzdata-2026.2-...whl | 349,321 B |
| seaborn-0.13.2-...whl | 294,914 B |
| patsy-1.0.2-...whl | 233,301 B |
| python_dateutil-2.9.0.post0-...whl | 229,892 B |
| joblib-1.5.3-...whl | 309,071 B |
| packaging-26.2-...whl | 100,195 B |
| pyparsing-3.3.2-...whl | 122,781 B |
| typing_extensions-4.15.0-...whl | 44,614 B |
| colorama-0.4.6-...whl | 25,335 B |
| cloudpickle-3.1.2-...whl | 22,228 B |
| threadpoolctl-3.6.0-...whl | 18,638 B |
| slicer-0.0.8-...whl | 15,251 B |
| cycler-0.12.1-...whl | 8,321 B |
| six-1.17.0-...whl | 11,050 B |
| tqdm-4.68.0-...whl | 78,247 B |

**Other large/binary artifacts:**

| File | Size |
|---|---|
| `pipeline_package/KarmaLego.zip` | 58 MB (60,459,347 B) |
| `vdi_stroke/vdi_transfer/install_shap.py` | 614,532 B |
| `vdi_stroke/vdi_transfer/shap-0.41.0-cp39-cp39-win_amd64.whl` | 435,562 B |
| `vdi_stroke/vdi_transfer/slicer-0.0.7-py3-none-any.whl` | 14,954 B |
| `python_mode/run_tirp_pipeline.py` | 161,897 B (3,748 lines) |

**Patient-ID list line counts (`pipeline_package/pipeline/patients/`):**

| File | Lines (patient IDs) |
|---|---|
| `train_ids.txt` | 3,672 |
| `test_ids.txt` | 918 |

**Real-data scale on the network share** (confirmed in-room):

| File | Approx. size |
|---|---|
| `input_all_all_all.csv` | ≈14 GB |
| `Rest_of_Data.csv` | ≈5 GB |
| `Trends.csv` | ≈1 GB |
| `Beta_Blokers.csv` | ≈17 MB |
