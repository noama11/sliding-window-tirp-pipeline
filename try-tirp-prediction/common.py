"""Shared window logic for the strict-temporal-separation stroke pipeline.

Imported by precheck.py, convert_and_match.py, run_discovery.py and
predict_with_patterns.py so the window plan is derived in exactly ONE place.
Standard library + PyYAML only (PyYAML optional: built-in defaults are used if
it is missing). Python 3.9 compatible.

THE TWO FACTS THIS FILE EXISTS TO ENCODE
----------------------------------------
1. A pipeline2 results folder is named `<KS>-<KE>_{YES,NO,ALL}_patterns`, and
   `KE` is EXCLUSIVE:  K = [KS-01-01, KE-01-01), so the observation years are
   KS .. KE-1 and the OUTCOME YEAR IS KE.
   (run_pipeline.py:7-8 and generate_windows() at :605-616.)

2. vdi_stroke_v2 reads {obs_start, obs_end} as INCLUSIVE:
   obs_end = <year>-12-31 and pred_start = obs_end + 1
   (vdi_stroke_v2/pipeline.py:196-199).

   => the mapping is  obs_start = KS,  obs_end = KE - 1.

   Passing `2018-2020` through unchanged would make the observation window
   swallow outcome year 2020 (leakage) AND label on 2021 instead of 2020.
"""
import os
import re
from pathlib import Path

# Roles a window can play under the cutoff.
DISCOVERY = 'DISC'
PREDICTION = 'PRED'
STRADDLE = 'strad'
CENSORED = 'cens'

ROLE_ORDER = [DISCOVERY, PREDICTION, STRADDLE, CENSORED]

DEFAULT_CFG = {
    'cutoff': 2015,
    'relaxed_prediction_start': False,
    'window': {'K': 2, 'Y': 1, 'STEP': 1, 'START_YEAR': 2010,
               'END_DATE': '2024-10-08'},
    'target_event': 'Ischemic_Stroke',
    'karmalego': {'domain_name': 'AF_KL_Stroke'},
    'discovery': {'alpha': 0.05, 'fdr_alpha': 0.05, 'use_fdr': True,
                  'min_weight': 0.001, 'top_n': 50, 'rank_column': 'abs_diff',
                  'pos_label': 'stroke', 'neg_label': 'no_stroke'},
    'matching': {'intersect_filter': True, 'min_matched': 10},
    'features': {'use_patterns': True, 'n_patterns': 50, 'rate_normalize': True},
    'split': {'test_size': 0.20, 'random_state': 42},
    'prediction': {'n_folds': 5},
    'xgb_params': {'n_estimators': 100, 'max_depth': 4, 'learning_rate': 0.05,
                   'min_child_weight': 20, 'gamma': 0.5, 'subsample': 0.8,
                   'colsample_bytree': 0.5, 'reg_alpha': 1.0, 'reg_lambda': 5.0,
                   'early_stopping_rounds': 20},
}

# The 12 comorbidity concepts, repeated here so precheck.py needs no other import.
COMORBIDITY_FEATURES = [
    'Diabetes_Mellitus', 'Ischemic_Heart_Disease', 'Congestive_Heart_Failure',
    'Cancer_diagnosis_not_close', 'Hypertension', 'Cirrhosis', 'Demented_Patient',
    'Hemodyalisis', 'Peptic_Ulcer', 'PVD', 'TIA', 'Vascular_Disease',
]


def script_dir(script_file):
    """The folder holding `script_file`, WITHOUT touching the filesystem.

    Not Path.resolve(): to canonicalise a path Windows opens the file and calls
    GetFinalPathNameByHandle, which raises WinError 5 (access denied) on the
    room's Z: share. os.path.abspath is pure string manipulation -- it still
    normalises `..`, and needs no permission on anything.
    """
    return Path(os.path.abspath(script_file)).parent


def read_ids(path, limit=None):
    """(ids, truncated) -- the `id` column, by slicing at the first comma.

    Safe because write_results() (pyengine/karmalego.py:459-471) emits unquoted
    hex patient ids in column 0. `limit` caps the rows read: these matrices are
    ~1,000 columns wide, so a full pass is hundreds of MB over the share, and a
    provenance sample does not need one.
    """
    ids, truncated = set(), False
    with open(path, encoding='utf-8') as fh:
        next(fh, None)                                          # header
        for k, line in enumerate(fh):
            if limit is not None and k >= limit:
                truncated = True
                break
            if not line:
                continue
            i = line.find(',')
            pid = (line[:i] if i >= 0 else line).strip()
            if pid:
                ids.add(pid)
    return ids, truncated


def id_shape(ids, k=200):
    """A one-line fingerprint of an id space: length range and character class.

    Two exports can both look like 'ids' and share not one value: hex patient
    keys from the Mediator and running integers from a slimmed table will never
    join, and the join silently produces an empty cohort rather than an error.
    """
    sample = list(ids)[:k]
    if not sample:
        return 'none'
    lo, hi = min(len(s) for s in sample), max(len(s) for s in sample)
    span = '%d' % lo if lo == hi else '%d-%d' % (lo, hi)
    chars = set(''.join(sample).lower())
    if chars <= set('0123456789'):
        kind = 'digits'
    elif chars <= set('0123456789abcdef'):
        kind = 'hex'
    else:
        kind = 'mixed'
    return 'len %s %s' % (span, kind)


def _deep_merge(base, user):
    """Merge user config over defaults, one level into nested dicts."""
    out = dict(base)
    for k, v in (user or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            merged = dict(out[k])
            merged.update(v)
            out[k] = merged
        else:
            out[k] = v
    return out


def load_config(path=None):
    """Read config.yaml next to this file (or `path`); fall back to defaults.

    An EXPLICITLY passed path that does not exist is a hard error: silently
    falling back would run the whole pipeline on default thresholds and a
    default cutoff without saying so. Only the implicit default may fall back.
    """
    explicit = path is not None
    path = Path(path) if path else script_dir(__file__) / 'config.yaml'
    if not path.exists():
        if explicit:
            raise SystemExit('--config %s does not exist.' % path)
        return dict(DEFAULT_CFG), 'built-in defaults (%s not found)' % path.name
    try:
        import yaml
    except ImportError:
        return dict(DEFAULT_CFG), 'built-in defaults (PyYAML not installed)'
    with open(path) as fh:
        user = yaml.safe_load(fh) or {}
    return _deep_merge(DEFAULT_CFG, user), str(path)


# ---------------------------------------------------------------------------
# The window plan
# ---------------------------------------------------------------------------
class Window(object):
    """One sliding window, named the way pipeline2 names its results folder."""

    __slots__ = ('ks', 'ke', 'role', 'reason')

    def __init__(self, ks, ke, role=None, reason=''):
        self.ks = ks
        self.ke = ke
        self.role = role
        self.reason = reason

    # --- pipeline2 side ---
    @property
    def name(self):
        """Folder stem, e.g. '2018-2020'. KE is EXCLUSIVE."""
        return '%d-%d' % (self.ks, self.ke)

    @property
    def obs_years(self):
        """Inclusive first/last observation YEAR: KS .. KE-1."""
        return (self.ks, self.ke - 1)

    @property
    def outcome_year(self):
        """The Y-window year. Equals KE, because KE is exclusive."""
        return self.ke

    # --- vdi_stroke_v2 side (the off-by-one is applied here, once) ---
    @property
    def obs_start(self):
        return self.ks

    @property
    def obs_end(self):
        return self.ke - 1

    @property
    def all_results_filename(self):
        """`all_results_window_<KS>_<KE-1>.csv` - note the -1."""
        return 'all_results_window_%d_%d.csv' % (self.obs_start, self.obs_end)

    @property
    def discovery_dirname(self):
        """`window_<KS>_<KE>` - discovery folders keep the pipeline2 naming."""
        return 'window_%d_%d' % (self.ks, self.ke)

    def leg_dir(self, results_dir, leg, prefix='', domain='AF_KL_Stroke'):
        """Path to a leg's results.csv inside the pipeline2 results tree.

        results/<KS>-<KE>_<PREFIX><LEG>_patterns/<domain>/genreic/results.csv
        ('genreic' is the .NET original's misspelling, kept deliberately.)
        """
        folder = '%s_%s%s_patterns' % (self.name, prefix, leg)
        return Path(results_dir) / folder / domain / 'genreic' / 'results.csv'

    def __repr__(self):
        return '<Window %s obs %d-%d out %d %s>' % (
            self.name, self.obs_years[0], self.obs_years[1],
            self.outcome_year, self.role or '?')


def last_complete_outcome_year(end_date):
    """Latest calendar year with COMPLETE outcome data.

    vdi_stroke_v2 (config.yaml:26-30, README.txt:120-133) requires that a
    window's prediction year not be right-censored. A partial final year is
    censored, so `2024-10-08` yields 2023.
    """
    text = str(end_date)
    m = re.match(r'^(\d{4})(?:-(\d{2})-(\d{2}))?', text)
    if not m:
        raise ValueError('unparseable END_DATE: %r' % (end_date,))
    year = int(m.group(1))
    if m.group(2) is None:
        return year
    month, day = int(m.group(2)), int(m.group(3))
    return year if (month, day) >= (12, 31) else year - 1


def generate_windows(cfg):
    """The canonical window plan - mirrors run_pipeline.py:605-616 exactly."""
    w = cfg['window']
    K, Y, step = int(w['K']), int(w['Y']), int(w['STEP'])
    end_year = int(str(w['END_DATE'])[:4])
    out = []
    ks = int(w['START_YEAR'])
    while True:
        ke = ks + K
        y_end = ke + Y
        if y_end > end_year:
            break
        out.append(Window(ks, ke))
        ks += step
    return out


def scan_results_dir(results_dir, prefix='', domain='AF_KL_Stroke'):
    """Windows actually present on disk, from the results folder names.

    Returns {'2018-2020': {'YES': True, 'NO': True, 'ALL': False}, ...}.
    A leg counts as present only if its results.csv exists and is non-empty,
    so a window still being written by the running pipeline reads as absent
    rather than as an empty feature set.
    """
    results_dir = Path(results_dir)
    found = {}
    if not results_dir.is_dir():
        return found
    pat = re.compile(r'^(\d{4})-(\d{4})_%s(YES|NO|ALL)_patterns$'
                     % re.escape(prefix))
    for entry in sorted(os.listdir(results_dir)):
        m = pat.match(entry)
        if not m:
            continue
        ks, ke, leg = int(m.group(1)), int(m.group(2)), m.group(3)
        csv_path = (results_dir / entry / domain / 'genreic' / 'results.csv')
        ok = csv_path.is_file() and csv_path.stat().st_size > 0
        found.setdefault('%d-%d' % (ks, ke), {})[leg] = ok
    return found


def assign_roles(windows, cutoff, relaxed_prediction_start=False,
                 end_date='2024-10-08'):
    """Label every window DISCOVERY / PREDICTION / STRADDLE / CENSORED.

    Strict temporal separation:
      * DISCOVERY  <=> outcome_year (KE) <  cutoff   - the whole window, its
        observation span AND its labelled outcome year, precedes the cutoff.
      * PREDICTION <=> obs_start   (KS) >= cutoff    - no observation data is
        drawn from the discovery period at all.
      * anything left over STRADDLES the cutoff and is used by neither.

    `relaxed_prediction_start` loosens the second rule to `outcome_year >=
    cutoff`, recovering the straddlers. That still leaks no LABEL (discovery
    only ever saw outcome years < cutoff) but the observation spans then
    overlap the discovery period.

    CENSORED wins over everything: a window whose outcome year is incomplete
    has no usable positives regardless of which side of the cutoff it falls on.
    """
    last_ok = last_complete_outcome_year(end_date)
    for w in windows:
        if w.outcome_year > last_ok:
            w.role = CENSORED
            w.reason = 'outcome year %d incomplete (data ends %s)' % (
                w.outcome_year, end_date)
        elif w.outcome_year < cutoff:
            w.role = DISCOVERY
            w.reason = 'outcome year %d < cutoff %d' % (w.outcome_year, cutoff)
        elif (w.obs_start >= cutoff if not relaxed_prediction_start
              else w.outcome_year >= cutoff):
            w.role = PREDICTION
            w.reason = ('obs starts %d >= cutoff %d' % (w.obs_start, cutoff)
                        if not relaxed_prediction_start
                        else 'outcome year %d >= cutoff %d' % (w.outcome_year,
                                                               cutoff))
        else:
            w.role = STRADDLE
            w.reason = 'obs %d-%d spans cutoff %d' % (
                w.obs_years[0], w.obs_years[1], cutoff)
    return windows


def window_plan(cfg, results_dir=None):
    """Full plan: generate, add any extra windows found on disk, assign roles.

    Windows present in `results_dir` but outside the generated plan are included
    (with their role assigned normally) so that a results tree produced with a
    different END_DATE - e.g. one containing `2022-2024` - is reported rather
    than silently ignored.
    """
    windows = generate_windows(cfg)
    known = set(w.name for w in windows)
    if results_dir:
        prefix = cfg.get('results_prefix', '')
        domain = cfg.get('karmalego', {}).get('domain_name', 'AF_KL_Stroke')
        for name in scan_results_dir(results_dir, prefix, domain):
            if name not in known:
                ks, ke = name.split('-')
                windows.append(Window(int(ks), int(ke)))
                known.add(name)
    windows.sort(key=lambda w: (w.ks, w.ke))
    return assign_roles(windows, int(cfg['cutoff']),
                        bool(cfg.get('relaxed_prediction_start', False)),
                        cfg['window']['END_DATE'])


def by_role(windows, role):
    return [w for w in windows if w.role == role]


def format_plan_lines(windows, indent='  '):
    """One short line per window - sized to fit in a screenshot."""
    lines = []
    for w in windows:
        lines.append('%s%-9s obs %d-%d  out %-5d %s' % (
            indent, w.name, w.obs_years[0], w.obs_years[1],
            w.outcome_year, w.role))
    return lines
