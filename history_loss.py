"""Actual loss for extinct bearers (P4: D, loss and discontinuity).

Design section 3 (D) and plan section 1.6 (P4): P1b's extinction
sweep enumerates what a disappearing bearer was holding and records
the counts, changing nothing. This module attaches the loss policy
to those enumerations:

- belief.lost: when a person dies, the hypotheses in their belief
  store are lost -- removed from the store. A hypothesis the bearer
  transmitted while alive (P5 teaching: a taught candidate elsewhere
  carries taught_from/source_hyp_id pointing back) bears the
  transmission mark and is not lost: it survives in the receiver's
  candidate set, so it is excluded from the lost set (ledger #32's
  refinement, promised for the moment the mark was introduced).
  The loss is written to
  the loss log with the complete records of the lost hypotheses, so the
  loss itself leaves a trace: a reference to a lost hypothesis
  resolves as lost, never as silently absent, and no past record is
  rewritten (the loss is a loss of records, not a rewrite of past
  causality -- plan section 1.6, P4 acceptance).
- Archive loss: when an institution is dissolved, its archive is
  lost. The recorded archive becomes a trace stub (holder, loss
  period, the counts it held at loss) with no history or motion
  rows, and the per-period archive rebuild respects the loss
  (institution_archives.record consults the loss log), so the past
  the institution held can no longer be read back -- precedent
  reading (P3) included. An institution that merged is a transfer,
  not a loss, and is left alone.

Flag: ``history_loss_version >= 1`` in the world dict, on top of
the history record layer (history_base). With the flag off, apply()
is never called by the driver and changes nothing, so every
flag-off digest is unchanged. This step consumes no RNG: the loss
here is deterministic. The trace-dependent reactivation of a later
P4 step involves probability and gets its own RNG domain, declared
when it lands (plan section 3.7, 3-C).

Drive point (3-B declaration, plan section 4 "P4 start
declaration"): run.advance, directly after extinction.sweep at the
existing sweep point (after play.advance, before play.commit).
apply() works from the extinction_log entries it has not processed
yet; the processed set is derived from the loss log itself, so
resuming a run cannot apply a loss twice.

Step 2 (archive capacity): the world parameter
``history_archive_capacity`` bounds the rows each recorded archive
holds (institution_archives.apply_capacity). The parameter is a
world parameter precisely so it can be switched per branch
(start-declaration (b)); absent, the record is unbounded and
unchanged. Capacity shedding is a reversible access restriction on
the recorded vessel, not a loss: the institution's append-only
state is untouched, so raising or removing the capacity restores
the shed rows on the next record (review U-61). It must not be
read as irreversible loss; the losses of step 1 (a trace stub, an
emptied belief store) are the irreversible kind, undone only by
reactivation.

Step 3 (trace-dependent reactivation): a lost entry can be
reactivated -- the belief hypotheses recorded in the loss entry are
restored in full, and a lost archive is rebuilt from the
institution's state. The reactivation record states what was
actually restored ('restored': 'full', 'partial' when the archive
capacity shed rows from the rebuild, or 'none' when there was no
recorded archive or institution to rebuild from), so a failed or
partial restoration is never recorded as a complete one. A belief
bearer is dead by the time of the loss, so restored hypotheses do
NOT go back into the bearer's live hypothesis store (that would
read as the deceased believing again, connected to no living
subject -- review U-55): they are restored under the store's
'rediscovered' shelf, marked 'reactivated', as a recovered record
-- the same shape as an archive, whose reactivation rebuilds the
record vessel without resurrecting the institution. The loss entry
preserves the complete hypothesis record (a deepcopy of the whole
record, not only id/form/status -- review U-56), so the restoration
is complete rather than a partial reconstruction, and the
'reactivated' mark keeps restored records distinguishable from
ones the bearer held while alive. The trace amount and the
restored information are separate quantities (review U-57): the
trace governs only the reactivation probability, never how much is
restored, and each reactivation record states both ('trace' and
'restored'/'restored_rows') so an analysis cannot conflate them.
The per-period probability rises with the trace the loss left
(lost hypothesis count for beliefs; held history + motion rows for
archives): p = 1 - exp(-trace / scale) with the world parameter
``history_reactivation_scale``. The flat对照 parameter
``history_reactivation_flat_rate`` replaces that shape with a
trace-independent constant probability, so the acceptance contrast
(trace-dependent vs flat) is a parameter switch, not a code change
(start-declaration (c): the monotonic shape is fixed by design, the
coefficients are parameters).

3-C declaration (plan section 3.7): the reactivation draws use a
dedicated RNG domain, 'history-loss-reactivation-v2', keyed by
(world seed, holder kind, holder, loss period, current period)
through deferred_probability.keyed_rng. The world seed is part of
the key (review U-58; the v1 domain omitted it, so identical losses
in worlds with different seeds drew identical values and were not
independent replications). Keying by the loss and current
period makes each period's trial reproducible and prevents a
resumed run from drawing twice for the same trial. Reactivation
only ever trials entries lost in an earlier period, and each entry
is trialled until it reactivates (the reactivation itself is
recorded in the loss log, which is also how institution_archives
knows to rebuild the archive in full).
"""

import math
from copy import deepcopy

import deferred_probability
import history_base
import institution_archives

VERSION = 1
LOG_KEY = 'history_loss_log'
CAPACITY_KEY = institution_archives.CAPACITY_KEY
SCALE_KEY = 'history_reactivation_scale'
FLAT_KEY = 'history_reactivation_flat_rate'
REACTIVATION_DOMAIN = 'history-loss-reactivation-v2'

# Sentinel for configure_reactivation: passing CLEAR for scale or
# flat_rate removes that parameter from the world (review U-59).
# None keeps its long-standing meaning of "leave unchanged", which
# is why a distinct sentinel is needed to switch a world that was
# given a flat rate back to the trace-dependent shape.
CLEAR = object()


def enabled(w):
    return w.get('history_loss_version', 0) >= VERSION


def configure(w, on):
    if on:
        w['history_loss_version'] = VERSION
    else:
        w.pop('history_loss_version', None)


def configure_capacity(w, capacity):
    if capacity is None:
        w.pop(CAPACITY_KEY, None)
        return
    if capacity < 0:
        raise ValueError('history archive capacity must be >= 0')
    w[CAPACITY_KEY] = capacity


def configure_reactivation(w, scale=None, flat_rate=None):
    """Set (or, with CLEAR, remove) the reactivation parameters.

    None leaves the corresponding parameter unchanged. CLEAR
    removes it: in particular, clearing flat_rate returns a world
    to the trace-dependent shape set by scale (review U-59; before
    this, a flat rate, once set, could never be lifted, and the
    flat key silently shadowed any scale set afterwards).
    """
    # Validate every parameter before writing any of them: writing
    # scale first and only then validating flat_rate left the new
    # scale in the world when flat_rate was rejected, so a failed
    # call changed the configuration it claimed to reject
    # (review item 157).
    if scale is not None and scale is not CLEAR and scale <= 0:
        raise ValueError('history reactivation scale must be > 0')
    if (flat_rate is not None and flat_rate is not CLEAR
            and not 0 <= flat_rate <= 1):
        raise ValueError('history reactivation flat rate must be '
                         'within [0, 1]')
    if scale is CLEAR:
        w.pop(SCALE_KEY, None)
    elif scale is not None:
        w[SCALE_KEY] = scale
    if flat_rate is CLEAR:
        w.pop(FLAT_KEY, None)
    elif flat_rate is not None:
        w[FLAT_KEY] = flat_rate


def lost_archive_ids(w):
    """Institutions whose archive has been lost (from the loss log)."""
    return {entry['holder'] for entry in w.get(LOG_KEY, [])
            if entry.get('kind') == 'archive_lost'}


def _processed(w):
    return {(entry['holder_kind'], entry['holder'])
            for entry in w.get(LOG_KEY, [])}


def _lose_beliefs(w, entry, log):
    holder = entry['holder']
    store = w.get('beliefs', {}).get(holder, {})
    hypotheses = store.get('hypotheses', {})
    transmitted = {hyp.get('source_hyp_id')
                   for other in w.get('beliefs', {}).values()
                   for hyp in other.get('hypotheses', {}).values()
                   if hyp.get('origin') == 'taught'
                   and hyp.get('taught_from') == holder}
    # The loss entry preserves the complete hypothesis record (a
    # deepcopy of every field -- origin, taught_from, source_hyp_id,
    # evidence_refs, the season fields -- plus the id it was stored
    # under), so a later reactivation restores the hypothesis as it
    # was, not a partial reconstruction from id/form/status alone
    # (review U-56).
    lost = []
    for hyp_id, hyp in sorted(hypotheses.items()):
        if hyp_id in transmitted:
            continue
        preserved = deepcopy(hyp)
        preserved['id'] = hyp_id
        lost.append(preserved)
    if hypotheses:
        store['hypotheses'] = {}
        # Keep rule_experience's teacher index current: the holder's
        # own received hypotheses have left the live store (lazy
        # import: rule_experience reaches this module's callers).
        import rule_experience
        rule_experience.index_note_holder_cleared(w, holder)
    record = {'version': VERSION, 'period': w['period'],
              'kind': 'belief_lost', 'holder_kind': 'person',
              'holder': holder, 'count': len(lost),
              'hypotheses': lost}
    log.append(record)
    return record


def _lose_archive(w, entry, log):
    holder = entry['holder']
    record = {'version': VERSION, 'period': w['period'],
              'kind': 'archive_lost', 'holder_kind': 'institution',
              'holder': holder,
              'archive_history': entry.get('archive_history', 0),
              'archive_motions': entry.get('archive_motions', 0)}
    # Snapshot the membership at loss time (review3 G3 #204): the
    # experience layer attributes archive loss to these members, not
    # to whoever belongs to the institution when it later ingests
    # the row.
    institution = w.get('institutions', {}).get(holder)
    if institution is not None:
        record['members'] = list(institution.get('members', []))
    log.append(record)
    archives = w.get(institution_archives.RECORD_KEY, {})
    if holder in archives:
        archives[holder] = institution_archives.lost_stub(
            holder, record)
    return record


def apply(w):
    """Apply the loss policy to unprocessed extinction entries.

    Returns the loss records appended by this call ([] when the
    flag is off, the record layer is off, or nothing is new).
    Transfer candidates (merged institutions) are not losses and
    are skipped without a record.
    """
    if not enabled(w) or not history_base.enabled(w):
        return []
    log = w.setdefault(LOG_KEY, [])
    done = _processed(w)
    appended = []
    for entry in w.get('extinction_log', []):
        key = (entry.get('holder_kind'), entry.get('holder'))
        if key in done:
            continue
        if entry.get('holder_kind') == 'person':
            appended.append(_lose_beliefs(w, entry, log))
            done.add(key)
        elif (entry.get('holder_kind') == 'institution'
              and entry.get('kind') == 'loss_candidate'):
            appended.append(_lose_archive(w, entry, log))
            done.add(key)
    return appended


def trace_amount(entry):
    """How much trace a loss entry left behind.

    Beliefs: the number of hypotheses the loss recorded. Archives:
    the history + motion rows the archive held at loss.
    """
    if entry.get('kind') == 'belief_lost':
        return entry.get('count', 0)
    if entry.get('kind') == 'archive_lost':
        return (entry.get('archive_history', 0)
                + entry.get('archive_motions', 0))
    return 0


def reactivation_probability(w, trace):
    """The per-period reactivation probability for one lost entry.

    With the flat-rate parameter set, the probability is the flat
    rate regardless of trace (the trace-independent control). With
    the scale parameter set, p = 1 - exp(-trace / scale): zero
    trace never reactivates, and the probability rises monotonically
    with the trace. With neither parameter set, returns None (no
    reactivation is configured).
    """
    if FLAT_KEY in w:
        return w[FLAT_KEY]
    if SCALE_KEY in w:
        return 1.0 - math.exp(-trace / w[SCALE_KEY])
    return None


def _reactivated(w):
    return {(entry['holder_kind'], entry['holder'])
            for entry in w.get(LOG_KEY, [])
            if entry.get('kind') in ('belief_reactivated',
                                     'archive_reactivated')}


def _reactivate_beliefs(w, entry, log):
    holder = entry['holder']
    store = w.setdefault('beliefs', {}).setdefault(holder, {})
    # The bearer is dead (the loss is what made these hypotheses
    # lost), so the restored records do not re-enter the live
    # hypothesis store: they are shelved as 'rediscovered' records,
    # marked 'reactivated', in the complete form the loss preserved
    # (review U-55, U-56, U-57).
    rediscovered = store.setdefault('rediscovered', {})
    for lost in entry.get('hypotheses', []):
        restored = deepcopy(lost)
        hyp_id = restored.pop('id')
        restored['reactivated'] = True
        restored['reactivated_period'] = w['period']
        rediscovered[hyp_id] = restored
    record = {'version': VERSION, 'period': w['period'],
              'kind': 'belief_reactivated', 'holder_kind': 'person',
              'holder': holder, 'count': len(entry.get('hypotheses', [])),
              'lost_period': entry.get('period'),
              'restored_as': 'rediscovered_record',
              'trace': trace_amount(entry), 'restored': 'full'}
    log.append(record)
    return record


def _reactivate_archive(w, entry, log):
    holder = entry['holder']
    # The record states what was actually restored (review items
    # 19/20): 'full' only when every row of the rebuilt archive is
    # present, 'partial' when the capacity re-application shed rows
    # from the rebuild, and 'none' when there is nothing to rebuild
    # from (no recorded archive, or the institution itself is gone)
    # -- the previous code wrote 'full' in all three cases, so a
    # restoration that never happened was recorded as a success.
    record = {'version': VERSION, 'period': w['period'],
              'kind': 'archive_reactivated',
              'holder_kind': 'institution', 'holder': holder,
              'lost_period': entry.get('period'),
              'trace': trace_amount(entry), 'restored': 'none',
              'restored_rows': 0}
    archives = w.get(institution_archives.RECORD_KEY, {})
    institution = w.get('institutions', {}).get(holder)
    if holder in archives and institution is not None:
        rebuilt = institution_archives.build_archive(holder, institution)
        total_rows = (len(rebuilt.get('history', []))
                      + len(rebuilt.get('motions', [])))
        capacity = w.get(CAPACITY_KEY)
        if capacity is not None:
            institution_archives.apply_capacity(rebuilt, capacity)
        archives[holder] = rebuilt
        record['restored_rows'] = (len(rebuilt.get('history', []))
                                   + len(rebuilt.get('motions', [])))
        if rebuilt.get('shed_counts'):
            record['shed_counts'] = dict(rebuilt['shed_counts'])
        record['restored'] = ('full'
                              if record['restored_rows'] == total_rows
                              else 'partial')
    log.append(record)
    return record


def reactivate(w):
    """Trial reactivation for entries lost in an earlier period.

    Returns the reactivation records appended by this call. A no-op
    (mutating nothing) when the loss flag is off, the record layer
    is off, or no reactivation parameter is configured. Each entry
    is trialled once per period with the dedicated keyed RNG domain
    (see the module docstring, 3-C), so a resumed run replays the
    same trial instead of drawing again.
    """
    if not enabled(w) or not history_base.enabled(w):
        return []
    if reactivation_probability(w, 0) is None:
        return []
    log = w.setdefault(LOG_KEY, [])
    done = _reactivated(w)
    appended = []
    for entry in list(log):
        if entry.get('kind') not in ('belief_lost', 'archive_lost'):
            continue
        key = (entry['holder_kind'], entry['holder'])
        if key in done or entry.get('period', 0) >= w['period']:
            continue
        probability = reactivation_probability(w, trace_amount(entry))
        rng = deferred_probability.keyed_rng(
            REACTIVATION_DOMAIN, w.get('seed'), entry['holder_kind'],
            entry['holder'], entry.get('period'), w['period'])
        if rng.random() >= probability:
            continue
        if entry['kind'] == 'belief_lost':
            appended.append(_reactivate_beliefs(w, entry, log))
        else:
            appended.append(_reactivate_archive(w, entry, log))
        done.add(key)
    return appended
