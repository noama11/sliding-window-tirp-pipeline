"""STAGE 2 - convert the pipeline2 results tree, then match the frozen patterns.

Read-only with respect to the TIRP pipeline: it only READS `results/` and writes
into this package's `input/`. Nothing here touches, restarts or reconfigures the
ALL-patients run.

WHAT IT DOES
------------
convert   For DISCOVERY windows, copy the YES/NO matrices into
          input/2_discovery_patterns/window_<KS>_<KE>/.
          For PREDICTION windows, copy the ALL matrix into
          input/3_windowed_patterns/all_results_window_<KS>_<KE-1>.csv
          -- note the -1: KE is exclusive upstream and inclusive downstream
          (see common.py). This is the one place that mapping is applied.

reconcile Cross-check output/discovery/frozen_patterns.csv against the columns
          that actually exist in each prediction window's ALL matrix, and write
          output/discovery/matched_patterns.csv.

WHY RECONCILE IS NOT OPTIONAL
-----------------------------
`run_pipeline.py --cohort all` RE-MINES patterns over the whole population
(HANDBOOK.md:262-266); its columns are population-frequent TIRPs, not the
YES/NO vocabulary the Z-test selected from. And MVS is a FRACTION of the cohort,
so the same 0.2 is a far higher absolute bar over ~88k patients than over a
2,590-patient YES cohort. A frozen pattern that is missing from the ALL matrix
would otherwise be treated as 0 for every patient, SILENTLY
(vdi_stroke_v2/pipeline.py:225) -- quietly collapsing the model to
static-features-only. This script makes that visible and gates on it.

USAGE
-----
  python convert_and_match.py --results-dir <share>\\results --dry-run
  python convert_and_match.py --results-dir <share>\\results
  python run_discovery.py
  python convert_and_match.py --results-dir <share>\\results --reconcile
"""
import argparse
import csv
import shutil
import sys
from pathlib import Path

import common as C

ROOT = C.script_dir(__file__)


# ---------------------------------------------------------------------------
# Cheap readers -- these matrices can be very wide and ~88k rows long, so
# neither pandas nor a full csv parse is used where a header or an id column
# will do.
# ---------------------------------------------------------------------------
def read_header(path):
    """Column names of a results.csv, quote-aware, without reading the body."""
    with open(path, newline='', encoding='utf-8') as fh:
        row = next(csv.reader(fh), [])
    return row


def read_ids(path):
    """The `id` column as a set. Full pass -- see C.read_ids for the reader."""
    return C.read_ids(path)[0]


def count_rows(path):
    """Data rows in a CSV, counted by newline, without parsing fields."""
    n = 0
    with open(path, 'rb') as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            n += block.count(b'\n')
    return max(0, n - 1)


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def print_plan(windows, found, cfg):
    rp = cfg.get('results_prefix', '')
    print('=' * 72)
    print('WINDOW PLAN   cutoff=%d   relaxed_prediction_start=%s'
          % (cfg['cutoff'], bool(cfg.get('relaxed_prediction_start'))))
    print('  KE is EXCLUSIVE: "2018-2020" observes 2018-2019, outcome year 2020')
    print('=' * 72)
    print('  %-9s %-11s %-5s %-6s %-11s %s'
          % ('window', 'obs years', 'out', 'role', 'legs on disk', 'maps to'))
    for w in windows:
        legs = found.get(w.name, {})
        have = ','.join(k for k in ('YES', 'NO', 'ALL') if legs.get(k)) or '-'
        if w.role == C.DISCOVERY:
            target = w.discovery_dirname + '/'
        elif w.role == C.PREDICTION:
            target = w.all_results_filename
        else:
            target = '(unused)'
        print('  %-9s %4d-%-6d %-5d %-6s %-11s %s'
              % (w.name, w.obs_years[0], w.obs_years[1], w.outcome_year,
                 w.role, have, target))
    counts = dict((r, len(C.by_role(windows, r))) for r in C.ROLE_ORDER)
    print('-' * 72)
    print('  discovery %d | prediction %d | straddle %d | censored %d'
          % (counts[C.DISCOVERY], counts[C.PREDICTION],
             counts[C.STRADDLE], counts[C.CENSORED]))
    for w in windows:
        if w.role in (C.STRADDLE, C.CENSORED):
            print('  excluded %-9s %s' % (w.name, w.reason))
    if rp:
        print('  results prefix: %r' % rp)


# ---------------------------------------------------------------------------
# Convert
# ---------------------------------------------------------------------------
def convert(windows, found, cfg, results_dir, input_dir, dry_run):
    rp = cfg.get('results_prefix', '')
    domain = cfg.get('karmalego', {}).get('domain_name', 'AF_KL_Stroke')
    disc_root = input_dir / '2_discovery_patterns'
    wind_root = input_dir / '3_windowed_patterns'

    copied, missing = 0, []
    print('\n' + '=' * 72)
    print('CONVERT' + ('  (dry run - nothing written)' if dry_run else ''))
    print('=' * 72)

    for w in windows:
        legs = found.get(w.name, {})
        if w.role == C.DISCOVERY:
            dest_dir = disc_root / w.discovery_dirname
            for leg in ('YES', 'NO'):
                src = w.leg_dir(results_dir, leg, rp, domain)
                dst = dest_dir / ('%s_%s_patterns.csv' % (w.name, leg))
                if not legs.get(leg):
                    missing.append('%s %s' % (w.name, leg))
                    continue
                if not dry_run:
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(str(src), str(dst))
                copied += 1
                print('  %-9s %-3s -> 2_discovery_patterns/%s/%s'
                      % (w.name, leg, w.discovery_dirname, dst.name))
        elif w.role == C.PREDICTION:
            src = w.leg_dir(results_dir, 'ALL', rp, domain)
            dst = wind_root / w.all_results_filename
            if not legs.get('ALL'):
                missing.append('%s ALL' % w.name)
                continue
            if not dry_run:
                wind_root.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(str(src), str(dst))
            copied += 1
            print('  %-9s ALL -> 3_windowed_patterns/%s' % (w.name, dst.name))

    print('-' * 72)
    print('  %d file(s) %s' % (copied, 'would be copied' if dry_run else 'copied'))
    if missing:
        print('  %d MISSING (not yet produced by the pipeline, or empty):'
              % len(missing))
        print('    ' + ', '.join(missing))
        print('  The ALL-patients run is still in progress; re-run this after it')
        print('  finishes. Discovery windows only need YES/NO, which already exist.')
    return copied, missing


# ---------------------------------------------------------------------------
# Reconcile
# ---------------------------------------------------------------------------
def reconcile(windows, found, cfg, results_dir, input_dir, out_dir):
    """Match the frozen patterns against the prediction windows' ALL matrices."""
    import pandas as pd

    frozen_path = out_dir / 'frozen_patterns.csv'
    if not frozen_path.exists():
        sys.exit('No %s. Run `python run_discovery.py` first.' % frozen_path)
    frozen = pd.read_csv(frozen_path)
    if 'pattern' not in frozen.columns:
        sys.exit('%s has no `pattern` column.' % frozen_path)

    rank_col = cfg['discovery'].get('rank_column', 'abs_diff')
    top_n = int(cfg['features'].get('n_patterns', 50))
    intersect = bool(cfg.get('matching', {}).get('intersect_filter', True))
    min_matched = int(cfg.get('matching', {}).get('min_matched', 10))

    pred = C.by_role(windows, C.PREDICTION)
    if not pred:
        sys.exit('No prediction windows under cutoff=%d.' % cfg['cutoff'])

    print('\n' + '=' * 72)
    print('RECONCILE   frozen=%d patterns   top_n=%d   intersect_filter=%s'
          % (len(frozen), top_n, intersect))
    print('=' * 72)
    print('  %-9s %9s %9s %9s %9s' % ('window', 'ALLcols', 'patients',
                                      'matched', 'noALLrow'))

    frozen_set = set(frozen['pattern'].astype(str))
    per_window, usable = {}, []
    for w in pred:
        path = input_dir / '3_windowed_patterns' / w.all_results_filename
        if not path.exists():
            print('  %-9s %9s %9s %9s %9s   <- not converted yet'
                  % (w.name, '-', '-', '-', '-'))
            continue
        header = read_header(path)
        cols = set(header[1:]) if header else set()
        n_rows = count_rows(path)
        matched = frozen_set & cols

        # Best effort: cohort patients that got no row at all in the ALL matrix.
        # run_karmalego writes only patients kept by the size-1 MVS filter
        # (pyengine/karmalego.py:531-537), so some vanish entirely.
        no_row = '-'
        legs = found.get(w.name, {})
        if legs.get('YES') and legs.get('NO'):
            rp = cfg.get('results_prefix', '')
            domain = cfg.get('karmalego', {}).get('domain_name', 'AF_KL_Stroke')
            cohort = (read_ids(w.leg_dir(results_dir, 'YES', rp, domain))
                      | read_ids(w.leg_dir(results_dir, 'NO', rp, domain)))
            no_row = '%d' % len(cohort - read_ids(path))

        per_window[w.name] = cols
        usable.append(w)
        print('  %-9s %9d %9d %9d %9s'
              % (w.name, len(cols), n_rows, len(matched), no_row))

    if not usable:
        sys.exit('\nSTOP: no prediction-window ALL matrix has been converted yet.')

    # --- selection -------------------------------------------------------
    if intersect:
        available = set.intersection(*[per_window[w.name] for w in usable])
        note = 'in ALL %d pred windows' % len(usable)
    else:
        available = set.union(*[per_window[w.name] for w in usable])
        note = 'in >=1 pred window'

    sel = frozen[frozen['pattern'].astype(str).isin(available)].copy()
    dropped = len(frozen) - len(sel)
    if rank_col in sel.columns:
        sel = sel.sort_values(rank_col, ascending=False)
    matched_df = sel.head(top_n).reset_index(drop=True)

    print('-' * 72)
    print('  frozen patterns        : %d' % len(frozen))
    print('  %-23s: %d   (dropped %d)' % (note, len(sel), dropped))
    print('  kept, top %d by %-11s: %d' % (top_n, rank_col, len(matched_df)))

    out_dir.mkdir(parents=True, exist_ok=True)
    matched_df.to_csv(out_dir / 'matched_patterns.csv', index=False)
    print('  -> %s' % (out_dir / 'matched_patterns.csv'))

    if len(matched_df) < min_matched:
        print('')
        print('!' * 72)
        print('STOP: only %d frozen pattern(s) survive in the ALL matrices '
              '(min_matched=%d).' % (len(matched_df), min_matched))
        print('The model would be static-features-only with %d near-empty'
              % len(matched_df))
        print('pattern columns. Most likely cause: the --cohort all run used an')
        print('MVS that is a high absolute bar over the full population.')
        print('Report this rather than working around it.')
        print('!' * 72)
        return 1
    return 0


def main():
    ap = argparse.ArgumentParser(
        description='Convert the pipeline2 results tree and match frozen patterns.')
    ap.add_argument('--results-dir', default=None,
                    help='pipeline2 results/ folder (holds <KS>-<KE>_*_patterns)')
    ap.add_argument('--input-dir', default=None, help='Default: ./input')
    ap.add_argument('--out-dir', default=None, help='Default: ./output/discovery')
    ap.add_argument('--config', default=None, help='Default: ./config.yaml')
    ap.add_argument('--dry-run', action='store_true',
                    help='Print the plan and the mapping; write nothing.')
    ap.add_argument('--reconcile', action='store_true',
                    help='Match frozen_patterns.csv against the ALL matrices.')
    ap.add_argument('--no-convert', action='store_true',
                    help='Skip the copy step (use with --reconcile).')
    args = ap.parse_args()

    cfg, cfg_src = C.load_config(args.config)
    results_dir = Path(args.results_dir) if args.results_dir else ROOT / 'results'
    input_dir = Path(args.input_dir) if args.input_dir else ROOT / 'input'
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / 'output' / 'discovery'

    print('config      : %s' % cfg_src)
    print('results dir : %s' % results_dir)
    if not results_dir.is_dir():
        sys.exit('Results dir not found: %s\n'
                 'Pass --results-dir <share>\\results' % results_dir)

    found = C.scan_results_dir(
        results_dir, cfg.get('results_prefix', ''),
        cfg.get('karmalego', {}).get('domain_name', 'AF_KL_Stroke'))
    windows = C.window_plan(cfg, results_dir)
    print_plan(windows, found, cfg)

    if not args.no_convert:
        convert(windows, found, cfg, results_dir, input_dir, args.dry_run)

    if args.reconcile and not args.dry_run:
        return reconcile(windows, found, cfg, results_dir, input_dir, out_dir)
    if args.reconcile and args.dry_run:
        print('\n(--dry-run: skipping reconcile)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
