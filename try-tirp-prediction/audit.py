"""COHORT AND FEATURE AUDIT - read-only. Run this before believing any AUC.

Why this exists
---------------
The 2026-08-15 runs produced Age with mean|SHAP| 0.281 and direction -0.908:
older age strongly REDUCING predicted stroke risk. Adding
--alive-at-prediction-start collapsed that to 0.009 / -0.037 and dropped the
test AUC from 0.7947 to 0.6664. CHA2DS2-VASc fell with it, 0.7787 -> 0.6346.

That last number is the tell. If the removed patients were merely old and sick,
CHA2DS2-VASc would rank them HIGH while their label is 0, so removing them
would have RAISED its AUC. It fell. The only arrangement that does that is a
large block of rows sitting at the BOTTOM of the score with label 0.

Two mechanisms in the code produce exactly that block:

  1. The cohort is built from raw_patient_data.csv, the SLIM STATIC export
     (489,902 rows / 88,547 patients = 5.5 rows each), not the 14 GB event
     stream. So "has an event in the observation window" really means "one of
     this patient's ~5.5 static rows is dated in this 2-year span" - they
     registered, were diagnosed, had a stroke, OR DIED. Date_Ptira lives in
     that file, so dying is one of the things that RECRUITS a patient into the
     cohort. They are old, and label 0 by construction.

  2. extract_comorbidities counts a comorbidity only if its interval is still
     open at obs_end (or is a point event). Anyone whose records terminate
     mid-window - the dead, the disenrolled - has every chronic-disease
     interval closed early, so all 12 comorbidities read 0 and CCI reads 0.

This script measures both, on the REAL feature matrix. It imports
predict_with_patterns and calls its build_features, so it audits the matrix the
model actually trains on rather than a reimplementation that could drift.

The two decisive lines
----------------------
  COMORB  prevalence alive vs dead-before-prediction.  Near-zero for the dead
          confirms mechanism 2.
  RATE    stroke rate by age decile, full cohort vs alive-only.  If `full`
          slopes DOWN with age and `alive` slopes UP, mechanism 1 is confirmed
          and the negative Age effect is a cohort artifact, not biology.

Output is about 45 lines so it fits a screenshot. Per-window and per-feature
detail goes to CSVs under --out-dir; nothing is ever written to the inputs.

USAGE
-----
  python audit.py --data-dir ..\\..\\data_full
  python audit.py --data-dir ..\\..\\data_full --limit-patients 5000   # fast
  python audit.py --data-dir ..\\..\\data_full --closure-window 2018-2020
"""
import argparse
import contextlib
import io
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import common as C
import predict_with_patterns as P

ROOT = C.script_dir(__file__)

BAR = '=' * 70


def n(x):
    return '{:,}'.format(int(x))


def pct(a, b):
    return 100.0 * a / b if b else 0.0


@contextlib.contextmanager
def quiet():
    """build_features prints a progress block per window; the audit has its own."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        yield buf


def deciles(values, k=10):
    """Decile edges that survive ties. Returns (labels, bin_index_series)."""
    s = pd.to_numeric(pd.Series(values), errors='coerce')
    try:
        b = pd.qcut(s, k, labels=False, duplicates='drop')
    except ValueError:
        return None, None
    return sorted(x for x in b.dropna().unique()), b


# ===========================================================================
# Build every prediction window's matrix, keeping the dead so they can be
# compared against the survivors. --alive-at-prediction-start is exactly what
# is under investigation, so this script must NOT apply it.
# ===========================================================================
def build_all(args, cfg, windows, raw_df, noac_df, pattern_names, windowed_dir,
              target_event, chronic_persistent):
    deaths = raw_df[raw_df['ConceptName'] == P.DEATH_CONCEPT]
    death_date = (deaths.groupby('PatientID')['StartTime'].min()
                  if not deaths.empty else pd.Series(dtype='datetime64[ns]'))
    ev_stroke = raw_df[raw_df['ConceptName'] == target_event]

    parts, per_window = [], []
    for w in windows:
        pattern_df = None
        path = windowed_dir / w.all_results_filename
        n_all = 0
        if path.exists():
            with quiet():
                pattern_df, _ = P.load_window_patterns(windowed_dir, w,
                                                       pattern_names)
            n_all = pattern_df['PatientID'].nunique()
        with quiet():
            d = P.build_features(w, raw_df, noac_df, target_event,
                                 chronic_persistent,
                                 pattern_df=pattern_df,
                                 pattern_names=pattern_names or None,
                                 restrict_to_matrix=pattern_df is not None)

        obs_start = pd.Timestamp('%d-01-01' % w.obs_start)
        obs_end = pd.Timestamp('%d-12-31' % w.obs_end)
        pred_start = pd.Timestamp('%d-01-01' % w.outcome_year)
        pred_end = pd.Timestamp('%d-12-31' % w.outcome_year)

        dd = d['PatientID'].map(death_date)
        d['window_id'] = w.name
        d['death_date'] = dd.values
        d['dead_before_obs'] = (dd.notna() & (dd < obs_start)).values
        d['died_in_obs'] = (dd.notna() & (dd >= obs_start)
                            & (dd <= obs_end)).values
        d['dead_before_pred'] = (dd.notna() & (dd < pred_start)).values
        d['died_in_outcome'] = (dd.notna() & (dd >= pred_start)
                                & (dd <= pred_end)).values

        prior = set(ev_stroke.loc[(ev_stroke['StartTime'] >= obs_start)
                                  & (ev_stroke['StartTime'] <= obs_end),
                                  'PatientID'].unique())
        d['prior_stroke'] = d['PatientID'].isin(prior).values
        score, _ = P.compute_chadsvasc(d, args.female_sex_value,
                                       d['prior_stroke'])
        d['CHA2DS2_VASc'] = score.values

        alive = d[~d['dead_before_pred']]
        per_window.append({
            'window': w.name,
            'obs': '%d-%d' % (w.obs_start, w.obs_end),
            'outcome': w.outcome_year,
            'all_matrix': n_all,
            'cohort': len(d),
            'positive': int(d['label'].sum()),
            'pos_pct': pct(int(d['label'].sum()), len(d)),
            'dead_before_obs': int(d['dead_before_obs'].sum()),
            'died_in_obs': int(d['died_in_obs'].sum()),
            'dead_before_pred': int(d['dead_before_pred'].sum()),
            'died_in_outcome': int(d['died_in_outcome'].sum()),
            'alive_cohort': len(alive),
            'alive_positive': int(alive['label'].sum()),
            'alive_pos_pct': pct(int(alive['label'].sum()), len(alive)),
        })
        parts.append(d)
    return pd.concat(parts, ignore_index=True), pd.DataFrame(per_window)


# ===========================================================================
# Sections
# ===========================================================================
def sec_death(raw_df, allrows, out):
    deaths = raw_df[raw_df['ConceptName'] == P.DEATH_CONCEPT]
    if deaths.empty:
        out('DEATH   %s: ABSENT from the export. --alive-at-prediction-start '
            'is a NO-OP.' % P.DEATH_CONCEPT)
        out('        Every result that relied on it is meaningless. STOP HERE.')
        return
    npat = deaths['PatientID'].nunique()
    total = raw_df['PatientID'].nunique()
    lo, hi = deaths['StartTime'].min(), deaths['StartTime'].max()
    bad = int(deaths['StartTime'].isna().sum())
    out('DEATH   %s: %s patients (%.1f%% of %s) | dates %s..%s%s'
        % (P.DEATH_CONCEPT, n(npat), pct(npat, total), n(total),
           lo.date() if pd.notna(lo) else '?',
           hi.date() if pd.notna(hi) else '?',
           ' | %s unparseable' % n(bad) if bad else ''))
    already = int(allrows['dead_before_obs'].sum())
    out('        rows already dead when the observation window OPENED: %s%s'
        % (n(already),
           '  <-- entered the cohort via a row dated AFTER death'
           if already else ''))


def sec_cohort(per_window, out):
    out('')
    out('WINDOW     ALLmatrix   cohort    pos   pos%  | diedObs  deadPre  '
        'diedOut | alive  pos%')
    for _, r in per_window.iterrows():
        out('%-10s %9s %8s %6s  %5.2f | %7s %8s %7s | %5s %5.2f'
            % (r['window'], n(r['all_matrix']), n(r['cohort']),
               n(r['positive']), r['pos_pct'], n(r['died_in_obs']),
               n(r['dead_before_pred']), n(r['died_in_outcome']),
               n(r['alive_cohort']), r['alive_pos_pct']))
    t = per_window.sum(numeric_only=True)
    out('%-10s %9s %8s %6s  %5.2f | %7s %8s %7s | %5s %5.2f'
        % ('TOTAL', '-', n(t['cohort']), n(t['positive']),
           pct(t['positive'], t['cohort']), n(t['died_in_obs']),
           n(t['dead_before_pred']), n(t['died_in_outcome']),
           n(t['alive_cohort']), pct(t['alive_positive'], t['alive_cohort'])))
    share = pct(t['dead_before_pred'], t['cohort'])
    out('        %.1f%% of all rows are patients ALREADY DEAD at the start of '
        'the outcome year.' % share)
    if share >= 20:
        out('        >=20%: the cohort is substantially a mortality cohort. '
            'MECHANISM 1 CONFIRMED.')


def sec_comorb(allrows, out, csv_path):
    """The decisive test of mechanism 2."""
    dead = allrows[allrows['dead_before_pred']]
    alive = allrows[~allrows['dead_before_pred']]
    if not len(dead) or not len(alive):
        out('')
        out('COMORB  skipped: one of the two groups is empty.')
        return
    rows = []
    for c in P.COMORBIDITY_FEATURES + ['CCI', 'CHA2DS2_VASc']:
        if c not in allrows.columns:
            continue
        a = pd.to_numeric(alive[c], errors='coerce')
        d = pd.to_numeric(dead[c], errors='coerce')
        if c in ('CCI', 'CHA2DS2_VASc'):
            rows.append({'feature': c, 'alive': a.mean(), 'dead': d.mean(),
                         'kind': 'mean'})
        else:
            rows.append({'feature': c, 'alive': 100.0 * a.mean(),
                         'dead': 100.0 * d.mean(), 'kind': 'pct'})
    df = pd.DataFrame(rows)
    df['ratio'] = df['dead'] / df['alive'].replace(0, np.nan)
    df.to_csv(csv_path, index=False)

    flags = df[df['kind'] == 'pct'].sort_values('alive', ascending=False)
    out('')
    out('COMORB  prevalence, ALIVE (%s rows) vs DEAD-before-pred (%s rows)'
        % (n(len(alive)), n(len(dead))))
    out('        %-30s %8s %8s %7s' % ('feature', 'alive%', 'dead%', 'ratio'))
    for _, r in flags.head(6).iterrows():
        out('        %-30s %8.2f %8.2f %7s'
            % (r['feature'], r['alive'], r['dead'],
               '%.2f' % r['ratio'] if pd.notna(r['ratio']) else '-'))
    for _, r in df[df['kind'] == 'mean'].iterrows():
        out('        %-30s %8.2f %8.2f %7s   (mean)'
            % (r['feature'], r['alive'], r['dead'],
               '%.2f' % r['ratio'] if pd.notna(r['ratio']) else '-'))
    med = float(flags['ratio'].median(skipna=True)) if len(flags) else np.nan
    out('        median ratio over all 12 flags: %s   (all %d in %s)'
        % ('%.2f' % med if pd.notna(med) else '-', len(df), csv_path.name))
    if pd.notna(med) and med < 0.5:
        out('        <0.50: the dead are systematically comorbidity-free. '
            'MECHANISM 2 CONFIRMED.')


def sec_closure(raw_df, windows, args, noac_df, target_event, pattern_names,
                windowed_dir, out):
    """How many flags the interval-closure rule suppresses, on one window."""
    target = None
    for w in windows:
        if args.closure_window in (None, w.name):
            target = w
            break
    if target is None:
        out('')
        out('CLOSURE skipped: --closure-window %s is not a prediction window.'
            % args.closure_window)
        return
    pattern_df = None
    path = windowed_dir / target.all_results_filename
    if path.exists():
        with quiet():
            pattern_df, _ = P.load_window_patterns(windowed_dir, target,
                                                   pattern_names)
    built = {}
    for persistent in (False, True):
        with quiet():
            built[persistent] = P.build_features(
                target, raw_df, noac_df, target_event, persistent,
                pattern_df=pattern_df, pattern_names=None,
                restrict_to_matrix=pattern_df is not None)
    a, b = built[False], built[True]
    a = a.set_index('PatientID')
    b = b.set_index('PatientID')
    common = a.index.intersection(b.index)
    total_sup, per_concept = 0, []
    for c in P.COMORBIDITY_FEATURES:
        sup = int(((b.loc[common, c] == 1) & (a.loc[common, c] == 0)).sum())
        total_sup += sup
        per_concept.append((c, sup))
    per_concept.sort(key=lambda t: -t[1])
    denom = int(b.loc[common, P.COMORBIDITY_FEATURES].values.sum())
    out('')
    out('CLOSURE flags suppressed by the `end >= obs_end` rule, window %s:'
        % target.name)
    out('        %s of %s true flags (%.1f%%) are zeroed because the interval '
        'closed early' % (n(total_sup), n(denom), pct(total_sup, denom)))
    out('        top: ' + ' | '.join('%s %s' % (c, n(v))
                                     for c, v in per_concept[:4]))
    out('        --chronic-persistent turns this rule off.')


def sec_age_rate(allrows, out, csv_path):
    """The decisive test of mechanism 1."""
    d = allrows.copy()
    age = pd.to_numeric(d['Age'], errors='coerce')
    out('')
    groups = [('label=0', d[d['label'] == 0]), ('label=1', d[d['label'] == 1]),
              ('alive', d[~d['dead_before_pred']]),
              ('dead-pre', d[d['dead_before_pred']])]
    for i, (tag, sub) in enumerate(groups):
        s = pd.to_numeric(sub['Age'], errors='coerce').dropna()
        if len(s):
            out('%-7s %-8s n=%-8s p25 %3.0f  p50 %3.0f  p75 %3.0f  p95 %3.0f'
                % ('AGE' if i == 0 else '', tag, n(len(s)), s.quantile(.25),
                   s.median(), s.quantile(.75), s.quantile(.95)))

    labels, bins = deciles(age)
    if labels is None:
        out('')
        out('RATE    skipped: Age has too few distinct values to decile.')
        return
    d['age_decile'] = bins
    rows = []
    for lab in labels:
        full = d[d['age_decile'] == lab]
        alive = full[~full['dead_before_pred']]
        rows.append({
            'decile': int(lab) + 1,
            'age_lo': pd.to_numeric(full['Age'], errors='coerce').min(),
            'age_hi': pd.to_numeric(full['Age'], errors='coerce').max(),
            'n_full': len(full), 'rate_full': 100.0 * full['label'].mean(),
            'n_alive': len(alive),
            'rate_alive': 100.0 * alive['label'].mean() if len(alive) else np.nan,
            'pct_dead': pct(int(full['dead_before_pred'].sum()), len(full)),
        })
    r = pd.DataFrame(rows)
    r.to_csv(csv_path, index=False)
    out('')
    out('RATE    stroke rate (%) by AGE DECILE - the decisive plot, as numbers')
    out('        decile ' + ' '.join('%5d' % v for v in r['decile']))
    out('        age    ' + ' '.join('%5.0f' % v for v in r['age_hi']))
    out('        full   ' + ' '.join('%5.2f' % v for v in r['rate_full']))
    out('        alive  ' + ' '.join('%5.2f' % v for v in r['rate_alive']))
    out('        %dead  ' + ' '.join('%5.1f' % v for v in r['pct_dead']))
    lo, hi = r['rate_full'].iloc[:3].mean(), r['rate_full'].iloc[-3:].mean()
    alo, ahi = r['rate_alive'].iloc[:3].mean(), r['rate_alive'].iloc[-3:].mean()
    out('        youngest3 -> oldest3:   full %.2f -> %.2f      alive %.2f -> %.2f'
        % (lo, hi, alo, ahi))
    # The artifact does not have to INVERT the age gradient to poison the model
    # -- flattening it is enough, and is the commoner case. Report the gradient
    # ratio, which is the quantity that actually matters.
    g_full, g_alive = hi - lo, ahi - alo
    out('        gradient (oldest3 - youngest3):  full %+.2f pp   alive %+.2f pp'
        % (g_full, g_alive))
    if g_full < 0 <= g_alive:
        out('        full slopes DOWN with age while alive slopes UP: '
            'THE AGE EFFECT IS AN ARTIFACT.')
    elif g_alive > 0 and g_full < 0.6 * g_alive:
        out('        the dead FLATTEN the true age gradient by %.0f%%. '
            'Age is contaminated.' % (100.0 * (1 - g_full / g_alive)))
    elif abs(g_alive - g_full) < 0.15 * max(abs(g_alive), 1e-9):
        out('        the two gradients agree: mortality is NOT distorting Age '
            'in this cohort.')


def sec_missing(allrows, feature_cols, out, csv_path):
    rows = []
    for c in feature_cols:
        if c not in allrows.columns:
            continue
        s = allrows[c]
        m0 = allrows.loc[allrows['label'] == 0, c].isna().mean()
        m1 = allrows.loc[allrows['label'] == 1, c].isna().mean()
        rows.append({'feature': c, 'missing_pct': 100.0 * s.isna().mean(),
                     'missing_label0': 100.0 * m0, 'missing_label1': 100.0 * m1,
                     'n_unique': int(s.nunique(dropna=True))})
    df = pd.DataFrame(rows).sort_values('missing_pct', ascending=False)
    df.to_csv(csv_path, index=False)
    top = df[df['missing_pct'] > 0].head(4)
    out('')
    if len(top):
        out('MISSING ' + ' | '.join('%s %.1f%% (0:%.1f 1:%.1f)'
                                    % (r['feature'], r['missing_pct'],
                                       r['missing_label0'], r['missing_label1'])
                                    for _, r in top.iterrows()))
    else:
        out('MISSING no feature has a missing value.')
    const = df[df['n_unique'] <= 1]['feature'].tolist()
    out('        constant features (will be dropped): %s'
        % (', '.join(const) if const else 'none'))


def sec_sex_noac(raw_df, noac_df, allrows, out):
    sx = raw_df[raw_df['ConceptName'] == 'sex']['Value'].value_counts()
    by = raw_df[raw_df['ConceptName'] == 'Birth_Year']['Value']
    sentinel = int((pd.to_numeric(by, errors='coerce') == 1).sum())
    out('')
    out('SEX     values: %s'
        % ' '.join('%s=%s' % (k, n(v)) for k, v in list(sx.items())[:5]))
    out('        Birth_Year==1 sentinels: %s rows. The builder rewrites a blank '
        'Value as \'1\'' % n(sentinel))
    out('        (make_baseline_inputs.py:462-466, RAW_NEEDS_NUMERIC covers '
        'sex too), so the')
    out('        same blank rate silently became sex=1 and is indistinguishable '
        'from real male.')
    have = set(noac_df['PatientID'].unique()) if noac_df is not None else set()
    allp = set(raw_df['PatientID'].unique())
    out('NOAC    patients with NO record at all: %s of %s (%.1f%%) -> all coded '
        'On_Treatment=0'
        % (n(len(allp - have)), n(len(allp)), pct(len(allp - have), len(allp))))


# ===========================================================================
def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--data-dir', default=None, help='Default: ./data')
    ap.add_argument('--input-dir', default=None, help='Default: ./input')
    ap.add_argument('--out-dir', default=None, help='Default: ./output/audit')
    ap.add_argument('--discovery-dir', default=None)
    ap.add_argument('--config', default=None)
    ap.add_argument('--window', default=None, metavar='KS-KE',
                    help='Audit one window only.')
    ap.add_argument('--closure-window', default=None, metavar='KS-KE',
                    help='Window for the CLOSURE section. Default: the first.')
    ap.add_argument('--limit-patients', type=int, default=None, metavar='N',
                    help='Subsample for a fast pass. Rates stay valid; counts '
                         'do not.')
    ap.add_argument('--chronic-persistent', action='store_true',
                    help='Audit the matrix as built WITHOUT the closure rule.')
    ap.add_argument('--no-patterns', action='store_true',
                    help='Skip loading pattern columns (cohort is unchanged).')
    ap.add_argument('--female-sex-value', type=int, default=2, metavar='CODE')
    ap.add_argument('--rows', type=int, default=6, metavar='N',
                    help='Example feature-matrix rows to write out.')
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

    plan = C.window_plan(cfg)
    windows = C.by_role(plan, C.PREDICTION)
    if not windows:
        sys.exit('No prediction windows under cutoff=%d.' % cfg['cutoff'])
    if args.window:
        windows = [P.resolve_window_arg(args.window, windows)]

    pattern_names = []
    if not args.no_patterns:
        matched = disc_dir / 'matched_patterns.csv'
        if matched.exists():
            with quiet():
                pattern_names = P.load_matched_patterns(matched, top_n, rank_col)

    print(BAR)
    print('COHORT AUDIT  cutoff %d | %d prediction window(s) | comorbidity rule: %s'
          % (cfg['cutoff'], len(windows),
             'persistent' if args.chronic_persistent else 'closure (default)'))
    print(BAR)
    print('  config %s' % cfg_src)
    with quiet():
        raw_df, noac_df = P.load_raw_data(data_dir)

    if args.limit_patients:
        ids = pd.Index(raw_df['PatientID'].unique())
        if args.limit_patients < len(ids):
            rng = np.random.RandomState(cfg['split']['random_state'])
            keep = set(rng.choice(ids.values, args.limit_patients,
                                  replace=False).tolist())
            raw_df = raw_df[raw_df['PatientID'].isin(keep)].copy()
            print('  --limit-patients: %s patients. RATES valid, COUNTS are not.'
                  % n(len(keep)))

    allrows, per_window = build_all(args, cfg, windows, raw_df, noac_df,
                                    pattern_names, windowed_dir, target_event,
                                    args.chronic_persistent)

    lines = []
    out = lines.append
    sec_death(raw_df, allrows, out)
    sec_cohort(per_window, out)
    sec_comorb(allrows, out, out_dir / 'comorbidity_alive_vs_dead.csv')
    sec_closure(raw_df, windows, args, noac_df, target_event, pattern_names,
                windowed_dir, out)
    sec_age_rate(allrows, out, out_dir / 'stroke_rate_by_age_decile.csv')
    feature_cols = [c for c in P.STATIC_FEATURE_NAMES + ['CHA2DS2_VASc']
                    if c in allrows.columns]
    sec_missing(allrows, feature_cols, out, out_dir / 'missing_by_feature.csv')
    sec_sex_noac(raw_df, noac_df, allrows, out)

    show = (['PatientID', 'window_id', 'Age', 'Sex', 'Hypertension',
             'Diabetes_Mellitus', 'TIA', 'CCI', 'CHA2DS2_VASc',
             'NOAC_Quality_Score', 'NOAC_On_Treatment', '__event_count',
             'death_date', 'dead_before_pred', 'label']
            + [c for c in allrows.columns if c.startswith('@@Pair:')][:3])
    show = [c for c in show if c in allrows.columns]
    sample = pd.concat([allrows[allrows['label'] == 1].head(args.rows // 2),
                        allrows[allrows['label'] == 0].head(args.rows
                                                            - args.rows // 2)])
    sample[show].to_csv(out_dir / 'sample_rows.csv', index=False)
    per_window.to_csv(out_dir / 'per_window.csv', index=False)

    for ln in lines:
        print(ln)
    print('')
    print('DETAIL  %s  (per_window, comorbidity_alive_vs_dead,' % out_dir)
    print('        stroke_rate_by_age_decile, missing_by_feature, sample_rows)')
    print(BAR)
    return 0


if __name__ == '__main__':
    sys.exit(main())
