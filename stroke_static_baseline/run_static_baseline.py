"""Stroke prediction using STATIC features only — no temporal (TIRP) patterns.

Self-contained: depends on nothing outside this folder. No pattern/TIRP files needed.

  Features (17): Age, Sex, 12 comorbidities, CCI, NOAC_Quality_Score, NOAC_On_Treatment
  Cohort       : every patient with >= 1 event inside the observation window
  Inputs       : data/raw_patient_data.csv  +  data/df_Noac_QA.csv
  Outputs      : output/

Designed to be brought up STEP BY STEP — see README.txt. Quick reference:

  python run_static_baseline.py --check
      Validate the data only. No training. Start here.

  python run_static_baseline.py --window 2018-2020 --limit-patients 300
      Tiny smoke run: one window, 300 patients.

  python run_static_baseline.py --window 2018-2020
      One window, all patients.

  python run_static_baseline.py
      Full run: every window in config.yaml.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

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
    ['Age', 'Sex']
    + COMORBIDITY_FEATURES
    + ['CCI']
    + ['NOAC_Quality_Score', 'NOAC_On_Treatment']
)  # 17 static features

DEFAULT_CONFIG = {
    'complication': 'stroke',
    'target_event': 'Ischemic_Stroke',
    'target_label': 'Stroke',
    'check_alive': False,
    'Y': 1,
    'split': {'test_size': 0.20, 'random_state': 42},
    'windows': [{'obs_start': 2018, 'obs_end': 2020},
                {'obs_start': 2019, 'obs_end': 2021}],
    'prediction': {'n_folds': 5},
    'xgb_params': {'n_estimators': 100, 'max_depth': 4, 'learning_rate': 0.05,
                   'min_child_weight': 20, 'gamma': 0.5, 'subsample': 0.8,
                   'colsample_bytree': 0.5, 'reg_alpha': 1.0, 'reg_lambda': 5.0,
                   'early_stopping_rounds': 20},
}


def load_config(path):
    if not path.exists():
        print(f'  config.yaml not found at {path} — using built-in defaults.')
        return dict(DEFAULT_CONFIG)
    with open(path) as f:
        cfg = yaml.safe_load(f) or {}
    for k, v in DEFAULT_CONFIG.items():
        cfg.setdefault(k, v)
    return cfg


# ===========================================================================
# Data loading
# ===========================================================================
REQUIRED_COLUMNS = ['PatientID', 'ConceptName', 'StartTime', 'EndTime', 'Value']


def load_raw_data(data_dir, quiet=False):
    data_dir = Path(data_dir)
    raw_path = data_dir / 'raw_patient_data.csv'
    noac_path = data_dir / 'df_Noac_QA.csv'
    missing = [str(p.name) for p in (raw_path, noac_path) if not p.exists()]
    if missing:
        raise FileNotFoundError(
            f'Missing {", ".join(missing)} in {data_dir}\n'
            f'Put your CSVs in that folder (see README.txt / data/PUT_DATA_HERE.txt).')

    raw_df = pd.read_csv(raw_path)
    raw_df['StartTime'] = pd.to_datetime(raw_df['StartTime'], errors='coerce')
    raw_df['EndTime'] = pd.to_datetime(raw_df['EndTime'], errors='coerce')

    noac_qa_df = pd.read_csv(noac_path)
    noac_qa_df['StartTime'] = pd.to_datetime(noac_qa_df['StartTime'], errors='coerce')
    noac_qa_df['EndTime'] = pd.to_datetime(noac_qa_df['EndTime'], errors='coerce')

    for name, df in (('raw_patient_data.csv', raw_df), ('df_Noac_QA.csv', noac_qa_df)):
        miss = [c for c in REQUIRED_COLUMNS if c not in df.columns]
        if miss:
            raise KeyError(f'{name} is missing required column(s): {miss}\n'
                           f'Expected columns: {REQUIRED_COLUMNS}')

    if not quiet:
        print(f'  raw_patient_data.csv : {len(raw_df):>9,} rows  '
              f'{raw_df["PatientID"].nunique():>7,} patients')
        print(f'  df_Noac_QA.csv       : {len(noac_qa_df):>9,} rows  '
              f'{noac_qa_df["PatientID"].nunique():>7,} patients')
    return raw_df, noac_qa_df


def subsample_patients(raw_df, target_event, n, seed=42):
    """Keep a stratified random sample of n patients (preserves positive ratio)."""
    all_ids = pd.Index(raw_df['PatientID'].unique())
    if n >= len(all_ids):
        print(f'  --limit-patients {n} >= {len(all_ids)} available; using all.')
        return raw_df
    pos = set(raw_df.loc[raw_df['ConceptName'] == target_event, 'PatientID'].unique())
    pos_ids = [p for p in all_ids if p in pos]
    neg_ids = [p for p in all_ids if p not in pos]
    frac = n / len(all_ids)
    rng = np.random.RandomState(seed)
    n_pos = max(1, int(round(len(pos_ids) * frac))) if pos_ids else 0
    n_pos = min(n_pos, len(pos_ids))
    n_neg = min(len(neg_ids), n - n_pos)
    keep = set(rng.choice(pos_ids, n_pos, replace=False).tolist() if n_pos else [])
    keep |= set(rng.choice(neg_ids, n_neg, replace=False).tolist() if n_neg else [])
    print(f'  --limit-patients: kept {len(keep)} patients '
          f'({n_pos} ever-{target_event}, {n_neg} without)')
    return raw_df[raw_df['PatientID'].isin(keep)].copy()


# ===========================================================================
# Static feature extractors
# ===========================================================================
class DemographicExtractor:
    def extract(self, obs_end, patient_data):
        feats = {}
        sex_data = patient_data[patient_data['ConceptName'] == 'sex']
        feats['Sex'] = int(float(sex_data['Value'].iloc[-1])) if not sex_data.empty else 0
        birth = patient_data[patient_data['ConceptName'] == 'Birth_Year']
        feats['Age'] = (obs_end.year - int(float(birth['Value'].iloc[-1]))) if not birth.empty else 0
        return feats


class ComorbidityExtractor:
    """Active if it started at/before obs_end and is either a point event
    (EndTime == StartTime) or still open at obs_end (EndTime >= obs_end).

    This is the leakage guard: nothing after obs_end can ever be seen.
    """
    def extract(self, obs_end, patient_data):
        feats = {c: 0 for c in COMORBIDITY_FEATURES}
        for concept in COMORBIDITY_FEATURES:
            cdata = patient_data[patient_data['ConceptName'] == concept]
            for _, row in cdata.iterrows():
                start = row['StartTime']
                end = row['EndTime'] if pd.notna(row['EndTime']) else start
                if start <= obs_end and (end == start or end >= obs_end):
                    feats[concept] = 1
                    break
        return feats


class CCIExtractor:
    """Charlson Comorbidity Index from the extracted comorbidity flags.

    NOTE: the `Ischemic_Stroke` term is always 0 — Ischemic_Stroke is the LABEL and
    is deliberately not in COMORBIDITY_FEATURES. Consequence: a patient with a prior
    stroke but no TIA scores one CCI point lower than a clinician would give them.
    Kept as-is to match the original pipeline. See README.txt "Known quirk".
    """
    def calculate(self, feats):
        cci = 0
        if feats.get('Ischemic_Heart_Disease', 0): cci += 1
        if feats.get('Congestive_Heart_Failure', 0): cci += 1
        if feats.get('Vascular_Disease', 0) or feats.get('PVD', 0): cci += 1
        if feats.get('Ischemic_Stroke', 0) or feats.get('TIA', 0): cci += 1
        if feats.get('Demented_Patient', 0): cci += 1
        if feats.get('Peptic_Ulcer', 0): cci += 1
        if feats.get('Cirrhosis', 0): cci += 3
        if feats.get('Diabetes_Mellitus', 0): cci += 1
        if feats.get('Hemodyalisis', 0): cci += 2
        if feats.get('Cancer_diagnosis_not_close', 0): cci += 2
        return {'CCI': cci}


class NOACQualityExtractor:
    def __init__(self, noac_qa_df):
        self._by_patient = noac_qa_df.groupby('PatientID') if noac_qa_df is not None else None

    def extract(self, patient_id, obs_start, obs_end):
        if self._by_patient is None or patient_id not in self._by_patient.groups:
            return {'NOAC_Quality_Score': np.nan, 'NOAC_On_Treatment': 0}
        pdata = self._by_patient.get_group(patient_id)
        recs = pdata[(pdata['StartTime'] >= obs_start) & (pdata['StartTime'] <= obs_end)]
        if len(recs) == 0:
            return {'NOAC_Quality_Score': np.nan, 'NOAC_On_Treatment': 0}
        return {'NOAC_Quality_Score': recs['Value'].sum() / len(recs),
                'NOAC_On_Treatment': 1}


# ===========================================================================
# Labels & helpers
# ===========================================================================
def has_event_in_window(patient_data, pred_start, pred_end, event_name):
    pe = patient_data[patient_data['ConceptName'] == event_name]
    for _, ev in pe.iterrows():
        if pred_start <= ev['StartTime'] <= pred_end:
            return 1
    return 0


def patient_alive_in_window(patient_data, obs_start, obs_end):
    deaths = patient_data[patient_data['ConceptName'] == 'Date_Ptira']
    for _, ev in deaths.iterrows():
        if ev['StartTime'] < obs_start:
            return False
    in_win = patient_data[(patient_data['StartTime'] <= obs_end)
                          & (patient_data['EndTime'] >= obs_start)]
    return len(in_win) > 0


def expand_windows(cfg):
    Y = cfg['Y']
    return [{'name': f"W{w['obs_start']}_{w['obs_end']}",
             'obs_start': w['obs_start'], 'obs_end': w['obs_end'],
             'pred_start': w['obs_end'] + 1, 'pred_end': w['obs_end'] + 1 + (Y - 1)}
            for w in cfg['windows']]


# ===========================================================================
# Feature matrix building (one window) — NO PATTERNS
# ===========================================================================
def build_static_features(window, raw_df, noac_qa_df, target_event, check_alive=False):
    obs_start = pd.Timestamp(f"{window['obs_start']}-01-01")
    obs_end = pd.Timestamp(f"{window['obs_end']}-12-31")
    pred_start = pd.Timestamp(f"{window['pred_start']}-01-01")
    pred_end = pd.Timestamp(f"{window['pred_end']}-12-31")
    print(f"  obs {obs_start.date()}..{obs_end.date()}   pred {pred_start.date()}..{pred_end.date()}")

    demo, comorb = DemographicExtractor(), ComorbidityExtractor()
    cci, noac = CCIExtractor(), NOACQualityExtractor(noac_qa_df)

    in_obs = raw_df[(raw_df['StartTime'] >= obs_start) & (raw_df['StartTime'] <= obs_end)]
    event_counts = in_obs.groupby('PatientID').size()
    cohort_ids = event_counts.index

    grouped = raw_df.groupby('PatientID')

    rows, skipped = [], 0
    for pid in cohort_ids:
        pdata = grouped.get_group(pid)
        if check_alive and not patient_alive_in_window(pdata, obs_start, obs_end):
            skipped += 1
            continue
        feats = {'PatientID': pid}
        feats.update(demo.extract(obs_end, pdata))
        feats.update(comorb.extract(obs_end, pdata))
        feats.update(noac.extract(pid, obs_start, obs_end))
        feats.update(cci.calculate(feats))
        feats['__event_count'] = int(event_counts.get(pid, 0))
        feats['label'] = has_event_in_window(pdata, pred_start, pred_end, target_event)
        rows.append(feats)

    df = pd.DataFrame(rows)
    if df.empty:
        raise ValueError(
            f"No patients had any events in {obs_start.date()}..{obs_end.date()}.\n"
            f"Check config.yaml -> windows: against the years present in your data "
            f"(run --check to see the year coverage).")

    if check_alive:
        print(f'  alive filter: {len(df)} kept, {skipped} skipped')
    n_pos = int(df['label'].sum())
    print(f'  -> {len(df):,} patients, {n_pos} positive ({df["label"].mean()*100:.1f}%)')
    if n_pos == 0:
        print(f'  *** WARNING: ZERO positives in prediction year {window["pred_start"]}.')
        print(f'  *** That year is probably right-censored (incomplete outcomes).')
        print(f'  *** Drop this window from config.yaml -> windows:')
    return df


def prepare_columns(train_df, test_df, feature_cols):
    for df in (train_df, test_df):
        missing = [c for c in feature_cols if c not in df.columns]
        if missing:
            raise KeyError(f'Missing expected static feature columns: {missing}')
        fill_cols = list(feature_cols) + ['__event_count']
        present = [c for c in fill_cols if c in df.columns]
        df[present] = df[present].fillna(0)
    print(f'  prepared {len(feature_cols)} features (all static, 0 patterns)')
    return train_df, test_df


# ===========================================================================
# Patient split
# ===========================================================================
def make_patient_split(raw_df, target_event, test_size=0.20, seed=42):
    from sklearn.model_selection import train_test_split
    all_patients = pd.Index(raw_df['PatientID'].unique(), name='PatientID')
    event_patients = set(raw_df.loc[raw_df['ConceptName'] == target_event, 'PatientID'].unique())
    labels = pd.Series([1 if p in event_patients else 0 for p in all_patients], index=all_patients)
    if labels.sum() < 2:
        raise ValueError(
            f'Only {int(labels.sum())} patient(s) ever had {target_event}. '
            f'Cannot stratify a split. Use more patients (raise --limit-patients).')
    train_ids, test_ids = train_test_split(
        labels.index.values, test_size=test_size, stratify=labels.values, random_state=seed)
    print(f'  {len(all_patients):,} patients, {labels.mean():.2%} ever-positive')
    print(f'  train={len(train_ids):,}   test={len(test_ids):,}')
    return set(train_ids.tolist()), set(test_ids.tolist())


# ===========================================================================
# Model
# ===========================================================================
def _make_xgb(y, xgb_params, seed=42):
    import xgboost as xgb
    spw = (len(y) - y.sum()) / y.sum() if y.sum() > 0 else 1
    params = dict(xgb_params)
    early = params.pop('early_stopping_rounds', 20)
    return xgb.XGBClassifier(scale_pos_weight=spw, random_state=seed, eval_metric='auc',
                             early_stopping_rounds=early, base_score=0.5, **params)


def run_patient_split_cv(train_full, test_full, feature_cols, xgb_params,
                         n_folds=5, seed=42):
    from sklearn.model_selection import KFold
    from sklearn.metrics import roc_auc_score, brier_score_loss, precision_recall_curve

    patients = sorted(train_full['PatientID'].unique())
    rng = np.random.RandomState(seed)
    rng.shuffle(patients)
    patient_arr = np.array(patients)
    n_folds = max(2, min(n_folds, len(patient_arr)))
    kf = KFold(n_splits=n_folds, shuffle=True, random_state=seed)

    y_test = test_full['label'].values
    fold_rows, fold_models, fold_data, test_preds = [], [], [], []

    for fold, (tr_idx, vl_idx) in enumerate(kf.split(patient_arr), 1):
        tr = train_full[train_full['PatientID'].isin(patient_arr[tr_idx])]
        vl = train_full[train_full['PatientID'].isin(patient_arr[vl_idx])]
        X_tr, y_tr = tr[feature_cols], tr['label']
        X_vl, y_vl = vl[feature_cols], vl['label']
        if y_tr.sum() == 0 or y_vl.sum() == 0:
            print(f'  Fold {fold}: SKIPPED (no positives in train or val split)')
            continue

        model = _make_xgb(y_tr, xgb_params, seed)
        model.fit(X_tr, y_tr, eval_set=[(X_vl, y_vl)], verbose=False)
        train_auc = roc_auc_score(y_tr, model.predict_proba(X_tr)[:, 1])
        val_auc = roc_auc_score(y_vl, model.predict_proba(X_vl)[:, 1])
        test_preds.append(model.predict_proba(test_full[feature_cols])[:, 1])
        print(f'  Fold {fold}: train AUC={train_auc:.4f}  val AUC={val_auc:.4f}  '
              f'gap={train_auc-val_auc:.4f}')
        fold_rows.append({'fold': fold, 'train_auc': train_auc, 'val_auc': val_auc,
                          'train_val_gap': train_auc - val_auc,
                          'best_iteration': model.best_iteration})
        fold_models.append(model)
        fold_data.append({'X_train': X_tr, 'y_train': y_tr})

    if not test_preds:
        raise ValueError('Every CV fold was skipped for lack of positives. '
                         'Use more patients or a window with more events.')

    cv_df = pd.DataFrame(fold_rows)
    ensemble_predictions = np.mean(test_preds, axis=0)
    ensemble_auc = roc_auc_score(y_test, ensemble_predictions)
    brier = brier_score_loss(y_test, ensemble_predictions)
    prec, rec, thr = precision_recall_curve(y_test, ensemble_predictions)
    f1 = 2 * (prec * rec) / (prec + rec + 1e-10)
    best_idx = int(np.argmax(f1))
    best_threshold = float(thr[best_idx]) if best_idx < len(thr) else 0.5

    print(f'\n  CV val AUC       : {cv_df["val_auc"].mean():.4f} +/- {cv_df["val_auc"].std():.4f}')
    print(f'  Ensemble TEST AUC: {ensemble_auc:.4f}   Brier: {brier:.4f}')
    return {'cv_df': cv_df, 'ensemble_auc': ensemble_auc, 'brier': brier,
            'ensemble_predictions': ensemble_predictions, 'best_threshold': best_threshold,
            'fold_models': fold_models, 'fold_data': fold_data}


# ===========================================================================
# SHAP
# ===========================================================================
def get_feature_type(feat):
    if feat in ('Age', 'Sex'):
        return 'Demographic'
    if feat in ('NOAC_Quality_Score', 'NOAC_On_Treatment'):
        return 'NOAC'
    if feat == 'CCI':
        return 'Score'
    if feat in COMORBIDITY_FEATURES:
        return 'Comorbidity'
    return 'Other'


def run_shap(model, X_train, X_test, feature_cols, background_n=100, max_test_samples=500):
    import shap
    background = X_train.sample(min(background_n, len(X_train)), random_state=42)
    explainer = shap.Explainer(lambda x: model.predict_proba(x)[:, 1],
                               background, feature_names=feature_cols)
    X_sample = X_test.copy()
    if len(X_sample) > max_test_samples:
        X_sample = X_sample.sample(max_test_samples, random_state=42)
    print(f'  computing SHAP for {len(X_sample)} samples, {len(feature_cols)} features...')
    shap_obj = explainer(X_sample)
    mean_shap_df = pd.DataFrame({
        'feature': feature_cols,
        'mean_abs_shap': np.abs(shap_obj.values).mean(axis=0),
    }).sort_values('mean_abs_shap', ascending=False)
    mean_shap_df['type'] = mean_shap_df['feature'].apply(get_feature_type)
    return {'shap_values_obj': shap_obj, 'X_test_sample': X_sample, 'mean_shap_df': mean_shap_df}


# ===========================================================================
# Plots & report
# ===========================================================================
def save_evaluation_plot(y, proba, label, thr, out_path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import seaborn as sns
    from sklearn.calibration import calibration_curve
    from sklearn.metrics import (auc, confusion_matrix, precision_recall_curve, roc_curve)

    pred = (proba >= thr).astype(int)
    fig, ax = plt.subplots(1, 4, figsize=(20, 4))
    fpr, tpr, _ = roc_curve(y, proba)
    ax[0].plot(fpr, tpr, lw=2, label=f'AUC = {auc(fpr, tpr):.4f}')
    ax[0].plot([0, 1], [0, 1], 'k--')
    ax[0].set(xlabel='FPR', ylabel='TPR', title=f'ROC ({label}, static only)')
    ax[0].legend(); ax[0].grid(alpha=0.3)
    sns.heatmap(confusion_matrix(y, pred), annot=True, fmt='d', cmap='Blues', ax=ax[1],
                xticklabels=[f'No {label}', label], yticklabels=[f'No {label}', label])
    ax[1].set(xlabel='Predicted', ylabel='Actual', title=f'Confusion (thr={thr:.2f})')
    pt, pp = calibration_curve(y, proba, n_bins=10)
    ax[2].plot([0, 1], [0, 1], 'k--', label='Perfect')
    ax[2].plot(pp, pt, 'o-', label='Model')
    ax[2].set(xlabel='Mean predicted prob', ylabel='Fraction positive', title='Calibration')
    ax[2].legend(); ax[2].grid(alpha=0.3)
    prec, rec, thrs = precision_recall_curve(y, proba)
    f1 = 2 * (prec[:-1] * rec[:-1]) / (prec[:-1] + rec[:-1] + 1e-10)
    ax[3].plot(thrs, prec[:-1], label='Precision')
    ax[3].plot(thrs, rec[:-1], label='Recall')
    ax[3].plot(thrs, f1, label='F1', lw=2)
    ax[3].axvline(thr, color='r', ls='--', label=f'thr={thr:.2f}')
    ax[3].set(xlabel='Threshold', ylabel='Score', title='Precision / Recall / F1')
    ax[3].legend(); ax[3].grid(alpha=0.3)
    plt.tight_layout(); plt.savefig(out_path, dpi=150, bbox_inches='tight'); plt.close(fig)


def save_shap_plots(shap_obj, X_sample, mean_shap_df, plots_dir, max_display=17):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    import shap

    fig = plt.figure(figsize=(10, 8))
    shap.summary_plot(shap_obj.values, X_sample, plot_type='bar',
                      max_display=max_display, show=False)
    plt.title('Static features by mean |SHAP|', fontweight='bold')
    plt.tight_layout(); plt.savefig(plots_dir / 'shap_bar.png', dpi=150, bbox_inches='tight'); plt.close(fig)

    fig = plt.figure(figsize=(10, 10))
    shap.summary_plot(shap_obj.values, X_sample, max_display=max_display, show=False)
    plt.title('SHAP value distribution (static features only)', fontweight='bold')
    plt.tight_layout(); plt.savefig(plots_dir / 'shap_beeswarm.png', dpi=150, bbox_inches='tight'); plt.close(fig)

    color_map = {'Demographic': 'steelblue', 'Comorbidity': 'green',
                 'Score': 'purple', 'NOAC': 'orange'}
    top = mean_shap_df.head(max_display)
    fig, axx = plt.subplots(figsize=(10, 8))
    axx.barh(range(len(top)), top['mean_abs_shap'], color=top['type'].map(color_map).fillna('grey'))
    axx.set_yticks(range(len(top)))
    axx.set_yticklabels(top['feature'], fontsize=9)
    axx.set(xlabel='Mean |SHAP|', title='Features by type')
    axx.invert_yaxis(); axx.grid(alpha=0.3, axis='x')
    axx.legend(handles=[Patch(color=c, label=t) for t, c in color_map.items()], loc='lower right')
    plt.tight_layout(); plt.savefig(plots_dir / 'shap_by_type.png', dpi=150, bbox_inches='tight'); plt.close(fig)


def write_results_txt(out_path, cfg, windows, train_full, test_full, feature_cols,
                      cv_df, ensemble_auc, brier, mean_shap_df, limit_patients):
    L = ['=' * 70,
         'RESULTS — STROKE PREDICTION (STATIC FEATURES ONLY, NO TIRP PATTERNS)',
         '=' * 70, '',
         f'Target event : {cfg["target_event"]}',
         f'Features     : {len(feature_cols)} static, 0 patterns',
         f'Windows      : ' + ', '.join(
             f'{w["obs_start"]}-{w["obs_end"]}->{w["pred_start"]}' for w in windows),
         f'Cohort rule  : all patients with >=1 event in the observation window']
    if limit_patients:
        L.append(f'*** SUBSAMPLED RUN: --limit-patients {limit_patients} — '
                 f'NOT a final result ***')
    L += ['', 'DATA',
          f'  Train: {len(train_full):,} rows, {train_full["PatientID"].nunique():,} patients, '
          f'{int(train_full["label"].sum())} positive ({train_full["label"].mean()*100:.1f}%)',
          f'  Test : {len(test_full):,} rows, {test_full["PatientID"].nunique():,} patients, '
          f'{int(test_full["label"].sum())} positive ({test_full["label"].mean()*100:.1f}%)',
          '', 'CROSS-VALIDATION (patient-level)',
          f'  Train AUC : {cv_df["train_auc"].mean():.4f} +/- {cv_df["train_auc"].std():.4f}',
          f'  Val AUC   : {cv_df["val_auc"].mean():.4f} +/- {cv_df["val_auc"].std():.4f}',
          '', 'HELD-OUT PATIENT TEST SET',
          f'  Ensemble Test AUC : {ensemble_auc:.4f}',
          f'  Brier score       : {brier:.4f}',
          '', 'SHAP FEATURE IMPORTANCE']
    for i, (_, r) in enumerate(mean_shap_df.iterrows(), 1):
        L.append(f'  {i:2d}. [{r["type"]:11s}] {r["feature"]:<30s} {r["mean_abs_shap"]:.4f}')
    L += ['', '-' * 70, 'NOTE',
          '-' * 70,
          'This model uses NO temporal-pattern (TIRP) features, and its cohort is',
          'every patient active in the observation window. If you compare it with a',
          'with-patterns model built on the TIRP-file cohort, the cohorts differ — so',
          'treat this as a standalone static baseline, not a strict 1:1 ablation.', '']
    out_path.write_text('\n'.join(L) + '\n')


# ===========================================================================
# --check : preflight
# ===========================================================================
def preflight(cfg, data_dir):
    print('=' * 70)
    print('PREFLIGHT CHECK — validating data only, no training')
    print('=' * 70)

    print('\n[1] Files & columns')
    raw_df, noac_qa_df = load_raw_data(data_dir)
    print('  columns OK')

    print('\n[2] Date coverage')
    lo, hi = raw_df['StartTime'].min(), raw_df['StartTime'].max()
    n_bad = int(raw_df['StartTime'].isna().sum())
    print(f'  StartTime spans {lo.date()} .. {hi.date()}')
    if n_bad:
        print(f'  WARNING: {n_bad:,} rows have an unparseable StartTime (ignored)')

    print('\n[3] Required concepts')
    present = set(raw_df['ConceptName'].unique())
    need = ['Birth_Year', 'sex', cfg['target_event']] + COMORBIDITY_FEATURES
    if cfg['check_alive']:
        need.append('Date_Ptira')
    ok = True
    for c in need:
        n = int((raw_df['ConceptName'] == c).sum())
        if c in present:
            print(f'  OK      {c:<32s} {n:>8,} rows')
        else:
            ok = False
            flag = 'MISSING' if c in ('Birth_Year', 'sex', cfg['target_event']) else 'absent '
            print(f'  {flag} {c:<32s}        0 rows')
    if not ok:
        print('  NOTE: absent comorbidities simply become all-zero features.')
        print('        Missing Birth_Year / sex / target event is a real problem.')

    print(f'\n[4] Label: {cfg["target_event"]}')
    n_ev = int((raw_df['ConceptName'] == cfg['target_event']).sum())
    n_pat = raw_df.loc[raw_df['ConceptName'] == cfg['target_event'], 'PatientID'].nunique()
    print(f'  {n_ev:,} events across {n_pat:,} patients '
          f'({n_pat/max(1,raw_df["PatientID"].nunique())*100:.1f}% of all patients)')
    if n_pat == 0:
        print('  FATAL: no target events at all — nothing to predict.')
        return False
    by_year = (raw_df[raw_df['ConceptName'] == cfg['target_event']]
               .groupby(raw_df['StartTime'].dt.year).size())
    print('  events per year:')
    for y, n in by_year.items():
        if pd.notna(y):
            print(f'    {int(y)}: {n:,}')

    print('\n[5] Configured windows')
    windows = expand_windows(cfg)
    all_ok = True
    for w in windows:
        obs_s = pd.Timestamp(f"{w['obs_start']}-01-01")
        obs_e = pd.Timestamp(f"{w['obs_end']}-12-31")
        pred_s = pd.Timestamp(f"{w['pred_start']}-01-01")
        pred_e = pd.Timestamp(f"{w['pred_end']}-12-31")
        cohort = raw_df[(raw_df['StartTime'] >= obs_s) & (raw_df['StartTime'] <= obs_e)]['PatientID'].nunique()
        ev = raw_df[(raw_df['ConceptName'] == cfg['target_event'])
                    & (raw_df['StartTime'] >= pred_s) & (raw_df['StartTime'] <= pred_e)]
        pos = ev['PatientID'].nunique()
        status = 'OK' if (cohort > 0 and pos > 0) else 'PROBLEM'
        if status != 'OK':
            all_ok = False
        print(f'  [{status:7s}] obs {w["obs_start"]}-{w["obs_end"]} -> pred {w["pred_start"]}: '
              f'{cohort:,} patients in cohort, {pos} with the outcome')
        if cohort == 0:
            print('             no patient has any event in that observation window')
        elif pos == 0:
            print('             prediction year has NO outcomes — likely right-censored;')
            print('             remove this window from config.yaml')

    print('\n' + '=' * 70)
    if all_ok:
        print('PREFLIGHT PASSED — safe to run a real training run.')
    else:
        print('PREFLIGHT FOUND PROBLEMS — fix config.yaml -> windows: before training.')
    print('=' * 70)
    return all_ok


# ===========================================================================
# Main
# ===========================================================================
def main():
    ap = argparse.ArgumentParser(
        description='Stroke prediction from STATIC features only (no TIRP patterns).')
    ap.add_argument('--check', action='store_true',
                    help='Validate the data and windows, then exit. No training.')
    ap.add_argument('--window', default=None, metavar='START-END',
                    help='Run ONE window only, e.g. --window 2018-2020 (overrides config).')
    ap.add_argument('--limit-patients', type=int, default=None, metavar='N',
                    help='Use only N patients (stratified sample) for a fast smoke test.')
    ap.add_argument('--data-dir', default=None, help='Default: ./data')
    ap.add_argument('--out-dir', default=None, help='Default: ./output')
    ap.add_argument('--config', default=None, help='Default: ./config.yaml')
    args = ap.parse_args()

    cfg = load_config(Path(args.config) if args.config else ROOT / 'config.yaml')
    data_dir = Path(args.data_dir) if args.data_dir else ROOT / 'data'
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / 'output'

    if args.window:
        try:
            a, b = args.window.split('-')
            cfg['windows'] = [{'obs_start': int(a), 'obs_end': int(b)}]
        except ValueError:
            sys.exit(f'--window must look like 2018-2020, got: {args.window}')

    if args.check:
        sys.exit(0 if preflight(cfg, data_dir) else 1)

    target_event = cfg['target_event']
    target_label = cfg.get('target_label', 'Stroke')
    seed = cfg['split']['random_state']

    plots_dir = out_dir / 'plots'
    plots_dir.mkdir(parents=True, exist_ok=True)

    print('=' * 70)
    print('STATIC-ONLY STROKE PREDICTION (no temporal-pattern features)')
    print('=' * 70)

    print('\n[1] Loading data')
    raw_df, noac_qa_df = load_raw_data(data_dir)
    if args.limit_patients:
        raw_df = subsample_patients(raw_df, target_event, args.limit_patients, seed)

    print('\n[2] Patient split (80/20, stratified, disjoint)')
    train_ids, test_ids = make_patient_split(
        raw_df, target_event, test_size=cfg['split']['test_size'], seed=seed)

    print('\n[3] Building static features')
    windows = expand_windows(cfg)
    train_dfs, test_dfs = [], []
    for w in windows:
        print(f'  --- {w["name"]} ---')
        d = build_static_features(w, raw_df, noac_qa_df, target_event, cfg['check_alive'])
        d['window_id'] = w['name']
        train_dfs.append(d[d['PatientID'].isin(train_ids)].reset_index(drop=True))
        test_dfs.append(d[d['PatientID'].isin(test_ids)].reset_index(drop=True))

    train_full = pd.concat(train_dfs, ignore_index=True)
    test_full = pd.concat(test_dfs, ignore_index=True)

    overlap = set(train_full['PatientID']) & set(test_full['PatientID'])
    assert not overlap, f'Patient leakage: {len(overlap)} patients in both train and test'

    feature_cols = sorted(STATIC_FEATURE_NAMES)
    assert len(feature_cols) == 17, f'Expected 17 static features, got {len(feature_cols)}'
    assert not any('@@Pair:' in c for c in feature_cols), 'A pattern column leaked in'
    assert target_event not in feature_cols, 'Label leaked into the feature set'
    train_full, test_full = prepare_columns(train_full, test_full, feature_cols)
    print(f'  patient disjointness OK (0 overlap)')

    if train_full['label'].sum() == 0 or test_full['label'].sum() == 0:
        sys.exit('\nERROR: no positive cases in train or test.\n'
                 'Run --check to see which windows actually have outcomes.')

    print(f'\n[4] Training (patient-level {cfg["prediction"]["n_folds"]}-fold CV, XGBoost)')
    results = run_patient_split_cv(train_full, test_full, feature_cols,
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
    save_evaluation_plot(y_test, proba, target_label, thr, plots_dir / 'evaluation.png')

    shap_res = run_shap(results['fold_models'][-1], results['fold_data'][-1]['X_train'],
                        test_full[feature_cols], feature_cols)
    mean_shap_df = shap_res['mean_shap_df']
    mean_shap_df.to_csv(out_dir / 'shap_top_features.csv', index=False)
    save_shap_plots(shap_res['shap_values_obj'], shap_res['X_test_sample'],
                    mean_shap_df, plots_dir)

    write_results_txt(out_dir / 'RESULTS.txt', cfg, windows, train_full, test_full,
                      feature_cols, cv_df, results['ensemble_auc'], results['brier'],
                      mean_shap_df, args.limit_patients)
    (out_dir / 'summary.json').write_text(json.dumps({
        'feature_set': 'static_only',
        'n_features': len(feature_cols), 'n_patterns': 0,
        'val_cv_auc': float(cv_df['val_auc'].mean()),
        'ensemble_test_auc': float(results['ensemble_auc']),
        'brier': float(results['brier']),
        'windows': [f'{w["obs_start"]}-{w["obs_end"]}->{w["pred_start"]}' for w in windows],
        'train_patients': int(train_full['PatientID'].nunique()),
        'test_patients': int(test_full['PatientID'].nunique()),
        'limit_patients': args.limit_patients,
    }, indent=2))

    print('\n' + '=' * 70)
    print(f'DONE — results in {out_dir}')
    print(f'  Ensemble Test AUC: {results["ensemble_auc"]:.4f}   Brier: {results["brier"]:.4f}')
    if args.limit_patients:
        print(f'  (SUBSAMPLED to {args.limit_patients} patients — not a final result)')
    print('  Open RESULTS.txt for the summary.')
    print('=' * 70)


if __name__ == '__main__':
    main()
