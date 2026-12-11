r"""Build the two inputs run_static_baseline.py needs, from the room's own CSVs.

    data/raw_patient_data.csv   <-  input_all_all_all.csv        (Mediator INPUT)
    data/df_Noac_QA.csv         <-  data-mediator/*.csv          (Mediator OUTPUT)

Why two different sources: every concept the static model uses (Birth_Year, sex,
the 12 comorbidities, Ischemic_Stroke, Date_Ptira) is a raw row in the Mediator
input table, so raw_patient_data.csv is just that table slimmed down. The NOAC
quality score is NOT in it in any form -- it is a Mediator *pattern* concept
(Using_Noac_AbsCI_QA_pattern / Not_Using_NoacAbsCI_QA_pattern, KB 2700 ids
484/485, numeric 0..1) computed from 151 upstream concepts. Those rows already
exist in the data-mediator export, so we filter rather than recompute.

Standard library only -- streams both sources at flat memory, runs before any
pip install. Edit CONFIG below, then:

  python make_baseline_inputs.py --census      # scan only, no writes
  python make_baseline_inputs.py               # write both CSVs

Run --census FIRST. It is the go/no-go gate: it prints the row count for every
concept we need, which spelling of the stroke concept your data uses, and the
value range on the NOAC QA rows.

READING 14 GB OFF A NETWORK SHARE
---------------------------------
The share can stall: the process stays alive, but stops reading. This script is
built for that.

  * It logs a TIMESTAMPED heartbeat line every 30s -- appended, never
    overwritten -- so the terminal keeps the history. A screenshot of the last
    few lines is enough to tell a slow run from a dead one.
  * A watchdog prints an explicit STALLED line when no row has been read for 60s,
    and says how long, at which row, at which byte, in which file.
  * Progress is CHECKPOINTED. If you kill a stalled run, the next run resumes
    from the last checkpoint instead of re-reading from zero. Use --no-resume to
    force a clean start.

If it stalls repeatedly, copy the file to a local disk first -- robocopy's /Z
restarts a broken transfer instead of starting over:

    robocopy \\<share>\...\Noam . input_all_all_all.csv /Z /R:5 /W:10

then point --input-all at the local copy.
"""
import argparse
import csv
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent

# ===========================================================================
# CONFIG -- edit these three to match the room's paths
# ===========================================================================
CONFIG = {
    # Mediator INPUT table (~14 GB). Projects$ > R10-Headquarters > R10-AF > Noam
    "INPUT_ALL_CSV": r"input_all_all_all.csv",

    # Mediator OUTPUT (all abstractions, all patients, whole time range).
    # ... > Noam > data-mediator.  A single merged file works too -- just list it.
    "ABSTRACTION_CSVS": [
        r"data-mediator/Beta_Blokers.csv",
        r"data-mediator/Rest_of_Data.csv",
        r"data-mediator/Trends.csv",
    ],

    # Where the two generated files go. run_static_baseline.py reads ./data
    "OUT_DIR": str(ROOT / "data"),
}

HEARTBEAT_SEC = 30.0      # append a progress line at least this often
STALL_SEC = 60.0          # no rows for this long -> print a STALLED warning
READ_BUFFER = 1 << 22     # 4 MB reads; fewer, larger round-trips to the share

# ===========================================================================
# What we keep
# ===========================================================================
COMORBIDITIES = [
    'Diabetes_Mellitus', 'Ischemic_Heart_Disease', 'Congestive_Heart_Failure',
    'Cancer_diagnosis_not_close', 'Hypertension', 'Cirrhosis', 'Demented_Patient',
    'Hemodyalisis', 'Peptic_Ulcer', 'PVD', 'TIA', 'Vascular_Disease',
]

# lowercase source name -> exact name run_static_baseline.py looks for.
# The two renames matter:
#   Sex -> sex             DemographicExtractor compares == 'sex' exactly; the KB
#                          calls it 'Sex', so without this every patient gets Sex=0.
#   Stroke_Ischemic -> Ischemic_Stroke
#                          the KB / knowledge_table name is Ischemic_Stroke (what
#                          the baseline wants); py_pipeline's config calls the same
#                          outcome Stroke_Ischemic. Accept either, emit one.
RAW_WANTED = {'birth_year': 'Birth_Year', 'sex': 'sex', 'date_ptira': 'Date_Ptira',
              'ischemic_stroke': 'Ischemic_Stroke', 'stroke_ischemic': 'Ischemic_Stroke'}
for _c in COMORBIDITIES:
    RAW_WANTED[_c.lower()] = _c

# Source spellings that differ from the name the model expects. Confirmed against
# the real concept_inventory.csv -- add here, never rename the model feature.
#   Hemodialysis -> Hemodyalisis   the export spells it correctly; COMORBIDITIES
#                                  and run_static_baseline.py carry the KB's
#                                  misspelling (KB 2700 id 37), so the feature
#                                  name must stay wrong and the input is
#                                  normalised to match it. 16,802 rows.
RAW_WANTED['hemodialysis'] = 'Hemodyalisis'

# Concepts whose Value must be a usable number (Age and Sex are computed from them).
RAW_NEEDS_NUMERIC = {'Birth_Year', 'sex'}

QA_WANTED = {
    'using_noac_absci_qa_pattern': 'Using_Noac_AbsCI_QA_pattern',
    'not_using_noacabsci_qa_pattern': 'Not_Using_NoacAbsCI_QA_pattern',
}

OUT_HEADER = ['PatientID', 'ConceptName', 'StartTime', 'EndTime', 'Value']

# Same alias table python_mode/run_tirp_pipeline.py uses (_COL_ALIASES). The three
# data-mediator files do NOT share one header: one ships 'Value ' with a trailing
# space, another uses PatientId/StartDateTime/EndDateTime.
COL_ALIASES = {
    'patientid': 'PatientID', 'pid': 'PatientID', 'eid': 'PatientID',
    'entityid': 'PatientID',
    'conceptname': 'ConceptName', 'concept': 'ConceptName',
    'starttime': 'StartTime', 'start': 'StartTime', 'startdatetime': 'StartTime',
    'endtime': 'EndTime', 'end': 'EndTime', 'enddatetime': 'EndTime',
    'value': 'Value', 'val': 'Value', 'statevalue': 'Value',
    'abstractionvalue': 'Value',
}


# ===========================================================================
# Logging -- every line is timestamped and appended, never overwritten, so the
# scrollback (and a screenshot of it) is a usable timeline.
# ===========================================================================
def say(msg=''):
    if msg:
        print(f'[{datetime.now():%H:%M:%S}] {msg}', flush=True)
    else:
        print(flush=True)


def human(n):
    return f'{n:,}'


def mb(n):
    return f'{n / 1e6:,.0f} MB'


def dur(sec):
    sec = int(sec)
    if sec < 60:
        return f'{sec}s'
    if sec < 3600:
        return f'{sec // 60}m{sec % 60:02d}s'
    return f'{sec // 3600}h{(sec % 3600) // 60:02d}m'


class Watch:
    """Heartbeat + stall detector for one file being streamed.

    A background thread reads two plain ints the reader keeps updating. When they
    stop moving it says so, loudly and with a duration -- which is the one thing
    a screenshot of a hung terminal needs to show.
    """

    def __init__(self, label, total_bytes, start_bytes=0, start_rows=0):
        self.label, self.total = label, total_bytes
        self.bytes, self.rows = start_bytes, start_rows
        self.base_bytes, self.base_rows = start_bytes, start_rows
        self.kept = 0
        # Read the globals here, not as default args -- --heartbeat/--stall-after
        # rebind them after this class is defined.
        self.heartbeat, self.stall_after = HEARTBEAT_SEC, STALL_SEC
        self.t0 = time.time()
        self._last_rows = start_rows
        self._last_move = self.t0
        self._last_beat = self.t0
        self._stall_announced = 0.0
        self._stop = threading.Event()
        self._thread = None

    # ---- called from the reader (hot path: two int stores) ----
    def update(self, nbytes, rows, kept):
        self.bytes, self.rows, self.kept = nbytes, rows, kept

    # ---- context manager ----
    def __enter__(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        return False

    def line(self, prefix=''):
        now = time.time()
        elapsed = now - self.t0
        did_bytes = self.bytes - self.base_bytes
        rate = did_bytes / elapsed if elapsed > 0 else 0
        pct = f'{100.0 * self.bytes / self.total:.1f}%' if self.total else '?'
        eta = ''
        if rate > 0 and self.total and self.bytes < self.total:
            eta = f'  eta {dur((self.total - self.bytes) / rate)}'
        return (f'{prefix}{self.label}  {human(self.rows)} rows  '
                f'{mb(self.bytes)} ({pct})  {rate / 1e6:.1f} MB/s  '
                f'kept {human(self.kept)}  elapsed {dur(elapsed)}{eta}')

    def _loop(self):
        while not self._stop.wait(2.0):
            now = time.time()
            if self.rows != self._last_rows:
                if self._stall_announced:
                    say(f'    RECOVERED -- reading again after '
                        f'{dur(now - self._last_move)} with no data')
                    self._stall_announced = 0.0
                self._last_rows = self.rows
                self._last_move = now
            stuck = now - self._last_move
            if stuck >= self.stall_after:
                # Re-announce every 60s so the newest line shows the real duration.
                if not self._stall_announced or (now - self._stall_announced) >= 60.0:
                    self._stall_announced = now
                    say(f'*** STALLED {dur(stuck)} -- no new rows.')
                    say(f'    file={self.label} row={human(self.rows)} '
                        f'byte={human(self.bytes)} of {human(self.total)}')
                    say('    The process is alive and waiting on the share, not '
                        'computing.')
                    say('    Safe to Ctrl-C / kill: progress is checkpointed and '
                        'the next run resumes.')
                continue
            if now - self._last_beat >= self.heartbeat:
                self._last_beat = now
                say('    ' + self.line())


# ===========================================================================
# Byte-exact line reader (binary, so offsets are real and resumable)
# ===========================================================================
def file_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def lines_from(fh, counter):
    """Yield decoded lines, adding each line's byte length to counter[0].

    Binary iteration is what makes the offset exact, which is what makes resume
    possible. csv.reader is happy with any iterable of strings, including one
    that spans a quoted newline across yields.
    """
    for raw in fh:
        counter[0] += len(raw)
        yield raw.decode('utf-8', 'replace')


def open_at(path, offset):
    fh = open(path, 'rb', buffering=READ_BUFFER)
    if offset:
        fh.seek(offset)
    return fh


def read_header(path):
    """Header row + the byte offset of the first data row."""
    with open(path, 'rb', buffering=READ_BUFFER) as fh:
        first = fh.readline()
        if not first:
            sys.exit(f'\nERROR: {path} is empty.')
        text = first.decode('utf-8-sig', 'replace')
        row = next(csv.reader([text]), [])
        return row, len(first)


def map_header(row, path):
    """Column name -> index, tolerating casing, spaces, underscores and a BOM."""
    cols = {c: None for c in OUT_HEADER}
    for i, name in enumerate(row):
        key = str(name).strip().lower().replace('\ufeff', '').replace(' ', '').replace('_', '')
        canon = COL_ALIASES.get(key)
        if canon and cols[canon] is None:
            cols[canon] = i
    missing = [c for c in ('PatientID', 'ConceptName', 'StartTime') if cols[c] is None]
    if missing:
        sys.exit(f'\nERROR: {path}\n  header is {row}\n'
                 f'  missing required column(s): {missing}')
    return cols


def cell(row, i):
    if i is None or i >= len(row):
        return ''
    return row[i].strip()


def as_number(text):
    """-> float, or None. True/False are accepted because the Mediator writes
    ordinal concepts that way and a boolean quality score is still 1/0."""
    t = text.strip()
    if not t:
        return None
    low = t.lower()
    if low == 'true':
        return 1.0
    if low == 'false':
        return 0.0
    try:
        return float(t)
    except ValueError:
        return None


def fmt_number(x):
    return str(int(x)) if float(x).is_integer() else repr(float(x))


def check_exists(paths, what):
    missing = [p for p in paths if not Path(p).exists()]
    if missing:
        sys.exit(f'\nERROR: {what} not found:\n  ' + '\n  '.join(str(m) for m in missing)
                 + '\n\nEdit CONFIG at the top of this script, or pass --input-all / '
                   '--abstractions.')


# ===========================================================================
# Checkpointing -- so a killed stall does not cost the whole scan
# ===========================================================================
class Checkpoint:
    """One JSON file holding per-source byte offsets, counters and output sizes.

    Only accepted when every source still has the same size and mtime, and the
    output files are at least as long as recorded -- otherwise the offsets would
    point into a different file and silently corrupt the result.
    """

    def __init__(self, path, sources, mode):
        self.path, self.mode = Path(path), mode
        self.sig = {str(s): [file_size(s), int(os.path.getmtime(s))] for s in sources}
        self.state = {}
        self.enabled = True

    def load(self):
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            say('  checkpoint unreadable -- starting fresh.')
            return None
        if data.get('mode') != self.mode or data.get('sig') != self.sig:
            say('  checkpoint does not match these files/mode -- starting fresh.')
            return None
        self.state = data.get('state', {})
        return self.state

    def save(self, state):
        if not self.enabled:
            return
        self.state = state
        tmp = self.path.with_suffix('.tmp')
        try:
            tmp.write_text(json.dumps({'mode': self.mode, 'sig': self.sig,
                                       'state': state}), encoding='utf-8')
            os.replace(tmp, self.path)
        except OSError as e:
            say(f'  WARNING: could not write checkpoint ({e}); resume disabled.')
            self.enabled = False

    def clear(self):
        try:
            if self.path.exists():
                self.path.unlink()
        except OSError:
            pass


def flush_out(fh):
    """Make the bytes real before recording the output size in a checkpoint."""
    if fh is None:
        return 0
    fh.flush()
    try:
        os.fsync(fh.fileno())
    except OSError:
        pass
    return fh.tell()


# ===========================================================================
# Pass 1 -- input_all_all_all.csv -> raw_patient_data.csv
# ===========================================================================
MAX_INVENTORY = 20000     # guard: stop growing the inventory if the column is dirty


def new_raw_stats():
    return {'total': 0, 'kept': 0, 'per_concept': {}, 'dropped_non_numeric': {},
            'date_lo': None, 'date_hi': None, 'patients': [],
            'synth_end': False, 'synth_value': False, 'header': [],
            'inventory': {}, 'inventory_full': False, 'renamed': {}}


def scan_input_all(path, writer=None, out_fh=None, max_rows=None,
                   ckpt=None, resume_state=None):
    st = resume_state or new_raw_stats()
    patients = set(st['patients'])
    header, data_start = read_header(path)
    cols = map_header(header, path)
    st['header'] = [h.strip() for h in header]
    st['synth_end'] = cols['EndTime'] is None
    st['synth_value'] = cols['Value'] is None

    total_bytes = file_size(path)
    offset = st.get('offset') or data_start
    if offset > data_start:
        say(f'  RESUMING at byte {human(offset)} of {human(total_bytes)} '
            f'({100.0 * offset / max(1, total_bytes):.1f}%), '
            f'{human(st["total"])} rows already scanned')

    counter = [offset]
    label = Path(path).name
    with Watch(label, total_bytes, offset, st['total']) as watch:
        say(f'  reading {label}  ({mb(total_bytes)})')
        with open_at(path, offset) as fh:
            r = csv.reader(lines_from(fh, counter))
            last_ckpt = time.time()
            for row in r:
                st['total'] += 1
                if max_rows and st['total'] > max_rows:
                    st['total'] -= 1
                    break

                name = cell(row, cols['ConceptName'])
                # Full inventory of what the file actually contains. This is what
                # turns "Hemodyalisis: 0 rows" from a dead end into an answer --
                # either the concept is genuinely absent, or it is spelled
                # differently and the near-miss report below names it.
                inv = st['inventory']
                if name in inv:
                    inv[name] += 1
                elif not st['inventory_full']:
                    if len(inv) >= MAX_INVENTORY:
                        st['inventory_full'] = True
                    else:
                        inv[name] = 1

                out_name = RAW_WANTED.get(name.lower())
                if out_name is not None:
                    pid = cell(row, cols['PatientID'])
                    start = cell(row, cols['StartTime'])
                    if pid and start:
                        end = cell(row, cols['EndTime']) or start
                        value = cell(row, cols['Value'])
                        if not value:
                            # No Value column, or a blank one. Comorbidities and
                            # events are presence-flags, so 1 is faithful;
                            # Birth_Year / sex are not, and the report says so.
                            value = '1'
                        if out_name in RAW_NEEDS_NUMERIC and as_number(value) is None:
                            # Would crash int(float(...)) in DemographicExtractor.
                            st['dropped_non_numeric'][out_name] = \
                                st['dropped_non_numeric'].get(out_name, 0) + 1
                        else:
                            st['kept'] += 1
                            st['per_concept'][out_name] = \
                                st['per_concept'].get(out_name, 0) + 1
                            if name != out_name:
                                # Record the alias hit so the report can show the
                                # rename actually fired, not just a row count.
                                ren = st['renamed'].setdefault(out_name, {})
                                ren[name] = ren.get(name, 0) + 1
                            patients.add(pid)
                            day = start[:10]
                            if st['date_lo'] is None or day < st['date_lo']:
                                st['date_lo'] = day
                            if st['date_hi'] is None or day > st['date_hi']:
                                st['date_hi'] = day
                            if writer is not None:
                                writer.writerow([pid, out_name, start, end, value])

                if (st['total'] & 0xFFF) == 0:   # ~every 4k rows: cheap, keeps the watchdog honest
                    watch.update(counter[0], st['total'], st['kept'])
                    now = time.time()
                    if ckpt is not None and now - last_ckpt >= HEARTBEAT_SEC:
                        last_ckpt = now
                        st['patients'] = sorted(patients)
                        st['offset'] = counter[0]
                        ckpt.save({'stage': 'raw', 'raw': st,
                                   'out_size': flush_out(out_fh)})
        watch.update(counter[0], st['total'], st['kept'])
        say('    ' + watch.line('done  '))

    st['patients'] = sorted(patients)
    st['offset'] = counter[0]
    st['done'] = True
    return st


# ===========================================================================
# Pass 2 -- data-mediator/*.csv -> df_Noac_QA.csv
# ===========================================================================
def new_qa_stats():
    return {'total': 0, 'kept': 0, 'per_concept': {}, 'per_file': {},
            'non_numeric': 0, 'vmin': None, 'vmax': None, 'date_lo': None,
            'date_hi': None, 'patients': [], 'headers': {}, 'files_done': [],
            'offset': 0}


def scan_abstractions(paths, writer=None, out_fh=None, max_rows=None,
                      ckpt=None, resume_state=None):
    st = resume_state or new_qa_stats()
    patients = set(st['patients'])

    for path in paths:
        name = Path(path).name
        header, data_start = read_header(path)
        cols = map_header(header, path)
        st['headers'][name] = [h.strip() for h in header]
        if cols['EndTime'] is None or cols['Value'] is None:
            sys.exit(f'\nERROR: {path}\n  header is {header}\n'
                     f'  abstraction files must have EndTime and Value.')
        if name in st['files_done']:
            say(f'  {name}: already complete (checkpoint) -- skipping')
            continue

        total_bytes = file_size(path)
        offset = st['offset'] if st['offset'] > data_start else data_start
        if offset > data_start:
            say(f'  RESUMING {name} at byte {human(offset)} of {human(total_bytes)}')
        counter = [offset]
        file_rows = 0

        with Watch(name, total_bytes, offset, st['total']) as watch:
            say(f'  reading {name}  ({mb(total_bytes)})')
            with open_at(path, offset) as fh:
                r = csv.reader(lines_from(fh, counter))
                last_ckpt = time.time()
                for row in r:
                    if max_rows and file_rows >= max_rows:
                        break
                    st['total'] += 1
                    file_rows += 1

                    out_name = QA_WANTED.get(cell(row, cols['ConceptName']).lower())
                    if out_name is not None:
                        pid = cell(row, cols['PatientID'])
                        start = cell(row, cols['StartTime'])
                        if pid and start:
                            num = as_number(cell(row, cols['Value']))
                            if num is None:
                                # NOACQualityExtractor does Value.sum()/len(); a
                                # string here corrupts the mean or raises.
                                st['non_numeric'] += 1
                            else:
                                st['kept'] += 1
                                st['per_concept'][out_name] = \
                                    st['per_concept'].get(out_name, 0) + 1
                                st['per_file'][name] = st['per_file'].get(name, 0) + 1
                                patients.add(pid)
                                st['vmin'] = num if st['vmin'] is None else min(st['vmin'], num)
                                st['vmax'] = num if st['vmax'] is None else max(st['vmax'], num)
                                day = start[:10]
                                if st['date_lo'] is None or day < st['date_lo']:
                                    st['date_lo'] = day
                                if st['date_hi'] is None or day > st['date_hi']:
                                    st['date_hi'] = day
                                if writer is not None:
                                    writer.writerow([pid, out_name, start,
                                                     cell(row, cols['EndTime']) or start,
                                                     fmt_number(num)])

                    if (st['total'] & 0xFFF) == 0:   # ~every 4k rows: cheap, keeps the watchdog honest
                        watch.update(counter[0], st['total'], st['kept'])
                        now = time.time()
                        if ckpt is not None and now - last_ckpt >= HEARTBEAT_SEC:
                            last_ckpt = now
                            st['patients'] = sorted(patients)
                            st['offset'] = counter[0]
                            ckpt.save({'stage': 'qa', 'qa': st,
                                       'out_size': flush_out(out_fh)})
            watch.update(counter[0], st['total'], st['kept'])
            say('    ' + watch.line('done  '))

        st['files_done'].append(name)
        st['offset'] = 0                       # next file starts at its own header
        st['patients'] = sorted(patients)
        if ckpt is not None:
            ckpt.save({'stage': 'qa', 'qa': st, 'out_size': flush_out(out_fh)})

    st['patients'] = sorted(patients)
    st['done'] = True
    return st


# ===========================================================================
# Reporting
# ===========================================================================
def report_raw(st):
    print('\n[1] Mediator INPUT  ->  raw_patient_data.csv')
    print(f'    header : {",".join(st["header"])}')
    if st['synth_end']:
        print('    NOTE   : no EndTime column -> EndTime = StartTime (point events).')
        print('             Comorbidity flags are unaffected; that is the case')
        print('             ComorbidityExtractor already handles.')
    if st['synth_value']:
        print('    *** WARNING: no Value column -> Value = 1 everywhere. That is')
        print('        correct for the comorbidity/event flags, but WRONG for')
        print('        Birth_Year and sex: every patient would get birth year 1')
        print('        (Age ~= 2019) and Sex = 1. Find the column, or a source that')
        print('        has it, before training on this.')
    print(f'    scanned {human(st["total"])} rows, kept {human(st["kept"])} '
          f'across {human(len(st["patients"]))} patients')
    if st['date_lo']:
        print(f'    kept rows span {st["date_lo"]} .. {st["date_hi"]}')

    print('\n    concept                          rows')
    print('    ' + '-' * 42)
    order = ['Birth_Year', 'sex'] + COMORBIDITIES + ['Ischemic_Stroke', 'Date_Ptira']
    problems, zeros = [], []
    for name in order:
        n = st['per_concept'].get(name, 0)
        flag = ''
        if n == 0:
            zeros.append(name)
            if name in ('Birth_Year', 'sex', 'Ischemic_Stroke'):
                problems.append(name)
                flag = '  <-- REQUIRED, MISSING'
            else:
                flag = '  <-- absent (feature will be all-zero)'
        print(f'    {name:<30s} {human(n):>8s}{flag}')
        for src, k in sorted((st.get('renamed') or {}).get(name, {}).items()):
            print(f'      ^ {human(k)} of these came from source name "{src}"')
    for name, n in sorted(st['dropped_non_numeric'].items()):
        print(f'    dropped {human(n)} {name} row(s) with a non-numeric Value')

    inv = st.get('inventory') or {}
    if inv:
        print(f'\n    the file contains {human(len(inv))} distinct ConceptNames'
              + (' (inventory capped)' if st.get('inventory_full') else ''))
    report_near_misses(zeros, inv)
    return problems


def report_near_misses(zeros, inventory):
    """For every concept we wanted but found 0 rows of, name the concepts that ARE
    present and look like it. A missing feature is either genuinely absent from
    the export or spelled differently -- this says which, instead of leaving it
    to guesswork."""
    if not zeros or not inventory:
        return
    import difflib
    names = list(inventory)
    lower = {n.lower(): n for n in names}
    print('\n    zero-row concepts -- what IS present that looks similar:')
    for want in zeros:
        w = want.lower()
        # substring hits first (Hemodyalisis vs Hemodialysis_state), then fuzzy
        hits = [n for n in names if w in n.lower() or n.lower() in w]
        for m in difflib.get_close_matches(w, list(lower), n=5, cutoff=0.7):
            if lower[m] not in hits:
                hits.append(lower[m])
        # also try the de-vowelled stem, which catches Hemodyalisis/Hemodialysis
        stem = ''.join(c for c in w if c not in 'aeiouy_')
        for n in names:
            if len(stem) > 4 and stem in ''.join(
                    c for c in n.lower() if c not in 'aeiouy_') and n not in hits:
                hits.append(n)
        if hits:
            for h in hits[:6]:
                print(f'      {want:<28s} ~ {h}  ({human(inventory[h])} rows)')
        else:
            print(f'      {want:<28s} nothing similar -- genuinely not in this export')


def write_inventory(path, inventory):
    """Dump every ConceptName + row count. Text cannot leave the room, so this
    stays on disk for you to grep rather than being printed."""
    if not inventory:
        return
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(['ConceptName', 'Rows'])
        for name, n in sorted(inventory.items(), key=lambda kv: -kv[1]):
            w.writerow([name, n])
    print(f'    full concept inventory -> {path}')


def verify_outputs(out_dir):
    """Inspect the two GENERATED files and say what is actually in them.

    Exists because a stale raw_patient_data.csv left in the output folder is
    indistinguishable from a freshly built one until you count its rows -- and
    the baseline will happily train on the stale one.
    """
    print('=' * 70)
    print('VERIFY -- what is actually in the generated files')
    print('=' * 70)
    ok = True
    for fname, wanted in (('raw_patient_data.csv', RAW_WANTED),
                          ('df_Noac_QA.csv', QA_WANTED)):
        path = Path(out_dir) / fname
        print(f'\n{fname}')
        if not path.exists():
            print('    MISSING -- this file was never written to this folder.')
            ok = False
            continue
        rows, patients, per_concept = 0, set(), {}
        lo = hi = None
        vmin = vmax = None
        with open(path, 'rb', buffering=READ_BUFFER) as fh:
            counter = [0]
            r = csv.reader(lines_from(fh, counter))
            header = next(r, [])
            cols = map_header(header, path)
            for row in r:
                rows += 1
                pid = cell(row, cols['PatientID'])
                if pid:
                    patients.add(pid)
                name = cell(row, cols['ConceptName'])
                per_concept[name] = per_concept.get(name, 0) + 1
                day = cell(row, cols['StartTime'])[:10]
                if day:
                    lo = day if lo is None or day < lo else lo
                    hi = day if hi is None or day > hi else hi
                if fname == 'df_Noac_QA.csv':
                    num = as_number(cell(row, cols['Value']))
                    if num is not None:
                        vmin = num if vmin is None else min(vmin, num)
                        vmax = num if vmax is None else max(vmax, num)
        print(f'    {path}')
        print(f'    {mb(file_size(path))}   {human(rows)} rows   '
              f'{human(len(patients))} patients   span {lo} .. {hi}')
        if vmin is not None:
            print(f'    Value range {vmin:g} .. {vmax:g}')
        for name, n in sorted(per_concept.items(), key=lambda kv: -kv[1]):
            mark = '' if name in set(wanted.values()) else '   <-- UNEXPECTED concept'
            print(f'      {name:<34s} {human(n):>10s}{mark}')
        unexpected = [n for n in per_concept if n not in set(wanted.values())]
        if unexpected:
            print('    *** This file was NOT written by make_baseline_inputs.py, or')
            print('        was written from a different source. Rebuild it.')
            ok = False
    print('\n' + '=' * 70)
    if ok:
        print('Both files are present and contain only expected concepts.')
        print('Now compare the patient counts above against the census summary --')
        print('far fewer patients than the census reported means a STALE file.')
    else:
        print('VERIFY FOUND A PROBLEM -- see above.')
    print('=' * 70)
    return ok


def report_qa(st):
    print('\n[2] Mediator OUTPUT  ->  df_Noac_QA.csv')
    for fname, header in st['headers'].items():
        print(f'    {fname:<24s} header: {",".join(header)}')
    print(f'    scanned {human(st["total"])} rows, kept {human(st["kept"])} '
          f'across {human(len(st["patients"]))} patients')

    print('\n    concept                              rows')
    print('    ' + '-' * 46)
    for name in sorted(set(QA_WANTED.values())):
        n = st['per_concept'].get(name, 0)
        flag = '  <-- MISSING' if n == 0 else ''
        print(f'    {name:<34s} {human(n):>8s}{flag}')
    if st['per_file']:
        print('    found in: ' + ', '.join(f'{f} ({human(n)})'
                                           for f, n in sorted(st['per_file'].items())))
    if st['kept']:
        print(f'    Value range {st["vmin"]:g} .. {st["vmax"]:g}   (expected 0 .. 1)')
        if st['vmin'] < 0 or st['vmax'] > 1:
            print('    *** WARNING: outside 0..1. The TAK declares these concepts')
            print('        numeric 0..1 -- a wider range means the export holds')
            print('        something else under this name. Check before training.')
        if st['date_lo']:
            print(f'    rows span {st["date_lo"]} .. {st["date_hi"]}')
    if st['non_numeric']:
        print(f'    dropped {human(st["non_numeric"])} row(s) with a non-numeric Value')
    return st['kept'] == 0


# ===========================================================================
# Main
# ===========================================================================
def open_out(path, resume_size):
    """Fresh file with a header, or reopen an existing one truncated to the last
    checkpointed size (anything past it was written after the last checkpoint and
    is not accounted for in the counters)."""
    if resume_size is not None and Path(path).exists() and file_size(path) >= resume_size:
        os.truncate(path, resume_size)
        say(f'  resuming {Path(path).name} at {mb(resume_size)}')
        return open(path, 'a', newline='', encoding='utf-8'), True
    fh = open(path, 'w', newline='', encoding='utf-8')
    csv.writer(fh).writerow(OUT_HEADER)
    return fh, False


def main():
    ap = argparse.ArgumentParser(
        description='Build raw_patient_data.csv + df_Noac_QA.csv from the '
                    'research-room CSVs.')
    ap.add_argument('--census', action='store_true',
                    help='Scan and report only. Writes nothing. RUN THIS FIRST.')
    ap.add_argument('--verify', action='store_true',
                    help='Inspect the two files in --out-dir and report rows, '
                         'patients and concepts. Catches a stale file left in the '
                         'output folder. Reads nothing from the share.')
    ap.add_argument('--input-all', default=None, help='Override CONFIG INPUT_ALL_CSV.')
    ap.add_argument('--abstractions', nargs='+', default=None,
                    help='Override CONFIG ABSTRACTION_CSVS (one or more paths).')
    ap.add_argument('--out-dir', default=None, help='Default: ./data')
    ap.add_argument('--max-rows', type=int, default=None, metavar='N',
                    help='Read only the first N data rows of each source. For a '
                         'fast dry run against the real files.')
    ap.add_argument('--no-resume', action='store_true',
                    help='Ignore any checkpoint and re-read from the beginning.')
    ap.add_argument('--skip-qa', action='store_true',
                    help='Do not touch the abstraction export or df_Noac_QA.csv. '
                         'Pass 1 only. Use when df_Noac_QA.csv is already correct '
                         'or the data-mediator export is unavailable. In --census '
                         'mode this is assumed automatically when the abstraction '
                         'files are missing, since a census writes nothing.')
    ap.add_argument('--heartbeat', type=float, default=HEARTBEAT_SEC, metavar='SEC',
                    help=f'Seconds between progress lines (default {HEARTBEAT_SEC:.0f}).')
    ap.add_argument('--stall-after', type=float, default=STALL_SEC, metavar='SEC',
                    help=f'Warn after this long with no rows (default {STALL_SEC:.0f}).')
    args = ap.parse_args()

    globals()['HEARTBEAT_SEC'] = args.heartbeat
    globals()['STALL_SEC'] = args.stall_after

    # Print something BEFORE anything can fail. A run that produces no output at
    # all then means the file never executed -- e.g. a paste that lost the
    # trailing `main()` call -- rather than a run that silently did nothing.
    say(f'make_baseline_inputs.py  (python {sys.version.split()[0]}, '
        f'{"verify" if args.verify else "census" if args.census else "build"} mode)')

    input_all = args.input_all or CONFIG['INPUT_ALL_CSV']
    abstractions = args.abstractions or CONFIG['ABSTRACTION_CSVS']
    out_dir = Path(args.out_dir or CONFIG['OUT_DIR'])
    # Display absolute, via abspath rather than resolve(): OUT_DIR defaults to the
    # SCRIPT's folder, not the working directory, so running from elsewhere writes
    # somewhere unexpected and the log has to show where. abspath keeps a mapped
    # drive as Z:\... -- resolve() would rewrite it to its \\server\share target.
    say(f'  input-all   : {os.path.abspath(input_all)}')
    say(f'  abstractions: {", ".join(os.path.abspath(a) for a in abstractions)}')
    say(f'  out-dir     : {os.path.abspath(out_dir)}')

    if args.verify:
        sys.exit(0 if verify_outputs(out_dir) else 1)

    check_exists([input_all], 'Mediator input table')

    # Pass 2 reads a DIFFERENT export (the Mediator OUTPUT) for one thing only:
    # the NOAC QA concepts. Pass 1 does not need it. Requiring it unconditionally
    # made a census of the input table impossible whenever the abstraction export
    # was elsewhere or gone -- a read-only scan blocked by files it never opens.
    skip_qa = args.skip_qa
    if not skip_qa:
        gone = [a for a in abstractions if not Path(a).exists()]
        if gone and args.census:
            # A census writes nothing, so degrade loudly instead of exiting: the
            # input-table half is the half that answers "what is in my data".
            say('  NOTE: abstraction export not found -- censusing the input '
                'table only.')
            for g in gone:
                say('        missing: %s' % os.path.abspath(g))
            say('        df_Noac_QA.csv will NOT be censused. Pass --abstractions '
                'to include it.')
            skip_qa = True
        else:
            check_exists(abstractions, 'Mediator abstraction export')
    if skip_qa:
        abstractions = []

    # Distinct checkpoint file: a pass-1-only run must never be mistaken for a
    # complete one, and Checkpoint keys on (files, mode).
    mode = ('census' if args.census else 'build') + ('_rawonly' if skip_qa else '')
    print('=' * 70)
    print('CENSUS -- scanning only, nothing will be written' if args.census
          else 'BUILDING run_static_baseline.py INPUTS')
    print('=' * 70)
    say(f'started {datetime.now():%Y-%m-%d %H:%M:%S}   '
        f'heartbeat {args.heartbeat:.0f}s   stall warning {args.stall_after:.0f}s')
    if args.max_rows:
        print(f'*** --max-rows {human(args.max_rows)}: partial scan, NOT a real build ***')

    out_dir.mkdir(parents=True, exist_ok=True)
    ckpt = Checkpoint(out_dir / f'.make_baseline_{mode}.checkpoint',
                      [input_all] + list(abstractions), mode)
    if args.max_rows:
        ckpt.enabled = False                   # a partial scan must never be resumed
    saved = None if (args.no_resume or args.max_rows) else ckpt.load()
    if args.no_resume:
        ckpt.clear()
    saved = saved or {}

    raw_state = saved.get('raw')
    qa_state = saved.get('qa')
    out_size = saved.get('out_size')

    # ---------------------------------------------------------------- census
    if args.census:
        if raw_state and raw_state.get('done'):
            say('  input table already scanned (checkpoint) -- skipping')
        else:
            raw_state = scan_input_all(input_all, None, None, args.max_rows,
                                       ckpt, raw_state)
            ckpt.save({'stage': 'qa', 'raw': raw_state, 'qa': qa_state})
        problems = report_raw(raw_state)
        write_inventory(out_dir / 'concept_inventory.csv',
                        raw_state.get('inventory') or {})

        if skip_qa:
            qa_missing = False
            print('\n[2] Mediator OUTPUT  ->  df_Noac_QA.csv')
            print('    SKIPPED -- abstraction export not read.')
        else:
            qa_state = scan_abstractions(abstractions, None, None, args.max_rows,
                                         ckpt, qa_state)
            ckpt.save({'stage': 'done', 'raw': raw_state, 'qa': qa_state})
            qa_missing = report_qa(qa_state)

        print('\n' + '=' * 70)
        if problems:
            print('BLOCKED: required concept(s) missing from the input table: '
                  + ', '.join(problems))
            print('Check the ConceptName spelling in your export against the list')
            print('in data/PUT_DATA_HERE.txt.')
        if qa_missing:
            print('BLOCKED: neither NOAC QA concept is in the abstraction export.')
            print('The data-mediator files do not carry Using_Noac_AbsCI_QA_pattern')
            print('or Not_Using_NoacAbsCI_QA_pattern. They would then have to be')
            print('recomputed with the Mediator -- tell me and we build that path.')
        if not problems and not qa_missing:
            if skip_qa:
                print('CENSUS PASSED for the input table. To write '
                      'raw_patient_data.csv only:')
                print('  python make_baseline_inputs.py --skip-qa --input-all '
                      '<path> --out-dir <dir>')
            else:
                print('CENSUS PASSED -- run without --census to write both files.')
            ckpt.clear()
        print('=' * 70)
        sys.exit(1 if (problems or qa_missing) else 0)

    # ----------------------------------------------------------------- build
    raw_out = out_dir / 'raw_patient_data.csv'
    qa_out = out_dir / 'df_Noac_QA.csv'

    if raw_state and raw_state.get('done'):
        say('  raw_patient_data.csv already complete (checkpoint) -- skipping')
    else:
        fh, resumed = open_out(raw_out, out_size if raw_state else None)
        try:
            raw_state = scan_input_all(input_all, csv.writer(fh), fh, args.max_rows,
                                       ckpt, raw_state if resumed else None)
        finally:
            flush_out(fh)
            fh.close()
        ckpt.save({'stage': 'qa', 'raw': raw_state, 'qa': None, 'out_size': None})
        out_size = None
    problems = report_raw(raw_state)
    write_inventory(out_dir / 'concept_inventory.csv',
                    raw_state.get('inventory') or {})
    print(f'    -> {raw_out}  ({file_size(raw_out) / 1e6:.1f} MB)')

    if skip_qa:
        qa_missing = False
        print('\n[2] Mediator OUTPUT  ->  df_Noac_QA.csv')
        print('    SKIPPED (--skip-qa) -- the existing file is left untouched.')
        if qa_out.exists():
            print(f'    kept: {qa_out}  ({file_size(qa_out) / 1e6:.1f} MB)')
        else:
            print('    *** and it does not exist: NOAC_Quality_Score /')
            print('        NOAC_On_Treatment will be NaN / 0 for every patient.')
    else:
        fh, resumed = open_out(qa_out, out_size if qa_state else None)
        try:
            qa_state = scan_abstractions(abstractions, csv.writer(fh), fh,
                                         args.max_rows, ckpt,
                                         qa_state if resumed else None)
        finally:
            flush_out(fh)
            fh.close()
        qa_missing = report_qa(qa_state)
        print(f'    -> {qa_out}  ({file_size(qa_out) / 1e6:.1f} MB)')

    what = 'raw_patient_data.csv' if skip_qa else 'BOTH FILES'
    print('\n' + '=' * 70)
    if problems:
        print('WROTE %s, BUT: required concept(s) missing -> %s'
              % (what, ', '.join(problems)))
    elif qa_missing:
        print('WROTE BOTH FILES, BUT df_Noac_QA.csv IS EMPTY.')
        print('NOAC_Quality_Score / NOAC_On_Treatment will be NaN / 0 for everyone.')
    else:
        print('DONE. Next:  python run_static_baseline.py --check')
        ckpt.clear()
    print('=' * 70)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        say('interrupted -- progress is checkpointed; rerun the same command to '
            'resume.')
        sys.exit(130)
    except SystemExit:
        raise
    except Exception:
        # Never exit silently: a bare traceback on stderr can be lost when the
        # console is redirected, so say it on stdout too and fail loudly.
        import traceback
        say('FAILED -- unhandled exception:')
        traceback.print_exc()
        sys.stdout.flush()
        sys.exit(1)
