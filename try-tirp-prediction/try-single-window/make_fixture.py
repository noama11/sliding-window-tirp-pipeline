"""Build a synthetic fixture for run_single_window.py. HOST ONLY.

This never goes in the room and never touches patient data. It exists so the
single-window driver can be proved end to end before an expensive mining run,
the same way audit.py was rehearsed against a planted artifact before it was
trusted (STATUS.md section 7b item 5).

WHAT IT PLANTS, AND WHY EACH ONE MATTERS
----------------------------------------
1. Strokes spread across ALL THREE outcome years 2020, 2021, 2022. A driver
   that inherited build_features' y=1 assumption would score only the 2020
   third and silently label the rest 0, so the relabel is directly testable.
2. Two pattern columns genuinely associated with the outcome, among noise
   columns. They must come out of the Z-test in every fold; if they do not,
   the per-fold discovery is broken.
3. A real age and comorbidity effect, so the static-only control is not at
   chance and the pattern lift is measured against something.
4. ALL-matrix columns that do NOT exist in the YES/NO vocabulary, and YES/NO
   columns absent from the ALL matrix. candidate_columns() must reach exactly
   the intersection.
5. Deaths before the outcome window opens, so --alive-at-prediction-start has
   something to remove.
6. Patients with a stroke inside the OBSERVATION window, for
   --add-prior-stroke-feature and the CHA2DS2-VASc S2 term.

--no-signal removes plant 2 only: patterns become pure noise while the static
effects stay. The driver must then land near the static-only AUC, which is the
check that the pattern lift is measured and not manufactured.

USAGE
  python make_fixture.py --out-dir <dir> [--patients 3000] [--no-signal]
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

COMORBIDITIES = [
    'Diabetes_Mellitus', 'Ischemic_Heart_Disease', 'Congestive_Heart_Failure',
    'Cancer_diagnosis_not_close', 'Hypertension', 'Cirrhosis', 'Demented_Patient',
    'Hemodyalisis', 'Peptic_Ulcer', 'PVD', 'TIA', 'Vascular_Disease',
]

SIGNAL = ['@@Pair:Creatinine_Level_State.Normal@contains@WBC_Level_State.Normal',
          '@@Pair:AST_Level_State.Normal@contains@Blood_Glucose_Level_State.Diabetes']
NOISE = ['@@Pair:NOISE_%02d.A@before@NOISE_%02d.B' % (i, i) for i in range(30)]
# In the YES/NO vocabulary but never mined into the ALL matrix (MVS is a
# fraction of the cohort, so a pattern frequent in a 2,590-patient YES cohort
# can miss the bar over 80k patients). Must be dropped by reconciliation.
YESNO_ONLY = ['@@Pair:RAREPAT_%02d.A@contains@RAREPAT_%02d.B' % (i, i)
              for i in range(4)]
# Population-frequent TIRPs the YES/NO run never produced. Must never be read.
ALL_ONLY = ['@@Pair:POPONLY_%02d.A@before@POPONLY_%02d.B' % (i, i)
            for i in range(12)]


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def build(n_patients, seed, signal=True):
    rng = np.random.RandomState(seed)
    pids = ['0x%040X' % (rng.randint(0, 2 ** 31) * 1000 + i)
            for i in range(n_patients)]

    birth = rng.randint(1925, 1960, size=n_patients)          # age 53..88 at 2013
    age_at_obs_end = 2019 - birth
    sex = rng.choice([1, 2], size=n_patients, p=[0.48, 0.52])

    como = {}
    for c in COMORBIDITIES:
        base = {'Hypertension': 0.55, 'Diabetes_Mellitus': 0.32,
                'Ischemic_Heart_Disease': 0.25, 'TIA': 0.08,
                'PVD': 0.0}.get(c, 0.12)                       # PVD all-zero, as in the real export
        como[c] = rng.binomial(1, base, size=n_patients)

    # Pattern counts. The two signal patterns are enriched in a latent
    # "high risk" group that also drives the outcome.
    latent = rng.binomial(1, 0.30, size=n_patients)
    counts = {}
    for p in SIGNAL:
        lam = 3.0 + (5.0 * latent if signal else np.zeros(n_patients))
        counts[p] = rng.poisson(lam, size=n_patients)
    for p in NOISE:
        counts[p] = rng.poisson(rng.uniform(0.5, 4.0), size=n_patients)
    for p in YESNO_ONLY:
        counts[p] = rng.poisson(1.0, size=n_patients)
    for p in ALL_ONLY:
        counts[p] = rng.poisson(2.0, size=n_patients)

    # The outcome: age + hypertension + the latent group.
    logit = (-3.1
             + 0.045 * (age_at_obs_end - 70)
             + 0.55 * como['Hypertension']
             + 0.40 * como['Diabetes_Mellitus']
             + (1.15 * latent if signal else 1.15 * rng.binomial(1, 0.30, n_patients)))
    stroke = rng.binomial(1, sigmoid(logit))
    # Spread the positives over the three outcome years, so a y=1 reading of
    # the data would find only about a third of them.
    stroke_year = rng.choice([2020, 2021, 2022], size=n_patients,
                             p=[0.38, 0.33, 0.29])
    stroke_month = rng.randint(1, 13, size=n_patients)

    prior = rng.binomial(1, 0.09, size=n_patients)             # stroke in 2013..2019
    prior_year = rng.randint(2013, 2020, size=n_patients)
    died = rng.binomial(1, 0.18, size=n_patients)              # before 2020-01-01
    death_year = rng.choice([2015, 2016, 2017, 2018, 2019], size=n_patients)

    return dict(pids=pids, birth=birth, sex=sex, como=como, counts=counts,
                stroke=stroke, stroke_year=stroke_year, stroke_month=stroke_month,
                prior=prior, prior_year=prior_year, died=died,
                death_year=death_year, latent=latent, rng=rng)


def write_raw(f, path):
    rows = []
    for i, pid in enumerate(f['pids']):
        rows.append((pid, 'Birth_Year', '2013-01-01', '2013-01-01', f['birth'][i]))
        rows.append((pid, 'sex', '2013-01-01', '2013-01-01', f['sex'][i]))
        for c in COMORBIDITIES:
            if f['como'][c][i]:
                rows.append((pid, c, '2014-03-01', '2019-12-31', 1))
        if f['prior'][i]:
            rows.append((pid, 'Ischemic_Stroke',
                         '%d-06-15' % f['prior_year'][i],
                         '%d-06-15' % f['prior_year'][i], 1))
        if f['stroke'][i]:
            ts = '%d-%02d-10' % (f['stroke_year'][i], f['stroke_month'][i])
            rows.append((pid, 'Ischemic_Stroke', ts, ts, 1))
        if f['died'][i]:
            ts = '%d-07-01' % f['death_year'][i]
            rows.append((pid, 'Date_Ptira', ts, ts, 1))
    df = pd.DataFrame(rows, columns=['PatientID', 'ConceptName', 'StartTime',
                                     'EndTime', 'Value'])
    df.to_csv(path, index=False)
    return df


def write_noac(f, path):
    rng = f['rng']
    rows = []
    for i, pid in enumerate(f['pids']):
        if rng.rand() < 0.55:                       # 45% have no NOAC record
            rows.append((pid, 'Using_Noac_AbsCI_QA_pattern', '2016-05-01',
                         '2016-05-01', round(rng.uniform(0.2, 1.0), 3)))
    df = pd.DataFrame(rows, columns=['PatientID', 'ConceptName', 'StartTime',
                                     'EndTime', 'Value'])
    df.to_csv(path, index=False)
    return df


def write_legs(f, results_dir, window_name='2013-2020', domain='AF_KL_Stroke'):
    """The three pipeline2 legs, in the tree layout common.Window.leg_dir expects."""
    pids = f['pids']
    yesno_cols = SIGNAL + NOISE + YESNO_ONLY
    all_cols = SIGNAL + NOISE + ALL_ONLY

    yes_idx = [i for i in range(len(pids)) if f['stroke'][i]]
    never = [i for i in range(len(pids)) if not f['stroke'][i] and not f['prior'][i]]
    n_no = min(len(never), 3 * len(yes_idx))        # NEGATIVE_RATIO = 3
    no_idx = list(f['rng'].choice(never, n_no, replace=False))

    def frame(idx, cols):
        d = {'id': [pids[i] for i in idx]}
        for c in cols:
            d[c] = [int(f['counts'][c][i]) for i in idx]
        return pd.DataFrame(d)

    for leg, idx, cols in (('YES', yes_idx, yesno_cols),
                           ('NO', no_idx, yesno_cols),
                           ('ALL', list(range(len(pids))), all_cols)):
        folder = os.path.join(results_dir, '%s_%s_patterns' % (window_name, leg),
                              domain, 'genreic')
        os.makedirs(folder, exist_ok=True)
        frame(idx, cols).to_csv(os.path.join(folder, 'results.csv'), index=False)
    return len(yes_idx), len(no_idx)


def main():
    ap = argparse.ArgumentParser(description='Synthetic fixture for the '
                                             'single-window driver. Host only.')
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--patients', type=int, default=3000)
    ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--no-signal', action='store_true',
                    help='Patterns become noise; static effects stay.')
    args = ap.parse_args()

    out = args.out_dir
    data_dir = os.path.join(out, 'data')
    results_dir = os.path.join(out, 'results')
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(results_dir, exist_ok=True)

    f = build(args.patients, args.seed, signal=not args.no_signal)
    raw = write_raw(f, os.path.join(data_dir, 'raw_patient_data.csv'))
    noac = write_noac(f, os.path.join(data_dir, 'df_Noac_QA.csv'))
    n_yes, n_no = write_legs(f, results_dir)

    st = raw[raw['ConceptName'] == 'Ischemic_Stroke'].copy()
    st['yr'] = pd.to_datetime(st['StartTime']).dt.year
    by_year = st['yr'].value_counts().sort_index()

    print('fixture -> %s' % out)
    print('  patients            : %s' % '{:,}'.format(args.patients))
    print('  raw rows            : %s' % '{:,}'.format(len(raw)))
    print('  noac rows           : %s' % '{:,}'.format(len(noac)))
    print('  stroke by year      : %s'
          % '  '.join('%d:%d' % (y, n) for y, n in by_year.items()))
    print('  outcome positives   : %s in 2020..2022'
          % '{:,}'.format(int(f['stroke'].sum())))
    print('  of which in 2020    : %d  <- all a y=1 reading would ever see'
          % int(((f['stroke'] == 1) & (f['stroke_year'] == 2020)).sum()))
    print('  YES / NO cohorts    : %d / %d' % (n_yes, n_no))
    print('  signal patterns     : %s' % ('PLANTED' if not args.no_signal
                                          else 'NONE (--no-signal)'))
    print('  YES|NO vocabulary   : %d' % len(SIGNAL + NOISE + YESNO_ONLY))
    print('  ALL matrix columns  : %d' % len(SIGNAL + NOISE + ALL_ONLY))
    print('  reachable (expected): %d' % len(SIGNAL + NOISE))
    return 0


if __name__ == '__main__':
    sys.exit(main())
