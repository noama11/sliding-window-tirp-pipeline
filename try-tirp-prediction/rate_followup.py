"""RATE + FOLLOW-UP - does the age inversion survive partial follow-up?

Read-only. Answers the one question audit.py raised and could not settle.

The question
------------
audit.py (2026-08-29) confirmed both mechanisms of STATUS.md 3a, but its RATE
section printed no verdict: stroke rate still FALLS with age after the dead are
removed. gradient full -5.27 pp, alive -4.43 pp. Removing the dead lifts the
whole curve but flattens the slope by only 16%. Age is the strongest term in
CHA2DS2-VASc, so a negative gradient among survivors is still backwards.

--alive-at-prediction-start removes `death < pred_start`. It does NOT remove
patients who die DURING the outcome year - 694 of 3,013 alive rows, 23%, skewed
old. A patient who dies in March has ~3 months in which to be observed having a
stroke and is labelled 0 for the other nine. Exposure shortens with age exactly
where the observed rate falls.

This script adds the third row that tests it: patients alive at outcome-year
END. Nothing else changes.

  full   everyone in the cohort                       (what the model saw)
  alive  minus those dead before the outcome year     (--alive-at-prediction-start)
  surv   minus those who also died DURING it          <-- the new row

How to read the result
----------------------
  surv slopes UP    -> partial follow-up explains the inversion. The fix is a
                       follow-up requirement in the cohort definition, applied
                       before the 3a cohort fix.
  surv still DOWN   -> not follow-up. Suspect ascertainment (a stroke at 95 coded
                       clinically or as a death, not as an Ischemic_Stroke row) or
                       loss-to-follow-up that Date_Ptira cannot see. No filter
                       repairs that; it becomes a limitation to write up.

It imports audit.py and calls its build_all, so the cohort is identical to the
audit run by construction - not a reimplementation that could drift.

USAGE
-----
  python rate_followup.py --data-dir ..\\..\\data_full --limit-patients 5000
  python rate_followup.py --data-dir ..\\..\\data_full
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import common as C
import predict_with_patterns as P
import audit as A

ROOT = C.script_dir(__file__)


def grad(col):
    """oldest-3 minus youngest-3 decile mean, in percentage points."""
    return col.iloc[-3:].mean() - col.iloc[:3].mean()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--data-dir', default=None)
    ap.add_argument('--input-dir', default=None)
    ap.add_argument('--out-dir', default=None)
    ap.add_argument('--discovery-dir', default=None)
    ap.add_argument('--config', default=None)
    ap.add_argument('--limit-patients', type=int, default=None, metavar='N')
    ap.add_argument('--chronic-persistent', action='store_true')
    ap.add_argument('--no-patterns', action='store_true')
    ap.add_argument('--female-sex-value', type=int, default=2, metavar='CODE')
    args = ap.parse_args()

    cfg, cfg_src = C.load_config(args.config)
    target_event = cfg.get('target_event', 'Ischemic_Stroke')
    top_n = int(cfg['features'].get('n_patterns', 50))
    rank_col = cfg['discovery'].get('rank_column', 'abs_diff')

    data_dir = Path(args.data_dir) if args.data_dir else ROOT / 'data'
    input_dir = Path(args.input_dir) if args.input_dir else ROOT / 'input'
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / 'output' / 'audit'
    out_dir.mkdir(parents=True, exist_ok=True)
    windowed_dir = input_dir / '3_windowed_patterns'
    disc_dir = (Path(args.discovery_dir) if args.discovery_dir
                else ROOT / 'output' / 'discovery')

    windows = C.by_role(C.window_plan(cfg), C.PREDICTION)
    if not windows:
        sys.exit('No prediction windows under cutoff=%d.' % cfg['cutoff'])

    pattern_names = []
    if not args.no_patterns:
        matched = disc_dir / 'matched_patterns.csv'
        if matched.exists():
            with A.quiet():
                pattern_names = P.load_matched_patterns(matched, top_n, rank_col)

    print(A.BAR)
    print('RATE + FOLLOW-UP  cutoff %d | %d prediction window(s)'
          % (cfg['cutoff'], len(windows)))
    print(A.BAR)
    print('  config %s' % cfg_src)
    with A.quiet():
        raw_df, noac_df = P.load_raw_data(data_dir)

    if args.limit_patients:
        ids = pd.Index(raw_df['PatientID'].unique())
        if args.limit_patients < len(ids):
            rng = np.random.RandomState(cfg['split']['random_state'])
            keep = set(rng.choice(ids.values, args.limit_patients,
                                  replace=False).tolist())
            raw_df = raw_df[raw_df['PatientID'].isin(keep)].copy()
            print('  --limit-patients: %s patients. RATES valid, COUNTS are not.'
                  % A.n(len(keep)))

    # Same call audit.py makes, so the cohort is identical by construction.
    allrows, per_window = A.build_all(args, cfg, windows, raw_df, noac_df,
                                      pattern_names, windowed_dir, target_event,
                                      args.chronic_persistent)

    d = allrows.copy()
    d['alive'] = ~d['dead_before_pred']
    d['surv'] = ~d['dead_before_pred'] & ~d['died_in_outcome']

    n_all, n_alive, n_surv = len(d), int(d['alive'].sum()), int(d['surv'].sum())
    print('')
    print('COHORT  full %s | alive %s (%.1f%%) | surv %s (%.1f%%)'
          % (A.n(n_all), A.n(n_alive), A.pct(n_alive, n_all),
             A.n(n_surv), A.pct(n_surv, n_all)))
    print('        dropped by the NEW filter (died during the outcome year): '
          '%s of %s alive rows (%.1f%%)'
          % (A.n(n_alive - n_surv), A.n(n_alive),
             A.pct(n_alive - n_surv, n_alive)))
    print('        positive rate  full %.2f%%  alive %.2f%%  surv %.2f%%'
          % (100.0 * d['label'].mean(),
             100.0 * d.loc[d['alive'], 'label'].mean(),
             100.0 * d.loc[d['surv'], 'label'].mean() if n_surv else np.nan))

    labels, bins = A.deciles(pd.to_numeric(d['Age'], errors='coerce'))
    if labels is None:
        sys.exit('Age has too few distinct values to decile.')
    d['age_decile'] = bins

    rows = []
    for lab in labels:
        f = d[d['age_decile'] == lab]
        a = f[f['alive']]
        s = f[f['surv']]
        rows.append({
            'decile': int(lab) + 1,
            'age_hi': pd.to_numeric(f['Age'], errors='coerce').max(),
            'n_full': len(f), 'rate_full': 100.0 * f['label'].mean(),
            'n_alive': len(a),
            'rate_alive': 100.0 * a['label'].mean() if len(a) else np.nan,
            'n_surv': len(s),
            'rate_surv': 100.0 * s['label'].mean() if len(s) else np.nan,
            'pct_dead_pre': A.pct(int((~f['alive']).sum()), len(f)),
            'pct_died_out': A.pct(int(f['died_in_outcome'].sum()), len(f)),
        })
    r = pd.DataFrame(rows)
    csv_path = out_dir / 'rate_followup_by_age_decile.csv'
    r.to_csv(csv_path, index=False)

    def row(tag, col, fmt='%6.2f'):
        return '        %-7s' % tag + ' '.join(
            ('  n/a' if pd.isna(v) else fmt % v).rjust(6) for v in r[col])

    print('')
    print('RATE    stroke rate (%) by AGE DECILE, three follow-up definitions')
    print('        %-7s' % 'decile' + ' '.join('%6d' % v for v in r['decile']))
    print('        %-7s' % 'age<=' + ' '.join('%6.0f' % v for v in r['age_hi']))
    print(row('full', 'rate_full'))
    print(row('alive', 'rate_alive'))
    print(row('surv', 'rate_surv'))
    print(row('%deadPre', 'pct_dead_pre', '%6.1f'))
    print(row('%diedOut', 'pct_died_out', '%6.1f'))
    print(row('nSurv', 'n_surv', '%6.0f'))

    g_full, g_alive, g_surv = (grad(r['rate_full']), grad(r['rate_alive']),
                               grad(r['rate_surv']))
    print('')
    print('GRAD    oldest3 - youngest3:   full %+.2f pp   alive %+.2f pp   '
          'surv %+.2f pp' % (g_full, g_alive, g_surv))

    if pd.isna(g_surv):
        print('        VERDICT: too few survivors in the tail deciles to judge. '
              'Check nSurv above.')
    elif g_surv > 0:
        print('        VERDICT: SURVIVORS SLOPE UP. Partial follow-up EXPLAINS the')
        print('        inversion. Fix = require survival through the outcome year in')
        print('        the cohort definition, then apply the 3a cohort fix.')
    elif g_surv > g_alive + 0.5 * abs(g_alive):
        print('        VERDICT: PARTIAL. Survivors recover much of the gradient')
        print('        (%+.2f -> %+.2f) but it is still negative. Follow-up is part'
              % (g_alive, g_surv))
        print('        of the story, not all of it. Look at ascertainment next.')
    else:
        print('        VERDICT: SURVIVORS STILL SLOPE DOWN (%+.2f vs alive %+.2f).'
              % (g_surv, g_alive))
        print('        NOT partial follow-up. Suspect ascertainment in the very old,')
        print('        or loss-to-follow-up that Date_Ptira cannot see. No filter')
        print('        repairs either; this becomes a limitation, not a bug fix.')

    print('')
    print('DETAIL  %s' % csv_path)
    print(A.BAR)
    return 0


if __name__ == '__main__':
    sys.exit(main())
