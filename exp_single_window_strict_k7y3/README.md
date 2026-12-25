# exp_single_window_strict_k7y3 — everything for this experiment, in one folder

One k=7, y=3 window per patient (observe 2013–2019, predict 2020–2022), 70/30
patient split, 5-fold CV. **YES/NO mining is redone per fold**, on that fold's
training patients only, so no validation or test patient's label ever decides
which patterns exist. (Stroke data stops after 2022, hence 2013 not 2015.)

| Step | Mined on | Uses labels? |
| --- | --- | --- |
| ALL mining (feature values) | every patient | no |
| YES/NO mining, folds 1–5 | that fold's training patients (~56%) | train only |
| YES/NO mining, final | the 70% development set | dev only |
| 30% test | never mined with labels | — |

## Layout (room)

```
Z:\R10-Headquarters\R10-AF\Noam\prediction_model\
    data_full\                         static data (exists)
    pipline3\                          mining code + data\raw_events.csv (exists)
        try-tirp-prediction\           shared prediction code (exists)
        exp_single_window_strict_k7y3\ THIS FOLDER (new)
            scripts\                   the 4 files below
            mining\                    created by step 1: mining output + patient lists
            output\                    created by step 4: model results
```

The scripts find their shared code by position: `run_subset_mining.py` uses
`pipline3\run_pipeline.py`, `run_single_window_strict.py` uses
`pipline3\try-tirp-prediction\`. Old files are not changed.

## Room steps — run ALL of them from `exp_single_window_strict_k7y3\scripts\`

Output goes to `..\mining` and `..\output` automatically.

**1. ALL mining** (slow, overnight):
```
python run_subset_mining.py --data-dir .\data --k 7 --y 3 --start-year 2013 --cohort all --keep-abstractions --resume > ..\mining_all_2.log 2>&1
```
**After a crash or reboot: run the same command again** (new log name). `--resume`
reuses the prepared data in `pipline3\workspace\run_data\ALL` and every finished
Mediator batch, so do not delete that folder. KarmaLego restarts from its beginning.
Without `--resume` everything starts over.

Both engines work in batches of 1,000 patients on disk (`lowmem_mining.py`); the
original kept the whole cohort in RAM (~45 GB, the room PC has 32). The 20% support
threshold is applied to the count over ALL patients, never inside a batch, so the
results are the same. Options: `--workers 4` (processes), `--batch 1000`.
Disconnect from the VDI while it runs; logging off ends the run.

**Use `.\data` exactly, NOT `..\..\data`.** The mining script reads `--data-dir`
relative to the MINING CODE folder (`pipline3\`), not to `scripts\`, so `.\data` =
`pipline3\data`. (2026-11-21: `..\..\data` failed with "no raw_events.csv in
...\pipline3\..\..\data".) The prediction script is the opposite: its
`..\..\..\data_full` IS relative to `scripts\`.

**2. Write the patient lists:**
```
python run_single_window_strict.py --write-splits --data-dir ..\..\..\data_full --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature
```
Creates `..\mining\splits_2013-2020_y3\`: 6 patient lists + `mining_commands.txt`.

**3. YES/NO mining, 6 times:** run the 6 `python` lines in
`..\mining\splits_2013-2020_y3\mining_commands.txt`, one after another.

**4. Model, control, comparison:**
```
python run_single_window_strict.py --data-dir ..\..\..\data_full --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature
python run_single_window_strict.py --data-dir ..\..\..\data_full --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature --no-patterns
python ..\..\try-tirp-prediction\compare_runs.py --runs ..\output\strict_k7y3_static ..\output\strict_k7y3
```

## Safety checks built in

- Mining refuses YES/NO without a patient list.
- Each fold's mining writes `subset_manifest.json` (fingerprint of its patient list).
- The model run stops with **LEAK GUARD** if a fingerprint does not match the
  fold's training patients, or a mined patient is outside its list.
- If any of the 12 YES/NO results is missing, it stops and lists them.

## Another k / y later

Copy this folder to a new name (e.g. `exp_single_window_strict_k5y1`), delete its
`mining\` and `output\`, and pass the new `--k --y --start-year` to both scripts.

## Files

| File | Goes to the room? |
| --- | --- |
| `scripts\run_subset_mining.py` | yes |
| `scripts\lowmem_mining.py` | yes - needed by `run_subset_mining.py` |
| `scripts\run_single_window_strict.py` | yes |
| `scripts\config_single.yaml` | yes |
| `scripts\fake_subset_mining.py` | **no** — host test only |
| `scripts\run_all_steps.py` | yes - the one-command driver for steps 1-5 |
| `scripts\config_k7y3.yaml` | yes - built in the room from `config_single.yaml` + the `run_all:` section |
| `scripts\make_outcome_script.py` | yes - run once, writes the next file |
| `scripts\run_single_window_outcome.py` | yes - made in the room by `make_outcome_script.py`, not pasted |
| `scripts\config_death.yaml` | yes - mortality run, pasted whole |
| `scripts\fake_miner_cli.py` | **no** — host test of `run_all_steps.py` only |
| `README.md` | optional |

Tested on the host (2026-11-21) on the synthetic fixture: both planted patterns
in all 5 folds, test AUC 0.6956, CI vs static +0.0417 to +0.0936; LEAK GUARD
fired on an extra patient and on a wrong list. Mining tested on the 20-patient
`csv_pipeline/data` sample.
