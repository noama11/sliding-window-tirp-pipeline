"""Stroke-label check + a fair second test of the patterns we ALREADY mined.
ONE command, rerun it to resume:   python run_patterns_existing.py --config config_k7y3.yaml

1 LABEL     are the 2020-22 strokes new, or an old stroke coded again?  -> RESULTS_LABEL.txt
2 PATTERNS  do RECENT KarmaLego patterns help where 7-year counts did not?
            recent = pipline3\\results\\2018-2020_ALL_patterns (observes 2018-2019)
            change = recent count minus the count in 2016-2018 (observes 2016-2017)
                                                                    -> RESULTS_PATTERNS.txt
No mining, no hand-made sequences: every pattern column comes from Mediator + KarmaLego.
Development patients only (y3dev, same 5 folds). Patterns are chosen on the training
patients of each fold with the same test and top 50 as before. Needs a finished
run_checks_ab.py: its features and models are reused. Output: runs\\patterns_existing\\

RULE FIXED BEFORE THE RUN: patterns "help" only if model 7 beats model 5 in patients
WITHOUT an earlier stroke: 95% CI above 0 and better in at least 4 of 5 folds.
All other comparisons are descriptive.
"""
import argparse, hashlib, os, sys, time, traceback
import numpy as np
import pandas as pd
import run_checks_ab as AB

S, P, Out, log, dump, load = AB.S, AB.P, AB.Out, AB.log, AB.dump, AB.load
RECENT, BEFORE = 2018, 2016            # first year of the two 2-year windows
hide = lambda n: '<10' if 0 < n < 10 else '{:,}'.format(int(n))
pct = lambda a, b: '  <10 ' if 0 < a < 10 else ('%5.1f%%' % (100.0 * a / b) if b else '  -  ')


def finish(name, lines):
    AB.save_text(Out.path(name), lines)
    print('\n'.join(lines))
    log('SAVED -> %s' % Out.path(name))


# ======================= 1. the stroke label =======================
def label_check(R, raw_df, o):
    ev = raw_df[(raw_df['ConceptName'] == R.cfg.get('target_event', 'Ischemic_Stroke'))
                & raw_df['PatientID'].isin(R.dev)].dropna(subset=['StartTime'])
    ev = pd.DataFrame({'p': ev['PatientID'].values,
                       'd': (ev['StartTime'] - AB.EPOCH).dt.days.values}).drop_duplicates()
    end = AB.day_of(R.window.pred_end_ts)
    ev = ev[ev['d'] <= end].sort_values(['p', 'd'])
    last = ev[ev['d'] < R.t1].groupby('p')['d'].max()
    first = ev[ev['d'] < R.t1].groupby('p')['d'].min()
    new = ev[ev['d'] >= R.t1].groupby('p')['d'].min()
    o = o.copy()
    o['gap'] = o['PatientID'].map(new) - o['PatientID'].map(last)      # nan: none earlier
    o['since'] = R.t1 - o['PatientID'].map(last)
    o['since_first'] = R.t1 - o['PatientID'].map(first)
    had, y = o['since'].notna(), o['label'] == 1
    n_y = int(y.sum())
    out = ['STROKE LABEL CHECK - %s development patients, %s with a stroke in 2020-22' % (
        '{:,}'.format(len(o)), '{:,}'.format(n_y)), '',
        '1. Where do the 2020-22 strokes come from?',
        '   no earlier stroke record        %7s  %s' % (hide((y & ~had).sum()), pct((y & ~had).sum(), n_y))]
    cuts = [(0, 30), (30, 90), (90, 365), (365, 1095), (1095, 10 ** 6)]
    names = ['up to 30 days', '31-90 days', '91-365 days', '1-3 years', 'over 3 years']
    for (a, b), nm in zip(cuts, names):
        k = (y & (o['gap'] > a) & (o['gap'] <= b)).sum()
        out.append('   %-14s after the last one  %7s  %s' % (nm, hide(k), pct(k, n_y)))
    out += ['', '2. Chance of a record in 2020-22, by time from the last earlier record to 2020',
            '   (a real risk falls with time; a repeated code depends on being coded recently)']
    for (a, b), nm in zip(cuts, names):
        g = o[(o['since'] > a) & (o['since'] <= b)]
        out.append('   %-14s %7s patients  %s' % (nm, hide(len(g)), pct(g['label'].sum(), len(g))
                                                  if len(g) >= 100 else 'too few'))
    g = o[~had]
    out.append('   %-14s %7s patients  %s' % ('none earlier', hide(len(g)), pct(g['label'].sum(), len(g))))
    per = ev.groupby('p')['d'].agg(['size', 'min', 'max'])
    gaps = ev.groupby('p')['d'].diff().dropna()
    out += ['', '3. How is a stroke recorded? %s patients with any record up to 2022' % '{:,}'.format(len(per)),
            '   record days per patient: 1: %s   2: %s   3-4: %s   5+: %s' % (
                pct((per['size'] == 1).sum(), len(per)), pct((per['size'] == 2).sum(), len(per)),
                pct(per['size'].between(3, 4).sum(), len(per)), pct((per['size'] >= 5).sum(), len(per))),
            '   days between two records: ' + '   '.join('%s: %s' % (
                nm, pct(((gaps > a) & (gaps <= b)).sum(), len(gaps))) for (a, b), nm in zip(cuts, names)),
            '   records dated on the 1st of a month: %s (3.3%% expected by chance)' % pct(
                (pd.to_datetime(ev['d'], unit='D').dt.day == 1).sum(), len(ev))]
    out += ['', '4. Does the gain of the simple features survive a stricter label? (saved predictions)',
            '   Patients whose 2020-22 record comes too soon after the last one are left out.',
            '   %-34s %8s  %-17s %-17s %s' % ('label', 'strokes', 'static AUC', '+ simple AUC', 'gain')]
    for nm, m in (('as used so far', o['label'] >= 0), ('new = 90+ days since the last', ~(o['gap'] < 90)),
                  ('new = 365+ days since the last', ~(o['gap'] < 365)), ('first recorded stroke only', ~had)):
        x = o[m]
        out.append('   %-34s %8s  %s %s %s' % (nm, hide(x['label'].sum()), AB.mean_auc(x, 'static'),
                                               AB.mean_auc(x, 'simple'), AB.compare(x, 'static', 'simple')))
    finish('RESULTS_LABEL.txt', out)


# ======================= 2. the patterns we already have =======================
def matrix(R, start, ids):
    """One mined 2-year ALL matrix, development patients only."""
    w = S.SingleWindow(start, 2, 1)
    if w.w.ke > R.window.pred_first_year:
        sys.exit('STOP: window %s reaches into the outcome years' % w.name)
    path = str(S.leg_path(os.path.join(os.path.dirname(EXP), 'results'), w, 'ALL', R.cfg))
    if not os.path.exists(path):
        path = str(S.leg_path(os.path.join(os.path.dirname(EXP), 'try-tirp-prediction', 'results'), w, 'ALL', R.cfg))
    if not os.path.exists(path):
        sys.exit('STOP: no ALL matrix for %s in pipline3\\results' % w.name)
    m, cols = S.read_matrix(path)
    if not m['PatientID'].is_unique:
        sys.exit('STOP: a patient has two rows in %s' % path)
    n = len(m)
    m = m[m['PatientID'].isin(ids)].set_index('PatientID')
    log('  %s observes %d-%d: %s patterns, %s patients, %s of %s development patients' % (
        w.name, w.obs_start, w.obs_end, '{:,}'.format(len(cols)), '{:,}'.format(n),
        '{:,}'.format(len(m)), '{:,}'.format(len(ids))))
    if len(m) < len(ids) / 2:
        sys.exit('STOP: fewer than half of the development patients are in %s' % w.name)
    return m


def choose(R, m, y, train):
    """The test, FDR and top 50 of the earlier runs, on the training patients of one fold."""
    t = m[m.index.isin(train)]
    lab = y.reindex(t.index).values
    fr = []
    for v in (1, 0):
        g = t[lab == v]
        s = pd.DataFrame([g.sum().astype(np.int64).values], columns=list(m.columns))
        s.insert(0, 'PatientID', g.index[0])
        fr.append(s)
    frozen, _st = S.discover(fr[0], fr[1], list(m.columns), train, R.cfg, quiet=True)
    kept = S.reconcile(frozen, m.columns, R.cfg)[0]['pattern'].astype(str).tolist()
    if len(kept) < R.min_matched:
        sys.exit('STOP: only %d patterns kept' % len(kept))
    return kept


def patterns(R, d, o, saved):
    d, o = d.set_index('PatientID').loc[o['PatientID']].reset_index(), o.reset_index(drop=True)
    ids, y = list(d['PatientID']), d.set_index('PatientID')['label']
    fold = o['fold'].values
    fill = [c for c in P.STATIC_FEATURE_NAMES if c not in ('Age', 'Sex', 'NOAC_Quality_Score')]
    d[fill] = d[fill].fillna(0)
    static = [c for c in list(P.STATIC_FEATURE_NAMES) + ['Prior_Ischemic_Stroke'] if d[c].nunique() > 1]
    simple = [c for c in d.columns if c.startswith('s_') and d[c].nunique() > 1]
    now, was = matrix(R, RECENT, R.dev), matrix(R, BEFORE, R.dev)
    pick = dict((i, choose(R, now, y, tr)) for i, (tr, _v) in enumerate(R.folds, 1))
    log('  recent patterns chosen in every fold')
    use = sorted(set(sum(pick.values(), [])))
    both = [c for c in use if c in was.columns]
    rec = now[use].reindex(ids).fillna(0)
    chg = rec[both] - was[both].reindex(ids).fillna(0)
    old = saved['fold_patterns']
    long_use = sorted(set(sum(old.values(), [])))
    header = S.read_header(R.all_path)[1:]
    _n, mid, mat, _s = AB.count_lines(R.all_path, None, [header.index(c) for c in long_use])
    lng = pd.DataFrame(mat, index=mid, columns=long_use).reindex(ids).fillna(0)
    X = pd.concat([d] + [f.add_prefix(p).reset_index(drop=True) for p, f in (
        ('7|', lng), ('r|', rec), ('c|', chg))], axis=1)
    c7 = lambda i: ['7|' + c for c in old[i]]
    cr = lambda i: ['r|' + c for c in pick[i]]
    cc = lambda i: cr(i) + ['c|' + c for c in pick[i] if c in both]
    models = [('static+7y', '2 static + 7-year patterns', static, c7),
              ('static+recent', '3 static + recent patterns', static, cr),
              ('static+change', '4 static + recent + change', static, cc),
              ('simple+recent', '6 static + simple + recent patterns', static + simple, cr),
              ('simple+change', '7 static + simple + recent + change', static + simple, cc)]
    gain, t0 = {}, time.time()
    for k, (key, _t, base, extra) in enumerate(models, 1):
        f = Out.path('state', '%s_%s.pkl' % (key, R.ver2))
        if not os.path.exists(f):
            pr, g = np.zeros(len(X)), {}
            for s in AB.SEEDS:
                for i in range(1, len(R.folds) + 1):
                    cols = base + extra(i)
                    fit = S.fit_model(X[fold != i], cols, dict(R.cfg['xgb_params']), s, quiet=True)
                    pr[fold == i] += fit.predict_proba(X.loc[fold == i, cols])[:, 1] / len(AB.SEEDS)
                    for c, z in zip(cols, fit.feature_importances_):
                        g[c] = g.get(c, 0) + float(z) / len(R.folds) / len(AB.SEEDS)
            dump(f, (pr, g))
        o[key], gain[key] = load(f)
        log('  model %d/%d "%s" ready (%.1f min)' % (k, len(models), key, (time.time() - t0) / 60))
    none = o[o['s_stroke_days'] == 0]
    out = ['EXISTING PATTERNS, USED WITH TIME IN MIND - cross-validation, development patients',
           'Test set NOT opened. 5 folds, %d seeds. Recent = 2018-2019, change = minus 2016-2017.' % len(AB.SEEDS),
           '', '%-41s %-18s %s' % ('AUC', 'all patients', 'no earlier stroke (%s, %s strokes)' % (
               '{:,}'.format(len(none)), '{:,}'.format(int(none['label'].sum()))))]
    rows = [('static', '1 static')] + [(k, t) for k, t, _b, _e in models[:3]] + [
        ('simple', '5 static + simple')] + [(k, t) for k, t, _b, _e in models[3:]]
    for k, t in rows:
        out.append('%-41s %s  %s' % (t, AB.mean_auc(o, k), AB.mean_auc(none, k)))
    pairs = [('7-year patterns over static   (2-1)', 'static', 'static+7y'),
             ('recent patterns over static   (3-1)', 'static', 'static+recent'),
             ('recent instead of 7-year      (3-2)', 'static+7y', 'static+recent'),
             ('change on top of recent       (4-3)', 'static+recent', 'static+change'),
             ('recent over simple            (6-5)', 'simple', 'simple+recent'),
             ('recent + change over simple   (7-5)', 'simple', 'simple+change')]
    for title, x in (('ALL PATIENTS', o), ('NO EARLIER STROKE', none)):
        out += ['', title] + ['  %s %s' % (t, AB.compare(x, a, b)) for t, a, b in pairs]
    main = AB.compare(none, 'simple', 'simple+change')
    better = int(main.split('better in ')[1].split('/')[0])
    ok = main.endswith('BETTER') and better >= 4
    out += ['', 'MAIN QUESTION (rule fixed before the run): 7 vs 5, no earlier stroke', '  ' + main,
            '  -> %s' % ('PATTERNS HELP' if ok else 'NO PROVEN GAIN FROM PATTERNS')]
    n_in = dict((c, sum(c in v for v in pick.values())) for c in use)
    lab, w = none['label'].values == 1, rec.loc[none['PatientID']]
    tab = []
    for c in use:
        a, b = (w[c].values > 0)[lab], (w[c].values > 0)[~lab]
        few = min(a.sum(), b.sum()) < 10
        tab.append({'pattern': c, 'folds': n_in[c], 'stroke_pct': np.nan if few else 100 * a.mean(),
                    'no_stroke_pct': np.nan if few else 100 * b.mean(),
                    'mean_change_stroke': chg.loc[none['PatientID'], c][lab].mean() if c in both and not few else np.nan,
                    'mean_change_no_stroke': chg.loc[none['PatientID'], c][~lab].mean() if c in both and not few else np.nan,
                    'gain_recent': gain['simple+change'].get('r|' + c, 0),
                    'gain_change': gain['simple+change'].get('c|' + c, 0)})
    tab = pd.DataFrame(tab)
    tab['gain'] = tab['gain_recent'] + tab['gain_change']
    tab = tab.sort_values('gain', ascending=False)
    AB.save(Out.path('recent_patterns.csv'), lambda p: tab.round(4).to_csv(p, index=False))
    out += ['', 'RECENT PATTERNS: %d used, %d chosen in all 5 folds. Top 12 by share of gain in model 7:' % (
        len(use), sum(v == 5 for v in n_in.values())),
        '  gain   folds  stroke%  no stroke%   (patients with the pattern, no earlier stroke)']
    for _i, r in tab.head(12).iterrows():
        out.append('  %4.1f%%    %d    %6.1f   %6.1f    %s' % (100 * r['gain'], r['folds'], r['stroke_pct'],
                                                            r['no_stroke_pct'], r['pattern'].replace('@@', '')[:105]))
    AB.save(Out.path('oof_patterns.csv'), lambda p: o.to_csv(p, index=False))     # patient rows: stays here
    finish('RESULTS_PATTERNS.txt', out)


EXP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', required=True)
    a = ap.parse_args()
    runs = os.path.join(EXP, 'runs')
    Out.dir = os.path.join(runs, 'checks_ab')
    if not os.path.isdir(Out.dir):
        sys.exit('STOP: run run_checks_ab.py first')
    R = AB.Run(os.path.abspath(a.config))
    miss = [n for n in ('features', 'fold_patterns') if not os.path.exists(R.cache(n))]
    if miss or not os.path.exists(Out.path('oof_A.csv')):
        sys.exit('STOP: %s of run_checks_ab.py version %s not found. Rerun it first.' % (miss or 'oof_A.csv', R.ver))
    d = load(R.cache('features'))
    saved = {'fold_patterns': load(R.cache('fold_patterns'))}
    o = pd.read_csv(Out.path('oof_A.csv'), dtype={'PatientID': str})
    assert set(o['PatientID']) == R.dev == set(d['PatientID']), 'other patients than y3dev'
    for i, (_t, vl) in enumerate(R.folds, 1):
        assert set(o.loc[o['fold'] == i, 'PatientID']) == vl, 'other folds than y3fold%d' % i
    Out.dir = os.path.join(runs, 'patterns_existing')
    os.makedirs(Out.path('state'), exist_ok=True)
    with open(os.path.abspath(__file__), 'rb') as f:
        R.ver2 = R.ver + '_' + hashlib.sha256(f.read()).hexdigest()[:6]
    t0, failed = time.time(), []
    log('START label check + existing patterns, version %s. Roughly 10-30 min.' % R.ver2)

    def label():
        log('PART 1: stroke label')
        label_check(R, P.load_raw_data(R.static)[0], o)

    def pats():
        log('PART 2: existing patterns')
        patterns(R, d, o, saved)

    for name, job in (('label', label), ('patterns', pats)):
        done = Out.path('state', '%s_%s.done' % (name, R.ver2))
        if os.path.exists(done):
            log('%s SKIP, already done' % name)
            continue
        try:
            job()
            AB.save_text(done, ['ok'])
        except (Exception, SystemExit) as e:           # one part never stops the other
            failed.append(name)
            log('FAIL  %s: %s\n%s' % (name, e, traceback.format_exc()))
    log('ALL DONE in %.0f min' % ((time.time() - t0) / 60) if not failed else
        'FINISHED WITH ERRORS in: %s. Same command runs only what is missing.' % ', '.join(failed))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
