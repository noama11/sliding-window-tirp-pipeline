"""SELF-CONTAINED stroke / mortality prediction from static features.

Depends on NOTHING except numpy, pandas, scikit-learn, xgboost, shap and
matplotlib. It does not import run_static_baseline, run_static_prediction_2,
run_static_fixed or anything else from this folder. Drop this one file anywhere
that has a data folder and run it.

  python predict_standalone.py --outcome mortality --check --data-dir <path>

WHAT IT DOES
------------
Predicts, from 17 static features observed up to obs_end, either
  * ischemic stroke, or
  * death
in the following year. Same model as before: patient-level 80/20 split, 5-fold
CV, XGBoost, ensembled over folds.

EVERY FIX FROM THE DIAGNOSIS IS APPLIED
---------------------------------------
1  NOAC QA rows are filtered to the Using_* concept. Previously Using_* and
   Not_Using_* -- a quality measure and its own logical complement -- were
   averaged into one number, and NOAC_On_Treatment fired on ANY QA row, so
   patients documented as OFF treatment were coded as ON.
2  NOAC_Quality_Score keeps NaN instead of being filled with 0.0, which had made
   "never assessed" identical to "worst possible quality" on a 0..1 scale.
3  Missing Birth_Year gives Age = NaN, not 0.
3b Ages are RANGE-VALIDATED. make_baseline_inputs.py rewrites a blank Value as
   '1' for every concept including Birth_Year, so a patient with no birth year
   arrives as Birth_Year = 1 and Age = 2019 -- a row that exists and parses
   cleanly, which no missing-value check can catch. Only range catches it.
4  Demographics are read from the latest row BY TIME, not the last row in file
   order.
5  Comorbidity flags read row['Value']; an explicit 0/N/No/False means absent.
6  SHAP uses TreeExplainer over ALL fold models, with per-fold sign stability
   reported. The old code used PermutationExplainer on the last fold only.
7  Constant features (e.g. PVD, absent from the export) are dropped.

COHORT RULES YOU CHOOSE
-----------------------
--alive-at-prediction-start   Drop patients whose death precedes the prediction
                              window. They cannot have the outcome and are
                              labelled 0 by construction, and they are the
                              oldest patients -- which is what made stroke rate
                              FALL with age. FORCED ON for mortality, where it
                              would otherwise invert the label outright.
--exclude-prior-stroke        First-ever-stroke model, clean negative class.
--add-prior-stroke-feature    Keep them, add Prior_Ischemic_Stroke as a feature.
                              Features are bounded at obs_end, so this is
                              history, not leakage.
--add-chadsvasc               Add CHA2DS2_VASc. The score is always computed and
                              its standalone AUC printed as a comparator.

STILL NOT HANDLED -- do not report final clinical numbers until these are settled
--------------------------------------------------------------------------------
* Competing risk. --alive-at-prediction-start removes guaranteed negatives but
  does not censor deaths DURING the prediction year; a patient who dies in month
  two had a twelfth of the exposure of one who survived. Proper handling needs a
  competing-risk model or a composite outcome.
* The input builder still writes the '1' sentinel for blank values, which
  corrupts `sex` irrecoverably (a manufactured '1' is indistinguishable from a
  real male code). This script defends against it for Age, but not for sex.
* Date_Ptira carries its date in StartTime; its Value is only a presence flag.
  If StartTime is a record-creation timestamp, every mortality result is wrong.

USAGE
-----
  # free preflight: label counts, death-year coverage, no training
  python predict_standalone.py --outcome mortality --check --data-dir <path>

  # mortality positive control on half the cohort
  python predict_standalone.py --outcome mortality --limit-patients 44000 \
      --window 2018-2020 --data-dir <path>

  # stroke, mortality bias removed, prior stroke visible, with CHA2DS2-VASc
  python predict_standalone.py --outcome stroke --window 2018-2020 \
      --alive-at-prediction-start --add-prior-stroke-feature --add-chadsvasc \
      --data-dir <path>
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent

# ===========================================================================
# Feature definitions
# ===========================================================================
COMORBIDITY_FEATURES = [
    'Diabetes_Mellitus', 'Ischemic_Heart_Disease', 'Congestive_Heart_Failure',
    'Cancer_diagnosis_not_close', 'Hypertension', 'Cirrhosis', 'Demented_Patient',
    'Hemodyalisis', 'Peptic_Ulcer', 'PVD', 'TIA', 'Vascular_Disease',
]

STATIC_FEATURE_NAMES = (
    ['Age', 'Sex'] + COMORBIDITY_FEATURES + ['CCI']
    + ['NOAC_Quality_Score', 'NOAC_On_Treatment']
)

STROKE_CONCEPT = 'Ischemic_Stroke'
DEATH_CONCEPT = 'Date_Ptira'

DEFAULT_CFG = {
    'Y': 1,
    'windows': [{'obs_start': 2018, 'obs_end': 2020},
                {'obs_start': 2019, 'obs_end': 2021}],
    'split': {'test_size': 0.20, 'random_state': 42},
    'prediction': {'n_folds': 5},
    'xgb_params': {'n_estimators': 100, 'max_depth': 4, 'learning_rate': 0.05,
                   'min_child_weight': 20, 'gamma': 0.5, 'subsample': 0.8,
                   'colsample_bytree': 0.5, 'reg_alpha': 1.0, 'reg_lambda': 5.0,
                   'early_stopping_rounds': 20},
}

# Age sanity bounds. See fix 3b in the docstring.
MIN_BIRTH_YEAR, MIN_AGE, MAX_AGE = 1890, 18, 110
NEGATIVE_VALUES = {'0', '0.0', 'n', 'no', 'false', 'f', 'none', 'absent', 'neg'}

REJECTS = {'age_bad_year': 0, 'age_out_of_range': 0, 'age_unparseable': 0,
           'age_missing': 0, 'sex_unparseable': 0, 'sex_missing': 0}


def load_config(path):
    cfg = dict(DEFAULT_CFG)
    if path and Path(path).exists():
        try:
            import yaml
            with open(path) as f:
                user = yaml.safe_load(f) or {}
            for k, v in user.items():
                cfg[k] = v
            print(f'  config: {path}')
        except Exception as exc:
            print(f'  could not read {path} ({exc}); using built-in defaults')
    else:
        print('  config: built-in defaults')
    for k, v in DEFAULT_CFG.items():
        cfg.setdefault(k, v)
    return cfg


# ===========================================================================
# Data loading
# ===========================================================================
REQUIRED_COLUMNS = ['PatientID', 'ConceptName', 'StartTime', 'EndTime', 'Value']


def load_raw_data(data_dir):
    data_dir = Path(data_dir)
    raw_path = data_dir / 'raw_patient_data.csv'
    noac_path = data_dir / 'df_Noac_QA.csv'
    missing = [p.name for p in (raw_path, noac_path) if not p.exists()]
    if missing:
        sys.exit(f'Missing {", ".join(missing)} in {data_dir}')

    raw_df = pd.read_csv(raw_path)
    raw_df['StartTime'] = pd.to_datetime(raw_df['StartTime'], errors='coerce')
    raw_df['EndTime'] = pd.to_datetime(raw_df['EndTime'], errors='coerce')
    noac_df = pd.read_csv(noac_path)
    noac_df['StartTime'] = pd.to_datetime(noac_df['StartTime'], errors='coerce')
    noac_df['EndTime'] = pd.to_datetime(noac_df['EndTime'], errors='coerce')

    for name, df in (('raw_patient_data.csv', raw_df), ('df_Noac_QA.csv', noac_df)):
        miss = [c for c in REQUIRED_COLUMNS if c not in df.columns]
        if miss:
            sys.exit(f'{name} is missing column(s): {miss}')

    print(f'  raw_patient_data.csv : {len(raw_df):>10,} rows  '
          f'{raw_df["PatientID"].nunique():>8,} patients')
    print(f'  df_Noac_QA.csv       : {len(noac_df):>10,} rows  '
          f'{noac_df["PatientID"].nunique():>8,} patients')
    return raw_df, noac_df


def subsample_patients(raw_df, target_event, n, seed=42):
    all_ids = pd.Index(raw_df['PatientID'].unique())
    if n >= len(all_ids):
        print(f'  --limit-patients {n} >= {len(all_ids):,}; using all.')
        return raw_df
    pos = set(raw_df.loc[raw_df['ConceptName'] == target_event, 'PatientID'].unique())
    pos_ids = [p for p in all_ids if p in pos]
    neg_ids = [p for p in all_ids if p not in pos]
    rng = np.random.RandomState(seed)
    frac = n / len(all_ids)
    n_pos = min(len(pos_ids), max(1, int(round(len(pos_ids) * frac)))) if pos_ids else 0
    n_neg = min(len(neg_ids), n - n_pos)
    keep = set(rng.choice(pos_ids, n_pos, replace=False).tolist() if n_pos else [])
    keep |= set(rng.choice(neg_ids, n_neg, replace=False).tolist() if n_neg else [])
    print(f'  --limit-patients: kept {len(keep):,} patients '
          f'({n_pos:,} ever-{target_event}, {n_neg:,} without)')
    return raw_df[raw_df['PatientID'].isin(keep)].copy()


# ===========================================================================
# Feature extraction  (all fixes live here)
# ===========================================================================
def _value_is_present(value):
    """True unless the row carries an explicit negative. Blank means present."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return True
    s = str(value).strip().lower()
    if s == '':
        return True
    try:
        return float(s) != 0.0
    except ValueError:
        return s not in NEGATIVE_VALUES


def extract_demographics(obs_end, pdata):
    """FIX 3 + 3b + 4."""
    feats = {'Age': np.nan, 'Sex': np.nan}
    p = pdata.sort_values('StartTime', kind='mergesort')

    sx = p[p['ConceptName'] == 'sex']
    if sx.empty:
        REJECTS['sex_missing'] += 1
    else:
        try:
            feats['Sex'] = int(float(sx['Value'].iloc[-1]))
        except (TypeError, ValueError):
            REJECTS['sex_unparseable'] += 1

    birth = p[p['ConceptName'] == 'Birth_Year']
    if birth.empty:
        REJECTS['age_missing'] += 1
        return feats
    try:
        year = int(float(birth['Value'].iloc[-1]))
    except (TypeError, ValueError):
        REJECTS['age_unparseable'] += 1
        return feats
    if year < MIN_BIRTH_YEAR or year > obs_end.year:
        REJECTS['age_bad_year'] += 1          # the Birth_Year=1 sentinel lands here
        return feats
    age = obs_end.year - year
    if age < MIN_AGE or age > MAX_AGE:
        REJECTS['age_out_of_range'] += 1
        return feats
    feats['Age'] = age
    return feats


def extract_comorbidities(obs_end, pdata, chronic_persistent=False):
    """FIX 5. chronic_persistent drops the interval-closure requirement."""
    feats = {c: 0 for c in COMORBIDITY_FEATURES}
    for concept in COMORBIDITY_FEATURES:
        cdata = pdata[pdata['ConceptName'] == concept]
        for _, row in cdata.iterrows():
            start = row['StartTime']
            if pd.isna(start) or start > obs_end:
                continue
            if not _value_is_present(row.get('Value')):
                continue
            if chronic_persistent:
                feats[concept] = 1
                break
            end = row['EndTime'] if pd.notna(row['EndTime']) else start
            if end == start or end >= obs_end:
                feats[concept] = 1
                break
    return feats


def calculate_cci(feats):
    """Charlson index, unchanged from the original pipeline.

    The 'prior stroke or TIA' term reads Ischemic_Stroke, which is never set
    because it is the label and not a comorbidity feature. Kept as-is so CCI
    stays comparable with earlier runs; see README 'Known quirk'.
    """
    cci = 0
    if feats.get('Ischemic_Heart_Disease'): cci += 1
    if feats.get('Congestive_Heart_Failure'): cci += 1
    if feats.get('Vascular_Disease') or feats.get('PVD'): cci += 1
    if feats.get('Ischemic_Stroke') or feats.get('TIA'): cci += 1
    if feats.get('Demented_Patient'): cci += 1
    if feats.get('Peptic_Ulcer'): cci += 1
    if feats.get('Cirrhosis'): cci += 3
    if feats.get('Diabetes_Mellitus'): cci += 1
    if feats.get('Hemodyalisis'): cci += 2
    if feats.get('Cancer_diagnosis_not_close'): cci += 2
    return {'CCI': cci}


class NOACExtractor:
    """FIX 1: filter to the Using_* concept before averaging."""

    def __init__(self, noac_df):
        self.using = []
        self._by_patient = None
        if noac_df is None or 'ConceptName' not in noac_df.columns:
            return
        concepts = noac_df['ConceptName'].astype(str).unique().tolist()
        self.using = [c for c in concepts if c.lower().startswith('using')]
        if not self.using:
            self.using = [c for c in concepts
                          if not c.lower().startswith('not_using')]
        df = noac_df[noac_df['ConceptName'].astype(str).isin(self.using)]
        if len(df):
            df = df.copy()
            df['Value'] = pd.to_numeric(df['Value'], errors='coerce')
            self._by_patient = df.groupby('PatientID')

    def extract(self, pid, obs_start, obs_end):
        blank = {'NOAC_Quality_Score': np.nan, 'NOAC_On_Treatment': 0}
        if self._by_patient is None or pid not in self._by_patient.groups:
            return blank
        p = self._by_patient.get_group(pid)
        recs = p[(p['StartTime'] >= obs_start) & (p['StartTime'] <= obs_end)]
        vals = recs['Value'].dropna()
        if len(vals) == 0:
            return blank
        return {'NOAC_Quality_Score': float(vals.mean()), 'NOAC_On_Treatment': 1}


def has_event_in_window(pdata, start, end, event_name):
    ev = pdata[pdata['ConceptName'] == event_name]
    hits = ev['StartTime']
    return int(((hits >= start) & (hits <= end)).any())


def expand_windows(cfg):
    Y = cfg['Y']
    return [{'name': f"W{w['obs_start']}_{w['obs_end']}",
             'obs_start': w['obs_start'], 'obs_end': w['obs_end'],
             'pred_start': w['obs_end'] + 1,
             'pred_end': w['obs_end'] + 1 + (Y - 1)} for w in cfg['windows']]


def build_features(window, raw_df, noac_df, target_event, chronic_persistent):
    obs_start = pd.Timestamp(f"{window['obs_start']}-01-01")
    obs_end = pd.Timestamp(f"{window['obs_end']}-12-31")
    pred_start = pd.Timestamp(f"{window['pred_start']}-01-01")
    pred_end = pd.Timestamp(f"{window['pred_end']}-12-31")
    print(f'  obs {obs_start.date()}..{obs_end.date()}   '
          f'pred {pred_start.date()}..{pred_end.date()}')

    noac = NOACExtractor(noac_df)
    in_obs = raw_df[(raw_df['StartTime'] >= obs_start)
                    & (raw_df['StartTime'] <= obs_end)]
    event_counts = in_obs.groupby('PatientID').size()
    grouped = raw_df.groupby('PatientID')

    rows = []
    for pid in event_counts.index:
        pdata = grouped.get_group(pid)
        feats = {'PatientID': pid}
        feats.update(extract_demographics(obs_end, pdata))
        feats.update(extract_comorbidities(obs_end, pdata, chronic_persistent))
        feats.update(noac.extract(pid, obs_start, obs_end))
        feats.update(calculate_cci(feats))
        feats['__event_count'] = int(event_counts.get(pid, 0))
        feats['label'] = has_event_in_window(pdata, pred_start, pred_end,
                                             target_event)
        rows.append(feats)

    df = pd.DataFrame(rows)
    if df.empty:
        sys.exit(f'No patients had events in {obs_start.date()}..{obs_end.date()}')
    print(f'  -> {len(df):,} patients, {int(df["label"].sum()):,} positive '
          f'({df["label"].mean() * 100:.2f}%)')
    return df


# ===========================================================================
# CHA2DS2-VASc
# ===========================================================================
# C  CHF 1 | H  hypertension 1 | A2 age>=75 2 | D  diabetes 1
# S2 prior stroke/TIA 2 | V  vascular disease 1 | A age 65-74 1 | Sc female 1
#
# Compromises, named: S2 uses Prior_Ischemic_Stroke (only when available -- under
# --exclude-prior-stroke nobody has one, so S2 comes from TIA alone and the score
# runs LOW for exactly the recurrent-risk group). V uses Vascular_Disease OR PVD
# OR Ischemic_Heart_Disease, with IHD as a proxy for prior MI. Sc depends on
# --female-sex-value being right.
#
# The score is a deterministic function of features already in the model, so it
# is collinear with them and SPLITS SHAP importance, exactly as CCI does. Its
# value is as a comparator, not as a way to raise AUC.
def compute_chadsvasc(d, female_value, prior_stroke=None):
    age = pd.to_numeric(d['Age'], errors='coerce')
    sex = pd.to_numeric(d['Sex'], errors='coerce')

    def flag(col):
        if col not in d.columns:
            return pd.Series(0, index=d.index)
        return (pd.to_numeric(d[col], errors='coerce').fillna(0) > 0).astype(int)

    vasc = ((flag('Vascular_Disease') + flag('PVD')
             + flag('Ischemic_Heart_Disease')) > 0).astype(int)
    prior = (pd.Series(list(prior_stroke), index=d.index).astype(int)
             if prior_stroke is not None else pd.Series(0, index=d.index))
    stroke_tia = ((prior + flag('TIA')) > 0).astype(int) * 2

    age_pts = pd.Series(np.nan, index=d.index)
    age_pts[age < 65] = 0
    age_pts[(age >= 65) & (age < 75)] = 1
    age_pts[age >= 75] = 2

    female = (sex == female_value).astype(int)
    score = (flag('Congestive_Heart_Failure') + flag('Hypertension')
             + flag('Diabetes_Mellitus') + vasc + stroke_tia + age_pts + female)
    score[age.isna()] = np.nan      # age is 2 of 9 points: too much to guess
    return score, {'n_female': int(female.sum()),
                   'pct_female': 100.0 * float(female.mean()),
                   'n_nan': int(score.isna().sum())}


def report_chadsvasc(score, labels, tag=''):
    from sklearn.metrics import roc_auc_score
    ok = score.notna()
    n_ok = int(ok.sum())
    print(f'\n  CHA2DS2-VASc {tag}: computed for {n_ok:,}/{len(score):,} rows')
    if not n_ok:
        return None
    s, y = score[ok], pd.Series(list(labels), index=score.index)[ok]
    print(f'    mean={s.mean():.2f}  median={s.median():.0f}  '
          f'range {s.min():.0f}..{s.max():.0f}')
    print(f'    {"score":>6}{"n":>10}{"outcome":>14}')
    for v, n in s.value_counts().sort_index().items():
        print(f'    {int(v):>6}{n:>10,}{y[s == v].mean() * 100:>13.2f}%')
    if y.nunique() > 1:
        auc = float(roc_auc_score(y, s))
        print(f'    AUC OF THE SCORE ALONE: {auc:.4f}   '
              f'<- the number the model must beat')
        return auc
    return None


# ===========================================================================
# Split, model, SHAP
# ===========================================================================
def make_patient_split(raw_df, target_event, test_size, seed):
    from sklearn.model_selection import train_test_split
    ids = pd.Index(raw_df['PatientID'].unique(), name='PatientID')
    pos = set(raw_df.loc[raw_df['ConceptName'] == target_event, 'PatientID'].unique())
    labels = pd.Series([1 if p in pos else 0 for p in ids], index=ids)
    if labels.sum() < 2:
        sys.exit(f'Only {int(labels.sum())} patient(s) ever had {target_event}.')
    tr, te = train_test_split(labels.index.values, test_size=test_size,
                              stratify=labels.values, random_state=seed)
    print(f'  {len(ids):,} patients, {labels.mean():.2%} ever-positive')
    print(f'  train={len(tr):,}   test={len(te):,}')
    return set(tr.tolist()), set(te.tolist())


def make_xgb(y, params, seed):
    import xgboost as xgb
    spw = (len(y) - y.sum()) / y.sum() if y.sum() > 0 else 1
    p = dict(params)
    early = p.pop('early_stopping_rounds', 20)
    return xgb.XGBClassifier(scale_pos_weight=spw, random_state=seed,
                             eval_metric='auc', early_stopping_rounds=early,
                             base_score=0.5, **p)


def run_cv(train_full, test_full, feature_cols, params, n_folds, seed):
    from sklearn.model_selection import KFold
    from sklearn.metrics import (roc_auc_score, brier_score_loss,
                                 precision_recall_curve)
    patients = np.array(sorted(train_full['PatientID'].unique()))
    n_folds = max(2, min(n_folds, len(patients)))
    kf = KFold(n_splits=n_folds, shuffle=True, random_state=seed)
    y_test = test_full['label'].values
    rows, models, folds, preds = [], [], [], []

    for i, (tr_i, vl_i) in enumerate(kf.split(patients), 1):
        tr = train_full[train_full['PatientID'].isin(patients[tr_i])]
        vl = train_full[train_full['PatientID'].isin(patients[vl_i])]
        X_tr, y_tr = tr[feature_cols], tr['label']
        X_vl, y_vl = vl[feature_cols], vl['label']
        if y_tr.sum() == 0 or y_vl.sum() == 0:
            print(f'  Fold {i}: SKIPPED (no positives)')
            continue
        m = make_xgb(y_tr, params, seed)
        m.fit(X_tr, y_tr, eval_set=[(X_vl, y_vl)], verbose=False)
        tr_auc = roc_auc_score(y_tr, m.predict_proba(X_tr)[:, 1])
        vl_auc = roc_auc_score(y_vl, m.predict_proba(X_vl)[:, 1])
        preds.append(m.predict_proba(test_full[feature_cols])[:, 1])
        print(f'  Fold {i}: train AUC={tr_auc:.4f}  val AUC={vl_auc:.4f}  '
              f'gap={tr_auc - vl_auc:.4f}')
        rows.append({'fold': i, 'train_auc': tr_auc, 'val_auc': vl_auc,
                     'train_val_gap': tr_auc - vl_auc})
        models.append(m)
        folds.append({'X_train': X_tr})

    if not preds:
        sys.exit('Every fold was skipped for lack of positives.')
    cv_df = pd.DataFrame(rows)
    ens = np.mean(preds, axis=0)
    auc = roc_auc_score(y_test, ens)
    brier = brier_score_loss(y_test, ens)
    prec, rec, thr = precision_recall_curve(y_test, ens)
    f1 = 2 * (prec * rec) / (prec + rec + 1e-10)
    best = int(np.argmax(f1))
    print(f'\n  CV val AUC       : {cv_df["val_auc"].mean():.4f} '
          f'+/- {cv_df["val_auc"].std():.4f}')
    print(f'  Ensemble TEST AUC: {auc:.4f}   Brier: {brier:.4f}')
    return {'cv_df': cv_df, 'auc': auc, 'brier': brier, 'proba': ens,
            'threshold': float(thr[best]) if best < len(thr) else 0.5,
            'models': models, 'folds': folds}


def tree_shap(models, X_test, feature_cols, max_samples=500):
    """FIX 6: TreeExplainer over every fold, with sign stability.

    The ensemble averages PROBABILITIES while TreeSHAP works in log-odds, so
    averaged attributions are close to but not exactly the ensemble's. Signs and
    ranking are sound; treat magnitudes as indicative.
    """
    import shap
    X = X_test.copy()
    if len(X) > max_samples:
        X = X.sample(max_samples, random_state=42)
    print(f'  TreeSHAP: {len(X):,} samples, {len(feature_cols)} features, '
          f'{len(models)} fold model(s)')

    per_fold = []
    for m in models:
        v = shap.TreeExplainer(m).shap_values(X)
        if isinstance(v, list):
            v = v[1]
        v = np.asarray(v)
        if v.ndim == 3:
            v = v[..., 1]
        if v.ndim != 2 or v.shape[1] != len(feature_cols):
            sys.exit(f'Unexpected TreeSHAP shape {v.shape}')
        per_fold.append(v)
    values = np.mean(per_fold, axis=0)

    def direction(vals, i, col):
        f = pd.to_numeric(pd.Series(X[col].values), errors='coerce')
        if f.std(skipna=True) in (0, np.nan) or np.std(vals[:, i]) == 0:
            return np.nan
        return float(pd.Series(vals[:, i]).corr(f))

    dirs = [direction(values, i, c) for i, c in enumerate(feature_cols)]
    stable = []
    for i, c in enumerate(feature_cols):
        signs = [np.sign(direction(fv, i, c)) for fv in per_fold]
        signs = [s for s in signs if not np.isnan(s)]
        stable.append(bool(signs) and all(s == signs[0] for s in signs))

    df = pd.DataFrame({'feature': feature_cols,
                       'mean_abs_shap': np.abs(values).mean(axis=0),
                       'beeswarm_dir': dirs,
                       'sign_stable': stable}).sort_values(
        'mean_abs_shap', ascending=False)
    return values, X, df


# ===========================================================================
# Plots
# ===========================================================================
def save_plots(y, proba, thr, label, values, X_sample, shap_df, plots_dir):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from sklearn.calibration import calibration_curve
    from sklearn.metrics import (auc as _auc, confusion_matrix,
                                 precision_recall_curve, roc_curve)
    import shap

    pred = (proba >= thr).astype(int)
    fig, ax = plt.subplots(1, 4, figsize=(20, 4))
    fpr, tpr, _ = roc_curve(y, proba)
    ax[0].plot(fpr, tpr, lw=2, label=f'AUC = {_auc(fpr, tpr):.4f}')
    ax[0].plot([0, 1], [0, 1], 'k--')
    ax[0].set(xlabel='FPR', ylabel='TPR', title=f'ROC ({label}, static only)')
    ax[0].legend(); ax[0].grid(alpha=0.3)

    cm = confusion_matrix(y, pred)
    im = ax[1].imshow(cm, cmap='Blues')
    for (r, c), v in np.ndenumerate(cm):
        ax[1].text(c, r, f'{v:,}', ha='center', va='center',
                   color='white' if v > cm.max() / 2 else 'black')
    ax[1].set(xticks=[0, 1], yticks=[0, 1],
              xticklabels=[f'No {label}', label],
              yticklabels=[f'No {label}', label],
              xlabel='Predicted', ylabel='Actual',
              title=f'Confusion (thr={thr:.2f})')
    fig.colorbar(im, ax=ax[1])

    pt, pp = calibration_curve(y, proba, n_bins=10)
    ax[2].plot([0, 1], [0, 1], 'k--', label='Perfect')
    ax[2].plot(pp, pt, 'o-', label='Model')
    ax[2].set(xlabel='Mean predicted prob', ylabel='Fraction positive',
              title='Calibration')
    ax[2].legend(); ax[2].grid(alpha=0.3)

    prec, rec, thrs = precision_recall_curve(y, proba)
    f1 = 2 * (prec[:-1] * rec[:-1]) / (prec[:-1] + rec[:-1] + 1e-10)
    ax[3].plot(thrs, prec[:-1], label='Precision')
    ax[3].plot(thrs, rec[:-1], label='Recall')
    ax[3].plot(thrs, f1, label='F1', lw=2)
    ax[3].axvline(thr, color='r', ls='--', label=f'thr={thr:.2f}')
    ax[3].set(xlabel='Threshold', ylabel='Score', title='Precision / Recall / F1')
    ax[3].legend(); ax[3].grid(alpha=0.3)
    plt.tight_layout()
    plt.savefig(plots_dir / 'evaluation.png', dpi=150, bbox_inches='tight')
    plt.close(fig)

    n = len(shap_df)
    fig = plt.figure(figsize=(10, 8))
    shap.summary_plot(values, X_sample, plot_type='bar', max_display=n, show=False)
    plt.title(f'{label}: features by mean |SHAP| (log-odds)', fontweight='bold')
    plt.tight_layout()
    plt.savefig(plots_dir / 'shap_bar.png', dpi=200, bbox_inches='tight')
    plt.close(fig)

    fig = plt.figure(figsize=(11, 9))
    shap.summary_plot(values, X_sample, max_display=n, show=False)
    plt.title(f'{label}: SHAP distribution — right = raises risk',
              fontweight='bold')
    plt.tight_layout()
    plt.savefig(plots_dir / 'shap_beeswarm.png', dpi=200, bbox_inches='tight')
    plt.close(fig)


# ===========================================================================
# Main
# ===========================================================================
def main():
    ap = argparse.ArgumentParser(
        description='Self-contained stroke / mortality prediction.')
    ap.add_argument('--outcome', choices=['stroke', 'mortality'], default='stroke')
    ap.add_argument('--window', default=None, metavar='START-END')
    ap.add_argument('--limit-patients', type=int, default=None, metavar='N')
    ap.add_argument('--data-dir', default=None, help='Default: ./data')
    ap.add_argument('--out-dir', default=None,
                    help='Default: ./output_<outcome>')
    ap.add_argument('--config', default=None, help='Default: ./config.yaml')
    ap.add_argument('--check', action='store_true',
                    help='Cohort and label counts only. No training.')
    ap.add_argument('--alive-at-prediction-start', action='store_true',
                    help='Drop patients who died before the prediction window. '
                         'Forced on for mortality.')
    ap.add_argument('--chronic-persistent', action='store_true')
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--exclude-prior-stroke', action='store_true')
    g.add_argument('--add-prior-stroke-feature', action='store_true')
    ap.add_argument('--add-chadsvasc', action='store_true')
    ap.add_argument('--female-sex-value', type=int, default=2, metavar='CODE',
                    help='Sex code meaning FEMALE (default 2). VERIFY THIS.')
    ap.add_argument('--keep-empty-features', action='store_true')
    ap.add_argument('--stroke-concept', default=STROKE_CONCEPT)
    ap.add_argument('--death-concept', default=DEATH_CONCEPT)
    args = ap.parse_args()

    is_mortality = args.outcome == 'mortality'
    target_event = args.death_concept if is_mortality else args.stroke_concept
    label_name = 'Death' if is_mortality else 'Stroke'
    alive_filter = args.alive_at_prediction_start or is_mortality

    print('=' * 72)
    print(f'{"1-YEAR MORTALITY" if is_mortality else "STROKE"} PREDICTION — '
          f'static features, all fixes applied')
    print('=' * 72)

    cfg = load_config(Path(args.config) if args.config else ROOT / 'config.yaml')
    data_dir = Path(args.data_dir) if args.data_dir else ROOT / 'data'
    out_dir = (Path(args.out_dir) if args.out_dir
               else ROOT / f'output_{args.outcome}')
    if args.window:
        try:
            a, b = args.window.split('-')
            cfg['windows'] = [{'obs_start': int(a), 'obs_end': int(b)}]
        except ValueError:
            sys.exit(f'--window must look like 2018-2020, got: {args.window}')

    seed = cfg['split']['random_state']
    plots_dir = out_dir / 'plots'
    plots_dir.mkdir(parents=True, exist_ok=True)

    print(f'  label            : {target_event} in the prediction year')
    print(f'  alive at pred start: {alive_filter}'
          + ('  (FORCED for mortality)' if is_mortality else ''))
    print(f'  output           : {out_dir}')

    print('\n[1] Loading data')
    raw_df, noac_df = load_raw_data(data_dir)

    ev_target = raw_df[raw_df['ConceptName'] == target_event]
    if ev_target.empty:
        sys.exit(f'ERROR: no {target_event} rows in the export.')
    yrs = ev_target['StartTime'].dt.year.value_counts().sort_index()
    print(f'\n  {target_event} per year '
          f'(a sharp drop in the final year = incomplete outcomes):')
    for yr, n in yrs.items():
        if not pd.isna(yr):
            print(f'    {int(yr)}  {n:>10,}')
    if is_mortality:
        print('  NOTE: Date_Ptira carries its date in StartTime; its Value is only')
        print('  a presence flag. If StartTime is a record-creation timestamp,')
        print('  every mortality number below is wrong.')

    if args.limit_patients:
        raw_df = subsample_patients(raw_df, target_event, args.limit_patients, seed)

    deaths = raw_df[raw_df['ConceptName'] == args.death_concept]
    death_date = (deaths.groupby('PatientID')['StartTime'].min()
                  if not deaths.empty else pd.Series(dtype='datetime64[ns]'))
    ev_stroke = raw_df[raw_df['ConceptName'] == args.stroke_concept]

    sx = raw_df[raw_df['ConceptName'] == 'sex']['Value'].value_counts()
    print(f'\n  sex codes present: {dict(sx)}')
    print(f'  --female-sex-value = {args.female_sex_value} '
          f'(affects CHA2DS2-VASc only; verify it)')

    print('\n[2] Patient split (80/20, stratified, disjoint)')
    train_ids, test_ids = make_patient_split(
        raw_df, target_event, cfg['split']['test_size'], seed)

    print('\n[3] Building features')
    windows = expand_windows(cfg)
    train_parts, test_parts = [], []
    for w in windows:
        print(f'  --- {w["name"]} ---')
        d = build_features(w, raw_df, noac_df, target_event,
                           args.chronic_persistent)
        d['window_id'] = w['name']
        pred_start = pd.Timestamp(f"{w['pred_start']}-01-01")
        obs_start = pd.Timestamp(f"{w['obs_start']}-01-01")
        obs_end = pd.Timestamp(f"{w['obs_end']}-12-31")

        dd = d['PatientID'].map(death_date)
        dead_before = dd.notna() & (dd < pred_start)
        n_db = int(dead_before.sum())
        if n_db:
            print(f'  died before {pred_start.date()}: {n_db:,} rows '
                  f'({100.0 * n_db / len(d):.1f}%)'
                  + ('  — REMOVED (they would count as "survived")'
                     if is_mortality else
                     '  — labelled 0 by construction; cannot have the outcome'))
        if alive_filter and n_db:
            d = d[~dead_before].reset_index(drop=True)
            print(f'  -> {len(d):,} at risk, {int(d["label"].sum()):,} positive '
                  f'({d["label"].mean() * 100:.2f}%)')

        prior_ids = set(ev_stroke.loc[(ev_stroke['StartTime'] >= obs_start)
                                      & (ev_stroke['StartTime'] <= obs_end),
                                      'PatientID'].unique())
        is_prior = d['PatientID'].isin(prior_ids)
        if not is_mortality:
            print(f'  prior stroke in obs window: {int(is_prior.sum()):,} rows, '
                  f'{int(((d["label"] == 0) & is_prior).sum()):,} labelled 0')
        if args.exclude_prior_stroke:
            d = d[~is_prior].reset_index(drop=True)
            is_prior = d['PatientID'].isin(prior_ids)
            print(f'  --exclude-prior-stroke -> {len(d):,} rows '
                  f'(first-ever-{label_name.lower()} model)')
        if args.add_prior_stroke_feature or is_mortality:
            d['Prior_Ischemic_Stroke'] = is_prior.astype(int).values

        score, sdiag = compute_chadsvasc(d, args.female_sex_value, is_prior)
        d['CHA2DS2_VASc'] = score.values
        print(f'  CHA2DS2-VASc: mean={score.mean():.2f}, '
              f'{sdiag["pct_female"]:.1f}% coded female, '
              f'{sdiag["n_nan"]:,} NaN (unknown age)')

        train_parts.append(d[d['PatientID'].isin(train_ids)].reset_index(drop=True))
        test_parts.append(d[d['PatientID'].isin(test_ids)].reset_index(drop=True))

    train_full = pd.concat(train_parts, ignore_index=True)
    test_full = pd.concat(test_parts, ignore_index=True)
    assert not (set(train_full['PatientID']) & set(test_full['PatientID'])), \
        'Patient leakage between train and test'

    feature_cols = list(STATIC_FEATURE_NAMES)
    if args.add_prior_stroke_feature or is_mortality:
        feature_cols.append('Prior_Ischemic_Stroke')
    if args.add_chadsvasc:
        feature_cols.append('CHA2DS2_VASc')
    feature_cols = sorted(feature_cols)
    assert target_event not in feature_cols, 'Label leaked into the feature set'

    print('\n  Demographic rows rejected as implausible (now NaN):')
    if any(REJECTS.values()):
        for k, v in REJECTS.items():
            if v:
                print(f'    {k:<20} {v:,}')
    else:
        print('    none')

    dropped = []
    if not args.keep_empty_features:
        dropped = [c for c in feature_cols
                   if train_full[c].nunique(dropna=True) <= 1]
        if dropped:
            feature_cols = [c for c in feature_cols if c not in dropped]
            print(f'\n  dropped {len(dropped)} constant feature(s): '
                  f'{", ".join(dropped)}')

    keep_nan = {'Age', 'Sex', 'NOAC_Quality_Score', 'CHA2DS2_VASc'}
    for df in (train_full, test_full):
        fill = [c for c in list(feature_cols) + ['__event_count']
                if c in df.columns and c not in keep_nan]
        df[fill] = df[fill].fillna(0)
    print(f'  {len(feature_cols)} features; '
          f'{", ".join(sorted(keep_nan & set(feature_cols)))} kept as NaN')

    print(f'\n  train {len(train_full):,} rows, '
          f'{int(train_full["label"].sum()):,} positive '
          f'({train_full["label"].mean() * 100:.2f}%)')
    print(f'  test  {len(test_full):,} rows, '
          f'{int(test_full["label"].sum()):,} positive '
          f'({test_full["label"].mean() * 100:.2f}%)')

    score_auc = report_chadsvasc(test_full['CHA2DS2_VASc'],
                                 test_full['label'], '(test set)')

    if args.check:
        print('\n--check requested: stopping before training.')
        return
    if train_full['label'].sum() == 0 or test_full['label'].sum() == 0:
        sys.exit('\nERROR: no positives in train or test for this window.')

    print(f'\n[4] Training ({cfg["prediction"]["n_folds"]}-fold patient CV)')
    res = run_cv(train_full, test_full, feature_cols, dict(cfg['xgb_params']),
                 cfg['prediction']['n_folds'], seed)

    print('\n[5] Writing outputs')
    res['cv_df'].to_csv(out_dir / 'cv_metrics.csv', index=False)
    y_test = test_full['label'].values
    pred_df = test_full[['PatientID', 'window_id', 'label', 'CHA2DS2_VASc']].copy()
    pred_df['pred_proba'] = res['proba']
    pred_df['pred_label'] = (res['proba'] >= res['threshold']).astype(int)
    pred_df.to_csv(out_dir / 'test_predictions.csv', index=False)

    values, X_sample, shap_df = tree_shap(res['models'],
                                          test_full[feature_cols], feature_cols)
    shap_df.to_csv(out_dir / 'shap_features.csv', index=False)
    save_plots(y_test, res['proba'], res['threshold'], label_name,
               values, X_sample, shap_df, plots_dir)

    (out_dir / 'summary.json').write_text(json.dumps({
        'outcome': args.outcome, 'label_concept': target_event,
        'alive_at_prediction_start': bool(alive_filter),
        'exclude_prior_stroke': bool(args.exclude_prior_stroke),
        'prior_stroke_feature': bool(args.add_prior_stroke_feature or is_mortality),
        'chadsvasc_feature': bool(args.add_chadsvasc),
        'chadsvasc_alone_auc': score_auc,
        'dropped_constant_features': dropped,
        'n_features': len(feature_cols),
        'val_cv_auc': float(res['cv_df']['val_auc'].mean()),
        'ensemble_test_auc': float(res['auc']), 'brier': float(res['brier']),
        'rejected_demographics': {k: v for k, v in REJECTS.items() if v},
        'limit_patients': args.limit_patients,
    }, indent=2))

    lines = [f'{label_name.upper()} PREDICTION — static features, fixed pipeline',
             '=' * 60, '',
             f'Test AUC : {res["auc"]:.4f}',
             f'Brier    : {res["brier"]:.4f}',
             f'CV val   : {res["cv_df"]["val_auc"].mean():.4f}', '']
    if score_auc:
        lines.append(f'CHA2DS2-VASc alone: {score_auc:.4f}')
    lines += ['', 'SHAP (TreeExplainer, log-odds, averaged over folds)', '']
    for _, r in shap_df.iterrows():
        d = r['beeswarm_dir']
        lines.append(f'  {r["feature"]:<28}{r["mean_abs_shap"]:>10.4f}  '
                     f'dir={d:+.3f}  '
                     f'{"stable" if r["sign_stable"] else "UNSTABLE"}')
    (out_dir / 'RESULTS.txt').write_text('\n'.join(lines))

    # --- screenshot block -------------------------------------------------
    print('\n' + '=' * 72)
    print(f'{label_name.upper()} — SHAP DIRECTIONS  (screenshot this)')
    print('=' * 72)
    print('  dir > 0 : high value RAISES risk      dir < 0 : LOWERS risk')
    print('')
    print(f'  {"feature":<28}{"mean|SHAP|":>11}{"dir":>9}{"stable":>9}   reads as')
    for _, r in shap_df.iterrows():
        d = r['beeswarm_dir']
        st = bool(r['sign_stable'])
        reads = ('?' if np.isnan(d)
                 else (f'RAISES {label_name.lower()}' if d > 0
                       else f'LOWERS {label_name.lower()}'))
        if not st:
            reads += '  (UNSTABLE — do not interpret)'
        print(f'  {r["feature"]:<28}{r["mean_abs_shap"]:>11.4f}{d:>9.3f}'
              f'{("yes" if st else "NO"):>9}   {reads}')

    print('\n' + '=' * 72)
    print(f'Test AUC {res["auc"]:.4f}   Brier {res["brier"]:.4f}'
          + (f'   |   CHA2DS2-VASc alone {score_auc:.4f}' if score_auc else ''))
    row = shap_df[shap_df['feature'] == 'Age']
    if not row.empty:
        adir = float(row['beeswarm_dir'].iloc[0])
        if is_mortality:
            print('')
            print('SANITY CHECK — age must raise 1-year mortality:')
            if adir > 0.2:
                print(f'  PASS (dir={adir:+.3f}). The feature pipeline, label and')
                print('  explainer all behave. This supports reading the stroke')
                print('  model\'s directions as real epidemiology.')
            elif adir > 0:
                print(f'  WEAK (dir={adir:+.3f}). Expected a large positive value.')
                print('  Check the per-year counts above for right-censoring.')
            else:
                print(f'  *** FAIL (dir={adir:+.3f}). Biologically impossible.')
                print('  *** Something upstream is broken — most likely the label')
                print('  *** (is Date_Ptira StartTime really the date of death?).')
                print('  *** Do not interpret the stroke model until this passes.')
    print('')
    print('Caveats: TreeSHAP is LOG-ODDS, so magnitudes differ from the old')
    print('probability-scale run; only signs and ranking compare. Competing risk')
    print('is still unhandled (deaths DURING the prediction year are not')
    print('censored). The input builder still writes the \'1\' sentinel, which')
    print('corrupts sex irrecoverably.')
    print(f'Results in {out_dir}')
    print('=' * 72)


if __name__ == '__main__':
    main()
