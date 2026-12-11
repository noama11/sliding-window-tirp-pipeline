"""HOST ONLY. Fake the per-fold YES/NO mining on the synthetic fixture.

Real mining needs raw_events.csv and hours. For testing the strict driver's
plumbing, each tag's YES/NO legs are the fixture's YES/NO rows restricted to
that tag's patient list, written with the same subset_manifest.json that
run_subset_mining.py writes. Never goes in the room.

  python fake_subset_mining.py --results-dir <fx>\\results --splits-dir <fx>\\results\\splits_2013-2020_y3 [--y 3]
  --corrupt TAG   writes that tag with ONE extra (test) patient, to prove the leak guard fires.
"""
import argparse
import glob
import hashlib
import json
import os

import pandas as pd


def digest(ids):
    return hashlib.sha256('\n'.join(sorted(ids)).encode('utf-8')).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--results-dir', required=True)
    ap.add_argument('--splits-dir', required=True)
    ap.add_argument('--window', default='2013-2020')
    ap.add_argument('--y', type=int, default=3)
    ap.add_argument('--domain', default='AF_KL_Stroke')
    ap.add_argument('--corrupt', default=None)
    a = ap.parse_args()

    src = {}
    for leg in ('YES', 'NO'):
        p = os.path.join(a.results_dir, '%s_%s_patterns' % (a.window, leg),
                         a.domain, 'genreic', 'results.csv')
        src[leg] = pd.read_csv(p, dtype={'id': str})
    everyone = set(src['YES']['id']) | set(src['NO']['id'])

    for f in sorted(glob.glob(os.path.join(a.splits_dir, 'y*.txt'))):
        tag = os.path.splitext(os.path.basename(f))[0]
        ids = {ln.strip() for ln in open(f) if ln.strip()}
        for leg in ('YES', 'NO'):
            df = src[leg][src[leg]['id'].isin(ids)]
            if tag == a.corrupt and leg == 'NO':
                outsider = sorted(everyone - ids)[:1]
                df = pd.concat([df, src['NO'][src['NO']['id'].isin(outsider)],
                                src['YES'][src['YES']['id'].isin(outsider)]])
            out = os.path.join(a.results_dir, '%s_%s_%s_patterns' % (a.window, tag, leg),
                               a.domain, 'genreic')
            os.makedirs(out, exist_ok=True)
            df.to_csv(os.path.join(out, 'results.csv'), index=False)
            with open(os.path.join(out, 'subset_manifest.json'), 'w') as fh:
                json.dump({'tag': tag, 'leg': leg, 'n_listed': len(ids),
                           'listed_sha256': digest(ids), 'n_mined': len(df),
                           'window': a.window, 'y_years': a.y}, fh)
            print('%-8s %-3s %6d rows' % (tag, leg, len(df)))


if __name__ == '__main__':
    main()
