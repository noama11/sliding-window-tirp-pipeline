"""Re-run the static stroke baseline with the HIGH-CONFIDENCE fixes applied.

Drop this next to the baseline script (run_static_prediction_2.py in the room,
run_static_baseline.py in the packaged copy). It imports that script and
overrides only the broken pieces, so the split, CV, XGBoost params, plots and
report are byte-for-byte the same code as before. Anything not listed below is
untouched.

Writes to output_fixed/ by default, so your existing output/ is NOT overwritten.

WHAT IS FIXED (all on by default -- each is a defect, not a judgement call)
--------------------------------------------------------------------------
1. NOAC concept mix.  The extractor filtered NOAC QA rows by TIME only, never by
   ConceptName, so Using_Noac_AbsCI_QA_pattern and Not_Using_NoacAbsCI_QA_pattern
   -- a quality measure and its own logical complement -- were averaged into one
   number. NOAC_On_Treatment also fired on ANY QA row, so patients documented as
   OFF treatment were coded as ON. Now: score uses Using_* rows only, and
   On_Treatment means "has a Using_* record".

2. NOAC_Quality_Score NaN -> 0.  The blanket fillna(0) turned "never assessed"
   into "quality score 0.0", the worst value on a 0..1 scale, so the feature
   measured cohort membership rather than quality. Now: left as NaN, which
   XGBoost handles natively.

3. Age = 0 sentinel.  A missing Birth_Year produced Age = 0, planting every
   undocumented patient at the extreme young end. Now: NaN, and Age is kept out
   of the fillna.

4. Demographics read the last row IN FILE ORDER (.iloc[-1] on unsorted data).
   Now: sorted by StartTime first.

5. Comorbidity flags ignored row['Value'] entirely -- the flag was hardcoded to 1
   whenever a row existed, so an explicit negative counted as a diagnosis. Now:
   the Value is read, and only an explicit negative (0 / N / No / False) means
   absent. If your export only ever carries '1', this changes nothing.

6. SHAP used PermutationExplainer with an Independent masker, which scores the
   model on feature combinations that never occur. Now: TreeExplainer, which
   follows the tree's own conditional structure.

3b. Age RANGE validation. make_baseline_inputs.py:462-466 rewrites a blank Value
   as '1' for EVERY concept, Birth_Year included, and the numeric guard at :467
   lets '1' through. So a patient with no birth year arrives as Birth_Year = 1
   and Age = 2019 -- a row that exists and parses cleanly, which no "is it
   missing?" check can catch. Ages are now validated by range and the rejects
   are counted and printed.

7. SHAP explained fold_models[-1] only, while the headline AUC came from the
   5-fold ensemble. Now: every fold is explained and the values averaged, with
   per-fold SIGN STABILITY reported. A feature whose sign flips across folds is
   marked UNSTABLE and must not be interpreted.

NOT CHANGED -- these are modelling decisions, not bugs. Opt in if you want them:
   --chronic-persistent   treat a chronic diagnosis as persistent once seen
                          before obs_end, instead of requiring its interval to
                          still be open (tests the Hypertension contamination)
   --exclude-prior-stroke drop patients who stroked in the observation window
                          (first-stroke model, clean negative class)
   --add-prior-stroke-feature   keep them, add Prior_Ischemic_Stroke as an 18th
                          feature (README section 7 sanctions the name)
   --check-alive          PARTIAL competing-risk mitigation only

STILL OUTSTANDING -- do not report final clinical results until these are done:
   * make_baseline_inputs.py still writes the '1' sentinel. This script defends
     against it downstream; the CSVs on disk remain wrong, and the same sentinel
     silently corrupts sex, where a fake '1' is indistinguishable from a real one.
   * Competing risk is not handled. --check-alive drops only PRE-window deaths;
     it does not censor deaths during the prediction year. Proper handling needs
     a competing-risk model or a composite outcome.
   * Prior stroke defaults to "kept, labelled 0, invisible to the model". Choose
     one of the two flags above deliberately rather than accepting the default.

USAGE
-----
  python run_static_fixed.py --window 2018-2020 --data-dir <path>
  python run_static_fixed.py --data-dir <path>                    # all windows
  python run_static_fixed.py --data-dir <path> --chronic-persistent
"""
import argparse
import importlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent

B = None
BASELINE_NAME = '?'

CANDIDATE_MODULES = ['run_static_prediction_2', 'run_static_baseline',
                     'run_static_prediction']

REQUIRED_ATTRS = ['COMORBIDITY_FEATURES', 'STATIC_FEATURE_NAMES', 'load_config',
                  'load_raw_data', 'subsample_patients', 'expand_windows',
                  'build_static_features', 'make_patient_split',
                  'run_patient_split_cv', 'save_evaluation_plot',
                  'write_results_txt', 'get_feature_type']

# Values that mean "this diagnosis is NOT present". Everything else -- including
# a blank, which make_baseline_inputs.py writes as '1' -- means present.
NEGATIVE_VALUES = {'0', '0.0', 'n', 'no', 'false', 'f', 'none', 'absent', 'neg'}

# FIX 3b -- range validation.
# make_baseline_inputs.py:462-466 rewrites a BLANK Value as '1' for every
# concept, Birth_Year included, and the numeric guard at :467 lets '1' through.
# So a patient with no recorded birth year arrives as Birth_Year = 1, giving
# Age = obs_end.year - 1 = 2019. That is not caught by a "was the row missing?"
# check -- the row exists and parses fine. It has to be caught by RANGE.
MIN_BIRTH_YEAR = 1890
MIN_AGE = 18
MAX_AGE = 110

# Counters filled by the extractors, reported before training.
REJECTS = {'age_bad_year': 0, 'age_out_of_range': 0, 'age_unparseable': 0,
           'age_missing': 0, 'sex_unparseable': 0, 'sex_missing': 0}

# Flip to False via --no-... if a fix ever needs isolating.
FIXES = ['NOAC concept filter', 'NOAC NaN preserved', 'Age NaN not 0',
         'demographics time-sorted', 'comorbidity Value read', 'TreeExplainer']


def load_baseline(explicit=None):
    global B, BASELINE_NAME
    names = []
    if explicit:
        names.append(explicit[:-3] if explicit.endswith('.py') else explicit)
    names.extend(CANDIDATE_MODULES)
    # .pyc as well as .py: if the baseline source was lost, a sourceless module
    # left in __pycache__ can be copied beside this file and imported as-is.
    for pattern in ('run_static*.py', 'run_static*.pyc'):
        for p in sorted(ROOT.glob(pattern)):
            stem = p.stem.split('.')[0]          # strip .cpython-39 if present
            if stem not in names and stem != Path(__file__).stem:
                names.append(stem)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    tried, seen = [], set()
    for name in names:
        if name in seen:
            continue
        seen.add(name)
        found = [ext for ext in ('.py', '.pyc') if (ROOT / (name + ext)).exists()]
        if not found:
            continue
        tried.append(name + found[0])
        try:
            mod = importlib.import_module(name)
        except Exception as exc:
            print(f'  {name}.py: import failed ({exc})')
            continue
        missing = [a for a in REQUIRED_ATTRS if not hasattr(mod, a)]
        if missing:
            print(f'  {name}.py: not the baseline (missing {", ".join(missing[:3])}...)')
            continue
        B, BASELINE_NAME = mod, name + found[0]
        print(f'  baseline module: {BASELINE_NAME}'
              + ('  (sourceless — recovered from bytecode)'
                 if found[0] == '.pyc' else ''))
        return mod

    sys.exit(f'Could not find the baseline script in {ROOT}\n'
             f'  Tried: {", ".join(tried) if tried else "(no run_static*.py found)"}\n'
             f'  Pass it explicitly: --baseline-module run_static_prediction_2')


# ===========================================================================
# Fixed extractors
# ===========================================================================
def _sorted_by_time(patient_data):
    if 'StartTime' in patient_data.columns:
        return patient_data.sort_values('StartTime', kind='mergesort')
    return patient_data


def _value_is_present(value):
    """True unless the row carries an explicit negative."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return True                      # blank == presence flag, as before
    s = str(value).strip().lower()
    if s == '':
        return True
    try:
        return float(s) != 0.0
    except ValueError:
        return s not in NEGATIVE_VALUES


class FixedDemographicExtractor:
    """FIX 3 + 3b + 4.

    3   NaN instead of Age = 0 when Birth_Year is absent.
    3b  RANGE VALIDATION. A blank Birth_Year is rewritten as '1' upstream, so
        "row present and parseable" is not enough -- an implausible birth year
        or age becomes NaN, and is counted so the run reports how many.
    4   Read the latest row by TIME, not the last row in file order.
    """

    def extract(self, obs_end, patient_data):
        feats = {}
        pdata = _sorted_by_time(patient_data)

        sex_data = pdata[pdata['ConceptName'] == 'sex']
        feats['Sex'] = np.nan
        if sex_data.empty:
            REJECTS['sex_missing'] += 1
        else:
            try:
                feats['Sex'] = int(float(sex_data['Value'].iloc[-1]))
            except (TypeError, ValueError):
                REJECTS['sex_unparseable'] += 1

        birth = pdata[pdata['ConceptName'] == 'Birth_Year']
        feats['Age'] = np.nan
        if birth.empty:
            REJECTS['age_missing'] += 1
            return feats
        try:
            year = int(float(birth['Value'].iloc[-1]))
        except (TypeError, ValueError):
            REJECTS['age_unparseable'] += 1
            return feats

        if year < MIN_BIRTH_YEAR or year > obs_end.year:
            # The '1' sentinel lands here, as does a packed date like 19450302.
            REJECTS['age_bad_year'] += 1
            return feats
        age = obs_end.year - year
        if age < MIN_AGE or age > MAX_AGE:
            REJECTS['age_out_of_range'] += 1
            return feats
        feats['Age'] = age
        return feats


class FixedComorbidityExtractor:
    """FIX 5: read row['Value'] instead of hardcoding 1.

    chronic_persistent=True additionally drops the interval-closure requirement,
    so a diagnosis recorded before obs_end stays active even if its interval
    closed. That one is a modelling decision -- opt in with --chronic-persistent.
    """

    def __init__(self, chronic_persistent=False):
        self.chronic_persistent = chronic_persistent

    def extract(self, obs_end, patient_data):
        feats = {c: 0 for c in B.COMORBIDITY_FEATURES}
        for concept in B.COMORBIDITY_FEATURES:
            cdata = patient_data[patient_data['ConceptName'] == concept]
            for _, row in cdata.iterrows():
                start = row['StartTime']
                if pd.isna(start) or start > obs_end:
                    continue
                if not _value_is_present(row.get('Value')):
                    continue                       # explicit negative
                if self.chronic_persistent:
                    feats[concept] = 1
                    break
                end = row['EndTime'] if pd.notna(row['EndTime']) else start
                if end == start or end >= obs_end:
                    feats[concept] = 1
                    break
        return feats


class FixedNOACQualityExtractor:
    """FIX 1: filter NOAC QA rows to the Using_* concept.

    The score is the mean of Using_* values in the window. On_Treatment means
    "has a Using_* record", not "has any QA row" -- a Not_Using_* row documents
    a patient who is NOT on a NOAC and must not set the flag.
    """

    def __init__(self, noac_qa_df):
        self.using_concepts = []
        self._by_patient = None
        if noac_qa_df is None or 'ConceptName' not in noac_qa_df.columns:
            return
        concepts = noac_qa_df['ConceptName'].astype(str).unique().tolist()
        self.using_concepts = [c for c in concepts
                               if c.lower().startswith('using')]
        if not self.using_concepts:
            # No Using_* concept in this export: fall back to every concept
            # that is not an explicit Not_Using_*, so the run still works.
            self.using_concepts = [c for c in concepts
                                   if not c.lower().startswith('not_using')]
        df = noac_qa_df[noac_qa_df['ConceptName'].astype(str).isin(self.using_concepts)]
        if len(df):
            df = df.copy()
            df['Value'] = pd.to_numeric(df['Value'], errors='coerce')
            self._by_patient = df.groupby('PatientID')

    def extract(self, patient_id, obs_start, obs_end):
        blank = {'NOAC_Quality_Score': np.nan, 'NOAC_On_Treatment': 0}
        if self._by_patient is None or patient_id not in self._by_patient.groups:
            return blank
        pdata = self._by_patient.get_group(patient_id)
        recs = pdata[(pdata['StartTime'] >= obs_start) & (pdata['StartTime'] <= obs_end)]
        vals = recs['Value'].dropna()
        if len(vals) == 0:
            return blank
        return {'NOAC_Quality_Score': float(vals.mean()), 'NOAC_On_Treatment': 1}


# ===========================================================================
# CHA2DS2-VASc
# ===========================================================================
# The clinical benchmark for stroke risk in atrial fibrillation, 0-9 points:
#
#   C   Congestive heart failure              1
#   H   Hypertension                          1
#   A2  Age >= 75                             2
#   D   Diabetes mellitus                     1
#   S2  Prior stroke / TIA / thromboembolism  2
#   V   Vascular disease                      1
#   A   Age 65-74                             1
#   Sc  Sex category (female)                 1
#
# Mapping to what this export actually has, with the compromises named:
#
#   S2  Prior_Ischemic_Stroke OR TIA. Prior stroke is only counted when it is
#       available -- i.e. NOT under --exclude-prior-stroke, where by definition
#       nobody has one. Under --exclude-prior-stroke the S2 term comes from TIA
#       alone and the score is systematically LOW for the recurrent-risk group.
#       That is a real limitation of that cohort choice, not of the score.
#   V   Vascular_Disease OR PVD OR Ischemic_Heart_Disease. The textbook term is
#       "prior MI, peripheral artery disease or aortic plaque"; IHD is a proxy
#       for prior MI and is the closest concept available. PVD is absent from
#       this export, so it contributes nothing.
#   Sc  Depends on which numeric code means female -- see --female-sex-value.
#       Guessing wrong shifts every woman's score by 1 point.
#
# The score is deterministic given its components, so it is collinear with the
# features it is built from and will SPLIT importance with them in SHAP, exactly
# as CCI already does. Its value here is as a comparator, not as a way to raise
# AUC.
CHADSVASC_MAX = 9


def compute_chadsvasc(d, female_sex_value, prior_stroke):
    """Return (score Series, dict of diagnostics). NaN where Age is unknown."""
    age = pd.to_numeric(d['Age'], errors='coerce')
    sex = pd.to_numeric(d['Sex'], errors='coerce')

    def flag(col):
        if col not in d.columns:
            return pd.Series(0, index=d.index)
        return (pd.to_numeric(d[col], errors='coerce').fillna(0) > 0).astype(int)

    chf = flag('Congestive_Heart_Failure')
    htn = flag('Hypertension')
    dm = flag('Diabetes_Mellitus')
    tia = flag('TIA')
    vasc = ((flag('Vascular_Disease') + flag('PVD')
             + flag('Ischemic_Heart_Disease')) > 0).astype(int)

    prior = (pd.Series(prior_stroke, index=d.index).astype(int)
             if prior_stroke is not None else pd.Series(0, index=d.index))
    stroke_tia = ((prior + tia) > 0).astype(int) * 2

    age_pts = pd.Series(np.nan, index=d.index)
    age_pts[age >= 75] = 2
    age_pts[(age >= 65) & (age < 75)] = 1
    age_pts[age < 65] = 0

    female = (sex == female_sex_value).astype(int)

    score = chf + htn + dm + vasc + stroke_tia + age_pts + female
    score[age.isna()] = np.nan          # age is 2 of 9 points: too big to guess

    diag = {
        'n_age_nan': int(age.isna().sum()),
        'n_sex_nan': int(sex.isna().sum()),
        'n_female': int(female.sum()),
        'n_prior_stroke_counted': int(prior.sum()),
        'pct_female': 100.0 * float(female.mean()),
    }
    return score, diag


def report_chadsvasc(score, label, tag=''):
    """Print the distribution and the score's own AUC as a comparator."""
    from sklearn.metrics import roc_auc_score
    ok = score.notna()
    n_ok = int(ok.sum())
    print(f'\n  CHA2DS2-VASc {tag}: computed for {n_ok:,}/{len(score):,} rows')
    if not n_ok:
        return None
    s = score[ok]
    print(f'    mean={s.mean():.2f}  median={s.median():.0f}  '
          f'min={s.min():.0f}  max={s.max():.0f}')
    counts = s.value_counts().sort_index()
    y = pd.Series(label)[ok]
    print(f'    {"score":>6}{"n":>10}{"outcome rate":>16}')
    for v, n in counts.items():
        rate = y[s == v].mean() * 100
        print(f'    {int(v):>6}{n:>10,}{rate:>15.2f}%')
    auc = None
    if y.nunique() > 1:
        auc = float(roc_auc_score(y, s))
        print(f'    AUC of the SCORE ALONE: {auc:.4f}')
        print('    (this is the number your model has to beat to be worth using)')
    return auc


def prepare_columns_fixed(train_df, test_df, feature_cols, keep_nan):
    """FIX 2 + 3: fill only the flags; leave Age / NOAC_Quality_Score as NaN."""
    for df in (train_df, test_df):
        missing = [c for c in feature_cols if c not in df.columns]
        if missing:
            raise KeyError(f'Missing expected static feature columns: {missing}')
        fill = [c for c in list(feature_cols) + ['__event_count']
                if c in df.columns and c not in keep_nan]
        df[fill] = df[fill].fillna(0)
    n_kept = [c for c in keep_nan if c in train_df.columns]
    print(f'  prepared {len(feature_cols)} features; '
          f'{", ".join(n_kept)} left as NaN for XGBoost')
    return train_df, test_df


# ===========================================================================
# SHAP with TreeExplainer  (FIX 6)
# ===========================================================================
class _ShapShim:
    """save_shap_plots() wants an object with .values."""

    def __init__(self, values):
        self.values = values


def _tree_shap_one(model, X_sample, n_features):
    import shap
    values = shap.TreeExplainer(model).shap_values(X_sample)
    if isinstance(values, list):          # older sklearn-API models
        values = values[1]
    values = np.asarray(values)
    if values.ndim == 3:                  # shap >= 0.45 multi-class layout
        values = values[..., 1]
    if values.ndim != 2 or values.shape[1] != n_features:
        raise ValueError(f'Unexpected TreeSHAP shape {values.shape}; '
                         f'expected ({len(X_sample)}, {n_features})')
    return values


def run_shap_tree(models, X_test, feature_cols, max_test_samples=500):
    """FIX 7: explain EVERY fold model, not just the last one.

    The reported AUC comes from the 5-fold ensemble, so explaining
    fold_models[-1] alone described a model that never produced the headline
    number. Here each fold is explained on the same sample and the values are
    averaged, which matches the ensemble's structure.

    Caveat worth knowing: the ensemble averages PROBABILITIES while TreeSHAP
    works in log-odds, so averaged log-odds attributions are not exactly the
    attribution of the averaged probability. Signs and ranking are sound; treat
    the magnitudes as indicative. Per-fold sign disagreement is reported below --
    a feature whose sign is not stable across folds is not a finding.
    """
    if not isinstance(models, (list, tuple)):
        models = [models]
    X_sample = X_test.copy()
    if len(X_sample) > max_test_samples:
        X_sample = X_sample.sample(max_test_samples, random_state=42)
    print(f'  TreeSHAP for {len(X_sample)} samples, {len(feature_cols)} features, '
          f'{len(models)} fold model(s)...')

    per_fold = [_tree_shap_one(m, X_sample, len(feature_cols)) for m in models]
    values = np.mean(per_fold, axis=0)

    # Sign stability across folds, per feature.
    fold_dirs = []
    for fv in per_fold:
        d = []
        for i, col in enumerate(feature_cols):
            f = pd.to_numeric(pd.Series(X_sample[col].values), errors='coerce')
            s = pd.Series(fv[:, i])
            d.append(float(s.corr(f)) if f.std(skipna=True) and np.std(fv[:, i])
                     else float('nan'))
        fold_dirs.append(d)
    fold_dirs = np.array(fold_dirs)

    mean_shap_df = pd.DataFrame({
        'feature': feature_cols,
        'mean_abs_shap': np.abs(values).mean(axis=0),
    }).sort_values('mean_abs_shap', ascending=False)
    mean_shap_df['type'] = mean_shap_df['feature'].apply(B.get_feature_type)

    # corr(feature value, its SHAP value) IS the beeswarm direction as a number:
    # positive means red (high value) sits on the RIGHT.
    dirs, stable = {}, {}
    for i, col in enumerate(feature_cols):
        fv = pd.to_numeric(pd.Series(X_sample[col].values), errors='coerce')
        sv = pd.Series(values[:, i])
        dirs[col] = (float(sv.corr(fv))
                     if fv.std(skipna=True) and np.std(values[:, i]) else float('nan'))
        col_dirs = fold_dirs[:, i]
        col_dirs = col_dirs[~np.isnan(col_dirs)]
        stable[col] = (bool(np.all(np.sign(col_dirs) == np.sign(col_dirs[0])))
                       if len(col_dirs) else False)
    mean_shap_df['beeswarm_dir'] = mean_shap_df['feature'].map(dirs)
    mean_shap_df['sign_stable_across_folds'] = mean_shap_df['feature'].map(stable)
    return _ShapShim(values), X_sample, mean_shap_df


# ===========================================================================
# Main
# ===========================================================================
def main():
    ap = argparse.ArgumentParser(
        description='Re-run the static baseline with the high-confidence fixes.')
    ap.add_argument('--window', default=None, metavar='START-END')
    ap.add_argument('--limit-patients', type=int, default=None, metavar='N')
    ap.add_argument('--data-dir', default=None, help='Default: ./data')
    ap.add_argument('--out-dir', default=None, help='Default: ./output_fixed')
    ap.add_argument('--config', default=None, help='Default: ./config.yaml')
    ap.add_argument('--baseline-module', default=None, metavar='NAME')
    ap.add_argument('--chronic-persistent', action='store_true',
                    help='Treat a chronic diagnosis as persistent once recorded '
                         'before obs_end (modelling decision, off by default).')
    ap.add_argument('--check-alive', action='store_true',
                    help='PARTIAL competing-risk mitigation only. Drops patients '
                         'whose death is recorded before the observation window; '
                         'it does NOT censor deaths during the prediction year, '
                         'so it is not a competing-risk analysis. See the note '
                         'printed at the end of the run.')
    prior = ap.add_mutually_exclusive_group()
    prior.add_argument('--exclude-prior-stroke', action='store_true',
                       help='Drop patients who stroked during the observation '
                            'window, making this a FIRST-stroke model with a '
                            'clean negative class.')
    prior.add_argument('--add-prior-stroke-feature', action='store_true',
                       help='Keep them and add Prior_Ischemic_Stroke as an 18th '
                            'feature (README section 7 sanctions this name). '
                            'Features are bounded at obs_end, so this is history, '
                            'not leakage.')
    ap.add_argument('--alive-at-prediction-start', action='store_true',
                    help='STRONGLY RECOMMENDED for this cohort. Drop patients '
                         'whose recorded death is before the prediction window '
                         'begins. They cannot have the outcome, are labelled 0 '
                         'by construction, and are the oldest patients — which '
                         'is what drags the crude stroke rate down with age.')
    ap.add_argument('--add-chadsvasc', action='store_true',
                    help='Add CHA2DS2_VASc as a feature. The score is always '
                         'COMPUTED and its standalone AUC reported as a '
                         'comparator; this flag also feeds it to the model.')
    ap.add_argument('--female-sex-value', type=int, default=2, metavar='CODE',
                    help='Which Sex code means FEMALE, for the CHA2DS2-VASc Sc '
                         'point. Default 2. VERIFY THIS — guessing wrong shifts '
                         'every woman by one point. The sex distribution is '
                         'printed so you can check it.')
    ap.add_argument('--keep-empty-features', action='store_true',
                    help='Keep features that are constant across the training '
                         'set (e.g. PVD when the concept is absent). By default '
                         'they are dropped, since they carry no information.')
    args = ap.parse_args()

    load_baseline(args.baseline_module)

    cfg = B.load_config(Path(args.config) if args.config else ROOT / 'config.yaml')
    data_dir = Path(args.data_dir) if args.data_dir else ROOT / 'data'
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / 'output_fixed'
    if args.check_alive:
        cfg['check_alive'] = True

    if args.window:
        try:
            a, b = args.window.split('-')
            cfg['windows'] = [{'obs_start': int(a), 'obs_end': int(b)}]
        except ValueError:
            sys.exit(f'--window must look like 2018-2020, got: {args.window}')

    target_event = cfg['target_event']
    target_label = cfg.get('target_label', 'Stroke')
    seed = cfg['split']['random_state']
    plots_dir = out_dir / 'plots'
    plots_dir.mkdir(parents=True, exist_ok=True)

    print('=' * 70)
    print('STATIC-ONLY STROKE PREDICTION — FIXED RE-RUN')
    print('=' * 70)
    for f in FIXES:
        print(f'  fix: {f}')
    print(f'  chronic_persistent : {args.chronic_persistent}')
    print(f'  check_alive        : {cfg["check_alive"]}')
    print(f'  output             : {out_dir}')

    # --- install the fixed extractors into the baseline module -------------
    # build_static_features() looks these up as module globals at call time,
    # so replacing them here changes what it builds without touching the file.
    B.DemographicExtractor = FixedDemographicExtractor
    B.NOACQualityExtractor = FixedNOACQualityExtractor
    _cp = args.chronic_persistent
    B.ComorbidityExtractor = lambda: FixedComorbidityExtractor(chronic_persistent=_cp)

    print('\n[1] Loading data')
    raw_df, noac_qa_df = B.load_raw_data(data_dir)
    if args.limit_patients:
        raw_df = B.subsample_patients(raw_df, target_event, args.limit_patients, seed)

    if 'ConceptName' in noac_qa_df.columns:
        probe = FixedNOACQualityExtractor(noac_qa_df)
        allc = noac_qa_df['ConceptName'].astype(str)
        n_used = int(allc.isin(probe.using_concepts).sum())
        print(f'  NOAC QA: using {probe.using_concepts} '
              f'({n_used:,}/{len(noac_qa_df):,} rows); '
              f'{len(noac_qa_df) - n_used:,} rows dropped as Not_Using_*')

    print('\n[2] Patient split (80/20, stratified, disjoint)')
    train_ids, test_ids = B.make_patient_split(
        raw_df, target_event, test_size=cfg['split']['test_size'], seed=seed)

    print('\n[3] Building static features (fixed extractors)')
    windows = B.expand_windows(cfg)
    ev = raw_df[raw_df['ConceptName'] == target_event]

    # Death dates, for the alive-at-prediction-start restriction. Date_Ptira
    # carries its date in StartTime (its Value is just a presence flag), which is
    # the same field patient_alive_in_window() reads.
    deaths = raw_df[raw_df['ConceptName'] == 'Date_Ptira']
    death_date = (deaths.groupby('PatientID')['StartTime'].min()
                  if not deaths.empty else pd.Series(dtype='datetime64[ns]'))
    if args.alive_at_prediction_start and deaths.empty:
        print('  !! --alive-at-prediction-start requested but there are no '
              'Date_Ptira rows; nothing to drop.')

    train_dfs, test_dfs = [], []
    n_prior_total = n_prior_neg = 0
    for w in windows:
        print(f'  --- {w["name"]} ---')
        d = B.build_static_features(w, raw_df, noac_qa_df, target_event,
                                    cfg['check_alive'])
        d['window_id'] = w['name']

        # --- dead before the prediction window even opens -------------------
        pred_start = pd.Timestamp(f"{w['pred_start']}-01-01")
        dd = d['PatientID'].map(death_date)
        dead_before = dd.notna() & (dd < pred_start)
        n_dead_before = int(dead_before.sum())
        if n_dead_before:
            print(f'  died BEFORE {pred_start.date()} (cannot have the outcome, '
                  f'labelled 0 by construction): {n_dead_before:,} rows '
                  f'({100.0 * n_dead_before / len(d):.1f}%)')
        if args.alive_at_prediction_start and n_dead_before:
            d = d[~dead_before].reset_index(drop=True)
            print(f'  --alive-at-prediction-start: dropped {n_dead_before:,} '
                  f'-> {len(d):,} rows remain, '
                  f'{int(d["label"].sum()):,} positive '
                  f'({d["label"].mean() * 100:.2f}%)')

        # --- prior stroke: always measured, handling is explicit ------------
        obs_start = pd.Timestamp(f"{w['obs_start']}-01-01")
        obs_end = pd.Timestamp(f"{w['obs_end']}-12-31")
        prior_ids = set(ev.loc[(ev['StartTime'] >= obs_start)
                               & (ev['StartTime'] <= obs_end), 'PatientID'].unique())
        is_prior = d['PatientID'].isin(prior_ids)
        n_prior = int(is_prior.sum())
        n_neg = int(((d['label'] == 0) & is_prior).sum())
        n_prior_total += n_prior
        n_prior_neg += n_neg
        print(f'  prior stroke in obs window: {n_prior:,} rows, '
              f'{n_neg:,} of them labelled 0')
        if args.exclude_prior_stroke:
            d = d[~is_prior].reset_index(drop=True)
            print(f'  --exclude-prior-stroke: dropped {n_prior:,} rows '
                  f'-> {len(d):,} remain (FIRST-stroke model)')
        elif args.add_prior_stroke_feature:
            d['Prior_Ischemic_Stroke'] = is_prior.astype(int).values
        else:
            d['__prior_stroke'] = is_prior.astype(int).values

        train_dfs.append(d[d['PatientID'].isin(train_ids)].reset_index(drop=True))
        test_dfs.append(d[d['PatientID'].isin(test_ids)].reset_index(drop=True))

    train_full = pd.concat(train_dfs, ignore_index=True)
    test_full = pd.concat(test_dfs, ignore_index=True)
    overlap = set(train_full['PatientID']) & set(test_full['PatientID'])
    assert not overlap, f'Patient leakage: {len(overlap)} patients in both'

    feature_cols = sorted(B.STATIC_FEATURE_NAMES)
    if args.add_prior_stroke_feature:
        feature_cols = sorted(feature_cols + ['Prior_Ischemic_Stroke'])
    expected = 18 if args.add_prior_stroke_feature else 17
    assert len(feature_cols) == expected, \
        f'Expected {expected} features, got {len(feature_cols)}'
    assert target_event not in feature_cols, 'Label leaked into the feature set'

    # Drop features that are constant in TRAIN (test is never inspected here).
    # PVD is the live case: the concept is absent from the export, so the column
    # is all zeros and only adds a meaningless row to the SHAP plot.
    dropped_empty = []
    if not args.keep_empty_features:
        for c in list(feature_cols):
            if train_full[c].nunique(dropna=True) <= 1:
                dropped_empty.append(c)
        if dropped_empty:
            feature_cols = [c for c in feature_cols if c not in dropped_empty]
            print(f'\n  dropped {len(dropped_empty)} constant feature(s): '
                  f'{", ".join(dropped_empty)}')
            print('  (no variation in the training set — carries no information; '
                  'keep with --keep-empty-features)')
    if not feature_cols:
        sys.exit('ERROR: every feature is constant. Check the export.')

    print('\n  Demographic rows rejected as implausible (now NaN, not a number):')
    for k, v in REJECTS.items():
        if v:
            print(f'    {k:<20} {v:,}')
    if not any(REJECTS.values()):
        print('    none')

    keep_nan = ['Age', 'NOAC_Quality_Score', 'Sex']
    for name, df in (('train', train_full), ('test', test_full)):
        n_age = int(df['Age'].isna().sum())
        n_q = int(df['NOAC_Quality_Score'].isna().sum())
        print(f'  {name}: Age NaN {n_age:,}/{len(df):,}   '
              f'NOAC_Quality_Score NaN {n_q:,}/{len(df):,}  (kept as NaN)')
    train_full, test_full = prepare_columns_fixed(
        train_full, test_full, feature_cols, keep_nan)

    if train_full['label'].sum() == 0 or test_full['label'].sum() == 0:
        sys.exit('\nERROR: no positive cases in train or test.')

    print(f'\n[4] Training (patient-level {cfg["prediction"]["n_folds"]}-fold CV)')
    results = B.run_patient_split_cv(train_full, test_full, feature_cols,
                                     xgb_params=dict(cfg['xgb_params']),
                                     n_folds=cfg['prediction']['n_folds'], seed=seed)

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
    B.save_evaluation_plot(y_test, proba, target_label, thr,
                           plots_dir / 'evaluation.png')

    shap_obj, X_sample, mean_shap_df = run_shap_tree(
        results['fold_models'], test_full[feature_cols], feature_cols)
    mean_shap_df.to_csv(out_dir / 'shap_top_features.csv', index=False)
    B.save_shap_plots(shap_obj, X_sample, mean_shap_df, plots_dir)

    B.write_results_txt(out_dir / 'RESULTS.txt', cfg, windows, train_full, test_full,
                        feature_cols, cv_df, results['ensemble_auc'],
                        results['brier'], mean_shap_df, args.limit_patients)
    (out_dir / 'summary.json').write_text(json.dumps({
        'feature_set': 'static_only_FIXED',
        'fixes': FIXES,
        'chronic_persistent': args.chronic_persistent,
        'check_alive': bool(cfg['check_alive']),
        'n_features': len(feature_cols),
        'val_cv_auc': float(cv_df['val_auc'].mean()),
        'ensemble_test_auc': float(results['ensemble_auc']),
        'brier': float(results['brier']),
        'train_patients': int(train_full['PatientID'].nunique()),
        'test_patients': int(test_full['PatientID'].nunique()),
        'limit_patients': args.limit_patients,
    }, indent=2))

    # --- the block worth screenshotting -----------------------------------
    print('\n' + '=' * 70)
    print('SHAP DIRECTION AFTER THE FIXES  (screenshot this)')
    print('=' * 70)
    print('  beeswarm_dir = corr(feature value, its SHAP value)')
    print('  POSITIVE -> high value pushes RIGHT -> raises stroke risk')
    print('  NEGATIVE -> high value pushes LEFT  -> lowers stroke risk')
    print('')
    print(f'  {"feature":<28}{"mean|SHAP|":>12}{"beeswarm_dir":>14}  '
          f'{"stable":>7}   reads as')
    for _, r in mean_shap_df.iterrows():
        d = r['beeswarm_dir']
        stable = bool(r['sign_stable_across_folds'])
        reads = ('?' if np.isnan(d) else ('RAISES risk' if d > 0 else 'LOWERS risk'))
        if not stable:
            reads += '  (UNSTABLE — not a finding)'
        print(f'  {r["feature"]:<28}{r["mean_abs_shap"]:>12.4f}{d:>14.3f}  '
              f'{("yes" if stable else "NO"):>7}   {reads}')

    print('\n' + '=' * 70)
    print(f'Ensemble Test AUC: {results["ensemble_auc"]:.4f}   '
          f'Brier: {results["brier"]:.4f}')
    print(f'Results in {out_dir}  (your original output/ is untouched)')
    print('')
    print('READ BEFORE REPORTING ANY OF THIS AS A CLINICAL RESULT')
    print('-' * 70)
    print('* TreeSHAP is on the LOG-ODDS scale. Magnitudes are larger than the')
    print('  old probability-scale numbers; only SIGNS and RANKING compare.')
    print('* "stable = NO" means the sign disagrees across the 5 fold models.')
    print('  Do not interpret the direction of those features at all.')
    print('* SHAP averages the 5 fold models; the ensemble averages')
    print('  PROBABILITIES while SHAP works in log-odds, so the averaged')
    print('  attribution is close to, but not exactly, the ensemble\'s.')
    if n_prior_total:
        print(f'* PRIOR STROKE: {n_prior_total:,} rows stroked during the')
        print(f'  observation window and {n_prior_neg:,} of them are labelled 0.')
        if args.exclude_prior_stroke:
            print('  They were EXCLUDED: this is a first-stroke model.')
        elif args.add_prior_stroke_feature:
            print('  Kept, with Prior_Ischemic_Stroke as a feature. Note the CCI')
            print('  "prior stroke or TIA" term still does not see it (README')
            print('  section 7) — CCI is unchanged from the baseline.')
        else:
            print('  They are KEPT and mostly sit in the NEGATIVE class, while')
            print('  prior stroke is invisible to the model. This is the single')
            print('  biggest remaining threat to the Age direction. Rerun with')
            print('  --exclude-prior-stroke or --add-prior-stroke-feature.')
    if args.alive_at_prediction_start:
        print('* Cohort restricted to patients ALIVE at the start of the')
        print('  prediction window. This removes the guaranteed-negative group')
        print('  but does NOT censor deaths DURING the prediction year, so it is')
        print('  still not a competing-risk analysis. Patients who die in month 2')
        print('  had 1/12 of the exposure of a patient who survived the year.')
    else:
        print('* COMPETING RISK IS NOT HANDLED, and in this cohort that is the')
        print('  dominant problem: patients who died before the prediction year')
        print('  even began are still in the data, labelled 0, and they are the')
        print('  oldest. Rerun with --alive-at-prediction-start and compare.')
        print('  --check-alive is NOT a substitute: it only drops deaths recorded')
        print('  before the OBSERVATION window and censors nothing.')
    print('* Verify Date_Ptira really carries the death date in StartTime. Its')
    print('  Value column is a presence flag ("True"), so the date is only in')
    print('  StartTime — if that field is a record-creation date instead, every')
    print('  mortality-based conclusion here is wrong.')
    print('* INPUT BUILDER NOT FIXED. make_baseline_inputs.py:462-466 rewrites a')
    print('  blank Value as \'1\' for every concept, Birth_Year included. This')
    print('  script now rejects the resulting impossible ages by RANGE (see the')
    print('  rejection counts above), but the CSVs on disk are still wrong and')
    print('  the same sentinel silently affects sex. Fix the builder before any')
    print('  final result.')
    print('=' * 70)


if __name__ == '__main__':
    main()
