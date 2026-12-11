"""PATCH: let P3 use a REAL event count, and refuse to divide by zero.

Run AFTER p3_denominator.py reports VERDICT: USABLE. Requires patch_cohort.py
to have been applied first (it edits the same file and asserts on its anchors).

Four edits, none of which change default behaviour:

  1. --p3-event-counts <csv>   new opt-in flag.
  2. _p3_remap()               helper that swaps __event_count for the real
                               per-window count from that CSV, printing the
                               median and the zero share for each window.
  3. call site                 applies it right after window_id is set, so
                               everything downstream (P3, K_smooth, the model)
                               sees the corrected column.
  4. K_smooth guard            HARD STOP if K_smooth <= 0 while P3 is on.

Edit 4 is the one that matters even if you never use the flag. Today
K_smooth = 0 produces inf / NaN in all 50 pattern columns and the run continues
to training on poisoned features, warning twice and stopping for nothing. After
this patch it stops with an explanation and the two ways out.

WHY __event_count IS WRONG (STATUS.md 5g)
-----------------------------------------
It counts rows in raw_patient_data.csv, the SLIM STATIC export - about 5.5 rows
per patient in total. The cohort now comes from the ALL matrix, mined from the
event stream, so 70-76% of patients have no static row dated inside the
observation window and get 0. The old cohort hid this by selecting on exactly
that condition.

USAGE
-----
  python patch_p3.py            # apply
  python patch_p3.py --revert   # restore the backup
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, 'predict_with_patterns.py')
BACKUP = os.path.join(HERE, 'predict_with_patterns.py.prep3')

# ---------------------------------------------------------------- edit 1/4
CLI_OLD = """    ap.add_argument('--cohort-from-matrix', action='store_true',"""
CLI_NEW = """    ap.add_argument('--p3-event-counts', default=None, metavar='CSV',
                    help='Real per-window event counts for the P3 denominator, '
                         'from p3_denominator.py. Without this, P3 uses static '
                         'row counts, which are 0 for most of the cohort.')
    ap.add_argument('--cohort-from-matrix', action='store_true',"""

# ---------------------------------------------------------------- edit 2/4
HELPER_OLD = """# ===========================================================================
# P3 - rate normalisation (ported verbatim from vdi_stroke_v2/pipeline.py)
# ==========================================================================="""
HELPER_NEW = """# ===========================================================================
# P3 - rate normalisation (ported verbatim from vdi_stroke_v2/pipeline.py)
# ===========================================================================
_P3_CACHE = {}


def _p3_remap(path, window_name, d):
    \"\"\"Swap __event_count for the real per-window event count. STATUS.md 5g.

    The default __event_count counts rows in the SLIM STATIC export, which holds
    ~5.5 rows per patient in total, so it is 0 for 70-76% of a matrix-derived
    cohort. p3_denominator.py rebuilds the count from the mining data - symbolic
    intervals, the units KarmaLego actually mines over - and this maps it in.

    Prints the median and the zero share per window, because a denominator that
    is still mostly zero must not be used silently.
    \"\"\"
    if path not in _P3_CACHE:
        t = pd.read_csv(path, dtype={'PatientID': str})
        need = {'window_id', 'PatientID', 'n_events'}
        if not need.issubset(t.columns):
            sys.exit('%s must have columns %s; found %s'
                     % (path, sorted(need), sorted(t.columns)))
        _P3_CACHE[path] = t
        print('  P3 counts file: %s rows over %d window(s)'
              % ('{:,}'.format(len(t)), t['window_id'].nunique()))
    t = _P3_CACHE[path]
    m = t[t['window_id'] == window_name].set_index('PatientID')['n_events']
    if m.empty:
        sys.exit('P3 counts file has no rows for window %s.' % window_name)
    mapped = d['PatientID'].astype(str).map(m)
    n_miss = int(mapped.isna().sum())
    v = mapped.fillna(0).astype(int)
    n_zero = int((v == 0).sum())
    print('  P3 denominator: median %d, zero for %s (%.1f%%)%s'
          % (v.median(), '{:,}'.format(n_zero), 100.0 * n_zero / max(len(v), 1),
             ', %s not in the counts file' % '{:,}'.format(n_miss)
             if n_miss else ''))
    return v.values


# ==========================================================================="""

# ---------------------------------------------------------------- edit 3/4
CALL_OLD = """        d['window_id'] = w.name
        d['obs_end_year'] = w.obs_end"""
CALL_NEW = """        d['window_id'] = w.name
        if args.p3_event_counts:
            d['__event_count'] = _p3_remap(args.p3_event_counts, w.name, d)
        d['obs_end_year'] = w.obs_end"""

# ---------------------------------------------------------------- edit 4/4
GUARD_OLD = """    k_smooth = float(train_full['__event_count'].median())
    if use_patterns and rate_normalize and pattern_cols:"""
GUARD_NEW = """    k_smooth = float(train_full['__event_count'].median())
    if use_patterns and rate_normalize and pattern_cols and k_smooth <= 0:
        sys.exit(
            '\\nP3 ABORT: K_smooth = %.0f, so every pattern column would be\\n'
            'divided by zero and the model would train on inf / NaN.\\n\\n'
            '__event_count counts rows in the slim static export and is 0 for\\n'
            'most of a matrix-derived cohort. See STATUS.md 5g.\\n\\n'
            'Two ways forward:\\n'
            '  1. python p3_denominator.py --data-dir <...>      then re-run with\\n'
            '     --p3-event-counts output\\\\audit\\\\p3_event_counts.csv\\n'
            '  2. set  rate_normalize: false  in config.yaml to run without P3\\n'
            % k_smooth)
    if use_patterns and rate_normalize and pattern_cols:"""

EDITS = [('--p3-event-counts flag', CLI_OLD, CLI_NEW),
         ('_p3_remap helper', HELPER_OLD, HELPER_NEW),
         ('call site remap', CALL_OLD, CALL_NEW),
         ('K_smooth zero guard', GUARD_OLD, GUARD_NEW)]


def revert():
    if not os.path.exists(BACKUP):
        sys.exit('No backup at %s - nothing to revert.' % BACKUP)
    io.open(TARGET, 'w', encoding='utf-8').write(
        io.open(BACKUP, encoding='utf-8').read())
    print('Reverted from %s. patch_cohort.py stays applied.'
          % os.path.basename(BACKUP))
    return 0


def main():
    if '--revert' in sys.argv:
        return revert()
    if not os.path.exists(TARGET):
        sys.exit('Not found: %s\nRun this from the try-tirp-prediction folder.'
                 % TARGET)

    src = io.open(TARGET, encoding='utf-8').read()

    if 'cohort_from_matrix' not in src:
        sys.exit('ABORT: patch_cohort.py has not been applied. Run it first -\n'
                 'this patch assumes its anchors are present.')
    if '_p3_remap' in src:
        print('ALREADY PATCHED. Nothing done. Use --revert to re-apply.')
        return 0

    for name, old, new in EDITS:
        if src.count(old) != 1:
            sys.exit('ABORT: anchor for "%s" found %d times, expected 1.\n'
                     'Nothing was written.' % (name, src.count(old)))

    if not os.path.exists(BACKUP):
        io.open(BACKUP, 'w', encoding='utf-8').write(src)

    out = src
    for name, old, new in EDITS:
        out = out.replace(old, new, 1)
        print('  patched: %s' % name)

    compile(out, TARGET, 'exec')
    io.open(TARGET, 'w', encoding='utf-8').write(out)

    print('')
    print('OK. backup -> %s' % os.path.basename(BACKUP))
    print('')
    print('The K_smooth guard is now live: a run with P3 on and a zero')
    print('denominator STOPS instead of training on inf.')
    print('')
    print('With a validated counts file:')
    print('  python predict_with_patterns.py --data-dir ..\\..\\data_full \\')
    print('      --cohort-from-matrix --alive-at-prediction-start \\')
    print('      --chronic-persistent --add-prior-stroke-feature \\')
    print('      --p3-event-counts output\\audit\\p3_event_counts.csv')
    return 0


if __name__ == '__main__':
    sys.exit(main())
