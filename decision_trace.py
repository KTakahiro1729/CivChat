"""Standard form for decision traces (U11).

Two layers, following the read-only precedents (event_refs, holdout_view):

1. Projection: existing records (life_choice events with decision detail,
   governance close_evidence, frozen candidate selections, choice rows)
   are converted into the standard form by pure reader functions. Nothing
   is copied that a reference can stand for: candidate bodies and close
   evidence stay behind grounds_refs.
2. Recording: only material that currently volatilizes is newly recorded
   -- the upper-selection ranking in play.advance (the ranked candidate
   tuples are computed, used, and discarded there). Recording is gated by
   decision_trace_version >= 1, writes only to w['decision_traces'], and
   never calls rng, engine.log, or any judgement code, so the record can
   never feed back into a decision (no self-interpretation loop).

The schema separates state inputs, the actual choice materials
(alternatives with numeric components), and grounds references. Free-text
reasons, narratives, speech, self-descriptions and interpretations are
rejected by validation: grounds are references and numeric breakdowns
only, and no new reason vocabulary is introduced (site and component
keys are closed sets taken from existing code).
"""

from copy import deepcopy

VERSION = 1
SITES = ('life_choice', 'institution_close', 'candidate_selection',
         'choice_row', 'play.upper_selection')
KEYS = {'version', 'period', 'site', 'actor', 'subject', 'state_inputs',
        'alternatives', 'chosen', 'grounds_refs'}
FORBIDDEN = {'reason', 'narrative', 'speech', 'self_description',
             'interpretation'}


def enabled(w):
    return w.get('decision_trace_version', 0) >= 1


def validate(record):
    if not isinstance(record, dict):
        raise ValueError('decision trace must be an object')
    extra = set(record) - KEYS
    if extra:
        raise ValueError(f'unknown decision trace keys: {sorted(extra)}')
    if FORBIDDEN & set(record):
        raise ValueError('decision traces carry no free-text grounds')
    missing = KEYS - set(record)
    if missing:
        raise ValueError(f'missing decision trace keys: {sorted(missing)}')
    if record['version'] != VERSION:
        raise ValueError('unsupported decision trace version')
    if record['site'] not in SITES:
        raise ValueError('unknown decision trace site')
    if not isinstance(record['period'], int):
        raise ValueError('decision trace period must be an int')
    keys = [alt.get('key') for alt in record['alternatives']]
    if not keys or record['chosen'] not in keys:
        raise ValueError('chosen must be one of the alternatives')
    for alt in record['alternatives']:
        if not isinstance(alt, dict) or set(alt) != {'key', 'components', 'total'}:
            raise ValueError('alternative must have key/components/total')
        if not isinstance(alt['components'], dict):
            raise ValueError('alternative components must be an object')
    for ref in record['grounds_refs']:
        if not isinstance(ref, dict) or not {'kind', 'id'} <= set(ref):
            raise ValueError('grounds refs are references (kind + id) only')
        if not all(isinstance(value, (str, int)) for value in ref.values()):
            raise ValueError('grounds ref values must be scalars')
    return record


def record(w, entry):
    validate(entry)
    stored = deepcopy(entry)
    w.setdefault('decision_traces', {}).setdefault(str(stored['period']), []).append(stored)
    return deepcopy(stored)


def record_upper_selection(w, ranked, chosen_id):
    """Record one play.advance upper selection from already-computed ranks.

    ranked entries are (rank_tuple, request, decision, reasons); the rank
    tuple is (genius, evidence, collective, dissatisfaction, memories, id)
    as built in play.advance. Nothing is recomputed or redrawn here.
    """
    alternatives = []
    for rank, (tuple_, q, _decision, _reasons) in enumerate(ranked):
        genius, evidence, collective, dissatisfaction, memories = tuple_[:5]
        alternatives.append(dict(
            key=q['id'], total=None,
            components=dict(rank=rank, genius=genius, evidence=evidence,
                            collective=collective,
                            dissatisfaction=dissatisfaction,
                            memories=memories)))
    entry = dict(
        version=VERSION, period=w['period'], site='play.upper_selection',
        actor=None, subject=dict(kind='request', id=chosen_id),
        state_inputs=dict(upper_eligible=len(ranked)),
        alternatives=alternatives, chosen=chosen_id,
        grounds_refs=[dict(kind='request', id=chosen_id)])
    return record(w, entry)


# --- Layer 1: projections of records that already exist -----------------

def from_life_choice(event):
    if 'decision_scores' not in event:
        return None
    state = {key: deepcopy(event[key]) for key in
             ('previous_goal', 'needs_before', 'values_before',
              'cash_before', 'arrears') if key in event}
    alternatives = [dict(key=name, components=dict(score=score), total=score)
                    for name, score in event['decision_scores'].items()]
    entry = dict(
        version=VERSION, period=event['period'], site='life_choice',
        actor=event['actor'], subject=dict(kind='actor', id=event['actor']),
        state_inputs=state, alternatives=alternatives, chosen=event['goal'],
        grounds_refs=[dict(kind='event', id=event['id'])] if 'id' in event else [])
    return validate(entry)


def from_close_evidence(institution_id, g):
    if not g.get('close_evidence'):
        return None
    entry = dict(
        version=VERSION, period=g.get('closed', 0), site='institution_close',
        actor=None, subject=dict(kind='institution', id=institution_id),
        state_inputs=dict(close_reason=g.get('close_reason')),
        alternatives=[dict(key='closed', components={}, total=None)],
        chosen='closed',
        grounds_refs=[dict(kind='close_evidence', id=institution_id)])
    return validate(entry)


def from_candidate_selection(q):
    selection = q.get('candidate_selection')
    if not selection:
        return None
    alternatives = [dict(key=str(index),
                         components=dict(selected=index == selection['selected_index']),
                         total=None)
                    for index in range(len(selection['candidates']))]
    entry = dict(
        version=VERSION, period=q.get('period', 0), site='candidate_selection',
        actor=q.get('actor'), subject=dict(kind='request', id=q['id']),
        state_inputs=dict(mode=selection['mode']),
        alternatives=alternatives, chosen=str(selection['selected_index']),
        grounds_refs=[dict(kind='candidate_selection', id=q['id'],
                           sha256=selection['sha256'])])
    return validate(entry)


def from_choice_row(row):
    if 'request' not in row:
        return None
    key = row.get('local_choice', row.get('choice', 'free_innovation'))
    entry = dict(
        version=VERSION, period=row.get('period', 0), site='choice_row',
        actor=None, subject=dict(kind='request', id=row['request']),
        state_inputs=dict(source=row.get('source')),
        alternatives=[dict(key=key, components={}, total=None)],
        chosen=key, grounds_refs=[])
    return validate(entry)


def project_existing(w, root=None):
    """All standard-form traces derivable from records already in w.

    Life-choice events come from the event journal when a run root
    is given (E-10): w['events'] is only the recent window, so
    projecting from it alone silently drops older choices.  Without
    a root the window is all that is available; callers that need to
    know can use project_existing_with_coverage().
    """
    rows, _coverage = project_existing_with_coverage(w, root=root)
    return rows


def project_existing_with_coverage(w, root=None):
    """(rows, coverage) -- coverage states where the life-choice
    events came from and whether that source is complete."""
    if root is not None:
        import event_journal
        events = event_journal.query(root, limit=10 ** 9)['events']
        coverage = {'events_source': 'journal', 'events_complete': True}
    else:
        events = w.get('events', [])
        coverage = {'events_source': 'window',
                    'events_complete': False}
    out = []
    for event in events:
        if event.get('kind') == 'life_choice':
            entry = from_life_choice(event)
            if entry is not None:
                out.append(entry)
    for rid, g in w.get('institutions', {}).items():
        entry = from_close_evidence(rid, g)
        if entry is not None:
            out.append(entry)
    for q in w.get('requests', []):
        entry = from_candidate_selection(q)
        if entry is not None:
            out.append(entry)
    for row in w.get('choices', []):
        entry = from_choice_row(row)
        if entry is not None:
            out.append(entry)
    return out, coverage


# --- Readers -------------------------------------------------------------

def traces(w, period=None):
    stored = w.get('decision_traces', {})
    rows = []
    for key in sorted(stored, key=lambda value: int(value)):
        if period is not None and int(key) != period:
            continue
        rows.extend(deepcopy(stored[key]))
    return rows


def for_actor(w, actor):
    return [entry for entry in traces(w) if entry['actor'] == actor]


def for_subject(w, kind, subject_id):
    return [entry for entry in traces(w)
            if entry['subject'].get('kind') == kind
            and entry['subject'].get('id') == subject_id]


def collect(w, actor=None, period=None, site=None, root=None):
    """Recorded traces plus projections, filtered and time-ordered."""
    rows = traces(w, period=period) + project_existing(w, root=root)
    if period is not None:
        rows = [entry for entry in rows if entry['period'] == period]
    if actor is not None:
        rows = [entry for entry in rows if entry['actor'] == actor]
    if site is not None:
        rows = [entry for entry in rows if entry['site'] == site]
    return sorted(rows, key=lambda entry: (entry['period'], entry['site'],
                                           entry['actor'] or ''))
