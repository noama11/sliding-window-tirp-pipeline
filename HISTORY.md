# HISTORY — archived detail for `STATUS.md`

**This file is never required to continue the work.** `STATUS.md` carries the
current state; everything here is the trail behind it — superseded results
sections, kept verbatim, and the dated session log.

Read it when you need to audit *why* a past decision was made, not to find out
what to do next. Nothing here is ever deleted; the file only grows.

Kept verbatim on purpose, **including reasoning that later turned out to be
wrong**. A conclusion with no trace of the doubt that produced it cannot be
re-examined.

| Section | What it is |
| --- | --- |
| A. Stage 3 results (2026-08-15) | the two contaminated runs — 0.7947 / 0.6664 |
| B. Run 1 result (2026-08-23) | the `--check` cohort diagnosis; superseded by `STATUS.md` §5d |
| C. `audit.py` full output (2026-08-29) | the transcription behind `STATUS.md` §5d |
| D. Session history | one dated paragraph per session, newest first |

---

## A. Stage 3 results (2026-08-15) — BOTH CONTAMINATED, do not report

Same data, same 16 static + 50 pattern features, 6 prediction windows.
Pooled: train 84,835 rows / 4,392 pos (5.18%); test 21,251 rows / 1,175 pos (5.53%).

| Run                           | Test AUC   | CV val | Brier  | CHA2DS2-VASc |
| ----------------------------- | ---------- | ------ | ------ | ------------ |
| default (dead patients kept)  | **0.7947** | 0.7922 | 0.1889 | **0.7787**   |
| `--alive-at-prediction-start` | **0.6664** | 0.6604 | 0.2221 | **0.6346**   |

SHAP total by feature type:

| Run     | Pattern | Comorbidity | Demographic | NOAC  | Score |
| ------- | ------- | ----------- | ----------- | ----- | ----- |
| default | 0.685   | 0.839       | 0.282       | 0.276 | 0.176 |
| alive   | 0.619   | 0.338       | 0.011       | 0.129 | 0.064 |

`Age` alone:

| Run     | mean\|SHAP\| | dir        | sign_stable |
| ------- | ------------ | ---------- | ----------- |
| default | 0.2809       | **−0.908** | yes         |
| alive   | 0.0094       | −0.037     | **no**      |

Older age appearing strongly _protective_ is the artifact described in §3a. It
does not survive removing patients who were already dead. Neither AUC is
reportable: the first is contaminated, and the second is measured on a cohort
that is still selected by "had a new static record in the window".

**Encouraging, but not yet evidence:** after the alive filter, `Pattern` becomes
the dominant feature type (0.619 vs 0.338). SHAP importance is not predictive
value — only the `--no-patterns` control on an identical cohort answers that, and
it has never been run.

---

---

## B. Run 1 result (2026-08-23) — §3a CONFIRMED, and worse than estimated

`--check --alive-at-prediction-start`. No training performed. Predicted 30-45%;
**measured 62-69%.** The estimate in §7 was too low and is corrected here.

| Window    | ALL matrix | cohort matched | % of ALL | died before pred              | alive cohort | % of ALL  |
| --------- | ---------- | -------------- | -------- | ----------------------------- | ------------ | --------- |
| 2015-2017 | 73,985     | 19,748         | 26.7%    | 7,891 (40.0%)                 | 11,857       | 16.0%     |
| 2016-2018 | 70,646     | 20,056         | 28.4%    | 8,713 (43.4%)                 | 11,343       | 16.1%     |
| 2017-2019 | 66,679     | 19,566         | 29.3%    | 9,328 (47.7%)                 | 10,238       | 15.4%     |
| 2018-2020 | 62,320     | _pending_      | -        | _pending (~54-55% predicted)_ | -            | -         |
| 2019-2021 | 56,643     | 15,656         | 27.6%    | 9,731 (62.2%)                 | **5,925**    | **10.5%** |
| 2020-2022 | 50,610     | 12,060         | 23.8%    | 8,365 (69.4%)                 | **3,695**    | **7.3%**  |

**The model has been training on 7-16% of the mined population**, selected by a
process correlated with dying. 2018-2020 still to be transcribed.

**Read the trend carefully - it is NOT the clean confirmation it looks like.**
40.0 -> 43.4 -> 47.7 -> [?] -> 62.2 -> 69.4 rises monotonically, but the filter is
`dd < pred_start` and **`pred_start` moves later every window**, so each window
counts more of history as dead. A rising line is also what a static pool of
long-dead patients leaking in would produce. The rise is consistent with
death-selection but does not select for it.

Two things here do carry signal:

- **The 40% baseline is the real anomaly.** Community AF two-year mortality is
  ~10-15%. Even the mildest window is ~3x that, which death-selection alone should
  not produce in 2015-2017. That points at patients who died _before_ the
  observation window already sitting in the cohort - i.e. rows dated after death.
- **The late slope is steeper** (+3.4, +4.3 per step early; ~+7.3 per step across
  the last three). Part of that may be genuine COVID excess mortality in 2020-2021.

**The decisive number is still unmeasured: how many of the dead died BEFORE the
observation window started.** ~0 means cohort membership genuinely requires being
alive during observation (mechanism 1, fix is straightforward). Large means the
export carries post-death records and `Date_Ptira` handling must be fixed first.
That is `audit.py`'s `DEAD` section, per window - the split `--check` collapses.

`noALLrow` from the cohort side: 666 (4.1%) and 645 (5.1%) cohort-selected patients
have **no row in the ALL matrix at all**. This does NOT contradict the `noALLrow = 0`
column in §5 - that measured the opposite direction (mined patients -> ALL rows).

`audit.py` drop built 2026-08-23: 10 files, 189.1 KB -> 63.7 KB zip -> 3 chunks.
Note `copy_part.ps1` needs `-Drop .	ry-tirp-prediction\_drop\out\drop`; its default
points at the MINING drop.

**CHA2DS2-VASc reproduced exactly at 0.6346.** `report_chadsvasc` (`:1014`) runs
_before_ the `--check` exit (`:1017`) and is model-free, so this is a genuine
independent recomputation of the 2026-08-15 number, not a carry-over.

### What run 1 does NOT settle  — **ALL RESOLVED 2026-08-29, see `STATUS.md` §5d**

> Kept as written because the reasoning is what motivated `audit.py`. The answer:
> **(A), and the premise below is wrong.** 62–69% is not a two-year rate, it is
> cumulative mortality since 2011 on a cohort of median age 83 — ordinary, not
> implausible. (B) is refuted outright: 0 rows are dated after a death.


62-69% two-year mortality is not a plausible AF-cohort rate. Two stories produce
this identical output and `--check` cannot separate them:

- **(A) death-selection at its extreme** - in a late window most chronic diagnoses
  are already recorded, so the events that still generate a _newly dated_ static row
  are a new comorbidity, a stroke, or death. The 62% -> 69% rise fits this.
- **(B) `Date_Ptira` does not mean what the code assumes** (§6 item 11 - used at
  `:851`, validated nowhere). The filter is `dd < pred_start`, i.e. "died at any
  point before the prediction window", not "died during observation".

**If (B) holds, 0.6346 is no more trustworthy than 0.7947** - the filter would be
removing the wrong people. This is why `audit.py` runs BEFORE the cohort fix, not
after: its `DEATH` section (coverage, date range, rows dated after death) and its
`DEAD` section (died-in-obs vs died-before-pred, per window) are the discriminator.

---

## C. audit.py full output, transcribed (2026-08-29)

```
python audit.py --data-dir ..\..\data_full --limit-patients 5000
```

Backing detail for §5d; the two screenshots are at the end of that section.
Subsample of 5,000 patients, so **rates are valid and counts are not**. The
`ALLmatrix` column is read from the full matrix files and is NOT subsampled, so do
not compare it against `cohort` in this table. Screenshots at the foot of this file.

### DEATH — the discriminator. (B) is dead; (A) is confirmed.

```
DEATH   Date_Ptira: 2,667 patients (53.3% of 5,000) | dates 2011-01-01..2023-01-01
        rows already dead when the observation window OPENED: 0
```

**Zero.** No patient enters any cohort through a row dated after their own death.
`Date_Ptira` is a real, temporally coherent death date, so story **(B) in
"What run 1 does NOT settle" is refuted** and `--alive-at-prediction-start` removes
the people it claims to. The §3a cohort fix is safe to build on.

Two corroborations in the same three numbers:

- `diedObs == deadPre` **exactly** in all six windows (442/442, 496/496, 547/547,
  605/605, 543/543, 438/438). Given `dead_before_obs = 0` this is an identity, not
  an independent finding — but it is the identity that confirms the KE-exclusive
  window arithmetic (§3) leaves no gap between `obs_end` and `pred_start`.
- 53.3% dying across 2011–2023 is a **12-year** figure on a cohort of median age 83.
  That is ordinary. The 62–69% of §B was never a two-year mortality rate; it is
  cumulative mortality since 2011, which is why it rises with the window. The
  implausibility that motivated this run was my arithmetic, not the data.

Caveat kept open: both endpoints of the date range are exactly 1 January
(`2011-01-01`, `2023-01-01`). `END_DATE` is `'2023-01-01'`, so the upper bound is
just the export filter — but the lower bound having the same shape is unexplained.

### COHORT — mechanism 1 CONFIRMED

```
WINDOW     ALLmatrix   cohort    pos   pos%  | diedObs  deadPre  diedOut | alive  pos%
2015-2017     73,985    1,133     69   6.09 |     442      442      126 |   691   9.99
2016-2018     70,646    1,174     80   6.81 |     496      496      148 |   678  11.80
2017-2019     66,679    1,140     69   6.05 |     547      547      141 |   593  11.64
2018-2020     62,320    1,088     51   4.69 |     605      605      110 |   483  10.56
2019-2021     56,643      892     41   4.60 |     543      543       94 |   349  11.75
2020-2022     50,610      657     33   5.02 |     438      438       75 |   219  15.07
TOTAL              -    6,084    343   5.64 |   3,071    3,071      694 | 3,013  11.38
        50.5% of all rows are patients ALREADY DEAD at the start of the outcome year.
        >=20%: the cohort is substantially a mortality cohort. MECHANISM 1 CONFIRMED.
```

**The missing 2018–2020 window is filled: 605/1,088 = 55.6%**, against the ~54–55%
predicted from the trend. The subsample reproduces §B's full-data series closely
(39.0 / 42.2 / 48.0 / **55.6** / 60.9 / 66.7 vs 40.0 / 43.4 / 47.7 / **?** / 62.2 /
69.4), so expect ~55–56% on full data.

The alive share falls smoothly — 61.0, 57.8, 52.0, 44.4, 39.1, 33.3% — with **no
cliff between 2018–2020 and 2019–2021**. The collapse is gradual cohort aging, not
a discrete change between those two windows. That question is closed.

Removing the dead lifts the positive rate from 5.64% to 11.38%: **the label
prevalence the model has been training against was understated by half.**

### COMORB — mechanism 2 CONFIRMED, and it is total

```
COMORB  prevalence, ALIVE (3,013 rows) vs DEAD-before-pred (3,071 rows)
        feature                          alive%    dead%   ratio
        Hypertension                      69.83     0.85    0.01
        Ischemic_Heart_Disease            44.14     0.46    0.01
        Diabetes_Mellitus                 42.75     0.49    0.01
        Congestive_Heart_Failure          38.17     0.52    0.01
        Cancer_diagnosis_not_close        27.25     1.50    0.05
        Demented_Patient                  20.01     0.16    0.01
        CCI                                2.50     0.23    0.09   (mean)
        CHA2DS2_VASc                       4.85     2.70    0.56   (mean)
        median ratio over all 12 flags: 0.01
        <0.50: the dead are systematically comorbidity-free. MECHANISM 2 CONFIRMED.
```

The script's threshold was 0.50. The measured value is **0.01**. Comorbidities are
not attenuated for the dead, they are **erased** — a 99% suppression.

`CHA2DS2_VASc 4.85 alive vs 2.70 dead` is the §3a signature stated as a number.
The dead are **older** (median 85 vs 80) yet score **2.15 points lower**, because
the score is built from the comorbidity flags that were just zeroed. That is the
block of low-scoring label-0 rows which made CHA2DS2-VASc's AUC *fall* from 0.7787
to 0.6346 when they were removed — the arrangement §3a predicted, now measured.

### CLOSURE

```
CLOSURE flags suppressed by the `end >= obs_end` rule, window 2015-2017:
        1,596 of 3,785 true flags (42.2%) are zeroed because the interval closed early
        top: Hypertension 390 | Diabetes_Mellitus 243 | Ischemic_Heart_Disease 240 |
             Congestive_Heart_Failure 215
```

42% across the whole window, ~99% for the dead. `--chronic-persistent` turns it off,
which effectively answers §7 run 2 without running it.

### AGE and RATE — mechanism 1's signature, and a THIRD problem

```
AGE     label=0   n=5,741   p25 75  p50 83  p75 89  p95 96
        label=1   n=343     p25 70  p50 78  p75 85  p95 92
        alive     n=3,013   p25 72  p50 80  p75 86  p95 93
        dead-pre  n=3,071   p25 78  p50 85  p75 91  p95 97

RATE    stroke rate (%) by AGE DECILE - the decisive plot, as numbers
        decile     1     2     3     4     5     6     7     8     9    10
        age       67    72    76    80    83    85    88    90    93   107
        full    9.04  8.72  6.69  7.67  5.51  3.98  4.76  4.37  3.06  1.21
        alive  13.46 14.41 10.71  8.10 11.18 11.05  9.92  8.42  5.83     ?
        %dead   32.9  39.5  37.6  44.6  44.4  50.9  57.4  60.5  63.6  79.3
        youngest3 -> oldest3:   full 8.15 -> 2.88      alive 12.86 -> 8.43
        gradient (oldest3 - youngest3):  full -5.27 pp   alive -4.43 pp
```

The script printed **no verdict line** after the gradient. All three of its branches
require `g_alive >= 0`. Both gradients are negative, so none fired. That silence is
itself the finding.

**The alive-only cohort still has stroke rate falling with age** — 13.46% at age 67
down to 5.83% at 93. Removing the dead lifts the whole curve (8.15→2.88 becomes
12.86→8.43) but attenuates the slope by only 16%. Age is the strongest term in
CHA2DS2-VASc; a negative age gradient among survivors is still biologically backwards.

**So the §3a cohort fix, on its own, will not produce a defensible model.**
Mechanisms 1 and 2 are real and confirmed, but they are not the whole story.

Decile 10's `alive` cell did not render in the screenshot. `%dead` there is 79.3%,
the highest, and it is the decile where the inversion is most extreme — **read the
exact value from `output\audit\stroke_rate_by_age_decile.csv` before using this
table anywhere.**

### The residual inversion — leading hypothesis, not yet tested

`--alive-at-prediction-start` removes `death < pred_start`. It does **not** remove
patients who die *during* the outcome year. Per the COHORT table `diedOut` totals
**694 of the 3,013 alive rows — 23%** — and they skew old. A patient who dies in
March has ~3 months of exposure in which to be observed having a stroke and is
labelled 0 for the other nine. Exposure therefore shortens with age, exactly where
the observed rate falls.

That is a textbook competing-risk / partial-follow-up artifact, and it predicts the
observed sign and shape. **It is a hypothesis; nothing measured here tests it.** The
test is a third `RATE` row restricted to patients alive at outcome-year *end* —
§7b item 8. If that row slopes up, the residual inversion is explained and the fix
is a follow-up requirement rather than a modelling change.

Do not assume it. Two rival explanations fit the numbers equally well so far:
loss-to-follow-up in the very old (disenrollment, transfer to long-term care), which
`Date_Ptira` cannot see; and under-ascertainment — a stroke in a 95-year-old being
recorded clinically or as a death rather than as an `Ischemic_Stroke` row.

### Three open items closed for free

```
MISSING NOAC_Quality_Score 49.4% (0:50.1 1:37.6)
        constant features (will be dropped): PVD
SEX     values: 2=2,582 1=2,418
        Birth_Year==1 sentinels: 0 rows.
NOAC    patients with NO record at all: 2,327 of 5,000 (46.5%) -> all coded On_Treatment=0
```

1. **The absent comorbidity is `PVD`** (peripheral vascular disease) — the §7c open
   item. All-zero, will be dropped, contributes nothing to CCI or to SHAP.
2. **The `'1'` sentinel is not present in this export.** `Birth_Year==1` is 0 rows,
   so the blank-Value corruption of §6 item 4 never fired here. **§7b item 6 is not
   needed** — one less rebuild pass. Sex splits 2,582/2,418, a normal ratio.
3. **`NOAC_Quality_Score` is differentially missing by class**: 50.1% for label 0
   against 37.6% for label 1, a 12.5 pp gap. Merely *having* a NOAC record is
   correlated with the outcome, so whatever value is imputed carries label
   information. New caveat — recorded as §6 item 15.

---

## D. Session history

**2026-12-26 — `run_all_steps.py` accepted in the room.** `k7y3_rerun` reproduced
the manual STRICT run (0.7639 / 0.7621 / +0.0018 [−0.0030, +0.0065]) in 1 h 52 min,
reusing the mining. Patient lists hash-identical, so no fold was mined again.

**2026-12-25 — cutoff design finished: run B and the A/B/C compare.** Raw counts
0.7539, +0.0056 [+0.0027, +0.0086] over static. Normalised vs raw: +0.0009
[−0.0004, +0.0022], no proven effect. The pattern gain is real but small in the
cutoff design, and does not come from the normalisation.

**2026-12-25 — resume bug in `run_all_steps.py` found and fixed.** Repeated the
host test in a cloud container and added the real miner on synthetic labs, which
`fake_miner_cli.py` cannot replace: it has no shared workspace. A fold killed
before its data prep left the previous fold's data in `workspace\run_data`, and
every rerun with `--resume` was refused. The driver now retries once without
`--resume` on that message only. Resumed output is identical to an uninterrupted
run (13/13 `results.csv`, stroke and mortality). Run B started in the room.

**2026-12-25 — mortality in the STRICT design (`config_death.yaml`).** Same window
and flags, outcome `Date_Ptira` 2020–22. Two non-config parts found: the
prior-stroke feature is read from `target_event` (host test: 0 prior strokes with
death as target, 218 after the fix), so `make_outcome_script.py` writes the copy
`run_single_window_outcome.py` with that one block reading `prior_event`; the
stroke config through it gives byte-identical predictions. And the miner labels
YES itself from `raw_events.csv` with config.json's `EVENT_CONCEPT`, so it needs
`--label mortality`, which also switches to the 27 mortality concepts and
`MORTALITY_` folders: ALL must be mined again. `run_all_steps.py` got
`strict_script`, `miner_flags`, `--stop-after`. Host-tested end to end on the
fixture with added 2020–22 deaths. Not yet in the room.

**2026-12-21 — one command for the STRICT workflow (`run_all_steps.py`).**
Rebuilt the room sequence from the 12-14 → 12-19 transcript. STATUS §5k was
accurate except for the 12-05 death, which was RAM, not a closed window. Wrote
`scripts/run_all_steps.py`: it calls the unchanged scripts as subprocesses with
paths taken from its own location (no drive letters), checks each step (exit
code, end line, files, manifest digest = list digest), writes a `.done` marker,
and on a rerun skips finished steps and passes `--resume` only to the cut mining
job. `workspace\run_data\{ALL,YES,NO}` is shared by every mining job, which is
why `--resume` must never go to any other job. A lock in `workspace\` blocks a
second run. Host-tested on the fixture with `fake_miner_cli.py`, including a hard
`taskkill /T` mid-fold and a failed miner. Two bugs found and fixed: the lock
could not be deleted while open (Windows), and the config was compared as raw
text (now as parsed YAML, so comments may change). Not yet in the room.

**2026-12-14 → 2026-12-19 — STRICT experiment steps 2–4 run in the room.** Patient
lists written (54,246 patients, 4,076 stroke; dev 37,972 / test 16,274). YES/NO
mining for the 6 lists took three tries: try 1 died on 12-14 a minute after start,
try 2 (12-18) finished folds 1–5 and died in y3dev's NO Mediator at 22:54, and
`--resume` finished y3dev on 12-19 on a stronger room computer. None of the deaths
left a traceback; the likely cause is the job's window/session ending. Models: test
AUC 0.7639 with patterns vs 0.7621 without (CV 0.7609 vs 0.7615), so patterns add
about nothing here too. `compare_runs.py` pasted into the room for step 5. Two room
facts learned and now in `STATUS.md` §5k: drive letters from `pushd` (and `Z:`)
are not stable, so saved commands use UNC paths; and one paste carries ~6,000
characters. Full command table, files and logs: `STATUS.md` §5k.
Step 5 the same day: `compare_runs.py` gives +0.0018, 95% CI [−0.0030, +0.0065],
p = 0.48 — the interval includes zero, so the STRICT design is a null result for
the patterns. CHA2DS2-VASc 0.7052 on the same 16,274 test patients.
Also 2026-12-19: the cutoff design finally got its CI (`compare_AC.log`): run C vs A
+0.0064, 95% CI [+0.0033, +0.0096], p = 0.0005 — a real but small gain. The strict
CI [−0.0030, +0.0065] still contains it, so the designs agree within noise.

**2026-12-12 — ALL mining made to fit in 32 GB (`lowmem_mining.py`).** The 2nd
K=7 ALL run died silently in the Mediator; the engine loads all 120.9M rows
(~372 bytes each on synthetic rows = ~45 GB). KarmaLego also kept every patient's
instances in RAM, so both now work in batches of 1,000 patients on disk. Support is
counted per batch, summed, and thresholded once over all patients. Checked old vs
new on the sample cloned to 150 patients: `results.csv` byte-identical in ALL, YES
and NO legs (patterns up to level 5), for batch sizes 8 to 1000 and 1 to 4 workers, after
a killed run + `--resume`, and with n_filt != n_all. `abstractions.csv` has the same
rows in a different patient order. 2,000 patients at room density: 0.57 GB peak per
process, ~3 min per Mediator batch.

**2026-12-11 — one repo for the whole research room.** The git root moved up
from `sliding-window-tirp-pipeline/` to `research room/` (`.git` moved, no file
moved on disk, the pipeline's history kept as renames). `try-tirp-prediction/`,
`exp_single_window_strict_k7y3/`, `stroke_static_baseline/`, `TAKS/` and the docs
were committed for the first time. `master` was fast-forwarded to this state and
the `research-room-bundle` branch deleted; tag `room-mining-v1` marks the commit
whose bundle mined the room. A root `.gitignore` keeps out `archive/` (except its
README), `personal.md`, generated drop bundles and all room-only data/output.
Backup of the pre-move repo: `..\sliding-window-backup-2026-12-11.bundle`.

**2026-09-12 — a second design: one fixed (k, y) window, separated by
PATIENT.** Built `try-tirp-prediction/try-single-window/` for the experiment in
`personal.md`: every patient gets ONE observation window and ONE outcome window,
and the guard against leakage is a 70/30 patient split with 5-fold CV inside the
70% and pattern discovery re-run in every fold, instead of the 2015 calendar
cutoff. Results and the run order are in `STATUS.md` §5j.

The user's first question was the right one: why any new code at all, rather than
just changing `K` and cancelling `STEP`? A config change does produce a single
window — `K: 7, START_YEAR: 2013, END_DATE: '2023-01-01'` yields exactly
`2013-2020` and the loop breaks before `STEP` ever fires. But three things are
hard-coded and none of them are config: (1) `build_features` takes both
`pred_start` and `pred_end` from `window.outcome_year` (`:314-315`), so `Y: 3`
would label on 2020 alone and turn every 2021 and 2022 stroke into a negative,
silently; (2) `convert_and_match` gives a window exactly one role, so one window
cannot be both discovery and prediction; (3) `run_discovery` freezes its patterns
once, before training, with no notion of a patient subset, and `run_cv` then
trains five folds on a fixed 50-column feature set. Item 3 IS the experiment.
Items 1 and 2 were worked around rather than patched — the label is
recomputed with `has_event_in_window`'s own rule and both counts printed, and the
role machinery is skipped by reading the three mining legs straight from the tree
via the existing `Window.leg_dir`. Net effect: **no shared file was edited**, so
runs A / B / C stay reproducible and the twice-patched 1,224-line
`predict_with_patterns.py` never has to be re-pasted into the room.

Changed the window years before writing any code. The brief asked for observation
2015—2021 and prediction 2022—2024, which this export cannot
label: stroke ascertainment stops after 2022 (2022: 1,908, **2023: 6**, no 2024),
so two of the three outcome years would have turned real strokes into negatives
and a y=3 window would have been a y=1 window wearing a 3-year label. Shifting
back two years keeps `k=7, y=3` exactly and gives all three outcome years real
data (6,991 events). The driver now prints positives per outcome year and warns
on any year contributing zero, so the mistake cannot come back quietly.

Verified on a synthetic fixture before anything was shipped, the `audit.py`
method. The decisive check: `build_features` reported **635** positives for 2020
alone against the relabel's **1,664** over 2020—2022 — i.e. the
exact bug a config-only change would have shipped, made visible. Both planted
patterns were selected by all five folds and ranked 1—2 in the final
model; test AUC 0.6956 with patterns against 0.6288 for `--no-patterns` on the
identical cohort, CI +0.0427 to +0.0941. On a `--no-signal` fixture discovery
returned **zero** FDR-significant patterns and the run halted rather than
inventing any, which is a better null than a near-chance AUC would have been.
One noise pattern did reach a single fold, which is why
`fold_pattern_stability.csv` exists.

Two of §6's caveats stop applying in this design, for free: early stopping now
uses patients held out of the training set rather than the validation fold it
then scores (item 8), and the F1 threshold comes from out-of-fold development
predictions rather than the test set (item 2). The §5i pooling correction also
becomes moot — one row per patient, so `compare_runs.py` reports 1.0
rows/patient and the patient-clustered bootstrap coincides with the naive one.

Wasted a little time installing xgboost/shap on the host to exercise the SHAP
path; the user pointed out runs A and C had already proved it in the room. The
host's xgboost 3.2 is in any case incompatible with shap's TreeExplainer
(`base_score` serialised as `'[5E-1]'`); the room pins 2.0.3 / 0.48.0.

**Blocking:** the `2013-2020` window has never been mined — every
existing window is K=2. §5j step 1 has the config and the two commands, and the
one decision that cannot be revisited later: `--keep-abstractions` on the ALL
leg, without which there is no correct P3 denominator for this window short of
re-mining.

**2026-08-31 (later) — run A, and the thesis subtraction.**
Static only on the identical cohort: **0.7483**, against run C's 0.7547 and a
CHA2DS2-VASc bar of 0.7010. So the **static model carries +0.0473 of the +0.0537
total lift — 88% — and the 50 TIRP patterns add +0.0064**. Full numbers §5i.

Wrote `compare_runs.py` rather than reporting the delta, because +0.0064 is noise
until it has an interval and there is a specific trap in getting that interval
right: the test set holds 65,163 rows but only 13,841 patients, ~4.7 correlated
rows each. A DeLong test or a row-resampling bootstrap would claim 4.7× more
information than exists and return an interval about half the true width — which
is precisely how a noise-level difference gets published as significant. The script
resamples patients, keeps each patient's rows together, is paired, prints the naive
row-level interval beside the correct one so the error size is visible, and asserts
identical rows and labels across runs before comparing.

Rehearsed it twice. The first fixture drew independent rows within patient, so
clustering could not matter and the check was vacuous — rebuilt it with the signal
constant within patient, where the patient-level CI came out 1.24× wider.

Wrote both possible conclusions into §5i **before** computing the interval, so
neither can be rationalised afterwards. A null here would be a genuine result: this
project's own history is the argument, since the original 0.7947 looked like a
triumph for TIRP mining and was an artifact of a cohort that recruited patients by
dying.

**2026-08-31 — run C: the first clean result in the project.**
Static + 50 TIRP patterns on the fixed cohort with the corrected P3 denominator.
**Test AUC 0.7547** against a CHA2DS2-VASc bar of 0.7010, CV val 0.7529 (within
0.002 of test). Full numbers, SHAP tables and the caveats in `STATUS.md` §5h.

The result that matters more than the AUC: **`Age` is back to a positive SHAP
direction** (0.1000). The run that opened this investigation had it at 0.281 with
direction −0.908 — older age strongly *protective* — and the alive-filter had
flattened it to 0.009 / −0.037, i.e. no signal. Nothing was ever done to Age
directly. It came back once the cohort stopped recruiting people by dying (§5g)
and the P3 denominator stopped being zero. That is the strongest available
evidence that the §3a diagnosis was correct rather than merely plausible.
`NOAC_Quality_Score` also carries the right sign (negative, 0.0921).

Deliberately did NOT write this up as a result about TIRP mining. The 23.1% pattern
share of total SHAP shows the model *uses* the patterns; it says nothing about
whether it is better for having them — a model handed noise columns still assigns
them SHAP. Only run A on the identical cohort answers that, and it was still
running. Recorded the constraint explicitly in §5h so the number cannot be quoted
out of context later.

One worry logged for run B: five of the six top TIRPs are `X Normal contains
Y Normal`, which partly encodes *having both labs drawn in the same window* —
utilisation rather than physiology. That is exactly the confound P3 divides out,
which is why fixing P3 (§5g) rather than switching it off turned out to matter for
the interpretation and not just the arithmetic.

**2026-08-29 (fourth) — the §3a cohort fix landed, and it works.**
Applied `patch_cohort.py` in the room and ran `--check --cohort-from-matrix`. The
positive rate fell from **10.73% to 3.51%** on the test set, into the AF literature
band, and the share of the cohort already dead when the outcome year opens fell
from **50.5% to 14–17%**. Both were the predictions written down in §1 before the
run, which is the strongest evidence available offline that the diagnosis in §3a
was right. Cohort grew 106,086 → 380,883 patient-windows. CHA2DS2-VASc alone now
scores **0.7040** on this cohort — a harder bar than the 0.6346 measured on the
broken one, because the score is built from the comorbidity flags the old cohort
was blanking.

The fix immediately exposed the P3 problem §6 item 9 had predicted: 70–76% of
patients have `__event_count = 0`, so `K_smooth` (the train median) is 0 and all 50
pattern columns divide by zero. The cause is that `__event_count` counts rows in the
slim static export, while the cohort now comes from the mined event stream — the old
cohort hid it by selecting on exactly that condition. Decided to turn P3 **off**
rather than pick a positive `K_smooth`: a constant would leave 70% of patients
untouched and scale down only the 30% who do have a static row in the window, who
are disproportionately the sick. That is a distortion dressed as a normalisation.
The proper denominator is a per-patient event count from the mining stage; it needs
an export and a transfer, and is not worth blocking on.

Also checked, and did NOT flag: pooling rose from 1.2 to ~4.9 rows per patient, so I
went to look at `run_cv:496` expecting row-level folds. It splits the *patients*
array and selects with `isin()`, with an assert. Properly grouped, no new leakage.
It does make §7 run 5 a more informative sensitivity than before.

**2026-08-29 (third) — the third problem dissolved; the §3a fix written.**
Ran `rate_followup.py` on the subsample, then on full data. Two results, and the
second is the one that mattered.

The residual age inversion was **mostly subsample noise**: −4.43 pp on 5,000
patients became −1.39 pp on 106,086, and the `alive` curve turned out to be flat
(deciles 1–8 all within 10.40–11.22) with a mild dip above 90. The tail deciles in
the subsample had held single-digit event counts — decile 10 was one stroke in 52
survivors — so `oldest3 − youngest3` was being set by its two noisiest bins. That
was a flaw in how I wrote the test. Recorded in §5f of `STATUS.md`, and the "third
problem" is downgraded from blocker to a stated limitation.

**The proposed fix turned out to be wrong, which is the real value of the run.**
Requiring survival to outcome-year end made the gradient worse, −1.39 → −2.66,
because patients who die during the outcome year have a 1.55× higher stroke rate
than survivors (14.77% vs 9.53%) — stroke kills. The filter removes cases. Had it
been implemented on the strength of the subsample it would have been a silent
methodological error in the thesis. Added to §3 so it is not re-derived.

Then wrote the §3a cohort fix as `patch_cohort.py`: an opt-in
`--cohort-from-matrix` flag, applied by patch rather than by re-pasting a
1,000-line file. Anchors asserted exactly once each, backup to `.pre3a`, syntax
check before writing, refuses to run twice, `--revert` available. Verified on the
host; the diff is four hunks. **Not yet run in the room.** The P3 denominator
(§6 item 9) was deliberately left out of it — the patch only *prints* how many
patients now carry `__event_count = 0`, so the size of that question is visible
before anyone decides it.

**2026-08-29 (later) — the follow-up test built; this file created.**
Wrote `rate_followup.py` (213 lines) rather than editing `audit.py`: it imports
`audit` and calls its `build_all`, so the cohort is identical to the audit run by
construction, and nothing that already works is touched. It adds one row —
patients alive at outcome-year *end* — to test whether partial follow-up explains
the residual age inversion. Built, not yet run; it is the next action in
`STATUS.md` §1.

Also split `STATUS.md`, which had reached **1,025 lines** with 35% of it spent on a
single diagnostic question. The update protocol was append-only and had no pruning
step, so growth was unbounded and the "read this first" file was no longer
readable first. `STATUS.md` is now 614 lines (current state, target <450 as §5d
ages out); this file took §5b, §5c, §5e and the session log, verbatim, with
pointers left behind. **Nothing was deleted** — total content grew slightly.
Protocol step 6 now encodes the rule: move superseded sections here, never delete,
strike through and annotate in place.

**2026-08-29 — `audit.py` ran. Two questions closed, a third opened.**
Transferred as a **single manual paste of the whole file** rather than the 3-chunk
base64 drop the pipeline was built for. That worked because `audit.py` is pure
ASCII, 529 lines / 24 KB, and imports only `common` and `predict_with_patterns`,
both already in the room. Worth remembering: for one self-contained ASCII file with
no new dependencies, a direct paste beats building a drop. The drop route is still
required for anything multi-file or binary. Ran with `--limit-patients 5000`, so
rates are valid and counts are not; the full run was not needed to answer anything.

**The decisive line was `rows already dead when the observation window OPENED: 0`.**
Story (B) — that `Date_Ptira` might not be a death date — is refuted, so the
alive-filter removes the people it claims to, §6 item 11 is resolved, and the §3a
cohort fix is safe to build on. Both mechanisms confirmed, mechanism 2 far harder
than the script's own threshold: median alive-vs-dead comorbidity ratio **0.01**
against a 0.50 trigger. The dead are not comorbidity-*poor*, they are
comorbidity-*blank*, which is exactly what makes `CHA2DS2_VASc` read 2.70 for them
against 4.85 for survivors despite their being five years older — the §3a signature
as a measured number.

The 62–69% that motivated this whole run turned out to be **my arithmetic error, not
a data problem**: it is cumulative mortality since 2011, not a two-year rate, which
is why it rises with the window. It is entirely ordinary for a cohort of median age
83 over twelve years. The run was still worth doing — it is what established that.

**The genuinely new finding is that the age inversion survives the alive-filter.**
Gradient `-5.27 pp` full, `-4.43 pp` alive: removing the dead lifts the curve but
attenuates the slope by only 16%. `audit.py` printed no verdict there, because all
three of its branches assume the alive gradient goes positive. That silence is the
result. **The §3a cohort fix will therefore not, on its own, produce a defensible
model** — a conclusion this file previously implied it would, and which is now
corrected in §1 and §5d.

Leading hypothesis, explicitly untested: 694 of the 3,013 "alive" rows (23%) die
*during* the outcome year, they skew old, and partial exposure cannot produce an
observed stroke. §7b item 8 is the ~3-line test. Two rival explanations are recorded
alongside it — loss-to-follow-up and under-ascertainment in the very old — because
either would fit the numbers so far, and one of them would be a limitation to write
up rather than a bug to fix.

Closed for free: the absent comorbidity is **`PVD`** (§7c); the `'1'` sentinel is
**not present** in this export (`Birth_Year==1` = 0 rows), so §7b item 6 is dropped;
§7 run 2 is answered without running it (the closure rule zeroes 42.2% of flags
overall). One new caveat: `NOAC_Quality_Score` is differentially missing by class,
50.1% vs 37.6% (§6 item 15). Also settled the open question from last session — the
alive-share collapse across windows is smooth, with no cliff between 2018–2020 and
2019–2021.

One number still to read off disk before this table is used anywhere: decile 10's
`alive` stroke rate did not render in the screenshot. It is in
`output\audit\stroke_rate_by_age_decile.csv`, and it is the decile where the
inversion is most extreme.

**2026-08-23 - run 1 executed; §3a confirmed, magnitude underestimated.** The free
in-room check returned 62.2% / 69.4% dead-before-prediction for the last two windows
against a predicted 30-45%. Full numbers and the derived "training on 7-10% of the
mined population" figure are in §B. Run 1 is ticked in §7.

The size of the number opened a second question rather than closing the matter:
62-69% two-year mortality is not a plausible AF rate, and `--check` cannot separate
extreme death-selection from `Date_Ptira` simply being miscoded (§6 item 11). Since
the alive-filter and the proposed cohort fix both depend on that field being a real
death date, **`audit.py` goes in before the cohort source changes** - reversing no
decision, but ordering them so the fix is not built on an unvalidated column.

Also confirmed that `--check` genuinely recomputes CHA2DS2-VASc (model-free, printed
at `:1014`, before the exit at `:1017`), so 0.6346 matching 2026-08-15 is real
corroboration.

**2026-08-20 (later) — the mining bundle is now on GitHub.** Pushed
`pipeline2_py39_selfcontained/` to `origin/research-room-bundle` (`668d979..313d418`),
426 files / +71,520 lines: the pyengine (mediator + KarmaLego + TAK parser), both
paste routes, the phase notes, `tak_2700.json`, the 376 TAK entity XMLs, and the two
reference CSVs. Until now the bundle that actually mined the room's patterns existed
only on this laptop and inside the room — a single disk failure from unreproducible.

Audited what would be committed _before_ staging, because the branch is published:
the folder's own `.gitignore` already excluded `workspace/`, so no patient row was
ever staged. Decoded the manifest behind the `_transfer/out/drop/*.b64` chunks to
confirm the same — they carry source, docs and the dictionary only. Added
`_transfer/out/` to that `.gitignore` (it was generated output being tracked, unlike
`_paste/out/` which was already ignored); the 6 chunks rebuild with
`python _transfer/make_drop.py`. Ignore rules and repo layout recorded in §8.

No code, data, results or research state changed — §1 and the §7 run set stand
exactly as they were.

**2026-08-20 — housekeeping, no code or results changed.** Reorganised the host
tree: five superseded folders (`pipeline_package/`, `csv_mode/`, `python_mode/`,
`vdi_stroke/`, `vdi_stroke_v2/`) moved into `archive/`, which carries a `README.md`
explaining why each was retired. ~722 MB left the active tree; nothing was deleted.
`TAKS/` stayed live as the provenance for `tak_2700.json`.

Also corrected `RESEARCH_ROOM.md`, which still declared `python_mode/` the current
mining approach and `vdi_stroke_v2/` the recommended predictor — both untrue since
early August, and both a real trap for anyone picking this up cold. It now carries a
superseded-in-part banner pointing here, a directory tree matching reality, and
`sliding-window-tirp-pipeline/pipeline2_py39_selfcontained/` named as the bundle
that actually mined the room's patterns.

**2026-08-15 — stage 3 ran, and the cohort turned out to be broken.** The room's
`predict_with_patterns.py` had diverged (a hand-edit); re-pasted `common.py`,
`precheck.py`, `predict_with_patterns.py` directly and verified by line count.
Two full runs completed — the first ever execution of the XGBoost/SHAP paths.

The default run gave Test AUC 0.7947 with `Age` at `dir = −0.908`: older age
strongly _protective_. Adding `--alive-at-prediction-start` dropped it to 0.6664
and Age's importance to ~0 with an unstable sign. The user correctly read this as
competing-mortality contamination.

Code review found the level below: **the cohort is defined from the slim static
export, so a patient who dies during the observation window is recruited into the
cohort by dying** — and the interval-closure rule in `extract_comorbidities` then
zeroes all 12 of their comorbidities. §3a has the full argument, including why
CHA2DS2-VASc _falling_ when the dead are removed is the signature that proves it,
and the literature check (0.60–0.65) that says 0.6346 is the real regime and
0.7787 was the artifact. Neither AUC is reportable.

Eight further issues recorded in §6 (items 6–14), of which the unfair
CHA2DS2-VASc comparator and the uninterpretable Brier would each have changed how
a result was written up. Corrected two things this file previously got wrong: the
model's cohort is **not** the ALL matrix (§5), and the `sex` sentinel is **not**
irrecoverable (§6 item 4). No code changed this session — diagnosis first, by the
user's instruction.

Then built **`audit.py`** (§7b item 5) and rehearsed it against a synthetic
fixture constructed to contain the artifact — true age effect positive, deaths
recruiting into the cohort, comorbidity intervals closing at death. The audit
correctly recovered all three. Two bugs found in that rehearsal: literal `%%`
leaking into printed headers, and an age-gradient verdict that only fired on a
full inversion. The artifact usually only _flattens_ the gradient, which is why
the check now reports the gradient ratio and fires at 40% attenuation.
Also corrected a host/room divergence in `config.yaml` (§8). Run set in §7,
remaining proposed changes in §7b.

**2026-08-14 — the room run.** Static data rebuilt (5,000 → 88,547 patients).
Provenance 100%. `END_DATE` tightened to censor 2021-2023. Discovery froze 449
patterns; reconciliation kept 50 of the 335 common to all 6 windows. Stopped
before training.
Fixed this session: `Path.resolve()` → `os.path.abspath`; 30 non-ASCII chars
removed + a build-time guard; `--census`/`--skip-qa` no longer require the
abstraction export; the `PROVEN` gate was measuring the wrong direction (a capped
sample against the full static count could never exceed 33.9%) — now measures
mined→static at a 90% threshold.

**2026-08-08 — the package.** Built `try-tirp-prediction/` (stages 0–3) on
`predict_standalone.py`. Established the `KE`-exclusive off-by-one, that
`vdi_stroke_v2` has no cutoff, and that `--cohort all` re-mines. Verified
end-to-end on a synthetic fixture.

---

