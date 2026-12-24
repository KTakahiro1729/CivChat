import copy,json,random,unittest
import affective_culture as ac
from affect_dynamics import VECTORS
class API:
    @staticmethod
    def rng(w,key):return random.Random(key)
    @staticmethod
    def first_random(w,key):return 0. if key.startswith('concept-origin:') or key.startswith('concept-experience:') else .5
    @staticmethod
    def log(w,kind,**kw):w.setdefault('log',[]).append((kind,kw))
    @staticmethod
    def live(a):return a.get('alive',True)
    @staticmethod
    def stream_key(w,*p):return str(p)
def row(i,tag,intensity=.8):
    return dict(id='A'+str(i)+':a',actor='a',emotion=tag,intensity=intensity,period=i,context={'kind':'activity','activity':'learn'})
def world():
    return dict(emergence_version=1,period=2,actors={'a':{'identity':{'culture':'リュセ'},'life':{'beliefs':{}}},'b':{}},emotion_records={'a':[row(1,'悲しみ')]},ties={'a:b':{'trust':1},'b:a':{'trust':1}})
def ingest(w,r):
    w['emotion_records']['a'].append(r);ac.observe(w,API,r);ac.index(w,'a',len(w['emotion_records']['a'])-1,r)
class Culture(unittest.TestCase):
    def test_emotion_creation_naming_actual_vector(self):
        w=world();ac.configure(w,{'emotion':1.,'norm':0.})
        raw=copy.deepcopy(w['emotion_records']['a'][0])
        a=row(2,'好奇心');ingest(w,a);cid=a['concept_id']
        d=w['affective_culture']['definitions'][cid]
        self.assertIsNone(d['name']);self.assertEqual(d['evidence'],[a['id'],raw['id']])
        self.assertNotEqual(ac.vector(w,a,VECTORS['好奇心']),VECTORS['好奇心'])
        ingest(w,row(3,'悲しみ'))
        self.assertTrue(d['name']);self.assertEqual(w['emotion_records']['a'][0],raw)
        state=json.loads(json.dumps(w));self.assertEqual(ac.view(w,'a'),ac.view(state,'a'))
    def test_recall_bounded_and_prior_auditable(self):
        w=world();w['emotion_records']['a']=[row(i,'悲しみ' if i%2 else '好奇心',1. if i==2 else .2) for i in range(100)]
        ac.configure(w);a=ac.recall(w,'a',API,'r')
        self.assertLessEqual(len(a),12);self.assertIn('A2:a',[v['id'] for v in a])
        self.assertEqual(a,ac.recall(w,'a',API,'r'))
    def test_grounded_norm_not_global(self):
        w=world();w['ordinary_norms']={'n':{'activity':'learn'}}
        w['actors']['a']['life']['beliefs']['n']={'stance':-1,'confidence':.7}
        ac.configure(w,{'emotion':0.,'norm':1.})
        a=row(2,'好奇心');ingest(w,a)
        cid=a['concept_id'];self.assertEqual(w['affective_culture']['definitions'][cid]['kind'],'norm')
        self.assertLess(ac.norm_bias(w,'a','learn'),0.)
        self.assertEqual(ac.norm_bias(w,'b','learn'),0.)
        self.assertEqual(ac.norm_bias(w,'a','trade'),0.)
        self.assertEqual(w['affective_culture']['people']['a'][cid]['expectation'],0.)
    def test_unverified_events_do_not_create_concepts(self):
        w=world();ac.configure(w,{'emotion':1.,'norm':0.})
        a=row(2,'好奇心');a['context']['awareness']='unverified';ingest(w,a)
        self.assertFalse(w['affective_culture']['definitions'])
    def test_concept_identity_uses_draw_key_not_event_sequence(self):
        # C-13: the concept id and the draws are keyed by the row's
        # stable draw_key, so an unrelated flag shifting the event
        # sequence (and thus row['id']) does not change them.
        def run(row_id):
            w=world();ac.configure(w,{'emotion':1.,'norm':0.})
            a=row(2,'好奇心');a['id']=row_id;a['draw_key']='stable-key'
            ingest(w,a);return a['concept_id']
        self.assertEqual(run('A2:a'),run('A99:a'))
    def test_forget_keeps_definitions(self):
        w=world();ac.configure(w,{'emotion':1.,'norm':0.})
        a=row(2,'好奇心');ingest(w,a);cid=a['concept_id']
        ac.people(w,'a')[cid]['commitment']=.01;w['period']=20
        ac.season(w,API)
        self.assertNotIn('a',w['affective_culture']['people'])
        self.assertIn(cid,w['affective_culture']['definitions'])
