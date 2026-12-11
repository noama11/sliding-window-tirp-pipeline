"""STAGE 3 - stroke prediction from static features + frozen TIRP patterns.

Built on stroke_static_baseline/predict_standalone.py, which ALREADY CONTAINS
every fix from the static-model diagnosis. vdi_stroke_v2/pipeline.py does not:
it still has Age=0 and Sex=0 sentinels, reads demographics in file order, ignores
row['Value'] on comorbidities, mixes the NOAC Using_*/Not_Using_* concepts,
fillna(0)s NOAC quality, and runs PermutationExplainer on one fold. Those bugs
were paid for once; this file does not reintroduce them.

WHAT IS ADDED ON TOP OF predict_standalone.py
---------------------------------------------
* Windows come from the CUTOFF PLAN (common.py), not a hand-written list, so the
  prediction side can only ever see windows whose observation period starts at
  or after the cutoff. The frozen pattern set came from windows that ended
  strictly before it.
* Pattern features are joined per window from
  input/3_windowed_patterns/all_results_window_<KS>_<KE-1>.csv  (note the -1).
* P3 rate normalisation: count / (events in window + K_smooth), with K_smooth
  the TRAIN median event count. Ported from vdi_stroke_v2/pipeline.py:287-299.
* Patient grouping is enforced and made visible: one patient appears in several
  windows, so every one of their rows must stay on the same side of the split
  AND of every CV fold. Asserted globally and per fold, with a rows-per-patient
  summary printed.
* SHAP is typed (Demographic / Comorbidity / Score / NOAC / Pattern) and
  aggregated to medical components, ported from vdi_stroke_v2/pipeline.py:388-448.

INHERITED FIXES (from predict_standalone.py - do not undo these)
---------------------------------------------------------------
1  NOAC QA filtered to the Using_* concept before averaging.
2  NOAC_Quality_Score keeps NaN rather than being filled with 0.0.
3  Missing Birth_Year gives Age = NaN, not 0.
3b Ages are RANGE-VALIDATED: the input builder rewrites a blank Value as '1',
   so a patient with no birth year arrives as Birth_Year=1 and Age=2019 - a row
   that parses cleanly and that no missing-value check can catch.
4  Demographics read from the latest row BY TIME, not by file order.
5  Comorbidity flags honour row['Value']; an explicit 0/N/No/False means absent.
6  SHAP is TreeExplainer over ALL fold models with per-fold sign stability.
7  Constant features are dropped.

STILL NOT HANDLED - do not report final clinical numbers until settled
----------------------------------------------------------------------
* Competing risk: --alive-at-prediction-start removes guaranteed negatives but
  does not censor deaths DURING the prediction year.
* The input builder still writes the '1' sentinel, which corrupts `sex`
  irrecoverably (a manufactured '1' is indistinguishable from a real male code).
* The F1 threshold is chosen on the TEST set. AUC and Brier are unaffected;
  precision/recall/F1 at that threshold are optimistic.
* calculate_cci reads Ischemic_Stroke, which is never a comorbidity feature, so
  the prior-stroke CCI point only ever fires via TIA. Kept for comparability.

USAGE
-----
  python predict_with_patterns.py --check --data-dir <path>
  python predict_with_patterns.py --window 2018-2020 --limit-patients 300 \
      --data-dir <path>
  python predict_with_patterns.py --data-dir <path> --alive-at-prediction-start
  python predict_with_patterns.py --data-dir <path> --no-patterns   # control
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import common as C

ROOT = C.script_dir(__file__)

COMORBIDITY_FEATURES = C.COMORBIDITY_FEATURES

STATIC_FEATURE_NAMES = (
    ['Age', 'Sex'] + COMORBIDITY_FEATURES + ['CCI']
    + ['NOAC_Quality_Score', 'NOAC_On_Treatment']
)

DEATH_CONCEPT = 'Date_Ptira'

# Age sanity bounds. See fix 3b in the docstring.
MIN_BIRTH_YEAR, MIN_AGE, MAX_AGE = 1890, 18, 110
NEGATIVE_VALUES = {'0', '0.0', 'n', 'no', 'false', 'f', 'none', 'absent', 'neg'}

REJECTS = {'age_bad_year': 0, 'age_out_of_range': 0, 'age_unparseable': 0,
           'age_missing': 0, 'sex_unparseable': 0, 'sex_missing': 0}

REQUIRED_COLUMNS = ['PatientID', 'ConceptName', 'StartTime', 'EndTime', 'Value']


# ===========================================================================
# Data loading
# ===========================================================================
def load_raw_data(data_dir):
    data_dir = Path(data_dir)
    raw_path = data_dir / 'raw_patient_data.csv'
    noac_path = data_dir / 'df_Noac_QA.csv'
    missing = [p.name for p in (raw_path, noac_path) if not p.exists()]
    if missing:
        sys.exit('Missing %s in %s' % (', '.join(missing), data_dir))

    raw_df = pd.read_csv(raw_path)
    raw_df['StartTime'] = pd.to_datetime(raw_df['StartTime'], errors='coerce')
    raw_df['EndTime'] = pd.to_datetime(raw_df['EndTime'], errors='coerce')
    noac_df = pd.read_csv(noac_path)
    noac_df['StartTime'] = pd.to_datetime(noac_df['StartTime'], errors='coerce')
    noac_df['EndTime'] = pd.to_datetime(noac_df['EndTime'], errors='coerce')

    for name, df in (('raw_patient_data.csv', raw_df), ('df_Noac_QA.csv', noac_df)):
        miss = [c for c in REQUIRED_COLUMNS if c not in df.columns]
        if miss:
            sys.exit('%s is missing column(s): %s' % (name, miss))

    raw_df['PatientID'] = raw_df['PatientID'].astype(str)
    noac_df['PatientID'] = noac_df['PatientID'].astype(str)
    print('  raw_patient_data.csv : %10s rows  %8s patients'
          % ('{:,}'.format(len(raw_df)),
             '{:,}'.format(raw_df['PatientID'].nunique())))
    print('  df_Noac_QA.csv       : %10s rows  %8s patients'
          % ('{:,}'.format(len(noac_df)),
             '{:,}'.format(noac_df['PatientID'].nunique())))
    return raw_df, noac_df


def load_matched_patterns(path, top_n, rank_column='abs_diff'):
    """Pattern names from matched_patterns.csv, ranked, capped at top_n."""
    df = pd.read_csv(path)
    if 'pattern' not in df.columns:
        sys.exit('%s has no `pattern` column.' % path)
    if rank_column in df.columns:
        df = df.sort_values(rank_column, ascending=False)
    names = df['pattern'].astype(str).head(top_n).tolist()
    print('  matched patterns: %d available, using top %d by %s'
          % (len(df), len(names), rank_column))
    return names


def load_window_patterns(windowed_dir, window, pattern_names):
    """Load one window's ALL matrix, keeping PatientID + the requested columns.

    Returns (DataFrame, n_missing_columns). A requested pattern that is not a
    column in this window's matrix is added as 0 -- vdi_stroke_v2 does this
    SILENTLY (pipeline.py:225); here the count is returned and printed.
    """
    path = Path(windowed_dir) / window.all_results_filename
    if not path.exists():
        sys.exit('Missing %s\nRun: python convert_and_match.py --results-dir <...>'
                 % path)
    df = pd.read_csv(path)
    id_col = 'id' if 'id' in df.columns else 'PatientID'
    present = [p for p in pattern_names if p in df.columns]
    missing = [p for p in pattern_names if p not in df.columns]
    out = df[[id_col] + present].copy()
    out.rename(columns={id_col: 'PatientID'}, inplace=True)
    out['PatientID'] = out['PatientID'].astype(str)
    for p in missing:
        out[p] = 0
    return out, len(missing)


# ===========================================================================
# Feature extraction  (all inherited fixes live here)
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
    feats = dict((c, 0) for c in COMORBIDITY_FEATURES)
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
            # A missing EndTime is treated as a point event (end == start),
            # matching make_baseline_inputs.py:460 and run_static_baseline.py:164.
            end = row['EndTime'] if pd.notna(row['EndTime']) else start
            if end == start or end >= obs_end:
                feats[concept] = 1
                break
    return feats


def calculate_cci(feats):
    """Charlson index, unchanged from the original pipeline.

    The 'prior stroke or TIA' term reads Ischemic_Stroke, which is never set
    because it is the label and not a comorbidity feature. Kept as-is so CCI
    stays comparable with earlier runs.
    """
    cci = 0
    if feats.get('Ischemic_Heart_Disease'):
        cci += 1
    if feats.get('Congestive_Heart_Failure'):
        cci += 1
    if feats.get('Vascular_Disease') or feats.get('PVD'):
        cci += 1
    if feats.get('Ischemic_Stroke') or feats.get('TIA'):
        cci += 1
    if feats.get('Demented_Patient'):
        cci += 1
    if feats.get('Peptic_Ulcer'):
        cci += 1
    if feats.get('Cirrhosis'):
        cci += 3
    if feats.get('Diabetes_Mellitus'):
        cci += 1
    if feats.get('Hemodyalisis'):
        cci += 2
    if feats.get('Cancer_diagnosis_not_close'):
        cci += 2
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


def build_features(window, raw_df, noac_df, target_event, chronic_persistent,
                   pattern_df=None, pattern_names=None, restrict_to_matrix=True,
                   cohort_from_matrix=False):
    """Feature matrix for one window: statics + label + __event_count + patterns.

    `restrict_to_matrix` keeps only patients that have a row in the window's ALL
    matrix. run_karmalego writes rows only for patients kept by the size-1 MVS
    filter (pyengine/karmalego.py:531-537), so some cohort patients have no row
    at all. Restricting keeps the static-only control on the SAME cohort, which
    is what makes the two runs comparable.
    """
    obs_start = pd.Timestamp('%d-01-01' % window.obs_start)
    obs_end = pd.Timestamp('%d-12-31' % window.obs_end)
    pred_start = pd.Timestamp('%d-01-01' % window.outcome_year)
    pred_end = pd.Timestamp('%d-12-31' % window.outcome_year)
    print('  obs %s..%s   pred %s..%s'
          % (obs_start.date(), obs_end.date(), pred_start.date(), pred_end.date()))

    noac = NOACExtractor(noac_df)
    in_obs = raw_df[(raw_df['StartTime'] >= obs_start)
                    & (raw_df['StartTime'] <= obs_end)]
    event_counts = in_obs.groupby('PatientID').size()
    grouped = raw_df.groupby('PatientID')

    pids = list(event_counts.index)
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
        pids = kept

    rows = []
    for pid in pids:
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
        sys.exit('No patients left for %s (obs %s..%s)'
                 % (window.name, obs_start.date(), obs_end.date()))

    if pattern_df is not None and pattern_names:
        cols = ['PatientID'] + [p for p in pattern_names if p in pattern_df.columns]
        df = df.merge(pattern_df[cols], on='PatientID', how='left')
        df[pattern_names] = df[pattern_names].fillna(0)

    print('  -> %s patients, %s positive (%.2f%%)'
          % ('{:,}'.format(len(df)), '{:,}'.format(int(df['label'].sum())),
             df['label'].mean() * 100))
    return df


# ===========================================================================
# P3 - rate normalisation (ported verbatim from vdi_stroke_v2/pipeline.py)
# ===========================================================================
_P3_CACHE = {}


def _p3_remap(path, window_name, d):
    """Swap __event_count for the real per-window event count. STATUS.md 5g.

    The default __event_count counts rows in the SLIM STATIC export, which holds
    ~5.5 rows per patient in total, so it is 0 for 70-76% of a matrix-derived
    cohort. p3_denominator.py rebuilds the count from the mining data - symbolic
    intervals, the units KarmaLego actually mines over - and this maps it in.

    Prints the median and the zero share per window, because a denominator that
    is still mostly zero must not be used silently.
    """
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


# ===========================================================================
def rate_normalize_patterns(df, pattern_cols, k_smooth):
    """Divide each pattern column by (total events in obs window + k_smooth).

    Turns raw occurrence COUNTS (a healthcare-utilisation proxy) into RATES
    -- "what fraction of this patient's activity matches this pattern" -- which
    reflects clinical state and is comparable across patients.
    """
    df = df.copy()
    denom = df['__event_count'].values + k_smooth
    for c in pattern_cols:
        df[c] = df[c].values / denom
    return df


# ===========================================================================
# CHA2DS2-VASc
# ===========================================================================
# C CHF 1 | H hypertension 1 | A2 age>=75 2 | D diabetes 1 | S2 prior stroke/TIA 2
# V vascular disease 1 | A age 65-74 1 | Sc female 1
#
# Compromises, named: S2 uses Prior_Ischemic_Stroke when available. V uses
# Vascular_Disease OR PVD OR Ischemic_Heart_Disease (IHD as a proxy for prior
# MI). Sc depends on --female-sex-value being right. The score is a
# deterministic function of features already in the model, so it is collinear
# with them and SPLITS SHAP importance. Its value is as a comparator.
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
    print('\n  CHA2DS2-VASc %s: computed for %s/%s rows'
          % (tag, '{:,}'.format(n_ok), '{:,}'.format(len(score))))
    if not n_ok:
        return None
    s, y = score[ok], pd.Series(list(labels), index=score.index)[ok]
    print('    mean=%.2f  median=%.0f  range %.0f..%.0f'
          % (s.mean(), s.median(), s.min(), s.max()))
    if y.nunique() > 1:
        auc = float(roc_auc_score(y, s))
        print('    AUC OF THE SCORE ALONE: %.4f   <- the number to beat' % auc)
        return auc
    return None


# ===========================================================================
# Split, model, SHAP
# ===========================================================================
def make_patient_split(raw_df, target_event, test_size, seed):
    """Stratified 80/20 split of PATIENTS, never rows."""
    from sklearn.model_selection import train_test_split
    ids = pd.Index(raw_df['PatientID'].unique(), name='PatientID')
    pos = set(raw_df.loc[raw_df['ConceptName'] == target_event,
                         'PatientID'].unique())
    labels = pd.Series([1 if p in pos else 0 for p in ids], index=ids)
    if labels.sum() < 2:
        sys.exit('Only %d patient(s) ever had %s.'
                 % (int(labels.sum()), target_event))
    tr, te = train_test_split(labels.index.values, test_size=test_size,
                              stratify=labels.values, random_state=seed)
    print('  %s patients, %.2f%% ever-positive'
          % ('{:,}'.format(len(ids)), labels.mean() * 100))
    print('  train=%s   test=%s'
          % ('{:,}'.format(len(tr)), '{:,}'.format(len(te))))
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
    """Patient-level K-fold CV; ensemble-evaluate on the held-out patients.

    Folds split PATIENTS and select rows with isin(), so all of a patient's
    window rows land in the same fold. Asserted below rather than assumed.
    """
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
        assert not (set(tr['PatientID']) & set(vl['PatientID'])), \
            'Fold %d: a patient appears in both the fold train and val sets' % i
        X_tr, y_tr = tr[feature_cols], tr['label']
        X_vl, y_vl = vl[feature_cols], vl['label']
        if y_tr.sum() == 0 or y_vl.sum() == 0:
            print('  Fold %d: SKIPPED (no positives)' % i)
            continue
        m = make_xgb(y_tr, params, seed)
        m.fit(X_tr, y_tr, eval_set=[(X_vl, y_vl)], verbose=False)
        tr_auc = roc_auc_score(y_tr, m.predict_proba(X_tr)[:, 1])
        vl_auc = roc_auc_score(y_vl, m.predict_proba(X_vl)[:, 1])
        preds.append(m.predict_proba(test_full[feature_cols])[:, 1])
        print('  Fold %d: train AUC=%.4f  val AUC=%.4f  gap=%.4f'
              % (i, tr_auc, vl_auc, tr_auc - vl_auc))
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
    print('\n  CV val AUC       : %.4f +/- %.4f'
          % (cv_df['val_auc'].mean(), cv_df['val_auc'].std()))
    print('  Ensemble TEST AUC: %.4f   Brier: %.4f' % (auc, brier))
    return {'cv_df': cv_df, 'auc': auc, 'brier': brier, 'proba': ens,
            'threshold': float(thr[best]) if best < len(thr) else 0.5,
            'models': models, 'folds': folds}


def get_feature_type(feat):
    """Ported from vdi_stroke_v2/pipeline.py:388-397."""
    if feat in ('Age', 'Sex'):
        return 'Demographic'
    if feat in ('NOAC_Quality_Score', 'NOAC_On_Treatment'):
        return 'NOAC'
    if feat in ('CCI', 'CHA2DS2_VASc'):
        return 'Score'
    if feat in COMORBIDITY_FEATURES or feat == 'Prior_Ischemic_Stroke':
        return 'Comorbidity'
    return 'Pattern'


def component_level_shap(shap_df):
    """Aggregate pattern SHAP by medical component (parses @@Pair:A@rel@B names).

    Ported from vdi_stroke_v2/pipeline.py:421-448.
    """
    pat = shap_df[shap_df['type'] == 'Pattern']
    comp = {}
    for _, row in pat.iterrows():
        components = []
        for pair in [p for p in str(row['feature']).split('@@Pair:') if p.strip()]:
            parts = pair.split('@')
            if len(parts) >= 3:
                if parts[0].strip():
                    components.append(parts[0].strip())
                if parts[2].strip():
                    components.append(parts[2].strip())
            elif parts and parts[0].strip():
                components.append(parts[0].strip())
        components = list(set(components))
        weight = 1.0 / (len(components) if components else 1)
        for c in components:
            d = comp.setdefault(c, {'weighted_shap': 0.0, 'pattern_count': 0})
            d['weighted_shap'] += row['mean_abs_shap'] * weight
            d['pattern_count'] += 1
    out = pd.DataFrame([
        {'component': c, 'weighted_shap': d['weighted_shap'],
         'pattern_count': d['pattern_count'],
         'avg_shap_per_pattern': d['weighted_shap'] / d['pattern_count']}
        for c, d in comp.items()])
    if len(out):
        out = out.sort_values('weighted_shap', ascending=False)
    return out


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
    print('  TreeSHAP: %s samples, %d features, %d fold model(s)'
          % ('{:,}'.format(len(X)), len(feature_cols), len(models)))

    per_fold = []
    for m in models:
        v = shap.TreeExplainer(m).shap_values(X)
        if isinstance(v, list):
            v = v[1]
        v = np.asarray(v)
        if v.ndim == 3:
            v = v[..., 1]
        if v.ndim != 2 or v.shape[1] != len(feature_cols):
            sys.exit('Unexpected TreeSHAP shape %s' % (v.shape,))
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
                       'sign_stable': stable})
    df['type'] = df['feature'].apply(get_feature_type)
    df = df.sort_values('mean_abs_shap', ascending=False).reset_index(drop=True)
    return values, X, df


# ===========================================================================
# Plots
# ===========================================================================
def save_plots(y, proba, thr, label, values, X_sample, shap_df, plots_dir,
               max_display=25):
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
    ax[0].plot(fpr, tpr, lw=2, label='AUC = %.4f' % _auc(fpr, tpr))
    ax[0].plot([0, 1], [0, 1], 'k--')
    ax[0].set(xlabel='FPR', ylabel='TPR', title='ROC (%s)' % label)
    ax[0].legend()
    ax[0].grid(alpha=0.3)

    cm = confusion_matrix(y, pred)
    im = ax[1].imshow(cm, cmap='Blues')
    for (r, c), v in np.ndenumerate(cm):
        ax[1].text(c, r, '{:,}'.format(v), ha='center', va='center',
                   color='white' if v > cm.max() / 2 else 'black')
    ax[1].set(xticks=[0, 1], yticks=[0, 1],
              xticklabels=['No %s' % label, label],
              yticklabels=['No %s' % label, label],
              xlabel='Predicted', ylabel='Actual',
              title='Confusion (thr=%.2f)' % thr)
    fig.colorbar(im, ax=ax[1])

    pt, pp = calibration_curve(y, proba, n_bins=10)
    ax[2].plot([0, 1], [0, 1], 'k--', label='Perfect')
    ax[2].plot(pp, pt, 'o-', label='Model')
    ax[2].set(xlabel='Mean predicted prob', ylabel='Fraction positive',
              title='Calibration')
    ax[2].legend()
    ax[2].grid(alpha=0.3)

    prec, rec, thrs = precision_recall_curve(y, proba)
    f1 = 2 * (prec[:-1] * rec[:-1]) / (prec[:-1] + rec[:-1] + 1e-10)
    ax[3].plot(thrs, prec[:-1], label='Precision')
    ax[3].plot(thrs, rec[:-1], label='Recall')
    ax[3].plot(thrs, f1, label='F1', lw=2)
    ax[3].axvline(thr, color='r', ls='--', label='thr=%.2f' % thr)
    ax[3].set(xlabel='Threshold', ylabel='Score', title='Precision / Recall / F1')
    ax[3].legend()
    ax[3].grid(alpha=0.3)
    plt.tight_layout()
    plt.savefig(str(plots_dir / 'evaluation.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)

    n = min(max_display, len(shap_df))
    fig = plt.figure(figsize=(11, 9))
    shap.summary_plot(values, X_sample, plot_type='bar', max_display=n, show=False)
    plt.title('%s: top %d features by mean |SHAP| (log-odds)' % (label, n),
              fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(plots_dir / 'shap_bar.png'), dpi=200, bbox_inches='tight')
    plt.close(fig)

    fig = plt.figure(figsize=(12, 10))
    shap.summary_plot(values, X_sample, max_display=n, show=False)
    plt.title('%s: SHAP distribution - right = raises risk' % label,
              fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(plots_dir / 'shap_beeswarm.png'), dpi=200, bbox_inches='tight')
    plt.close(fig)

    # Feature type breakdown -- the answer to "did the patterns actually matter?"
    by_type = shap_df.groupby('type')['mean_abs_shap'].sum().sort_values()
    fig, axx = plt.subplots(figsize=(7, 4))
    axx.barh(range(len(by_type)), by_type.values)
    axx.set_yticks(range(len(by_type)))
    axx.set_yticklabels(by_type.index)
    axx.set(xlabel='Total mean |SHAP|', title='Importance by feature type')
    axx.grid(alpha=0.3, axis='x')
    plt.tight_layout()
    plt.savefig(str(plots_dir / 'shap_by_type.png'), dpi=150, bbox_inches='tight')
    plt.close(fig)


# ===========================================================================
# Main
# ===========================================================================
def resolve_window_arg(arg, windows):
    """Accept either the pipeline2 folder name (2018-2020, canonical) or the
    downstream obs_start-obs_end form (2018-2019). Both name one window."""
    try:
        a, b = [int(x) for x in arg.split('-')]
    except ValueError:
        sys.exit('--window must look like 2018-2020, got: %r' % arg)
    for w in windows:
        if (w.ks, w.ke) == (a, b):
            return w
    for w in windows:
        if (w.obs_start, w.obs_end) == (a, b):
            return w
    sys.exit('--window %s is not a PREDICTION window. Available: %s'
             % (arg, ', '.join(w.name for w in windows)))


def main():
    ap = argparse.ArgumentParser(
        description='Stroke prediction from static features + frozen TIRP patterns.')
    ap.add_argument('--data-dir', default=None, help='Default: ./data')
    ap.add_argument('--input-dir', default=None, help='Default: ./input')
    ap.add_argument('--out-dir', default=None, help='Default: ./output/prediction')
    ap.add_argument('--discovery-dir', default=None,
                    help='Where run_discovery.py wrote its output. '
                         'Default: ./output/discovery')
    ap.add_argument('--config', default=None, help='Default: ./config.yaml')
    ap.add_argument('--window', default=None, metavar='KS-KE',
                    help='One prediction window, e.g. 2018-2020.')
    ap.add_argument('--limit-patients', type=int, default=None, metavar='N')
    ap.add_argument('--check', action='store_true',
                    help='Cohort and label counts only. No training.')
    ap.add_argument('--no-patterns', action='store_true',
                    help='Static-features-only control on the SAME cohort.')
    ap.add_argument('--no-cohort-restrict', action='store_true',
                    help='Keep patients absent from the ALL matrix (patterns=0).')
    ap.add_argument('--p3-event-counts', default=None, metavar='CSV',
                    help='Real per-window event counts for the P3 denominator, '
                         'from p3_denominator.py. Without this, P3 uses static '
                         'row counts, which are 0 for most of the cohort.')
    ap.add_argument('--cohort-from-matrix', action='store_true',
                    help='STATUS.md 3a FIX: take the cohort from the ALL matrix '
                         'instead of "had a static row in the obs window", which '
                         'recruits patients by dying. Much larger cohort.')
    ap.add_argument('--one-row-per-patient', action='store_true',
                    help='Sensitivity: keep only each patient earliest window.')
    ap.add_argument('--alive-at-prediction-start', action='store_true',
                    help='Drop patients who died before the prediction window.')
    ap.add_argument('--chronic-persistent', action='store_true')
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--exclude-prior-stroke', action='store_true')
    g.add_argument('--add-prior-stroke-feature', action='store_true')
    ap.add_argument('--add-chadsvasc', action='store_true')
    ap.add_argument('--female-sex-value', type=int, default=2, metavar='CODE',
                    help='Sex code meaning FEMALE (default 2). VERIFY THIS.')
    ap.add_argument('--keep-empty-features', action='store_true')
    args = ap.parse_args()

    cfg, cfg_src = C.load_config(args.config)
    target_event = cfg.get('target_event', 'Ischemic_Stroke')
    label_name = cfg.get('target_label', 'Stroke')
    use_patterns = bool(cfg['features'].get('use_patterns', True)) \
        and not args.no_patterns
    rate_normalize = bool(cfg['features'].get('rate_normalize', True))
    top_n = int(cfg['features'].get('n_patterns', 50))
    rank_col = cfg['discovery'].get('rank_column', 'abs_diff')
    seed = cfg['split']['random_state']

    data_dir = Path(args.data_dir) if args.data_dir else ROOT / 'data'
    input_dir = Path(args.input_dir) if args.input_dir else ROOT / 'input'
    out_dir = (Path(args.out_dir) if args.out_dir
               else ROOT / ('output/prediction' + ('_static' if args.no_patterns
                                                   else '')))
    plots_dir = out_dir / 'plots'
    plots_dir.mkdir(parents=True, exist_ok=True)
    windowed_dir = input_dir / '3_windowed_patterns'
    disc_dir = (Path(args.discovery_dir) if args.discovery_dir
                else ROOT / 'output' / 'discovery')

    print('=' * 72)
    print('%s PREDICTION - static%s, cutoff=%d'
          % (label_name.upper(), ' + TIRP patterns' if use_patterns else ' only',
             cfg['cutoff']))
    print('=' * 72)
    print('  config : %s' % cfg_src)
    print('  label  : %s in the prediction year' % target_event)
    print('  output : %s' % out_dir)

    # --- windows ---------------------------------------------------------
    plan = C.window_plan(cfg)
    windows = C.by_role(plan, C.PREDICTION)
    if not windows:
        sys.exit('No prediction windows under cutoff=%d.' % cfg['cutoff'])
    if args.window:
        windows = [resolve_window_arg(args.window, windows)]
    print('  windows: %s' % ', '.join(
        '%s (obs %d-%d -> %d)' % (w.name, w.obs_years[0], w.obs_years[1],
                                  w.outcome_year) for w in windows))

    # --- frozen -> matched patterns --------------------------------------
    pattern_names = []
    meta = {}
    if use_patterns:
        meta_path = disc_dir / 'frozen_meta.json'
        if meta_path.exists():
            meta = json.loads(meta_path.read_text())
            if int(meta.get('cutoff', cfg['cutoff'])) != int(cfg['cutoff']):
                sys.exit('Frozen set was built with cutoff=%s but config says '
                         '%s. Re-run run_discovery.py.'
                         % (meta.get('cutoff'), cfg['cutoff']))
            print('  frozen : cutoff %s from windows %s'
                  % (meta.get('cutoff'), ', '.join(meta.get('discovery_windows', []))))
        matched = disc_dir / 'matched_patterns.csv'
        if not matched.exists():
            sys.exit('Missing %s\nRun: python run_discovery.py, then '
                     'python convert_and_match.py --results-dir <...> --reconcile'
                     % matched)
        pattern_names = load_matched_patterns(matched, top_n, rank_col)
        if not pattern_names:
            sys.exit('matched_patterns.csv is empty.')
    else:
        print('  patterns: DISABLED (--no-patterns) - static-features control')

    print('\n[1] Loading data')
    raw_df, noac_df = load_raw_data(data_dir)

    ev_target = raw_df[raw_df['ConceptName'] == target_event]
    if ev_target.empty:
        sys.exit('ERROR: no %s rows in the export.' % target_event)
    yrs = ev_target['StartTime'].dt.year.value_counts().sort_index()
    print('\n  %s per year (a sharp drop in the final year = incomplete):'
          % target_event)
    print('   ' + '  '.join('%d:%s' % (int(y), '{:,}'.format(n))
                            for y, n in yrs.items() if not pd.isna(y)))

    if args.limit_patients:
        ids = pd.Index(raw_df['PatientID'].unique())
        if args.limit_patients < len(ids):
            pos = set(ev_target['PatientID'].unique())
            pos_ids = [p for p in ids if p in pos]
            neg_ids = [p for p in ids if p not in pos]
            rng = np.random.RandomState(seed)
            frac = args.limit_patients / float(len(ids))
            n_pos = min(len(pos_ids), max(1, int(round(len(pos_ids) * frac))))
            n_neg = min(len(neg_ids), args.limit_patients - n_pos)
            keep = set(rng.choice(pos_ids, n_pos, replace=False).tolist())
            if n_neg > 0:
                keep |= set(rng.choice(neg_ids, n_neg, replace=False).tolist())
            raw_df = raw_df[raw_df['PatientID'].isin(keep)].copy()
            print('  --limit-patients: kept %s patients' % '{:,}'.format(len(keep)))

    deaths = raw_df[raw_df['ConceptName'] == DEATH_CONCEPT]
    death_date = (deaths.groupby('PatientID')['StartTime'].min()
                  if not deaths.empty else pd.Series(dtype='datetime64[ns]'))
    ev_stroke = raw_df[raw_df['ConceptName'] == target_event]

    sx = raw_df[raw_df['ConceptName'] == 'sex']['Value'].value_counts()
    print('  sex codes present: %s | --female-sex-value=%d (CHA2DS2-VASc only)'
          % (dict(sx), args.female_sex_value))

    print('\n[2] Patient split (80/20, stratified, disjoint)')
    train_ids, test_ids = make_patient_split(
        raw_df, target_event, cfg['split']['test_size'], seed)

    print('\n[3] Building features')
    train_parts, test_parts = [], []
    total_missing_cols = 0
    for w in windows:
        print('  --- %s ---' % w.name)
        pattern_df = None
        if use_patterns or not args.no_cohort_restrict:
            path = windowed_dir / w.all_results_filename
            if path.exists():
                pattern_df, n_missing = load_window_patterns(
                    windowed_dir, w, pattern_names)
                total_missing_cols += n_missing
                if n_missing:
                    print('  %d of %d matched pattern(s) absent from this '
                          'window -> 0 for everyone' % (n_missing, len(pattern_names)))
            elif use_patterns:
                sys.exit('Missing %s' % path)
            else:
                print('  no ALL matrix for this window; cohort not restricted')

        d = build_features(w, raw_df, noac_df, target_event,
                           args.chronic_persistent,
                           pattern_df=pattern_df,
                           pattern_names=pattern_names if use_patterns else None,
                           restrict_to_matrix=not args.no_cohort_restrict,
                           cohort_from_matrix=args.cohort_from_matrix)
        d['window_id'] = w.name
        if args.p3_event_counts:
            d['__event_count'] = _p3_remap(args.p3_event_counts, w.name, d)
        d['obs_end_year'] = w.obs_end

        pred_start = pd.Timestamp('%d-01-01' % w.outcome_year)
        obs_start = pd.Timestamp('%d-01-01' % w.obs_start)
        obs_end = pd.Timestamp('%d-12-31' % w.obs_end)

        dd = d['PatientID'].map(death_date)
        dead_before = dd.notna() & (dd < pred_start)
        n_db = int(dead_before.sum())
        if n_db:
            print('  died before %s: %s rows (%.1f%%)%s'
                  % (pred_start.date(), '{:,}'.format(n_db),
                     100.0 * n_db / len(d),
                     '  - REMOVED' if args.alive_at_prediction_start
                     else '  - labelled 0 by construction'))
        if args.alive_at_prediction_start and n_db:
            d = d[~dead_before].reset_index(drop=True)

        prior_ids = set(ev_stroke.loc[(ev_stroke['StartTime'] >= obs_start)
                                      & (ev_stroke['StartTime'] <= obs_end),
                                      'PatientID'].unique())
        is_prior = d['PatientID'].isin(prior_ids)
        print('  prior stroke in obs window: %s rows'
              % '{:,}'.format(int(is_prior.sum())))
        if args.exclude_prior_stroke:
            d = d[~is_prior].reset_index(drop=True)
            is_prior = d['PatientID'].isin(prior_ids)
            print('  --exclude-prior-stroke -> %s rows' % '{:,}'.format(len(d)))
        if args.add_prior_stroke_feature:
            d['Prior_Ischemic_Stroke'] = is_prior.astype(int).values

        score, sdiag = compute_chadsvasc(d, args.female_sex_value, is_prior)
        d['CHA2DS2_VASc'] = score.values

        train_parts.append(d[d['PatientID'].isin(train_ids)].reset_index(drop=True))
        test_parts.append(d[d['PatientID'].isin(test_ids)].reset_index(drop=True))

    train_full = pd.concat(train_parts, ignore_index=True)
    test_full = pd.concat(test_parts, ignore_index=True)

    if args.one_row_per_patient:
        before = (len(train_full), len(test_full))
        train_full = (train_full.sort_values('obs_end_year')
                      .drop_duplicates('PatientID', keep='first')
                      .reset_index(drop=True))
        test_full = (test_full.sort_values('obs_end_year')
                     .drop_duplicates('PatientID', keep='first')
                     .reset_index(drop=True))
        print('\n  --one-row-per-patient: train %s->%s, test %s->%s rows'
              % ('{:,}'.format(before[0]), '{:,}'.format(len(train_full)),
                 '{:,}'.format(before[1]), '{:,}'.format(len(test_full))))

    # --- patient grouping guards ----------------------------------------
    overlap = set(train_full['PatientID']) & set(test_full['PatientID'])
    assert not overlap, ('Patient leakage: %d patient(s) in both train and test'
                         % len(overlap))
    rpp_tr = train_full.groupby('PatientID').size()
    rpp_te = test_full.groupby('PatientID').size()
    print('\n  patient grouping OK (0 patients on both sides)')
    print('  train %s rows / %s patients (median %.0f, max %d rows each)'
          % ('{:,}'.format(len(train_full)), '{:,}'.format(len(rpp_tr)),
             rpp_tr.median(), rpp_tr.max()))
    print('  test  %s rows / %s patients (median %.0f, max %d rows each)'
          % ('{:,}'.format(len(test_full)), '{:,}'.format(len(rpp_te)),
             rpp_te.median(), rpp_te.max()))

    # --- feature set -----------------------------------------------------
    feature_cols = list(STATIC_FEATURE_NAMES)
    if args.add_prior_stroke_feature:
        feature_cols.append('Prior_Ischemic_Stroke')
    if args.add_chadsvasc:
        feature_cols.append('CHA2DS2_VASc')
    n_static = len(feature_cols)
    if use_patterns:
        feature_cols += [p for p in pattern_names if p in train_full.columns]
    assert target_event not in feature_cols, 'Label leaked into the feature set'
    assert 'label' not in feature_cols and '__event_count' not in feature_cols

    print('\n  Demographic rows rejected as implausible (now NaN):')
    if any(REJECTS.values()):
        for k, v in REJECTS.items():
            if v:
                print('    %-20s %s' % (k, '{:,}'.format(v)))
    else:
        print('    none')

    dropped = []
    if not args.keep_empty_features:
        dropped = [c for c in feature_cols
                   if train_full[c].nunique(dropna=True) <= 1]
        if dropped:
            feature_cols = [c for c in feature_cols if c not in dropped]
            shown = ', '.join(dropped[:6]) + (' ...' if len(dropped) > 6 else '')
            print('  dropped %d constant feature(s): %s' % (len(dropped), shown))

    keep_nan = {'Age', 'Sex', 'NOAC_Quality_Score', 'CHA2DS2_VASc'}
    for df in (train_full, test_full):
        fill = [c for c in list(feature_cols) + ['__event_count']
                if c in df.columns and c not in keep_nan]
        df[fill] = df[fill].fillna(0)

    # --- P3 --------------------------------------------------------------
    pattern_cols = [c for c in feature_cols if get_feature_type(c) == 'Pattern']
    k_smooth = float(train_full['__event_count'].median())
    if use_patterns and rate_normalize and pattern_cols and k_smooth <= 0:
        sys.exit(
            '\nP3 ABORT: K_smooth = %.0f, so every pattern column would be\n'
            'divided by zero and the model would train on inf / NaN.\n\n'
            '__event_count counts rows in the slim static export and is 0 for\n'
            'most of a matrix-derived cohort. See STATUS.md 5g.\n\n'
            'Two ways forward:\n'
            '  1. python p3_denominator.py --data-dir <...>      then re-run with\n'
            '     --p3-event-counts output\\audit\\p3_event_counts.csv\n'
            '  2. set  rate_normalize: false  in config.yaml to run without P3\n'
            % k_smooth)
    if use_patterns and rate_normalize and pattern_cols:
        print('  P3 rate normalisation on %d pattern column(s) '
              '(K_smooth = train median event count = %.0f)'
              % (len(pattern_cols), k_smooth))
        train_full = rate_normalize_patterns(train_full, pattern_cols, k_smooth)
        test_full = rate_normalize_patterns(test_full, pattern_cols, k_smooth)

    print('  %d features (%d static + %d pattern); %s kept as NaN'
          % (len(feature_cols), len(feature_cols) - len(pattern_cols),
             len(pattern_cols),
             ', '.join(sorted(keep_nan & set(feature_cols)))))
    print('  train %s rows, %s positive (%.2f%%)'
          % ('{:,}'.format(len(train_full)),
             '{:,}'.format(int(train_full['label'].sum())),
             train_full['label'].mean() * 100))
    print('  test  %s rows, %s positive (%.2f%%)'
          % ('{:,}'.format(len(test_full)),
             '{:,}'.format(int(test_full['label'].sum())),
             test_full['label'].mean() * 100))

    score_auc = report_chadsvasc(test_full['CHA2DS2_VASc'],
                                 test_full['label'], '(test set)')

    if args.check:
        print('\n--check requested: stopping before training.')
        return 0
    if train_full['label'].sum() == 0 or test_full['label'].sum() == 0:
        sys.exit('\nERROR: no positives in train or test.')

    print('\n[4] Training (%d-fold patient CV)' % cfg['prediction']['n_folds'])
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
    comp_df = component_level_shap(shap_df)
    if len(comp_df):
        comp_df.to_csv(out_dir / 'shap_components.csv', index=False)
    save_plots(y_test, res['proba'], res['threshold'], label_name,
               values, X_sample, shap_df, plots_dir)

    by_type = shap_df.groupby('type')['mean_abs_shap'].sum().sort_values(
        ascending=False)

    (out_dir / 'summary.json').write_text(json.dumps({
        'cutoff': int(cfg['cutoff']),
        'relaxed_prediction_start': bool(cfg.get('relaxed_prediction_start')),
        'discovery_windows': meta.get('discovery_windows', []),
        'prediction_windows': [w.name for w in windows],
        'use_patterns': bool(use_patterns),
        'rate_normalize': bool(use_patterns and rate_normalize),
        'k_smooth': k_smooth,
        'n_features': len(feature_cols),
        'n_static': len(feature_cols) - len(pattern_cols),
        'n_patterns': len(pattern_cols),
        'pattern_cols_absent_from_some_window': int(total_missing_cols),
        'dropped_constant_features': dropped,
        'val_cv_auc': float(res['cv_df']['val_auc'].mean()),
        'ensemble_test_auc': float(res['auc']),
        'brier': float(res['brier']),
        'chadsvasc_alone_auc': score_auc,
        'shap_by_type': dict((k, float(v)) for k, v in by_type.items()),
        'train_patients': int(train_full['PatientID'].nunique()),
        'test_patients': int(test_full['PatientID'].nunique()),
        'rejected_demographics': dict((k, v) for k, v in REJECTS.items() if v),
    }, indent=2))

    lines = ['%s PREDICTION - strict temporal separation' % label_name.upper(),
             '=' * 62, '',
             'cutoff            : %d' % cfg['cutoff'],
             'discovery windows : %s' % ', '.join(meta.get('discovery_windows', [])),
             'prediction windows: %s' % ', '.join(w.name for w in windows),
             'features          : %d static + %d pattern%s'
             % (len(feature_cols) - len(pattern_cols), len(pattern_cols),
                ' (P3 rate-normalised)' if (use_patterns and rate_normalize) else ''),
             '',
             'Test AUC : %.4f' % res['auc'],
             'Brier    : %.4f' % res['brier'],
             'CV val   : %.4f' % res['cv_df']['val_auc'].mean()]
    if score_auc:
        lines.append('CHA2DS2-VASc alone: %.4f' % score_auc)
    lines += ['', 'SHAP total by feature type (TreeExplainer, log-odds):']
    for k, v in by_type.items():
        lines.append('  %-12s %.4f' % (k, v))
    lines += ['', 'Top 20 features:', '']
    for _, r in shap_df.head(20).iterrows():
        lines.append('  [%-11s] %-46s %8.4f  dir=%+.3f %s'
                     % (r['type'], str(r['feature'])[:46], r['mean_abs_shap'],
                        r['beeswarm_dir'] if not np.isnan(r['beeswarm_dir']) else 0.0,
                        'stable' if r['sign_stable'] else 'UNSTABLE'))
    lines += ['',
              'CAVEATS',
              '  * The F1 threshold is chosen on the TEST set: precision/recall/F1',
              '    at that threshold are optimistic. AUC and Brier are unaffected.',
              '  * Competing risk is unhandled: deaths DURING the prediction year',
              '    are not censored.',
              '  * The input builder still writes the \'1\' sentinel for blank',
              '    values, which corrupts `sex` irrecoverably.',
              '  * CCI\'s prior-stroke point only fires via TIA (kept for',
              '    comparability with earlier runs).']
    (out_dir / 'RESULTS.txt').write_text('\n'.join(lines) + '\n')

    # --- screenshot block -------------------------------------------------
    print('\n' + '=' * 72)
    print('%s - RESULT (screenshot this)' % label_name.upper())
    print('=' * 72)
    print('  cutoff %d | discovery %s | prediction %d window(s)'
          % (cfg['cutoff'], ','.join(meta.get('discovery_windows', [])) or '-',
             len(windows)))
    print('  features: %d static + %d pattern%s'
          % (len(feature_cols) - len(pattern_cols), len(pattern_cols),
             ' (P3)' if (use_patterns and rate_normalize) else ''))
    print('  Test AUC %.4f   Brier %.4f   CV val %.4f%s'
          % (res['auc'], res['brier'], res['cv_df']['val_auc'].mean(),
             '   CHA2DS2-VASc %.4f' % score_auc if score_auc else ''))
    print('')
    print('  SHAP total by type:  '
          + '  '.join('%s %.3f' % (k, v) for k, v in by_type.items()))
    print('')
    print('  %-12s %-40s %9s %7s' % ('type', 'feature', 'mean|SHAP|', 'dir'))
    for _, r in shap_df.head(12).iterrows():
        d = r['beeswarm_dir']
        print('  %-12s %-40s %9.4f %+7.3f%s'
              % (r['type'], str(r['feature'])[:40], r['mean_abs_shap'],
                 0.0 if np.isnan(d) else d,
                 '' if r['sign_stable'] else ' UNSTABLE'))
    print('')
    print('  Threshold-based metrics are optimistic (F1 tuned on test).')
    print('  Full results in %s' % out_dir)
    print('=' * 72)
    return 0


if __name__ == '__main__':
    sys.exit(main())
