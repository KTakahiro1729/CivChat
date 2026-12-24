"""Rule outcomes as experience (L1-experience, provisional).

Roadmap position: the L-stage slice registered as "L1-experience
(provisional)" -- L1.1 (experience formation) and L1.3
(experience-based judgment) of the L roadmap, corresponding to Q6
answer #4. The formal adoption of the L stage itself stays a
separate, later judgment (plan status item 14); this unit is its
advance implementation and does not wire anything into governance
voting.

Formation (L1.1). Rule outcomes enter a person's experience field
(w['rule_experience'][actor]) only when the base layer recorded
them with their parties (ledger #76) -- an unrecorded outcome is
not an experience:

  * votes: every party of a symmetric decision record
    (decision_records) gains a 'vote' entry carrying their stance
    (propose / support / oppose), whether their side was adopted,
    and the record's refs (which include precedent references when
    the motion carried them: a precedent adjustment is experienced
    as part of the vote, since the base layer keeps no per-party
    adjustment record of its own).
  * institution lifecycle: members of an institution in the period
    it dissolves or merges gain a 'dissolved' / 'merged' entry.
    (Founding is not a source: the base layer records no founding
    period on the institution; see the start declaration.)
  * archive loss: when history_loss records an 'archive_lost'
    entry, the institution's members gain an 'archive_lost' entry.
  * belief loss: when history_loss records a 'belief_lost' entry,
    the living people still holding hypotheses taught by the
    deceased gain a 'teacher_lost' entry. "Still holding" means a
    hypothesis whose status is 'candidate' or 'held': dormant and
    abandoned hypotheses no longer count as held knowledge, and a
    holder who has died gains no new experience. The deceased's
    own field closes with them.

Loss entries carry the period recorded on the history_loss row
itself (the period the loss occurred), not the period in which
this layer happens to ingest the row, so a layer enabled or
re-run later does not redate the experience. Archive-loss
recipients are the members recorded on the loss row itself --
history_loss now snapshots the membership at loss time; rows
written before that snapshot existed fall back to the members
at ingestion time. Every
entry's refs name its source (the decision record's refs for
votes, the institution for lifecycle and archive loss, the
deceased teacher for teacher loss), so multiple losses of the
same institution or teacher stay distinguishable by period and
detail.

A source whose layer is off contributes nothing; that absence is a
condition of the world, recorded by the missing entries themselves.
In particular, vote experience is formed only through
decision_records: if that recording layer is off, no vote outcomes
exist as records and no vote experience forms. This dependency is
a declared design constraint of the formation layer, not a
fallback path -- there is no second source for vote outcomes.

Judgment (L1.3). disposition() reads a person's experience into a
summary a judgment can use: counts by kind, the share of votes in
which the person's side was adopted, and the adoption rate of
their own proposals (smoothed, bounded in [0, 1]). Whether any
decision procedure should consume this summary is the L stage's
own adoption question, deliberately not answered here.
"""

import decision_records
import learning

VERSION = 1

# Q6 #4 connection (2026-12-24 start declaration): causal_outcome
# results enter the actor's experience field and memories, behind
# --rule-outcome-feedback (default off). The reward values are new
# constants registered in the assumptions ledger (#93): the ends of
# the [0, 1] range would make every rule outcome the most salient
# memory and push activity memories aside.
FEEDBACK_VERSION = 1
REWARD_ACHIEVED = 0.75
REWARD_FAILED = 0.25
MEMORY_ACTIVITY = 'causal_rule'


def configure(w, on=True):
    if on:
        w['rule_experience_version'] = VERSION
        w.setdefault('rule_experience', {})
        w.setdefault('rule_experience_state', {
            'version': VERSION, 'seen_votes': [],
            'seen_closures': [], 'seen_losses': 0})
    else:
        w.pop('rule_experience_version', None)


def configure_feedback(w, on=True):
    if on:
        w['rule_outcome_feedback_version'] = FEEDBACK_VERSION
        state = w.setdefault('rule_experience_state', {
            'version': VERSION, 'seen_votes': [],
            'seen_closures': [], 'seen_losses': 0})
        state.setdefault('seen_causal_outcomes', [])
        state.setdefault('pending_causal_outcomes', [])
    else:
        w.pop('rule_outcome_feedback_version', None)


def feedback_enabled(w):
    return w.get('rule_outcome_feedback_version', 0) >= FEEDBACK_VERSION \
        and enabled(w)


def note_causal_outcome(w, event):
    """Queue a causal_outcome event for season-end formation.

    Called from engine.log() only in worlds carrying the feedback
    switch. The event itself may not be kept in w['events'] (that
    depends on the log mode), so the queue is the formation source;
    deduplication is by event id, here and again at formation.
    """
    if not feedback_enabled(w):
        return False
    state = w['rule_experience_state']
    seen = set(state['seen_causal_outcomes'])
    pending_ids = {row['id'] for row in state['pending_causal_outcomes']}
    if event['id'] in seen or event['id'] in pending_ids:
        return False
    state['pending_causal_outcomes'].append({
        'id': event['id'], 'period': event['period'],
        'actor': event.get('actor'), 'innovation': event.get('innovation'),
        'rule': event.get('rule'), 'peer': event.get('peer'),
        'magnitudes': event.get('magnitudes'),
        'achieved': bool(event.get('achieved'))})
    return True


def enabled(w):
    return w.get('rule_experience_version', 0) >= VERSION \
        and learning.enabled(w)


def _field(w, actor):
    return w['rule_experience'].setdefault(actor, [])


def _append(w, actor, kind, period, refs, detail):
    entry = {'kind': kind, 'period': period, 'refs': list(refs),
             'detail': detail}
    _field(w, actor).append(entry)
    return entry


def _vote_entries(w, period):
    state = w['rule_experience_state']
    # Membership is tested against a set built once per sweep; the
    # stored form stays the plain list it has always been, so saved
    # worlds are unchanged.
    seen_votes = set(state['seen_votes'])
    made = 0
    for record in decision_records.records(w, period=period):
        mid = record['motion_id']
        if mid in seen_votes:
            continue
        seen_votes.add(mid)
        state['seen_votes'].append(mid)
        for party in record['parties']:
            _append(w, party['actor'], 'vote', period, record['refs'], {
                'institution': record['institution'], 'motion_id': mid,
                'field': record['field'], 'stance': party['stance'],
                'adopted': party['adopted'], 'passed': record['passed']})
            made += 1
    return made


def _lifecycle_entries(w, period):
    state = w['rule_experience_state']
    seen_closures = set(state['seen_closures'])
    made = 0
    for rid in sorted(w.get('institutions', {})):
        g = w['institutions'][rid]
        if g.get('closed') != period:
            continue
        if g.get('status') not in ('dissolved', 'merged'):
            continue
        if rid in seen_closures:
            continue
        seen_closures.add(rid)
        state['seen_closures'].append(rid)
        for member in g.get('members', []):
            _append(w, member, g['status'], period, [rid], {
                'institution': rid, 'reason': g.get('close_reason')})
            made += 1
    return made


# --- teacher index (runtime only) ---------------------------------------
#
# Reverse index of the belief stores: teacher id -> {holder id:
# [hyp_id, ...]}, covering exactly the hypotheses whose taught_from
# names the teacher, in each store's own insertion order. It exists
# so that a belief_lost row no longer rescans every holder's every
# hypothesis for every loss (holders x hypotheses x losses).
#
# The index is never stored in the world: saved worlds keep their
# previous shape, and a world loaded from a checkpoint simply has no
# cache entry, so the index is built from the stores on first use.
# It is maintained at the points where a taught_from-bearing
# hypothesis enters or leaves a live store:
#
#   * learning.teach_candidate -- a transmitted hypothesis is added
#     to the receiver's store (index_note_taught).
#   * history_loss._lose_beliefs -- the deceased holder's own store
#     is emptied (index_note_holder_cleared). Hypotheses the deceased
#     taught to others live in those others' stores and are not
#     touched, matching the scan this replaces.
#   * history_loss._reactivate_beliefs -- restored hypotheses are
#     shelved under the store's 'rediscovered' records, not back in
#     the live 'hypotheses' the loss scan reads, so there is nothing
#     to add to the index.
#   * learning.review_domain / official_hypothesis.sync_official --
#     the hypotheses they create carry no taught_from, so the index
#     is unaffected.
#
# As a backstop for any path that bypasses those points (direct
# store edits, a wholesale replacement of w['beliefs']), each use
# first checks a fingerprint of the stores and rebuilds the index
# when it does not match. The fingerprint is over content -- every
# hypothesis's id and taught_from, per holder, in insertion order --
# so an in-place change to a hypothesis's taught_from is detected,
# not only a change in dict identity or size (review3 G3 #23).
# The two index_note_* functions update the fingerprint by applying
# only the change they were told about to the previously recorded
# fingerprint; they never recompute it from the current stores, so
# an un-noted change made through another path is not silently
# certified as indexed (review3 G3 #24). The cache is bounded: at
# most _TEACHER_INDEX_MAX_WORLDS worlds are held, oldest first out,
# and drop_teacher_index() releases a world's entry explicitly, so
# discarded worlds do not accumulate for the life of the process
# (review3 G3 #25).

_TEACHER_INDEX = {}
_TEACHER_INDEX_MAX_WORLDS = 8


def _beliefs_fingerprint(beliefs):
    return tuple(sorted(
        (holder_id, tuple(
            (hyp_id, hyp.get('taught_from'))
            for hyp_id, hyp in store.get('hypotheses', {}).items()))
        for holder_id, store in beliefs.items()))


def _build_teacher_index(beliefs):
    index = {}
    for holder_id in sorted(beliefs):
        for hyp in beliefs[holder_id].get('hypotheses', {}).values():
            teacher = hyp.get('taught_from')
            if teacher is None:
                continue
            index.setdefault(teacher, {}).setdefault(
                holder_id, []).append(hyp['hyp_id'])
    return index


def drop_teacher_index(w):
    """Release the cached teacher index for a world (review3 G3 #25)."""
    _TEACHER_INDEX.pop(id(w.get('beliefs', {})), None)


def _teacher_index(w):
    beliefs = w.get('beliefs', {})
    fingerprint = _beliefs_fingerprint(beliefs)
    cached = _TEACHER_INDEX.get(id(beliefs))
    if cached is not None and cached[0] == fingerprint:
        return cached[1]
    index = _build_teacher_index(beliefs)
    _TEACHER_INDEX[id(beliefs)] = (fingerprint, index)
    while len(_TEACHER_INDEX) > _TEACHER_INDEX_MAX_WORLDS:
        _TEACHER_INDEX.pop(next(iter(_TEACHER_INDEX)))
    return index


def index_note_taught(w, teacher, holder_id, hyp_id):
    """Maintain the index for one transmitted hypothesis added to a
    live store (learning.teach_candidate). No-op when this world has
    no cached index yet; it is then built complete on first use."""
    beliefs = w.get('beliefs', {})
    cached = _TEACHER_INDEX.get(id(beliefs))
    if cached is None:
        return
    fingerprint, index = cached
    index.setdefault(teacher, {}).setdefault(holder_id, []).append(
        hyp_id)
    # Apply only this addition to the recorded fingerprint. Anything
    # else that changed in the stores keeps mismatching, so the next
    # use rebuilds instead of trusting a partially updated index.
    updated = dict(fingerprint)
    updated[holder_id] = updated.get(holder_id, ()) + (
        (hyp_id, teacher),)
    _TEACHER_INDEX[id(beliefs)] = (
        tuple(sorted(updated.items())), index)


def index_note_holder_cleared(w, holder_id):
    """Maintain the index for a holder whose live store was emptied
    (history_loss._lose_beliefs): the holder's own received
    hypotheses leave every teacher's entry."""
    beliefs = w.get('beliefs', {})
    cached = _TEACHER_INDEX.get(id(beliefs))
    if cached is None:
        return
    fingerprint, index = cached
    for teacher in list(index):
        holders = index[teacher]
        if holder_id in holders:
            del holders[holder_id]
            if not holders:
                del index[teacher]
    updated = dict(fingerprint)
    if holder_id in updated:
        updated[holder_id] = ()
    _TEACHER_INDEX[id(beliefs)] = (
        tuple(sorted(updated.items())), index)


def _loss_entries(w, period):
    state = w['rule_experience_state']
    log_rows = w.get('history_loss_log', [])
    fresh = log_rows[state['seen_losses']:]
    made = 0
    for row in fresh:
        occurred = row.get('period', period)
        if row.get('kind') == 'archive_lost':
            rid = row.get('institution') or row.get('holder')
            g = w.get('institutions', {}).get(rid or '')
            if g is None:
                continue
            # Recipients are the members at loss time, as recorded on
            # the loss row when it was written (review3 G3 #204);
            # older rows without the snapshot fall back to the
            # institution's current members.
            members = row.get('members')
            if members is None:
                members = g.get('members', [])
            for member in members:
                _append(w, member, 'archive_lost', occurred,
                        [rid] if rid else [],
                        {'institution': rid,
                         'loss_ref': f'archive_lost:{rid}:{occurred}'})
                made += 1
        elif row.get('kind') == 'belief_lost':
            deceased = row.get('holder')
            taught_by = _teacher_index(w).get(deceased, {})
            for holder_id in sorted(taught_by):
                if holder_id == deceased:
                    continue
                store = w['beliefs'][holder_id]
                if store.get('holder_kind') != 'person':
                    continue
                holder = w.get('actors', {}).get(holder_id)
                if holder is not None and not holder.get(
                        'alive', holder.get('active', True)):
                    continue
                taught = [h for h in store['hypotheses'].values()
                          if h.get('taught_from') == deceased
                          and h.get('status', 'held')
                          not in ('dormant', 'abandoned')]
                if taught:
                    _append(w, holder_id, 'teacher_lost', occurred,
                            [deceased] if deceased else [],
                            {'teacher': deceased,
                             'hypotheses': [h['hyp_id'] for h in taught],
                             'loss_ref':
                                 f'belief_lost:{deceased}:{occurred}'})
                    made += 1
    # The processed position advances only after every fresh row has
    # been processed (review3 G3 #206): advancing it first would
    # silently drop the remaining rows if processing raised midway,
    # and no later sweep would ever form their experiences.
    state['seen_losses'] = len(log_rows)
    return made


def _causal_outcome_entries(w, period):
    """Form queued causal_outcome results into experience + memory.

    Actor only: the peer was chosen as the trial's counterpart, and
    whether the peer received the outcome differs by rule (start
    declaration, judgment point 4). The memory entry uses the same
    shape and last-15 trimming as the activity path in engine.py;
    it is formed at season end, so it is read from the next period.
    """
    state = w['rule_experience_state']
    pending = state.get('pending_causal_outcomes', [])
    if not pending:
        return 0
    seen = set(state.setdefault('seen_causal_outcomes', []))
    made = 0
    for row in pending:
        if row['id'] in seen:
            continue
        seen.add(row['id'])
        state['seen_causal_outcomes'].append(row['id'])
        actor = row['actor']
        if not isinstance(actor, str):
            continue
        _append(w, actor, 'causal_outcome', row['period'],
                [row['innovation']] if row['innovation'] else [], {
                    'innovation': row['innovation'], 'rule': row['rule'],
                    'peer': row['peer'], 'magnitudes': row['magnitudes'],
                    'achieved': row['achieved'],
                    'event_id': row['id']})
        person = w.get('actors', {}).get(actor)
        if person is not None and person.get('type') == 'person':
            reward = REWARD_ACHIEVED if row['achieved'] else REWARD_FAILED
            person['memories'] = (person.get('memories', []) + [{
                'period': row['period'], 'activity': MEMORY_ACTIVITY,
                'reward': reward}])[-15:]
        made += 1
    state['pending_causal_outcomes'] = []
    return made


def formation_sweep(w, rng, log, api):
    if not enabled(w):
        return {}
    period = w['period'] + 1
    out = {'votes': _vote_entries(w, period),
           'lifecycle': _lifecycle_entries(w, period),
           'losses': _loss_entries(w, period)}
    if feedback_enabled(w):
        out['causal_outcomes'] = _causal_outcome_entries(w, period)
    return out


def experience_of(w, actor):
    return list(w.get('rule_experience', {}).get(actor, []))


def disposition(w, actor):
    """The L1.3 readout: what a judgment could see of a person's
    rule experience. Bounded shares, no hidden state."""
    entries = experience_of(w, actor)
    counts = {}
    for entry in entries:
        counts[entry['kind']] = counts.get(entry['kind'], 0) + 1
    votes = [e for e in entries if e['kind'] == 'vote']
    proposals = [e for e in votes if e['detail']['stance'] == 'propose']
    adopted_share = (sum(1 for e in votes if e['detail']['adopted'])
                     / len(votes)) if votes else None
    proposal_rate = None
    if proposals:
        raw = sum(1 for e in proposals if e['detail']['adopted']) \
            / len(proposals)
        proposal_rate = round((raw * len(proposals) + 0.5)
                              / (len(proposals) + 1), 6)
    causal = [e for e in entries if e['kind'] == 'causal_outcome']
    causal_share = (sum(1 for e in causal if e['detail']['achieved'])
                    / len(causal)) if causal else None
    return {'counts': counts, 'votes': len(votes),
            'adopted_share': adopted_share,
            'proposal_rate': proposal_rate,
            'causal_outcomes': len(causal),
            'causal_achieved_share': causal_share}


def season_end(w, rng, log, api):
    return formation_sweep(w, rng, log, api)
