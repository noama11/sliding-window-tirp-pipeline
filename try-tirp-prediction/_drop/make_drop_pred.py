r"""Pack try-tirp-prediction into pasteable base64 chunks, for the research room.

The room takes TEXT ONLY. The transfer machinery for that already exists, is
rehearsed under PowerShell 5.1, and is not duplicated here: this imports
`sliding-window-tirp-pipeline/try-paste-py_pipeline/make_drop.py` and overrides
the ONE bundle-specific function in it (`collect`). Chunk sizing, the ASCII
guard, the here-string guard, SETUP_ROOM.ps1 and next.ps1 all come from there
unchanged, so a fix to the transfer path is inherited rather than re-applied.

    python make_drop_pred.py                 # default 40 KB per paste
    python make_drop_pred.py --chunk-kb 20   # smaller pastes, more of them

Output lands in out/drop/. Nothing outside this folder is written to.

SETUP_ROOM.ps1 is run from INSIDE the room's own
`pipline3\try-tirp-prediction\` folder, and the archive is flat, so the whole
transfer -- drop\, next.ps1, unpack.py, MANIFEST.txt and the package itself --
is self-contained there. It cannot touch the pattern-mining transfer's files of
the same names in the pipeline root.
"""

import argparse
import base64
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.normpath(os.path.join(HERE, os.pardir))
OUT = os.path.join(HERE, "out", "drop")

# The proven generator. Everything in it sits behind functions, so importing is
# inert -- except its own module-level import of make_paste_set, which is why
# the path is added the same way it adds it.
GEN = os.path.normpath(os.path.join(
    PKG, os.pardir, "sliding-window-tirp-pipeline", "try-paste-py_pipeline"))
if not os.path.isdir(GEN):
    sys.exit("cannot find the transfer tooling at %s" % GEN)
sys.path.insert(0, GEN)
try:
    import make_drop
except SystemExit as exc:                                   # its own sys.exit
    sys.exit("make_drop.py refused to load: %s" % exc)
except ImportError as exc:
    sys.exit("cannot import make_drop from %s (%s)" % (GEN, exc))


# What ships. Stated once, here, because this package has no make_paste_set.py.
SHIP = [
    "common.py",
    "config.yaml",
    "precheck.py",
    "convert_and_match.py",
    "run_discovery.py",
    "predict_with_patterns.py",
    "audit.py",
    "README.md",
    # The single-window experiment: one fixed (k, y) window per patient,
    # separated by PATIENT rather than by time. Imports the modules above and
    # modifies none of them, so shipping it cannot disturb runs A / B / C.
    # make_fixture.py is deliberately NOT here -- it is a host-side test
    # harness and has no business in the room.
    os.path.join("try-single-window", "run_single_window.py"),
    os.path.join("try-single-window", "config_single.yaml"),
    os.path.join("try-single-window", "README.md"),
]

# Shipped from elsewhere in the repo, not copied into this package -- the file
# stays owned by stroke_static_baseline/ and is transferred, not forked.
# The room's copy (under only_static\) predates --verify and --census, which are
# the two read-only modes needed to establish what the static export actually
# contains. stdlib-only, pure ASCII, and no Path.resolve() -- safe on Z:.
EXTRA = [
    ("make_baseline_inputs.py",
     os.path.join(PKG, os.pardir, "stroke_static_baseline",
                  "make_baseline_inputs.py")),
]

# unpack.py ends by naming the next command to run. Those two lines belong to
# the pipeline bundle, not to this package, so they are replaced -- and the
# replacement is asserted, because a silent no-op would ship a drop that tells
# the room to run a script that is not in it.
OLD_NEXT = ('    print("    python check_bundle.py")\n'
            '    print("    python one_patient.py --list --data-dir <export-dir>")\n')
NEW_NEXT = ('    print("    python precheck.py --data-dir ..\\\\data '
            '--results-dir ..\\\\results")\n')


def collect():
    """[(archive path, bytes)] -- the package, FLAT.

    Flat, not nested under a folder of its own, because SETUP_ROOM.ps1 is run
    from inside the room's `try-tirp-prediction\\` folder: everything the
    transfer creates (drop\\, next.ps1, unpack.py, MANIFEST.txt) then stays
    inside that folder, and cannot collide with the pattern-mining transfer's
    files of the same names sitting in the pipeline root.
    """
    out, missing, wide = [], [], []
    for rel, src in ([(r, os.path.join(PKG, r)) for r in SHIP]
                     + [(r, os.path.normpath(s)) for r, s in EXTRA]):
        if not os.path.exists(src):
            missing.append(rel)
            continue
        blob = make_drop.content(src)
        # Code and config must be pure ASCII. These scripts exist to be READ OFF
        # THE SCREEN in the room, and a printed em dash on a console running a
        # Hebrew or DOS codepage is a UnicodeEncodeError mid-run -- the script
        # dies part-way through the very output being screenshotted. README.md
        # is exempt: it is read in an editor, never printed.
        if rel.endswith((".py", ".yaml")):
            try:
                blob.decode("ascii")
            except UnicodeDecodeError as exc:
                wide.append("%s (%s)" % (rel, exc))
        out.append((rel, blob))
    if missing:
        sys.exit("missing from %s:\n  %s" % (PKG, "\n  ".join(missing)))
    if wide:
        sys.exit("non-ASCII in code that prints to the room's console:\n  %s\n\n"
                 "Replace those characters -- a printed em dash can abort the "
                 "script on a non-cp1252 console." % "\n  ".join(wide))
    return out


def unpack_source():
    """unpack_src.py with its closing instructions pointed at this package."""
    path = os.path.join(GEN, "unpack_src.py")
    text = open(path, encoding="utf-8").read()
    if OLD_NEXT not in text:
        sys.exit("unpack_src.py no longer ends with the expected two print "
                 "lines -- re-check %s before shipping a drop that would tell "
                 "the room to run the wrong command." % path)
    return text.replace(OLD_NEXT, NEW_NEXT)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--chunk-kb", type=float, default=40,
                    help="target size of one paste, in KB (default 40)")
    ap.add_argument("--out", default=OUT, help="where to write the drop")
    args = ap.parse_args()

    files = collect()
    files.append(("MANIFEST.txt", make_drop.manifest_text(files)))
    raw = sum(len(b) for _r, b in files)

    blob = make_drop.build_zip(files)
    b64 = base64.b64encode(blob).decode("ascii")
    pieces = make_drop.chunks(b64, args.chunk_kb)

    out = os.path.abspath(args.out)
    if not os.path.isdir(out):
        os.makedirs(out)
    for stale in os.listdir(out):
        if stale.endswith(".b64"):
            os.remove(os.path.join(out, stale))

    names, total = [], 0
    for i, piece in enumerate(pieces, 1):
        name = "p%02d.b64" % i
        text = "#DROP %02d/%02d sha256=%s\n%s\n" % (
            i, len(pieces), hashlib.sha256(piece.encode("ascii")).hexdigest(),
            make_drop.wrap(piece))
        make_drop.write(os.path.join(out, name), text)
        names.append(name)
        total += len(text)

    make_drop.write(os.path.join(out, "SETUP_ROOM.ps1"),
                    make_drop.setup_script(names, unpack_source(),
                                           total / 1024.0))

    print("drop: %s\n" % out)
    print("  %d files                %8.1f KB" % (len(files), raw / 1024.0))
    print("  zipped                  %8.1f KB" % (len(blob) / 1024.0))
    print("  %d chunk(s) to paste     %8.1f KB" % (len(pieces), total / 1024.0))
    print("\n  SETUP_ROOM.ps1  %.1f KB   cd into pipline3\\try-tirp-prediction "
          "FIRST, then paste"
          % (os.path.getsize(os.path.join(out, "SETUP_ROOM.ps1")) / 1024.0))
    print("  %s" % (names[0] + " .. " + names[-1]
                    if len(names) > 1 else names[0]))
    print("\n  copy each with:  ..\\..\\sliding-window-tirp-pipeline\\"
          "try-paste-py_pipeline\\copy_part.ps1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
