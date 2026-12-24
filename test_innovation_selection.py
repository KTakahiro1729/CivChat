import json
import unittest
from pathlib import Path
import batch_creation, engine, emergence, innovation_selection as s
from test_v60 import fixture


ROWS=[dict(name='a',idea='a',circumstances='a'),
      dict(name='b',idea='b',circumstances='b'),dict(no_idea='none')]

class Selection(unittest.TestCase):
    def setup_world(self, rate=100, salts=None):
        w=fixture();w['seed']=42;emergence.configure(w);s.configure(w,rate,salts)
        q=w['requests'][0]
        q['view']['engine_materials']=dict(items=[],randomness=rate,selection_key=s.key(w,'selection',q['id']))
        return w,q

    def test_materials_are_known_and_repeatable(self):
        w,q=self.setup_world()
        view=dict(memories=[{'activity':'learn'}],knowledge=['x','y'],
                  life={'belief_details':[{'claim':'x','stance':-1,'confidence':.7}]})
        a=s.materials(w,engine,q['id'],view)
        self.assertEqual(a,s.materials(w,engine,q['id'],view))
        self.assertEqual(len(a),3)
        self.assertTrue(all(x['value'] in [{'activity':'learn'},'x','y',{'claim':'x','stance':-1,'confidence':.7}] for x in a))
        self.assertEqual(s.materials(w,engine,q['id'],{}),[])

    def test_frozen_selection_round_trip_and_noninterference(self):
        w,q=self.setup_world()
        a=s.choose(w,engine,q,ROWS)
        self.assertEqual(a,s.choose(json.loads(json.dumps(w)),engine,q,ROWS))
        s.configure(w,0,{'selection':123,'materials':34})
        self.assertEqual(a,s.choose(w,engine,q,ROWS)) # origin policy survives fork
        self.assertEqual(engine.rng(w,'other').random(),engine.rng({'seed':42},'other').random())
        q['candidate_selection']=a
        chosen=s.selected(q)
        s.check_answer(q,{'defer':chosen['no_idea']} if 'no_idea' in chosen else {'answer':chosen})
        with self.assertRaises(ValueError):s.check_answer(q,{'answer':{'name':'replacement'}})

    def test_selection_uniform_and_preferred(self):
        w,q=self.setup_world(0)
        self.assertEqual(s.choose(w,engine,q,ROWS)['selected_index'],0)
        w,q=self.setup_world()
        counts=[0]*3
        for i in range(1200):
            q['view']['engine_materials']['selection_key']=s.key(w,'selection',str(i))
            counts[s.choose(w,engine,q,ROWS)['selected_index']]+=1
        self.assertTrue(all(330<n<470 for n in counts),counts)

    def test_validation_no_reroll(self):
        w,q=self.setup_world()
        with self.assertRaises(ValueError):s.check_answer(q,{'answer':ROWS[0]})
        with self.assertRaises(ValueError):s.validate_candidates([ROWS[0]]*3)
        with self.assertRaises(ValueError):s.validate_candidates([ROWS[0],ROWS[1],{'rule':{}}])
        q['candidate_selection']=s.choose(w,engine,q,ROWS)
        w['request']={'subject':{'id':q['id']}}
        w['evolution_version']=1
        with self.assertRaisesRegex(ValueError,'already frozen'):
            batch_creation.propose(Path('.'),w,None,{q['id']:[ROWS[1],ROWS[0],ROWS[2]]})

    def test_notation_variant_ideas_are_duplicates(self):
        # E7: same idea modulo punctuation/case/width is a duplicate,
        # even under a different name.
        rows=[dict(name='x',idea='Try it!',circumstances='c1'),
              dict(name='y',idea='try it',circumstances='c2'),
              dict(no_idea='none')]
        with self.assertRaises(ValueError):s.validate_candidates(rows)
        rows=[dict(name='x',idea='ためす。',circumstances='c1'),
              dict(name='y',idea='ためす',circumstances='c2'),
              dict(no_idea='none')]
        with self.assertRaises(ValueError):s.validate_candidates(rows)

    def test_operator_difference_is_not_a_duplicate(self):
        # Review 41: symbols carry meaning. 'A+B' and 'A-B' differ
        # only in an operator and are distinct candidates.
        rows=[dict(name='x',idea='A+B',circumstances='c1'),
              dict(name='y',idea='A-B',circumstances='c2'),
              dict(no_idea='none')]
        s.validate_candidates(rows)

    def test_randomness_is_uniform_draw_rate_not_deviation_rate(self):
        # E8: randomness=50 means a uniform draw over all candidates half
        # the time, so a non-preferred candidate is picked about
        # 50% * 2/3 = 33% of the time, not 50%.
        w,q=self.setup_world(50)
        counts=[0]*3
        for i in range(1200):
            q['view']['engine_materials']['selection_key']=s.key(w,'selection',str(i))
            counts[s.choose(w,engine,q,ROWS)['selected_index']]+=1
        self.assertTrue(300<counts[1]+counts[2]<500,counts)
        self.assertTrue(700<counts[0]<900,counts)

    def test_legacy_is_not_changed(self):
        w=fixture();q=w['requests'][0]
        self.assertFalse(s.active(q))
        s.check_answer(q,{'answer':ROWS[0]})

if __name__=='__main__':unittest.main()
