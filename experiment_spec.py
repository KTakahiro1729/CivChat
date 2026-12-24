"""Validation and immutable storage for verification experiment specs.

Guarantee scope of spec_hash: the hash is tamper evidence for the
document's content. verify() detects any change made to the stored
document after create() wrote it, as long as the stored hash
itself is the one create() produced. The hash does not prove when
the spec was written, nor that it predates the runs it is used to
judge: a document rewritten together with a recomputed hash
verifies cleanly. Where the time of registration matters, anchor
the hash outside this module at registration time (for example by
committing the spec file to Git) and cite that anchor alongside
the hash.

A hypothesis may carry an optional predictor_hash: the
fingerprint (see hypothesis_test.predictor_fingerprint) of the
predictor function the registration binds to that hypothesis.
When present, hypothesis_test.evaluate_spec refuses to judge
the hypothesis with a predictor whose fingerprint differs.

load_verified(path) is the single-read path for judging a
stored spec: it loads the file once, checks the stored hash
and the validation rules against that same loaded document,
and returns it, so the document that was verified is the
document that is judged. verify(path) is kept for callers that
only need the yes/no answer.

A spec may carry an optional evaluation_window
{'boundary': int, 'horizon': int}: the observation window its
judgments are pre-registered to use. When present, the window is
part of the hashed content, and hypothesis_test.evaluate_spec
judges on it, refusing caller-supplied windows that differ.
"""

import argparse
import hashlib
import json
import sys


def validate(spec):
    errors = []

    def obj(value, name):
        if not isinstance(value, dict):
            errors.append(f'{name} must be an object')
            return {}
        return value

    def string(value, name):
        if not isinstance(value, str) or not value:
            errors.append(f'{name} must be a non-empty string')

    def items(value, name, nonempty=True):
        if not isinstance(value, list) or (nonempty and not value):
            errors.append(f'{name} must be a {"non-empty " if nonempty else ""}list')
            return []
        return value

    def strings(value, name):
        for i, item in enumerate(items(value, name)):
            string(item, f'{name}[{i}]')

    if not isinstance(spec, dict):
        return ['spec must be an object']
    if type(spec.get('version')) is not int or spec['version'] != 1:
        errors.append('version must be integer 1')
    if spec.get('kind') != 'verification':
        errors.append('kind must be verification')
    string(spec.get('question'), 'question')
    ids = set()
    for i, hypothesis in enumerate(items(spec.get('hypotheses'), 'hypotheses')):
        name = f'hypotheses[{i}]'
        hypothesis = obj(hypothesis, name)
        identifier = hypothesis.get('id')
        string(identifier, name + '.id')
        if isinstance(identifier, str) and identifier:
            if identifier in ids:
                errors.append(f'{name}.id is duplicated')
            ids.add(identifier)
        string(hypothesis.get('statement'), name + '.statement')
        predictor_hash = hypothesis.get('predictor_hash')
        if predictor_hash is not None and not (
                isinstance(predictor_hash, str)
                and len(predictor_hash) == 64
                and all(c in '0123456789abcdef' for c in predictor_hash)):
            errors.append(name + '.predictor_hash must be a 64-digit hex string')
        strings(hypothesis.get('predictions'), name + '.predictions')
        for j, parameter in enumerate(items(hypothesis.get('free_parameters'), name + '.free_parameters', False)):
            field = f'{name}.free_parameters[{j}]'
            parameter = obj(parameter, field)
            string(parameter.get('name'), field + '.name')
            string(parameter.get('adjustment'), field + '.adjustment')
    if spec.get('agreement_level') not in ('L1', 'L2', 'L3', 'L4', 'L5'):
        errors.append('agreement_level must be L1 through L5')
    strings(spec.get('evaluation_patterns'), 'evaluation_patterns')
    split = obj(spec.get('data_split'), 'data_split')
    for key in ('tuning', 'selection', 'final', 'disclosure'):
        string(split.get(key), 'data_split.' + key)
    plan = obj(spec.get('run_plan'), 'run_plan')
    strings(plan.get('conditions'), 'run_plan.conditions')
    for key in ('seed_selection', 'stopping_rule'):
        string(plan.get(key), 'run_plan.' + key)
    repetitions = plan.get('repetitions')
    if type(repetitions) is not int or repetitions < 1:
        errors.append('run_plan.repetitions must be an integer >= 1')
    window = spec.get('evaluation_window')
    if window is not None:
        window = obj(window, 'evaluation_window')
        for key in ('boundary', 'horizon'):
            value = window.get(key)
            if type(value) is not int or value < 0:
                errors.append(
                    f'evaluation_window.{key} must be an integer >= 0')
        if type(window.get('boundary')) is int \
                and type(window.get('horizon')) is int \
                and window['horizon'] <= window['boundary']:
            errors.append(
                'evaluation_window.horizon must be greater than boundary')
    sensitivity = obj(spec.get('sensitivity'), 'sensitivity')
    for i, variable in enumerate(items(sensitivity.get('variables'), 'sensitivity.variables')):
        name = f'sensitivity.variables[{i}]'
        variable = obj(variable, name)
        string(variable.get('name'), name + '.name')
        string(variable.get('range'), name + '.range')
    return errors


def canonical(spec):
    return json.dumps({k: v for k, v in spec.items() if k != 'spec_hash'},
                      sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def spec_hash(spec):
    return hashlib.sha256(canonical(spec)).hexdigest()


def create(path, spec):
    errors = validate(spec)
    if errors:
        raise ValueError('\n'.join(errors))
    digest = spec_hash(spec)
    stored = dict(spec, spec_hash=digest)
    with open(path, 'x', encoding='utf-8') as f:
        json.dump(stored, f, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return digest


def load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def verify_spec(spec):
    """True when a loaded spec document carries a spec_hash that
    matches its content and passes validation."""
    if not isinstance(spec, dict) or 'spec_hash' not in spec:
        return False
    stored = spec['spec_hash']
    body = {k: v for k, v in spec.items() if k != 'spec_hash'}
    return not validate(body) and stored == spec_hash(body)


def load_verified(path):
    """Load a stored spec once and verify that same document.
    Raises ValueError when the document does not verify, so a
    caller cannot end up judging a different document than the
    one that was checked."""
    spec = load(path)
    try:
        verified = verify_spec(spec)
    except (ValueError, UnicodeError, TypeError, RecursionError):
        verified = False
    if not verified:
        raise ValueError(f"Invalid experiment spec: {path}")
    return spec


def verify(path):
    try:
        load_verified(path)
        return True
    except (ValueError, UnicodeError, TypeError, RecursionError, OSError):
        return False


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    new = commands.add_parser('create')
    new.add_argument('draft')
    new.add_argument('spec')
    check = commands.add_parser('verify')
    check.add_argument('spec')
    args = parser.parse_args()
    try:
        if args.command == 'create':
            print(create(args.spec, load(args.draft)))
        elif verify(args.spec):
            print('OK', load(args.spec)['spec_hash'])
        else:
            print('Invalid experiment spec', file=sys.stderr)
            return 1
    except (OSError, ValueError, UnicodeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
