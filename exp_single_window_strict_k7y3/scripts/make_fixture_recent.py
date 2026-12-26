"""HOST ONLY. Adds synthetic 2-year ALL matrices to a make_fixture_ab.py test bed.
  python make_fixture_recent.py <bed> [--null]
Planted: patterns R00-R02 are more frequent in 2018-2019 before a 2020-22 stroke, and
not in 2016-2017. 10% of patients have no row. LEAK_* exists only in 2019-2021."""
import csv, os, sys
import numpy as np
import pandas as pd

bed, on = sys.argv[1], '--null' not in sys.argv
s = pd.read_csv(os.path.join(bed, 'data_full', 'raw_patient_data.csv'), dtype=str)
pid = np.array(sorted(s['PatientID'].unique()))
hit = set(s[(s['ConceptName'] == 'Ischemic_Stroke') & (s['StartTime'] >= '2020')]['PatientID'])
y, rng = np.array([p in hit for p in pid]), np.random.RandomState(3)
base = rng.gamma(2, 1.5, (len(pid), 60))
for name in ('2016-2018', '2018-2020', '2019-2021'):
    lam = base.copy()
    if on and name == '2018-2020':
        lam[:, :3] += 2.5 * y[:, None]
    d = pd.DataFrame(rng.poisson(lam), columns=['@@Pair:R%02d.A@overlaps@R%02d.B' % (i, i) for i in range(60)])
    if name == '2019-2021':
        d['LEAK'] = y * 9
    d.insert(0, 'id', pid)
    f = os.path.join(bed, 'pipline3', 'results', name + '_ALL_patterns', 'AF_KL_Stroke', 'genreic')
    os.makedirs(f, exist_ok=True)
    d[rng.rand(len(d)) < .9].to_csv(os.path.join(f, 'results.csv'), index=False)
print('added', len(pid), 'patients')
