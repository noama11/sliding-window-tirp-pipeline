"""Make run_single_window_outcome.py = run_single_window_strict.py with ONE change.

  python make_outcome_script.py

The strict script takes the 'prior stroke' feature (and CHA2DS2-VASc's stroke
point) from target_event. For any outcome other than stroke that is wrong: with
target_event Date_Ptira it would read 'died before', which is 0 for everyone
alive at the start. The copy reads a config key prior_event instead (default
target_event, so a stroke config gives exactly the old result). The working
script is only read, never changed. Prints the new file's sha256 to check.
"""
import hashlib, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'run_single_window_strict.py')
DST = os.path.join(HERE, 'run_single_window_outcome.py')
SRC_SHA = 'f08fcf627d5a'          # CRLF sha256 of the room copy, checked 2026-11

OLD = """    prior_ids = set(ev_target.loc[
        (ev_target['StartTime'] >= window.obs_start_ts)
        & (ev_target['StartTime'] <= window.obs_end_ts), 'PatientID'].unique())
"""
NEW = """    # run_single_window_outcome.py (made by make_outcome_script.py): the prior
    # event is its own config key, so a non-stroke outcome keeps prior stroke.
    prior_event = cfg.get('prior_event', target_event)
    print('  PRIOR   event = %s' % prior_event)
    ev_prior = raw_df[raw_df['ConceptName'] == prior_event]
    prior_ids = set(ev_prior.loc[
        (ev_prior['StartTime'] >= window.obs_start_ts)
        & (ev_prior['StartTime'] <= window.obs_end_ts), 'PatientID'].unique())
"""


def crlf(text):
    return text.replace('\n', '\r\n').encode('utf-8')


with open(SRC, 'rb') as f:
    text = f.read().decode('utf-8').replace('\r\n', '\n')
got = hashlib.sha256(crlf(text)).hexdigest()
if not got.startswith(SRC_SHA):
    sys.exit('STOP: %s has sha256 %s, expected %s... Nothing written.'
             % (SRC, got[:12], SRC_SHA))
if text.count(OLD) != 1:
    sys.exit('STOP: the prior-stroke lines were found %d times, expected 1. '
             'Nothing written.' % text.count(OLD))
out = crlf(text.replace(OLD, NEW))
if os.path.exists(DST):
    with open(DST, 'rb') as f:
        if f.read() != out:
            sys.exit('STOP: %s exists and differs. Not overwritten.' % DST)
    print('already there, identical')
else:
    with open(DST, 'wb') as f:
        f.write(out)
    print('written %s' % DST)
print('sha256 %s' % hashlib.sha256(out).hexdigest()[:12].upper())
