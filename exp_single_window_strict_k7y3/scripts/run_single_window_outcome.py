"""SINGLE-WINDOW stroke prediction, STRICT version -- per-fold MINING.

Copy of ../try-single-window/run_single_window.py with ONE difference:
the YES/NO mining itself is redone per fold, so no validation or test patient
ever influences which pattern NAMES exist (the original mined YES/NO over the
whole export, before the split -- STATUS.md 5j "LEAK FOUND").

Room order:
  1. ALL mining  (label-free, every patient)        run_subset_mining.py --cohort all
  2. this script --write-splits                      -> dev + 5 fold-train id files
  3. YES/NO mining 6x, each on ONE id file only      run_subset_mining.py --patients ...
  4. this script (normal run), then --no-patterns
Every fold's YES/NO legs carry subset_manifest.json; this script refuses to run
if a manifest does not match the exact patients it expects (the LEAK GUARD).

---- original docstring follows ----
SINGLE-WINDOW stroke prediction -- ONE fixed (k, y) window per patient.

The cutoff design (../config.yaml, ../predict_with_patterns.py) separates
pattern discovery from prediction IN TIME: patterns come from windows whose
outcome year precedes 2015, prediction runs on windows starting at or after it,
and a patient contributes about 4.9 rows, one per sliding window.

THIS experiment separates them BY PATIENT instead:

    observation  start_year .. start_year+k-1     (k years, one window)
    outcome      start_year+k .. start_year+k+y-1 (y years, one window)

    eligible patients
      |
      +-- 70% development --+-- fold 1..5: discover patterns on the fold's
      |                     |             TRAIN patients only, fit, score
      |                     |             the validation fold
      |                     +-- then discover + fit on the whole 70%
      |
      +-- 30% test ------------ read ONCE, at the very end

Discovery and prediction now run on the SAME calendar years. The only thing
keeping the evaluation honest is that a patient never appears on both sides of
the split, and that discovery never sees a validation or test patient's label.

WHAT THIS FILE DOES NOT DO: reimplement anything. The statistic is
run_discovery.py's, the feature extraction is predict_with_patterns.py's, the
window arithmetic is common.py's. Nothing in the parent folder is modified, so
runs A / B / C stay reproducible.

THE ONE THING TO KNOW BEFORE READING THE CODE
---------------------------------------------
predict_with_patterns.build_features HARD-CODES y=1: it takes the outcome year
from window.outcome_year and sets pred_start and pred_end to the first and last
day of THAT SINGLE YEAR (:314-315). Called on window 2013-2020 it would label
on 2020 alone and silently turn every 2021 and 2022 stroke into a negative.

So the label is RECOMPUTED here over the real y-year range, with the same rule
build_features uses (has_event_in_window: a target StartTime inside the range).
Both counts are printed side by side -- see relabel_outcome(). That is the whole
of the y>1 support; no shared file needed changing for it.

USAGE
-----
  python run_single_window.py --check --data-dir <...> --results-dir <...>
  python run_single_window.py --data-dir <...> --results-dir <...> \
      --alive-at-prediction-start --chronic-persistent \
      --add-prior-stroke-feature --out-dir output/sw_k7y3
  python run_single_window.py ... --no-patterns --out-dir output/sw_k7y3_static
  python run_single_window.py ... --k 5 --y 1 --start-year 2015
"""
import argparse
import csv
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# --- the shared package lives one folder up -------------------------------
# os.path.abspath, never Path.resolve(): to canonicalise a path Windows opens
# the file, which raises WinError 5 on the room's Z: share. STATUS.md section 3.
_HERE = os.path.dirname(os.path.abspath(__file__))
# Layout: <pipline3>\exp_<name>\scripts\  ->  the package is <pipline3>\try-tirp-prediction
# (same relative place on the host: research room\try-tirp-prediction).
_EXP = os.path.dirname(_HERE)
_PKG = os.path.abspath(os.path.join(_EXP, '..', 'try-tirp-prediction'))
if not os.path.exists(os.path.join(_PKG, 'predict_with_patterns.py')):
    sys.exit('Cannot find try-tirp-prediction\\predict_with_patterns.py at %s.\n'
             'This script must sit in <pipline3>\\exp_<name>\\scripts\\.' % _PKG)
if _PKG not in sys.path:
    sys.path.insert(0, _PKG)

import common as C                      # noqa: E402
import run_discovery as D               # noqa: E402
import predict_with_patterns as P       # noqa: E402

ROOT = Path(_HERE)
BAR = '=' * 72


# ===========================================================================
# The window
# ===========================================================================
class SingleWindow(object):
    """One (k, y) window. Wraps common.Window so leg_dir / filenames are reused.

    common.Window assumes y=1 (outcome_year == ke). Everything about the
    OBSERVATION side is still correct and is used verbatim; only the outcome
    range is extended here.
    """

    def __init__(self, start_year, k, y):
        if int(k) < 1 or int(y) < 1:
            sys.exit('k and y must both be >= 1 (got k=%s, y=%s)' % (k, y))
        self.k = int(k)
        self.y = int(y)
        self.w = C.Window(int(start_year), int(start_year) + int(k))

    # --- observation side: straight from common.Window ---
    @property
    def name(self):
        return self.w.name                      # '2013-2020'

    @property
    def obs_start(self):
        return self.w.obs_start                 # 2013

    @property
    def obs_end(self):
        return self.w.obs_end                   # 2019

    @property
    def all_results_filename(self):
        return self.w.all_results_filename      # all_results_window_2013_2019.csv

    def leg_dir(self, results_dir, leg, prefix='', domain='AF_KL_Stroke'):
        return self.w.leg_dir(results_dir, leg, prefix, domain)

    @property
    def outcome_year(self):
        """First outcome year. build_features reads THIS and treats it as the
        whole outcome window (:314-315), which is why relabel_outcome() has to
        run afterwards for any y > 1. Kept named as common.Window names it so
        build_features can be called unmodified."""
        return self.w.outcome_year              # 2020

    # --- outcome side: y years, not one ---
    @property
    def pred_first_year(self):
        return self.w.ke                        # 2020

    @property
    def pred_last_year(self):
        return self.w.ke + self.y - 1           # 2022

    @property
    def obs_start_ts(self):
        return pd.Timestamp('%d-01-01' % self.obs_start)

    @property
    def obs_end_ts(self):
        return pd.Timestamp('%d-12-31' % self.obs_end)

    @property
    def pred_start_ts(self):
        return pd.Timestamp('%d-01-01' % self.pred_first_year)

    @property
    def pred_end_ts(self):
        return pd.Timestamp('%d-12-31' % self.pred_last_year)

    def describe(self):
        return ('%s   observe %d..%d (k=%d)   predict %d..%d (y=%d)'
                % (self.name, self.obs_start, self.obs_end, self.k,
                   self.pred_first_year, self.pred_last_year, self.y))


# ===========================================================================
# Reading the three mining legs
# ===========================================================================
def leg_path(results_dir, window, leg, cfg):
    return window.leg_dir(results_dir, leg,
                          cfg.get('results_prefix', ''),
                          cfg.get('karmalego', {}).get('domain_name',
                                                       'AF_KL_Stroke'))


def read_header(path):
    """Column names only, quote-aware, without reading the body.

    Same reader as convert_and_match.read_header. These matrices are about a
    thousand columns wide over tens of thousands of rows, so the header is read
    on its own wherever that is enough.
    """
    with open(str(path), newline='', encoding='utf-8') as fh:
        row = next(csv.reader(fh), [])
    return row


def read_matrix(path, usecols=None, label=''):
    """A pipeline2 results.csv as PatientID + pattern columns.

    `usecols` caps what is materialised. The ALL matrix for a 7-year window is
    wide and tens of thousands of rows long, and pandas defaults every count
    column to int64, so reading it whole can cost a gigabyte of memory for
    columns that can never be selected. candidate_columns() explains why the
    cap is safe rather than merely convenient.
    """
    if not os.path.exists(str(path)):
        sys.exit('Missing mining leg: %s\n'
                 'Run the pipeline2 mining for this window first, or point\n'
                 '--results-dir at the tree that holds <KS>-<KE>_*_patterns/.'
                 % path)
    header = read_header(path)
    if not header:
        sys.exit('%s is empty.' % path)
    id_col = 'id' if 'id' in header else ('PatientID' if 'PatientID' in header
                                          else header[0])
    if usecols is not None:
        keep = [id_col] + [c for c in usecols if c in header and c != id_col]
        df = pd.read_csv(str(path), usecols=keep, dtype={id_col: str})
        df = df[keep]                               # usecols does not preserve order
    else:
        df = pd.read_csv(str(path), dtype={id_col: str})
    df.rename(columns={id_col: 'PatientID'}, inplace=True)
    df['PatientID'] = df['PatientID'].astype(str)
    pat_cols = [c for c in df.columns if c != 'PatientID']
    for c in pat_cols:
        v = pd.to_numeric(df[c], errors='coerce').fillna(0)
        df[c] = v.astype(np.int32) if v.max() <= np.iinfo(np.int32).max else v
    if label:
        print('  %-4s %9s rows x %6s pattern column(s)   %s'
              % (label, '{:,}'.format(len(df)), '{:,}'.format(len(pat_cols)),
                 os.path.basename(str(path))))
    return df, pat_cols


def candidate_columns(yes_cols, no_cols, all_header):
    """Every ALL-matrix column a fold could possibly select, and no others.

    A selected pattern must (a) come out of the Z-test, so it is a column of the
    YES or NO matrix, and (b) survive reconciliation against the ALL matrix. So
    the reachable set is exactly (YES union NO) intersect ALL, whatever the fold
    split turns out to be. Everything else in the ALL matrix is dead weight.

    This is the intersection convert_and_match.reconcile() reports; here it is
    applied BEFORE the read rather than after it.
    """
    vocab = set(yes_cols) | set(no_cols)
    allc = set(all_header[1:]) if all_header else set()
    return sorted(vocab & allc), len(vocab), len(allc)


# ===========================================================================
# Discovery -- run_discovery.py's statistic, restricted to a patient subset
# ===========================================================================
def discover(yes_df, no_df, pattern_cols, patient_ids, cfg, quiet=False,
             indent='    '):
    """The Z-test + BH-FDR + weight filter, over ONE set of patients.

    Every number here comes out of run_discovery.py: relative_weight (:91),
    ztest (:61) and benjamini_hochberg (:71). The occurrence-based denominator,
    the pooling and the min_weight filter are unchanged. The only difference
    from run_discovery.main() is the two isin() calls below: the matrices are
    per-patient, so restricting the test to a fold's training patients is a row
    filter and nothing else.

    Returns (ranked DataFrame, stats dict). The DataFrame is what the cutoff
    design calls frozen_patterns: significant AND meaningful, best first.
    """
    d = cfg['discovery']
    pos_label = d.get('pos_label', 'stroke')
    neg_label = d.get('neg_label', 'no_stroke')
    alpha = float(d['alpha'])
    fdr_alpha = float(d.get('fdr_alpha', alpha))
    use_fdr = bool(d.get('use_fdr', True))
    min_weight = float(d['min_weight'])
    rank_col = d.get('rank_column', 'abs_diff')

    ids = set(patient_ids)
    gp = yes_df[yes_df['PatientID'].isin(ids)]
    gn = no_df[no_df['PatientID'].isin(ids)]
    stats = {'yes_patients': int(len(gp)), 'no_patients': int(len(gn))}
    if len(gp) == 0 or len(gn) == 0:
        sys.exit('Discovery got %d YES and %d NO patients in this subset, so '
                 'the two-proportion test has nothing to compare.'
                 % (len(gp), len(gn)))

    rw_pos = D.relative_weight(gp, pattern_cols)
    rw_neg = D.relative_weight(gn, pattern_cols)
    weights = rw_pos.merge(rw_neg, on='pattern', how='outer',
                           suffixes=('_' + pos_label, '_' + neg_label)).fillna(0)
    weights['weight_diff'] = (weights['relative_weight_' + pos_label]
                              - weights['relative_weight_' + neg_label])
    weights['abs_diff'] = weights['weight_diff'].abs()

    records = []
    for _, row in weights.iterrows():
        occ_p = int(row['occurrences_' + pos_label])
        occ_n = int(row['occurrences_' + neg_label])
        if occ_p == 0 and occ_n == 0:
            continue
        tot_p = int(row['total_occurrences_' + pos_label])
        tot_n = int(row['total_occurrences_' + neg_label])
        z, p = D.ztest(occ_p, tot_p, occ_n, tot_n)
        records.append({
            'pattern': row['pattern'],
            'relative_weight_' + pos_label: row['relative_weight_' + pos_label],
            'relative_weight_' + neg_label: row['relative_weight_' + neg_label],
            'weight_diff': row['weight_diff'], 'abs_diff': row['abs_diff'],
            'occurrences_' + pos_label: occ_p,
            'occurrences_' + neg_label: occ_n,
            'z_statistic': z, 'z_pvalue': p,
        })
    if not records:
        sys.exit('No pattern had a non-zero occurrence in either group.')

    test_df = pd.DataFrame(records).sort_values('z_pvalue').reset_index(drop=True)
    test_df['z_significant'] = test_df['z_pvalue'] < alpha
    test_df['fdr_significant'] = D.benjamini_hochberg(
        test_df['z_pvalue'].values, fdr_alpha)

    sig_col = 'fdr_significant' if use_fdr else 'z_significant'
    significant = test_df[test_df[sig_col]].copy()
    frozen = significant[
        (significant['relative_weight_' + pos_label] >= min_weight)
        | (significant['relative_weight_' + neg_label] >= min_weight)
    ].copy().sort_values(rank_col, ascending=False).reset_index(drop=True)

    stats.update({'tested': int(len(test_df)),
                  'z_significant': int(test_df['z_significant'].sum()),
                  'fdr_significant': int(test_df['fdr_significant'].sum()),
                  'frozen': int(len(frozen)), 'selection': sig_col})
    if not quiet:
        print('%sdiscovery: %s YES / %s NO patients | tested %s | raw p<%.3g %s'
              ' | FDR q<%.3g %s | frozen %s'
              % (indent, '{:,}'.format(stats['yes_patients']),
                 '{:,}'.format(stats['no_patients']),
                 '{:,}'.format(stats['tested']), alpha,
                 '{:,}'.format(stats['z_significant']), fdr_alpha,
                 '{:,}'.format(stats['fdr_significant']),
                 '{:,}'.format(stats['frozen'])))
    return frozen, stats


def reconcile(frozen, available_cols, cfg):
    """Keep frozen patterns that are real ALL-matrix columns, then take top_n.

    convert_and_match.reconcile() does this across six prediction windows and
    intersects them; with one window the intersection is this single set. The
    gate is kept: a model whose pattern columns are mostly absent is a static
    model wearing pattern features, and that has to fail loudly
    (convert_and_match.py:253-264).
    """
    top_n = int(cfg['features'].get('n_patterns', 50))
    rank_col = cfg['discovery'].get('rank_column', 'abs_diff')
    avail = set(available_cols)
    sel = frozen[frozen['pattern'].astype(str).isin(avail)].copy()
    if rank_col in sel.columns:
        sel = sel.sort_values(rank_col, ascending=False)
    kept = sel.head(top_n).reset_index(drop=True)
    return kept, int(len(frozen)), int(len(sel))


# ===========================================================================
# The label -- the one thing build_features cannot do
# ===========================================================================
def relabel_outcome(d, ev_target, window):
    """Recompute `label` over the FULL y-year outcome range.

    build_features already wrote a label, but from a ONE-YEAR window: its
    pred_start / pred_end are both derived from window.outcome_year
    (predict_with_patterns.py:314-315), which is correct for the cutoff design
    (Y=1) and wrong for every y>1. With k=7, y=3 on window 2013-2020 it labels
    on 2020 and turns 2021 and 2022 strokes into negatives.

    The rule applied here is has_event_in_window's, unchanged: a target event
    whose StartTime falls inside [pred_start, pred_end]. Only the range is
    wider. Both labels are counted and printed so the substitution can never be
    mistaken for build_features' own output.
    """
    hits = ev_target.loc[(ev_target['StartTime'] >= window.pred_start_ts)
                         & (ev_target['StartTime'] <= window.pred_end_ts),
                         'PatientID']
    pos = set(hits.astype(str).unique())
    old = d['label'].astype(int)
    new = d['PatientID'].astype(str).isin(pos).astype(int)
    print('  LABEL   build_features gave %s positive(s) for year %d alone; '
          'relabelled over %d..%d -> %s positive(s)'
          % ('{:,}'.format(int(old.sum())), window.pred_first_year,
             window.pred_first_year, window.pred_last_year,
             '{:,}'.format(int(new.sum()))))
    if window.y == 1 and int(old.sum()) != int(new.sum()):
        print('  ^ WARNING: y=1, so these two counts should be identical. '
              'They are not. Investigate before trusting this run.')
    per_year = {}
    for yr in range(window.pred_first_year, window.pred_last_year + 1):
        lo = pd.Timestamp('%d-01-01' % yr)
        hi = pd.Timestamp('%d-12-31' % yr)
        ids = set(ev_target.loc[(ev_target['StartTime'] >= lo)
                                & (ev_target['StartTime'] <= hi),
                                'PatientID'].astype(str).unique())
        per_year[yr] = int(d['PatientID'].astype(str).isin(ids).sum())
    print('          cohort positives by outcome year: %s'
          % '  '.join('%d:%s' % (y, '{:,}'.format(n))
                      for y, n in sorted(per_year.items())))
    zero = [str(y) for y, n in sorted(per_year.items()) if n == 0]
    if zero:
        print('  ^ WARNING: outcome year(s) %s contribute ZERO positives. '
              'Those years are labelling real strokes as 0. See STATUS.md '
              'section 5 on the reporting cliff after 2022.' % ', '.join(zero))
    d = d.copy()
    d['label'] = new.values
    return d, per_year


# ===========================================================================
# Fitting -- with an HONEST early-stopping split
# ===========================================================================
def fit_model(train_df, feature_cols, params, seed, es_frac=0.15, quiet=False):
    """Fit one XGBoost model, early-stopping on patients held out of the fit.

    run_cv (predict_with_patterns.py:561) passes the VALIDATION fold as the
    early-stopping eval_set and then scores that same fold at :563, so the tree
    count is chosen on the number being reported. STATUS.md section 6 item 8
    records the consequence: "CV val AUC is optimistic".

    Here the eval_set is carved out of the TRAINING patients instead, so the
    validation fold (and later the 30% test set) stays untouched by model
    selection. Costs es_frac of the training rows; buys a CV number that means
    what it says.

    Falls back to no early stopping if the held-out slice has no positives --
    better a fixed tree count than a silent eval_set that cannot early-stop.
    """
    from sklearn.model_selection import train_test_split
    pats = np.array(sorted(train_df['PatientID'].unique()))
    y_by_pat = (train_df.groupby('PatientID')['label'].max()
                .reindex(pats).fillna(0).astype(int).values)
    p = dict(params)

    fit_pats, es_pats = pats, np.array([])
    if len(pats) >= 20 and y_by_pat.sum() >= 2 and es_frac > 0:
        strat = y_by_pat if y_by_pat.sum() >= 2 and (len(pats) - y_by_pat.sum()) >= 2 else None
        fit_pats, es_pats = train_test_split(
            pats, test_size=es_frac, random_state=seed, stratify=strat)

    fit = train_df[train_df['PatientID'].isin(set(fit_pats))]
    es = train_df[train_df['PatientID'].isin(set(es_pats))] if len(es_pats) else fit.iloc[:0]

    if len(es) == 0 or es['label'].sum() == 0 or fit['label'].sum() == 0:
        p['early_stopping_rounds'] = None       # make_xgb pops it; None disables
        m = P.make_xgb(fit['label'] if len(fit) else train_df['label'], p, seed)
        src = train_df if len(es) == 0 else fit
        m.fit(src[feature_cols], src['label'], verbose=False)
        if not quiet:
            print('      fit on %s rows, NO early stopping (no positives in '
                  'the held-out slice)' % '{:,}'.format(len(src)))
        return m
    m = P.make_xgb(fit['label'], p, seed)
    m.fit(fit[feature_cols], fit['label'],
          eval_set=[(es[feature_cols], es['label'])], verbose=False)
    if not quiet:
        best = getattr(m, 'best_iteration', None)
        print('      fit on %s rows, early stopping on %s held-out rows'
              '%s' % ('{:,}'.format(len(fit)), '{:,}'.format(len(es)),
                      ' (best_iteration=%s)' % best if best is not None else ''))
    return m


def feature_set(pattern_names, args, train_df):
    """Static features + this fold's patterns, in a stable order."""
    cols = list(P.STATIC_FEATURE_NAMES)
    if args.add_prior_stroke_feature:
        cols.append('Prior_Ischemic_Stroke')
    if args.add_chadsvasc:
        cols.append('CHA2DS2_VASc')
    cols = [c for c in cols if c in train_df.columns]
    cols += [p for p in pattern_names if p in train_df.columns]
    assert 'label' not in cols and '__event_count' not in cols
    return cols


# ===========================================================================
# Main
# ===========================================================================
def build_arg_parser():
    ap = argparse.ArgumentParser(
        description='Single-window stroke prediction: one fixed (k, y) window '
                    'per patient, 70/30 patient split, discovery re-run inside '
                    'every CV fold.')
    ap.add_argument('--data-dir', default=None,
                    help='Holds raw_patient_data.csv and df_Noac_QA.csv.')
    ap.add_argument('--results-dir', default=None,
                    help='pipeline2 results tree holding <KS>-<KE>_*_patterns/.')
    ap.add_argument('--out-dir', default=None,
                    help='Default: ./output/single_window')
    ap.add_argument('--config', default=None,
                    help='Default: ./config_single.yaml')
    ap.add_argument('--k', type=int, default=None, help='Observation YEARS.')
    ap.add_argument('--y', type=int, default=None, help='Outcome YEARS.')
    ap.add_argument('--start-year', type=int, default=None,
                    help='First observation year.')
    ap.add_argument('--check', action='store_true',
                    help='Cohort, labels and the split only. No training, and '
                         'the 30% test set is never scored.')
    ap.add_argument('--no-patterns', action='store_true',
                    help='Static-features control on the IDENTICAL cohort. '
                         'The ALL matrix is still read, for the cohort.')
    ap.add_argument('--p3-event-counts', default=None, metavar='CSV',
                    help='Real per-window event counts from p3_denominator.py. '
                         'Required if features.rate_normalize is true.')
    ap.add_argument('--alive-at-prediction-start', action='store_true',
                    help='Drop patients who died before the outcome window '
                         'opens. STATUS.md 5g.')
    ap.add_argument('--chronic-persistent', action='store_true',
                    help='Drop the interval-closure rule on comorbidities. '
                         'STATUS.md 3a mechanism 2.')
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--exclude-prior-stroke', action='store_true')
    g.add_argument('--add-prior-stroke-feature', action='store_true',
                   help='STATUS.md 6 item 6: the CHA2DS2-VASc comparator gets '
                        'prior stroke either way, so omitting this makes the '
                        'comparison unfair to the model.')
    ap.add_argument('--add-chadsvasc', action='store_true')
    ap.add_argument('--female-sex-value', type=int, default=2, metavar='CODE')
    ap.add_argument('--limit-patients', type=int, default=None, metavar='N',
                    help='Subsample for a smoke test. Rates stay valid, counts '
                         'do not.')
    ap.add_argument('--keep-empty-features', action='store_true')
    ap.add_argument('--min-matched', type=int, default=None, metavar='N',
                    help='Override matching.min_matched, the hard floor on how '
                         'many patterns a fold must keep. Lower it ONLY with a '
                         'reason you are willing to write down: below this the '
                         'model is static-features-only wearing a few empty '
                         'pattern columns. Used by the synthetic fixture, where '
                         'the vocabulary is deliberately tiny.')
    ap.add_argument('--es-frac', type=float, default=0.15, metavar='F',
                    help='Share of TRAINING patients held out for early '
                         'stopping. 0 disables early stopping entirely.')
    ap.add_argument('--no-plots', action='store_true')
    ap.add_argument('--write-splits', action='store_true',
                    help='Write the development + fold-train patient lists '
                         'for per-fold YES/NO mining, then stop. Needs only '
                         'the ALL matrix. Trains nothing.')
    ap.add_argument('--splits-dir', default=None,
                    help='Default: <results-dir>/splits_<KS>-<KE>_y<Y>')
    return ap


# ===========================================================================
# STRICT: per-fold mining legs and the leak guard
# ===========================================================================
def id_digest(ids):
    """Same digest as run_subset_mining.py: sha256 of sorted ids, one per line."""
    return hashlib.sha256('\n'.join(sorted(str(i) for i in ids))
                          .encode('utf-8')).hexdigest()


def tag_for(name, y):
    """Results-folder tag. y is in it because KS-KE alone does not fix y."""
    return 'y%d%s' % (y, name)                  # y3fold1 .. y3fold5, y3dev


def tagged_leg(results_dir, window, leg, tag, cfg):
    c = dict(cfg)
    c['results_prefix'] = cfg.get('results_prefix', '') + tag + '_'
    return leg_path(results_dir, window, leg, c)


def pattern_header(path):
    return [c for c in read_header(path) if c not in ('id', 'PatientID')]


def load_subset_legs(results_dir, window, tag, ids, y, cfg):
    """Read one tag's YES/NO matrices and PROVE they were mined on `ids` only."""
    want = id_digest(ids)
    out = {}
    for leg in ('YES', 'NO'):
        p = tagged_leg(results_dir, window, leg, tag, cfg)
        man_p = os.path.join(os.path.dirname(str(p)), 'subset_manifest.json')
        if not os.path.exists(man_p):
            sys.exit('LEAK GUARD: %s has no subset_manifest.json, so it was not '
                     'mined by run_subset_mining.py on a patient list.' % p)
        with open(man_p) as fh:
            man = json.load(fh)
        if man.get('listed_sha256') != want or int(man.get('y_years', -1)) != y:
            sys.exit('LEAK GUARD: %s %s was mined on a DIFFERENT patient list '
                     '(or y) than the %d patients this run expects for %s.\n'
                     'Re-run --write-splits and re-mine this tag.'
                     % (tag, leg, len(ids), tag))
        df, cols = read_matrix(p, label=leg)
        extra = set(df['PatientID']) - set(ids)
        if extra:
            sys.exit('LEAK GUARD: %d patient(s) in %s %s are outside its '
                     'patient list.' % (len(extra), tag, leg))
        out[leg] = (df, cols)
    (yes_df, yes_cols), (no_df, no_cols) = out['YES'], out['NO']
    vocab = align_vocab(yes_df, yes_cols, no_df, no_cols)
    print('      %s: mined on %s listed patients only (manifest verified), '
          'vocabulary %s' % (tag, '{:,}'.format(len(ids)),
                             '{:,}'.format(len(vocab))))
    return yes_df, no_df, vocab


def subsample(raw_df, ev_target, n, seed):
    """--limit-patients, keeping the positive rate. Ported from
    predict_with_patterns.main():908-922 so a smoke test behaves the same."""
    ids = pd.Index(raw_df['PatientID'].unique())
    if n >= len(ids):
        return raw_df
    pos = set(ev_target['PatientID'].unique())
    pos_ids = [p for p in ids if p in pos]
    neg_ids = [p for p in ids if p not in pos]
    rng = np.random.RandomState(seed)
    frac = n / float(len(ids))
    n_pos = min(len(pos_ids), max(1, int(round(len(pos_ids) * frac))))
    n_neg = min(len(neg_ids), n - n_pos)
    keep = set(rng.choice(pos_ids, n_pos, replace=False).tolist())
    if n_neg > 0:
        keep |= set(rng.choice(neg_ids, n_neg, replace=False).tolist())
    print('  --limit-patients: kept %s patients' % '{:,}'.format(len(keep)))
    return raw_df[raw_df['PatientID'].isin(keep)].copy()


def align_vocab(yes_df, yes_cols, no_df, no_cols):
    """Give both matrices the same pattern columns, missing ones as 0.

    run_discovery.main():187-191 does exactly this before testing. A pattern
    mined in the YES cohort but not the NO cohort has genuinely zero
    occurrences there, and the Z-test needs the column to exist to say so.
    """
    vocab = sorted(set(yes_cols) | set(no_cols))
    for df, cols in ((yes_df, yes_cols), (no_df, no_cols)):
        missing = [c for c in vocab if c not in cols]
        if missing:
            zeros = pd.DataFrame(0, index=df.index, columns=missing,
                                 dtype=np.int32)
            for c in missing:
                df[c] = zeros[c]
    return vocab


def pattern_overlap(fold_sets):
    """How much the folds agree. Five disjoint sets mean the selection is noise."""
    if not fold_sets:
        return 0, 0, {}
    common = set(fold_sets[0])
    union = set()
    for s in fold_sets:
        common &= set(s)
        union |= set(s)
    counts = {}
    for s in fold_sets:
        for p in s:
            counts[p] = counts.get(p, 0) + 1
    return len(common), len(union), counts


def main():
    args = build_arg_parser().parse_args()

    cfg_path = args.config if args.config else str(ROOT / 'config_single.yaml')
    cfg, cfg_src = C.load_config(cfg_path)
    sw = cfg.get('single_window', {}) or {}
    k = args.k if args.k is not None else int(sw.get('k', 7))
    y = args.y if args.y is not None else int(sw.get('y', 3))
    start_year = (args.start_year if args.start_year is not None
                  else int(sw.get('start_year', 2013)))
    window = SingleWindow(start_year, k, y)

    target_event = cfg.get('target_event', 'Ischemic_Stroke')
    label_name = cfg.get('target_label', 'Stroke')
    use_patterns = (bool(cfg['features'].get('use_patterns', True))
                    and not args.no_patterns)
    rate_normalize = bool(cfg['features'].get('rate_normalize', False))
    seed = int(cfg['split']['random_state'])
    test_size = float(cfg['split']['test_size'])
    n_folds = int(cfg['prediction']['n_folds'])
    min_matched = (args.min_matched if args.min_matched is not None
                   else int(cfg.get('matching', {}).get('min_matched', 10)))

    data_dir = Path(args.data_dir) if args.data_dir else ROOT / 'data'
    # Defaults keep everything inside this experiment's folder.
    results_dir = (Path(args.results_dir) if args.results_dir
                   else Path(_EXP) / 'mining')
    out_dir = (Path(args.out_dir) if args.out_dir
               else Path(_EXP) / 'output' / ('strict_k%dy%d' % (k, y)
                                             + ('_static' if args.no_patterns
                                                else '')))
    plots_dir = out_dir / 'plots'
    plots_dir.mkdir(parents=True, exist_ok=True)

    print(BAR)
    print('%s PREDICTION - SINGLE WINDOW, patient-level separation'
          % label_name.upper())
    print(BAR)
    print('  config  : %s' % cfg_src)
    print('  window  : %s' % window.describe())
    print('  obs     : %s .. %s' % (window.obs_start_ts.date(),
                                    window.obs_end_ts.date()))
    print('  outcome : %s .. %s' % (window.pred_start_ts.date(),
                                    window.pred_end_ts.date()))
    print('  split   : %.0f%% development (%d-fold CV) / %.0f%% test, '
          'stratified on the label, by PATIENT'
          % (100 * (1 - test_size), n_folds, 100 * test_size))
    print('  features: static%s' % (' + TIRP patterns, rediscovered per fold'
                                    if use_patterns else ' only (--no-patterns)'))
    print('  output  : %s' % out_dir)
    print('  NOTE    : discovery and prediction share the same calendar years.')
    print('            Separation is by PATIENT, not by time. This is NOT the')
    print('            cutoff design of ../config.yaml.')

    # --- [1] data --------------------------------------------------------
    print('\n[1] Loading data')
    raw_df, noac_df = P.load_raw_data(data_dir)
    ev_target = raw_df[raw_df['ConceptName'] == target_event]
    if ev_target.empty:
        sys.exit('ERROR: no %s rows in the export.' % target_event)
    yrs = ev_target['StartTime'].dt.year.value_counts().sort_index()
    print('\n  %s per year (a sharp drop in the final year = incomplete):'
          % target_event)
    print('   ' + '  '.join('%d:%s' % (int(yy), '{:,}'.format(n))
                            for yy, n in yrs.items() if not pd.isna(yy)))
    if args.limit_patients:
        raw_df = subsample(raw_df, ev_target, args.limit_patients, seed)
        ev_target = raw_df[raw_df['ConceptName'] == target_event]

    deaths = raw_df[raw_df['ConceptName'] == P.DEATH_CONCEPT]
    death_date = (deaths.groupby('PatientID')['StartTime'].min()
                  if not deaths.empty else pd.Series(dtype='datetime64[ns]'))

    # --- [2] the mining legs ---------------------------------------------
    print('\n[2] Mining legs for window %s' % window.name)
    all_path = leg_path(results_dir, window, 'ALL', cfg)
    cand = []
    tags = ([tag_for('fold%d' % i, y) for i in range(1, n_folds + 1)]
            + [tag_for('dev', y)])
    load_legs = use_patterns and not (args.check or args.write_splits)
    if use_patterns and not load_legs:
        print('  per-fold YES/NO legs NOT read (%s): cohort and split only.'
              % ('--write-splits' if args.write_splits else '--check'))
    if load_legs:
        missing = [str(tagged_leg(results_dir, window, leg, t, cfg))
                   for t in tags for leg in ('YES', 'NO')
                   if not os.path.exists(str(tagged_leg(results_dir, window,
                                                        leg, t, cfg)))]
        if missing:
            print('\nMissing per-fold mining legs (%d of %d):' % (len(missing),
                                                                 2 * len(tags)))
            for m_ in missing:
                print('  ' + m_)
            sys.exit('Run --write-splits, then the YES/NO mining commands it '
                     'prints (mining_commands.txt), then this again.')
        if not os.path.exists(str(all_path)):
            sys.exit('Missing ALL matrix: %s' % all_path)
        all_header = read_header(all_path)
        union = set()
        for t in tags:
            for leg in ('YES', 'NO'):
                union |= set(pattern_header(tagged_leg(results_dir, window,
                                                       leg, t, cfg)))
        allc = set(all_header[1:])
        cand = sorted(union & allc)
        print('  vocabulary: union of %d per-fold YES|NO vocabularies %s '
              'patterns | ALL matrix %s columns | reachable %s'
              % (len(tags), '{:,}'.format(len(union)), '{:,}'.format(len(allc)),
                 '{:,}'.format(len(cand))))
        print('  ^ each fold still tests ONLY its own vocabulary; the union '
              'just decides which ALL columns are read.')
        if len(cand) < min_matched:
            print('\n' + '!' * 72)
            print('STOP: only %d frozen-eligible pattern(s) exist in the ALL '
                  'matrix (min_matched=%d).' % (len(cand), min_matched))
            print('The model would be static-features-only with a few empty')
            print('pattern columns. Most likely cause: --cohort all was mined')
            print('with an MVS that is a high absolute bar over the full')
            print('population. Report this rather than working around it.')
            print('!' * 72)
            return 1
        all_df, _ = read_matrix(all_path, usecols=cand, label='ALL')
    else:
        all_df, _ = read_matrix(all_path, usecols=[], label='ALL')
        if not use_patterns:
            print('  patterns DISABLED (--no-patterns); the ALL matrix is still '
                  'read so the cohort is identical to the with-patterns run.')

    # --- [3] features ----------------------------------------------------
    print('\n[3] Building features (cohort FROM the ALL matrix, STATUS.md 3a)')
    d = P.build_features(window, raw_df, noac_df, target_event,
                         args.chronic_persistent,
                         pattern_df=all_df, pattern_names=None,
                         restrict_to_matrix=True, cohort_from_matrix=True)

    # --- [4] the label, over the real y-year range -----------------------
    d, per_year = relabel_outcome(d, ev_target, window)

    # --- [5] alive at the start of the outcome window --------------------
    dd = d['PatientID'].map(death_date)
    dead_before = dd.notna() & (dd < window.pred_start_ts)
    n_db = int(dead_before.sum())
    if n_db:
        print('  DEATH   died before %s: %s of %s (%.1f%%)%s'
              % (window.pred_start_ts.date(), '{:,}'.format(n_db),
                 '{:,}'.format(len(d)), 100.0 * n_db / len(d),
                 '  - REMOVED' if args.alive_at_prediction_start
                 else '  - kept, and labelled 0 by construction'))
    if args.alive_at_prediction_start and n_db:
        d = d[~dead_before].reset_index(drop=True)
        print('          -> %s patients remain, %s positive (%.2f%%)'
              % ('{:,}'.format(len(d)), '{:,}'.format(int(d['label'].sum())),
                 100.0 * d['label'].mean()))

    # --- [6] prior stroke + the comparator -------------------------------
    # run_single_window_outcome.py (made by make_outcome_script.py): the prior
    # event is its own config key, so a non-stroke outcome keeps prior stroke.
    prior_event = cfg.get('prior_event', target_event)
    print('  PRIOR   event = %s' % prior_event)
    ev_prior = raw_df[raw_df['ConceptName'] == prior_event]
    prior_ids = set(ev_prior.loc[
        (ev_prior['StartTime'] >= window.obs_start_ts)
        & (ev_prior['StartTime'] <= window.obs_end_ts), 'PatientID'].unique())
    is_prior = d['PatientID'].isin(prior_ids)
    print('  PRIOR   stroke during the observation window: %s patients'
          % '{:,}'.format(int(is_prior.sum())))
    if args.exclude_prior_stroke:
        d = d[~is_prior].reset_index(drop=True)
        is_prior = d['PatientID'].isin(prior_ids)
        print('          --exclude-prior-stroke -> %s patients'
              % '{:,}'.format(len(d)))
    if args.add_prior_stroke_feature:
        d['Prior_Ischemic_Stroke'] = is_prior.astype(int).values
    score, _sdiag = P.compute_chadsvasc(d, args.female_sex_value, is_prior)
    d['CHA2DS2_VASc'] = score.values

    if args.p3_event_counts:
        d['__event_count'] = P._p3_remap(args.p3_event_counts, window.name, d)

    # --- [7] pattern columns, one merge for the whole run ----------------
    if use_patterns and cand:
        d = d.merge(all_df[['PatientID'] + cand], on='PatientID', how='left')
        d[cand] = d[cand].fillna(0)

    d['window_id'] = window.name
    assert d['PatientID'].is_unique, \
        'This design is one row per patient; %d duplicate(s) found.' % (
            len(d) - d['PatientID'].nunique())
    print('  COHORT  %s patients, %s positive (%.2f%%), exactly one row each'
          % ('{:,}'.format(len(d)), '{:,}'.format(int(d['label'].sum())),
             100.0 * d['label'].mean()))
    if any(P.REJECTS.values()):
        print('  rejected demographics (now NaN): %s'
              % ', '.join('%s=%s' % (kk, '{:,}'.format(vv))
                          for kk, vv in P.REJECTS.items() if vv))
    if int(d['label'].sum()) < 2 * n_folds:
        sys.exit('Only %d positive(s) in the whole cohort; %d-fold CV on a '
                 '70%% split is not meaningful.' % (int(d['label'].sum()), n_folds))

    # --- [8] the 70 / 30 patient split -----------------------------------
    from sklearn.model_selection import KFold, train_test_split
    from sklearn.metrics import (brier_score_loss, precision_recall_curve,
                                 roc_auc_score)

    print('\n[4] Patient split  %.0f%% development / %.0f%% test'
          % (100 * (1 - test_size), 100 * test_size))
    pats = np.array(sorted(d['PatientID'].unique()))
    lab_by_pat = d.set_index('PatientID')['label'].reindex(pats).astype(int).values
    dev_ids, test_ids = train_test_split(pats, test_size=test_size,
                                         stratify=lab_by_pat, random_state=seed)
    dev_ids, test_ids = set(dev_ids.tolist()), set(test_ids.tolist())
    assert not (dev_ids & test_ids)
    dev = d[d['PatientID'].isin(dev_ids)].reset_index(drop=True)
    test = d[d['PatientID'].isin(test_ids)].reset_index(drop=True)
    print('  development %s patients, %s positive (%.2f%%)'
          % ('{:,}'.format(len(dev)), '{:,}'.format(int(dev['label'].sum())),
             100.0 * dev['label'].mean()))
    print('  test        %s patients, %s positive (%.2f%%)   <- NOT READ AGAIN '
          'UNTIL THE FINAL MODEL IS FROZEN'
          % ('{:,}'.format(len(test)), '{:,}'.format(int(test['label'].sum())),
             100.0 * test['label'].mean()))

    # --- STRICT: the folds are fixed HERE, before any mining ------------
    dev_pats = np.array(sorted(dev['PatientID'].unique()))
    kf = KFold(n_splits=n_folds, shuffle=True, random_state=seed)
    folds = []
    for tr_i, vl_i in kf.split(dev_pats):
        tr_ids = set(dev_pats[tr_i].tolist())
        vl_ids = set(dev_pats[vl_i].tolist())
        assert not (tr_ids & vl_ids)
        assert not (tr_ids & test_ids) and not (vl_ids & test_ids)
        folds.append((tr_ids, vl_ids))
    subsets = dict((tag_for('fold%d' % i, y), tr)
                   for i, (tr, _vl) in enumerate(folds, 1))
    subsets[tag_for('dev', y)] = dev_ids
    for t_, ids_ in subsets.items():
        assert not (ids_ & test_ids), '%s contains a test patient' % t_

    if args.write_splits:
        splits_dir = (args.splits_dir if args.splits_dir else
                      os.path.join(str(results_dir),
                                   'splits_%s_y%d' % (window.name, y)))
        splits_dir = os.path.abspath(splits_dir)   # never Path.resolve (Z: share)
        os.makedirs(splits_dir, exist_ok=True)
        cmds = ['REM Run from this experiment\'s scripts\\ folder',
                'REM One command per line; each mines YES/NO on ONE list only.']
        print('\n[STRICT] writing patient lists -> %s' % splits_dir)
        for t_ in tags:
            fpath = os.path.join(splits_dir, t_ + '.txt')
            with open(fpath, 'w') as fh:
                fh.write('\n'.join(sorted(subsets[t_])) + '\n')
            n_pos = int(d[d['PatientID'].isin(subsets[t_])]['label'].sum())
            print('  %-9s %7s patients (%s stroke)  sha256 %s'
                  % (t_, '{:,}'.format(len(subsets[t_])), '{:,}'.format(n_pos),
                     id_digest(subsets[t_])[:12]))
            cmds.append('python run_subset_mining.py --data-dir .\\data '
                        '--k %d --y %d --start-year %d --patients "%s" --tag %s '
                        '--results-dir "%s"'
                        % (k, y, start_year, fpath, t_,
                           os.path.abspath(str(results_dir))))
        with open(os.path.join(splits_dir, 'mining_commands.txt'), 'w') as fh:
            fh.write('\n'.join(cmds) + '\n')
        print('\n  The 30%% test set (%s patients) is in NO list and is never '
              'mined.' % '{:,}'.format(len(test_ids)))
        print('  Next: the %d commands in %s'
              % (len(tags), os.path.join(splits_dir, 'mining_commands.txt')))
        for c_ in cmds[2:]:
            print('    ' + c_)
        return 0

    # --- P3, with the development median as K_smooth ---------------------
    k_smooth = float(dev['__event_count'].median())
    if use_patterns and rate_normalize and cand:
        if k_smooth <= 0:
            sys.exit(
                '\nP3 ABORT: K_smooth = %.0f, so every pattern column would be\n'
                'divided by zero. __event_count counts rows in the slim static\n'
                'export and is 0 for most of a matrix-derived cohort.\n'
                'See STATUS.md 5g. Either:\n'
                '  1. python ../p3_denominator.py --data-dir <...>   then pass\n'
                '     --p3-event-counts output/audit/p3_event_counts.csv\n'
                '  2. set  features.rate_normalize: false  in config_single.yaml\n'
                % k_smooth)
        print('  P3 rate normalisation on %d pattern column(s) '
              '(K_smooth = development median event count = %.0f)'
              % (len(cand), k_smooth))
        dev = P.rate_normalize_patterns(dev, cand, k_smooth)
        test = P.rate_normalize_patterns(test, cand, k_smooth)
    elif use_patterns and cand:
        print('  P3 rate normalisation OFF - raw pattern counts '
              '(config features.rate_normalize=false, STATUS.md 5g)')

    # --- NaN policy, identical to the cutoff design ----------------------
    keep_nan = {'Age', 'Sex', 'NOAC_Quality_Score', 'CHA2DS2_VASc'}
    all_feature_names = feature_set(cand if use_patterns else [], args, dev)
    for frame in (dev, test):
        fill = [c for c in list(all_feature_names) + ['__event_count']
                if c in frame.columns and c not in keep_nan]
        frame[fill] = frame[fill].fillna(0)

    dropped = []
    if not args.keep_empty_features:
        static_names = [c for c in all_feature_names
                        if P.get_feature_type(c) != 'Pattern']
        dropped = [c for c in static_names if dev[c].nunique(dropna=True) <= 1]
        if dropped:
            print('  dropped %d constant static feature(s) (development set): %s'
                  % (len(dropped), ', '.join(dropped)))

    dev_auc_chads = P.report_chadsvasc(dev['CHA2DS2_VASc'], dev['label'],
                                       '(development set)')

    if args.check:
        print('\n--check requested: stopping before any training. The test set '
              'was never scored.')
        return 0

    # --- [5] cross-validation inside the development set -----------------
    print('\n[5] %d-fold cross-validation on the development set' % n_folds)
    print('    Pattern discovery is re-run inside every fold, on that fold\'s')
    print('    TRAINING patients only, so validation patients never influence')
    print('    which patterns are selected.')
    print('    STRICT: the patterns were also MINED on that fold\'s training')
    print('    patients only (its own YES/NO legs, manifest-verified).')
    fold_rows, fold_sets, oof = [], [], []
    xgb_params = dict(cfg['xgb_params'])

    for i, (tr_ids, vl_ids) in enumerate(folds, 1):
        assert not (tr_ids & vl_ids), 'Fold %d: a patient is in both halves' % i
        tr = dev[dev['PatientID'].isin(tr_ids)]
        vl = dev[dev['PatientID'].isin(vl_ids)]
        print('  --- fold %d: train %s / validate %s patients ---'
              % (i, '{:,}'.format(len(tr)), '{:,}'.format(len(vl))))
        if tr['label'].sum() == 0 or vl['label'].sum() == 0:
            print('      SKIPPED (no positives on one side)')
            continue

        names = []
        stats = {}
        if use_patterns:
            yes_df, no_df, vocab = load_subset_legs(
                results_dir, window, tag_for('fold%d' % i, y), tr_ids, y, cfg)
            frozen, stats = discover(yes_df, no_df, vocab, tr_ids, cfg)
            del yes_df, no_df
            kept, n_frozen, n_avail = reconcile(frozen, cand, cfg)
            names = kept['pattern'].astype(str).tolist()
            print('      reconcile: %d frozen -> %d in the ALL matrix -> %d kept'
                  % (n_frozen, n_avail, len(names)))
            if len(names) < min_matched:
                sys.exit('Fold %d kept only %d pattern(s) (min_matched=%d). '
                         'Report this rather than working around it.'
                         % (i, len(names), min_matched))
            fold_sets.append(names)

        cols = [c for c in feature_set(names, args, tr) if c not in dropped]
        m = fit_model(tr, cols, xgb_params, seed, args.es_frac)
        pr = m.predict_proba(vl[cols])[:, 1]
        auc = float(roc_auc_score(vl['label'], pr))
        tr_pr = m.predict_proba(tr[cols])[:, 1]
        tr_auc = float(roc_auc_score(tr['label'], tr_pr))
        print('      train AUC=%.4f  VAL AUC=%.4f  gap=%.4f  (%d features)'
              % (tr_auc, auc, tr_auc - auc, len(cols)))
        fold_rows.append({'fold': i, 'n_train': len(tr), 'n_val': len(vl),
                          'n_features': len(cols), 'n_patterns': len(names),
                          'train_auc': tr_auc, 'val_auc': auc,
                          'train_val_gap': tr_auc - auc,
                          'frozen': stats.get('frozen', 0),
                          'fdr_significant': stats.get('fdr_significant', 0)})
        oof.append(pd.DataFrame({'PatientID': vl['PatientID'].values,
                                 'label': vl['label'].values, 'proba': pr}))

    if not fold_rows:
        sys.exit('Every fold was skipped for lack of positives.')
    cv_df = pd.DataFrame(fold_rows)
    oof_df = pd.concat(oof, ignore_index=True)
    print('\n  CV validation AUC: %.4f +/- %.4f over %d fold(s)'
          % (cv_df['val_auc'].mean(), cv_df['val_auc'].std(), len(cv_df)))
    print('  (honest: early stopping used patients held out of each fold\'s '
          'training set, never the validation fold. STATUS.md 6 item 8.)')

    n_common, n_union, counts = pattern_overlap(fold_sets)
    if use_patterns:
        in_all = sum(1 for v in counts.values() if v == len(fold_sets))
        print('  pattern stability: %d pattern(s) selected by ALL %d folds, '
              '%d by at least one' % (in_all, len(fold_sets), n_union))
        if len(fold_sets) and in_all == 0:
            print('  ^ WARNING: no pattern is common to every fold. The '
                  'selection is unstable; treat any pattern-level claim with '
                  'suspicion.')

    # The F1 threshold comes from OUT-OF-FOLD development predictions, never
    # from the test set. predict_with_patterns.run_cv:578-580 picks it on the
    # test set, which is why STATUS.md 6 item 2 calls precision/recall/F1
    # optimistic there. Here they are not.
    prec, rec, thr = precision_recall_curve(oof_df['label'], oof_df['proba'])
    f1 = 2 * (prec * rec) / (prec + rec + 1e-10)
    best = int(np.argmax(f1))
    threshold = float(thr[best]) if best < len(thr) else 0.5
    print('  F1 threshold chosen on out-of-fold DEVELOPMENT predictions: %.4f'
          % threshold)

    # --- [6] the final model, on the whole development set ---------------
    print('\n[6] Final model: discovery + fit on the COMPLETE development set')
    final_names, final_kept = [], None
    if use_patterns:
        yes_df, no_df, vocab = load_subset_legs(
            results_dir, window, tag_for('dev', y), dev_ids, y, cfg)
        frozen_full, full_stats = discover(yes_df, no_df, vocab, dev_ids, cfg,
                                           indent='  ')
        final_kept, n_frozen, n_avail = reconcile(frozen_full, cand, cfg)
        final_names = final_kept['pattern'].astype(str).tolist()
        print('  reconcile: %d frozen -> %d in the ALL matrix -> %d kept'
              % (n_frozen, n_avail, len(final_names)))
        if len(final_names) < min_matched:
            sys.exit('Final model kept only %d pattern(s) (min_matched=%d).'
                     % (len(final_names), min_matched))
        frozen_full.to_csv(out_dir / 'frozen_patterns.csv', index=False)
        final_kept.to_csv(out_dir / 'matched_patterns.csv', index=False)
        print('  -> frozen_patterns.csv (%d), matched_patterns.csv (%d)'
              % (len(frozen_full), len(final_names)))

    feature_cols = [c for c in feature_set(final_names, args, dev)
                    if c not in dropped]
    n_pattern_cols = sum(1 for c in feature_cols
                         if P.get_feature_type(c) == 'Pattern')
    print('  %d features (%d static + %d pattern)'
          % (len(feature_cols), len(feature_cols) - n_pattern_cols,
             n_pattern_cols))
    assert target_event not in feature_cols, 'Label leaked into the feature set'
    model = fit_model(dev, feature_cols, xgb_params, seed, args.es_frac)

    # --- [7] the 30% test set, read once ---------------------------------
    print('\n[7] FINAL EVALUATION on the held-out %.0f%% test set'
          % (100 * test_size))
    proba = model.predict_proba(test[feature_cols])[:, 1]
    y_test = test['label'].values.astype(int)
    test_auc = float(roc_auc_score(y_test, proba))
    brier = float(brier_score_loss(y_test, proba))
    print('  TEST AUC : %.4f' % test_auc)
    print('  Brier    : %.4f   <- NOT interpretable as reported, STATUS.md 6 '
          'item 7' % brier)
    chads_auc = P.report_chadsvasc(test['CHA2DS2_VASc'], test['label'],
                                   '(test set)')

    # --- [8] outputs ------------------------------------------------------
    print('\n[8] Writing outputs')
    cv_df.to_csv(out_dir / 'cv_metrics.csv', index=False)
    oof_df.to_csv(out_dir / 'dev_oof_predictions.csv', index=False)
    pred_df = test[['PatientID', 'window_id', 'label', 'CHA2DS2_VASc']].copy()
    pred_df['pred_proba'] = proba
    pred_df['pred_label'] = (proba >= threshold).astype(int)
    pred_df.to_csv(out_dir / 'test_predictions.csv', index=False)
    if use_patterns and counts:
        pd.DataFrame([{'pattern': p, 'folds_selected': v,
                       'in_final_model': p in set(final_names)}
                      for p, v in sorted(counts.items(), key=lambda t: -t[1])]
                     ).to_csv(out_dir / 'fold_pattern_stability.csv', index=False)

    shap_df = None
    try:
        values, X_sample, shap_df = P.tree_shap([model], test[feature_cols],
                                                feature_cols)
        shap_df.to_csv(out_dir / 'shap_features.csv', index=False)
        comp_df = P.component_level_shap(shap_df)
        if len(comp_df):
            comp_df.to_csv(out_dir / 'shap_components.csv', index=False)
        if not args.no_plots:
            P.save_plots(y_test, proba, threshold, label_name, values, X_sample,
                         shap_df, plots_dir)
    except Exception as exc:                       # pragma: no cover
        print('  SHAP/plots FAILED (%s: %s). Metrics above are unaffected.'
              % (type(exc).__name__, exc))

    by_type = ({} if shap_df is None else
               shap_df.groupby('type')['mean_abs_shap'].sum()
               .sort_values(ascending=False).to_dict())

    (out_dir / 'summary.json').write_text(json.dumps({
        'design': 'single_window_patient_split_STRICT_per_fold_mining',
        'window': window.name, 'k': k, 'y': y,
        'observation_years': [window.obs_start, window.obs_end],
        'outcome_years': [window.pred_first_year, window.pred_last_year],
        'positives_by_outcome_year': dict((str(a), b)
                                          for a, b in per_year.items()),
        'test_size': test_size, 'n_folds': n_folds, 'random_state': seed,
        'use_patterns': bool(use_patterns),
        'rate_normalize': bool(use_patterns and rate_normalize),
        'k_smooth': k_smooth,
        'n_features': len(feature_cols),
        'n_static': len(feature_cols) - n_pattern_cols,
        'n_patterns': n_pattern_cols,
        'patterns_in_every_fold': int(sum(1 for v in counts.values()
                                          if v == len(fold_sets))) if fold_sets else 0,
        'patterns_in_any_fold': int(n_union),
        'dropped_constant_features': dropped,
        'cv_val_auc_mean': float(cv_df['val_auc'].mean()),
        'cv_val_auc_std': float(cv_df['val_auc'].std()),
        'test_auc': test_auc, 'brier': brier,
        'chadsvasc_alone_auc_test': chads_auc,
        'chadsvasc_alone_auc_dev': dev_auc_chads,
        'f1_threshold_source': 'out-of-fold development predictions',
        'f1_threshold': threshold,
        'dev_patients': int(len(dev)), 'test_patients': int(len(test)),
        'dev_positive_rate': float(dev['label'].mean()),
        'test_positive_rate': float(test['label'].mean()),
        'shap_by_type': dict((a, float(b)) for a, b in by_type.items()),
        'rejected_demographics': dict((a, b) for a, b in P.REJECTS.items() if b),
    }, indent=2))

    lines = ['%s PREDICTION - SINGLE WINDOW, patient-level separation'
             % label_name.upper(), '=' * 62, '',
             'window            : %s' % window.describe(),
             'observation       : %d .. %d' % (window.obs_start, window.obs_end),
             'outcome           : %d .. %d' % (window.pred_first_year,
                                               window.pred_last_year),
             'positives by year : %s' % '  '.join(
                 '%d:%s' % (a, '{:,}'.format(b)) for a, b in sorted(per_year.items())),
             'split             : %s development / %s test patients'
             % ('{:,}'.format(len(dev)), '{:,}'.format(len(test))),
             'features          : %d static + %d pattern%s'
             % (len(feature_cols) - n_pattern_cols, n_pattern_cols,
                ' (P3 rate-normalised)' if (use_patterns and rate_normalize)
                else ''),
             '',
             'TEST AUC          : %.4f' % test_auc,
             'CV val AUC        : %.4f +/- %.4f' % (cv_df['val_auc'].mean(),
                                                    cv_df['val_auc'].std()),
             'Brier             : %.4f  (not interpretable, see CAVEATS)' % brier]
    if chads_auc:
        lines.append('CHA2DS2-VASc alone: %.4f   <- the number to beat' % chads_auc)
    if use_patterns and fold_sets:
        lines += ['',
                  'Pattern stability : %d selected by all %d folds, %d by any'
                  % (sum(1 for v in counts.values() if v == len(fold_sets)),
                     len(fold_sets), n_union)]
    if shap_df is not None:
        lines += ['', 'SHAP total by feature type (TreeExplainer, log-odds):']
        for a, b in by_type.items():
            lines.append('  %-12s %.4f' % (a, b))
        lines += ['', 'Top 20 features:', '']
        for _, r in shap_df.head(20).iterrows():
            dv = r['beeswarm_dir']
            lines.append('  [%-11s] %-46s %8.4f  dir=%+.3f %s'
                         % (r['type'], str(r['feature'])[:46],
                            r['mean_abs_shap'], 0.0 if np.isnan(dv) else dv,
                            'stable' if r['sign_stable'] else 'UNSTABLE'))
    lines += ['', 'CAVEATS',
              '  * Discovery and prediction use the SAME calendar years. The',
              '    separation is by patient, not by time. A pattern can',
              '    therefore reflect the same era it is used to predict.',
              '  * Discovery significance is not doing the selecting: with',
              '    occurrences as the unit, nearly everything passes FDR. The',
              '    real filter is the top %d by abs_diff. STATUS.md 6 item 1.'
              % int(cfg['features'].get('n_patterns', 50)),
              '  * Only patients in the mined YES/NO cohorts contribute to',
              '    discovery. NO is a 3x sample of never-stroke patients, so a',
              '    minority of each fold\'s training set drives the test.',
              '  * Competing risk is unhandled: deaths DURING the outcome',
              '    window are not censored.',
              '  * Brier is not calibrated (scale_pos_weight with',
              '    base_score=0.5). Do not quote it. STATUS.md 6 item 7.',
              '  * CCI prior-stroke point only fires via TIA, kept for',
              '    comparability with earlier runs.',
              '',
              'NOT caveats here, unlike the cutoff design:',
              '  * The F1 threshold came from out-of-fold DEVELOPMENT',
              '    predictions, not the test set.',
              '  * Early stopping used patients held out of the training set,',
              '    so CV val AUC is not inflated by tree selection.']
    (out_dir / 'RESULTS.txt').write_text('\n'.join(lines) + '\n')

    # --- screenshot block -------------------------------------------------
    print('\n' + BAR)
    print('%s SINGLE WINDOW - RESULT (screenshot this)' % label_name.upper())
    print(BAR)
    print('  %s' % window.describe())
    print('  %s dev / %s test patients | positives %.2f%% / %.2f%%'
          % ('{:,}'.format(len(dev)), '{:,}'.format(len(test)),
             100.0 * dev['label'].mean(), 100.0 * test['label'].mean()))
    print('  features: %d static + %d pattern%s'
          % (len(feature_cols) - n_pattern_cols, n_pattern_cols,
             ' (P3)' if (use_patterns and rate_normalize) else ''))
    print('  TEST AUC %.4f   CV val %.4f +/- %.4f   Brier %.4f%s'
          % (test_auc, cv_df['val_auc'].mean(), cv_df['val_auc'].std(), brier,
             '   CHA2DS2-VASc %.4f' % chads_auc if chads_auc else ''))
    if shap_df is not None:
        print('')
        print('  SHAP total by type:  '
              + '  '.join('%s %.3f' % (a, b) for a, b in by_type.items()))
        print('')
        print('  %-12s %-40s %9s %7s' % ('type', 'feature', 'mean|SHAP|', 'dir'))
        for _, r in shap_df.head(12).iterrows():
            dv = r['beeswarm_dir']
            print('  %-12s %-40s %9.4f %+7.3f%s'
                  % (r['type'], str(r['feature'])[:40], r['mean_abs_shap'],
                     0.0 if np.isnan(dv) else dv,
                     '' if r['sign_stable'] else ' UNSTABLE'))
    print('')
    print('  Full results in %s' % out_dir)
    print(BAR)
    return 0


if __name__ == '__main__':
    sys.exit(main())
