# STATUS — stroke prediction from TIRP patterns, Work folder -try-tirp-prediction/

**Read this first.** Living state file for the whole effort. Update it at the end
of any session that changes state — see [Update protocol](#update-protocol).

Last updated: **2026-12-26** (checks A + B DONE: simple features help, patterns do not; next step to be chosen)
Phase: **TWO DESIGNS.** (1) The cutoff design: static-only **0.7483**,
+patterns **0.7547**, CHA2DS2-VASc **0.7010** — the static model carries 88% of
the lift, the 50 TIRPs add **+0.0064, 95% CI [+0.0033, +0.0096]** (§5h run C, §5i run A; CI 2026-12-19).
(2) The **single-window STRICT** design (§5j, run §5k) — **DONE 2026-12-19:**
static 0.7621, +patterns 0.7639, delta **+0.0018, 95% CI [−0.0030, +0.0065] — null**: one k=7/y=3 window per patient
(observe 2013–2019, predict 2020–2022), 70/30 patient split, 5-fold CV, and
**YES/NO mining redone per fold** on training patients only. This replaces
`try-tirp-prediction/try-single-window/`, whose YES/NO mining saw test labels
(leak found 2026-11-21; that folder is kept but must not be used for results).
Everything lives in ONE folder: `exp_single_window_strict_k7y3/`
(room: `pipline3\exp_single_window_strict_k7y3\`), README there has the steps.

### NOW (2026-12-26): checks A + B, one script

| | |
|---|---|
| **Question A** | Do simple features (labs, BP, drug supply, stroke history) improve the static model, and do the patterns still add anything on top? |
| **Question B** | What is different 0-3, 3-6 and 6-12 months before a first stroke, compared with matched patients? |
| **Script** | `exp_single_window_strict_k7y3/scripts/run_checks_ab.py` (new); `make_fixture_ab.py` (new, host only, synthetic test data) |
| **Status** | **DONE 2026-12-26 16:42-16:59 (17 min).** A: simple features **+0.0280 [+0.0221, +0.0334]** (0.7633 -> 0.7913), patterns on top **-0.0004 [-0.0016, +0.0009]**. B: 5 of 42 TIMING signals, strongest: 30+ days without blood thinner supply, OR 2.00 at 0-3 months. All numbers: `paper/RESULTS.md` 4. SANITY difference 0.476061 explained: the 31 December 2019 boundary, fewer than 10 patients, no effect on the conclusions |
| **How to run / resume / read** | `exp_single_window_strict_k7y3/GUIDE.md`, section "CHECKS A + B" |
| **Rules** | Development patients only, test set stays closed. No new mining |

**Plan after the results** (the paper's claim is decided then, not before):
- Simple features help, patterns do not -> improve the simple model, stop mining.
- Patterns still help on top -> plan one clean confirmation.
- B shows a TIMING signal -> build features about recent change and order of events.
- Nothing helps -> the static model is the paper.

Left out for now: new K/Y windows, tuning, "A then B" patterns, more mining. Mortality waits.

### ORDER of the next room runs (agreed 2026-12-25)

1. ~~**Run B**~~ — **DONE 2026-12-25: test AUC 0.7539** (§1 item 2). Compared: patterns help either way, normalisation adds nothing proven.
2. ~~**Stroke check `k7y3_rerun`**~~ — **DONE 2026-12-26: 0.7639 / 0.7621 / +0.0018 [−0.0030, +0.0065], exactly the manual result.** `run_all_steps.py` works in the room.
3. **<- NEXT: checks A + B, `run_checks_ab.py`** (TODO below, agreed 2026-12-26).
4. **Mortality `death_k7y3`** (after A + B) — `config_death.yaml`, ~17 h (TODO below).

### TODO — checks A + B, `run_checks_ab.py` (built + host-tested 2026-12-26)

Agreed 2026-12-26: these two checks come before anything else (mortality waits); the paper's claim is
decided after the results. Command and reading guide: `exp_single_window_strict_k7y3/GUIDE.md`.

- [x] Built `scripts/run_checks_ab.py` (880 lines, CRLF sha256 `19E52494510C`), reusing the strict script by import
- [x] Host test, Python 3.9 / xgboost 1.5.1, 6,000 synthetic patients, 4.7M raw rows: planted effects found (simple features, patterns, 3 TIMING signals) and none on the null bed; static model equals the earlier strict run (largest difference 0.000000) and the same patterns are chosen per fold; `kill -9` and rerun resumes; scrambling all test patients and all events from 2020 on leaves both results identical; wrong patient list, foreign patient in a leg and missing leg all stop it. Also runs on pandas 2.2.3 / xgboost 2.0.3. Not covered: Windows, the share, full-size RAM and run time
- [x] Fixed during testing: a signal that no control has (infinite OR) was dropped; B took all early deaths but 70% of survivors (now 70% of both)
- [x] Paste into the room in 8 parts *(done 2026-12-26; room hash `30F7EF268F4A` differs from the host by blank lines or trailing spaces only: the content check gives 797 non-blank lines and all 16 block codes equal to the host. First `Get-FileHash` failed for lack of a UNC path)*
- [x] **DONE 2026-12-26 16:42-16:59, 17 min** (version `2b24797c`, output `runs\checks_ab\`; trial estimate 27 min; no concept missing). Rough guess was 3-4 h, the trial replaces it with a measured estimate
- [x] SANITY difference 0.476061 explained *(room, 2026-12-26)*: the strict script counts prior strokes to `2019-12-31 00:00`, `run_checks_ab.py` to the end of that day. Patients whose prior stroke changed: 1-9, largest difference 0.476; all others at most 0.038, median 0.0012; AUC 0.7615 -> 0.7617
- [x] Next step decided 2026-12-26 (below)

### TODO - stroke label + the patterns we already have, `run_patterns_existing.py` (built + host-tested 2026-12-26)

User's decision: only KarmaLego/Mediator patterns, no hand-picked sequences, start with what is already mined,
discuss any mining change first.

- **Part 1:** are the 2020-22 strokes new or an old stroke coded again, and does the gain of the simple features survive a stricter label?
- **Part 2:** recent patterns (`results\2018-2020_ALL_patterns`, observes 2018-2019) and their change since 2016-2017 (`2016-2018_ALL`), instead of 7-year counts.
- **Rule fixed before the run:** patterns help only if model 7 (static + simple + recent + change) beats model 5 (static + simple) in patients without an earlier stroke: 95% CI above 0, better in at least 4 of 5 folds. The rest is descriptive.
- Limit: these are still overlap patterns (`maxGap = 0`); "A before B" needs new mining and a change to the engine.

- [x] Host test: planted recent patterns found, null bed gives no gain; pattern choice unchanged when validation patients are scrambled; label counts checked by hand-made cases; window reaching 2020 refused; missing matrix stops part 2 only; `kill -9` and rerun gives the same result
- [ ] Paste into the room (3 parts), CRLF sha256 `397C007711B8`
- [ ] Run (roughly 10-30 min), read both results, then discuss whether to change the mining

Limits: B shows associations, not causes. Supply gaps come from purchases (warfarin: 90 days per purchase, assumed).

### TODO — single-window STRICT experiment (room)

All commands run from `pipline3\exp_single_window_strict_k7y3\scripts\`.
Step-by-step guide with current position: `exp_single_window_strict_k7y3/GUIDE.md`.
Details: `exp_single_window_strict_k7y3/README.md`.

- [x] Create the folder `pipline3\exp_single_window_strict_k7y3\scripts\` *(done 2026-11-21)*
- [x] Paste the 3 files (`run_subset_mining.py`, `run_single_window_strict.py`, `config_single.yaml`) *(done)*
- [x] Check the checksums — CRLF: `95b4493c49b7` / `f08fcf627d5a` / `733ba7b8998b` *(done)*
- [x] 1st ALL mining attempt (2026-12-05): **MemoryError** in `prepare_window_data` (dedup set of 14 GB rows, 84,571 patients)
- [x] Re-paste fixed `run_subset_mining.py` (md5 dedup, host-verified byte-identical output) — CRLF `A5200C02E000`, 260 lines. *(done 2026-12-05; room hash `7A5439566D9D` = blank line 174 moved to the end, code identical)*
- [x] 2nd ALL mining attempt (2026-12-05 15:26): data prep OK (120,857,625 rows, 0 dups, 5287s), then **died in the Mediator**. Found 2026-12-12: no python process, PC rebooted 2026-12-11, no `abstractions.csv`, no error in the log. Needs ~45 GB (estimate), room PC has 32 GB. **Keep `workspace\run_data\ALL`** — `--resume` reuses it.
- [x] *(done 2026-12-12; room hashes `958C5A65AFDD` / `6C8FF277F491` = blank lines only, code identical)* Paste 2 files into `scripts\`: `run_subset_mining.py` (269 lines, CRLF `490E5A0F4286`) and NEW `lowmem_mining.py` (411 lines, CRLF `64DA8D9039CD`)
- [x] **1. ALL mining** — *DONE 2026-12-12, 14:57 to 19:27 (4.5 h, batched, 4 workers): Mediator 174,345,496 abstraction rows in 8131s; KarmaLego 4558s; n_all=84,285, n_filt=83,984; patterns L2 1,499 / L3 1,035 / L4 216 / L5 not visible in the log (23 by subtraction) / L6 0; `results.csv` = 2,773 patterns x 83,982 patients* — use `.\data`, NOT `..\..\data`; after a reboot repeat the same command with a new log name:
      `python run_subset_mining.py --data-dir .\data --k 7 --y 3 --start-year 2013 --cohort all --keep-abstractions --resume > ..\mining_all_2.log 2>&1`
- [x] Send Claude the last lines of the ALL mining output *(done 2026-12-12)*
- [x] **2. Write the patient lists** — *DONE 2026-12-14: cohort 54,246 (4,076 stroke 2020–22, 7.51%) after removing 29,736 dead before 2020; dev 37,972 (2,853) / test 16,274 (1,223); folds y3fold1–5 ~30,377 (2,266–2,297 stroke), y3dev 37,972. Lists hold `V:\` paths — build `run_yesno.bat` with the Z: rewrite in GUIDE step 3*
      `python run_single_window_strict.py --write-splits --data-dir ..\..\..\data_full --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature`
- [x] Send Claude the output (patients per list, stroke counts) *(done 2026-12-14)*
- [x] **3. YES/NO mining, 6 runs** — *DONE 2026-12-19 12:46: folds 1-5 in `mining_yesno_2.log` (fold1 YES 2,267 / NO 6,801); y3dev NO died 2026-12-18 22:54 with no error, resumed on a stronger room computer with `--resume` -> `mining_yesno_3.log` (YES 2,854). 1st try `mining_yesno.log` died 2026-12-14.*
      `..\mining\splits_2013-2020_y3\mining_commands.txt`, one after another
- [x] **4a. Model with patterns** — *DONE 2026-12-19 (log `..\model_patterns.log`, `..\output\strict_k7y3\RESULTS.txt`); TEST AUC 0.7639, CV val AUC 0.7609 +/- 0.0066*
      `python run_single_window_strict.py --data-dir ..\..\..\data_full --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature`
- [x] **4b. Model without patterns** — *DONE 2026-12-19: TEST AUC 0.7621, CV val AUC 0.7615 +/- 0.0051. vs 4a: test +0.0018, CV val -0.0006 -> no visible gain from patterns; needs the CI (4c)* — (same command + `--no-patterns`)
- [x] **4c. Compare** — *DONE 2026-12-19 (`..\compare.log`): +0.0018, 95% CI [−0.0030, +0.0065], p=0.48, CI INCLUDES 0. CHA2DS2-VASc 0.7052.*
      `python ..\..\try-tirp-prediction\compare_runs.py --runs ..\output\strict_k7y3_static ..\output\strict_k7y3`
- [x] Send Claude `..\output\strict_k7y3\RESULTS.txt` and the compare output *(done 2026-12-19)*

**Room state, 2026-12-19:** all 5 STRICT steps done (see §5k).

### TODO — one-command driver `run_all_steps.py` (built + host-tested 2026-12-21)

All 5 steps in one resumable command; only the config changes between experiments.
How to use it: `exp_single_window_strict_k7y3/GUIDE.md`, section "ONE COMMAND".

- [x] Built `scripts/run_all_steps.py` (305 lines, CRLF sha256 `E868F8DF39E8`) and `scripts/config_k7y3.yaml` (config_single.yaml + `run_all:`) *(2026-12-21)*
- [x] Host test on the fixture with `fake_miner_cli.py`: full run; hard-killed run resumes (only the cut tag gets `--resume`); failed miner; foreign manifest; changed config; existing output folder; live and stale lock *(2026-12-21)*
- [x] 2026-12-25: added `strict_script:` and `miner_flags:` keys, `--stop-after N`, and step 2 copies the outcome-per-year / LABEL / PRIOR / COHORT count lines into `progress.log`. Now 326 lines, CRLF `E114FD90891A` (replaces `E868F8DF39E8`, never pasted)
- [x] 2026-12-25: **resume bug fixed.** A fold killed before its data was ready could never resume: the shared workspace still held the previous fold, the miner refused it (`not this cohort ... Run again WITHOUT --resume`), and every rerun passed `--resume` again. Now that one message triggers a single retry without `--resume` (`RETRY` line in `progress.log`). Now 335 lines, CRLF `460B005F04DB` (replaces `E114FD90891A`, never pasted)
- [x] 2026-12-25: re-tested in a Linux cloud container (Python 3.9, xgboost 2.0.3 - the room has 1.5.1 - synthetic data): all fake-miner scenarios, plus the **real** miner end to end (600 patients, stroke and mortality). Killed at the start of ALL / of a fold / in the Mediator, then resumed: all 13 `results.csv` identical to an uninterrupted run. Not covered: Windows, the share, full-size RAM and run time
- [x] Paste `run_all_steps.py` into the room in 3 parts *(done 2026-12-26; content check ignoring blank lines and trailing spaces: `295 d408033121f3` = host. Its `Get-FileHash` may differ from `460B005F04DB` by blank lines)*
- [x] Make `config_k7y3.yaml` in the room *(done 2026-12-26: copy of `config_single.yaml` + `run_all:`; parsed content = host, `k7y3_rerun 7 7a6b703166a2`)*
- [x] `python run_all_steps.py --config config_k7y3.yaml --dry-run` *(2026-12-26 13:02: checks passed)*
- [x] **DONE 2026-12-26 13:06–14:57 (1 h 52 min): 0.7639 / 0.7621 / +0.0018, 95% CI [−0.0030, +0.0065], identical to §5k at the printed precision.** Splits 11 min (54,246 patients, 4,076 positive; same lists: all 6 tags SKIP), 4a 89 min, 4b 11 min, compare 1 min. `runs\k7y3_rerun\`, `output\k7y3_rerun\`, `output\k7y3_rerun_static\` (all 12 YES/NO manifests present, `1_all` skipped as expected). Acceptance run (name `k7y3_rerun`): steps 1 and 3 must SKIP (found on disk), 2/4a/4b/5 rerun (~3 h); expect 0.7639 / 0.7621 / +0.0018

### TODO — MORTALITY, same STRICT design (built + host-tested 2026-12-25)

Same k=7/y=3/2013 window, folds, flags; outcome = `Date_Ptira` in 2020–22.
Two things are not config-only, both handled:
1. **The prior-stroke feature** is read from `target_event` in
   `run_single_window_strict.py:815`. With death as target it becomes "died before",
   0 for everyone (host test: 0 vs 218). `make_outcome_script.py` writes the copy
   `run_single_window_outcome.py` (one block changed: reads `prior_event`, default
   `target_event`). Host: the stroke config through the copy gives byte-identical
   `test_predictions.csv`.
2. **The miner labels YES/NO itself** from `raw_events.csv` with config.json's
   `EVENT_CONCEPT` (stroke). `miner_flags: [--label, mortality]` makes it
   `Date_Ptira`, but that label also mines the **27 mortality concepts** (not the 68
   stroke ones) into `MORTALITY_` folders, so **ALL is mined again** (~4.5 h?) in
   `mining_death\`. The stroke ALL cannot be reused.

- [ ] Room check first, no run: deaths per year in the static export and `Date_Ptira` present in `pipline3\data\raw_events.csv` (findstr)
- [ ] Paste `make_outcome_script.py` (57 lines, 1 paste, CRLF `58B099B8B293`), run it: prints `sha256 7C7600E3EA8A`
- [ ] Paste `config_death.yaml` whole (115 lines, 1 paste, CRLF `20DC7CFD4D60`)
- [ ] `python run_all_steps.py --config config_death.yaml --dry-run`
- [ ] Full run, name `death_k7y3` (~4.5 + 0.5 + 9 + 3 h ≈ 17 h); `--stop-after 2` first if the death counts look doubtful

Still open, cutoff design: CI done 2026-12-19 (+0.0064 [+0.0033, +0.0096]); run B done 2026-12-25, 0.7539; A/B/C compared (§1): B − A +0.0056 [+0.0027, +0.0086], C − B +0.0009 [−0.0004, +0.0022]. Cutoff design runs complete.

---

## 1. Where things stand

| Stage                        | State                                           |
| ---------------------------- | ----------------------------------------------- |
| TIRP mining (YES / NO / ALL) | **done**, verified in the room                  |
| Static data rebuild          | **done** — 88,547 patients                      |
| Provenance check             | **done** — 100%                                 |
| Stage 1 discovery + FDR      | **done** — 449 frozen patterns                  |
| Stage 2 reconciliation       | **done** — 335 common, top 50 kept              |
| Stage 3 training + SHAP      | **done** — runs A (static) and C (+patterns), clean cohort |
| Cohort definition            | **fixed** — §5g (cohort from the ALL matrix)    |
| `--no-patterns` control      | **done** — run A, 0.7483 (§5i)                  |
| Single-window STRICT design  | **DONE 2026-12-19** — +0.0018 AUC from patterns, 95% CI [−0.0030, +0.0065], p=0.48: **null result** (§5k) |

**Cutoff design: CI done 2026-12-19 (+0.0064 is real). Run B done 2026-12-25 (0.7539). A/B/C compared. No cutoff run left.**

### ~~1. Put a confidence interval on +0.0064~~ — **DONE 2026-12-19**

**Result (`pipline3\try-tirp-prediction\compare_AC.log`):** run C beats run A by
**+0.0064, 95% CI [+0.0033, +0.0096], p = 0.0005** (the smallest p 2,000 iterations
can show) — **CI excludes 0, reportable as an improvement.** 65,163 rows / 13,841
patients; patient-level CI 1.01× the row-level one. CHA2DS2-VASc 0.7010.
Contrast with the STRICT design (§5k): +0.0018, CI [−0.0030, +0.0065], which still
contains +0.0064 — the two results do not contradict each other; the strict test set
(16,274 rows) is smaller and its CI is wider.

*Original plan, kept for the record:*

`compare_runs.py` was built and rehearsed on the host but at that time **not yet pasted into the
room**. It reads `test_predictions.csv` from the finished run directories; no model
retrains.

Paste it (checksum `222 9486 772972b7182b`), then:

```cmd
python compare_runs.py --runs output\run_A_static output\run_C_normalised
```

It resamples **patients**, not rows — the test set has 65,163 rows but only 13,841
patients, so a row-level bootstrap would claim ~4.7× more information than exists
and halve the interval. Full reasoning in §5i.

**Until this runs, +0.0064 is not an improvement, it is a difference.** Both
outcomes are written up in advance in §5i so neither can be rationalised after the
fact.

### 2. Run B — static + raw pattern counts — **DONE 2026-12-25, compared with A and C**

**Result (`pipline3\try-tirp-prediction\run_B.log`, `output\run_B_rawcounts\`):**
test AUC **0.7539**, CV val 0.7529 ± 0.0041 (folds 0.7550 / 0.7556 / 0.7567 / 0.7472 /
0.7501), Brier 0.1905, CHA2DS2-VASc 0.7010. Same rows as A and C: train 261,454 / 55,377
patients, test 65,163 / 13,841 patients, 2,661 positive. 17 static + 50 pattern features.
**Compare (`compare_ABC.log`, `compare_ABC_baseB.log`, the two commands below):**
B − A = **+0.0056, 95% CI [+0.0027, +0.0086]**; C − A = +0.0064 [+0.0033, +0.0096];
C − B = **+0.0009 [−0.0004, +0.0022], CI includes 0**. So raw counts already give a real
gain, the gain survives dividing by the event count (not explained by event volume
alone), and P3 normalisation itself has no proven effect. Pattern SHAP 0.296 of
1.392 (21%; run C 23%). In the room's `config_B.yaml` the setting is on line 64, not 70.

**Seen in the log:** the room has **xgboost 1.5.1**, which warns that
`early_stopping_rounds` "might not be used". It is passed to the constructor, which 1.5.1
does not support, so early stopping is most likely inactive in the room (all 100 trees
used). Same code for every run in the room, so A/B/C stay comparable. Not changed.

**2026-12-19 plan, no shared-file edit:** in `pipline3\try-tirp-prediction\`, make
`config_B.yaml` = `config.yaml` with `rate_normalize: false` (python one-liner with the
UNC path; expect `OK`, then `findstr` shows line 70 `false`), then
`python predict_with_patterns.py --config config_B.yaml --data-dir ..\..\data_full --cohort-from-matrix --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature --out-dir output\run_B_rawcounts > run_B.log 2>&1`.
Ran 2026-12-25, exactly this command.

*Original plan:* set `rate_normalize: false` in `config.yaml` first:

```cmd
python predict_with_patterns.py --data-dir ..\..\data_full ^
    --cohort-from-matrix --alive-at-prediction-start --chronic-persistent ^
    --add-prior-stroke-feature --out-dir output\run_B_rawcounts
```

Then the three-way, and a re-base on B to isolate what P3 itself contributed:

```cmd
python compare_runs.py --runs output\run_A_static output\run_B_rawcounts output\run_C_normalised
python compare_runs.py --runs output\run_A_static output\run_B_rawcounts output\run_C_normalised --baseline 1
```

B matters for a specific reason: five of the six top TIRPs in run C are
`X Normal contains Y Normal`, which partly encodes *having both labs drawn in the
same window* — utilisation, not physiology. That is the confound P3 divides out
(§5h). If B ≈ C the normalisation did nothing; if B < C it removed something real.

### Scoreboard

| Run | Features | Test AUC | vs A |
| --- | --- | --- | --- |
| CHA2DS2-VASc | model-free | 0.7010 | −0.0473 |
| **A** static only | 17 | **0.7483** | — |
| **C** + P3-normalised TIRPs | 67 | **0.7547** | **+0.0064** [+0.0033, +0.0096], p=0.0005 |
| **B** + raw pattern counts | 67 | **0.7539** | **+0.0056** [+0.0027, +0.0086] |

---

## 2. The design

Strict temporal separation, cutoff **2015**:

```
   discovery period          │ CUTOFF │      prediction period
 2010 ………………… 2014           │  2015  │  2015 ………………… 2022
 YES/NO pattern files        │        │  ALL-patients matrices
 Z-test + BH-FDR ────────────┼────────┼─▶  FROZEN 50 patterns
                             │        │  + static features
                             │        │  patient-grouped 80/20 split
```

- **Discovery** ⇔ outcome year `KE` **<** cutoff.
- **Prediction** ⇔ observation start `KS` **≥** cutoff.
- Windows in between **straddle** and are used by neither; reported, not dropped.
- All of a patient's rows stay on one side of every split (patients recur across
  windows).

`vdi_stroke_v2` does **not** do this — it pools every window and splits by
patient over the same era. v1 had the rule; v2 deleted it. This was the answer to
the original "look at vdi_stroke_v2 to see up to which year — if it isn't
indicated, stop and tell me".

---

## 3. Facts that cost real time to establish

Do not re-derive these.

**`KE` is EXCLUSIVE.** Folder `2018-2020` observes **2018–2019**; its outcome
year is **2020**. `vdi_stroke_v2` reads `{obs_start, obs_end}` as inclusive, so
the mapping is `obs_start = KS`, `obs_end = KE-1`, and the file is
`all_results_window_2018_2019.csv`. Passing the folder name through unchanged
would swallow the outcome year (leakage) _and_ label on the wrong year. Encoded
once in `try-tirp-prediction/common.py`; never re-derive it elsewhere.

**`--cohort all` re-mines.** It does not reuse the YES/NO vocabulary, so pattern
matching is a genuine set intersection. MVS is a _fraction of the cohort_, so the
same 0.2 is a much higher absolute bar over 88k patients than over a 2,590-patient
YES cohort. Hence the reconciliation step and its hard gate.

**`archive/vdi_stroke_v2/pipeline.py` still contains all 7 static bugs** fixed in
`stroke_static_baseline` (Age=0, Sex=0, NOAC NaN→0, NOAC concept mixing,
file-order `.iloc[-1]`, comorbidity `Value` ignored, PermutationExplainer on one
fold). Stage 3 is built on `stroke_static_baseline/predict_standalone.py`, which
already has all of them. **Do not build on `archive/vdi_stroke_v2/pipeline.py`.**

**`Path.resolve()` raises WinError 5 on the Z: share.** Windows opens the file to
canonicalise it. Use `os.path.abspath` — pure string manipulation, still
normalises `..`. Exposed as `C.script_dir(__file__)`.

**Console output must be pure ASCII.** The room's console is not guaranteed to be
cp1252; on cp862 a printed em dash raises `UnicodeEncodeError` and kills the
script _part-way through the output being screenshotted_. 30 were removed.
`_drop/make_drop_pred.py` refuses to build if any shipped `.py`/`.yaml` regresses.

**`died before <date>` is CUMULATIVE, not a per-window rate.** The filter is
`dd < pred_start`, so it counts everyone who died at any point since the export
began (2011), not those who died during the observation window. It therefore rises
window by window by construction. Reading it as a two-year mortality rate makes an
ordinary 53% twelve-year figure look like an impossible 69% — which is exactly the
false alarm that cost this project a run (`HISTORY.md` §B → §5d).

**Excluding patients who die during the outcome year REMOVES CASES.** They have a
1.55× higher stroke rate than survivors (14.77% vs 9.53%) because stroke kills.
Any "require survival through the outcome year" filter is survivor bias pointed
backwards. Measured, not assumed — §5f. Competing risk gets *framed*, not deleted.

**Two data directories, and only one is right.** See §4.

---

## 3a. THE LIVE PROBLEM — the cohort is "had a new static record in the window"

Found 2026-08-15 while diagnosing an impossible Age result. Read this before
touching anything in stage 3.

`build_features` (`predict_with_patterns.py:319-324`) defines the cohort as
"patients with an event in the observation window", where `raw_df` is
**`raw_patient_data.csv`** — 489,902 rows over 88,547 patients, i.e. **5.5 rows
per patient**. That is the slim static export (`Birth_Year`, `sex`, 12
comorbidities, `Ischemic_Stroke`, `Date_Ptira`), _not_ the 14 GB event stream.

So the cohort is really **"one of this patient's ~5.5 static rows happens to be
dated inside this 2-year span"** — they registered, got a new diagnosis, had a
stroke, **or died**.

Two mechanisms follow, and together they explain every strange number in `HISTORY.md` §A.

**Mechanism 1 — dying is what puts you in the cohort.** `Date_Ptira` lives in
`raw_patient_data.csv`, so a patient who dies during the observation window is
_recruited by the act of dying_. They are old, and `label = 0` by construction.

**Mechanism 2 — the interval-closure rule zeroes their comorbidities.**
`extract_comorbidities:224-229` counts a comorbidity only if its interval is
still open on 31 Dec of `obs_end`, or is a point event. Anyone whose records
terminate mid-window — the dead, the disenrolled — has every chronic-disease
interval closed early, so **all 12 comorbidities read 0 and CCI reads 0**.
`--chronic-persistent` disables this rule.

Result: a large block of rows that is **old, comorbidity-free, and guaranteed
negative** — sitting at the very bottom of any risk score. That is the only
configuration that explains CHA2DS2-VASc _falling_ 0.7787 → 0.6346 when the dead
are removed; if they were merely old-and-sick the score would have risen. Working
the AUC decomposition backwards, the block is roughly **40% of all negatives**.

**The independent check:** published CHA2DS2-VASc c-statistics are **0.60–0.65**.
The alive-only run gives **0.6346**; the original gives **0.7787**. The corrected
cohort reproduces a validated clinical score's known real-world performance. The
original does not.

**The fix** (not yet applied): take the cohort from the **ALL matrix**, which is
derived from the real event stream, is 50,610–73,985 patients per window, and is
exactly the population the patterns were mined on. Join static features as
timeless patient attributes rather than requiring them to be dated in the window.
Then require alive at `pred_start`. ~5 lines in `build_features`, plus a decision
on the P3 denominator (see §6 item 9).

---

## 4. Data provenance — settled

|                                      |                                                                                        |
| ------------------------------------ | -------------------------------------------------------------------------------------- |
| Mining input                         | `pipline3\data\raw_events.csv` — 14,174,130,103 bytes, **88,547 patients**             |
|                                      | = `input_all_all_all.csv`, renamed **in place** (`ren`, no copy)                       |
| Static input (correct)               | `prediction_model\data_full\raw_patient_data.csv` — **489,902 rows / 88,547 patients** |
| Static input (**stale, do not use**) | `prediction_model\data\raw_patient_data.csv` — 16,015 rows / **5,000 patients**        |
| NOAC                                 | `df_Noac_QA.csv` — 6,561,487 rows / 47,527 patients                                    |

The original 5,000-patient file was a truncated build. It was rebuilt with:

```cmd
python make_baseline_inputs.py --skip-qa --no-resume --input-all ..\data\raw_events.csv --out-dir ..\..\data_full
```

Rebuilding from `raw_events.csv` rather than from the copy of
`input_all_all_all.csv` sitting in `prediction_model\data\` sidesteps the
unanswerable question of whether those two 14 GB files are byte-identical —
`raw_events.csv` is provably the file the mining actually read.

> ### ⚠ `df_Noac_QA.csv` CANNOT BE REBUILT
>
> It is built from `data-mediator/*.csv` (`Beta_Blokers.csv` — note the
> misspelling, `Rest_of_Data.csv`, `Trends.csv`). **Those files are not present
> anywhere in the `prediction_model` tree.** Until they are found, this file is
> irreplaceable. Do not delete or overwrite it. `--skip-qa` exists so a pass-1
> rebuild leaves it untouched.

---

## 5. Numbers from the real run (2026-08-14)

**Mining** — MVS 0.2, maxLevel 7. 12 YES + 12 NO windows (2010-2012 … 2021-2023),
8 ALL windows (2014-2016 … 2021-2023). All 6 prediction windows have an ALL
matrix.

**Stroke events by year** — the cliff that censored the last window:

```
2019  4,379   2020  2,811   2021  2,272   2022  1,908   2023  6
```

2023 is reporting lag, not a real drop. Including it would label real strokes as
0 — training on false negatives. So `config.yaml` now has
`window.END_DATE: '2023-01-01'`, which makes the last complete outcome year 2022
and marks `2021-2023` **CENSORED** (reported, not silently dropped).

**Precheck** — `VERDICT GO`, 1 comorbidity concept absent _(which one is still
unrecorded — see §7)_.

```
PROVEN  static 88,547 pat (len 42 mixed) | mined 30,000+ pat (len 42 mixed)
        mined (sampled) patients that have static features: 30,000 (100.0%)
CUTOFF  2015 | discovery 3 | prediction 6 | straddle 2 | censored 1
```

**Discovery** — pooled STROKE 8,046 rows / NO_STROKE 22,659 rows, 630 unique
patterns. raw p<0.05: **557**. BH-FDR q<0.05: **556**. Meaningful (weight ≥
0.001): **449 FROZEN**.

**Reconciliation** — top_n 50, intersect_filter on:

| window    | ALLcols | patients | matched | noALLrow |
| --------- | ------- | -------- | ------- | -------- |
| 2015-2017 | 530     | 73,985   | 380     | 0        |
| 2016-2018 | 632     | 70,646   | 379     | 0        |
| 2017-2019 | 855     | 66,679   | 376     | 0        |
| 2018-2020 | 1,068   | 62,320   | 368     | 0        |
| 2019-2021 | 1,145   | 56,643   | 370     | 0        |
| 2020-2022 | 1,284   | 50,610   | 375     | 0        |

335 of 449 present in **all 6** windows (dropped 114) → top 50 by `abs_diff` kept.
`noALLrow = 0` everywhere: every mined patient has a row.

`ALLcols` rises as `patients` falls — expected, since MVS is a fraction of the
cohort.

**Cohort size — this was recorded WRONG on 2026-08-14 and is corrected here.**
The old entry claimed the model's cohort was the ALL matrix (50,610 for
2020-2022). It is not. The model's cohort is precheck's number — patients with a
static row _dated inside_ the observation window — intersected with the ALL
matrix. The run proves it: **106,086 rows over 6 windows ≈ 17,700 per window**,
against ALL matrices holding 50,610–73,985. Precheck's `cohort 12,714` for
2020-2022 was accurate all along. See §3a for why this matters.

---

## 5b–5c. Earlier results — moved to `HISTORY.md`

- **§A** Stage 3 results (2026-08-15) — the two contaminated runs, 0.7947 and
  0.6664. **Neither is reportable**; see §3a for why.
- **§B** Run 1 result (2026-08-23) — the `--check` cohort diagnosis. Superseded
  by §5d, and it contains one conclusion that turned out to be wrong (see §3,
  "`died before <date>` is CUMULATIVE").

## 5d. The audit run (2026-08-29) — what we ran, what we got, what is next

The two images at the foot of this file are the **only** record of that run: the
room has no copy-out, so a screenshot is the evidence. Everything in them is
transcribed into `HISTORY.md` §C — read this section to know what you are looking at, then `HISTORY.md` §C
for the numbers.

### What we ran

```cmd
cd Z:\R10-Headquarters\R10-AF\Noam\prediction_model\pipline3\try-tirp-prediction
python audit.py --data-dir ..\..\data_full --limit-patients 5000
```

`audit.py` is read-only. It imports `predict_with_patterns` and calls its real
`build_features`, so it audits the matrix the model actually trains on.
`--limit-patients 5000` subsamples: **rates are valid, counts are not.** The
`ALLmatrix` column is the exception — it is read from the full matrix files and is
not subsampled, so never compare it against `cohort` in these images.

Transferred as a **single manual paste of the whole file** — pure ASCII, 529 lines,
no new imports — not the 3-chunk base64 drop. See §8.

### Why we ran it

Two open questions, in this order:

1. **Is `Date_Ptira` a real death date?** All of §3a and the entire
   `--alive-at-prediction-start` filter rest on it, and it had never been validated
   (§6 item 11). If it were miscoded, the filter was removing the wrong people and
   0.6346 was no better than 0.7947 — so this had to be settled **before** the §3a
   cohort fix, not after.
2. **Are mechanisms 1 and 2 of §3a real, and how large?** Does the cohort recruit
   people by dying, and does the interval-closure rule then blank their comorbidities?

### What is in each image

- **`image.png` — top of the run.** The command line and header; the **`DEATH`**
  block (the decisive one); the **`WINDOW`** table for all six windows; **`COMORB`**
  (alive vs dead prevalence); **`CLOSURE`**; **`AGE`**. Cut off just as `RATE` starts.
- **`image-1.png` — scrolled down, overlapping.** Repeats the `WINDOW` table
  onward, and adds what image 1 lost: the full **`RATE`** table with both gradient
  lines, plus **`MISSING`**, **`SEX`** and **`NOAC`**.

Together they cover the whole run. The overlap is intentional — the two tables in
the middle appear in both, and agree.

### What we got

1. **`Date_Ptira` is valid.** `rows already dead when the observation window
   OPENED: 0`. Nobody enters a cohort via a row dated after their own death.
   Question 1 closed; §6 item 11 resolved; the §3a fix is safe to build on.
2. **Mechanism 1 confirmed.** 50.5% of all rows are patients already dead when the
   outcome year opens. Removing them roughly doubles the positive rate, 5.64% →
   11.38%.
3. **Mechanism 2 confirmed, and total.** Median alive-vs-dead comorbidity ratio
   **0.01** against a 0.50 trigger. The dead are comorbidity-*blank*, not
   comorbidity-poor — which is why they score CHA2DS2-VASc 2.70 against the
   survivors' 4.85 while being five years older. That is the §3a signature measured.
4. **A third problem, not anticipated: the age inversion survives.** Stroke rate
   still falls with age *after* the dead are removed (gradient `-4.43 pp`; it was
   `-5.27 pp` before). `audit.py` printed no verdict line there because all three of
   its branches assume that gradient turns positive. **The §3a cohort fix will not,
   on its own, produce a defensible model.**

Also closed for free: the all-zero comorbidity is **`PVD`**; the `'1'` sentinel is
**absent** here (`Birth_Year==1` = 0 rows), so the planned builder fix is unneeded;
and §7 run 2 is answered without running it. One new caveat: `NOAC_Quality_Score`
is differentially missing by class, 50.1% vs 37.6% (§6 item 15).

Corrected by this run: the 62–69% of `HISTORY.md` §B is **not** a two-year mortality rate. It is
cumulative mortality since 2011, which is ordinary at median age 83 and is why it
climbs window by window. The "implausible" framing in `HISTORY.md` §B was an arithmetic error.

### Next step

**Test whether partial follow-up explains the residual inversion** — §7b item 8.

`--alive-at-prediction-start` removes `death < pred_start` but **not** patients who
die *during* the outcome year: 694 of the 3,013 "alive" rows, 23%, skewed old.
Three months of exposure cannot produce an observed stroke, so exposure shortens
with age exactly where the rate falls.

The test is ~3 lines: a third `RATE` row restricted to patients alive at
outcome-year *end*. `died_in_outcome` already exists in `build_all`; `sec_age_rate`
just does not use it. Same single-paste transfer.

- **Row slopes up** → partial follow-up explains it; the fix is a follow-up
  requirement in the cohort definition, then the §3a fix, then §7 runs 3–5.
- **Row still slopes down** → the cause is ascertainment or loss-to-follow-up in the
  very old. No filter repairs that; it becomes a limitation to write up.

Do this **before** the §3a cohort fix, for the same reason `audit.py` ran before it:
do not build on an unexplained gradient.

One value to read off disk first: decile 10's `alive` cell did not render in
`image-1.png`. It is in `output\audit\stroke_rate_by_age_decile.csv`, and it is the
decile where the inversion is most extreme (79.3% dead).

![audit.py output, part 1 of 2 - DEATH, WINDOW, COMORB, CLOSURE, AGE](image.png)
![audit.py output, part 2 of 2 - WINDOW onward, RATE, MISSING, SEX, NOAC](image-1.png)

---

## 5e. Full `audit.py` output — moved to `HISTORY.md` §C

The complete transcription of the 2026-08-29 run: `DEATH`, `WINDOW`, `COMORB`,
`CLOSURE`, `AGE`, `RATE`, `MISSING`, `SEX`, `NOAC`, with every number. §5d above
carries the summary and the screenshots; go to `HISTORY.md` §C when you need an
exact figure.

## 5f. Follow-up test (2026-08-29) — the third problem dissolves

```
python rate_followup.py --data-dir ..\..\data_full          # full data, 106,086 rows
```

```
COHORT  full 106,086 | alive 51,854 (48.9%) | surv 39,970 (37.7%)
        dropped by the NEW filter (died during the outcome year): 11,884 of 51,854 (22.9%)
        positive rate  full 5.25%  alive 10.73%  surv 9.53%

        decile      1      2      3      4      5      6      7      8      9     10
        age<=      67     72     77     80     83     85     88     90     93    110
        full      7.44   6.89   6.54   6.07   5.82   4.96   4.64   4.00   3.08   2.09
        alive    10.77  11.17  11.22  10.97  11.10  10.40  10.71  10.98   9.43   9.17
        surv     10.14  10.58  10.32   9.82   9.28   8.86   8.73   8.86   7.85   6.36
        %diedOut   9.2   10.4   11.2   11.9   12.2   12.2   11.8   12.4   11.2    9.7
        nSurv      7236   5150   5719   4275   4816   3083   4182   2888   2115   1305

GRAD    full -3.90 pp   alive -1.39 pp   surv -2.66 pp
```

### The inversion was mostly subsample noise

The `alive` row is **flat**: deciles 1–8 all sit between 10.40 and 11.22, across
ages 67→90. Only the top two dip, to ~9.3. The gradient went **−4.43 → −1.39 pp**
on full data. There is no age *inversion* among the living — there is a flat curve
with a mild tail dip, consistent with lighter workup above 90.

The −4.43 of §5d came from a 5,000-patient subsample whose top deciles carried
**single-digit event counts** (decile 10 was 1 stroke in 52 survivors). The
`oldest3 − youngest3` statistic was dominated by its two noisiest bins — a flaw in
how the test was written, not in the data.

**Flat is still not right** — stroke risk should climb with age — but "no gradient"
is a limitation to state, not a blocker. It is also consistent with 0.6346 being
the honest regime: if age carries no signal here, the model cannot beat a score
that leans on age.

### The proposed fix was WRONG, and this is why we tested it

Requiring survival to outcome-year end made the gradient **worse**, −1.39 → −2.66.

| | rows | positives | rate |
| --- | --- | --- | --- |
| alive | 51,854 | 5,564 | 10.73% |
| surv | 39,970 | 3,809 | 9.53% |
| **removed** | **11,884** | **1,755** | **14.77%** |

Patients who die during the outcome year have a **1.55× higher stroke rate** than
survivors — stroke kills. Excluding them **removes cases**, and removes more of
them where stroke is most lethal. `%diedOut` is flat across age (9.2–12.4), so it
could never have produced an age gradient in the first place.

**Do not add a survival requirement to the cohort.** It is survivor bias pointed
the other way. Death during the outcome year is a competing risk to be *framed*,
not a row to delete. A two-hour check prevented a silent methodological error.

## 5g. Cohort fix result (2026-08-29) — it works, and it broke P3

```
python predict_with_patterns.py --data-dir ..\..\data_full --check --cohort-from-matrix
```

### The fix worked

| Window | cohort | positive | rate | dead before pred |
| --- | --- | --- | --- | --- |
| 2017-2019 | 66,679 | 2,693 | 4.04% | 9,332 (14.0%) |
| 2018-2020 | 62,320 | 1,763 | 2.83% | 10,210 (16.4%) |
| 2019-2021 | 56,643 | 1,618 | 2.86% | 9,735 (17.2%) |
| 2020-2022 | 50,610 | 1,349 | 2.67% | 8,374 (16.5%) |
| **train** | **304,954** | **10,298** | **3.38%** | — |
| **test** | **75,929** | **2,663** | **3.51%** | — |

Both predictions in §1 came true:

- **Positive rate 10.73% → 3.51%**, landing inside the AF literature band of
  3–5%/year. The cohort is no longer enriched by having-events.
- **Dead-at-outcome-start 50.5% → 14–17%.** Dying no longer recruits, which was
  the whole of mechanism 1. The residual 14–17% is ordinary background mortality
  in an elderly cohort and `--alive-at-prediction-start` still removes it.
- Cohort grew 106,086 → 380,883 patient-windows, as predicted.

**`CHA2DS2-VASc AUC alone = 0.7040`** on this cohort — up from 0.6346 on the broken
one, because the score is built from the comorbidity flags that the old cohort was
blanking. **This is the number to beat**, and it is a harder bar than the published
0.60–0.65: the S2 term here uses prior stroke ascertained from the observation
window, which most published cohorts do not have.

### P3 is broken under the new cohort — must be fixed before training

```
cohort FROM MATRIX: 50,610 patients, 38,550 (76.2%) with NO static row in the obs window
P3 rate normalisation on 50 pattern column(s) (K_smooth = train median event count = 0)
RuntimeWarning: divide by zero encountered in true_divide
RuntimeWarning: invalid value encountered in true_divide
```

70–76% of patients have `__event_count = 0`, so the train median `K_smooth` is
**0** and `count / (0 + 0)` produces `inf` / `NaN` across all 50 pattern columns.

**Why so many zeros, and why this is not a bug in the cohort fix.** `__event_count`
counts rows in `raw_patient_data.csv` — the SLIM STATIC export, ~5.5 rows per
patient in total. The ALL-matrix patients were mined from `raw_events.csv`, the
14 GB event stream. They have plenty of *events* in the window; what they lack is a
*static row dated* in it. The old cohort hid this because it selected on exactly
that condition, so `__event_count ≥ 1` held by construction. §6 item 9 predicted
this; it is now measured.

**Decision: turn P3 off** (`rate_normalize: false`). Not a workaround — the
alternative is worse. Setting `K_smooth` to some positive constant would leave 70%
of patients untouched while scaling down only the 30% who *do* have a static row in
the window, and those are disproportionately the sick. That is an active
distortion dressed as a normalisation, and it would land squarely on the outcome.

**The proper fix, when it is worth doing:** take the denominator from the mining
stage — a per-patient event count over `raw_events.csv` for each window. The room
has that data; it needs a small export and a transfer. Until then P3 stays off and
raw pattern counts are used, which is a stated limitation, not a hidden one.

### One thing that changed and is not a problem

Pooling went from **1.2 to ~4.9 rows per patient** (median 6, max 6 — most patients
now appear in all six windows). Checked `run_cv:496`: it splits the *patients*
array and selects rows with `isin()`, with an explicit assert that no patient lands
on both sides, so CV is genuinely patient-grouped and there is **no new leakage**.
What does change is that the effective sample size is far below 304,954 rows, which
makes §7 run 5 (`--one-row-per-patient`) a more informative sensitivity than it was.

## 5h. Run C (2026-08-31) — static + TIRP patterns, corrected P3. FIRST CLEAN RESULT

```cmd
python predict_with_patterns.py --data-dir ..\..\data_full ^
    --cohort-from-matrix --alive-at-prediction-start --chronic-persistent ^
    --add-prior-stroke-feature --p3-event-counts output\audit\p3_event_counts.csv ^
    --out-dir output\run_C_normalised
```

The first run in this project on a cohort that is not broken, with a denominator
that is not zero. **67 features (17 static + 50 TIRP patterns.)**

| Metric | Value |
| --- | --- |
| **Test AUC** | **0.7547** |
| CV val AUC | 0.7529 — optimistic, §6 item 8 |
| CHA2DS2-VASc alone | 0.7010 — the bar |
| Brier | 0.1892 — **not interpretable as reported**, §6 item 7 |

**Test 0.7547 against a 0.7010 comparator is +0.0537.** CV val (0.7529) landing
within 0.002 of test is a good sign — no large train/test gap — though CV val is
still optimistic because early stopping uses the same fold it reports.

### The Age artifact is gone

`Age` now has mean|SHAP| **0.1000 with a POSITIVE direction.** Compare the run
that started this investigation: 0.281 at direction **−0.908**, older age strongly
*reducing* predicted stroke risk. Then 0.009 / −0.037 once the dead were filtered,
i.e. no signal at all.

Age behaving like age is the single best confirmation that the chain of fixes —
§3a cohort, `--alive-at-prediction-start`, P3 denominator — addressed the real
cause rather than masking a symptom. Nothing was done to Age directly.

Two more sanity checks that pass:

- `NOAC_Quality_Score` mean|SHAP| 0.0921, **negative** — better anticoagulation
  quality lowers predicted stroke risk. Correct sign, and it was never imposed.
- `Prior_Ischemic_Stroke` is the top feature at 0.3575, positive. Expected, and it
  is why the comparator carries prior stroke too (§6 item 6) — the comparison is
  fair, not rigged in the model's favour.

### SHAP by feature type

| Type | total mean\|SHAP\| | share |
| --- | --- | --- |
| Comorbidity | 0.694 | 50.2% |
| **Pattern (50 TIRPs)** | **0.319** | **23.1%** |
| Score | 0.156 | 11.3% |
| NOAC | 0.114 | 8.2% |
| Demographic | 0.100 | 7.2% |

Top static features, all positive unless noted:

| Feature | mean\|SHAP\| |
| --- | --- |
| `Prior_Ischemic_Stroke` | 0.3575 |
| `Hypertension` | 0.2428 |
| `CCI` | 0.1555 |
| `Age` | 0.1000 |
| `NOAC_Quality_Score` | 0.0921 **(negative)** |
| `Diabetes_Mellitus` | 0.0302 |
| `NOAC_On_Treatment` | 0.0221 |
| `Demented_Patient` | 0.0173 |
| `Ischemic_Heart_Disease` | 0.0159 |
| `Vascular_Disease` | 0.0122 |

Top TIRP patterns:

| Pattern | mean\|SHAP\| | direction |
| --- | --- | --- |
| `Creatinine Normal contains WBC Normal` | 0.0454 | negative |
| `AST Normal contains Blood Glucose Diabetes` | 0.0307 | positive |
| `Diastolic BP Normal contains Systolic BP Normal` | 0.0298 | negative |
| `HGB Normal contains RBC Normal` | 0.0186 | negative |
| `AST Normal contains Systolic BP Moderate` | 0.0124 | negative |
| longer ALT-based pattern | 0.0114 | positive |

The directions read clinically: co-occurring **normal** labs are protective,
`Blood Glucose Diabetes` inside a normal AST window is risk. Nothing here is
absurd, which is itself worth recording after three runs where things were.

![Run C SHAP beeswarm — right of centre raises predicted stroke risk](image-2.png)

Saved as `image-2.png` 2026-08-31. `Prior_Ischemic_Stroke`, `Hypertension`, `CCI`
and `Age` lead; the `@@Pair:` rows below them are the TIRP patterns.

### What this does NOT establish — read before quoting 0.7547

**SHAP importance is not predictive improvement.** The 23.1% pattern share proves
the model *uses* the TIRPs; it says nothing about whether it is any *better* for
having them. A model given noise columns will still assign them SHAP. The only
measurement that settles it is run A on the identical cohort:

```
Run C AUC - Run A AUC = the added value of the TIRP patterns
```

Until run A lands, **0.7547 is not a claim about temporal pattern mining.** It is
a claim about a model that happens to contain them.

**And a specific worry the patterns themselves raise.** Five of the six top TIRPs
are `X Normal contains Y Normal`. A pattern like that partly encodes *having both
labs drawn in the same window* — that is healthcare utilisation, not physiology.
Which is exactly the confound P3 exists to divide out, and exactly why P3 was
worth fixing (§5g) rather than switching off. **Run B (raw counts, P3 off) is the
test:** if B ≈ C the normalisation is doing nothing and the patterns may be
carrying utilisation; if B < C the normalisation is removing a real confound.

### Status of the three-way

| Run | Config | Test AUC |
| --- | --- | --- |
| CHA2DS2-VASc | model-free | 0.7010 |
| **C** static + patterns, P3 on | `--p3-event-counts` | **0.7547** |
| A | `--no-patterns` | running |
| B | `rate_normalize: false` | queued |

## 5i. Run A (2026-08-31) — static only. THE THESIS SUBTRACTION

```cmd
python predict_with_patterns.py --data-dir ..\..\data_full ^
    --cohort-from-matrix --alive-at-prediction-start --chronic-persistent ^
    --add-prior-stroke-feature --no-patterns ^
    --out-dir output\run_A_static
```

Identical cohort to run C — same flags, same 55,377 train / 13,841 test patients —
with the 50 TIRP columns removed. **17 static features, 0 patterns.**

| | Test AUC | CV val AUC |
| --- | --- | --- |
| CHA2DS2-VASc (model-free) | 0.7010 | — |
| **A** static only | **0.7483** | 0.7422 |
| **C** static + 50 P3-normalised TIRPs | **0.7547** | 0.7529 |

### The two numbers that matter

| Comparison | Delta | Share of total lift |
| --- | --- | --- |
| A − CHA2DS2-VASc | **+0.0473** | 88% |
| **C − A (the TIRP patterns)** | **+0.0064** | **12%** |

**The static model is the result.** It beats the clinical score by +0.047 on a
cohort that can now be defended line by line — that is a real, reportable finding
on its own, and it is where seven-eighths of the performance lives.

**The TIRP patterns add +0.0064**, about an eighth of the lift over CHA2DS2-VASc.

### ~~+0.0064 is NOT yet a finding — it has no confidence interval~~ — RESOLVED 2026-12-19: CI [+0.0033, +0.0096], p=0.0005 (see §1)

A difference this small is noise until it has an interval, and computing that
interval correctly here needs one specific piece of care:

**The test set has 65,163 rows but only 13,841 patients.** Most patients appear in
all six prediction windows, so rows are ~4.7 correlated observations per patient,
not 65,163 independent ones. A DeLong test or a bootstrap that resamples **rows**
silently claims 4.7× more information than exists and returns an interval roughly
half as wide as the truth. That is exactly how a noise-level difference gets
written up as significant.

`compare_runs.py` (built 2026-08-31, §8) does it properly: a **paired** bootstrap
resampling **patients**, taking all of a patient's rows together. It reads
`test_predictions.csv` from each run directory — already on disk, nothing re-runs.
It prints the naive row-level interval beside the correct one so the size of the
error is visible rather than asserted, and it **asserts** that the runs cover
identical rows with identical labels before comparing, because two runs built on
different cohorts would compare silently and meaninglessly.

Rehearsed against a synthetic fixture with within-patient correlation: the
patient-level CI came out **1.24× wider** than the row-level one.

### Both outcomes are publishable — recorded BEFORE the interval was computed

- **CI excludes zero** → TIRP patterns add a small but detectable increment over a
  strong static baseline.
- **CI includes zero** → TIRP patterns do not add detectable value on a clean
  cohort. **This is a real result, not a failed experiment**, and arguably the more
  useful contribution. This project is its own evidence: the original 0.7947 looked
  like a triumph for TIRP mining and was an artifact of a cohort that recruited
  patients by dying (§3a, §5g). A carefully-measured null on a validated cohort is
  worth more than an inflated positive.

One weak signal in favour of the effect being real: the CV gap (0.7529 − 0.7422 =
**+0.0107**) exceeds the test gap (+0.0064) but points the **same direction**.
Consistent sign across two estimates. Not proof — CV val is optimistic (§6 item 8)
— but not nothing either.

### Still outstanding

1. **Run B** — static + raw pattern counts, `rate_normalize: false`. Separates
   "the patterns help" from "P3 normalisation helps". **DONE 2026-12-25: 0.7539 (§1).**
2. **`compare_runs.py`** — **DONE 2026-12-19 and 2026-12-25 (§1):** +0.0064 has a CI
   that excludes 0, so it can be described as an improvement.

## 5j. Single-window design (2026-09-12) — BUILT AND HOST-VERIFIED, needs mining

> **2026-11-21: the run steps in this section are SUPERSEDED.** The original
> design below had a leak (YES/NO mining saw test labels). Use the STRICT version
> in `exp_single_window_strict_k7y3/` and its README instead — see "LEAK FOUND"
> and the progress notes near the end of this section. Do not edit `config.json`
> and do not run `run_single_window.py` for results.

A second experiment, not a replacement. `try-single-window/` gives every patient
**one fixed `(k, y)` window** and separates discovery from prediction **by
patient** rather than by a calendar cutoff.

```
   observation 2013..2019 (k=7)     |     outcome 2020..2022 (y=3)
   patterns discovered here         |     label taken from here
                    SAME years, one row per patient
   70% development (5-fold CV, discovery re-run per fold) | 30% test, read once
```

`config_single.yaml` holds `k`, `y`, `start_year` and nothing else needs editing
to change the window; `--k` / `--y` / `--start-year` override per run.

### The years are NOT the ones originally asked for, and this is why

The brief said observe 2015–2021, predict 2022–2024. **That window cannot be
labelled with this export.** Stroke ascertainment stops after 2022 (§5: 2022
1,908, **2023 6**, no 2024), so 2023 and 2024 would turn real strokes into
negatives and a y=3 window would be a y=1 window wearing a 3-year label.
Shifting back two years keeps `k=7, y=3` exactly and gives all three outcome
years real data: **2,811 + 2,272 + 1,908 = 6,991 events**. The driver prints
positives per outcome year on every run and warns on any year contributing zero,
so this can never be re-introduced silently.

### Nothing shared was edited

`common.py`, `run_discovery.py`, `convert_and_match.py`,
`predict_with_patterns.py` and `config.yaml` are **untouched**. Runs A / B / C
stay reproducible and the twice-patched `predict_with_patterns.py` (1,224 lines,
`patch_cohort.py` + `patch_p3.py` applied in the room) never needs re-pasting.

Three hard-coded assumptions blocked reuse; all three were worked around rather
than patched:

| Blocker | Worked around by |
| --- | --- |
| `build_features` hard-codes **y=1** — both `pred_start` and `pred_end` come from `window.outcome_year` (`:314-315`) | `relabel_outcome()` recomputes the label over the real y-year range with `has_event_in_window`'s own rule, and prints both counts. With `--y 1` they are identical and it warns loudly if not. |
| a window gets exactly ONE role, so it cannot be both discovery and prediction | skip the role machinery entirely: build the window directly and read all three legs from the mining tree via the existing `Window.leg_dir`. No cutoff, no `convert_and_match` step. |
| discovery is frozen once, before training, with no notion of a patient subset | `run_discovery.py`'s `relative_weight` / `ztest` / `benjamini_hochberg` are importable and operate on per-patient matrices, so restricting to a fold's training patients is a row filter. |

### Two of §6's caveats do not apply here

Fixed by construction in the new driver, without new statistics:

- **§6 item 8 (CV val AUC optimistic).** `run_cv:561` early-stops on the
  validation fold and then scores it. `fit_model()` carves the early-stopping
  set out of the **training** patients instead.
- **§6 item 2 (F1 threshold chosen on test).** It now comes from out-of-fold
  **development** predictions, saved as `dev_oof_predictions.csv`.

Also gone: the §5i pooling correction. One row per patient means
`compare_runs.py` reports 1.0 rows/patient and the patient-clustered bootstrap
coincides with the naive one.

### Host verification, on a synthetic fixture with a planted signal

`make_fixture.py` (host only, never shipped) plants two outcome-associated
pattern columns among 30 noise columns, a real age and comorbidity effect,
strokes spread across all three outcome years, deaths before the outcome window,
plus YES/NO columns absent from the ALL matrix and ALL columns absent from the
YES/NO vocabulary. 12,000 patients.

| Check | Result |
| --- | --- |
| the y>1 relabel | **635** positives for 2020 alone vs **1,664** over 2020–2022 — the exact failure a config-only change would have shipped |
| `--y 1` consistency | both counts 635, identical to `build_features` |
| reachable vocabulary | 36 YES/NO, 44 ALL columns, **32** read = exactly the intersection |
| per-fold discovery | both planted patterns chosen by **all 5 folds**, ranked 1–2 in the final model; one noise pattern in 1 fold, which `fold_pattern_stability.csv` exposes |
| pattern lift | test **0.6956** with patterns vs **0.6288** `--no-patterns` on the identical cohort; `compare_runs.py` CI **+0.0427 to +0.0941** |
| null fixture (`--no-signal`) | **0** FDR-significant patterns and the run halts rather than inventing any |
| SHAP | `Age` +0.960, both planted patterns positive, noise near zero, `PVD` dropped as constant |
| patient separation | asserted per fold and for the 70/30 split |

`--min-matched 1` is required only for the fixture (36-pattern vocabulary).
Never pass it against real data: the `min_matched: 10` floor is what makes a
model that has quietly become static-features-only fail loudly.

### What has to happen next, in order

**1. Mine the window.** `2013-2020` has never been mined; every existing window
is K=2. In `pipeline2_py39_selfcontained/config.json`:

```json
"window": { "K": 7, "Y": 3, "STEP": 1, "START_YEAR": 2013, "END_DATE": "2023-01-01" }
```

`--list-windows` must print exactly one window. Then, YES/NO first:

```cmd
python run_pipeline.py --data-dir .\data --window 2013 --cohort yes-no
python run_pipeline.py --data-dir .\data --window 2013 --cohort all --keep-abstractions
```

> **`--keep-abstractions` is not optional if P3 might ever be wanted.** It
> archives `abstractions.csv` into the results folder, which is exactly what
> `p3_denominator.py` looks for. Without it there is no correct P3 denominator
> for this window and no second chance without re-mining.

Keep `MVS 0.2` / `MAX_LEGO_LEVEL 7` / `NEGATIVE_RATIO 3` for comparability.
**Cost warning:** the measured 0.25 s/patient Mediator figure was on a *2-year*
window; 7 years is ~3.5x the intervals per patient and the ALL cohort is "any
record in K", i.e. most of the 88,547 patients against 50,610–73,985 for the old
windows. Expect the ALL leg to run overnight or longer.

**2. `--check`**, which trains nothing and never reads the test set:

```cmd
cd try-single-window
python run_single_window.py --check --data-dir ..\..\..\data_full ^
    --results-dir <share>\results ^
    --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature
```

**3. The run and its control**, then the interval:

```cmd
python run_single_window.py --data-dir ..\..\..\data_full --results-dir <share>\results ^
    --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature ^
    --out-dir output\sw_k7y3
python run_single_window.py ... --no-patterns --out-dir output\sw_k7y3_static
python ..\compare_runs.py --runs output\sw_k7y3_static output\sw_k7y3
```

### Numbers to sanity-check the first real run against

- positive rate near **7–8%** (three outcome years; the 1-year windows gave
  2.67–4.04%, §5g)
- CHA2DS2-VASc alone near **0.70** (§5g gave 0.7040 on the fixed cohort)
- `Age` must carry a **positive** SHAP direction — §5h, the single best signal
  that the cohort is not broken
- positives per outcome year all non-zero, and roughly 2,811 / 2,272 / 1,908
  shaped after cohort restriction

### LEAK FOUND 2026-11-21 — the YES/NO vocabulary sees test patients

The YES/NO mining runs on ALL stroke / no-stroke patients, before any split, and
MVS 0.2 decides which pattern NAMES exist. Test patients' labels therefore shape
the candidate vocabulary. The Z-test / FDR / top-50 selection is clean (fold-train
or 70%-dev rows only), but the vocabulary is not. `run_pipeline.py` has no
patient-list filter. Fix pending the user's choice: mine YES/NO on the 70% dev
only (1 run), or per fold (6 runs). Order becomes ALL first → split → YES/NO.
**Do not run the YES/NO leg for window 2013 until this is decided.**

**User chose B (per-fold mining), 2026-11-21. Progress:**
- DONE + host-tested 2026-11-21. Everything is in ONE folder:
  `exp_single_window_strict_k7y3/` (room: `pipline3\exp_single_window_strict_k7y3\`,
  location verified by the user). `scripts/run_subset_mining.py` (wraps
  run_pipeline.py unchanged; `--patients --tag` + `subset_manifest.json`),
  `scripts/run_single_window_strict.py` (`--write-splits`; per-fold tagged legs
  y3fold1..5 / y3dev behind a LEAK GUARD). Output defaults to `../mining` and
  `../output`. Fixture: planted patterns in all 5 folds, test 0.6956, CI vs static
  +0.0417..+0.0936; guard fired on an extra patient and a wrong list.
- Room steps: that folder's README.md. Order: ALL mining → `--write-splits` →
  6 YES/NO runs (mining_commands.txt) → model + `--no-patterns` → compare_runs.
- 2026-11-21: 3 files pasted in the room, checksums match. Room hashes are of
  CRLF files (Notepad): strict `f08fcf627d5a`, mining `95b4493c49b7`, config
  `733ba7b8998b`; give CRLF hashes for room checks from now on.
- `--data-dir` of the MINING script is relative to `pipline3\` (run_pipeline's
  BUNDLE), not to cwd: use `.\data`. `..\..\data` failed (nothing written).
- NEXT: ALL mining with `--data-dir .\data`, then `--write-splits`.

### The caveat that is specific to this design

**Discovery and prediction use the same calendar years.** A pattern can reflect
the same era it is used to predict; the only separation is by patient. State that
first when reporting it. Second: `NEGATIVE_RATIO = 3` means YES ∪ NO is a
fraction of the eligible population, so roughly half of each fold's training
patients actually drive the Z-test. The driver prints the per-fold YES/NO counts
so the size of it is visible rather than assumed.

---

## 5k. STRICT run in the room (2026-12-12 → 2026-12-19) — COMPLETE: patterns add nothing (+0.0018, CI includes 0)

Every command ran in room CMD from `pipline3\exp_single_window_strict_k7y3\scripts\`
after `pushd "\\10.100.117.220\Projects$\R10-Headquarters\R10-AF\Noam\prediction_model\pipline3\exp_single_window_strict_k7y3\scripts"`.
Logs are in `pipline3\exp_single_window_strict_k7y3\` (one folder up from `scripts\`).

### Commands, in the order they ran

| Step | Command (abridged) | Log | Result |
| --- | --- | --- | --- |
| 1 ALL mining | `python run_subset_mining.py --data-dir .\data --k 7 --y 3 --start-year 2013 --cohort all --keep-abstractions --resume` | `mining_all_2.log` | 2026-12-12 14:57–19:27; 2,773 patterns × 83,982 patients |
| 2 patient lists | `python run_single_window_strict.py --write-splits --data-dir ..\..\..\data_full --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature` | `splits.log` | 2026-12-14; see numbers below |
| 3 build .bat | `python -c "...re.sub([A-Z]:\\R10-Headquarters -> \\10.100.117.220\Projects$\R10-Headquarters...)"` (full line in `GUIDE.md` step 3) | — | `run_yesno.bat`, 6 commands, UNC paths |
| 3 YES/NO, try 1 | `call run_yesno.bat > ..\mining_yesno.log 2>&1` | `mining_yesno.log` | **died** 2026-12-14 ~22:16, during the raw_events index, no error |
| 3 YES/NO, try 2 | `call run_yesno.bat > ..\mining_yesno_2.log 2>&1` | `mining_yesno_2.log` | 2026-12-18 16:07 → folds 1–5 `ALL DONE`; y3dev YES done, **died** 22:54 in the NO Mediator, no error |
| 3 y3dev resume | `python run_subset_mining.py ... --patients "...\y3dev.txt" --tag y3dev --results-dir "...\mining" --resume` (UNC paths) | `mining_yesno_3.log` | 2026-12-19, on a stronger room computer; `ALL DONE` 12:46 |
| 4a with patterns | `python run_single_window_strict.py --data-dir ..\..\..\data_full --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature` | `model_patterns.log` | `output\strict_k7y3\` |
| 4b without | same + `--no-patterns` | `model_static.log` | `output\strict_k7y3_static\` |
| 5 compare | `python ..\..\try-tirp-prediction\compare_runs.py --runs ..\output\strict_k7y3_static ..\output\strict_k7y3 > ..\compare.log 2>&1` | `compare.log` | 2026-12-19: +0.0018 [−0.0030, +0.0065], p=0.48 |

### Numbers

- **Cohort (step 2):** 83,982 in the ALL matrix → 29,736 dead before 2020 removed → **54,246 patients, 4,076 stroke 2020–22 (7.51%)**; 6,736 with a prior stroke in 2013–19. Dev 37,972 (2,853 stroke) / test 16,274 (1,223). Fold lists `y3fold1–5` 30,377–30,378 patients (2,266–2,297 stroke), `y3dev` 37,972.
- **YES/NO (step 3):** fold 1: 30,377/30,377 listed patients found in raw_events; YES 2,267 (label count 2,266), NO 6,801. y3dev YES 2,854 (label 2,853). Index pass 437–481 s; one fold ≈ 1.5 h.
- **Models (step 4):**

| Run | Test AUC | CV val AUC |
| --- | --- | --- |
| 4a static + patterns (`strict_k7y3`) | **0.7639** | 0.7609 ± 0.0066 |
| 4b static only (`strict_k7y3_static`) | **0.7621** | 0.7615 ± 0.0051 |
| difference | +0.0018 | −0.0006 |

Top features of 4a include `NOAC_On_Treatment`, several `@@Pair:` patterns (Blood_Glucose, Apixaban, eGFR, AST trends), `Ischemic_Heart_Disease`.
**Step 5 verdict (`compare.log`, paired bootstrap over 16,274 test patients, 2,000 iterations, seed 42):**
delta **+0.0018, 95% CI [−0.0030, +0.0065], p = 0.48 — CI INCLUDES 0.** CHA2DS2-VASc
on the same test set: 0.7052. One row per patient, so the patient- and row-level
CIs agree (0.97×). **The TIRP patterns add no detectable discrimination over the
static model in the STRICT design.** A null result on a clean, leak-free cohort.

### Files created in the room during this run

| Room path (under `pipline3\`) | What |
| --- | --- |
| `exp_single_window_strict_k7y3\mining\splits_2013-2020_y3\` | 6 patient lists + `mining_commands.txt` (paths on `V:`, unusable as-is) |
| `exp_single_window_strict_k7y3\scripts\run_yesno.bat` | the 6 mining commands with UNC paths; built by the python one-liner |
| `exp_single_window_strict_k7y3\mining\2013-2020_y3{fold1..5,dev}_{YES,NO}_patterns\` | the 12 per-fold mining legs, each with `subset_manifest.json` |
| `exp_single_window_strict_k7y3\output\strict_k7y3\`, `...\strict_k7y3_static\` | `RESULTS.txt`, `test_predictions.csv` |
| `exp_single_window_strict_k7y3\*.log` | `splits`, `mining_yesno` (dead), `mining_yesno_2`, `mining_yesno_3`, `model_patterns`, `model_static` |
| `try-tirp-prediction\compare_runs.py` | pasted 2026-12-19 in 2 parts; CRLF sha256 `0525E4817E73` matches the host |
| `exp_single_window_strict_k7y3\scripts\cr_b64.txt` | may exist, empty or partial: a dropped base64 attempt. Safe to delete |

### What went wrong, and the fix (so nobody repeats it)

1. **Drive letters change.** `pushd` gives a new letter each time (V:, Y:, X:, W:, Z: seen) and `Z:` vanished after a reboot. `mining_commands.txt` had `V:` paths → rebuilt as `run_yesno.bat` with UNC paths. Saved commands must use `\\10.100.117.220\Projects$\...`.
2. **`powershell -Command` and `python -c` started from a pushd drive do not resolve `..\`** (PowerShell looked in `C:\`). Use full UNC paths inside them (single quotes in PowerShell so `$` is not expanded).
3. **Jobs died silently three times** (2026-12-05, 12-14, 12-18), always with no traceback. 12-05 (2nd ALL try) was most likely RAM in the Mediator (~45 GB needed, 32 GB on the PC), fixed by `lowmem_mining.py`; 12-14 and 12-18: probably the job's CMD window/session ended. Keep that window open and only disconnect. The lowmem `--resume` saved the y3dev Mediator work. Since 2026-12-21, `run_all_steps.py` makes the rerun one command.
4. **One paste into the room carries ~6,000 characters.** Larger files go in parts of whole lines, then `Get-FileHash` against the host CRLF sha256.
5. **2026-12-19 the user moved to a stronger room computer** (4 Mediator workers, 3.2 GB for the model). `tasklist` only sees the current computer.

## 6. Caveats to report, not hide

1. **Discovery significance is not doing the selecting.** 556 of 630 patterns
   pass FDR — 88%. The Z-test's unit is pattern _occurrences_, not patients, so N
   is huge and nearly everything separates; FDR removed exactly one pattern. The
   real filter is `top 50 by abs_diff`. Write it up as "the 50 largest weight
   differences among patterns passing FDR", never as "50 significant patterns".
2. The F1 threshold is chosen on the **test set**. AUC and Brier are unaffected;
   precision/recall/F1 are optimistic.
3. Competing risk unhandled — deaths _during_ the prediction year are not
   censored.
4. The input builder writes a `'1'` sentinel for blank values, which corrupts
   `sex` (`Age` is range-validated and recovered as NaN). **Correction
   2026-08-15: this is NOT irrecoverable.** `make_baseline_inputs.py:462-466`
   is ours and `RAW_NEEDS_NUMERIC = {'Birth_Year', 'sex'}` (line 112). Writing
   blank → drop instead of blank → `'1'` makes `sex` honestly missing, and
   XGBoost handles NaN natively. Costs one rebuild pass over `raw_events.csv`.
   The damage is already measurable for free: `REJECTS['age_bad_year']`, printed
   at `predict_with_patterns.py:968-974`, counts exactly the `Birth_Year = 1`
   sentinels, and the same blank rate applies to `sex`.
5. `calculate_cci`'s prior-stroke point only fires via TIA. Kept deliberately for
   comparability with earlier runs.

Added 2026-08-15 (found in the code review, not yet fixed):

6. **The CHA2DS2-VASc comparison is not like-for-like.** Line 921 always feeds
   `is_prior` (stroke during the observation window, worth **2 points**) into the
   score, but the model only gets that feature under
   `--add-prior-stroke-feature`. The comparator has information the model was
   denied. Always pass that flag, or report both.
7. **Brier is not interpretable as reported.** Run C measured **0.1892** against
    a 4.08% base rate, whose no-skill Brier is ~0.039 — the predictions are not
    calibrated probabilities. Caveat stands; do not quote the number. `make_xgb` sets
   `scale_pos_weight` with `base_score=0.5`, so probabilities are shifted far off
   the ~5% prevalence. Brier 0.1889 is worse than the constant predictor 0.05
   (Brier ≈ 0.05). Drop it or recalibrate; do not report it as-is.
8. **"CV val AUC" is optimistic.** `run_cv:496` passes the validation fold as the
   early-stopping `eval_set`, then scores on that same fold at `:498`. Tree count
   was selected on it. Test AUC is unaffected.
9. **The P3 denominator is not what P3 assumes.** **CONFIRMED AND FATAL under
    the fixed cohort — see §5g; P3 is now OFF.** `__event_count` counts _static
   rows dated in the window_ (~1–3), not healthcare utilisation. Rate
   normalisation was designed against the full event stream. A patient who died
   mid-window gets a smaller denominator → _larger_ pattern rates, coupling the
   pattern features to the same mortality artifact as §3a.
10. **`NOAC_On_Treatment = 0` conflates two things.** `df_Noac_QA.csv` covers
    47,527 of 88,547 patients — **46% have no NOAC record at all** and are coded
    "not on treatment" rather than "unknown".
11. ~~**`Date_Ptira` is never validated.**~~ **RESOLVED 2026-08-29 by `audit.py`
    (§5d, full output `HISTORY.md` §C).** Present for 53.3% of patients over 2011–2023, and — the decisive
    check — **0 rows are dated after a patient'''s own death**, so `StartTime` really
    is the death date and the temporal logic built on it holds. One loose end
    kept: both range endpoints are exactly 1 January, explained for the upper
    bound (`END_DATE`) but not the lower.
12. **Positives are selected too.** A patient who strokes in 2022 but has no
    static row dated 2020–2021 is not in that window's cohort, so their stroke is
    never counted as a positive. Follows from §3a; magnitude unmeasured.
13. **Pooling.** Duplication is mild (1.2 rows/patient) and the patient-grouping
    guards are correct (verified: global assert `:943`, per-fold assert `:488`).
    The real pooling risk is that the six windows have very different base rates
    (stroke counts halve, 4,379 → 1,908) and one pooled AUC hides it. Add
    **per-window test AUC**.
14. **Stratification is fine.** `make_patient_split` stratifies on "ever had
    `Ischemic_Stroke` anywhere in the export". Not leakage — the assignment never
    reaches the model, it only balances group sizes, and 5.18% / 5.53% shows it
    works. Reviewed and deliberately left alone.

15. **`NOAC_Quality_Score` is differentially missing by class (`HISTORY.md` §C).** 49.4%
    missing overall, but split by label it is 50.1% (label 0) against 37.6%
    (label 1) — a 12.5 pp gap. Whether a patient *has* a NOAC record is itself
    correlated with the outcome, so any imputed value carries label information
    into the model. Not leakage in the strict sense (the record predates the
    outcome window) but it must be reported, and an explicit
    `NOAC_record_present` indicator would be more honest than a silent fill.

Items 1–5 are printed into `RESULTS.txt` on every run; 6–15 are not, yet.

---

## 7. The diagnostic run set (do these in order)

Runs 1–5 need **no code changes**; every flag already exists.
All take `--data-dir ..\..\data_full`.

| #     | Flags                                                                         | Settles                                                                                                                                   |
| ----- | ----------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| ~~1~~ | ~~`--check --alive-at-prediction-start`~~                                     | **DONE 2026-08-23 — CONFIRMED at 62-69%, not the 30-45% predicted. See `HISTORY.md` §B.**                                                             |
| ~~2~~ | ~~`--chronic-persistent`~~                                                    | **ANSWERED 2026-08-29 without running it.** `audit.py` measured the rule directly: 42.2% of true flags zeroed overall, ~99% for the dead (`HISTORY.md` §C CLOSURE + COMORB). Mechanism 2 confirmed. Still worth running as a *modelling* sensitivity, no longer as a diagnostic. |
| 3     | `--cohort-from-matrix --alive-at-prediction-start --chronic-persistent --add-prior-stroke-feature` | Candidate primary run, with a fair comparator. **Add `--cohort-from-matrix` — every run below is invalid without it (§5g).** Needs `rate_normalize: false` first. |
| ~~4~~ | ~~run 3 **+ `--no-patterns`**~~                                                | **DONE 2026-08-31 as run A: 0.7483 vs run C 0.7547, delta +0.0064 — §5i.** The subtraction is measured; the confidence interval is not. |
| 5     | run 3 **+ `--one-row-per-patient`**                                           | Pooling sensitivity.                                                                                                                      |

Run 4 is done, both halves (§5h, §5i). What remains is the confidence interval on
its +0.0064, and run B (raw counts, P3 off) to separate "patterns help" from
"P3 helps".

## 7b. Code changes proposed, awaiting the user's go-ahead

1. ~~**Cohort from the ALL matrix**~~ — **DONE 2026-08-29. Applied in the room
   and it WORKS — §5g.** `patch_cohort.py` adds an opt-in `--cohort-from-matrix`
   flag. Applied as a patch script rather
   than a re-paste because `predict_with_patterns.py` is ~1,000 lines: it asserts
   each anchor matches exactly once, backs up to `.pre3a`, syntax-checks before
   writing, refuses to run twice, and has `--revert`. **The P3 denominator
   (§6 item 9) is deliberately NOT bundled in** — the patch prints how many
   patients now have `__event_count = 0` so the size of that question is visible
   before it is answered.
2. **Make `--alive-at-prediction-start` the default**, with `--keep-dead` to opt
   out. A footgun this expensive should not be opt-in.
3. **Per-window test AUC** in the results block (§6 item 13).
4. **Drop or calibrate Brier** (§6 item 7).
5. ~~**`audit.py`**~~ — **BUILT 2026-08-15, RUN IN THE ROOM 2026-08-29. Results in
   §5d.** Transferred as a single manual paste of the whole file rather than the
   3-chunk base64 drop; it is pure ASCII, 529 lines, and its only imports are
   `common` and `predict_with_patterns`, both already in the room. Standalone,
   read-only, ~45 lines of output so it screenshots, 5 detail CSVs.
   It imports `predict_with_patterns` and calls its real `build_features`, so it
   audits the matrix the model actually trains on rather than a reimplementation
   that could drift. Verified against a synthetic fixture built to contain the
   artifact: it correctly reported `MECHANISM 1 CONFIRMED`, `MECHANISM 2
CONFIRMED`, and `the dead FLATTEN the true age gradient by 77%`.
   Sections: `DEATH` (Date_Ptira coverage + date range + rows dated after death);
   `COHORT` (in_obs / in ALL / intersection / positives per window); `DEAD`
   (died-in-obs, died-before-pred, died-in-outcome-year per window); **`COMORB`
   (prevalence of each of the 12 + mean CCI, ALIVE vs DEAD-BEFORE-PRED — the
   decisive test of mechanism 2)**; `CLOSURE` (rows with `EndTime < obs_end` and
   `EndTime != StartTime`, by concept); `MISSING` (per feature, and split by
   label); `AGE` (percentiles by label, and alive vs dead); **`RATE` (stroke rate
   by age decile, full cohort vs alive-only — the decisive test of mechanism 1)**;
   `RATExW` (same, per window); `SEX` (value counts + `Birth_Year==1` count +
   overlap); `NOAC` (patients with no record at all); `ROWS` (6 real
   feature-matrix rows end to end).
6. ~~**Builder fix**: blank → drop for `Birth_Year`/`sex`~~ — **NOT NEEDED.**
   `audit.py` measured `Birth_Year==1` at **0 rows** (`HISTORY.md` §C), so the sentinel
   corruption never fired in this export. Dropped from the plan; saves a rebuild
   pass. Keep the blank-Value counter idea only if the static export is ever
   rebuilt from a different source.
7. Relabel "CV val AUC" as optimistic, or hold out a separate early-stopping
   split (§6 item 8).
9. ~~**Single-window experiment**~~ — **BUILT AND HOST-VERIFIED 2026-09-12,
   §5j.** One fixed (k, y) window per patient, separated by PATIENT (70/30 +
   5-fold CV with discovery re-run per fold) rather than by the calendar cutoff.
   Added as `try-single-window/` INSIDE the package, importing `common.py`,
   `run_discovery.py` and `predict_with_patterns.py` and editing none of them —
   so runs A / B / C stay reproducible and the twice-patched 1,224-line
   `predict_with_patterns.py` never needs re-pasting. The `y=1` assumption in
   `build_features` is worked around by recomputing the label, not by patching.
   Verified against a synthetic fixture with a planted signal before anything
   was shipped. **Waiting on the `2013-2020` mining run** — nothing
   downstream can run until it exists.

8. ~~**a third `RATE` row in `audit.py`**~~ — **DONE 2026-08-29. Result in §5f:
   the hypothesis was REFUTED and the proposed filter would have removed cases.**
   Built as a separate
   script, `rate_followup.py`, not as an edit to `audit.py`.** Same result,
   without touching tooling that already works: it imports `audit` and reuses its
   `build_all`, so the cohort is identical by construction. 213 lines vs
   re-pasting 529. **This is the next thing to run — see §1.** It is
   the only cheap test of the residual age inversion (§5d). If the new row slopes
   **up**, partial follow-up explains the inversion and the fix is a follow-up
   requirement in the cohort definition. If it still slopes **down**, the cause is
   ascertainment or loss-to-follow-up and no filter will fix it — which would be a
   finding about the data, and a limitation to write up rather than a bug to
   repair. Run this **before** the §3a cohort fix, for the same reason `audit.py`
   ran before it: do not build on an unexplained gradient.

~~Also open: is this export already AF-only?~~ **CLOSED 2026-12-26: the user reports the
AF cohort is already verified.** How and when it was checked is not recorded here; nothing
in the code itself enforces an AF diagnosis.

## 7c. Other open items

- [x] ~~Run the smoke test~~ — done; XGBoost/SHAP paths work (2026-08-15).
- [x] ~~**Name the absent comorbidity concept.**~~ It is **`PVD`** (peripheral
      vascular disease) — `audit.py` reported it as the sole constant feature
      (`HISTORY.md` §C). All-zero, dropped before training, contributes nothing to CCI or SHAP.
- [ ] **Locate `data-mediator/*.csv`** — search for the misspelling
      `Beta_Blokers.csv`. Until found, `df_Noac_QA.csv` is irreplaceable (§4).
- [ ] Full run + `--no-patterns` control; compare against `chadsvasc_alone_auc`.
- [ ] Optional sensitivity: `relaxed_prediction_start: true` recovers the two
      straddling windows — but needs `2013-2015_ALL`, **which was never mined**.
      `2014-2016_ALL` exists and is currently unused.

---

## 8. File map

> For the full tree with a one-line description of every file, see
> **`PROJECT_STRUCTURE.md`**. This section covers only what bears on the research
> state — provenance, transfer routes, version control.

Host side (this repo):

| Path                              | What                                                           |
| --------------------------------- | -------------------------------------------------------------- |
| `try-tirp-prediction/`            | the deliverable: stages 0–3                                    |
| `try-tirp-prediction/README.md`   | run order, gate meanings, inherited fixes                      |
| `try-tirp-prediction/audit.py`    | read-only cohort audit — RUN 2026-08-29, results §5d           |
| `try-tirp-prediction/rate_followup.py` | the follow-up test — RUN 2026-08-29, result §5f           |
| `try-tirp-prediction/patch_cohort.py` | the §3a fix — APPLIED in the room 2026-08-29, result §5g |
| `try-tirp-prediction/p3_denominator.py` | real P3 denominator — validated, result §5g            |
| `try-tirp-prediction/patch_p3.py` | `--p3-event-counts` + K_smooth guard — APPLIED             |
| `try-tirp-prediction/compare_runs.py` | paired bootstrap, patient-clustered — in the room, used 2026-12-19 and 2026-12-25 |
| `try-tirp-prediction/try-single-window/` | the SINGLE-WINDOW experiment (§5j) — built + host-verified, **not yet in the room** |
| `try-tirp-prediction/_drop/`      | transfer generator — `python make_drop_pred.py`                |
| `stroke_static_baseline/`         | fixed static core; owns `make_baseline_inputs.py`              |
| `sliding-window-tirp-pipeline/`   | the mining pipeline (finished; do not modify)                  |
| ↳ `pipeline2_py39_selfcontained/` | **the bundle that actually mined the room's patterns**         |
| ↳ `try-paste-py_pipeline/`        | its transfer generator — `make_drop.py` → 6 base64 chunks      |
| `TAKS/`                           | source TAK knowledge base (provenance for `tak_2700.json`)     |
| `input_all-descirption.md`        | the user's own provenance log                                  |
| `HISTORY.md`                      | superseded results + session log; never needed to continue     |
| `PROJECT_STRUCTURE.md`            | every folder and file in one line each — **the map**           |
| `archive/`                        | superseded folders — see `archive/README.md`; nothing live     |
| ↳ `archive/vdi_stroke_v2/`        | reference only — **has all 7 static bugs, do not build on it** |
| ↳ `archive/vdi_stroke/wheels/`    | the only offline pip kit (xgboost/shap, py39 manylinux2014)    |

In the room, everything lives in
`Z:\R10-Headquarters\R10-AF\Noam\prediction_model\pipline3\try-tirp-prediction\`
— self-contained, and it does **not** collide with the mining transfer's
`SETUP_ROOM.ps1` / `next.ps1` / `unpack.py` in the pipeline root.

**Two transfer routes now.** A single self-contained ASCII file with no new
imports goes in as **one manual paste of the source** — `audit.py` (529 lines) and
`rate_followup.py` (213) both did, first time. Verify with a line-count + sha256
the room computes itself. The base64 drop below is still required for anything
multi-file, binary or non-ASCII.

Transfer: `cd try-tirp-prediction\_drop && python make_drop_pred.py` → **3 pastes**
(was 2 before `audit.py` joined `SHIP`); 10 files, 186.9 KB → 62.8 KB zipped →
84.8 KB of base64. This file is **not** in the drop; it is a host-side log.

**Host/room divergences fixed 2026-08-15:** `config.yaml` still had
`END_DATE: '2024-10-08'` on the host while the room had been changed to
`'2023-01-01'`. Shipping the stale copy would have silently re-added the
censored 2021-2023 window (5 positives). Corrected, with the stroke-count cliff
recorded in a comment beside it so it cannot be "tidied" back.

**Version control (added 2026-08-20).** Only one folder in this tree is a git
repo: `sliding-window-tirp-pipeline/`, pushed to
`https://github.com/noama11/sliding-window-tirp-pipeline.git`. Branch
**`research-room-bundle`** now carries `pipeline2_py39_selfcontained/` — commit
`313d418`, 426 files. `master` does **not** have it and is 1 commit behind origin.

What is deliberately _not_ tracked, and must stay that way — this branch is
published:

| Ignored path                                                               | Why                                                                                          |
| -------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `pipeline2.../workspace/`                                                  | patient data: `raw_events.csv`, `mediator_raw_events.csv`, `abstractions.csv` for ALL/YES/NO |
| `pipeline2.../_paste/out/`                                                 | generated: disposable copy of tracked files                                                  |
| `pipeline2.../_transfer/out/`                                              | generated: the 6 `.b64` chunks + `SETUP_ROOM.ps1`                                            |
| `py_pipeline/data/raw_events.csv`                                          | patient data (repo-root `.gitignore`)                                                        |
| `py_pipeline/reference_*.csv`, `candidate_*.csv`, `workspace/`, `results/` | derived from patient data                                                                    |

Both `out/` trees regenerate: `python _transfer/make_drop.py` and
`python _paste/make_paste_set.py`. The two reference CSVs that _are_ tracked —
`data/projects.csv` (1 row of project config) and `data/knowledge_table.csv`
(391-row concept dictionary) — carry no patient rows; they are the dictionary the
room cannot export.

Still untracked in that repo, decided against this session or not yet reviewed:
`room_scale_validation/`, `try-paste-py_pipeline/`, and a modified
`.claude/settings.local.json`.

The rest of this tree (`try-tirp-prediction/`, `stroke_static_baseline/`,
`archive/`, `TAKS/`, this file) is **not** under version control anywhere.

---

## 9. Session history — moved to `HISTORY.md` §D

One dated paragraph per session, newest first. Six sessions so far, 2026-08-08
through 2026-08-29.

## Update protocol

At the end of any session that changes state:

1. Update **§1** (phase, blocking, next command) — the part read first.
2. Add real numbers to **§5**. Numbers beat prose; paste the actual output.
3. Add anything hard-won to **§3**, and any caveat to **§6**.
4. Tick or add **§7** items.
5. Add one dated paragraph to **`HISTORY.md` §D** — what changed and _why_,
   not just what. Newest first.
6. **Prune.** When a §5x section is fully superseded, move it to `HISTORY.md`
   verbatim and leave a one-line pointer here. Same for a run transcription once
   its summary is written. **Never delete** — strike through and annotate in
   place (`~~item~~` + **RESOLVED/DONE/NOT NEEDED** + why), because a conclusion
   with no trace of the doubt behind it cannot be re-examined.
7. **Update `PROJECT_STRUCTURE.md`** whenever a file is added, moved, renamed or
   retired — in the same session, one plain sentence saying what it *does*.

**The three files.** `STATUS.md` = what is true now and what to do next; keep it
under ~450 lines so it stays readable in one pass. `HISTORY.md` = the trail; it
grows without limit and nobody needs it to continue the work.
`PROJECT_STRUCTURE.md` = where everything lives, one sentence per file, no history.

Keep it factual and current. If something here is contradicted by the room,
**the room wins** — fix this file rather than working around it.
