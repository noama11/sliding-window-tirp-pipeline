# Project instructions

- Read `STATUS.md` first. Current step: `exp_single_window_strict_k7y3/GUIDE.md`.
- The code runs in an air-gapped research room, not on this laptop. Claude's shell and file tools reach only the laptop.
- **Before giving or running any command for the room, read `REMOTE_DESKTOP.md`**: approval status, screenshot loop, folder map, safety rules.
- Text goes laptop -> room by paste only. Patient data must never leave the room, including in screenshots.
- Every new file gets one line in `PROJECT_STRUCTURE.md`.

## How to work with the user

- **Short and clear answers:** what happened (1 line), one command, what to expect. Details only on request.
- **After EVERY room step the user reports, update the docs and commit, unasked:** `STATUS.md` (TODO + §1 + run section: commands, logs, numbers, files, failures and fixes), the experiment's `GUIDE.md` ("WE ARE HERE"), `HISTORY.md` §D when a phase ends, `PROJECT_STRUCTURE.md` for any new host or room file.
- **Everything for the paper goes to `paper/`, unasked:** save each result the user sends in `paper/inbox/`, copy its numbers to `paper/RESULTS.md` or `METHODS.md`, update the checklist in `paper/README.md`. Group numbers only: no patient rows or IDs, no groups under 10 people.
- **Patterns come only from our Mediator + KarmaLego pipeline** (user, 2026-12-26): no hand-picked sequences. Discuss any change to the mining setup with the user BEFORE running it.
- **One script, one command:** every analysis is a single end-to-end script that saves each result as it finishes and resumes when the same command is run again.
- Put every room command block on the clipboard (`Set-Clipboard`).
- These docs are the only record of the room. Claude never sees it directly, so if the room disagrees with them, the room wins: fix the docs.

## Room lessons (learned the hard way, see `STATUS.md` §5k)

- Every command block starts with `pushd "\\10.100.117.220\Projects$\R10-Headquarters\R10-AF\Noam\prediction_model\pipline3\..."` (`pipline3`, no "e").
- Drive letters from `pushd` change every time, and `Z:` can vanish after a reboot. Saved commands and `.bat` files use the UNC path, never `V:`/`Y:`/`Z:`.
- `python -c` and `powershell -Command` started from a pushd drive do not resolve `..\`: use full UNC paths inside them (single quotes in PowerShell so `$` stays literal).
- Long jobs have died silently, with no traceback. Keep the job's CMD window open, disconnect (never log off), and resume with `--resume`. Check progress from a second window.
- One paste into the room carries about 6,000 characters. Bigger files go in parts of whole lines, then `Get-FileHash` against the host's CRLF sha256.
- The room has more than one computer, and `tasklist` sees only the current one.
