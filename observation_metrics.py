"""Read-only observation foundation for the N package (unit N0).

This module is the first, observation-side installment of the next
package design (section 5, plus the advance parts of sections 6.1 and
7.4).  It computes multidimensional indicators from a world state,
applies an explicitly versioned observer conversion table, and derives
an experiment-conditions record and an emergence-funnel summary from
what the world already recorded.

Nothing here writes back into the world, calls into the engine, or
consumes randomness: every function is a pure projection of its input.
Indicators that the current world does not record are reported as
``not_recorded`` (or ``not_enabled``) instead of being proxied by an
unrelated quantity.  In particular SOL keeps its existing definition
(the median cash balance of live persons) and is never presented as a
measure of welfare; the converted-balance median is a separate,
observer-side counterpart defined by the conversion table.
"""

import argparse
import hashlib
import json
import math
import statistics
from collections import Counter
from copy import deepcopy
from pathlib import Path


VERSION = 1
DATA_DICTIONARY_VERSION = 'observation-data-dictionary-v1'

# The default table only performs unit conversions (cents to whole
# currency units) and weights material commodities at 1.0 each in their
# own recorded unit.  It deliberately does not assert that one unit of
# food equals one unit of fuel in value: cross-commodity totals under
# this table are unweighted recorded-unit sums, and callers may supply
# their own versioned table to test how rankings move with the yardstick.
DEFAULT_CONVERSION_TABLE = {
    'version': 'observation-conversion-v1',
    'index_unit': 'observer_index_unit',
    'cash': {'source_unit': 'cent', 'index_units_per_source_unit': 0.01},
    'object_list_price': {'source_unit': 'cent',
                          'index_units_per_source_unit': 0.01},
    'material': {'source_unit': 'commodity_provision_v1',
                 'weights': {'food': 1.0, 'fuel': 1.0, 'goods': 1.0}},
}

DATA_DICTIONARY = {
    'version': DATA_DICTIONARY_VERSION,
    'sol': {
        'source': "world money ledger, live persons (the play.py report's "
                  'median_sol definition)',
        'unit': 'currency units (cents / 100)',
        'definition': 'Median of the cash balances of live persons in a '
                      'world whose ledger is physical (in-world).',
        'caveats': 'SOL is a cash-balance median only. It is not a '
                   'measure of welfare, wealth, or standard of living in '
                   'any broader sense, and this module does not redefine '
                   'it.',
    },
    'converted_cash_balance_median': {
        'source': 'observer conversion table applied to the cash ledger',
        'unit': 'observer index units',
        'definition': 'Median of live persons\' cash balances after the '
                      'conversion table is applied, computed entirely on '
                      'the observer side.',
        'caveats': 'This is the observer-side counterpart that would '
                   'carry the evaluative role in a world without a '
                   'physical cash ledger. It is a different quantity '
                   'from SOL even when the default table makes their '
                   'numerical values coincide, and the two are always '
                   'reported under separate names.',
    },
    'material_state': {
        'source': 'world money ledger, objects, organization inventories, '
                  'material_economy ledger when enabled',
        'unit': 'recorded units of each source (never silently merged)',
        'definition': 'Cash distribution, recorded objects by kind, and '
                      'per-commodity material ledger rows, each kept in '
                      'its own unit system.',
        'caveats': 'Object list prices are recorded asking/record prices, '
                   'not realized values. Material commodities are not '
                   'converted into cash or into each other except through '
                   'the explicit conversion table.',
    },
    'living_maintenance': {
        'source': 'material_economy quarterly rows',
        'unit': 'fulfillment rate (consumed / demand), stock cover '
                '(closing / one quarter demand)',
        'definition': 'Per-commodity fulfillment and closing-stock cover '
                      'from the authoritative material ledger. In the '
                      'period totals, flow fields (including investment) '
                      'are summed, while opening is the first quarter\'s '
                      'opening stock and closing the last quarter\'s '
                      'closing stock, so the totals satisfy the ledger '
                      'balance identity.',
        'caveats': 'Only defined when the material economy is enabled. '
                   'Cash holdings are not used as a proxy for need '
                   'fulfillment in worlds without that ledger.',
    },
    'access': {
        'source': 'actor inventories, known_objects, institution members, '
                  'contracts',
        'unit': 'counts of holders / participants / recorded items',
        'definition': 'Who can reach recorded resources: inventory '
                      'holders, known-object holders, institution '
                      'membership coverage, contract participants. '
                      'Holding and usability are reported separately.',
        'caveats': 'A recorded reference (known_objects, inventory entry) '
                   'shows a recorded relation, not proof of physical '
                   'usability. Holder counts use one population: live '
                   'actors holding a positive quantity. Registration '
                   'counts over all actors and all contract statuses '
                   'are reported separately under their own names.',
    },
    'subjective_state': {
        'source': 'actor mood / dissatisfaction / unmet fields',
        'unit': 'recorded field units',
        'definition': 'Distributions of the subjective fields the world '
                      'itself records.',
        'caveats': 'These are the world\'s own recorded fields, not an '
                   'observer-imposed welfare score.',
    },
    'economic_structure': {
        'source': 'annual event counts, contracts, institutions, '
                  'innovations, objects',
        'unit': 'event counts and recorded contract amounts',
        'definition': 'The shape of the economy (transfer composition, '
                      'contract kinds and statuses, institution kinds '
                      'and statuses, issuance concentration), reported '
                      'as description, not as a component of wealth.',
        'caveats': 'A higher monetary-activity share is not an increase '
                   'in welfare. Contract amounts keep their recorded '
                   'unit, which the current world does not subdivide '
                   'into cents.',
    },
    'funnel': {
        'source': 'requests, choices, responses, residual_log, '
                  'mechanism_stats, reports, innovations, institutions',
        'unit': 'counts per stage',
        'definition': 'The recorded part of the discovery funnel: '
                      'generation, formal handling, selection, adoption, '
                      'execution/use, and disappearance.',
        'caveats': 'Recognition/understanding is only partially '
                   'recorded in current worlds; stages that the records '
                   'do not separate are marked partial or not_recorded '
                   'instead of being reconstructed by inference. Stage '
                   'counts are per-stage activity volumes, not a '
                   'tracked cohort; same-candidate transitions are '
                   'reported under candidate_tracking only where '
                   'records share a candidate id. Under '
                   'candidate_tracking, response arrival, formal '
                   'validation carried out, and validation passed are '
                   'separate transitions; a rate is not computed when '
                   'the responses record no candidate id at all, and '
                   'candidates still waiting inside the tracking '
                   'window are counted as censored instead of as '
                   'non-transitions.',
    },
    'experiment_conditions': {
        'source': 'world configuration, version fields, mechanism '
                  'catalog, quasi-parameter history, run plan and sealed '
                  'manifest when present',
        'unit': 'record (canonical digest included)',
        'definition': 'The conditions under which the observed world '
                      'was produced, recorded on the observer side so '
                      'that later classifications can be attributed to a '
                      'specific condition set.',
        'caveats': 'This is a snapshot record derived at observation '
                   'time. The immutable at-run-time record is the '
                   'sealed experiment manifest; when one is present its '
                   'identifying fields are echoed here. The digest '
                   'covers the collected record, including top-level '
                      '(history reactivation and archive capacities, '
                   'the Q6 law-identification settings and the '
                   'emotion-trait connection switches) and '
                   'full rng-stream content digests; it is an identity '
                   'for that collected record, not proof that no '
                   'uncollected condition exists. The separate '
                   'conditions_digest covers only condition-defining '
                   'fields and is the identity to compare across '
                   'observation points of a run.',
    },
}


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False)


def _digest(value):
    return hashlib.sha256(_canonical(value).encode('utf-8')).hexdigest()


def validate_conversion_table(table):
    """Return a validated deep copy of an observer conversion table."""
    if not isinstance(table, dict):
        raise ValueError('conversion table must be an object')
    if set(table) != {'version', 'index_unit', 'cash', 'object_list_price',
                      'material'}:
        raise ValueError('conversion table has unknown or missing fields')
    if not isinstance(table['version'], str) or not table['version']:
        raise ValueError('conversion table version must be a non-empty string')
    if not isinstance(table['index_unit'], str) or not table['index_unit']:
        raise ValueError('conversion table index_unit must be a non-empty string')
    for section in ('cash', 'object_list_price'):
        row = table[section]
        if not isinstance(row, dict) \
                or set(row) != {'source_unit', 'index_units_per_source_unit'} \
                or not isinstance(row['source_unit'], str) \
                or not row['source_unit'] \
                or not _is_number(row['index_units_per_source_unit']) \
                or row['index_units_per_source_unit'] <= 0:
            raise ValueError(f'invalid conversion table section: {section}')
    material = table['material']
    if not isinstance(material, dict) \
            or set(material) != {'source_unit', 'weights'} \
            or not isinstance(material['source_unit'], str) \
            or not material['source_unit'] \
            or not isinstance(material['weights'], dict) \
            or not material['weights'] \
            or any(not isinstance(k, str) or not k
                   or not _is_number(v) or v <= 0
                   for k, v in material['weights'].items()):
        raise ValueError('invalid conversion table section: material')
    return deepcopy(table)


def conversion_table_hash(table):
    return _digest(validate_conversion_table(table))


def data_dictionary():
    return deepcopy(DATA_DICTIONARY)


def _live(a):
    return a.get('alive', a.get('active', True))


def _live_people(w):
    return [(k, a) for k, a in sorted(w.get('actors', {}).items())
            if a.get('type') == 'person' and _live(a)]


def _distribution(values):
    values = sorted(values)
    if not values:
        return dict(count=0, total=None, mean=None, median=None, p10=None,
                    p90=None, min=None, max=None)
    n = len(values)
    total = sum(values)
    return dict(
        count=n,
        total=total if all(isinstance(v, int) for v in values)
        else round(total, 6),
        mean=round(total / n, 6),
        median=round(statistics.median(values), 6),
        p10=round(values[int(0.10 * (n - 1))], 6),
        p90=round(values[int(0.90 * (n - 1))], 6),
        min=round(values[0], 6), max=round(values[-1], 6),
    )


def _counter(rows):
    return {str(k): rows[k] for k in sorted(rows, key=lambda k: str(k))}


def _cash_cents(w):
    money = w.get('money', {})
    return [money[k] for k, _ in _live_people(w)
            if k in money and _is_number(money[k])]


def _material_metrics(w):
    s = w.get('material_economy')
    if not isinstance(s, dict) or not s.get('quarters'):
        return dict(status='not_enabled')
    # Flow fields are summed over the period; stock fields are not.
    # ``opening`` is the first quarter's opening stock and ``closing``
    # the last quarter's closing stock (review C1), and ``investment``
    # is part of the ledger's balance identity (review C6), so the
    # observed totals close: first opening + production + imports =
    # exports + consumed + investment + loss + last closing.
    flow_fields = ('production', 'demand', 'consumed', 'unmet',
                   'imports', 'exports', 'loss', 'investment')
    fields = ('opening',) + flow_fields + ('closing',)
    quarters = s['quarters']
    by_commodity = {}
    for commodity in sorted({k for q in quarters
                             for r in q['regions'].values()
                             for k in r['commodities']}):
        totals = {f: 0 for f in fields}
        totals['opening'] = None
        totals['closing'] = None
        unmet_quarters = 0
        for q in quarters:
            row = {f: sum(r['commodities'][commodity].get(f, 0)
                          for r in q['regions'].values()
                          if commodity in r['commodities'])
                   for f in fields}
            for f in flow_fields:
                totals[f] += row[f]
            if totals['opening'] is None:
                totals['opening'] = row['opening']
            totals['closing'] = row['closing']
            if row['unmet'] > 0:
                unmet_quarters += 1
        demand = totals['demand']
        by_commodity[commodity] = dict(
            totals, fulfillment_rate=(round(totals['consumed'] / demand, 6)
                                      if demand else None),
            quarters_with_unmet=unmet_quarters)
    latest = quarters[-1]
    latest_by_region = {}
    for region in sorted(latest['regions']):
        row = latest['regions'][region]
        commodities = {}
        for commodity in sorted(row['commodities']):
            c = row['commodities'][commodity]
            commodities[commodity] = dict(
                fulfillment_rate=(round(c['consumed'] / c['demand'], 6)
                                  if c['demand'] else None),
                stock_cover_quarters=(round(c['closing'] / c['demand'], 6)
                                      if c['demand'] else None),
                closing=c['closing'], unmet=c['unmet'])
        latest_by_region[region] = dict(population=row['population'],
                                        labor=row['labor'],
                                        commodities=commodities)
    return dict(status='recorded', unit=s.get('unit'),
                quarters=len(quarters), by_commodity=by_commodity,
                latest_period=latest['period'],
                latest_by_region=latest_by_region)


def _object_metrics(w):
    objects = w.get('objects', {})
    by_kind = {}
    owner_records = Counter()
    owner_units = Counter()
    creators = Counter()
    creator_units = Counter()
    for obj in objects.values():
        if not isinstance(obj, dict):
            continue
        kind = obj.get('kind', 'unknown')
        row = by_kind.setdefault(kind, dict(count=0, units=0,
                                            list_price_cents=0))
        row['count'] += 1
        if _is_number(obj.get('units')):
            row['units'] += obj['units']
        if _is_number(obj.get('price')):
            row['list_price_cents'] += obj['price']
        if obj.get('owner') is not None:
            owner_records[obj['owner']] += 1
            if _is_number(obj.get('units')):
                owner_units[obj['owner']] += obj['units']
        if obj.get('creator') is not None:
            creators[obj['creator']] += 1
            if _is_number(obj.get('units')):
                creator_units[obj['creator']] += obj['units']
    created = sum(creators.values())
    created_units = sum(creator_units.values())
    # units_per_owner is the distribution of recorded *units* per
    # owner, as the name says (review C2); the record-count
    # distribution is reported separately under its own name.
    # Creator shares likewise come in two named bases (review C3):
    # record counts and units.  Neither measures past issuance flow;
    # both describe the currently recorded object ledger.
    return dict(records=len(objects), by_kind=by_kind,
                owners=len(owner_records),
                # Counter access yields 0 for an owner whose objects
                # record no units, so every owner is in the
                # distribution with their recorded-unit total.
                units_per_owner=_distribution(
                    [owner_units[k] for k in owner_records]),
                records_per_owner=_distribution(
                    list(owner_records.values())),
                creators=len(creators),
                top_creator_share=(round(max(creators.values()) / created, 6)
                                   if created else None),
                top_creator_record_share=(
                    round(max(creators.values()) / created, 6)
                    if created else None),
                top_creator_unit_share=(
                    round(max(creator_units.values()) / created_units, 6)
                    if created_units else None))


def _metrics(w):
    people = _live_people(w)
    cash_cents = _cash_cents(w)
    cash_units = [v / 100 for v in cash_cents]
    by_location = {}
    money = w.get('money', {})
    for k, a in people:
        if k in money and _is_number(money[k]):
            by_location.setdefault(a.get('location', 'unknown'),
                                   []).append(money[k] / 100)
    arrears = [a['arrears'] for _, a in people if _is_number(a.get('arrears'))]
    mood = [a['mood'] for _, a in people if _is_number(a.get('mood'))]
    material = _material_metrics(w)

    # Access counts share one population definition (review C4):
    # holders are live actors, and contract participants come from
    # contracts that are not settled.  The all-actor / all-status
    # registration counts are kept under their own names so the two
    # bases are never silently mixed.  An inventory holder must hold
    # a positive quantity of something (review C5): a zero or
    # negative entry is a registration, not a holding.
    inventory_holders = 0
    inventory_registered_holders = 0
    inventory_entries = 0
    inventory_quantities = 0
    known_holders = 0
    known_registered_holders = 0
    known_refs = 0
    live_actor_ids = {k for k, a in w.get('actors', {}).items() if _live(a)}
    for k, a in w.get('actors', {}).items():
        inventory = a.get('inventory')
        if isinstance(inventory, dict) and inventory:
            inventory_registered_holders += 1
            if k in live_actor_ids and any(
                    _is_number(v) and v > 0 for v in inventory.values()):
                inventory_holders += 1
                inventory_entries += len(inventory)
                inventory_quantities += sum(v for v in inventory.values()
                                            if _is_number(v))
        known = a.get('known_objects')
        if isinstance(known, list) and known:
            known_registered_holders += 1
            if k in live_actor_ids:
                known_holders += 1
                known_refs += len(known)
    active_institutions = {k: g for k, g in w.get('institutions', {}).items()
                           if g.get('status', 'active') == 'active'}
    member_ids = {m for g in active_institutions.values()
                  for m in g.get('members', [])}
    people_ids = {k for k, _ in people}
    contracts = w.get('contracts', {})
    contract_rows = list(contracts.values()) if isinstance(contracts, dict) \
        else list(contracts)
    settled_statuses = {'paid', 'defaulted', 'returned', 'damaged',
                        'closed', 'settled'}
    participants = set()
    participants_all_statuses = set()
    for c in contract_rows:
        if isinstance(c, dict):
            for role in ('lender', 'borrower', 'issuer', 'holder'):
                if c.get(role) is not None:
                    participants_all_statuses.add(c[role])
                    if c.get('status', 'open') not in settled_statuses:
                        participants.add(c[role])

    return dict(
        period=w.get('period'),
        population=dict(
            live_people=len(people),
            live_organizations=sum(1 for a in w.get('actors', {}).values()
                                   if a.get('type') != 'person' and _live(a)),
            minors=sum(1 for c in w.get('children', {}).values()
                       if not c.get('adult')),
            by_location=_counter(Counter(a.get('location', 'unknown')
                                         for _, a in people)),
        ),
        sol=dict(
            status='recorded' if cash_units else 'not_recorded',
            value=(round(statistics.median(cash_units), 6)
                   if cash_units else None),
            unit='currency units (cents / 100)',
            is_welfare_measure=False,
        ),
        material_state=dict(
            cash_cents=_distribution(cash_cents),
            cash_units=_distribution(cash_units),
            cash_zero_people=sum(1 for v in cash_cents if v == 0),
            cash_negative_people=sum(1 for v in cash_cents if v < 0),
            cash_by_location={loc: _distribution(vals) for loc, vals
                              in sorted(by_location.items())},
            objects=_object_metrics(w),
            material_economy=material,
        ),
        living_maintenance=dict(
            status=('recorded' if material['status'] == 'recorded'
                    else 'not_recorded'),
            material_economy=material,
            arrears=dict(people_with_arrears=sum(1 for v in arrears if v > 0),
                         total_recorded=sum(arrears) if arrears else 0),
        ),
        time=dict(
            recorded_actor_hours=_distribution(
                [a['hours'] for _, a in people if _is_number(a.get('hours'))]),
            status='recorded_field_only',
        ),
        access=dict(
            population='live actors for holder counts; unsettled '
                       '(not paid/defaulted/returned/damaged/closed) '
                       'contracts for contract participants',
            inventory_holders=inventory_holders,
            inventory_registered_holders=inventory_registered_holders,
            inventory_entries=inventory_entries,
            inventory_quantities=inventory_quantities,
            known_object_holders=known_holders,
            known_object_registered_holders=known_registered_holders,
            known_object_refs=known_refs,
            active_institution_members=len(member_ids),
            live_people_in_active_institutions=len(member_ids & people_ids),
            contract_participants=len(participants),
            contract_participants_all_statuses=len(
                participants_all_statuses),
        ),
        subjective_state=dict(
            mood=_distribution(mood),
            dissatisfaction=_counter(Counter(
                a['dissatisfaction'] for _, a in people
                if _is_number(a.get('dissatisfaction')))),
            unmet=_counter(Counter(
                a['unmet'] for _, a in people if _is_number(a.get('unmet')))),
        ),
    )


def _economic_structure(w):
    annual = w.get('annual_counts', {})
    years = sorted(int(y) for y in annual if str(y).isdigit())
    latest_year = years[-1] if years else None
    cumulative = Counter()
    for counts in annual.values():
        if isinstance(counts, dict):
            cumulative.update({k: v for k, v in counts.items()
                               if _is_number(v)})
    transfer_kinds = ('sale', 'exchange', 'exchange_local', 'exchange_mail',
                      'background_sale', 'regional_trade', 'inherit',
                      'child_bequest', 'payment')
    contracts = w.get('contracts', {})
    contract_rows = list(contracts.values()) if isinstance(contracts, dict) \
        else list(contracts)
    contract_amounts = {}
    for c in contract_rows:
        if isinstance(c, dict) and _is_number(c.get('amount')):
            key = str(c.get('status', 'unknown'))
            contract_amounts[key] = contract_amounts.get(key, 0) + c['amount']
    innovations = [r for r in w.get('innovations', []) if isinstance(r, dict)]
    institutions = w.get('institutions', {})
    objects = _object_metrics(w)
    return dict(
        latest_year=latest_year,
        latest_year_counts=(deepcopy(annual[str(latest_year)])
                            if latest_year is not None else {}),
        cumulative_counts=_counter(cumulative),
        transfer_composition=dict(
            latest_year={k: annual[str(latest_year)].get(k, 0)
                         for k in transfer_kinds
                         if latest_year is not None
                         and k in annual[str(latest_year)]},
            cumulative={k: cumulative[k] for k in transfer_kinds
                        if k in cumulative},
        ),
        recorded_sale_cents=w.get('metrics', {}).get('sale_cents'),
        contracts=dict(
            count=len(contract_rows),
            by_kind=_counter(Counter(c.get('kind', 'unknown')
                                     for c in contract_rows
                                     if isinstance(c, dict))),
            by_status=_counter(Counter(c.get('status', 'unknown')
                                       for c in contract_rows
                                       if isinstance(c, dict))),
            amount_by_status=contract_amounts,
            amount_unit='recorded contract amount units',
        ),
        institutions=dict(
            count=len(institutions),
            by_kind=_counter(Counter(g.get('kind', 'unknown')
                                     for g in institutions.values())),
            by_status=_counter(Counter(g.get('status', 'active')
                                       for g in institutions.values())),
        ),
        form_axes=dict(
            recorded_media=['cash'] if w.get('money') else [],
            settlement_statuses=_counter(Counter(
                c.get('status', 'unknown') for c in contract_rows
                if isinstance(c, dict))),
            institutional_dependence=dict(
                active_institutions=sum(
                    1 for g in institutions.values()
                    if g.get('status', 'active') == 'active')),
            exchange_scope={k: cumulative[k] for k in
                            ('exchange_local', 'exchange_mail',
                             'regional_trade') if k in cumulative},
            issuance_concentration=dict(
                object_creators=objects['creators'],
                # Named by basis (review C3): the record-count share
                # is not a quantity-weighted concentration, and both
                # shares describe the currently recorded ledger, not
                # a measured history of issuance flow.
                top_creator_record_share=objects[
                    'top_creator_record_share'],
                top_creator_unit_share=objects['top_creator_unit_share'],
                basis='current object ledger (records and recorded '
                      'units), not issuance flow'),
            institutional_reversibility=dict(
                dissolved=sum(1 for g in institutions.values()
                              if g.get('status') == 'dissolved'),
                merged=sum(1 for g in institutions.values()
                           if g.get('status') == 'merged')),
        ),
        innovations=dict(
            count=len(innovations),
            by_status=_counter(Counter(r.get('status', 'unknown')
                                       for r in innovations)),
            by_origin=_counter(Counter(r.get('origin', 'unknown')
                                       for r in innovations)),
        ),
    )


def _request_ref(row):
    """Candidate id a funnel record refers to, if it records one."""
    ref = row.get('request', row.get('request_id'))
    if isinstance(ref, dict):
        ref = ref.get('id')
    return ref if isinstance(ref, str) else None


# Response statuses, grouped by what they say about formal
# validation (review items 31-33).  A response arriving is not the
# same as validation having been carried out, and validation being
# carried out is not the same as the candidate passing it.
# 'registered' and 'innovation' are the outcomes play.resolve()
# records for a proposal that was registered and for an accepted
# innovation; 'rejected' and 'review' are the outcomes
# novelty.apply() records when it examined a reply and did not
# register it.  Every other recorded status (for example 'deferred',
# an explicit deferral, or 'missing') shows arrival only: no
# validation outcome is recorded for it, so it counts toward
# arrival and toward neither validation count.
_VALIDATION_PASSED_STATUSES = {'registered', 'innovation'}
_VALIDATION_REJECTED_STATUSES = {'rejected', 'review',
                                 'validation_failed', 'error', 'failed'}
_VALIDATION_CARRIED_OUT_STATUSES = (
    _VALIDATION_PASSED_STATUSES | _VALIDATION_REJECTED_STATUSES)

# Request statuses that mean the candidate is still waiting for its
# handling to finish.  A still-waiting candidate whose recorded
# generation period is less than this many periods before the
# observation period has not yet had a full chance to be handled, so
# it is counted as censored instead of as a non-transition
# (review item 33).  Four periods are one year in the world's own
# counting, and the recorded handling deadline for a held request
# falls at most that far after its generation period.
_UNRESOLVED_REQUEST_STATUSES = {'pending', 'held', 'ready_semantic'}
_TRACKING_WINDOW_PERIODS = 4


def _candidate_tracking(requests, responses, innovations,
                        current_period=None):
    """Follow the *same* candidates across funnel stages (review C7).

    The per-stage counts in ``_funnel`` are activity volumes over
    different record sets; they are not a cohort.  Where records carry
    a request id (responses record the request they answer), the same
    candidates can be followed by id, and only that linked pair gets
    a transition rate.  Stage pairs with no common recorded id stay
    explicitly unlinked instead of acquiring an inferred rate.

    Three corrections sit on top of that linked pair (review items
    31-33).  First, arrival, validation carried out, and validation
    passed are three separate transitions: a response whose status
    records a rejection or an error is not a move into formal
    validation in the passed sense, and a response that only arrived
    is not validation at all.  Second, linkage needs recorded ids on
    *both* sides: if responses exist but none of them records the id
    of the request it answers, the pair cannot be followed, so the
    coverage is 'not_recorded' (or 'partial' when only some responses
    record an id) instead of a linked rate of zero.  Third, a
    candidate that is still waiting and has not yet had the full
    tracking window is censored: it leaves the denominator and is
    reported under its own count instead of lowering every rate.
    """
    by_id = {q['id']: q for q in requests
             if isinstance(q.get('id'), str)}
    request_ids = set(by_id)
    linked_responses = [r for r in responses
                        if _request_ref(r) in request_ids]
    responses_with_ref = sum(1 for r in responses
                             if _request_ref(r) is not None)
    responded = {_request_ref(r) for r in linked_responses}
    validated = {_request_ref(r) for r in linked_responses
                 if r.get('status') in _VALIDATION_CARRIED_OUT_STATUSES}
    passed = {_request_ref(r) for r in linked_responses
              if r.get('status') in _VALIDATION_PASSED_STATUSES}
    innovation_refs = {ref for ref in (_request_ref(r) for r in innovations)
                       if ref in request_ids}

    if not request_ids:
        coverage = 'not_recorded'
    elif responses and responses_with_ref == 0:
        coverage = 'not_recorded'
    elif responses_with_ref < len(responses):
        coverage = 'partial'
    else:
        coverage = 'linked'

    def _followed_up(q):
        if q['id'] in responded:
            return True
        if q.get('status', 'unknown') not in _UNRESOLVED_REQUEST_STATUSES:
            return True
        period = q.get('period')
        return _is_number(period) and _is_number(current_period) \
            and current_period - period >= _TRACKING_WINDOW_PERIODS

    eligible = {rid for rid in request_ids if _followed_up(by_id[rid])}
    censored = request_ids - eligible

    def _transition(numerator_ids):
        numerator = len(numerator_ids & eligible)
        return dict(
            coverage=coverage,
            numerator=numerator,
            denominator=len(eligible),
            censored=len(censored),
            rate=(round(numerator / len(eligible), 6)
                  if coverage != 'not_recorded' and eligible else None))

    return dict(
        basis='request id recorded on the candidate and on the '
              'records that refer to it',
        requests_total=len(requests),
        requests_with_id=len(request_ids),
        request_id_coverage=(round(len(request_ids) / len(requests), 6)
                             if requests else None),
        responses_total=len(responses),
        responses_with_request_ref=responses_with_ref,
        response_id_coverage=(round(responses_with_ref / len(responses), 6)
                              if responses else None),
        requests_with_response=len(responded),
        requests_with_validation=len(validated),
        requests_with_validation_passed=len(passed),
        linked_response_statuses=_counter(Counter(
            r.get('status', 'unknown') for r in linked_responses)),
        responses_linked_to_request=len(linked_responses),
        innovations_linked_to_request=len(innovation_refs),
        eligible_requests=len(eligible),
        censored_requests=len(censored),
        tracking_window_periods=_TRACKING_WINDOW_PERIODS,
        transitions=dict(
            generation_to_response=_transition(responded),
            generation_to_formal_validation=_transition(validated),
            generation_to_formal_validation_passed=_transition(passed),
            formal_validation_to_adoption=dict(
                coverage='not_recorded',
                rate=None,
                note='Innovation records do not routinely carry the '
                     'originating request id, so this transition is '
                     'not computed from the stage counts.'),
        ),
    )


def _funnel(w):
    requests = [q for q in w.get('requests', []) if isinstance(q, dict)]
    choices = [c for c in w.get('choices', []) if isinstance(c, dict)]
    responses = [r for r in w.get('responses', []) if isinstance(r, dict)]
    residuals = [r for r in w.get('residual_log', []) if isinstance(r, dict)]
    innovations = [r for r in w.get('innovations', []) if isinstance(r, dict)]
    institutions = w.get('institutions', {})
    return dict(
        candidate_tracking=_candidate_tracking(requests, responses,
                                               innovations,
                                               w.get('period')),
        stages=[
            dict(stage='generation', coverage='recorded',
                 requests=len(requests),
                 by_status=_counter(Counter(q.get('status', 'unknown')
                                            for q in requests)),
                 by_origin=_counter(Counter(
                     q.get('view', {}).get('origin', 'unknown')
                     if isinstance(q.get('view'), dict) else 'unknown'
                     for q in requests)),
                 mechanism_stats=deepcopy(w.get('mechanism_stats', {}))),
            dict(stage='formal_validation', coverage='partial',
                 choices=len(choices),
                 choice_sources=_counter(Counter(
                     c.get('source', 'recorded_local')
                     if isinstance(c, dict) else 'unknown'
                     for c in choices)),
                 responses=len(responses),
                 response_statuses=_counter(Counter(
                     r.get('status', 'unknown') for r in responses)),
                 residuals_by_site=_counter(Counter(
                     r.get('site', 'unknown') for r in residuals)),
                 residuals_by_kind=_counter(Counter(
                     r.get('kind', 'unknown') for r in residuals))),
            dict(stage='recognition_and_understanding',
                 coverage='not_recorded',
                 note='Current worlds do not separately record who was '
                      'shown a candidate and who understood it; the '
                      'selection counts are kept under formal_validation '
                      'and adoption instead of being relabelled.'),
            dict(stage='proposal_and_adoption', coverage='partial',
                 upper_eligible_total=sum(
                     r['upper_eligible'] for r in w.get('reports', [])
                     if _is_number(r.get('upper_eligible'))),
                 innovations_recorded=len(innovations),
                 innovations_by_status=_counter(Counter(
                     r.get('status', 'unknown') for r in innovations))),
            dict(stage='execution_and_use', coverage='recorded',
                 implemented=sum(1 for r in innovations
                                 if r.get('status') == 'implemented'),
                 extensions=len(w.get('extensions', {})),
                 mechanism_successes=sum(
                     v.get('successes', 0)
                     for v in w.get('mechanism_stats', {}).values()
                     if isinstance(v, dict))),
            dict(stage='disappearance', coverage='partial',
                 expired_uninterpreted=sum(
                     1 for q in requests
                     if q.get('status') == 'expired_uninterpreted'),
                 institutions_dissolved=sum(
                     1 for g in institutions.values()
                     if g.get('status') == 'dissolved'),
                 institutions_merged=sum(
                     1 for g in institutions.values()
                     if g.get('status') == 'merged')),
        ],
        note='Stage counts are the recorded part of the section 7.4 '
             'funnel: per-stage activity volumes over different '
             'record sets, not a tracked cohort. Same-candidate '
             'transitions live under candidate_tracking and are only '
             'computed where records share a candidate id. Missing '
             'stages are reported as missing, never inferred.',
    )



def _law_id_condition_record(w):
    if not w.get('law_id'):
        return None
    import law_id
    return law_id.condition_record(w)


def experiment_conditions(w, context=None):
    context = context or {}
    versions = {k: w[k] for k in sorted(w) if k.endswith('_version')}
    catalog = w.get('mechanism_catalog')
    catalog_record = None
    if isinstance(catalog, dict):
        catalog_record = dict(
            version=catalog.get('version'),
            mechanism_count=len(catalog.get('mechanisms', [])),
            digest=_digest(catalog))
    quasi = w.get('quasi_parameter_history', {})
    quasi_latest = None
    if isinstance(quasi, dict) and quasi:
        latest = max(quasi, key=lambda k: int(k) if str(k).isdigit() else -1)
        quasi_latest = dict(period=latest, values=deepcopy(quasi[latest]))
    rng_streams = w.get('rng_streams')
    # Top-level condition keys set by configure-style functions are
    # collected explicitly (review C8): they live outside config and
    # assumptions, so a digest over those two alone cannot stand for
    # the full condition set.  The procedure archive capacity sits
    # inside the procedure_versions record's params, not top level.
    procedure_record = w.get('procedure_versions')
    emotion_record = w.get('emotion_evolution')
    top_level_conditions = dict(
        history_reactivation_scale=w.get('history_reactivation_scale'),
        history_reactivation_flat_rate=w.get(
            'history_reactivation_flat_rate'),
        history_archive_capacity=w.get('history_archive_capacity'),
        procedure_archive_capacity=(
            procedure_record.get('params', {}).get('archive_capacity')
            if isinstance(procedure_record, dict) else None),
        # Emotion-trait connection conditions (review 141): these
        # switches and the evolution parameters are set at the top
        # level / in the emotion_evolution record by configure(),
        # outside config and assumptions.
        emotion_transmission_shuffle=w.get(
            'emotion_transmission_shuffle'),
        emotion_m1_readout=w.get('emotion_m1_readout'),
        emotion_m2_readout=w.get('emotion_m2_readout'),
        emotion_category_competition=w.get(
            'emotion_category_competition'),
        emotion_params=(deepcopy(emotion_record.get('params'))
                        if isinstance(emotion_record, dict) else None),
    )

    def _safe_digest(value):
        # A digest that cannot be computed is reported as an error
        # marker, not as None (review 143): None means the value
        # is absent, and the two must not be conflated.
        try:
            return _digest(deepcopy(value))
        except (TypeError, ValueError) as exc:
            return f'digest-error:{type(exc).__name__}'

    conditions = dict(
        version=VERSION,
        period=w.get('period'),
        event_seq=w.get('event_seq'),
        seed=w.get('seed'),
        runner=w.get('runner'),
        phase=w.get('phase'),
        initial_source=w.get('initial_source'),
        config=deepcopy(w.get('config', {})),
        assumptions=deepcopy(w.get('assumptions', {})),
        feature_versions=versions,
        experiment_spec_hash=w.get('experiment_spec_hash'),
        mechanism_catalog=catalog_record,
        vocabulary=dict(
            event_kinds=sorted({k for counts in
                                w.get('annual_counts', {}).values()
                                if isinstance(counts, dict)
                                for k in counts}),
            object_kinds=sorted({o.get('kind', 'unknown')
                                 for o in w.get('objects', {}).values()
                                 if isinstance(o, dict)}),
            institution_kinds=sorted({g.get('kind', 'unknown')
                                      for g in
                                      w.get('institutions', {}).values()}),
        ),
        generator=dict(
            innovation_selection=deepcopy(w.get('innovation_selection')),
            mechanism_ids=sorted(w.get('mechanism_stats', {})),
        ),
        background=dict(
            sf_enabled=w.get('sf_enabled'),
            development_cycle=deepcopy(w.get('development_cycle', {})),
            ordinary_credit_term=w.get('ordinary_credit_term'),
            world_laws=deepcopy(w.get('world_laws')),
            top_level_conditions=top_level_conditions,
        ),
        interventions=dict(
            quasi_parameter_latest=quasi_latest,
            plan=deepcopy(context.get('plan')),
            sealed_manifest=deepcopy(context.get('sealed_manifest')),
            # The Q6 law-identification settings (review 140),
            # through law_id.condition_record: only the
            # condition-defining part, so outcome records stored
            # under the same key (excluded_actors) do not move
            # the conditions digest (review 142).
            law_id=_law_id_condition_record(w),
        ),
        observation=dict(
            data_dictionary_version=DATA_DICTIONARY_VERSION,
            project_version=context.get('project_version'),
            checkpoint=context.get('checkpoint'),
        ),
        rng_streams=dict(
            count=len(rng_streams) if isinstance(rng_streams, dict) else 0,
            keys_digest=(_digest(sorted(rng_streams))
                         if isinstance(rng_streams, dict) else None),
            # Full-content digest (review C8): the key set alone
            # cannot distinguish two worlds whose stream states
            # differ.  The main rng state is digested the same way.
            streams_digest=(_safe_digest(rng_streams)
                            if isinstance(rng_streams, dict) else None),
            rng_digest=(_safe_digest(w['rng']) if 'rng' in w else None),
        ),
    )
    conditions['digest'] = _digest(conditions)
    # A second digest over only the condition-defining fields
    # (review 142): the snapshot digest above also covers the
    # observation point (period, event_seq, the vocabulary seen
    # so far and the live RNG state), so it changes as a run
    # progresses. This one excludes every progression-dependent
    # field, so two snapshots of runs under the same conditions
    # share it, and runs under different conditions do not.
    stable_conditions = dict(
        seed=conditions['seed'],
        config=conditions['config'],
        assumptions=conditions['assumptions'],
        feature_versions=conditions['feature_versions'],
        experiment_spec_hash=conditions['experiment_spec_hash'],
        mechanism_catalog=conditions['mechanism_catalog'],
        generator=conditions['generator'],
        background=dict(
            sf_enabled=conditions['background']['sf_enabled'],
            ordinary_credit_term=conditions['background'][
                'ordinary_credit_term'],
            world_laws=conditions['background']['world_laws'],
            top_level_conditions=conditions['background'][
                'top_level_conditions'],
        ),
        law_id=conditions['interventions']['law_id'],
    )
    conditions['conditions_digest'] = _digest(stable_conditions)
    return conditions


def check_conversion_units(w, table):
    """Raise ValueError if a table's declared input units do not
    match the units the world's ledgers actually record in.

    The money ledger and object list prices are recorded in cents
    (the play.py / SOL convention), and the material ledger declares
    its own unit in the material_economy record.  A conversion table
    declares the unit it *expects* to be fed; conversion is only
    applied after the two are checked against each other (review C9).
    """
    table = validate_conversion_table(table)
    if table['cash']['source_unit'] != 'cent':
        raise ValueError(
            f"conversion table cash source_unit "
            f"{table['cash']['source_unit']!r} does not match the "
            f"money ledger unit 'cent'")
    if table['object_list_price']['source_unit'] != 'cent':
        raise ValueError(
            f"conversion table object_list_price source_unit "
            f"{table['object_list_price']['source_unit']!r} does not "
            f"match the recorded list-price unit 'cent'")
    material = w.get('material_economy')
    if isinstance(material, dict) and material.get('quarters'):
        recorded_unit = material.get('unit')
        if recorded_unit is not None \
                and table['material']['source_unit'] != recorded_unit:
            raise ValueError(
                f"conversion table material source_unit "
                f"{table['material']['source_unit']!r} does not match "
                f"the material ledger unit {recorded_unit!r}")
    return table


def _converted(w, table):
    table = check_conversion_units(w, table)
    cash_rate = table['cash']['index_units_per_source_unit']
    cash_index = [v * cash_rate for v in _cash_cents(w)]
    price_rate = table['object_list_price']['index_units_per_source_unit']
    owner_values = Counter()
    for obj in w.get('objects', {}).values():
        if isinstance(obj, dict) and obj.get('owner') is not None \
                and _is_number(obj.get('price')):
            owner_values[obj['owner']] += obj['price'] * price_rate
    material = w.get('material_economy')
    material_total = None
    material_by_region = None
    if isinstance(material, dict) and material.get('quarters'):
        weights = table['material']['weights']
        latest = material['quarters'][-1]
        commodities = {k for r in latest['regions'].values()
                       for k in r['commodities']}
        if commodities <= set(weights):
            material_by_region = {}
            for region in sorted(latest['regions']):
                rows = latest['regions'][region]['commodities']
                material_by_region[region] = round(
                    sum(rows[k]['closing'] * weights[k] for k in rows), 6)
            material_total = round(sum(material_by_region.values()), 6)
    return dict(
        conversion_table_version=table['version'],
        conversion_table_hash=_digest(table),
        index_unit=table['index_unit'],
        cash_index_units=_distribution(cash_index),
        converted_cash_balance_median=(
            round(statistics.median(cash_index), 6) if cash_index else None),
        owned_object_list_price_index_units=_distribution(
            list(owner_values.values())),
        material_closing_stock_index_units=material_total,
        material_closing_stock_by_region=material_by_region,
    )


def snapshot(w, conversion_tables=None, context=None):
    """Build the full N0 observation snapshot for a world dict."""
    tables = conversion_tables or [DEFAULT_CONVERSION_TABLE]
    return dict(
        kind='civchat_observation_snapshot',
        version=VERSION,
        period=w.get('period'),
        data_dictionary_version=DATA_DICTIONARY_VERSION,
        experiment_conditions=experiment_conditions(w, context),
        metrics=_metrics(w),
        economic_structure=_economic_structure(w),
        converted=[_converted(w, t) for t in tables],
        funnel=_funnel(w),
    )


def report_for_run(root, conversion_tables=None):
    import run as run_module

    root = Path(root)
    w, _ = run_module.load(root)
    if w is None:
        raise ValueError(f'no checkpoint in {root}')
    context = {}
    if (root / 'LATEST').exists():
        context['checkpoint'] = (root / 'LATEST').read_text().strip()
    if (root / 'plan.json').exists():
        context['plan'] = json.loads((root / 'plan.json').read_text())
    manifest_path = root / 'experiment-manifest.json'
    if manifest_path.exists():
        sealed = json.loads(manifest_path.read_text())
        context['sealed_manifest'] = {
            k: sealed.get(k) for k in
            ('version', 'checkpoint', 'period', 'event_seq', 'code_revision')}
    project_manifest = Path(__file__).resolve().parent / 'manifest.json'
    if project_manifest.exists():
        context['project_version'] = json.loads(
            project_manifest.read_text()).get('version')
    return snapshot(w, conversion_tables, context)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_root', type=Path, nargs='?')
    parser.add_argument('--conversion-table', type=Path, action='append')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--dictionary', action='store_true')
    args = parser.parse_args()
    if args.dictionary:
        print(json.dumps(data_dictionary(), ensure_ascii=False, indent=2))
        return
    if args.run_root is None:
        parser.error('run_root is required unless --dictionary is given')
    tables = None
    if args.conversion_table:
        tables = [json.loads(p.read_text(encoding='utf-8'))
                  for p in args.conversion_table]
    result = report_for_run(args.run_root, tables)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        if args.out.exists() or args.out.is_symlink():
            raise FileExistsError(f'output already exists: {args.out}')
        args.out.write_text(text + '\n', encoding='utf-8')
    else:
        print(text)


if __name__ == '__main__':
    main()
