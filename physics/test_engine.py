import json
import math
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path

from physics.engine import Branch, Condition, Device, Engine, ModelError, Record, Source, Target, work, parent_order

T=Target(60,"shop","plate")
U=Target(61,"market","ticket")
C=Condition(T)
D=Device("d","owner",("operator",),pre_fault=F(0),reader_fault=F(0),serious_fault=F(0))

def branch(i, text, weight=1, other=None, *, t=T, source_hour=55):
    s=Source("s-"+str(i),"creation",source_hour,text)
    sources={s.id:s}
    records={t:Record(text,s.id)}
    if other is not None:
        s2=Source("u-"+str(i),"experience",56,other)
        sources[s2.id]=s2
        records[U]=Record(other,s2.id)
    return Branch(str(i),F(weight),records,sources)

def engine(bs=None, devices=None, seed=42, cash=1000):
    return Engine(bs if bs is not None else [branch(i,str(i)) for i in range(4)],
                  devices if devices is not None else [D],{"owner":cash},seed)

def mine(e,c=C, d="d"):
    return e.observe(d,"operator","owner",c)

class PhysicsTests(unittest.TestCase):
    def test_compact_checkpoint(self):
        e=engine()
        mine(e)
        with tempfile.TemporaryDirectory() as tmp:
            e.export(tmp,compact=True)
            resumed=Engine.load(tmp)
            self.assertEqual(e.events,resumed.events)
            self.assertEqual(e._branches,resumed._branches)
            self.assertEqual(mine(e),mine(resumed))
            self.assertEqual(e.events,resumed.events)

    def test_export_checksums_detect_tampering(self):
        e=engine()
        mine(e)
        with tempfile.TemporaryDirectory() as tmp:
            e.export(tmp,compact=True)
            self.assertTrue((Path(tmp)/"physics_checksums.json").is_file())
            self.assertEqual(Engine.load(tmp).events,e.events)
            state=Path(tmp)/"physics_state.json"
            state.write_bytes(state.read_bytes()+b" ")
            with self.assertRaises(ModelError):
                Engine.load(tmp)

    def test_lazy_branch_events_and_legacy_resume(self):
        e=engine()
        self.assertIn("branch_refs", e.events._rows[0])
        before=e.events[0]
        t=Target(70,"shop","second mark")
        for _ in range(2):
            children={}
            for bid in sorted(e.active):
                b=e._branches[bid]
                sid="next"
                children[bid]=[Branch(bid+"n", F(1), {**b.records,t:Record("x",sid)},
                                      {**b.sources,sid:Source(sid,"experience",70,"x")})]
            e.transition(children,reason="test")
        self.assertEqual(e.events[0],before)
        self.assertEqual(e.events[-1]["children"][0]["records"][-1]["text"],"x")
        self.assertNotIn("children",e.events._rows[-1])
        with tempfile.TemporaryDirectory() as tmp:
            e.export(tmp,compact=True)
            resumed=Engine.load(tmp)
            self.assertEqual(e.events,resumed.events)
            self.assertIn("branch_refs",resumed.events._rows[-1])
            # Full legacy-format export keeps the expanded public audit log.
            e.export(tmp)
            legacy=Engine.load(tmp)
            self.assertEqual(e.events,legacy.events)
            self.assertEqual(mine(e),mine(legacy))
            self.assertEqual(e.events,legacy.events)

    def test_short_parent_suffix_preserves_draw_order(self):
        # Simulate the old ID generator and the new one with multiple active
        # parents and lexically nontrivial child labels. Compare physical
        # draws, not identity strings (which intentionally change).
        old=engine([branch("p10","same"),branch("p2","same")])
        new=engine([branch("p10","same"),branch("p2","same")])
        for step in range(8):
            t=Target(100+step,"shop",f"test{step}")
            for e,compact in ((old,False),(new,True)):
                ranks=parent_order(e.active)
                children={}
                for bid in sorted(e.active):
                    b=e._branches[bid]
                    children[bid]=[]
                    for label in ("2","10"):
                        sid=f"s:{step}:{label}"
                        prefix=f"TEST:{step}:{label}:"
                        child=prefix+(ranks[bid] if compact else bid)
                        children[bid].append(Branch(child,F(1,2),
                            {**b.records,t:Record(label,sid)},
                            {**b.sources,sid:Source(sid,"experience",t.hour,label)}))
                e.transition(children,reason="test")
            self.assertEqual(list(old.distribution(Condition(t)).items()),
                             list(new.distribution(Condition(t)).items()))
            old.advance(t.hour)
            new.advance(t.hour)
            self.assertEqual(old._actual,new._actual)
            self.assertEqual(old.rng["time"].getstate(),new.rng["time"].getstate())
            self.assertEqual(old.audit(),new.audit())
        self.assertLess(max(map(len,new._branches)),40)
        self.assertGreater(max(map(len,old._branches)),max(map(len,new._branches)))

    def test_invalid_compact_journal_reference(self):
        e=engine()
        with tempfile.TemporaryDirectory() as tmp:
            e.export(tmp,compact=True)
            path=Path(tmp,"physics.jsonl")
            row=json.loads(path.read_text())
            row["branch_refs"][0]="missing"
            path.write_text(json.dumps(row)+"\n")
            # Re-seal the edited file so load passes the checksum layer
            # (E-04) and reaches the branch-reference validation.
            import hashlib
            sums_path=Path(tmp,"physics_checksums.json")
            sums=json.loads(sums_path.read_text())
            sums["physics.jsonl"]=hashlib.sha256(path.read_bytes()).hexdigest()
            sums_path.write_text(json.dumps(sums,sort_keys=True)+"\n")
            with self.assertRaisesRegex(ModelError,"branch reference"):
                Engine.load(tmp)

    def test_four_equal_exact(self):
        e=engine()
        receipts=[mine(e) for _ in range(3)]
        self.assertEqual(len({r.text for r in receipts}),3)
        self.assertTrue(all(r.status=="observed" for r in receipts))
        self.assertEqual(e.cash["owner"],976)
        self.assertEqual(len(e.active),1)
        self.assertEqual(len(e.removed),3)
        self.assertEqual(e.audit()["weights_sum"],"1")
        actual=[a["work_over_K"] for a in e.events if a["kind"]=="observation"]
        for a,x in zip(actual,[math.log(4/3),math.log(3/2),math.log(2)]):
            self.assertAlmostEqual(a,x)
        self.assertAlmostEqual(sum(actual),math.log(4))

    def test_full_extinction_blocked_and_paid(self):
        e=engine([branch(1,"same")])
        r=mine(e)
        self.assertEqual(r.status,"no_record")
        self.assertIsNone(r.text)
        self.assertEqual(e.cash["owner"],992)
        self.assertEqual(e.active,{"1"})
        self.assertFalse(e.originals)
        self.assertFalse([x for x in e.events if x["kind"]=="draw" and x["stream"]=="observation"])

    def test_rare_result_cannot_be_cherry_picked(self):
        e=engine([branch(1,"rare",1),branch(2,"common",19)])
        self.assertGreater(work(F(19,20)),D.B)
        self.assertLess(work(F(1,20)),D.B)
        self.assertEqual(mine(e).status,"no_record")
        self.assertFalse(e.removed)
        self.assertEqual(e.cash["owner"],992)

    def test_boundary_above_below(self):
        bs=[branch(1,"a",55),branch(2,"b",45)]
        self.assertEqual(mine(engine(bs)).status,"observed")
        self.assertGreater(work(F(551,1000)),D.B)
        bs=[branch(1,"a",551),branch(2,"b",449)]
        self.assertEqual(mine(engine(bs)).status,"no_record")

    def test_coarse_erases_equivalence_class(self):
        e=engine([branch(0,"A1"),branch(1,"A2"),branch(2,"B1"),branch(3,"B2")])
        r=mine(e,Condition(T,1))
        self.assertEqual(len(e.removed),2)
        self.assertEqual(e.distribution(Condition(T,1)),{"B" if r.text=="A" else "A":F(1)})
        self.assertEqual(len(e.distribution(C)),2)

    def test_fine_does_not_eliminate_general_meaning(self):
        e=engine([branch(0,"WEDDING 1"),branch(1,"WEDDING 2"),
                  branch(2,"WEDDING 3"),branch(3,"WEDDING 4")])
        self.assertEqual(mine(e).status,"observed")
        self.assertEqual(e.distribution(Condition(T,7)),{"WEDDING":F(1)})

    def test_proportional_renormalization(self):
        e=engine([branch(i,str(i),w) for i,w in enumerate([1,2,3,4])])
        before=e.weights
        mine(e)
        removed=sum(before[i] for i in e.removed)
        self.assertEqual(e.weights,{i:before[i]/(1-removed) for i in e.active})

    def test_shared_devices_and_correlated_future(self):
        d2=replace(D,id="foreign")
        e=engine([branch(i,str(i),other="yes" if i<2 else "no") for i in range(4)], [D,d2])
        r=mine(e)
        result=e.distribution(Condition(U))
        self.assertEqual(result["yes"], F(1,3) if int(r.text)<2 else F(2,3))
        other=mine(e,d="foreign")
        self.assertNotEqual(r.text,other.text)
        self.assertEqual(len(e.removed),2)
        self.assertEqual(e.cash["owner"],984)

    def test_ordinary_time_does_not_mine(self):
        e=engine()
        r=mine(e)
        e.advance(60)
        self.assertEqual(len(e.active),1)
        self.assertEqual(len(e.removed),1)
        self.assertEqual(e.audit()["naturally_excluded"],2)
        self.assertEqual(e.audit()["originals"],1)
        self.assertNotEqual(e._actual[T].text,r.text)
        self.assertEqual(e.cash["owner"],992)

    def test_copy_and_read_do_not_consume(self):
        e=engine()
        r=mine(e)
        old=e.weights.copy()
        copy=e.copy(r.original_id,"owner","buyer")
        second=e.copy(copy.id,"buyer","friend")
        self.assertEqual(e.read(second.id,"friend"),r.text)
        self.assertFalse(hasattr(copy,"trace"))
        self.assertEqual(e.weights,old)
        self.assertEqual(len(e.originals),1)
        self.assertEqual(e.cash["owner"],992)
        with self.assertRaises(ModelError):e.read(r.original_id,"stranger")

    def test_paid_search_outside_target(self):
        e=engine()
        rs=e.search("d","operator","owner",C,"not present",3)
        self.assertEqual(len(rs),3)
        self.assertTrue(all(r.status=="observed" for r in rs))
        self.assertEqual(e.cash["owner"],976)
        self.assertEqual(len(e.removed),3)

    def test_precise_selection_distribution(self):
        # Initial probabilities unequal; deterministic seeded frequency sanity check.
        count=Counter(mine(engine([branch(i,str(i),w) for i,w in enumerate([1,2,3,4])],
                                  seed=seed)).text for seed in range(2000))
        for k,p in [("0",.1),("1",.2),("2",.3),("3",.4)]:
            self.assertLess(abs(count[k]/2000-p),.035)

    def test_binary_inversion_and_expectation(self):
        n=600
        total=F(0)
        for seed in range(n):
            e=engine([branch(1,"good",55),branch(2,"bad",45)], seed=seed)
            r=mine(e)
            p=e.distribution(C).get("good",F(0))
            self.assertEqual(p, int(r.text=="bad"))
            total+=p
        self.assertLess(abs(float(total/n)-.45),.06)

    def test_fault_never_eliminates(self):
        e=engine(devices=[replace(D,pre_fault=F(1))])
        self.assertEqual(mine(e).status,"no_record")
        self.assertFalse(e.removed)
        self.assertEqual(e.cash["owner"],992)
        self.assertEqual(len(e.active),4)

    def test_serious_fault_repair(self):
        e=engine(devices=[replace(D,pre_fault=F(1),serious_fault=F(1))])
        self.assertEqual(mine(e).status,"no_record")
        self.assertEqual(mine(e).status,"unavailable")
        self.assertFalse(e.repair("d","operator","owner",11))
        self.assertTrue(e.repair("d","operator","owner",12))
        self.assertEqual(e.cash["owner"],912)
        self.assertEqual(mine(e).status,"unavailable")

    def test_constraints_time_money_and_attempt_limit(self):
        e=engine(cash=7)
        self.assertEqual(mine(e).status,"unavailable")
        self.assertEqual(e.now,0)
        e=engine(devices=[replace(D,yearly_limit=1)])
        self.assertEqual(mine(e).status,"observed")
        self.assertEqual(mine(e).status,"unavailable")
        self.assertEqual(e.cash["owner"],992)
        self.assertEqual(e.observe("d","intruder","owner",C).status,"unavailable")
        e=engine([branch(1,"x",t=Target(73,"shop","plate"))])
        self.assertEqual(mine(e,Condition(Target(73,"shop","plate"))).status,"unavailable")
        e=engine()
        e.advance(60)
        self.assertEqual(mine(e).status,"unavailable")

    def test_no_backward_time(self):
        e=engine()
        e.advance(1)
        with self.assertRaises(ModelError):e.advance(0)

    def test_finite_source_copy_chain(self):
        origin=Source("a","creation",30,"text")
        cp=Source("b","copy",40,"text","a")
        b=Branch("1",F(1),{T:Record("text","b")},{"a":origin,"b":cp})
        e=engine([b,branch(2,"other")])
        self.assertEqual(len(e._chain(b,"b")),2)

    def test_circular_source_rejected(self):
        a=Source("a","copy",40,"text","b")
        b=Source("b","copy",40,"text","a")
        with self.assertRaises(ModelError):
            engine([Branch("1",F(1),{T:Record("text","a")},{"a":a,"b":b})])

    def test_sourceless_and_future_source_rejected(self):
        b=branch(1,"x")
        with self.assertRaises(ModelError):engine([replace(b,sources={})])
        with self.assertRaises(ModelError):engine([branch(1,"x",source_hour=62)])
        src=Source("s","copy",50,"x","unknown")
        with self.assertRaises(ModelError):
            engine([Branch("9",F(1),{T:Record("x","s")},{"s":src})])

    def test_refinement_only_survivors_and_preserve_relative_mass(self):
        e=engine()
        mine(e)
        old=e.weights
        children={}
        for i in e.active:
            b=e._branches[i]
            children[i]=[replace(b,id=i+"a",weight=F(1,4)),replace(b,id=i+"b",weight=F(3,4))]
        e.transition(children, reason="additional detail")
        for i,w in old.items():
            self.assertEqual(e.weights[i+"a"],w/4)
            self.assertEqual(e.weights[i+"b"],w*3/4)
        self.assertEqual(e.audit()["mined_removed"],1)

    def test_transition_rejects_resurrection_and_atomicity(self):
        e=engine()
        r=mine(e)
        before=e.weights.copy()
        children={i:[replace(e._branches[i],id=i+"new",weight=F(1))] for i in e.active}
        victim=next(iter(e.removed))
        children[victim]=[replace(e._branches[victim],id="deadnew",weight=F(1))]
        with self.assertRaises(ModelError):e.transition(children,reason="bad")
        del children[victim]
        parent=next(iter(e.active))
        children[parent]=[branch(parent+"new",r.text)]
        with self.assertRaises(ModelError):e.transition(children,reason="bad",intervention=True)
        self.assertEqual(e.weights,before)

    def test_intervention_changes_future_not_past(self):
        e=engine()
        mine(e)
        e.advance(60)
        before=e.active
        i=next(iter(before))
        b=e._branches[i]
        child=branch("new","changed")
        with self.assertRaises(ModelError):
            e.transition({i:[child]},reason="change past",intervention=True)
        self.assertEqual(e.active,before)

    def test_valid_intervention_and_new_target(self):
        e=engine()
        mine(e)
        parents=e.active
        children={}
        for i in parents:
            b=e._branches[i]
            t=Target(65,"shop","new plate")
            s=Source("new-"+i,"creation",61,"new-"+i)
            children[i]=[Branch(i+"n",F(1),{**b.records,t:Record(s.text,s.id)},
                                {**b.sources,s.id:s})]
        e.transition(children,reason="actor builds extra display",intervention=True)
        self.assertEqual(len(e.distribution(Condition(t))),3)
        self.assertEqual(e.audit()["mined_removed"],1)

    def test_joint_domains_must_match(self):
        with self.assertRaises(ModelError):engine([branch(1,"x"),branch(2,"y",other="yes")])

    def test_no_new_past_target_or_prior_source(self):
        e=engine()
        children={}
        for i in e.active:
            b=e._branches[i]
            s=Source("new"+i,"creation",-1,"x")
            children[i]=[Branch(i+"n",F(1),b.records,{**b.sources,s.id:s})]
        with self.assertRaises(ModelError):e.transition(children,reason="invent past")

    def test_work_extreme_and_reject_total(self):
        self.assertAlmostEqual(work(1-F(1,10**100)),100*math.log(10))
        with self.assertRaises(ModelError):work(F(1))

    def test_rng_reproducible_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            e=engine(); other=engine()
            for _ in range(3):self.assertEqual(mine(e),mine(other))
            self.assertEqual(e.events,other.events)
            e.export(tmp)
            state=json.loads(Path(tmp,"physics_state.json").read_text())
            rows=[json.loads(s) for s in Path(tmp,"physics.jsonl").read_text().splitlines()]
            self.assertEqual(state["audit"]["mined_removed"],3)
            self.assertEqual(state["active"],sorted(e.active))
            self.assertEqual(rows,e.events)

    def test_checkpoint_continuation_same_draws(self):
        with tempfile.TemporaryDirectory() as tmp:
            e=engine()
            first=mine(e)
            e.copy(first.original_id,"owner","reader")
            e.export(tmp)
            resumed=Engine.load(tmp)
            self.assertEqual(resumed.events,e.events)
            self.assertEqual(resumed.weights,e.weights)
            for _ in range(2):
                self.assertEqual(mine(e),mine(resumed))
            self.assertEqual(resumed.events,e.events)
            e.advance(60)
            resumed.advance(60)
            self.assertEqual(resumed.events,e.events)

    def test_import_requires_actual_acquisition(self):
        e=engine()
        r=mine(e)
        children={}
        for i in e.active:
            b=e._branches[i]
            t=Target(65,"shop","copy")
            s=Source("imported","import",e.now,r.text,r.original_id)
            children[i]=[Branch(i+"n",F(1),{**b.records,t:Record(r.text,s.id)},
                                {**b.sources,s.id:s})]
        e.transition(children,reason="copy acquired content into future physical display")
        self.assertEqual(e.distribution(Condition(t)),{r.text:F(1)})

    def test_foreign_owner_shared_domain(self):
        f=replace(D,id="f",owner="foreign",operators=("foreign_operator",))
        e=Engine([branch(i,str(i),other=str(i)) for i in range(4)],[D,f],
                 {"owner":100,"foreign":100},42)
        first=mine(e)
        second=e.observe("f","foreign_operator","foreign",Condition(U))
        self.assertNotEqual(first.text,second.text)
        self.assertEqual(e.cash["owner"],92)
        self.assertEqual(e.cash["foreign"],92)
        self.assertEqual(e.cash["BACKGROUND:equipment_and_power"],16)

    def test_blank_is_real_distinct_class(self):
        e=engine([branch(1,"",4),branch(2,"1",24),branch(3,"2",24),
                  branch(4,"3",24),branch(5,"4",24)])
        self.assertEqual(e.distribution(C)[""],F(1,25))
        self.assertEqual(sum(e.distribution(C).values()),1)

    def test_invalid_import_fails(self):
        b=branch(1,"x")
        s=Source("bogus","import",0,"x","O_fake")
        with self.assertRaises(ModelError):
            engine([replace(b,sources={**b.sources,s.id:s})])

    def test_device_max_chars_above_40_is_not_capped_by_class(self):
        # D-03: a device whose max_chars exceeds 40 must observe at
        # that resolution; _class used to raise after the fee was paid.
        text="x"*50
        d=replace(D,max_chars=50)
        e=engine([branch(1,text),branch(2,"y"*50)],devices=[d])
        receipt=mine(e,Condition(T,50))
        self.assertIn(receipt.status,("observed","no_record"))
        self.assertEqual(e.cash["owner"],1000-d.fee)

if __name__=="__main__":
    unittest.main(verbosity=2)
