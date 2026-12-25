"""Run the STRICT experiment's 5 steps with ONE command; rerun it to resume.

  python run_all_steps.py --config config_k7y3.yaml [--dry-run | --status | --stop-after N]

1 ALL mining  2 patient lists  3 YES/NO mining per list  4a/4b model with and
without patterns  5 compare. Each step starts only if the one before passed its
check. A step that passed writes runs\\<name>\\state\\<step>.done and is skipped
on a rerun; an interrupted mining step is rerun with --resume. The config is
config_single.yaml plus a run_all: section (see config_k7y3.yaml); a changed
config needs a new run_all.name. Calls the working scripts, never edits them.
"""
import argparse, hashlib, json, os, shutil, socket, subprocess, sys, time
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
EXP = os.path.dirname(HERE)
LOCK = os.path.join(EXP, '..', 'workspace', 'run_all.lock')
STALE = 'Run again WITHOUT --resume'      # lowmem_mining.py: prepared data of another job


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def list_digest(path):
    with open(path, encoding='utf-8-sig') as f:
        ids = {x.strip() for x in f if x.strip() and not x.startswith('#')}
    return sha('\n'.join(sorted(ids))), len(ids)


class Run(object):
    def __init__(self, cfg_path):
        with open(cfg_path) as f:
            self.text = f.read()
        c = yaml.safe_load(self.text)
        r = c.get('run_all') or sys.exit('STOP: %s has no run_all: section.' % cfg_path)
        sw = c.get('single_window', {})
        self.k, self.y, self.start = int(sw['k']), int(sw['y']), int(sw['start_year'])
        self.n_folds = int(c.get('prediction', {}).get('n_folds', 5))
        self.name = r['name']
        p = lambda key, d: os.path.abspath(os.path.join(EXP, r.get(key, d)))
        self.mining = p('mining_dir', 'mining')
        self.static = p('static_data_dir', os.path.join('..', '..', 'data_full'))
        self.reuse_all = p('reuse_all_from', '') if r.get('reuse_all_from') else None
        self.raw = r.get('raw_data_dir', 'data')
        self.flags = list(r.get('model_flags') or [])
        self.workers = str(r.get('workers', 4))
        self.keep_abs = bool(r.get('keep_abstractions', True))
        self.miner = os.path.join(HERE, r.get('miner', 'run_subset_mining.py'))
        self.mflags = [str(x) for x in (r.get('miner_flags') or [])]   # e.g. [--label, mortality]
        self.prefix = c.get('results_prefix', '') or ''
        self.domain = c.get('karmalego', {}).get('domain_name', 'AF_KL_Stroke')
        self.win = '%d-%d' % (self.start, self.start + self.k)
        self.tags = ['y%dfold%d' % (self.y, i) for i in range(1, self.n_folds + 1)]
        self.tags.append('y%ddev' % self.y)
        self.dir = os.path.join(EXP, 'runs', self.name)
        self.cfg = os.path.join(self.dir, 'config_used.yaml')
        self.splits = os.path.join(self.dir, 'splits')
        self.out_p = os.path.join(EXP, 'output', self.name)
        self.out_s = os.path.join(EXP, 'output', self.name + '_static')
        self.strict = os.path.join(HERE, r.get('strict_script', 'run_single_window_strict.py'))
        self.compare = os.path.join(EXP, '..', 'try-tirp-prediction', 'compare_runs.py')

    def leg(self, leg, tag=''):
        t = tag + '_' if tag else ''
        return os.path.join(self.mining, '%s_%s%s%s_patterns' % (self.win, self.prefix, t, leg),
                            self.domain, 'genreic')

    def st(self, step, kind):
        return os.path.join(self.dir, 'state', '%s.%s' % (step, kind))

    def log(self, msg):
        line = '[%s] %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg)
        print(line, flush=True)
        with open(os.path.join(self.dir, 'progress.log'), 'a') as f:
            f.write(line + '\n')

    def stop(self, msg):
        self.log('STOP  ' + msg)
        sys.exit(1)

    def mark(self, step, kind, info=None):
        with open(self.st(step, kind), 'w') as f:
            json.dump(info or {}, f)

    def logfile(self, step):
        base, n = os.path.join(self.dir, 'logs', step), 1
        while os.path.exists(base + ('_%d' % n if n > 1 else '') + '.log'):
            n += 1
        return base + ('_%d' % n if n > 1 else '') + '.log'

    def mine(self, step, args):
        """Run a mining job; --resume if it was started before. If it was cut before
        its own data was ready, the shared workspace still holds the previous job's
        patients: the miner refuses them, so run once more without --resume."""
        if os.path.exists(self.st(step, 'started')):
            text, _t = self.call(step, args + ['--resume'], STALE)
            if STALE not in text:
                return text
            self.log('RETRY %s without --resume: it was cut before its data was ready' % step)
        return self.call(step, args)[0]

    def call(self, step, args, allow=None):
        """Run one script to its own log. Returns (log text, start time). A failure
        stops the run, unless the log holds the text `allow`."""
        path, t0 = self.logfile(step), time.time()
        self.log('START %s -> %s' % (step, os.path.relpath(path, self.dir)))
        self.mark(step, 'started', {'log': path, 'time': t0})
        with open(path, 'w') as out:
            pr = subprocess.Popen([sys.executable, '-u'] + args, cwd=HERE,
                                  stdout=out, stderr=subprocess.STDOUT)
            lock(self, pr.pid)
            rc = pr.wait()
        with open(path, errors='replace') as f:
            text = f.read()
        self.log('%s %s exit %d (%.0f min)' % ('END ' if rc == 0 else 'FAIL', step, rc,
                                              (time.time() - t0) / 60))
        if rc != 0 and not (allow and allow in text):
            self.stop('%s failed. Read %s' % (step, path))
        return text, t0

    def need(self, ok, step, why):
        if not ok:
            self.stop('%s did not pass its check: %s' % (step, why))


def alive(pid):
    out = subprocess.run(['tasklist', '/fi', 'PID eq %d' % pid, '/fo', 'csv', '/nh'],
                         capture_output=True, text=True).stdout.lower()
    return 'python' in out


def lock(R, child=0):
    me = {'host': socket.gethostname(), 'pid': os.getpid(), 'child': child, 'run': R.name}
    if not child and os.path.exists(LOCK):
        with open(LOCK) as f:
            old = json.load(f)
        if old['host'] != me['host']:
            R.stop('lock %s is held by computer %s (run %s). If that job is surely '
                   'dead, delete the lock file.' % (LOCK, old['host'], old['run']))
        if any(p and p != os.getpid() and alive(p) for p in (old['pid'], old['child'])):
            R.stop('python PID %s/%s of run %s is still running.'
                   % (old['pid'], old['child'], old['run']))
    os.makedirs(os.path.dirname(os.path.abspath(LOCK)), exist_ok=True)
    with open(LOCK, 'w') as f:
        json.dump(me, f)


def csv_ok(path, ids=None):
    """results.csv exists, has an id column and at least one data row."""
    if not os.path.exists(path):
        return False
    with open(path, encoding='utf-8-sig') as f:
        return f.readline().split(',')[0].strip() in ('id', 'PatientID') and bool(f.readline())


def leg_state(R, tag, digest):
    """'done' if both legs were mined on exactly this list, 'missing' if any is
    not there yet; STOP if a leg belongs to a different list."""
    state = 'done'
    for leg in ('YES', 'NO'):
        d = R.leg(leg, tag)
        man = os.path.join(d, 'subset_manifest.json')
        if not os.path.exists(man):
            state = 'missing'
            continue
        with open(man) as f:
            m = json.load(f)
        if m.get('listed_sha256') != digest or int(m.get('y_years', -1)) != R.y:
            R.stop('%s holds a %s leg mined on a DIFFERENT list. This mining_dir '
                   'belongs to another split: set a new mining_dir.' % (d, tag))
        if not csv_ok(os.path.join(d, 'results.csv')):
            state = 'missing'
    return state


def step1(R):
    res = os.path.join(R.leg('ALL'), 'results.csv')
    if os.path.exists(R.st('1_all', 'done')) or csv_ok(res):
        return R.log('SKIP  1_all: %s is there' % res)
    if R.reuse_all and not os.path.exists(R.st('1_all', 'started')):
        src = os.path.join(R.reuse_all, os.path.relpath(res, R.mining))
        R.need(csv_ok(src), '1_all', 'reuse_all_from has no %s' % src)
        os.makedirs(os.path.dirname(res), exist_ok=True)
        shutil.copyfile(src, res + '.tmp')
        os.replace(res + '.tmp', res)
        return R.log('DONE  1_all copied from %s' % src)
    args = [R.miner, '--data-dir', R.raw, '--k', str(R.k), '--y', str(R.y),
            '--start-year', str(R.start), '--cohort', 'all', '--results-dir', R.mining,
            '--workers', R.workers] + (['--keep-abstractions'] if R.keep_abs else []) + R.mflags
    text = R.mine('1_all', args)
    R.need('ALL DONE' in text and csv_ok(res), '1_all', 'no ALL DONE or no %s' % res)
    R.mark('1_all', 'done')
    R.log('DONE  1_all')


def step2(R):
    lists = dict((t, os.path.join(R.splits, t + '.txt')) for t in R.tags)
    if os.path.exists(R.st('2_splits', 'done')):
        with open(R.st('2_splits', 'done')) as f:
            saved = json.load(f)
        for t, p in lists.items():
            R.need(os.path.exists(p) and list_digest(p)[0] == saved[t], '2_splits',
                   '%s changed since it was written' % p)
        R.log('SKIP  2_splits')
        return saved
    text, _t = R.call('2_splits', [R.strict, '--write-splits', '--config', R.cfg,
                                   '--data-dir', R.static, '--results-dir', R.mining,
                                   '--splits-dir', R.splits] + R.flags)
    R.need('is in NO list' in text, '2_splits', 'no "is in NO list" line')
    lines = text.splitlines()
    for i, ln in enumerate(lines):            # counts only: outcome per year, cohort
        if 'per year' in ln and i + 1 < len(lines):
            R.log('      ' + ln.strip() + ' ' + lines[i + 1].strip())
        elif ln.strip().startswith(('LABEL', 'COHORT', 'PRIOR')):
            R.log('      ' + ln.strip())
    saved = {}
    for t, p in lists.items():
        R.need(os.path.exists(p) and list_digest(p)[1] > 0, '2_splits', '%s missing/empty' % p)
        saved[t] = list_digest(p)[0]
        R.log('      %s %d patients' % (t, list_digest(p)[1]))
    R.mark('2_splits', 'done', saved)
    R.log('DONE  2_splits')
    return saved


def step3(R, saved):
    for t in R.tags:
        s = '3_' + t
        if leg_state(R, t, saved[t]) == 'done':
            R.log('SKIP  %s: both legs mined on this list' % s)
            continue
        args = [R.miner, '--data-dir', R.raw, '--k', str(R.k), '--y', str(R.y),
                '--start-year', str(R.start), '--patients', os.path.join(R.splits, t + '.txt'),
                '--tag', t, '--results-dir', R.mining, '--workers', R.workers] + R.mflags
        text = R.mine(s, args)
        R.need('ALL DONE' in text and leg_state(R, t, saved[t]) == 'done', s,
               'no ALL DONE, or a leg/manifest is missing')
        R.mark(s, 'done')
        R.log('DONE  %s' % s)


def step4(R, s, out, extra):
    res = os.path.join(out, 'RESULTS.txt')
    if os.path.exists(R.st(s, 'done')):
        return R.log('SKIP  %s' % s)
    if os.path.exists(out) and not os.path.exists(R.st(s, 'started')):
        R.stop('%s already exists and is not from this run. Pick a new run_all.name.' % out)
    text, t0 = R.call(s, [R.strict, '--config', R.cfg, '--data-dir', R.static,
                          '--results-dir', R.mining, '--out-dir', out] + R.flags + extra)
    fresh = all(os.path.exists(os.path.join(out, f)) and
                os.path.getmtime(os.path.join(out, f)) >= t0 - 2
                for f in ('RESULTS.txt', 'test_predictions.csv'))
    R.need('Full results in' in text and fresh, s, 'no "Full results in" or no new RESULTS.txt')
    with open(res, errors='replace') as f:
        for ln in f:
            if 'TEST AUC' in ln:
                R.log('      ' + ln.strip())
    R.mark(s, 'done')
    R.log('DONE  %s' % s)


def step5(R):
    if os.path.exists(R.st('5_compare', 'done')):
        return R.log('SKIP  5_compare')
    text, _t = R.call('5_compare', [R.compare, '--runs', R.out_s, R.out_p])
    v = [ln.strip() for ln in text.splitlines() if ln.startswith('VERDICT')]
    R.need(v, '5_compare', 'no VERDICT line')
    for ln in v:
        R.log('      ' + ln)
    R.mark('5_compare', 'done')
    R.log('DONE  5_compare. ALL STEPS DONE')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', required=True)
    ap.add_argument('--dry-run', action='store_true', help='checks only, runs nothing')
    ap.add_argument('--status', action='store_true', help='print the step markers')
    ap.add_argument('--stop-after', choices=['1', '2', '3', '4'],
                    help='pause after this step; rerun without it to go on')
    a = ap.parse_args()
    R = Run(os.path.abspath(a.config))
    if a.status:
        for f in sorted(os.listdir(os.path.join(R.dir, 'state'))):
            print(f)
        return
    for d in ('state', 'logs'):
        os.makedirs(os.path.join(R.dir, d), exist_ok=True)
    if os.path.exists(R.cfg):
        with open(R.cfg) as f:
            if yaml.safe_load(f) != yaml.safe_load(R.text):   # comments/blank lines may change
                R.stop('%s differs from %s, which this run started with. A new '
                       'config needs a new run_all.name.' % (a.config, R.cfg))
    else:
        with open(R.cfg, 'w') as f:
            f.write(R.text)
    for p in (R.miner, R.strict, R.compare, R.static):
        R.need(os.path.exists(p), 'preflight', 'missing %s' % p)
    R.log('RUN   %s  window %s k=%d y=%d  tags %s  mining %s'
          % (R.name, R.win, R.k, R.y, ','.join(R.tags), R.mining))
    if a.dry_run:
        return R.log('DRY RUN: checks passed, nothing ran.')
    lock(R)
    try:
        def paused(n):
            if a.stop_after == n:
                R.log('PAUSE after step %s (--stop-after). Run again without it to go on.' % n)
                return True
        step1(R)
        if paused('1'):
            return
        saved = step2(R)
        if paused('2'):
            return
        step3(R, saved)
        if paused('3'):
            return
        step4(R, '4a_patterns', R.out_p, [])
        step4(R, '4b_static', R.out_s, ['--no-patterns'])
        if paused('4'):
            return
        step5(R)
    finally:
        try:
            with open(LOCK) as f:
                mine = json.load(f)['pid'] == os.getpid()
            if mine:                    # closed first: Windows can't delete an open file
                os.remove(LOCK)
        except (OSError, ValueError, KeyError):
            pass


if __name__ == '__main__':
    main()
