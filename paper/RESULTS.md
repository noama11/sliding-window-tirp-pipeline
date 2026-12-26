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

Running since 2026-12-26 16:42. **No results yet.** Tests on synthetic patients are not results.

## 5. Log: what arrived, and when

| Date | What | Copied to |
| --- | --- | --- |
| 2026-12-26 | Folder created; sections 1-3 filled from `STATUS.md` | here |
