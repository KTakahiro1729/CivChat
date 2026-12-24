"""Institution archives, recorded (P1b).

Design section 2.1-3 (the retention vessel) and 3.6: an institution's
archive is the finite vessel from which precedent may later be read
(P3 restricts precedent reading to archives). This stage only records
the archive; nothing reads it back, and no capacity is imposed yet --
capacity and loss arrive with P4.

The archive of an institution is derived from its append-only state:
g['history'] (the per-period rows institutions.run appends) and
g['motions'] (the append-only motion rows of governance). Each motion
is stored with its A-1 motion id (history_base.motion_id), so later
stages refer to motions by id rather than by position. The record is
rebuilt by a per-period sweep (extinction.sweep is the driver), which
keeps it idempotent: rebuilding from append-only state can only extend
or reproduce what is already recorded, never rewrite it.

Recording is write-only, consumes no RNG and emits no events.
"""

from copy import deepcopy

import history_base

VERSION = 1
RECORD_KEY = 'institution_archives'


def build_archive(institution_id, g):
    """The archive record for one institution, from its live state."""
    motions = []
    for index, row in enumerate(g.get('motions', [])):
        entry = deepcopy(row)
        entry['motion_id'] = history_base.motion_id(institution_id, index)
        motions.append(entry)
    return {'version': VERSION, 'institution': institution_id,
            'history': deepcopy(g.get('history', [])),
            'motions': motions}


def build_all(w):
    return {rid: build_archive(rid, g)
            for rid, g in sorted(w.get('institutions', {}).items())}


def lost_stub(institution_id, loss_entry):
    """The trace an archive leaves after its loss (P4, history_loss).

    The stub keeps the holder, the loss period and the counts the
    archive held at loss, but no history or motion rows: the past
    itself is gone, and only the fact and shape of the loss remains.
    """
    return {'version': VERSION, 'institution': institution_id,
            'lost': True, 'lost_period': loss_entry.get('period'),
            'history': [], 'motions': [],
            'trace_counts': {
                'history': loss_entry.get('archive_history', 0),
                'motions': loss_entry.get('archive_motions', 0)}}


CAPACITY_KEY = 'history_archive_capacity'


def apply_capacity(entry, capacity):
    """Trim one archive record to the capacity (P4, step 2).

    The capacity bounds the total rows (history + motions) the
    recorded archive holds. Shedding is by record-kind priority,
    not by age across kinds: history rows are shed first (oldest
    first within the kind; they are the bulk narrative), and only
    the excess remaining after that is shed from the motion rows
    (also oldest first). (The --history-archive-capacity flag help
    once described this as simply "oldest shed first", which hid
    the motions-preserving priority -- review U-60.) The shed
    counts stay in the record as a trace ('shed_counts'), so a
    trimmed archive shows what it dropped; the institution's own
    append-only state is never touched -- the capacity binds the
    recorded vessel, not the past itself. Shedding is therefore
    reversible (review U-61): it is an access restriction on the
    record, and raising or removing the capacity and re-recording
    restores the rows in full. It is not a loss in the history_loss
    sense (a lost archive is a trace stub and stays lost until
    reactivation).
    Returns the (possibly trimmed) entry.
    """
    total = len(entry.get('history', [])) + len(entry.get('motions', []))
    if capacity is None or total <= capacity:
        return entry
    excess = total - capacity
    shed_history = min(excess, len(entry.get('history', [])))
    if shed_history:
        entry['history'] = entry['history'][shed_history:]
        excess -= shed_history
    shed_motions = min(excess, len(entry.get('motions', [])))
    if shed_motions:
        entry['motions'] = entry['motions'][shed_motions:]
    entry['shed_counts'] = {'history': shed_history,
                            'motions': shed_motions}
    return entry


def reactivated_archive_ids(w):
    """Institutions whose archive loss has been reactivated (P4).

    A reactivation record that restored nothing ('restored' ==
    'none' in history_loss: no recorded archive or no institution
    to rebuild from) does not count: the archive stays lost, and
    record() keeps rebuilding it as a trace stub instead of
    resurrecting it from the institution state.
    """
    return {entry['holder'] for entry in w.get('history_loss_log', [])
            if entry.get('kind') == 'archive_reactivated'
            and entry.get('restored') != 'none'}


def record(w):
    """Refresh the recorded archives from the institutions' state.

    Idempotent per period: the record is a pure function of the
    append-only state, so re-recording the same state changes nothing.
    Returns the store, or None when recording is off.

    With the P4 loss flag on, an archive recorded as lost in the
    history_loss log is rebuilt as a trace stub instead of being
    resurrected from the (still append-only) institution state --
    unless the loss has been reactivated, in which case the full
    archive is rebuilt. When the world carries an archive capacity
    (history_archive_capacity, P4 step 2), each recorded archive is
    trimmed to it; with no capacity key the record is unchanged.
    """
    if not history_base.enabled(w):
        return None
    store = build_all(w)
    if w.get('history_loss_version', 0) >= 1:
        reactivated = reactivated_archive_ids(w)
        for entry in w.get('history_loss_log', []):
            if (entry.get('kind') == 'archive_lost'
                    and entry.get('holder') in store
                    and entry.get('holder') not in reactivated):
                store[entry['holder']] = lost_stub(entry['holder'],
                                                   entry)
    capacity = w.get(CAPACITY_KEY)
    if capacity is not None:
        for entry in store.values():
            apply_capacity(entry, capacity)
    w[RECORD_KEY] = store
    return w[RECORD_KEY]


def archives(w):
    return deepcopy(w.get(RECORD_KEY, {}))


def for_institution(w, institution_id):
    entry = w.get(RECORD_KEY, {}).get(institution_id)
    return deepcopy(entry) if entry is not None else None


def counts(entry):
    """(history rows, motion rows) held by one archive record."""
    return len(entry.get('history', [])), len(entry.get('motions', []))
