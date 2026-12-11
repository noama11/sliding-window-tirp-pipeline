"""STAGE 0 - read-only data validation. Run this before anything else.

Output is deliberately SHORT (about 35 lines) so the whole thing fits in one
screenshot: text cannot be copied out of the research room. Use --brief to
collapse the per-window tables if it still overflows.

WHAT IT CHECKS THAT run_static_baseline.py --check DOES NOT
----------------------------------------------------------
* The Birth_Year = '1' SENTINEL. make_baseline_inputs.py:462-466 rewrites any
  blank Value as '1', and the numeric guard at :467 lets it through because '1'
  IS numeric. The patient then arrives with Birth_Year = 1 and Age ~ 2019 -- a
  row that exists and parses cleanly, which no missing-value check can catch.
  Only a range check finds it. The CSVs on disk are still wrong; only the
  prediction code defends against it (run_static_fixed.py:832-837), and `sex` is
  corrupted irrecoverably by the same sentinel.
* EndTime. input_all-descirption.md sec 8 recorded 2,313 rows with a valid
  StartTime and an empty EndTime, all in Bleeding / Hemorrhage /
  Nontraumatic_Intracerebral_Hemorrhage / Gastritis_And_Duodenitis /
  Other_Nontraumatic_Hemorrhage / Nontraumatic_Subarachnoid_Hemorrhage. None of
  those six is a comorbidity feature, so the static features should be
  unaffected -- this VERIFIES that against the data rather than assuming it.
* Age ranges, which preflight() never looks at.

Usage:
  python precheck.py --data-dir <path>
  python precheck.py --data-dir <path> --input-dir ./input --brief
"""
import argparse
import csv
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import common as C

ROOT = C.script_dir(__file__)

MIN_BIRTH_YEAR, MIN_AGE, MAX_AGE = 1890, 18, 110

# Concepts recorded in input_all-descirption.md sec 8 as carrying empty EndTime.
KNOWN_EMPTY_ENDTIME = [
    'Bleeding', 'Hemorrhage', 'Nontraumatic_Intracerebral_Hemorrhage',
    'Gastritis_And_Duodenitis', 'Other_Nontraumatic_Hemorrhage',
    'Nontraumatic_Subarachnoid_Hemorrhage',
]


def n(x):
    return '{:,}'.format(int(x))


def main():
    ap = argparse.ArgumentParser(description='Short-output data pre-check.')
    ap.add_argument('--data-dir', default=None, help='Default: ./data')
    ap.add_argument('--input-dir', default=None, help='Default: ./input')
    ap.add_argument('--results-dir', default=None,
                    help='pipeline2 results/ - lets windows produced with a '
                         'different END_DATE (e.g. 2022-2024) be reported.')
    ap.add_argument('--discovery-dir', default=None,
                    help='Default: ./output/discovery')
    ap.add_argument('--config', default=None)
    ap.add_argument('--cutoff', type=int, default=None)
    ap.add_argument('--brief', action='store_true',
                    help='Collapse the per-window and per-pattern tables.')
    ap.add_argument('--provenance-rows', type=int, default=30000, metavar='N',
                    help='Rows of one ALL matrix to sample for the provenance '
                         'check (0 = all). These matrices are ~1,000 columns '
                         'wide, so a full pass is slow over the share.')
    args = ap.parse_args()

    cfg, _ = C.load_config(args.config)
    if args.cutoff is not None:
        cfg['cutoff'] = args.cutoff
    target = cfg.get('target_event', 'Ischemic_Stroke')
    data_dir = Path(args.data_dir) if args.data_dir else ROOT / 'data'
    input_dir = Path(args.input_dir) if args.input_dir else ROOT / 'input'
    disc_dir = (Path(args.discovery_dir) if args.discovery_dir
                else ROOT / 'output' / 'discovery')

    stops, warns = [], []
    print('=' * 68)
    print('PRECHECK  cutoff=%d  target=%s' % (cfg['cutoff'], target))
    print('=' * 68)

    # --- FILES -----------------------------------------------------------
    raw_path = data_dir / 'raw_patient_data.csv'
    noac_path = data_dir / 'df_Noac_QA.csv'
    for p in (raw_path, noac_path):
        if not p.exists():
            print('FILES   MISSING %s' % p)
            print('VERDICT STOP - input files not found in %s' % data_dir)
            return 1

    raw = pd.read_csv(raw_path)
    raw['StartTime'] = pd.to_datetime(raw['StartTime'], errors='coerce')
    raw['EndTime'] = pd.to_datetime(raw['EndTime'], errors='coerce')
    raw['PatientID'] = raw['PatientID'].astype(str)
    noac = pd.read_csv(noac_path)
    noac['StartTime'] = pd.to_datetime(noac['StartTime'], errors='coerce')

    print('FILES   raw %s rows / %s pat | noac %s rows / %s pat'
          % (n(len(raw)), n(raw['PatientID'].nunique()),
             n(len(noac)), n(noac['PatientID'].nunique())))
    print('        %s' % data_dir)

    # --- PROVENANCE ------------------------------------------------------
    # The static features and the mined patterns come from two different
    # exports. Nothing downstream checks they describe the SAME population:
    # the join in build_features would simply match nothing, the cohort
    # restriction would drop everyone, and the run would end with a small
    # cohort and no error. Compare them here, before any of that.
    static_ids = set(raw['PatientID'].astype(str))
    plan_for_prov = C.window_plan(cfg, args.results_dir)
    if args.results_dir:
        probe = None
        for w in C.by_role(plan_for_prov, C.PREDICTION):
            p = w.leg_dir(args.results_dir, 'ALL')
            if p.is_file() and p.stat().st_size > 0:
                probe = (w, p)
                break
        if probe is None:
            print('PROVEN  no ALL matrix found under %s' % args.results_dir)
            warns.append('provenance unchecked: no ALL matrix to compare against')
        else:
            w, p = probe
            mined, cut = C.read_ids(p, limit=args.provenance_rows or None)
            hit = len(static_ids & mined)
            # Measure MINED -> STATIC, never the reverse. Two reasons, and the
            # reverse direction is wrong for both:
            #   1. `mined` may be a SAMPLE (--provenance-rows). Dividing a capped
            #      numerator by the full static count can never reach 100% -- a
            #      30,000-row sample against 88,547 static patients tops out at
            #      33.9% and would STOP on perfectly good data.
            #   2. Even on a full read, one window's ALL cohort is only the
            #      patients with events in THAT window (51k-75k of 88,547 here),
            #      so a large share of static patients are legitimately absent.
            # What the join actually requires is the opposite: every mined patient
            # in the prediction cohort must have static features.
            pct = 100.0 * hit / max(1, len(mined))
            print('PROVEN  static %s pat (%s) | mined %s%s pat (%s) [%s]'
                  % (n(len(static_ids)), C.id_shape(static_ids),
                     n(len(mined)), '+' if cut else '', C.id_shape(mined),
                     w.name))
            print('        mined%s patients that have static features: %s (%.1f%%)'
                  % (' (sampled)' if cut else '', n(hit), pct))
            if hit == 0:
                stops.append('NO mined patient has static features - these are '
                             'two different exports')
            elif pct < 90.0:
                stops.append('%.1f%% of mined patients have static features; '
                             '%s would be dropped from the cohort'
                             % (pct, n(len(mined) - hit)))
            if not cut and len(mined) > len(static_ids):
                warns.append('window %s mined %s patients but the static file '
                             'has only %s - the static export looks short'
                             % (w.name, n(len(mined)), n(len(static_ids))))
    else:
        print('PROVEN  skipped - pass --results-dir to compare against the '
              'mined cohort')
        warns.append('provenance unchecked (no --results-dir)')

    # --- CONCEPTS --------------------------------------------------------
    present = set(raw['ConceptName'].astype(str).unique())
    core = [('Birth_Year', 'Birth_Year'), ('sex', 'sex'), (target, target)]
    core_txt = ' '.join('%s %s' % (lbl, 'OK' if c in present else 'MISSING')
                        for lbl, c in core)
    have_com = [c for c in C.COMORBIDITY_FEATURES if c in present]
    miss_com = [c for c in C.COMORBIDITY_FEATURES if c not in present]
    print('CONCEPT %s  comorb %d/12' % (core_txt, len(have_com)))
    if miss_com:
        print('        absent (become all-zero features): %s'
              % ', '.join(miss_com))
        warns.append('%d comorbidity concept(s) absent' % len(miss_com))
    for lbl, c in core:
        if c not in present:
            stops.append('%s missing from the export' % lbl)

    # --- BIRTH_YEAR ------------------------------------------------------
    plan = plan_for_prov
    pred_ws = C.by_role(plan, C.PREDICTION)
    ref_year = pred_ws[-1].obs_end if pred_ws else plan[-1].obs_end

    by = raw[raw['ConceptName'] == 'Birth_Year']
    all_pat = raw['PatientID'].nunique()
    if by.empty:
        print('BIRTH_Y none present')
    else:
        last = (by.sort_values('StartTime', kind='mergesort')
                  .groupby('PatientID')['Value'].last())
        num = pd.to_numeric(last, errors='coerce')
        missing_pat = all_pat - len(last)
        sentinel = int((num == 1).sum())
        bad = int(((num < MIN_BIRTH_YEAR) | (num > ref_year)).sum())
        unparse = int(num.isna().sum())
        age = (ref_year - num)
        ok_age = age[(num >= MIN_BIRTH_YEAR) & (num <= ref_year)
                     & (age >= MIN_AGE) & (age <= MAX_AGE)]
        pct = (np.percentile(ok_age, [1, 50, 99]) if len(ok_age)
               else [float('nan')] * 3)
        print('BIRTH_Y no-row %s | ==1 SENTINEL %s | out-of-range %s | '
              'unparseable %s' % (n(missing_pat), n(sentinel), n(bad), n(unparse)))
        print('        age@%d p1/p50/p99 = %.0f/%.0f/%.0f  (valid for %s pat)'
              % (ref_year, pct[0], pct[1], pct[2], n(len(ok_age))))
        bad_total = missing_pat + bad + unparse
        if all_pat and bad_total > 0.05 * all_pat:
            warns.append('%.1f%% of patients have no usable Age'
                         % (100.0 * bad_total / all_pat))
        if sentinel:
            warns.append("Birth_Year='1' sentinel on %s pat; `sex` is "
                         'corrupted the same way, unrepairable' % n(sentinel))

    # --- SEX -------------------------------------------------------------
    sx = raw[raw['ConceptName'] == 'sex']
    if sx.empty:
        print('SEX     none present')
    else:
        vc = sx['Value'].astype(str).value_counts()
        top = '  '.join('%s=%s' % (k, n(v)) for k, v in vc.head(3).items())
        print('SEX     %s | patients with no sex row %s'
              % (top, n(all_pat - sx['PatientID'].nunique())))

    # --- NOAC ------------------------------------------------------------
    if 'ConceptName' in noac.columns and len(noac):
        cons = noac['ConceptName'].astype(str).unique().tolist()
        using = [c for c in cons if c.lower().startswith('using')]
        vals = pd.to_numeric(noac['Value'], errors='coerce')
        out01 = int(((vals < 0) | (vals > 1)).sum())
        print('NOAC    %d concept(s), %d Using_* | vals %.2f..%.2f | '
              'outside 0..1: %s'
              % (len(cons), len(using),
                 float(vals.min()) if vals.notna().any() else float('nan'),
                 float(vals.max()) if vals.notna().any() else float('nan'),
                 n(out01)))
        if not using:
            warns.append('no Using_* NOAC concept: the extractor will fall back '
                         'to "everything except Not_Using_*"')
        if out01:
            warns.append('%s NOAC value(s) outside 0..1' % n(out01))
    else:
        print('NOAC    empty')

    # --- ENDTIME ---------------------------------------------------------
    end_missing = int(raw['EndTime'].isna().sum())
    com_missing = int(raw[raw['ConceptName'].isin(C.COMORBIDITY_FEATURES)]
                      ['EndTime'].isna().sum())
    known = raw[raw['ConceptName'].isin(KNOWN_EMPTY_ENDTIME)]
    known_missing = int(known['EndTime'].isna().sum())
    print('ENDTIME missing %s total | %s in the 12 comorbidities | %s in the '
          'known 6' % (n(end_missing), n(com_missing), n(known_missing)))
    if com_missing:
        warns.append('%s comorbidity row(s) have no EndTime; they are treated '
                     'as point events' % n(com_missing))

    # --- WINDOWS ---------------------------------------------------------
    print('-' * 68)
    counts = dict((r, len(C.by_role(plan, r))) for r in C.ROLE_ORDER)
    print('CUTOFF  %d | discovery %d | prediction %d | straddle %d | censored %d'
          % (cfg['cutoff'], counts[C.DISCOVERY], counts[C.PREDICTION],
             counts[C.STRADDLE], counts[C.CENSORED]))
    if counts[C.DISCOVERY] == 0:
        stops.append('no discovery window (raise the cutoff)')
    if counts[C.PREDICTION] == 0:
        stops.append('no prediction window (lower the cutoff)')

    ev = raw[raw['ConceptName'] == target]
    ev_year = ev.assign(y=ev['StartTime'].dt.year)
    pos_by_year = ev_year.groupby('y')['PatientID'].apply(set).to_dict()
    raw_year = raw.assign(y=raw['StartTime'].dt.year)
    pat_by_year = raw_year.groupby('y')['PatientID'].apply(set).to_dict()

    if not args.brief:
        print('  %-9s %-11s %-5s %-6s %9s %9s' % ('window', 'obs years', 'out',
                                                  'role', 'cohort', 'positive'))
    for w in plan:
        cohort = set()
        for y in range(w.obs_years[0], w.obs_years[1] + 1):
            cohort |= pat_by_year.get(y, set())
        pos = len(cohort & pos_by_year.get(w.outcome_year, set()))
        if w.role == C.PREDICTION and pos == 0:
            stops.append('%s has 0 positives in its outcome year' % w.name)
        if not args.brief:
            print('  %-9s %4d-%-6d %-5d %-6s %9s %9s'
                  % (w.name, w.obs_years[0], w.obs_years[1], w.outcome_year,
                     w.role, n(len(cohort)), n(pos)))

    # --- PATTERNS --------------------------------------------------------
    wdir = input_dir / '3_windowed_patterns'
    frozen = disc_dir / 'frozen_patterns.csv'
    if wdir.is_dir() and frozen.exists():
        print('-' * 68)
        fset = set(pd.read_csv(frozen)['pattern'].astype(str))
        rows = []
        for w in C.by_role(plan, C.PREDICTION):
            p = wdir / w.all_results_filename
            if not p.exists():
                rows.append((w.name, None, None))
                continue
            with open(p, newline='', encoding='utf-8') as fh:
                header = next(csv.reader(fh), [])
            rows.append((w.name, len(header) - 1, len(fset & set(header[1:]))))
        done = [r for r in rows if r[1] is not None]
        print('PATTERN frozen %d | converted %d/%d prediction window(s)'
              % (len(fset), len(done), len(rows)))
        if not args.brief:
            for name, cols, matched in rows:
                if cols is None:
                    print('  %-9s not converted yet' % name)
                else:
                    print('  %-9s ALL cols %6s  frozen matched %4d/%d'
                          % (name, n(cols), matched, len(fset)))
        if done:
            worst = min(r[2] for r in done)
            if worst == 0:
                stops.append('a prediction window matches 0 frozen patterns')
            elif worst < 10:
                warns.append('one window matches only %d frozen pattern(s)'
                             % worst)
    elif wdir.is_dir():
        print('-' * 68)
        print('PATTERN no frozen set yet - run run_discovery.py')

    # --- VERDICT ---------------------------------------------------------
    print('-' * 68)
    for w in warns[:4]:
        print('WARN    %s' % w)
    if stops:
        print('VERDICT STOP - %s' % stops[0])
        for s in stops[1:3]:
            print('        also: %s' % s)
        return 1
    print('VERDICT GO%s' % ('  (%d warning(s) above - read them)' % len(warns)
                            if warns else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
