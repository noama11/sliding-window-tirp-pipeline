"""Mine ONE fixed (k, y) window, optionally on a LIST of patients only.

Wraps ../run_pipeline.py WITHOUT editing it. run_pipeline.py and config.json
stay exactly as they are, so every earlier mining run stays reproducible.

WHY THIS EXISTS
---------------
run_pipeline.py --cohort yes-no takes YES = every patient with a stroke in the
Y-window and NO = a sample of never-stroke patients, over the WHOLE export.
For the single-window experiment that is a leak: the 30% test patients' labels
would decide which pattern NAMES exist (MVS is computed per cohort). Here YES
and NO are drawn ONLY from the patients listed in --patients (a fold's training
patients, or the 70% development set), written by
try-tirp-prediction/try-single-window-strict/run_single_window_strict.py
--write-splits.

WHAT IT CHANGES, AND NOTHING ELSE
  * the window comes from --k / --y / --start-year, not config.json
    (END_DATE is set so exactly one window exists)
  * YES = stroke in the Y-window AND in --patients      (same rule, filtered)
  * NO  = never-stroke AND in --patients, 3x |YES|, same seed  (same rule, filtered)
  * results folder gets the tag:  <KS>-<KE>_<tag>_YES_patterns
  * writes subset_manifest.json next to results.csv, so the driver can prove
    which patients were mined
Mediator, KarmaLego, MVS, max level, NEGATIVE_RATIO, seed: all unchanged.
Both engines run in patient batches on disk (lowmem_mining.py): same results,
far less RAM. After a crash/reboot repeat the same command with --resume.

USAGE (from this folder; --data-dir is relative to the PIPELINE folder, as before)
  python run_subset_mining.py --data-dir .\\data --k 7 --y 3 --start-year 2013 --list-windows
  python run_subset_mining.py --data-dir .\\data --k 7 --y 3 --start-year 2013 --cohort all --keep-abstractions
  python run_subset_mining.py --data-dir .\\data --k 7 --y 3 --start-year 2013 --patients <splits>\\fold1_train.txt --tag fold1
"""
import argparse
import hashlib
import json
import os
import random
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_EXP = os.path.dirname(_HERE)
# Room: <pipline3>\exp_<name>\scripts\ -> run_pipeline.py is in <pipline3>.
# Host: the same code lives in sliding-window-tirp-pipeline\pipeline2_py39_selfcontained.
_PKG = None
for _c in (os.path.join(_EXP, '..'),
           os.path.join(_EXP, '..', 'sliding-window-tirp-pipeline',
                        'pipeline2_py39_selfcontained')):
    if os.path.exists(os.path.join(_c, 'run_pipeline.py')):
        _PKG = os.path.abspath(_c)
        break
if _PKG is None:
    sys.exit('Cannot find run_pipeline.py. This script must sit in '
             '<pipline3>\\exp_<name>\\scripts\\.')
if _PKG not in sys.path:
    sys.path.insert(0, _PKG)

import run_pipeline as RP              # noqa: E402
import lowmem_mining as LM             # noqa: E402


def id_digest(ids):
    """Same digest as the driver's: sha256 of the sorted ids, one per line."""
    return hashlib.sha256('\n'.join(sorted(ids)).encode('utf-8')).hexdigest()


def read_ids(path):
    with open(path, encoding='utf-8-sig') as f:
        ids = {ln.strip() for ln in f if ln.strip() and not ln.startswith('#')}
    if not ids:
        RP.die('%s holds no patient ids.' % path)
    return ids


def prepare_window_data_lowmem(S, legs):
    """run_pipeline.prepare_window_data with ONE change: the duplicate-row set
    holds a 16-byte md5 of each row instead of the row tuple itself.

    The original keeps every distinct row of raw_events.csv (14 GB in the room)
    as a tuple of 5 strings, ~350 bytes each. That fit for the old K=2 windows
    (50-74k patients) but raised MemoryError on the K=7 ALL leg (84,571
    patients). An md5 digest is ~4-5x smaller. Same rows written, same order,
    same counts; md5 collisions over ~1e9 rows are ~1e-21, i.e. never."""
    import csv
    import shutil
    import time
    t0 = time.time()
    sets = {name: set(map(str, pats)) for name, pats in legs}
    out = {}
    header = ["PatientID", "ConceptName", "StartTime", "EndTime", "Value"]

    for name, _pats in legs:
        d = S.cohort_dir(name)
        if os.path.exists(d):
            shutil.rmtree(d)
        os.makedirs(d, exist_ok=True)
        fraw = open(os.path.join(d, "raw_events.csv"), "w", encoding="utf-8", newline="")
        fmed = open(os.path.join(d, "mediator_raw_events.csv"), "w", encoding="utf-8", newline="")
        out[name] = {"fraw": fraw, "fmed": fmed,
                     "wraw": csv.writer(fraw, lineterminator="\n"),
                     "wmed": csv.writer(fmed, lineterminator="\n"),
                     "seen": set(), "n": 0}

    md5 = hashlib.md5
    with open(S.RAW_EVENTS, encoding="utf-8-sig", newline="") as fi:
        r = csv.reader(fi)
        header = next(r, None) or header
        for st in out.values():
            st["wraw"].writerow(header)
            st["wmed"].writerow(header)
        for row in r:
            if not row:
                continue
            pid = row[0].strip()
            key = None
            for name in out:
                if pid in sets[name]:
                    st = out[name]
                    st["wraw"].writerow(row)
                    st["n"] += 1
                    if key is None:
                        key = md5("\x1f".join(row).encode("utf-8")).digest()
                    if key not in st["seen"]:
                        st["seen"].add(key)
                        st["wmed"].writerow(row)

    for name, st in out.items():
        st["fraw"].close()
        st["fmed"].close()
        shutil.copyfile(RP.resolve_knowledge_table(S),
                        os.path.join(S.cohort_dir(name), "knowledge_table.csv"))
        for cand in (os.path.join(S.DATA_DIR, "projects.csv"), RP.P("data", "projects.csv")):
            if os.path.exists(cand):
                shutil.copyfile(cand, os.path.join(S.cohort_dir(name), "projects.csv"))
                break
        RP.log("  %s cohort: %d raw rows (%d distinct) for %d patients (low-memory dedup)"
               % (name, st["n"], len(st["seen"]), len(sets[name])))
    RP.log("  data prep: %.0fs (one pass over %s)"
           % (time.time() - t0, os.path.basename(S.RAW_EVENTS)))


def main():
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument('--k', type=int, required=True, help='observation YEARS')
    ap.add_argument('--y', type=int, required=True, help='outcome YEARS')
    ap.add_argument('--start-year', type=int, required=True)
    ap.add_argument('--patients', help='one patient id per line')
    ap.add_argument('--tag', help='results-folder tag, e.g. fold1 or dev')
    ap.add_argument('--resume', action='store_true',
                    help='reuse the prepared data and finished Mediator batches')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--batch', type=int, default=1000, help='patients per batch')
    args, rest = ap.parse_known_args()
    LM.OPT.update(workers=max(1, args.workers), batch=max(1, args.batch),
                  resume=args.resume)
    LM.install(prepare_window_data_lowmem)

    if ('--window' in rest) or any(a.startswith('--window=') for a in rest):
        RP.die('do not pass --window: this script mines exactly the one '
               'window --start-year defines.')
    is_all = 'all' in rest and '--cohort' in rest
    if args.patients and is_all:
        RP.die('--patients is for the YES/NO legs only. The ALL leg carries no '
               'label and is mined over every patient.')
    if bool(args.patients) != bool(args.tag):
        RP.die('--patients and --tag go together.')
    if args.tag and not re.match(r'^[A-Za-z0-9]+$', args.tag):
        RP.die('--tag must be letters/digits only (got %r).' % args.tag)

    # --- the window, without touching config.json --------------------------
    ks = args.start_year
    end_year = ks + args.k + args.y           # y_end; generate_windows needs y_end <= END year
    base_cfg = RP.load_config()

    def load_config(path=None):
        cfg = json.loads(json.dumps(base_cfg))
        cfg['window'].update({'K': args.k, 'Y': args.y, 'STEP': 1,
                              'START_YEAR': ks,
                              'END_DATE': '%d-01-01' % end_year})
        return cfg
    RP.load_config = load_config

    if args.patients:
        path = os.path.abspath(args.patients)
        ids = read_ids(path)
        tag = args.tag
        digest = id_digest(ids)
        checked = {}

        orig_settings = RP.Settings

        class SubsetSettings(orig_settings):
            def __init__(self, *a, **kw):
                orig_settings.__init__(self, *a, **kw)
                self.RESULTS_PREFIX = self.RESULTS_PREFIX + tag + '_'
        RP.Settings = SubsetSettings

        def coverage(S):
            if checked:
                return
            all_p, _ev, _yrs = RP.load_raw_index(S)
            found = len(ids & all_p)
            RP.log('SUBSET : %s -> %d listed patients, %d found in raw_events '
                   '(%.1f%%)' % (os.path.basename(path), len(ids), found,
                                 100.0 * found / len(ids)))
            if found < 0.9 * len(ids):
                RP.die('fewer than 90% of the listed patients exist in '
                       'raw_events.csv. Wrong --patients file, or the patient '
                       'ids are formatted differently in the two exports.')
            checked['ok'] = True

        orig_pos = RP.get_positive_patients

        def get_positive_patients(S, y_start, y_end):
            coverage(S)
            out = [p for p in orig_pos(S, y_start, y_end) if p in ids]
            RP.log('SUBSET : YES restricted to the listed patients: %d' % len(out))
            return out

        def get_negative_patients(S, count):
            # run_pipeline.get_negative_patients' rule, with the pool cut to `ids`.
            all_p, events, _yrs = RP.load_raw_index(S)
            positives = {pid for pid, _dt in events}
            pool = sorted((all_p - positives) & ids, key=lambda x: (len(x), x))
            k = min(count, len(pool))
            if k < count:
                RP.log('  NOTE: only %d eligible controls; sampling %d (< %d).'
                       % (len(pool), k, count))
            return random.Random(S.SEED).sample(pool, k)

        orig_run_leg = RP.run_leg

        def run_leg(S, leg, patients, k_start, k_end):
            out = orig_run_leg(S, leg, patients, k_start, k_end)
            mined = set(patients)
            assert mined <= ids, 'a mined patient is not in --patients'
            man = {'tag': tag, 'leg': leg, 'patients_file': path,
                   'n_listed': len(ids), 'listed_sha256': digest,
                   'n_mined': len(mined), 'window': '%d-%d' % (k_start, k_end),
                   'y_years': args.y}
            dom = os.path.join(out, S.DOMAIN, 'genreic')
            os.makedirs(dom, exist_ok=True)
            with open(os.path.join(dom, 'subset_manifest.json'), 'w') as f:
                json.dump(man, f, indent=1)
            RP.log('  subset manifest -> %s' % os.path.join(dom, 'subset_manifest.json'))
            return out

        RP.get_positive_patients = get_positive_patients
        RP.get_negative_patients = get_negative_patients
        RP.run_leg = run_leg
        if '--cohort' not in rest:
            rest += ['--cohort', 'yes-no']
    elif not is_all and '--list-windows' not in rest:
        RP.die('Without --patients this script only runs --cohort all. A YES/NO '
               'run over the whole export is exactly the leak this exists to '
               'avoid; use ../run_pipeline.py if you really mean it.')

    if '--results-dir' not in rest:                 # default: this experiment's mining\
        rest += ['--results-dir', os.path.join(_EXP, 'mining')]
    sys.argv = [sys.argv[0]] + rest + ['--window', str(ks)]
    if '--list-windows' in rest:
        sys.argv.remove('--window')
        sys.argv.remove(str(ks))
    RP.main()


if __name__ == '__main__':
    main()
