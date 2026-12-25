#!/usr/bin/env python3
"""Drive one emergence segment through its creation gates (Actions only).

The segment itself is started by the workflow with run.py advance
(phase on), which stops at the first creation gate or at the segment
target. This driver then loops, reloading the world at every boundary
(the gate_session rule, so historical aliases cannot leak across years):

  creation gate -> local_llm.auto_propose (Gemini API, gemini-api source)
                -> gate_compile.auto_compile (same model, fixed policy)
                -> run.advance towards the plan target

until the plan target period is reached. A transport or quota failure
raises and leaves the gate unanswered; the workflow still packs the
continuation bundle, and the next segment (continue mode) forks that
bundle and calls this driver with --years for its own span, which first
answers the pending gate and then advances. Nothing here substitutes
material for a failed model call.

Usage:
  emergence_gate_run.py --run RUN_DIR [--years N] [--summary FILE]

Without --years the target is the run's plan.json target (fresh
segment). With --years the target is the current period plus N years
and plan.json is rewritten for that span (continue segment, whose
bundle carries no plan).
"""
import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT))
os.chdir(REPO_ROOT)

import gate_compile
import local_llm
import run


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run', required=True)
    ap.add_argument('--years', type=int, default=None)
    ap.add_argument('--summary', default='emergence_gate_summary.json')
    args = ap.parse_args()
    root = run.absolute(args.run)
    cfg = local_llm.resolve_config(source='gemini-api')
    local_llm.check_available(cfg)

    w, _p = run.load(root)
    if args.years is not None:
        target = w['period'] + args.years * 4
        plan = dict(start=w['period'], target=target,
                    segments=[dict(end=target, phase='on')],
                    checkpoint_each_year=True)
        (root / 'plan.json').write_text(
            json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        plan = json.loads((root / 'plan.json').read_text())
        target = plan['target']

    gates = []
    while True:
        w, p = run.load(root)
        if w['period'] >= target:
            break
        gate = run.gate(w)
        if gate == 'creation':
            proposed = local_llm.auto_propose(root, w, p, cfg)
            backend = local_llm.GeminiApiBackend(
                cfg, log_path=root / 'llm_compile_log.jsonl')
            compiled = gate_compile.auto_compile(root, w, p, backend)
            entry = dict(
                period=w['period'],
                proposed=(len(proposed['stats']) if proposed else 0),
                propose_fallbacks=(sum(s['fallback']
                                       for s in proposed['stats'])
                                   if proposed else 0),
                compiled=len(compiled['stats']),
                compile_fallbacks=sum(s['fallback']
                                      for s in compiled['stats']),
                kinds={})
            for s in compiled['stats']:
                entry['kinds'][s['kind']] = entry['kinds'].get(s['kind'], 0) + 1
            gates.append(entry)
            print(json.dumps(dict(event='gate_answered', **entry),
                             ensure_ascii=False), flush=True)
            continue
        if gate is not None:
            raise RuntimeError(f'unexpected gate {gate!r} at period '
                               f"{w['period']}; stopping the segment")
        run.advance(root, w, p, plan)

    w, _p = run.load(root)
    summary = dict(run=str(root), period=w['period'], target=target,
                   gate=run.gate(w), gates=gates,
                   model=cfg['gemini_model'])
    Path(args.summary).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps(dict(event='segment_done', period=w['period'],
                          target=target, gates=len(gates)),
                     ensure_ascii=False), flush=True)
    if w['period'] < target:
        raise RuntimeError(f"segment stopped at period {w['period']} "
                           f'before target {target}')


if __name__ == '__main__':
    main()
