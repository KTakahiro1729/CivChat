"""run.py subcommand `advance`: parser registration and execution.

Split out of run.py main() (command-table refactor, 2026-12-17).
The body is the original code, unchanged; run.py module helpers are
reached through a deferred `import run` so importing this module has
no side effects.
"""
import json
import sys


def register(sub):
    import flag_declarations
    a=sub.add_parser('advance')
    flag_declarations.register_arguments(a)


def run(args):
    import run
    import flag_declarations
    isolated=flag_declarations.isolated_names(args)
    if isolated and not args.experimental:
        raise ValueError('isolated experimental features require --experimental: '+' '.join(isolated)+' (opt-in inventory 2026-12-16; behaviour with --experimental is unchanged)')
    for _opt,_dep in flag_declarations.dependency_violations(args):raise ValueError(f'{_opt} requires {_dep}')
    if args.material_scenario and not args.material_economy:raise ValueError('--material-scenario requires --material-economy')
    if args.precedent and not args.history_records:raise ValueError('--precedent requires --history-records (precedent is read from the recorded institution archives)')
    if args.learning_teaching and not args.learning:raise ValueError('--learning-teaching requires --learning (teaching transmits the learning foundation hypotheses)')
    if args.learning_teach_trust_coef is not None and not args.learning_teaching:raise ValueError('--learning-teach-trust-coef requires --learning-teaching')
    if args.learning_teach_trust_coef is not None and args.learning_teach_trust_coef<0:raise ValueError('--learning-teach-trust-coef must be >= 0')
    if args.history_loss and not args.history_records:raise ValueError('--history-loss requires --history-records (loss applies to the recorded extinction log)')
    if (args.history_archive_capacity is not None or args.history_reactivation_scale is not None or args.history_reactivation_flat_rate is not None) and not args.history_loss:raise ValueError('--history-archive-capacity and the --history-reactivation-* settings require --history-loss')
    if args.history_archive_capacity is not None and args.history_archive_capacity<0:raise ValueError('--history-archive-capacity must be >= 0')
    if args.history_reactivation_scale is not None and args.history_reactivation_scale<=0:raise ValueError('--history-reactivation-scale must be > 0')
    if args.history_reactivation_flat_rate is not None and not 0<=args.history_reactivation_flat_rate<=1:raise ValueError('--history-reactivation-flat-rate must be within [0, 1]')
    if args.world_records and not (args.history_records and args.econ_records):raise ValueError('--world-records requires --history-records and --econ-records (world dictionaries live in the recorded archives and compress the recorded obligations)')
    if args.media and not args.stances:raise ValueError('--media requires --stances (media are designated through the ADOPT_STANCE instrument)')
    if args.stance_proposals and not args.stances:raise ValueError('--stance-proposals requires --stances (adoption proposals use the ADOPT_STANCE instrument)')
    if (args.migration_rate_bps is not None or args.migration_closures or args.migration_sizing) and not args.cohort_migration:raise ValueError('migration settings require --cohort-migration')
    if args.cohort_allocation and not args.demographic_cohorts:raise ValueError('--cohort-allocation requires --demographic-cohorts')
    if args.observe_count is not None and args.observe_count<0:raise ValueError('observer count must be nonnegative')
    if args.start=='year0' and (args.run or not args.out):
        raise ValueError('year0 needs new --out, not --run')
    if args.start=='year0' and not args.legacy_run:
        # new-world defaults (docs/decisions/new-world-run-defaults.md); saves carry their own markers
        args.stable_event_identity=args.artifact_dependencies=args.checkpoint_each_year=args.universal_travel=True
        args.interaction_metrics=True
        if args.warmup is None and args.mortality_law is None:args.warmup=10
    args.warmup=args.warmup or 0
    root=run.absolute(args.run) if args.run else run.save_dir(args.start)
    if root==run.save_dir('year0') and not args.out:
        raise ValueError('initial checkpoint is read-only; use --out')
    if (args.structural_evolution or args.interaction_metrics or args.relational_emergence) and not args.out:raise ValueError('structural evolution/metrics require independent --out')
    if (args.prepare_only or args.annual_review is not None or args.sf_off or args.learning or args.learning_teaching or args.learning_teach_trust_coef is not None or args.history_records or args.econ_records or args.axiom_records or args.precedent or args.governance_boundary or args.background_terms or args.history_loss or args.history_archive_capacity is not None or args.history_reactivation_scale is not None or args.history_reactivation_flat_rate is not None or args.norm_claims or args.world_records or args.stances or args.lifecourse or args.media or args.institution_slots or args.separation_window is not None or args.affect_contagion is not None or args.stable_event_identity or args.universal_travel or args.artifact_dependencies or args.political_history or args.diplomatic_negotiation or args.demographic_cohorts or args.material_economy or args.cohort_migration or args.conditional_history or args.causal_opportunities or args.opaque_dynamics or args.observe_count is not None or args.observe_log is not None or args.ordinary_credit_term is not None or args.background_strength is not None or args.q6_bothstop or args.q6_internal or args.q6_noprof or args.q6_notrade or args.supply_principle is not None or args.emotion_evolution or args.emotion_copy_error is not None or args.emotion_transmission is not None or args.emotion_hybrid is not None or args.emotion_competition is not None or args.emotion_shuffle or args.emotion_m1_readout or args.emotion_m2_readout or args.emotion_category_competition or args.dissonance or args.constraint_tools or args.stance_proposals or args.prices or args.institution_links or args.procedure_versions or args.procedure_archive_capacity is not None or args.execution_gas or args.execution_gas_influence is not None or args.cognitive_interface or args.rule_experience or args.rule_outcome_feedback) and not args.out:
        raise ValueError('preparation and experiment settings require independent --out')
    if args.mortality_law is not None:
        import world_laws
        world_laws.parse(args.mortality_law)
        if not args.out:raise ValueError('mortality law requires independent --out')
        if args.warmup:raise ValueError('law experiments and warmup must be separate branches')
    elif args.law_knowledge or args.law_credit_response:raise ValueError('law options require --mortality-law')
    source_year0=root==run.save_dir('year0')
    selection_explicit=args.innovation_randomness is not None or bool(args.innovation_stream)
    if (selection_explicit or args.affective_culture) and not args.out:
        raise ValueError('innovation selection changes require independent --out')
    salts={}
    for token in args.innovation_stream:
        name,sep,value=token.partition('=')
        if name not in ('opportunity','materials','selection') or not sep or name in salts:
            raise ValueError('innovation stream requires unique opportunity|materials|selection=INT')
        salts[name]=int(value)
    if args.functional_culture and not args.out:raise ValueError('functional culture requires independent --out')
    llm=run.llm_config(args)
    spec_hash_value=run.experiment_spec_config(args)
    if args.out:
        # Initial-condition (year-zero-only) flags are validated
        # against the source world before the branch is created,
        # so a failed check leaves no branch behind (review 75).
        _src_w,_src_p=run.load(root)
        if flag_declarations.year_zero_names(args) and _src_w['period']!=0:
            _yz=flag_declarations.year_zero_options()
            raise ValueError(', '.join(_yz[:-1])+' and '+_yz[-1]+' require year zero')
        dest=run.absolute(args.out);run.fork(root,dest);root=dest
    w,p=run.load(root)
    if flag_declarations.year_zero_names(args) and w['period']!=0:
        _yz=flag_declarations.year_zero_options()
        raise ValueError(', '.join(_yz[:-1])+' and '+_yz[-1]+' require year zero')
    if args.annual_review is not None and w['period']%4:
        raise ValueError('--annual-review changes require a year boundary')
    if spec_hash_value is not None:
        if 'experiment_spec_hash' not in w:
            import event_journal,engine,play
            w['experiment_spec_hash']=spec_hash_value
            with event_journal.Capture(root,w,engine) as journal:
                play.commit(root,w,p,journal)
        elif w['experiment_spec_hash']!=spec_hash_value:
            raise ValueError('experiment spec hash differs from the spec already recorded for this run')
    # v6.0 is the only current version: every new year0 branch activates it
    # unconditionally, and existing branches are never upgraded in place.
    if args.timing and not source_year0:raise ValueError('--timing only at v6 branch creation')
    if args.mechanisms and not source_year0:raise ValueError('--mechanisms requires new cumulative year0 world')
    default_selection=source_year0
    if source_year0:
        if run.gate(w):raise ValueError('resolve existing gates before creating a branch')
        changed=False
        if source_year0 and w['period']==0 and 'init_v2' not in w and not args.legacy_run:
            w['init_v2']=1;changed=True
        if source_year0 and w['period']==0 and 'pop_tracked' not in w and not args.legacy_run:
            w['pop_tracked']=1;changed=True
        if source_year0 and w['period']==0 and 'food_pressure' not in w and not args.legacy_run:
            w['food_pressure']=1;changed=True
        if source_year0 and w['period']==0 and 'minor_mortality' not in w and not args.legacy_run:
            w['minor_mortality']=1;changed=True
        if source_year0 and w['period']==0 and 'naming_rules' not in w and not args.legacy_run:
            w['naming_rules']=1;changed=True
        if not w.get('social_dynamics_version'):
            w['social_dynamics_version']=1;changed=True
        if w.get('adaptive_version'):raise ValueError('v6 already active')
        if w['period']%4:raise ValueError('v6 activation requires a year boundary')
        import adaptive
        adaptive.configure(w,args.timing or 'adaptive');changed=True
        import emergence
        emergence.configure(w,emergence.catalog_for(args.mechanisms,run.BASE))
        if not args.legacy_run:w['no_adult_replenish']=1
        if args.affective_culture:
            import affective_culture
            affective_culture.configure(w)
        if default_selection:
            import innovation_selection as selection
            selection.configure(w,args.innovation_randomness if args.innovation_randomness is not None else 30,salts)
        if changed:
            import event_journal,engine,play
            with event_journal.Capture(root,w,engine) as journal:
                play.commit(root,w,p,journal)

    if args.mortality_law is not None:
        if run.gate(w) or any(q['status']=='held' for q in w['requests']):raise ValueError('resolve held requests before changing natural law')
        import world_laws,event_journal,engine,play
        cfg=world_laws.configure(w,args.mortality_law,args.law_knowledge or 'public',args.law_credit_response)
        with event_journal.Capture(root,w,engine) as journal:
            engine.log(w,'world_law_configured',_period=w['period'],configuration=cfg)
            play.commit(root,w,p,journal)

    if args.structural_evolution or args.interaction_metrics or args.relational_emergence:
        if run.gate(w):raise ValueError('resolve existing gates before upgrading')
        import structural_evolution,event_journal,engine,play
        if args.structural_evolution:structural_evolution.configure(w)
        if args.interaction_metrics:structural_evolution.configure_metrics(w)
        if args.relational_emergence:
            import relational_emergence
            relational_emergence.configure(w)
        with event_journal.Capture(root,w,engine) as journal:play.commit(root,w,p,journal)
    if (selection_explicit and not default_selection) or (args.affective_culture and not w.get('affective_culture')):
        import innovation_selection as selection,event_journal,engine,play
        if run.gate(w) or any(q['status']=='held' for q in w['requests']):
            raise ValueError('configure innovation selection between creation gates (no held requests)')
        previous=w.get('innovation_selection',{})
        if selection_explicit:
            selection.configure(w, args.innovation_randomness if args.innovation_randomness is not None else previous.get('randomness',30),
                                previous.get('salts',{})|salts)
        if args.affective_culture:
            import affective_culture
            affective_culture.configure(w)
        with event_journal.Capture(root,w,engine) as journal:
            play.commit(root,w,p,journal)

    if args.functional_culture:
        if run.gate(w) or any(q['status']=='held' for q in w['requests']):raise ValueError('resolve held creation requests before enabling functional culture')
        import functional_culture,event_journal,engine,play
        functional_culture.configure(w)
        with event_journal.Capture(root,w,engine) as journal:play.commit(root,w,p,journal)

    # N3 generalized econ substrate graduated (plan A, 2026-12-20):
    # --econ-base is removed; every new year-zero branch carries the
    # substrate unconditionally (background settlements go through it).
    # Existing branches are never upgraded in place. The trigger
    # is the world's period, not the directory it came from
    # (review 74): a period-0 world copied out of the standard
    # year0 directory and branched via --run/--out also carries
    # the substrate.
    if w['period']==0 and (source_year0 or args.out or args.run):
        import econ_base
        if not econ_base.enabled(w):
            import event_journal,engine,play
            econ_base.configure(w,True)
            with event_journal.Capture(root,w,engine) as journal:play.commit(root,w,p,journal)

    if args.annual_review is not None or args.sf_off or args.learning or args.learning_teaching or args.learning_teach_trust_coef is not None or args.history_records or args.econ_records or args.axiom_records or args.precedent or args.governance_boundary or args.background_terms or args.history_loss or args.history_archive_capacity is not None or args.history_reactivation_scale is not None or args.history_reactivation_flat_rate is not None or args.norm_claims or args.world_records or args.stances or args.lifecourse or args.media or args.institution_slots or args.separation_window is not None or args.affect_contagion is not None or args.stable_event_identity or args.universal_travel or args.artifact_dependencies or args.political_history or args.diplomatic_negotiation or args.demographic_cohorts or args.material_economy or args.cohort_migration or args.conditional_history or args.causal_opportunities or args.opaque_dynamics or args.observe_count is not None or args.observe_log is not None or args.ordinary_credit_term is not None or args.background_strength is not None or args.q6_bothstop or args.q6_internal or args.q6_noprof or args.q6_notrade or args.supply_principle is not None or args.emotion_evolution or args.emotion_copy_error is not None or args.emotion_transmission is not None or args.emotion_hybrid is not None or args.emotion_competition is not None or args.emotion_shuffle or args.emotion_m1_readout or args.emotion_m2_readout or args.emotion_category_competition or args.dissonance or args.constraint_tools or args.stance_proposals or args.prices or args.institution_links or args.procedure_versions or args.procedure_archive_capacity is not None or args.execution_gas or args.execution_gas_influence is not None or args.cognitive_interface or args.rule_experience or args.rule_outcome_feedback:
        import development_cycle as cycle,event_journal,engine,play
        if run.gate(w) not in (None,'annual_review'):
            raise ValueError('resolve existing creation and implementation gates before experiment settings')
        changed=False
        if args.political_history or args.diplomatic_negotiation:
            import political_history
            political_history.configure(w);changed=True
            if args.diplomatic_negotiation:
                import diplomacy
                diplomacy.configure(w)
        if args.demographic_cohorts:
            import demographic_cohorts
            demographic_cohorts.configure(w,args.cohort_allocation or demographic_cohorts.ALLOCATION);changed=True
        if args.cohort_migration:
            import cohort_migration as migration
            closures=json.loads(run.absolute(args.migration_closures).read_text()) if args.migration_closures else None
            migration.configure(w,args.migration_rate_bps if args.migration_rate_bps is not None else migration.DEFAULT_RATE,closures,args.migration_sizing or 'unbounded');changed=True
        if args.material_economy:
            import material_economy
            scenario=json.loads(run.absolute(args.material_scenario).read_text()) if args.material_scenario else None
            material_economy.configure(w,scenario);changed=True
        if args.conditional_history:
            import conditional_history
            conditional_history.configure(w);changed=True
        if args.causal_opportunities:
            import causal_opportunities
            causal_opportunities.configure(w);changed=True
        if args.opaque_dynamics:
            import opaque_dynamics
            opaque_dynamics.configure(w);changed=True
        if args.observe_count is not None or args.observe_log is not None:
            import observation
            observation.configure(w,args.observe_count,args.observe_log)
            observation.refresh(w,engine);changed=True
        if args.artifact_dependencies:
            w['artifact_dependency_version']=1;changed=True
        if args.universal_travel:
            w['universal_travel']=1;changed=True
        if args.stable_event_identity:
            import event_identity
            event_identity.configure(w);changed=True
        if args.ordinary_credit_term is not None:
            w['ordinary_credit_term']=args.ordinary_credit_term;changed=True
        if args.background_strength is not None:
            import background
            background.configure(w,args.background_strength);changed=True
        if args.q6_bothstop or args.q6_internal or args.q6_noprof or args.q6_notrade:
            import law_id
            law_id.configure(w,bothstop=args.q6_bothstop,internal=args.q6_internal,noprof=args.q6_noprof,notrade=args.q6_notrade);changed=True
            if args.q6_noprof:
                if w['period']!=0:raise ValueError('--q6-noprof is an initial condition and requires year zero')
                law_id.apply_exclusion(w,engine)
        if args.supply_principle is not None:
            import background
            background.configure_principle(w,args.supply_principle);changed=True
        if args.annual_review is not None:
            if 'development_cycle' not in w:cycle.configure(w,cycle.phase(w));changed=True
            required=args.annual_review=='on'
            if w['development_cycle']['require_review']!=required:
                w['development_cycle']['require_review']=required;changed=True
        if args.sf_off:
            import sf_mode
            sf_mode.configure(w,enabled=False);changed=True
        if args.learning:
            import learning
            learning.configure(w,True);changed=True
        if args.learning_teaching:
            import learning
            learning.configure_teaching(w,True,args.learning_teach_trust_coef);changed=True
        if args.history_records:
            import history_base
            history_base.configure(w,True);changed=True
        if args.econ_records:
            import econ_records
            econ_records.configure(w,True);changed=True
        if args.axiom_records:
            import axiom_records
            axiom_records.configure(w,True,started=False);changed=True
        if args.precedent:
            import precedent
            precedent.configure(w,True);changed=True
        if args.governance_boundary:
            import governance_boundary
            governance_boundary.configure(w,True);changed=True
        if args.background_terms:
            import background_terms
            background_terms.configure(w,True);changed=True
        if args.norm_claims:
            import norm_claims
            norm_claims.configure(w,True);changed=True
        if args.world_records:
            import world_records
            world_records.configure(w,True);changed=True
        if args.stances:
            import stances
            stances.configure(w,True);changed=True
        if args.stances or args.learning:
            import official_hypothesis
            if official_hypothesis.enabled(w):
                official_hypothesis.configure(w);changed=True
        if args.lifecourse:
            import lifecourse
            lifecourse.configure(w,True);changed=True
        if args.emotion_evolution:
            import emotion_evolution
            params={}
            if args.emotion_copy_error is not None:params['copy_error_rate']=args.emotion_copy_error
            if args.emotion_transmission is not None:params['transmission_rate']=args.emotion_transmission
            if args.emotion_hybrid is not None:params['hybrid_rate']=args.emotion_hybrid
            if args.emotion_competition is not None:params['competition_rate']=args.emotion_competition
            emotion_evolution.configure(w,True,transmission_shuffle=args.emotion_shuffle,m1_readout=args.emotion_m1_readout,m2_readout=args.emotion_m2_readout,category_competition=args.emotion_category_competition,**params);changed=True
        if args.media:
            import media
            media.configure(w,True);changed=True
        if args.dissonance:
            import dissonance
            dissonance.configure(w,True);changed=True
        if args.constraint_tools:
            import constraint_tools
            constraint_tools.configure(w,True);changed=True
        if args.stance_proposals:
            import stance_proposals
            stance_proposals.configure(w,True);changed=True
        if args.prices:
            import prices
            prices.configure(w,True);changed=True
        if args.institution_slots:
            import institution_slots
            institution_slots.configure(w,True);changed=True
        if args.institution_links:
            import institution_links
            institution_links.configure(w,True);changed=True
        if args.procedure_versions:
            import procedure_versions
            procedure_versions.configure(w,True,args.procedure_archive_capacity);changed=True
        if args.execution_gas:
            import execution_gas
            influence=args.execution_gas_influence if args.execution_gas_influence is not None else 0.0
            execution_gas.configure(w,True,influence);changed=True
        if args.cognitive_interface:
            import cognitive_interface
            cognitive_interface.configure(w,True);changed=True
        if args.rule_experience:
            import rule_experience
            rule_experience.configure(w,True);changed=True
        if args.rule_outcome_feedback:
            import rule_experience
            rule_experience.configure_feedback(w,True);changed=True
        if args.separation_window is not None:
            import separation
            separation.configure(w,*args.separation_window);changed=True
        if args.history_loss:
            import history_loss
            history_loss.configure(w,True);changed=True
            if args.history_archive_capacity is not None:
                history_loss.configure_capacity(w,args.history_archive_capacity)
            if args.history_reactivation_scale is not None or args.history_reactivation_flat_rate is not None:
                history_loss.configure_reactivation(w,args.history_reactivation_scale,args.history_reactivation_flat_rate)
        if args.affect_contagion is not None:
            import affect_contagion
            before=w.get('affect_contagion')
            affect_contagion.configure(w,args.affect_contagion)
            changed=changed or before!=w.get('affect_contagion')
        if changed:
            with event_journal.Capture(root,w,engine) as journal:play.commit(root,w,p,journal)

    if args.warmup:
        if not source_year0 or w['period']!=0 or w.get('warmup'):raise ValueError('--warmup only at a fresh year0 branch')
        if args.warmup<0:raise ValueError('warmup years must be positive')
        import warmup,event_journal,engine,play
        w1,p1=run.load(root);warmup.advance_copy(w1,p1,args.warmup)
        run.emit(dict(event='warmup',**warmup.graft(w,w1)));del w1
        with event_journal.Capture(root,w,engine) as journal:
            play.commit(root,w,p,journal)
    plan=run.build_plan(args,w['period'])
    if (root/'plan.json').exists():
        old=json.loads((root/'plan.json').read_text())
        if w['period']<old['target']:
            raise ValueError('unfinished plan; use resume')
    if args.prepare_only:
        # Preparation publishes the same phase that a subsequent advance would
        # set before its first season. No actor ages, events or RNG are advanced.
        phase=plan['segments'][0]['phase']
        if phase!='keep' and w['development_cycle']['phase']!=phase:
            import event_journal,engine,play
            w['development_cycle']['phase']=phase
            if phase=='alternating':w['development_cycle']['origin']=w['period']
            with event_journal.Capture(root,w,engine) as journal:play.commit(root,w,p,journal)
    import chunk_storage
    chunk_storage.atomic(root/'plan.json',json.dumps(plan,ensure_ascii=False,indent=2).encode())
    chunk_storage.sync_dir(root)
    if args.prepare_only:
        run.status(root,w)
        return run.emit(dict(event='stop',gate='prepared',period=w['period'],target=plan['target'],seconds=0.0))
    run.advance(root,w,p,plan,llm)
