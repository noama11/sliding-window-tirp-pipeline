# GUIDE - where we are, and what to run

## >>> NOW: checks A + B are done and verified (2026-12-26) - see "CHECKS A + B" below <<<

## The 5 steps of the main experiment: ALL DONE (2026-12-19)

| Step | What | Status |
|---|---|---|
| 1 | Mine patterns on ALL patients | **DONE** - 2026-12-12 19:27, 2,773 patterns x 83,982 patients |
| 2 | Write the patient lists | **DONE** - 2026-12-14: dev 37,972 (2,853 stroke), test 16,274 (1,223), 5 folds of ~30,377 |
| 3 | Mine YES / NO patterns, 6 runs | **DONE** - 2026-12-19 12:46. Folds 1-5 in `mining_yesno_2.log`; y3dev died at 22:54 (computer change), redone with `--resume` in `mining_yesno_3.log` |
| 4 | Train the model, with and without patterns | **DONE** 2026-12-19: test AUC 0.7639 with patterns, 0.7621 without |
| 5 | Compare: do the patterns help? | **DONE** - +0.0018, 95% CI [-0.0030, +0.0065], p=0.48: CI includes 0, no proven gain |

**The experiment:** K = 7, Y = 3. Observe 2013-2019, predict a stroke in 2020-2022.

**What actually ran** (every command, log, file, failure and fix): `../STATUS.md` §5k.

**Before every step**, open CMD in the room and go to the folder:
```cmd
pushd "\\10.100.117.220\Projects$\R10-Headquarters\R10-AF\Noam\prediction_model\pipline3\exp_single_window_strict_k7y3\scripts"
```

**Rules**
- One step at a time. Start the next one only when the previous one is done.
- A frozen, empty window is normal. Look at the log from a second CMD window.
- Disconnect from the VDI; do NOT log off.
- `Error`, `ERROR` or `Traceback` in a log: stop and send it to Claude.

---

## NEXT: stroke label + existing patterns - one command (`run_patterns_existing.py`, NOT yet in the room)

```cmd
python run_patterns_existing.py --config config_k7y3.yaml
```
No mining. Roughly 10-30 min. If it dies, the same command continues. It reuses `runs\checks_ab\`: do not delete it,
and do not edit `run_checks_ab.py` in the room.
Results: `..\runs\patterns_existing\RESULTS_LABEL.txt` and `RESULTS_PATTERNS.txt`. Rule and reasons: `../STATUS.md`.

## CHECKS A + B - one command (`run_checks_ab.py`, in the room and verified 2026-12-26)

**WE ARE HERE:** done in 17 min, results in `../paper/RESULTS.md` 4. SANITY showed `0.476061` instead of `0.000000`: explained (31 December 2019 boundary, fewer than 10 patients), the results stand. Next: the section above.

**What:** A = does the model improve with simple features (labs, BP, drug supply, stroke history), and do
patterns still add anything on top? B = what differs in the 0-3, 3-6 and 6-12 months before a first stroke?
Development patients only; the test set stays closed. No mining.

**Command** (from `scripts\`, in a window you keep open):
```cmd
python run_checks_ab.py --config config_k7y3.yaml
```
- It first runs a short trial and prints the run time estimate, then continues. It stops by itself if
  the estimate is over 8 hours (`--max-hours`). `--trial-only` stops after the estimate.
- **If it died:** the same command continues where it was.
- Results: `..\runs\checks_ab\RESULTS_A.txt` and `RESULTS_B.txt`, each saved as soon as its check ends.
- Progress (second window): `powershell -Command "Get-Content ..\runs\checks_ab\progress.log -Tail 15"`
- First thing to read in `RESULTS_A.txt`: SANITY must say `YES`, `0.000000`, `YES`. If not, stop.

---

## ONE COMMAND - all 5 steps (`run_all_steps.py`, in the room since 2026-12-26)

**Status of this driver:** run B and the A/B/C compare are done (`../STATUS.md` §1 item 2). `run_all_steps.py` is in the room, and `config_k7y3.yaml` too, both verified, dry run passed (2026-12-26). `k7y3_rerun` is done and gave exactly the manual result (0.7639 / 0.7621 / +0.0018). After checks A + B: mortality, starting with the death-count check (`../STATUS.md`, TODO MORTALITY).

**Command** (from `scripts\`, in a window you keep open):
```cmd
python run_all_steps.py --config config_k7y3.yaml
```
- Runs steps 1 -> 5 in order. Each step starts only if the one before passed its check.
- **If it died** (window closed, reboot): run the **same command** again. Finished steps
  print `SKIP`; the cut mining job continues with `--resume`. A `FAIL` followed by `RETRY` is normal
  if it was cut before its data was ready.
- **New experiment:** copy the config, change `single_window:` (k, y, start_year) and
  `run_all:` (a NEW `name`, and a new `mining_dir` if the patient lists change). Same command.
- `--dry-run` checks the files and prints the plan; `--status` lists the finished steps;
  `--stop-after 2` pauses after the patient lists (rerun without it to go on).

**Mortality instead of stroke** (built 2026-12-25, not yet in the room):
1. Paste `make_outcome_script.py`, run `python make_outcome_script.py`: it must print
   `sha256 7C7600E3EA8A` (writes `run_single_window_outcome.py`).
2. Paste `config_death.yaml` whole.
3. `python run_all_steps.py --config config_death.yaml --stop-after 2`, check the
   `Date_Ptira per year` line in `..\runs\death_k7y3\progress.log`, then the same command
   without `--stop-after`. ALL is mined again (mortality concepts), ~17 h in all.

**See progress** (second window):
```cmd
type ..\runs\k7y3_rerun\progress.log
findstr /c:"STOP" /c:"FAIL" /c:"VERDICT" ..\runs\k7y3_rerun\progress.log
```
One log per step in `..\runs\<name>\logs\`. Results: `..\output\<name>\` and `..\output\<name>_static\`.

**It stops with `STOP ...` when:** a step failed (the log is named), the config changed
under the same name, the mining folder holds legs of a different split, an output folder
already exists, or another run holds the lock (`pipline3\workspace\run_all.lock`).

---

## STEP 1 - Mediator + KarmaLego on ALL patients

**What:** find the patterns that appear in at least 20% of all 84,571 patients, 2013-2019. No stroke labels are used.

**Command:**
```cmd
python run_subset_mining.py --data-dir .\data --k 7 --y 3 --start-year 2013 --cohort all --keep-abstractions --resume > ..\mining_all_2.log 2>&1
```

**See the log:**
```cmd
type ..\mining_all_2.log
```

**In the log, in this order:**
1. `RESUME: reusing the prepared data`
2. `cutting the cohort into 85 batches`
3. `Mediator: 1/85 batches ... min left`, up to `85/85`
4. `Level 2: ... patterns`, `Level 3: ...` (KarmaLego)
5. `ALL DONE`

**Output:** `..\mining\2013-2020_ALL_patterns\AF_KL_Stroke\genreic\results.csv`
(one row per patient, one column per pattern)

**If the computer restarted:** run the same command with `mining_all_3.log`. It continues. Never delete `pipline3\workspace\run_data\ALL`.

**Done when:** the log says `ALL DONE`. Send Claude the log.

---

## STEP 2 - Write the patient lists

**What:** split the patients into 70% development and 30% test, and the development part into 5 folds.

**Command:**
```cmd
python run_single_window_strict.py --write-splits --data-dir ..\..\..\data_full --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature > ..\splits.log 2>&1
```

**See the log:**
```cmd
type ..\splits.log
```

**In the log:** 6 lines, one per list (5 folds + dev), each with its number of patients and strokes. Then `The 30% test set ... is in NO list and is never mined.`

**Output:** `..\mining\splits_2013-2020_y3\` with 6 patient lists and `mining_commands.txt`.

**Done when:** that folder has 7 files. Send Claude the log.

---

## STEP 3 - Mediator + KarmaLego on YES / NO patients, 6 runs

**What:** for each of the 6 lists, mine patients with a stroke in 2020-2022 (YES) and patients who never had one (NO) separately.

**Commands:**
```cmd
python -c "import re;u=r'\\10.100.117.220\Projects$\R10-Headquarters';d=u+r'\R10-AF\Noam\prediction_model\pipline3\exp_single_window_strict_k7y3';s=open(d+r'\mining\splits_2013-2020_y3\mining_commands.txt').read();open(d+r'\scripts\run_yesno.bat','w').write(re.sub(r'[A-Z]:\\R10-Headquarters',lambda m:u,s));print('OK')"
findstr /c:"--tag" run_yesno.bat | find /c "\\10.100.117.220\Projects$"
call run_yesno.bat > ..\mining_yesno_2.log 2>&1
```

**Why not `copy`:** the lists hold `V:` paths. Drive letters change (`pushd` gives a new one; `Z:` vanished after a reboot), so the .bat uses the network path `\\10.100.117.220\...`. Expect `OK` then `6`. Keep the job's CMD window open (the 1st try died when it closed).

**See the log:**
```cmd
type ..\mining_yesno_2.log
```

**In the log:** for each run, `YES restricted to the listed patients`, then the Mediator and KarmaLego lines for YES and for NO, then `ALL DONE`.

**Output:** 12 new folders in `..\mining\`, 6 for YES and 6 for NO.

**If the computer restarted:** do not run it all again. Send Claude the log first.

**Done when:** `ALL DONE` appears 6 times. To count them:
```cmd
find /c "ALL DONE" ..\mining_yesno_2.log
```

---

## STEP 4 - Train the model

**What:** predict stroke twice, on the same patients: with patterns (4a) and without (4b).

**4a, with patterns:**
```cmd
python run_single_window_strict.py --data-dir ..\..\..\data_full --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature > ..\model_patterns.log 2>&1
```

**4b, without patterns (after 4a finishes):**
```cmd
python run_single_window_strict.py --data-dir ..\..\..\data_full --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature --no-patterns > ..\model_static.log 2>&1
```

**See the logs:**
```cmd
type ..\model_patterns.log
type ..\model_static.log
```

**In the log:** `fold 1` to `fold 5`, then the test result, then `Full results in ...`

**Output:** `RESULTS.txt` in each folder:
- `..\output\strict_k7y3\` (with patterns)
- `..\output\strict_k7y3_static\` (without)

**Done when:** both `RESULTS.txt` files exist. Send Claude both.

---

## STEP 5 - Compare: do the patterns help?

**Before:** `compare_runs.py` must be in `pipline3\try-tirp-prediction\`. Pasted 2026-12-19, hash verified. To check:
```cmd
dir ..\..\try-tirp-prediction\compare_runs.py
```

**Command:**
```cmd
python ..\..\try-tirp-prediction\compare_runs.py --runs ..\output\strict_k7y3_static ..\output\strict_k7y3 > ..\compare.log 2>&1
```

**See the log:**
```cmd
type ..\compare.log
```

**In the log:** the AUC of each model, the difference with its 95% CI, and a `VERDICT` line.
- The CI does not include 0 and the difference is positive: the patterns help.
- The CI includes 0: no proven improvement.

**Done when:** you see `VERDICT`. Send Claude the log.
