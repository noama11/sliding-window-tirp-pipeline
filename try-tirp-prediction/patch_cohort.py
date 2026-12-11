"""PATCH: add --cohort-from-matrix to predict_with_patterns.py  (STATUS.md 3a fix)

Run once. Edits predict_with_patterns.py in place, after writing a backup.
Refuses to run twice. Changes NO default behaviour - every existing command
produces byte-identical results until you pass the new flag.

WHY
---
The cohort is currently "this patient has a static row dated inside the
observation window", intersected with the window's ALL matrix. That rule reads
raw_patient_data.csv, the SLIM STATIC export (~5.5 rows per patient), where
Date_Ptira is one of the rows. So DYING WRITES A ROW, and dying therefore
RECRUITS a patient into the cohort. They are old, they are label 0 by
construction, and extract_comorbidities then zeroes all 12 of their
comorbidities because their intervals close mid-window.

audit.py measured it (STATUS.md 5d): 50.5% of all cohort rows are patients
already dead when the outcome year opens, and their comorbidity prevalence is
1% of the survivors'. That is the block of low-scoring label-0 rows which made
CHA2DS2-VASc's AUC FALL from 0.7787 to 0.6346 when they were removed.

THE FIX
-------
Take the cohort from the ALL matrix instead - the population that was actually
mined. Membership then depends on having been mined, not on having generated a
newly dated static row, so death stops being an entry criterion.

WHAT TO EXPECT
--------------
The cohort gets MUCH bigger (the six ALL matrices hold ~381k patient-windows
against ~106k today) and the positive rate should FALL toward the literature
rate for AF, roughly 3-5% per year. Today it is 10.73% among the living, which
is about triple - the signature of a cohort recruited by having events.

If the rate does NOT move, the fix did not address the selection and something
else is choosing these patients. That is the number to check first.

WATCH THE P3 DENOMINATOR (STATUS.md 6 item 9)
---------------------------------------------
__event_count counts static rows inside the observation window. Under the new
cohort a patient can legitimately have ZERO, so rate_normalize_patterns divides
their pattern counts by k_smooth alone, inflating them. k_smooth is the median
__event_count, which will also shift. The patch PRINTS how many patients have
zero so the size of this is visible before you interpret any AUC. It does not
change P3 - that is a separate decision, deliberately not bundled in here.

USAGE
-----
  python patch_cohort.py            # apply
  python patch_cohort.py --revert   # restore the backup
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, 'predict_with_patterns.py')
BACKUP = os.path.join(HERE, 'predict_with_patterns.py.pre3a')

# ---------------------------------------------------------------- edit 1/4
SIG_OLD = """def build_features(window, raw_df, noac_df, target_event, chronic_persistent,
                   pattern_df=None, pattern_names=None, restrict_to_matrix=True):"""
SIG_NEW = """def build_features(window, raw_df, noac_df, target_event, chronic_persistent,
                   pattern_df=None, pattern_names=None, restrict_to_matrix=True,
                   cohort_from_matrix=False):"""

# ---------------------------------------------------------------- edit 2/4
PIDS_OLD = """    pids = list(event_counts.index)
    if pattern_df is not None and restrict_to_matrix:
        in_matrix = set(pattern_df['PatientID'])
        kept = [p for p in pids if p in in_matrix]
        dropped = len(pids) - len(kept)
        if dropped:
            print('  %s patient(s) had no row in the ALL matrix -> dropped '
                  '(%.1f%%)' % ('{:,}'.format(dropped), 100.0 * dropped / len(pids)))
        pids = kept"""
PIDS_NEW = """    pids = list(event_counts.index)
    if pattern_df is not None and cohort_from_matrix:
        # STATUS.md 3a FIX. The cohort IS the mined population.
        #
        # The rule below this branch -- "has a static row dated inside the
        # observation window" -- reads the slim static export, where a death
        # writes a Date_Ptira row. Dying therefore RECRUITED a patient into the
        # cohort: audit.py measured 50.5% of rows as people already dead when
        # the outcome year opened, with 1% of the survivors' comorbidity
        # prevalence. Membership now depends on having been MINED instead.
        in_matrix = set(pattern_df['PatientID'])
        have_raw = set(grouped.groups.keys())
        pids = sorted(in_matrix & have_raw)
        no_raw = len(in_matrix) - len(pids)
        if no_raw:
            print('  %s matrix patient(s) have no raw row at all -> dropped '
                  '(%.1f%%)' % ('{:,}'.format(no_raw),
                                100.0 * no_raw / len(in_matrix)))
        n_zero = sum(1 for p in pids if event_counts.get(p, 0) == 0)
        print('  cohort FROM MATRIX: %s patients, %s (%.1f%%) with NO static '
              'row in the obs window' % ('{:,}'.format(len(pids)),
                                         '{:,}'.format(n_zero),
                                         100.0 * n_zero / max(len(pids), 1)))
        if n_zero:
            print('  ^ those get __event_count = 0, so P3 divides their pattern'
                  ' counts by k_smooth alone. See STATUS.md 6 item 9.')
    elif pattern_df is not None and restrict_to_matrix:
        in_matrix = set(pattern_df['PatientID'])
        kept = [p for p in pids if p in in_matrix]
        dropped = len(pids) - len(kept)
        if dropped:
            print('  %s patient(s) had no row in the ALL matrix -> dropped '
                  '(%.1f%%)' % ('{:,}'.format(dropped), 100.0 * dropped / len(pids)))
        pids = kept"""

# ---------------------------------------------------------------- edit 3/4
CLI_OLD = """    ap.add_argument('--no-cohort-restrict', action='store_true',
                    help='Keep patients absent from the ALL matrix (patterns=0).')"""
CLI_NEW = """    ap.add_argument('--no-cohort-restrict', action='store_true',
                    help='Keep patients absent from the ALL matrix (patterns=0).')
    ap.add_argument('--cohort-from-matrix', action='store_true',
                    help='STATUS.md 3a FIX: take the cohort from the ALL matrix '
                         'instead of "had a static row in the obs window", which '
                         'recruits patients by dying. Much larger cohort.')"""

# ---------------------------------------------------------------- edit 4/4
CALL_OLD = """        d = build_features(w, raw_df, noac_df, target_event,
                           args.chronic_persistent,
                           pattern_df=pattern_df,
                           pattern_names=pattern_names if use_patterns else None,
                           restrict_to_matrix=not args.no_cohort_restrict)"""
CALL_NEW = """        d = build_features(w, raw_df, noac_df, target_event,
                           args.chronic_persistent,
                           pattern_df=pattern_df,
                           pattern_names=pattern_names if use_patterns else None,
                           restrict_to_matrix=not args.no_cohort_restrict,
                           cohort_from_matrix=args.cohort_from_matrix)"""

EDITS = [('build_features signature', SIG_OLD, SIG_NEW),
         ('cohort selection', PIDS_OLD, PIDS_NEW),
         ('--cohort-from-matrix flag', CLI_OLD, CLI_NEW),
         ('build_features call site', CALL_OLD, CALL_NEW)]


def revert():
    if not os.path.exists(BACKUP):
        sys.exit('No backup at %s - nothing to revert.' % BACKUP)
    io.open(TARGET, 'w', encoding='utf-8').write(
        io.open(BACKUP, encoding='utf-8').read())
    print('Reverted predict_with_patterns.py from %s' % os.path.basename(BACKUP))
    print('The backup is left in place; delete it by hand when you are sure.')
    return 0


def main():
    if '--revert' in sys.argv:
        return revert()
    if not os.path.exists(TARGET):
        sys.exit('Not found: %s\nRun this from the try-tirp-prediction folder.'
                 % TARGET)

    src = io.open(TARGET, encoding='utf-8').read()

    if 'cohort_from_matrix' in src:
        print('ALREADY PATCHED - predict_with_patterns.py already mentions '
              'cohort_from_matrix.')
        print('Nothing done. Use --revert first if you want to re-apply.')
        return 0

    for name, old, new in EDITS:
        if src.count(old) != 1:
            sys.exit('ABORT: anchor for "%s" found %d times, expected 1.\n'
                     'The room copy has diverged from the host. Nothing was '
                     'written.' % (name, src.count(old)))

    if not os.path.exists(BACKUP):
        io.open(BACKUP, 'w', encoding='utf-8').write(src)

    out = src
    for name, old, new in EDITS:
        out = out.replace(old, new, 1)
        print('  patched: %s' % name)

    compile(out, TARGET, 'exec')          # syntax check BEFORE writing
    io.open(TARGET, 'w', encoding='utf-8').write(out)

    print('')
    print('OK. backup -> %s' % os.path.basename(BACKUP))
    print('Default behaviour is UNCHANGED. The new flag is opt-in:')
    print('')
    print('  python predict_with_patterns.py --data-dir ..\\..\\data_full \\')
    print('      --check --cohort-from-matrix --alive-at-prediction-start')
    print('')
    return 0


if __name__ == '__main__':
    sys.exit(main())
