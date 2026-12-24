import os,subprocess,sys,tempfile,unittest
import engine as e,evolution as evo,talent,mining_lab as ml
class Decade(unittest.TestCase):
 def test_quota_and_pool(self):
  w=e.init(7,1000);w['period']=40;w['genius_pool_version']=1;w['annual_innovation_quota']=22;e.begin(w)
  for p in range(41,45):
   w['period']=p;evo.pool_requests(w,e)
   live=[k for k,a in w['actors'].items() if e.live(a)]
   self.assertEqual(len(w['genius_pool']),round(len(live)*.02))
   for q in w['requests']:
    if q['status']=='pending':
     self.assertIn(q['actor'],w['genius_pool']);q['status']='test';w['pending_actors'].pop(q['actor'])
  self.assertEqual(len(w['genius_allocation']['11']['assigned']),22)
  self.assertTrue('01' in w['genius_pool'] and '02' in w['genius_pool'])
 def test_report_snapshot(self):
  w=e.init(7,44)
  w['mining_lab']={'tech':{'efficiency':1},'trials':[],'upgrades':[],'spent':{},'training':{}}
  r=ml.summary(w,None);w['mining_lab']['tech']['efficiency']=2
  self.assertEqual(r['tech']['efficiency'],1)
class DecadeAffectReviewImport(unittest.TestCase):
 def test_import_runs_nothing(self):
  # C-20: importing decade_affect_review must not start the run or
  # create its run directory; that happens only under __main__.
  repo=os.path.dirname(os.path.abspath(__file__))
  with tempfile.TemporaryDirectory() as tmp:
   env=dict(os.environ,PYTHONPATH=repo)
   out=subprocess.run([sys.executable,'-c','import decade_affect_review;print(decade_affect_review.__name__)'],cwd=tmp,env=env,capture_output=True,text=True)
   self.assertEqual(out.returncode,0,out.stderr)
   self.assertEqual(out.stdout.strip(),'decade_affect_review')
   self.assertFalse(os.path.exists(os.path.join(tmp,'run_affect_decade')))
if __name__=='__main__':unittest.main()
