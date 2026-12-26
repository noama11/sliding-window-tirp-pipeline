"""HOST ONLY. Synthetic test bed for run_checks_ab.py, in the room's folder layout.

  python make_fixture_ab.py --out-dir <dir> [--patients 8000] [--null]

Uses try-single-window/make_fixture.py (static data, 2 planted patterns) and adds
raw_events.csv with labs and blood thinner purchases. All data is random.
Planted (nothing with --null):
  A  eGFR 6 lower in patients with a 2020-22 stroke            -> simple features help
  B  hemoglobin -2.2 in the 180 days before a first stroke     -> TIMING, 0-3 and 3-6 m
     no purchase in the last 120 days, in 35% of those cases   -> TIMING, 0-3 m
     systolic BP +10 at all times in patients with a stroke    -> always different
"""
import argparse, os, shutil, subprocess, sys
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, 'try-tirp-prediction', 'try-single-window'))
import make_fixture as F  # noqa: E402

BASE = [('HGB', 13, 1), ('Creatinine', 1.1, .2), ('eGFR', 68, 9), ('Blood_Pressure_Systole', 132, 9),
        ('Blood_Pressure_Diastole', 75, 8), ('Blood_Glucose', 115, 25), ('WBC', 7.5, 1.5),
        ('Heart_Rate', 75, 9), ('weight', 78, 3), ('PLT', 230, 40), ('Sodium', 140, 3)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--patients', type=int, default=8000)
    ap.add_argument('--null', action='store_true')
    a = ap.parse_args()
    root = os.path.abspath(a.out_dir)
    pip, exp = os.path.join(root, 'pipline3'), os.path.join(root, 'pipline3', 'exp_ab')
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(os.path.join(pip, 'data'))
    os.makedirs(os.path.join(root, 'data_full'))
    shutil.copytree(os.path.join(REPO, 'try-tirp-prediction'), os.path.join(pip, 'try-tirp-prediction'))
    shutil.copytree(HERE, os.path.join(exp, 'scripts'))
    f = F.build(a.patients, 7, signal=not a.null)
    F.write_raw(f, os.path.join(root, 'data_full', 'raw_patient_data.csv'))
    F.write_noac(f, os.path.join(root, 'data_full', 'df_Noac_QA.csv'))
    mining = os.path.join(exp, 'mining')
    F.write_legs(f, mining)

    n, rng, on = a.patients, np.random.RandomState(11), 0 if a.null else 1
    pid, day = np.array(f['pids']), lambda s: (pd.Timestamp(s) - pd.Timestamp('1970-01-01')).days
    future = f['stroke'] == 1
    first = np.where(f['prior'] == 1, [day('%d-06-15' % y) for y in f['prior_year']], 10 ** 6)
    has = f['prior'] == 1
    out = []

    def add(p, name, d, v):
        out.append(pd.DataFrame({'PatientID': pid[p], 'ConceptName': name, 'd': d, 'Value': v}))

    add(np.arange(n), 'Start_AF_Diagnosis', rng.randint(day('2009-01-01'), day('2012-12-31'), n), 'True')
    for name, mu, sd in BASE:
        p = np.repeat(np.arange(n), 46)
        d = day('2011-01-01') + np.tile(np.arange(46) * 95, n) + rng.randint(0, 90, len(p))
        v = mu + rng.normal(0, sd * .6, n)[p] + rng.normal(0, sd * .6, len(p))
        if name == 'eGFR':
            v -= on * 6 * future[p]
        if name == 'Blood_Pressure_Systole':
            v += on * 10 * has[p]
        if name == 'HGB':
            v -= on * 2.2 * ((d < first[p]) & (d >= first[p] - 180))
        keep = rng.rand(len(p)) < .8
        add(p[keep], name, d[keep], np.round(v[keep], 2).astype(str))
    user = np.flatnonzero(rng.rand(n) < .7)
    drug = rng.choice(5, len(user), p=[.4, .15, .2, .05, .2])
    stop = rng.rand(n) < .35
    for k, (name, units, mg) in enumerate([('Apixaban', 60, '5mg'), ('Dabigatran_Etexilate', 60, '150mg'),
                                           ('Rivaroxaban', 28, '20mg'), ('Edoxaban', 30, '60mg'),
                                           ('Warfarin', 60, '5mg')]):
        u = user[drug == k]
        p = np.repeat(u, 140)
        d = day('2011-06-01') + np.tile(np.arange(140) * 29, len(u)) + rng.randint(0, 5, len(p))
        off = rng.randint(day('2012-01-01'), day('2021-01-01'), n)     # random gaps for all
        keep = ~((d > off[p]) & (d < off[p] + 100))
        if on:
            keep &= ~(stop[p] & (d < first[p]) & (d >= first[p] - 120))
        p, d = p[keep], d[keep]
        for suffix, v in (('', 'True'), ('_kamot', str(units)), ('_chozek_hachomer', mg),
                          ('_teur_atc5', name)):
            add(p, name + suffix, d, v)
    df = pd.concat(out, ignore_index=True)
    df = df.sample(frac=1, random_state=1) if n <= 3000 else df     # else grouped by concept
    t = (pd.Timestamp('1970-01-01') + pd.to_timedelta(df['d'], unit='D')).dt.strftime('%Y-%m-%d') + ' 23:53:54'
    df = pd.DataFrame({'PatientID': df['PatientID'], 'ConceptName': df['ConceptName'],
                       'StartTime': t, 'EndTime': t, 'Value ': df['Value']})
    df.to_csv(os.path.join(pip, 'data', 'raw_events.csv'), index=False, line_terminator='\r\n')

    with open(os.path.join(HERE, 'config_k7y3.yaml')) as fh:
        text = fh.read().replace('..\\..\\data_full', '../../data_full')
    text = text.replace('min_matched: 10', 'min_matched: 1')         # only 36 fake patterns exist
    if a.null:                                                       # keep noise patterns to test
        text = text.replace('fdr_alpha: 0.05', 'fdr_alpha: 1.1')
    cfg = os.path.join(exp, 'scripts', 'config_test.yaml')
    with open(cfg, 'w') as fh:
        fh.write(text)
    run = lambda *x: subprocess.run([sys.executable] + list(x), cwd=os.path.join(exp, 'scripts'),
                                    check=True, stdout=subprocess.DEVNULL)
    strict = ['run_single_window_strict.py', '--config', cfg, '--data-dir', os.path.join(root, 'data_full'),
              '--alive-at-prediction-start', '--chronic-persistent', '--add-prior-stroke-feature']
    run(*strict, '--write-splits')
    run('fake_subset_mining.py', '--results-dir', mining, '--splits-dir',
        os.path.join(mining, 'splits_2013-2020_y3'))
    jobs = [subprocess.Popen([sys.executable] + strict + x, cwd=os.path.join(exp, 'scripts'),
                             stdout=subprocess.DEVNULL)              # the "earlier runs"
            for x in (['--no-plots'], ['--no-patterns', '--no-plots'])]
    assert [j.wait() for j in jobs] == [0, 0], 'an earlier run failed'
    print('test bed ready: %s raw rows, %d first strokes in 2013-19, %d in 2020-22'
          % ('{:,}'.format(len(df)), has.sum(), future.sum()))


if __name__ == '__main__':
    main()
