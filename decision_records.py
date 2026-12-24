"""Symmetric decision records for institution motions (B-2).

One record per resolved motion, holding one row per party -- proposer,
supporters, opponents -- in the same shape for all of them: their stance,
the ballot they cast (``vote``; the proposer's own ballot included, so a
proposal and its author's vote stay distinguishable), whether that
stance was adopted, and a candidate emotion palette. The form
follows the U11 decision-trace conventions (closed key sets, validation,
no free-text grounds, a write-only store keyed by period, pure readers),
but the schema is its own: U11 traces describe an individual's choice
among alternatives, while these records describe every party to a
collective decision, so the trace schema is reused as a form, not as a
data structure.

The emotion column holds candidate labels, not an emotion that arose:
it is filled by the default profile (the current constants) with the
label palette that emotions.palette assigns to the decision context,
GOOD when the party's stance was adopted and BAD when it was not, via
the existing 'success' convention of the palette function. It never
reads the bearer's emotion state, intensity, or traits, so no inference
about a party's felt emotion may be drawn from it. No label is assigned
by narrative, no draw is made, and no RNG is consumed; bearer traits
individualize this column only from P9 on.

The top-level ``execution`` field separates the resolution from its
execution: 'applied' when the caller confirms the passed change was
actually applied, 'rejected' for a motion that did not pass, and
'unknown' when the recording caller does not report an outcome (direct
calls). A passed count is therefore never, by itself, a count of
realized institution changes.

Records are written only when history_base recording is enabled --
record() itself enforces this and writes nothing otherwise -- never
call rng or the event log, and are never read by simulation code. The
residual pointer rows written alongside (see record()) live in the
residual layer, whose own contract is that simulation code does not
read residual_log; they are material for later stages and readers
only, exactly like the records themselves.
"""

from copy import deepcopy

import emotions
import history_base
import residuals

VERSION = 2
STANCES = ('propose', 'support', 'oppose')
EXECUTIONS = ('applied', 'rejected', 'unknown')
KEYS = {'version', 'period', 'institution', 'motion_id', 'field', 'value',
        'passed', 'execution', 'yes', 'no', 'parties', 'refs'}
PARTY_KEYS = {'actor', 'stance', 'vote', 'adopted', 'emotion'}
FORBIDDEN = {'reason', 'narrative', 'speech', 'self_description',
             'interpretation'}


def _emotion_candidates(adopted):
    """Candidate palette labels for the outcome; not a felt emotion."""
    palette = emotions.palette({'kind': 'institution_vote',
                                'success': bool(adopted)})
    return {'labels': list(palette), 'profile': 'default'}


def validate(record):
    if not isinstance(record, dict):
        raise ValueError('decision record must be an object')
    extra = set(record) - KEYS
    if extra:
        raise ValueError(f'unknown decision record keys: {sorted(extra)}')
    if FORBIDDEN & set(record):
        raise ValueError('decision records carry no free-text grounds')
    missing = KEYS - set(record)
    if missing:
        raise ValueError(f'missing decision record keys: {sorted(missing)}')
    if record['version'] != VERSION:
        raise ValueError('unsupported decision record version')
    if not isinstance(record['period'], int):
        raise ValueError('decision record period must be an int')
    if not isinstance(record['passed'], bool):
        raise ValueError('decision record passed must be a bool')
    if record['execution'] not in EXECUTIONS:
        raise ValueError(f"unknown execution: {record['execution']!r}")
    if record['passed'] and record['execution'] == 'rejected':
        raise ValueError('a passed motion cannot be recorded as rejected')
    if not record['passed'] and record['execution'] == 'applied':
        raise ValueError('a rejected motion cannot be recorded as applied')
    parties = record['parties']
    if not parties:
        raise ValueError('decision record needs at least one party')
    for party in parties:
        if not isinstance(party, dict) or set(party) != PARTY_KEYS:
            raise ValueError(
                'party rows have actor/stance/vote/adopted/emotion')
        if party['stance'] not in STANCES:
            raise ValueError(f"unknown stance: {party['stance']!r}")
        if party['vote'] is not None and not isinstance(party['vote'], bool):
            raise ValueError('party vote must be a bool or None')
        if party['stance'] == 'support' and party['vote'] is not True:
            raise ValueError('a support row must carry a yes ballot')
        if party['stance'] == 'oppose' and party['vote'] is not False:
            raise ValueError('an oppose row must carry a no ballot')
        if not isinstance(party['adopted'], bool):
            raise ValueError('party adopted must be a bool')
        emotion = party['emotion']
        if not isinstance(emotion, dict) or set(emotion) != {'labels', 'profile'}:
            raise ValueError('emotion must be labels + profile')
        if emotion['profile'] != 'default':
            raise ValueError('P1 records use the default emotion profile')
        if not emotion['labels'] or not set(emotion['labels']) <= set(emotions.ALL):
            raise ValueError('emotion labels must come from the current vocabulary')
    if sum(p['stance'] == 'propose' for p in parties) != 1:
        raise ValueError('exactly one proposer row per decision record')
    for ref in record['refs']:
        history_base.validate_ref_shape(ref)
    return record


def build(w, institution_id, mid, motion, members, votes, passed, period,
          execution='unknown'):
    """Assemble the symmetric record from a resolved vote.

    members and votes are the parallel lists governance.vote computed;
    nothing is recomputed or redrawn here. The proposer's row keeps
    stance 'propose' (adopted = the motion passed) and additionally
    carries the ballot the proposer actually cast, so proposing and
    voting stay separately recoverable; a proposer absent from
    members/votes gets vote=None.
    """
    parties = []
    proposer = motion['actor']
    ballots = dict(zip(members, votes))
    parties.append({'actor': proposer, 'stance': 'propose',
                    'vote': ballots.get(proposer),
                    'adopted': bool(passed),
                    'emotion': _emotion_candidates(passed)})
    for k, voted_yes in zip(members, votes):
        if k == proposer:
            continue
        adopted = bool(passed) if voted_yes else not passed
        parties.append({'actor': k,
                        'stance': 'support' if voted_yes else 'oppose',
                        'vote': bool(voted_yes),
                        'adopted': bool(adopted),
                        'emotion': _emotion_candidates(adopted)})
    record = {'version': VERSION, 'period': period,
              'institution': institution_id, 'motion_id': mid,
              'field': motion['field'], 'value': motion['value'],
              'passed': bool(passed), 'execution': execution,
              'yes': sum(1 for v in votes if v),
              'no': sum(1 for v in votes if not v),
              'parties': parties,
              'refs': history_base.motion_refs(w, mid)}
    return validate(record)


def record(w, entry):
    if not history_base.enabled(w):
        return None
    validate(entry)
    stored = deepcopy(entry)
    w.setdefault('decision_records', {}).setdefault(
        str(stored['period']), []).append(stored)
    # The residual port (B-2): decision records also accumulate, under
    # their own kind, in the U16 residual layer as material for later
    # stages. The full record stays here; the residual row is a pointer.
    # This stays within the residual layer's own contract (residuals:
    # simulation code does not read residual_log), so the write does
    # not make the record an input to any simulation decision.
    residuals.append(
        w, site='governance', kind='decision_record',
        ref={'motion_id': stored['motion_id'],
             'institution': stored['institution']},
        reason='passed' if stored['passed'] else 'rejected',
        payload={'yes': stored['yes'], 'no': stored['no'],
                 'parties': len(stored['parties'])})
    return deepcopy(stored)


def record_vote(w, institution_id, mid, motion, members, votes, passed,
                period, execution='unknown'):
    return record(w, build(w, institution_id, mid, motion, members, votes,
                           passed, period, execution=execution))


# --- Readers -------------------------------------------------------------

def records(w, period=None):
    stored = w.get('decision_records', {})
    rows = []
    for key in sorted(stored, key=lambda value: int(value)):
        if period is not None and int(key) != period:
            continue
        rows.extend(deepcopy(stored[key]))
    return rows


def for_motion(w, mid):
    return [row for row in records(w) if row['motion_id'] == mid]


def for_actor(w, actor):
    return [row for row in records(w)
            if any(p['actor'] == actor for p in row['parties'])]
