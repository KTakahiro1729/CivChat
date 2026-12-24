import unittest,copy
from unittest.mock import Mock
from pathlib import Path
import engine as e, mining_lab as ml, institutions as inst, trends, play
from physics.engine import Device
class V48(unittest.TestCase):
 def test_quote_and_limits(self):
  d=Device('D001','09',('01','02'));t={'efficiency':0,'capacity':0,'reliability':0}
  self.assertGreater(ml.quote(d,t,60,32)[0],ml.quote(d,t,12,1)[0])
  self.assertLess(ml.quote(d,{**t,'efficiency':2},24,12)[0],ml.quote(d,t,24,12)[0])
  self.assertEqual(ml.settings(d,{**t,'capacity':2}).B,1.2)
 def test_institution_voluntary(self):
  w=e.init(42,44,'full');e.begin(w);w['mining_program_version']=1
  a,b='01','02'
  w['actors'][a]['location']=w['actors'][b]['location']='リュセ市';w['actors'][a]['preferences']['learn']=.5;w['actors'][b]['preferences']['learn']=.5
  e.relation(w,a,b)['trust']=.8;e.relation(w,b,a)['trust']=.8
  op={'op':'organize','kind':'practice_network','dues_cents':0,'practice':'learn'}
  inst.validate(op);inst.found(w,a,'test',op,e.log)
  inst.run(w,e.pay,e.log,lambda *args:Mock(random=lambda:1.),e.live)
  self.assertEqual(w['institutions']['test']['members'],[a])
  trends.record(w,a,b,'learn')
  # U-40/U-41: reinforcement needs an observed contact with a member
  # and a preference below the cap; set up exactly that for b.
  w['actors'][b]['observed_contacts']=[{'period':w['period'],'activity':'learn','peer':a}]
  inst.run(w,e.pay,e.log,lambda *args:Mock(random=lambda:0.),e.live)
  self.assertIn(b,w['institutions']['test']['members'])
  self.assertGreater(w['institutions']['test']['history'][-1]['transfers'],0)
  e.audit(w)
 def test_contact_local(self):
  w=e.init(42,44,'full');e.begin(w);a='01'
  local=[k for k,b in w['actors'].items() if k!=a and b['location']==w['actors'][a]['location']][:3]
  self.assertEqual(len(local),3)
  for k in local:trends.record(w,a,k,'social')
  self.assertEqual(trends.signals(w,a)[0]['distinct_peers'],3)
  self.assertTrue(trends.trigger(w,a,lambda *args:Mock(random=lambda:0.)))
 def test_protocol_authority(self):
  w=e.init(42,44);op={'op':'lab_protocol','family':'load','lead':48,'chars':8,'repeats':2}
  with self.assertRaises(ValueError):ml.validate_protocol(w,'04',op)
  ml.validate_protocol(w,'09',op)
  w['actors']['01']['evidence']=['example'];ml.validate_protocol(w,'01',op)
  with self.assertRaises(ValueError):ml.validate_protocol(w,'01',{**op,'lead':73})
 def test_resume_and_queue(self):
  root=Path('run')
  if not root.exists():self.skipTest('requires year4 checkpoint')
  w,p=play.read(root)
  if w['period']!=16:self.skipTest('requires year4 checkpoint')
  p=play.advance(w,p,None,'host')
  self.assertEqual(w['period'],17);self.assertGreater(w['reports'][-1]['decisions']['upper'],0)
  self.assertTrue(w['actors']['01']['genius']);self.assertTrue(w['actors']['02']['genius'])
  seen=[]
  while w['request']:
   r=w['request'];seen.append(r['subject']['origin'])
   play.resolve(w,dict(batch=r['batch'],defer='隔離された要請処理テスト'))
  self.assertIn('collective_practice',seen);self.assertIn('organization',seen)
  self.assertEqual(w['period'],17);e.audit(w,p)
