"""Optional, local, directed transfer of *current* personal affect vectors.

Rates are experimental upper bounds per direction per accepted face-to-face
contact, not estimated human probabilities. No emotion tag, motive, or norm is
inferred from the transmission. The existing personal decay/consumption applies.
"""
import affect_dynamics as affect

VERSION = 1
RATES = (0., .1, .3)


def configure(w, rate):
    if type(rate) not in (float, int) or rate not in RATES:
        raise ValueError('affect contagion rate must be 0, 0.1 or 0.3')
    if not rate:
        w.pop('affect_contagion', None)
        return
    if not affect.enabled(w):
        raise ValueError('affect contagion requires affect dynamics')
    w['affect_contagion'] = {'version': VERSION, 'rate': float(rate)}


def audit(w):
    if 'affect_contagion' not in w:
        return
    cfg = w['affect_contagion']
    if (not isinstance(cfg, dict) or set(cfg) != {'version', 'rate'}
            or type(cfg['version']) is not int or cfg['version'] != VERSION
            or type(cfg['rate']) not in (float, int) or cfg['rate'] not in RATES[1:]
            or not affect.enabled(w)):
        raise ValueError('invalid affect contagion configuration')


def prepare(w, k, j, api):
    """Snapshot both directions before the contact's updates and consumption."""
    if not w.get('affect_contagion') or not affect.enabled(w) or k == j:
        return None
    a, b = w['actors'][k], w['actors'][j]
    if (a['type'] != 'person' or b['type'] != 'person' or not api.live(a)
            or not api.live(b) or a['location'] != b['location']):
        return None
    return {x: (affect.own(w, x), affect.sources(w, x)) for x in (k, j)}


def _directed(w, src, dst, frozen, exchange_id, api):
    source, sources = frozen[src]
    recipient, _ = frozen[dst]
    strength = max(abs(x) for x in source.values())
    if strength < .005:
        return
    pref = w['actors'][dst].get('preferences', {})
    # A person's current social/care preferences influence their susceptibility.
    receptivity = .50 + .25 * affect.prob(pref.get('social', .5)) + .25 * affect.prob(pref.get('care', .5))
    tie = w['ties'].get(dst + ':' + src, {})
    openness = (.35 + .65 * affect.prob(tie.get('trust', .35))) * (1. - .80 * affect.prob(tie.get('conflict', 0.)))
    alignment = sum(recipient[d] * source[d] for d in affect.DIMS) / max(.01, sum(abs(v) for v in source.values()))
    # Conflicting affect can be resisted, but never artificially turned into its
    # opposite. All factors are bounded; transfer gain is at most .4.
    resistance = 1. + .65 * min(0., alignment)
    probability = w['affect_contagion']['rate'] * receptivity * openness * min(1., strength / .10)
    stream = api.stream_key(w, 'affect-contagion-v1', src, dst)
    draw = getattr(api, 'first_random', None)
    if (draw(w, stream) if draw else api.rng(w, stream).random()) >= probability:
        return
    gain = .40 * receptivity * openness * resistance
    before = affect.own(w, dst)
    after = {d: affect.limit(before[d] + gain * source[d], 1.) for d in affect.DIMS}
    delta = {d: after[d] - before[d] for d in affect.DIMS}
    if not any(delta.values()):
        return
    # The contagion count (the logged event and the affect.record
    # below) counts transmissions that actually changed the state.
    # A passed probability draw whose delta is all zero (e.g. a
    # saturated recipient) returns above without being counted, so
    # the count is not the number of successful draws and a
    # transmission rate cannot be estimated from it alone.
    old = w.setdefault('affect_state', {}).get(dst, {})
    state = dict(vector=after, last_period=w['period'], recent=list(old.get('recent', [])),
                 decay=old.get('decay', .48))
    w['affect_state'][dst] = state
    event = api.log(w, 'affect_contagion', actor=dst, peer=src, exchange=exchange_id,
                    source_affect=list(sources), source_vector=source, delta=delta,
                    probability=probability, gain=gain, draw_key=stream)
    state['recent'] = (state['recent'] + ['contagion:' + str(event['id'])])[-8:]
    affect.record(w, dst, 'contagion', before, after, source_ids=list(sources),
                  peer=src, exchange=exchange_id, contagion=event['id'])


def transmit(w, k, j, frozen, exchange_id, api):
    if frozen is None or not w.get('affect_contagion'):
        return
    # Both directions use the pre-contact snapshots. Neither can consume the
    # other's newly transmitted vector within the same encounter.
    for src, dst in ((k, j), (j, k)):
        _directed(w, src, dst, frozen, exchange_id, api)
