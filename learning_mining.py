"""Future-mining adapter for the generic learning foundation (stage 1).

Supplies everything domain-specific that learning.py deliberately lacks:
the hypothesis lattice, the (o, r) meaning of a mining trial, and the
observation scope.  The lattice is a coarse set of affine maps on [0, 1];
the direct read is the baseline and the complement is only one candidate
among eight -- the reversal observed in this world is a consequence of
the disappearance law, and the general form to be learned is "the class
that was observed is not realized", so no reversal is baked in here.

Observation scope: rows of mining_lab['trials'] with status 'observed',
family 'calibration', and observed/realized values that read as bit
strings of length `chars` (the early-apparatus path; the shape of the
gemini_probe evidence).  The laboratory path's four-grade text readings
and family 'ordinary' rows are out of scope for this stage: scalarizing
them needs a separate meaning decision.  (o, r) maps a bit string to
[0, 1] by its binary value over 2**chars - 1, so chars=1 gives 0/1.

Wiring: trial rows are annotated at creation (interpretation / method /
belief_ref / explore, learning.py's L1/L2 connection), and season_end is
called from engine.finish, after the season's trials are final.  Beliefs
updated at season t are used from season t+1, per the design's update
order.  A holder's internal predictions are never fed back as outcomes:
only actual mining trials enter note_outcome (premise Q1).
"""

import learning


LATTICE = [
    ('direct', 0.0, 1.0),
    ('complement', 1.0, -1.0),
    ('uninformative', 0.5, 0.0),
    ('half', 0.0, 0.5),
    ('mid_half', 0.5, 0.5),
    ('quarter_half', 0.25, 0.5),
    ('mid_neg_half', 0.5, -0.5),
    ('high_neg_half', 0.75, -0.5),
]

ADAPTER = {'domain': 'future_mining', 'domain_key': ('future_mining',),
           'lattice': LATTICE, 'baseline': 'direct', 'origin': 'own_review'}

DOMAIN_KEY = learning.dkey(ADAPTER['domain_key'])

EPSILON = 0.1

TAU_HIT = learning.DEFAULTS['tau_hit']


def _round(value):
    return round(value, 12)


def scalarize(text, chars):
    """Bit string of length `chars` -> [0, 1]; None when not readable."""
    if not isinstance(text, str) or type(chars) is not int:
        return None
    if chars < 1 or len(text) != chars:
        return None
    if any(c not in '01' for c in text):
        return None
    if chars == 1:
        return float(int(text))
    return _round(int(text, 2) / (2 ** chars - 1))


def outcome(row):
    """The (o, r) pair a trial row contributes, or None when out of scope."""
    if row.get('status') != 'observed':
        return None
    if row.get('family') != 'calibration':
        return None
    o = scalarize(row.get('observed'), row.get('chars'))
    r = scalarize(row.get('realized'), row.get('chars'))
    if o is None or r is None:
        return None
    return (o, r)


def _active(store):
    if store is None:
        return None, None
    hyp_id = store['active'].get(DOMAIN_KEY)
    if hyp_id is None:
        return None, None
    hyp = store['hypotheses'][hyp_id]
    return hyp_id, (hyp['form'][0], hyp['form'][1])


# Index of trial counts keyed by (period, actor), built over
# mining_lab['trials']. Trials are append-only in every writer
# (early_mining, mining_lab, future_resources all append rows with the
# current period and never rewrite or remove earlier rows), so the
# index is extended with only the rows appended since it was built.
# The entry holds the list itself plus a digest of the (period,
# actor) keys of every indexed row; if the list is replaced, shrinks,
# or any already-indexed row's key has changed in place, the digest
# no longer matches and the index is rebuilt from the full list, so
# the counts are always the full-scan counts (review3 G3 #58: the
# old check -- length plus the identity of the last row -- could not
# see an in-place edit of an earlier row). One entry only: worlds
# are processed one at a time, and switching lists rebuilds.
# Counts for periods earlier than the newest period ever queried
# are pruned (review3 G3 #59): queries only ever ask for the current
# season's count, so keeping every past period's counts would hold
# the whole run's index in memory for a value nobody reads again.
_trial_index = {}


def _trial_keys_digest(trials, upto):
    return hash(tuple((t.get('period'), t.get('actor'))
                      for t in trials[:upto]))


def _season_trial_count(trials, period, holder):
    """Number of trials with this period and actor in `trials`.

    Same result as counting over the whole list; see _trial_index."""
    entry = _trial_index.get('entry')
    if entry is not None:
        if entry['trials'] is not trials:
            entry = None
        elif len(trials) < entry['built'] or (
                entry['built']
                and _trial_keys_digest(trials, entry['built'])
                != entry['digest']):
            entry = None
    if entry is None:
        entry = {'trials': trials, 'built': 0, 'digest': None,
                 'counts': {}, 'max_period': None}
        _trial_index['entry'] = entry
    counts = entry['counts']
    for t in trials[entry['built']:]:
        key = (t.get('period'), t.get('actor'))
        counts[key] = counts.get(key, 0) + 1
    entry['built'] = len(trials)
    entry['digest'] = _trial_keys_digest(trials, len(trials))
    if period is not None:
        if entry['max_period'] is None or period > entry['max_period']:
            entry['max_period'] = period
        for key in [k for k in counts
                    if k[0] is not None and k[0] < entry['max_period']]:
            del counts[key]
    return counts.get((period, holder), 0)


def annotate(w, row, rng):
    """Record the interpretation a trial was made under (L1/L2).

    Read-only with respect to belief state; consumes no main-stream
    randomness (the exploration draw comes from the learning substream,
    keyed by holder, season and the holder's trial count this season).
    Trials after an adoption carry method 'corrected_read' and the
    adopted hypothesis as belief_ref; exploration trials (epsilon of
    them) and pre-adoption trials are direct reads.
    """
    if not learning.enabled(w):
        return row
    oc = outcome(row)
    if oc is None:
        return row
    o, _r = oc
    holder = row['actor']
    season = w['period']
    store = w.get('beliefs', {}).get(holder)
    active_id, active_form = _active(store)
    lab = w.get('mining_lab', {})
    n = _season_trial_count(lab.get('trials', []), season + 1, holder)
    key = f"{learning.stream_key(holder, season, 'explore')}:{n}"
    explore = rng(w, key).random() < EPSILON
    if explore or active_form is None:
        row['interpretation'] = _round(o)
        row['method'] = 'direct_read'
        row['belief_ref'] = None
        row['explore'] = bool(explore)
    else:
        row['interpretation'] = _round(learning.predict(active_form, o))
        row['method'] = 'corrected_read'
        row['belief_ref'] = active_id
        row['explore'] = False
    return row


def season_end(w, rng, log):
    """Feed this season's trials to their holders and run the reviews.

    Holders are processed in sorted order; a holder's trials in the order
    they were recorded.  Adoption emits, in addition to the substrate's
    belief.hypothesis_adopted event, a belief.trial_reclassified event
    for each grounding trial that the adopted form turns from a miss
    into a hit -- the observable form of the reclassification record.
    Runs at most once per season.
    """
    if not learning.enabled(w):
        return []
    season = w['period']
    if w.get('learning_mining_period') == season:
        return []
    adapter = dict(ADAPTER)
    coef = w.get('learning_teach_trust_coef')
    if coef is not None:
        adapter['teach_trust_coef'] = coef
    lab = w.get('mining_lab', {})
    by_holder = {}
    for row in lab.get('trials', []):
        if row.get('period') != season + 1:
            continue
        oc = outcome(row)
        if oc is None:
            continue
        by_holder.setdefault(row['actor'], []).append((row, oc))
    transitions = []
    stores = {}
    for holder in sorted(by_holder):
        store = learning.get_store(w, holder, 'person', rng)
        stores[holder] = store
        for row, (o, r) in by_holder[holder]:
            learning.note_outcome(w, store, adapter, o, r, season,
                                  event_id=row.get('original'), weight=1.0)
    # Dormancy does not wait for trials (C-12): holders with no trial
    # this season still get the dormancy part of a review, so a
    # candidate whose holder had a quiet season can still retire.
    for holder in sorted(w.get('beliefs', {})):
        if holder in by_holder:
            continue
        store = w['beliefs'][holder]
        if not isinstance(store, dict) or 'hypotheses' not in store:
            continue
        transitions.extend(learning.review_domain(
            w, store, adapter, season, log, dormancy_only=True))
    by_original = {}
    for row in lab.get('trials', []):
        if row.get('original') is not None:
            by_original[row['original']] = row
    for holder in sorted(by_holder):
        store = stores[holder]
        for transition in learning.review_domain(w, store, adapter,
                                                 season, log):
            transitions.append(transition)
            if transition['kind'] != 'adopted':
                continue
            hyp = store['hypotheses'][transition['hyp_id']]
            form = (hyp['form'][0], hyp['form'][1])
            for ref_id in hyp['evidence_refs']:
                row = by_original.get(ref_id)
                if row is None:
                    continue
                oc = outcome(row)
                if oc is None:
                    continue
                o, r = oc
                was_hit = abs(r - o) < TAU_HIT
                is_hit = abs(r - learning.predict(form, o)) < TAU_HIT
                if is_hit and not was_hit:
                    log(w, 'belief.trial_reclassified', actor=holder,
                        trial=ref_id, hyp=transition['hyp_id'],
                        form=list(form))
    if learning.teaching_enabled(w):
        transitions.extend(_teach_phase(w, season, log))
    learning.record_values(w, season)
    w['learning_mining_period'] = season
    return transitions


def _teach_phase(w, season, log):
    """Stage 2+3a wiring: after the season's reviews, every holder with
    an adopted hypothesis transmits it to every other belief holder who
    does not already hold that form.  Deterministic (sorted order) and
    consumes no randomness; outcomes of transmitted hypotheses feed back
    into the senders' teaching statistics inside review_domain.
    """
    beliefs = w.get('beliefs', {})
    transitions = []
    for sender_id in sorted(beliefs):
        sender = beliefs[sender_id]
        active_id, _form = _active(sender)
        if active_id is None:
            continue
        for receiver_id in sorted(beliefs):
            if receiver_id == sender_id:
                continue
            new_id = learning.teach_candidate(
                w, sender, beliefs[receiver_id], active_id, season, log)
            if new_id is not None:
                transitions.append({'kind': 'taught', 'hyp_id': new_id,
                                    'from': sender_id, 'to': receiver_id})
    return transitions
