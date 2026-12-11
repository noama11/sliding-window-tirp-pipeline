# Stroke prediction from temporal patterns (TIRPs)

This is MSc thesis code. It predicts stroke in atrial-fibrillation patients by combining
static clinical features with temporal patterns (TIRPs), which are mined from patient
histories with Mediator and KarmaLego.

All code runs in an air-gapped research room. It is written on a laptop and carried
into the room by pasting. **No patient data is in this repository.** The repository is private,
because some files contain internal research-room paths.

## Start here

- **[STATUS.md](STATUS.md)**: the current phase, the next step, and every measured number.
- **[PROJECT_STRUCTURE.md](PROJECT_STRUCTURE.md)**: one line for every folder and file.
- [HISTORY.md](HISTORY.md): what happened in each session, and superseded results.

## Folders

| Folder | What it is |
| --- | --- |
| [`try-tirp-prediction/`](try-tirp-prediction/) | **The deliverable.** Pattern discovery, then matching, then the XGBoost prediction model. |
| [`exp_single_window_strict_k7y3/`](exp_single_window_strict_k7y3/) | Single-window experiment with a patient split. Pattern mining is redone in each fold. |
| [`sliding-window-tirp-pipeline/`](sliding-window-tirp-pipeline/) | The TIRP mining pipeline (Mediator and KarmaLego in pure Python 3.9). It is finished. |
| [`stroke_static_baseline/`](stroke_static_baseline/) | The static-features model and the script that builds the static data export. |
| [`TAKS/`](TAKS/) | The source knowledge base (concept definitions) behind `tak_2700.json`. |
| [`archive/`](archive/) | Superseded work. Only its README is kept in git. |
