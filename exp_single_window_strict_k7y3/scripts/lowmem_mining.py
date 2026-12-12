"""Low-memory, restartable Mediator + KarmaLego for run_subset_mining.py.

run_pipeline.py holds the whole cohort in RAM, in both steps. The K=7 ALL leg
(84,571 patients, 120.9M rows) needs ~45 GB for the Mediator load alone; the
room PC has 32 GB. Here the cohort is cut into batches of patients on disk:

  Mediator  : works patient by patient anyway, so it is simply run per batch
              (the engine itself is unchanged). A finished batch is kept on
              disk, so --resume after a reboot continues from there.
  KarmaLego : same algorithm as pyengine/karmalego.py mine(), level by level.
              Only the support COUNTS are global; everything else belongs to one
              patient and is kept on disk between levels.

Same patterns and same numbers as the original code.
"""
import csv
import hashlib
import json
import multiprocessing
import os
import pickle
import shutil
import time
from collections import Counter

import run_pipeline as RP
from pyengine import karmalego as KL

OPT = {'workers': 4, 'batch': 1000, 'resume': False}
HEADER = ["PatientID", "ConceptName", "StartTime", "EndTime", "Value"]


def digest(ids):
    return hashlib.sha256('\n'.join(sorted(ids)).encode('utf-8')).hexdigest()


def batches_dir(cohort_dir):
    return os.path.join(cohort_dir, 'batches')


def batch_dir(cohort_dir, b):
    return os.path.join(batches_dir(cohort_dir), 'b%04d' % b)


def split(patients):
    n = OPT['batch']
    patients = [str(p) for p in patients]
    return [patients[i:i + n] for i in range(0, len(patients), n)]


def run_jobs(func, jobs, label):
    """func(job) for every job, in worker processes. Results in job order."""
    out = [None] * len(jobs)
    if not jobs:
        return out
    t0 = last = time.time()
    n = max(1, min(OPT['workers'], len(jobs)))
    with multiprocessing.Pool(n, maxtasksperchild=8) as pool:
        it = pool.imap_unordered(_call, [(func, i, j) for i, j in enumerate(jobs)])
        for k, (i, res) in enumerate(it, 1):
            out[i] = res
            now = time.time()
            if k == 1 or k == len(jobs) or now - last > 120:
                last = now
                RP.log('    %s: %d/%d batches, %.0f min so far, ~%.0f min left'
                       % (label, k, len(jobs), (now - t0) / 60,
                          (now - t0) / k * (len(jobs) - k) / 60))
    return out


def _call(args):
    func, i, job = args
    return i, func(job)


# ---------------------------------------------------------------------------
# data prep: reuse, and the cut into batches
# ---------------------------------------------------------------------------
def prepared_data_exists(S, legs):
    """knowledge_table.csv and projects.csv are copied AFTER the big files are
    closed, and the folder is wiped before a prep, so their presence means the
    prep finished. cut_into_batches then proves it is the right cohort."""
    for leg, _p in legs:
        d = S.cohort_dir(leg)
        for f in ('raw_events.csv', 'mediator_raw_events.csv',
                  'knowledge_table.csv', 'projects.csv'):
            if not os.path.exists(os.path.join(d, f)):
                return False
        if (os.path.getmtime(os.path.join(d, 'raw_events.csv'))
                < os.path.getmtime(S.RAW_EVENTS)):
            return False
    return True


def _cut_file(src, groups, cohort_dir, name, keep_row, strip):
    where = {p: b for b, g in enumerate(groups) for p in g}
    files = [open(os.path.join(batch_dir(cohort_dir, b), name), 'w',
                  encoding='utf-8', newline='') for b in range(len(groups))]
    seen, unknown, n = set(), 0, 0
    try:
        writers = [csv.writer(f, lineterminator='\n') for f in files]
        with open(src, encoding='utf-8-sig', newline='') as fh:
            r = csv.reader(fh)
            header = next(r, None) or HEADER
            for w in writers:
                w.writerow(header)
            for row in r:
                if not row or not keep_row(row):
                    continue
                pid = row[0].strip() if strip else row[0]
                b = where.get(pid)
                if b is None:
                    unknown += 1
                    continue
                n += 1
                seen.add(pid)
                writers[b].writerow(row)
    finally:
        for f in files:
            f.close()
    return n, seen, unknown


def cut_into_batches(S, leg, patients, window):
    """One pass over each prepared file -> batches/bNNNN/. Skipped on --resume
    when the marker (written last) describes exactly this job."""
    d = S.cohort_dir(leg)
    groups = split(patients)
    med = os.path.join(d, 'mediator_raw_events.csv')
    raw = os.path.join(d, 'raw_events.csv')
    man = {'patients': digest(map(str, patients)), 'batch': OPT['batch'],
           'window': [str(x) for x in window], 'concepts': S.kl_concepts(),
           'sizes': [os.path.getsize(med), os.path.getsize(raw)]}
    marker = os.path.join(batches_dir(d), 'batches.json')
    if OPT['resume'] and os.path.exists(marker):
        with open(marker) as f:
            if json.load(f) == man:
                RP.log('  RESUME: %d batches already cut' % len(groups))
                return groups
    t0 = time.time()
    if os.path.exists(batches_dir(d)):
        shutil.rmtree(batches_dir(d))
    for b in range(len(groups)):
        os.makedirs(batch_dir(d, b))
        shutil.copyfile(os.path.join(d, 'knowledge_table.csv'),
                        os.path.join(batch_dir(d, b), 'knowledge_table.csv'))
    RP.log('  cutting the cohort into %d batches of %d patients...'
           % (len(groups), OPT['batch']))
    n, seen, unknown = _cut_file(med, groups, d, 'mediator_raw_events.csv',
                                 lambda row: True, True)
    if unknown or len(seen) != len(patients):
        RP.die('the prepared data is not this cohort (%d of %d patients found, '
               '%d foreign rows). Run again WITHOUT --resume.'
               % (len(seen), len(patients), unknown))
    # KarmaLego reads raw_events.csv too, but only rows of the mined concepts.
    know = KL.load_knowledge(d)
    flt = KL.resolve_concepts(d, S.kl_concepts(), progress=lambda m: None)
    names = {c for c, (cid, _v) in know.items() if flt == '*' or cid in flt}
    n_kl, _s, _u = _cut_file(raw, groups, d, 'raw_events.csv',
                             lambda row: len(row) > 1 and row[1] in names, False)
    with open(marker, 'w') as f:
        json.dump(man, f)
    RP.log('  batches ready in %.0fs: %d rows for the Mediator, %d raw rows '
           'for KarmaLego' % (time.time() - t0, n, n_kl))
    return groups


# ---------------------------------------------------------------------------
# Mediator
# ---------------------------------------------------------------------------
def _mediator_job(job):
    folder, tak, names, window = job
    eng = RP.Engine(tak)
    eng.load_raw_csv(os.path.join(folder, 'mediator_raw_events.csv'))
    rows = eng.run(names, window=window)
    out = os.path.join(folder, 'abstractions.csv')
    eng.write_csv(rows, out + '.tmp')
    info = {'rows': len(rows), 'failures': len(eng._concept_failures)}
    with open(os.path.join(folder, 'mediator_info.json'), 'w') as f:
        json.dump(info, f)
    os.replace(out + '.tmp', out)           # exists <=> this batch is complete
    return info


def run_mediator(S, leg, k_start, k_end):
    tak = RP.tak_json(S)
    names = RP.computable_names(tak)
    window = RP.mediator_window(k_start, k_end)
    d = S.cohort_dir(leg)
    groups = cut_into_batches(S, leg, S._leg_patients, window)
    dirs = [batch_dir(d, b) for b in range(len(groups))]
    todo = [x for x in dirs
            if not os.path.exists(os.path.join(x, 'abstractions.csv'))]
    RP.log('  MEDIATOR: %d concepts, window [%s .. %s], %d of %d batches to do, '
           '%d workers...' % (len(names), window[0], window[1], len(todo),
                              len(dirs), OPT['workers']))
    t0 = time.time()
    run_jobs(_mediator_job, [(x, tak, names, window) for x in todo], 'Mediator')
    rows = failures = 0
    out = os.path.join(d, 'abstractions.csv')
    with open(out, 'wb') as fo:
        for i, x in enumerate(dirs):
            with open(os.path.join(x, 'mediator_info.json')) as f:
                info = json.load(f)
            rows += info['rows']
            failures += info['failures']
            with open(os.path.join(x, 'abstractions.csv'), 'rb') as f:
                head = f.readline()
                if i == 0:
                    fo.write(head)
                shutil.copyfileobj(f, fo, 1 << 20)
    if failures:
        RP.log('  NOTE: %d concept/patient computations raised and were skipped '
               '(matches the .NET behaviour).' % failures)
    RP.log('  MEDIATOR done in %.0fs -> %d abstraction rows'
           % (time.time() - t0, rows))
    return out


# ---------------------------------------------------------------------------
# KarmaLego. State of one patient between levels:
#   [pid, symbols, rels {(i,j): rel}, next {i: [j]}, current {name: [idx tuples]},
#    counts {frequent name: horizontal support}]
# ---------------------------------------------------------------------------
def _read_state(path):
    with open(path, 'rb') as f:
        while True:
            try:
                yield pickle.load(f)
            except EOFError:
                return


def _symbols_job(job):
    folder, pids, flt = job
    ents, n = KL.load_entities(folder, pids, flt)
    count, cids = Counter(), {}
    for recs in ents.values():
        seen = {r.symbol: r.concept_id for r in recs if r.symbol is not None}
        count.update(seen.keys())
        for s, c in seen.items():
            cids.setdefault(s, set()).add(c)
    return count, cids, n


def _pairs_job(job):
    folder, pids, flt, surviving, needed = job
    ents, _n = KL.load_entities(folder, pids, flt)
    count, n_filt, kept = Counter(), 0, 0
    with open(os.path.join(folder, 'state_2.pkl'), 'wb') as f:
        for pid in pids:
            recs = ents.pop(pid, None)
            if recs is None:
                continue
            if any(r.concept_id in needed for r in recs):
                n_filt += 1
            recs = [r for r in recs if r.symbol in surviving]
            if not recs:
                continue
            kept += 1
            rels, cur = {}, {}
            for i, ri in enumerate(recs):
                for j in range(i + 1, len(recs)):
                    rel = KL.relation(ri, recs[j])
                    if rel is not None:
                        rels[(i, j)] = rel
                        cur.setdefault(KL.pair_name(ri.symbol, rel, recs[j].symbol),
                                       []).append((i, j))
            count.update(cur.keys())
            pickle.dump([pid, [r.symbol for r in recs], rels, None, cur, {}], f, 4)
    return count, n_filt, kept


_NAMES = {}


def _name(inst, syms, rels):
    """karmalego.tirp_name, remembering names already built."""
    n = len(inst)
    parts = tuple([(syms[inst[x]], rels[(inst[x], inst[y])], syms[inst[y]])
                   for x in range(n) for y in range(x + 1, n)])
    name = _NAMES.get(parts)
    if name is None:
        if len(_NAMES) > 300000:
            _NAMES.clear()
        name = ''.join(sorted((KL.pair_name(*p) for p in parts),
                              key=KL._collate_key))
        _NAMES[parts] = name
    return name


def _extend(cur, syms, rels, nxt):
    """One Lego level for one patient: the inner loops of karmalego.mine()."""
    out = {}
    for insts in cur.values():
        for inst in insts:
            last = inst[-1]
            for j in nxt.get(last, ()):
                to_new = {last: rels[(last, j)]}
                for pos in range(len(inst) - 2, -1, -1):
                    m, after = inst[pos], inst[pos + 1]
                    a = rels.get((m, j))
                    if a is None or a not in KL.TRANSITIVE[rels[(m, after)]][to_new[after]]:
                        break
                    to_new[m] = a
                else:
                    new = inst + (j,)
                    out.setdefault(_name(new, syms, rels), []).append(new)
    return out


def _level_job(job):
    """Drop the infrequent patterns of `level`, then extend to level + 1."""
    folder, level, frequent, extend = job
    src = os.path.join(folder, 'state_%d.pkl' % level)
    count = Counter()
    with open(os.path.join(folder, 'state_%d.pkl' % (level + 1)), 'wb') as f:
        for pid, syms, rels, nxt, cur, counts in _read_state(src):
            cur = {k: v for k, v in cur.items() if k in frequent}
            for k, v in cur.items():
                counts[k] = len(v)
            if level == 2:
                nxt = {}
                for insts in cur.values():
                    for i, j in insts:
                        nxt.setdefault(i, []).append(j)
            cur = _extend(cur, syms, rels, nxt) if extend else {}
            count.update(cur.keys())
            pickle.dump([pid, syms, rels, nxt, cur, counts], f, 4)
    os.remove(src)
    return count


def run_karmalego(folder, cohort_ids, out_path, mvs=KL.DEFAULT_MVS,
                  max_level=KL.DEFAULT_MAX_LEGO_LEVEL, concepts='*', progress=None):
    log = progress or (lambda m: None)
    flt = KL.resolve_concepts(folder, concepts, progress=progress)
    groups = split(cohort_ids)
    dirs = [batch_dir(folder, b) for b in range(len(groups))]

    count, cids, n_all = Counter(), {}, 0
    for c, s, n in run_jobs(_symbols_job, [(d, g, flt) for d, g in zip(dirs, groups)],
                            'symbols'):
        count.update(c)
        n_all += n
        for k, v in s.items():
            cids.setdefault(k, set()).update(v)
    surviving = {s for s, n in count.items() if n / n_all >= mvs}
    needed = set().union(*[cids[s] for s in surviving])
    n_symbols = len(count)

    count, n_filt, kept = Counter(), 0, 0
    for c, n, k in run_jobs(_pairs_job, [(d, g, flt, surviving, needed)
                                         for d, g in zip(dirs, groups)], 'pairs'):
        count.update(c)
        n_filt += n
        kept += k
    log('Karma: %d surviving size-1 symbols (of %d); n_all=%d n_filt=%d'
        % (len(surviving), n_symbols, n_all, n_filt))
    frequent = {k for k, n in count.items() if n / n_all >= mvs}
    log('Level 2: %d patterns' % len(frequent))

    level, names = 2, set(frequent)
    while True:
        extend = level < max_level and bool(frequent)
        count = Counter()
        for c in run_jobs(_level_job, [(d, level, frequent, extend) for d in dirs],
                          'level %d' % (level + 1) if extend else 'final counts'):
            count.update(c)
        level += 1
        if not extend:
            break
        frequent = {k for k, n in count.items() if n / n_filt >= mvs}
        names |= frequent
        log('Level %d: %d patterns' % (level, len(frequent)))

    columns = sorted(names, key=KL._collate_key)
    ids = []
    with open(out_path + '.tmp', 'w', newline='', encoding='utf-8') as fh:
        fh.write('id,' + ','.join(columns) + '\n')
        for d in dirs:
            path = os.path.join(d, 'state_%d.pkl' % level)
            for rec in _read_state(path):
                ids.append(rec[0])
                fh.write(','.join([rec[0]] + [str(rec[5].get(c, 0)) for c in columns])
                         + '\n')
            os.remove(path)
    os.replace(out_path + '.tmp', out_path)
    assert len(ids) == kept, 'rows written != patients kept'
    return names, ids


def install(prepare):
    """Swap the low-memory versions into run_pipeline."""
    def prepare_or_reuse(S, legs):
        if OPT['resume'] and prepared_data_exists(S, legs):
            RP.log('  RESUME: reusing the prepared data in %s'
                   % ', '.join(S.cohort_dir(leg) for leg, _p in legs))
            return
        prepare(S, legs)

    orig_run_leg = RP.run_leg

    def run_leg(S, leg, patients, k_start, k_end):
        S._leg_patients = patients
        return orig_run_leg(S, leg, patients, k_start, k_end)

    RP.prepare_window_data = prepare_or_reuse
    RP.run_mediator = run_mediator
    RP.karmalego.run_karmalego = run_karmalego
    RP.run_leg = run_leg
