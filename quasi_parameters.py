"""Record world assumptions for historical inspection only.

Add entries through declarative changes to REGISTRY. Parameters are never
discovered automatically. Register only small scalars and short dictionaries.
Values with large structures are unsuitable for recording.
"""

from copy import deepcopy


REGISTRY = [
    dict(name='mortality_law', path=('world_laws', 'mortality'), since_key='world_laws'),
    dict(name='credit_response', path=('world_laws', 'credit_response'), since_key='world_laws'),
    dict(name='ordinary_credit_term', path=('ordinary_credit_term',), since_key='ordinary_credit_term'),
    dict(name='innovation_timing', path=('innovation_timing',), since_key='innovation_timing'),
    dict(name='background_strength', path=('background_strength',), since_key='background_strength'),
    dict(name='background_terms', path=('background_terms',), since_key='background_terms_version'),
    dict(name='execution_gas_influence', path=('execution_gas', 'params', 'influence'), since_key='execution_gas_version'),
    dict(name='stance_proposal_conventions', path=('stance_proposal_conventions',), since_key='stance_proposals_version'),
    dict(name='constraint_tool_conventions', path=('constraint_tools', 'conventions'), since_key='constraint_tools_version'),
    dict(name='dissonance_params', path=('dissonance', 'params'), since_key='dissonance_version'),
    dict(name='official_hypothesis_conventions', path=('official_hypothesis_conventions',), since_key='official_hypothesis_conventions'),
]

MISSING = object()


def read_value(w, entry):
    value = w
    for key in entry['path']:
        if not isinstance(value, dict) or key not in value:
            return MISSING
        value = value[key]
    return value


def record(w):
    season = w['period'] + 1
    row = {}
    for entry in REGISTRY:
        if entry['since_key'] in w:
            value = read_value(w, entry)
            if value is not MISSING:
                row[entry['name']] = deepcopy(value)
    if row:
        w.setdefault('quasi_parameter_history', {})[str(season)] = row


def history(w, name):
    if not any(entry['name'] == name for entry in REGISTRY):
        return []
    rows = w.get('quasi_parameter_history', {})
    return sorted(
        ((int(season), deepcopy(row[name])) for season, row in rows.items() if name in row),
        key=lambda item: item[0],
    )


def changes(w, name):
    records = history(w, name)
    return [
        (season, old, new)
        for (_, old), (season, new) in zip(records, records[1:])
        if old != new
    ]
