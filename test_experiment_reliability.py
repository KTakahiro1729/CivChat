import contextlib
import copy
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import causal_rules as cr
import development_cycle as cycle
import engine
import event_identity
import event_journal
import evolution
import experiment_manifest as manifest
import phenomena
import play
import run
import sf_mode
import world_laws


class ExperimentReliability(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr,evolution,'ROOT',evolution.ROOT)

    def test_unrelated_event_does_not_shift_experienced_phenomenon(self):
        original=engine.init(42,44,'full')
        original.update(emergence_version=1,social_dynamics_version=1)
        event_identity.configure(original)
        a,b=copy.deepcopy(original),copy.deepcopy(original)
        engine.log(b,'audit_note')
        # Find an actual successful engine draw, not a forced acceptance.
        for _ in range(25):
            left=engine.log(a,'mining_upgrade',actor='01',axis='reach',level=1,success=True)
            right=engine.log(b,'mining_upgrade',actor='01',axis='reach',level=1,success=True)
            self.assertNotEqual(left['id'],right['id'])
            self.assertEqual(left['opportunity_key'],right['opportunity_key'])
        x=phenomena.state(a)['items'];y=phenomena.state(b)['items']
        self.assertTrue(x);self.assertEqual(set(x),set(y))
        self.assertEqual(len(set(e['opportunity_key'] for e in a['events'] if e['kind']=='mining_upgrade')),25)
        for fid in x:
            self.assertNotEqual(x[fid]['source'],y[fid]['source'])
            self.assertEqual({k:v for k,v in x[fid].items() if k!='source'},
                             {k:v for k,v in y[fid].items() if k!='source'})
        legacy=engine.init(42,44,'full')
        row=engine.log(legacy,'mining_upgrade',actor='01',axis='reach',level=1,success=True)
        self.assertNotIn('opportunity_key',row)

    def test_mortality_report_stream_not_record_id(self):
        a=engine.init(42,44,'full');event_identity.configure(a)
        world_laws.configure(a,'fixed:60','observed')
        a['neighbors']['01']=['02'];a['actors']['02']['location']=a['actors']['01']['location']
        a['ties']['03:02']={'trust':1.}
        b=copy.deepcopy(a);engine.log(b,'audit_note')
        for w in (a,b):
            event=engine.log(w,'death',actor='01',age=w['actors']['01']['age'])
            world_laws.observe_death(w,engine,'01',event)
        self.assertNotEqual(a['actors']['02']['mortality_observations'][0]['event'],b['actors']['02']['mortality_observations'][0]['event'])
        with patch.object(engine,'rng',wraps=engine.rng) as rng:
            world_laws.contact(a,engine,'02','03');key_a=rng.call_args.args[1]
            world_laws.contact(b,engine,'02','03');key_b=rng.call_args.args[1]
        self.assertEqual(key_a,key_b)

    def test_physical_artifact_dependency_not_knowledge_or_installation(self):
        w=engine.init(42,44,'full');engine.begin(w);w['artifact_dependency_version']=1
        parent='1:01';child='1:02';w['innovations']=[{'id':parent,'status':'implemented'}]
        spec={'schema':2,'requires':[parent],'rules':[{'id':'child','selector':'origin','conditions':[{'field':'artifact:'+parent,'op':'>=','value':1}], 'effects':[{'op':'adjust_preference','field':'learn','value':.1}], 'outcome':{'effect':0,'minimum':.001}}]}
        self.assertTrue(cr.validate(spec))
        bad=copy.deepcopy(spec);bad['requires']=[]
        with self.assertRaises(ValueError):cr.validate(bad)
        producer={'id':parent,'actor':'01','period':w['period']}
        n=cr.effect(w,producer,{}, {},engine,'01',None,{'op':'produce','kind':'teaching_material','topic':'test','units':1,'price':0})
        self.assertEqual(n,1);oid=w['actors']['01']['known_objects'][-1]
        self.assertEqual(w['objects'][oid]['produced_by'],parent)
        self.assertEqual([e for e in w['events'] if e['kind']=='create_object'][-1]['innovation'],parent)
        rec={'id':child,'actor':'02','period':w['period']};state={}
        w['actors']['02']['known_objects'].append(oid)
        cr.run(w,None,rec,state,engine,spec)
        self.assertEqual(state['outcomes']['child']['artifact_blocked'],1)
        self.assertEqual(state['outcomes']['child']['attempts'],0)
        self.assertTrue(engine.sell(w,'01','02',engine.rng(w,'sale-test'),only=[oid]))
        cr.run(w,None,rec,state,engine,spec)
        self.assertEqual(state['outcomes']['child']['attempts'],1)
        self.assertEqual([e for e in w['events'] if e['kind']=='causal_outcome'][-1]['dependency_artifacts'],{parent:[oid]})
        self.assertEqual(cr.read(w,rec,state,{},engine,'01','artifact:'+parent),0)

    def test_credit_exposure_counts(self):
        from test_world_laws import subjects,API
        w=subjects();world_laws.configure(w,'fixed:60','public',True);w['draw']=0.
        self.assertTrue(world_laws.credit_allows(w,API,'a','b',1,'cash_loan'))
        self.assertFalse(world_laws.credit_allows(w,API,'a','b',5,'cash_loan'))
        self.assertEqual(w['credit_horizon_counts']['cash_loan'],dict(eligible=2,nonperson=0,unknown=0,within=1,beyond=1,refused=1))

    def initial(self,root):
        root.mkdir();(root/'evolution_rules').mkdir()
        evolution.ROOT=root/'evolution_rules'
        w=engine.init(42,44,'full')
        w.update(request=None,choices=[],reports=[],responses=[],runner='CivChatLive1',social_dynamics_version=1,reform_version=1,metrics={})
        cycle.configure(w,'off',require_review=False);sf_mode.configure(w,False)
        p=play.advance(w,None,origin_root=root)
        with event_journal.Capture(root,w,engine) as journal:play.commit(root,w,p,journal)
        return w,p

    def test_manifest_roundtrip_exact_and_corruption(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';self.initial(root)
            (root/'gate_inputs').mkdir();(root/'gate_inputs'/'candidates.json').write_text('{}')
            data=manifest.seal(root,code_revision='test')
            dest=Path(d)/'restore';dest.mkdir()
            for f in [*data['files'],manifest.NAME]:
                target=dest/f;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(root/f,target)
            (dest/'evolution_rules').mkdir(exist_ok=True)
            self.assertEqual(manifest.verify(dest),data)
            (dest/'gate_inputs'/'candidates.json').write_text('{ }')
            with self.assertRaisesRegex(ValueError,'manifest mismatch'):manifest.verify(dest)
            (dest/'gate_inputs'/'candidates.json').write_text('{}')
            (dest/'events.sqlite-journal').touch()
            with self.assertRaisesRegex(ValueError,'not idle'):manifest.verify(dest)

    def test_seal_covers_gate_log_and_residual_sidecar(self):
        # #19/#24: both run-root sidecars carry non-recomputable inputs
        # and are part of the seal; #20/#21: the record states the
        # code-revision basis and the journal coverage actually checked.
        import gate_log, residuals
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';self.initial(root)
            gate_log.append(root,'review',1,{'period':1},{'period':1})
            (root/residuals.FAILED_BATCH_FILE).write_text('{"x":1}\n')
            data=manifest.seal(root,code_revision='test')
            self.assertIn(gate_log.NAME,data['files'])
            self.assertIn(residuals.FAILED_BATCH_FILE,data['files'])
            self.assertIn('not verified',data['code_revision_basis'])
            self.assertEqual(data['journal']['status'],'verified')
            self.assertTrue(data['journal']['sequence_checked'])
            self.assertEqual(manifest.verify(root),data)
            with (root/gate_log.NAME).open('a') as f:f.write('{}\n')
            with self.assertRaisesRegex(ValueError,'manifest mismatch'):manifest.verify(root)

    def test_seal_refuses_a_run_whose_journal_is_missing(self):
        # #110: a checkpoint that records events cannot be sealed as
        # "no journal ever existed" when events.sqlite is gone.
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';w,p=self.initial(root)
            self.assertGreater(w['event_seq'],0)
            (root/'events.sqlite').unlink()
            with self.assertRaisesRegex(ValueError,'lost'):
                manifest.seal(root,code_revision='test')

    def test_derived_code_revision_is_checked_on_verify(self):
        # #109: with no caller-declared revision, seal derives the
        # working tree's revision and verify refuses a different one.
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';self.initial(root)
            with patch.object(manifest,'current_code_revision',
                              return_value='a'*40):
                data=manifest.seal(root)
            self.assertEqual(data['code_revision'],'a'*40)
            self.assertTrue(data['code_revision_basis'].startswith('derived'))
            with patch.object(manifest,'current_code_revision',
                              return_value='a'*40):
                self.assertEqual(manifest.verify(root),data)
            with patch.object(manifest,'current_code_revision',
                              return_value='b'*40):
                with self.assertRaisesRegex(ValueError,'code revision mismatch'):
                    manifest.verify(root)

    def test_residual_sidecar_tampering_breaks_the_seal(self):
        # #112: the seal's coverage of the residual sidecar is checked
        # by tampering with (and removing) the sidecar itself, not
        # only by listing it among the sealed files.
        import residuals
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';self.initial(root)
            entry=residuals.new_entry({'period':0,'seed':42},site='creation_gate',
                kind='validation_failed',ref={},reason='invalid answer row',
                payload={'answer':{}})
            residuals.record_failed_batch(root,[entry])
            data=manifest.seal(root,code_revision='test')
            self.assertEqual(manifest.verify(root),data)
            path=root/residuals.FAILED_BATCH_FILE
            original=path.read_bytes()
            path.write_bytes(original+b'{"tampered":1}\n')
            with self.assertRaisesRegex(ValueError,'manifest mismatch'):
                manifest.verify(root)
            path.write_bytes(original)
            self.assertEqual(manifest.verify(root),data)
            path.unlink()
            with self.assertRaisesRegex(ValueError,'manifest mismatch'):
                manifest.verify(root)

    def test_fork_destination_loads_and_advances(self):
        # #111: a fork is only a branch if its destination can
        # actually be loaded and advanced, not merely if its marker
        # and folders exist.
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';w,p=self.initial(root)
            dest=Path(d)/'branch';run.fork(root,dest)
            v,q=run.load(dest)
            self.assertEqual(v['period'],w['period'])
            with event_journal.Capture(dest,v,engine) as journal:
                q=play.advance(v,q,origin_root=dest)
                play.commit(dest,v,q,journal)
            self.assertEqual(v['period'],w['period']+1)

    def test_journal_check_distinguishes_absent_from_lost(self):
        # #21: no journal and no archive marker = absent (recorded);
        # marker present without the journal = lost (refused).
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);name='season-000000-aaaa'
            self.assertEqual(manifest.journal_check(root,name,0)['status'],'absent')
            with self.assertRaisesRegex(ValueError,'lost'):
                manifest.journal_check(root,name,0,world={'event_archive':{'first_id':1}})

    def test_failed_batch_sidecar_is_sealed(self):
        # B7: the residual sidecar is absorbed into residual_log on read
        # and read back by observation, so it must be part of the seal.
        import residuals
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';self.initial(root)
            entry=residuals.new_entry({'period':0,'seed':42},site='creation_gate',
                kind='validation_failed',ref={},reason='invalid answer row',
                payload={'answer':{}})
            residuals.record_failed_batch(root,[entry])
            data=manifest.seal(root,code_revision='test')
            self.assertIn(residuals.FAILED_BATCH_FILE,data['files'])
            self.assertEqual(manifest.verify(root),data)

    def test_archived_history_is_sealed_and_resumable(self):
        import event_archive
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';w,p=self.initial(root)
            with event_journal.Capture(root,w,engine) as journal:
                p=play.advance(w,p,origin_root=root)
                play.commit(root,w,p,journal)
            old=event_archive.logical_digest(root)
            self.assertGreater(event_archive.archive(root,keep_segments=0)['events'],0)
            self.assertEqual(event_archive.logical_digest(root),old)
            data=manifest.seal(root,code_revision='test')
            blocks=event_archive.files(root)
            self.assertTrue(blocks)
            self.assertTrue(all(str(f.relative_to(root)) in data['files'] for f in blocks))
            self.assertEqual(manifest.verify(root),data)
            dest=Path(d)/'fork';run.fork(root,dest)
            self.assertEqual(event_archive.logical_digest(dest),old)
            v,q=run.load(dest)
            with event_journal.Capture(dest,v,engine) as journal:
                q=play.advance(v,q,origin_root=dest)
                play.commit(dest,v,q,journal)
            self.assertGreater(event_archive.verify(dest)['events'],old[0])
            manifest.seal(dest,code_revision='test')
            self.assertEqual(manifest.verify(dest)['period'],v['period'])

    def test_interrupted_marker_publication_keeps_prior_checkpoint(self):
        import chunk_storage
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';w,p=self.initial(root)
            marker=(root/'LATEST').read_bytes();seq=w['event_seq']
            real_atomic=chunk_storage.atomic
            def interrupted(path,data,**kw):
                if path.name=='LATEST':raise OSError('simulated interruption')
                return real_atomic(path,data,**kw)
            with patch.object(chunk_storage,'atomic',side_effect=interrupted):
                with self.assertRaises(OSError):
                    with event_journal.Capture(root,w,engine) as journal:
                        p=play.advance(w,p,origin_root=root)
                        play.commit(root,w,p,journal)
            self.assertEqual((root/'LATEST').read_bytes(),marker)
            restored,_=run.load(root)
            self.assertEqual((restored['period'],restored['event_seq']),(1,seq))
            manifest.seal(root,code_revision='test')

    def test_yearly_commits_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';w,p=self.initial(root)
            control=Path(d)/'control';run.fork(root,control)
            plan={'start':1,'target':8,'segments':[{'end':8,'phase':'keep'}],'checkpoint_each_year':True}
            with contextlib.redirect_stdout(io.StringIO()) as out:run.advance(root,w,p,plan)
            marks=[x for line in out.getvalue().splitlines() if (x:=json.loads(line)).get('event')=='checkpoint']
            self.assertEqual([x['period'] for x in marks],[4,8])
            recovered,_=run.load(root);self.assertEqual(recovered['period'],8)
            self.assertEqual(recovered['event_seq'],w['event_seq'])
            v,q=run.load(control)
            with contextlib.redirect_stdout(io.StringIO()):
                run.advance(control,v,q,dict(start=1,target=4,segments=[dict(end=4,phase='keep')]))
                v,q=run.load(control)
                run.advance(control,v,q,dict(start=4,target=8,segments=[dict(end=8,phase='keep')]))
            other,_=run.load(control)
            self.assertEqual(recovered,other)


if __name__=='__main__':unittest.main()
