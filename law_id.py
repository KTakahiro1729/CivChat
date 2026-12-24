"""Q6 law-identification experiments (preregistration 2026-12-20).

Four conditions, each an independent boolean flag (plan 3.9 species
(i) experimental variable; the guarantee is off-equivalence with the
current code plus a golden for each on-configuration):

  bothstop  --q6-bothstop: the living-cost collection side of law 12
            is stopped. The due is still fixed (law 11, so the need
            measure keeps its basis), nothing is paid to the
            background sector for it, and the unpaid part is NOT
            accumulated as arrears (preregistration J4 (i)). The
            household-spent accounting in the markets is kept at the
            amount that would have been paid, so the affordable
            measure keeps its current definition (J4 (ii)); the
            consumed reading for this condition is reference-only.
            The income side of condition (a) is the existing
            --background-strength 0, not part of this module.
  internal  --q6-internal: internal marketisation, built on the
            bothstop base (J5). The living-cost payment is made, but
            its recipients are the actors who produced the household
            goods instead of the background sector (law 12 payee and
            law 17 connection change). The amount due for each payer
            is split across industries by the household basket
            weights (law 15), and within an industry across that
            region's producers in proportion to the previous
            period's actual output recorded by society.income
            (J6 (ii)(b)); where no previous output is recorded for a
            producer, its planned output (annual receipts x 25)
            stands in. The aggregate sector actors PUBLIC ('11',
            '12', '13') are not recipients (J6): their share of an
            industry's amount is paid to the background sector
            instead of being redistributed.
  noprof    --q6-noprof: every actor of one industry (food, J7) is
            excluded from the world. This is an initial condition,
            not a flag on the running world: the exclusion is applied
            once at branch creation (period 0, before the first
            season) by apply_exclusion(), and new_adult entry is
            gated so the industry cannot return through law 9 entry.
            Removed actors' cash moves to the background sector, so
            the money-conservation audit invariant (total equals the
            initial total) is untouched.
  notrade   --q6-notrade: inter-actor sales are stopped (J8 (a)):
            engine.sell() never executes, the trade activity keeps
            its exchange but sells nothing, and society.bargain()
            (technology licence sales) is not called. Social, family
            and aid exchanges are untouched, and so is the aggregate
            regional trade in society.clear(). Note: the SF mining
            layer (future_resources) settles its reserved
            ordinary-trade records through engine.sell() and raises
            when a sale cannot settle, so this condition is only
            defined together with the Q6 common conditions, which
            include --sf-off (preregistration section 4); the flag
            baseline config for this condition composes --sf-off
            for the same reason.

A world without the 'law_id' key behaves exactly as before this
experiment: every hook below is a no-op and no extra state is
written.

configure() adds conditions to the ones already stored on the
world (it never replaces the stored setting), and the bothstop and
internal conditions cannot be combined: internal already includes
the bothstop base, and the two names prescribe different handling
of the same payment.
"""
import econ_base
import money_units
import sectors

LIVING_COST_REASON = '通常生活・組織運営費'
SALE_REASON = '物品・利用権の購入'
EXCLUDED_INDUSTRY = 'food'
PUBLIC = ('11', '12', '13')
CONDITIONS = ('bothstop', 'internal', 'noprof', 'notrade')


def configure(w, bothstop=False, internal=False, noprof=False,
              notrade=False):
    # Conditions accumulate: a later call adds its conditions to the
    # ones already stored on the world instead of replacing the whole
    # setting, so adding one condition on a branch never silently
    # drops a condition set earlier (review finding 16). Auxiliary
    # keys stored under 'law_id' (e.g. 'excluded_actors') are kept
    # for the same reason.
    cfg = dict(w.get('law_id') or {})
    if bothstop:
        cfg['bothstop'] = True
    if internal:
        cfg['internal'] = True
    if noprof:
        cfg['noprof'] = True
    if notrade:
        cfg['notrade'] = True
    if not any(cfg.get(name) for name in CONDITIONS):
        raise ValueError('law_id.configure needs at least one condition')
    if cfg.get('bothstop') and cfg.get('internal'):
        # The two conditions prescribe different handling of the same
        # living-cost payment (stop it entirely vs pay it to the
        # producers); internal already contains the bothstop base, so
        # naming both makes the recorded condition disagree with the
        # intervention that actually runs (review finding 88).
        raise ValueError(
            'law_id conditions bothstop and internal cannot be '
            'combined; internal already includes the bothstop base')
    w['law_id'] = cfg
    return cfg


def active(w):
    return bool(w.get('law_id'))


def condition_record(w):
    """The condition-defining part of the stored law_id setting,
    for the experiment-conditions fingerprint (review 140/142).

    None when no Q6 condition is stored. Otherwise every condition
    is named with an explicit boolean (an absent key and a stored
    False are the same condition and must fingerprint alike), the
    excluded industry is named when noprof is on, and any recorded
    intervention start period is kept. Outcome records stored
    under the same key are not conditions and are left out:
    'excluded_actors' is written by apply_exclusion() and counts
    how many actors the exclusion removed, so including it would
    make the conditions digest change as the experiment is set up
    and differ between worlds under identical conditions. Any
    other auxiliary key is kept under 'auxiliary' so that an
    unrecognised stored setting still changes the fingerprint
    instead of being silently dropped.
    """
    cfg = w.get('law_id')
    if not cfg:
        return None
    record = {name: bool(cfg.get(name)) for name in CONDITIONS}
    if record['noprof']:
        record['excluded_industry'] = EXCLUDED_INDUSTRY
    known = set(CONDITIONS) | {'excluded_actors'}
    for key in ('started_period', 'start_period', 'applied_period',
                'intervention_period', 'since_period'):
        if key in cfg:
            record[key] = cfg[key]
            known.add(key)
    auxiliary = {key: cfg[key] for key in sorted(cfg)
                 if key not in known}
    if auxiliary:
        record['auxiliary'] = auxiliary
    return record


def _on(w, name):
    return bool(w.get('law_id', {}).get(name))


def bothstop(w):
    return _on(w, 'bothstop')


def internal(w):
    return _on(w, 'internal')


def notrade(w):
    return _on(w, 'notrade')


def no_living_cost(w):
    """Law 12 collection is stopped (condition (a), and the base of
    (b) before its payee change is applied)."""
    return bothstop(w) or internal(w)


def excluded_industry(w):
    return EXCLUDED_INDUSTRY if _on(w, 'noprof') else None


def industry_of(a):
    return a.get('industry') or sectors.classify(a)


def entry_blocked(w, candidate):
    """True when a would-be entrant belongs to the excluded industry.
    `candidate` only needs the fields sectors.classify reads."""
    ex = excluded_industry(w)
    return ex is not None and sectors.classify(candidate) == ex


def apply_exclusion(w, api):
    """Remove every actor of the excluded industry from a period-0
    world (condition (c)). Returns the removed actor ids.

    Cash is transferred to the background sector (money total and the
    audit invariant are preserved); references in ties, neighbours,
    tracking lists, links, templates, spouse fields and child
    parent lists are scrubbed.
    """
    ex = excluded_industry(w)
    if ex is None:
        return []
    removed = [k for k, a in w['actors'].items()
               if industry_of(a) == ex]
    if not removed:
        return []
    gone = set(removed)
    for k in removed:
        # Direct move, as before, but the inflow is recorded in
        # background_flows so the money audit can reconcile the
        # background balance (review110 B-16). The payment entrance
        # cannot be used here: it logs a payment event, and this
        # exclusion runs at branch creation, before the event
        # journal segment starts, so logged events break the
        # journal checkpoint invariant.
        balance = w['money'].pop(k, 0)
        w['money'][api.BG] = w['money'].get(api.BG, 0) + balance
        if balance > 0:
            econ_base.record_background_flow(
                w, 'in', balance, '産業除外に伴う背景世帯移管')
        del w['actors'][k]
    w['ties'] = {key: t for key, t in w['ties'].items()
                 if key.split(':')[0] not in gone
                 and key.split(':')[1] not in gone}
    for k in w['neighbors']:
        w['neighbors'][k] = [j for j in w['neighbors'][k]
                             if j not in gone]
    for key in ('main_ids', 'sub_ids', 'tracked'):
        if key in w:
            w[key] = [k for k in w[key] if k not in gone]
    if 'links' in w:
        w['links'] = [l for l in w['links']
                      if l['a'] not in gone and l['b'] not in gone]
    if 'templates' in w:
        for region in w['templates']:
            w['templates'][region] = [k for k in w['templates'][region]
                                      if k not in gone]
    # Prototypes are NOT removed: init_pop.MIX references them by id,
    # and they are templates, not world actors. Re-entry of the
    # excluded industry through a prototype is blocked by the entry
    # gate in engine.new_adult / new_org, which re-picks while the
    # candidate classifies into the excluded industry.
    for a in w['actors'].values():
        if a.get('spouse') in gone:
            a.pop('spouse')
    for c in w.get('children', {}).values():
        if isinstance(c, dict) and 'parents' in c:
            c['parents'] = [p for p in c['parents'] if p not in gone]
    w['law_id']['excluded_actors'] = len(removed)
    return removed


def internal_shares(w, payer, total):
    """Split one living-cost payment under condition (b).

    Returns (shares, bg_cents): shares maps recipient actor id to
    cents; bg_cents is the part that still goes to the background
    sector (the PUBLIC producers' share, any industry amount for
    which the payer's region has no producer at all, and any
    industry amount whose producers' weights are all zero). Where
    the payer is the region's only producer of an industry, that
    industry's amount is the payer's own entry in shares (the caller
    leaves that money with the payer). The two parts sum to
    `total`. No randomness is consumed.
    """
    shares = {}
    if total <= 0:
        return shares, 0
    from real_economy import distribute
    a = w['actors'][payer]
    region = a.get('market')
    prev = w.get('q6_prod_prev', {})
    bg = 0
    basket = {k: round(v * 100) for k, v in sectors.WEIGHTS.items()}
    for industry, amount in distribute(total, basket).items():
        if amount <= 0:
            continue
        weights = {}
        payer_is_producer = False
        for k, b in w['actors'].items():
            if b.get('market') != region:
                continue
            if not b.get('alive', b.get('active', True)):
                continue
            if industry_of(b) != industry:
                continue
            if k == payer:
                payer_is_producer = True
                continue
            # A recorded previous output of 0 is a real record and
            # keeps weight 0; only a producer with no record at all
            # falls back to its planned output (review finding 8).
            weights[k] = (prev[k] if k in prev else
                          round(money_units.quarterly_cents(b['finances']['annual_receipts'])))
        if not weights:
            if payer_is_producer:
                # The payer is the region's only producer of this
                # industry: the amount is the payer's own share and
                # stays with the payer (the caller does not move
                # money for a self-share) instead of leaking to the
                # background sector (review finding 199).
                shares[payer] = shares.get(payer, 0) + amount
            else:
                bg += amount
            continue
        if sum(weights.values()) <= 0:
            # Producers exist but every weight is 0 (e.g. all of them
            # recorded a previous output of 0 and have no planned
            # output): distribute() would return all zeros and the
            # amount would be settled nowhere, so it goes to the
            # background sector and the two parts still sum to
            # `total` (review finding 9).
            bg += amount
            continue
        for k, n in distribute(amount, weights).items():
            if k in PUBLIC:
                bg += n
            elif n:
                shares[k] = shares.get(k, 0) + n
    return shares, bg
