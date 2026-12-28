"""Shared record substrate for the history package (P1).

Domain- and lineage-generic vessels only: a version flag, the generalized
typed reference form, and the motion-ID scheme for governance records.
Beliefs, precedents and traits themselves live in their lineage modules;
this module carries no domain knowledge and never imports engine (world
dicts are passed in). Recording under this substrate is write-only:
simulation code does not read the record layer, recording consumes no RNG
and emits no events, so a world with recording on produces the identical
event stream and -- record keys aside -- the identical world state.

Generalized refs (design section 2.1): ref = {target_kind, target, type,
lineage, weight?, path?}. Types follow the lineage table: evidence
(epistemic), precedent (normative), recall / lineage (affective), cause
(cross-cutting; the general form of the caused_by refs stage 0 used).
Stage 0 (learning.py) already writes refs in its own minimal form
{'id', 'kind'} with kinds evidence / caused_by / precedent / belief;
from_learning_ref converts those without touching learning.py. The
'belief' kind is retained as an epistemic-internal type whose target is a
hypothesis id; unifying it is left to the stage that next touches the
learning refs (P2a / P5), and is recorded as a known seam.

Learning evidence ids are not all event ids (2026-12-25): the mining
adapter feeds note_outcome the trial's original id, a string, and that
string is what recent_refs and a hypothesis stance's evidence_refs
carry. Converting such an id with event_ref made a motion fail shape
validation in a --history-records world (the hypothesis-chain run,
Actions 51682918553). String evidence ids therefore get their own
target kind, 'experience', through evidence_ref(); int ids keep the
event form. An experience target names a learning experience (a trial
original), not an event, and is never rewritten into an event id.
"""

VERSION = 1

REF_TYPES = ('evidence', 'precedent', 'recall', 'lineage', 'cause', 'belief')
TARGET_KINDS = ('event', 'motion', 'hypothesis', 'history', 'obligation',
                'experience')
LINEAGES = {'evidence': 'epistemic', 'belief': 'epistemic',
            'precedent': 'normative',
            'recall': 'affective', 'lineage': 'affective',
            'cause': None}

# World-state keys owned by the record layer. Digest comparisons of the
# world exclude exactly these keys (the established record-layer practice,
# cf. decision_traces in U11); the event stream is never excluded.
RECORD_KEYS = ('history_record_version', 'decision_records', 'motion_refs',
               'emotion_traits', 'institution_archives', 'extinction_log',
               'world_records_version', 'world_dictionaries',
               'world_obligation_views', 'world_record_modes')


# --- flag -----------------------------------------------------------------

def enabled(w):
    return w.get('history_record_version', 0) >= VERSION


def configure(w, on=True):
    if type(on) is not bool:
        raise ValueError('history recording flag must be a bool')
    if on:
        w['history_record_version'] = VERSION
    else:
        w.pop('history_record_version', None)


# --- generalized typed refs -------------------------------------------------

def make_ref(target_kind, target, ref_type, weight=None, path=None):
    if target_kind not in TARGET_KINDS:
        raise ValueError(f'unknown ref target kind: {target_kind!r}')
    if ref_type not in REF_TYPES:
        raise ValueError(f'unknown ref type: {ref_type!r}')
    ref = {'target_kind': target_kind, 'target': target, 'type': ref_type,
           'lineage': LINEAGES[ref_type]}
    if weight is not None:
        ref['weight'] = weight
    if path is not None:
        ref['path'] = path
    return ref


def event_ref(event_id, ref_type, weight=None, path=None):
    return make_ref('event', event_id, ref_type, weight, path)


def evidence_ref(evidence_id, ref_type='evidence', weight=None, path=None):
    """A ref to one piece of learning evidence, by its own id form.

    An int id is an event id and keeps the event form. A string id is
    a learning experience id (the mining trial's original id, as
    recent_refs carries it) and gets the 'experience' target kind:
    it does not name an event, so recording it as one would both fail
    shape validation and claim a target that does not exist.
    """
    if type(evidence_id) is int:
        return event_ref(evidence_id, ref_type, weight, path)
    if isinstance(evidence_id, str) and evidence_id:
        return make_ref('experience', evidence_id, ref_type, weight, path)
    raise ValueError(
        f'evidence id must be an event id (int) or an experience id '
        f'(string): {evidence_id!r}')


def motion_ref(mid, ref_type='precedent', weight=None, path=None):
    return make_ref('motion', mid, ref_type, weight, path)


def obligation_ref(cid, ref_type, weight=None, path=None):
    return make_ref('obligation', cid, ref_type, weight, path)


def history_ref(institution_id, period, ref_type='evidence', weight=None,
                path=None):
    return make_ref('history', f'{institution_id}:{period}', ref_type,
                    weight, path)


_LEARNING_KIND_MAP = {'evidence': 'evidence', 'caused_by': 'cause',
                      'precedent': 'precedent', 'belief': 'belief'}


def from_learning_ref(ref):
    """Convert a stage-0 learning ref {'id', 'kind'} to the general form."""
    kind = ref['kind']
    if kind not in _LEARNING_KIND_MAP:
        raise ValueError(f'unknown learning ref kind: {kind!r}')
    if kind == 'belief':
        return make_ref('hypothesis', ref['id'], 'belief', path='own')
    # A string learning id names an experience (a trial original), not
    # an event; evidence_ref keeps the two id forms apart.
    return evidence_ref(ref['id'], _LEARNING_KIND_MAP[kind], path='own')


# --- motion IDs (A-1: sequential ids for governance motions) ----------------
#
# Motions are append-only rows in g['motions']; a motion's id is derived
# from its institution and its 1-based position, so ids need no state of
# their own and stay stable across checkpoints. Recording the id (and the
# refs) lives in the record layer, not on the motion row, so the world
# state outside RECORD_KEYS is untouched.

def motion_id(institution_id, index):
    return f'{institution_id}:M{index + 1}'


def find_motion(w, mid):
    """Resolve a motion id to (institution_id, index, row) or None."""
    if not isinstance(mid, str):
        return None
    for rid, g in w.get('institutions', {}).items():
        prefix = f'{rid}:M'
        if not mid.startswith(prefix):
            continue
        rest = mid[len(prefix):]
        if not rest.isdecimal():
            continue
        index = int(rest) - 1
        motions = g.get('motions', [])
        if 0 <= index < len(motions):
            return rid, index, motions[index]
    return None


def record_motion_refs(w, mid, refs):
    for ref in refs:
        validate_ref_shape(ref)
    store = w.setdefault('motion_refs', {})
    store[mid] = list(refs)
    return store[mid]


def motion_refs(w, mid):
    return list(w.get('motion_refs', {}).get(mid, []))


# --- ref soundness ------------------------------------------------------------

def validate_ref_shape(ref):
    if not isinstance(ref, dict):
        raise ValueError('ref must be an object')
    extra = set(ref) - {'target_kind', 'target', 'type', 'lineage',
                        'weight', 'path'}
    if extra:
        raise ValueError(f'unknown ref keys: {sorted(extra)}')
    if ref.get('target_kind') not in TARGET_KINDS:
        raise ValueError(f"unknown ref target kind: {ref.get('target_kind')!r}")
    if ref.get('type') not in REF_TYPES:
        raise ValueError(f"unknown ref type: {ref.get('type')!r}")
    if ref.get('lineage') != LINEAGES[ref['type']]:
        raise ValueError('ref lineage does not match its type')
    if 'target' not in ref:
        raise ValueError('ref target is required')
    target = ref['target']
    if ref['target_kind'] == 'event':
        if type(target) is not int:
            raise ValueError('event ref target must be an event id (int)')
    elif ref['target_kind'] in ('motion', 'history', 'obligation'):
        if not isinstance(target, str):
            raise ValueError(
                f"{ref['target_kind']} ref target must be a string")
    elif ref['target_kind'] == 'experience':
        if not isinstance(target, str) or not target:
            raise ValueError(
                'experience ref target must be an experience id string')
    elif ref['target_kind'] == 'hypothesis':
        if isinstance(target, bool) or not isinstance(target, (str, int)):
            raise ValueError(
                'hypothesis ref target must be a string or int id')
    if 'weight' in ref and not isinstance(ref['weight'], (int, float)):
        raise ValueError('ref weight must be a number')
    if 'path' in ref and not isinstance(ref['path'], str):
        raise ValueError('ref path must be a string')
    return ref


def ref_errors(w, ref, period):
    """Soundness of one ref against the world at `period`.

    A ref is sound when its target exists and is not dated after `period`
    (no future refs, no dangling refs). Events that have rotated out of
    the in-memory window are checked against event_seq only; their period
    is then taken from the journal by readers that need it (see
    ref_unverifiable for the checks that stop short). A malformed ref
    (bad shape, missing or mistyped target) is reported as an error
    string rather than raising, so audits over stored refs -- including
    legacy or damaged ones -- end in a report, not an exception.
    """
    try:
        validate_ref_shape(ref)
    except ValueError as exc:
        return [f'malformed ref: {exc}']
    kind, target = ref['target_kind'], ref['target']
    if kind == 'event':
        if not isinstance(target, int) or target < 1:
            return ['event ref target must be a positive event id']
        if target > w.get('event_seq', 0):
            return ['event ref points past the recorded event stream']
        for event in w.get('events', []):
            if event.get('id') == target:
                if event.get('period', 0) > period:
                    return ['event ref points to a later period']
                break
        return []
    if kind == 'motion':
        found = find_motion(w, target)
        if found is None:
            return ['motion ref target does not exist']
        if found[2].get('period', 0) > period:
            return ['motion ref points to a later period']
        return []
    if kind == 'hypothesis':
        for store in w.get('beliefs', {}).values():
            hyp = store.get('hypotheses', {}).get(target)
            if hyp is not None:
                if hyp.get('created_season', 0) > period:
                    return ['hypothesis ref points to a later period']
                return []
        return ['hypothesis ref target does not exist']
    if kind == 'obligation':
        if not isinstance(target, str) or not target:
            return ['obligation ref target must be a contract id string']
        recorded = w.get('econ_obligations', {}).get(target)
        if recorded is not None:
            established = recorded.get('period', 0)
            # A record written or migrated later than the contract
            # itself must not move the contract's establishment
            # forward: when the issue event is still held, its period
            # is the establishment (review3 G1 #54).
            for event in w.get('events', []):
                if event.get('kind') == 'contract_issued' \
                        and event.get('contract') == target:
                    established = event.get('period', established)
                    break
            if established > period:
                return ['obligation ref points to a later period']
            return []
        if target in w.get('contracts', {}):
            row = w['contracts'][target]
            due = row.get('due') if isinstance(row, dict) else None
            # Contract rows carry no creation period, only due. The
            # establishing event is dated due - term, with term
            # bounded to 1..40 by contracts.issue / contracts.cash_loan,
            # so a contract cannot have existed before due - 40; a ref
            # dated earlier is provably a future ref. Anything later
            # is accepted: the exact creation period is not
            # recoverable from the row alone.
            if type(due) is int and period < due - 40:
                return ['obligation ref points to a later period']
            return []
        return ['obligation ref target does not exist']
    if kind == 'experience':
        # The one registry of experience ids the world keeps is the
        # mining lab's trial rows (original id + period). A target
        # found there is checked for future dating like any other; a
        # target not found there is not an error here -- the record
        # layer holds no other registry it could be checked against,
        # so ref_unverifiable reports that limit instead.
        for row in w.get('mining_lab', {}).get('trials', []):
            if row.get('original') == target:
                if row.get('period', 0) > period:
                    return ['experience ref points to a later period']
                break
        return []
    # history: target is '<institution_id>:<period>'
    rid, sep, when = target.rpartition(':')
    if not sep or not when.isdecimal():
        return ['history ref target must be institution:period']
    g = w.get('institutions', {}).get(rid)
    if g is None:
        return ['history ref institution does not exist']
    if int(when) > period:
        return ['history ref points to a later period']
    if not any(row.get('period') == int(when) for row in g.get('history', [])):
        return ['history ref period has no history entry']
    return []


def check_refs(w, refs, period):
    """All soundness errors for a ref list.

    An empty list means no error was detected -- not that every ref was
    fully verified. Refs to events that have rotated out of the
    in-memory window are checked against event_seq only; use
    unverifiable_refs to see which refs could not be fully checked.
    """
    errors = []
    for ref in refs:
        errors.extend(ref_errors(w, ref, period))
    return errors


def ref_unverifiable(w, ref):
    """Aspects of one ref's soundness that cannot be checked at all.

    Soundness itself is ref_errors' job; this reports where the check
    has to stop short, so an audit can distinguish "verified sound"
    from "no error detectable". Today that is exactly one case: an
    event ref whose target has rotated out of the in-memory window is
    checked against event_seq only, because the event's period is no
    longer held in memory. Malformed refs and refs with soundness
    errors yield [] here -- they are wrong, not unverifiable.
    """
    try:
        validate_ref_shape(ref)
    except ValueError:
        return []
    if ref['target_kind'] == 'experience':
        target = ref['target']
        if any(row.get('original') == target
               for row in w.get('mining_lab', {}).get('trials', [])):
            return []
        return ['experience ref target is in no registry the record '
                'layer can check; its existence was not checked']
    if ref['target_kind'] != 'event':
        return []
    target = ref['target']
    if not 1 <= target <= w.get('event_seq', 0):
        return []
    if any(event.get('id') == target for event in w.get('events', [])):
        return []
    return ['event ref target has rotated out of the in-memory window; '
            'its period was not checked']


def unverifiable_refs(w, refs):
    """All unverifiable aspects of a ref list (see ref_unverifiable)."""
    out = []
    for ref in refs:
        out.extend(ref_unverifiable(w, ref))
    return out


def all_recorded_refs(w):
    """Every ref held in the record layer (motion refs, for audits)."""
    out = []
    for mid in sorted(w.get('motion_refs', {})):
        out.extend(w['motion_refs'][mid])
    return out
