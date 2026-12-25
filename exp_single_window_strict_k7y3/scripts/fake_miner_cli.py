"""HOST ONLY. Stands in for run_subset_mining.py when testing run_all_steps.py.

Same command line as run_subset_mining.py. Instead of mining it copies the
synthetic fixture's legs (FAKE_SRC = <fixture>\\results): the ALL leg as is, a
tagged YES/NO leg restricted to the --patients list, with the same
subset_manifest.json the real miner writes. Never goes in the room.

  FAKE_SRC=<dir>          where make_fixture.py wrote the 2013-2020_*_patterns legs
  FAKE_DIE_AT=<tag|ALL>   write the YES leg, then exit 3 before NO (a failed job)
  FAKE_SLEEP_AT=<tag|ALL> sleep 600 s after the YES leg (to kill the whole run)
"""
import argparse
import hashlib
import json
import os
import sys
import time

import pandas as pd


def main():
    ap = argparse.ArgumentParser()
    for a in ('--data-dir', '--patients', '--tag', '--results-dir', '--cohort', '--label'):
        ap.add_argument(a)
    for a in ('--k', '--y', '--start-year', '--workers'):
        ap.add_argument(a, type=int)
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--keep-abstractions', action='store_true')
    a = ap.parse_args()
    src, win = os.environ['FAKE_SRC'], '%d-%d' % (a.start_year, a.start_year + a.k)
    tag = a.tag or 'ALL'
    pre = 'MORTALITY_' if a.label == 'mortality' else ''
    print('FAKE miner: %s resume=%s label=%s' % (tag, a.resume, a.label), flush=True)

    def leg_dir(root, leg, t='', p=''):
        return os.path.join(root, '%s_%s%s%s_patterns' % (win, p, t + '_' if t else '', leg),
                            'AF_KL_Stroke', 'genreic')

    def write(leg, df, man=None):
        d = leg_dir(a.results_dir, leg, a.tag or '', pre)
        os.makedirs(d, exist_ok=True)
        df.to_csv(os.path.join(d, 'results.csv'), index=False)
        if man:
            with open(os.path.join(d, 'subset_manifest.json'), 'w') as f:
                json.dump(man, f)
        print('  %s %s: %d rows' % (tag, leg, len(df)), flush=True)

    read = lambda leg: pd.read_csv(os.path.join(leg_dir(src, leg), 'results.csv'),
                                   dtype={'id': str})
    if a.cohort == 'all':
        if os.environ.get('FAKE_SLEEP_AT') == 'ALL':
            time.sleep(600)
        if os.environ.get('FAKE_DIE_AT') == 'ALL':
            sys.exit(3)
        write('ALL', read('ALL'))
    else:
        ids = {x.strip() for x in open(a.patients) if x.strip()}
        dig = hashlib.sha256('\n'.join(sorted(ids)).encode('utf-8')).hexdigest()
        for leg in ('YES', 'NO'):
            df = read(leg)
            write(leg, df[df['id'].isin(ids)],
                  {'tag': a.tag, 'leg': leg, 'listed_sha256': dig, 'n_listed': len(ids),
                   'y_years': a.y, 'window': win})
            if leg == 'YES' and os.environ.get('FAKE_SLEEP_AT') == tag:
                time.sleep(600)
            if leg == 'YES' and os.environ.get('FAKE_DIE_AT') == tag:
                sys.exit(3)
    print('[fake] ALL DONE. Results in: %s' % a.results_dir, flush=True)


if __name__ == '__main__':
    main()
