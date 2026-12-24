"""Portable host-only entry point. Advance in memory until an explicit gate."""
import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path
BASE = Path(__file__).resolve().parent
MANIFEST = json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))

def emit(data):
    print(json.dumps(data, ensure_ascii=False, separators=(',', ':')), flush=True)

def absolute(path):
    return Path(path).expanduser().resolve()

def save_dir(which):
    return BASE/MANIFEST['saves'][which]

def rules_dir(root):
    return root/'evolution_rules' if (root/'evolution_rules').is_dir() else BASE/'evolution_rules'

def load(root):
    import play, evolution
    evolution.ROOT = rules_dir(root)
    w,p = play.read(root)
    if w is None:
        raise ValueError(f'checkpoint not found: {root}')
    return w,p

def gate(w):
    import evolution, development_cycle as cycle
    if w.get('request'):
        return 'creation'
    if any(q['status']=='ready_semantic' for q in w['requests']):
        raise ValueError('unpublished semantic gate')
    if evolution.outstanding(w):
        return 'implementation'
    if cycle.due(w):
        return 'annual_review'
    return None

def history_status(root):
    policy=MANIFEST['history_policy']
    return dict(canon_status=policy['canon_status'],canonical_save=policy['canonical_save'],
                run_role=policy['year0_role'] if root.resolve()==save_dir('year0').resolve()
                else policy['all_simulation_runs'],
                promotion=policy['promotion'])

def status(root,w,full=False):
    import development_cycle as cycle, evolution
    result=dict(run=str(root),period=w['period'],phase=cycle.phase(w),social_dynamics_version=w.get('social_dynamics_version',0),
                history=history_status(root),gate=gate(w),rules_directory=str(rules_dir(root)),
                pending=sum(q['status']=='pending' for q in w['requests']),
                innovations_awaiting_engine=evolution.outstanding(w))
    if 'world_laws' in w:result['world_laws']=w['world_laws']
    if 'demographic_cohorts' in w:
        dem=w['demographic_cohorts'];result['demographic_cohorts']=dict(origin=dem['origin'],sampler=dem['sampler'],
            population={r:sum(x['ages']) for r,x in dem['regions'].items()})
    if 'migration' in w.get('demographic_cohorts',{}):
        mig=w['demographic_cohorts']['migration']
        result['cohort_migration']=dict(origin=mig['origin'],rate_bps=mig['rate_bps'],
            total_last_year=sum(sum(e['ages']) for e in mig['flows'][-1]['edges']) if mig['flows'] else 0)
    if 'material_economy' in w:
        m=w['material_economy'];result['material_economy']=dict(origin=m['origin'],quarters=len(m['quarters']),unit='commodity_provision_v1')
    if 'opaque_dynamics' in w:result['opaque_dynamics']=dict(created=len(w['opaque_dynamics']['lineage']),active=sum(map(len,w['opaque_dynamics']['active'].values())))
    if 'causal_opportunities' in w:result['causal_opportunities']=dict(version=w['causal_opportunities']['version'],activated=len(w['causal_opportunities']['records']))
    if 'observation' in w:result['observation']=dict(requested=w['observation']['count'],observed=len(w['tracked']),log_mode=w['config']['log_mode'],simulation_actors=w['config']['actors'])
    if 'political_history' in w:
        s=w['political_history'];result['political_history']={key:s[key] for key in ('governments','relations','infrastructure')}
    if 'diplomacy' in w:result['diplomacy']=w['diplomacy']
    if 'event_identity_version' in w:result['event_identity_version']=w['event_identity_version']
    if 'artifact_dependency_version' in w:result['artifact_dependency_version']=w['artifact_dependency_version']
    if 'functional_culture_version' in w:result['functional_culture_version']=w['functional_culture_version']
    if 'ordinary_credit_term' in w:result['ordinary_credit_term']=w['ordinary_credit_term']
    if 'background_strength' in w:result['background_strength']=w['background_strength']
    if 'background_terms' in w:result['background_terms']=w['background_terms']
    if 'credit_horizon_counts' in w:result['credit_horizon_counts']=w['credit_horizon_counts']
    if w.get('emergence_version'):
        result['emergence_version']=w['emergence_version']
        result['mechanism_stats']=w.get('mechanism_stats',{})
    if w.get('structural_evolution_version') or w.get('interaction_metrics_version'):
        import phenomena
        result['structural_evolution_version']=w.get('structural_evolution_version',0)
        result['interaction_metrics_version']=w.get('interaction_metrics_version',0)
        result['phenomena_summary']=phenomena.summary(w)
    if w.get('relational_emergence'):
        result['relational_emergence_version']=w['relational_emergence']['version']
        result['relational_pairs']=len(w['relational_emergence']['nodes'])
    if w.get('affective_culture'):
        result['affective_concepts']=len(w['affective_culture']['definitions'])
    if w.get('innovation_selection'):
        import innovation_selection as selection
        result['innovation_randomness']=w['innovation_selection']['randomness']
        result['candidate_stage']='propose' if any(q['status'] in ('pending','ready_semantic') and selection.active(q) and not selection.selected(q) for q in w['requests']) else 'compile' if w.get('request') else None
    if w.get('adaptive_version'):
        result['innovation_timing']=w['innovation_timing']
        result['held']=sum(q['status']=='held' for q in w['requests'])
        result['expired_uninterpreted']=sum(q['status']=='expired_uninterpreted' for q in w['requests'])
    if 'development_cycle' in w:result['annual_review_required']=w['development_cycle']['require_review']
    if 'sf_enabled' in w:result['sf_enabled']=w['sf_enabled']
    if 'affect_contagion' in w:result['affect_contagion']=w['affect_contagion']
    if 'experiment_spec_hash' in w:result['experiment_spec_hash']=w['experiment_spec_hash']
    if (root/'plan.json').exists():
        result['plan']=json.loads((root/'plan.json').read_text())
    r=w['reports'][-1]
    result['report']={k:r[k] for k in ('period','year','season','adult_count','minor_count','median_sol','events','development_phase') if k in r}
    if full:
        result['request']=w.get('request')
        result['pending_requests']=[q for q in w['requests'] if q['status']=='pending']
        if w.get('adaptive_version'):
            import adaptive
            result['held_requests']=[dict(id=q['id'],actor=q['actor'],period=q['period'],deadline=q['deadline'],provisional=q.get('provisional'),snapshot=q['origin_snapshot']) for q in w['requests'] if q['status']=='held' and adaptive.is_origin(q)]
        if cycle.due(w):
            result['annual_review_packet']=w['development_cycle']['annual'][str(w['period'])]
    emit(result)

def clone_file(src,dst):
    """Use filesystem copy-on-write when supported, otherwise independent copy."""
    src,dst=Path(src),Path(dst)
    if dst.exists():raise FileExistsError(dst)
    try:
        import fcntl
        with src.open('rb') as source, dst.open('xb') as target:
            fcntl.ioctl(target.fileno(),0x40049409,source.fileno()) # Linux FICLONE
        shutil.copystat(src,dst)
        return str(dst)
    except ImportError:
        return shutil.copy2(src,dst)
    except OSError:
        # A failed reflink may have created an empty destination.
        return shutil.copy2(src,dst)

def fork(source,dest):
    if dest.exists():
        raise ValueError(f'--out must be a new directory: {dest}')
    if dest.is_relative_to(source) or source.is_relative_to(dest):
        raise ValueError('branch cannot be within its source or vice versa')
    marker=(source/'LATEST').read_text().strip()
    if not marker.startswith('season-') or Path(marker).name!=marker:
        raise ValueError('invalid save marker')
    dest.mkdir(parents=True)
    try:
        shutil.copytree(source/marker,dest/marker,copy_function=clone_file)
        if (source/'events.sqlite').exists():
            import event_archive
            event_archive.require_closed(source/'events.sqlite')
            clone_file(source/'events.sqlite',dest/'events.sqlite')
            event_archive.fork(source,dest)
        import chunk_storage
        if (source/'origins').is_dir():shutil.copytree(source/'origins',dest/'origins',copy_function=chunk_storage.link_immutable)
        chunk_storage.fork_chunks(source,dest,marker)
        if source==save_dir('year0'):
            (dest/'evolution_rules').mkdir()
            readme=BASE/'evolution_rules'/'README.md'
            if readme.exists():shutil.copy2(readme,dest/'evolution_rules'/'README.md')
        else:
            shutil.copytree(rules_dir(source),dest/'evolution_rules',
                            ignore=shutil.ignore_patterns('__pycache__'),copy_function=clone_file)
        # Not-yet-absorbed failed-batch residuals live in a run-root
        # sidecar, not in the checkpoint tree; a branch that does not
        # carry it observes different residuals from its source after
        # the next read absorbs the file (review3 G3 #106).
        import residuals
        if residuals.failed_path(source).exists():
            clone_file(residuals.failed_path(source),residuals.failed_path(dest))
        # LATEST is published last (review3 G3 #108): until this copy
        # the destination has no marker, so a fork still being built --
        # or interrupted mid-build -- is never mistaken for a valid
        # checkpoint by a reader.
        shutil.copy2(source/'LATEST',dest/'LATEST')
    except BaseException as exc:
        # A failed fork must not leave a partial destination behind:
        # it would look like a completed branch, and the existence
        # check above would refuse to ever recreate it. dest was
        # created by this call, so removing it wholesale is safe
        # (shared chunk files are links; removing dest's entries does
        # not touch the source). A cleanup failure is itself reported
        # (review3 G3 #107): silently leaving a partial destination
        # behind is exactly the failure this block exists to prevent.
        try:
            shutil.rmtree(dest)
        except OSError as cleanup_error:
            raise RuntimeError(
                f'fork failed and the partial destination {dest} could '
                f'not be removed: {cleanup_error}') from exc
        if dest.exists():
            raise RuntimeError(
                f'fork failed and the partial destination {dest} could '
                'not be removed') from exc
        raise

def build_plan(args, period):
    if args.schedule:
        if args.years is not None or args.seasons is not None or args.phase!='keep':
            raise ValueError('schedule cannot be combined with years, seasons or phase')
        if period%4:
            raise ValueError('schedule starts at a year boundary')
        segments=[]
        end=period
        for token in args.schedule.split(','):
            phase,sep,years=token.partition(':')
            if phase not in ('on','off') or not sep or not years.isdecimal() or int(years)<=0:
                raise ValueError('schedule must be e.g. on:3,off:4,on:3')
            end+=int(years)*4
            segments.append(dict(end=end,phase=phase))
    else:
        n=args.seasons if args.seasons is not None else (args.years if args.years is not None else 1)*4
        if n<=0:raise ValueError('duration must be positive')
        segments=[dict(end=period+n,phase=args.phase)]
    plan=dict(start=period,target=segments[-1]['end'],segments=segments)
    if getattr(args,'checkpoint_each_year',False):plan['checkpoint_each_year']=True
    return plan

def llm_config(args):
    """Resolve the opt-in local-LLM propose configuration, failing fast.

    Returns None unless --llm-propose was given; a missing model or
    llama-server binary is an error before any season advances.
    """
    if not getattr(args,'llm_propose',False):
        if getattr(args,'llm_model',None) or getattr(args,'llm_server',None) or getattr(args,'llm_source',None):
            raise ValueError('--llm-model/--llm-server/--llm-source require --llm-propose')
        return None
    import local_llm
    cfg=local_llm.resolve_config(args.llm_model,args.llm_server,getattr(args,'llm_source',None))
    local_llm.check_available(cfg)
    return cfg

def experiment_spec_config(args):
    """Resolve a verified experiment spec before creating a branch."""
    path=getattr(args,'experiment_spec',None)
    if not path:
        return None
    import experiment_spec
    if experiment_spec.verify(path) is not True:
        raise ValueError(f'experiment spec is invalid, tampered with, or unreadable: {path}')
    return experiment_spec.spec_hash(experiment_spec.load(path))

def advance(root,w,p,plan,llm=None):
    import play, development_cycle as cycle
    import gate_log
    import history_base, extinction, history_loss
    gate_log.record_plan(root,plan)
    target=plan['target']
    t=time.monotonic()
    import engine,event_journal
    while w['period']<target and not gate(w):
        last_saved=w['period']
        season_events=[]
        with event_journal.Capture(root,w,engine) as journal:
            while w['period']<target and not gate(w):
                segment=next(x for x in plan['segments'] if w['period']<x['end'])
                phase=segment['phase']
                if phase!='keep' and w['development_cycle']['phase']!=phase:
                    if w['period']%4:raise ValueError('phase changes require year boundary')
                    w['development_cycle']['phase']=phase
                    if phase=='alternating':
                        w['development_cycle']['origin']=w['period']
                p=play.advance(w,p,origin_root=root)
                # The season report is final as advance() returns it: it
                # describes the world at the end of the season, before
                # the record layer's history processing below runs.
                # That processing rewrites recorded history afterwards;
                # the report is not revised for it. The notification is
                # therefore built from the report here, but it is only
                # emitted after play.commit() below has persisted this
                # batch of seasons: if the history processing or the
                # commit fails, no notification for an unpersisted
                # season may already have gone out.
                r=w['reports'][-1]
                season_events.append(dict(event='season',period=w['period'],phase=r.get('development_phase'),
                          adults=r['adult_count'],minors=r['minor_count'],
                          median_sol=r['median_sol'],events=r['events'],
                          mining=r.get('mining_program',{}),pending=sum(q['status']=='pending' for q in w['requests'])))
                if history_base.enabled(w):
                    extinction.sweep(w)
                    history_loss.apply(w)
                    history_loss.reactivate(w)
                    import world_records
                    world_records.apply(w)
                if plan.get('checkpoint_each_year') and w['period']%4==0:break
            if w['period']!=last_saved:
                play.commit(root,w,p,journal)
                for season_event in season_events:emit(season_event)
                if plan.get('checkpoint_each_year'):
                    emit(dict(event='checkpoint',period=w['period'],marker=(root/'LATEST').read_text().strip()))
    if llm is not None and gate(w)=='creation':
        import local_llm
        outcome=local_llm.auto_propose(root,w,p,llm)
        if outcome is not None:
            for row in outcome['stats']:
                emit(dict(event='llm_propose',request=row['id'],seconds=row['seconds'],fallback=row['fallback'],
                          attempts=row.get('attempts'),usage=row.get('usage')))
            emit(dict(event='llm_propose_done',model=outcome['model'],requests=len(outcome['stats']),
                      seconds=round(sum(r['seconds'] for r in outcome['stats']),3),
                      fallbacks=sum(r['fallback'] for r in outcome['stats']),
                      selected=outcome['result']['selected']))
    status(root,w)
    emit(dict(event='stop',gate=gate(w) or 'complete',period=w['period'],
              target=target,seconds=round(time.monotonic()-t,3)))
    return p

# --- CLI command table (command-table refactor, 2026-12-17) -------------
# Each subcommand lives in its own cli_commands module with
# register(sub)/run(args); this explicit table is the only place that
# lists them (no auto-discovery), and its order is the --help order.
import cli_commands.refinement
import cli_commands.status
import cli_commands.compact
import cli_commands.dedup
import cli_commands.compact_events
import cli_commands.optimize_events
import cli_commands.archive_events
import cli_commands.verify_events
import cli_commands.export_events
import cli_commands.index_events
import cli_commands.seal_experiment
import cli_commands.verify_experiment
import cli_commands.advance
import cli_commands.material_detail
import cli_commands.cohort_detail
import cli_commands.cohort_migration
import cli_commands.conditional_detail
import cli_commands.opaque_lineage
import cli_commands.opportunity_detail
import cli_commands.interpret
import cli_commands.escalate
import cli_commands.audit_origins
import cli_commands.origin
import cli_commands.events
import cli_commands.phenomena
import cli_commands.life
import cli_commands.replay_gates
import cli_commands.session
import cli_commands.resume
import cli_commands.batch_propose
import cli_commands.batch_answer
import cli_commands.generalize
import cli_commands.answer
import cli_commands.implement
import cli_commands.review
import cli_commands.pack
import cli_commands.emotions

COMMANDS=[
    ('refinement',cli_commands.refinement),
    ('status',cli_commands.status),
    ('compact',cli_commands.compact),
    ('dedup',cli_commands.dedup),
    ('compact-events',cli_commands.compact_events),
    ('optimize-events',cli_commands.optimize_events),
    ('archive-events',cli_commands.archive_events),
    ('verify-events',cli_commands.verify_events),
    ('export-events',cli_commands.export_events),
    ('index-events',cli_commands.index_events),
    ('seal-experiment',cli_commands.seal_experiment),
    ('verify-experiment',cli_commands.verify_experiment),
    ('advance',cli_commands.advance),
    ('material-detail',cli_commands.material_detail),
    ('cohort-detail',cli_commands.cohort_detail),
    ('cohort-migration',cli_commands.cohort_migration),
    ('conditional-detail',cli_commands.conditional_detail),
    ('opaque-lineage',cli_commands.opaque_lineage),
    ('opportunity-detail',cli_commands.opportunity_detail),
    ('interpret',cli_commands.interpret),
    ('escalate',cli_commands.escalate),
    ('audit-origins',cli_commands.audit_origins),
    ('origin',cli_commands.origin),
    ('events',cli_commands.events),
    ('phenomena',cli_commands.phenomena),
    ('life',cli_commands.life),
    ('replay-gates',cli_commands.replay_gates),
    ('session',cli_commands.session),
    ('resume',cli_commands.resume),
    ('batch-propose',cli_commands.batch_propose),
    ('batch-answer',cli_commands.batch_answer),
    ('generalize',cli_commands.generalize),
    ('answer',cli_commands.answer),
    ('implement',cli_commands.implement),
    ('review',cli_commands.review),
    ('pack',cli_commands.pack),
    ('emotions',cli_commands.emotions),
]
_RUNNERS={name:module.run for name,module in COMMANDS}

def build_parser():
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest='command',required=True)
    for _name,module in COMMANDS:
        module.register(sub)
    return ap

def main():
    # All relative paths are interpreted from the extracted project root.
    os.chdir(BASE)
    if not (BASE/'run'/'LATEST').exists() and (BASE/'history_parts').is_dir():
        import restore_history
        restore_history.restore()
    args=build_parser().parse_args()
    return _RUNNERS[args.command](args)

if __name__=='__main__':
    try:main()
    except (ValueError,FileNotFoundError) as exc:
        print(f'ERROR: {exc}',file=sys.stderr);sys.exit(2)
