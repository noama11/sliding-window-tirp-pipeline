# Results - the numbers to quote

Copied from `../STATUS.md` (section given each time). If the two differ, check the room file.
Newest results go at the bottom of the log in section 5.

## 1. Main experiment: strict design (one window per patient)

Observe 2013-2019, predict a first or repeated ischemic stroke in 2020-2022. Pattern mining and
selection used training patients only. Source: `STATUS.md` 5k.

| Model | Test AUC | Cross-validation AUC |
| --- | --- | --- |
| CHA2DS2-VASc | 0.7052 | |
| Static features | 0.7621 | 0.7615 +/- 0.0051 |
| Static + 50 patterns | 0.7639 | 0.7609 +/- 0.0066 |

**Patterns vs static: +0.0018, 95% CI [-0.0030, +0.0065], p = 0.48: no proven gain.**
Paired bootstrap over 16,274 test patients, 2,000 repeats, seed 42.
Repeated in full on 2026-12-26 (`k7y3_rerun`): the same result at the printed precision.

## 2. Earlier experiment: cutoff design (many windows per patient)

Test set: 65,163 rows from 13,841 patients. Bootstrap over patients. Source: `STATUS.md` 1, 5h, 5i.

| Model | Test AUC | Cross-validation AUC | vs static, 95% CI |
| --- | --- | --- | --- |
| CHA2DS2-VASc | 0.7010 | | -0.0473 (no CI recorded) |
| A: static | 0.7483 | 0.7422 | |
| B: static + pattern counts | 0.7539 | 0.7529 +/- 0.0041 | +0.0056 [+0.0027, +0.0086] |
| C: static + patterns divided by event count | 0.7547 | 0.7529 | +0.0064 [+0.0033, +0.0096], p = 0.0005 |

C vs B: +0.0009 [-0.0004, +0.0022], no proven difference.

**Do not quote the +0.0056 / +0.0064 as clean evidence.** Found by reading the code, 2026-12-26: patterns
were discovered with patients of the test set included, and the "no stroke" group was defined as no stroke
in the whole export, 2015-2022 included. Run A (no patterns) is not affected.

## 3. SHAP, cutoff design, run C (`STATUS.md` 5h, plot: `../image-2.png`)

| Feature type | Total mean abs SHAP | Share |
| --- | --- | --- |
| Comorbidity | 0.694 | 50.2% |
| 50 patterns | 0.319 | 23.1% |
| Score | 0.156 | 11.3% |
| NOAC | 0.114 | 8.2% |
| Demographic | 0.100 | 7.2% |

Top features: prior ischemic stroke 0.3575, hypertension 0.2428, CCI 0.1555, age 0.1000,
NOAC quality score 0.0921 (lowers risk), diabetes 0.0302. Top patterns and the rest: `STATUS.md` 5h.
SHAP shows what the model uses, not that it predicts better.

Run B: patterns 0.296 of 1.392 (21%). Strict design: **not copied from the room yet.**

## 4. Checks A and B (`run_checks_ab.py`)

Ran 2026-12-26 16:42-16:59 (17 min), 122,828,108 raw rows. Development patients only, test set not opened.
Screenshots: `inbox/2026-12-26_checks_AB_*.png`. Room: `runs\checks_ab\`.

**Status: confirmed on the development patients; not yet on the test set.** The control line (static model against
the earlier run) first showed a difference of 0.476061. Explained the same day in the room: fewer than 10 patients had a
stroke during 31 December 2019, which counts as a prior stroke here but not in the earlier script (it stops at
00:00 that day). Those patients differ by up to 0.476, all others by at most 0.038 (median 0.0012), and the AUC is
0.7615 before and 0.7617 now (seed 42). The new rule is the correct one. No effect on the conclusions.

### A. Mean AUC over 5 folds, 5 seeds

| Model | All: 37,972 patients, 2,853 strokes | No earlier stroke: 32,277 patients, 1,288 strokes |
| --- | --- | --- |
| CHA2DS2-VASc, as before | 0.6983 +/- 0.0091 | 0.6022 +/- 0.0197 |
| CHA2DS2-VASc, full stroke history | 0.7073 +/- 0.0083 | 0.6022 +/- 0.0197 |
| 1 static (17 features) | 0.7633 +/- 0.0038 | 0.6359 +/- 0.0103 |
| 2 static + simple (102) | **0.7913 +/- 0.0106** | **0.6641 +/- 0.0176** |
| 3 static + simple + 50 patterns | 0.7909 +/- 0.0104 | 0.6637 +/- 0.0179 |

| Comparison | All | No earlier stroke |
| --- | --- | --- |
| Simple features (2 - 1) | **+0.0280 [+0.0221, +0.0334]**, 5/5 folds | **+0.0282 [+0.0176, +0.0389]**, 5/5 folds |
| Patterns (3 - 2) | -0.0004 [-0.0016, +0.0009], 1/5 folds | -0.0004 [-0.0034, +0.0025], 3/5 folds |

Top features of model 3, share of gain (not SHAP): prior ischemic stroke 12.6%, time since stroke 7.4%, number of stroke
days 4.6%, CCI 2.0%, NOAC on treatment 1.6%, hypertension 1.5%, NOAC quality score 1.2%, age 1.0%, ischemic heart
disease 0.9%, last HbA1c 0.9%, number of glucose tests 0.9%, drug cover in the last year 0.9%, mean systolic BP 0.8%,
mean HbA1c 0.8%, days since last blood thinner 0.8%.

**Caution:** 1,565 of the 2,853 strokes (55%) are in the 5,695 patients with an earlier stroke (27% of them have a new
one, against 4.0% of the others). Some may be the old stroke coded again. The "no earlier stroke" column is the safer one.

### B. Before a first recorded stroke

2,202 first strokes 2014-2019 against 6,604 matched controls. **TIMING** = higher than controls (FDR 5%) and the
rise from one year earlier is larger than in controls. **always** = higher, but no proven extra rise.

| Signal | Months before | Cases % | Controls % | OR [95% CI] | Change, points | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| Blood thinner: 30+ days without supply | 0-3 | 26.1 | 14.8 | 2.00 [1.64, 2.45] | +8.0 | **TIMING** |
| same | 3-6 | 25.1 | 17.6 | 1.57 [1.29, 1.91] | -1.0 | always |
| same | 6-12 | 31.3 | 23.3 | 1.52 [1.26, 1.83] | +2.7 | always |
| Tests: twice the usual rate | 0-3 | 27.7 | 21.0 | 1.44 [1.28, 1.62] | +5.8 | **TIMING** |
| same | 3-6 | 25.7 | 22.4 | 1.20 [1.07, 1.35] | +1.7 | always |
| same | 6-12 | 16.8 | 13.8 | 1.26 [1.10, 1.45] | +3.4 | **TIMING** |
| Glucose: mean 180+ | 0-3 | 12.0 | 6.5 | 1.91 [1.42, 2.57] | +3.3 | always |
| same | 3-6 | 11.3 | 5.7 | 2.25 [1.61, 3.14] | +4.4 | always |
| same | 6-12 | 9.6 | 5.1 | 1.95 [1.54, 2.47] | +2.3 | **TIMING** |
| Weight fell by 5%+ | 0-3 | 16.5 | 8.9 | 1.86 [1.23, 2.81] | +8.2 | always |
| same | 3-6 | 15.0 | 12.4 | 1.29 [0.88, 1.87] | +8.3 | - |
| same | 6-12 | 15.6 | 11.8 | 1.35 [1.07, 1.71] | +5.4 | **TIMING** |
| eGFR fell by 20%+ | 0-3 | 11.3 | 6.1 | 1.88 [1.30, 2.72] | +0.5 | always |
| same | 3-6 | 12.5 | 7.6 | 1.68 [1.18, 2.39] | -0.3 | always |
| same | 6-12 | 10.7 | 6.9 | 1.66 [1.29, 2.13] | +2.5 | always |
| Hemoglobin fell by 1.5+ | 6-12 | 13.9 | 6.5 | 2.39 [1.58, 3.62] | -2.7 | always |

No proven signal: drug change, lower NOAC dose (OR 3.67 and 2.87, few patients), INR below 2, hemoglobin at 0-6 months,
systolic BP (high or rising), HbA1c, heart rate, white cells. Full numbers: the screenshots and `B_signals.csv`.
Associations only. A signal at 0-3 months can also be a stroke that was recorded late. Do not quote the HbA1c
change of +100.0 points: only a handful of patients can be judged in both years.

## 5. Log: what arrived, and when

| Date | What | Copied to |
| --- | --- | --- |
| 2026-12-26 | Folder created; sections 1-3 filled from `STATUS.md` | here |
| 2026-12-26 | Checks A + B, 3 screenshots | section 4 |
| 2026-12-26 | Control line explained, 1 screenshot | section 4 |
