"""Universal, motive-driven travel (opt-in via w['universal_travel']).

Everyone evaluates travel (not only occupations that list it). The probability gets
motive terms (curiosity/belonging needs, trusted contacts reachable by a route) and the
destination is drawn by weight (trusted contacts, same faith, price gap), not uniformly.
Weights are uncalibrated experiment constants, see docs/decisions/universal-travel.md.
Residence never changes here; migration stays a separate path.
"""
BASE = .03                       # replaces the occupation-level base (.35) for non-travel types
W_CURIOSITY, W_BELONGING, W_FAR = .15, .15, .10   # probability terms
W_TRUST, W_FAITH, W_PRICE = 1.0, .5, 1.0          # destination weight terms (on top of 1)
TRUST_MIN = .4


def active(w):
    return bool(w.get('universal_travel'))


def applies(w, a):
    return active(w) and a['type'] == 'person' and 'travel' not in a['special']


def contacts(w, k):
    """({site: trusted live contacts}, {site: of those, same faith})."""
    a = w['actors'][k]
    trusted, same = {}, {}
    for j in w['neighbors'].get(k, []):
        b = w['actors'].get(j)
        t = w['ties'].get(k + ':' + j, {})
        if not b or not b.get('alive', b.get('active', True)) or t.get('trust', 0) < TRUST_MIN:
            continue
        trusted[b['location']] = trusted.get(b['location'], 0) + 1
        # Missing faith on both sides is not a shared faith: two absent
        # values (None == None) must not count as "same".
        faith_a = a.get('identity', {}).get('faith')
        if faith_a is not None and b.get('identity', {}).get('faith') == faith_a:
            same[b['location']] = same.get(b['location'], 0) + 1
    return trusted, same


def dest_weights(w, k, sites, site_region):
    """Weight per candidate destination site."""
    trusted, same = contacts(w, k)
    home = w['regions'][site_region(w, w['actors'][k]['location'])]['cost_index']
    return {s: 1 + W_TRUST * min(trusted.get(s, 0), 3) / 3 + W_FAITH * min(same.get(s, 0), 3) / 3
            + W_PRICE * min(1., abs(w['regions'][site_region(w, s)]['cost_index'] / home - 1)) for s in sites}


def bonus(w, k, sites):
    """Probability shift (replaces the LIB base) given reachable destination sites."""
    n = w['actors'][k].get('life', {}).get('needs', {})
    trusted, _ = contacts(w, k)
    far = sum(1 for s in sites if trusted.get(s))
    return (BASE - .35 + W_CURIOSITY * (n.get('curiosity', .4) - .4) + W_BELONGING * (n.get('belonging', .4) - .4)
            + W_FAR * min(1., far / 2))
