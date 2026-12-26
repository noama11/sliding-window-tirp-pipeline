# paper/ - everything we need to write the paper, in one place

| File | What goes in it |
| --- | --- |
| `RESULTS.md` | Every result, with its source file in the room. The numbers to quote. |
| `METHODS.md` | Data, patients, design, model, statistics, limitations: facts for the Methods section. |
| `inbox/` | **Throw everything here**: screenshots, copied output, notes. Any name, any order. |

**How it works**
1. Something comes out of the room -> it goes into `inbox/` as it is.
2. Claude reads it, copies the numbers into `RESULTS.md` or `METHODS.md`, and ticks the list below.
3. The inbox file stays, as the proof of the number.

**Never put here:** patient rows, patient IDs, per-patient predictions, or groups of fewer than 10 people.
Only group numbers and plots of group numbers.

## What we have and what is missing

| For the paper | Status | Where |
| --- | --- | --- |
| Main AUCs, confidence intervals, comparison with CHA2DS2-VASc | have | `RESULTS.md` 1, 2 |
| Patient numbers for the strict design | have | `METHODS.md` 2 |
| SHAP, cutoff design (run C) | main tables + plot | `RESULTS.md` 3 |
| SHAP, strict design | **missing** (saved in the room) | `output\strict_k7y3\shap_features.csv`, `shap_components.csv`, plots |
| The 50 patterns, and in how many folds each was chosen | **missing** (saved in the room) | `output\strict_k7y3\matched_patterns.csv`, `fold_pattern_stability.csv` |
| Results of each fold | **missing** (saved in the room) | `output\strict_k7y3*\cv_metrics.csv` |
| Check A: simple features vs patterns | have, preliminary (one control line open) | `RESULTS.md` 4 |
| Check B: the months before a stroke | have, main rows | `RESULTS.md` 4; all rows in `runs\checks_ab\B_signals.csv` |
| How often each lab and drug is recorded | **missing** (saved in the room) | `runs\checks_ab\coverage.csv` |
| Table 1: patient characteristics, stroke vs no stroke | **not calculated yet** | from the static data |
| AUPRC, calibration, sensitivity / specificity at fixed cutoffs | **not calculated yet** | from the saved predictions |
| ROC and calibration figures, strict design | **not made for the paper yet** | from the saved predictions |
| Patient flow chart | **not made yet** | numbers in `METHODS.md` 2 |
| Exact software versions in the room | **partly** (`METHODS.md` 5) | |
| Ethics approval, data source description | **missing: from the user** | |
| Main message of the paper | **open**, decided after checks A + B | `../STATUS.md`, section NOW |

Room paths are relative to `pipline3\exp_single_window_strict_k7y3\`.
**Do not delete `output\`, `runs\` or `mining\` in the room:** they hold the only copy of the details.
