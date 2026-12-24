"""One committed season or one checked answer per call. No external API."""
import argparse,json,os,statistics,tempfile,uuid,zipfile
from collections import Counter
from pathlib import Path
import chat,engine as e,novelty as n
import reforms as rf
import mining_lab as ml
import sf_mode
import evolution as evo
import development_cycle as cycle
import emotions
import adaptive
import innovation_selection as selection
import affect_dynamics as affect
import residuals
import decision_trace
from copy import deepcopy

def read(root):
    marker=root/'LATEST'
    if not marker.exists():return None,None
    name=marker.read_text().strip()
    if not name.startswith('season-') or Path(name).name!=name:raise ValueError('invalid save')
    path=root/name
    import emotion_storage
    # U19-i I3: the read path restores emotions lazily (per-actor store)
    # unless the runtime flag selects the conventional full restore.
    restore=emotion_storage.restore_lazy if emotion_storage.lazy_enabled() else emotion_storage.restore
    w=restore(path,e.load(path/'world.json'))
    # Failed batches leave LATEST unchanged; their residuals wait in a
    # sidecar and join the world here, in memory, until a commit makes
    # them durable (commit then clears the absorbed sidecar lines).
    residuals.absorb_failed(root,w)
    import phenomena
    phenomena.restore_cold(path,w)
    if w.get('runner')!='CivChatLive1' or w['phase']!='ready':raise ValueError('not a live chat checkpoint')
    p=e.Engine.load(path/'physics') if (path/'physics').is_dir() else None
    e.audit(w,p)
    import event_journal
    event_journal.verify_archive(root,name,w)
    if evo.active(w):evo.verify(w)
    adaptive.audit(w,root)
    return w,p

def commit(root,w,p,journal=None):
    e.audit(w,p)
    adaptive.audit(w,root)
    if journal:journal.compact(w)
    elif w.get('event_archive'):raise ValueError('archived run requires journal-aware run.py')
    name=f"season-{w['period']:06d}-{uuid.uuid4().hex[:8]}"
    folder=root/name
    folder.mkdir()
    import emotion_storage
    import chunk_storage
    previous=root/(root/'LATEST').read_text().strip() if (root/'LATEST').is_file() else None
    state=emotion_storage.split(folder,w,dedup=True,previous=previous)
    import phenomena
    state=phenomena.split_cold(folder,state,previous=previous)
    import world_parts
    chunk_storage.write_parts(folder/'world.json',list(world_parts.parts(state)),previous=previous/'world.json' if previous is not None else None)
    if p:p.export(folder/'physics',compact=True)
    e.save(folder/'report.json',w['reports'][-1])
    if w['request']:e.save(folder/'request.json',w['request'])
    # Make the referenced ordinary files durable before the SQLite segment
    # and finally the marker. Chunk manifests/blobs already fsync on write.
    for file in folder.rglob('*'):
        if file.is_file() and not file.name.endswith('.chunks'):
            with file.open('rb') as stream:os.fsync(stream.fileno())
    if (folder/'physics').is_dir():chunk_storage.sync_dir(folder/'physics')
    chunk_storage.sync_dir(folder)
    chunk_storage.sync_dir(root)
    if journal is not None:journal.publish(name,w)
    chunk_storage.atomic(root/'LATEST',name.encode())
    chunk_storage.sync_dir(root)
    # Publication is complete at this point; sidecar cleanup must not be
    # able to fail the commit (absorb deduplicates on the next read).
    try:residuals.clear_failed(root,w)
    except Exception:pass

def package(root):
    w,_=read(root)
    if w is None:raise ValueError('no checkpoint')
    name=(root/'LATEST').read_text().strip()
    dest=root.parent/(root.name+'-'+name+'.zip')
    with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as z:
        if evo.active(w):
            base=Path(__file__).resolve().parent
            for f in sorted(base.iterdir()):
                if f.is_file() and f.suffix in ('.py','.md','.txt','.c') or f.is_file() and f.name in ('manifest.json','name_library.json','technology_axes.json','mechanism_catalog_v1.json','MIXED_DECADE_ANNUAL.json','annual_summary.json','VALIDATION_AFFECT.json','VALIDATION_AFFECT_DYNAMICS.json','VALIDATION_EARLY.json','VALIDATION_v50.json','VALIDATION_NATIVE.json','VALIDATION_INDEXED.json'):
                    z.write(f,f.name)
            for folder in ('physics','initial_checkpoint','run_year0','docs'):
                for f in (base/folder).rglob('*'):
                    if f.is_file() and '__pycache__' not in f.parts:z.write(f,str(f.relative_to(base)))
            for f in evo.ROOT.rglob('*'):
                if f.is_file() and '__pycache__' not in f.parts:z.write(f,'evolution_rules/'+str(f.relative_to(evo.ROOT)))
        if (root/'origins').is_dir():
            for f in (root/'origins').rglob('*'):
                if f.is_file():z.write(f,'run/'+str(f.relative_to(root)))
        import chunk_storage
        for f in chunk_storage.referenced(root,name):
            z.write(f,'run/'+str(f.relative_to(root)),compress_type=zipfile.ZIP_STORED)
        for key in chunk_storage.referenced_keys(root,name):
            if chunk_storage.is_packed(root,key):
                # Materialize packed chunks back to loose files in the export.
                z.writestr('run/chunks/'+key,chunk_storage.blob_bytes(root,key),compress_type=zipfile.ZIP_STORED)
        z.write(root/'LATEST','run/LATEST')
        if (root/'plan.json').is_file():z.write(root/'plan.json','run/plan.json')
        import origin_archive
        if (root/origin_archive.POLICY).is_file():z.write(root/origin_archive.POLICY,'run/'+origin_archive.POLICY)
        if (root/'events.sqlite').is_file():
            import event_archive as _ea
            _ea.require_closed(root/'events.sqlite')
            z.write(root/'events.sqlite','run/events.sqlite')
        import event_archive
        for f in event_archive.files(root):z.write(f,'run/'+str(f.relative_to(root)),compress_type=zipfile.ZIP_STORED)
        for f in (root/name).rglob('*'):
            if f.is_file():z.write(f,'run/'+str(f.relative_to(root)))
    print(dest)

def request(w,q,d,reason):
    packet=n.packet(w,1 if rf.active(w) else 12)
    if len(packet['items'])!=1:raise ValueError('unexpected pending count')
    if evo.active(w):
        subject=dict(packet['items'][0],**{k:q['view'][k] for k in ('profile','occupation','location','cash','skills','preferences','knowledge','memories','name','arrears','age','known_objects')})
        if 'life' in q['view']:subject['life']=q['view']['life']
        if 'latent_events' in q['view']:subject['latent_events']=q['view']['latent_events']
        if 'affect_records' in q['view']:subject['affect_records']=q['view']['affect_records']
        if 'affect_state' in q['view']:subject['affect_state']=q['view']['affect_state']
        if adaptive.enabled(w):subject['semantic_context']=adaptive.context(w,q)
        if 'opportunity_evidence' in q['view']:subject['opportunity_evidence']=q['view']['opportunity_evidence']
        result=dict(batch=packet['batch'],reason=reason,subject=subject,local_view=d['view'],instructions='主体の境遇と知り得る情報を起点に自由に着想する。既存操作、技能閾値、資金、重要性、有益性、新奇性を発案の制約としない。些細な着想や間違いも可。内容と発生を分ける。着想を採用・成功・普及と同一視しない。必要な新しい因果はエンジン実装に追加する。affect_records は未解釈の感情記録。関連するものだけ後から文脈と照合し、矛盾を強引に説明せず、動機は仮説として扱う。感情が創発を必ず引き起こすわけではない。affect_state は解釈されていない一時的な行動傾向であり、既に通常行動・対人関係に数値的に作用する。',format='{"batch":"上記の値","innovation":{"name":"着想名","idea":"自由記述","circumstances":"本人の境遇との接続"}}')
        if 'functional_artifacts' in q['view']:
            import functional_culture as fc
            subject['functional_artifacts']=q['view']['functional_artifacts']
            result['instructions']+=' '+fc.INSTRUCTION
        if selection.active(q):
            public_view=dict(d['view'])
            public_view['engine_materials']=q['view']['engine_materials']['items']
            result['local_view']=public_view
            subject['engine_materials']=public_view['engine_materials']
            candidate=selection.selected(q)
            if candidate is None:
                # Only knowledge at the origin can inspire a new candidate.
                subject.pop('semantic_context',None)
                result['instructions']+=' '+selection.PROPOSE
                result['format']='run.py batch-propose: {request_id: [candidate1, candidate2, candidate3]}'
                result['stage']='propose'
            else:
                result['stage']='compile'
                subject['selected_candidate']=deepcopy(candidate)
                result['instructions']+=' '+selection.COMPILE
                result['batch']=selection.digest([result['batch'],q['candidate_selection']['sha256'],q['candidate_selection']['selected_index']])
        if 'law_perception' in q['view']:
            import world_laws
            subject['law_perception']=deepcopy(q['view']['law_perception'])
            result['instructions']+=' '+world_laws.INSTRUCTION
        return result
    return dict(batch=packet['batch'],reason=reason,subject=packet['items'][0],
                local_view=d['view'],local_votes=d['votes'],instructions=packet['instructions']+(' 追加: proposal.function は任意。effect は equipment または learning、target は設備なら work/production/research/maintenance の一つ、教材等なら本人の技能キー。同職業・組織業種限定。費用は品種・単位数別。' if rf.active(w) else '')+(' 追加：本人の知識、地域の実際の人脈、経験から制度を発案できる。ops=[{"op":"organize","kind":"mutual_aid|knowledge_commons|open_license|research_pool|practice_network の一つ","dues_cents":0〜1000}]。practice_network には practice（learn,create,publication,research,trade,care,social,rest,training,aid,civic,maintenance,negotiation,family のいずれか）を加える。組織も集団も発案可能。collective_context の実際の交流履歴に基づく。奇抜な着想を求めず本人たちの経験から提案。genius=true は天才の素質。genius_domain と実際の経験を生かし、大きな構造変化の可能性があっても本人なら着想できる内容を提案。成功や採用を保証しない。 他操作と混ぜない。参加は自発、会費は実送金、知識・技術利用権は同意を得た会員間のみ。奇抜さは不要。法改正や採掘許可を宣言しない。採掘許可を既に持つ本人（mining_authorized=true）のみ、既知の試験から新条件を着想する lab_protocol を提案可：ops=[{"op":"lab_protocol","family":"calibration/thermal/load/repeat の一つ","lead":12〜72,"chars":1〜40,"repeats":1〜3}]。他操作と混ぜない。試行は別予算と時間で後季に実施。' if ml.active(w) else ''),
                format='回答は {"batch":"上記の値","proposal":{提案1件}}。代わりに {"batch":"上記の値","defer":"理由"} も可。')

def resolve(w,answer):
    req=w['request']
    if not req or req['batch']!=answer.get('batch'):raise ValueError('stale batch')
    rid=req['subject']['id']
    q=next(x for x in w['requests'] if x['id']==rid and x['status']=='pending')
    if selection.active(q):
        selection.check_answer(q,{'defer':answer['defer']} if 'defer' in answer else {'answer':answer.get('innovation')})
    if set(answer)=={'batch','defer'} and isinstance(answer['defer'],str) and answer['defer'].strip():
        q['status']='deferred';w['pending_actors'].pop(q['actor'])
        result='deferred'
        if adaptive.enabled(w):q.update(status='expired_uninterpreted',resolution_period=w['period'])
    elif evo.active(w) and set(answer)=={'batch','innovation'}:
        evo.accept(w,req,answer['innovation']);result='innovation'
        if adaptive.enabled(w):adaptive.resolved(w,q,answer['innovation'],e)
    elif set(answer)=={'batch','proposal'} and not evo.active(w):
        proposal=answer['proposal']
        if proposal.get('request')!=rid:raise ValueError('request mismatch')
        row=n.apply(w,req['batch'],[proposal],e.register,1 if rf.active(w) else 12)[0]
        if row['status']!='registered':raise ValueError(row)
        result='registered'
    else:raise ValueError('expected proposal or explicit defer')
    if evo.active(w):w['reports'][-1]['innovations']=[{k:v for k,v in row.items() if k!='state'} for row in w.get('innovations',[])]
    w['responses'].append(dict(period=w['period'],request=req,answer=answer,status=result))
    w['reports'][-1]['upper_result']=result
    w['request']=None
    if rf.active(w):
        report=w['reports'][-1]
        tally=report.setdefault('upper_results',{})
        tally[result]=tally.get(result,0)+1
        queue=w.get('upper_queue',[])
        if queue:
            nxt=queue.pop(0);q=next(x for x in w['requests'] if x['id']==nxt['id'])
            w['request']=request(w,q,nxt['decision'],nxt['reason'])
            report['upper_result']='awaiting'
        elif adaptive.enabled(w):
            nxt=adaptive.activate(w)
            if nxt:
                d=adaptive.decision(w,nxt);w['choices'].append(d)
                w['request']=request(w,nxt,d,[nxt['gate_reason']])
                report['upper_result']='awaiting'

def advance(w,p,port=None,mode='host',origin_root=None):
    if port is not None or mode!='host':raise ValueError('host only')
    if w['request']:raise ValueError('answer pending')
    if evo.outstanding(w):raise ValueError('implement pending innovations first: '+', '.join(evo.outstanding(w)))
    if w['period']>=12:
        w['reform_version']=1;w.setdefault('metrics',{})
    if w['period']>=16 and not w.get('early_mining_version'):w['reform_version']=2;w['mining_program_version']=1;w['evolution_version']=1
    if w['period']>=40:w['genius_pool_version']=1;w.setdefault('annual_innovation_quota',22)
    cycle.ensure(w)
    if cycle.due(w):raise ValueError('annual expert review required: play.py review --file REVIEW.json')
    emotions.initialize(w)
    before=Counter(w['event_counts'])
    prior_metrics=Counter(w.get('metrics',{}))
    prior={r:m['cost_index'] for r,m in w['regions'].items()}
    offset=len(w['events'])
    p,done=e.step(w,p,novelty=cycle.phase(w)=='on')
    if not done:raise RuntimeError('partial season')
    adaptive.prepare(w,p,e,origin_root)
    rows=[];candidates=[]
    for q in w['requests']:
        if q['status']!='pending':continue
        if evo.active(w):
            d=dict(request=q['id'],period=w['period'],view=q['view'],votes=[],allowed=[],source='upper',choice='free_innovation')
            rows.append((q,d));candidates.append(((0,),q,d,[q.get('gate_reason','ランダムな創発の到来')]));continue
        d=chat.decide(w,q,port);rows.append((q,d))
        a=w['actors'][q['actor']]
        reason=[]
        if a.get('evidence'):reason.append('試験記録を読んだ主体')
        if a['dissatisfaction']>=3:reason.append('未充足が累積')
        if d['source']=='rule' and d['votes']:reason.append('選択順を変えると多数が一致しない')
        collective=q['view'].get('origin')=='collective_practice'
        genius=q['view'].get('genius_initiative',False)
        if genius:reason.append('天才の専門性と具体的な経験からの着想機会')
        if collective:reason.append('実際の複数接触から共同実践が示唆された')
        if mode=='host':reason.append('上位モデル単独モード')
        if reason and len(d['allowed'])>1:
            candidates.append(((int(genius),int(bool(a.get('evidence'))),int(collective),a['dissatisfaction'],len(a['memories']),q['id']),q,d,reason))
    selected=max(candidates,key=lambda c:c[0]) if candidates else None
    ranked=sorted(candidates,key=lambda c:c[0],reverse=True)
    if evo.active(w):selected_rows=ranked
    elif ml.active(w):
        selected_rows=[c for c in ranked if c[1]['view'].get('genius_initiative')][:3]
        for origin in ('collective_practice','organization','individual'):
            option=next((c for c in ranked if c[1]['view'].get('origin')==origin),None)
            if option and option not in selected_rows:selected_rows.append(option)
        for c in ranked:
            if c not in selected_rows and len(selected_rows)<7:selected_rows.append(c)
    else:selected_rows=ranked[:3 if rf.active(w) else 1]
    chosen={c[1]['id']:c for c in selected_rows}
    for q,d in rows:
        if q['id'] in chosen:
            d['source']='upper';d['local_choice']=d.pop('choice')
        else:chat.enact(w,q,d)
    if selected:
        if rf.active(w):
            ordered=[chosen[q['id']] for q,d in rows if q['id'] in chosen]
            w['upper_queue']=[dict(id=c[1]['id'],decision=c[2],reason=c[3]) for c in ordered[1:]]
            w['request']=request(w,*ordered[0][1:])
        else:w['request']=request(w,*selected[1:])
    # U11: the ranking materials above volatilize after this point; record
    # them in standard form (already-computed values only, no rng, no log).
    if decision_trace.enabled(w) and not evo.active(w) and selected and len(ranked)>=2:
        decision_trace.record_upper_selection(
            w, ranked, w['request']['subject']['id'] if w.get('request') else selected[1]['id'])
    w['choices'].extend(d for _,d in rows)
    counts=Counter(w['event_counts'])-before
    cash=[w['money'][k]/100 for k,a in w['actors'].items() if e.live(a) and a['type']=='person']
    change={r:round((m['cost_index']/prior[r]-1)*100,3) for r,m in w['regions'].items()}
    high=max(change,key=lambda r:abs(change[r]))
    kinds='birth death majority marriage migration regional_trade sale invention license fee_vote mining plan_research plan_investment extension_success extension_failure'.split()
    report=dict(period=w['period'],year=(w['period']-1)//4+1,season=(w['period']-1)%4+1,mode=mode,
        adult_count=len(cash),minor_count=sum(not x.get('adult') for x in w['children'].values()),
        median_sol=round(statistics.median(cash),2),cash_zero=cash.count(0),largest_cost_change_pct={high:change[high]},
        events={k:counts[k] for k in kinds},decisions=dict(Counter(d['source'] for _,d in rows)),
        local_actions=dict(Counter(d['choice'] for _,d in rows if 'choice' in d)),
        upper_eligible=len(candidates),upper_result='awaiting' if selected else 'none',
        mining=[x for x in w['events'][offset:] if x['kind']=='mining'])
    upper={'E:'+x['request']['subject']['id'] for x in w['responses'] if x['status']=='registered'}
    report['upper_activity']=[dict(event=x['kind'],actor=x.get('actor'),peer=x.get('peer'),rule=w['extensions'][x.get('extension',x.get('name'))]['name'])
        for x in w['events'][offset:] if x['kind'] in ('extension_success','extension_failure','teach_rule') and x.get('extension',x.get('name')) in upper]
    if rf.active(w):
        adults=[a for a in w['actors'].values() if e.live(a) and a['type']=='person']
        report.update(reform_version=w['reform_version'],arrears_count=sum(a['arrears']>0 for a in adults),arrears_sol=sum(a['arrears'] for a in adults)/100,
           p10_sol=round(sorted(cash)[int(.1*(len(cash)-1))],2),p90_sol=round(sorted(cash)[int(.9*(len(cash)-1))],2),
           metrics={k:v-prior_metrics[k] for k,v in w['metrics'].items()},
           extra_events={k:counts[k] for k in ('extension_attempt','extension_production','extension_sale','extension_unsold','functional_use','cut_expense')},
           physics=dict(w['physics_meta'],evidence_readers=sum(bool(a.get('evidence')) for a in w['actors'].values() if e.live(a)),device=w['device']['id'],repair_required=bool(p and p.needs_repair)))
    if ml.active(w):
        if sf_mode.enabled(w):report['mining_program']=ml.summary(w,p)
        if evo.active(w):
            report['innovations']=[{k:v for k,v in row.items() if k!='state'} for row in w.get('innovations',[])]

        report['geniuses']=[dict(id=k,name=a['name'],domain=a['genius_domain']) for k,a in w['actors'].items() if a.get('genius') and e.live(a)]
        report['institutions']=[dict(id=k,kind=v['kind'],site=v['site'],members=len(v['members']),balance=w['money'][v['account']],last=v['history'][-1] if v['history'] else None) for k,v in w.get('institutions',{}).items()]
        report['extra_events'].update({k:counts[k] for k in ('extension_priority','institution_founded','institution_join','institution_aid','institution_knowledge','institution_license','institution_research_grant','institution_practice','collective_novelty','genius_novelty','mining_training','mining_operator_qualified','mining_upgrade','mining_replica_complete')})
    if w.get('social_dynamics_version'):
        import phenomena
        report['phenomena']=phenomena.summary(w)
        report['extra_events'].update({k:v for k,v in counts.items() if k.startswith(('phenomenon_','ordinary_','institution_motion','institution_vote','institution_merge','institution_split','institution_dissolved','contract_'))})
        for row in report.get('institutions',[]):
            row['status']=w['institutions'][row['id']].get('status','active')
    if adaptive.enabled(w):
        import structural
        report['adaptive']={status:sum(q['status']==status for q in w['requests']) for status in ('held','ready_semantic','pending','innovation','expired_uninterpreted')}
        report['decision_structure']=structural.state(w)['history'][-1] if structural.state(w)['history'] else {}
        if w.get('emergence_version'):report['mechanism_stats']=deepcopy(w['mechanism_stats'])
    if 'development_cycle' in w:
        report['development_phase']=cycle.phase_at(w,w['period']-1)
        if w['period']%4==0:report['annual_review_packet']=cycle.annual(w,e)
    if emotions.enabled(w):report['affect']=emotions.summary(w,w['period'],e)
    w['reports'].append(deepcopy(report))
    return p

def record_layer_season_end(w):
    """The record layer's season-end processing (E-07).

    run.advance applies this after every season (history_base
    extinction sweep, history_loss apply/reactivate, world_records);
    play.py's next used to skip it, so a season advanced through
    play.py and the same season advanced through run.py diverged.
    """
    import history_base
    if history_base.enabled(w):
        import extinction, history_loss, world_records
        extinction.sweep(w)
        history_loss.apply(w)
        history_loss.reactivate(w)
        world_records.apply(w)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('command',choices=['next','status','answer','pack','implement','review','configure','emotions'])
    ap.add_argument('--run',type=Path,default=Path('run'))
    ap.add_argument('--mode',choices=['host'],default='host',help='compatibility option')
    ap.add_argument('--file',type=Path,default=Path('answer.json'))
    ap.add_argument('--seed',type=int,default=40001)
    ap.add_argument('--innovation')
    ap.add_argument('--phase',choices=['alternating','off','on'],default='alternating')
    ap.add_argument('--actor')
    ap.add_argument('--period',type=int)
    ap.add_argument('--limit',type=int,default=30)
    args=ap.parse_args()
    root=args.run.resolve()
    if not root.exists() and args.command not in ('next',):
        # Creating an empty run/ here would break run.py afterwards
        # (E-22): its startup refuses an existing run directory that
        # has no LATEST when history_parts is present.
        raise ValueError('no saved season')
    root.mkdir(parents=True,exist_ok=True)
    if (root/'evolution_rules').is_dir():evo.ROOT=root/'evolution_rules'
    if args.command=='pack':return package(root)
    w,p=read(root)
    if w is None:
        if args.command!='next':raise ValueError('no saved season')
        w=e.init(args.seed,1000)
        w.update(runner='CivChatLive1',request=None,choices=[],reports=[],responses=[])
    if args.command=='emotions':
        if not args.actor or args.actor not in w['actors']:raise ValueError('valid --actor required')
        if args.limit<0:raise ValueError('nonnegative limit required')
        print(json.dumps(dict(actor=args.actor,records=emotions.history(w,args.actor,args.limit,args.period)),ensure_ascii=False,indent=2));return
    if args.command in ('configure','review','implement','answer','next') and not (args.command=='next' and w['request']):
        import event_journal
        gate_entry=None
        with event_journal.Capture(root,w,e) as j:
            if args.command=='configure':
                if w.get('development_cycle'):raise ValueError('already configured; fork to compare')
                cycle.configure(w,args.phase)
            elif args.command=='review':
                review_data=e.load(args.file);cycle.review(w,review_data)
                gate_entry=('review',{'period':review_data.get('period')},review_data)
            elif args.command=='implement':
                rec=evo.install(w,args.innovation)
                w['reports'][-1]['innovations']=[{k:v for k,v in row.items() if k!='state'} for row in w['innovations']]
                e.log(w,'rule_installed',innovation=args.innovation,_period=w['period'])
                rule_path=evo.ROOT/rec['module']
                gate_entry=('implement',{'innovation':args.innovation},
                            dict(file=rec['module'],sha256=rec['sha256'],
                                 content=rule_path.read_text(encoding='utf-8')))
            elif args.command=='answer':
                if adaptive.enabled(w):
                    q=next(q for q in w['requests'] if q['id']==w['request']['subject']['id'])
                    adaptive.verify_origins(root,[q])
                answer_data=e.load(args.file)
                gate_entry=('answer',{'request':w['request']['subject']['id'],
                                      'batch':answer_data.get('batch')},answer_data)
                resolve(w,answer_data)
                e.log(w,'upper_response',_period=w['period'])
            else:
                p=advance(w,p,origin_root=root)
                record_layer_season_end(w)
            commit(root,w,p,j)
        if gate_entry is not None:
            # Q3: record the applied gate decision for replay (sidecar).
            import gate_log
            gate_log.require(root,gate_entry[0],w['period'],gate_entry[1],gate_entry[2])
    print(json.dumps(dict(report=w['reports'][-1],request=w['request'],development_phase=cycle.phase(w),review_due=cycle.due(w),innovations_awaiting_engine=evo.outstanding(w),innovations=w.get('innovations',[])),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
