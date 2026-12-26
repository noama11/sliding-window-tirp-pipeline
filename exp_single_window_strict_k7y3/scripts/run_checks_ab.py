"""Checks A and B on the STRICT design, with ONE command. Rerun it to resume.

  python run_checks_ab.py --config config_k7y3.yaml [--trial-only] [--max-hours 8]

0 TRIAL    a small part of everything; prints a new run time estimate, then goes on
           (stops instead with --trial-only, or if the estimate is over --max-hours)
1 RAW PASS one pass over raw_events.csv -> compact arrays (labs, BP, drugs)
2 CHECK A  5-fold CV: static / + simple features / + patterns   -> RESULTS_A.txt
3 CHECK B  the months before a first stroke vs matched controls -> RESULTS_B.txt

No mining. The 30% test patients are never used: A runs on the y3dev list and its
folds; B on y3dev plus patients who died before the outcome window. Nothing dated
in the outcome window is used, except the label of the y3dev patients in A.
Everything goes to runs\\checks_ab\\ ; the two RESULTS files hold only group numbers.
"""
import argparse, csv, hashlib, io, json, os, pickle, sys, time, traceback, warnings
import numpy as np
import pandas as pd
import xgboost
import run_single_window_strict as S

warnings.filterwarnings('ignore')        # the same xgboost notes for every one of 75 fits
xgboost.set_config(verbosity=0)
P, C, HERE = S.P, S.C, os.path.dirname(os.path.abspath(__file__))
EXP = os.path.dirname(HERE)
BLOCK = 128 * 1024 * 1024
SEEDS = [42, 1, 2, 3, 4]           # 42 = the seed of the earlier runs
EPOCH = pd.Timestamp('1970-01-01')
day_of = lambda s: (pd.Timestamp(s) - EPOCH).days
DAY0 = day_of('2011-01-01')        # B looks back at most 3 years before 2014
SH = 1 << 17                       # key = patient * SH + day

# concept in raw_events.csv -> plausible range; values outside are dropped
LABS = [('HGB', 3, 25), ('HCT', 10, 75), ('RBC', 1, 9), ('PLT', 5, 1500), ('WBC', .3, 100),
        ('RDW', 8, 40), ('Creatinine', .1, 20), ('eGFR', 1, 200), ('Urea', 2, 400),
        ('ALT', 1, 5000), ('AST', 1, 5000), ('ALP', 5, 3000), ('Gamma_GT', 1, 5000),
        ('Bilirubin_Total', .05, 40), ('Blood_Glucose', 20, 1000), ('HbA1C', 3, 20),
        ('INR', .5, 15), ('PT', 5, 150), ('aPTT', 10, 200), ('TSH', .001, 150),
        ('Sodium', 100, 180), ('Potassium', 1.5, 9), ('Blood_Pressure_Systole', 60, 260),
        ('Blood_Pressure_Diastole', 30, 160), ('Heart_Rate', 25, 220), ('Weight', 30, 250)]
LAB = dict((n, i) for i, (n, _a, _b) in enumerate(LABS))
# blood thinners: units per day (None = the dose varies: one purchase counts as 90 days)
DRUGS = [('Apixaban', 2), ('Dabigatran_Etexilate', 2), ('Rivaroxaban', 1), ('Edoxaban', 1),
         ('Warfarin', None)]
BUY, UNITS, STRENGTH, AF = 100, 120, 140, 200
CODE = dict((n.lower(), i) for n, i in LAB.items())
for _i, (_n, _u) in enumerate(DRUGS):
    CODE[_n.lower()] = BUY + _i
    CODE[_n.lower() + '_kamot'] = UNITS + _i
    CODE[_n.lower() + '_chozek_hachomer'] = STRENGTH + _i
CODE['start_af_diagnosis'] = AF


class Out(object):
    dir = None

    @classmethod
    def path(cls, *a):
        return os.path.join(cls.dir, *a)


def log(msg=''):
    line = '[%s] %s' % (time.strftime('%m-%d %H:%M:%S'), msg)
    print(line, flush=True)
    with open(Out.path('progress.log'), 'a') as f:
        f.write(line + '\n')


def save(path, write):
    """Write to .tmp, then rename: a killed run never leaves half a file."""
    write(path + '.tmp')
    os.replace(path + '.tmp', path)


def save_text(path, lines):
    def w(p):
        with open(p, 'w') as f:
            f.write('\n'.join(lines) + '\n')
    save(path, w)


def dump(path, obj):
    def w(p):
        with open(p, 'wb') as f:
            pickle.dump(obj, f, protocol=4)
    save(path, w)


def load(path):
    with open(path, 'rb') as f:
        return pickle.load(f)


# ======================= 1. the pass over raw_events.csv =======================
def raw_columns(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        head = [c.strip().strip("'") for c in next(csv.reader(f))]
    want = ['PatientID', 'ConceptName', 'StartTime', 'Value']
    if any(c not in head for c in want):
        sys.exit('STOP: %s has columns %s' % (path, head))
    return head, [head.index(c) for c in want]


def read_block(path, i, block=BLOCK):
    """Whole lines that START inside block i. Blocks never overlap or lose a line."""
    with open(path, 'rb') as f:
        if i == 0:
            f.readline()
        else:
            f.seek(i * block - 1)
            f.readline()
        n = (i + 1) * block - f.tell()
        data = f.read(n) if n > 0 else b''
        return data if data.endswith(b'\n') or not data else data + f.readline()


def on_unique(values, fn):
    """Apply fn to the distinct values only, then spread the answer back."""
    codes, uniq = pd.factorize(values)
    return np.asarray(fn(pd.Series(uniq, dtype=object)))[codes]


def parse_block(data, cols, pid_index, end_day):
    """-> (pid, code, day, value) arrays of the wanted rows, and counts for the log."""
    head, idx = cols
    try:
        df = pd.read_csv(io.BytesIO(data), header=None, names=head, usecols=idx, dtype=str,
                         keep_default_na=False, encoding='latin-1')
        p, c, s, v = [df[head[j]].values for j in idx]
    except pd.errors.ParserError:
        rows = [r for r in csv.reader(io.StringIO(data.decode('latin-1'))) if len(r) >= len(head)]
        p, c, s, v = [np.array([r[j] for r in rows], dtype=object) for j in idx]
    n = len(p)
    if n == 0:
        return None, 0, {}
    code = on_unique(c, lambda u: u.str.strip().str.lower().map(CODE).fillna(-1).astype(int))
    pid = on_unique(p, lambda u: pid_index.get_indexer(u.str.strip()))
    keep = (code >= 0) & (pid >= 0)
    pid, code, s, v = pid[keep], code[keep], s[keep], v[keep]
    if not len(pid):
        return None, n, {}
    day = on_unique(np.array([x[:10] for x in s], dtype=object), lambda u: (
        pd.to_datetime(u, format='%Y-%m-%d', errors='coerce') - EPOCH).dt.days.fillna(-99999))
    val = on_unique(v, lambda u: pd.to_numeric(
        u.str.extract(r'(\d*\.?\d+)', expand=False), errors='coerce')).astype(np.float32)
    ok = (day > -99999) & (day < end_day) & ((day >= DAY0) | (code == AF))
    lo = np.full(256, -np.inf)
    hi = np.full(256, np.inf)
    for k, (_n, a, b) in enumerate(LABS):
        lo[k], hi[k] = a, b
    num = (code < BUY) | ((code >= UNITS) & (code < AF))
    with np.errstate(invalid='ignore'):
        good = ~num | ((val >= lo[code]) & (val <= hi[code]))
    stats = dict((int(k), [int((ok & (code == k)).sum()), int((ok & good & (code == k)).sum())])
                 for k in np.unique(code))
    ok &= good
    return (pid[ok].astype(np.int32), code[ok].astype(np.uint8), day[ok].astype(np.int32),
            np.where(num, val, 0)[ok].astype(np.float32)), n, stats


def raw_pass(path, pids, end_day):
    """Every block becomes one small file, so a killed pass continues where it was."""
    size = os.path.getsize(path)
    n = (size + BLOCK - 1) // BLOCK
    key = '%d|%d|%d|%s|%s' % (size, BLOCK, end_day, S.id_digest(pids), sorted(CODE.items()))
    d = Out.path('raw_' + hashlib.sha256((key + repr(LABS)).encode()).hexdigest()[:8])
    os.makedirs(d, exist_ok=True)
    index, cols, t0, did, rows, stats = pd.Index(pids), raw_columns(path), time.time(), 0, 0, {}
    for i in range(n):
        f = os.path.join(d, 'part_%04d.pkl' % i)
        if not os.path.exists(f):
            dump(f, parse_block(read_block(path, i), cols, index, end_day))
            did += 1
            if did in (1, 5) or did % 20 == 0:
                log('  raw pass %d/%d, %.0f min left' % (
                    i + 1, n, (time.time() - t0) / did * (n - i - 1) / 60))
    parts = []
    for i in range(n):
        part, k, st = load(os.path.join(d, 'part_%04d.pkl' % i))
        rows += k
        if part:
            parts.append(part)
        for c, (a, b) in st.items():
            old = stats.get(c, [0, 0])
            stats[c] = [old[0] + a, old[1] + b]
    return Events(parts), rows, stats


class Events(object):
    """Per code: sorted keys (patient, day), values, running sums."""

    def __init__(self, parts):
        cat = [np.concatenate([p[j] for p in parts]) if parts else np.zeros(0, np.int64)
               for j in range(4)]
        self.by = {}
        for c in np.unique(cat[1]):
            m = cat[1] == c
            key, val = cat[0][m].astype(np.int64) * SH + cat[2][m], cat[3][m]
            o = np.lexsort((val, key))
            key, val = key[o], val[o]
            first = np.ones(len(key), bool)          # drop exact duplicate rows
            first[1:] = (key[1:] != key[:-1]) | (val[1:] != val[:-1])
            key, val = key[first], val[first]
            self.by[int(c)] = (key, val, np.concatenate([[0.0], np.cumsum(val, dtype=float)]))

    def window(self, code, pid, lo, hi):
        """count, mean, last value of one concept in days [lo, hi) for each patient."""
        n = len(pid)
        if code not in self.by:
            return np.zeros(n), np.full(n, np.nan), np.full(n, np.nan)
        key, val, cum = self.by[code]
        base = pid.astype(np.int64) * SH
        a = np.searchsorted(key, base + np.maximum(lo, 0))
        b = np.searchsorted(key, base + np.maximum(hi, 0))
        k = b - a
        with np.errstate(invalid='ignore', divide='ignore'):
            mean = np.where(k > 0, (cum[b] - cum[a]) / k, np.nan)
        last = np.where(k > 0, val[np.maximum(b - 1, 0)], np.nan)
        return k.astype(float), mean, last

    def first_day(self, code, n):
        out = np.full(n, np.nan)
        if code in self.by:
            key = self.by[code][0]
            p, i = np.unique(key // SH, return_index=True)
            out[p] = key[i] % SH
        return out

    def purchases(self):
        """{patient: [(day, drug, strength, days of supply)]}, sorted by day."""
        got = {}
        for i, (_n, per) in enumerate(DRUGS):
            for base in (BUY, UNITS, STRENGTH):
                key, val, _c = self.by.get(base + i, (np.zeros(0, np.int64), [], None))
                for k, v in zip(key.tolist(), list(val)):
                    r = got.setdefault((k // SH, k % SH, i), [0.0, np.nan])
                    if base == UNITS:
                        r[0] += v
                    elif base == STRENGTH:
                        r[1] = v if np.isnan(r[1]) else max(r[1], v)
        out = {}
        for (p, d, i) in sorted(got):
            u, st = got[(p, d, i)]
            per = DRUGS[i][1]
            days = 90 if per is None else (min(max(u / per, 7), 180) if u else 30)
            out.setdefault(p, []).append((d, i, st, days))
        return out


def gaps_of(buys):
    """Uncovered [start, end) stretches after the first purchase. Early refills add up,
    to at most 90 days of stock; a change of drug starts a new stock."""
    gaps, end, drug = [], None, None
    for d, i, _s, n in buys:
        if end is not None and d > end:
            gaps.append((end, d))
        end = min(max(end, d) + n, d + n + 90) if (end is not None and i == drug) else d + n
        drug = i
    gaps.append((end, 10 ** 6))
    return gaps


# ======================= 2. CHECK A =======================
def static_frame(window, cfg, raw_df, noac_df, ids):
    """Same static features, label and CHA2DS2-VASc as run_single_window_strict.py,
    for `ids` only. All of them were already checked alive at the outcome start."""
    raw = raw_df[raw_df['PatientID'].isin(ids)]
    noac = noac_df[noac_df['PatientID'].isin(ids)]
    ev = raw[raw['ConceptName'] == cfg.get('target_event', 'Ischemic_Stroke')]
    d = P.build_features(window, raw, noac, cfg.get('target_event', 'Ischemic_Stroke'), True,
                         pattern_df=pd.DataFrame({'PatientID': sorted(ids)}),
                         cohort_from_matrix=True)
    d, _y = S.relabel_outcome(d, ev, window)
    before = ev[ev['StartTime'] < window.pred_start_ts]
    inside = before[before['StartTime'] >= window.obs_start_ts]
    prior = d['PatientID'].isin(set(inside['PatientID']))
    d['Prior_Ischemic_Stroke'] = prior.astype(int).values
    d['CHADS'] = P.compute_chadsvasc(d, 2, prior)[0].values
    days = before.assign(d=(before['StartTime'] - EPOCH).dt.days).groupby('PatientID')['d']
    d['s_stroke_days'] = d['PatientID'].map(days.nunique()).fillna(0).astype(float)
    d['s_stroke_since'] = day_of(window.pred_start_ts) - d['PatientID'].map(days.max())
    d['CHADS_FULL'] = P.compute_chadsvasc(d, 2, d['s_stroke_days'] > 0)[0].values
    return d


def simple_features(d, ev, buys, pid_index, t0, t1):
    """last / mean / count of labs and BP over the observation years, and drug supply."""
    pid = pid_index.get_indexer(d['PatientID'])
    n = len(d)
    lo, hi, new = np.full(n, t0), np.full(n, t1), {}
    for name, c in LAB.items():
        k, mean, last = ev.window(c, pid, lo, hi)
        new['s_%s_n' % name], new['s_%s_mean' % name], new['s_%s_last' % name] = k, mean, last
    f = np.zeros((n, 5))
    for r, p in enumerate(pid):
        b = [x for x in buys.get(p, []) if t0 <= x[0] < t1]
        f[r] = [sum(x[1] < 4 for x in b), sum(x[1] == 4 for x in b), np.nan, 0, 0]
        if b:
            g = [(max(a, t1 - 365), min(z, t1)) for a, z in gaps_of(b)]
            start = max(b[0][0], t1 - 365)
            f[r, 2] = t1 - b[-1][0]
            f[r, 3] = (t1 - start - sum(max(z - a, 0) for a, z in g)) / 365.0
            f[r, 4] = sum(min(z, t1) - a >= 30 for a, z in gaps_of(b))
    for j, c in enumerate(('noac_buys', 'warfarin_buys', 'oac_since', 'oac_cover_year', 'oac_gaps')):
        new['s_' + c] = f[:, j]
    return pd.concat([d.reset_index(drop=True), pd.DataFrame(new)], axis=1)


def count_lines(path, max_lines=None, keep=None):
    """Stream a wide results.csv: column sums, or the `keep` columns of each patient.
    Never holds the whole matrix (the per-fold legs are very wide)."""
    names = S.read_header(path)[1:]
    total, ids, rows, seen, t0 = np.zeros(len(names)), [], [], 0, time.time()
    with open(path, encoding='utf-8-sig') as f:
        f.readline()
        for line in f:
            pid, _c, rest = line.partition(',')
            x = np.fromstring(rest, sep=',')
            if len(x) != len(names):                  # an empty cell: slower, but safe
                x = np.array([float(z) if z.strip() else 0.0 for z in rest.split(',')])
            if len(x) != len(names):
                sys.exit('STOP: a row of %s has %d of %d columns' % (path, len(x), len(names)))
            ids.append(pid.strip())
            if keep is None:
                total += x
            else:
                rows.append(x[keep])
            seen += len(line)
            if max_lines and len(ids) >= max_lines:
                break
    return names, ids, total if keep is None else np.array(rows), (time.time() - t0) / max(seen, 1)


def fold_patterns(R, i, tr_ids, avail, max_lines=None):
    """The same leak guard, test and top-50 as the strict run, on this fold's own legs."""
    tag, sums, secs = S.tag_for('fold%d' % i, R.window.y), {}, []
    for leg in ('YES', 'NO'):
        p = str(S.tagged_leg(R.mining, R.window, leg, tag, R.cfg))
        with open(os.path.join(os.path.dirname(p), 'subset_manifest.json')) as f:
            man = json.load(f)
        if man.get('listed_sha256') != S.id_digest(tr_ids) or int(man['y_years']) != R.window.y:
            sys.exit('STOP (leak guard): %s %s was mined on another patient list' % (tag, leg))
        names, ids, tot, sec = count_lines(p, max_lines)
        if set(ids) - set(tr_ids):
            sys.exit('STOP (leak guard): %s %s holds a patient outside its list' % (tag, leg))
        sums[leg], secs = (names, ids, tot), secs + [sec]
    vocab = sorted(set(sums['YES'][0]) | set(sums['NO'][0]))
    frames = []
    for leg in ('YES', 'NO'):                         # one summed row = same statistics
        names, ids, tot = sums[leg]
        s = pd.Series(tot, index=names).reindex(vocab).fillna(0).astype(np.int64)
        f = pd.DataFrame([s.values], columns=vocab)
        f.insert(0, 'PatientID', ids[0])
        frames.append(f)
    frozen, _st = S.discover(frames[0], frames[1], vocab, tr_ids, R.cfg, quiet=True)
    kept = S.reconcile(frozen, avail, R.cfg)[0]['pattern'].astype(str).tolist()
    if len(kept) < R.min_matched:
        sys.exit('STOP: fold %d kept only %d patterns' % (i, len(kept)))
    return kept, max(secs)


def fast_auc(y, s):
    r = pd.Series(s).rank().values
    n1 = y.sum()
    return (r[y == 1].sum() - n1 * (n1 + 1) / 2.0) / (n1 * (len(y) - n1))


def compare(o, a, b, iters=1000):
    """b - a: mean of the per-fold AUC differences; bootstrap over patients in a fold."""
    rng = np.random.RandomState(42)
    g = [(x['label'].values, x[a].values, x[b].values) for _f, x in o.groupby('fold')]
    delta = lambda t: fast_auc(t[0], t[2]) - fast_auc(t[0], t[1])
    each = [delta(t) for t in g]
    boot = []
    for _ in range(iters):
        z = []
        for t in g:
            i = rng.randint(0, len(t[0]), len(t[0]))
            z.append(delta([x[i] for x in t]))
        boot.append(np.mean(z))
    lo, hi = np.percentile(boot, [2.5, 97.5])
    word = 'BETTER' if lo > 0 else ('WORSE' if hi < 0 else 'NO PROVEN DIFFERENCE')
    return '%+.4f  95%% CI [%+.4f, %+.4f]  better in %d/%d folds  %s' % (
        np.mean(each), lo, hi, sum(e > 0 for e in each), len(each), word)


def mean_auc(o, c):
    v = [fast_auc(x['label'].values, x[c].values) for _f, x in o.groupby('fold')]
    return '%.4f +/- %.4f' % (np.mean(v), np.std(v, ddof=1))


def check_a(R, d, seeds, trial=False):
    """Three models on the same patients and folds. Each finished model is saved."""
    fill = [c for c in P.STATIC_FEATURE_NAMES if c not in ('Age', 'Sex', 'NOAC_Quality_Score')]
    d[fill] = d[fill].fillna(0)
    static = [c for c in list(P.STATIC_FEATURE_NAMES) + ['Prior_Ischemic_Stroke']
              if d[c].nunique() > 1]
    simple = [c for c in d.columns if c.startswith('s_') and d[c].nunique() > 1]
    params, timing, picks = dict(R.cfg['xgb_params']), {}, {}
    header = S.read_header(R.all_path)[1:]
    if not trial and os.path.exists(R.cache('fold_patterns')):
        picks = load(R.cache('fold_patterns'))
    t = time.time()
    for i, (tr, _vl) in enumerate(R.folds, 1):
        if i in picks or (trial and i > 1):
            continue
        picks[i], sec = fold_patterns(R, i, tr, header, 150 if trial else None)
        timing['leg_sec_per_byte'] = sec
        if not trial:
            dump(R.cache('fold_patterns'), picks)
            log('  A: patterns of fold %d/%d ready (%.1f min)' % (i, len(R.folds),
                                                                 (time.time() - t) / 60))
    use = sorted(set(sum(picks.values(), [])))
    names, ids, m, timing['all_sec_per_byte'] = count_lines(
        R.all_path, 3000 if trial else None, [header.index(c) for c in use])
    m = pd.DataFrame(m, columns=use, dtype=np.int32)
    d = d.merge(m.assign(PatientID=ids), on='PatientID', how='left')
    if not trial and d[use].isna().any().any():
        sys.exit('STOP: a development patient has no row in the ALL matrix')
    d[use] = d[use].fillna(0)
    models = [('static', static, False), ('simple', static + simple, False),
              ('patterns', static + simple, True)]
    fold = np.zeros(len(d), int)
    for i, (_tr, vl) in enumerate(R.folds, 1):
        fold[d['PatientID'].isin(vl).values] = i
    assert (fold > 0).all(), 'a patient is in no validation fold'
    o, gain, t = d[['PatientID', 'label', 's_stroke_days', 'CHADS', 'CHADS_FULL']].copy(), {}, time.time()
    o['fold'] = fold
    for name, base, pat in models:
        if not trial and os.path.exists(R.cache(name)):
            preds, gain[name] = load(R.cache(name))
            log('  A: model "%s" SKIP, already done' % name)
        else:
            preds, g = {}, {}
            for s in seeds:
                preds[s] = np.zeros(len(d))
                for i in range(1, len(R.folds) + 1):
                    cols = base + (picks.get(i, picks[1]) if pat else [])
                    tr, vl = d[fold != i], d[fold == i]
                    if trial and (tr['label'].sum() < 4 or vl['label'].nunique() < 2):
                        continue
                    fit = S.fit_model(tr, cols, params, s, quiet=True)
                    preds[s][fold == i] = fit.predict_proba(vl[cols])[:, 1]
                    for c, z in zip(cols, fit.feature_importances_):
                        g[c] = g.get(c, 0) + float(z) / len(R.folds) / len(seeds)
            gain[name] = g
            if not trial:
                dump(R.cache(name), (preds, g))
                log('  A: model "%s" done' % name)
        o[name] = np.mean([preds[s] for s in seeds], axis=0)
        o[name + '_42'] = preds[42]
    timing['fit'] = time.time() - t
    if trial:
        return timing
    save(Out.path('oof_A.csv'), lambda p: o.to_csv(p, index=False))
    report_a(R, o, gain, picks, len(static), len(simple))


def report_a(R, o, gain, picks, n_static, n_simple):
    none = o[o['s_stroke_days'] == 0]
    out = ['CHECK A - cross-validation on the %s development patients (%s strokes)' % (
        '{:,}'.format(len(o)), '{:,}'.format(int(o['label'].sum()))),
        'The test set was NOT opened. Mean of %d model seeds, 5 folds.' % len(SEEDS), '',
        'AUC                                    all patients        no earlier stroke (%s, %s strokes)'
        % ('{:,}'.format(len(none)), '{:,}'.format(int(none['label'].sum())))]
    rows = [('CHADS', 'CHA2DS2-VASc, as before'), ('CHADS_FULL', 'CHA2DS2-VASc, full stroke history'),
            ('static', '1 static (%d features)' % n_static),
            ('simple', '2 static + simple (%d)' % (n_static + n_simple)),
            ('patterns', '3 static + simple + 50 patterns')]
    c = o.dropna(subset=['CHADS'])
    for col, label in rows:
        a, b = (c, c[c['s_stroke_days'] == 0]) if col.startswith('CHADS') else (o, none)
        out.append('%-37s  %s   %s' % (label, mean_auc(a, col), mean_auc(b, col)))
    for title, x in (('ALL PATIENTS', o), ('NO EARLIER STROKE', none)):
        out += ['', title, '  simple features (2 - 1): ' + compare(x, 'static', 'simple'),
                '  patterns (3 - 2):        ' + compare(x, 'simple', 'patterns')]
    out += ['', 'SANITY (against the earlier strict run)']
    for name in R.old_outputs:
        f = os.path.join(EXP, 'output', name, 'dev_oof_predictions.csv')
        if os.path.exists(f):
            old = pd.read_csv(f, dtype={'PatientID': str}).merge(o, on='PatientID')
            same = len(old) == len(o) and (old['label_x'] == old['label_y']).all()
            diff = float((old['proba'] - old['static_42']).abs().max())
            out.append('  static model, seed 42, vs output\\%s: same patients and labels %s, '
                       'largest difference %.6f' % (name, 'YES' if same else 'NO', diff))
            break
    else:
        out.append('  no earlier static dev_oof_predictions.csv found')
    for name in R.old_outputs:
        f = os.path.join(EXP, 'output', name.replace('_static', ''), 'fold_pattern_stability.csv')
        if os.path.exists(f):
            old = pd.read_csv(f).set_index('pattern')['folds_selected'].to_dict()
            new = {}
            for x in sum(picks.values(), []):
                new[x] = new.get(x, 0) + 1
            out.append('  patterns chosen per fold same as before: %s' % (
                'YES' if new == {k: int(v) for k, v in old.items()} else 'NO'))
            break
    out += ['', 'TOP 15 FEATURES OF MODEL 3 (share of gain)']
    for k, v in sorted(gain['patterns'].items(), key=lambda z: -z[1])[:15]:
        out.append('  %5.1f%%  %s' % (100 * v, k[2:] if k.startswith('s_') else k[:90]))
    save_text(Out.path('RESULTS_A.txt'), out)
    print('\n'.join(out))
    log('CHECK A SAVED -> %s' % Out.path('RESULTS_A.txt'))


# ======================= 3. CHECK B =======================
WINDOWS = [('0-3 m', 7, 90), ('3-6 m', 90, 180), ('6-12 m', 180, 365)]   # days before


def signals(ev, buys, pid, t, w1, w2):
    """{signal: 1 / 0 / nan (cannot be judged)} in days [t-w2, t-w1)."""
    lo, hi = t - w2, t - w1
    w = lambda c: ev.window(LAB[c], pid, lo, hi)
    ref = lambda c: ev.window(LAB[c], pid, lo - 365, lo)
    flag = lambda test, *need: np.where(np.all([~np.isnan(x) for x in need], axis=0), test, np.nan)
    out = {}
    with np.errstate(invalid='ignore'):
        n = len(pid)
        gap, swap, lower, warf = [np.full(n, np.nan) for _ in range(4)]
        for r in range(n):
            b = buys.get(pid[r], [])
            old = [x for x in b if lo[r] - 365 <= x[0] < lo[r]]
            if not old:
                continue
            now = [x for x in b if lo[r] <= x[0] < hi[r]]
            g = gaps_of([x for x in b if x[0] < hi[r]])
            gap[r] = max(min(z, hi[r]) - max(a, lo[r]) for a, z in g) >= 30
            warf[r] = old[-1][1] == 4
            if now:
                seq = [old[-1]] + now
                swap[r] = any(x[1] != y[1] for x, y in zip(seq, seq[1:]))
                pair = [(x[2], y[2]) for x, y in zip(seq, seq[1:]) if x[1] == y[1] != 4]
                if pair:
                    lower[r] = any(y < x for x, y in pair)
        out['blood thinner: 30+ days without supply'] = gap
        out['blood thinner: changed drug'] = swap
        out['NOAC: lower dose than before'] = lower
        inr = w('INR')[1]
        out['warfarin user: mean INR below 2'] = np.where(warf == 1, flag(inr < 2, inr), np.nan)
        h, h0, e, e0 = w('HGB')[1], ref('HGB')[1], w('eGFR')[1], ref('eGFR')[1]
        s, s0, k, k0 = (w('Blood_Pressure_Systole')[1], ref('Blood_Pressure_Systole')[1],
                        w('Weight')[1], ref('Weight')[1])
        g, a, hr, wb = w('Blood_Glucose')[1], w('HbA1C')[1], w('Heart_Rate')[1], w('WBC')[1]
        out['hemoglobin fell by 1.5+'] = flag(h0 - h >= 1.5, h, h0)
        out['eGFR fell by 20%+'] = flag(e <= .8 * e0, e, e0)
        out['systolic BP: mean 140+'] = flag(s >= 140, s)
        out['systolic BP rose by 15+'] = flag(s - s0 >= 15, s, s0)
        out['glucose: mean 180+'] = flag(g >= 180, g)
        out['HbA1c: mean 8+'] = flag(a >= 8, a)
        out['heart rate: mean 100+'] = flag(hr >= 100, hr)
        out['white cells: mean 11+'] = flag(wb >= 11, wb)
        out['weight fell by 5%+'] = flag(k <= .95 * k0, k, k0)
        now, was = [sum(f(c)[0] for c in ('HGB', 'Creatinine', 'Blood_Pressure_Systole'))
                    for f in (w, ref)]
        out['tests: twice the usual rate'] = np.where(
            was > 0, now >= 2 * was * (w2 - w1) / 365.0, np.nan)
    return out


def match(birth, sex, af, death, stroke, ok, days, m=3, seed=42):
    """Up to m controls per case: same sex, birth year +/-2, AF year +/-2, alive and
    without a stroke on the case's stroke date, AF for a year before it."""
    rng, pool = np.random.RandomState(seed), {}
    use_af = np.isfinite(af).any()
    afy = np.where(np.isfinite(af), af // 365.25, -1) if use_af else np.zeros(len(af))
    early = (lambda i, t: af[i] <= t - 365) if use_af else (lambda i, t: np.ones(len(i), bool))
    for i in np.flatnonzero(ok & np.isfinite(birth) & np.isfinite(sex)):
        pool.setdefault((sex[i], birth[i], afy[i]), []).append(i)
    pool = dict((k, np.array(v)) for k, v in pool.items())
    ids, sets, case, when = [], [], [], []
    cases = [i for i in np.flatnonzero(ok & (stroke >= days[0]) & (stroke < days[1]))
             if np.isfinite(birth[i]) and np.isfinite(sex[i])
             and early(np.array([i]), stroke[i])[0]]
    for i in cases:
        t = stroke[i]
        c = [pool[k] for k in ((sex[i], birth[i] + a, afy[i] + b) for a in range(-2, 3)
                               for b in (range(-2, 3) if use_af else (0,))) if k in pool]
        c = np.concatenate(c)
        c = c[(c != i) & ~(death[c] <= t) & ~(stroke[c] <= t) & early(c, t)]
        if len(c):
            c = rng.choice(c, min(m, len(c)), replace=False)
            for j, is_case in [(i, 1)] + [(x, 0) for x in c]:
                ids.append(j), sets.append(i), case.append(is_case), when.append(int(t))
    return (np.array(ids, int), np.array(sets, int), np.array(case, int), np.array(when, int),
            len(cases), use_af)


def matched_or(x, sets, case):
    """Mantel-Haenszel odds ratio over matched sets, Robins-Breslow-Greenland CI."""
    from scipy.stats import norm
    d = pd.DataFrame({'s': sets, 'k': case, 'x': x}).dropna()
    a = d[d['k'] == 1].groupby('s')['x'].sum()
    g = d[d['k'] == 0].groupby('s')['x'].agg(['sum', 'count']).reindex(a.index).dropna()
    a = a.reindex(g.index).values
    c, n0 = g['sum'].values, g['count'].values
    b, e, n = 1 - a, n0 - c, n0 + 1.0
    r, s, p, q = a * e / n, b * c / n, (a + e) / n, (b + c) / n
    res = {'sets': len(a), 'case_n': int(a.sum()),
           'case_pct': 100 * a.mean() if len(a) else np.nan,
           'ctrl_pct': 100 * np.mean(c / n0) if len(a) else np.nan,
           'or': np.nan, 'lo': np.nan, 'hi': np.nan, 'p': np.nan}
    var = ((a + c) * (b + e) / n ** 2).sum()         # score test: also valid when the OR is infinite
    if len(a) and var > 0:
        res['p'] = 2 * norm.sf(abs((a - (a + c) / n).sum()) / np.sqrt(var))
        res['or'] = r.sum() / s.sum() if s.sum() > 0 else np.inf
    if len(a) and r.sum() > 0 and s.sum() > 0:
        R, Q = r.sum(), s.sum()
        se = np.sqrt((p * r).sum() / (2 * R * R) + (p * s + q * r).sum() / (2 * R * Q)
                     + (q * s).sum() / (2 * Q * Q))
        z = np.log(R / Q)
        res.update({'lo': np.exp(z - 1.96 * se), 'hi': np.exp(z + 1.96 * se)})
    return res


def change(now, was, sets, case):
    """(case now - a year earlier) - (controls now - a year earlier), in points."""
    d = pd.DataFrame({'s': sets, 'k': case, 'x': now - was}).dropna()
    g = d.groupby(['s', 'k'])['x'].mean().unstack()
    if g.shape[1] < 2:
        return np.nan, np.nan, np.nan
    v = 100 * (g[1] - g[0]).dropna()
    se = v.std(ddof=1) / np.sqrt(max(len(v), 1))
    return v.mean(), v.mean() - 1.96 * se, v.mean() + 1.96 * se


def check_b(R, ev, buys, who, trial=False):
    ids, sets, case, t, n_all, use_af = match(
        who['birth'], who['sex'], ev.first_day(AF, len(who['birth'])), who['death'],
        who['stroke'], who['ok'], (day_of('2014-01-01'), R.t1))
    if not trial and not len(ids):
        sys.exit('STOP: no matched stroke cases found')
    rows = []
    for name, w1, w2 in WINDOWS if len(ids) else []:
        now, was = signals(ev, buys, ids, t, w1, w2), signals(ev, buys, ids, t - 365, w1, w2)
        for s in now:
            r = matched_or(now[s], sets, case)
            r.update(signal=s, months=name)
            for k, v in (('case_year_ago', 1), ('ctrl_year_ago', 0)):
                x = was[s][case == v]
                r[k] = 100 * np.nanmean(x) if (~np.isnan(x)).any() else np.nan
            r['change'], r['ch_lo'], r['ch_hi'] = change(now[s], was[s], sets, case)
            rows.append(r)
    if trial:
        return
    d = pd.DataFrame(rows)
    p = d['p'].fillna(1).values
    o = np.argsort(p)
    q = np.minimum.accumulate((p[o] * len(p) / np.arange(1, len(p) + 1))[::-1])[::-1]
    d.loc[d.index[o], 'q'] = np.minimum(q, 1)
    real = (d['q'] < .05) & (d['case_n'] >= 30)
    timed = (((d['or'] > 1) & (d['ch_lo'] > 0)) | ((d['or'] < 1) & (d['ch_hi'] < 0)))
    d['verdict'] = np.where(real & timed, 'TIMING', np.where(real, 'always different', '-'))
    keep = ['signal', 'months', 'sets', 'case_n', 'case_pct', 'ctrl_pct', 'or', 'lo', 'hi', 'p', 'q',
            'case_year_ago', 'ctrl_year_ago', 'change', 'ch_lo', 'ch_hi', 'verdict']
    small = d['case_n'] < 10                       # group numbers only, no tiny cells
    d.loc[small, ['case_n', 'case_pct', 'ctrl_pct', 'or', 'lo', 'hi', 'p', 'q', 'case_year_ago',
                  'ctrl_year_ago', 'change', 'ch_lo', 'ch_hi']] = np.nan
    d.loc[small, 'verdict'] = 'too few'
    save(Out.path('B_signals.csv'), lambda f: d[keep].round(4).to_csv(f, index=False))
    out = ['CHECK B - what is different in the months before a FIRST recorded stroke',
           '%s first strokes 2014-2019, %s matched, %s controls (same sex, age +/-2%s).' % (
               '{:,}'.format(n_all), '{:,}'.format(int(case.sum())),
               '{:,}'.format(int((1 - case).sum())), ', AF year +/-2' if use_af else
               '; NO AF DATE FOUND, not matched on it'),
           'No test patients. The last 7 days before the stroke are not used.', '',
           '%-39s %-6s %6s %6s %5s %-13s %7s  %s' % (
               'signal', 'months', 'case%', 'ctrl%', 'OR', '95% CI', 'change', 'verdict')]
    for s, g in d.groupby('signal', sort=False):
        for _i, r in g.iterrows():
            out.append('%-39s %-6s ' % (s, r['months']) + (
                'too few cases' if r['verdict'] == 'too few' else '%6.1f %6.1f %5.2f %-13s %+7.1f  %s' % (
                    r['case_pct'], r['ctrl_pct'], r['or'], '[%.2f, %.2f]' % (r['lo'], r['hi']) if r['lo'] > 0 else 'no upper end',
                    r['change'], r['verdict'])))
    out += ['', 'OR: odds of the signal before a stroke vs matched controls at the same date.',
            'change: how much more the cases changed from one year earlier than the controls did,',
            '  in percentage points.',
            'TIMING = OR significant (FDR 5%) AND the change too: something happens before the stroke.',
            'always different = OR significant, but no more than a year earlier: a risk factor.',
            'A signal in 0-3 m only can also be a stroke that was recorded late.',
            '', 'TIMING signals: %d of %d' % ((d['verdict'] == 'TIMING').sum(), len(d))]
    save_text(Out.path('RESULTS_B.txt'), out)
    print('\n'.join(out))
    log('CHECK B SAVED -> %s' % Out.path('RESULTS_B.txt'))


# ======================= 0. set-up, trial, main =======================
class Run(object):
    def __init__(self, cfg_path):
        self.cfg, _src = C.load_config(cfg_path)
        r, sw = self.cfg['run_all'], self.cfg['single_window']
        self.window = S.SingleWindow(int(sw['start_year']), int(sw['k']), int(sw['y']))
        self.t1 = day_of(self.window.pred_start_ts)
        p = lambda *a: os.path.abspath(os.path.join(EXP, *a))
        self.mining, self.static = p(r['mining_dir']), p(r['static_data_dir'])
        self.raw = p('..', r['raw_data_dir'], 'raw_events.csv')
        self.min_matched = int(self.cfg['matching']['min_matched'])
        self.all_path = str(S.leg_path(self.mining, self.window, 'ALL', self.cfg))
        self.old_outputs = [r['name'] + '_static', 'strict_k7y3_static']
        name = 'splits_%s_y%d' % (self.window.name, self.window.y)
        dirs = [os.path.join(self.mining, name), p('runs', r['name'], 'splits')]
        self.splits = next((x for x in dirs if os.path.exists(os.path.join(x, self.tag('dev') + '.txt'))), None)
        missing = [x for x in (self.raw, self.static, self.all_path) if not os.path.exists(x)]
        missing += [] if self.splits else ['patient lists in ' + ' or '.join(dirs)]
        self.legs = [str(S.tagged_leg(self.mining, self.window, leg, self.tag('fold%d' % i), self.cfg))
                     for i in range(1, 6) for leg in ('YES', 'NO')]
        missing += [x for x in self.legs if not os.path.exists(x)]
        if missing:
            sys.exit('STOP: missing\n  ' + '\n  '.join(missing))
        self.dev = self.ids('dev')
        self.folds = []
        for i in range(1, 6):
            tr = self.ids('fold%d' % i)
            assert tr < self.dev, 'fold %d is not part of the dev list' % i
            self.folds.append((tr, self.dev - tr))
        assert sum(len(v) for _t, v in self.folds) == len(self.dev), 'the folds overlap'
        with open(os.path.abspath(__file__), 'rb') as f:
            self.ver = hashlib.sha256(f.read() + S.id_digest(self.dev).encode()).hexdigest()[:8]

    def tag(self, name):
        return S.tag_for(name, self.window.y)

    def ids(self, name):
        with open(os.path.join(self.splits, self.tag(name) + '.txt')) as f:
            return set(x.strip() for x in f if x.strip())

    def cache(self, name):
        return Out.path('state', '%s_%s.pkl' % (name, self.ver))


def people(R, raw_df):
    """The patients of B: y3dev + those who died before the outcome window (never test)."""
    with open(R.all_path, encoding='utf-8-sig') as f:
        f.readline()
        matrix = set(line.split(',', 1)[0].strip() for line in f)
    raw = raw_df[raw_df['PatientID'].isin(matrix)]
    day = lambda c: (raw[raw['ConceptName'] == c].groupby('PatientID')['StartTime'].min() - EPOCH).dt.days
    death = day(P.DEATH_CONCEPT)
    dead = sorted(set(death[death < R.t1].index) - R.dev)
    # 70%, like the survivors in y3dev: taking all of them would over-weight the dying
    dead = set(np.random.RandomState(42).permutation(dead)[:int(round(.7 * len(dead)))])
    pids = sorted(R.dev | dead)
    log('patients: %d in the ALL matrix, %d development, %d died before %d (70%%), %d left out' % (
        len(matrix), len(R.dev), len(dead), R.window.pred_first_year, len(matrix) - len(pids)))
    num = lambda c: pd.to_numeric(raw[raw['ConceptName'] == c].groupby('PatientID')['Value'].last(),
                                  errors='coerce').reindex(pids).values.astype(float)
    stroke = day(R.cfg.get('target_event', 'Ischemic_Stroke')).reindex(pids).values.astype(float)
    stroke[stroke >= R.t1] = np.nan                # outcome-window strokes stay unseen
    return pids, {'birth': num('Birth_Year'), 'sex': num('sex'), 'stroke': stroke,
                  'death': death.reindex(pids).values.astype(float), 'ok': np.ones(len(pids), bool)}


def trial(R, raw_df, noac_df, pids, who, load_min):
    """Run a small piece of every step and scale the times up."""
    log('TRIAL: a small part of every step')
    size, small = os.path.getsize(R.raw), min(4 * 1024 * 1024, os.path.getsize(R.raw))
    index, cols, parts, stats, t = pd.Index(pids), raw_columns(R.raw), [], {}, time.time()
    last = (size - 1) // small
    where = sorted(set(int(x) for x in np.linspace(0, max(last - 1, 0), 24)))   # spread over the file
    done = 0
    for i in where:
        data = read_block(R.raw, i, small)
        done += len(data)
        part, _n, st = parse_block(data, cols, index, R.t1)
        parts += [part] if part else []
        for c, (a, b) in st.items():
            stats[c] = [stats.get(c, [0, 0])[0] + a, stats.get(c, [0, 0])[1] + b]
    est = [('raw pass', (time.time() - t) * size / max(done, 1) * 1.15)]
    found = [n for n, c in LAB.items() if stats.get(c, [0, 0])[1]]
    if not found:
        sys.exit('STOP: none of the %d labs found in the trial part of raw_events.csv' % len(LAB))
    ev = Events(parts)
    seen = sorted(R.dev & set(np.array(pids)[np.unique(np.concatenate([p[0] for p in parts]))]))
    rest = sorted(R.dev - set(seen))
    ids = set((seen + np.random.RandomState(0).permutation(rest).tolist())[:2000])
    t = time.time()
    d = static_frame(R.window, R.cfg, raw_df, noac_df, ids)
    buys = ev.purchases()
    d = simple_features(d, ev, buys, index, day_of(R.window.obs_start_ts), R.t1)
    est.append(('A: features', (time.time() - t) * len(R.dev) / len(ids)))
    a = check_a(R, d, [42], trial=True)
    legs = sum(os.path.getsize(x) for x in R.legs)
    est.append(('A: patterns', legs * a['leg_sec_per_byte'] * 1.2
                + os.path.getsize(R.all_path) * a['all_sec_per_byte'] + 60))
    est.append(('A: models', a['fit'] * len(SEEDS) * len(R.dev) / len(ids) + 60))
    t = time.time()
    check_b(R, ev, buys, who, trial=True)
    est.append(('B', (time.time() - t) * 2 + 60))
    total = sum(x for _n, x in est) / 60 + load_min
    lines = ['RUN TIME ESTIMATE FROM THE TRIAL (minutes)'] + [
        '  %-12s %6.0f' % (n, x / 60) for n, x in est] + [
        '  %-12s %6.0f' % ('loading', load_min),
        '  %-12s %6.0f  = %.1f hours. Plan for up to %.1f.' % ('TOTAL', total, total / 60, total / 40),
        '  labs found in the trial part: %d of %d; blood thinners: %s' % (
            len(found), len(LAB), ', '.join(n for i, (n, _u) in enumerate(DRUGS)
                                            if stats.get(BUY + i)) or 'NONE')]
    for x in lines:
        log(x)
    dump(Out.path('state', 'trial_%s.pkl' % R.ver), total / 60)
    save_text(Out.path('ESTIMATE.txt'), lines)
    return total / 60


def full(R, raw_df, noac_df, pids, who):
    t = time.time()
    log('RAW PASS over %s (%.1f GB)' % (R.raw, os.path.getsize(R.raw) / 1e9))
    ev, rows, stats = raw_pass(R.raw, pids, R.t1)
    index, buys = pd.Index(pids), ev.purchases()
    names = dict((v, k) for k, v in CODE.items())
    lines = ['concept,rows,usable'] + ['%s,%d,%d' % (names[c], stats.get(c, [0, 0])[0], stats.get(c, [0, 0])[1])
                                       for c in sorted(names)]
    save_text(Out.path('coverage.csv'), lines)
    log('raw pass done: %s rows read, %.0f min. NOT found: %s' % ('{:,}'.format(rows), (
        time.time() - t) / 60, ', '.join(names[c] for c in sorted(names) if c not in stats) or 'nothing'))
    failed = []

    def do_a():
        f = R.cache('features')
        if not os.path.exists(f):
            d = static_frame(R.window, R.cfg, raw_df, noac_df, R.dev)
            if len(d) != len(R.dev):
                sys.exit('STOP: %d of %d development patients have static data' % (len(d), len(R.dev)))
            dump(f, simple_features(d, ev, buys, index, day_of(R.window.obs_start_ts), R.t1))
        log('  A: features ready')
        check_a(R, load(f), SEEDS)

    for name, job in (('A', do_a), ('B', lambda: check_b(R, ev, buys, who))):
        done, t = Out.path('state', '%s_%s.done' % (name, R.ver)), time.time()
        if os.path.exists(done):
            log('CHECK %s SKIP, already done' % name)
            continue
        log('CHECK %s' % name)
        try:
            job()
            save_text(done, ['ok'])
            log('CHECK %s finished in %.0f min' % (name, (time.time() - t) / 60))
        except (Exception, SystemExit) as e:           # one failed check never stops the other
            failed.append(name)
            log('FAIL  CHECK %s: %s\n%s' % (name, e, traceback.format_exc()))
    return failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', required=True)
    ap.add_argument('--trial-only', action='store_true')
    ap.add_argument('--max-hours', type=float, default=8)
    ap.add_argument('--out-dir', default=os.path.join(EXP, 'runs', 'checks_ab'))
    a = ap.parse_args()
    Out.dir = os.path.abspath(a.out_dir)
    os.makedirs(Out.path('state'), exist_ok=True)
    try:
        t0 = time.time()
        R = Run(os.path.abspath(a.config))
        log('START checks A and B, version %s, output %s' % (R.ver, Out.dir))
        raw_df, noac_df = P.load_raw_data(R.static)
        pids, who = people(R, raw_df)
        f = Out.path('state', 'trial_%s.pkl' % R.ver)
        hours = load(f) if os.path.exists(f) else trial(R, raw_df, noac_df, pids, who,
                                                        (time.time() - t0) / 60)
        if a.trial_only:
            return log('TRIAL DONE (%.1f h estimated). Same command without --trial-only runs it all.' % hours)
        if hours > a.max_hours:
            return log('STOP: the estimate is %.1f h, over --max-hours %.1f.' % (hours, a.max_hours))
        failed = full(R, raw_df, noac_df, pids, who)
        log('ALL DONE in %.0f min' % ((time.time() - t0) / 60) if not failed else
            'FINISHED WITH ERRORS in check %s. Same command runs only what is missing.' % ', '.join(failed))
        sys.exit(1 if failed else 0)
    except SystemExit as e:
        if isinstance(e.code, str):
            log(e.code)
            sys.exit(1)
        raise
    except BaseException:
        log('FAIL\n' + traceback.format_exc())
        raise


if __name__ == '__main__':
    main()
