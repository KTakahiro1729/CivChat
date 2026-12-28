"""Compile-stage answers for a creation gate, from an external model.

The propose stage (local_llm.auto_propose) publishes three candidates per
request and the engine freezes one selected candidate per request. This
module answers the compile stage for the whole gate: for each pending
request it keeps the selected candidate text exactly as frozen and asks
the model only for the implementation rule (or a record-only reason),
following the answering policy fixed before the emergence run
(preregistration: CivChat emergence run, section 5 appendix):

  - a selected no-idea candidate is deferred with its reason unchanged
    (innovation_selection.check_answer enforces this);
  - otherwise the candidate is preserved and a rule is attached by
    content: repeatable practice = habit, exploratory attempt = trial,
    collective undertaking = group, exchange/contract = contract,
    recording/sharing practice = record, mutual aid = aid,
    tool/artefact = tool, ritual = ritual;
  - activity follows the content domain, hours 2-4, cents 0-20;
  - an idea that cannot take rule form (a one-off expression of feeling,
    a duplicate of an existing institution, ...) is record_only with a
    reason;
  - lab rules are never issued here (they need mining authorization).

Answers are validated with batch_creation.validate_answer and
innovation_selection.check_answer before anything is published, and the
whole gate is published through batch_creation.apply, so validation,
origin verification and residuals behave exactly as for a hand-written
batch answer. A reply that stays invalid after ATTEMPTS tries becomes
record_only with the validation error as its reason, counted as a
fallback in the returned stats. A transport or quota failure raises
instead: the gate is left unanswered (the frozen selection stays), so a
later segment retries the same gate rather than recording substitute
material.
"""
import json
import time
from pathlib import Path

import batch_creation
import innovation_selection as selection
import residuals

ATTEMPTS = 2

ACTIVITIES = ('work', 'production', 'research', 'maintenance', 'learn',
              'create', 'social', 'rest', 'trade', 'care', 'training',
              'aid', 'family', 'civic', 'negotiation', 'publication',
              'service', 'investment')

POLICY = """You are answering the compile stage of a creation gate in a civilization simulation.
The selected idea below was proposed by a resident and frozen by the engine. Do not replace it with a different idea.
Decide how the resident would actually carry it out, and reply with exactly one JSON object, no commentary.

Reply forms (choose one):
{"rule": {"mode": MODE, "activity": ACTIVITY, "hours": H, "cents": C}}
{"record_only": "reason in Japanese"}

MODE is one of: habit (a repeatable personal practice), trial (an exploratory attempt), group (a collective undertaking; add "kind": "practice_network" and "dues": 0), contract (an exchange or agreement with another person), record (a recording or sharing practice), aid (mutual aid; add "transfer": an integer 1-50), tool (making or using a tool or artefact), ritual (a ritual or observance).
ACTIVITY is one of: __ACTIVITIES__.
hours is an integer 2-4 (time the practice takes each period). cents is an integer 0-20 (money it costs each period).
Use record_only only when the idea cannot take the form of a repeatable practice at all, for example a one-off expression of feeling or a duplicate of something that already exists. Do not use record_only merely because success is uncertain; an untried idea that can be attempted gets a rule, usually trial.
Write the record_only reason in Japanese."""


def compile_prompt(candidate):
    policy = POLICY.replace('__ACTIVITIES__', ', '.join(ACTIVITIES))
    return [{'role': 'user', 'content':
             policy + '\n\n[Selected idea]\n' +
             json.dumps(candidate, ensure_ascii=False)}]


def _parse_reply(text):
    row = json.loads(text)
    if not isinstance(row, dict) or set(row) not in ({'rule'}, {'record_only'}):
        raise ValueError('compile reply must carry exactly rule or record_only')
    return row


def _answer_for(backend, q, candidate, failures, comm_errors):
    """One compile answer row for a request; None after ATTEMPTS invalid
    replies. Transport failures are collected in comm_errors."""
    for _ in range(ATTEMPTS):
        try:
            text = backend.chat(compile_prompt(candidate), max_tokens=1024)
        except Exception as exc:
            comm_errors.append(f'{type(exc).__name__}: {exc}')
            continue
        try:
            reply = _parse_reply(text)
            row = {'answer': candidate, **reply}
            batch_creation.validate_answer(row)
            selection.check_answer(q, row)
            return row
        except Exception as exc:
            failures.append({'content': text, 'error': str(exc)})
    return None


def auto_compile(root, w, p, backend):
    """Answer every pending request at the current creation gate and
    publish through batch_creation.apply.

    Returns dict(result, stats) or None when there is no creation gate.
    Raises RuntimeError on a transport/quota failure, leaving the gate
    unanswered for a later retry.
    """
    if not w.get('request'):
        return None
    pending = [q for q in w['requests']
               if q['status'] in ('pending', 'ready_semantic')]
    answers = {}
    stats = []
    with backend:
        for q in pending:
            t0 = time.time()
            candidate = selection.selected(q)
            if candidate is None:
                raise ValueError(
                    'compile stage reached before candidate selection: '
                    + q['id'])
            if 'no_idea' in candidate:
                answers[q['id']] = {'defer': candidate['no_idea']}
                stats.append(dict(id=q['id'], kind='defer', fallback=False,
                                  seconds=0.0))
                continue
            seen = len(getattr(backend, 'records', []))
            failed, comm_errors = [], []
            row = _answer_for(backend, q, candidate, failed, comm_errors)
            for f in failed:
                residuals.append(w, site='validation',
                                 kind='validation_failed',
                                 ref={'request_id': q['id']},
                                 reason=f['error'], payload=f['content'])
            if row is None and comm_errors:
                entries = [residuals.append(
                    w, site='llm_compile', kind='generation_failed',
                    ref={'request_id': q['id']}, reason=err, payload=err)
                    for err in comm_errors]
                residuals.record_failed_batch(root, entries)
                raise RuntimeError(
                    f"compile model communication failed for request "
                    f"{q['id']}: {comm_errors[-1]}")
            fallback = row is None
            if fallback:
                row = {'answer': candidate,
                       'record_only': 'compile reply stayed invalid after '
                                      f'{ATTEMPTS} attempts; recorded '
                                      'without a rule'}
            answers[q['id']] = row
            kind = ('record_only' if 'record_only' in row
                    else row['rule'].get('mode'))
            stat = dict(id=q['id'], kind=kind, fallback=fallback,
                        seconds=round(time.time() - t0, 2))
            calls = getattr(backend, 'records', [])[seen:]
            if calls:
                usage = {}
                for c in calls:
                    for k, v in (c.get('usage') or {}).items():
                        if isinstance(v, (int, float)):
                            usage[k] = usage.get(k, 0) + v
                stat['attempts'] = len(calls)
                stat['usage'] = usage
            stats.append(stat)
    log_path = Path(root) / 'gate_answers_log.jsonl'
    with open(log_path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(period=w['period'], answers=answers,
                                stats=stats), ensure_ascii=False) + '\n')
    result = batch_creation.apply(root, w, p, answers)
    return dict(result=result, stats=stats)
