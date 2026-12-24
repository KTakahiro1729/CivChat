import os,random,unittest
import names,naming,naming_rules as nr

def run(region,n,seed=1,**w0):
    w=dict(actors={},children={},**w0);r=random.Random(seed);out=[]
    for i in range(n):
        nm,_=names.choose(w,region,r);out.append(nm);w['children'][f'c{i}']={'name':nm}
    return out

class Rules(unittest.TestCase):
    def setUp(self):
        os.environ.pop('CIVCHAT_NAMING_RULES',None)
    def test_marker_makes_every_name_unique_without_pool_room(self):
        out=run('東方その他',400,naming_rules=1)
        self.assertEqual(len(out),len(set(out)))
        # With the expanded vocabulary (docs/decisions/naming-vocabulary-expansion.md) pool
        # exhaustion no longer occurs within 400 births, so the mark itself is checked directly.
        self.assertEqual(nr.unique('ミラ・ヴァルド',{'ミラ・ヴァルド'}),'ミラ・ヴァルド〔二世〕')
        self.assertEqual(nr.unique('ミラ・ヴァルド',{'ミラ・ヴァルド','ミラ・ヴァルド〔二世〕'}),'ミラ・ヴァルド〔三世〕')
    def test_parts_ignore_marker(self):
        self.assertEqual(nr.parts('ミラ・ヴァルド〔三世〕'),['ミラ','ヴァルド'])
    def test_default_is_off(self):
        self.assertFalse(nr.on({}))
        # A-05: the environment no longer switches the rules; the
        # condition lives in the world itself.
        os.environ['CIVCHAT_NAMING_RULES']='1'
        try:
            self.assertFalse(nr.on({}))
        finally:
            os.environ.pop('CIVCHAT_NAMING_RULES',None)
        self.assertTrue(nr.on({'naming_rules':1}))
        self.assertFalse(any('〔' in n for n in run('東方その他',90)))
    def test_deterministic(self):
        self.assertEqual(run('東方その他',60,naming_rules=1),run('東方その他',60,naming_rules=1))

    def test_coined_names_make_pool_exhaustion_impossible(self):
        out=run('東方その他',400,naming_rules=1)
        marked=sum('〔' in n for n in out);base={nr.parts(n)[0] for n in out}
        self.assertLess(marked/len(out),.1)
        self.assertGreater(len(base),12)  # the pool has 12 given names
    def test_surname_rules_and_ops(self):
        import causal_rules as cr,emergence,engine as e
        R='西海諸国';lib=names.LIB['regions'][R]
        w=dict(actors={},children={},naming_rules=1);naming.set_rule(w,R,'patronym',lib)
        w['actors']['p']=dict(id='p',market=R,name='ミラ・ヴァルド',identity=dict(culture=R,faith='無所属',commitment=.5,exposure={},faith_exposure={},name_exposure={},name_source='x'))
        nm,_=names.choose(w,R,random.Random(1),['p']);self.assertTrue(nm.endswith('・'+nr.parts(w['actors']['p']['name'])[0]+'ソン'),nm)
        naming.set_rule(w,R,'lineage',lib);fam={names.choose(dict(w,children={}),R,random.Random(i))[0].split('・')[1] for i in range(40)}
        self.assertGreater(len(fam),len(lib['family']))
        self.assertIn('set_naming_rule',emergence.PORTABLE)
        class Api:clamp=staticmethod(e.clamp)
        w2={'actors':{'a':dict(id='a',market=R)}}
        cr.effect(w2,{'id':'x'},{},{},Api,'a',None,dict(op='set_naming_rule',rule='patronym'))
        self.assertEqual(naming.table(w2,R,lib)['surname_rule'],'patronym')
        cr.effect(w2,{'id':'x'},{},{},Api,'a',None,dict(op='adjust_naming',field='coin',value=.2))
        self.assertEqual(naming.table(w2,R,lib)['coin'],.5)  # NEW default .3 + .2
        with self.assertRaises(Exception):
            cr.validate(dict(schema=2,rules=[dict(id='r',selector='origin',hours=1,cents=0,conditions=[],effects=[dict(op='set_naming_rule',rule='x')],outcome=dict(effect=0,minimum=.01))]))
    def test_legacy_save_unchanged_without_flag(self):
        a=run('リュセ',50);os.environ['CIVCHAT_NAMING_RULES']='0';self.assertEqual(a,run('リュセ',50))

    def test_era_drift_tilts_new_names_and_decays(self):
        w=dict(actors={},children={},naming_rules=1,seed=3)
        for y in range(12):w['year']=y;names.decay(w)
        phon=w['naming']['リュセ']['phon'];self.assertTrue(phon)
        self.assertLessEqual(max(phon.values()),4)
        w2=dict(w,naming={k:dict(v,coin=.6) for k,v in w['naming'].items()});m=max(phon,key=phon.get)
        t=w2['naming']['リュセ'];flat=dict(t,phon={})
        def hit(tt):
            rr=random.Random(5);return sum(m in nr.coin(names.LIB,'リュセ',rr,tt) for _ in range(6000))
        self.assertGreater(hit(t),hit(flat))
    def test_house_name_from_parent_trade(self):
        R='リュセ';w=dict(actors={},children={},naming_rules=1)
        naming.table(w,R,names.LIB['regions'][R])['house']=.5
        w['actors']['p']=dict(id='p',market=R,name='ミラ・ヴァルド',occupation='織物職人',identity=dict(culture=R,faith='無所属',commitment=.5,exposure={},faith_exposure={},name_exposure={},name_source='x'))
        out={names.choose(dict(w,children={}),R,random.Random(i),['p'])[0] for i in range(60)}
        self.assertTrue(any(n.endswith('・織物') for n in out))
if __name__=='__main__':unittest.main()
