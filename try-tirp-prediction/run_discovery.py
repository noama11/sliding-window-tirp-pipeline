"""STAGE 1 - significance testing on the DISCOVERY windows only, then freeze.

Derived from vdi_stroke_v2/1_run_discovery.py, with three changes:

1. WINDOW SELECTION. v2 globs EVERY folder under input/2_discovery_patterns/
   (1_run_discovery.py:65) and pools them, so patterns end up selected using
   outcome labels from the very windows the model is later evaluated on. Here
   only windows with `outcome year < cutoff` are read, and every excluded
   window is printed with its reason.

2. MULTIPLE TESTING. v2 applies NO correction at all -- with tens of thousands
   of TIRPs at raw alpha=0.05, ~5% pass by construction. (v1 at least computed
   Bonferroni, vdi_stroke/1_run_discovery.py:168-170, though it too selected on
   the uncorrected flag.) Benjamini-Hochberg FDR is added here and is the
   default selection criterion; `discovery.use_fdr: false` restores v2 behaviour.

3. FREEZE. The selected set is written to output/discovery/frozen_patterns.csv
   with a frozen_meta.json recording the cutoff, the discovery windows and the
   thresholds, so stage 3 cannot silently run against a different set.

The test itself is unchanged from v2: a two-proportion Z-test on pattern
OCCURRENCES out of total occurrences in the group (not on patient counts),
followed by a relative-weight filter.

Run:  python run_discovery.py
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import common as C

ROOT = C.script_dir(__file__)


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------
def _ztest_pair(c1, n1, c2, n2):
    """Pooled two-proportion Z-test. Mirrors statsmodels proportions_ztest."""
    if n1 <= 0 or n2 <= 0:
        return float('nan'), 1.0
    p1, p2 = c1 / float(n1), c2 / float(n2)
    pool = (c1 + c2) / float(n1 + n2)
    var = pool * (1.0 - pool) * (1.0 / n1 + 1.0 / n2)
    if var <= 0:
        return float('nan'), 1.0
    z = (p1 - p2) / math.sqrt(var)
    p = 2.0 * (1.0 - 0.5 * (1.0 + math.erf(abs(z) / math.sqrt(2.0))))
    return z, p


try:
    from statsmodels.stats.proportion import proportions_ztest as _sm_ztest

    def ztest(c1, n1, c2, n2):
        try:
            z, p = _sm_ztest(np.array([c1, c2]), np.array([n1, n2]))
            return float(z), float(p)
        except Exception:
            return _ztest_pair(c1, n1, c2, n2)
except ImportError:                                     # pragma: no cover
    ztest = _ztest_pair


def benjamini_hochberg(pvals, alpha):
    """Return a boolean array: True where the p-value passes BH at `alpha`.

    Step-up: with p_(1)<=...<=p_(m), find the largest k with p_(k) <= k/m*alpha
    and reject every hypothesis up to it.
    """
    p = np.asarray(pvals, dtype=float)
    m = len(p)
    out = np.zeros(m, dtype=bool)
    if m == 0:
        return out
    order = np.argsort(p, kind='mergesort')
    ranked = p[order]
    thresh = (np.arange(1, m + 1) / float(m)) * alpha
    passing = np.nonzero(ranked <= thresh)[0]
    if len(passing):
        out[order[:passing[-1] + 1]] = True
    return out


def relative_weight(df, pattern_cols):
    """Occurrences and share-of-total per pattern. Verbatim from v2 (:37-42)."""
    total = int(df[pattern_cols].sum().sum())
    occ = df[pattern_cols].sum().astype(int)
    rw = (occ / total) if total > 0 else (occ * 0.0)
    return pd.DataFrame({'pattern': pattern_cols, 'occurrences': occ.values,
                         'total_occurrences': total, 'relative_weight': rw.values})


def find_yes_no_files(window_dir):
    """Exactly one *_YES_patterns.csv and one *_NO_patterns.csv. From v2 (:27-34)."""
    yes = sorted(window_dir.glob('*_YES_patterns.csv'))
    no = sorted(window_dir.glob('*_NO_patterns.csv'))
    if len(yes) != 1 or len(no) != 1:
        sys.exit('Expected one *_YES_patterns.csv and one *_NO_patterns.csv in '
                 '%s, found %d YES / %d NO' % (window_dir, len(yes), len(no)))
    return yes[0], no[0]


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(
        description='Significance testing on pre-cutoff discovery windows.')
    ap.add_argument('--input-dir', default=None, help='Default: ./input')
    ap.add_argument('--out-dir', default=None, help='Default: ./output/discovery')
    ap.add_argument('--config', default=None, help='Default: ./config.yaml')
    ap.add_argument('--cutoff', type=int, default=None,
                    help='Override config.yaml cutoff.')
    args = ap.parse_args()

    cfg, cfg_src = C.load_config(args.config)
    if args.cutoff is not None:
        cfg['cutoff'] = args.cutoff
    d = cfg['discovery']
    pos_label, neg_label = d.get('pos_label', 'pos'), d.get('neg_label', 'neg')
    alpha = float(d['alpha'])
    fdr_alpha = float(d.get('fdr_alpha', alpha))
    use_fdr = bool(d.get('use_fdr', True))
    min_weight, top_n = float(d['min_weight']), int(d['top_n'])
    rank_col = d.get('rank_column', 'abs_diff')

    input_dir = Path(args.input_dir) if args.input_dir else ROOT / 'input'
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / 'output' / 'discovery'
    out_dir.mkdir(parents=True, exist_ok=True)
    disc_root = input_dir / '2_discovery_patterns'

    log = []

    def emit(msg=''):
        print(msg)
        log.append(msg)

    emit('=' * 72)
    emit('DISCOVERY - strict temporal separation, cutoff=%d' % cfg['cutoff'])
    emit('=' * 72)
    emit('config: %s' % cfg_src)

    windows = C.window_plan(cfg)
    disc = C.by_role(windows, C.DISCOVERY)
    if not disc:
        sys.exit('No discovery windows with outcome year < cutoff=%d. '
                 'Raise the cutoff.' % cfg['cutoff'])
    emit('discovery windows (outcome year < %d): %s'
         % (cfg['cutoff'], ', '.join(w.name for w in disc)))
    held = C.by_role(windows, C.PREDICTION)
    emit('held for stage 3 (never tested here): %s'
         % (', '.join(w.name for w in held) or 'none'))
    for w in windows:
        if w.role in (C.STRADDLE, C.CENSORED):
            emit('  EXCLUDED %-9s %s' % (w.name, w.reason))

    # --- load ------------------------------------------------------------
    pos_dfs, neg_dfs, used = [], [], []
    for w in disc:
        wd = disc_root / w.discovery_dirname
        if not wd.is_dir():
            emit('  MISSING %s -- run convert_and_match.py first' % wd)
            continue
        yes_path, no_path = find_yes_no_files(wd)
        df_yes, df_no = pd.read_csv(yes_path), pd.read_csv(no_path)
        pos_dfs.append(df_yes)
        neg_dfs.append(df_no)
        used.append(w)
        emit('  %-9s YES %d patients x %d patterns | NO %d x %d'
             % (w.name, len(df_yes), df_yes.shape[1] - 1,
                len(df_no), df_no.shape[1] - 1))
    if not used:
        sys.exit('No discovery windows found under %s.' % disc_root)

    group_pos = pd.concat(pos_dfs, ignore_index=True).fillna(0)
    group_neg = pd.concat(neg_dfs, ignore_index=True).fillna(0)

    id_col = 'id' if 'id' in group_pos.columns else 'PatientID'
    pattern_names = sorted(
        set(c for c in group_pos.columns if c != id_col)
        | set(c for c in group_neg.columns if c != id_col))
    for p in pattern_names:
        if p not in group_pos.columns:
            group_pos[p] = 0
        if p not in group_neg.columns:
            group_neg[p] = 0
    emit('pooled: %s %d rows | %s %d rows | %d unique patterns'
         % (pos_label.upper(), len(group_pos), neg_label.upper(),
            len(group_neg), len(pattern_names)))

    # --- weights + test --------------------------------------------------
    rw_pos = relative_weight(group_pos, pattern_names)
    rw_neg = relative_weight(group_neg, pattern_names)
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
        z, p = ztest(occ_p, tot_p, occ_n, tot_n)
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
    test_df['fdr_significant'] = benjamini_hochberg(
        test_df['z_pvalue'].values, fdr_alpha)
    test_df.to_csv(out_dir / 'all_test_results.csv', index=False)

    emit('tested %d | raw p<%.3g: %d | BH-FDR q<%.3g: %d'
         % (len(test_df), alpha, int(test_df['z_significant'].sum()),
            fdr_alpha, int(test_df['fdr_significant'].sum())))

    sig_col = 'fdr_significant' if use_fdr else 'z_significant'
    significant = test_df[test_df[sig_col]].copy()
    significant.to_csv(out_dir / 'significant_patterns.csv', index=False)

    meaningful = significant[
        (significant['relative_weight_' + pos_label] >= min_weight)
        | (significant['relative_weight_' + neg_label] >= min_weight)
    ].copy().sort_values(rank_col, ascending=False).reset_index(drop=True)
    meaningful.to_csv(out_dir / 'meaningful_patterns.csv', index=False)
    emit('selected on %s | meaningful (weight >= %g): %d'
         % (sig_col, min_weight, len(meaningful)))

    # --- freeze ----------------------------------------------------------
    meaningful.to_csv(out_dir / 'frozen_patterns.csv', index=False)
    meta = {
        'cutoff': int(cfg['cutoff']),
        'relaxed_prediction_start': bool(cfg.get('relaxed_prediction_start')),
        'discovery_windows': [w.name for w in used],
        'discovery_outcome_years': [w.outcome_year for w in used],
        'excluded_windows': dict((w.name, w.reason)
                                 for w in windows if w.role != C.DISCOVERY),
        'alpha': alpha, 'fdr_alpha': fdr_alpha, 'selection': sig_col,
        'min_weight': min_weight, 'rank_column': rank_col,
        'n_tested': int(len(test_df)),
        'n_z_significant': int(test_df['z_significant'].sum()),
        'n_fdr_significant': int(test_df['fdr_significant'].sum()),
        'n_frozen': int(len(meaningful)),
        'top_n_requested_by_stage3': top_n,
    }
    (out_dir / 'frozen_meta.json').write_text(json.dumps(meta, indent=2))

    emit('FROZEN %d patterns -> %s' % (len(meaningful),
                                       out_dir / 'frozen_patterns.csv'))
    if len(meaningful) < top_n:
        emit('NOTE: fewer frozen patterns (%d) than stage 3 asks for (top_n=%d).'
             % (len(meaningful), top_n))
    emit('next: python convert_and_match.py --results-dir <...> --reconcile')
    (out_dir / 'discovery_log.txt').write_text('\n'.join(log) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
