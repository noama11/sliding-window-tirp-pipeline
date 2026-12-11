"""Diagnose the contradictory SHAP directions in the static stroke baseline.

READ-ONLY. Writes exactly one file, DIAGNOSIS.txt, and modifies nothing else.
It imports the extractors from the baseline script sitting next to it, so the
feature matrix it inspects is built by the same code path as the real run.

Drop this file in the SAME FOLDER as the baseline script. The filename differs
by location -- run_static_prediction_2.py in the research room,
run_static_baseline.py in the packaged copy -- so it auto-detects, and
--baseline-module overrides if that fails. Line numbers in this file's comments
refer to the packaged copy; the same functions exist in both.

WHY THIS EXISTS
---------------
In the beeswarm, four features point the "wrong" way:

    Age                  high -> LOWER predicted stroke risk
    Hypertension         =1   -> LOWER predicted stroke risk
    NOAC_Quality_Score   high -> HIGHER predicted stroke risk
    NOAC_On_Treatment    =1   -> HIGHER predicted stroke risk

while the twelve comorbidity flags and CCI all point the expected way. The plot
is NOT mirrored -- run_static_baseline.py:408 explains a scalar
`predict_proba(x)[:, 1]`, so positive SHAP means "pushes toward stroke", and a
mirrored axis would have flipped all seventeen rows together, not four.

So the flip is per-feature and comes from upstream. This script tests the
candidate causes and prints the answer as TEXT, because text comes out of the
research room easily and PNGs do not.

SECTIONS
--------
  1  Raw value audit      -- do comorbidity rows carry values other than 1?
  2  Univariate direction -- which way does each feature point BEFORE modelling?
  3  Age                  -- the Age=0 missing-birth-year sentinel
  4  Competing risk       -- do old patients die instead of stroking?
  5  Prevalent stroke     -- are prior-stroke patients sitting in the negatives?
  6  Comorbidity flags    -- how many are suppressed by the interval-closure rule?
  7  NOAC                 -- the Using_/Not_Using_ concept mix and the NaN->0 fill
  8  TreeSHAP vs PermSHAP -- is the explainer itself producing the flip?

USAGE
-----
  python diagnose_shap.py                        # all windows from config.yaml
  python diagnose_shap.py --window 2018-2020     # one window
  python diagnose_shap.py --limit-patients 2000  # fast smoke test
  python diagnose_shap.py --skip-model           # sections 1-7 only, no training

Sections 1-7 need no model and take about as long as one feature build.
Section 8 trains the same 5-fold CV as the real run, so it costs a full run.
"""
import argparse
import importlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent

SEP = '=' * 78
SUB = '-' * 78

# ===========================================================================
# Locate the baseline script
# ===========================================================================
# The baseline has different filenames in different places: the packaged copy
# is run_static_baseline.py, the research-room copy is run_static_prediction_2.py.
# Rather than hardcode one, import whichever is sitting next to this file.
B = None
BASELINE_NAME = '?'

CANDIDATE_MODULES = [
    'run_static_prediction_2',   # research room
    'run_static_baseline',       # packaged copy
    'run_static_prediction',
]

REQUIRED_ATTRS = [
    'COMORBIDITY_FEATURES', 'STATIC_FEATURE_NAMES', 'load_config',
    'load_raw_data', 'subsample_patients', 'expand_windows',
    'build_static_features', 'prepare_columns', 'make_patient_split',
    'run_patient_split_cv',
]


def load_baseline(explicit=None):
    """Import the baseline script as a module. Sets the globals B / BASELINE_NAME."""
    global B, BASELINE_NAME

    names = []
    if explicit:
        names.append(explicit[:-3] if explicit.endswith('.py') else explicit)
    names.extend(CANDIDATE_MODULES)
    # Any other run_static*.py sitting beside this file.
    for p in sorted(ROOT.glob('run_static*.py')):
        if p.stem not in names and p.stem != Path(__file__).stem:
            names.append(p.stem)

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    tried, seen = [], set()
    for name in names:
        if name in seen:
            continue
        seen.add(name)
        if not (ROOT / (name + '.py')).exists():
            continue
        tried.append(name + '.py')
        try:
            mod = importlib.import_module(name)
        except Exception as exc:
            print(f'  {name}.py: import failed ({exc})')
            continue
        missing = [a for a in REQUIRED_ATTRS if not hasattr(mod, a)]
        if missing:
            print(f'  {name}.py: not the baseline (missing {", ".join(missing[:3])}...)')
            continue
        B, BASELINE_NAME = mod, name + '.py'
        print(f'  baseline module: {BASELINE_NAME}')
        return mod

    sys.exit(
        'Could not find the baseline script next to this file.\n'
        f'  Looked in : {ROOT}\n'
        f'  Tried     : {", ".join(tried) if tried else "(nothing matched run_static*.py)"}\n'
        '\n'
        'diagnose_shap.py must sit in the SAME folder as the baseline script,\n'
        'because it reuses its extractors. If yours has another name, pass it:\n'
        '  python diagnose_shap.py --baseline-module run_static_prediction_2')


# ===========================================================================
# Report buffer
# ===========================================================================
class Report:
    """Collects lines, echoes them to stdout, writes them out at the end."""

    def __init__(self):
        self.lines = []
        self.quiet = False   # --brief: keep the full file, print only the verdict

    def __call__(self, text=''):
        for line in str(text).split('\n'):
            if not self.quiet:
                print(line)
            self.lines.append(line)

    def head(self, title):
        self('')
        self(SEP)
        self(title)
        self(SEP)

    def sub(self, title):
        self('')
        self(title)
        self(SUB)

    def save(self, path):
        Path(path).write_text('\n'.join(self.lines) + '\n', encoding='utf-8')


class Verdict:
    """One line per check, so the whole conclusion fits in a single screenshot.

    CAUSE   -- a defect confirmed by the data; fix it.
    SUSPECT -- elevated, needs your judgement.
    CLEAR   -- checked, not the problem.
    """
    ORDER = {'CAUSE': 0, 'SUSPECT': 1, 'INFO': 2, 'CLEAR': 3}

    def __init__(self):
        self.items = []

    def add(self, status, key, msg):
        self.items.append((status, key, msg))

    def render(self, R):
        was_quiet, R.quiet = R.quiet, False
        R('')
        R(SEP)
        R('VERDICT  --  screenshot THIS block')
        R(SEP)
        R('')
        if not self.items:
            R('  (no checks ran)')
        for st, key, msg in sorted(self.items,
                                   key=lambda t: (self.ORDER.get(t[0], 9), t[1])):
            R(f'  [{st:<7}] {key:<24} {msg}')
        R('')
        R('  CAUSE   = confirmed defect, fix it')
        R('  SUSPECT = elevated, needs judgement')
        R('  CLEAR   = checked, not the problem')
        R(SEP)
        R.quiet = was_quiet


def pct(numerator, denominator):
    return 100.0 * numerator / denominator if denominator else float('nan')


def rate_line(name, n, n_pos, width=44):
    """'<name>   n=1,234   stroke=56 (4.54%)'"""
    return f'  {name:<{width}} n={n:>7,}   stroke={n_pos:>6,} ({pct(n_pos, n):5.2f}%)'


# ===========================================================================
# 1. Raw value audit  -- the cheapest, highest-yield check
# ===========================================================================
def section_raw_values(R, V, raw_df, noac_qa_df):
    R.head('1. RAW VALUE AUDIT  --  are comorbidity flags really presence-only?')
    R('')
    R('ComorbidityExtractor (run_static_baseline.py:159-167) NEVER reads')
    R("row['Value'] -- it hardcodes the flag to 1 whenever a row exists with a")
    R('valid time span. If the export carries explicit negatives (Value 0 / N /')
    R('"No"), every one of them is being counted as a POSITIVE diagnosis.')
    R('')
    R('If the Value column below shows anything other than a single value for')
    R('the comorbidity concepts, that alone explains the Hypertension flip.')

    R.sub('Distinct Values per comorbidity concept')
    concepts = list(B.COMORBIDITY_FEATURES) + ['Birth_Year', 'sex', 'Date_Ptira']
    multi, absent = [], []
    for concept in concepts:
        rows = raw_df[raw_df['ConceptName'] == concept]
        if rows.empty:
            R(f'  {concept:<32} ABSENT from the export')
            if concept in B.COMORBIDITY_FEATURES:
                absent.append(concept)
            continue
        vals = rows['Value'].astype(str).str.strip()
        uniq = vals.value_counts()
        shown = ', '.join(f'{v!r}x{c:,}' for v, c in uniq.head(6).items())
        more = f'  (+{len(uniq) - 6} more distinct)' if len(uniq) > 6 else ''
        R(f'  {concept:<32} {len(rows):>9,} rows  {len(uniq):>4} distinct: {shown}{more}')
        if concept in B.COMORBIDITY_FEATURES and len(uniq) > 1:
            n_non1 = int((vals != '1').sum())
            multi.append((concept, len(uniq), n_non1, len(rows)))

    if multi:
        worst = ', '.join(f'{c}({n1:,}/{tot:,} not "1")' for c, _, n1, tot in multi[:3])
        V.add('CAUSE', 'comorbidity Value',
              f'{len(multi)} concept(s) carry non-1 Values but the flag ignores '
              f'Value: {worst}')
    else:
        V.add('CLEAR', 'comorbidity Value',
              'all comorbidity rows carry a single Value; presence-only coding is faithful')
    if absent:
        V.add('INFO', 'absent concepts',
              f'{len(absent)} comorbidity concept(s) not in the export: '
              f'{", ".join(absent[:4])}')

    R.sub('EndTime shape per comorbidity concept (drives the interval-closure rule)')
    R('  A row counts as "active" only if EndTime is missing, or equals')
    R('  StartTime, or is >= obs_end. Rows whose interval CLOSED before obs_end')
    R('  read as ABSENT -- see section 6.')
    R('')
    for concept in B.COMORBIDITY_FEATURES:
        rows = raw_df[raw_df['ConceptName'] == concept]
        if rows.empty:
            continue
        n_na = int(rows['EndTime'].isna().sum())
        n_point = int((rows['EndTime'] == rows['StartTime']).sum())
        n_interval = len(rows) - n_na - n_point
        R(f'  {concept:<32} EndTime: {n_na:>8,} missing  '
          f'{n_point:>8,} point  {n_interval:>8,} interval')

    R.sub('df_Noac_QA.csv concepts')
    if 'ConceptName' in noac_qa_df.columns:
        counts = noac_qa_df['ConceptName'].value_counts()
        for name, n in counts.items():
            sub = noac_qa_df[noac_qa_df['ConceptName'] == name]
            v = pd.to_numeric(sub['Value'], errors='coerce')
            R(f'  {str(name):<44} {n:>9,} rows   '
              f'Value min={v.min():.4f} mean={v.mean():.4f} max={v.max():.4f}')
        nu = [c for c in counts.index if str(c).lower().startswith('not_using')]
        if nu:
            n_nu = int(noac_qa_df['ConceptName'].isin(nu).sum())
            V.add('CAUSE', 'NOAC concept mix',
                  f'{n_nu:,}/{len(noac_qa_df):,} QA rows are Not_Using_* but are '
                  f'averaged into NOAC_Quality_Score and set On_Treatment=1')
        elif len(counts) <= 1:
            V.add('CLEAR', 'NOAC concept mix',
                  'only one QA concept present; nothing is being averaged together')
        if len(counts) > 1:
            R('')
            R('  >>> More than one concept present. NOACQualityExtractor')
            R('  >>> (run_static_baseline.py:202) filters by TIME ONLY, never by')
            R('  >>> ConceptName, so these are being AVERAGED TOGETHER. If one of')
            R('  >>> them is Not_Using_NoacAbsCI_QA_pattern, the score is a')
            R('  >>> quality measure averaged with its own logical complement.')


# ===========================================================================
# 2. Univariate direction -- the ground truth to compare SHAP against
# ===========================================================================
def section_univariate(R, feats, feature_cols):
    R.head('2. UNIVARIATE DIRECTION  --  which way does each feature point?')
    R('')
    R('This is the UNCONDITIONAL truth, computed straight from the data with no')
    R('model involved. Compare it against the SHAP directions in section 8.')
    R('A feature that disagrees between the two is being flipped by')
    R('CONDITIONING (other features absorbing its signal), not by a bug.')

    y = feats['label']
    base = y.mean()
    R('')
    R(f'  Base stroke rate: {base * 100:.2f}%  ({int(y.sum()):,} / {len(y):,} rows)')

    rows = []
    for col in feature_cols:
        x = pd.to_numeric(feats[col], errors='coerce')
        if x.notna().sum() == 0:
            continue
        # Point-biserial / Pearson correlation with the label.
        if x.std(skipna=True) == 0:
            corr = float('nan')
        else:
            corr = float(x.corr(y))
        uniq = x.dropna().unique()
        if set(np.unique(uniq)).issubset({0, 1}) and len(uniq) <= 2:
            n0 = int((x == 0).sum())
            n1 = int((x == 1).sum())
            r0 = y[x == 0].mean() if n0 else float('nan')
            r1 = y[x == 1].mean() if n1 else float('nan')
            rows.append({'feature': col, 'kind': 'binary', 'corr': corr,
                         'lo_n': n0, 'lo_rate': r0, 'hi_n': n1, 'hi_rate': r1})
        else:
            # Continuous: compare bottom vs top quartile.
            q1, q3 = x.quantile(0.25), x.quantile(0.75)
            lo, hi = x <= q1, x >= q3
            rows.append({'feature': col, 'kind': 'continuous', 'corr': corr,
                         'lo_n': int(lo.sum()), 'lo_rate': y[lo].mean(),
                         'hi_n': int(hi.sum()), 'hi_rate': y[hi].mean()})

    uni = pd.DataFrame(rows)
    if uni.empty:
        R('  (no usable features)')
        return uni
    uni['direction'] = np.where(uni['hi_rate'] > uni['lo_rate'], 'UP', 'DOWN')

    R.sub('Stroke rate at LOW vs HIGH feature value (binary: 0 vs 1; '
          'continuous: Q1 vs Q4)')
    R(f'  {"feature":<28}{"kind":<11}{"low value":>18}{"high value":>18}'
      f'{"corr":>9}  dir')
    for _, r in uni.sort_values('corr', key=abs, ascending=False).iterrows():
        lo = f'{r["lo_rate"] * 100:5.2f}% (n={r["lo_n"]:,})'
        hi = f'{r["hi_rate"] * 100:5.2f}% (n={r["hi_n"]:,})'
        R(f'  {r["feature"]:<28}{r["kind"]:<11}{lo:>18}{hi:>18}'
          f'{r["corr"]:>9.4f}  {r["direction"]}')

    R('')
    R('  dir = UP   means higher feature value goes with MORE stroke')
    R('  dir = DOWN means higher feature value goes with LESS stroke')
    return uni


# ===========================================================================
# 3. Age
# ===========================================================================
def section_age(R, V, feats):
    R.head('3. AGE  --  the missing-birth-year sentinel')
    R('')
    R('run_static_baseline.py:147-148 sets Age = 0 when Birth_Year is missing,')
    R('rather than NaN. Age 0 lands at the extreme LOW end of the range, so')
    R('every undocumented patient becomes "very young" to the model. If that')
    R('group is large and its stroke rate differs from the cohort, it can')
    R('single-handedly invert the direction of the Age row in the beeswarm.')

    age = pd.to_numeric(feats['Age'], errors='coerce')
    y = feats['label']
    n = len(age)

    R.sub('Age sanity')
    R(rate_line('Age == 0  (missing Birth_Year sentinel)',
                int((age == 0).sum()), int(y[age == 0].sum())))
    R(rate_line('Age < 0   (birth year after obs_end)',
                int((age < 0).sum()), int(y[age < 0].sum())))
    R(rate_line('Age 1..17 (implausible for this cohort)',
                int(((age >= 1) & (age < 18)).sum()),
                int(y[(age >= 1) & (age < 18)].sum())))
    R(rate_line('Age > 110 (Value probably not a 4-digit year)',
                int((age > 110).sum()), int(y[age > 110].sum())))
    R(rate_line('Age 18..110 (plausible)',
                int(((age >= 18) & (age <= 110)).sum()),
                int(y[(age >= 18) & (age <= 110)].sum())))
    R('')
    R(f'  Age distribution: min={age.min():.0f}  p25={age.quantile(.25):.0f}  '
      f'median={age.median():.0f}  p75={age.quantile(.75):.0f}  max={age.max():.0f}')
    R(f'  Percent of rows with Age == 0: {pct(int((age == 0).sum()), n):.2f}%')

    R.sub('Crude stroke rate by age decade (this is the direction Age SHOULD have)')
    plausible = (age >= 18) & (age <= 110)
    decade = (age // 10 * 10).where(plausible)
    for d in sorted(decade.dropna().unique()):
        m = decade == d
        R(rate_line(f'age {int(d)}-{int(d) + 9}', int(m.sum()), int(y[m].sum())))
    R('')
    R('  If the rate RISES with age here but the beeswarm shows old age pushing')
    R('  LEFT, then Age is not wrong in the data -- it is being flipped by')
    R('  conditioning on the other features. See sections 4, 5 and 8.')

    # --- verdict ---
    n_zero = int((age == 0).sum())
    p_zero = pct(n_zero, n)
    if p_zero >= 1.0:
        V.add('CAUSE' if p_zero >= 5 else 'SUSPECT', 'Age=0 sentinel',
              f'{n_zero:,} rows ({p_zero:.1f}%) have Age=0 from a missing '
              f'Birth_Year, sitting at the low end of the range')
    else:
        V.add('CLEAR', 'Age=0 sentinel',
              f'only {n_zero:,} rows ({p_zero:.2f}%) have Age=0')
    # Always emit this line: silence would be ambiguous between "checked, none
    # found" and "never checked". Birth_Year = 1 (the make_baseline_inputs blank
    # sentinel) shows up here as Age ~2019.
    n_high = int((age > 110).sum())
    n_neg = int((age < 0).sum())
    n_child = int(((age >= 1) & (age < 18)).sum())
    n_odd = n_high + n_neg
    if n_odd or n_child:
        V.add('SUSPECT', 'Age out of range',
              f'{n_high:,} rows Age>110 (Birth_Year=1 sentinel lands here), '
              f'{n_neg:,} rows Age<0, {n_child:,} rows Age 1-17')
    else:
        V.add('CLEAR', 'Age out of range',
              'no Age>110, Age<0 or Age 1-17 — no Birth_Year=1 sentinel and no '
              'packed-date birth years')

    old = (age >= 75) & (age <= 110)
    young = (age >= 18) & (age < 75)
    if int(old.sum()) and int(young.sum()):
        r_old, r_young = y[old].mean(), y[young].mean()
        if r_old > r_young:
            V.add('CLEAR', 'Age direction (crude)',
                  f'stroke rate RISES with age as expected '
                  f'({r_young * 100:.2f}% under 75 -> {r_old * 100:.2f}% 75+)')
        else:
            V.add('SUSPECT', 'Age direction (crude)',
                  f'stroke rate FALLS with age in the raw data '
                  f'({r_young * 100:.2f}% under 75 -> {r_old * 100:.2f}% 75+) '
                  f'— SHAP is faithfully reporting the data; the cause is cohort '
                  f'or outcome construction, NOT a sign flip')
    return age


# ===========================================================================
# 4. Competing risk of death
# ===========================================================================
def section_competing_risk(R, V, feats, age, raw_df, windows, cfg):
    R.head('4. COMPETING RISK OF DEATH')
    R('')
    R(f"config.yaml sets check_alive: {cfg.get('check_alive')}.")
    if not cfg.get('check_alive'):
        R('')
        R('With check_alive FALSE, patient_alive_in_window (:220-227) is never')
        R('called, so patients who DIED stay in the cohort labelled 0. Death')
        R('rises steeply with age, so the design systematically converts old')
        R('patients into negatives -- which would make old age look protective.')

    deaths = raw_df[raw_df['ConceptName'] == 'Date_Ptira']
    if deaths.empty:
        R('')
        R('  No Date_Ptira rows in the export -- this check cannot run, and the')
        R('  competing-risk hypothesis can be neither confirmed nor excluded here.')
        V.add('INFO', 'competing risk',
              'no Date_Ptira rows in the export; cannot test')
        return
    death_date = deaths.groupby('PatientID')['StartTime'].min()

    R('')
    R(f'  Date_Ptira rows: {len(deaths):,}   patients with a death date: '
      f'{death_date.notna().sum():,}')

    d = feats[['PatientID', 'label']].copy()
    d['age'] = age.values
    d['death'] = d['PatientID'].map(death_date)

    # Prediction window for the last configured window; feats may span several,
    # so report per window_id when present.
    for w in windows:
        pred_start = pd.Timestamp(f"{w['pred_start']}-01-01")
        pred_end = pd.Timestamp(f"{w['pred_end']}-12-31")
        sel = d if 'window_id' not in feats.columns else d[feats['window_id'].values == w['name']]
        if sel.empty:
            continue
        R.sub(f"{w['name']}  (prediction year {w['pred_start']})")
        died_before_end = sel['death'].notna() & (sel['death'] <= pred_end)
        died_in_pred = (sel['death'].notna() & (sel['death'] >= pred_start)
                        & (sel['death'] <= pred_end))
        R(rate_line('died on/before end of prediction year',
                    int(died_before_end.sum()), int(sel.loc[died_before_end, 'label'].sum())))
        R(rate_line('died DURING the prediction year',
                    int(died_in_pred.sum()), int(sel.loc[died_in_pred, 'label'].sum())))
        R(rate_line('alive through the prediction year',
                    int((~died_before_end).sum()),
                    int(sel.loc[~died_before_end, 'label'].sum())))

        R('')
        R('  Death rate and stroke rate by age decade:')
        plausible = (sel['age'] >= 18) & (sel['age'] <= 110)
        dec = (sel['age'] // 10 * 10).where(plausible)
        R(f'    {"decade":<12}{"n":>9}{"died":>12}{"stroke":>12}'
          f'{"stroke|alive":>15}')
        for dv in sorted(dec.dropna().unique()):
            m = dec == dv
            n_m = int(m.sum())
            n_died = int(died_before_end[m].sum())
            n_str = int(sel.loc[m, 'label'].sum())
            alive_m = m & (~died_before_end)
            n_alive = int(alive_m.sum())
            n_str_alive = int(sel.loc[alive_m, 'label'].sum())
            R(f'    {int(dv):<12}{n_m:>9,}{pct(n_died, n_m):>11.2f}%'
              f'{pct(n_str, n_m):>11.2f}%{pct(n_str_alive, n_alive):>14.2f}%')
        R('')
        R('  If "stroke" falls with age while "died" climbs, but "stroke|alive"')
        R('  (restricted to survivors) RISES with age, the Age inversion is a')
        R('  competing-risk artefact of the label, not a coding bug.')

        # --- the group that matters most: dead BEFORE the prediction year ---
        # These patients cannot have the outcome. They are labelled 0 purely by
        # construction, and they are the oldest rows in the cohort.
        dead_before_start = sel['death'].notna() & (sel['death'] < pred_start)
        n_dbs = int(dead_before_start.sum())
        R('')
        R(rate_line('DIED BEFORE the prediction year began '
                    '(guaranteed negatives)', n_dbs,
                    int(sel.loc[dead_before_start, 'label'].sum())))
        if n_dbs:
            a = sel.loc[dead_before_start, 'age']
            R(f'    their age: median={a.median():.0f}   '
              f'cohort median={sel["age"].median():.0f}')

        # --- verdict, on the LAST window processed ---
        old = (sel['age'] >= 75) & (sel['age'] <= 110)
        young = (sel['age'] >= 18) & (sel['age'] < 75)
        d_rate = pct(int(died_before_end.sum()), len(sel))
        p_dbs = pct(n_dbs, len(sel))

        if p_dbs >= 5:
            V.add('CAUSE', 'dead before pred start',
                  f'{n_dbs:,} rows ({p_dbs:.1f}%) died BEFORE the prediction '
                  f'year and are labelled 0 by construction — they cannot have '
                  f'the outcome; rerun with --alive-at-prediction-start')
        else:
            V.add('CLEAR', 'dead before pred start',
                  f'only {n_dbs:,} rows ({p_dbs:.1f}%) died before the '
                  f'prediction year began')

        if int(old.sum()) and int(young.sum()):
            at_risk = ~dead_before_start
            r_old_all = sel.loc[old, 'label'].mean()
            r_yng_all = sel.loc[young, 'label'].mean()
            oa, ya = old & at_risk, young & at_risk
            r_old_ar = sel.loc[oa, 'label'].mean() if int(oa.sum()) else float('nan')
            r_yng_ar = sel.loc[ya, 'label'].mean() if int(ya.sum()) else float('nan')
            R('')
            R(f'  Stroke rate 75+ vs under-75, all rows          : '
              f'{r_old_all * 100:.2f}% vs {r_yng_all * 100:.2f}%')
            R(f'  Same, restricted to alive at prediction start  : '
              f'{r_old_ar * 100:.2f}% vs {r_yng_ar * 100:.2f}%')
            if (r_old_all <= r_yng_all) and (r_old_ar > r_yng_ar):
                V.add('CAUSE', 'competing risk',
                      f'age looks protective overall but the direction REVERSES '
                      f'once the dead-before-start rows are removed '
                      f'({r_old_all * 100:.2f}% -> {r_old_ar * 100:.2f}% for 75+)')
            elif r_old_all <= r_yng_all:
                V.add('SUSPECT', 'competing risk',
                      f'{d_rate:.1f}% of rows died; removing dead-before-start '
                      f'rows does not by itself reverse the age direction '
                      f'({r_old_ar * 100:.2f}% vs {r_yng_ar * 100:.2f}% for 75+) '
                      f'— mortality this high still distorts the outcome')
            else:
                V.add('CLEAR', 'competing risk',
                      f'age already points the expected way ({d_rate:.1f}% of '
                      f'rows died)')


# ===========================================================================
# 5. Prevalent stroke sitting in the negative class
# ===========================================================================
def section_prevalent_stroke(R, V, feats, age, raw_df, windows, target_event):
    R.head('5. PREVALENT STROKE IN THE NEGATIVE CLASS')
    R('')
    R('A patient who stroked DURING the observation window but not in the')
    R('prediction year is labelled 0. Prior stroke is deliberately excluded')
    R('from COMORBIDITY_FEATURES (README.txt section 7), so the single')
    R('strongest predictor of recurrent stroke is both unusable as a feature')
    R('AND concentrated in the negatives. Those patients are old.')

    ev = raw_df[raw_df['ConceptName'] == target_event]
    if ev.empty:
        R('')
        R(f'  No {target_event} rows found. Cannot run this check.')
        return

    d = feats[['PatientID', 'label']].copy()
    d['age'] = age.values

    for w in windows:
        obs_start = pd.Timestamp(f"{w['obs_start']}-01-01")
        obs_end = pd.Timestamp(f"{w['obs_end']}-12-31")
        prior_ids = set(ev.loc[(ev['StartTime'] >= obs_start)
                               & (ev['StartTime'] <= obs_end), 'PatientID'].unique())
        sel = d if 'window_id' not in feats.columns else d[feats['window_id'].values == w['name']]
        if sel.empty:
            continue
        R.sub(f"{w['name']}  (obs {w['obs_start']}-{w['obs_end']}, "
              f"pred {w['pred_start']})")
        prior = sel['PatientID'].isin(prior_ids)
        R(rate_line('stroked during the OBSERVATION window',
                    int(prior.sum()), int(sel.loc[prior, 'label'].sum())))
        R(rate_line('no stroke during the observation window',
                    int((~prior).sum()), int(sel.loc[~prior, 'label'].sum())))
        neg_prior = prior & (sel['label'] == 0)
        R('')
        R(f'  Prior-stroke patients labelled 0 (negatives): '
          f'{int(neg_prior.sum()):,}')
        if int(neg_prior.sum()):
            a = sel.loc[neg_prior, 'age']
            R(f'    their age: median={a.median():.0f}  '
              f'p25={a.quantile(.25):.0f}  p75={a.quantile(.75):.0f}')
            a_all = sel['age']
            R(f'    whole cohort age: median={a_all.median():.0f}  '
              f'p25={a_all.quantile(.25):.0f}  p75={a_all.quantile(.75):.0f}')
        R('')
        R('  If the prior-stroke group is markedly OLDER than the cohort and')
        R('  most of it sits in the negative class, that is a second mechanism')
        R('  pushing old age toward label 0.')

        # --- verdict, on the LAST window processed ---
        n_prior = int(prior.sum())
        n_neg_prior = int(neg_prior.sum())
        if n_prior:
            share = pct(n_neg_prior, n_prior)
            med_prior = sel.loc[neg_prior, 'age'].median() if n_neg_prior else float('nan')
            med_all = sel['age'].median()
            older = (not np.isnan(med_prior)) and med_prior > med_all
            status = 'CAUSE' if (share >= 60 and older) else 'SUSPECT'
            V.add(status, 'prevalent stroke',
                  f'{n_neg_prior:,}/{n_prior:,} ({share:.0f}%) prior-stroke rows '
                  f'are labelled 0; median age {med_prior:.0f} vs cohort '
                  f'{med_all:.0f}')
        else:
            V.add('CLEAR', 'prevalent stroke',
                  'no patients stroked during the observation window')


# ===========================================================================
# 6. Comorbidity flags suppressed by the interval-closure rule
# ===========================================================================
def section_comorbidity_flags(R, V, feats, raw_df, windows):
    R.head('6. COMORBIDITY FLAGS  --  suppressed by the interval-closure rule')
    R('')
    R('run_static_baseline.py:165 marks a comorbidity active only if')
    R('    start <= obs_end AND (end == start OR end >= obs_end)')
    R('so a diagnosis whose interval CLOSED before obs_end reads as ABSENT.')
    R('The "=0" group is then contaminated with real cases rather than being a')
    R('healthy comparison group -- which can flip the sign of the flag.')

    for w in windows:
        obs_end = pd.Timestamp(f"{w['obs_end']}-12-31")
        sel_mask = (np.ones(len(feats), dtype=bool) if 'window_id' not in feats.columns
                    else (feats['window_id'].values == w['name']))
        sel = feats[sel_mask]
        if sel.empty:
            continue
        R.sub(f"{w['name']}  (obs_end {obs_end.date()})")
        R(f'  {"concept":<30}{"ever recorded":>15}{"flagged=1":>12}'
          f'{"suppressed":>12}{"stroke|suppressed":>20}')
        base_rate = sel['label'].mean()
        sup_findings = []
        for concept in B.COMORBIDITY_FEATURES:
            rows = raw_df[(raw_df['ConceptName'] == concept)
                          & (raw_df['StartTime'] <= obs_end)]
            if rows.empty:
                R(f'  {concept:<30}{0:>15}{0:>12}{0:>12}{"-":>20}')
                continue
            ever = set(rows['PatientID'].unique())
            active_mask = (rows['EndTime'].isna()
                           | (rows['EndTime'] == rows['StartTime'])
                           | (rows['EndTime'] >= obs_end))
            active = set(rows.loc[active_mask, 'PatientID'].unique())
            suppressed = ever - active
            in_sel = sel['PatientID'].isin(suppressed)
            n_sup = int(in_sel.sum())
            rate = (f'{pct(int(sel.loc[in_sel, "label"].sum()), n_sup):5.2f}%'
                    if n_sup else '-')
            R(f'  {concept:<30}{len(ever):>15,}{len(active):>12,}'
              f'{len(suppressed):>12,}{rate:>20}')
            if n_sup and len(ever):
                sup_rate = sel.loc[in_sel, 'label'].mean()
                sup_findings.append((concept, len(suppressed), len(ever), sup_rate,
                                     n_sup))
        R('')
        R(f'  Cohort base stroke rate: {base_rate * 100:.2f}%')
        R('')
        R('  A large "suppressed" count on Hypertension, with a stroke rate')
        R('  ABOVE the base rate, confirms that Hypertension=0 is contaminated')
        R('  and explains why the flag reads as protective.')

        # --- verdict, on the LAST window processed ---
        bad = [f for f in sup_findings
               if f[1] / max(f[2], 1) >= 0.10 and f[3] > base_rate]
        if bad:
            bad.sort(key=lambda f: -f[1])
            top = ', '.join(
                f'{c}({ns:,}/{ne:,}, {r * 100:.2f}% vs {base_rate * 100:.2f}% base)'
                for c, ns, ne, r, _ in bad[:2])
            V.add('CAUSE', 'interval-closure rule',
                  f'{len(bad)} flag(s) suppressed for >=10% of cases AND the '
                  f'suppressed group strokes above base: {top}')
        elif sup_findings:
            V.add('CLEAR', 'interval-closure rule',
                  'suppressed groups are small or do not stroke above the base rate')
        else:
            V.add('CLEAR', 'interval-closure rule',
                  'no comorbidity intervals close before obs_end')


# ===========================================================================
# 7. NOAC features
# ===========================================================================
def section_noac(R, V, feats, raw_df, noac_qa_df, windows):
    R.head('7. NOAC FEATURES  --  concept mixing and the NaN -> 0 fill')
    R('')
    R('Two defects, both in code:')
    R('  (a) run_static_baseline.py:202 filters NOAC QA rows by TIME only, never')
    R('      by ConceptName, so Using_Noac_AbsCI_QA_pattern and')
    R('      Not_Using_NoacAbsCI_QA_pattern are averaged together.')
    R('  (b) run_static_baseline.py:297 fillna(0) turns "no NOAC assessment"')
    R('      into a quality score of 0.0 -- the WORST value on a 0..1 scale.')
    R('      The feature stops measuring quality and starts measuring cohort')
    R('      membership: "is this an anticoagulated AF patient".')
    R('')
    R('That is why NOAC_On_Treatment and NOAC_Quality_Score point toward MORE')
    R('stroke. They are almost certainly not wrong -- they are just not')
    R('measuring what their names claim.')

    concepts = (noac_qa_df['ConceptName'].astype(str).unique().tolist()
                if 'ConceptName' in noac_qa_df.columns else [])
    using = [c for c in concepts if c.lower().startswith('using')]
    not_using = [c for c in concepts if c.lower().startswith('not_using')]

    R.sub('Concept split in df_Noac_QA.csv')
    R(f'  Using_*      concepts: {using}')
    R(f'  Not_Using_*  concepts: {not_using}')
    if not_using:
        n_nu = int(noac_qa_df['ConceptName'].isin(not_using).sum())
        R(f'  Not_Using_* rows: {n_nu:,} of {len(noac_qa_df):,} '
          f'({pct(n_nu, len(noac_qa_df)):.1f}%) -- all of these are currently')
        R('  being averaged into NOAC_Quality_Score and are setting')
        R('  NOAC_On_Treatment = 1.')

    R.sub('Effect of the NaN -> 0 fill')
    if 'NOAC_On_Treatment' in feats.columns:
        on = pd.to_numeric(feats['NOAC_On_Treatment'], errors='coerce')
        y = feats['label']
        R(rate_line('NOAC_On_Treatment = 1 (has ANY QA row)',
                    int((on == 1).sum()), int(y[on == 1].sum())))
        R(rate_line('NOAC_On_Treatment = 0 (no QA row at all)',
                    int((on == 0).sum()), int(y[on == 0].sum())))
        R('')
        R('  Every row in the second group gets NOAC_Quality_Score = 0.0 after')
        R('  the fill, so "score 0" and "never assessed" are indistinguishable.')

        n_off = int((on == 0).sum())
        p_off = pct(n_off, len(on))
        r_on = y[on == 1].mean() if int((on == 1).sum()) else float('nan')
        r_off = y[on == 0].mean() if n_off else float('nan')
        if p_off >= 5:
            V.add('CAUSE', 'NOAC NaN->0 fill',
                  f'{n_off:,} rows ({p_off:.0f}%) have no QA record and are given '
                  f'Quality_Score=0.0; stroke {r_off * 100:.2f}% vs '
                  f'{r_on * 100:.2f}% for assessed — the feature encodes cohort '
                  f'membership, not quality')
        else:
            V.add('CLEAR', 'NOAC NaN->0 fill',
                  f'only {n_off:,} rows ({p_off:.1f}%) lack a QA record')

    # Recompute the score with the Using_* filter, to show what changes.
    if using and not_using:
        R.sub('NOAC_Quality_Score: current (mixed) vs Using_*-only')
        qa = noac_qa_df.copy()
        qa['Value'] = pd.to_numeric(qa['Value'], errors='coerce')
        for w in windows:
            obs_start = pd.Timestamp(f"{w['obs_start']}-01-01")
            obs_end = pd.Timestamp(f"{w['obs_end']}-12-31")
            win = qa[(qa['StartTime'] >= obs_start) & (qa['StartTime'] <= obs_end)]
            if win.empty:
                continue
            mixed = win.groupby('PatientID')['Value'].mean()
            only_using = (win[win['ConceptName'].isin(using)]
                          .groupby('PatientID')['Value'].mean())
            joined = pd.DataFrame({'mixed': mixed}).join(
                only_using.rename('using_only'), how='left')
            both = joined.dropna()
            corr = (float(both['mixed'].corr(both['using_only']))
                    if len(both) > 1 else float('nan'))
            R(f"  {w['name']}: patients={len(joined):,}   "
              f"mixed mean={joined['mixed'].mean():.4f}   "
              f"Using_*-only mean={joined['using_only'].mean():.4f}   "
              f"corr={corr:.4f}")
        R('')
        R('  A correlation well below 1.0 means the two definitions rank')
        R('  patients differently, so the filter in section 3 of the fix list')
        R('  will materially change this feature.')


# ===========================================================================
# 8. TreeSHAP vs PermutationSHAP
# ===========================================================================
def signed_shap_table(values, X, feature_cols):
    """Mean signed SHAP per feature, plus corr(feature value, its SHAP value).

    That correlation IS the beeswarm direction as a number: positive means red
    (high feature value) sits on the RIGHT of the axis.
    """
    out = []
    for i, col in enumerate(feature_cols):
        sv = values[:, i]
        fv = pd.to_numeric(pd.Series(X[col].values), errors='coerce')
        if fv.std(skipna=True) == 0 or np.std(sv) == 0:
            corr = float('nan')
        else:
            corr = float(pd.Series(sv).corr(fv))
        out.append({'feature': col,
                    'mean_abs_shap': float(np.abs(sv).mean()),
                    'mean_signed_shap': float(sv.mean()),
                    'beeswarm_dir': corr})
    return pd.DataFrame(out)


def section_shap_compare(R, V, model, X_train, X_test, feature_cols, uni):
    R.head('8. TreeSHAP vs PermutationSHAP')
    R('')
    R('run_static_baseline.py:408 passes a CALLABLE to shap.Explainer, which')
    R('dispatches to PermutationExplainer with an Independent masker -- NOT')
    R('TreeSHAP. It scores the model on synthetic feature combinations that')
    R('never occur in reality (Age 30 with CCI 8). On strongly correlated')
    R('clinical features that off-manifold extrapolation is a known source of')
    R('sign flips.')
    R('')
    R('TreeSHAP with tree_path_dependent follows the tree structure instead and')
    R('respects the correlations the model actually saw. If the two disagree on')
    R('Age or Hypertension, the explainer is the problem, not the data.')

    import shap
    R('')
    R(f'  shap version: {getattr(shap, "__version__", "unknown")}')

    n = min(500, len(X_test))
    X_sample = X_test.sample(n, random_state=42) if len(X_test) > n else X_test.copy()

    # --- Permutation (exactly what the real run does) ---
    R('')
    R(f'  computing PermutationSHAP for {len(X_sample)} samples...')
    background = X_train.sample(min(100, len(X_train)), random_state=42)
    perm_explainer = shap.Explainer(lambda x: model.predict_proba(x)[:, 1],
                                    background, feature_names=feature_cols)
    perm_values = perm_explainer(X_sample).values
    perm_values = np.asarray(perm_values)
    if perm_values.ndim != 2 or perm_values.shape[1] != len(feature_cols):
        R(f'  !! unexpected PermutationSHAP shape {perm_values.shape}; '
          f'expected ({len(X_sample)}, {len(feature_cols)})')
        return
    perm = signed_shap_table(perm_values, X_sample, feature_cols)

    # --- TreeSHAP ---
    R(f'  computing TreeSHAP for {len(X_sample)} samples...')
    tree_explainer = shap.TreeExplainer(model)
    tree_values = tree_explainer.shap_values(X_sample)
    # XGBoost binary returns (n, f) on both shap 0.41 and 0.48, but be explicit:
    # older sklearn-API models can return a 2-element list, newer ones (n, f, 2).
    if isinstance(tree_values, list):
        R(f'  TreeSHAP returned a list of {len(tree_values)}; taking index 1 '
          f'(the positive class).')
        tree_values = tree_values[1]
    tree_values = np.asarray(tree_values)
    if tree_values.ndim == 3:
        R(f'  TreeSHAP returned shape {tree_values.shape}; taking [..., 1] '
          f'(the positive class).')
        tree_values = tree_values[..., 1]
    if tree_values.ndim != 2 or tree_values.shape[1] != len(feature_cols):
        R(f'  !! unexpected TreeSHAP shape {tree_values.shape}; '
          f'expected ({len(X_sample)}, {len(feature_cols)})')
        return
    tree = signed_shap_table(tree_values, X_sample, feature_cols)

    R.sub('Beeswarm direction, side by side')
    R('  beeswarm_dir = corr(feature value, its SHAP value).')
    R('  POSITIVE -> red (high value) sits on the RIGHT  -> raises stroke risk')
    R('  NEGATIVE -> red (high value) sits on the LEFT   -> lowers stroke risk')
    R('')
    merged = perm[['feature', 'mean_abs_shap', 'beeswarm_dir']].rename(
        columns={'mean_abs_shap': 'perm_absshap', 'beeswarm_dir': 'perm_dir'})
    merged = merged.merge(
        tree[['feature', 'mean_abs_shap', 'beeswarm_dir']].rename(
            columns={'mean_abs_shap': 'tree_absshap', 'beeswarm_dir': 'tree_dir'}),
        on='feature')
    if uni is not None and not uni.empty:
        merged = merged.merge(uni[['feature', 'corr', 'direction']].rename(
            columns={'corr': 'uni_corr', 'direction': 'uni_dir'}),
            on='feature', how='left')
    else:
        merged['uni_corr'] = float('nan')
        merged['uni_dir'] = '?'
    merged = merged.sort_values('perm_absshap', ascending=False)

    R(f'  {"feature":<28}{"|perm|":>9}{"perm_dir":>10}{"|tree|":>9}'
      f'{"tree_dir":>10}{"uni_corr":>10}  flags')
    disagree, conditioned = [], []
    for _, r in merged.iterrows():
        flags = []
        if (not np.isnan(r['perm_dir']) and not np.isnan(r['tree_dir'])
                and np.sign(r['perm_dir']) != np.sign(r['tree_dir'])):
            flags.append('EXPLAINER-DISAGREE')
            disagree.append(r['feature'])
        uni_sign = (1 if r.get('uni_dir') == 'UP'
                    else (-1 if r.get('uni_dir') == 'DOWN' else 0))
        if uni_sign and not np.isnan(r['tree_dir']) and np.sign(r['tree_dir']) != uni_sign:
            flags.append('FLIPPED-BY-CONDITIONING')
            conditioned.append(r['feature'])
        R(f'  {r["feature"]:<28}{r["perm_absshap"]:>9.4f}{r["perm_dir"]:>10.3f}'
          f'{r["tree_absshap"]:>9.4f}{r["tree_dir"]:>10.3f}'
          f'{r["uni_corr"]:>10.4f}  {" ".join(flags)}')

    if disagree:
        V.add('CAUSE', 'explainer (perm vs tree)',
              f'{len(disagree)} feature(s) flip sign between PermutationSHAP and '
              f'TreeSHAP: {", ".join(disagree[:4])} — switch run_shap() to '
              f'TreeExplainer')
    else:
        V.add('CLEAR', 'explainer (perm vs tree)',
              'TreeSHAP and PermutationSHAP agree on every sign; the explainer '
              'is not the problem')
    if conditioned:
        V.add('SUSPECT', 'flipped by conditioning',
              f'{len(conditioned)} feature(s) disagree with their own univariate '
              f'direction: {", ".join(conditioned[:4])} — confounding, not a bug')

    R('')
    R('  EXPLAINER-DISAGREE      -> the off-manifold masker is flipping the sign;')
    R('                             switch run_static_baseline.py:408 to TreeExplainer.')
    R('  FLIPPED-BY-CONDITIONING -> the data says one thing univariately and the')
    R('                             model says the opposite once other features are')
    R('                             held constant. Not a bug -- a confounding story')
    R('                             to write up. Sections 4-7 name the mechanism.')
    R('  Neither flag on a feature you expected to flip -> look again at sections')
    R('                             1 and 6; the encoding itself is wrong.')
    return merged


# ===========================================================================
# Main
# ===========================================================================
def main():
    ap = argparse.ArgumentParser(
        description='Diagnose contradictory SHAP directions. Read-only; '
                    'writes only DIAGNOSIS.txt.')
    ap.add_argument('--window', default=None, metavar='START-END',
                    help='Diagnose ONE window only, e.g. --window 2018-2020.')
    ap.add_argument('--limit-patients', type=int, default=None, metavar='N',
                    help='Use only N patients (stratified) for a fast check.')
    ap.add_argument('--skip-model', action='store_true',
                    help='Sections 1-7 only. No training, no SHAP.')
    ap.add_argument('--data-dir', default=None, help='Default: ./data')
    ap.add_argument('--config', default=None, help='Default: ./config.yaml')
    ap.add_argument('--out', default=None, help='Default: ./DIAGNOSIS.txt')
    ap.add_argument('--baseline-module', default=None, metavar='NAME',
                    help='Filename of the baseline script if auto-detection '
                         'fails, e.g. run_static_prediction_2')
    ap.add_argument('--brief', action='store_true',
                    help='Print ONLY the verdict block (one screenshot). The '
                         'full report is still written to DIAGNOSIS.txt.')
    args = ap.parse_args()

    load_baseline(args.baseline_module)

    cfg = B.load_config(Path(args.config) if args.config else ROOT / 'config.yaml')
    data_dir = Path(args.data_dir) if args.data_dir else ROOT / 'data'
    out_path = Path(args.out) if args.out else ROOT / 'DIAGNOSIS.txt'

    if args.window:
        try:
            a, b = args.window.split('-')
            cfg['windows'] = [{'obs_start': int(a), 'obs_end': int(b)}]
        except ValueError:
            sys.exit(f'--window must look like 2018-2020, got: {args.window}')

    target_event = cfg['target_event']
    seed = cfg['split']['random_state']

    R = Report()
    R.quiet = args.brief
    V = Verdict()
    R(SEP)
    R('SHAP DIRECTION DIAGNOSIS  --  static-only stroke baseline')
    R(SEP)
    R('')
    R('The beeswarm is NOT mirrored. run_shap() explains a scalar')
    R('predict_proba(x)[:, 1], so positive SHAP = pushes toward stroke, and a')
    R('mirrored axis would have flipped all 17 rows together rather than the 4')
    R('that are actually reversed. This report finds the real cause.')
    R('')
    R('Line numbers quoted below refer to the packaged run_static_baseline.py.')
    R('The same functions exist in your copy; find them by name if the numbers')
    R('do not line up.')
    R('')
    R(f'  baseline     : {BASELINE_NAME}')
    R(f'  target_event : {target_event}')
    R(f'  check_alive  : {cfg.get("check_alive")}')
    R(f'  windows      : ' + ', '.join(
        f'{w["obs_start"]}-{w["obs_end"]}' for w in cfg['windows']))
    if args.limit_patients:
        R(f'  *** SUBSAMPLED to {args.limit_patients} patients — indicative only ***')

    R.head('LOADING DATA')
    raw_df, noac_qa_df = B.load_raw_data(data_dir)
    if args.limit_patients:
        raw_df = B.subsample_patients(raw_df, target_event, args.limit_patients, seed)

    section_raw_values(R, V, raw_df, noac_qa_df)

    R.head('BUILDING FEATURES (same code path as the real run)')
    windows = B.expand_windows(cfg)
    parts = []
    for w in windows:
        R(f'  --- {w["name"]} ---')
        d = B.build_static_features(w, raw_df, noac_qa_df, target_event,
                                    cfg['check_alive'])
        d['window_id'] = w['name']
        parts.append(d)
    feats = pd.concat(parts, ignore_index=True)

    feature_cols = sorted(B.STATIC_FEATURE_NAMES)

    # Sections 2-3 run on the RAW feature frame, before the fillna(0), so the
    # NaN-vs-0 distinction in NOAC_Quality_Score is still visible.
    uni = section_univariate(R, feats, feature_cols)
    age = section_age(R, V, feats)
    section_competing_risk(R, V, feats, age, raw_df, windows, cfg)
    section_prevalent_stroke(R, V, feats, age, raw_df, windows, target_event)
    section_comorbidity_flags(R, V, feats, raw_df, windows)
    section_noac(R, V, feats, raw_df, noac_qa_df, windows)

    if args.skip_model:
        R.head('8. SKIPPED (--skip-model)')
        V.add('INFO', 'explainer (perm vs tree)',
              'not tested — rerun without --skip-model')
    else:
        R.head('TRAINING (same split and CV as the real run)')
        train_ids, test_ids = B.make_patient_split(
            raw_df, target_event, test_size=cfg['split']['test_size'], seed=seed)
        train_full = feats[feats['PatientID'].isin(train_ids)].reset_index(drop=True)
        test_full = feats[feats['PatientID'].isin(test_ids)].reset_index(drop=True)
        train_full, test_full = B.prepare_columns(train_full, test_full, feature_cols)
        if train_full['label'].sum() == 0 or test_full['label'].sum() == 0:
            R('  No positives in train or test — skipping section 8.')
            V.add('INFO', 'explainer (perm vs tree)',
                  'not tested — no positives in train or test')
        else:
            results = B.run_patient_split_cv(
                train_full, test_full, feature_cols,
                xgb_params=dict(cfg['xgb_params']),
                n_folds=cfg['prediction']['n_folds'], seed=seed)
            R(f'  Ensemble test AUC: {results["ensemble_auc"]:.4f}')
            R('  (Note: SHAP below explains fold_models[-1], the LAST fold — '
              'the same')
            R('  model the real run explains, not the ensemble that produced '
              'the AUC.)')
            V.add('INFO', 'model AUC',
                  f'ensemble test AUC {results["ensemble_auc"]:.4f} — the model '
                  f'is not label-flipped')
            section_shap_compare(R, V, results['fold_models'][-1],
                                 results['fold_data'][-1]['X_train'],
                                 test_full[feature_cols], feature_cols, uni)

    R.head('HOW TO READ THIS')
    R('')
    R('  Section 1 shows a comorbidity concept with Values other than 1')
    R('      -> the flag means "a row exists", not "the patient has it".')
    R('         Fix run_static_baseline.py:159-167 to read row[\'Value\'].')
    R('')
    R('  Section 6 shows many suppressed Hypertension patients with an')
    R('  above-base stroke rate')
    R('      -> Hypertension=0 is contaminated. Fix the rule at :165.')
    R('')
    R('  Section 3 shows a large Age==0 group')
    R('      -> use np.nan for missing Birth_Year at :147-148 and keep Age out')
    R('         of the fillna(0) at :295-297.')
    R('')
    R('  Section 4 shows stroke falling with age while stroke|alive rises')
    R('      -> competing risk. A label-design finding for the thesis, not a bug.')
    R('')
    R('  Section 8 flags EXPLAINER-DISAGREE')
    R('      -> switch :408 to shap.TreeExplainer(model).')
    R('')
    R(SEP)

    V.render(R)
    R.save(out_path)
    print('')
    print(f'Full report: {out_path}')


if __name__ == '__main__':
    main()
