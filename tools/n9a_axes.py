"""N9a preregistered observation axes (economic-form comparison).

The axis definitions are fixed by the preregistration document
(~/workspace/civchat/CivChat_N9a事前登録_2026-12-19.md section 2)
*before* the N9a runs exist, so that when the runs complete the
measurement runs mechanically:

    python tools/n9a_axes.py --run <run dir> [--label C0]

The script is observation-side only: it reads the final world and
the event journal of a finished run, consumes no RNG and changes
nothing. Each axis uses only data sources common to all conditions
(events and the final world). An axis whose data source does not
exist in a condition reports None ('not_computable') instead of
substituting another source (preregistration section 5).

Axes (preregistration section 2):
  medium_concentration   settlement events by denomination
                         (currency vs in kind); for the terms
                         condition, the background_terms delivered
                         totals are annexed.
  settlement_time        issue->settlement period distribution for
                         obligations, plus settlements after due.
  record_dependence      econ record layer counts, or 'no record
                         layer' for conditions without one.
  institution_dependence institutions alive per period, member
                         totals per period, governance motion count.
  exchange_range         exchange events by mode (in person = same
                         location, by mail = different location).
  transfer_composition   transfer events grouped as exchange / fee /
                         obligation settlement / other.
  issuance_concentration obligation issuances per issuer; the share
                         of the top 10% of issuers.
  institution_reversibility
                         dissolutions, stance repeals, mean lifespan
                         of dissolved institutions.

Event-kind mapping for transfer_composition (fixed here, as the
preregistration names the groups but not the kind mapping):
exchange = sale/background_sale/extension_sale events; fee =
payment events whose reason mentions a fee (手数料); obligation
settlement = contract_paid / contract_returned; other = the
remaining payment events plus contract_defaulted /
contract_damaged. The payment events that move the money for a
contract settlement (reasons 後払い決済 / 現金信用返済) are not
counted again here: the contract event already counts that
settlement once (new review F-03).

medium_concentration counts contract settlements once each, by
the denomination recorded on the settlement event (currency /
medium count as currency, since cents moved; in_kind / labor
count on the in-kind side, with the per-denomination counts
annexed). A loan return (contract_returned) is an in-kind
settlement. Journals written before settlement events carried
category/denomination fall back to the issued contract's
category: loan returns are in kind and other paid contracts are
currency (an alternative-denomination settlement in such a
journal cannot be told apart and reads as currency).
currency_cents is summed from the settlement payment events,
which carry the amount in both old and new journals.
settlement_time counts every obligation that reached an end
(paid / returned / damaged / defaulted), so a returned loan is
no longer left as unsettled (F-03).

N9b extension (preregistration
~/workspace/civchat/CivChat_N9b事前登録_2026-12-20.md section 2):
axes 9-13 read the institution-group layers from the final world.
A layer whose state does not exist in the world reports None (the
layer is absent), exactly as the preregistration section 2 fixes;
the axes 1-8 computation above is unchanged, so N9a values stay
reproducible from this same script.

  slot_usage             per-slot choice distribution over the
                         surviving institutions, the count/share of
                         institutions whose composition matches no
                         preset, and institution_relations counts
                         by kind.
  link_transitions       institution_links rules / executions by
                         operation / lineage by kind / legitimacy
                         by kind, slot-override institutions, and
                         rights/duties holder totals.
  procedure_versions     per-institution procedure version counts
                         (the adopt chain of the procedure stance),
                         multi-version institutions, archive losses
                         and archive mirrors.
  execution_gas          metered gas units and charged hours by
                         operation kind, budget totals, parameter
                         history count and the final influence.
  additional_observations
                         preregistration 2.2 of the next baseline
                         run (dissonance / constraint tools /
                         premise events / medium dues / labour
                         settlement / contracts); None without a
                         journal, like the other event axes.
  cognitive_trust        trust entries and the distribution of the
                         trust mean, plus the applied-bias totals.
"""

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

SETTLEMENT_KINDS = ('payment', 'contract_paid', 'contract_returned')
TRANSFER_EXCHANGE_KINDS = ('sale', 'background_sale', 'extension_sale')
CONTRACT_KINDS = ('contract_issued', 'contract_paid',
                  'contract_returned', 'contract_damaged',
                  'contract_defaulted')
# Payment reasons contracts.settle uses when currency moves for a
# contract settlement; those payments are the money leg of a
# settlement already counted by its contract event.
SETTLEMENT_PAYMENT_REASONS = ('後払い決済', '現金信用返済')
INSTITUTION_KINDS = ('institution_founded', 'institution_dissolved',
                     'institution_motion')
ALL_KINDS = tuple(dict.fromkeys(
    SETTLEMENT_KINDS + TRANSFER_EXCHANGE_KINDS + CONTRACT_KINDS
    + INSTITUTION_KINDS + ('exchange', 'institution_dues_medium')))


def journal_available(root):
    """True when the run has an event journal file at all.

    A missing journal is 'not computable', never a measured zero
    (review 78): callers check this before reading events and
    report their event-based axes as None when it is False.
    """
    return (Path(root) / 'events.sqlite').is_file()


def _iter_events(root, kinds):
    """Yield event payloads (dicts) for the given kinds, in journal
    order, through the common reader event_journal.iter_events
    (review 77): segment lineage continuity is checked there, and
    cold (archived) and hot segments are read in id order. The
    previous hand-rolled reader skipped the continuity check and
    grouped archived events by kind instead of journal order.

    A missing journal raises FileNotFoundError instead of yielding
    nothing (review 78), so 'no journal' cannot be read as 'zero
    events' by a caller that forgot to check journal_available.
    """
    import event_journal
    root = Path(root)
    if not journal_available(root):
        raise FileNotFoundError(
            f'no event journal: {root / "events.sqlite"}')
    wanted = set(kinds)
    for event in event_journal.iter_events(root):
        if event.get('kind') in wanted:
            yield event


def _distribution(values):
    if not values:
        return None
    return {'count': len(values), 'min': min(values),
            'median': statistics.median(values),
            'max': max(values),
            'mean': round(statistics.fmean(values), 6)}


# --- N9b axes 9-13 (final-world institution layers) ---------------------------

def _axis_slot_usage(w):
    import institution_slots
    if not institution_slots.enabled(w):
        return None
    import institution_links
    links_on = institution_links.enabled(w)
    presets = [institution_slots.preset(name)
               for name in institution_slots.preset_names()]
    choices = {slot: Counter() for slot in institution_slots.SLOTS}
    irregular = 0
    institutions = w.get('institutions', {})
    for g in institutions.values():
        if links_on:
            expression = institution_links.effective_expression(w, g)
        else:
            expression = institution_slots.describe(w, g)
        for slot in institution_slots.SLOTS:
            row = expression[slot]
            choices[slot][row['kind'] if slot == 'scope'
                          else row['choice']] += 1
        if not any(expression == preset for preset in presets):
            irregular += 1
    relations = Counter(row.get('kind')
                        for row in w.get('institution_relations', []))
    total = len(institutions)
    return {
        'institutions': total,
        'slot_choices': {slot: dict(counts)
                         for slot, counts in choices.items()},
        'irregular_count': irregular,
        'irregular_share': (round(irregular / total, 6) if total
                            else None),
        'relations_by_kind': {
            kind: relations.get(kind, 0)
            for kind in institution_slots.RELATION_KINDS},
        'relations_total': sum(relations.values()),
    }


def _axis_link_transitions(w):
    import institution_links
    if not institution_links.enabled(w):
        return None
    state = w['institution_links']
    operations = Counter()
    for record in state.get('executions', []):
        for op in record.get('operations', []):
            operations[op.get('op')] += 1
    lineage = Counter(row.get('kind')
                      for row in state.get('lineage', []))
    legitimacy = state.get('legitimacy', {})
    rights = state.get('rights', {})
    duties = state.get('duties', {})
    return {
        'rules': len(state.get('rules', [])),
        'executions': len(state.get('executions', [])),
        'executions_by_operation': {
            op: operations.get(op, 0)
            for op in ('set_slot', 'transfer_asset', 'grant_right',
                       'revoke_right', 'impose_duty', 'drop_duty')},
        'lineage_by_kind': {
            kind: lineage.get(kind, 0)
            for kind in ('found', 'split', 'merge', 'inherit')},
        'legitimacy_by_kind': {
            kind: len(legitimacy.get(kind, []))
            for kind in institution_links.LEGITIMACY_KINDS},
        'slot_override_institutions': len(
            state.get('slot_overrides', {})),
        'rights_holders': len(rights),
        'rights_total': sum(len(v) for v in rights.values()),
        'duties_holders': len(duties),
        'duties_total': sum(len(v) for v in duties.values()),
    }


def _axis_procedure_versions(w):
    import procedure_versions
    if not procedure_versions.enabled(w):
        return None
    counts = [len(procedure_versions.versions(w, g))
              for g in w.get('institutions', {}).values()]
    state = w.get('procedure_versions', {})
    return {
        'institutions': len(counts),
        'version_counts': _distribution(counts),
        'multi_version_institutions': sum(
            1 for c in counts if c >= 2),
        'archive_losses': len(state.get('archive_losses', [])),
        'archive_mirror_institutions': sum(
            1 for mirror in state.get('archive_mirror', {}).values()
            if mirror),
    }


def _axis_execution_gas(w):
    import execution_gas
    if not execution_gas.enabled(w):
        return None
    state = w['execution_gas']
    influence = state.get('params', {}).get('influence', 0.0)
    gas_by_operation = {}
    for kind in execution_gas.OP_KINDS:
        units = sum(row.get('counts', {}).get(kind, 0)
                    for row in state.get('meters', []))
        gas_by_operation[kind] = round(units * influence, 6)
    budgets = state.get('budgets', {})
    return {
        'gas_by_operation': gas_by_operation,
        'gas_total': round(sum(gas_by_operation.values()), 6),
        'charged_hours_total': sum(
            row.get('charged_hours', 0)
            for row in state.get('meters', [])),
        'budget_exceeded_rows': sum(
            1 for row in state.get('meters', [])
            if row.get('budget_exceeded')),
        'budgets_time_spent_total': round(
            sum(b.get('time_spent', 0.0) for b in budgets.values()), 6),
        'budgets_archive_used_total': sum(
            b.get('archive_used', 0) for b in budgets.values()),
        'param_history_count': len(state.get('param_history', [])),
        'influence_final': influence,
    }


def _axis_cognitive_trust(w):
    import cognitive_interface
    if not cognitive_interface.enabled(w):
        return None
    state = w['cognitive_interface']
    means = []
    for entry in state.get('trust', {}).values():
        total = entry.get('success', 0.0) + entry.get('failure', 0.0)
        means.append(round(
            (entry.get('success', 0.0) - entry.get('failure', 0.0))
            / total, 6) if total > 0 else 0.0)
    applied = state.get('applied', [])
    biases = [row.get('bias', 0.0) for row in applied]
    nonzero = sum(1 for b in biases if b != 0.0)
    return {
        'trust_entries': len(means),
        'trust_mean': _distribution(means),
        'trust_positive': sum(1 for m in means if m > 0),
        'trust_negative': sum(1 for m in means if m < 0),
        'trust_zero': sum(1 for m in means if m == 0),
        'applied_total': state.get('applied_dropped', 0) + len(applied),
        'applied_bias_abs_mean': (
            round(statistics.fmean([abs(b) for b in biases]), 6)
            if biases else None),
        'applied_bias_nonzero_share': (
            round(nonzero / len(biases), 6) if biases else None),
    }


def compute_institution_axes(w):
    """Axes 9-13 of the N9b preregistration, from the final world
    alone. Each axis is None when its layer is absent from the
    world (preregistration section 2)."""
    return {
        'slot_usage': _axis_slot_usage(w),
        'link_transitions': _axis_link_transitions(w),
        'procedure_versions': _axis_procedure_versions(w),
        'execution_gas': _axis_execution_gas(w),
        'cognitive_trust': _axis_cognitive_trust(w),
    }


# --- Additional observations (next baseline preregistration 2.2) -------------
#
# Fixed before the run, like axes 1-13: dissonance (I3), constraint
# tools (I4), premise-event counts that separate the reasons for a
# zero, medium dues payments, labour settlement by sector, and the
# contract counts. Axes 1-8 computation is unchanged; the event
# accumulator below only counts alongside it.

def _additional_accumulator():
    return {
        'dues_medium_count': 0,
        'dues_medium_by_object': {},
        'cash_dues_count': 0,
        'cash_dues_by_payee': Counter(),
        'labor_by_status_sector': Counter(),
        'labor_output_by_sector': Counter(),
        'labor_without_sector': Counter(),
        'contract_counts': Counter(),
        'period_min': None,
        'period_max': None,
    }


def _additional_event(acc, event):
    period = event.get('period')
    if type(period) is int:
        if acc['period_min'] is None or period < acc['period_min']:
            acc['period_min'] = period
        if acc['period_max'] is None or period > acc['period_max']:
            acc['period_max'] = period
    kind = event.get('kind')
    if kind == 'institution_dues_medium':
        acc['dues_medium_count'] += 1
        row = acc['dues_medium_by_object'].setdefault(
            event.get('object'), {'count': 0, 'units': 0})
        row['count'] += 1
        row['units'] += event.get('units', 0)
    elif kind == 'payment' and event.get('reason') == '自主制度会費':
        acc['cash_dues_count'] += 1
        acc['cash_dues_by_payee'][event.get('payee')] += 1
    elif kind in CONTRACT_KINDS:
        acc['contract_counts'][kind] += 1
        if kind in ('contract_paid', 'contract_defaulted') \
                and event.get('denomination') == 'labor':
            sector = event.get('sector')
            if sector is None:
                acc['labor_without_sector'][kind] += 1
            else:
                acc['labor_by_status_sector'][(kind, sector)] += 1
                acc['labor_output_by_sector'][sector] += \
                    event.get('output_added', 0)


def _dues_units_institutions(w):
    """{institution id: (object, units)} from the final world's
    current medium stances that state dues_units."""
    import stances
    out = {}
    for rid, g in w.get('institutions', {}).items():
        current = stances.current_stance(w, g, 'medium')
        if current is None:
            continue
        for row in current['content'].get('designations', []):
            if 'settle' in row.get('functions', []) \
                    and 'dues_units' in row:
                out[rid] = (row['object'], row['dues_units'])
    return out


def _additional_finalize(w, acc):
    out = {}

    if w.get('dissonance_version') and 'dissonance' in w:
        events = w['dissonance'].get('events', [])
        by_status = Counter(row.get('status') for row in events)
        resolutions = Counter(
            row.get('resolution') for row in events
            if row.get('status') == 'closed')
        out['dissonance'] = {
            'total': len(events),
            'by_status': {status: by_status.get(status, 0)
                          for status in ('open', 'closed')},
            'open': by_status.get('open', 0),
            'closed_by_resolution': {
                name: resolutions.get(name, 0)
                for name in ('belief_change', 'gap_closed', 'review',
                             'exit')},
            'closed_other_resolution': sum(
                count for name, count in resolutions.items()
                if name not in ('belief_change', 'gap_closed',
                                'review', 'exit')),
        }
    else:
        out['dissonance'] = None

    if w.get('constraint_tools_version') and 'constraint_tools' in w:
        state = w['constraint_tools']
        by_kind = Counter(row.get('kind')
                          for row in state.get('enforcements', []))
        out['constraint_tools'] = {
            'enforcements_total': sum(by_kind.values()),
            'enforcements_by_kind': dict(by_kind),
            'cases': len(state.get('cases', [])),
            'handled_cases': len(state.get('handled_cases', [])),
        }
    else:
        out['constraint_tools'] = None

    import stances
    if stances.enabled(w):
        surviving = {rid: g for rid, g in
                     w.get('institutions', {}).items()
                     if g.get('status', 'active') == 'active'}
        by_type = {}
        for type_id in ('hypothesis', 'tool', 'medium'):
            current_count = 0
            adopt_total = 0
            for g in surviving.values():
                if stances.current_stance(w, g, type_id) is not None:
                    current_count += 1
                chain = (g.get('stances') or {}).get(type_id) or {}
                adopt_total += sum(
                    1 for row in chain.get('versions', [])
                    if row.get('action') == 'adopt')
            by_type[type_id] = {
                'current_stance_institutions': current_count,
                'adopt_total': adopt_total,
            }
        out['premise_events'] = {
            'surviving_institutions': len(surviving),
            'by_type': by_type,
        }
    else:
        out['premise_events'] = None

    dues_units = _dues_units_institutions(w)
    account_to_rid = {g.get('account'): rid for rid, g in
                      w.get('institutions', {}).items()}
    cash_fallback = {}
    for payee, count in acc['cash_dues_by_payee'].items():
        rid = account_to_rid.get(payee)
        if rid in dues_units:
            cash_fallback[rid] = cash_fallback.get(rid, 0) + count
    out['media_dues'] = {
        'medium_payments': acc['dues_medium_count'],
        'medium_by_object': acc['dues_medium_by_object'],
        'institutions_with_dues_units_final': len(dues_units),
        'cash_dues_payments': acc['cash_dues_count'],
        'cash_dues_to_dues_units_institutions_final': {
            'count': sum(cash_fallback.values()),
            'by_institution': cash_fallback,
        },
        'cash_fallback_identification':
            'final-world stance only; the stance at payment time '
            'is not recorded, so a cash payment cannot be tied to '
            'a stock shortage at that moment',
    }

    out['labor_settlement'] = {
        'by_status_sector': {
            f'{kind}|{sector}': count
            for (kind, sector), count in
            sorted(acc['labor_by_status_sector'].items())},
        'output_added_by_sector': dict(
            acc['labor_output_by_sector']),
        'labor_without_sector': {
            kind: acc['labor_without_sector'].get(kind, 0)
            for kind in ('contract_paid', 'contract_defaulted')},
    }

    out['journal_coverage'] = {
        'event_period_range': [acc['period_min'], acc['period_max']],
        'note': 'period range of the journal events fed to this '
                'computation; counts above cover only that range, '
                'so a journal that starts mid-run does not read '
                'as observed zeros before its first period',
    }
    counts = acc['contract_counts']
    terminal = sum(counts.get(kind, 0) for kind in
                   ('contract_paid', 'contract_returned',
                    'contract_damaged', 'contract_defaulted'))
    out['contracts'] = {
        'issued': counts.get('contract_issued', 0),
        'paid': counts.get('contract_paid', 0),
        'returned': counts.get('contract_returned', 0),
        'damaged': counts.get('contract_damaged', 0),
        'defaulted': counts.get('contract_defaulted', 0),
        'unsettled_issued_minus_terminal':
            counts.get('contract_issued', 0) - terminal,
        'open_in_final_world': sum(
            1 for row in w.get('contracts', {}).values()
            if row.get('status') == 'open'),
    }
    return out


def compute_additional_observations(w, events=()):
    """Preregistration 2.2 observations from the final world and an
    event iterable (institution_dues_medium / payment / contract_*)."""
    acc = _additional_accumulator()
    for event in events:
        _additional_event(acc, event)
    return _additional_finalize(w, acc)


def compute_axes(root):
    root = Path(root)
    import run as run_module
    w, _plan = run_module.load(root)

    currency_settlements = 0
    currency_cents = 0
    inkind_settlements = 0
    denomination_counts = Counter()
    issued = {}
    issued_category = {}
    durations = []
    settled_after_due = 0
    issuers = Counter()
    transfer = Counter()
    exchange_modes = Counter()
    founded_at = {}
    dissolved_at = {}
    motions = 0

    available = journal_available(root)
    events = _iter_events(root, ALL_KINDS) if available else ()
    additional = _additional_accumulator()
    for event in events:
        _additional_event(additional, event)
        kind = event.get('kind')
        if kind == 'payment':
            if event.get('reason') in SETTLEMENT_PAYMENT_REASONS:
                # Money leg of a contract settlement: its amount
                # feeds currency_cents, but the settlement itself
                # is counted by the contract event, not again here.
                currency_cents += event.get('cents', 0)
            elif '手数料' in (event.get('reason') or ''):
                transfer['fee'] += 1
            else:
                transfer['other'] += 1
        elif kind in TRANSFER_EXCHANGE_KINDS:
            transfer['exchange'] += 1
        elif kind == 'contract_issued':
            issued[event['contract']] = (event['period'],
                                         event.get('due'))
            issued_category[event['contract']] = event.get('category')
            issuers[event.get('actor')] += 1
        elif kind in ('contract_paid', 'contract_returned',
                      'contract_damaged', 'contract_defaulted'):
            pair = issued.get(event.get('contract'))
            if pair is not None:
                start, due = pair
                durations.append(event['period'] - start)
                if (kind in ('contract_paid', 'contract_returned')
                        and due is not None
                        and event['period'] > due):
                    settled_after_due += 1
            if kind in ('contract_paid', 'contract_returned'):
                transfer['obligation_settlement'] += 1
                denomination = event.get('denomination')
                if denomination is None:
                    category = (event.get('category')
                                or issued_category.get(
                                    event.get('contract')))
                    denomination = ('in_kind' if kind
                                    == 'contract_returned'
                                    or category == 'loan'
                                    else 'currency')
                denomination_counts[denomination] += 1
                if denomination in ('in_kind', 'labor'):
                    inkind_settlements += 1
                else:
                    currency_settlements += 1
            else:
                transfer['other'] += 1
        elif kind == 'exchange':
            exchange_modes[event.get('mode')] += 1
        elif kind == 'institution_founded':
            founded_at[event['institution']] = event['period']
        elif kind == 'institution_dissolved':
            dissolved_at[event['institution']] = event['period']
        elif kind == 'institution_motion':
            motions += 1

    axes = {}

    total_settlements = currency_settlements + inkind_settlements
    medium = None
    if total_settlements:
        medium = {
            'settlement_events': total_settlements,
            'currency_count': currency_settlements,
            'currency_share': round(
                currency_settlements / total_settlements, 6),
            'currency_cents': currency_cents,
            'in_kind_count': inkind_settlements,
            'in_kind_share': round(
                inkind_settlements / total_settlements, 6),
            'denomination_counts': dict(denomination_counts),
        }
        terms = w.get('background_terms_state')
        if terms:
            medium['background_terms'] = {
                'delivered_cents': terms.get('delivered_cents', 0),
                'delivered_units': terms.get('delivered_units', 0),
                'delivery_periods': len(
                    terms.get('period_cents', {}) or {}),
            }
    axes['medium_concentration'] = medium

    axes['settlement_time'] = {
        'issued': len(issued),
        'duration': _distribution(durations),
        'settled_after_due': settled_after_due,
        'unsettled_at_end': len(issued) - len(durations),
    } if issued else None

    if w.get('econ_record_version'):
        import econ_records
        axes['record_dependence'] = econ_records.counts(w)
    else:
        axes['record_dependence'] = None

    alive = {}
    count = 0
    timeline = sorted(
        [(p, 1) for p in founded_at.values()]
        + [(p, -1) for p in dissolved_at.values()])
    for period, delta in timeline:
        count += delta
        alive[period] = count
    members = {}
    for g in w.get('institutions', {}).values():
        for row in g.get('history', []):
            members[row['period']] = (members.get(row['period'], 0)
                                      + row['members'])
    axes['institution_dependence'] = {
        'institutions_alive_by_period': alive,
        'members_by_period_surviving': members,
        'governance_motions': motions,
    }

    total_exchange = sum(exchange_modes.values())
    axes['exchange_range'] = {
        'events': total_exchange,
        'same_location': exchange_modes.get('面会', 0),
        'same_location_share': (round(
            exchange_modes.get('面会', 0) / total_exchange, 6)
            if total_exchange else None),
        'different_location': exchange_modes.get('郵便', 0),
        'other_modes': {k: v for k, v in exchange_modes.items()
                        if k not in ('面会', '郵便')},
    } if total_exchange else None

    total_transfer = sum(transfer.values())
    axes['transfer_composition'] = {
        'events': total_transfer,
        'counts': dict(transfer),
        'shares': {k: round(v / total_transfer, 6)
                   for k, v in transfer.items()},
    } if total_transfer else None

    if issuers:
        counts = sorted(issuers.values(), reverse=True)
        top_n = max(1, -(-len(counts) // 10))
        axes['issuance_concentration'] = {
            'issuers': len(counts),
            'issuances': sum(counts),
            'top_decile_issuers': top_n,
            'top_decile_share': round(
                sum(counts[:top_n]) / sum(counts), 6),
        }
    else:
        axes['issuance_concentration'] = None

    repeals = 0
    for g in w.get('institutions', {}).values():
        for chain in (g.get('stances') or {}).values():
            if isinstance(chain, dict):
                repeals += sum(1 for v in chain.get('versions', [])
                               if v.get('action') == 'repeal')
    lifespans = [dissolved_at[rid] - founded_at[rid]
                 for rid in dissolved_at if rid in founded_at]
    axes['institution_reversibility'] = {
        'dissolutions': len(dissolved_at),
        'stance_repeals': repeals,
        'dissolved_mean_lifespan': (
            round(statistics.fmean(lifespans), 6) if lifespans
            else None),
        'surviving_at_end': len(w.get('institutions', {})),
    }

    if not available:
        # Review 78: without a journal the event-based axes are
        # not computable (None), not measured zeros. The
        # final-world axes (record_dependence, 9-13 below) remain.
        for key in ('medium_concentration', 'settlement_time',
                    'institution_dependence', 'exchange_range',
                    'transfer_composition', 'issuance_concentration',
                    'institution_reversibility'):
            axes[key] = None

    axes.update(compute_institution_axes(w))
    axes['additional_observations'] = (
        _additional_finalize(w, additional) if available else None)

    return axes


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    parser.add_argument('--label')
    args = parser.parse_args(argv)
    axes = compute_axes(args.run)
    out = {'run': str(args.run), 'label': args.label, 'axes': axes}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
