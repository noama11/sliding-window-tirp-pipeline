"""
generate_synthetic_data.py
===============================================================================
Synthetic-data generator for scale-rehearsing python_mode/run_tirp_pipeline.py
BEFORE it is ever pasted into the real air-gapped research room.

THIS IS LOCAL / REMOTE-DESKTOP TOOLING ONLY. It never gets pasted into the room
and is not part of the room deliverable.

Produces files matching the shapes python_mode/run_tirp_pipeline.py actually
reads (see RESEARCH_ROOM.md Sec 5.3/7 and python_mode/run_tirp_pipeline.py's
CONFIG block):

    <out>/input_all_all_all.csv            3 cols: PatientID,ConceptName,StartTime
                                            (used ONLY for patient/cohort selection --
                                            confirmed by run_tirp_pipeline.py's own
                                            comment: "input_all_all_all has no
                                            Value/EndTime columns anyway")
    <out>/data-mediator/Beta_Blokers.csv   5 cols, canonical header
    <out>/data-mediator/Rest_of_Data.csv   5 cols, header's last column is 'Value '
                                            WITH A TRAILING SPACE -- reproduces the
                                            real-world quirk documented in
                                            RESEARCH_ROOM.md Sec 7
    <out>/data-mediator/Trends.csv         5 cols, header uses PatientId/StartDateTime/
                                            EndDateTime -- exercises the driver's
                                            _COL_ALIASES casing/spelling tolerance

Two tiers (Tier 2 is derived from Tier 1's config by a fixed scale factor, so they
can never silently drift apart):
    --tier 1   ~8,000 patients,  ~1.6 GB total  -- fast, for debugging the generator
                                                    and the pipeline mechanics
    --tier 2   ~100,000 patients, ~20 GB total  -- the real room-scale rehearsal

Concept names are read directly out of python_mode/run_tirp_pipeline.py's CONFIG
dict via AST parsing (not by executing the file, and not by retyping the list here)
so this generator can never drift from the real 68-concept list it is testing
against. A configurable number of extra "filler" concept names are added on top so
the pipeline's concept filter is genuinely exercised (not a no-op that "passes"
just because every concept in the file happens to be a configured one).

Usage:
    python generate_synthetic_data.py --tier 1 --out ./synthetic_tier1
    python generate_synthetic_data.py --tier 2 --out D:\\tirp_scale_test

Then point a copy of the pipeline's CONFIG (see run_scale_test.py in this same
folder) at:
    INPUT_ALL_CSV    = <out>/input_all_all_all.csv
    ABSTRACTION_CSVS = [<out>/data-mediator/Beta_Blokers.csv,
                        <out>/data-mediator/Rest_of_Data.csv,
                        <out>/data-mediator/Trends.csv]
"""

import argparse
import ast
import csv
import os
import random
import shutil
import sys
import time
from datetime import datetime, timedelta

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PIPELINE_PATH = os.path.normpath(
    os.path.join(SCRIPT_DIR, "..", "..", "python_mode", "run_tirp_pipeline.py")
)

# Fixed -> regenerating the same tier always produces the same dataset (byte-identical
# modulo timing-dependent things like file mtimes), so scale-test runs are comparable.
SEED = 20260710

# ---------------------------------------------------------------------------
# Sizing. Tier 2 approximates the room's real confirmed file sizes
# (RESEARCH_ROOM.md Sec 7/8): input_all_all_all~14GB, Rest_of_Data~5GB,
# Trends~1GB, Beta_Blokers~17MB, ~100,000 patients. Tier 1 is Tier 2 scaled down
# by TIER1_SCALE for fast iteration -- do NOT hardcode Tier-1 numbers separately,
# derive them, so the two tiers can never silently diverge in shape.
# ---------------------------------------------------------------------------
TIER1_SCALE = 0.08  # ~8,000 patients, ~1.6 GB total

TIER2 = {
    "patients": 100_000,
    "target_bytes": {
        "input": 14_000_000_000,
        "beta": 17_000_000,
        "rest": 5_000_000_000,
        "trends": 1_000_000_000,
    },
}

# Rough bytes/row, used only to convert a target file size into a target row count.
# Actual output size will land within roughly +/-20% of the target -- that's fine,
# this is a scale rehearsal, not a byte-exact reproduction.
BYTES_PER_ROW_3COL = 74   # PatientID(32 hex) + ConceptName(~20) + StartTime(19) + seps
BYTES_PER_ROW_5COL = 113  # + EndTime(19) + Value(~8)

N_FILLER_CONCEPTS = 300          # non-configured concept names, to exercise the concept filter
STROKE_CONCEPT = "Stroke_Ischemic"

# ~5% of patients get exactly one Stroke_Ischemic event inside the 12 default Y-windows
# (2012-2023, see generate_windows() in run_tirp_pipeline.py -- K=2,Y=1,STEP=1,START=2010
# means the Y-windows partition 2012-01-01..2023-12-31 into 12 consecutive 1-year spans).
# This fraction is deliberately elevated well above real stroke incidence so every
# window's YES cohort is non-trivial even at Tier 1's smaller patient count.
INWINDOW_STROKE_FRACTION = 0.05
# A smaller trickle gets their event OUTSIDE 2012-2023 -- these patients must never
# become a YES for any default window, but must also be correctly EXCLUDED from the NO
# pool (get_no_stroke_patients selects patients who never had the event, at ANY time) --
# exercises that boundary-filtering path specifically.
OUTOFWINDOW_STROKE_FRACTION = 0.005

WINDOW_LO, WINDOW_HI = datetime(2012, 1, 1), datetime(2023, 12, 31)
FULL_LO, FULL_HI = datetime(2005, 1, 1), datetime(2024, 10, 8)
ABSTRACTION_LO = datetime(2010, 1, 1)  # K-windows start at 2010


# =============================================================================
# CONCEPT NAMES -- read from python_mode/run_tirp_pipeline.py, never retyped here
# =============================================================================

def load_concept_names(pipeline_path):
    """Extract CONFIG["CONCEPT_NAMES"] from run_tirp_pipeline.py via AST (no execution,
    no re-typing the list -- so this generator can never drift from the real config)."""
    with open(pipeline_path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=pipeline_path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "CONFIG" for t in node.targets
        ):
            for k, v in zip(node.value.keys, node.value.values):
                if isinstance(k, ast.Constant) and k.value == "CONCEPT_NAMES":
                    return list(ast.literal_eval(v))
    raise RuntimeError(f"Could not find CONFIG['CONCEPT_NAMES'] in {pipeline_path}")


def split_concepts_by_file(concept_names):
    """Partition the 68 real concepts across the 3 abstraction files, mirroring what
    the file NAMES imply (an inference, not confirmed against real room data -- if the
    real split differs, it doesn't matter for the rehearsal: python_mode reads all 3
    files' rows into one combined pool regardless of which file a concept came from)."""
    beta_kw = ("atenolol", "bisoprolol", "carvedilol", "metoprolol", "propranolol")
    beta, trends, rest = [], [], []
    for c in concept_names:
        cl = c.lower()
        if any(k in cl for k in beta_kw):
            beta.append(c)
        elif cl.endswith("_trend"):
            trends.append(c)
        else:
            rest.append(c)
    return beta, trends, rest


# =============================================================================
# HELPERS
# =============================================================================

def _hex_id(rng):
    """32-hex-char PatientID, matching the 'long hex strings' format documented for
    the real room data (RESEARCH_ROOM.md Sec 7)."""
    return "%032x" % rng.getrandbits(128)


def generate_patient_ids(n, rng):
    return [_hex_id(rng) for _ in range(n)]


def _random_date(rng, lo, hi):
    delta = (hi - lo).days
    if delta <= 0:
        return lo
    d = lo + timedelta(days=rng.randint(0, delta))
    return d.replace(hour=rng.randint(0, 23), minute=rng.choice([0, 15, 30, 45]), second=0)


def _row_count(rng, mean):
    """Approximate, illustrative row-count draw (NOT epidemiologically realistic) --
    most patients get close to `mean` rows, a small fraction ("heavy users") get a
    multiple of that, so peak-vs-typical memory/row patterns get exercised."""
    base = int(mean)
    frac = mean - base
    extra = 1 if rng.random() < frac else 0
    spike = rng.randint(0, int(mean * 3)) if rng.random() < 0.05 else 0
    return max(0, base + extra + spike)


def assign_stroke_patients(patient_ids, rng):
    """Returns {patient_id: stroke_event_datetime} for the subset of patients who get
    exactly one Stroke_Ischemic event -- most inside the Y-window range (so every
    window's YES cohort is non-trivial), a trickle outside it (boundary-filtering
    exercise, and these must still be excluded from the NO pool)."""
    n = len(patient_ids)
    n_in = max(1, int(n * INWINDOW_STROKE_FRACTION))
    n_out = max(1, int(n * OUTOFWINDOW_STROKE_FRACTION))
    in_window = rng.sample(patient_ids, n_in)
    remaining = [p for p in patient_ids if p not in set(in_window)]
    out_window = rng.sample(remaining, min(n_out, len(remaining)))

    dates = {}
    for p in in_window:
        dates[p] = _random_date(rng, WINDOW_LO, WINDOW_HI)
    for p in out_window:
        if rng.random() < 0.5:
            dates[p] = _random_date(rng, FULL_LO, WINDOW_LO - timedelta(days=1))
        else:
            dates[p] = _random_date(rng, WINDOW_HI + timedelta(days=1), FULL_HI)
    return dates


def _header_variant(style):
    if style == "trailing_space":
        # Reproduces the real quirk noted in RESEARCH_ROOM.md Sec 7: 'Value ' (trailing
        # space) on the last column -- must be handled by _norm_columns in the driver.
        return ["PatientID", "ConceptName", "StartTime", "EndTime", "Value "]
    if style == "aliased":
        # Exercises _COL_ALIASES: PatientId/StartDateTime/EndDateTime all map back to
        # PatientID/StartTime/EndTime.
        return ["PatientId", "ConceptName", "StartDateTime", "EndDateTime", "Value"]
    return ["PatientID", "ConceptName", "StartTime", "EndTime", "Value"]


def check_disk_space(out_dir, target_bytes):
    """Abort BEFORE writing the big files if there isn't enough room, rather than
    filling the disk mid-run. safety_factor covers CSV row-overhead variance; it does
    NOT cover the pipeline's later _prefilter_abstractions scratch cache -- see
    README.md for that separate budget."""
    total_needed = sum(target_bytes.values())
    safety_factor = 1.3
    os.makedirs(out_dir, exist_ok=True)
    free = shutil.disk_usage(out_dir).free
    needed = int(total_needed * safety_factor)
    if free < needed:
        sys.exit(
            f"Not enough free disk space at {out_dir}: need ~{needed / 1e9:.1f} GB "
            f"(target data {total_needed / 1e9:.1f} GB x {safety_factor} safety factor), "
            f"have {free / 1e9:.1f} GB free.\n"
            f"Free up space, or pass --out pointing at a drive with more room."
        )


# =============================================================================
# WRITERS -- streaming, patient-by-patient, so generation itself stays O(1 patient)
# in RAM regardless of target dataset size.
# =============================================================================

def write_input_all(path, patient_ids, concept_universe, stroke_dates, target_rows, rng):
    """3-col PatientID,ConceptName,StartTime. Full concept universe (68 configured +
    filler) is used for background noise -- deliberately EXCLUDING STROKE_CONCEPT from
    that random pool, so the only Stroke_Ischemic rows are the deterministic ones from
    `stroke_dates`, keeping exact control over which patients are YES-eligible."""
    mean = max(0.0, target_rows / len(patient_ids))
    n_written = 0
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["PatientID", "ConceptName", "StartTime"])
        for pid in patient_ids:
            if pid in stroke_dates:
                w.writerow([pid, STROKE_CONCEPT, stroke_dates[pid].strftime("%Y-%m-%d %H:%M:%S")])
                n_written += 1
            k = _row_count(rng, mean)
            for _ in range(k):
                c = concept_universe[rng.randrange(len(concept_universe))]
                dt = _random_date(rng, FULL_LO, FULL_HI)
                w.writerow([pid, c, dt.strftime("%Y-%m-%d %H:%M:%S")])
            n_written += k
    return n_written


def write_abstraction_file(path, patient_ids, concept_pool, target_rows, rng, header_style):
    """5-col abstraction file. EndTime is drawn across the K-window range (2010-2024)
    so windows across the whole schedule get populated; StartTime is a short interval
    before EndTime (0-30 days), matching the real state/trend abstraction shape."""
    mean = max(0.0, target_rows / len(patient_ids))
    headers = _header_variant(header_style)
    n_written = 0
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(headers)
        for pid in patient_ids:
            k = _row_count(rng, mean)
            for _ in range(k):
                c = concept_pool[rng.randrange(len(concept_pool))]
                end = _random_date(rng, ABSTRACTION_LO, FULL_HI)
                start = end - timedelta(days=rng.randint(0, 30))
                value = rng.choice(["True", "False", str(rng.randint(0, 200))])
                w.writerow([pid, c,
                            start.strftime("%Y-%m-%d %H:%M:%S"),
                            end.strftime("%Y-%m-%d %H:%M:%S"),
                            value])
            n_written += k
    return n_written


# =============================================================================
# MAIN
# =============================================================================

def _make_tiers():
    tier2 = TIER2
    tier1 = {
        "patients": max(1, round(tier2["patients"] * TIER1_SCALE)),
        "target_bytes": {k: max(1, round(v * TIER1_SCALE)) for k, v in tier2["target_bytes"].items()},
    }
    return {1: tier1, 2: tier2}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tier", type=int, choices=(1, 2), default=1,
                     help="1 = ~8k patients/~1.6GB fast-iterate tier; 2 = ~100k patients/~20GB full rehearsal")
    ap.add_argument("--out", default=None, help="output directory (default: ./synthetic_tier<N> next to this script)")
    ap.add_argument("--pipeline", default=DEFAULT_PIPELINE_PATH,
                     help="path to python_mode/run_tirp_pipeline.py, to read CONCEPT_NAMES from")
    args = ap.parse_args()

    cfg = _make_tiers()[args.tier]
    out_dir = args.out or os.path.join(SCRIPT_DIR, f"synthetic_tier{args.tier}")
    os.makedirs(out_dir, exist_ok=True)
    med_dir = os.path.join(out_dir, "data-mediator")
    os.makedirs(med_dir, exist_ok=True)

    print(f"[gen] tier={args.tier} patients={cfg['patients']:,} "
          f"target_total={sum(cfg['target_bytes'].values()) / 1e9:.2f} GB -> {out_dir}")
    check_disk_space(out_dir, cfg["target_bytes"])

    print(f"[gen] loading CONCEPT_NAMES from {args.pipeline}")
    concept_names = load_concept_names(args.pipeline)
    print(f"[gen] {len(concept_names)} real concepts loaded")

    filler = [f"Filler_Concept_{i:04d}" for i in range(N_FILLER_CONCEPTS)]
    beta_real, trends_real, rest_real = split_concepts_by_file(concept_names)
    n = N_FILLER_CONCEPTS
    beta_pool = beta_real + filler[: n // 10]
    trends_pool = trends_real + filler[n // 10: n // 10 + n * 3 // 10]
    rest_pool = rest_real + filler[n // 10 + n * 3 // 10:]
    full_universe = concept_names + filler  # STROKE_CONCEPT deliberately NOT included

    print(f"[gen] concept split: beta={len(beta_pool)} trends={len(trends_pool)} rest={len(rest_pool)} "
          f"(input-file universe={len(full_universe)})")

    patient_ids = generate_patient_ids(cfg["patients"], random.Random((SEED, "patients")))
    print(f"[gen] {len(patient_ids):,} patient IDs generated")

    stroke_dates = assign_stroke_patients(patient_ids, random.Random((SEED, "stroke")))
    n_inwin = sum(1 for d in stroke_dates.values() if WINDOW_LO <= d <= WINDOW_HI)
    print(f"[gen] {len(stroke_dates):,} patients assigned a Stroke_Ischemic event "
          f"({n_inwin:,} in-window -> ~{n_inwin / 12:.0f}/window average, "
          f"{len(stroke_dates) - n_inwin:,} out-of-window)")

    t0 = time.time()
    input_path = os.path.join(out_dir, "input_all_all_all.csv")
    target_rows_input = max(1, cfg["target_bytes"]["input"] // BYTES_PER_ROW_3COL)
    n_rows = write_input_all(input_path, patient_ids, full_universe, stroke_dates,
                              target_rows_input, random.Random((SEED, "input")))
    print(f"[gen] {input_path}: {n_rows:,} rows, {os.path.getsize(input_path) / 1e9:.2f} GB "
          f"({time.time() - t0:.0f}s)")

    for name, pool, style, key in (
        ("Beta_Blokers.csv", beta_pool, "canonical", "beta"),
        ("Rest_of_Data.csv", rest_pool, "trailing_space", "rest"),
        ("Trends.csv", trends_pool, "aliased", "trends"),
    ):
        t0 = time.time()
        path = os.path.join(med_dir, name)
        target_rows = max(1, cfg["target_bytes"][key] // BYTES_PER_ROW_5COL)
        n_rows = write_abstraction_file(path, patient_ids, pool, target_rows,
                                         random.Random((SEED, key)), header_style=style)
        print(f"[gen] {path}: {n_rows:,} rows, {os.path.getsize(path) / 1e9:.2f} GB "
              f"({time.time() - t0:.0f}s)")

    print("[gen] DONE. Point run_scale_test.py's CONFIG at:")
    print(f"        INPUT_ALL_CSV    = {input_path}")
    print(f"        ABSTRACTION_CSVS = [{med_dir}\\Beta_Blokers.csv, "
          f"{med_dir}\\Rest_of_Data.csv, {med_dir}\\Trends.csv]")


if __name__ == "__main__":
    main()
