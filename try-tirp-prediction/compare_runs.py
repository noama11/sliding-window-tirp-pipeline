"""COMPARE RUNS - is the AUC difference real? Paired bootstrap, clustered by patient.

Read-only. Reads test_predictions.csv from two or more run directories.

WHY THIS EXISTS
---------------
Run A (static only) scored 0.7483 and run C (static + 50 P3-normalised TIRPs)
scored 0.7547. The difference is +0.0064. A number that small is not a finding
until it has a confidence interval, and getting that interval right here needs
one specific piece of care.

THE PITFALL: the test set has 65,163 ROWS but only 13,841 PATIENTS. Most patients
appear in all six prediction windows, so the rows are not independent - they are
~4.7 correlated observations per patient. Any bootstrap or DeLong test that
resamples ROWS silently claims 4.7x more information than exists, and will report
a confidence interval roughly half as wide as the truth. That is exactly how a
noise-level difference gets published as significant.

So this script resamples PATIENTS, taking all of a patient's rows together. It
also prints the naive row-level interval alongside, so the size of the mistake is
visible rather than asserted.

PAIRED, not two independent intervals. The models are scored on the same rows and
their errors are highly correlated, so the CI on the DIFFERENCE is much tighter
than the two separate CIs would suggest. Comparing two overlapping AUC intervals
is the wrong test and usually the conservative-looking one.

WHAT IT CHECKS BEFORE COMPARING
-------------------------------
That every run covers the same (PatientID, window_id) rows with the same labels.
If run A and run C were built on different cohorts the comparison is meaningless,
and that is a silent failure - so it is an assertion, not a warning.

USAGE
-----
  python compare_runs.py --runs output\\run_A_static output\\run_C_normalised
  python compare_runs.py --runs output\\run_A_static output\\run_B_rawcounts ^
                                output\\run_C_normalised
  python compare_runs.py --runs <...> --iters 5000 --baseline 0
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

BAR = '=' * 74


def n(x):
    return '{:,}'.format(int(x))


def load_run(d):
    p = os.path.join(d, 'test_predictions.csv')
    if not os.path.exists(p):
        sys.exit('Missing %s\nIs %s a finished run directory?' % (p, d))
    t = pd.read_csv(p, dtype={'PatientID': str})
    need = {'PatientID', 'window_id', 'label', 'pred_proba'}
    if not need.issubset(t.columns):
        sys.exit('%s must have %s' % (p, sorted(need)))
    t['key'] = t['PatientID'] + '|' + t['window_id'].astype(str)
    return t.sort_values('key').reset_index(drop=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--runs', nargs='+', required=True, metavar='DIR')
    ap.add_argument('--names', nargs='+', default=None,
                    help='Labels for the runs. Default: directory basenames.')
    ap.add_argument('--iters', type=int, default=2000)
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--baseline', type=int, default=0,
                    help='Index into --runs to compare the others against.')
    args = ap.parse_args()

    names = args.names or [os.path.basename(os.path.normpath(d))
                           for d in args.runs]
    if len(names) != len(args.runs):
        sys.exit('--names must have one entry per --runs entry.')
    if not 0 <= args.baseline < len(args.runs):
        sys.exit('--baseline must index into --runs.')

    print(BAR)
    print('COMPARE RUNS   paired bootstrap, resampling PATIENTS not rows')
    print(BAR)

    runs = [load_run(d) for d in args.runs]
    base = runs[0]

    # --- identical cohort, or the comparison means nothing ----------------
    for nm, t in zip(names[1:], runs[1:]):
        if len(t) != len(base) or not (t['key'].values == base['key'].values).all():
            sys.exit('ABORT: %s does not cover the same rows as %s.\n'
                     'The runs used different cohorts; the AUC difference would\n'
                     'not be attributable to the feature set. Nothing computed.'
                     % (nm, names[0]))
        if not (t['label'].values == base['label'].values).all():
            sys.exit('ABORT: %s has different labels from %s on the same rows.'
                     % (nm, names[0]))

    y = base['label'].values.astype(int)
    pids = base['PatientID'].values
    preds = [t['pred_proba'].values.astype(float) for t in runs]
    if 'CHA2DS2_VASc' in base.columns:
        cha = pd.to_numeric(base['CHA2DS2_VASc'], errors='coerce')
        ok = cha.notna().values
    else:
        cha, ok = None, None

    uniq = pd.unique(pids)
    n_rows, n_pat, n_pos = len(y), len(uniq), int(y.sum())
    print('  rows %s | patients %s | %.1f rows per patient | positives %s (%.2f%%)'
          % (n(n_rows), n(n_pat), float(n_rows) / n_pat, n(n_pos),
             100.0 * n_pos / n_rows))
    print('  iterations %s | seed %d' % (n(args.iters), args.seed))

    # --- point estimates ---------------------------------------------------
    aucs = [roc_auc_score(y, p) for p in preds]
    print('')
    print('AUC     %-26s %8s' % ('run', 'test AUC'))
    for nm, a in zip(names, aucs):
        print('        %-26s %8.4f' % (nm, a))
    if cha is not None and ok.sum() > 0:
        print('        %-26s %8.4f   (model-free)'
              % ('CHA2DS2-VASc', roc_auc_score(y[ok], cha.values[ok])))

    # --- patient -> row index, once ---------------------------------------
    order = np.argsort(pids, kind='stable')
    sorted_pids = pids[order]
    starts = np.searchsorted(sorted_pids, uniq, side='left')
    ends = np.searchsorted(sorted_pids, uniq, side='right')
    groups = [order[s:e] for s, e in zip(starts, ends)]

    rng = np.random.RandomState(args.seed)
    b = args.baseline
    diffs = {i: [] for i in range(len(runs)) if i != b}
    naive = {i: [] for i in range(len(runs)) if i != b}

    for _ in range(args.iters):
        pick = rng.randint(0, n_pat, n_pat)
        idx = np.concatenate([groups[k] for k in pick])
        yy = y[idx]
        if yy.sum() == 0 or yy.sum() == len(yy):
            continue
        ab = roc_auc_score(yy, preds[b][idx])
        for i in diffs:
            diffs[i].append(roc_auc_score(yy, preds[i][idx]) - ab)

        ridx = rng.randint(0, n_rows, n_rows)          # the WRONG way, for scale
        yr = y[ridx]
        if yr.sum() == 0 or yr.sum() == len(yr):
            continue
        arb = roc_auc_score(yr, preds[b][ridx])
        for i in naive:
            naive[i].append(roc_auc_score(yr, preds[i][ridx]) - arb)

    # --- report ------------------------------------------------------------
    print('')
    print('DELTA   vs %s, paired, 95%% CI over resampled PATIENTS' % names[b])
    print('        %-24s %9s %19s %8s %s'
          % ('run', 'delta', '95% CI', 'p', 'verdict'))
    verdicts = []
    for i in sorted(diffs):
        d = np.array(diffs[i])
        if not len(d):
            continue
        lo, hi = np.percentile(d, [2.5, 97.5])
        point = aucs[i] - aucs[b]
        # two-sided bootstrap p: how often the difference crosses zero
        p = 2.0 * min((d <= 0).mean(), (d >= 0).mean())
        p = min(1.0, max(p, 1.0 / len(d)))
        sig = 'CI excludes 0' if lo > 0 or hi < 0 else 'CI INCLUDES 0'
        print('        %-24s %+9.4f  [%+.4f, %+.4f] %8.4f %s'
              % (names[i], point, lo, hi, p, sig))
        verdicts.append((names[i], point, lo, hi, p, lo > 0 or hi < 0))

    print('')
    print('NAIVE   the same deltas resampling ROWS - WRONG, shown for scale only')
    for i in sorted(naive):
        d = np.array(naive[i])
        if not len(d):
            continue
        lo, hi = np.percentile(d, [2.5, 97.5])
        print('        %-24s          [%+.4f, %+.4f]  width %.4f'
              % (names[i], lo, hi, hi - lo))
    for i in sorted(diffs):
        d, dn = np.array(diffs[i]), np.array(naive[i])
        if len(d) and len(dn):
            w = (np.percentile(d, 97.5) - np.percentile(d, 2.5))
            wn = (np.percentile(dn, 97.5) - np.percentile(dn, 2.5))
            r = (w / wn) if wn else float('nan')
            print('        patient-level CI is %.2fx WIDER than the row-level one.'
                  % r)
            print('        Anything at or below 1.0x means the rows carried little')
            print('        within-patient correlation; above it, row-level tests')
            print('        would have overstated significance by that factor.')
            break

    print('')
    for nm, point, lo, hi, p, sig in verdicts:
        if sig and point > 0:
            print('VERDICT %s beats %s by %+.4f AUC (95%% CI %+.4f to %+.4f).'
                  % (nm, names[b], point, lo, hi))
            print('        The interval excludes zero. Reportable as an'
                  ' improvement.')
        elif sig:
            print('VERDICT %s is WORSE than %s by %+.4f.' % (nm, names[b], point))
        else:
            print('VERDICT %s vs %s: %+.4f, 95%% CI %+.4f to %+.4f.'
                  % (nm, names[b], point, lo, hi))
            print('        The interval INCLUDES ZERO. This is not distinguishable')
            print('        from no effect at this sample size. Report it as such -')
            print('        a null result on a clean cohort is still a result.')
    print(BAR)
    return 0


if __name__ == '__main__':
    sys.exit(main())
