"""Deterministic observer digest; not a public newspaper."""
import sys,json
from collections import Counter
from pathlib import Path
path=Path(sys.argv[1])
if path.is_dir():path=path/'world.json'
# Current checkpoints store world.json through chunk_storage (only a
# world.json.chunks reference file exists on disk), so read through
# checkpoint_storage, which handles the raw, gzipped and chunked forms
# alike; a plain read_text() cannot read the current format (E-02).
import checkpoint_storage
w=json.loads(checkpoint_storage.read_bytes(path));year=int(sys.argv[2]) if len(sys.argv)>2 else w['year']
es=[x for x in w['events'] if (x['period']-1)//4+1==year]
groups={}
if w.get('event_archive'):
 import event_journal
 root=path.parent.parent
 if (root/'LATEST').read_text().strip()!=path.parent.name:raise ValueError('archive digest requires current checkpoint')
 kinds=('mining','adult_entry','death','create_object','sale','exchange','travel','use_object','register_extension','teach_rule','invention','license','inherit','fee_vote','evidence_plan','regional_trade','marriage','birth','child_bequest','majority','migration','relief_vote')
 merged={x['id']:x for x in es}
 for k in kinds:
  for period in range((year-1)*4+1,year*4+1):
   for x in event_journal.query(root,k,period,30)['events']:merged[x['id']]=x
 es=sorted(merged.values(),key=lambda x:x['id'])
for x in es:
 if x['kind'] in ('mining','adult_entry','death','create_object','sale','exchange','travel','use_object','register_extension','teach_rule','invention','license','inherit','fee_vote','evidence_plan','regional_trade','marriage','birth','child_bequest','majority','migration','relief_vote'):
  groups.setdefault(x['kind'],[]).append(x)
print(f'# 第{year}年 観察記録（新聞ではない）')
print('イベント集計:',json.dumps(w.get('annual_counts',{}).get(str(year),{}),ensure_ascii=False))
count=0
while groups and count<30:
 for kind in list(groups):
  if count>=30:break
  x=groups[kind].pop(0);print('-',json.dumps(x,ensure_ascii=False));count+=1
  if not groups[kind]:del groups[kind]
