## Data for predciton

- we create a new data folder called - "data_full" with all of the patients .
- be carful from the csv with 5000 pateitns only , its called - raw_patient_data.csv - in "data" folder
- to run the prediction with the right data path with all of the patients:
  `python predict_with_patterns.py --data-dir ..\..\data_full --check`

## STATIC MODEL data :

**Path:**
`\\10.100.117.220\Projects$\R10-Headquarters\R10-AF\Noam\prediction_model\only_static\data_full_clean_v2`

**Files:**

- `concept_inventory`
- `df_Noac_QA`
- `raw_patient_data`

## NAVIGATE in research room

- pushd "\\10.100.117.220\Projects$\R10-Headquarters\R10-AF\Noam\prediction_model\only_static"

# Input and Pipeline Status

**Last updated:** 2026-08-05

## 1. Input file

The correct input for the TIRP pipeline is the original full export:

```text
input_all_all_all.csv
```

Do **not** use the output of:

```text
stroke_static_baseline\make_baseline_inputs.py
```

The baseline output contains only a small set of static concepts, renames the stroke outcome, and may synthesize missing values. The TIRP pipeline requires the complete event history.

The file was located at:

```text
Y:\R10-Headquarters\R10-AF\Noam\prediction_model\pipeline3\data\input_all_all_all.csv
```

File size:

```text
14,174,130,103 bytes
```

It was renamed without copying the 14 GB file:

```cmd
ren ".\data\input_all_all_all.csv" "raw_events.csv"
```

Current input path:

```text
.\data\raw_events.csv
```

---

## 2. CSV structure

The pipeline expects these five columns:

```csv
PatientID,ConceptName,StartTime,EndTime,Value
```

Python inspection showed that the actual final header contains a trailing space:

```python
["'PatientID'", "'ConceptName'", "'StartTime'", "'EndTime'", "'Value '"]
```

Therefore, accessing:

```python
d["Value"]
```

originally caused:

```text
KeyError: 'Value'
```

---

## 3. Code change made

File changed:

```text
pyengine\mediator\engine.py
```

Inside `load_raw_csv()`, the CSV headers are now normalized:

```python
def load_raw_csv(self, path):
    buckets = {}

    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)

        # Normalize headers because the source export may contain trailing spaces.
        reader.fieldnames = [name.strip() for name in reader.fieldnames]

        for d in reader:
            name = d["ConceptName"].strip()
            cid = self.name2id.get(name) or self._name2id_lower.get(name.lower())

            if cid is None:
                continue

            pid = str(d["PatientID"]).strip()

            di = DataInstance(
                pid,
                name,
                _parse_ts(d["StartTime"]),
                _parse_ts(d["EndTime"]),
                str(d["Value"]).strip(),
            )

            buckets.setdefault((pid, cid), []).append(di)

    for key, lst in buckets.items():
        lst.sort(key=lambda x: x.start)

    self.raw = buckets
```

Syntax validation passed:

```cmd
python -m py_compile ".\pyengine\mediator\engine.py"
```

No output means the Python syntax is valid.

---

## 4. Timezone

The machine originally used:

```text
FLE Standard Time
```

It was changed because the pipeline reproduces the .NET local-to-UTC window conversion:

```cmd
tzutil /s "Israel Standard Time"
tzutil /g
```

Confirmed output:

```text
Israel Standard Time
```

---

## 5. Successful single-patient test

Command:

```cmd
python one_patient.py "0x00042547B856959526A9AFC6D5465808E437F44" --data-dir ".\data"
```

Successful output:

```text
patient: ... -- 99 raw rows over 99 concepts
knowledge base id 2700
TAK KB 2700: using pre-parsed tak_2700.json

MEDIATOR: 273 computable concepts -> 58 abstraction rows in 0.5s
concepts produced: 26 distinct
```

Output file:

```text
workspace\one_patient\abstractions.csv
```

This confirms that:

- `raw_events.csv` is readable.
- Header normalization works.
- KB 2700 loads successfully.
- The Mediator produces abstractions.
- The Python 3.9 pipeline can process a real patient.

---

## 6. Planned windows

The pipeline defines 13 sliding windows:

```text
K=[2010-2012], Y=[2012-2013]
...
K=[2022-2024], Y=[2024-2025]
```

Configuration:

```text
K = 2 years
Y = 1 year
Step = 1 year
```

List command:

```cmd
python run_pipeline.py --list-windows
```

A specific window is selected using its K start year:

```cmd
python run_pipeline.py --data-dir ".\data" --window 2010
```

---

## 7. First full-window attempt

Command:

```cmd
python run_pipeline.py --data-dir ".\data" --window 2010
```

Window:

```text
K=[2010-2012]
Y=[2012-2013]
```

Successful preparation output:

```text
indexed 88547 patients, 55668 Stroke_Ischemic events in 356s

YES (stroke in Y): 2590 patients
NO (never stroke): 7770 patients
```

The NO cohort is exactly three times the YES cohort:

```text
7770 = 3 x 2590
```

Additional preparation output:

```text
YES cohort: 3613428 raw rows for 2590 patients
NO cohort: 10598536 raw rows for 7770 patients
data prep: 869s
```

---

## 8. Current blocking issue

The first full-window run stopped during the Mediator stage with:

```text
ValueError: unparseable timestamp ''
```

The failure occurs because some event rows contain a valid `StartTime` but an
empty `EndTime`.

Inspection of:

```text
workspace\run_data\YES\mediator_raw_events.csv
```

found exactly:

```text
total bad: 2313
```

Breakdown:

```text
Bleeding                                  829
Hemorrhage                                649
Nontraumatic_Intracerebral_Hemorrhage     561
Gastritis_And_Duodenitis                   181
Other_Nontraumatic_Hemorrhage               50
Nontraumatic_Subarachnoid_Hemorrhage        43
                                         ----
Total                                    2313
```

All problematic rows have this structure:

```text
StartTime missing: False
EndTime missing:   True
Value:             True
```

Example shape:

```csv
PatientID,Bleeding,2014-01-26 23:55:56.000,,True
```

This shows that the header-normalization fix worked. The remaining problem is
specifically event-like rows with a missing `EndTime`.

No automatic fix has been applied yet. We still need to determine whether these
six concepts should be represented as point events using:

```text
EndTime = StartTime
```

Before changing the code, the same check should also be performed on the NO
cohort.
