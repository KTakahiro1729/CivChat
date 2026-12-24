"""Procedure versions and self-amendment (N12).

Design: next-package design section 8.4 and plan section 1.7, unit
N12. The foothold is (a')-3: stance version records already stamp
the vote threshold in force when they were adopted. A procedure is
therefore carried as the ADOPT_STANCE content type 'procedure', and
its stance chain *is* the procedure version chain.

Rules (ledger #70):
  * Versions are immutable, append-only records.
  * A change takes effect from the next execution boundary: a
    version adopted in period t governs the judging of motions
    submitted in periods > t. A motion is always judged under the
    procedure in force at the motion's own (submission) period --
    "judged at submission" is the rule this module implements
    (external review 2026-12-20, finding 6: the execution-round
    period never selects the procedure).
  * Whether a change was adopted is judged under the *old*
    procedure: the motion that adopts version n+1 is evaluated with
    version n's threshold (judge() reads the procedure in force at
    the motion's own period, which is the previous version by the
    boundary rule above).
  * The comparison is strict: a motion passes only when its support
    share is *greater than* the threshold, exactly the conventional
    cfg judgment in governance. A share equal to the threshold does
    not pass, with or without a version in force (external review
    2026-12-20, finding 3: judge() previously used >=, so adopting
    an equal-threshold version silently changed tie outcomes).
  * No retroactivity: judging a past motion always uses the version
    in force at that motion's period, however many versions have
    been adopted since. judge() is a pure read, so the adoption
    judgment of any past round can be reproduced exactly.

Two-layer preservation (ledger #71): the audit layer (the stance
chain itself, outside the world) keeps every version immutably.
The world-internal archive holds a mirror of the chain and can lose
versions (oldest first, the P4 capacity semantics; the capacity is
this module's parameter). When a version is missing from the world
archive, validity questions that turn on it are *unconfirmable
inside the world* -- recorded as a state by validity_view(), never
raised as an error. judge() is the audit-layer read and always
answers; judge(..., rid=...) is the world-internal read and returns
None (unconfirmable) when the version that governed the motion has
been lost from that institution's world archive (external review
2026-12-20, U-18).

Loss is irreversible and sync is idempotent (U-17): a version shed
from the mirror is never re-registered by a later sync, and its
loss is recorded exactly once, so repeated syncs without a new
adoption change nothing.

A repeal record clears the in-force procedure from its period on,
exactly as stances.current_stance returns None after a repeal
(U-23): later motions fall back to the default procedure, while
motions from before the repeal are still judged under the version
that governed them (no retroactivity). The default procedure's
threshold is the institution's own cfg vote_threshold when its
governance settings are recorded, so judge() reproduces the
conventional judgment for periods before any version existed;
only an institution with no recorded settings falls back to the
module default 0.5 (U-20).

Default threshold over time (large review 2026-12-21, finding
15): the cfg vote_threshold of a version-less period is itself
changeable by ordinary motions, so reading the *current* cfg
value would make the re-judgment of a past motion depend on
later changes. The default threshold for a period is therefore
read from recorded history, in this order: (1) the per-season
snapshots season_end() appends to the state's
'default_threshold_history' (the cfg value in force from the
following period on); (2) the institution's passed
vote_threshold motions, whose recorded resolution period and
value reconstruct the changes (a period before the first such
change reads that motion's recorded previous_value, which
governance.vote stamps when the change passes); (3) only when
neither record covers the period, the current cfg value (the U-20 reading,
kept for worlds and periods that predate both records).
"""

import stances

VERSION = 1

DEFAULT_PROCEDURE = {'vote_threshold': 0.5, 'source': 'default'}


def validate_procedure(content):
    if not isinstance(content, dict) \
            or not {'vote_threshold'} <= set(content) \
            or not set(content) <= {'vote_threshold', 'review_cooldown'}:
        return False
    threshold = content['vote_threshold']
    if not isinstance(threshold, (int, float)) \
            or not 0.0 < threshold <= 1.0:
        return False
    cooldown = content.get('review_cooldown')
    if cooldown is not None and (type(cooldown) is not int or cooldown < 0):
        return False
    return True


def _register():
    if 'procedure' not in stances.CONTENT_TYPES:
        stances.register_type(
            'procedure', scope_kinds=('members',),
            review_trigger=None, has_evaluation_axis=False,
            validate=validate_procedure)


_register()


def configure(w, on=True, archive_capacity=None):
    if on:
        if archive_capacity is not None and archive_capacity < 0:
            raise ValueError('procedure archive capacity must be >= 0')
        w['procedure_versions_version'] = VERSION
        if 'procedure_versions' not in w:
            w['procedure_versions'] = {
                'version': VERSION,
                'params': {'archive_capacity': archive_capacity},
                'archive_mirror': {}, 'archive_losses': []}
        elif archive_capacity is not None:
            # Reconfiguration (U-30): an explicitly passed capacity
            # replaces the stored one, so re-running configure with
            # a new capacity takes effect; None means "not
            # specified" and leaves the stored value untouched.
            w['procedure_versions']['params']['archive_capacity'] = \
                archive_capacity
    else:
        w.pop('procedure_versions_version', None)


def enabled(w):
    return w.get('procedure_versions_version', 0) >= VERSION \
        and stances.enabled(w)


def _state(w):
    return w['procedure_versions']


# --- version chain (the audit layer) -------------------------------------------

def _chain_records(w, g):
    """Every record on the procedure stance chain (adoptions and
    repeals), in chain order. Pure read."""
    chain = (g.get('stances') or {}).get('procedure')
    if not chain:
        return []
    return chain['versions']


def versions(w, g):
    """Every adopted procedure version, from the audit chain.
    Immutable and complete, by construction of the stance chain.
    (Repeal records are not versions; they act on the chain through
    effective_procedure.)"""
    out = []
    for record in _chain_records(w, g):
        if record['action'] != 'adopt':
            continue
        out.append({'version': record['version'],
                    'period': record['period'],
                    'content': dict(record['content']),
                    'stamped_threshold':
                        record['procedure']['vote_threshold']})
    return out


def effective_procedure(w, g, period):
    """The procedure in force for a motion submitted at `period`:
    the latest version adopted in a strictly earlier period (a change
    takes effect from the next boundary), or the default. A repeal
    record in a strictly earlier period clears the in-force version
    from that point on (U-23), matching stances.current_stance,
    until a later adoption puts a new version in force. The
    default's threshold is the one in force at `period`, read
    from the recorded history by _default_threshold_at()
    (finding 15); the current cfg value is only the last
    fallback (U-20)."""
    in_force = None
    for record in _chain_records(w, g):
        if record['period'] >= period:
            continue
        if record['action'] == 'adopt':
            in_force = record
        elif record['action'] == 'repeal':
            in_force = None
    if in_force is None:
        threshold = _default_threshold_at(w, g, period)
        return {'vote_threshold': threshold, 'source': 'default',
                'version': None}
    return {'vote_threshold': in_force['content']['vote_threshold'],
            'review_cooldown': in_force['content'].get('review_cooldown'),
            'source': f'version:{in_force["version"]}',
            'version': in_force['version']}


def _rid_for(w, g):
    for rid, other in (w.get('institutions') or {}).items():
        if other is g:
            return rid
    return None


def _default_threshold_at(w, g, period):
    """The default (version-less) vote threshold in force at
    `period`, from recorded history rather than the current cfg
    value (finding 15; see the module docstring for the order of
    the records consulted). Pure read."""
    state = w.get('procedure_versions') or {}
    rid = _rid_for(w, g)
    history = (state.get('default_threshold_history') or {}).get(
        rid, []) if rid is not None else []
    recorded = None
    for entry in history:
        if entry['from_period'] <= period:
            recorded = entry['vote_threshold']
        else:
            break
    if recorded is not None:
        return recorded
    # Passed vote_threshold motions reconstruct the changes for
    # periods the snapshots do not cover: a change resolved in
    # period r governs motions submitted in periods >= r (such a
    # motion is judged in a round after r, by which time the
    # change has been applied).
    changed = None
    before_first_change = None
    for motion in g.get('motions', []):
        if motion.get('field') != 'vote_threshold' \
                or motion.get('status') != 'passed' \
                or not isinstance(motion.get('value'), (int, float)):
            continue
        effective = motion.get('resolved', motion['period'] + 1)
        if effective <= period:
            changed = motion['value']
        elif before_first_change is None and isinstance(
                motion.get('previous_value'), (int, float)):
            # No recorded change covers this period yet, so the
            # threshold then was the value the first later change
            # replaced (stamped by governance.vote, finding 15).
            before_first_change = motion['previous_value']
    if changed is not None:
        return changed
    if before_first_change is not None:
        return before_first_change
    cfg = (g.get('governance') or {}).get('vote_threshold')
    return cfg if isinstance(cfg, (int, float)) \
        else DEFAULT_PROCEDURE['vote_threshold']


def _record_default_threshold(w, g, rid):
    """Snapshot the institution's current default threshold as
    in force from the next period on (finding 15). Called from
    season_end(); appends only on a change, and a re-record for
    the same boundary replaces the pending entry, so repeated
    season ends without a threshold change change nothing."""
    cfg = (g.get('governance') or {}).get('vote_threshold')
    threshold = cfg if isinstance(cfg, (int, float)) \
        else DEFAULT_PROCEDURE['vote_threshold']
    state = _state(w)
    history = state.setdefault('default_threshold_history', {}) \
        .setdefault(rid, [])
    from_period = w['period'] + 1
    if history and history[-1]['from_period'] == from_period:
        history[-1]['vote_threshold'] = threshold
    elif not history or history[-1]['vote_threshold'] != threshold:
        history.append({'from_period': from_period,
                        'vote_threshold': threshold})


def judge(w, g, motion_period, support_share, rid=None):
    """Was a motion with this support, submitted in `motion_period`,
    adopted? Judged under the procedure in force at that period --
    for an amending motion, the old procedure. The comparison is
    strict (share > threshold), matching the conventional cfg
    judgment, so a tie at the threshold fails under both paths.
    Pure read: the same question about the same past round always
    gets the same answer, however the procedure has changed since
    (no retroactivity).

    With `rid` given, this is the world-internal read (U-18): if
    the version that governed the motion has been lost from that
    institution's world archive, the judgment cannot be confirmed
    inside the world and the result is None -- the unconfirmable
    state, not an error and not a guessed verdict. The default
    procedure needs no archive record and is always judgeable."""
    procedure = effective_procedure(w, g, motion_period)
    if rid is not None and procedure['version'] is not None:
        if validity_view(w, g, rid, procedure['version'])['world'] \
                != 'confirmable':
            return None
    return support_share > procedure['vote_threshold']


# --- world-internal archive (the losable layer) ----------------------------------

def sync_archive(w, g, rid):
    """Mirror the audit chain into the world archive, applying the
    capacity (oldest versions shed first, P4 semantics) when one is
    configured. Shed versions are recorded as losses.

    Idempotent (U-17): loss is irreversible, so a shed version is
    never re-registered by a later sync and its loss is recorded
    exactly once. The shed set is kept per institution in the
    state; losses recorded before the set existed are honoured by
    reading archive_losses as well. A sync with no new adoption
    and no capacity change therefore changes nothing."""
    if not enabled(w):
        return []
    state = _state(w)
    chain_versions = [row['version'] for row in versions(w, g)]
    mirror = state['archive_mirror'].setdefault(rid, [])
    # The shed set is created lazily on the first actual loss, so
    # a world that never sheds keeps its pre-U-17 state shape.
    lost_before = set((state.get('archive_shed') or {}).get(rid, [])) | {
        loss['version'] for loss in state['archive_losses']
        if loss['institution'] == rid}
    for version in chain_versions:
        if version not in mirror and version not in lost_before:
            mirror.append(version)
    capacity = state['params'].get('archive_capacity')
    lost = []
    if capacity is not None:
        while len(mirror) > capacity:
            shed = mirror.pop(0)
            state.setdefault('archive_shed', {}) \
                .setdefault(rid, []).append(shed)
            loss = {'institution': rid, 'version': shed,
                    'period': w['period'] + 1, 'kind': 'version.lost'}
            state['archive_losses'].append(loss)
            lost.append(loss)
    return lost


def validity_view(w, g, rid, version):
    """Two-layer view of one version: the audit layer always
    preserves it; the world layer reports 'confirmable' while its
    archive mirror holds the version and 'unconfirmable' after the
    mirror has lost it. Unconfirmability is a state, not an error."""
    in_audit = any(row['version'] == version for row in versions(w, g))
    mirror = _state(w)['archive_mirror'].get(rid, []) if enabled(w) else []
    return {'audit': 'preserved' if in_audit else 'absent',
            'world': 'confirmable' if version in mirror
                     else 'unconfirmable'}


def season_end(w, rng, log, api):
    if not enabled(w):
        return {}
    lost = []
    for rid in sorted(w.get('institutions', {})):
        lost += sync_archive(w, w['institutions'][rid], rid)
        _record_default_threshold(w, w['institutions'][rid], rid)
    return {'archive_losses': len(lost)}
