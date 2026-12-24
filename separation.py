"""Separation window (item 28): an experiment variable (plan 3.9 type (i)).

The world may carry a declaration

    w['separation_window'] = {'sites': [site_a, site_b],
                              'start': START, 'end': END}

stored at configure time, so continuation segments inherit the window
without re-passing the flag (the --emotion-shuffle precedent). Periods
are journal periods -- the 1-based period numbers events carry -- and
the window is active while START <= period < END, where the current
journal period is w['period'] + 1.

While active, detailed-actor contact between the two sites is
suppressed at three decision points: the travel destination
decision in engine.py (the chosen travel simply does not happen;
the actor is not re-routed to another destination), the inter-site
postal exchange in engine.py (the exchange does not take place),
and migration in community.py (a permanent move between the two
sites does not happen; other contacts outside the pair are still
considered). Migration was added after a review pointed out that
people could still move permanently between the sites while travel
and post were suppressed, which weakened the separation the
experiment is meant to create. The opening and closing of
the window are recorded in the journal as
'separation_window' events (phase 'open' / 'close'), so the
intervention leaves a trace in the world's own record (design memo
section 8, remedy 2). Individual suppressed attempts are not recorded:
travel is dropped at the decision point, so no attempt event exists,
and completeness is checked by the absence of pair contact events
inside the window.

No declaration in the world: no branch anywhere is entered, so
flag-off trajectories are unchanged (flag_baseline base config).
"""


def declaration(w):
    return w.get('separation_window')


def configure(w, site_a, site_b, start, end):
    try:
        start = int(start)
        end = int(end)
    except (TypeError, ValueError):
        raise ValueError('--separation-window START and END must be integers') from None
    if site_a == site_b:
        raise ValueError('--separation-window requires two different sites')
    sites = w.get('sites') or {}
    for site in (site_a, site_b):
        if site not in sites:
            raise ValueError(f'--separation-window: unknown site {site!r}')
    if start < 1:
        raise ValueError('--separation-window START must be >= 1 (journal periods are 1-based)')
    if end <= start:
        raise ValueError('--separation-window END must be greater than START')
    w['separation_window'] = {'sites': [site_a, site_b], 'start': start, 'end': end}
    return w['separation_window']


def journal_period(w):
    return w['period'] + 1


def active(w, period=None):
    decl = declaration(w)
    if not decl:
        return False
    if period is None:
        period = journal_period(w)
    return decl['start'] <= period < decl['end']


def is_pair(w, site_x, site_y):
    decl = declaration(w)
    if not decl or site_x == site_y:
        return False
    a, b = decl['sites']
    return (site_x == a and site_y == b) or (site_x == b and site_y == a)


def blocks(w, site_x, site_y):
    """True when contact between site_x and site_y is suppressed now."""
    return active(w) and is_pair(w, site_x, site_y)


def season_start(w, log):
    """Record the window opening/closing in the journal, once per period.

    Called from engine.step right after begin(), i.e. at the start of
    the period's processing, so the open event precedes any contact
    event of the opening period and the close event precedes any
    contact event of the closing period.
    """
    decl = declaration(w)
    if not decl:
        return
    period = journal_period(w)
    if period == decl['start']:
        log(w, 'separation_window', phase='open', sites=list(decl['sites']),
            start=decl['start'], end=decl['end'])
    elif period == decl['end']:
        log(w, 'separation_window', phase='close', sites=list(decl['sites']),
            start=decl['start'], end=decl['end'])
