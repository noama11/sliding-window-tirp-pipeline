"""1-year MORTALITY prediction, same static features and same fixes as
run_static_fixed.py.

Put this next to the baseline script and run_static_fixed.py. It imports both,
so every fix already made (NOAC concept filter, NaN handling, age range
validation, time-sorted demographics, TreeSHAP over all folds) applies here
unchanged. Only the label and the cohort rule differ.

WHY MORTALITY IS WORTH RUNNING
------------------------------
It is a positive control. Age is overwhelmingly the strongest predictor of
death, so Age MUST come out with a large positive SHAP direction. If it does
not, the pipeline is broken somewhere upstream of any SHAP question, and the
stroke results cannot be trusted either. The script checks this for you and
says so in plain language at the end.

THE ONE RULE THAT CANNOT BE RELAXED
-----------------------------------
Cohort = patients ALIVE at the start of the prediction window.

For the stroke model, including already-dead patients was a bias. For mortality
it is a label INVERSION: a patient who died in 2019 has no Date_Ptira row inside
2021, so has_event_in_window() returns 0 -- "survived 2021" -- for someone who
was dead the whole time. That would teach the model that the sickest, oldest
patients survive. This script therefore drops them unconditionally; there is no
flag to turn it off.

Note this is 1-year mortality among survivors of the observation window, not
mortality from cohort entry. That is the question a bedside risk score answers,
but state it that way in the thesis.

WHAT IS STILL NOT HANDLED
-------------------------
* Competing risks do not apply here -- death is the outcome, not a competitor.
  That makes mortality CLEANER than the stroke model, not dirtier.
* Right-censoring still matters: if the export stops part-way through the
  prediction year, deaths are undercounted. The script prints deaths per year so
  you can see whether the year you picked is complete BEFORE trusting the AUC.
* make_baseline_inputs.py still writes the '1' sentinel for blank values, which
  corrupts `sex` irrecoverably. Same caveat as the stroke run.

USAGE
-----
  # start here: half the patients, one window
  python run_mortality.py --window 2018-2020 --limit-patients 44000 --data-dir <path>

  # full cohort
  python run_mortality.py --window 2018-2020 --data-dir <path>

  # see the label counts and death-year coverage without training
  python run_mortality.py --window 2018-2020 --check --data-dir <path>
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import run_static_fixed as F

ROOT = Path(__file__).parent

DEATH_CONCEPT = 'Date_Ptira'


def death_year_report(raw_df, death_concept):
    """Right-censoring check: a partial final year has too few deaths."""
    deaths = raw_df[raw_df['ConceptName'] == death_concept]
    print(f'\n  {death_concept}: {len(deaths):,} rows, '
          f'{deaths["PatientID"].nunique():,} patients')
    if deaths.empty:
        sys.exit(f'ERROR: no {death_concept} rows in the export. '
                 f'Mortality cannot be modelled. Check --death-concept.')
    dt = pd.to_datetime(deaths['StartTime'], errors='coerce')
    bad = int(dt.isna().sum())
    if bad:
        print(f'  !! {bad:,} rows have an unparseable StartTime and are invisible '
              f'to the label')
    print(f'  death dates span {dt.min().date()} .. {dt.max().date()}')
    print('\n  deaths per year (a sharp drop in the final year means that year '
          'is incomplete):')
    per_year = dt.dt.year.value_counts().sort_index()
    for year, n in per_year.items():
        if pd.isna(year):
            continue
        print(f'    {int(year)}  {n:>9,}')
    print('\n  NOTE: Date_Ptira carries its date in StartTime; its Value column is '
          'only a\n  presence flag. If StartTime is a record-creation timestamp '
          'rather than the\n  actual date of death, every number below is wrong.')
    return per_year


def main():
    ap = argparse.ArgumentParser(
        description='1-year mortality prediction with the same fixed static features.')
    ap.add_argument('--window', default=None, metavar='START-END')
    ap.add_argument('--limit-patients', type=int, default=None, metavar='N',
                    help='Stratified subsample. Try half the cohort first.')
    ap.add_argument('--data-dir', default=None, help='Default: ./data')
    ap.add_argument('--out-dir', default=None, help='Default: ./output_mortality')
    ap.add_argument('--config', default=None, help='Default: ./config.yaml')
    ap.add_argument('--baseline-module', default=None, metavar='NAME')
    ap.add_argument('--death-concept', default=DEATH_CONCEPT,
                    help=f'ConceptName marking death. Default: {DEATH_CONCEPT}')
    ap.add_argument('--check', action='store_true',
                    help='Report cohort, label counts and death-year coverage, '
                         'then exit. No training.')
    ap.add_argument('--chronic-persistent', action='store_true',
                    help='Treat a chronic diagnosis as persistent once recorded '
                         'before obs_end.')
    ap.add_argument('--no-prior-stroke-feature', action='store_true',
                    help='Do NOT add Prior_Ischemic_Stroke. It is ON by default '
                         'here: stroke is not the label in this model, so prior '
                         'stroke is ordinary history and a real mortality '
                         'predictor.')
    ap.add_argument('--keep-empty-features', action='store_true')
    args = ap.parse_args()

    F.load_baseline(args.baseline_module)
    B = F.B

    cfg = B.load_config(Path(args.config) if args.config else ROOT / 'config.yaml')
    data_dir = Path(args.data_dir) if args.data_dir else ROOT / 'data'
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / 'output_mortality'

    death_concept = args.death_concept
    cfg['target_event'] = death_concept
    cfg['target_label'] = 'Death'
    # Our own alive-at-prediction-start filter is stricter and more precise than
    # the baseline's check_alive, which only looks before the OBSERVATION window.
    cfg['check_alive'] = False

    if args.window:
        try:
            a, b = args.window.split('-')
            cfg['windows'] = [{'obs_start': int(a), 'obs_end': int(b)}]
        except ValueError:
            sys.exit(f'--window must look like 2018-2020, got: {args.window}')

    seed = cfg['split']['random_state']
    plots_dir = out_dir / 'plots'
    plots_dir.mkdir(parents=True, exist_ok=True)

    print('=' * 70)
    print('1-YEAR MORTALITY PREDICTION (static features, all fixes applied)')
    print('=' * 70)
    for f in F.FIXES:
        print(f'  fix: {f}')
    print(f'  label            : {death_concept} in the prediction year')
    print(f'  cohort           : alive at prediction start (ENFORCED)')
    print(f'  prior stroke     : '
          f'{"feature" if not args.no_prior_stroke_feature else "not used"}')
    print(f'  output           : {out_dir}')

    F.B.DemographicExtractor = F.FixedDemographicExtractor
    F.B.NOACQualityExtractor = F.FixedNOACQualityExtractor
    _cp = args.chronic_persistent
    F.B.ComorbidityExtractor = lambda: F.FixedComorbidityExtractor(
        chronic_persistent=_cp)

    print('\n[1] Loading data')
    raw_df, noac_qa_df = B.load_raw_data(data_dir)
    death_year_report(raw_df, death_concept)
    if args.limit_patients:
        raw_df = B.subsample_patients(raw_df, death_concept,
                                      args.limit_patients, seed)

    deaths = raw_df[raw_df['ConceptName'] == death_concept]
    death_date = deaths.groupby('PatientID')['StartTime'].min()

    print('\n[2] Patient split (80/20, stratified on death, disjoint)')
    train_ids, test_ids = B.make_patient_split(
        raw_df, death_concept, test_size=cfg['split']['test_size'], seed=seed)

    print('\n[3] Building static features')
    windows = B.expand_windows(cfg)
    ev_stroke = raw_df[raw_df['ConceptName'] == 'Ischemic_Stroke']
    train_dfs, test_dfs = [], []

    for w in windows:
        print(f'  --- {w["name"]} ---')
        d = B.build_static_features(w, raw_df, noac_qa_df, death_concept,
                                    check_alive=False)
        d['window_id'] = w['name']

        pred_start = pd.Timestamp(f"{w['pred_start']}-01-01")
        obs_start = pd.Timestamp(f"{w['obs_start']}-01-01")
        obs_end = pd.Timestamp(f"{w['obs_end']}-12-31")

        # MANDATORY. Without this, everyone who died before the prediction year
        # is labelled "survived", which inverts the label for the sickest rows.
        dd = d['PatientID'].map(death_date)
        dead_before = dd.notna() & (dd < pred_start)
        n_before = int(dead_before.sum())
        print(f'  died before {pred_start.date()}: {n_before:,} rows '
              f'({100.0 * n_before / max(len(d), 1):.1f}%) — REMOVED '
              f'(they would count as "survived")')
        d = d[~dead_before].reset_index(drop=True)

        if not args.no_prior_stroke_feature:
            prior_ids = set(ev_stroke.loc[
                (ev_stroke['StartTime'] >= obs_start)
                & (ev_stroke['StartTime'] <= obs_end), 'PatientID'].unique())
            d['Prior_Ischemic_Stroke'] = d['PatientID'].isin(prior_ids).astype(int)

        print(f'  -> {len(d):,} rows at risk, {int(d["label"].sum()):,} died '
              f'in {w["pred_start"]} ({d["label"].mean() * 100:.2f}%)')

        train_dfs.append(d[d['PatientID'].isin(train_ids)].reset_index(drop=True))
        test_dfs.append(d[d['PatientID'].isin(test_ids)].reset_index(drop=True))

    train_full = pd.concat(train_dfs, ignore_index=True)
    test_full = pd.concat(test_dfs, ignore_index=True)
    assert not (set(train_full['PatientID']) & set(test_full['PatientID'])), \
        'Patient leakage between train and test'

    feature_cols = sorted(B.STATIC_FEATURE_NAMES)
    if not args.no_prior_stroke_feature:
        feature_cols = sorted(feature_cols + ['Prior_Ischemic_Stroke'])
    assert death_concept not in feature_cols, 'Death leaked into the feature set'

    print('\n  Demographic rows rejected as implausible (now NaN):')
    for k, v in F.REJECTS.items():
        if v:
            print(f'    {k:<20} {v:,}')
    if not any(F.REJECTS.values()):
        print('    none')

    dropped = []
    if not args.keep_empty_features:
        dropped = [c for c in feature_cols
                   if train_full[c].nunique(dropna=True) <= 1]
        if dropped:
            feature_cols = [c for c in feature_cols if c not in dropped]
            print(f'\n  dropped {len(dropped)} constant feature(s): '
                  f'{", ".join(dropped)}')

    keep_nan = ['Age', 'NOAC_Quality_Score', 'Sex']
    train_full, test_full = F.prepare_columns_fixed(
        train_full, test_full, feature_cols, keep_nan)

    n_pos_tr = int(train_full['label'].sum())
    n_pos_te = int(test_full['label'].sum())
    print(f'\n  train {len(train_full):,} rows, {n_pos_tr:,} deaths '
          f'({train_full["label"].mean() * 100:.2f}%)')
    print(f'  test  {len(test_full):,} rows, {n_pos_te:,} deaths '
          f'({test_full["label"].mean() * 100:.2f}%)')

    if args.check:
        print('\n--check requested: stopping before training.')
        print('If the death rate above looks far too low, the prediction year is')
        print('probably incomplete — pick an earlier window.')
        return
    if n_pos_tr == 0 or n_pos_te == 0:
        sys.exit('\nERROR: no deaths in train or test for this window.')

    print(f'\n[4] Training (patient-level {cfg["prediction"]["n_folds"]}-fold CV)')
    results = B.run_patient_split_cv(train_full, test_full, feature_cols,
                                     xgb_params=dict(cfg['xgb_params']),
                                     n_folds=cfg['prediction']['n_folds'],
                                     seed=seed)

    print('\n[5] Writing outputs')
    cv_df = results['cv_df']
    cv_df.to_csv(out_dir / 'cv_metrics.csv', index=False)
    y_test = test_full['label'].values
    proba = results['ensemble_predictions']
    thr = results['best_threshold']

    pred_df = test_full[['PatientID', 'window_id', 'label']].copy()
    pred_df['pred_proba'] = proba
    pred_df['pred_label'] = (proba >= thr).astype(int)
    pred_df.to_csv(out_dir / 'test_predictions.csv', index=False)
    B.save_evaluation_plot(y_test, proba, 'Death', thr, plots_dir / 'evaluation.png')

    shap_obj, X_sample, mean_shap_df = F.run_shap_tree(
        results['fold_models'], test_full[feature_cols], feature_cols)
    mean_shap_df.to_csv(out_dir / 'shap_top_features.csv', index=False)
    B.save_shap_plots(shap_obj, X_sample, mean_shap_df, plots_dir)

    B.write_results_txt(out_dir / 'RESULTS.txt', cfg, windows, train_full,
                        test_full, feature_cols, cv_df, results['ensemble_auc'],
                        results['brier'], mean_shap_df, args.limit_patients)
    (out_dir / 'summary.json').write_text(json.dumps({
        'outcome': '1y_mortality',
        'label_concept': death_concept,
        'cohort_rule': 'alive at prediction start',
        'fixes': F.FIXES,
        'prior_stroke_feature': not args.no_prior_stroke_feature,
        'dropped_constant_features': dropped,
        'n_features': len(feature_cols),
        'val_cv_auc': float(cv_df['val_auc'].mean()),
        'ensemble_test_auc': float(results['ensemble_auc']),
        'brier': float(results['brier']),
        'limit_patients': args.limit_patients,
    }, indent=2))

    # --- screenshot block -------------------------------------------------
    print('\n' + '=' * 70)
    print('MORTALITY SHAP DIRECTIONS  (screenshot this)')
    print('=' * 70)
    print(f'  {"feature":<28}{"mean|SHAP|":>12}{"beeswarm_dir":>14}  '
          f'{"stable":>7}   reads as')
    for _, r in mean_shap_df.iterrows():
        dv = r['beeswarm_dir']
        stable = bool(r['sign_stable_across_folds'])
        reads = ('?' if np.isnan(dv) else
                 ('RAISES mortality' if dv > 0 else 'LOWERS mortality'))
        if not stable:
            reads += '  (UNSTABLE)'
        print(f'  {r["feature"]:<28}{r["mean_abs_shap"]:>12.4f}{dv:>14.3f}  '
              f'{("yes" if stable else "NO"):>7}   {reads}')

    # --- the positive control --------------------------------------------
    print('\n' + '=' * 70)
    print('SANITY CHECK — does the pipeline reproduce known biology?')
    print('=' * 70)
    row = mean_shap_df[mean_shap_df['feature'] == 'Age']
    if row.empty:
        print('  Age is not in the feature set — cannot run the check.')
    else:
        adir = float(row['beeswarm_dir'].iloc[0])
        arank = int(mean_shap_df.reset_index(drop=True)
                    .index[mean_shap_df.reset_index(drop=True)['feature'] == 'Age'][0]) + 1
        print(f'  Age direction : {adir:+.3f}   (rank {arank} of '
              f'{len(mean_shap_df)} by mean |SHAP|)')
        if adir > 0.2:
            print('  PASS. Older age strongly raises predicted mortality, which is')
            print('  what it must do. The feature pipeline, the label and the')
            print('  explainer are all behaving. This is real support for reading')
            print('  the stroke model\'s directions as genuine too.')
        elif adir > 0:
            print('  WEAK. Age points the right way but only just. Expect a large')
            print('  positive value for 1-year mortality — check the death-year')
            print('  coverage above for right-censoring before going further.')
        else:
            print('  *** FAIL. Age does NOT raise predicted mortality. That is')
            print('  *** biologically impossible, so something upstream is broken:')
            print('  *** most likely the label (is Date_Ptira StartTime really the')
            print('  *** date of death?) or the cohort filter. Do NOT interpret the')
            print('  *** stroke model until this passes.')

    print('\n' + '=' * 70)
    print(f'Ensemble Test AUC: {results["ensemble_auc"]:.4f}   '
          f'Brier: {results["brier"]:.4f}')
    print(f'Results in {out_dir}')
    print('')
    print('Expect AUC around 0.80-0.90 for 1-year mortality in an elderly cohort;')
    print('it is an easier target than stroke. A LOW AUC here means a data')
    print('problem, not a modelling one.')
    print('Scope: 1-year mortality among patients alive at the start of the')
    print('prediction year — say it that way, it is not mortality from cohort entry.')
    print('=' * 70)


if __name__ == '__main__':
    main()
