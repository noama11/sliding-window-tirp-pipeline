# Getting this package into the room

Self-contained in `pipline3\try-tirp-prediction\`. The pattern-mining transfer's
`SETUP_ROOM.ps1`, `next.ps1`, `unpack.py`, `MANIFEST.txt`, `paste_order.txt` and
`drop\` in the pipeline **root** are never read or written — this transfer
creates its own copies of those names one level down, inside the new folder, and
the archive is flat so nothing escapes it.

The machinery is reused, not rebuilt: `make_drop_pred.py` imports
`sliding-window-tirp-pipeline/try-paste-py_pipeline/make_drop.py` and overrides
only `collect()`. Chunk sizing, the ASCII guard, the here-string guard,
`SETUP_ROOM.ps1` and `next.ps1` are inherited. That folder is not written to.

|  | |
|---|---|
| 7 files | 112.5 KB |
| zipped | 39.4 KB |
| **base64, at 40 KB/paste** | **2 chunks, 53.2 KB** |

## On this machine

```powershell
cd try-tirp-prediction\_drop
python make_drop_pred.py                 # -> out\drop\
..\..\sliding-window-tirp-pipeline\try-paste-py_pipeline\copy_part.ps1 -Setup
..\..\sliding-window-tirp-pipeline\try-paste-py_pipeline\copy_part.ps1   # twice
```

`--chunk-kb 20` gives 4 smaller pastes if 27 KB gets truncated.

## In the room

**`cd` into the new folder first** — `SETUP_ROOM.ps1` builds wherever it is run,
and pasting it at the root would collide with the mining transfer:

```
cd Z:\R10-Headquarters\R10-AF\Noam\prediction_model\pipline3\try-tirp-prediction
```

1. Paste `SETUP_ROOM.ps1` into PowerShell. It creates `drop\` with 2 empty chunk
   files and writes `next.ps1` and `unpack.py` — all inside this folder.
2. Twice: `.\next.ps1` → Ctrl+V → Ctrl+S → close.
3. `python unpack.py --clean`

Expect:

```
unpacked 8 files (52.5 KB of base64 -> 112.5 KB on disk)

manifest: 7 OK, 0 missing, 0 CORRUPT

removed drop/, next.ps1, paste_order.txt

OK: every file matches the manifest. Next:
    python precheck.py --data-dir ..\data --results-dir ..\results
```

`--clean` leaves only the 7 package files plus `MANIFEST.txt` and `unpack.py`.
Every command uses `..\data` and `..\results` because the folder sits one level
below them.

If a chunk arrives short it is named and **nothing is written**; re-queue it with
`python unpack.py --reset`, then re-copy that one with `copy_part.ps1 2`.

## Why the code is pure ASCII

`make_drop_pred.py` refuses to build if any shipped `.py` or `.yaml` contains a
non-ASCII byte. These scripts exist to be read off the screen and screenshotted,
and the room's console is not guaranteed to be cp1252 — on cp862 (DOS Hebrew) a
printed em dash raises `UnicodeEncodeError` and kills the script part-way
through the very output being captured. 30 em dashes were removed for this
reason. `README.md` is exempt; it is read in an editor, never printed.

## Rehearsed

Full round trip on 2026-08-14 into a simulated `pipline3\` that already held a
mining transfer's `SETUP_ROOM.ps1` / `next.ps1` / `unpack.py` / `MANIFEST.txt` /
`paste_order.txt` / `drop\` in the root. `SETUP_ROOM.ps1` run under **Windows
PowerShell 5.1** (5.1.26100.8875), not pwsh 7:

- both chunks pasted with CRLF, one with a UTF-8 BOM and a trailing blank line —
  both decode; whitespace is stripped, not trusted
- `manifest: 7 OK, 0 missing, 0 CORRUPT`; all 7 files byte-identical to this
  folder's parent after CRLF→LF
- **every root file unchanged**, byte for byte
- a truncated chunk named itself (`p02.b64: TRUNCATED or altered`) and wrote
  nothing, exit 1
- extracted copy runs under `PYTHONIOENCODING=cp862` and `cp1255`: `precheck.py`
  reaches its `VERDICT STOP` cleanly, `convert_and_match.py --dry-run` prints the
  full 12-window plan, exit codes correct

Not rehearsed: the training and SHAP paths, which need `xgboost` and `shap`.
Those run for the first time in the room, at step 5 of the parent README.
