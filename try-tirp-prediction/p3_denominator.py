"""P3 DENOMINATOR - build a REAL per-patient event count, then validate it.

Read-only except for one output CSV. Does not touch predict_with_patterns.py.

THE PROBLEM (STATUS.md 5g)
--------------------------
P3 divides each pattern count by (__event_count + K_smooth). __event_count is
computed from raw_patient_data.csv - the SLIM STATIC export, ~5.5 rows per
patient in TOTAL. Under the fixed cohort 70-76% of patients have no static row
dated inside the observation window, so __event_count = 0, the train median
K_smooth = 0, and every pattern column divides by zero.

The cohort is not wrong. The denominator is measuring the wrong file. The
patients came from the ALL matrix, which was mined from the EVENT STREAM, and
they have plenty of activity there - just no newly dated static row.

WHAT P3 ACTUALLY WANTS
----------------------
"What fraction of this patient's activity matches this pattern." KarmaLego mines
patterns over SYMBOLIC INTERVALS, so the denominator in the same units is the
patient's interval count inside the observation window. Raw events are the
second-best proxy (same idea, pre-abstraction). This script supports both and
prefers intervals.

WHAT IT DOES
------------
1. FINDS the mining data. It does not assume a layout - it searches the usual
   roots for abstractions.csv / raw_events.csv, including per-window variants,
   and prints everything it found with row counts. Override with --events.
2. COUNTS per patient per prediction window. A per-window mining directory is
   used verbatim when one exists (exact, matches what was mined). Otherwise one
   global file is windowed here, counting any interval that OVERLAPS the
   observation window - the rule is printed so it is never implicit.
3. VALIDATES against each window's ALL matrix, which is the population the model
   actually trains on. The number that decides everything: what share of matrix
   patients get a POSITIVE count. It must be ~100%. If it is not, this
   denominator is no better than the static one and P3 stays off.
4. WRITES output/audit/p3_event_counts.csv (window_id, PatientID, n_events).

Nothing is wired into the model here. Validate first, wire second.

USAGE
-----
  python p3_denominator.py --data-dir ..\\..\\data_full
  python p3_denominator.py --data-dir ..\\..\\data_full --events <path-to-csv>
  python p3_denominator.py --data-dir ..\\..\\data_full --source events
  python p3_denominator.py --list-only          # just show what it can find
"""
import argparse
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import common as C
import predict_with_patterns as P

ROOT = C.script_dir(__file__)
BAR = '=' * 72

# Where the mining pipeline is likely to have left its data, relative to this
# folder. The room layout is <...>\pipline3\try-tirp-prediction\, so the mining
# root is one level up. Nothing here is assumed to exist.
SEARCH_ROOTS = ['..', '..\\..', '.', '..\\..\\..']
NAMES = ['abstractions.csv', 'raw_events.csv', 'mediator_raw_events.csv']
MAX_DEPTH = 5


def n(x):
    return '{:,}'.format(int(x))


def pct(a, b):
    return 100.0 * a / b if b else 0.0


def find_candidates(extra=None):
    """Locate mining CSVs. Returns [(path, size_bytes)] newest-largest first."""
    seen, out = set(), []
    roots = list(SEARCH_ROOTS)
    for root in roots:
        base = os.path.abspath(os.path.join(str(ROOT), root))
        if not os.path.isdir(base):
            continue
        base_depth = base.rstrip('\\/').count(os.sep)
        for dirpath, dirnames, filenames in os.walk(base):
            if dirpath.count(os.sep) - base_depth > MAX_DEPTH:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames
                           if d not in ('__pycache__', '.git', 'archive')]
            for fn in filenames:
                if fn.lower() in NAMES:
                    p = os.path.abspath(os.path.join(dirpath, fn))
                    if p not in seen:
                        seen.add(p)
                        try:
                            out.append((p, os.path.getsize(p)))
                        except OSError:
                            pass
    if extra:
        p = os.path.abspath(extra)
        if p not in seen and os.path.exists(p):
            out.append((p, os.path.getsize(p)))
    out.sort(key=lambda t: -t[1])
    return out


def pick(cands, source):
    """Prefer abstractions (KarmaLego's own units), else raw events."""
    def by(name):
        return [c for c in cands if os.path.basename(c[0]).lower() == name]
    if source == 'abstractions':
        order = ['abstractions.csv']
    elif source == 'events':
        order = ['raw_events.csv', 'mediator_raw_events.csv']
    else:
        order = ['abstractions.csv', 'raw_events.csv', 'mediator_raw_events.csv']
    for name in order:
        hit = by(name)
        if hit:
            return hit[0][0], name
    return None, None


def load_source(path):
    df = pd.read_csv(path, usecols=lambda c: c in (
        'PatientID', 'ConceptName', 'StartTime', 'EndTime'))
    for c in ('StartTime', 'EndTime'):
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], errors='coerce')
    if 'EndTime' not in df.columns:
        df['EndTime'] = df['StartTime']
    df['EndTime'] = df['EndTime'].fillna(df['StartTime'])
    df['PatientID'] = df['PatientID'].astype(str)
    return df


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--data-dir', default=None)
    ap.add_argument('--input-dir', default=None)
    ap.add_argument('--out-dir', default=None)
    ap.add_argument('--config', default=None)
    ap.add_argument('--events', default=None, metavar='CSV',
                    help='Use this file as the source. Skips the search.')
    ap.add_argument('--source', default='auto',
                    choices=['auto', 'abstractions', 'events'])
    ap.add_argument('--list-only', action='store_true',
                    help='Show what can be found, then stop.')
    args = ap.parse_args()

    print(BAR)
    print('P3 DENOMINATOR  find -> count -> validate. Nothing is wired in here.')
    print(BAR)

    # ---------------------------------------------------------------- 1 find
    cands = find_candidates(args.events)
    if not cands:
        print('FOUND   nothing. Searched for %s under:' % ' / '.join(NAMES))
        for r in SEARCH_ROOTS:
            print('        %s' % os.path.abspath(os.path.join(str(ROOT), r)))
        print('')
        print('Pass the file explicitly:  --events <path-to-abstractions.csv>')
        return 1

    print('FOUND   %d candidate file(s), largest first:' % len(cands))
    for p, sz in cands[:8]:
        print('        %9.1f MB  %s' % (sz / 1048576.0, p))
    if len(cands) > 8:
        print('        ... and %d more' % (len(cands) - 8))

    src, kind = pick(cands, args.source)
    if args.events:
        src, kind = os.path.abspath(args.events), os.path.basename(args.events).lower()
    if src is None:
        print('\nNo file matching --source %s. Use --events.' % args.source)
        return 1
    print('')
    print('USING   %s' % src)
    print('        (%s - %s)' % (kind, 'symbolic intervals, KarmaLego units'
                                 if kind == 'abstractions.csv'
                                 else 'raw events, utilisation proxy'))
    if args.list_only:
        return 0

    # ------------------------------------------------------------- 2 config
    cfg, cfg_src = C.load_config(args.config)
    input_dir = Path(args.input_dir) if args.input_dir else ROOT / 'input'
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / 'output' / 'audit'
    out_dir.mkdir(parents=True, exist_ok=True)
    windowed_dir = input_dir / '3_windowed_patterns'
    windows = C.by_role(C.window_plan(cfg), C.PREDICTION)
    if not windows:
        sys.exit('No prediction windows under cutoff=%d.' % cfg['cutoff'])

    print('        config %s' % cfg_src)
    df = load_source(src)
    print('        %s rows | %s patients | %s..%s'
          % (n(len(df)), n(df['PatientID'].nunique()),
             df['StartTime'].min(), df['StartTime'].max()))
    print('')
    print('RULE    an interval counts for a window if it OVERLAPS'
          ' [obs_start, obs_end].')
    print('        overlap = StartTime <= obs_end AND EndTime >= obs_start')

    # -------------------------------------------------- 3 count + validate
    print('')
    print('%-10s %9s %9s %9s %8s | %6s %6s %6s %6s'
          % ('WINDOW', 'ALLmatrix', 'counted', 'positive', 'zero/miss',
             'p25', 'p50', 'p75', 'max'))

    parts, verdicts = [], []
    for w in windows:
        obs_start = pd.Timestamp('%d-01-01' % w.obs_start)
        obs_end = pd.Timestamp('%d-12-31' % w.obs_end)
        hit = df[(df['StartTime'] <= obs_end) & (df['EndTime'] >= obs_start)]
        counts = hit.groupby('PatientID').size()

        path = windowed_dir / w.all_results_filename
        if not path.exists():
            print('%-10s %9s   <- no ALL matrix, skipped' % (w.name, '-'))
            continue
        matrix_ids = pd.read_csv(path, usecols=[0]).iloc[:, 0].astype(str)
        matrix_ids = pd.Index(matrix_ids.unique())

        c = counts.reindex(matrix_ids).fillna(0).astype(int)
        pos = int((c > 0).sum())
        bad = len(c) - pos
        q = c[c > 0]
        print('%-10s %9s %9s %9s %8s | %6.0f %6.0f %6.0f %6.0f'
              % (w.name, n(len(matrix_ids)), n(int((counts.index
                                                    .isin(matrix_ids)).sum())),
                 n(pos), '%s (%.1f%%)' % (n(bad), pct(bad, len(c))),
                 q.quantile(.25) if len(q) else 0, q.median() if len(q) else 0,
                 q.quantile(.75) if len(q) else 0, q.max() if len(q) else 0))
        verdicts.append(pct(pos, len(c)))
        parts.append(pd.DataFrame({'window_id': w.name,
                                   'PatientID': c.index, 'n_events': c.values}))

    if not parts:
        print('\nNo window had an ALL matrix. Nothing written.')
        return 1

    out = pd.concat(parts, ignore_index=True)
    csv_path = out_dir / 'p3_event_counts.csv'
    out.to_csv(csv_path, index=False)

    # ------------------------------------------------------------ 4 verdict
    worst = min(verdicts)
    nz = out.loc[out['n_events'] > 0, 'n_events']
    med_all = int(nz.median()) if len(nz) else 0
    print('')
    print('K_SMOOTH  median over all positive counts = %s' % n(med_all))
    print('          (the model recomputes this from its own train split; this is'
          ' a sanity figure)')
    print('')
    if worst >= 99.0:
        print('VERDICT   USABLE. %.1f%% of matrix patients have a positive count'
              ' in the worst window.' % worst)
        print('          P3 can be turned back on against this file. Next step:'
              ' wire it in')
        print('          with patch_p3.py, then re-run --check and confirm'
              ' K_smooth > 0.')
    elif worst >= 90.0:
        print('VERDICT   MARGINAL. Worst window covers only %.1f%%.' % worst)
        print('          The %.1f%% with no count would still divide by K_smooth'
              ' alone.' % (100 - worst))
        print('          Decide deliberately: drop them, or leave P3 off.')
    else:
        print('VERDICT   NOT USABLE. Worst window covers %.1f%%.' % worst)
        print('          This file is not the population the matrices were mined'
              ' from.')
        print('          Try --source events, or point --events at the per-window'
              ' mining data.')
        print('          Until then P3 stays OFF - that is the honest position,'
              ' not a failure.')
    print('')
    print('DETAIL    %s  (%s rows)' % (csv_path, n(len(out))))
    print(BAR)
    return 0


if __name__ == '__main__':
    sys.exit(main())
