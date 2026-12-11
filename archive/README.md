# archive/ — superseded, kept for reference

Moved here 2026-08-20. **Nothing in this folder is part of the current pipeline.**
Nothing was deleted; move a folder back up one level if you need it live again.

The active tree is now:

| Folder | Role |
|---|---|
| `sliding-window-tirp-pipeline/` | TIRP mining. `pipeline2_py39_selfcontained/` is what ran in the room; `try-paste-py_pipeline/` is the transfer |
| `try-tirp-prediction/` | the prediction deliverable, stages 0-3 |
| `stroke_static_baseline/` | fixed static core; owns `make_baseline_inputs.py` |
| `TAKS/` | source TAK knowledge base (provenance for `tak_2700.json`) |
| `STATUS.md` | **the live state file - read this first** |

---

## What is in here and why it was retired

### `pipeline_package/` (277 MB)
The original production pipeline: SQL Server + two compiled .NET 8 console apps
(Mediator `API.exe`, `KarmaLegoConsoleApp.exe`) orchestrated by Python.
**Retired because the research room has no .NET runtime and no SQL Server**, and
there is no channel to transfer a binary in (text pastes only).

Still the historical source of truth for the KarmaLego parameters - but those
values are now carried in `pipeline2_py39_selfcontained/config.json`, so read
them there. The authoritative set lived in the compiled binary's
`appsettings.json`, not the Python-side JSON configs:
`RelationsSet=Three, MaxLegoLevel=7, SACtype=CSAC, VersionType=Generic`,
plus `MVS 0.2-0.3, maxGap=0, timeUnit=Days, statistics_type_name=HorizontalSupport`.

### `csv_mode/`
The abandoned C#-rebuild: a CSV-backed `IDataAccess` (`DataAccessCsv.cs`) to be
pasted into the real KarmaLego source and rebuilt in-room.
**Retired because the room has no .NET SDK to run `dotnet build`.**
Its patient-selection/windowing logic is the ancestor of every later driver.

### `python_mode/`
Single-file pure-Python KarmaLego (`run_tirp_pipeline.py`, 3,748 lines,
pandas+numpy). Worked, and was "current" for a while - but it **skips Mediator
entirely**, mining pre-abstracted CSVs rather than reproducing the production
temporal abstractions. **Superseded by
`sliding-window-tirp-pipeline/pipeline2_py39_selfcontained/`**, which ports both
engines faithfully, is stdlib-only, and is what actually mined the room's
patterns on 2026-08-14.

### `vdi_stroke/` (445 MB) - predictor v1
Original self-contained offline predictor, ~444 MB of it bundled pip wheels
(Python 3.9 / manylinux2014). Calendar-window evaluation, raw pattern counts,
reported test AUC ~0.702. **Superseded by v2, then by `try-tirp-prediction/`.**
The `wheels/` folder is the only offline install kit that exists - if the room
ever needs xgboost/shap installed again, it is here.

### `vdi_stroke_v2/` - predictor v2
The leaner rewrite (patient-level 80/20 split, P3 rate-normalised pattern
features, reported test AUC ~0.758). **Retired, and it must not be built on:**

1. **It has no temporal cutoff.** It pools every window and splits by patient
   over the same era. v1 had the strict discovery/prediction separation; v2
   deleted it. `try-tirp-prediction/` restores it (cutoff 2015).
2. **`pipeline.py` still contains all 7 static bugs** that were fixed in
   `stroke_static_baseline/`: Age=0, Sex=0, NOAC NaN->0, NOAC concept mixing,
   file-order `.iloc[-1]`, comorbidity `Value` ignored, PermutationExplainer on
   one fold.
3. It reads `{obs_start, obs_end}` as **inclusive**, while the mining folder
   name's `KE` is **exclusive** - folder `2018-2020` observes 2018-2019 and its
   outcome year is 2020. Passing the folder name through unchanged both leaks
   the outcome year and labels on the wrong one. That mapping is encoded once in
   `try-tirp-prediction/common.py`; do not re-derive it.

Kept because STATUS.md cites it as the reference for what not to do, and its P3
rate-normalisation idea was carried forward.
