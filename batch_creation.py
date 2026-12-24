"""One load/one validated publication for a complete creation gate."""
import json,os
from pathlib import Path
import adaptive, causal_rules, evolution, innovation_runtime, play, engine, event_journal
import innovation_selection as selection
import functional_culture as fc
import gate_log
import residuals

def validate_answer(row):
    if not isinstance(row,dict):raise ValueError('invalid answer row')
    if set(row)=={'defer'}:
        if not isinstance(row['defer'],str) or not row['defer'].strip():raise ValueError('defer reason required')
        return
    if set(row) not in ({'answer','rule'},{'answer','record_only'}):
        raise ValueError('expected answer and rule, record_only, or defer')
    idea=row['answer']
    if not isinstance(idea,dict) or set(idea)!={'name','idea','circumstances'} or not all(isinstance(v,str) and v.strip() for v in idea.values()):
        raise ValueError('invalid free-form idea')
    if 'record_only' in row:
        if not isinstance(row['record_only'],str) or not row['record_only'].strip():raise ValueError('record-only reason required')
        return
    rule=row['rule']
    if not isinstance(rule,dict):raise ValueError('rule must be an object')
    if rule.get('schema')==2:causal_rules.validate(rule)
    else:innovation_runtime.validate(rule)

def _record_failure(root,w,payload_by_id,exc,request_id=None,all_ids=()):
    """Persist a validation failure beside the run; never moves LATEST.

    Persistence errors must not mask the original validation error.
    """
    try:
        if request_id is not None and request_id in payload_by_id:
            entry=residuals.new_entry(
                w,site='creation_gate',kind='validation_failed',
                ref={'request_id':request_id},reason=str(exc),
                payload=payload_by_id[request_id])
        else:
            ids=list(all_ids) or sorted(payload_by_id)
            try:
                payload={'answers':payload_by_id}
                residuals.digest_payload(payload)
            except (TypeError,ValueError):
                payload={'answers_repr':repr(payload_by_id)}
            entry=residuals.new_entry(
                w,site='creation_gate',kind='validation_failed',
                ref={'request_ids':ids},reason=str(exc),payload=payload)
        residuals.record_failed_batch(root,[entry])
    except Exception:
        pass


def propose(root,w,p,candidates, *, verified=None):
    if not adaptive.enabled(w) or not w.get('request') or not evolution.active(w):
        raise ValueError('requires a v6 creation gate')
    pending=[q for q in w['requests'] if q['status'] in ('pending','ready_semantic') and selection.active(q)]
    try:
        if not pending or not isinstance(candidates,dict) or set(candidates)!={q['id'] for q in pending}:
            raise ValueError('candidates must cover exactly the selection-enabled gate IDs')
        if evolution.outstanding(w):raise ValueError('finish outstanding implementation first')
        for q in pending:
            rows=candidates[q['id']]
            try:
                selection.validate_candidates(rows)
            except BaseException as exc:
                _record_failure(root,w,candidates,exc,request_id=q['id'])
                raise
            if q.get('candidate_selection') and q['candidate_selection']['candidates']!=rows:
                raise ValueError('candidate selection is already frozen: '+q['id'])
    except BaseException as exc:
        if not isinstance(candidates,dict):
            _record_failure(root,w,{},exc,all_ids=[q['id'] for q in pending])
        raise
    adaptive.verify_origins(root,pending,verified=verified)
    if any(not q.get('candidate_selection') for q in pending):
        with event_journal.Capture(root,w,engine) as journal:
            for q in pending:
                if q.get('candidate_selection'):continue
                row=selection.choose(w,engine,q,candidates[q['id']])
                q['candidate_selection']=row
                engine.log(w,'innovation_candidate_selected',actor=q['actor'],request=q['id'],
                           selected_index=row['selected_index'],mode=row['mode'],sha256=row['sha256'],_period=w['period'])
            q=next((q for q in pending if q['id']==w['request']['subject']['id']),None)
            if q is not None:w['request']=play.request(w,q,adaptive.decision(w,q),[q['gate_reason']])
            play.commit(root,w,p,journal)
        # Q3: record the applied gate decision for replay (sidecar only).
        gate_log.require(root,'batch_propose',w['period'],
                        {'requests':sorted(q['id'] for q in pending)},candidates)
    return dict(period=w['period'],selected={q['id']:selection.selected(q) for q in pending})


def apply(root,w,p,answers, *, verified=None):
    """All rows are checked before publication. No per-answer world reload.
    Existing rule bytes are never overwritten. Failed batches leave LATEST
    unchanged; identical orphan rule files from a prior failure are reusable.
    """
    if not adaptive.enabled(w) or not w.get('request') or not evolution.active(w):
        raise ValueError('requires a v6 creation gate')
    current=w['request']['subject']['id']
    pending=[q for q in w['requests'] if q['status'] in ('pending','ready_semantic')]
    failure_recorded=False
    try:
        if not isinstance(answers,dict) or set(answers)!={q['id'] for q in pending} or current not in answers:
            raise ValueError('answers must cover exactly the current creation gate')
        if evolution.outstanding(w):raise ValueError('finish outstanding implementation first')
        for q in pending:
            rid=q['id'];row=answers[rid]
            try:
                validate_answer(row)
                selection.check_answer(q,row)
                if row.get("rule",{}).get("schema")==2:fc.validate_origin(w,q,fc.requirements(row["rule"]))
                if 'rule' in row and row['rule'].get('mode')=='lab' and not q['view'].get('mining_authorized'):
                    raise ValueError('lab rule requires mining authorization: '+rid)
                # One origin snapshot retained in memory at a time.
                if not adaptive.is_origin(q):raise ValueError('missing frozen origin: '+rid)
            except BaseException as exc:
                failure_recorded=True
                _record_failure(root,w,answers,exc,request_id=rid)
                raise
        adaptive.verify_origins(root,pending,verified=verified)
        folder=evolution.ROOT;folder.mkdir(parents=True,exist_ok=True)
        files={}
        for rid,row in answers.items():
            if 'rule' not in row:continue
            try:
                path=evolution.path_for(rid).with_suffix('.json')
                if path.parent!=folder or path.with_suffix('.py').exists():raise ValueError('conflicting rule path')
                raw=json.dumps(row['rule'],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
                if path.exists() and path.read_bytes()!=raw:raise ValueError('existing rule differs: '+rid)
            except BaseException as exc:
                failure_recorded=True
                _record_failure(root,w,answers,exc,request_id=rid)
                raise
            files[path]=raw
    except BaseException as exc:
        if not failure_recorded:
            _record_failure(root,w,answers if isinstance(answers,dict) else {},
                            exc,all_ids=[q['id'] for q in pending])
        raise
    created=[];results=[]
    residual_start=len(w.get('residual_log',[]))
    gate_context={'requests':sorted(q['id'] for q in pending),'current':current}
    marker=(root/'LATEST').read_text()
    try:
        with event_journal.Capture(root,w,engine) as journal:
            for path,raw in files.items():
                if not path.exists():
                    with path.open('xb') as f:
                        created.append(path);f.write(raw);f.flush();os.fsync(f.fileno())
            if created:
                import chunk_storage
                chunk_storage.sync_dir(folder)
            while w.get('request'):
                req=w['request'];rid=req['subject']['id'];row=answers[rid]
                if 'defer' in row:
                    play.resolve(w,dict(batch=req['batch'],defer=row['defer']))
                    residuals.append(w, site='creation_gate', kind='deferred',
                                     ref={'request_id': rid, 'batch': req['batch']},
                                     reason=row['defer'], payload=row)
                    results.append(dict(id=rid,status='deferred'))
                else:
                    play.resolve(w,dict(batch=req['batch'],innovation=row['answer']))
                    engine.log(w,'upper_response',_period=w['period'])
                    if 'record_only' in row:
                        rec=next(x for x in w['innovations'] if x['id']==rid)
                        rec.update(status='recorded_only',record_reason=row['record_only'])
                        residuals.append(w, site='creation_gate', kind='record_only',
                                         ref={'request_id': rid, 'batch': req['batch']},
                                         reason=row['record_only'], payload=row)
                        engine.log(w,'innovation_recorded_only',innovation=rid,actor=rec['actor'],_period=w['period'])
                        results.append(dict(id=rid,status='recorded_only'))
                    else:
                        evolution.install(w,rid)
                        engine.log(w,'rule_installed',innovation=rid,_period=w['period'])
                        results.append(dict(id=rid,status='implemented'))
                if 'defer' in row:engine.log(w,'upper_response',_period=w['period'])
            if set(x['id'] for x in results)!=set(answers):raise ValueError('incomplete batch')
            w['reports'][-1]['innovations']=[{k:v for k,v in r.items() if k!='state'} for r in w['innovations']]
            play.commit(root,w,p,journal)
    except BaseException:
        if (root/'LATEST').read_text()==marker:
            # Residuals appended before the abort would otherwise be lost
            # with the discarded world; preserve exactly those entries.
            try:
                residuals.record_failed_batch(
                    root,w.get('residual_log',[])[residual_start:])
            except Exception:
                pass
            for path in created:path.unlink(missing_ok=True)
        raise
    # Q3: record the applied gate decision for replay (sidecar only).
    gate_log.require(root,'batch_answer',w['period'],gate_context,answers)
    return dict(period=w['period'],processed=len(results),results=results)
